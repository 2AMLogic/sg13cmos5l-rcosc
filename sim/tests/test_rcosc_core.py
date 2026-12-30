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
import cap_report  # noqa: E402
import campaign  # noqa: E402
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


class CapCampaignTests(unittest.TestCase):
    def test_calibration_cross_and_signed_temperature_sweeps(self):
        points = campaign.natural_points()
        self.assertEqual(len({p.id for p in points}), len(points))
        for solver in campaign.SOLVERS:
            at_cal = {(p.mos, p.res, p.cap_factor) for p in points
                      if p.temp == 25 and p.vdd == 1.2 and p.solver == solver}
            self.assertEqual(at_cal, {(m, r, k) for m in campaign.MOS for r in campaign.RES_CORNERS
                                      for k in (0.75, 1.0, 1.25)})
            for m in campaign.MOS:
                for t in (-40, 27, 125):
                    for v in campaign.SUPPLIES:
                        for tc in (-100, 100):
                            p = deck.Point(mos=m, temp=t, vdd=v, solver=solver, cap_tc_ppm=tc)
                            self.assertIn(p, points)
            self.assertIn(deck.Point(solver=solver), points)

    def test_held_bias_matches_tc_and_solver_at_nominal_supply(self):
        refs = {p.id: {"v_nb": i / 1000, "v_sg_pb": 0.5}
                for i, p in enumerate(campaign.natural_points()) if p.vdd == 1.2}
        held = campaign.held_points(refs)
        self.assertEqual(len(held), 36)
        self.assertEqual(len({p.id for p in held}), len(held))
        for p in held:
            ref = deck.Point(mos=p.mos, temp=p.temp, solver=p.solver, cap_tc_ppm=p.cap_tc_ppm)
            self.assertEqual(p.hold, (refs[ref.id]["v_nb"], 0.5))

    def test_spread_applies_only_to_the_physical_timing_device(self):
        text = deck.NETLIST.read_text()
        size = gen_rcosc.SIZING
        self.assertEqual([s for s in text.splitlines() if "cap_scale" in s], [
            f"XCTIM CAP VSS cap_cmomi w={size['ctim_w']:g}u l={size['ctim_l']:g}u "
            "mmin=1 mmax=4 feed=double "
            "subblock=0 m='cap_scale' mm_ok=1"])
        self.assertIn("CLAY_CAP CAP VSS 50f m=1", text)
        d = deck.compose(deck.Point(temp=125, cap_factor=0.75, cap_tc_ppm=-100))
        self.assertIn(".lib models/cornerCAP.lib cap_typ", d)
        self.assertIn(".param cap_k=0.75 cap_tc_ppm=-100 temp_c=125", d)
        self.assertIn("cap_scale='cap_k*(1+cap_tc_ppm*1e-6*(temp_c-25))'", d)

    def test_missing_threshold_crossing_keeps_frequency_and_marks_split_undefined(self):
        def metrics(mos, temp, vdd, solver, held=False):
            return {"t_core_s": 62e-9, "t_delay_s": None if vdd == 1.32 else 6e-9,
                    "t_ramp_s": 56e-9, "v_l": vdd / 3, "v_h": vdd * 2 / 3}

        parts = report.split(SimpleNamespace(get=metrics), "mos_ff", 125, "base")
        self.assertEqual(parts["total"], 0)
        self.assertIsNone(parts["delay"])
        self.assertIsNone(parts["residual"])

    def test_trim_interpolates_period_and_refuses_extrapolation(self):
        k = (0.75, 1.0, 1.25)
        freqs = [1 / ((12.5 + 45 * x) * 1e-9) for x in k]
        self.assertAlmostEqual(cap_report.trim_scale(k, freqs), 50 / 45)
        self.assertIsNone(cap_report.trim_scale(k, [10e6, 9e6, 8e6]))
        self.assertIsNone(cap_report.trim_scale(k, [18e6, 14e6, 17e6]))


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
