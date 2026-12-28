"""Noise generator, density check and period statistics. No PDK, no ngspice."""

import cmath
import math
import sys
import unittest
from pathlib import Path

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))

from harness import noise  # noqa: E402

FREQS = [1.0, 1e3, 1e9]
ASD = [3e-9, 1e-12, 1e-12]  # a 1/f-like corner into a white floor
N, DT = 4096, 1e-9
BAND = (1e6, 4e8)


class Generator(unittest.TestCase):
    def test_fft_matches_the_direct_sum(self):
        x = [complex(i, -i * i % 7) for i in range(16)]
        for k, got in enumerate(noise.fft(x)):
            want = sum(v * cmath.exp(-2j * math.pi * k * n / 16) for n, v in enumerate(x))
            self.assertAlmostEqual(abs(got - want), 0.0, places=9)

    def test_fft_refuses_other_lengths(self):
        with self.assertRaises(ValueError):
            noise.fft([0j] * 12)

    def test_loglog_interpolation_and_no_extrapolation(self):
        self.assertAlmostEqual(noise.loglog_interp([1, 100], [1, 100], 10), 10)
        with self.assertRaises(ValueError):
            noise.loglog_interp([1, 100], [1, 100], 101)

    def test_seed_replays_and_seeds_differ(self):
        a, b, c = noise.synthesize([(FREQS, ASD, 1), (FREQS, ASD, 2), (FREQS, ASD, 1)], N, DT)
        again = noise.synthesize([(FREQS, ASD, 1), (FREQS, ASD, 2)], N, DT)
        self.assertEqual(again, [a, b])  # same call: bit for bit
        self.assertNotEqual(a, b)
        alone = noise.synthesize([(FREQS, ASD, 1)], N, DT)[0]
        for other in (c, alone):  # paired differently: same to rounding
            for x, y in zip(a, other):
                self.assertAlmostEqual(x, y, delta=1e-16)


class Density(unittest.TestCase):
    def setUp(self):
        self.x = noise.synthesize([(FREQS, ASD, 11)], N, DT)[0]

    def ratio(self, scale):
        return noise.band_ratio([scale * v for v in self.x], DT, FREQS, ASD, BAND, 2.576)

    def test_generated_density_matches_its_target(self):
        r = self.ratio(1.0)
        self.assertLess(abs(r["error_db"]), 0.4)
        self.assertEqual(noise.grade(r["interval_db"], 1.0), "pass")

    def test_control_mis_scaled_amplitude_fails(self):
        for scale in (0.8, 1.25):
            self.assertEqual(noise.grade(self.ratio(scale)["interval_db"], 1.0), "fail", scale)

    def test_too_few_bins_is_unresolved(self):
        r = noise.band_ratio(self.x, DT, FREQS, ASD, (1e6, 3e6), 2.576)
        self.assertEqual(noise.grade(r["interval_db"], 1.0), "unresolved")


class Verdicts(unittest.TestCase):
    def test_grade(self):
        self.assertEqual(noise.grade((-0.5, 0.5), 1.0), "pass")
        self.assertEqual(noise.grade((1.1, 2.0), 1.0), "fail")
        self.assertEqual(noise.grade((-2.0, -1.1), 1.0), "fail")
        self.assertEqual(noise.grade((0.5, 1.5), 1.0), "unresolved")

    def test_combine(self):
        self.assertEqual(noise.combine([]), "unresolved")
        self.assertEqual(noise.combine(["pass", "unresolved"]), "unresolved")
        self.assertEqual(noise.combine(["unresolved", "fail"]), "fail")
        self.assertEqual(noise.combine(["pass", "pass"]), "pass")


class Periods(unittest.TestCase):
    def test_crossings_interpolate(self):
        self.assertEqual(noise.rising_crossings([0, 1, 2, 3], [0, 1, 0, 1], 0.5), [0.5, 2.5])

    def test_period_jitter(self):
        stats = noise.period_stats([0.0, 9.0, 20.0, 29.0, 40.0])
        self.assertEqual(stats["periods"], 4)
        self.assertAlmostEqual(stats["mean_period_s"], 10.0)
        self.assertAlmostEqual(stats["rms_period_jitter_s"], math.sqrt(4 / 3))
        self.assertAlmostEqual(stats["rms_cycle_to_cycle_s"], 2.0)

    def test_too_few_periods_is_refused(self):
        with self.assertRaises(ValueError):
            noise.period_stats([0.0, 1.0, 2.0])


if __name__ == "__main__":
    unittest.main()
