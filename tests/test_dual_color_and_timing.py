from __future__ import annotations

import http.client
import io
import json
import os
import stat
import struct
import sys
import tempfile
import threading
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from db import format_iso, utc_now
from preflight import inspect_dual_stl, inspect_multi_stl, inspect_stl
from server import create_server


def _box_triangles(
    x0: float, y0: float, z0: float, x1: float, y1: float, z1: float
) -> list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]:
    p000 = (x0, y0, z0)
    p100 = (x1, y0, z0)
    p110 = (x1, y1, z0)
    p010 = (x0, y1, z0)
    p001 = (x0, y0, z1)
    p101 = (x1, y0, z1)
    p111 = (x1, y1, z1)
    p011 = (x0, y1, z1)
    return [
        (p000, p010, p110), (p000, p110, p100),
        (p001, p101, p111), (p001, p111, p011),
        (p000, p100, p101), (p000, p101, p001),
        (p010, p011, p111), (p010, p111, p110),
        (p000, p001, p011), (p000, p011, p010),
        (p100, p110, p111), (p100, p111, p101),
    ]


def build_binary_stl(
    tris: list[tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]]
) -> bytes:
    header = b"musz dual/multi stl test".ljust(80, b"\x00")
    out = bytearray(header)
    out.extend(struct.pack("<I", len(tris)))
    for v0, v1, v2 in tris:
        out.extend(struct.pack("<12fH", 0.0, 0.0, 0.0, *v0, *v1, *v2, 0))
    return bytes(out)


def encode_multipart(
    fields: dict[str, str],
    files: list[tuple[str, str, bytes, str]] | None = None,
    boundary: str = "----MuszDualMultiBoundary12345",
) -> tuple[str, bytes]:
    lines: list[bytes] = []
    b_bytes = boundary.encode("ascii")
    for name, value in fields.items():
        lines.append(b"--" + b_bytes)
        lines.append(f'Content-Disposition: form-data; name="{name}"'.encode("utf-8"))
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
    return f"multipart/form-data; boundary={boundary}", b"\r\n".join(lines)


