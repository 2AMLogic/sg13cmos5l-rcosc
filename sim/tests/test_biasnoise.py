"""Bias-following noise sources and their analysis, without a PDK or simulator."""

import array
import json
import math
import sys
import tempfile
import unittest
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
        noisy = bn.noisy_netlist(NETLIST, {r.name: 1e4 for r in res}, 27.0, 2e-11, 1.0, "f")
        self.assertEqual(sum(ln.startswith("Bim") for ln in noisy.splitlines()), len(mos))
        self.assertEqual(sum(ln.startswith("Brr") for ln in noisy.splitlines()), len(res))
        self.assertEqual(noisy.count("trrandom"), len(mos) + len(res))
        self.assertTrue(noisy.rstrip().endswith(".ends"))

    def test_an_element_with_no_noise_decision_is_refused(self):
        with self.assertRaises(ValueError):
            bn.parse("R1 a b 10k\n")

    def test_bias_follows_the_terminals_and_the_control_holds_it(self):
        n = bn.Mos("m", "d", "g", "s", "b", "sg13_lv_nmos", "w=1u l=1u")
        p = bn.Mos("m", "d", "g", "s", "b", "sg13_lv_pmos", "w=1u l=1u")
        self.assertIn("v(g)-min(v(d),v(s))", bn.bias_nodes(n, "0")[0])
        self.assertIn("max(v(d),v(s))-v(g)", bn.bias_nodes(p, "0")[0])
        frozen = bn.mos_source(n, "0", 1e-11, frozen=(0.6, 0.6, 0.0))
        self.assertEqual(frozen[:3], ["Vx0 x0 0 0.6", "Vy0 y0 0 0.6", "Vz0 z0 0 0.0"])
        self.assertFalse(any("v(g)" in ln for ln in frozen))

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


class Records(unittest.TestCase):
    def test_archived_markdown_reproduces_from_its_numbers(self):
        record = biasbench.BENCH / "records" / "20261230-004951-dbe951f.json"
        self.assertEqual(biasbench.markdown(json.loads(record.read_text())),
                         record.with_suffix(".md").read_text())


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

    def test_a_refused_submission_is_not_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "report.json"
            self.assertIsNone(biasbench.passed_report(path))
            for text in ("", '{"status": "error"}'):
                path.write_text(text)
                self.assertIsNone(biasbench.passed_report(path))
            path.write_text('{"status": "pass"}')
            self.assertEqual(biasbench.passed_report(path), {"status": "pass"})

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


if __name__ == "__main__":
    unittest.main()
