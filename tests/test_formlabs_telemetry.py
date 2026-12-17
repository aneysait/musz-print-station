"""Unit tests for strictly read-only Formlabs Dashboard Web API telemetry sync."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

import formlabs_cloud  # noqa: E402


def _init_test_db(db_path: Path) -> None:
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE printers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                model TEXT NOT NULL,
                track TEXT NOT NULL,
                status TEXT NOT NULL,
                material TEXT NOT NULL,
                ends_at TEXT,
                telemetry_json TEXT,
                telemetry_updated_at TEXT
            )
            """
        )
        con.execute(
            """
            INSERT INTO printers (id, name, model, track, status, material)
            VALUES
              ('04-ruby', '04 · RUBY', 'Formlabs Form Studio', 'sla', 'free', 'Grey V5'),
              ('05-quartz', '05 · QUARTZ', 'Formlabs Form Studio', 'sla', 'free', 'Clear')
            """
        )
        con.commit()
    finally:
        con.close()


class TestFormlabsTelemetry(unittest.TestCase):
    def test_unknown_idle_preserves_operator_status_and_avoids_false_live_badge(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)
            now = datetime(2026, 12, 2, 9, 30, 0, tzinfo=timezone.utc)

            # Form Studio 1 on Web API v1 returns status=UNKNOWN even while printing;
            # never overwrite operator status or emit a misleading Live timestamp.
            rec = {
                "serial": "FormStudio1-TestRuby",
                "machine_type_id": "CLRK-1-2",
                "printer_status": {"status": "UNKNOWN", "current_print_run": None},
                "previous_print_run": {"guid": None, "name": ""},
            }
            formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "04-ruby", rec, now=now)

            con = sqlite3.connect(str(db_path))
            try:
                status, mat, updated, raw_tel = con.execute(
                    "SELECT status, material, telemetry_updated_at, telemetry_json FROM printers WHERE id = '04-ruby'"
                ).fetchone()
            finally:
                con.close()

            self.assertEqual(status, "free")
            self.assertEqual(mat, "Grey V5")
            self.assertIsNone(updated)
            report = json.loads(raw_tel)
            self.assertIsNone(report["printer_status"])
            self.assertEqual(report["raw_status"], "UNKNOWN")

    def test_active_print_sets_printing_eta_layers_then_finish_and_respects_wash(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)
            t0 = datetime(2026, 12, 2, 9, 30, 0, tzinfo=timezone.utc)

            # 1) Active print run
            printing_rec = {
                "serial": "FormStudio1-TestRuby",
                "machine_type_id": "CLRK-1-2",
                "printer_status": {
                    "status": "PRINTING",
                    "last_modified": "2026-12-02T04:30:00-05:00",
                    "current_print_run": {
                        "name": "lens_mount_v3",
                        "status": "PRINTING",
                        "currently_printing_layer": 250,
                        "layer_count": 1000,
                        "estimated_time_remaining_ms": 2_700_000,
                        "estimated_duration_ms": 3_600_000,
                        "elapsed_duration_ms": 900_000,
                    },
                },
                "previous_print_run": {"status": "FINISHED", "print_finished_at": "2026-12-02T08:50:00Z"},
            }
            formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "04-ruby", printing_rec, now=t0)

            con = sqlite3.connect(str(db_path))
            try:
                status, ends_at, raw_tel = con.execute(
                    "SELECT status, ends_at, telemetry_json FROM printers WHERE id = '04-ruby'"
                ).fetchone()
            finally:
                con.close()

            self.assertEqual(status, "printing")
            self.assertEqual(ends_at, "2026-12-02T10:15:00Z")
            tel = json.loads(raw_tel)
            self.assertEqual(tel["percent"], 25)
            self.assertEqual(tel["remaining_minutes"], 45)
            self.assertEqual(tel["layer_num"], 250)
            self.assertEqual(tel["total_layer_num"], 1000)
            self.assertEqual(tel["subtask_name"], "lens_mount_v3")

            # 2) Print finishes and moves into previous_print_run with new guid
            t1 = t0 + timedelta(minutes=1)
            done_rec = {
                "serial": "FormStudio1-TestRuby",
                "machine_type_id": "CLRK-1-2",
                "printer_status": {
                    "status": "IDLE", "current_print_run": None, "last_modified": "2026-12-02T09:31:00Z",
                },
                "previous_print_run": {"status": "FINISHED", "print_finished_at": "2026-12-02T09:30:59Z"},
            }
            formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "04-ruby", done_rec, now=t1)
            con = sqlite3.connect(str(db_path))
            try:
                self.assertEqual(
                    con.execute("SELECT status FROM printers WHERE id = '04-ruby'").fetchone()[0],
                    "done_clear_bed",
                )
                # 3) Operator moves plate into IPA Wash -> subsequent IDLE polls must NOT reset to free
                con.execute("UPDATE printers SET status = 'washing' WHERE id = '04-ruby'")
                con.commit()
            finally:
                con.close()

            formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "04-ruby", done_rec, now=t1)
            con = sqlite3.connect(str(db_path))
            try:
                self.assertEqual(
                    con.execute("SELECT status FROM printers WHERE id = '04-ruby'").fetchone()[0],
                    "washing",
                )
            finally:
                con.close()

    def test_stale_platform_report_keeps_actual_finish_time_and_operator_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)
            now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
            record = {
                "printer_status": {
                    "status": "UNKNOWN",
                    "last_modified": "2026-12-04T04:52:20-05:00",
                    "build_platform_contents": "BUILD_PLATFORM_CONTENTS_POST_PRINT",
                },
                "previous_print_run": {
                    "status": "FINISHED",
                    "created_at": "2026-12-04T10:00:00Z",
                    "print_finished_at": "2026-12-04T04:52:18-05:00",
                },
            }
            result = formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "05-quartz", record, now=now)
            self.assertFalse(result["confirmed"])
            with sqlite3.connect(db_path) as con:
                status, stamp, report = con.execute(
                    "SELECT status, telemetry_updated_at, telemetry_json FROM printers WHERE id = '05-quartz'"
                ).fetchone()
            self.assertEqual(status, "free")
            self.assertEqual(stamp, "2026-12-04T09:52:20Z")
            self.assertEqual(json.loads(report)["printer_status"], "done_clear_bed")
            self.assertEqual(json.loads(report)["last_print_finished_at"], "2026-12-04T09:52:18Z")

            fresh_record = {
                **record,
                "printer_status": {**record["printer_status"], "last_modified": "2026-12-04T09:58:00Z"},
            }
            result = formlabs_cloud._apply_formlabs_telemetry_to_db(db_path, "04-ruby", fresh_record, now=now)
            self.assertTrue(result["confirmed"])
            with sqlite3.connect(db_path) as con:
                self.assertEqual(
                    con.execute("SELECT status FROM printers WHERE id = '04-ruby'").fetchone()[0],
                    "done_clear_bed",
                )

    def test_run_without_active_state_does_not_report_printing(self) -> None:
        now = datetime(2026, 12, 4, 10, 0, tzinfo=timezone.utc)
        record = {
            "printer_status": {
                "status": "UNKNOWN",
                "last_modified": "2026-12-04T09:59:00Z",
                "current_print_run": {"status": "QUEUED"},
            },
        }
        result = formlabs_cloud._extract_printer_snapshot(record, now)
        self.assertFalse(result["confirmed"])
        self.assertIsNone(result["telemetry"]["printer_status"])

        record["printer_status"]["current_print_run"]["status"] = "PAUSED"
        result = formlabs_cloud._extract_printer_snapshot(record, now)
        self.assertTrue(result["confirmed"])
        self.assertEqual(result["telemetry"]["printer_status"], "maintenance")

    def test_sync_loop_once_filters_only_mapped_serials_and_ignores_beta(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            cfg_path = Path(tmp) / "formlabs_cloud.json"
            _init_test_db(db_path)
            formlabs_cloud._save_config(
                cfg_path,
                {
                    "client_id": "fake-id",
                    "client_secret": "fake-secret",
                    "serial_map": {
                        "FormStudio1-TestRuby": "04-ruby",
                        "FormStudio1-TestQuartz": "05-quartz",
                    },
                },
            )
            self.assertEqual(os.stat(cfg_path).st_mode & 0o777, 0o600)

            fake_client = mock.MagicMock()
            fake_client.list_printers.return_value = [
                {
                    "serial": "FormStudio1-TestRuby",
                    "printer_status": {
                        "status": "IDLE", "last_modified": datetime.now(timezone.utc).isoformat(),
                    },
                },
                {"serial": "FormStudio1-TestQuartz", "printer_status": {"status": "UNKNOWN"}},
                {"serial": "FormStudio1-TestIgnored", "printer_status": {"status": "PRINTING"}},
            ]
            count = formlabs_cloud.sync_loop(cfg_path, db_path, once=True, client=fake_client)
            self.assertEqual(count, 2)

            con = sqlite3.connect(str(db_path))
            try:
                rows = con.execute("SELECT id, status, telemetry_updated_at FROM printers ORDER BY id").fetchall()
            finally:
                con.close()
            self.assertEqual(rows[0][0], "04-ruby")
            self.assertEqual(rows[0][1], "free")
            self.assertIsNotNone(rows[0][2])
            self.assertEqual(rows[1][0], "05-quartz")
            self.assertEqual(rows[1][1], "free")
            self.assertIsNone(rows[1][2])


if __name__ == "__main__":
    unittest.main()
