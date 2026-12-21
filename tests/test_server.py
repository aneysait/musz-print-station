from __future__ import annotations

import http.client
import io
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bambu_cloud import _apply_telemetry_to_db, _refresh_cloud_preview
from db import format_iso, parse_iso, utc_now
from preflight import inspect_stl
from server import UPLOAD_CHUNK_BYTES, create_server


def _box_triangles(x0: float, y0: float, z0: float, x1: float, y1: float, z1: float) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]:
    """Return 12 outward-oriented triangles for an axis-aligned box."""
    p000 = (x0, y0, z0)
    p100 = (x1, y0, z0)
    p110 = (x1, y1, z0)
    p010 = (x0, y1, z0)
    p001 = (x0, y0, z1)
    p101 = (x1, y0, z1)
    p111 = (x1, y1, z1)
    p011 = (x0, y1, z1)
    return [
        # Bottom (-Z)
        (p000, p010, p110), (p000, p110, p100),
        # Top (+Z)
        (p001, p101, p111), (p001, p111, p011),
        # Front (-Y)
        (p000, p100, p101), (p000, p101, p001),
        # Back (+Y)
        (p010, p011, p111), (p010, p111, p110),
        # Left (-X)
        (p000, p001, p011), (p000, p011, p010),
        # Right (+X)
        (p100, p110, p111), (p100, p111, p101),
    ]


def build_binary_stl(tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]) -> bytes:
    header = b"musz test binary stl".ljust(80, b"\x00")
    out = bytearray(header)
    out.extend(struct.pack("<I", len(tris)))
    for v0, v1, v2 in tris:
        out.extend(struct.pack("<12fH", 0.0, 0.0, 0.0, *v0, *v1, *v2, 0))
    return bytes(out)


def build_ascii_stl(tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]) -> bytes:
    lines = ["solid test_part"]
    for v0, v1, v2 in tris:
        lines.append("  facet normal 0 0 0")
        lines.append("    outer loop")
        lines.append(f"      vertex {v0[0]} {v0[1]} {v0[2]}")
        lines.append(f"      vertex {v1[0]} {v1[1]} {v1[2]}")
        lines.append(f"      vertex {v2[0]} {v2[1]} {v2[2]}")
        lines.append("    endloop")
        lines.append("  endfacet")
    lines.append("endsolid test_part")
    return ("\n".join(lines) + "\n").encode("ascii")


def encode_multipart(
    fields: dict[str, str],
    files: list[tuple[str, str, bytes, str]] | None = None,
    boundary: str = "----MuszTestBoundary987654",
) -> tuple[str, bytes]:
    lines: list[bytes] = []
    b_bytes = boundary.encode("ascii")
    for name, value in fields.items():
        lines.append(b"--" + b_bytes)
        lines.append(
            f'Content-Disposition: form-data; name="{name}"'.encode("utf-8")
        )
        lines.append(b"")
        lines.append(value.encode("utf-8"))
    for field_name, filename, content, ctype in files or []:
        lines.append(b"--" + b_bytes)
        lines.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{filename}"'.encode("utf-8")
        )
        lines.append(f"Content-Type: {ctype}".encode("ascii"))
        lines.append(b"")
        lines.append(content)
    lines.append(b"--" + b_bytes + b"--")
    lines.append(b"")
    body = b"\r\n".join(lines)
    return f"multipart/form-data; boundary={boundary}", body


