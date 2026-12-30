"""Trim-bank mapping, checker and grading. Needs no PDK and no simulator."""

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim" / "trim-bank"))
sys.path.insert(0, str(ROOT / "design"))

import bank  # noqa: E402
import gen_trim  # noqa: E402


def on_units(code: int) -> int:
    lines = bank.selects(code)
    fine = sum(1 << b for b, n in enumerate(gen_trim.FINE) if lines[n])
    return fine + gen_trim.SEGMENT_UNITS * sum(lines[n] for n in gen_trim.SEL)


class MappingTests(unittest.TestCase):
    def test_every_legal_code_switches_in_code_units(self):
        self.assertEqual([on_units(c) for c in range(gen_trim.CODES)], list(range(gen_trim.CODES)))
        for code in (-1, gen_trim.CODES):
            with self.assertRaises(ValueError):
                bank.selects(code)

    def test_trim_output_buffer_is_driven_directly_from_the_latch(self):
        netlist = bank.NETLIST.read_text()
        self.assertRegex(netlist, r"(?m)^XMo1n OB CHG VSS VSS ")
        self.assertNotRegex(netlist, r"\b(?:FQ|FM2?|FG|FMB|FS)\b")
        self.assertEqual(bank.Job("j", (0,)).divide, 1)

    def test_netlist_weights_match_the_mapping(self):
        netlist = bank.NETLIST.read_text()
        for j in range(1, gen_trim.SEGMENTS + 1):
            self.assertRegex(netlist, rf"(?m)^XCSEL{j} CAP NSEL{j} cap_cmomi .*m='16\*cap_scale'")
        for b in range(gen_trim.FINE_BITS):
            self.assertRegex(netlist, rf"(?m)^XCF{b} CAP NF{b} cap_cmomi .*m='{1 << b}\*cap_scale'")

    def test_committed_schematics_match_the_generator(self):
        self.assertEqual((ROOT / "design" / "rcosc_trim.sch").read_text(),
                         gen_trim.build_oscillator())
        self.assertEqual((ROOT / "design" / "trim_decode.sch").read_text(),
                         gen_trim.build_decoder())


class CheckerTests(unittest.TestCase):
    """The bench regression case R4 of the target spec, and the failure kinds."""

    def test_direction_and_size(self):
        self.assertEqual(bank.steps({0: 20.09e6, 1: 20.0e6})["failures"], [])
        for freqs, why in (({0: 20.0e6, 1: 20.09e6}, "wrong sign or zero"),
                           ({0: 20.0e6, 1: 20.0e6}, "wrong sign or zero"),
                           ({0: 20.0e6, 1: 19.8e6}, "too large"),
                           ({0: 20.0e6, 1: None}, "no frequency")):
            self.assertEqual([f["why"] for f in bank.steps(freqs)["failures"]], [why])

    def test_names_the_boundary_pair(self):
        freqs = {c: 20e6 - 20e3 * c for c in range(12, 20)}
        freqs[16] = freqs[15] + 1e3
        flagged = bank.steps(freqs)["failures"]
        self.assertEqual([(f["pair"], f["boundary"]) for f in flagged], [([15, 16], True)])

    def test_selection_ties_to_the_lower_code(self):
        r = bank.select_code({3: 16.01e6, 4: 15.99e6, 5: None})
        self.assertEqual((r["code"], r["unused_below"]), (3, 3))


def edges(period, n=20, divide=1):
    out = [530e-9 + i * period for i in range(n)]
    drv = [t + k * period / divide for t in out for k in range(divide)]
    return {"out": out, "drv": drv, "idd": -1e-4, "tlast": 1700e-9, "nodes": {}}


