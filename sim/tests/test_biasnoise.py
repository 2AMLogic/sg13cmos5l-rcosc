"""Bias-following noise sources and their analysis, without a PDK or simulator."""

import array
import hashlib
import json
import math
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))

from harness import biasbench, biasnoise as bn, noise  # noqa: E402

NETLIST = (SIM.parent / "design" / "rcosc.spice").read_text()


class Netlist(unittest.TestCase):
    def test_every_mosfet_and_resistor_gets_its_own_source(self):
        mos, res, caps = bn.parse(NETLIST)
        elements = [ln for ln in NETLIST.splitlines() if ln[:1] in ("X", "C")]
        self.assertEqual(len(mos) + len(res) + len(caps), len(elements))
        # the MoM timing capacitor is a subcircuit call, and gets no source
        self.assertEqual([ln.split()[0] for ln in caps if ln[:1] == "X"], ["XCTIM"])
        rg = {m.cls: 10.0 for m in mos}
        noisy = bn.noisy_netlist(NETLIST, {r.name: 1e4 for r in res}, rg, 27.0, 2e-11, 1.0, "f")
        self.assertEqual(sum(ln.startswith("Bim") for ln in noisy.splitlines()), len(mos))
        self.assertEqual(sum(ln.startswith("Brr") for ln in noisy.splitlines()), len(res))
        self.assertEqual(noisy.count("trrandom"), 2 * len(mos) + len(res))
        # every device's gate sits behind its own series source
        gates = {ln.split()[0]: ln.split()[2] for ln in noisy.splitlines() if ln[:1] == "X"}
        for i, m in enumerate(mos):
            self.assertEqual(gates[m.name], f"gnm{i}")
            self.assertIn(f"\nBgm{i} gnm{i} {m.g} v=", noisy)
        self.assertTrue(noisy.rstrip().endswith(".ends"))

    def test_an_element_with_no_noise_decision_is_refused(self):
        for line in ("R1 a b 10k", "Xc a b cap_cmomf w=1u l=1u", "Xr a b c rhigh w=1u l=1u"):
            with self.subTest(line), self.assertRaises(ValueError):
                bn.parse(line + "\n")

    def test_bias_follows_the_terminals_and_the_control_holds_it(self):
        n = bn.Mos("m", "d", "g", "s", "b", "sg13_lv_nmos", "w=1u l=1u")
        p = bn.Mos("m", "d", "g", "s", "b", "sg13_lv_pmos", "w=1u l=1u")
        self.assertIn("v(g)-min(v(d),v(s))", bn.bias_nodes(n, "0")[0])
        self.assertIn("max(v(d),v(s))-v(g)", bn.bias_nodes(p, "0")[0])
        frozen = bn.mos_source(n, "0", 1e-11, frozen=(0.6, 0.6, 0.0))
        self.assertEqual(frozen[:3], ["Vx0 x0 0 0.6", "Vy0 y0 0 0.6", "Vz0 z0 0 0.0"])
        self.assertFalse(any("v(g)" in ln for ln in frozen))

    def test_bias_extremes_are_a_tree_of_small_sources_with_the_same_value(self):
        import random
        import re
        for count in (1, 2, bn.EXCURSION_FAN_IN, bn.EXCURSION_FAN_IN + 1, 17, 61):
            tags = [f"m{i}" for i in range(count)]
            lines = bn.excursion_sources(tags)
            rng = random.Random(count)
            volts = {f"{a}{t}": rng.uniform(-0.5, 1.5) for a in "xyz" for t in tags}
            for line in lines:
                name, node, ref, expr = line.split(maxsplit=3)
                self.assertEqual((name, ref, expr[:2]), (f"Be{node}", "0", "v="))
                inputs = re.findall(r"v\((\w+)\)", expr)
                # a source of every device at once is what made a core unit slow
                self.assertLessEqual(len(inputs), bn.EXCURSION_FAN_IN)
                self.assertEqual(len(inputs), len(set(inputs)))
                self.assertNotIn(node, volts)  # defined once, and before it is read
                quoted = re.sub(r"v\((\w+)\)", r'v("\1")', expr[2:])
                volts[node] = eval(quoted, {"__builtins__": {}},  # noqa: S307 (generated)
                                   {"min": min, "max": max, "v": volts.__getitem__})
            for node, axis, func in bn.EXCURSION_NODES:
                with self.subTest(count=count, node=node):
                    expected = {"min": min, "max": max}[func](volts[f"{axis}{t}"] for t in tags)
                    self.assertEqual(volts[node], expected)
            # every device reaches its minimum and its maximum exactly once
            used = re.findall(r"v\(([xyz]m\d+)\)", "\n".join(lines))
            self.assertEqual(sorted(used), sorted(2 * [f"{a}{t}" for a in "xyz" for t in tags]))

    def test_white_only_source_has_no_flicker_term(self):
        m = bn.Mos("m", "d", "g", "0", "0", "sg13_lv_nmos", "w=1u l=1u")
        lines = bn.mos_source(m, "0", 1e-11, flicker=None)
        self.assertFalse(any("tabf" in ln or "nf0" in ln for ln in lines))


