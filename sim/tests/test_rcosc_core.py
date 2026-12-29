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
import deck  # noqa: E402
import gen_rcosc  # noqa: E402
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

    def test_stopped_output_truncated_trace_and_missed_toggle_fail(self):
        for kw in ({"out_stop": 800}, {"t_stop": 800}, {"skip_toggle": 25}):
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
