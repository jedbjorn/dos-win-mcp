from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from uuid import uuid4

from dos_win_mcp.runtime import Runtime


class RuntimeTest(unittest.TestCase):
    def setUp(self):
        self.runtime = Runtime(check_desktop=False)
        self.addCleanup(self.runtime.close)

    def test_workers_have_fresh_scope_and_round_trip_json(self):
        payload = {"rows": [{"value": 4, "active": True}, {"value": None, "name": "déjà vu"}]}
        first = self.runtime.execute(
            "previous_run_value = args['rows']; emit.data(previous_run_value)", payload, 5_000
        )
        second = self.runtime.execute("emit.data('previous_run_value' in globals())", {}, 5_000)

        self.assertEqual(first["state"], "completed", first)
        self.assertEqual(first["data"], [payload["rows"]])
        self.assertEqual(second["state"], "completed", second)
        self.assertEqual(second["data"], [False])
        self.assertNotEqual(first["run_id"], second["run_id"])

    def test_each_run_gets_the_worker_that_was_already_waiting_and_a_lost_one_is_replaced(self):
        waiting = self.runtime._waiting
        first = self.runtime.execute("import os; emit.data(os.getpid())", {}, 5_000)
        self.assertEqual((first["state"], first["data"]), ("completed", [waiting.pid]))
        self.assertNotEqual(self.runtime._waiting.pid, waiting.pid)

        lost = self.runtime._waiting
        lost.kill()
        lost.wait()
        second = self.runtime.execute("import os; emit.data(os.getpid())", {}, 5_000)
        self.assertEqual(second["state"], "completed", second)
        self.assertNotIn(second["data"][0], (waiting.pid, lost.pid))
        self.assertIsNone(self.runtime._waiting.poll())

    def test_failure_retains_emitted_data(self):
        run = self.runtime.execute("emit.data({'step': 'observed'}); raise ValueError('fixture failure')", {}, 5_000)

        self.assertEqual(run["state"], "failed", run)
        self.assertEqual(run["data"], [{"step": "observed"}])
        self.assertIn("fixture failure", str(run))
        self.assertEqual(self.runtime.lookup(run["run_id"]), run)

    def test_timeout_preserves_partial_evidence_and_releases_worker(self):
        run_id = str(uuid4())
        source = """\
import time

win.context.observe("fixture.dispatch", effect=True)
emit.data(42)
time.sleep(60)
"""
        run = self.runtime.execute(source, {}, 3_000, run_id=run_id)

        self.assertEqual(run["state"], "timed_out", run)
        self.assertEqual(run["data"], [42])
        self.assertEqual(run["last_action"], "fixture.dispatch")
        self.assertEqual(run["unverified_effect"], "fixture.dispatch")
        self.assertEqual(run["run_id"], run_id)
        self.assertEqual(self.runtime.lookup(run_id), run)

        next_run = self.runtime.execute("emit.data('ready')", {}, 5_000)
        self.assertEqual(next_run["state"], "completed", next_run)
        self.assertEqual(next_run["data"], ["ready"])

    def test_concurrent_submission_returns_busy_without_running_it(self):
        source = """\
from pathlib import Path
from time import sleep

Path(args["ready"]).touch()
while not Path(args["release"]).exists():
    sleep(0.01)
emit.data("released")
"""
        with TemporaryDirectory() as temporary, ThreadPoolExecutor(max_workers=1) as executor:
            ready = Path(temporary, "ready")
            release = Path(temporary, "release")
            prohibited = Path(temporary, "second-worker")
            run_id = str(uuid4())
            active = executor.submit(
                self.runtime.execute, source, {"ready": str(ready), "release": str(release)}, 15_000, run_id=run_id
            )
            try:
                deadline = monotonic() + 8
                while not ready.exists() and not active.done() and monotonic() < deadline:
                    sleep(0.01)
                self.assertTrue(ready.exists(), active.result() if active.done() else "Worker did not start")
                self.assertEqual(self.runtime.lookup(run_id)["state"], "running")
                busy = self.runtime.execute(
                    "from pathlib import Path; Path(args['path']).touch()", {"path": str(prohibited)}, 5_000
                )
                self.assertEqual(busy["state"], "busy", busy)
                self.assertEqual(self.runtime.lookup(busy["run_id"]), busy)
                self.assertFalse(prohibited.exists())
            finally:
                release.touch()
            completed = active.result()
            self.assertEqual(completed["state"], "completed", completed)
            self.assertEqual(completed["data"], ["released"])

    def test_cancel_stops_the_run_in_progress_and_the_next_run_proceeds(self):
        self.assertIsNone(self.runtime.cancel())
        with ThreadPoolExecutor(max_workers=1) as executor:
            run_id = str(uuid4())
            active = executor.submit(self.runtime.execute, "emit.data('started')\nimport time\ntime.sleep(60)",
                                     {}, 30_000, run_id=run_id)
            deadline = monotonic() + 8
            while self.runtime._running is None and monotonic() < deadline:
                sleep(0.01)
            sleep(0.3)
            self.assertEqual(self.runtime.cancel(), run_id)
            run = active.result(timeout=10)
        self.assertEqual(run["state"], "cancelled", run)
        self.assertEqual(run["error"]["type"], "Cancelled")
        self.assertEqual(self.runtime.execute("emit.data('next')", {}, 5_000)["state"], "completed")

    def test_same_run_id_does_not_repeat_input(self):
        source = """\
from pathlib import Path

with Path(args["path"]).open("a", encoding="utf-8") as marker:
    marker.write("effect")
emit.data("done")
"""
        with TemporaryDirectory() as temporary:
            marker = Path(temporary, "effects.txt")
            run_id = str(uuid4())
            arguments = {"path": str(marker)}
            run = self.runtime.execute(source, arguments, 5_000, run_id=run_id)

            self.assertEqual(run["state"], "completed", run)
            self.assertEqual(self.runtime.lookup(run_id), run)
            self.assertEqual(self.runtime.execute(source, arguments, 5_000, run_id=run_id), run)
            with self.assertRaises(ValueError):
                self.runtime.execute(source, arguments, 5_001, run_id=run_id)
            self.assertEqual(marker.read_text(encoding="utf-8"), "effect")


if __name__ == "__main__":
    unittest.main()