class Sources(unittest.TestCase):
    def test_flicker_is_grouped_and_reproducible_from_the_seed(self):
        a = bn.flicker_texts("f", 10, 1e-8, 1e-10, 5)
        self.assertEqual(list(a), ["f-0.txt", "f-1.txt"])
        self.assertEqual(len(a["f-0.txt"].splitlines()[0].split()), 1 + bn.FLICKER_GROUP)
        self.assertEqual(len(a["f-1.txt"].splitlines()[0].split()), 3)
        self.assertEqual(a, bn.flicker_texts("f", 10, 1e-8, 1e-10, 5))
        self.assertNotEqual(a, bn.flicker_texts("f", 10, 1e-8, 1e-10, 6))

    def test_flicker_table_cancels_the_interpolation_droop(self):
        dt = 1e-10
        freqs, asd = bn.flicker_table(dt, 1024)
        for f in (1e8, 2e9):
            droop = (math.sin(math.pi * f * dt) / (math.pi * f * dt)) ** 2
            self.assertAlmostEqual(noise.loglog_interp(freqs, asd, f) * droop * math.sqrt(f),
                                   1.0, places=3)

    def test_table_layout_is_x_fastest_then_y_then_z(self):
        text = bn.table_text("t", [0, 1], [0, 1], [0, 1],
                             lambda x, y, z: 100 * x + 10 * y + z).splitlines()
        self.assertEqual(text[1:4], ["2", "2", "2"])
        body = [float(v) for ln in text[7:] for v in ln.split()]
        self.assertEqual(body, [0, 100, 10, 110, 1, 101, 11, 111])


class GateResistance(unittest.TestCase):
    def test_refers_the_part_to_the_gate(self):
        kt4 = 4 * bn.BOLTZMANN * 300.15
        gain, rg = 1e-3, 100.0
        part = gain * math.sqrt(kt4 * rg)
        got = biasbench.gate_resistance("nmos", [1e8, 2 * gain, 2.0, part], 27.0)
        self.assertAlmostEqual(got, rg)

    def test_missing_or_non_positive_contribution_fails(self):
        for row in ([], [1e8, 1e-9, 1e-6], [1e8, 1e-9, 1e-6, 0.0],
                    [1e8, 1e-9, 1e-6, -1e-12], [1e8, 0.0, 1e-6, 1e-12],
                    [1e8, 1e-9, 1e-6, math.nan]):
            with self.subTest(row=row), self.assertRaises(biasbench.BenchError):
                biasbench.gate_resistance("nmos", row, 27.0)


class Records(unittest.TestCase):
    def test_archived_reports_reproduce_with_the_corrected_window_note(self):
        for stem, window, frequency in (("20261230-004951-dbe951f", "3.980", "152.59"),
                                        ("20261230-093529-ff273ab", "1.990", "305.18")):
            with self.subTest(stem=stem):
                path = biasbench.BENCH / "records" / f"{stem}.json"
                archived = path.with_suffix(".md").read_text().splitlines(keepends=True)
                record = json.loads(path.read_text())
                rendered = biasbench.markdown(record).splitlines(keepends=True)
                i = next(i for i, line in enumerate(archived) if line.startswith("- Each window is "))
                self.assertEqual(rendered[:i], archived[:i])
                self.assertEqual(rendered[i + 1:], archived[i + 1:])
                self.assertIn(f"transient stops at {record['plan']['core']['stop_s'] * 1e6:g} µs",
                              rendered[i])
                self.assertIn(f"{window} µs per seed on average", rendered[i])
                self.assertIn(f"{frequency} kHz", rendered[i])
                self.assertIn("0.61 cycles", rendered[i])

    def test_window_tracks_the_measured_periods_at_a_fixed_stop_time(self):
        record = archived()
        seeds = record["core"]["seeds"].values()
        for i, seed in enumerate(seeds):
            seed["periods"] = 16
            seed["mean_period_s"] = (50e-9, 75e-9)[i % 2]
        report = biasbench.markdown(record)
        self.assertIn("1.000 µs per seed on average", report)
        self.assertIn("0.15 cycles", report)


