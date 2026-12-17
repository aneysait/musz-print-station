from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

TOOLS_DIR = Path(__file__).resolve().parent.parent / "tools"
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import sync_print_jobs as spj


class SyncPrintJobsTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.out_dir = self.root / "PrintStation"
        self.state_path = self.root / "state" / "sync_state.json"

    def test_plan_single_file_and_copies_and_multi_file(self) -> None:
        single = {
            "id": 1,
            "code": "SZ-001",
            "upload_digest": "abc123",
            "files": [
                {
                    "role": "primary",
                    "file_name": "Sensor Bracket.stl",
                    "file_path": "/uploads/1_bracket.stl",
                    "actual_size": 1000,
                    "copies": 1,
                }
            ],
            "sliced": None,
        }
        plans = spj.plan_job_targets(single, self.out_dir)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0]["dest_path"], self.out_dir / "SZ-001_Sensor_Bracket.stl")
        self.assertEqual(plans[0]["digest"], "abc123")

        # Case-insensitive macOS collision guard (Part.stl vs part.stl)
        case_multi = {
            "id": 2,
            "code": "SZ-002",
            "upload_digest": "case123",
            "files": [
                {"role": "primary", "file_name": "Part.stl", "file_path": "/uploads/a.stl", "actual_size": 100, "copies": 1},
                {"role": "extra", "file_name": "part.stl", "file_path": "/uploads/b.stl", "actual_size": 120, "copies": 1},
            ],
            "sliced": None,
        }
        cplans = spj.plan_job_targets(case_multi, self.out_dir)
        self.assertEqual(len({p["dest_path"].name.casefold() for p in cplans}), 2)

        multi = {
            "id": 90,
            "code": "SZ-090",
            "upload_digest": "def456",
            "files": [
                {
                    "role": "primary",
                    "file_name": "part.stl",
                    "file_path": "/uploads/a.stl",
                    "actual_size": 500,
                    "copies": 2,
                },
                {
                    "role": "extra",
                    "file_name": "part.stl",
                    "file_path": "/uploads/b.stl",
                    "actual_size": 600,
                    "copies": 2,
                },
            ],
            "sliced": {
                "role": "sliced",
                "file_name": "SZ-090_part_X2D.3mf",
                "file_path": "/uploads/c.3mf",
                "actual_size": 900,
                "copies": 1,
            },
        }
        m_plans = spj.plan_job_targets(multi, self.out_dir)
        self.assertEqual(len(m_plans), 3)
        self.assertEqual(m_plans[0]["dest_path"], self.out_dir / "SZ-090_files" / "SZ-090_part_x2.stl")
        self.assertEqual(m_plans[1]["dest_path"], self.out_dir / "SZ-090_files" / "SZ-090_part_x2_2.stl")
        self.assertEqual(m_plans[2]["dest_path"], self.out_dir / "sliced" / "SZ-090_part_X2D.3mf")
        self.assertEqual(m_plans[0]["digest"], "")

    def test_detect_socks_proxy_parsing(self) -> None:
        sample_on = """<dictionary> {
          SOCKSEnable : 1
          SOCKSPort : 16005
          SOCKSProxy : 127.0.0.1
        }"""
        with patch.object(spj.subprocess, "check_output", return_value=sample_on):
            self.assertEqual(spj.detect_socks_proxy(), ("127.0.0.1", 16005))

        sample_off = "<dictionary> {\n  SOCKSEnable : 0\n}"
        with patch.object(spj.subprocess, "check_output", return_value=sample_off):
            self.assertIsNone(spj.detect_socks_proxy())

    def test_sync_once_skips_initial_notify_and_dedups_digest_and_notifies_new(self) -> None:
        payload_initial = {
            "max_id": 95,
            "jobs": [
                {
                    "id": 95,
                    "code": "SZ-095",
                    "track": "fdm",
                    "status": "queued",
                    "upload_digest": "samehash",
                    "files": [
                        {
                            "role": "primary",
                            "file_name": "benchy.stl",
                            "file_path": "/uploads/95.stl",
                            "actual_size": 12,
                            "copies": 1,
                        }
                    ],
                    "sliced": None,
                },
                {
                    "id": 94,
                    "code": "SZ-094",
                    "track": "sla",
                    "status": "queued",
                    "upload_digest": "samehash",
                    "files": [
                        {
                            "role": "primary",
                            "file_name": "benchy.stl",
                            "file_path": "/uploads/94.stl",
                            "actual_size": 12,
                            "copies": 1,
                        }
                    ],
                    "sliced": None,
                },
            ],
        }

        def fake_dl(**kwargs):
            kwargs["dest_path"].parent.mkdir(parents=True, exist_ok=True)
            kwargs["dest_path"].write_bytes(b"0123456789ab")
            return True, 12, 0.2, "zstd"

        with (
            patch.object(spj, "fetch_active_jobs", return_value=(payload_initial, "direct", None)),
            patch.object(spj, "download_file_resumable", side_effect=fake_dl) as dl_mock,
            patch.object(spj, "notify_macos") as notify_mock,
        ):
            stats = spj.sync_once(
                ssh_host="print-station-vps",
                ssh_config=Path("/dev/null"),
                remote_db="/db",
                remote_uploads="/uploads",
                out_dir=self.out_dir,
                state_path=self.state_path,
                statuses=("queued",),
                include_sliced=False,
                notify=True,
                all_hours=True,
            )
            self.assertEqual(stats["downloaded"], 1)
            self.assertEqual(stats["copied"], 1)
            self.assertEqual(dl_mock.call_count, 1)
            notify_mock.assert_not_called()
            self.assertTrue((self.out_dir / "SZ-095_benchy.stl").exists())
            self.assertTrue((self.out_dir / "SZ-094_benchy.stl").exists())

        # Deleting a downloaded file must NOT trigger a re-download; new job #96 MUST download & notify.
        (self.out_dir / "SZ-095_benchy.stl").unlink()
        payload_next = {
            "max_id": 96,
            "jobs": [
                {
                    "id": 96,
                    "code": "SZ-096",
                    "track": "fdm",
                    "status": "queued",
                    "upload_digest": "newhash",
                    "files": [
                        {
                            "role": "primary",
                            "file_name": "bracket.stl",
                            "file_path": "/uploads/96.stl",
                            "actual_size": 12,
                            "copies": 1,
                        }
                    ],
                    "sliced": None,
                },
                *payload_initial["jobs"],
            ],
        }

        with (
            patch.object(spj, "fetch_active_jobs", return_value=(payload_next, "direct", None)),
            patch.object(spj, "download_file_resumable", side_effect=fake_dl) as dl_mock2,
            patch.object(spj, "notify_macos") as notify_mock2,
        ):
            stats2 = spj.sync_once(
                ssh_host="print-station-vps",
                ssh_config=Path("/dev/null"),
                remote_db="/db",
                remote_uploads="/uploads",
                out_dir=self.out_dir,
                state_path=self.state_path,
                statuses=("queued",),
                include_sliced=False,
                notify=True,
                all_hours=True,
            )
            self.assertEqual(stats2["downloaded"], 1)
            self.assertEqual(stats2["skipped"], 2)
            self.assertEqual(dl_mock2.call_count, 1)
            notify_mock2.assert_called_once()
            self.assertIn("SZ-096", notify_mock2.call_args[0][0])
            self.assertFalse((self.out_dir / "SZ-095_benchy.stl").exists())
            self.assertTrue((self.out_dir / "SZ-096_bracket.stl").exists())


if __name__ == "__main__":
    unittest.main()
