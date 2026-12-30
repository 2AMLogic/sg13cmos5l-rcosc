"""Log reuse, record resumption and tail grading. Needs no PDK and no simulator."""

import contextlib
import dataclasses
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim" / "trim-bank"))
sys.path.insert(0, str(ROOT / "design"))

import bank  # noqa: E402
import fleet  # noqa: E402
import trim_campaign  # noqa: E402
import trim_report  # noqa: E402

LOG = "CODE 0\nEND 0\n"


class ReuseTests(unittest.TestCase):
    def test_a_log_is_reused_only_for_the_deck_and_inputs_that_made_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "dut.spice").write_text("* netlist\n")
            (work / bank.core.INPUTS).write_text(json.dumps({"sha256": {"dut.spice": "x"}}))
            job = bank.Job("j", (0,))
            (work / "s" / "j").mkdir(parents=True)
            (work / "s" / "j" / "stdout.bin").write_text(LOG)
            (work / "s-identity.json").write_text(json.dumps({"j": fleet.identity(work, job)}))
            self.assertIsNotNone(trim_campaign.output_of(work, "s", job))
            changed = dataclasses.replace(job, reltol="1e-5")
            (work / "j.spice").write_text(bank.compose(changed))  # as fleet.submit does
            self.assertIsNone(trim_campaign.output_of(work, "s", changed))
            (work / "dut.spice").write_text("* another netlist\n")
            self.assertIsNone(trim_campaign.output_of(work, "s", job))


    def test_a_restored_log_survives_a_later_submission_of_other_decks(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            (work / "dut.spice").write_text("* netlist\n")
            (work / bank.core.INPUTS).write_text(json.dumps({"sha256": {"dut.spice": "x"}}))
            job = bank.Job("j", (0,))
            (work / "s" / "j").mkdir(parents=True)
            (work / "s" / "j" / "stdout.bin").write_text(LOG)
            (work / "s-identity.json").write_text(json.dumps({"other": {}}))
            archived = fleet.identity(work, job)
            with mock.patch.object(trim_campaign, "archived_identity", return_value=archived):
                self.assertIsNotNone(trim_campaign.output_of(work, "s", job))


class RecordTests(unittest.TestCase):
    def test_existing_records_are_reused_or_revised_never_rewritten(self):
        run = trim_report.Run.__new__(trim_report.Run)
        run.id = "r"
        run.d = {"git_commit": "a", "netlist_sha256": "0" * 64, "inputs": {"pdk_commit": "p"}}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(trim_report, "HERE", Path(tmp)):
            records = Path(tmp) / "records"
            self.assertTrue(run.record("x", "T", True, ["one"]))
            first = (records / "r-x.md").read_text()
            run.d["git_commit"] = "b"
            self.assertTrue(run.record("x", "T", True, ["one"]))
            self.assertEqual([p.name for p in records.iterdir()], ["r-x.md"])
            self.assertFalse(run.record("x", "T", False, ["two"]))
            self.assertFalse(run.record("x", "T", False, ["two"]))
            self.assertEqual(sorted(p.name for p in records.iterdir()), ["r-x-r2.md", "r-x.md"])
            self.assertEqual((records / "r-x.md").read_text(), first)
            self.assertIn("Supersedes: [`r-x`](r-x.md)", (records / "r-x-r2.md").read_text())

    def test_an_endpoint_without_a_frequency_is_a_failed_record(self):
        run = mock.Mock()
        run.d = {"bounds": {"step": 0.005, "min_periods": 8, "spread": 0.001, "drift": 0.0005}}
        run.codes.return_value = {0: {"f_hz": None, "faults": ["1 graded output edges"]}}
        run.record.side_effect = lambda name, title, ok, body: ok
        self.assertFalse(trim_report.sweep_record(run, "typ"))

    def test_a_failed_check_is_a_failing_exit_status(self):
        names = ("sweep_record", "coverage_record", "fault_records", "checks_record",
                 "switch_record", "duty_record")
        for failing, status in ((None, 0), ("checks_record", 1), ("duty_record", 1)):
            with mock.patch.multiple(trim_report, Run=mock.DEFAULT, **{
                    n: mock.Mock(return_value=n != failing) for n in names}), \
                    contextlib.redirect_stdout(io.StringIO()):
                trim_report.Run.return_value.d = {"bounds": {"duty": [0.48, 0.52]}}
                self.assertEqual(trim_report.main("x"), status)


class DutyScreenTests(unittest.TestCase):
    def test_every_legal_code_uses_the_spec_window_at_hot_fast(self):
        jobs = trim_campaign.duty_jobs()
        self.assertEqual([code for job in jobs for code in job.codes], list(range(384)))
        for job in jobs:
            self.assertEqual((job.mos, job.temp, job.vdd, job.rc), ("mos_ff", 125, 1.32, "typ"))
            self.assertEqual((job.from_ns, job.t_stop_ns), (5020.5, 10020.5))
            self.assertTrue(job.measure_duty)
        deck = bank.compose(jobs[0])
        self.assertIn("Cload out 0 20f", deck)
        self.assertIn("when v(out)=0.66 td=5020.5n fall=1", deck)
        # Near 10 µs the default meas output can round driver and output
        # crossings (~15 ps apart) onto the same printed timestamp.
        self.assertIn("set measureprec=12", deck)

    def test_report_includes_extrema_and_all_failure_kinds(self):
        run = mock.Mock()
        run.d = {"bounds": {"duty": [0.48, 0.52], "divide": 1, "duty_min_periods": 16}}
        good = {"f_hz": 16e6, "periods": 80, "duty_min": 0.49,
                "duty_max": 0.51, "cycles_outside": 0}
        codes = dict.fromkeys(range(384), good)
        run.codes.return_value = codes
        run.record.side_effect = lambda name, title, ok, body: (ok, "\n".join(body))
        self.assertTrue(trim_report.duty_record(run)[0])
        codes[42] = {**good, "duty_min": 0.475, "cycles_outside": 1}
        codes[68] = {"f_hz": None, "faults": ["gap between output rises"]}
        del codes[85]
        ok, body = trim_report.duty_record(run)
        self.assertFalse(ok)
        for expected in ("47.50000% at code 42", "range (1): [42]", "Unsettled codes (1): [68]",
                         "Missing codes (1): [85]", "Code 68: gap between output rises"):
            self.assertIn(expected, body)


class ChecksTests(unittest.TestCase):
    def record(self, f25: float, f125: float) -> tuple[bool, str]:
        freqs = {"long_25c_": {0: f25}, "long_125c_": {0: f125},
                 "sweep_typ_": {0: 16e6}, "base125_": {0: 16e6}}
        run = mock.Mock(id="r")
        run.d = {"bounds": {"convergence": 0.0005, "long": 0.0005},
                 "decoder": {"checked": 1, "expected": 1, "mismatches": []}}
        run.freqs.side_effect = lambda prefix: freqs.get(prefix, {0: 17e6, 383: 7e6}
                                                        if prefix.startswith(("end", "wire"))
                                                        else {})
        run.record.side_effect = lambda name, title, ok, body: (ok, "\n".join(body))
        return trim_report.checks_record(run)

    def test_the_calibration_window_is_graded_and_125c_is_reported_apart(self):
        ok, body = self.record(16e6, 15.9e6)
        self.assertTrue(ok)
        self.assertIn("**125 C window result: FAIL**", body)
        ok, body = self.record(15.9e6, 16e6)
        self.assertFalse(ok)
        self.assertIn("**125 C window result: pass**", body)

    def test_a_window_has_to_cross_the_target(self):
        self.assertTrue(trim_report.crosses({1: 16.1e6, 2: 15.9e6}))
        self.assertFalse(trim_report.crosses({1: 16.2e6, 2: 16.1e6}))


class TailTests(unittest.TestCase):
    def test_a_full_edge_list_does_not_hide_a_stopped_output(self):
        job = bank.Job("j", (0,), t_stop_ns=10000.0, from_ns=5000.0)
        out = [8405e-9 - (bank.MAX_OUT_EDGES - 1 - i) * 62.5e-9 for i in range(bank.MAX_OUT_EDGES)]
        edges = {"out": out, "drv": [t + k * 31.25e-9 for t in out for k in (0, 1)],
                 "idd": -1e-4, "tlast": 10000e-9, "nodes": {}}
        graded = bank.grade(edges, job)
        self.assertIsNone(graded["f_hz"])
        self.assertIn("edge list full", graded["faults"][0])


if __name__ == "__main__":
    unittest.main()