class CoreConditions(unittest.TestCase):
    """What a record says the core was simulated with, and what it replaces."""

    FULL = "20261230-093529-ff273ab"

    def test_record_names_the_pdk_timing_capacitor_and_counts_the_ideal_ones(self):
        caps = biasbench.capacitors(NETLIST)
        self.assertEqual([(c["name"], c["model"]) for c in caps["pdk"]],
                         [("XCTIM", "cap_cmomi")])
        self.assertIn("w=15.13u l=24.36u", caps["pdk"][0]["parameters"])
        self.assertEqual(caps["ideal"], sum(ln[:1] == "C" for ln in NETLIST.splitlines()))
        # the section and multiplier reported are the ones the deck is written with
        deck = biasbench.core_deck(archived()["plan"], set(), "dut.spice", 1, 2e-11, 1e-6)
        self.assertIn(f".lib models/cornerCAP.lib {caps['section']}\n", deck)
        self.assertIn(f".param cap_scale={caps['cap_scale']}\n", deck)
        record = archived()
        record["environment"]["capacitors"] = caps
        report = biasbench.markdown(record)
        self.assertNotIn("ideal capacitors as written", report)
        self.assertIn("`XCTIM` is a PDK `cap_cmomi` capacitor", report)
        self.assertIn("section `cap_typ` of `cornerCAP.lib` and `cap_scale` = 1. "
                      "It has no noise source. The other 7 capacitors are ideal", report)

    def test_a_netlist_of_ideal_capacitors_is_still_reported_as_one(self):
        record = archived()
        record["environment"]["capacitors"] = biasbench.capacitors("C1 a b 1p\nC2 b c 1p\n")
        self.assertIn("ideal capacitors as written in the netlist, 20 fF load",
                      biasbench.markdown(record))

    def test_superseded_estimate_is_cited_from_the_earlier_record(self):
        cited = biasbench.superseded(self.FULL, "Its timing capacitor was ideal.")
        old = json.loads((biasbench.BENCH / "records" / f"{self.FULL}.json").read_text())
        self.assertEqual(cited["netlist_sha256"], old["environment"]["netlist_sha256"])
        record = archived()
        self.assertNotIn("## Supersedes", biasbench.markdown(record))
        record["supersedes_core"] = cited
        report = biasbench.markdown(record)
        self.assertIn(f"## Supersedes\n\nThe core period-jitter estimate of record "
                      f"[{self.FULL}]({self.FULL}.md): 48.43 ps RMS (95 % interval 42.33 to "
                      f"53.84 ps), netlist SHA-256 `{old['environment']['netlist_sha256']}`. "
                      "Its timing capacitor was ideal. That record is unchanged", report)

    def test_only_a_full_record_can_be_superseded(self):
        for stem in ("20261230-074021-1c0d94d", "no-such-record"):  # checks only; absent
            with self.subTest(stem=stem), self.assertRaises(biasbench.BenchError):
                biasbench.superseded(stem, "why")

    def test_a_superseded_record_must_be_a_local_markdown_record(self):
        source = biasbench.BENCH / "records" / f"{self.FULL}.json"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(biasbench, "BENCH", Path(tmp)):
            (Path(tmp) / "records").mkdir()
            shutil.copy2(source, Path(tmp) / "records")
            for record_id in (self.FULL, str(source.with_suffix("")), f"../records/{self.FULL}"):
                with self.subTest(record_id=record_id), \
                        self.assertRaisesRegex(biasbench.BenchError, "no such record"):
                    biasbench.superseded(record_id, "why")

    def test_supersedes_needs_its_reason_and_a_full_run(self):
        for argv in (["--supersedes", self.FULL], ["--because", "why"],
                     ["--supersedes", self.FULL, "--because", "why", "--checks-only", "x"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit), \
                    mock.patch.object(biasbench, "run_bench") as run, \
                    mock.patch("sys.stderr"):
                biasbench.main(["--work", "unused", *argv])
            run.assert_not_called()


class FullRun(unittest.TestCase):
    """run_bench() with the simulator, the PDK and the fleet stubbed out."""

    FULL = CoreConditions.FULL

    def run_bench(self, inverter="pass", during_references=lambda netlist: None):
        """Exit code, record, its Markdown and the work directory of one run."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        bench, work, netlist = root / "bench", root / "work", root / "rcosc.spice"
        (bench / "records").mkdir(parents=True)
        (root / "keep").mkdir()
        work.mkdir()
        netlist.write_text(NETLIST)
        shutil.copy2(biasbench.BENCH / "bias_plan.json", bench)
        for suffix in (".json", ".md"):
            shutil.copy2(biasbench.BENCH / "records" / f"{self.FULL}{suffix}", bench / "records")
        good = ExitDecision().good()
        good["inverter"]["grade"] = inverter
        pdk = mock.Mock(path=root / "pdk", osdi_paths=[], version="v")
        pdk.osdi_problems.return_value = []
        pdk.provenance.return_value = good["environment"]["pdk"]
        (pdk.path / "libs.tech/ngspice/models").mkdir(parents=True)

        def tables(plan, work, classes):
            for c in classes:
                for kind in "wf":
                    (work / f"{c}.{kind}.table").write_text("")

        def references(plan, work):
            during_references(netlist)
            return {}

        stubs = {
            "BENCH": bench, "NETLIST": netlist,
            "find_pdk": lambda _: pdk, "ngspice_version": lambda: "47", "check": lambda *_: [],
            "_git": lambda *a: "" if a[0] == "status" else "abc1234",
            "make_tables": tables, "references": references,
            "gate_resistances": lambda plan, work, classes: dict.fromkeys(classes, 1.0),
            "known_reference": lambda *_: {}, "inverter_reference": lambda *_: 0.6,
            "resistances": lambda plan, work, text: {
                r.name: 1e3 for r in bn.parse(text)[1]},
            "submit": lambda *_: {}, "copy_evidence": lambda *_: None,
            "finalize_bundle": lambda _: None,
            "reserve_record_id": lambda *_, **__: ("new", root / "keep"),
            "analyse_core": lambda *_: good["core"],
            "analyse_known": lambda *_: good["known_answer"],
            "analyse_inverter": lambda *_: good["inverter"],
            "analyse_density": lambda *_: good["density"],
        }
        with mock.patch.multiple(biasbench, **stubs), mock.patch("builtins.print"), \
                mock.patch.object(bn, "flicker_texts", return_value={}):
            code = biasbench.main(["--work", str(work), "--supersedes", self.FULL,
                                   "--because", "Its timing capacitor was ideal."])
        records = bench / "records"
        return (code, json.loads((records / "new.json").read_text()),
                (records / "new.md").read_text(), work)

    def test_a_passing_run_supersedes_the_cited_estimate(self):
        code, record, report, _ = self.run_bench()
        self.assertEqual(code, 0)
        self.assertEqual(record["supersedes_core"]["record"], self.FULL)
        self.assertIn("## Supersedes\n", report)

    def test_a_failed_check_keeps_the_diagnostics_and_supersedes_nothing(self):
        code, record, report, _ = self.run_bench(inverter="fail")
        self.assertEqual(code, 1)
        self.assertNotIn("supersedes_core", record)
        self.assertEqual(record["supersession_withheld"]["record"], self.FULL)
        self.assertIn("rms_period_jitter_s", record["core"])
        self.assertNotIn("Supersedes", report)
        self.assertIn("## No replacement estimate\n", report)
        self.assertIn("it replaces nothing", report)

    def test_a_netlist_changed_during_the_run_does_not_reach_decks_or_record(self):
        ideal = "".join("CTIM CAP VSS 400f\n" if ln.startswith("XCTIM") else ln
                        for ln in NETLIST.splitlines(keepends=True))
        self.assertNotEqual(ideal, NETLIST)
        _, record, _, work = self.run_bench(during_references=lambda p: p.write_text(ideal))
        env = record["environment"]
        self.assertEqual(env["netlist_sha256"], hashlib.sha256(NETLIST.encode()).hexdigest())
        self.assertEqual([c["name"] for c in env["capacitors"]["pdk"]], ["XCTIM"])
        duts = list(work.glob("dut-*.spice"))
        self.assertTrue(duts)
        for dut in duts:
            self.assertIn("XCTIM CAP VSS cap_cmomi", dut.read_text())


class Analysis(unittest.TestCase):
    def test_seed_interval_pools_variances(self):
        out = noise.seed_interval([3.0, 4.0], 0.95)
        self.assertAlmostEqual(out["rms"], math.sqrt(12.5))
        self.assertEqual(out["interval"][0], 0.0)
        self.assertGreater(out["interval"][1], out["rms"])
        with self.assertRaises(ValueError):
            noise.seed_interval([1.0], 0.95)

    def test_one_crossing_per_cycle_or_nothing(self):
        time = [i * 0.1 for i in range(40)]
        ramp = [(t % 1.0) for t in time]
        offsets = biasbench.crossing_offsets(time, ramp, 0.55, 0.0, 1.0, 3)
        for value in offsets:
            self.assertAlmostEqual(value, 0.55)
        with self.assertRaises(biasbench.BenchError):
            biasbench.crossing_offsets(time, ramp, 2.0, 0.0, 1.0, 3)

    def test_binary_rawfile_is_read_by_column(self):
        head = (b"Title: t\nNo. Variables: 2\nNo. Points: 3\nVariables:\n"
                b"\t0\ttime\ttime\n\t1\tv(out)\tvoltage\nBinary:\n")
        data = array.array("d", [0, 10, 1, 11, 2, 12]).tobytes()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "out.raw"
            path.write_bytes(head + data)
            raw = biasbench.read_raw(path)
        self.assertEqual(list(raw["time"]), [0, 1, 2])
        self.assertEqual(list(raw["v(out)"]), [10, 11, 12])


def archived():
    record = biasbench.BENCH / "records" / "20261230-004951-dbe951f.json"
    return json.loads(record.read_text())


class ExitDecision(unittest.TestCase):
    """A required control that passes must fail the command."""

    def good(self):
        record = archived()
        d = record["plan"]["density"]
        for key, v in record["density"].items():
            matching = d["bias_points_v"][key.split(":")[1]] == d["stationary_bias_v"]
            for name, entry in v.items():
                entry["grade"] = "fail"
                if name == "nominal" or (name == "stationary" and matching):
                    entry["grade"] = "pass"
        return record

    def test_all_as_required(self):
        self.assertEqual(biasbench.exit_code(self.good()), 0)

    def test_every_required_control(self):
        for point, name in (("nmos:weak", "x0.8"), ("pmos:off", "x1.25"),
                            ("nmos:saturation", "stationary")):
            record = self.good()
            record["density"][point][name]["grade"] = "pass"
            self.assertEqual(biasbench.exit_code(record), 1, (point, name))
        for control in ("0.8", "1.25"):
            record = self.good()
            record["inverter"]["controls"][control] = "pass"
            self.assertEqual(biasbench.exit_code(record), 1, control)

    def test_nominal_must_pass(self):
        for grade in ("fail", "unresolved", "below_floor"):
            record = self.good()
            record["density"]["nmos:off"]["nominal"]["grade"] = grade
            self.assertEqual(biasbench.exit_code(record), 1, grade)


class Reuse(unittest.TestCase):
    PLAN = {"batch": {"deck_timeout_s": 1, "job_timeout_s": 1, "max_workers": 1}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        (self.work / "models").mkdir()
        (self.work / "models" / "r.lib").write_text("1k")
        for name in biasbench.OSDI:
            (self.work / f"{name}.osdi").write_text("o")

    def fake_klt(self, work, content, forged=None, job_id="klt-sim-a"):
        """``klt sim`` reporting the hashes of what is in ``work``; ``forged``
        overrides entries of the unit's report."""
        def digest(path):
            return hashlib.sha256(path.read_bytes()).hexdigest()

        def run(cmd, **kwargs):
            if "--submit-only" in cmd:
                launch = {"status": "submitted", "job_id": job_id}
                return subprocess.CompletedProcess(cmd, 0, json.dumps(launch), "")
            out = Path(cmd[cmd.index("-o") + 1]) / "u"
            out.mkdir(parents=True)
            (out / "out.raw").write_bytes(content)
            unit = {"id": "u", "deck_sha256": digest(work / "u.spice"),
                    "input_sha256": {f"{n}.osdi": digest(work / f"{n}.osdi")
                                     for n in biasbench.OSDI},
                    "include_sha256": {"models/r.lib": digest(work / "models" / "r.lib")},
                    "output_sha256": {"out.raw": hashlib.sha256(content).hexdigest()}}
            unit.update(forged or {})
            report = {"status": "pass", "units": [unit],
                      "environment": {"remote": {"job_id": job_id}}}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(report), "")
        return mock.patch.object(biasbench.subprocess, "run", side_effect=run)

    def test_a_changed_binary_or_library_is_submitted_again(self):
        work, units = self.work, {"u": (".lib models/r.lib typ", [])}
        for i, path in enumerate([None, work / "psp103.osdi", work / "models" / "r.lib"]):
            if path:
                path.write_text("changed")
            with self.fake_klt(work, b"%d" % i) as run:
                biasbench.submit(self.PLAN, work, "j", units)
                biasbench.submit(self.PLAN, work, "j", units)
            self.assertEqual(run.call_count, 2, path)  # one launch and one collection

    def test_collect_after_interruption_or_on_another_host(self):
        units = {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(self.work, b"A") as run:
            biasbench.submit(self.PLAN, self.work, "j", units, mode="submit")
        self.assertEqual(run.call_count, 1)
        self.assertIn("--submit-only", run.call_args.args[0])
        self.assertFalse((self.work / "j-result.json").exists())

        # Only the small job receipt survives, next to the regenerated inputs.
        with tempfile.TemporaryDirectory() as tmp:
            fresh = Path(tmp)
            shutil.copytree(self.work / "models", fresh / "models")
            for path in [*self.work.glob("*.osdi"), self.work / "j-job.json"]:
                shutil.copy2(path, fresh)
            with self.fake_klt(fresh, b"A") as run:
                report = biasbench.submit(self.PLAN, fresh, "j", units, mode="collect")
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.args[0][-2:], ["--attach", "klt-sim-a"])
            self.assertEqual(biasbench.job_id(report), "klt-sim-a")

    def test_collect_refuses_missing_or_stale_receipt_without_submitting(self):
        units = {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(self.work, b"A") as run:
            with self.assertRaises(biasbench.BenchError):
                biasbench.submit(self.PLAN, self.work, "j", units, mode="collect")
            run.assert_not_called()
            biasbench.submit(self.PLAN, self.work, "j", units, mode="submit")
            (self.work / "models" / "r.lib").write_text("2k")
            with self.assertRaises(biasbench.BenchError):
                biasbench.submit(self.PLAN, self.work, "j", units, mode="collect")
            self.assertEqual(run.call_count, 1)

    def test_full_run_can_collect_by_ids_from_the_launch_log(self):
        args = ["--work", str(self.work)]
        ids = {group: f"klt-sim-{i}" for i, group in enumerate(("checks", "others", "seeds", "extra"))}
        for group, job in ids.items():
            args.extend(["--attach", f"{group}={job}"])
        with mock.patch.object(biasbench, "run_bench", return_value=0) as run:
            self.assertEqual(biasbench.main(args), 0)
        options = run.call_args.args[0]
        self.assertEqual(options.attach, ids)
        self.assertEqual(options.mode, "collect")

    def test_collection_error_preserves_receipt_for_retry(self):
        units = {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(self.work, b"A", {"deck_sha256": "bad"}) as run:
            with self.assertRaisesRegex(biasbench.BenchError, "does not match"):
                biasbench.submit(self.PLAN, self.work, "j", units)
            self.assertEqual(run.call_count, 2)
        with self.fake_klt(self.work, b"A") as run:
            biasbench.submit(self.PLAN, self.work, "j", units)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.args[0][-2:], ["--attach", "klt-sim-a"])

    def test_attach_collects_the_named_job_and_still_checks_its_hashes(self):
        units = {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(self.work, b"A", {"deck_sha256": "0"}) as run:
            with self.assertRaisesRegex(biasbench.BenchError, "does not match"):
                biasbench.submit(self.PLAN, self.work, "j", units, "klt-sim-a")
        self.assertEqual(run.call_args.args[0], [
            "klt", "sim", str(self.work / "j-request.json"), "--backend", "batch",
            "-o", str(self.work / "j-candidate"), "--format", "json", "--attach", "klt-sim-a"])

    def test_attach_reuses_only_the_requested_job(self):
        work, units = self.work, {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(work, b"A") as run:
            biasbench.submit(self.PLAN, work, "j", units)
            biasbench.submit(self.PLAN, work, "j", units, attach="klt-sim-a")
        self.assertEqual(run.call_count, 2)
        self.assertEqual(run.call_args_list[0].args[0], [
            "klt", "sim", str(work / "j-request.json"), "--backend", "batch",
            "-o", str(work / "j"), "--format", "json", "--wait-for-capacity", "600",
            "--submit-only"])
        with self.fake_klt(work, b"B", job_id="klt-sim-b") as run:
            report = biasbench.submit(self.PLAN, work, "j", units, attach="klt-sim-b")
        self.assertEqual(run.call_count, 1)
        self.assertEqual(biasbench.job_id(report), "klt-sim-b")
        self.assertEqual((work / "j" / "u" / "out.raw").read_bytes(), b"B")

    def test_attach_requires_the_job_id_on_the_collected_report(self):
        units = {"u": (".lib models/r.lib typ", [])}
        for job_id in ("klt-sim-a", None):
            with self.subTest(job_id=job_id), self.fake_klt(self.work, b"A", job_id=job_id):
                with self.assertRaisesRegex(biasbench.BenchError, "expected job klt-sim-b"):
                    biasbench.submit(self.PLAN, self.work, "j", units, attach="klt-sim-b")
            self.assertFalse((self.work / "j-result.json").exists())

    def test_a_report_of_other_files_is_refused(self):
        units = {"u": (".lib models/r.lib typ", [])}
        for forged in ({"deck_sha256": "0"}, {"input_sha256": {}}, {"include_sha256": {}},
                       {"include_sha256": {"models/r.lib": "0"}}):
            with self.fake_klt(self.work, b"A", forged):
                with self.assertRaisesRegex(biasbench.BenchError, "does not match"):
                    biasbench.submit(self.PLAN, self.work, "j", units)

    def test_a_nested_library_missing_from_the_report_is_refused(self):
        models = self.work / "models"
        (models / "r.lib").write_text(".LIB typ\n .include nested.lib\n.ENDL\n")
        (models / "nested.lib").write_text("1k")
        units = {"u": (".lib models/r.lib typ", [])}
        self.assertEqual(biasbench.model_files(self.work, units["u"][0]),
                         {"models/r.lib", "models/nested.lib"})
        # the stand-in report carries the top library only
        with self.fake_klt(self.work, b"A"):
            with self.assertRaisesRegex(biasbench.BenchError, "nested.lib"):
                biasbench.submit(self.PLAN, self.work, "j", units)

    def test_archived_report_lists_every_library_the_walk_requires(self):
        bundle = biasbench.BENCH / "corners" / "20261230-004951-dbe951f"
        report = json.loads((bundle / "seeds-report.json").read_text())
        listed = {n for n in report["units"][0]["include_sha256"] if n.startswith("models/")}
        try:
            models = biasbench.find_pdk(SIM).path / "libs.tech" / "ngspice" / "models"
        except Exception as exc:  # no PDK on this machine
            self.skipTest(str(exc))
        (self.work / "pdk").mkdir()
        (self.work / "pdk" / "models").symlink_to(models)
        deck = (bundle / "on-7201.spice").read_text()
        self.assertEqual(biasbench.model_files(self.work / "pdk", deck), listed)

    def test_a_cache_hit_restores_the_deck_and_request(self):
        work, units = self.work, {"u": ("deck A", [])}
        with self.fake_klt(work, b"A"):
            biasbench.submit(self.PLAN, work, "j", units)
        request = (work / "j-request.json").read_text()
        (work / "u.spice").write_text("edited")
        (work / "j-request.json").unlink()
        with self.fake_klt(work, b"B") as run:
            biasbench.submit(self.PLAN, work, "j", units)
        self.assertEqual(run.call_count, 0)
        self.assertEqual((work / "u.spice").read_text(), "deck A")
        self.assertEqual((work / "j-request.json").read_text(), request)

    def test_an_incomplete_bundle_is_not_copied(self):
        (self.work / "here").write_text("x")
        keep = self.work / "keep"
        keep.mkdir()
        with self.assertRaisesRegex(biasbench.BenchError, "gone"):
            biasbench.copy_evidence({"here": self.work / "here",
                                     "gone": self.work / "gone"}, keep)
        self.assertEqual(list(keep.iterdir()), [])

    def test_leftover_units_are_neither_analysed_nor_kept(self):
        work, plan = self.work, archived()["plan"]
        for leftover in ("replay", "half", "off-half"):
            (work / "extra" / leftover).mkdir(parents=True)
            (work / "extra" / leftover / "out.raw").write_text("old")
            (work / f"{leftover}.spice").write_text("old")
        read = []

        def fake(plan, work, job, unit, periods):
            read.append((job, unit))
            return {"rms_period_jitter_s": 1.0, "rms_cycle_to_cycle_s": 1.0}

        with mock.patch.object(biasbench, "core_periods", side_effect=fake):
            out = biasbench.analyse_core(plan, work, {"off": "floor"})
        self.assertEqual([r for r in read if r[0] != "seeds"], [("floor", "off")])
        self.assertNotIn("replay", out)
        kept = biasbench.evidence_files(plan, work, {"seeds": {}}, {"off": "floor"})
        self.assertFalse({"replay.spice", "half.spice", "off-half.spice",
                          "extra-report.json"} & set(kept))
        self.assertEqual(kept["off.spice"], work / "floor" / "off" / "off.spice")

    def test_the_half_step_units_are_graded_over_the_short_window(self):
        plan, asked = archived()["plan"], {}

        def fake(plan, work, job, unit, periods):
            asked[unit] = periods
            return {"rms_period_jitter_s": 1.0, "rms_cycle_to_cycle_s": 1.0}

        with mock.patch.object(biasbench, "core_periods", side_effect=fake):
            biasbench.analyse_core(plan, self.work,
                                   {u: "extra" for u in ("off", "off-half", "half", "replay")})
        core = plan["core"]
        self.assertEqual(asked["off-half"], core["halved_step_periods"])
        self.assertEqual(asked["half"], core["halved_step_periods"])
        self.assertEqual(asked["off"], core["periods_per_seed"])

    def test_an_interrupted_resubmission_does_not_return_the_old_result(self):
        work = self.work
        a, b = {"u": ("deck A", [])}, {"u": ("deck B", [])}
        with self.fake_klt(work, b"A"):
            biasbench.submit(self.PLAN, work, "j", a)
        with mock.patch.object(biasbench.subprocess, "run", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                biasbench.submit(self.PLAN, work, "j", b)
        with self.fake_klt(work, b"B") as run:
            # no job ID was recorded, so the launch may have happened
            with self.assertRaisesRegex(biasbench.BenchError, "recorded no job ID"):
                biasbench.submit(self.PLAN, work, "j", b)
            run.assert_not_called()
            (work / "j-pending.json").unlink()
            biasbench.submit(self.PLAN, work, "j", b)
            biasbench.submit(self.PLAN, work, "j", b)
        self.assertEqual(run.call_count, 2)

    def test_a_failed_attach_keeps_the_verified_result(self):
        units = {"u": (".lib models/r.lib typ", [])}
        with self.fake_klt(self.work, b"A"):
            biasbench.submit(self.PLAN, self.work, "j", units)
        kept = [self.work / n for n in ("j-result.json", "j-report.json", "j-job.json",
                                        "j/u/out.raw")]
        before = [p.read_bytes() for p in kept]
        refused = subprocess.CompletedProcess([], 1, '{"error": "batch_unknown_job"}', "")
        with mock.patch.object(biasbench.subprocess, "run", return_value=refused):
            with self.assertRaisesRegex(biasbench.BenchError, "batch_unknown_job"):
                biasbench.submit(self.PLAN, self.work, "j", units, attach="klt-sim-b")
        with self.fake_klt(self.work, b"B", {"deck_sha256": "0"}, job_id="klt-sim-b"):
            with self.assertRaisesRegex(biasbench.BenchError, "does not match"):
                biasbench.submit(self.PLAN, self.work, "j", units, attach="klt-sim-b")
        self.assertEqual([p.read_bytes() for p in kept], before)
        with self.fake_klt(self.work, b"B") as run:
            report = biasbench.submit(self.PLAN, self.work, "j", units)
        run.assert_not_called()
        self.assertEqual(biasbench.job_id(report), "klt-sim-a")

    def test_a_recorded_launch_is_not_repeated_after_an_interruption(self):
        units = {"u": (".lib models/r.lib typ", [])}
        real = biasbench.publish

        def stop_at_receipt(path, value):
            if path.name == "j-job.json":
                raise KeyboardInterrupt
            real(path, value)

        for mode in ("submit", "collect"):
            with self.subTest(mode=mode), self.fake_klt(self.work, b"A") as run:
                for name in ("j-job.json", "j-result.json"):
                    (self.work / name).unlink(missing_ok=True)
                with mock.patch.object(biasbench, "publish", side_effect=stop_at_receipt):
                    with self.assertRaises(KeyboardInterrupt):
                        biasbench.submit(self.PLAN, self.work, "j", units, mode="submit")
                biasbench.submit(self.PLAN, self.work, "j", units, mode=mode)
                launches = [c for c in run.call_args_list if "--submit-only" in c.args[0]]
                self.assertEqual(len(launches), 1)
                receipt = biasbench.read_json(self.work / "j-job.json")
                self.assertEqual(receipt["job_id"], "klt-sim-a")

    def test_a_refused_launch_can_be_retried(self):
        units = {"u": ("deck A", [])}
        for name, stdout, stderr in (
            ("empty", "", "batch_no_capacity"),
            ("error", '{"status": "error", "error": "batch_no_capacity"}', ""),
        ):
            with self.subTest(name=name):
                refused = subprocess.CompletedProcess([], 1, stdout, stderr)
                with mock.patch.object(biasbench.subprocess, "run", return_value=refused):
                    with self.assertRaisesRegex(biasbench.BenchError, "batch_no_capacity"):
                        biasbench.submit(self.PLAN, self.work, name, units)
                with self.fake_klt(self.work, b"A") as run:
                    biasbench.submit(self.PLAN, self.work, name, units)
                self.assertEqual(run.call_count, 2)
                self.assertIn("--submit-only", run.call_args_list[0].args[0])

    def test_a_cache_hit_gives_no_receipt_to_a_request_the_job_never_ran(self):
        a, b = ("deck A", []), ("deck B", [])

        def both(cmd, **kwargs):
            if "--submit-only" in cmd:
                out = '{"status": "submitted", "job_id": "klt-sim-a"}'
                return subprocess.CompletedProcess(cmd, 0, out, "")
            units = []
            for name in ("a", "b"):
                out = Path(cmd[cmd.index("-o") + 1]) / name
                out.mkdir(parents=True)
                (out / "out.raw").write_text(name)
                units.append({
                    "id": name,
                    "deck_sha256": hashlib.sha256(f"deck {name.upper()}".encode()).hexdigest(),
                    "input_sha256": {f"{n}.osdi": hashlib.sha256(b"o").hexdigest()
                                     for n in biasbench.OSDI},
                    "output_sha256": {"out.raw": hashlib.sha256(name.encode()).hexdigest()}})
            report = {"status": "pass", "units": units,
                      "environment": {"remote": {"job_id": "klt-sim-a"}}}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(report), "")

        with mock.patch.object(biasbench.subprocess, "run", side_effect=both):
            biasbench.submit(self.PLAN, self.work, "j", {"a": a, "b": b})
        receipt = (self.work / "j-job.json").read_text()
        done = biasbench.read_json(self.work / "j-result.json")
        legacy = {k: v for k, v in done.items() if k != "fingerprint"}
        for label, units, saved in (("reordered", {"b": b, "a": a}, done),
                                    ("no fingerprint", {"a": a, "b": b}, legacy)):
            with self.subTest(label):
                (self.work / "j-job.json").unlink(missing_ok=True)
                biasbench.publish(self.work / "j-result.json", saved)
                with mock.patch.object(biasbench.subprocess, "run") as run:
                    biasbench.submit(self.PLAN, self.work, "j", units, mode="submit")
                run.assert_not_called()
                self.assertFalse((self.work / "j-job.json").exists())
        biasbench.publish(self.work / "j-result.json", done)
        with mock.patch.object(biasbench.subprocess, "run"):
            biasbench.submit(self.PLAN, self.work, "j", {"a": a, "b": b})
        self.assertEqual((self.work / "j-job.json").read_text(), receipt)

    def test_local_unit_follows_its_inputs_and_raw_file(self):
        work = self.work
        (work / "dut").write_text("400 fF")
        calls = []

        def fake(where, name, text):
            calls.append(text)
            (where / "out.raw").write_text((where / "dut").read_text())
            (where / f"{name}.log").write_text("log")

        with mock.patch.object(biasbench, "local", side_effect=fake):
            run = lambda: biasbench.local_unit(work, "extra", "off", "wrapper", ["dut"])
            run()
            (work / "extra" / "off" / "off.spice").write_text("edited")
            run()
            self.assertEqual(len(calls), 1)
            self.assertEqual((work / "extra" / "off" / "off.spice").read_text(), "wrapper")
            (work / "dut").write_text("410 fF")
            run()
            self.assertEqual(len(calls), 2)
            (work / "extra" / "off" / "out.raw").write_text("other")
            run()
            self.assertEqual(len(calls), 3)
            (work / "models" / "r.lib").write_text("3k")
            run()
            self.assertEqual(len(calls), 4)

    def test_tables_are_remade_when_an_input_changes(self):
        plan = archived()["plan"]
        plan["table"] = {"vgs": [0, 0.1, 0.1], "vds": [0, 0.1, 0.1], "vsb": [0, 0.1, 0.1]}
        classes = biasbench.classes_of(plan, "")
        calls = []

        def fake(work, name, text):
            calls.append(text)
            for cls in classes:
                for iz in range(len(bn.axis(plan["table"]["vsb"]))):
                    (work / f"{cls}.{iz}.dc").write_text("0 1 1\n" * 4)

        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(biasbench, "local", side_effect=fake):
            work = Path(tmp)
            (work / "models").mkdir()
            biasbench.make_tables(plan, work, classes)
            biasbench.make_tables(plan, work, classes)
            self.assertEqual(len(calls), 1)
            plan["point"]["temp_c"] = 85.0
            biasbench.make_tables(plan, work, classes)
            self.assertEqual(len(calls), 2)
            (work / "models" / "m.lib").write_text("changed")
            biasbench.make_tables(plan, work, classes)
            self.assertEqual(len(calls), 3)


class Excursion(unittest.TestCase):
    def test_a_bias_off_the_table_fails_the_run(self):
        plan = json.loads((biasbench.BENCH / "bias_plan.json").read_text())
        raw = {"time": [0.0, plan["core"]["settle_s"]]}
        for axis in "xyz":
            raw[f"v(xdut.{axis}min)"] = [-9.0, 0.0]
            raw[f"v(xdut.{axis}max)"] = [9.0, 0.5]
        self.assertEqual(biasbench.bias_range(plan, raw, "u")["vds"], [0.0, 0.5])
        raw["v(xdut.ymax)"] = [0.5, plan["table"]["vds"][1] + 0.01]
        with self.assertRaisesRegex(biasbench.BenchError, "vds"):
            biasbench.bias_range(plan, raw, "u")


if __name__ == "__main__":
    unittest.main()
