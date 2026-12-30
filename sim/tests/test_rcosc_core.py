import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim" / "rcosc-core"))
sys.path.insert(0, str(ROOT / "design"))

import analyze  # noqa: E402
import campaign  # noqa: E402
import deck  # noqa: E402
import gen_rcosc  # noqa: E402
import mismatch  # noqa: E402
import probe  # noqa: E402
import report  # noqa: E402


class CrossingTests(unittest.TestCase):
    def test_direction_and_interpolation(self):
        t, y = [0, 1, 2, 3], [0.0, 1.0, 1.0, 0.0]
        self.assertEqual(analyze.crossings(t, y, 0.25, True), [0.25])
        self.assertEqual(analyze.crossings(t, y, 0.25, False), [2.75])


def write_wave(path, out_stop=None, t_stop=1200, skip_toggle=None, vh=0.8):
    """Synthetic 30 ns core: CAP triangle, DRV square, OUT divided by two."""
    names = ("time v(out) v(xdut.cap) v(xdut.drv) v(xdut.vh) v(xdut.vl) v(xdut.nb) "
             "v(xdut.pb) v(xdut.st) i(vdd)")
    rows = [names]
    for i in range(t_stop * 10 + 1):
        ns = i / 10
        n, phase = divmod(max(ns - 20.0, 0.0), 30.0)
        cap = 0.2 + 0.8 * (1 - abs(phase - 15) / 15)
        drv = 1.2 if ns > 20 and phase < 15 else 0.0
        edges = int(n) + (phase >= 0.5)
        if skip_toggle is not None and edges > skip_toggle:
            edges -= 1
        out = 1.2 if ns > 20 and edges % 2 else 0.0
        if out_stop is not None and ns >= out_stop:
            out = 0.0
        rows.append(f"{ns}e-9 {out} {cap} {drv} {vh} 0.4 0.5 0.7 0 -1e-4")
    path.write_text("\n".join(rows) + "\n")


