"""Harness wiring for SG13CMOS5L. Needs no PDK and no simulator."""

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))

import setup_env  # noqa: E402
from harness import corners, pdk, runner, testbench  # noqa: E402

CONFIG = json.loads((SIM / "pdk.json").read_text())


def fake_install(root: Path, own: str = "abc", sibling: str = "abc") -> pdk.Pdk:
    """A PDK-shaped directory pair with a SOURCES revision marker each."""
    for tree, revision in (("v", own), ("s", sibling)):
        (root / tree).mkdir()
        (root / tree / "SOURCES").write_text(revision + "\n")
    (root / "v" / "osdi").mkdir()
    (root / "v" / "osdi" / "m.osdi").write_bytes(b"model")
    return pdk.Pdk(
        name="t", path=root / "v", variant="v", source="test",
        model_libs={"mos": "mos.lib", "res": "res.lib", "cap": "cap.lib"},
        sibling="s", osdi_dir_rel="osdi", osdi_models=("m",),
    )


class WithTempDir(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)


class Config(unittest.TestCase):
    def test_one_commit_pinned_in_both_files(self):
        pins = json.loads((SIM / "toolchain.json").read_text())
        self.assertRegex(CONFIG["pinned_commit"], r"^[0-9a-f]{40}$")
        self.assertEqual(pins["pdk_version"], CONFIG["pinned_commit"])
        self.assertEqual(CONFIG["sibling"], "ihp-sg13g2")

    def test_all_six_osdi_models_and_one_lib_per_family(self):
        self.assertEqual(
            set(CONFIG["osdi_models"]),
            {"psp103", "psp103_nqs", "r3_cmc", "mosvar", "cap_cmomi", "cap_cmomf"})
        self.assertEqual(set(CONFIG["model_libs"]), set(corners.FAMILIES))

    def test_corners_use_real_section_names(self):
        for name, corner in corners.CORNERS.items():
            # <mos>, <mos>_cap_lo, <mos>_cap_hi, and the tt_cap_bcs/wcs controls
            mos, _, variant = name.partition("_")
            cap = variant if variant in ("cap_bcs", "cap_wcs") else "cap_typ"
            self.assertIn(mos, corners.CORNER_SETS["mos"])
            self.assertIn(variant, ("", "cap_lo", "cap_hi", "cap_bcs", "cap_wcs"))
            self.assertEqual(corner.sections, (f"mos_{mos}", "res_typ", cap))


class Deck(WithTempDir):
    def test_each_family_from_its_own_file_and_osdi_inside_control(self):
        tb = testbench.load(SIM / "rc-inverter-smoke")
        deck = runner.compose_deck(
            tb, fake_install(self.tmp), corners.PvtPoint(corners.CORNERS["ss"], 27, 1.2))
        for lib, section in (("mos.lib", "mos_ss"), ("res.lib", "res_typ"),
                             ("cap.lib", "cap_typ")):
            self.assertRegex(deck, rf'\.lib "[^"]*{re.escape(lib)}" {section}\n')
        control = deck.split(".control")[1].split(".endc")[0]
        self.assertIn(f"pre_osdi '{self.tmp / 'v' / 'osdi' / 'm.osdi'}'", control)
        self.assertEqual(deck.count("pre_osdi"), 1)


class Revision(WithTempDir):
    def test_matching_trees_report_one_revision(self):
        self.assertEqual(fake_install(self.tmp).version, "abc")

    def test_sibling_from_another_revision_is_not_the_pin(self):
        self.assertEqual(fake_install(self.tmp, sibling="0.3.0").version, "v=abc s=0.3.0")

    def test_store_marker(self):
        (self.tmp / ".pdk-store.json").write_text('{"version": "def"}')
        self.assertEqual(pdk.tree_revision(self.tmp), "def")

    def test_enclosing_repository_is_not_the_pdk_revision(self):
        nested = SIM / "harness"
        self.assertEqual(pdk.tree_revision(nested), "unknown")


