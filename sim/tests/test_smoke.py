"""Smoke simulation against the pinned PDK, with its must-fail control.

Skips, saying why, when the pinned PDK or the simulator is absent.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SIM = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SIM))

from harness import corners, pdk, runner, testbench, toolchain  # noqa: E402


def pinned_pdk() -> pdk.Pdk:
    try:
        found = pdk.find_pdk(SIM)
    except pdk.PdkNotFound:
        raise unittest.SkipTest("PDK not installed; run `python3 sim/setup_env.py`") from None
    pin = toolchain.load_pins(SIM)["pdk_version"]
    if found.version != pin:
        raise unittest.SkipTest(
            f"PDK at {found.path} is {found.version}, not the pinned {pin}; "
            "run `python3 sim/setup_env.py`")
    if found.osdi_problems():
        raise unittest.SkipTest("; ".join(found.osdi_problems()))
    if runner.ngspice_executable() is None:
        raise unittest.SkipTest("ngspice not installed")
    return found


class Smoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.pdk = pinned_pdk()
        cls.tb = testbench.load(SIM / "rc-inverter-smoke")
        # one OpenMP thread: on a busy host more of them stall this tiny bench
        env = mock.patch.dict(os.environ, {"OMP_THREAD_LIMIT": "1"})
        env.start()
        cls.addClassCleanup(env.stop)

    def simulate(self, corner: corners.Corner) -> runner.PointResult:
        with tempfile.TemporaryDirectory() as tmp:
            return runner.run_point(
                self.tb, self.pdk, corners.PvtPoint(corner, 27.0, 1.2), Path(tmp))

    def test_smoke_point_meets_its_checks(self):
        result = self.simulate(corners.CORNERS["tt"])
        self.assertEqual(result.status, "ok", result.message)
        for name, limits in self.tb.checks.items():
            value = result.measurements[name]
            self.assertGreaterEqual(value, limits.get("min", value), name)
            self.assertLessEqual(value, limits.get("max", value), name)

    def test_control_wrong_section_name_fails(self):
        good = corners.CORNERS["tt"].sections
        for index, family in enumerate(corners.FAMILIES):
            with self.subTest(family=family):
                sections = list(good)
                sections[index] = f"{family}_no_such_section"
                result = self.simulate(corners.Corner("bad", tuple(sections)))
                self.assertNotEqual(result.status, "ok")
                self.assertIn(f"{family}_no_such_section not found", result.message)

    def test_scale_factor_sets_the_relaxation_period(self):
        tb = testbench.load(SIM / "rc-cap-scale-control")
        with tempfile.TemporaryDirectory() as tmp:
            periods = {
                name: runner.run_point(
                    tb, self.pdk, corners.PvtPoint(corners.CORNERS[name], 27.0, 1.2),
                    Path(tmp)).measurements["period_s"]
                for name in ("tt", "tt_cap_lo", "tt_cap_hi")
            }
        self.assertAlmostEqual(periods["tt_cap_lo"] / periods["tt"], 0.75, delta=0.00375)
        self.assertAlmostEqual(periods["tt_cap_hi"] / periods["tt"], 1.25, delta=0.00625)


if __name__ == "__main__":
    unittest.main()
