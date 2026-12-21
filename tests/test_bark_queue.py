from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from bark_queue import PushError, check_queue, load_state, send_push


class BarkQueueTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.database = Path(folder.name) / "queue.sqlite3"
        self.checkpoint = Path(folder.name) / "queue.json"
        self.db = sqlite3.connect(self.database)
        self.addCleanup(self.db.close)
        self.db.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, code TEXT, track TEXT, status TEXT, printer_id TEXT)")
        self.db.executemany("INSERT INTO jobs VALUES (?, ?, ?, ?, ?)", [
            (1, "SZ-001", "fdm", "queued", None),
            (2, "SZ-002", "fdm", "queued", "03-jade"),
            (3, "SZ-003", "sla", "printing", "04-ruby"),
        ])
        self.db.commit()
        self.send = Mock()

    def test_initial_waiting_list_and_unchanged_restart(self) -> None:
        first = check_queue(self.database, self.checkpoint, None, self.send)
        self.assertEqual(first.waiting, ("SZ-001",))
        self.assertEqual(first.last_job_id, 3)
        self.send.assert_called_once_with("Print Station queue", "1 waiting · SZ-001")
        check_queue(self.database, self.checkpoint, load_state(self.checkpoint), self.send)
        self.assertEqual(self.send.call_count, 1)

    def test_new_submission_and_later_queue_change(self) -> None:
        state = check_queue(self.database, self.checkpoint, None, self.send)
        self.db.execute("INSERT INTO jobs VALUES (4, 'SZ-004', 'sla', 'printing', '04-ruby')")
        self.db.commit()
        state = check_queue(self.database, self.checkpoint, state, self.send)
        self.send.assert_called_with("New print · SZ-004", "SLA submission\n1 waiting · SZ-001")
        self.db.execute("UPDATE jobs SET status = 'cancelled' WHERE id = 1")
        self.db.commit()
        check_queue(self.database, self.checkpoint, state, self.send)
        self.send.assert_called_with("Print Station queue", "No prints waiting.")

    def test_delivery_failure_leaves_a_retryable_checkpoint(self) -> None:
        state = check_queue(self.database, self.checkpoint, None, self.send)
        self.db.execute("INSERT INTO jobs VALUES (4, 'SZ-004', 'fdm', 'queued', NULL)")
        self.db.commit()
        self.send.side_effect = PushError("Temporary error")
        with self.assertRaises(PushError):
            check_queue(self.database, self.checkpoint, state, self.send)
        self.assertEqual(load_state(self.checkpoint), state)
        self.send.side_effect = None
        state = check_queue(self.database, self.checkpoint, state, self.send)
        self.assertEqual(state.last_job_id, 4)

    def test_bark_receives_device_key_in_the_post_body(self) -> None:
        with patch("urllib.request.urlopen", return_value=io.BytesIO(b'{"code":200}')) as urlopen:
            send_push("fixture-key", "Queue title", "Queue body")
            request = urlopen.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.full_url, "https://api.day.app/push")
            payload = json.loads(request.data)
            self.assertEqual(payload["device_key"], "fixture-key")
            self.assertEqual(payload["body"], "Queue body")

    def test_non_hardware_jobs_are_excluded_from_queue_and_alerts(self) -> None:
        self.db.execute("ALTER TABLE jobs ADD COLUMN non_hardware INTEGER NOT NULL DEFAULT 0")
        self.db.commit()
        state = check_queue(self.database, self.checkpoint, None, self.send)
        self.send.reset_mock()

        # Inserting a non_hardware job triggers zero Bark push and stays out of waiting list
        self.db.execute("INSERT INTO jobs VALUES (4, 'SZ-004', 'fdm', 'queued', NULL, 1)")
        self.db.commit()
        state2 = check_queue(self.database, self.checkpoint, state, self.send)
        self.assertEqual(state2, state)
        self.send.assert_not_called()

        # Subsequent hardware job still alerts cleanly without including SZ-004
        self.db.execute("INSERT INTO jobs VALUES (5, 'SZ-005', 'fdm', 'queued', NULL, 0)")
        self.db.commit()
        state3 = check_queue(self.database, self.checkpoint, state2, self.send)
        self.assertEqual(state3.waiting, ("SZ-001", "SZ-005"))
        self.send.assert_called_once_with("New print · SZ-005", "FDM submission\n2 waiting · SZ-001, SZ-005")


if __name__ == "__main__":
    unittest.main()
