from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from backend.store import Store


class StoreTest(TestCase):
    def test_restart_preserves_partial_results_and_queued_jobs(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.sqlite3"
            store = Store(path)
            data = {"url": "https://example.com"}
            interrupted = store.create(data)["id"]
            queued = store.create(data)["id"]
            self.assertEqual(store.claim(), (interrupted, data))
            store.progress(interrupted, 1, [{"text": "Example"}], "Page complete")
            store.db.close()

            store = Store(path)
            try:
                self.assertEqual(store.get(interrupted)["status"], "failed")
                self.assertEqual(store.get(interrupted)["pages"], 1)
                self.assertEqual(store.items(interrupted), [{"text": "Example"}])
                self.assertEqual(len(store.logs(interrupted)), 4)
                self.assertEqual(store.claim(), (queued, data))
                self.assertTrue(store.finish(queued, "cancelled", "Cancelled"))
                self.assertFalse(store.finish(queued, "completed", "Late completion"))
                self.assertEqual(store.get(queued)["status"], "cancelled")
            finally:
                store.db.close()
