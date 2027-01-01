"""The capacitor scale factor. Needs no PDK and no simulator."""

import sys
import tempfile
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))
sys.path.insert(0, str(SIM / "tests"))

from harness import corners, report, runner, testbench  # noqa: E402
from test_harness_pdk import fake_install  # noqa: E402


class CapScale(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdk = fake_install(Path(tmp.name))
        self.tb = testbench.load(SIM / "rc-cap-scale-control")

    def deck(self, tb, name):
        point = corners.PvtPoint(corners.CORNERS[name], 27, 1.2)
        return runner.compose_deck(tb, self.pdk, point)

    def test_deck_carries_factor_and_source(self):
        deck = self.deck(self.tb, "ss_cap_hi")
        self.assertIn(".param cap_scale=1.25\n", deck)
        self.assertIn(corners.CAP_SOURCE, deck)
        self.assertIn(" mos_ss\n", deck)
        self.assertIn(".param cap_scale=1.0\n", self.deck(self.tb, "ss"))

    def test_mos_cap_set_crosses_every_mos_corner(self):
        got = {(c.sections[0], c.cap_scale) for c in corners.resolve_corners(["mos_cap"])}
        self.assertEqual(got, {(f"mos_{m}", s) for m in corners.CORNER_SETS["mos"]
                               for s in (0.75, 1.0, 1.25)})
        self.assertEqual(
            [c.name for c in corners.resolve_corners(["mos_cap"])],
            [f"{m}{s}" for m in ("tt", "ff", "ss", "fs", "sf")
             for s in ("", "_cap_lo", "_cap_hi")])

    def test_fragment_that_ignores_the_factor_is_refused(self):
        smoke = testbench.load(SIM / "rc-inverter-smoke")
        self.deck(smoke, "tt")
        with self.assertRaisesRegex(ValueError, "never uses"):
            self.deck(smoke, "tt_cap_lo")

    def test_a_comment_does_not_count_as_use(self):
        self.tb.netlist_bytes = b"* {cap_scale}\nC1 a 0 1p ; {cap_scale}\n"
        with self.assertRaisesRegex(ValueError, "never uses"):
            testbench.check_cap_scale_applied(self.tb, [corners.CORNERS["tt_cap_lo"]])

    def test_fragment_and_params_cannot_redefine_it(self):
        self.assertEqual(testbench.reserved_param_collisions({"CAP_SCALE": 1}), ["CAP_SCALE"])
        self.assertTrue(testbench.reserved_fragment_param_assignments(".param cap_scale=1\n"))

    def test_scaled_corner_needs_a_source(self):
        with self.assertRaisesRegex(ValueError, "cap_source"):
            corners.register_corner("x", ("mos_tt", "res_typ", "cap_typ"), cap_scale=1.1)

    def test_cap_variants_are_not_extra_process_corners(self):
        points = corners.build_grid(
            corners.resolve_corners(["tt", "tt_cap_lo", "tt_cap_hi"]),
            (-40, 27, 125), [1.08, 1.2, 1.32])
        self.assertFalse(report.matrix_conformance(self.tb, points)["full"])

    def test_sabotage_drops_the_factor(self):
        bad = corners.sabotage([corners.CORNERS["tt_cap_hi"]])[0]
        self.assertEqual(bad.cap_scale, 1.0)


if __name__ == "__main__":
    unittest.main()
