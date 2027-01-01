"""Log reuse, record resumption and tail grading. Needs no PDK and no simulator."""

import contextlib
import dataclasses
import hashlib
import io
import json
import subprocess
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


class CollectionTests(unittest.TestCase):
    jobs = [bank.Job("a", (0,)), bank.Job("b", (0, 1))]
    complete = LOG + "CODE 1\ntlast = 1.7e-6\nEND 1\n"

    @contextlib.contextmanager
    def submissions(self, *rounds):
        """Stage a run and have KLT return the specified logs for each request."""
        responses = iter(rounds)

        def run(command, **kwargs):
            decks = json.loads(Path(command[2]).read_text())["decks"]
            output = Path(command[command.index("-o") + 1])
            logs = next(responses)
            self.assertCountEqual([deck["id"] for deck in decks], logs)
            for name, log in logs.items():
                if log is not None:
                    (output / name).mkdir(parents=True)
                    (output / name / "stdout.bin").write_text(log)
            return subprocess.CompletedProcess(command, 0, stdout='{"status":"pass"}', stderr="")

        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fleet.subprocess, "run", run):
            work = Path(tmp)
            (work / "dut.spice").write_text("* netlist\n")
            (work / bank.core.INPUTS).write_text(json.dumps({"sha256": {"dut.spice": "x"}}))
            yield work
            self.assertEqual(list(responses), [])

    def test_successful_submission_leaves_parsing_to_the_collector(self):
        with self.submissions({"a": LOG}) as work, mock.patch.object(bank, "parse") as parse:
            self.assertIsNone(fleet.submit(work, "s", [self.jobs[0]]))
            parse.assert_not_called()

    def test_incomplete_and_absent_logs_retry_only_the_unfinished_deck(self):
        with self.submissions({"a": LOG, "b": self.complete}) as work:
            fresh = trim_campaign.collect(work, "s", self.jobs)
        for job, log in zip(self.jobs, (LOG, self.complete)):
            point = fresh[job.id]
            deck_hash = hashlib.sha256(bank.compose(job).encode()).hexdigest()
            grades = {code: bank.grade(edges, job) for code, edges in bank.parse(log).items()}
            self.assertEqual(point["log"], f"s/{job.id}/stdout.bin")
            self.assertEqual(point["deck_sha256"], deck_hash)
            self.assertEqual(point["stdout_sha256"], hashlib.sha256(log.encode()).hexdigest())
            self.assertEqual(point["codes"], grades)

        for unfinished in ([{"a": LOG, "b": LOG + "CODE 1\n"}],
                           [{"a": LOG, "b": None}],
                           [{"a": LOG, "b": None}, {"b": None}]):
            with self.subTest(unfinished=unfinished), self.submissions(
                    *unfinished, {"b": self.complete}) as work:
                points = trim_campaign.collect(work, "s", self.jobs)
                path = f"s-r{len(unfinished)}/b/stdout.bin"
                self.assertEqual(points, {**fresh, "b": {**fresh["b"], "log": path}})

    def test_complete_resume_grades_and_hashes_the_accepted_bytes(self):
        a, b = self.jobs
        with self.submissions({"b": self.complete}, {"a": LOG}) as work:
            fleet.submit(work, "s", [b])
            fleet.submit(work, "s-r1", [a])
            # Restore the primary log for a, which the latest stage identity omits.
            log = work / "s/a/stdout.bin"
            log.parent.mkdir()
            original = b"CODE 0\r\ntlast = 1.7e-6\rEND 0\r\n"
            log.write_bytes(original)
            stdout = log.read_text()
            digest = hashlib.sha256(original).hexdigest()
            archived = fleet.identity(work, a)
            parse = bank.parse

            def parse_then_replace(text):
                parsed = parse(text)
                if text == stdout:
                    log.write_text(LOG)
                return parsed

            with mock.patch.object(trim_campaign, "archived_identity", return_value=archived) as lookup, \
                    mock.patch.object(bank, "parse", side_effect=parse_then_replace) as parser, \
                    mock.patch.object(fleet, "identity", wraps=fleet.identity) as identity:
                points = trim_campaign.collect(work, "s", self.jobs)

            self.assertEqual(points["a"], {
                "job": dataclasses.asdict(a), "codes": {0: bank.grade(parse(stdout)[0], a)},
                "deck_sha256": archived["deck_sha256"], "stdout_sha256": digest,
                "log": "s/a/stdout.bin",
            })
            lookup.assert_called_once_with(work.name, a, digest)
            self.assertCountEqual(parser.call_args_list, [mock.call(stdout), mock.call(self.complete)])
            self.assertCountEqual(identity.call_args_list, [mock.call(work, a), mock.call(work, b)])

    def test_persistently_absent_log_fails_after_three_submissions(self):
        with self.submissions({"a": LOG, "b": None}, {"b": None}, {"b": None}) as work:
            with self.assertRaisesRegex(SystemExit, r"no complete output.*\['b'\]"):
                trim_campaign.collect(work, "s", self.jobs)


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
                 "switch_record")
        for failing, status in ((None, 0), ("checks_record", 1)):
            with mock.patch.multiple(trim_report, Run=mock.DEFAULT, **{
                    n: mock.Mock(return_value=n != failing) for n in names}), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(trim_report.main("x"), status)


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