class ClockTests(unittest.TestCase):
    def grade(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            wave = Path(tmp) / "wave.txt"
            write_wave(wave, **kw)
            return analyze.analyze(wave, 1.2, 20.0, 1200.0)

    def test_running_clock(self):
        r = self.grade()
        self.assertEqual(r["clock_faults"], [])
        self.assertAlmostEqual(r["f_out_hz"], 1 / 60e-9, delta=1e3)
        self.assertIsNotNone(r["startup_s"])

    def test_threshold_margin_uses_the_reference_at_the_same_sample(self):
        with tempfile.TemporaryDirectory() as tmp:
            wave = Path(tmp) / "wave.txt"
            write_wave(wave)
            rows = wave.read_text().splitlines()
            for i in range(1, len(rows)):
                fields = rows[i].split()
                cap = float(fields[2])
                fields[4:6] = [str(cap + 0.01), str(cap - 0.02)]
                rows[i] = " ".join(fields)
            wave.write_text("\n".join(rows) + "\n")
            r = analyze.analyze(wave, 1.2, 20.0, 1200.0)
            self.assertAlmostEqual(r["cap_minus_vh_max_v"], -0.01)
            self.assertAlmostEqual(r["cap_minus_vl_min_v"], 0.02)
            self.assertAlmostEqual(r["duty_mean"], 0.5)

    def test_trace_short_of_the_stop_time_is_not_graded(self):
        for t_stop in (10, 800):   # before EN rises; while running
            with self.subTest(t_stop=t_stop), self.assertRaisesRegex(
                    analyze.IncompleteWaveform, "before the 1200.0 ns stop time"):
                self.grade(t_stop=t_stop)

    def test_stopped_output_and_missed_toggle_fail(self):
        for kw in ({"out_stop": 800}, {"skip_toggle": 25}):
            with self.subTest(**kw):
                r = self.grade(**kw)
                self.assertFalse(r["clock_ok"])
                self.assertIsNone(r["startup_s"])

    def test_threshold_never_reached_leaves_delay_undefined(self):
        self.assertIsNotNone(self.grade()["delay_share"])
        r = self.grade(vh=1.1)     # CAP peaks at 1.0 V
        self.assertGreater(r["threshold_unreached_cycles"], 0)
        self.assertIsNone(r["delay_share"])
        self.assertAlmostEqual(r["f_out_hz"], 1 / 60e-9, delta=1e3)

    def test_failed_clock_fails_the_record(self):
        good, bad = self.grade(), self.grade(out_stop=800)
        run = report.Run.__new__(report.Run)
        run.data = {"convergence_bound": 0.0005}
        run.get = lambda mos, temp, vdd, solver, held: bad if solver == "tight" else good
        rows, ok = run.convergence([("mos_tt", 27.0, 1.2, False)])
        self.assertFalse(ok)
        self.assertIn("FAIL", rows[-1])


def write_undivided(path, out_stop=None, t_stop=1200, period=62.0, coincide=False):
    """Core with OUT = DRV. ``coincide``: a symmetric CAP triangle whose falling
    VL crossing lands on the sample where DRV rises."""
    names = ("time v(out) v(xdut.cap) v(xdut.drv) v(xdut.vh) v(xdut.vl) v(xdut.nb) "
             "v(xdut.pb) v(xdut.st) i(vdd)")
    rows = [names]
    for i in range(t_stop * 10 + 1):
        ns = i / 10
        k = i - 200
        steps = round(period * 10)
        phase = k % steps if k > 0 else 0
        x = phase / steps
        drv = 1.2 if k >= 0 and phase < steps // 2 else 0.0
        out = 0.0 if out_stop is not None and ns >= out_stop else drv
        tri = 1 - abs(1 - 2 * x)
        cap, vl = 0.2 + 0.8 * tri, 0.4
        if coincide:
            # CAP == VL == 0.5 exactly at phase 0, where DRV is halfway up
            vl = 0.5
            cap = 0.5 + 0.5 * tri - (0.1 if 0.05 < x < 0.15 else 0.0)
            if phase == 0 and k > 0:
                drv = out = 0.6
        rows.append(f"{ns}e-9 {out} {cap} {drv} 0.8 {vl} 0.5 0.7 0 -1e-4")
    path.write_text("\n".join(rows) + "\n")


class UndividedTests(unittest.TestCase):
    def grade(self, **kw):
        with tempfile.TemporaryDirectory() as tmp:
            wave = Path(tmp) / "wave.txt"
            write_undivided(wave, **kw)
            return analyze.analyze(wave, 1.2, 20.0, 1200.0, divide=1)

    def test_one_missed_cycle_at_the_end_fails(self):
        self.assertEqual(self.grade()["clock_faults"], [])
        # last rise 1103.95 ns, last fall 1134.95 ns; 1165.95 ns is missing
        r = self.grade(out_stop=1150)
        self.assertFalse(r["clock_ok"])
        self.assertIsNone(r["startup_s"])

    def test_crossing_on_the_driver_edge_in_the_last_cycle(self):
        # the run ends just after the last driver edge: no later edge to borrow
        r = self.grade(coincide=True, t_stop=1200)
        self.assertEqual(r["threshold_unreached_cycles"], 0)
        self.assertAlmostEqual(r["t_prop_l_s"], 0.0, delta=1e-12)


class ReuseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        names = ["dut_a.spice", "models/a.lib", *(f"{n}.osdi" for n in deck.OSDI)]
        (self.work / "models").mkdir()
        (self.work / "s" / "u").mkdir(parents=True)
        for name in [*names, "s/u/wave.txt"]:
            (self.work / name).write_text(name)
        sha = lambda name: deck.harness_pdk.sha256_file(self.work / name)
        unit = {"id": "u", "deck_sha256": hashlib.sha256(b"deck").hexdigest(),
                "input_sha256": {n: sha(n) for n in names if n != "models/a.lib"},
                "include_sha256": {"models/a.lib": sha("models/a.lib")},
                "output_sha256": {"wave.txt": sha("s/u/wave.txt")}}
        (self.work / "s-report.json").write_text(json.dumps({"status": "pass", "units": [unit]}))

    def problems(self, text="deck"):
        return campaign.reuse_problems(self.work, "s", {"u": text}, ("dut_a.spice",))

    def test_reuse_is_bound_to_deck_inputs_and_waveform(self):
        self.assertEqual(self.problems(), [])
        self.assertIn("deck", self.problems("other")[0])
        for name in ("dut_a.spice", "models/a.lib", "s/u/wave.txt"):
            with self.subTest(name):
                before = (self.work / name).read_text()
                (self.work / name).write_text("changed")
                self.assertIn(Path(name).name, self.problems()[0])
                (self.work / name).write_text(before)


class RegradeTests(unittest.TestCase):
    def test_dut_is_checked_against_the_run_not_todays_netlist(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            work = root / ".cache" / "rcosc-runs" / "old"
            (work / "models").mkdir(parents=True)
            (work / "dut.spice").write_text("the netlist that run simulated")
            was = deck.harness_pdk.sha256_file(work / "dut.spice")
            (root / "runs" / "old").mkdir(parents=True)
            (root / "runs" / "old" / "results.json").write_text(
                json.dumps({"netlist_sha256": was, "points": {}}))
            today = {"pdk_commit": "pin", "sha256": {"dut.spice": "0" * 64}}
            with mock.patch.object(deck, "ROOT", root), mock.patch.object(campaign, "HERE", root), \
                    mock.patch.object(deck, "checked_pdk"), \
                    mock.patch.object(deck, "manifest", side_effect=lambda pdk: json.loads(json.dumps(today))), \
                    mock.patch.object(campaign.subprocess, "run",
                                      return_value=SimpleNamespace(stdout="abc\n")), \
                    mock.patch("builtins.print"):
                campaign.regrade("old")
                out = json.loads((root / "runs" / "old-regrade" / "results.json").read_text())
                self.assertEqual(out["inputs"]["sha256"]["dut.spice"], was)
                (work / "dut.spice").write_text("edited since")
                with self.assertRaisesRegex(SystemExit, "dut.spice"):
                    campaign.regrade("old")


class InputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        ngspice = self.tmp / "pdk" / "libs.tech" / "ngspice"
        (ngspice / "models").mkdir(parents=True)
        (ngspice / "osdi").mkdir()
        (ngspice / "models" / "a.lib").write_text("model")
        for name in deck.OSDI:
            (ngspice / "osdi" / f"{name}.osdi").write_text(name)
        self.pdk = SimpleNamespace(path=self.tmp / "pdk", version="pin", osdi_problems=lambda: [])
        for target, value in ((deck.harness_pdk, ("find_pdk", lambda: self.pdk)),
                              (deck.toolchain, ("load_pins", lambda: {"pdk_version": "pin"}))):
            patcher = mock.patch.object(target, *value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.work = self.tmp / "work"
        self.work.mkdir()

    def test_staged_inputs_are_bound_to_the_run(self):
        deck.stage(self.work)
        deck.verify_staged(self.work)
        (self.work / "psp103.osdi").write_text("other")
        with self.assertRaisesRegex(SystemExit, "psp103.osdi"):
            deck.verify_staged(self.work)

    def test_wrong_revision_or_missing_manifest_is_refused(self):
        for attribute, value in (("version", "other"), ("osdi_problems", lambda: ["no BUILD.json"])):
            with self.subTest(attribute), mock.patch.object(self.pdk, attribute, value):
                with self.assertRaisesRegex(SystemExit, "unverified"):
                    deck.stage(self.work)


class ProbeTests(unittest.TestCase):
    def test_failed_simulation_never_reads_an_earlier_waveform(self):
        with tempfile.TemporaryDirectory() as tmp:
            used = []

            def simulate(*args, cwd, **kw):
                used.append(cwd)
                if len(used) == 1:
                    write_wave(cwd / "wave.txt")
                    return SimpleNamespace(returncode=0, stdout="", stderr="")
                return SimpleNamespace(returncode=42, stdout="", stderr="")

            with mock.patch.object(deck, "ROOT", Path(tmp)), mock.patch.object(deck, "stage"), \
                    mock.patch.object(probe.subprocess, "run", simulate), \
                    mock.patch("builtins.print"):
                probe.main(["mos_tt", "27", "1.2"])
                with self.assertRaisesRegex(SystemExit, "exit 42"):
                    probe.main(["mos_tt", "27", "1.2"])
            self.assertNotEqual(used[0], used[1])


class MismatchTests(unittest.TestCase):
    def test_nonzero_shifts_must_repeat_within_a_seed_and_change_across_seeds(self):
        def draw(seed, shift):
            return {"status": "settled", "mos_section": "mos_ff_mismatch", "seed": seed,
                    **{f"{d}_delvto_v": shift for d in mismatch.PAIRS}}

        with mock.patch.object(mismatch, "SEEDS", range(1, 3)):
            mismatch.check_draws([draw(1, 0.001), draw(1, 0.001), draw(2, 0.002)])
            with self.assertRaisesRegex(ValueError, "changed within seed"):
                mismatch.check_draws([draw(1, 0.001), draw(1, 0.002), draw(2, 0.002)])
            with self.assertRaisesRegex(ValueError, "distinct"):
                mismatch.check_draws([draw(1, 0.001), draw(2, 0.001)])


class TruncatedDrawTests(unittest.TestCase):
    def draw(self, cut):
        """mismatch.simulate on a successful ngspice whose wave.txt is ``cut`` short."""
        def ngspice(*args, cwd, **kw):
            write_undivided(cwd / "wave.txt")
            (cwd / "wave.txt").write_text(cut((cwd / "wave.txt").read_text()))
            log = "".join(f"{v} = 0\n" for v in mismatch.PROBES.values())
            return SimpleNamespace(returncode=0, stdout=log, stderr="")

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(mismatch.subprocess, "run", ngspice):
            return mismatch.simulate(Path(tmp), "ngspice", (deck.Point(), None))

    def test_partial_waveform_is_a_failed_measurement_not_a_circuit_result(self):
        row_end = lambda text, ns: text.index("\n", text.index(f"\n{ns}e-9 ") + 1)
        cuts = {
            "complete rows, before EN": (lambda s: s[:row_end(s, 10.0) + 1], "trace ends at 10.0 ns"),
            "timestamp only": (lambda s: s[:s.index("\n600.0e-9 ") + len("\n600.0e-9")], "cut short"),
            "inside the last number": (lambda s: s[:-3], "cut short"),
            "header only": (lambda s: s[:s.index("\n") + 1], "no samples"),
            "empty file": (lambda s: "", "no complete header"),
        }
        for name, (cut, detail) in cuts.items():
            with self.subTest(name):
                row = self.draw(cut)
                self.assertEqual(row["status"], "failed")
                self.assertIn(detail, row["detail"])
        self.assertEqual(self.draw(lambda s: s)["status"], "settled")


class SchematicTests(unittest.TestCase):
    def test_committed_schematic_matches_generator(self):
        self.assertEqual((ROOT / "design" / "rcosc.sch").read_text(),
                         gen_rcosc.build(gen_rcosc.SIZING))

    @unittest.skipUnless(shutil.which("klt") and shutil.which("xschem")
                         and (ROOT / "pdks/ihp-open-pdk/ihp-sg13cmos5l/libs.tech/xschem").is_dir(),
                         "needs klt, xschem and the pinned PDK (python3 sim/setup_env.py)")
    def test_committed_netlist_is_fresh(self):
        result = subprocess.run([str(ROOT / "design" / "netlist.sh"), "--check"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