class DualColorTimingAndMultiStlTests(unittest.TestCase):
    proxy_key = "test-dual-multi-proxy"

    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory(prefix="musz_dual_multi_")
        self.tmp_path = Path(self._tmpdir.name)
        self.data_dir = self.tmp_path / "data"
        self.config_path = self.tmp_path / "cfg" / "config.json"
        self.static_dir = self.tmp_path / "static"
        self.static_dir.mkdir(parents=True, exist_ok=True)
        (self.static_dir / "index.html").write_text("<html>ok</html>", encoding="utf-8")
        (self.static_dir / "admin.html").write_text("<html>admin</html>", encoding="utf-8")

        with patch.dict(os.environ, {"MUSZ_PRINT_PROXY_KEY": self.proxy_key}):
            self.httpd, self.admin_pin = create_server(
                host="127.0.0.1",
                port=0,
                data_dir=self.data_dir,
                config_path=self.config_path,
                static_dir=self.static_dir,
            )
        assert self.admin_pin is not None
        self.port = self.httpd.server_address[1]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()
        cfg_loaded = json.loads(self.config_path.read_text(encoding="utf-8"))
        self.snapshot_token = cfg_loaded["snapshot_token"]
        self.slicer_token = cfg_loaded["slicer_token"]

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
        client_ip: str = "198.51.100.20",
    ) -> tuple[int, dict[str, str], bytes]:
        req_headers = {
            "X-Forwarded-For": client_ip,
            "X-Mu-Machines-Key": self.proxy_key,
        }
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

    def login_admin(self) -> str:
        st, hdrs, raw = self.request(
            "POST",
            "/api/admin/login",
            json_body={"pin": self.admin_pin},
            client_ip="198.51.100.250",
        )
        self.assertEqual(st, 200, raw)
        return hdrs["set-cookie"].split(";", 1)[0]

    # ------------------------------------------------------------------
    # 1. Immediate Print Time on POST /api/jobs (single STL)
    # ------------------------------------------------------------------

    def test_immediate_est_minutes_and_preflight_on_single_stl_submit(self) -> None:
        small_stl = build_binary_stl(_box_triangles(0, 0, 0, 30, 30, 20))
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Ada",
                "contact": "@ada",
                "part_name": "Small Spacer",
                "material": "PLA Black",
                "delivery_mode": "upload",
            },
            files=[("file", "spacer.stl", small_stl, "application/octet-stream")],
        )
        st, _, raw = self.request(
            "POST", "/api/jobs", body=body, headers={"Content-Type": ct}, client_ip="198.51.100.31"
        )
        self.assertEqual(st, 201, raw)
        job = json.loads(raw)["job"]
        self.assertIsInstance(job["est_minutes"], int)
        self.assertGreaterEqual(job["est_minutes"], 8)
        self.assertEqual(job["est_minutes"], job["preflight"]["est_minutes"])
        self.assertEqual(job["time_bucket"], "<1h")
        self.assertTrue(job["preflight"]["estimated"])
        self.assertFalse(job["preflight"]["sliced"])
        self.assertEqual(job["file_count"], 1)
        self.assertEqual(len(job["files"]), 1)
        self.assertEqual(job["files"][0]["index"], 0)
        self.assertEqual(job["files"][0]["file_name"], "spacer.stl")
        self.assertEqual(job["files"][0]["file_size"], len(small_stl))
        self.assertNotIn("file_path", json.dumps(job))

        # Tall/large STL auto-routes to overnight (> 180 min)
        big_stl = build_binary_stl(_box_triangles(0, 0, 0, 180, 180, 140))
        ct_big, body_big = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Ada",
                "contact": "@ada",
                "part_name": "Large Housing",
                "material": "PLA White",
                "delivery_mode": "upload",
            },
            files=[("file", "housing.stl", big_stl, "application/octet-stream")],
        )
        st_big, _, raw_big = self.request(
            "POST", "/api/jobs", body=body_big, headers={"Content-Type": ct_big}, client_ip="198.51.100.31"
        )
        self.assertEqual(st_big, 201, raw_big)
        big_job = json.loads(raw_big)["job"]
        self.assertGreater(big_job["est_minutes"], 180)
        self.assertEqual(big_job["time_bucket"], "overnight")
        self.assertTrue(big_job["preflight"]["auto_overnight"])

    # ------------------------------------------------------------------
    # 2. Dual-color: layer_swap
    # ------------------------------------------------------------------

    def test_layer_swap_validation_normalization_and_preflight(self) -> None:
        box_stl = build_binary_stl(_box_triangles(0, 0, 0, 40, 40, 20))

        # Reject SLA layer_swap
        ct, body = encode_multipart(
            fields={
                "track": "sla",
                "maker_name": "Lin",
                "contact": "@lin",
                "part_name": "Resin Badge",
                "material": "Alpha Clear V1",
                "color_mode": "layer_swap",
                "secondary_material": "White",
                "color_swap_z_mm": "8.0",
                "resin_rules_ok": "true",
            },
            files=[("file", "badge.stl", box_stl, "application/octet-stream")],
        )
        st, _, _ = self.request("POST", "/api/jobs", body=body, headers={"Content-Type": ct}, client_ip="198.51.100.41")
        self.assertEqual(st, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # Reject same primary and secondary color (case-insensitive)
        ct_same, body_same = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Lin",
                "contact": "@lin",
                "part_name": "Same Color Badge",
                "material": "Green",
                "color_mode": "layer_swap",
                "secondary_material": "green",
                "color_swap_z_mm": "8.0",
            },
            files=[("file", "badge.stl", box_stl, "application/octet-stream")],
        )
        st_same, _, raw_same = self.request(
            "POST", "/api/jobs", body=body_same, headers={"Content-Type": ct_same}, client_ip="198.51.100.41"
        )
        self.assertEqual(st_same, 400)
        self.assertIn("different", raw_same.decode("utf-8").lower())
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # Reject missing / out-of-range color_swap_z_mm
        ct_badz, body_badz = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Lin",
                "contact": "@lin",
                "part_name": "Bad Z Badge",
                "material": "Green",
                "color_mode": "layer_swap",
                "secondary_material": "White",
                "color_swap_z_mm": "300.0",
            },
            files=[("file", "badge.stl", box_stl, "application/octet-stream")],
        )
        st_badz, _, _ = self.request(
            "POST", "/api/jobs", body=body_badz, headers={"Content-Type": ct_badz}, client_ip="198.51.100.41"
        )
        self.assertEqual(st_badz, 400)

        # Baseline single-color estimate for overhead comparison
        stl_tmp = self.tmp_path / "box.stl"
        stl_tmp.write_bytes(box_stl)
        single_pf = inspect_stl(stl_tmp, track="fdm")

        # Valid layer_swap: Green + White at z=12.4 mm -> swap_layer=62
        ct_ok, body_ok = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Lin",
                "contact": "@lin",
                "part_name": "Logo Sign",
                "material": "Green",
                "color_mode": "layer_swap",
                "secondary_material": "White",
                "color_swap_z_mm": "12.4",
            },
            files=[("file", "logo.stl", box_stl, "application/octet-stream")],
        )
        st_ok, _, raw_ok = self.request(
            "POST", "/api/jobs", body=body_ok, headers={"Content-Type": ct_ok}, client_ip="198.51.100.42"
        )
        self.assertEqual(st_ok, 201, raw_ok)
        job = json.loads(raw_ok)["job"]
        self.assertEqual(job["color_mode"], "layer_swap")
        self.assertEqual(job["material"], "Green + White")
        self.assertEqual(job["secondary_material"], "White")
        self.assertAlmostEqual(job["color_swap_z_mm"], 12.4, places=2)
        self.assertEqual(job["preflight"]["color_mode"], "layer_swap")
        self.assertEqual(job["preflight"]["swap_layer"], 62)
        self.assertEqual(job["preflight"]["colors"], ["Green", "White"])
        self.assertEqual(job["est_minutes"], single_pf["est_minutes"] + 3)
        self.assertAlmostEqual(job["preflight"]["weight_g"], single_pf["weight_g"] + 2.5, places=1)

    # ------------------------------------------------------------------
    # 3. Dual-color: two_part
    # ------------------------------------------------------------------

    def test_two_part_upload_union_preflight_downloads_and_error_cleanup(self) -> None:
        stl_part1 = build_binary_stl(_box_triangles(0, 0, 0, 40, 30, 15))
        stl_part2 = build_binary_stl(_box_triangles(20, 0, 5, 60, 30, 25))

        # Missing file2 -> 400 and primary file cleaned up from disk
        ct_miss, body_miss = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Kay",
                "contact": "@kay",
                "part_name": "Two Part Missing",
                "material": "Black",
                "color_mode": "two_part",
                "secondary_material": "White",
            },
            files=[("file", "body.stl", stl_part1, "application/octet-stream")],
        )
        st_m, _, _ = self.request(
            "POST", "/api/jobs", body=body_miss, headers={"Content-Type": ct_miss}, client_ip="198.51.100.51"
        )
        self.assertEqual(st_m, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # Non-STL file2 -> 400 and primary file cleaned up
        ct_ext, body_ext = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Kay",
                "contact": "@kay",
                "part_name": "Bad Ext",
                "material": "Black",
                "color_mode": "two_part",
                "secondary_material": "White",
            },
            files=[
                ("file", "body.stl", stl_part1, "application/octet-stream"),
                ("file2", "accent.obj", b"v 0 0 0\n", "application/octet-stream"),
            ],
        )
        st_e, _, _ = self.request(
            "POST", "/api/jobs", body=body_ext, headers={"Content-Type": ct_ext}, client_ip="198.51.100.51"
        )
        self.assertEqual(st_e, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # Valid two_part upload
        ct_ok, body_ok = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Kay",
                "contact": "@kay",
                "part_name": "Dual Emblem",
                "material": "Black",
                "color_mode": "two_part",
                "secondary_material": "Gold",
            },
            files=[
                ("file", "emblem_base.stl", stl_part1, "application/octet-stream"),
                ("file2", "emblem_inlay.stl", stl_part2, "application/octet-stream"),
            ],
        )
        st_ok, _, raw_ok = self.request(
            "POST", "/api/jobs", body=body_ok, headers={"Content-Type": ct_ok}, client_ip="198.51.100.52"
        )
        self.assertEqual(st_ok, 201, raw_ok)
        job = json.loads(raw_ok)["job"]
        job_id = job["id"]
        self.assertEqual(job["color_mode"], "two_part")
        self.assertEqual(job["material"], "Black + Gold")
        self.assertTrue(job["has_secondary_file"])
        self.assertEqual(job["secondary_file_name"], "emblem_inlay.stl")
        # file2 stays in secondary_file_* and is not duplicated into extra_files
        self.assertEqual(job["file_count"], 1)
        self.assertEqual(len(job["files"]), 1)
        self.assertNotIn("secondary_file_path", json.dumps(job))

        # Union bbox: X=[0,60], Y=[0,30], Z=[0,25], overlap_z=[5,15]=10mm
        pf = job["preflight"]
        self.assertEqual(pf["dimensions_mm"], [60.0, 30.0, 25.0])
        self.assertEqual(pf["part1_dims_mm"], [40.0, 30.0, 15.0])
        self.assertEqual(pf["part2_dims_mm"], [40.0, 30.0, 20.0])
        self.assertAlmostEqual(pf["overlap_z_mm"], 10.0, places=2)
        self.assertGreaterEqual(pf["est_color_changes"], 2)
        self.assertEqual(pf["colors"], ["Black", "Gold"])

        # /api/admin/jobs/<id>/file2 requires admin cookie (snapshot token -> 401)
        st_unauth, _, _ = self.request(
            "GET", f"/api/admin/jobs/{job_id}/file2", headers={"X-Snapshot-Token": self.snapshot_token}
        )
        self.assertEqual(st_unauth, 401)

        cookie = self.login_admin()
        st_f2, _, raw_f2 = self.request(
            "GET", f"/api/admin/jobs/{job_id}/file2", headers={"Cookie": cookie}
        )
        self.assertEqual(st_f2, 200)
        self.assertEqual(raw_f2, stl_part2)

        # /api/admin/slicer/jobs/<id>/file2 rejects snapshot_token and accepts slicer_token
        st_sf2_snap, _, _ = self.request(
            "GET", f"/api/admin/slicer/jobs/{job_id}/file2", headers={"X-Snapshot-Token": self.snapshot_token}
        )
        self.assertEqual(st_sf2_snap, 401)
        st_sf2, _, raw_sf2 = self.request(
            "GET", f"/api/admin/slicer/jobs/{job_id}/file2", headers={"X-Slicer-Token": self.slicer_token}
        )
        self.assertEqual(st_sf2, 200)
        self.assertEqual(raw_sf2, stl_part2)

        # /api/admin/jobs/<id>/files.zip includes BOTH primary and secondary STLs
        st_zip, hdrs_zip, raw_zip = self.request(
            "GET", f"/api/admin/jobs/{job_id}/files.zip", headers={"Cookie": cookie}
        )
        self.assertEqual(st_zip, 200)
        self.assertEqual(hdrs_zip.get("cache-control"), "no-store")
        with zipfile.ZipFile(io.BytesIO(raw_zip), "r") as zf:
            names = sorted(zf.namelist())
            self.assertEqual(len(names), 2)
            contents = {zf.read(n) for n in names}
            self.assertEqual(contents, {stl_part1, stl_part2})

    # ------------------------------------------------------------------
    # 4. Multi-STL Batch Upload (up to 10 STLs on one build plate)
    # ------------------------------------------------------------------

    def test_multi_stl_batch_upload_downloads_slicer_preserve_and_purge(self) -> None:
        stl_a = build_binary_stl(_box_triangles(0, 0, 0, 50, 40, 20))
        stl_b = build_binary_stl(_box_triangles(0, 0, 0, 40, 30, 25))
        stl_c = build_binary_stl(_box_triangles(0, 0, 0, 30, 30, 15))

        # Send extra_file_2 before extra_file_1 to verify numeric sorting
        ct, body = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Servo Bracket Set (3 parts)",
                "material": "PLA Green",
            },
            files=[
                ("file", "bracket_main.stl", stl_a, "application/octet-stream"),
                ("extra_file_2", "spacer_c.stl", stl_c, "application/octet-stream"),
                ("extra_file_1", "clamp_b.stl", stl_b, "application/octet-stream"),
            ],
        )
        st, _, raw = self.request(
            "POST", "/api/jobs", body=body, headers={"Content-Type": ct}, client_ip="198.51.100.61"
        )
        self.assertEqual(st, 201, raw)
        job = json.loads(raw)["job"]
        job_id = job["id"]

        # Verify file_count & files metadata without leaking disk paths
        self.assertEqual(job["file_count"], 3)
        self.assertEqual(len(job["files"]), 3)
        self.assertEqual(
            [(f["index"], f["file_name"], f["file_size"]) for f in job["files"]],
            [
                (0, "bracket_main.stl", len(stl_a)),
                (1, "clamp_b.stl", len(stl_b)),
                (2, "spacer_c.stl", len(stl_c)),
            ],
        )
        dumped_job = json.dumps(job)
        self.assertNotIn("file_path", dumped_job)
        self.assertNotIn("extra_files_json", dumped_job)
        self.assertNotIn(str(self.data_dir), dumped_job)

        # Verify multi-STL preflight
        pf = job["preflight"]
        self.assertTrue(pf["ok"])
        self.assertTrue(pf["estimated"])
        self.assertFalse(pf["sliced"])
        self.assertEqual(pf["part_count"], 3)
        self.assertEqual(len(pf["parts"]), 3)
        self.assertEqual([p["name"] for p in pf["parts"]], ["bracket_main.stl", "clamp_b.stl", "spacer_c.stl"])
        self.assertTrue(pf["fits_build_volume"])
        self.assertEqual(pf["dimensions_mm"][2], 25.0)
        self.assertLessEqual(pf["dimensions_mm"][0], 256.0)
        self.assertLessEqual(pf["dimensions_mm"][1], 256.0)
        self.assertEqual(pf["triangle_count"], 36)
        self.assertEqual(job["est_minutes"], pf["est_minutes"])
        # Calibrated time: sum of part times - 5*(3-1)
        expected_sum = sum(p["est_minutes"] for p in pf["parts"])
        self.assertEqual(pf["est_minutes"], max(8, max(p["est_minutes"] for p in pf["parts"]), expected_sum - 10))

        # Pending slicer list rejects camera snapshot_token and exposes file_count and files via X-Slicer-Token
        st_pend_snap, _, _ = self.request(
            "GET", "/api/admin/slicer/pending", headers={"X-Snapshot-Token": self.snapshot_token}
        )
        self.assertEqual(st_pend_snap, 401)
        st_pend, _, raw_pend = self.request(
            "GET", "/api/admin/slicer/pending", headers={"X-Slicer-Token": self.slicer_token}
        )
        self.assertEqual(st_pend, 200)
        pending = json.loads(raw_pend)["jobs"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["file_count"], 3)
        self.assertEqual(len(pending[0]["files"]), 3)

        # Admin-gated file downloads (/files/<idx> and /files.zip) reject snapshot & slicer tokens alone
        for path in (
            f"/api/admin/jobs/{job_id}/files/1",
            f"/api/admin/jobs/{job_id}/files.zip",
        ):
            st_u, _, _ = self.request("GET", path, headers={"X-Snapshot-Token": self.snapshot_token})
            self.assertEqual(st_u, 401, path)
            st_u2, _, _ = self.request("GET", path, headers={"X-Slicer-Token": self.slicer_token})
            self.assertEqual(st_u2, 401, path)

        cookie = self.login_admin()
        st_idx1, _, raw_idx1 = self.request(
            "GET", f"/api/admin/jobs/{job_id}/files/1", headers={"Cookie": cookie}
        )
        self.assertEqual(st_idx1, 200)
        self.assertEqual(raw_idx1, stl_b)

        st_oob, _, _ = self.request(
            "GET", f"/api/admin/jobs/{job_id}/files/9", headers={"Cookie": cookie}
        )
        self.assertEqual(st_oob, 404)

        # Admin files.zip returns all 3 STLs cleanly
        st_z, hdrs_z, raw_z = self.request(
            "GET", f"/api/admin/jobs/{job_id}/files.zip", headers={"Cookie": cookie}
        )
        self.assertEqual(st_z, 200)
        self.assertEqual(hdrs_z.get("cache-control"), "no-store")
        self.assertIn("application/zip", hdrs_z.get("content-type", ""))
        with zipfile.ZipFile(io.BytesIO(raw_z), "r") as zf:
            names = sorted(zf.namelist())
            self.assertEqual(len(names), 3)
            self.assertTrue(any("bracket_main.stl" in n for n in names))
            self.assertTrue(any("clamp_b.stl" in n for n in names))
            self.assertTrue(any("spacer_c.stl" in n for n in names))
            self.assertEqual({zf.read(n) for n in names}, {stl_a, stl_b, stl_c})

        # Slicer token endpoint streams each STL part by index
        for idx, expected_bytes in enumerate((stl_a, stl_b, stl_c)):
            st_sf, _, raw_sf = self.request(
                "GET",
                f"/api/admin/slicer/jobs/{job_id}/files/{idx}",
                headers={"X-Slicer-Token": self.slicer_token},
            )
            self.assertEqual(st_sf, 200)
            self.assertEqual(raw_sf, expected_bytes)

        # Slicer result upload preserves part_count and parts metadata
        ct_res, body_res = encode_multipart(
            fields={
                "preflight_json": json.dumps({
                    "ok": True,
                    "sliced": True,
                    "estimated": False,
                    "est_minutes": 74,
                    "weight_g": 41.2,
                    "layer_count": 125,
                    "filament_type": "PLA",
                    "printer_model": "Bambu Lab X2D",
                    "warnings": [],
                    "auto_overnight": False,
                })
            },
            files=[],
        )
        st_res, _, raw_res = self.request(
            "POST",
            f"/api/admin/slicer/jobs/{job_id}/result",
            body=body_res,
            headers={"Content-Type": ct_res, "X-Slicer-Token": self.slicer_token},
        )
        self.assertEqual(st_res, 200, raw_res)
        u_job = json.loads(raw_res)["job"]
        self.assertEqual(u_job["est_minutes"], 74)
        self.assertTrue(u_job["preflight"]["sliced"])
        self.assertEqual(u_job["preflight"]["part_count"], 3)
        self.assertEqual(len(u_job["preflight"]["parts"]), 3)

        # Verify saved files have 0600 permissions on disk
        upload_files = list((self.data_dir / "uploads").iterdir())
        self.assertEqual(len(upload_files), 3)
        for fp in upload_files:
            self.assertEqual(stat.S_IMODE(os.stat(fp).st_mode), 0o600)

        # Active (queued) jobs are NEVER purged even if created > 7 days ago
        old_iso = format_iso(utc_now() - timedelta(days=9))
        conn = self.httpd.db._connect()
        conn.execute("UPDATE jobs SET created_at = ? WHERE id = ?", (old_iso, job_id))
        self.assertEqual(self.httpd.db.purge_old_uploads(max_age_days=7), 0)
        self.assertEqual(len(list((self.data_dir / "uploads").iterdir())), 3)

        # Once archived and aged > 7 days, purge_old_uploads removes ALL 3 files & resets extra_files_json
        self.httpd.db.update_job_status(job_id, "cancelled")
        conn.execute("UPDATE jobs SET completed_at = ?, updated_at = ? WHERE id = ?", (old_iso, old_iso, job_id))
        removed = self.httpd.db.purge_old_uploads(max_age_days=7)
        self.assertEqual(removed, 3)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])
        admin_hist = self.httpd.db.get_admin_history(status="cancelled")
        purged_job = next(j for j in admin_hist["jobs"] if j["id"] == job_id)
        self.assertEqual(purged_job["file_count"], 0)
        self.assertEqual(purged_job["files"], [])
        self.assertFalse(purged_job["has_file"])

    def test_multi_stl_oversized_bed_warning_and_rejections(self) -> None:
        # 1. Oversized FDM multi-STL bed check via inspect_multi_stl (4 x 140x140x30 mm > 256x256)
        paths = []
        big_box = build_binary_stl(_box_triangles(0, 0, 0, 140, 140, 30))
        for i in range(4):
            p = self.tmp_path / f"plate_{i}.stl"
            p.write_bytes(big_box)
            paths.append(p)
        pf_over = inspect_multi_stl(paths, track="fdm")
        self.assertTrue(pf_over["ok"])
        self.assertFalse(pf_over["fits_build_volume"])
        self.assertIn("Parts exceed single build plate; split into 2 submissions.", pf_over["warnings"])

        # 2. SLA bed check (200x125 mm): 2 x 90x110 fit; 3 x 90x110 exceed
        sla_box = build_binary_stl(_box_triangles(0, 0, 0, 90, 110, 40))
        sla_paths = []
        for i in range(3):
            p = self.tmp_path / f"sla_{i}.stl"
            p.write_bytes(sla_box)
            sla_paths.append(p)
        pf_sla_ok = inspect_multi_stl(sla_paths[:2], track="sla")
        self.assertTrue(pf_sla_ok["ok"])
        self.assertTrue(pf_sla_ok["fits_build_volume"])
        self.assertIsNone(pf_sla_ok["weight_g"])
        self.assertGreater(pf_sla_ok["volume_ml"], 0.0)

        pf_sla_over = inspect_multi_stl(sla_paths, track="sla")
        self.assertFalse(pf_sla_over["fits_build_volume"])
        self.assertIn("Parts exceed single build plate; split into 2 submissions.", pf_sla_over["warnings"])

        # 3. Reject > 10 files (11 total: file + extra_file_1..extra_file_10) -> 400 and zero leftover files
        small_stl = build_binary_stl(_box_triangles(0, 0, 0, 20, 20, 10))
        files_11 = [("file", "p0.stl", small_stl, "application/octet-stream")] + [
            (f"extra_file_{i}", f"p{i}.stl", small_stl, "application/octet-stream")
            for i in range(1, 11)
        ]
        ct_11, body_11 = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Max",
                "contact": "@max",
                "part_name": "Too Many Parts",
                "material": "PLA Black",
            },
            files=files_11,
        )
        st_11, _, _ = self.request(
            "POST", "/api/jobs", body=body_11, headers={"Content-Type": ct_11}, client_ip="198.51.100.71"
        )
        self.assertEqual(st_11, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # 4. Reject non-.stl extra file cleanly and clean up primary file
        ct_bad, body_bad = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Max",
                "contact": "@max",
                "part_name": "Mixed Extensions",
                "material": "PLA Black",
            },
            files=[
                ("file", "p0.stl", small_stl, "application/octet-stream"),
                ("extra_file_1", "notes.obj", b"v 0 0 0\n", "application/octet-stream"),
            ],
        )
        st_bad, _, _ = self.request(
            "POST", "/api/jobs", body=body_bad, headers={"Content-Type": ct_bad}, client_ip="198.51.100.71"
        )
        self.assertEqual(st_bad, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # 5. Reject multi-STL combined with two_part mode
        ct_comb, body_comb = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Max",
                "contact": "@max",
                "part_name": "Invalid Combo",
                "material": "Black",
                "color_mode": "two_part",
                "secondary_material": "White",
            },
            files=[
                ("file", "p0.stl", small_stl, "application/octet-stream"),
                ("file2", "p_sec.stl", small_stl, "application/octet-stream"),
                ("extra_file_1", "p1.stl", small_stl, "application/octet-stream"),
            ],
        )
        st_comb, _, _ = self.request(
            "POST", "/api/jobs", body=body_comb, headers={"Content-Type": ct_comb}, client_ip="198.51.100.71"
        )
        self.assertEqual(st_comb, 400)
        self.assertEqual(list((self.data_dir / "uploads").iterdir()), [])

        # 6. Direct inspect_dual_stl sanity check
        p1 = self.tmp_path / "d1.stl"
        p2 = self.tmp_path / "d2.stl"
        p1.write_bytes(build_binary_stl(_box_triangles(0, 0, 0, 30, 30, 10)))
        p2.write_bytes(build_binary_stl(_box_triangles(0, 0, 4, 30, 30, 18)))
        pf_d = inspect_dual_stl(p1, p2, primary_material="Blue", secondary_material="White")
        self.assertTrue(pf_d["ok"])
        self.assertEqual(pf_d["dimensions_mm"], [30.0, 30.0, 18.0])
        self.assertAlmostEqual(pf_d["overlap_z_mm"], 6.0, places=2)

    # ------------------------------------------------------------------
    # 5. Per-STL Print Quantity / Copies (Single, Multi-STL, Two-Part, Cap)
    # ------------------------------------------------------------------

    def test_per_stl_copies_single_multi_twopart_and_validation(self) -> None:
        stl_a = build_binary_stl(_box_triangles(0, 0, 0, 30, 25, 15))
        stl_b = build_binary_stl(_box_triangles(0, 0, 0, 25, 20, 18))

        # 1. Single STL with copies=4
        ct_1, body_1 = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Clip Set",
                "material": "PLA Green",
                "copies": "4",
            },
            files=[("file", "clip.stl", stl_a, "application/octet-stream")],
        )
        st_1, _, raw_1 = self.request(
            "POST", "/api/jobs", body=body_1, headers={"Content-Type": ct_1}, client_ip="198.51.100.81"
        )
        self.assertEqual(st_1, 201, raw_1)
        job1 = json.loads(raw_1)["job"]
        self.assertEqual(job1["copies"], 4)
        self.assertEqual(job1["total_copies"], 4)
        self.assertEqual(job1["file_count"], 1)
        self.assertEqual(job1["files"][0]["copies"], 4)
        self.assertEqual(job1["preflight"]["total_copies"], 4)
        self.assertEqual(job1["preflight"]["part_count"], 4)
        self.assertEqual(job1["preflight"]["triangle_count"], 48)
        self.assertTrue(job1["preflight"]["fits_build_volume"])

        # ZIP download appends _x4 before .stl
        cookie = self.login_admin()
        st_z1, _, raw_z1 = self.request(
            "GET", f"/api/admin/jobs/{job1['id']}/files.zip", headers={"Cookie": cookie}
        )
        self.assertEqual(st_z1, 200)
        with zipfile.ZipFile(io.BytesIO(raw_z1), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 1)
            self.assertTrue(names[0].endswith("_x4.stl"), names)

        # 2. Multi-STL with per-file copies [3, 2] -> total_copies=5
        ct_m, body_m = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Alex",
                "contact": "@alex",
                "part_name": "Bracket + Cap Pack",
                "material": "PLA Blue",
                "file_copies": "[3, 2]",
            },
            files=[
                ("file", "bracket.stl", stl_a, "application/octet-stream"),
                ("extra_file_1", "cap.stl", stl_b, "application/octet-stream"),
            ],
        )
        st_m, _, raw_m = self.request(
            "POST", "/api/jobs", body=body_m, headers={"Content-Type": ct_m}, client_ip="198.51.100.82"
        )
        self.assertEqual(st_m, 201, raw_m)
        jobm = json.loads(raw_m)["job"]
        self.assertEqual(jobm["copies"], 3)
        self.assertEqual(jobm["total_copies"], 5)
        self.assertEqual(jobm["file_count"], 2)
        self.assertEqual([f["copies"] for f in jobm["files"]], [3, 2])
        self.assertEqual(jobm["preflight"]["total_copies"], 5)
        self.assertEqual([p["copies"] for p in jobm["preflight"]["parts"]], [3, 2])

        # Slicer pending endpoint returns per-file copies
        st_pend, _, raw_pend = self.request(
            "GET", "/api/admin/slicer/pending", headers={"X-Slicer-Token": self.slicer_token}
        )
        self.assertEqual(st_pend, 200)
        pend_map = {j["id"]: j for j in json.loads(raw_pend)["jobs"]}
        self.assertEqual(pend_map[jobm["id"]]["total_copies"], 5)
        self.assertEqual([f["copies"] for f in pend_map[jobm["id"]]["files"]], [3, 2])

        # ZIP download names files with _x3 and _x2
        st_zm, _, raw_zm = self.request(
            "GET", f"/api/admin/jobs/{jobm['id']}/files.zip", headers={"Cookie": cookie}
        )
        self.assertEqual(st_zm, 200)
        with zipfile.ZipFile(io.BytesIO(raw_zm), "r") as zf:
            names_m = sorted(zf.namelist())
            self.assertEqual(len(names_m), 2)
            self.assertTrue(any("_x3.stl" in n for n in names_m), names_m)
            self.assertTrue(any("_x2.stl" in n for n in names_m), names_m)

        # 3. Two-part dual-color assembly with copies=3
        ct_d, body_d = encode_multipart(
            fields={
                "track": "fdm",
                "maker_name": "Kay",
                "contact": "@kay",
                "part_name": "Dual Coin",
                "material": "Black",
                "color_mode": "two_part",
                "secondary_material": "Yellow",
                "copies": "3",
            },
            files=[
                ("file", "coin_body.stl", stl_a, "application/octet-stream"),
                ("file2", "coin_inlay.stl", stl_b, "application/octet-stream"),
            ],
        )
        st_d, _, raw_d = self.request(
            "POST", "/api/jobs", body=body_d, headers={"Content-Type": ct_d}, client_ip="198.51.100.83"
        )
        self.assertEqual(st_d, 201, raw_d)
        jobd = json.loads(raw_d)["job"]
        self.assertEqual(jobd["copies"], 3)
        self.assertEqual(jobd["total_copies"], 3)
        self.assertEqual(jobd["preflight"]["copies"], 3)
        self.assertEqual(jobd["preflight"]["total_copies"], 3)
        self.assertEqual(jobd["preflight"]["part_count"], 3)
        self.assertGreater(jobd["preflight"]["dimensions_mm"][0], 30.0)

        # 4. Reject invalid copies (0, 21, and multi-STL total > 20) with zero orphan files
        uploads_before = set(p.name for p in (self.data_dir / "uploads").iterdir())
        for bad_fields, bad_files in [
            ({"copies": "0"}, [("file", "z.stl", stl_a, "application/octet-stream")]),
            ({"copies": "21"}, [("file", "z.stl", stl_a, "application/octet-stream")]),
            (
                {"file_copies": "[12, 10]"},
                [
                    ("file", "a.stl", stl_a, "application/octet-stream"),
                    ("extra_file_1", "b.stl", stl_b, "application/octet-stream"),
                ],
            ),
        ]:
            base_f = {
                "track": "fdm",
                "maker_name": "Max",
                "contact": "@max",
                "part_name": "Bad Qty",
                "material": "PLA Black",
            }
            base_f.update(bad_fields)
            ct_b, body_b = encode_multipart(fields=base_f, files=bad_files)
            st_b, _, _ = self.request(
                "POST", "/api/jobs", body=body_b, headers={"Content-Type": ct_b}, client_ip="198.51.100.84"
            )
            self.assertEqual(st_b, 400, bad_fields)
        uploads_after = set(p.name for p in (self.data_dir / "uploads").iterdir())
        self.assertEqual(uploads_after, uploads_before)


if __name__ == "__main__":
    unittest.main()
