import csv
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
import mismatch  # noqa: E402
import mismatch_report  # noqa: E402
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

    def test_every_required_column_is_checked_before_grading(self):
        with tempfile.TemporaryDirectory() as tmp:
            wave = Path(tmp) / "wave.txt"
            write_wave(wave, t_stop=1)
            names = wave.read_text().splitlines()[0].split()
            for missing in names:
                with self.subTest(missing=missing):
                    # Whole header and whole rows through t_stop, but one missing vector.
                    header = [n for n in names if n != missing]
                    wave.write_text(" ".join(header) + "\n" + " ".join(
                        "1.2e-6" if n == "time" else "0" for n in header) + "\n")
                    with self.assertRaises(analyze.IncompleteWaveform) as error:
                        analyze.analyze(wave, 1.2, 20.0, 1200.0)
                    self.assertIn(f"missing columns: {missing}", str(error.exception))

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
        unit = {"id": "u", "status": "pass", "deck_sha256": hashlib.sha256(b"deck").hexdigest(),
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

    def test_mismatch_refuses_a_dut_its_reference_did_not_verify(self):
        work, out = self.tmp / "batch", self.tmp / "out"
        reference = self.tmp / "ref" / "results.json"
        reference.parent.mkdir()
        reference.write_text(json.dumps({"netlist_sha256": {"chosen": "0" * 64}, "points": {}}))
        with mock.patch.object(mismatch, "REFERENCE", reference), \
                mock.patch.object(campaign.subprocess, "run") as klt, \
                self.assertRaisesRegex(SystemExit, "not the one ref verified"):
            mismatch.run(work, out, "commit")
        klt.assert_not_called()
        self.assertFalse(out.exists())

    def test_mismatch_batch_keeps_good_draws_and_diagnoses_bad_ones_in_csv(self):
        work, out = self.tmp / "batch", self.tmp / "out"
        point = deck.Point(mos="mos_ff_mismatch")
        draws = [(point, seed) for seed in (101, 102, 103)]

        def klt(command, **kwargs):
            self.assertEqual(command, ["klt", "sim", str(work / "grid-request.json"),
                                       "--backend", "batch", "--wait-for-capacity", "600",
                                       "-o", str(work / "grid"), "--format", "json"])
            request = json.loads((work / "grid-request.json").read_text())
            self.assertEqual(request["batch"]["job_ceiling_check"], "split")
            self.assertEqual(request["batch"]["max_units_per_job"], mismatch.MAX_UNITS_PER_JOB)
            units = []
            for (_, seed), spec in zip(draws, request["decks"], strict=True):
                unit = spec["id"]
                self.assertEqual(spec["outputs"], ["wave.txt"])
                path = work / spec["deck"]
                self.assertIn(f".option seed={seed}\n", path.read_text())
                if seed == 102:
                    units.append({"id": unit, "status": "timeout",
                                  "diagnostics": [{"message": "engine timed out"}]})
                    continue
                directory = work / "grid" / unit
                directory.mkdir(parents=True)
                (directory / "stdout.bin").write_text(
                    "".join(f"{v} = 0.002\n" for v in mismatch.PROBES.values()))
                (directory / "stderr.bin").write_bytes(b"")
                wave = directory / "wave.txt"
                write_undivided(wave)
                if seed == 101:
                    wave.write_text("time v(out)\n0 0\n1.2e-6 0\n")
                sha = deck.harness_pdk.sha256_file
                units.append({"id": unit, "status": "pass", "deck_sha256": sha(path),
                              "input_sha256": {n: sha(work / n) for n in spec["inputs"]},
                              "output_sha256": {"wave.txt": sha(wave)}})
            report = {"status": "error", "units": list(reversed(units)),
                      "environment": {"engine_version": "47"}}
            return SimpleNamespace(returncode=4, stdout=json.dumps(report), stderr="")

        with mock.patch.object(mismatch, "jobs", return_value=draws), \
                mock.patch.object(campaign.subprocess, "run", side_effect=klt), \
                mock.patch("builtins.print"), self.assertRaisesRegex(ValueError, "2 simulations failed"):
            mismatch.run(work, out, "commit")
        with (out / "draws.csv").open() as f:
            bad, timeout, good = csv.DictReader(f)
        self.assertEqual([r["seed"] for r in (bad, timeout, good)], ["101", "102", "103"])
        self.assertEqual([r["status"] for r in (bad, timeout, good)], ["failed", "failed", "settled"])
        self.assertIn("missing columns", bad["detail"])
        self.assertIn("engine timed out", timeout["detail"])
        self.assertEqual(good["mhil_delvto_v"], "0.002")
        self.assertEqual(json.loads((out / "inputs.json").read_text())["ngspice"], "47")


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

    def cap_record(self, spoil=None, rc=50.0, grid_netlist="0" * 64):
        """Write the capacitor record from a synthetic run: period = 12.5 ns of
        delay plus ``rc`` ns times the resistor corner and the MoM multiplier."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        here = Path(tmp.name)
        (here / "records").mkdir()
        grid = lambda f: {f"chosen_{deck.Point(solver=s).id}": {
            "clock_ok": True, "settled": True, "t_core_s": 1 / f, "f_out_hz": f}
            for s in campaign.SOLVERS}
        for name, f, netlist in ((cap_report.BASELINE, 16.08e6, "old"),
                                 (cap_report.MOM_GRID, 16.0e6, grid_netlist)):
            (here / "runs" / name).mkdir(parents=True)
            (here / "runs" / name / "results.json").write_text(json.dumps(
                {"netlist_sha256": {"chosen": netlist}, "points": grid(f)}))
        res = {"res_typ": 1.0, "res_bcs": 0.87, "res_wcs": 1.13}
        points = {}
        for p in campaign.natural_points():
            scale = p.cap_factor * (1 + p.cap_tc_ppm * 1e-6 * (p.temp - 25))
            period = (12.5 + rc * res[p.res] * scale) * 1e-9
            points[p.id] = {"clock_ok": True, "settled": True, "t_core_s": period,
                            "f_out_hz": 1 / period}
        if spoil:
            points[spoil.id]["settled"] = False
        run = SimpleNamespace(points=points, data={
            "run_id": "r", "git_commit": "abc1234", "netlist_sha256": "0" * 64,
            "inputs": {"pdk_commit": "pin"}, "convergence_bound": campaign.CONVERGENCE_BOUND,
            "cap_factors": campaign.CAP_FACTORS, "cap_tc_ppm": campaign.CAP_TC_PPM})
        with mock.patch.object(campaign, "HERE", here), mock.patch("builtins.print"):
            ok = cap_report.write(run)
        return ok, (here / "records" / "r-cap.md").read_text()

    def test_cap_record_states_centring_and_the_range_from_the_joint_extremes(self):
        ok, text = self.cap_record()
        self.assertTrue(ok)
        self.assertIn("measured 16.0000 MHz", text)
        self.assertIn("(pass against ±0.5%)", text)
        # slow extreme res_wcs x 1.25 needs 1/(1.13 x 1.25), fast res_bcs x 0.75 needs 1/(0.87 x 0.75)
        low, high = 1 / (1.13 * 1.25), 1 / (0.87 * 0.75)
        self.assertIn(f"{low:.3f} to {high:.3f} × the drawn", text)
        self.assertIn("| mos_ff | res_wcs | ", text)
        self.assertIn("| mos_tt | 125 | -100 | ", text)
        self.assertIn("Over 1 of the 1 supply", text)
        self.assertIn("between -0.498% and -0.498%", text)

    def test_cap_record_ignores_a_grid_of_another_netlist(self):
        ok, text = self.cap_record(grid_netlist="1" * 64)
        self.assertTrue(ok)
        self.assertNotIn("supply, temperature and MOS points", text)

    def test_cap_record_fails_off_centre_or_with_an_unverified_corner(self):
        ok, text = self.cap_record(rc=51.0)
        self.assertFalse(ok)
        self.assertIn("(FAIL against ±0.5%)", text)
        spoiled = deck.Point(mos="mos_ss", res="res_wcs", cap_factor=1.25, temp=25.0, solver="tight")
        ok, text = self.cap_record(spoil=spoiled)
        self.assertFalse(ok)
        self.assertIn("| mos_ss | res_wcs | 18.2232 | 14.4928 | unverified | unverified |", text)
        self.assertIn("Unverified: not every joint corner brackets 16 MHz", text)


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


class MismatchReportTests(unittest.TestCase):
    """The reporter against the #25 run, whose record was written by hand."""

    RUN = ROOT / "sim/rcosc-core/runs" / mismatch_report.PREVIOUS
    JOB = {"jobs": ["klt-sim-a", "klt-sim-b"], "status": "pass", "units": 538, "passed": 538,
           "client": "0.10.19", "provider": "aws-batch-fleet", "capacity_wait_s": 600.0,
           "retried": 1}

    def record(self, rows, inputs):
        reference = json.loads((self.RUN.parent / inputs["reference"] / "results.json").read_text())
        old_rows, old_inputs = mismatch_report.load(self.RUN)
        return mismatch_report.markdown(
            "run-id", mismatch_report.summarize(rows), inputs, deck.NETLIST.read_text(), reference,
            mismatch_report.summarize(old_rows), old_inputs, self.JOB)

    def test_tables_reproduce_the_earlier_record_from_its_measurements(self):
        rows, _ = mismatch_report.load(self.RUN)
        summary = mismatch_report.summarize(rows)
        earlier = (ROOT / "sim/rcosc-core/records" / f"{self.RUN.name}.md").read_text()
        tables = (mismatch_report.nominal_table(summary), mismatch_report.duty_table(summary),
                  mismatch_report.frequency_table(summary))
        self.assertEqual([len(t) for t in tables], [17, 9, 9])
        for line in (ln for table in tables for ln in table):
            self.assertIn(line + "\n", earlier)
        changes = mismatch_report.supply_changes(summary["nominal"])
        self.assertEqual((len(changes), f"{100 * max(changes):.2f}"), (15, "4.58"))
        self.assertEqual(f"{100 * summary['period_change']['mismatch']:.5f}", "0.00947")
        self.assertEqual((summary["pairs"], summary["solver_disagreements"]), (269, 0))

    def test_record_names_the_run_the_netlist_the_capacitor_and_the_fleet_jobs(self):
        rows, inputs = mismatch_report.load(self.RUN)
        text = self.record(rows, inputs)
        self.assertIn(f"SHA-256 `{inputs['sha256']['dut.spice']}`", text)
        self.assertIn("Timing capacitor: `XCTIM CAP VSS cap_cmomi w=15.13u l=24.36u", text)
        self.assertIn("**Nothing here is evidence about capacitor spread.**", text)
        self.assertIn("--wait-for-capacity 600`, client klt 0.10.19: 538 decks in 2 jobs, "
                      "`klt-sim-a`, `klt-sim-b`. 538 units passed; the report's status is "
                      "`pass`. Jobs the fleet first refused for capacity, which the client "
                      "launched in a later retry pass of the same run: 1.", text)
        self.assertIn("32 of 32 seeds read back the same shifts as in the earlier run", text)
        self.assertIn("None. All 538 transients are in `draws.csv` with status `settled`", text)

    def test_a_draw_that_did_not_settle_is_listed_and_left_out_of_the_tables(self):
        rows, inputs = mismatch_report.load(self.RUN)
        lost = next(r for r in rows if r["mismatch"] and r["solver"] == "base"
                    and r["point"] == ("mos_ff", 125.0, 1.32) and r["seed"] == 117)
        lost.update(status="failed", detail="klt unit status error", f_out_hz=None,
                    duty_min=None, duty_max=None, duty_mean=None, t_core_s=None)
        summary = mismatch_report.summarize(rows)
        self.assertEqual(len(summary["draws"]["mos_ff", 125.0, 1.32]), 31)
        self.assertEqual(summary["pairs"], 268)
        text = self.record(rows, inputs)
        self.assertIn("| `mos_ff` | 125 | 1.32 | 31 |", text)
        self.assertIn("223 of 224 mismatch draws oscillated and settled at the base setting, "
                      "and 268 of 269", text)
        self.assertIn("| `mos_ff_mismatch` | 125 | 1.32 | base | 117 | failed | "
                      "klt unit status error |", text)
        self.assertNotIn("None. All 538", text)

    def test_fleet_jobs_are_read_from_a_split_or_a_single_job_report(self):
        wait = {"requested_s": 600.0}
        job = {"job_id": "a", "client_klt_version": "1"}
        split = {"status": "pass", "unit_count": 4, "passed": 4, "environment": {"remote": {
            "provider": "p", "capacity_retry_passes": {"0": 1, "1": 0}, "shards": [
                {"job_id": "a", "capacity_wait": wait, "remote": job},
                {"job_id": "b", "capacity_wait": wait, "remote": {**job, "job_id": "b"}}]}}}
        single = {"status": "pass", "unit_count": 4, "passed": 4, "environment": {
            "remote": {"provider": "p", "capacity_wait": wait, **job}}}
        for report, jobs, retried in ((split, ["a", "b"], 1), (single, ["a"], 0)):
            got = mismatch_report.fleet(report)
            self.assertEqual((got["jobs"], got["capacity_wait_s"], got["provider"], got["client"],
                              got["retried"]), (jobs, 600.0, "p", "1", retried))
        # the shape of a committed single-job report
        committed = json.loads((ROOT / "sim/rcosc-core/runs/20270101-175535-ad47a00"
                                / "natural-report.json").read_text())
        self.assertEqual(mismatch_report.fleet(committed)["jobs"], ["klt-sim-60ff9f5df62c"])


class MismatchWriteTests(unittest.TestCase):
    """write() on scratch copies of the #52 run, as the command line calls it."""

    RUN = ROOT / "sim/rcosc-core/runs/20270101-221134-b5b2a98-mismatch"
    RECORD = ROOT / "sim/rcosc-core/records" / f"{RUN.name}.md"
    WORST = ("mos_ff", "125.0", "1.32")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.here = Path(tmp.name)
        (self.here / "records").mkdir()
        (self.here / "runs").mkdir()
        for run in self.RUN.parent.iterdir():
            if run != self.RUN:
                (self.here / "runs" / run.name).symlink_to(run)
        self.run_dir = self.here / "runs" / self.RUN.name
        shutil.copytree(self.RUN, self.run_dir)
        with (self.RUN / "draws.csv").open(newline="") as f:
            self.rows = list(csv.DictReader(f))
        # the netlist this run simulated, whatever the design is now
        netlist = self.RUN.parent / "20270101-175655-ad47a00-verify/netlists/dut.spice"
        for target, name, value in ((mismatch_report, "HERE", self.here),
                                    (deck, "NETLIST", netlist)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def select(self, section=None, point=None, solver=None, seed=None):
        return [r for r in self.rows if section in (None, r["mos_section"])
                and point in (None, (r["mos_section"].removesuffix("_mismatch"), r["temp_c"],
                                     r["vdd"]))
                and solver in (None, r["solver"]) and seed in (None, r["seed"])]

    def write(self, rows=None):
        rows = self.rows if rows is None else rows
        with (self.run_dir / "draws.csv").open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(self.rows[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        return mismatch_report.write(self.run_dir).read_text()

    def refuse(self, message, rows=None):
        with self.assertRaisesRegex(ValueError, message):
            self.write(rows)
        self.assertEqual(list((self.here / "records").iterdir()), [])

    def test_committed_record_is_reproduced_byte_for_byte(self):
        self.assertEqual(self.write(), self.RECORD.read_text())

    def test_first_example_draw_unsettled(self):
        [row] = self.select("mos_tt_mismatch", ("mos_tt", "125.0", "1.32"), "base", "101")
        row["status"] = "unsettled"
        text = self.write()
        committed = self.RECORD.read_text()
        example = committed[committed.index("MLIR were "):committed.index(" mV for seed 101")]
        self.assertIn(example, text)  # read from another settled transient of seed 101
        self.assertIn("| `mos_tt` | 125 | 1.32 | 31 |", text)
        self.assertIn("223 of 224 mismatch draws", text)
        self.assertIn("| `mos_tt_mismatch` | 125 | 1.32 | base | 101 | unsettled |", text)

    def test_unsettled_nominal_points(self):
        for point in (self.WORST, ("mos_tt", "27.0", "1.2")):
            for row in self.select(point[0], point, "base"):
                row["status"] = "unsettled"
        text = self.write()
        self.assertIn("43 of 45 points settled", text)
        self.assertIn("across the 13 (of 15) fully settled MOS/temperature pairs", text)
        self.assertIn("left out of every nominal figure here: 2.", text)
        self.assertIn("The delays at 27 °C and 1.20 V in `mos_tt` are not available.", text)
        self.assertIn("| `mos_ff` | 125 | 1.32 | not settled | ", text)

    def test_one_or_no_surviving_draw_at_a_point(self):
        for row in self.select("mos_ff_mismatch", self.WORST):
            if row["seed"] != "101":
                row["status"] = "unsettled"
        text = self.write()
        self.assertRegex(text, r"\| `mos_ff` \| 125 \| 1\.32 \| 1 \| .*one draw, SD not available")
        (self.here / "records" / self.RECORD.name).unlink()
        for row in self.select("mos_ff_mismatch", self.WORST):
            row["status"] = "unsettled"
        text = self.write()
        self.assertIn("| `mos_ff` | 125 | 1.32 | 0 | not available | not available | "
                      "not available | not available |", text)
        self.assertIn("No draw settled at the nominal worst point.", text)
        self.assertIn("64 of the 538 planned transients are left out", text)

    def test_no_surviving_draw_or_solver_pair(self):
        for row in self.rows:
            if row["mos_section"].endswith("_mismatch") or row["solver"] == "tight":
                row["status"] = "unsettled"
        text = self.write()
        self.assertIn("no seed has a consistent settled readback", text)
        self.assertIn("period change was not available on the nominal grid", text)
        self.assertNotIn("nan", text)

    def test_nothing_is_created_when_no_nominal_point_settled(self):
        for row in self.rows:
            row["status"] = "unsettled"
        self.refuse("no nominal point settled")

    def test_a_repeated_draw_is_refused(self):
        point = ("mos_fs", "125.0", "1.32")
        kept = [r for r in self.rows if r not in self.select("mos_fs_mismatch", point, seed="132")]
        copies = self.select("mos_fs_mismatch", point, seed="131")
        self.assertEqual(len(kept + copies), 538)
        self.refuse("repeated row", kept + copies)
        # the same copy under the missing seed's name is not that unit's result
        self.refuse("is not the result of fleet unit",
                    kept + [{**r, "seed": "132"} for r in copies])

    def test_an_unplanned_or_altered_row_is_refused(self):
        self.refuse("unplanned row", self.rows + [{**self.rows[-1], "seed": "133"}])
        self.rows[0]["wave_sha256"] = "0" * 64
        self.refuse("is not the result of fleet unit")

    def test_a_missing_pair_is_listed_and_stays_in_the_denominators(self):
        gone = self.select("mos_fs_mismatch", ("mos_fs", "125.0", "1.32"), seed="132")
        text = self.write([r for r in self.rows if r not in gone])
        self.assertIn("223 of 224 mismatch draws", text)
        self.assertIn("268 of 269 base and tight pairs", text)
        for solver in campaign.SOLVERS:
            self.assertIn(f"| `mos_fs_mismatch` | 125 | 1.32 | {solver} | 132 | missing | "
                          "no row in draws.csv; fleet unit status: pass |", text)

    def test_a_unit_absent_from_the_fleet_report_or_repeated_in_it_is_refused(self):
        path = self.run_dir / "grid-report.json"
        report = json.loads(path.read_text())
        last = report["units"].pop()
        path.write_text(json.dumps(report))
        self.refuse("is not the result of fleet unit " + last["id"])
        report["units"] += [last, last]
        path.write_text(json.dumps(report))
        self.refuse("repeated fleet unit " + last["id"])


class TruncatedDrawTests(unittest.TestCase):
    def draw(self, cut):
        with tempfile.TemporaryDirectory() as tmp:
            wave = Path(tmp) / "wave.txt"
            write_undivided(wave)
            wave.write_text(cut(wave.read_text()))
            return mismatch.measure(wave, deck.Point())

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
            with self.subTest(name), self.assertRaisesRegex(analyze.IncompleteWaveform, detail):
                self.draw(cut)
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