class PrintStationServerTests(unittest.TestCase):
    proxy_key = "fixture-current"
    previous_proxy_key = "fixture-previous"

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="musz_test_")
        self.tmp_path = Path(self._tmpdir.name)
        self.data_dir = self.tmp_path / "data"
        self.config_path = self.tmp_path / "cfg" / "config.json"
        self.static_dir = self.tmp_path / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)

        # Minimal fixture HTML and static assets for __BASE__ and MIME checks.
        (self.static_dir / "index.html").write_text(
            '<!doctype html><html><head><link rel="stylesheet" href="__BASE__/static/app.css"></head><body>mushenzhen</body></html>',
            encoding="utf-8",
        )
        (self.static_dir / "admin.html").write_text(
            '<!doctype html><html><head><script src="__BASE__/static/admin.js"></script></head><body>admin</body></html>',
            encoding="utf-8",
        )
        (self.static_dir / "app.css").write_text(
            '@font-face{src:url("__BASE__/static/font.ttf")}body{color:#212121;}',
            encoding="utf-8",
        )
        (self.static_dir / "admin.js").write_text("console.log('ok');", encoding="utf-8")
        (self.static_dir / "logo.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
        (self.static_dir / "font.ttf").write_bytes(b"\x00\x01\x00\x00TTF")
        (self.static_dir / "font.woff2").write_bytes(b"wOF2DATA")
        (self.static_dir / "printer.webp").write_bytes(b"RIFF\x10\x00\x00\x00WEBPdata")
        (self.static_dir / "guide.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")

        with patch.dict(
            os.environ,
            {"MUSZ_PRINT_PROXY_KEY": f" {self.proxy_key}, ,{self.previous_proxy_key} "},
        ):
            self.httpd, self.admin_pin = create_server(
                host="127.0.0.1",
                port=0,
                data_dir=self.data_dir,
                config_path=self.config_path,
                static_dir=self.static_dir,
            )
        assert self.admin_pin is not None
        # Fresh DB generates a random 4-digit station code; pin to "4829" for deterministic legacy tests.
        self.initial_station_code = self.httpd.db.get_settings(include_secret=True)["station_code"]
        self.httpd.db.update_settings({"station_code": "4829"})
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self._thread.join(timeout=5)
        self._tmpdir.cleanup()

    def request(
        self,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        client_ip: str = "198.51.100.10",
        proxy_key: str | None = proxy_key,
    ) -> tuple[int, dict[str, str], bytes]:
        req_headers = {"X-Forwarded-For": client_ip}
        if proxy_key is not None:
            req_headers["X-Mu-Machines-Key"] = proxy_key
        if headers:
            req_headers.update(headers)
        if json_body is not None:
            body = json.dumps(json_body).encode("utf-8")
            req_headers.setdefault("Content-Type", "application/json")
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=req_headers)
            resp = conn.getresponse()
            raw = resp.read()
            hdrs = {k.lower(): v for k, v in resp.getheaders()}
            return resp.status, hdrs, raw
        finally:
            conn.close()

    def login_admin(
        self,
        *,
        prefix: str = "",
        extra_headers: dict[str, str] | None = None,
        client_ip: str = "198.51.100.200",
    ) -> tuple[str, dict[str, str]]:
        st, hdrs, raw = self.request(
            "POST",
            f"{prefix}/api/admin/login",
            json_body={"pin": self.admin_pin},
            headers=extra_headers,
            client_ip=client_ip,
        )
        self.assertEqual(st, 200, raw.decode("utf-8", errors="replace"))
        set_cookie = hdrs.get("set-cookie", "")
        cookie_pair = set_cookie.split(";", 1)[0]
        self.assertTrue(cookie_pair.startswith("musz_admin="))
        return cookie_pair, hdrs

    def confirm_plate_clear(self, cookie: str, printer_id: str) -> None:
        status, _, result = self.request(
            "PATCH", f"/api/admin/printers/{printer_id}",
            json_body={"confirm_plate_clear": True}, headers={"Cookie": cookie},
        )
        self.assertEqual(status, 200, result)
        self.assertIsNotNone(json.loads(result)["printer"]["plate_cleared_at"])

    def assert_security_headers(self, hdrs: dict[str, str]) -> None:
        self.assertEqual(hdrs.get("x-content-type-options"), "nosniff")
        self.assertEqual(hdrs.get("referrer-policy"), "no-referrer")
        self.assertEqual(hdrs.get("x-frame-options"), "DENY")
        csp = hdrs.get("content-security-policy", "")
        self.assertIn("default-src 'self'", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("object-src 'none'", csp)

    # ------------------------------------------------------------------
    # Tests
    # ------------------------------------------------------------------

    def test_config_auto_creation_permissions(self) -> None:
        self.assertTrue(self.config_path.is_file())
        self.assertRegex(self.admin_pin, r"^\d{6}$")
        mode = stat.S_IMODE(os.stat(self.config_path).st_mode)
        self.assertEqual(mode, 0o600)

    def test_proxy_gate(self) -> None:
        paths = (
            "/",
            "/musz-print",
            "/musz-print/",
            "/musz-print/static/app.css",
            "/musz-print/api/health",
            "/musz-print/api/jobs",
            "/musz-print/admin",
        )
        for method in ("GET", "HEAD", "POST", "PATCH", "PUT", "DELETE", "OPTIONS", "TRACE", "CONNECT"):
            for path in paths:
                for key in (None, "wrong-fixture-key"):
                    with self.subTest(method=method, path=path, header_present=key is not None):
                        status, headers, body = self.request(method, path, proxy_key=key)
                        self.assertEqual((status, body), (404, b""))
                        self.assertEqual(headers.get("cache-control"), "no-store")
                        self.assertEqual(headers.get("content-length"), "0")
                        self.assertNotIn("location", headers)

        for key in (self.proxy_key, self.previous_proxy_key):
            status, _, _ = self.request("GET", "/musz-print/", proxy_key=key)
            self.assertEqual(status, 200)
        status, _, _ = self.request("TRACE", "/musz-print/", proxy_key=self.proxy_key)
        self.assertEqual(status, 501)

    def test_proxy_gate_precedes_continue_and_upload_body(self) -> None:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=2)
        self.addCleanup(conn.close)
        conn.request(
            "POST",
            "/musz-print/api/jobs",
            headers={"Expect": "100-continue", "Content-Length": "4096"},
        )
        response = conn.getresponse()
        self.assertEqual((response.status, response.read()), (404, b""))
        self.assertEqual(response.getheader("Connection"), "close")

    def test_proxy_gate_fails_closed_without_key(self) -> None:
        for configured in (None, " , "):
            with self.subTest(key_set=configured is not None), patch.dict(os.environ):
                if configured is None:
                    os.environ.pop("MUSZ_PRINT_PROXY_KEY", None)
                else:
                    os.environ["MUSZ_PRINT_PROXY_KEY"] = configured
                with self.assertLogs("musz-print-station", level="WARNING") as logs:
                    server, _ = create_server(
                        host="127.0.0.1",
                        port=0,
                        data_dir=self.tmp_path / "closed",
                        config_path=self.config_path,
                        static_dir=self.static_dir,
                    )
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=2)
                try:
                    conn.request("GET", "/musz-print/", headers={"X-Mu-Machines-Key": self.proxy_key})
                    response = conn.getresponse()
                    self.assertEqual((response.status, response.read()), (404, b""))
                    self.assertEqual([record.getMessage() for record in logs.records], ["proxy key missing"])
                finally:
                    conn.close()
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)

    def test_health_state_prefixes_and_static_serving(self) -> None:
        for prefix in ("", "/musz-print"):
            st, hdrs, raw = self.request("GET", f"{prefix}/api/health")
            self.assertEqual(st, 200)
            self.assert_security_headers(hdrs)
            data = json.loads(raw)
            self.assertTrue(data["ok"])
            self.assertEqual(data["service"], "musz-print-station")

            st, hdrs, raw = self.request("GET", f"{prefix}/api/state")
            self.assertEqual(st, 200)
            self.assert_security_headers(hdrs)
            state = json.loads(raw)
            self.assertEqual(len(state["printers"]), 5)
            self.assertEqual([p["id"] for p in state["printers"]], ["01-amber", "02-cobalt", "03-jade", "04-ruby", "05-quartz"])
            self.assertNotIn("station_code", state["settings"])
            self.assertIn("Grey V5", state["presets"]["resins"])
            self.assertIn("PLA Black", state["presets"]["filaments"])

        # Exact /musz-print without trailing slash -> 307 to /musz-print/
        st, hdrs, _ = self.request("GET", "/musz-print")
        self.assertEqual(st, 307)
        self.assertEqual(hdrs.get("location"), "/musz-print/")
        self.assert_security_headers(hdrs)

        # __BASE__ substitution in HTML
        st, _, raw_root = self.request(
            "GET",
            "/",
            headers={"Host": "fixture.ts.net", "X-Forwarded-Prefix": "//fixture.ts.net"},
        )
        self.assertEqual(st, 200)
        self.assertIn(b'href="/musz-print/static/app.css"', raw_root)
        self.assertNotIn(b"fixture.ts.net", raw_root)

        st, hdrs_pref, raw_pref = self.request("GET", "/musz-print/")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs_pref.get("cache-control"), "private, no-store")
        self.assertIn(b'href="/musz-print/static/app.css"', raw_pref)

        st, hdrs_admin, raw_admin = self.request("GET", "/musz-print/admin")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs_admin.get("cache-control"), "private, no-store")
        self.assertIn(b'src="/musz-print/static/admin.js"', raw_admin)

        st, _, raw_admin_root = self.request("GET", "/admin")
        self.assertEqual(st, 200)
        self.assertIn(b'src="/musz-print/static/admin.js"', raw_admin_root)

        # Static MIME types & Cache-Control
        checks = [
            ("/static/app.css", "text/css", "public, max-age=3600"),
            ("/static/app.css?v=11", "text/css", "public, max-age=31536000, immutable"),
            ("/musz-print/static/admin.js", "application/javascript", "public, max-age=3600"),
            ("/musz-print/static/admin.js?v=4", "application/javascript", "public, max-age=31536000, immutable"),
            ("/musz-print/static/logo.svg", "image/svg+xml", "public, max-age=31536000, immutable"),
            ("/static/font.ttf", "font/ttf", "public, max-age=31536000, immutable"),
            ("/musz-print/static/font.woff2?v=11", "font/woff2", "public, max-age=31536000, immutable"),
            ("/musz-print/static/printer.webp?v=11", "image/webp", "public, max-age=31536000, immutable"),
            ("/static/guide.pdf", "application/pdf", "public, max-age=3600"),
        ]
        for path, mime_prefix, expected_cc in checks:
            st, hdrs, raw = self.request("GET", path)
            self.assertEqual(st, 200, path)
            self.assertTrue(hdrs["content-type"].startswith(mime_prefix), f"{path}: {hdrs['content-type']}")
            self.assertEqual(hdrs["cache-control"], expected_cc, path)
            self.assert_security_headers(hdrs)
            if mime_prefix == "text/css":
                self.assertIn(b'url("/musz-print/static/font.ttf")', raw)

        # Versioned static asset still requires X-Mu-Machines-Key
        st_unauth, hdrs_unauth, body_unauth = self.request(
            "GET", "/musz-print/static/app.css?v=11", proxy_key=None
        )
        self.assertEqual((st_unauth, body_unauth), (404, b""))
        self.assertEqual(hdrs_unauth.get("cache-control"), "no-store")

        # Traversal blocked
        st, _, _ = self.request("GET", "/static/%2e%2e/server.py")
        self.assertEqual(st, 403)
        st, _, _ = self.request("GET", "/musz-print/static/../data/print_queue.sqlite3")
        self.assertEqual(st, 403)

    def test_admin_marks_manual_jobs_ready_and_protects_unlinked_runs(self) -> None:
        db = self.httpd.db
        job, _ = db.create_job(
            track="fdm", maker_name="Fixture", contact="", part_name="Manual FDM",
            material="Green", time_bucket="<1h", delivery_mode="usb",
        )
        job_id, code = job["id"], job["code"]
        route = f"/api/admin/jobs/{job_id}/status"
        manual = {"status": "ready", "manual_completion": True}
        self.assertEqual(self.request("POST", route, json_body=manual)[0], 401)
        cookie, _ = self.login_admin()
        headers = {"Cookie": cookie}

        db.update_job_status(job_id, "cancelled")
        cache = {}
        _apply_telemetry_to_db(db.db_path, "03-jade", {
            "gcode_state": "RUNNING", "subtask_name": f"{code}_manual.stl",
            "subtask_id": 71, "mc_remaining_time": 10,
        }, cache)
        status, _, result = self.request("POST", route, json_body=manual, headers=headers)
        self.assertEqual(status, 409, result)
        self.assertEqual(db.get_admin_state()["history"][0]["status"], "cancelled")

        _apply_telemetry_to_db(db.db_path, "03-jade", {
            "gcode_state": "FINISH", "subtask_name": f"{code}_manual.stl", "subtask_id": 71,
        }, cache)
        status, _, result = self.request("POST", route, json_body=manual, headers=headers)
        self.assertEqual(status, 200, result)
        ready = json.loads(result)["job"]
        self.assertEqual(ready["status"], "ready")
        self.assertIsNotNone(ready["completed_at"])
        self.assertIsNone(ready["started_at"])
        self.assertIsNone(ready["printer_id"])
        jade = next(p for p in db.get_public_state()["printers"] if p["id"] == "03-jade")
        self.assertEqual(jade["status"], "done_clear_bed")
        self.assertFalse(jade["plate_cleared_at"])

        assigned_job, _ = db.create_job(
            track="fdm", maker_name="Fixture", contact="", part_name="Manual assignment",
            material="Green", time_bucket="<1h", delivery_mode="usb",
        )
        self.confirm_plate_clear(cookie, "01-amber")
        db.start_job(assigned_job["id"], printer_id="01-amber", est_minutes=35)
        _apply_telemetry_to_db(db.db_path, "01-amber", {
            "gcode_state": "RUNNING", "subtask_name": "unrelated_manual.stl",
            "subtask_id": 72, "mc_remaining_time": 30,
        }, cache)
        status, _, result = self.request(
            "POST", f"/api/admin/jobs/{assigned_job['id']}/status", json_body=manual, headers=headers,
        )
        self.assertEqual(status, 200, result)
        result = json.loads(result)
        self.assertEqual(result["job"]["status"], "ready")
        self.assertIsNone(result["job"]["started_at"])
        self.assertEqual(result["printer"]["status"], "printing")
        self.assertIsNone(result["printer"]["active_job_id"])
        self.assertEqual(result["printer"]["telemetry"]["subtask_id"], "72")

    def test_admin_marks_an_assigned_resin_batch_ready_without_starting_it(self) -> None:
        from formlabs_cloud import _apply_formlabs_telemetry_to_db

        db = self.httpd.db
        names = ("Manual slate", "Manual second model")
        job_ids = [db.create_job(
            track="sla", maker_name="Fixture", contact="", part_name=name,
            material="Grey V5", time_bucket="<1h", delivery_mode="usb",
        )[0]["id"] for name in names]
        batch = db.create_batch(printer_id="04-ruby", resin="Grey V5", job_ids=job_ids)["batch"]
        self.assertEqual(batch["status"], "assigned")
        cookie, _ = self.login_admin()
        headers = {"Cookie": cookie}
        manual = {"status": "ready", "manual_completion": True}
        lone = f"/api/admin/jobs/{job_ids[0]}/status"
        route = f"/api/admin/batches/{batch['id']}/stage"
        self.assertEqual(self.request("POST", lone, json_body=manual, headers=headers)[0], 409)
        self.assertEqual(self.request("POST", route, json_body={"status": "ready"}, headers=headers)[0], 409)

        report = {
            "status": "PRINTING", "last_modified": format_iso(utc_now()),
            "current_print_run": {"name": batch["code"], "status": "PRINTING"},
        }
        _apply_formlabs_telemetry_to_db(db.db_path, "04-ruby", {"printer_status": report})
        self.assertEqual(self.request("POST", route, json_body=manual, headers=headers)[0], 409)

        report.update(status="FINISHED", current_print_run=None, last_modified=format_iso(utc_now()))
        _apply_formlabs_telemetry_to_db(db.db_path, "04-ruby", {"printer_status": report})
        status, _, result = self.request("POST", route, json_body=manual, headers=headers)
        self.assertEqual(status, 200, result)
        result = json.loads(result)
        self.assertEqual(result["batch"]["status"], "ready")
        self.assertIsNone(result["batch"]["started_at"])
        self.assertEqual([(job["id"], job["status"]) for job in result["jobs"]], [(job_id, "ready") for job_id in job_ids])
        self.assertTrue(all(job["completed_at"] and not job["started_at"] for job in result["jobs"]))
        self.assertEqual(result["printer"]["physical_status"], "done_clear_bed")
        self.assertIsNone(result["printer"]["active_batch_id"])

    def test_chunked_submission_resumes_and_reuses_its_ticket(self) -> None:
        self.httpd.db.update_settings({"require_station_code": False})
        model = build_binary_stl(_box_triangles(0, 0, 0, 10, 10, 10) * 1200)
        content_type, upload = encode_multipart({
            "track": "fdm", "maker_name": "Fixture", "contact": "fixture",
            "part_name": "Resumed upload", "material": "PLA", "time_bucket": "<1h", "delivery_mode": "upload",
        }, [("file", "sample.stl", model, "application/octet-stream")])
        token = "0123456789abcdef0123456789abcdef"
        finish = {"token": token, "content_type": content_type}

        def send_part(offset: int, data: bytes) -> tuple[int, dict[str, Any]]:
            mime, body = encode_multipart(
                {"token": token, "offset": str(offset), "total": str(len(upload))},
                [("part", "part", data, "application/octet-stream")],
                boundary="----OuterUploadBoundary42",
            )
            status, _, result = self.request(
                "POST", "/api/jobs/upload-part", body=body, headers={"Content-Type": mime}
            )
            return status, json.loads(result)

        first = upload[:UPLOAD_CHUNK_BYTES]
        self.assertEqual(send_part(0, first), (200, {"received": UPLOAD_CHUNK_BYTES}))
        self.assertEqual(send_part(0, first), (200, {"received": UPLOAD_CHUNK_BYTES}))
        self.assertEqual(send_part(UPLOAD_CHUNK_BYTES, b"incomplete")[0], 400)
        self.assertEqual(self.request("POST", "/api/jobs/finish-upload", json_body=finish)[0], 409)
        self.assertEqual(send_part(UPLOAD_CHUNK_BYTES, upload[UPLOAD_CHUNK_BYTES:]), (200, {"received": len(upload)}))
        status, _, first_receipt = self.request("POST", "/api/jobs/finish-upload", json_body=finish)
        self.assertEqual(status, 201, first_receipt)
        status, _, second_receipt = self.request("POST", "/api/jobs/finish-upload", json_body=finish)
        self.assertEqual(status, 200, second_receipt)
        self.assertEqual(json.loads(first_receipt), json.loads(second_receipt))
        receipt = json.loads(second_receipt)
        job_id = receipt["job"]["id"]
        saved = self.httpd.db.get_job_file_info(job_id)
        self.assertEqual(Path(saved["file_path"]).read_bytes(), model)
        status, _, state = self.request("GET", "/api/state")
        self.assertEqual(status, 200)
        self.assertEqual(len(json.loads(state)["jobs"]["queued_fdm"]), 1)
        self.assertEqual(list(self.httpd.upload_parts_dir.glob("*.part")), [])
        self.assertEqual(self.request(
            "POST", f"/api/jobs/{job_id}/cancel", json_body={"cancel_token": receipt["cancel_token"]}
        )[0], 200)

    def test_station_code_fdm_submit_multipart_invalid_ext_and_oversize(self) -> None:
        # Wrong station code rejected when require_station_code is enabled
        self.httpd.db.update_settings({"require_station_code": True})
        st, _, _ = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Bracket",
                "material": "PLA Black",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "0000",
            },
            client_ip="198.51.100.11",
        )
        self.assertEqual(st, 403)

        # Valid JSON FDM submit
        st, _, raw = self.request(
            "POST",
            "/musz-print/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Motor Bracket",
                "material": "PLA Black",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.11",
        )
        self.assertEqual(st, 201, raw)
        res1 = json.loads(raw)
        self.assertEqual(res1["job"]["code"], "SZ-001")
        self.assertFalse(res1["job"]["has_file"])
        self.assertTrue(len(res1["cancel_token"]) >= 20)

        # Valid multipart upload with binary STL containing NUL + CRLF bytes
        binary_stl = b"solid\x00\xff\xfe\r\nTEST_BINARY_STL_DATA\r\nendsolid\r\n"
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Maya Lin",
                "contact": "@maya",
                "part_name": "Gear Box",
                "material": "PETG",
                "time_bucket": "1-3h",
                "delivery_mode": "upload",
                "station_code": "4829",
            },
            files=[("file", "../../gear box v2.STL", binary_stl, "application/octet-stream")],
        )
        st, _, raw = self.request(
            "POST",
            "/api/jobs",
            body=body,
            headers={"Content-Type": ct},
            client_ip="198.51.100.11",
        )
        self.assertEqual(st, 201, raw)
        res2 = json.loads(raw)
        job2 = res2["job"]
        self.assertEqual(job2["code"], "SZ-002")
        self.assertTrue(job2["has_file"])
        self.assertEqual(job2["file_name"], "gear_box_v2.stl")
        self.assertEqual(job2["file_size"], len(binary_stl))

        # Verify uploaded file permission is 0600 on disk
        upload_files = list((self.data_dir / "uploads").iterdir())
        self.assertEqual(len(upload_files), 1)
        self.assertEqual(stat.S_IMODE(os.stat(upload_files[0]).st_mode), 0o600)

        # Verify admin can download exact binary bytes
        cookie, _ = self.login_admin()
        st, hdrs, dl_bytes = self.request(
            "GET",
            f"/api/admin/jobs/{job2['id']}/file",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(dl_bytes, binary_stl)
        self.assertIn('filename="SZ-002_gear_box_v2.stl"', hdrs.get("content-disposition", ""))

        # Invalid extension rejected (.exe)
        ct_bad, body_bad = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Mallory",
                "contact": "@m",
                "part_name": "Bad",
                "material": "PLA Any",
                "time_bucket": "<1h",
                "delivery_mode": "upload",
                "station_code": "4829",
            },
            files=[("file", "payload.exe", b"MZ...", "application/octet-stream")],
        )
        st, _, _ = self.request(
            "POST",
            "/api/jobs",
            body=body_bad,
            headers={"Content-Type": ct_bad},
            client_ip="198.51.100.12",
        )
        self.assertEqual(st, 400)
        self.assertEqual(len(list((self.data_dir / "uploads").iterdir())), 1)

        # Oversize Content-Length (> 30 MB) rejected BEFORE reading into memory
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            conn.putrequest("POST", "/api/jobs")
            conn.putheader("Content-Type", "multipart/form-data; boundary=abc")
            conn.putheader("Content-Length", str(31 * 1024 * 1024))
            conn.putheader("X-Forwarded-For", "198.51.100.13")
            conn.putheader("X-Mu-Machines-Key", self.proxy_key)
            conn.endheaders()
            resp = conn.getresponse()
            self.assertEqual(resp.status, 413)
        finally:
            conn.close()

    def test_self_cancel_valid_invalid_and_printing_conflict(self) -> None:
        st, _, raw = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Leo",
                "contact": "@leo",
                "part_name": "Clip",
                "material": "PLA White",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.20",
        )
        self.assertEqual(st, 201)
        data = json.loads(raw)
        job_id = data["job"]["id"]
        token = data["cancel_token"]

        # Wrong token -> 403
        st, _, _ = self.request(
            "POST",
            f"/api/jobs/{job_id}/cancel",
            json_body={"cancel_token": "wrong-token"},
        )
        self.assertEqual(st, 403)

        # Valid token while queued -> 200
        st, _, raw_c = self.request(
            "POST",
            f"/api/jobs/{job_id}/cancel",
            json_body={"cancel_token": token},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw_c)["job"]["status"], "cancelled")

        # Second cancel (no longer queued) -> 409
        st, _, _ = self.request(
            "POST",
            f"/api/jobs/{job_id}/cancel",
            json_body={"cancel_token": token},
        )
        self.assertEqual(st, 409)

        # An assigned job must be released by an operator.
        st, _, raw2 = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Leo",
                "contact": "@leo",
                "part_name": "Clip 2",
                "material": "PLA White",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.20",
        )
        d2 = json.loads(raw2)
        cookie, _ = self.login_admin()
        self.confirm_plate_clear(cookie, "01-amber")
        st, _, _ = self.request(
            "POST",
            f"/api/admin/jobs/{d2['job']['id']}/start",
            json_body={"printer_id": "01-amber", "est_minutes": 45},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)

        st, _, _ = self.request(
            "POST",
            f"/api/jobs/{d2['job']['id']}/cancel",
            json_body={"cancel_token": d2["cancel_token"]},
        )
        self.assertEqual(st, 409)

    def test_sla_resin_rules_batching_zip_and_atomic_stage_transitions(self) -> None:
        # SLA without resin_rules_ok rejected
        st, _, _ = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "sla",
                "maker_name": "Vee",
                "contact": "@vee",
                "part_name": "Lens Ring",
                "material": "Grey V5",
                "time_bucket": "1-3h",
                "delivery_mode": "usb",
                "station_code": "4829",
                "resin_rules_ok": False,
            },
            client_ip="198.51.100.30",
        )
        self.assertEqual(st, 400)

        # Submit 2 SLA jobs with files + 1 USB SLA job
        stl_a = build_binary_stl(_box_triangles(0, 0, 0, 28, 16, 9))
        form_b = b"SLA_PART_B_FORM_BYTES_67890"

        ct_a, body_a = encode_multipart(
            fields={
                "track": "sla",
                "maker_name": "Alice Wu",
                "contact": "@alice",
                "part_name": "Housing A",
                "material": "Grey V5",
                "time_bucket": "1-3h",
                "delivery_mode": "upload",
                "station_code": "4829",
                "resin_rules_ok": "true",
            },
            files=[("file", "housing_a.stl", stl_a, "application/octet-stream")],
        )
        st, _, raw_a = self.request(
            "POST", "/api/jobs", body=body_a, headers={"Content-Type": ct_a}, client_ip="198.51.100.30"
        )
        self.assertEqual(st, 201, raw_a)
        job_a = json.loads(raw_a)["job"]
        self.assertTrue(job_a["has_preview"])
        st, hdrs, png = self.request("GET", f"/api/jobs/{job_a['id']}/preview")
        self.assertEqual((st, hdrs["content-type"]), (200, "image/png"))
        self.assertEqual(struct.unpack(">II", png[16:24]), (320, 240))

        ct_b, body_b = encode_multipart(
            fields={
                "track": "sla",
                "maker_name": "Bob Li",
                "contact": "@bob",
                "part_name": "Lens B",
                "material": "Grey V5",
                "time_bucket": "3-6h",
                "delivery_mode": "upload",
                "station_code": "4829",
                "resin_rules_ok": "1",
            },
            files=[("file", "lens_b.form", form_b, "application/octet-stream")],
        )
        st, _, raw_b = self.request(
            "POST", "/api/jobs", body=body_b, headers={"Content-Type": ct_b}, client_ip="198.51.100.30"
        )
        self.assertEqual(st, 201, raw_b)
        job_b = json.loads(raw_b)["job"]

        st, _, raw_c = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "sla",
                "maker_name": "Cara",
                "contact": "@cara",
                "part_name": "Cap C",
                "material": "Grey V5",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
                "resin_rules_ok": True,
            },
            client_ip="198.51.100.30",
        )
        self.assertEqual(st, 201, raw_c)
        job_c = json.loads(raw_c)["job"]

        cookie, _ = self.login_admin()

        # Pre-batch ZIP download via ?job_ids=
        st, hdrs, zip_raw = self.request(
            "GET",
            f"/musz-print/api/admin/batches/zip?job_ids={job_a['id']},{job_b['id']},{job_c['id']}",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(hdrs["content-type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_raw), "r") as zf:
            names = set(zf.namelist())
            self.assertIn(f"{job_a['code']}_Alice_Wu_housing_a.stl", names)
            self.assertIn(f"{job_b['code']}_Bob_Li_lens_b.form", names)
            self.assertEqual(zf.read(f"{job_a['code']}_Alice_Wu_housing_a.stl"), stl_a)
            self.assertEqual(zf.read(f"{job_b['code']}_Bob_Li_lens_b.form"), form_b)

        # Assign an SLA batch without starting its timer.
        job_ids = [job_a["id"], job_b["id"], job_c["id"]]
        st, _, raw_batch = self.request(
            "POST",
            "/api/admin/batches",
            json_body={
                "printer_id": "04-ruby",
                "resin": "Grey V5",
                "job_ids": job_ids,
                "est_minutes": 255,
            },
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 201, raw_batch)
        batch_data = json.loads(raw_batch)
        batch_id = batch_data["batch"]["id"]
        self.assertEqual(batch_data["batch"]["code"], "BATCH-01")
        self.assertEqual(batch_data["printer"]["active_batch_id"], batch_id)
        self.assertEqual([j["id"] for j in batch_data["jobs"]], job_ids)
        for item in [batch_data["batch"], batch_data["printer"], *batch_data["jobs"]]:
            self.assertEqual(item["status"], "assigned")
            self.assertIsNone(item["started_at"])
            self.assertIsNone(item["ends_at"])

        st, _, raw_state = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        state = json.loads(raw_state)
        self.assertEqual(state["jobs"]["queued_sla"], [])
        self.assertEqual([j["id"] for j in state["jobs"]["active"]], job_ids)
        self.assertEqual(state["batches"][0]["status"], "assigned")

        st, _, _ = self.request(
            "POST",
            "/api/admin/batches",
            json_body={"printer_id": "05-quartz", "resin": "Grey V5", "job_ids": job_ids},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 409)

        stage_url = f"/api/admin/batches/{batch_id}/stage"
        st, _, _ = self.request(
            "POST", stage_url, json_body={"status": "washing", "est_minutes": 20}, headers={"Cookie": cookie}
        )
        self.assertEqual(st, 409)

        # Batch-ID ZIP download
        st, _, zip_raw2 = self.request(
            "GET",
            f"/api/admin/batches/{batch_id}/zip",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        with zipfile.ZipFile(io.BytesIO(zip_raw2), "r") as zf:
            self.assertEqual(zf.read(f"{job_a['code']}_Alice_Wu_housing_a.stl"), stl_a)

        # Start the timer from the operator's confirmation, using the assigned duration.
        started = parse_iso(batch_data["batch"]["created_at"]) + timedelta(minutes=10)
        with patch("db.utc_now", return_value=started):
            st, _, raw_printing = self.request(
                "POST", stage_url, json_body={"status": "printing"}, headers={"Cookie": cookie}
            )
        self.assertEqual(st, 200, raw_printing)
        printing = json.loads(raw_printing)
        for item in [printing["batch"], printing["printer"], *printing["jobs"]]:
            self.assertEqual(item["status"], "printing")
            self.assertEqual(item["started_at"], format_iso(started))
            self.assertEqual(item["ends_at"], format_iso(started + timedelta(minutes=255)))

        st, _, raw_retry = self.request(
            "POST", stage_url, json_body={"status": "printing"}, headers={"Cookie": cookie}
        )
        self.assertEqual(st, 200, raw_retry)
        self.assertEqual(json.loads(raw_retry)["batch"], printing["batch"])
        st, _, _ = self.request("POST", stage_url, json_body={"status": "queued"}, headers={"Cookie": cookie})
        self.assertEqual(st, 409)

        # Atomic transitions: printing -> washing -> curing -> ready
        st, _, raw_w = self.request(
            "POST",
            f"/api/admin/batches/{batch_id}/stage",
            json_body={"status": "washing", "est_minutes": 20},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        dw = json.loads(raw_w)
        self.assertEqual(dw["batch"]["status"], "washing")
        self.assertEqual(dw["printer"]["status"], "washing")
        self.assertTrue(all(j["status"] == "washing" for j in dw["jobs"]))

        st, _, raw_cu = self.request(
            "POST",
            f"/api/admin/batches/{batch_id}/stage",
            json_body={"status": "curing", "est_minutes": 30},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        dcu = json.loads(raw_cu)
        self.assertEqual(dcu["batch"]["status"], "curing")
        self.assertEqual(dcu["printer"]["status"], "curing")
        self.assertTrue(all(j["status"] == "curing" for j in dcu["jobs"]))

        st, _, raw_r = self.request(
            "POST",
            f"/api/admin/batches/{batch_id}/stage",
            json_body={"status": "ready"},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        dr = json.loads(raw_r)
        self.assertEqual(dr["batch"]["status"], "ready")
        self.assertEqual(dr["printer"]["status"], "free")
        self.assertIsNone(dr["printer"]["active_batch_id"])
        self.assertTrue(all(j["status"] == "ready" for j in dr["jobs"]))

    def test_fdm_start_extend_eta_done_pickup_and_fleet_crud(self) -> None:
        st, _, raw_j = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Sam",
                "contact": "@sam",
                "part_name": "Chassis",
                "material": "PLA Black",
                "time_bucket": "1-3h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.40",
        )
        self.assertEqual(st, 201)
        job_id = json.loads(raw_j)["job"]["id"]

        cookie, _ = self.login_admin()

        st, _, raw_unconfirmed = self.request(
            "POST", f"/api/admin/jobs/{job_id}/start",
            json_body={"printer_id": "01-amber", "est_minutes": 90}, headers={"Cookie": cookie},
        )
        self.assertEqual(st, 409)
        self.assertIn(b"Confirm the build plate", raw_unconfirmed)
        self.confirm_plate_clear(cookie, "01-amber")

        # Assign the job on the Print Station. The device starts it after Send in Studio.
        st, _, raw_start = self.request(
            "POST",
            f"/api/admin/jobs/{job_id}/start",
            json_body={"printer_id": "01-amber", "est_minutes": 90},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        assigned = json.loads(raw_start)
        self.assertEqual(assigned["job"]["status"], "assigned")
        self.assertEqual(assigned["printer"]["status"], "assigned")
        self.assertIsNone(assigned["job"]["started_at"])
        self.assertIsNone(assigned["printer"]["ends_at"])
        self.assertIsNone(assigned["printer"]["plate_cleared_at"])

        cache = {}
        _apply_telemetry_to_db(self.httpd.db.db_path, "01-amber", {
            "gcode_state": "FINISH", "subtask_name": "previous plate", "mc_percent": 100,
            "layer_num": 310, "total_layer_num": 310,
        }, cache)
        _apply_telemetry_to_db(self.httpd.db.db_path, "01-amber", {
            "gcode_state": "RUNNING", "subtask_name": "SZ-999_other ticket",
        }, cache)
        st, _, raw_state = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        state = json.loads(raw_state)
        self.assertEqual(state["jobs"]["active"][0]["status"], "assigned")
        self.assertEqual(state["jobs"]["queued_fdm"], [])

        code = assigned["job"]["code"]
        _apply_telemetry_to_db(self.httpd.db.db_path, "01-amber", {
            "gcode_state": "PREPARE", "subtask_name": f"{code}_chassis", "mc_remaining_time": 90,
        }, cache)
        st, _, raw_state = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        state = json.loads(raw_state)
        started_job = state["jobs"]["active"][0]
        printer = next(p for p in state["printers"] if p["id"] == "01-amber")
        self.assertEqual(started_job["status"], "printing")
        self.assertEqual(printer["telemetry"]["job_code"], code)
        self.assertIsNone(printer["telemetry"]["percent"])
        self.assertIsNone(printer["telemetry"]["layer_num"])

        for gcode_state in ("PREPARE", "RUNNING", "PAUSE"):
            _apply_telemetry_to_db(self.httpd.db.db_path, "01-amber", {
                "gcode_state": gcode_state, "subtask_name": f"{code}_chassis", "mc_remaining_time": 90,
            }, cache)
            for status in ("queued", "ready", "picked_up", "failed", "cancelled"):
                with self.subTest(gcode_state=gcode_state, status=status):
                    st, _, error = self.request(
                        "POST", f"/api/admin/jobs/{job_id}/status",
                        json_body={"status": status, "clear_printer": True}, headers={"Cookie": cookie},
                    )
                    self.assertEqual(st, 409, error)
                    self.assertIn(b"This print is active.", error)
            with self.subTest(gcode_state=gcode_state, printer_status="free"):
                st, _, error = self.request(
                    "PATCH", "/api/admin/printers/01-amber",
                    json_body={"status": "free"}, headers={"Cookie": cookie},
                )
                self.assertEqual(st, 409, error)
                self.assertIn(b"This printer has an active print.", error)

        st, _, raw_state = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        state = json.loads(raw_state)
        self.assertEqual(state["jobs"]["active"][0]["id"], job_id)
        self.assertEqual(state["jobs"]["active"][0]["status"], "printing")
        printer = next(p for p in state["printers"] if p["id"] == "01-amber")
        self.assertEqual(printer["active_job_id"], job_id)
        orig_ends = parse_iso(printer["ends_at"])
        st, _, raw_printer = self.request(
            "PATCH", "/api/admin/printers/01-amber",
            json_body={"notes": "Checked the plate"}, headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200, raw_printer)
        edited = json.loads(raw_printer)["printer"]
        self.assertEqual(edited["status"], printer["status"])
        self.assertEqual(edited["active_job_id"], job_id)
        st, _, _ = self.request(
            "PATCH", "/api/admin/printers/01-amber",
            json_body={"confirm_plate_clear": True}, headers={"Cookie": cookie},
        )
        self.assertEqual(st, 409)

        # Cannot delete active printing printer (409)
        st, _, _ = self.request(
            "DELETE",
            "/api/admin/printers/01-amber",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 409)

        # Extend ETA by +25 minutes -> updates BOTH printer and active job
        st, _, raw_ext = self.request(
            "PATCH",
            "/api/admin/printers/01-amber",
            json_body={"extend_minutes": 25},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        new_ends = parse_iso(json.loads(raw_ext)["printer"]["ends_at"])
        self.assertEqual(int((new_ends - orig_ends).total_seconds()), 25 * 60)

        st, _, raw_state = self.request("GET", "/api/state")
        active_job = json.loads(raw_state)["jobs"]["active"][0]
        self.assertEqual(parse_iso(active_job["ends_at"]), new_ends)
        self.assertEqual(active_job["est_minutes"], 115)

        # Mark done (ready) with clear_printer=false -> done_clear_bed, then clear bed
        _apply_telemetry_to_db(self.httpd.db.db_path, "01-amber", {
            "gcode_state": "FINISH", "subtask_name": f"{code}_chassis", "mc_percent": 100,
        }, cache)
        st, _, raw_done = self.request(
            "POST",
            f"/api/admin/jobs/{job_id}/status",
            json_body={"status": "ready", "clear_printer": False},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw_done)["printer"]["status"], "done_clear_bed")

        st, _, raw_free = self.request(
            "PATCH",
            "/api/admin/printers/01-amber",
            json_body={"status": "free"},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw_free)["printer"]["status"], "free")

        # Mark picked_up
        st, _, _ = self.request(
            "POST",
            f"/api/admin/jobs/{job_id}/status",
            json_body={"status": "picked_up"},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)

        st, _, raw_admin_state = self.request(
            "GET", "/api/admin/state", headers={"Cookie": cookie}
        )
        admin_state = json.loads(raw_admin_state)
        self.assertEqual(admin_state["settings"]["station_code"], "4829")
        self.assertTrue(any(j["id"] == job_id and j["status"] == "picked_up" for j in admin_state["history"]))

        # Fleet CRUD: add -> patch -> delete
        st, _, raw_add = self.request(
            "POST",
            "/api/admin/printers",
            json_body={
                "id": "bambu-x1",
                "name": "Bambu X1C",
                "model": "Bambu Lab X1C",
                "track": "fdm",
                "material": "PETG",
            },
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 201)
        self.assertEqual(json.loads(raw_add)["printer"]["id"], "bambu-x1")

        st, _, raw_patch = self.request(
            "PATCH",
            "/api/admin/printers/bambu-x1",
            json_body={"material": "PLA Matte", "notes": "0.4mm nozzle"},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw_patch)["printer"]["material"], "PLA Matte")

        st, _, raw_del = self.request(
            "DELETE",
            "/api/admin/printers/bambu-x1",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(raw_del)["deleted_id"], "bambu-x1")

    def test_fdm_status_guards_allow_unmatched_and_stale_telemetry(self) -> None:
        db = self.httpd.db
        cookie, _ = self.login_admin()
        headers = {"Cookie": cookie}
        printer_id = "01-amber"
        fields = {
            "track": "fdm", "maker_name": "Sam", "contact": "@sam",
            "part_name": "Fixture", "material": "PLA Black",
            "time_bucket": "1-3h", "delivery_mode": "usb",
        }
        self.confirm_plate_clear(cookie, printer_id)
        assigned, _ = db.create_job(**fields)
        db.start_job(assigned["id"], printer_id=printer_id)

        telemetry_cache = {}
        _apply_telemetry_to_db(db.db_path, printer_id, {
            "gcode_state": "RUNNING", "subtask_name": "SZ-999_other_ticket",
        }, telemetry_cache)
        st, _, raw = self.request(
            "POST", f"/api/admin/jobs/{assigned['id']}/status",
            json_body={"status": "cancelled"}, headers=headers,
        )
        self.assertEqual(st, 200, raw)
        self.assertEqual(json.loads(raw)["job"]["status"], "cancelled")

        _apply_telemetry_to_db(db.db_path, printer_id, {
            "gcode_state": "FINISH", "subtask_name": "SZ-999_other_ticket",
        }, telemetry_cache)
        self.confirm_plate_clear(cookie, printer_id)
        stale, _ = db.create_job(**fields)
        db.start_job(stale["id"], printer_id=printer_id)
        _apply_telemetry_to_db(db.db_path, printer_id, {
            "gcode_state": "RUNNING", "subtask_name": f"{stale['code']}_fixture",
        }, telemetry_cache)
        db._connect().execute(
            "UPDATE printers SET telemetry_updated_at = ? WHERE id = ?",
            (format_iso(utc_now() - timedelta(minutes=6)), printer_id),
        )
        st, _, raw = self.request(
            "PATCH", f"/api/admin/printers/{printer_id}",
            json_body={"status": "free"}, headers=headers,
        )
        # Setting a printer to free while a linked job is still active must fail (409)
        self.assertEqual(st, 409, raw)
        # Resolve the stale job first, then freeing the printer succeeds
        st_res, _, raw_res = self.request(
            "POST", f"/api/admin/jobs/{stale['id']}/status",
            json_body={"status": "failed"}, headers=headers,
        )
        self.assertEqual(st_res, 200, raw_res)
        st_free, _, raw_free = self.request(
            "PATCH", f"/api/admin/printers/{printer_id}",
            json_body={"status": "free"}, headers=headers,
        )
        self.assertEqual(st_free, 200, raw_free)
        self.assertIsNone(json.loads(raw_free)["printer"]["active_job_id"])

    def test_admin_auth_cookie_flags_logout_and_rate_limits(self) -> None:
        # Unauthenticated admin state -> 401
        st, _, _ = self.request("GET", "/api/admin/state")
        self.assertEqual(st, 401)

        # HTTPS proxy header triggers Secure cookie flag
        cookie, hdrs = self.login_admin(
            extra_headers={"X-Forwarded-Proto": "https"},
            client_ip="198.51.100.50",
        )
        sc = hdrs["set-cookie"]
        self.assertIn("HttpOnly", sc)
        self.assertIn("SameSite=Lax", sc)
        self.assertIn("Path=/", sc)
        self.assertIn("Secure", sc)
        self.assertNotIn("domain=", sc.lower())

        # Logout clears cookie
        st, hdrs_out, _ = self.request(
            "POST",
            "/api/admin/logout",
            headers={"Cookie": cookie},
            client_ip="198.51.100.50",
        )
        self.assertEqual(st, 200)
        self.assertIn("Max-Age=0", hdrs_out.get("set-cookie", ""))

        # Login brute-force rate limit: 10 failures -> 11th returns 429
        for i in range(10):
            st, _, _ = self.request(
                "POST",
                "/api/admin/login",
                json_body={"pin": "999999"},
                client_ip="198.51.100.55",
            )
            self.assertEqual(st, 401, f"attempt {i}")
        st, _, _ = self.request(
            "POST",
            "/api/admin/login",
            json_body={"pin": self.admin_pin},
            client_ip="198.51.100.55",
        )
        self.assertEqual(st, 429)

        # Public job submission rate limit: 6 allowed, 7th -> 429
        for i in range(6):
            st, _, _ = self.request(
                "POST",
                "/api/jobs",
                json_body={
                    "track": "fdm",
                    "maker_name": f"Maker {i}",
                    "contact": "@m",
                    "part_name": f"Part {i}",
                    "material": "PLA Any",
                    "time_bucket": "<1h",
                    "delivery_mode": "usb",
                    "station_code": "4829",
                },
                client_ip="198.51.100.66",
            )
            self.assertEqual(st, 201, f"submit {i}")
        st, _, _ = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Maker 7",
                "contact": "@m",
                "part_name": "Part 7",
                "material": "PLA Any",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.66",
        )
        self.assertEqual(st, 429)

    def test_pause_intake_issues_secret_redaction_and_7day_purge(self) -> None:
        # Submit an uploaded job first
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Nina",
                "contact": "@nina",
                "part_name": "Mount",
                "material": "PLA Black",
                "time_bucket": "<1h",
                "delivery_mode": "upload",
                "station_code": "4829",
            },
            files=[("file", "mount.3mf", b"3MF_CONTENT_BYTES", "application/octet-stream")],
        )
        st, _, raw_j = self.request(
            "POST", "/api/jobs", body=body, headers={"Content-Type": ct}, client_ip="198.51.100.70"
        )
        self.assertEqual(st, 201)
        created = json.loads(raw_j)
        job_id = created["job"]["id"]
        cancel_token = created["cancel_token"]

        # Secret redaction check on public /api/state
        st, _, raw_pub = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        pub_text = raw_pub.decode("utf-8")
        pub_obj = json.loads(pub_text)
        self.assertNotIn("station_code", pub_obj["settings"])
        self.assertNotIn('"station_code"', pub_text)
        self.assertNotIn("cancel_token", pub_text)
        self.assertNotIn(cancel_token, pub_text)
        self.assertNotIn("file_path", pub_text)
        self.assertNotIn("4829", pub_text)
        self.assertNotIn(str(self.data_dir), pub_text)

        cookie, _ = self.login_admin()

        # Start job so issue report auto-captures active job_code
        self.confirm_plate_clear(cookie, "02-cobalt")
        st, _, _ = self.request(
            "POST",
            f"/api/admin/jobs/{job_id}/start",
            json_body={"printer_id": "02-cobalt", "est_minutes": 40},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)

        # Flag issue (wrong station code -> 403 when enabled, valid -> 201 with auto job_code)
        self.httpd.db.update_settings({"require_station_code": True})
        st, _, _ = self.request(
            "POST",
            "/api/issues",
            json_body={
                "printer_id": "02-cobalt",
                "reporter": "Kai",
                "reason": "Spaghetti on bed",
                "station_code": "wrong",
            },
            client_ip="198.51.100.71",
        )
        self.assertEqual(st, 403)

        st, _, raw_iss = self.request(
            "POST",
            "/api/issues",
            json_body={
                "printer_id": "02-cobalt",
                "reporter": "Kai",
                "reason": "Spaghetti on bed",
                "station_code": "4829",
            },
            client_ip="198.51.100.71",
        )
        self.assertEqual(st, 201)
        issue = json.loads(raw_iss)["issue"]
        self.assertEqual(issue["job_code"], created["job"]["code"])
        self.assertFalse(issue["resolved"])

        # Resolve issue
        st, _, raw_res = self.request(
            "POST",
            f"/api/admin/issues/{issue['id']}/resolve",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertTrue(json.loads(raw_res)["issue"]["resolved"])

        st, _, raw_pub2 = self.request("GET", "/api/state")
        self.assertEqual(json.loads(raw_pub2)["open_issues"], [])

        # Pause intake -> public POST /api/jobs rejected with 403
        st, _, raw_set = self.request(
            "PATCH",
            "/api/admin/settings",
            json_body={"intake_open": False, "announcement": "Paused for bed maintenance"},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 200)
        self.assertFalse(json.loads(raw_set)["settings"]["intake_open"])

        st, _, _ = self.request(
            "POST",
            "/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Blocked",
                "contact": "@b",
                "part_name": "Late Part",
                "material": "PLA Any",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.72",
        )
        self.assertEqual(st, 403)

        # 7-day auto-purge NEVER deletes files for active (queued/printing/ready) jobs
        old_ts = format_iso(utc_now() - timedelta(days=10))
        with self.httpd.db._write_lock:
            conn = self.httpd.db._connect()
            conn.execute("UPDATE jobs SET created_at = ? WHERE id = ?", (old_ts, job_id))

        self.assertEqual(self.httpd.db.purge_old_uploads(max_age_days=7), 0)
        self.assertEqual(len(list((self.data_dir / "uploads").iterdir())), 1)

        # Once archived and aged > 7 days, purge removes uploaded file while keeping job row intact
        self.httpd.db.update_job_status(job_id, "cancelled")
        with self.httpd.db._write_lock:
            conn = self.httpd.db._connect()
            conn.execute(
                "UPDATE jobs SET completed_at = ?, updated_at = ? WHERE id = ?",
                (old_ts, old_ts, job_id),
            )

        # If os.unlink raises OSError, DB path references must be preserved
        with patch("os.unlink", side_effect=OSError("busy")):
            self.assertEqual(self.httpd.db.purge_old_uploads(max_age_days=7), 0)
        self.assertIsNotNone(self.httpd.db.get_job_file_info(job_id))

        removed = self.httpd.db.purge_old_uploads(max_age_days=7)
        self.assertEqual(removed, 1)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        admin_hist = self.httpd.db.get_admin_history(status="cancelled")["jobs"]
        purged_row = next(j for j in admin_hist if j["id"] == job_id)
        self.assertEqual(purged_row["file_name"], "mount.3mf")
        self.assertFalse(purged_row["has_file"])

        # Attempting to download purged file returns 404
        st, _, _ = self.request(
            "GET",
            f"/api/admin/jobs/{job_id}/file",
            headers={"Cookie": cookie},
        )
        self.assertEqual(st, 404)

    def test_3mf_preflight_and_preview_endpoint(self) -> None:
        slice_info_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<config>\n"
            "  <plate>\n"
            '    <metadata key="prediction" value="12600"/>\n'
            '    <metadata key="weight" value="42.5"/>\n'
            '    <metadata key="printer_model_id" value="X2D"/>\n'
            '    <filament id="1" type="PLA" color="#000000" used_g="42.5"/>\n'
            "  </plate>\n"
            "</config>\n"
        ).encode("utf-8")
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("Metadata/slice_info.config", slice_info_xml)
            zf.writestr("Metadata/plate_1.png", png_1x1)
        threemf_bytes = buf.getvalue()

        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Zoe",
                "contact": "@zoe",
                "part_name": "Tall Tower",
                "material": "PLA Black",
                "time_bucket": "1-3h",
                "delivery_mode": "upload",
            },
            files=[("file", "tall_tower.3mf", threemf_bytes, "application/octet-stream")],
        )
        st, _, raw = self.request(
            "POST",
            "/api/jobs",
            body=body,
            headers={"Content-Type": ct},
            client_ip="198.51.100.80",
        )
        self.assertEqual(st, 201, raw)
        job = json.loads(raw)["job"]
        self.assertEqual(job["time_bucket"], "overnight")
        self.assertEqual(job["est_minutes"], 210)
        self.assertEqual(job["preflight"]["weight_g"], 42.5)
        self.assertIs(job["has_preview"], True)

        st_p, hdrs_p, raw_p = self.request("GET", f"/api/jobs/{job['id']}/preview")
        self.assertEqual(st_p, 200)
        self.assertTrue(hdrs_p.get("content-type", "").startswith("image/png"))
        self.assertTrue(raw_p.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_bambu_preview_follows_the_run_even_when_the_name_is_reused(self) -> None:
        db_path = self.httpd.db.db_path
        job_name = "SZ-008_plate"
        device = "fixture-jade"
        cache = {}
        cover_url = "https://cdn.bambulab.com/other-plate.png"
        cover = b"\x89PNG\r\n\x1a\ncurrent"
        report = {"gcode_state": "RUNNING", "subtask_name": job_name}
        _apply_telemetry_to_db(db_path, "03-jade", {
            **report, "subtask_id": "1001", "layer_num": 58, "total_layer_num": 58, "mc_percent": 100,
        }, cache)
        _apply_telemetry_to_db(db_path, "03-jade", {**report, "subtask_id": "1002"}, cache)
        route = "/api/printers/03-jade/print-preview/1002"
        st, _, _ = self.request("GET", route)
        self.assertEqual(st, 404)

        history = {"hits": [
            {"id": 1002, "deviceId": "other-device", "cover": "https://cdn.bambulab.com/wrong.png", "weight": 1,
             "amsDetailMapping": [{"sourceColor": "00AE42FF", "targetColor": "F4EE2AFF"}]},
            {"id": 1001, "deviceId": device, "cover": "https://cdn.bambulab.com/old.png", "weight": 11.3},
            {"id": 1002, "deviceId": device, "cover": cover_url, "weight": 93.81, "useAms": True},
        ]}
        cfg = {"region": "cn", "access_token": "test"}
        with patch("bambu_cloud._http_json", return_value=history), patch(
            "bambu_cloud._download_cloud_cover", return_value=("image/png", cover)
        ) as fetch:
            self.assertFalse(_refresh_cloud_preview(db_path, cfg, "03-jade", device, "1002"))
            jade = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "03-jade")
            self.assertNotIn("filament_colors", jade["print_preview"])
            history["hits"][2]["amsDetailMapping"] = [
                {"sourceColor": "00ae42FF", "targetColor": "5e43b7FF"},
                {"sourceColor": "00ae42FF", "targetColor": "5e43b7FF"},
                {"sourceColor": "ffffffFF", "targetColor": "invalid"},
            ]
            self.assertTrue(_refresh_cloud_preview(db_path, cfg, "03-jade", device, "1002"))
            fetch.assert_called_once_with(cover_url)

        st, hdrs, data = self.request("GET", route)
        self.assertEqual((st, hdrs["content-type"], data), (200, "image/png", cover))
        st, _, _ = self.request("GET", "/api/printers/02-cobalt/print-preview/1002")
        self.assertEqual(st, 404)
        st, _, raw = self.request("GET", "/api/state")
        self.assertEqual(st, 200)
        jade = next(p for p in json.loads(raw)["printers"] if p["id"] == "03-jade")
        self.assertEqual(jade["print_preview"], {
            "task_id": "1002", "weight_g": 93.81,
            "filament_colors": [{"source": "#00AE42", "selected": "#5E43B7", "name": "Purple"}],
        })
        self.assertIsNone(jade["telemetry"]["percent"])

        _apply_telemetry_to_db(db_path, "03-jade", {**report, "subtask_id": "1003"}, cache)
        jade = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "03-jade")
        self.assertIsNone(jade["print_preview"])

    def test_bambu_preview_survives_empty_subtask_id_and_recovers_by_name(self) -> None:
        db_path = self.httpd.db.db_path
        job_name = "SZ-067_fixture_housing_v2.stl + SZ-065_fixture_lid_v2.stl"
        device = "fixture-cobalt"
        cache = {}
        cover_url = "https://cdn.bambulab.com/cobalt-plate.png"
        cover = b"\x89PNG\r\n\x1a\ncobalt"
        cfg = {"region": "cn", "access_token": "test"}

        # Case 1: printer starts with a valid subtask_id, then later FINISH/pushall sends subtask_id=""
        _apply_telemetry_to_db(db_path, "02-cobalt", {
            "gcode_state": "RUNNING", "subtask_name": job_name, "subtask_id": "900001001",
            "layer_num": 10, "total_layer_num": 25, "mc_percent": 40,
        }, cache)
        history = {"hits": [{
            "id": 900001001, "deviceId": device, "title": job_name,
            "cover": cover_url, "weight": 24.5, "useAms": False,
            "amsDetailMapping": [{"ams": 254, "sourceColor": "FFFFFFFF", "targetColor": "00000000"}],
        }]}
        with patch("bambu_cloud._http_json", return_value=history), patch(
            "bambu_cloud._download_cloud_cover", return_value=("image/png", cover)
        ):
            self.assertTrue(_refresh_cloud_preview(db_path, cfg, "02-cobalt", device, "900001001"))

        _apply_telemetry_to_db(db_path, "02-cobalt", {
            "gcode_state": "FINISH", "subtask_name": job_name, "subtask_id": "",
            "layer_num": 25, "total_layer_num": 25, "mc_percent": 100,
        }, cache)
        cobalt = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "02-cobalt")
        self.assertEqual(cobalt["telemetry"]["subtask_id"], "900001001")
        # Transparent 00000000 targetColor must not produce a fake Black color swatch
        self.assertEqual(cobalt["print_preview"], {
            "task_id": "900001001", "weight_g": 24.5, "filament_colors": [],
        })

        # Cold state_cache (service restart) still keeps subtask_id when FINISH repeats with subtask_id=""
        _apply_telemetry_to_db(db_path, "02-cobalt", {
            "gcode_state": "FINISH", "subtask_name": job_name, "subtask_id": "",
            "layer_num": 25, "total_layer_num": 25, "mc_percent": 100,
        }, {})
        cobalt = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "02-cobalt")
        self.assertEqual(cobalt["telemetry"]["subtask_id"], "900001001")
        self.assertIsNotNone(cobalt["print_preview"])

        # Case 2: DB already lost subtask_id (subtask_id=""); fallback resolves by subtask_name
        _apply_telemetry_to_db(db_path, "02-cobalt", {
            "gcode_state": "IDLE", "subtask_name": "", "subtask_id": "",
        }, cache)
        _apply_telemetry_to_db(db_path, "02-cobalt", {
            "gcode_state": "FINISH", "subtask_name": job_name, "subtask_id": "",
            "layer_num": 25, "total_layer_num": 25, "mc_percent": 100,
        }, {})
        cobalt = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "02-cobalt")
        self.assertIsNone(cobalt["print_preview"])
        with patch("bambu_cloud._http_json", return_value=history), patch(
            "bambu_cloud._download_cloud_cover", return_value=("image/png", cover)
        ):
            self.assertTrue(_refresh_cloud_preview(db_path, cfg, "02-cobalt", device, "", job_name))
        cobalt = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "02-cobalt")
        self.assertEqual(cobalt["telemetry"]["subtask_id"], "900001001")
        self.assertEqual(cobalt["print_preview"], {
            "task_id": "900001001", "weight_g": 24.5, "filament_colors": [],
        })

    def test_camera_snapshot_upload_and_public_fetch(self) -> None:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        token = cfg.get("snapshot_token", "")
        self.assertTrue(isinstance(token, str) and len(token) >= 32)

        jpeg_bytes = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"

        # Invalid token -> 401
        st, _, _ = self.request(
            "POST",
            "/api/admin/printers/01-amber/snapshot",
            body=jpeg_bytes,
            headers={"Content-Type": "image/jpeg", "X-Snapshot-Token": "bad-token"},
        )
        self.assertEqual(st, 401)

        # Valid JPEG upload with X-Snapshot-Token -> 200
        st, _, raw_up = self.request(
            "POST",
            "/api/admin/printers/01-amber/snapshot",
            body=jpeg_bytes,
            headers={"Content-Type": "image/jpeg", "X-Snapshot-Token": token},
        )
        self.assertEqual(st, 200, raw_up)
        up_data = json.loads(raw_up)
        self.assertTrue(up_data["ok"])
        self.assertEqual(up_data["printer_id"], "01-amber")
        self.assertTrue(up_data["updated_at"])

        snap_file = self.data_dir / "snapshots" / "01-amber.jpg"
        self.assertTrue(snap_file.is_file())
        self.assertEqual(stat.S_IMODE(os.stat(snap_file).st_mode), 0o600)

        # Public GET returns matching bytes with image/jpeg and no-cache
        st_get, hdrs_get, raw_get = self.request("GET", "/api/printers/01-amber/snapshot")
        self.assertEqual(st_get, 200)
        self.assertEqual(hdrs_get.get("content-type"), "image/jpeg")
        self.assertEqual(hdrs_get.get("cache-control"), "private, no-cache")
        self.assertEqual(raw_get, jpeg_bytes)

        # /api/state reflects has_snapshot=True and snapshot_updated_at
        st_state, _, raw_state = self.request("GET", "/api/state")
        self.assertEqual(st_state, 200)
        printers = {p["id"]: p for p in json.loads(raw_state)["printers"]}
        self.assertIs(printers["01-amber"]["has_snapshot"], True)
        self.assertEqual(printers["01-amber"]["snapshot_updated_at"], up_data["updated_at"])
        self.assertIs(printers["02-cobalt"]["has_snapshot"], False)

        # Missing snapshot returns 404
        st_404, _, _ = self.request("GET", "/api/printers/02-cobalt/snapshot")
        self.assertEqual(st_404, 404)

    def test_inlined_initial_state_xss_safety_and_redaction(self) -> None:
        (self.static_dir / "index.html").write_text(
            '<!doctype html><html><head><link rel="stylesheet" href="__BASE__/static/app.css?v=11"></head>'
            '<body><script id="initialState" type="application/json">__INITIAL_STATE__</script></body></html>',
            encoding="utf-8",
        )
        xss_text = "</script><img src=x onerror=alert(1)><!-- & __BASE__ a\u2028b\u2029c"
        self.httpd.db.update_settings({"announcement": xss_text})
        st_job, _, raw_job = self.request(
            "POST",
            "/musz-print/api/jobs",
            json_body={
                "track": "fdm",
                "maker_name": "Maker </script>",
                "contact": "@xss",
                "part_name": "Part <b>1</b> & </script>",
                "material": "PLA Black",
                "time_bucket": "<1h",
                "delivery_mode": "usb",
                "station_code": "4829",
            },
            client_ip="198.51.100.91",
        )
        self.assertEqual(st_job, 201, raw_job)
        cancel_token = json.loads(raw_job)["cancel_token"]

        st, hdrs, raw_html = self.request("GET", "/musz-print/")
        self.assertEqual(st, 200)
        self.assertEqual(hdrs.get("cache-control"), "private, no-store")
        self.assert_security_headers(hdrs)
        self.assertIn("script-src 'self'", hdrs.get("content-security-policy", ""))
        self.assertNotIn("script-src 'self' 'unsafe-inline'", hdrs.get("content-security-policy", ""))

        html = raw_html.decode("utf-8")
        marker_start = '<script id="initialState" type="application/json">'
        start_idx = html.index(marker_start) + len(marker_start)
        end_idx = html.index("</script>", start_idx)
        embedded_json = html[start_idx:end_idx]

        # Must never contain raw HTML tag/script breakout sequences or line separators
        self.assertNotIn("</script>", embedded_json.lower())
        self.assertNotIn("<", embedded_json)
        self.assertNotIn(">", embedded_json)
        self.assertNotIn("\u2028", embedded_json)
        self.assertNotIn("\u2029", embedded_json)

        # Secret redaction must match /api/state
        self.assertNotIn('"station_code"', embedded_json)
        self.assertNotIn("4829", embedded_json)
        self.assertNotIn(cancel_token, embedded_json)
        self.assertNotIn("file_path", embedded_json)

        parsed = json.loads(embedded_json)
        self.assertNotIn("station_code", parsed["settings"])
        self.assertEqual(parsed["settings"]["announcement"], xss_text)
        queued = parsed["jobs"]["queued_fdm"]
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0]["part_name"], "Part <b>1</b> & </script>")
        self.assertEqual(queued[0]["maker_name"], "Maker </script>")

    def test_real_static_assets_favicon_woff2_webp_and_ams_labels(self) -> None:
        real_static = PROJECT_ROOT / "static"
        index_html = (real_static / "index.html").read_text(encoding="utf-8")
        admin_html = (real_static / "admin.html").read_text(encoding="utf-8")
        app_css = (real_static / "app.css").read_text(encoding="utf-8")
        app_js = (real_static / "app.js").read_text(encoding="utf-8")

        for name, html in (("index.html", index_html), ("admin.html", admin_html)):
            self.assertIn('rel="icon" type="image/svg+xml" href="data:image/svg+xml,', html, name)
            self.assertRegex(html, r"app\.css\?v=\d+", name)

        self.assertRegex(admin_html, r"stl_viewer\.js\?v=\d+")
        self.assertRegex(admin_html, r"admin\.js\?v=\d+")
        self.assertNotIn("stl_viewer.js", index_html)
        self.assertLess(
            index_html.index('id="fdmQueueContainer"'),
            index_html.index('id="slaQueueContainer"'),
        )

        self.assertRegex(index_html, r"app\.js\?v=\d+")
        self.assertIn('id="materialRouteHint"', index_html)
        self.assertIn('id="trackGuide"', index_html)
        self.assertIn('accept=".stl"', index_html)
        self.assertIn('id="submitConfirmStep"', index_html)
        self.assertIn('id="confirmStlCanvas"', index_html)
        self.assertIn('id="confirmBackBtn"', index_html)
        self.assertIn('id="confirmSubmitBtn"', index_html)
        self.assertNotIn('id="inputPreferredPrinter"', index_html)
        self.assertNotIn('id="deliverySeg"', index_html)
        self.assertNotIn('id="timeChips"', index_html)
        self.assertIn('<script id="initialState" type="application/json">__INITIAL_STATE__</script>', index_html)

        fonts_dir = real_static / "brand" / "fonts"
        for weight in ("Regular", "Medium", "SemiBold", "Bold"):
            woff2_path = fonts_dir / f"ChakraPetch-{weight}.woff2"
            self.assertTrue(woff2_path.is_file(), f"Missing {woff2_path}")
            self.assertEqual(woff2_path.read_bytes()[:4], b"wOF2", woff2_path.name)
            self.assertIn(f"ChakraPetch-{weight}.woff2?v=11", app_css)

        hw_dir = real_static / "hardware"
        total_webp_bytes = 0
        for stem in ("bambu_x2d", "formlabs_ruby", "formlabs_quartz"):
            webp_path = hw_dir / f"{stem}.webp"
            self.assertTrue(webp_path.is_file(), f"Missing {webp_path}")
            raw = webp_path.read_bytes()
            self.assertEqual(raw[:4], b"RIFF")
            self.assertEqual(raw[8:12], b"WEBP")
            total_webp_bytes += len(raw)
        self.assertLessEqual(total_webp_bytes, 25 * 1024)

        # Preserve ?v=10 AMS color-name rendering + add bootstrap hydration & WebP rendering
        self.assertIn("function formatTrayLabel", app_js)
        self.assertIn("function hydrateInitialState", app_js)
        self.assertIn(".webp?v=", app_js)
        self.assertIn("function ensureStlViewerLoaded", app_js)
        self.assertIn("/static/stl_viewer.js?v=", app_js)
        stl_viewer_js = (real_static / "stl_viewer.js").read_text(encoding="utf-8")
        self.assertIn("mountBuffer", stl_viewer_js)
        self.assertIn("parseBuffer", stl_viewer_js)
        self.assertIn("estimatePrint", stl_viewer_js)
        self.assertIn("mountAll", stl_viewer_js)

    def test_stl_preflight_binary_ascii_overhang_and_warnings(self) -> None:
        # 1. Exact 20x20x20 mm closed cube in binary and ASCII STL
        cube_tris = _box_triangles(0.0, 0.0, 0.0, 20.0, 20.0, 20.0)
        bin_path = self.tmp_path / "cube_bin.stl"
        asc_path = self.tmp_path / "cube_asc.stl"
        bin_path.write_bytes(build_binary_stl(cube_tris))
        asc_path.write_bytes(build_ascii_stl(cube_tris))

        pf_bin = inspect_stl(bin_path, track="fdm")
        pf_asc = inspect_stl(asc_path, track="fdm")
        for pf in (pf_bin, pf_asc):
            self.assertTrue(pf["ok"])
            self.assertEqual(pf["format"], "stl")
            self.assertFalse(pf["sliced"])
            self.assertTrue(pf["estimated"])
            self.assertEqual(pf["dimensions_mm"], [20.0, 20.0, 20.0])
            self.assertEqual(pf["triangle_count"], 12)
            self.assertAlmostEqual(pf["volume_cm3"], 8.0, places=2)
            self.assertAlmostEqual(pf["surface_area_cm2"], 24.0, places=2)
            self.assertTrue(pf["fits_build_volume"])
            self.assertEqual(pf["overhang_pct"], 0.0)
            self.assertFalse(pf["needs_supports"])
            self.assertGreaterEqual(pf["est_minutes"], 8)
            self.assertAlmostEqual(pf["weight_g"], 3.6, delta=0.2)
            self.assertFalse(pf["auto_overnight"])
            self.assertEqual(pf["warnings"], [])

        # 2. Overhang test: stem 10x10x20 + wide top plate 40x40x4 starting at z=20
        t_tris = _box_triangles(15.0, 15.0, 0.0, 25.0, 25.0, 20.0) + _box_triangles(0.0, 0.0, 20.0, 40.0, 40.0, 24.0)
        t_path = self.tmp_path / "overhang_t.stl"
        t_path.write_bytes(build_binary_stl(t_tris))
        pf_oh = inspect_stl(t_path, track="fdm")
        self.assertTrue(pf_oh["ok"])
        self.assertGreaterEqual(pf_oh["overhang_pct"], 6.0)
        self.assertTrue(pf_oh["needs_supports"])

        # 3. Tiny (<5mm) scale warning + oversized build volume warning + overnight auto-route
        tiny_path = self.tmp_path / "tiny.stl"
        tiny_path.write_bytes(build_binary_stl(_box_triangles(0, 0, 0, 2.0, 2.0, 2.0)))
        pf_tiny = inspect_stl(tiny_path, track="fdm")
        self.assertTrue(any("5 mm" in w for w in pf_tiny["warnings"]))

        huge_path = self.tmp_path / "huge.stl"
        huge_path.write_bytes(build_binary_stl(_box_triangles(0, 0, 0, 280.0, 140.0, 120.0)))
        pf_huge = inspect_stl(huge_path, track="fdm")
        self.assertFalse(pf_huge["fits_build_volume"])
        self.assertTrue(pf_huge["auto_overnight"])
        self.assertTrue(any("build volume" in w for w in pf_huge["warnings"]))
        self.assertTrue(any("daytime cap" in w for w in pf_huge["warnings"]))

        # 4. SLA track check: rotated XY fit (110x180x50 fits 200x125x210), volume_ml + est_minutes
        sla_path = self.tmp_path / "sla_part.stl"
        sla_path.write_bytes(build_binary_stl(_box_triangles(0, 0, 0, 110.0, 180.0, 50.0)))
        pf_sla = inspect_stl(sla_path, track="sla")
        self.assertTrue(pf_sla["ok"])
        self.assertTrue(pf_sla["fits_build_volume"])
        self.assertIsNone(pf_sla["weight_g"])
        self.assertGreater(pf_sla["volume_ml"], 0.0)
        self.assertEqual(pf_sla["est_minutes"], 50)

        # 5. Corrupt STL fails safely without raising
        bad_path = self.tmp_path / "corrupt.stl"
        bad_path.write_bytes(b"not-a-valid-stl-at-all")
        pf_bad = inspect_stl(bad_path, track="fdm")
        self.assertFalse(pf_bad["ok"])
        self.assertIsNone(pf_bad["est_minutes"])

    def test_stl_upload_preflight_and_slicer_worker_api_contract(self) -> None:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        snap_token = cfg["snapshot_token"]
        token = cfg["slicer_token"]
        self.assertNotEqual(snap_token, token)

        # Upload a real binary FDM STL (80x60x40 mm box)
        stl_bytes = build_binary_stl(_box_triangles(0.0, 0.0, 0.0, 80.0, 60.0, 40.0))
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Sensor Mount",
                "material": "Black",
                "time_bucket": "<1h",
                "delivery_mode": "upload",
            },
            files=[("file", "sensor_mount.stl", stl_bytes, "application/octet-stream")],
        )
        st, _, raw = self.request(
            "POST", "/api/jobs", body=body, headers={"Content-Type": ct}, client_ip="198.51.100.88"
        )
        self.assertEqual(st, 201, raw)
        job = json.loads(raw)["job"]
        job_id = job["id"]
        self.assertEqual(job["preflight"]["format"], "stl")
        self.assertEqual(job["preflight"]["dimensions_mm"], [80.0, 60.0, 40.0])
        self.assertFalse(job["preflight"]["sliced"])
        self.assertTrue(job["preflight"]["estimated"])
        self.assertFalse(job["has_sliced_file"])
        self.assertEqual(job["est_minutes"], job["preflight"]["est_minutes"])
        self.assertNotIn("sliced_file_path", json.dumps(job))

        # Also create an SLA STL job to ensure slicer/pending only returns FDM jobs
        ct_sla, body_sla = encode_multipart(
            fields={
                "track": "sla",
                "maker_name": "Kay",
                "contact": "@kay",
                "part_name": "Resin Lens",
                "material": "Alpha Clear V1",
                "time_bucket": "1-3h",
                "delivery_mode": "upload",
                "resin_rules_ok": "true",
            },
            files=[("file", "lens.stl", stl_bytes, "application/octet-stream")],
        )
        st_sla, _, raw_sla = self.request(
            "POST", "/api/jobs", body=body_sla, headers={"Content-Type": ct_sla}, client_ip="198.51.100.88"
        )
        self.assertEqual(st_sla, 201)
        sla_job_id = json.loads(raw_sla)["job"]["id"]

        # Unauthenticated AND camera snapshot_token requests on slicer routes -> 401
        for method, path in (
            ("GET", "/api/admin/slicer/pending"),
            ("GET", f"/api/admin/slicer/jobs/{job_id}/file"),
            ("POST", f"/api/admin/slicer/jobs/{job_id}/result"),
            ("GET", f"/api/admin/jobs/{job_id}/sliced"),
        ):
            st_u, _, _ = self.request(method, path)
            self.assertEqual(st_u, 401, path)
            st_snap, _, _ = self.request(method, path, headers={"X-Snapshot-Token": snap_token})
            self.assertEqual(st_snap, 401, path)

        # Dedicated slicer_token cannot push camera snapshots -> 401
        st_cam_rej, _, _ = self.request(
            "POST",
            "/api/admin/printers/01-amber/snapshot",
            body=b"\xff\xd8\xff\xe0\x00\x10JFIF",
            headers={"Content-Type": "image/jpeg", "X-Snapshot-Token": token},
        )
        self.assertEqual(st_cam_rej, 401)

        # Slicer token cannot access non-FDM (SLA) job files -> 409
        st_sla_rej, _, _ = self.request(
            "GET", f"/api/admin/slicer/jobs/{sla_job_id}/file", headers={"X-Slicer-Token": token}
        )
        self.assertEqual(st_sla_rej, 409)

        # X-Slicer-Token fetches pending list -> contains only the FDM unsliced job
        st_p, _, raw_p = self.request(
            "GET", "/api/admin/slicer/pending", headers={"X-Slicer-Token": token}
        )
        self.assertEqual(st_p, 200, raw_p)
        pending = json.loads(raw_p)["jobs"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["id"], job_id)
        self.assertEqual(pending[0]["copies"], 1)
        self.assertEqual(pending[0]["total_copies"], 1)
        self.assertEqual(
            set(pending[0].keys()),
            {
                "id",
                "code",
                "track",
                "material",
                "part_name",
                "file_name",
                "color_mode",
                "secondary_material",
                "color_swap_z_mm",
                "has_secondary_file",
                "secondary_file_name",
                "file_count",
                "files",
                "copies",
                "total_copies",
                "upload_digest",
                "has_preview",
                "preflight",
            },
        )

        # X-Slicer-Token streams original STL bytes
        st_f, _, raw_f = self.request(
            "GET", f"/api/admin/slicer/jobs/{job_id}/file", headers={"X-Slicer-Token": token}
        )
        self.assertEqual(st_f, 200)
        self.assertEqual(raw_f, stl_bytes)

        # Build a realistic sliced .gcode.3mf + PNG preview
        slice_xml = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<config><plate>"
            '<metadata key="prediction" value="13200"/>'
            '<metadata key="weight" value="64.2"/>'
            '<metadata key="total_layer_number" value="200"/>'
            '<metadata key="printer_model_id" value="Bambu Lab X2D"/>'
            '<filament id="1" type="PLA" color="#000000" used_g="64.2"/>'
            "</plate></config>"
        ).encode("utf-8")
        png_1x1 = (
            b"\x89PNG\r\n\x1a\n"
            b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
            b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
            b"\x00\x00\x00\x00IEND\xaeB`\x82"
        )
        zbuf = io.BytesIO()
        with zipfile.ZipFile(zbuf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("Metadata/slice_info.config", slice_xml)
        sliced_3mf_bytes = zbuf.getvalue()

        # Reject invalid preview PNG magic
        ct_bad_png, body_bad_png = encode_multipart(
            fields={},
            files=[("preview_png", "bad.png", b"NOT_A_PNG", "image/png")],
        )
        st_bp, _, _ = self.request(
            "POST",
            f"/api/admin/slicer/jobs/{job_id}/result",
            body=body_bad_png,
            headers={"Content-Type": ct_bad_png, "X-Slicer-Token": token},
        )
        self.assertEqual(st_bp, 400)

        # Valid slicer result upload (exceeds 3h daytime cap -> promotes to overnight)
        ct_res, body_res = encode_multipart(
            fields={"preflight_json": json.dumps({"slicer": "OrcaSlicer-X2D", "layer_count": 200})},
            files=[
                ("sliced_file", "sensor_mount.gcode.3mf", sliced_3mf_bytes, "application/octet-stream"),
                ("preview_png", "plate_1.png", png_1x1, "image/png"),
            ],
        )
        st_r, _, raw_r = self.request(
            "POST",
            f"/api/admin/slicer/jobs/{job_id}/result",
            body=body_res,
            headers={"Content-Type": ct_res, "X-Slicer-Token": token},
        )
        self.assertEqual(st_r, 200, raw_r)
        res_data = json.loads(raw_r)
        self.assertTrue(res_data["ok"])
        u_job = res_data["job"]
        self.assertTrue(u_job["has_sliced_file"])
        self.assertTrue(u_job["has_preview"])
        self.assertEqual(u_job["est_minutes"], 220)
        self.assertEqual(u_job["time_bucket"], "overnight")
        self.assertTrue(u_job["preflight"]["sliced"])
        self.assertFalse(u_job["preflight"]["estimated"])
        self.assertEqual(u_job["preflight"]["dimensions_mm"], [80.0, 60.0, 40.0])
        self.assertEqual(u_job["preflight"]["weight_g"], 64.2)
        self.assertEqual(u_job["preflight"]["layer_count"], 200)
        self.assertNotIn("sliced_file_path", json.dumps(u_job))

        # Pending queue should now be empty!
        st_p2, _, raw_p2 = self.request(
            "GET", "/api/admin/slicer/pending", headers={"X-Slicer-Token": token}
        )
        self.assertEqual(st_p2, 200)
        self.assertEqual(json.loads(raw_p2)["jobs"], [])

        # /api/admin/jobs/<id>/sliced is strictly admin-cookie gated (slicer token alone -> 401)
        st_tok_dl, _, _ = self.request(
            "GET", f"/api/admin/jobs/{job_id}/sliced", headers={"X-Slicer-Token": token}
        )
        self.assertEqual(st_tok_dl, 401)

        cookie, _ = self.login_admin()
        st_dl, hdrs_dl, raw_dl = self.request(
            "GET", f"/api/admin/jobs/{job_id}/sliced", headers={"Cookie": cookie}
        )
        self.assertEqual(st_dl, 200)
        self.assertEqual(raw_dl, sliced_3mf_bytes)
        self.assertIn(".gcode.3mf", hdrs_dl.get("content-disposition", ""))

        # Public preview endpoint serves the uploaded PNG
        st_pv, hdrs_pv, raw_pv = self.request("GET", f"/api/jobs/{job_id}/preview")
        self.assertEqual(st_pv, 200)
        self.assertEqual(raw_pv, png_1x1)
        self.assertTrue(hdrs_pv.get("content-type", "").startswith("image/png"))

        # Verify saved sliced file & preview PNG have mode 0600 on disk
        for fpath in (self.data_dir / "uploads").iterdir():
            self.assertEqual(stat.S_IMODE(os.stat(fpath).st_mode), 0o600)

    def test_security_and_preflight_guards_from_audit(self) -> None:
        import preflight as pf_mod
        import server as srv

        # 1. Published placeholder config must be rejected at startup
        example_cfg = Path(__file__).resolve().parent.parent / "examples" / "config.example.json"
        with self.assertRaises(ValueError):
            srv.load_or_create_config(example_cfg)

        # 2. Non-finite 3MF weights are ignored and multi-filament weights sum cleanly
        xml = (
            b"<config><plate>"
            b'<metadata key="prediction" value="1800"/>'
            b'<metadata key="weight" value="NaN"/>'
            b'<filament type="PLA" color="#00AE42" used_g="1.2"/>'
            b'<filament type="PLA" color="#FFFFFF" used_g="5.4"/>'
            b'<filament type="PLA" color="#000000" used_g="inf"/>'
            b"</plate></config>"
        )
        parsed = pf_mod._parse_slice_info_xml(xml)
        self.assertEqual(parsed["weight_g"], 6.6)
        self.assertEqual(parsed["est_minutes"], 30)

        # 3. HTML script serializer never emits bare NaN/Infinity
        safe_html_json = srv.serialize_json_for_html_script({"bad": float("nan"), "inf": float("inf"), "ok": 1.5})
        self.assertEqual(json.loads(safe_html_json), {"bad": None, "inf": None, "ok": 1.5})

    def test_privacy_redaction_sticky_hidden_snapshot_and_archived_previews(self) -> None:
        cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        snap_token = cfg["snapshot_token"]
        cookie, _ = self.login_admin()

        # 1. Public /api/state redacts job contact and notes while admin state keeps them (#8)
        stl_bytes = build_binary_stl(_box_triangles(0.0, 0.0, 0.0, 25.0, 25.0, 15.0))
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "SecretMaker",
                "contact": "wechat_private_999",
                "part_name": "Confidential Housing",
                "material": "Black",
                "time_bucket": "<1h",
                "delivery_mode": "upload",
                "notes": "Private prototype note do not publish",
            },
            files=[("file", "secret.stl", stl_bytes, "application/octet-stream")],
        )
        st, _, raw = self.request("POST", "/api/jobs", body=body, headers={"Content-Type": ct})
        self.assertEqual(st, 201, raw)
        job_id = json.loads(raw)["job"]["id"]

        st_pub, _, raw_pub = self.request("GET", "/api/state")
        self.assertEqual(st_pub, 200)
        self.assertNotIn("wechat_private_999", raw_pub.decode("utf-8"))
        self.assertNotIn("Private prototype note", raw_pub.decode("utf-8"))
        pub_job = next(j for j in json.loads(raw_pub)["jobs"]["queued_fdm"] if j["id"] == job_id)
        self.assertNotIn("contact", pub_job)
        self.assertNotIn("notes", pub_job)

        st_adm, _, raw_adm = self.request("GET", "/api/admin/state", headers={"Cookie": cookie})
        self.assertEqual(st_adm, 200)
        adm_job = next(j for j in json.loads(raw_adm)["jobs"]["queued_fdm"] if j["id"] == job_id)
        self.assertEqual(adm_job["contact"], "wechat_private_999")
        self.assertEqual(adm_job["notes"], "Private prototype note do not publish")

        # 2. Sticky hidden snapshot stays masked after public_hidden job finishes until plate cleared (#9)
        self.confirm_plate_clear(cookie, "01-amber")
        job_code = json.loads(raw)["job"]["code"]
        self.httpd.db.set_job_flags(job_id, public_hidden=True)
        self.httpd.db.start_job(job_id, printer_id="01-amber")
        tel_cache: dict[str, Any] = {}
        _apply_telemetry_to_db(
            self.httpd.db.db_path,
            "01-amber",
            {"gcode_state": "RUNNING", "subtask_name": f"{job_code}_secret.3mf"},
            tel_cache,
        )
        jpg = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"
        st_up, _, _ = self.request(
            "POST",
            "/api/admin/printers/01-amber/snapshot",
            body=jpg,
            headers={"Content-Type": "image/jpeg", "X-Snapshot-Token": snap_token},
        )
        self.assertEqual(st_up, 200)
        self.assertEqual(self.request("GET", "/api/printers/01-amber/snapshot")[0], 404)

        # Complete hidden job to ready (bed still has hidden part -> done_clear_bed)
        _apply_telemetry_to_db(
            self.httpd.db.db_path,
            "01-amber",
            {"gcode_state": "FINISH", "subtask_name": f"{job_code}_secret.3mf"},
            tel_cache,
        )
        self.httpd.db.update_job_status(job_id, "ready")
        st_after, _, raw_after = self.request("GET", "/api/state")
        self.assertEqual(st_after, 200)
        amber_pub = next(p for p in json.loads(raw_after)["printers"] if p["id"] == "01-amber")
        self.assertFalse(amber_pub["has_snapshot"])
        self.assertIsNone(amber_pub["active_maker"])
        self.assertEqual(self.request("GET", "/api/printers/01-amber/snapshot")[0], 404)
        # Admin can still inspect the snapshot
        self.assertEqual(
            self.request("GET", "/api/printers/01-amber/snapshot", headers={"Cookie": cookie})[0],
            200,
        )

        # Confirm plate clear + new snapshot unmasks the printer camera
        self.confirm_plate_clear(cookie, "01-amber")
        st_up2, _, _ = self.request(
            "POST",
            "/api/admin/printers/01-amber/snapshot",
            body=jpg,
            headers={"Content-Type": "image/jpeg", "X-Snapshot-Token": snap_token},
        )
        self.assertEqual(st_up2, 200)
        self.assertEqual(self.request("GET", "/api/printers/01-amber/snapshot")[0], 200)

        # 3. Archived jobs block public /api/jobs/<id>/file (#11) and corrupt STL returns 422 instead of raw bytes
        self.httpd.db.set_job_flags(job_id, public_hidden=False)
        self.assertEqual(self.request("GET", f"/api/jobs/{job_id}/file")[0], 200)
        self.httpd.db.update_job_status(job_id, "picked_up")
        self.assertEqual(self.request("GET", f"/api/jobs/{job_id}/file")[0], 404)
        self.assertEqual(
            self.request("GET", f"/api/jobs/{job_id}/file", headers={"Cookie": cookie})[0],
            200,
        )

        # Corrupt STL returns 422 on /api/jobs/<id>/file (never raw undecimated bytes)
        ct_bad, body_bad = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "BadMesh",
                "contact": "@bad",
                "part_name": "Corrupt",
                "material": "PLA",
                "time_bucket": "<1h",
                "delivery_mode": "upload",
            },
            files=[("file", "corrupt.stl", b"NOT_AN_STL_AT_ALL_123456", "application/octet-stream")],
        )
        st_c, _, raw_c = self.request("POST", "/api/jobs", body=body_bad, headers={"Content-Type": ct_bad})
        self.assertEqual(st_c, 201)
        bad_id = json.loads(raw_c)["job"]["id"]
        self.assertEqual(self.request("GET", f"/api/jobs/{bad_id}/file")[0], 422)

    def test_sla_active_guards_secondary_code_any_resin_non_hardware_and_station_code(self) -> None:
        import db as db_mod

        # 1. Fresh DB generates random 4-digit code & rejects require_station_code=True when code is empty (#42)
        self.assertRegex(self.initial_station_code, r"^\d{4}$")
        cookie, _ = self.login_admin()
        st_empty, _, _ = self.request(
            "PATCH",
            "/api/admin/settings",
            json_body={"require_station_code": True, "station_code": ""},
            headers={"Cookie": cookie},
        )
        self.assertEqual(st_empty, 400)

        # 2. bucket_for_minutes supports 3-6h tier when daytime cap is 6h (#38)
        self.assertEqual(db_mod.bucket_for_minutes(240, 360), "3-6h")
        self.assertEqual(db_mod.bucket_for_minutes(400, 360), "overnight")

        # 3. non_hardware jobs cannot be started, batched, or queued for slicer (#33)
        j_fdm, _ = self.httpd.db.create_job(
            track="fdm", maker_name="N", contact="@n", part_name="Art",
            material="PLA", time_bucket="<1h", delivery_mode="usb",
        )
        self.httpd.db.set_job_flags(j_fdm["id"], non_hardware=True)
        self.assertFalse(self.httpd.db.is_job_slicer_eligible(j_fdm["id"]))
        with self.assertRaises(db_mod.DBError):
            self.httpd.db.start_job(j_fdm["id"], printer_id="01-amber")

        j_sla_nh, _ = self.httpd.db.create_job(
            track="sla", maker_name="N2", contact="@n2", part_name="Art SLA",
            material="Clear V4", time_bucket="<1h", delivery_mode="usb",
        )
        self.httpd.db.set_job_flags(j_sla_nh["id"], non_hardware=True)
        with self.assertRaises(db_mod.DBError):
            self.httpd.db.create_batch(
                printer_id="04-ruby", resin="Clear V4", job_ids=[j_sla_nh["id"]], est_minutes=60
            )

        # 4. SLA create_batch with "Any" preserves physical printer material (#25) and blocks active Formlabs run (#23)
        self.httpd.db.update_printer("04-ruby", {"material": "Alpha Clear V1"})
        self.confirm_plate_clear(cookie, "04-ruby")
        j_sla1, _ = self.httpd.db.create_job(
            track="sla", maker_name="S1", contact="@s1", part_name="Lens A",
            material="Any", time_bucket="<1h", delivery_mode="usb",
        )
        j_sla2, _ = self.httpd.db.create_job(
            track="sla", maker_name="S2", contact="@s2", part_name="Lens B",
            material="Any", time_bucket="<1h", delivery_mode="usb",
        )
        batch_res = self.httpd.db.create_batch(
            printer_id="04-ruby", resin="Any", job_ids=[j_sla1["id"], j_sla2["id"]], est_minutes=90
        )
        batch = batch_res["batch"]
        ruby_after = next(p for p in self.httpd.db.get_public_state()["printers"] if p["id"] == "04-ruby")
        self.assertEqual(ruby_after["material"], "Alpha Clear V1")
        self.assertEqual(batch["resin"], "Alpha Clear V1")
        self.httpd.db.transition_batch_stage(batch["id"], "printing")

        # Simulate live Formlabs run containing BOTH batch + standalone secondary job codes
        j_sla_multi2, _ = self.httpd.db.create_job(
            track="sla", maker_name="S3", contact="@s3", part_name="Lens C",
            material="Alpha Clear V1", time_bucket="<1h", delivery_mode="usb",
        )
        now_iso = format_iso(utc_now())
        tel = json.dumps({
            "source": "formlabs_cloud",
            "printer_status": "printing",
            "job_code": j_sla1["code"],
            "job_codes": [j_sla1["code"], j_sla_multi2["code"]],
            "part_names": [f"{j_sla1['code']}_a.stl", f"{j_sla_multi2['code']}_c.stl"],
            "updated_at": now_iso,
        })
        self.httpd.db._connect().execute(
            "UPDATE printers SET telemetry_json = ?, telemetry_updated_at = ? WHERE id = '04-ruby'",
            (tel, now_iso),
        )
        with self.assertRaises(db_mod.DBError) as ctx_b:
            self.httpd.db.transition_batch_stage(batch["id"], "completed")
        self.assertEqual(ctx_b.exception.status_code, 409)

        # Secondary job code (#24) also triggers active run conflict check on manual job completion
        with self.assertRaises(db_mod.DBError) as ctx_j2:
            self.httpd.db.update_job_status(j_sla_multi2["id"], "ready", manual_completion=True)
        self.assertEqual(ctx_j2.exception.status_code, 409)

        # 5. CF-Connecting-IP ignored by default unless MUSZ_TRUST_CF_CONNECTING_IP=1 (#13)
        st_cf1, _, _ = self.request(
            "GET", "/api/health", headers={"CF-Connecting-IP": "203.0.113.55"}
        )
        self.assertEqual(st_cf1, 200)
        # Verify rate-limit key ignores spoofed CF-Connecting-IP when env unset
        for idx in range(7):
            st_rl, _, _ = self.request(
                "POST",
                "/api/jobs",
                json_body={
                    "track": "fdm",
                    "maker_name": f"Spam{idx}",
                    "contact": "@s",
                    "part_name": f"P{idx}",
                    "material": "PLA",
                    "time_bucket": "<1h",
                    "delivery_mode": "usb",
                },
                headers={"CF-Connecting-IP": f"203.0.113.{10 + idx}"},
                client_ip="198.51.100.201",
            )
            if idx < 6:
                self.assertEqual(st_rl, 201)
            else:
                self.assertEqual(st_rl, 429)


if __name__ == "__main__":
    unittest.main()
