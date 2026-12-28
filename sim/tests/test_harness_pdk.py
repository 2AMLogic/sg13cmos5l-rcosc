"""Harness wiring for SG13CMOS5L. Needs no PDK and no simulator."""

import json
import re
import sys
import tempfile
import unittest
from pathlib import Path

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
            self.assertEqual(corner.sections, (f"mos_{name}", "res_typ", "cap_typ"))


class Deck(WithTempDir):
    def test_each_family_from_its_own_file_and_osdi_inside_control(self):
        tb = testbench.load(SIM / "rc-inverter-smoke")
        deck = runner.compose_deck(
            tb, fake_install(self.tmp), corners.PvtPoint(corners.CORNERS["ss"], 27, 1.2))
        for lib, section in (("mos.lib", "mos_ss"), ("res.lib", "res_typ"),
                             ("cap.lib", "cap_typ")):
            self.assertRegex(deck, rf'\.lib "[^"]*{re.escape(lib)}" {section}\n')
        control = deck.split(".control")[1].split(".endc")[0]
        self.assertIn(f"pre_osdi {self.tmp / 'v' / 'osdi' / 'm.osdi'}", control)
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
