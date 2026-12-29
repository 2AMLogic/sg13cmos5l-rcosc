"""Qualification, append-only records, and invocation isolation without a PDK."""

import json
import math
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from threading import Barrier
from unittest.mock import Mock, patch

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))

from harness import noise, noisebench  # noqa: E402

RECORD = noisebench.BENCH / "records" / "20261228-212934-09daacd.json"


class Controls(unittest.TestCase):
    def test_invalid_controls_stop_before_simulation_or_record_reservation(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(noisebench, "BENCH", Path(tmp)),
            patch.object(noisebench, "find_pdk") as find_pdk,
        ):
            plan_path = Path(tmp) / "plan.json"
            for scales in ([], [0], [1], [0.8, 0.8], [0.8, 1], [-1], [False], ["0.8"],
                           [math.inf], [math.nan]):
                with self.subTest(scales=scales), redirect_stderr(StringIO()) as err:
                    validation = {"control_amplitude_scales": scales}
                    plan_path.write_text(json.dumps({"validation": validation}))
                    self.assertEqual(noisebench.main([]), 3)
                    self.assertIn("control", err.getvalue())
                    find_pdk.assert_not_called()
                    self.assertEqual(list(Path(tmp).iterdir()), [plan_path])

    def test_nearby_scales_have_distinct_run_names(self):
        controls = noisebench.control_scales({"control_amplitude_scales": [1.0000001, 1.0000002]})
        self.assertEqual(controls, {"1.0000001": 1.0000001, "1.0000002": 1.0000002})


class Records(unittest.TestCase):
    def test_archived_markdown_reproduces_and_a_narrow_band_reports_its_range(self):
        record = json.loads(RECORD.read_text())
        self.assertEqual(noisebench.markdown(record), RECORD.with_suffix(".md").read_text())
        runs = record["validation"]["runs"]
        del runs["lf"]
        runs["hf"]["scales"]["1"]["bands"] = [
            {**runs["hf"]["scales"]["1"]["bands"][0], "band_hz": [760_000, 770_000]}]
        self.assertIn("covers only 760 kHz to 770 kHz", noisebench.markdown(record))

    def test_unbounded_band_measurements_round_trip(self):
        n, dt = 32, 1 / 32
        tone = [math.sqrt(2) * math.sin(2 * math.pi * i / n) for i in range(n)]
        for trace, band, grade in ((tone, [1, 1], "unresolved"), ([1.] * n, [1, 15], "fail")):
            with self.subTest(grade=grade), tempfile.TemporaryDirectory() as tmp:
                ratio = noise.band_ratio(trace, dt, [1, 15], [1, 1], band, 2.576)
                measured = noisebench.graded_band(ratio, 1.0)
                self.assertEqual(measured["grade"], grade)
                record = json.loads(RECORD.read_text())
                validation = record["validation"]
                validation["runs"]["hf"]["scales"]["1"] = {"bands": [measured], "grade": grade}
                validation["grade"] = grade
                records = Path(tmp)
                noisebench.write_record(records, record)
                saved = json.loads((records / RECORD.name).read_text())
                saved_band = saved["validation"]["runs"]["hf"]["scales"]["1"]["bands"][0]
                if grade == "unresolved":
                    self.assertIsInstance(saved_band["interval_db"][0], float)
                    self.assertEqual(saved_band["interval_db"][1], "+inf")
                else:
                    self.assertEqual(saved_band["error_db"], "-inf")
                    self.assertEqual(saved_band["interval_db"], ["-inf", "-inf"])
                md = (records / RECORD.with_suffix(".md").name).read_text()
                self.assertIn(f"to {saved_band['interval_db'][1]} | {grade} |", md)
                self.assertEqual(md, noisebench.markdown(saved))

    def test_failed_render_publishes_neither_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            for record, error in [({"id": "bad", "number": math.nan}, ValueError),
                                  ({"id": "bad"}, KeyError)]:
                with self.subTest(error=error), self.assertRaises(error):
                    noisebench.write_record(Path(tmp), record)
                self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_existing_record_file_is_preserved(self):
        record = json.loads(RECORD.read_text())
        for suffix in (".json", ".md"):
            with self.subTest(suffix=suffix), tempfile.TemporaryDirectory() as tmp:
                existing = Path(tmp) / RECORD.with_suffix(suffix).name
                existing.write_text("previous record")
                with self.assertRaises(FileExistsError):
                    noisebench.write_record(Path(tmp), record)
                self.assertEqual(list(Path(tmp).iterdir()), [existing])
                self.assertEqual(existing.read_text(), "previous record")


class Invocations(unittest.TestCase):
    def test_shared_parent_preserves_both_runs_and_requires_all_controls_to_fail(self):
        record = json.loads(RECORD.read_text())
        env = record["environment"]
        pdk = Mock(version=env["pdk"]["version"])
        pdk.provenance.return_value = env["pdk"]
        pdk.osdi_problems.return_value = []
        overlap = Barrier(2)

        def device_noise(bench, kind, vgs, vds, tag):
            # Stand in for the simulator writing a fixed-name output in its cwd.
            output = bench.work / f"{tag}.noise.txt"
            output.write_text(bench.keep.name)
            if tag == "dev-nmos":
                overlap.wait(timeout=10)
            self.assertEqual(output.read_text(), bench.keep.name)
            return [1, 1e9], [1, 1], 0.0

        nominal = record["validation"]
        with tempfile.TemporaryDirectory() as tmp:
            bench_dir = Path(tmp) / "bench"
            bench_dir.mkdir()
            (bench_dir / "plan.json").write_text(json.dumps(record["plan"]))
            parent = Path(tmp) / "scratch"
            parent.mkdir()
            sentinel = parent / "dev-nmos.noise.txt"
            sentinel.write_text("already here")
            with (
                patch.object(noisebench, "BENCH", bench_dir),
                patch.object(noisebench, "find_pdk", return_value=pdk),
                patch.object(noisebench, "ngspice_version", return_value=env["ngspice"]),
                patch.object(noisebench, "_git",
                             side_effect=lambda cmd, *_: "" if cmd == "status" else "abc1234"),
                patch.object(noisebench.Bench, "device_noise", device_noise),
                patch.object(noisebench.Bench, "rings", return_value=record["ring"]),
                patch.object(noisebench.Bench, "validate", side_effect=[
                    nominal, {**nominal, "controls": {"0.8": "fail"}}]),
                ThreadPoolExecutor(max_workers=2) as pool,
            ):
                statuses = list(pool.map(noisebench.main, [["--work", str(parent)]] * 2))

            self.assertEqual(sorted(statuses), [0, 1])
            self.assertEqual(sentinel.read_text(), "already here")
            children = [p for p in parent.iterdir() if p.is_dir()]
            self.assertEqual(len(children), 2)
            ids = {(p / "dev-nmos.noise.txt").read_text() for p in children}
            self.assertEqual(len(ids), 2)
            self.assertEqual(ids, {p.stem for p in (bench_dir / "records").glob("*.json")})
            self.assertEqual(ids, {p.stem for p in (bench_dir / "records").glob("*.md")})