class Osdi(WithTempDir):
    def manifest(self, commit: str, digest: str):
        (self.tmp / "v" / "osdi" / pdk.OSDI_MANIFEST).write_text(
            json.dumps({"pdk_commit": commit, "sha256": {"m.osdi": digest}}))

    def test_provenance_is_required_and_checked(self):
        install = fake_install(self.tmp)
        self.assertIn("unknown", install.osdi_problems()[0])
        good = pdk.sha256_file(self.tmp / "v" / "osdi" / "m.osdi")
        self.manifest("abc", good)
        self.assertEqual(install.osdi_problems(), [])
        self.manifest("old", good)
        self.assertIn("compiled from old", install.osdi_problems()[0])
        self.manifest("abc", "0" * 64)
        self.assertIn("does not match", install.osdi_problems()[0])


    def test_malformed_manifest_is_a_problem_not_a_crash(self):
        install = fake_install(self.tmp)
        path = self.tmp / "v" / "osdi" / pdk.OSDI_MANIFEST
        for text in ("[]", "null", "{", '{"pdk_commit": "abc", "sha256": null}',
                     '{"pdk_commit": "abc", "sha256": []}', '{"sha256": {}}'):
            with self.subTest(text=text):
                path.write_text(text)
                self.assertIsNone(pdk.read_osdi_manifest(path))
                self.assertIn("no usable", install.osdi_problems()[0])

    def test_setup_rebuilds_over_a_malformed_manifest(self):
        install = fake_install(self.tmp)
        manifest = self.tmp / "v" / "osdi" / pdk.OSDI_MANIFEST
        manifest.write_text('{"pdk_commit": "abc", "openvaf": "o", "sha256": null}')
        config = {"osdi_dir": "osdi", "osdi_models": ["m"], "osdi_devices": {"m": "M"},
                  "pinned_commit": "abc", "setup": {"openvaf": {"version": "o"}}}

        def compile_models(*cmd, **kwargs):
            (self.tmp / "v" / "osdi" / "m.osdi").write_bytes(b"rebuilt")
            return ""

        with mock.patch.object(setup_env, "run", compile_models), \
                mock.patch.object(setup_env, "check_registers"):
            setup_env.setup_osdi(config, install.path, "openvaf-r", "ngspice")
        self.assertEqual(install.osdi_problems(), [])

    def test_every_model_names_its_device(self):
        self.assertEqual(set(CONFIG["osdi_devices"]), set(CONFIG["osdi_models"]))

    def test_registration_must_be_positive(self):
        model = self.tmp / "m.osdi"
        listed = "cap_x      :\tA simulator independent device loaded with OSDI\n"
        with mock.patch.object(setup_env, "control_output", return_value=listed):
            setup_env.check_registers("ngspice", model, "cap_x")
        silent = "osdi: no such command available in ngspice\n"
        with mock.patch.object(setup_env, "control_output", return_value=silent), \
                self.assertRaises(setup_env.SetupError):
            setup_env.check_registers("ngspice", model, "cap_x")


class Simulator(unittest.TestCase):
    def test_path_ngspice_without_osdi_is_replaced_by_the_pinned_build(self):
        built = []

        def fake_run(*cmd, **kwargs):
            built.append(cmd)
            return "** ngspice-47"

        with mock.patch.object(setup_env, "run", fake_run), \
                mock.patch.object(setup_env, "ngspice_executable",
                                  lambda: "local" if built[1:] else "path"), \
                mock.patch.object(setup_env, "has_osdi", lambda exe: exe == "local"), \
                mock.patch.object(setup_env, "fetch_verified"), \
                mock.patch.object(setup_env, "extract"):
            chosen = setup_env.setup_ngspice(CONFIG["setup"]["ngspice"])
        self.assertEqual(chosen, "local")
        self.assertIn(("make", "install"), built)


class OsdiPath(unittest.TestCase):
    def test_spaces_are_quoted(self):
        self.assertEqual(pdk.pre_osdi_command(Path("/a b/m.osdi")), "pre_osdi '/a b/m.osdi'")

    def test_unencodable_paths_are_refused(self):
        for name in ("it's", "a$b", "a{b}", "a  b", "a\tb"):
            with self.subTest(name=name), self.assertRaises(pdk.PdkConfigError):
                pdk.pre_osdi_command(Path("/x") / name / "m.osdi")


class LocalEdits(WithTempDir):
    def git(self, *args: str):
        subprocess.run(["git", "-C", str(self.tmp), "-c", "user.name=t",
                        "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
                        *args], check=True, capture_output=True)

    def test_modified_tracked_file_is_kept_and_reported(self):
        self.git("init", "-q")
        setup_env.refuse_local_edits(self.tmp)  # nothing checked out yet
        lib = self.tmp / "cap.lib"
        lib.write_text("pinned\n")
        self.git("add", "cap.lib")
        self.git("commit", "-q", "-m", "pin")
        (self.tmp / "m.osdi").write_text("untracked build output")
        setup_env.refuse_local_edits(self.tmp)
        lib.write_text("edited\n")
        with self.assertRaisesRegex(setup_env.SetupError, "cap.lib"):
            setup_env.setup_pdk({
                "pinned_commit": "0" * 40, "search_roots": [str(self.tmp)],
                "default_variant": "v", "sibling": "s",
                "setup": {"sparse_paths": [], "repository": "unused"}})
        self.assertEqual(lib.read_text(), "edited\n")


class Fetch(WithTempDir):
    def test_checksum_mismatch_leaves_nothing_behind(self):
        source = self.tmp / "payload"
        source.write_bytes(b"not what was pinned")
        dest = self.tmp / "out" / "file"
        with self.assertRaises(setup_env.SetupError):
            setup_env.fetch_verified(source.as_uri(), "0" * 64, dest)
        self.assertEqual(list(dest.parent.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