class GradeTests(unittest.TestCase):
    def test_running_stopped_and_drifting(self):
        job = bank.Job("j", (0,))
        self.assertAlmostEqual(bank.grade(edges(58e-9), job)["f_hz"], 1 / 58e-9, delta=1)
        self.assertIsNone(bank.grade(edges(58e-9, n=12), job)["f_hz"])
        drifting = edges(58e-9)
        drifting["out"] = [t + 2e-11 * i * i for i, t in enumerate(drifting["out"])]
        self.assertIsNone(bank.grade(drifting, job)["f_hz"])

    def test_driver_count_uses_the_deck_divide_ratio(self):
        for divide in (1, 2):
            with self.subTest(divide=divide):
                job = bank.Job("j", (0,), divide=divide)
                deck = bank.compose(job)
                self.assertEqual(len(re.findall(r"meas tran d\d+ ", deck)),
                                 divide * job.max_out_edges)
                for change in ("none", "missing", "extra"):
                    trace = edges(58e-9, divide=divide)
                    if change == "missing":
                        trace["drv"].pop(4 * divide)
                    elif change == "extra":
                        trace["drv"].append(trace["out"][4] + 8e-9)
                    result = bank.grade(trace, job)
                    self.assertEqual(result["faults"] == [], change == "none")
                    self.assertEqual(result["f_hz"] is not None, change == "none")

    def test_printed_edges_are_read_back(self):
        text = "CODE 7\n  o1   =  5.3e-07\n  d1 = 5.2e-07\n  f1 = 5.6e-07\n  idd = -1e-04\n" \
               "  min_f0 = -1e-03\n  max_f0 = 2e-03\nEND 7\n"
        got = bank.parse(text)[7]
        self.assertEqual((got["out"], got["drv"], got["idd"]), ([5.3e-7], [5.2e-7], -1e-4))
        self.assertEqual(got["fall"], [5.6e-7])
        self.assertEqual(got["nodes"], {"f0": {"min": -1e-3, "max": 2e-3}})


class DutyTests(unittest.TestCase):
    def setUp(self):
        self.job = bank.Job("hot", (0,), from_ns=bank.DUTY_STOP_NS - bank.DUTY_WINDOW_NS,
                            t_stop_ns=bank.DUTY_STOP_NS, measure_duty=True, max_out_edges=100)
        period = 62.5e-9
        rises = [self.job.from_ns * 1e-9 + 10e-9 + i * period for i in range(80)]
        self.trace = {"out": rises, "drv": [r + 1e-9 for r in rises],
                      "fall": [r + period / 2 for r in rises], "idd": None,
                      "tlast": self.job.t_stop_ns * 1e-9}

    def test_each_complete_cycle_has_its_own_duty(self):
        # A single short high phase fails the per-cycle bound; the mean would pass.
        self.trace["fall"][25] -= 2e-9
        result = bank.grade(self.trace, self.job)
        self.assertEqual(result["faults"], [])
        self.assertEqual((result["periods"], result["cycles_outside"]), (79, 1))
        self.assertAlmostEqual(result["duty_min"], 0.468)
        self.assertAlmostEqual(result["duty_max"], 0.5)

    def test_incomplete_cycles_and_gaps_fail(self):
        for defect in ("short trace", "missing cycle", "quiet tail", "late start", "too few", "missing fall",
                       "extra fall"):
            with self.subTest(defect=defect):
                trace = {k: v.copy() if isinstance(v, list) else v for k, v in self.trace.items()}
                if defect == "short trace":
                    trace["tlast"] -= 1e-7
                if defect == "missing cycle":
                    for key in ("out", "drv", "fall"):
                        trace[key].pop(22)
                if defect == "quiet tail":
                    trace["out"].pop()
                if defect == "late start":
                    trace["out"] = trace["out"][2:]
                if defect == "too few":
                    trace["out"] = trace["out"][-16:]
                if defect == "missing fall":
                    trace["fall"].pop(3)
                if defect == "extra fall":
                    trace["fall"].append(trace["out"][3] + 12e-9)
                result = bank.grade(trace, self.job)
                self.assertIsNone(result["f_hz"])
                self.assertNotIn("duty_min", result)


class VariantTests(unittest.TestCase):
    def test_variants_change_only_what_they_name(self):
        netlist = bank.NETLIST.read_text()
        fault = bank.faulty(netlist, "SEL8", 14)
        changed = [b for a, b in zip(netlist.splitlines(), fault.splitlines()) if a != b]
        self.assertEqual(len(changed), 1)
        self.assertIn("XCSEL8 ", changed[0])
        series = bank.in_series(netlist, 1600.0)
        self.assertIn("RS_SEL1 NSEL1 NSEL1_r 100\n", series)
        self.assertNotEqual(bank.scaled_wire(netlist, 0.0), netlist)


class NetlistTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("klt") and shutil.which("xschem")
                         and (ROOT / "pdks/ihp-open-pdk/ihp-sg13cmos5l/libs.tech/xschem").is_dir(),
                         "needs klt, xschem and the pinned PDK (python3 sim/setup_env.py)")
    def test_committed_netlists_are_fresh(self):
        result = subprocess.run([str(ROOT / "design" / "netlist.sh"), "--check"],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
