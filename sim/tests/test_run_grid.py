"""PDK-free checks of `runner.run_grid`'s collection contract (stubbed points)."""

import sys
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from harness import runner  # noqa: E402


class RunGridTest(unittest.TestCase):
    def test_grid_order_and_worker_side_callbacks(self):
        for jobs in (1, 2):
            with self.subTest(jobs=jobs):
                second_done = threading.Event()
                ran_in = {}
                seen = []

                def fake_run_point(tb, pdk, point, workdir, **kwargs):
                    ran_in[point] = threading.get_ident()
                    return (point, "result")

                def on_result(result):
                    # In parallel, hold the first point until the second has
                    # reported, so completion order differs from grid order.
                    if jobs > 1 and result[0] == "a":
                        self.assertTrue(second_done.wait(timeout=10))
                    self.assertEqual(threading.get_ident(), ran_in[result[0]])
                    seen.append(result[0])
                    if result[0] == "b":
                        second_done.set()

                with mock.patch.object(runner, "run_point", fake_run_point), \
                        mock.patch.object(runner, "check_unique_artifact_ids"):
                    results = runner.run_grid(
                        None, None, ["a", "b"], Path("work"), jobs=jobs,
                        on_result=on_result,
                    )

                self.assertEqual(results, [("a", "result"), ("b", "result")])
                self.assertEqual(seen, ["a", "b"] if jobs == 1 else ["b", "a"])


if __name__ == "__main__":
    unittest.main()
