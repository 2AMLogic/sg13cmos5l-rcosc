import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "sim" / "rcosc-core"))
sys.path.insert(0, str(ROOT / "design"))

import analyze  # noqa: E402
import gen_rcosc  # noqa: E402


class CrossingTests(unittest.TestCase):
    def test_direction_and_interpolation(self):
        t, y = [0, 1, 2, 3], [0.0, 1.0, 1.0, 0.0]
        self.assertEqual(analyze.crossings(t, y, 0.25, True), [0.25])
        self.assertEqual(analyze.crossings(t, y, 0.25, False), [2.75])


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
