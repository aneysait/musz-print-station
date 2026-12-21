#!/usr/bin/env python3
"""
Unit and mock-integration tests for tools/slice_worker.py (System 2).
Pure Python 3 stdlib, zero external dependencies.
"""
from __future__ import annotations

import http.server
import io
import json
import logging
import os
import stat
import struct
import sys
import tempfile
import threading
import unittest
from unittest import mock
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "tools"))

import preflight  # noqa: E402
import server as station_server  # noqa: E402
import slice_worker as sw  # noqa: E402


def _make_binary_stl_box(path: Path, sx: float = 40.0, sy: float = 30.0, sz: float = 20.0) -> None:
    v = [
        (0.0, 0.0, 0.0), (sx, 0.0, 0.0), (sx, sy, 0.0), (0.0, sy, 0.0),
        (0.0, 0.0, sz), (sx, 0.0, sz), (sx, sy, sz), (0.0, sy, sz),
    ]
    faces = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]
    with open(path, "wb") as fh:
        fh.write(b"musz test cube".ljust(80, b"\x00"))
        fh.write(struct.pack("<I", len(faces)))
        for a, b, c in faces:
            fh.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *v[a], *v[b], *v[c], 0))


def _make_ascii_stl_triangle(path: Path) -> None:
    path.write_text(
        "solid tri\n"
        "  facet normal 0 0 1\n"
        "    outer loop\n"
        "      vertex 0 0 0\n"
        "      vertex 20 0 0\n"
        "      vertex 0 20 10\n"
        "    endloop\n"
        "  endfacet\n"
        "endsolid tri\n",
        encoding="utf-8",
    )


def _make_sample_bambu_3mf(path: Path, *, broken_model_xml: bool = True, include_png: bool = False) -> None:
    slice_info = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        "  <header>\n"
        '    <header_item key="X-BBL-Client-Type" value="slicer"/>\n'
        '    <header_item key="X-BBL-Client-Version" value="02.09.02.62"/>\n'
        "  </header>\n"
        "  <plate>\n"
        '    <metadata key="index" value="1"/>\n'
        '    <metadata key="printer_model_id" value=""/>\n'
        '    <metadata key="prediction" value="1277"/>\n'
        '    <metadata key="weight" value="8.67"/>\n'
        '    <metadata key="support_used" value="false"/>\n'
        '    <filament id="1" type="PLA" color="#00AE42" used_g="8.67"/>\n'
        "    <layer_filament_lists>\n"
        '      <layer_filament_list filament_list="0" layer_ranges="0 99"/>\n'
        "    </layer_filament_lists>\n"
        "  </plate>\n"
        "</config>\n"
    )
    if broken_model_xml:
        model_settings = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<config>\n"
            '  <object id="2">\n'
            '    <metadata key="name" value="part.stl"/>\n'
            '    <metadata key="compatible_printers" value=""Bambu Lab X2D 0.4 nozzle""/>\n'
            "  </object>\n"
            "</config>\n"
        )
    else:
        model_settings = (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            "<config><object id=\"2\"><metadata key=\"name\" value=\"part.stl\"/></object></config>\n"
        )

    gcode = (
        "; HEADER_BLOCK_START\n"
        "; BambuStudio 02.09.02.62\n"
        "; model printing time: 16m 8s; total estimated time: 21m 17s\n"
        "; total layer number: 100\n"
        "; total filament weight [g] : 8.67\n"
        "; HEADER_BLOCK_END\n"
        "G28\n"
    )
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        "  <resources>\n"
        '    <object id="1" type="model"><mesh>\n'
        "      <vertices>\n"
        '        <vertex x="0" y="0" z="0"/><vertex x="20" y="0" z="0"/>\n'
        '        <vertex x="20" y="20" z="0"/><vertex x="0" y="20" z="15"/>\n'
        "      </vertices>\n"
        "      <triangles>\n"
        '        <triangle v1="0" v2="1" v3="2"/><triangle v1="0" v2="2" v3="3"/>\n'
        '        <triangle v1="0" v2="1" v3="3"/><triangle v1="1" v2="2" v3="3"/>\n'
        "      </triangles>\n"
        "    </mesh></object>\n"
        "  </resources>\n"
        '  <build><item objectid="1" transform="1 0 0 0 1 0 0 0 1 118 118 0"/></build>\n'
        "</model>\n"
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Metadata/slice_info.config", slice_info)
        zf.writestr("Metadata/model_settings.config", model_settings)
        zf.writestr("Metadata/plate_1.gcode", gcode)
        zf.writestr("3D/3dmodel.model", model_xml)
        if include_png:
            png = sw.encode_rgb_png(4, 4, bytearray([40, 180, 100] * 16))
            zf.writestr("Metadata/plate_1.png", png)


class TestParsersAndProfiles(unittest.TestCase):
    def test_parse_duration_seconds(self) -> None:
        self.assertEqual(sw.parse_duration_seconds("21m 17s"), 21 * 60 + 17)
        self.assertEqual(sw.parse_duration_seconds("1h 23m 45s"), 3600 + 23 * 60 + 45)
        self.assertEqual(sw.parse_duration_seconds("2d 3h 4m 5s"), 2 * 86400 + 3 * 3600 + 4 * 60 + 5)
        self.assertIsNone(sw.parse_duration_seconds("unknown"))

    def test_parse_gcode_bambu_and_prusaslicer(self) -> None:
        bambu_gc = (
            "; BambuStudio 02.09.02.62\n"
            "; model printing time: 16m 8s; total estimated time: 21m 17s\n"
            "; total layer number: 100\n"
            "; total filament weight [g] : 8.67\n"
        )
        m1 = sw.parse_gcode_header_metrics(bambu_gc)
        self.assertEqual(m1["est_seconds"], 1277)
        self.assertEqual(m1["weight_g"], 8.67)
        self.assertEqual(m1["layer_count"], 100)
        self.assertEqual(m1["slicer_name"], "BambuStudio 02.09.02.62")

        prusa_gc = (
            "; generated by PrusaSlicer 2.9.7\n"
            "G1 X10 Y10\n"
            "; total layers count = 142\n"
            "; total filament used [g] = 43.25\n"
            "; estimated printing time (normal mode) = 1h 42m 10s\n"
        )
        m2 = sw.parse_gcode_header_metrics(prusa_gc)
        self.assertEqual(m2["est_seconds"], 3600 + 42 * 60 + 10)
        self.assertEqual(m2["weight_g"], 43.25)
        self.assertEqual(m2["layer_count"], 142)
        self.assertEqual(m2["slicer_name"], "PrusaSlicer 2.9.7")

    def test_parse_slice_info_xml(self) -> None:
        raw = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<config><header><header_item key="X-BBL-Client-Version" value="02.09.02.62"/></header>'
            '<plate><metadata key="prediction" value="11100"/><metadata key="weight" value="64.3"/>'
            '<filament id="1" type="PETG" used_g="64.3"/>'
            '<layer_filament_lists><layer_filament_list filament_list="0" layer_ranges="0 249"/></layer_filament_lists>'
            "</plate></config>"
        ).encode("utf-8")
        parsed = sw.parse_slice_info_xml(raw)
        self.assertEqual(parsed["est_seconds"], 11100)
        self.assertEqual(parsed["weight_g"], 64.3)
        self.assertEqual(parsed["filament_type"], "PETG")
        self.assertEqual(parsed["layer_count"], 250)
        self.assertEqual(parsed["slicer_version"], "02.09.02.62")

    def test_material_preset_mapping(self) -> None:
        self.assertEqual(sw.resolve_material_preset("PLA Black")[0], "PLA")
        self.assertEqual(sw.resolve_material_preset("PLA Any")[1], "Bambu PLA Basic @BBL X2D 0.4 nozzle")
        self.assertEqual(sw.resolve_material_preset("PETG White"), ("PETG", "Bambu PETG HF @BBL X2D 0.4 nozzle"))
        self.assertEqual(sw.resolve_material_preset("ABS Grey"), ("ABS", "Bambu ABS @BBL X2D 0.4 nozzle"))
        self.assertEqual(sw.resolve_material_preset("TPU 95A"), ("TPU", "Bambu TPU 95A HF @BBL X2D 0.4 nozzle"))
        self.assertEqual(sw.resolve_material_preset("PLA-CF"), ("PLA-CF", "Bambu PLA-CF @BBL X2D 0.4 nozzle"))

    def test_flatten_profile_inheritance_and_templates(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bbl = Path(td) / "BBL"
            (bbl / "machine").mkdir(parents=True)
            (bbl / "machine" / "base.json").write_text(
                json.dumps({"name": "base", "machine_max_speed_x": ["500"], "machine_end_gcode": "OLD"}),
                encoding="utf-8",
            )
            (bbl / "machine" / "Bambu Lab X2D 0.4 nozzle.json").write_text(
                json.dumps({
                    "name": "Bambu Lab X2D 0.4 nozzle",
                    "inherits": "base",
                    "printable_area": ["0x0", "256x0", "256x256", "0x256 "],
                }),
                encoding="utf-8",
            )
            (bbl / "machine" / "Bambu Lab X2D 0.4 nozzle template machine_start_gcode.json").write_text(
                json.dumps({"machine_start_gcode": "; X2D START\nG28"}),
                encoding="utf-8",
            )
            (bbl / "machine" / "Bambu Lab X2D 0.4 nozzle template machine_end_gcode.json").write_text(
                json.dumps({"machine_end_gcode": "; X2D END\nM84"}),
                encoding="utf-8",
            )

            flat = sw.flatten_bbl_profile(bbl, "machine", "Bambu Lab X2D 0.4 nozzle")
            self.assertNotIn("inherits", flat)
            self.assertEqual(flat["machine_max_speed_x"], ["500"])
            self.assertEqual(flat["machine_start_gcode"], "; X2D START\nG28")
            self.assertEqual(flat["machine_end_gcode"], "; X2D END\nM84")
            self.assertEqual(flat["printable_area"][-1], "0x256")


class TestThreeMfAndPreviewRenderer(unittest.TestCase):
    def test_postprocess_3mf_fixes_xml_and_passes_preflight_inspect(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src = root / "raw.3mf"
            dst = root / "clean.3mf"
            uploads = root / "uploads"
            _make_sample_bambu_3mf(src, broken_model_xml=True, include_png=False)

            tris = sw.load_3mf_triangles(src)
            self.assertEqual(len(tris), 4)
            png = sw.render_mesh_preview_png(tris, width=240, height=180, base_rgb=sw.pick_material_rgb("PLA Green"))
            self.assertIsNotNone(png)
            assert png is not None
            self.assertTrue(png.startswith(sw.PNG_MAGIC))

            final_png = sw.postprocess_3mf(src, dst, preview_png=png)
            self.assertEqual(final_png, png)

            # Verify model_settings.config XML now parses cleanly
            with zipfile.ZipFile(dst, "r") as zf:
                ET.fromstring(zf.read("Metadata/model_settings.config"))
                self.assertIn("Metadata/plate_1.png", zf.namelist())

            # Verify server preflight.inspect_3mf accepts it cleanly with ZERO warnings
            insp = preflight.inspect_3mf(dst, uploads)
            self.assertTrue(insp["ok"])
            self.assertTrue(insp["sliced"])
            self.assertEqual(insp["est_minutes"], 22)
            self.assertEqual(insp["weight_g"], 8.7)
            self.assertEqual(insp["filament_type"], "PLA")
            self.assertIn("X2D", insp["printer_model"])
            self.assertEqual(insp["warnings"], [])
            self.assertIsNotNone(insp["preview_path"])
            self.assertTrue(Path(insp["preview_path"]).is_file())

    def test_stl_loaders_binary_and_ascii_and_preview_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            bin_stl = Path(td) / "cube.stl"
            asc_stl = Path(td) / "tri.stl"
            _make_binary_stl_box(bin_stl)
            _make_ascii_stl_triangle(asc_stl)

            tris_bin = sw.load_stl_triangles(bin_stl)
            tris_asc = sw.load_stl_triangles(asc_stl)
            self.assertEqual(len(tris_bin), 12)
            self.assertEqual(len(tris_asc), 1)

            png = sw.render_mesh_preview_png(tris_bin, width=320, height=240, base_rgb=(66, 138, 224))
            self.assertIsNotNone(png)
            assert png is not None
            self.assertTrue(png.startswith(sw.PNG_MAGIC))
            # Check IHDR width & height bytes
            w, h = struct.unpack(">II", png[16:24])
            self.assertEqual((w, h), (320, 240))
            self.assertLess(len(png), sw.MAX_PREVIEW_BYTES)


class TestMultipartAndEndToEndMockServer(unittest.TestCase):
    def test_multipart_compatible_with_station_server_parser(self) -> None:
        pf_json = json.dumps({"ok": True, "sliced": True, "est_minutes": 42, "weight_g": 19.4})
        png_bytes = sw.encode_rgb_png(2, 2, bytearray([10, 20, 30] * 4))
        fake_3mf = b"PK\x03\x04fake3mfbytes"
        ctype, body = sw.build_multipart_body(
            {"preflight_json": pf_json},
            [
                ("sliced_file", "MSZ-001_part_X2D.3mf", "model/3mf", fake_3mf),
                ("preview_png", "plate_1.png", "image/png", png_bytes),
            ],
        )
        fields, files = station_server.parse_multipart_form_data(ctype, body)
        self.assertEqual(json.loads(fields["preflight_json"])["est_minutes"], 42)
        self.assertEqual(files["sliced_file"][0], "MSZ-001_part_X2D.3mf")
        self.assertEqual(files["sliced_file"][1], fake_3mf)
        self.assertEqual(files["preview_png"][1], png_bytes)

    def test_end_to_end_poll_slice_upload_and_zero_secret_leak(self) -> None:
        secret_proxy = "PROXY_SECRET_999888777"
        secret_snap = "SNAP_SECRET_111222333"

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stl_path = root / "bracket.stl"
            _make_binary_stl_box(stl_path, 50.0, 40.0, 25.0)
            stl_bytes = stl_path.read_bytes()

            # Build fake BambuStudio executable that writes a realistic 3MF + result.json
            fake_slicer = root / "fake_bambu.py"
            fake_slicer.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys, zipfile\n"
                "if '--help' in sys.argv:\n"
                "    print('BambuStudio-02.09.02.62:')\n"
                "    sys.exit(0)\n"
                "outdir = pathlib.Path(sys.argv[sys.argv.index('--outputdir') + 1])\n"
                "out3mf = outdir / sys.argv[sys.argv.index('--export-3mf') + 1]\n"
                "outdir.mkdir(parents=True, exist_ok=True)\n"
                "(outdir / 'result.json').write_text(json.dumps({\n"
                "    'return_code': 0, 'error_string': 'Success.',\n"
                "    'sliced_plates': [{'total_predication': 2345.0, 'filaments': [{'total_used_g': 18.42}], 'times': {'support_toolpath_time': 0}}]\n"
                "}))\n"
                "with zipfile.ZipFile(out3mf, 'w') as z:\n"
                "    z.writestr('Metadata/slice_info.config', "
                "'<?xml version=\"1.0\"?><config><header><header_item key=\"X-BBL-Client-Version\" value=\"02.09.02.62\"/></header>"
                "<plate><metadata key=\"printer_model_id\" value=\"\"/><metadata key=\"prediction\" value=\"2345\"/>"
                "<metadata key=\"weight\" value=\"18.42\"/><filament id=\"1\" type=\"PLA\" used_g=\"18.42\"/>"
                "<layer_filament_lists><layer_filament_list filament_list=\"0\" layer_ranges=\"0 124\"/></layer_filament_lists></plate></config>')\n"
                "    z.writestr('Metadata/model_settings.config', "
                "'<?xml version=\"1.0\"?><config><object id=\"1\"><metadata key=\"compatible_printers\" value=\"\"Bambu Lab X2D 0.4 nozzle\"\"/></object></config>')\n"
                "    z.writestr('Metadata/plate_1.gcode', '; BambuStudio 02.09.02.62\\n; total layer number: 125\\n; total estimated time: 39m 5s\\n; total filament weight [g] : 18.42\\n')\n"
                "    z.writestr('3D/3dmodel.model', "
                "'<?xml version=\"1.0\"?><model xmlns=\"http://schemas.microsoft.com/3dmanufacturing/core/2015/02\"><resources><object id=\"1\" type=\"model\"><mesh>"
                "<vertices><vertex x=\"0\" y=\"0\" z=\"0\"/><vertex x=\"50\" y=\"0\" z=\"0\"/><vertex x=\"50\" y=\"40\" z=\"0\"/><vertex x=\"0\" y=\"40\" z=\"25\"/></vertices>"
                "<triangles><triangle v1=\"0\" v2=\"1\" v3=\"2\"/><triangle v1=\"0\" v2=\"2\" v3=\"3\"/></triangles>"
                "</mesh></object></resources><build><item objectid=\"1\"/></build></model>')\n",
                encoding="utf-8",
            )
            fake_slicer.chmod(stat.S_IRWXU)

            profiles_dir = root / "profiles"
            profiles_dir.mkdir()
            for fn in ("machine_x2d_04.json", "process_x2d_020_standard.json", "filament_Bambu_PLA_Basic_BBL_X2D_0.4_nozzle.json"):
                (profiles_dir / fn).write_text("{}", encoding="utf-8")

            captured: dict[str, Any] = {"headers": [], "result_fields": None, "result_files": None}

            class MockHandler(http.server.BaseHTTPRequestHandler):
                def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                    pass

                def _check_auth(self) -> bool:
                    captured["headers"].append({
                        "proxy": self.headers.get("X-Mu-Machines-Key"),
                        "slicer": self.headers.get("X-Slicer-Token"),
                    })
                    if self.headers.get("X-Mu-Machines-Key") != secret_proxy or self.headers.get("X-Slicer-Token") != secret_snap:
                        self.send_response(401)
                        self.end_headers()
                        return False
                    return True

                def do_GET(self) -> None:  # noqa: N802
                    if not self._check_auth():
                        return
                    if self.path == "/musz-print/api/admin/slicer/pending":
                        payload = json.dumps({
                            "jobs": [{
                                "id": 7,
                                "code": "MSZ-007",
                                "track": "fdm",
                                "material": "PLA Green",
                                "part_name": "Motor Bracket",
                                "file_name": "bracket.stl",
                                "preflight": None,
                            }]
                        }).encode("utf-8")
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(payload)
                        return
                    if self.path == "/musz-print/api/admin/slicer/jobs/7/file":
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", str(len(stl_bytes)))
                        self.end_headers()
                        self.wfile.write(stl_bytes)
                        return
                    self.send_response(404)
                    self.end_headers()

                def do_POST(self) -> None:  # noqa: N802
                    if not self._check_auth():
                        return
                    if self.path == "/musz-print/api/admin/slicer/jobs/7/result":
                        cl = int(self.headers.get("Content-Length", "0"))
                        body = self.rfile.read(cl)
                        fields, files = station_server.parse_multipart_form_data(
                            self.headers.get("Content-Type", ""), body
                        )
                        captured["result_fields"] = fields
                        captured["result_files"] = files
                        self.send_response(200)
                        self.send_header("Content-Type", "application/json")
                        self.end_headers()
                        self.wfile.write(b'{"ok": true}')
                        return
                    self.send_response(404)
                    self.end_headers()

            httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
            port = httpd.server_address[1]
            t = threading.Thread(target=httpd.serve_forever, daemon=True)
            t.start()

            log_stream = io.StringIO()
            handler = logging.StreamHandler(log_stream)
            sw.LOG.addHandler(handler)
            old_no_proxy = os.environ.get("NO_PROXY")
            os.environ["NO_PROXY"] = "127.0.0.1,localhost"
            try:
                rc = sw.main([
                    "--url", f"http://127.0.0.1:{port}/musz-print",
                    "--proxy-key", secret_proxy,
                    "--slicer-token", secret_snap,
                    "--slicer-cmd", str(fake_slicer),
                    "--slicer-root", str(root / "nonexistent_root"),
                    "--profiles-dir", str(profiles_dir),
                    "--once",
                ])
                self.assertEqual(rc, 0)
            finally:
                sw.LOG.removeHandler(handler)
                httpd.shutdown()
                httpd.server_close()
                if old_no_proxy is None:
                    os.environ.pop("NO_PROXY", None)
                else:
                    os.environ["NO_PROXY"] = old_no_proxy

            # Assert exact auth headers sent on all 3 requests
            self.assertEqual(len(captured["headers"]), 3)
            for h in captured["headers"]:
                self.assertEqual(h["proxy"], secret_proxy)
                self.assertEqual(h["slicer"], secret_snap)

            # Assert uploaded preflight_json, sliced_file (.3mf), and preview_png
            pf = json.loads(captured["result_fields"]["preflight_json"])
            self.assertTrue(pf["ok"])
            self.assertTrue(pf["sliced"])
            self.assertFalse(pf["estimated"])
            self.assertEqual(pf["slicer_name"], "BambuStudio 02.09.02.62")
            self.assertEqual(pf["est_minutes"], 40)  # ceil(2345/60)
            self.assertEqual(pf["weight_g"], 18.4)
            self.assertEqual(pf["layer_count"], 125)
            self.assertEqual(pf["filament_type"], "PLA")
            self.assertEqual(pf["printer_model"], "Bambu Lab X2D")
            self.assertFalse(pf["auto_overnight"])

            files = captured["result_files"]
            self.assertIn("sliced_file", files)
            self.assertTrue(files["sliced_file"][0].endswith("_X2D.3mf"))
            self.assertIn("preview_png", files)
            self.assertTrue(files["preview_png"][1].startswith(sw.PNG_MAGIC))

            # Assert zero secret leakage in logs or uploaded preflight JSON
            log_text = log_stream.getvalue()
            self.assertNotIn(secret_proxy, log_text)
            self.assertNotIn(secret_snap, log_text)
            self.assertNotIn(secret_proxy, captured["result_fields"]["preflight_json"])
            self.assertNotIn(secret_snap, captured["result_fields"]["preflight_json"])


class TestErrorsTimeoutsAndSecurity(unittest.TestCase):
    def test_timeout_kills_slicer_and_raises_timeout_error(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sleeper = root / "slow_slicer.py"
            sleeper.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n", encoding="utf-8")
            sleeper.chmod(stat.S_IRWXU)
            stl = root / "p.stl"
            _make_binary_stl_box(stl)
            p_json = root / "p.json"
            p_json.write_text("{}", encoding="utf-8")

            with self.assertRaises(TimeoutError):
                sw.slice_job_file(
                    stl,
                    root / "work",
                    slicer_bin=sleeper,
                    profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                    slicer_name="SlowSlicer",
                    timeout=1,
                )

    def test_oversized_slicer_failure_and_cooldown_prevents_spin_loop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            fail_slicer = root / "fail_slicer.py"
            fail_slicer.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys\n"
                "outdir = pathlib.Path(sys.argv[sys.argv.index('--outputdir') + 1])\n"
                "outdir.mkdir(parents=True, exist_ok=True)\n"
                "(outdir / 'result.json').write_text(json.dumps({'return_code': -50, 'error_string': 'One of the plate is empty or has no object fully inside it.'}))\n"
                "sys.exit(206)\n",
                encoding="utf-8",
            )
            fail_slicer.chmod(stat.S_IRWXU)
            p_json = root / "p.json"
            p_json.write_text("{}", encoding="utf-8")

            uploaded: list[dict[str, Any]] = []
            downloads = 0

            class FakeClient:
                def fetch_pending(self) -> list[dict[str, Any]]:
                    return [{"id": 99, "code": "MSZ-099", "material": "PLA", "file_name": "huge.stl"}]

                def download_job_file(self, job_id: int, dest: Path, max_bytes: int = sw.MAX_FILE_BYTES) -> int:
                    nonlocal downloads
                    downloads += 1
                    _make_binary_stl_box(dest, 300.0, 300.0, 50.0)
                    return dest.stat().st_size

                def upload_result(self, job_id: int, preflight: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
                    uploaded.append(preflight)
                    return {"ok": True}

            worker = sw.SliceWorker(
                FakeClient(),  # type: ignore[arg-type]
                slicer_bin=fail_slicer,
                profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                slicer_name="BambuStudio 02.09.02.62",
            )
            # First poll tries and uploads a friendly warning
            worker.poll_once()
            self.assertEqual(downloads, 1)
            self.assertEqual(len(uploaded), 1)
            self.assertFalse(uploaded[0]["sliced"])
            self.assertIn("256x256x256", uploaded[0]["warnings"][0])

            # Immediate second poll skips job during cooldown (no CPU thrashing)
            worker.poll_once()
            self.assertEqual(downloads, 1)

    def test_redact_secrets_strips_tokens_from_errors(self) -> None:
        raw = "HTTP 401 with key=SECRET_A_12345 and token=SECRET_B_67890"
        clean = sw.redact_secrets(raw, ("SECRET_A_12345", "SECRET_B_67890"))
        self.assertNotIn("SECRET_A_12345", clean)
        self.assertNotIn("SECRET_B_67890", clean)
        self.assertEqual(clean.count("[REDACTED]"), 2)

    def test_download_rejects_oversized_file_and_overnight_routing(self) -> None:
        class HugeHandler(http.server.BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                pass

            def do_GET(self) -> None:  # noqa: N802
                self.send_response(200)
                self.send_header("Content-Length", str(sw.MAX_FILE_BYTES + 1024))
                self.end_headers()

        httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), HugeHandler)
        port = httpd.server_address[1]
        t = threading.Thread(target=httpd.serve_forever, daemon=True)
        t.start()
        old_no_proxy = os.environ.get("NO_PROXY")
        os.environ["NO_PROXY"] = "127.0.0.1,localhost"
        try:
            client = sw.StationClient(f"http://127.0.0.1:{port}/musz-print", "p", "s")
            with tempfile.TemporaryDirectory() as td:
                with self.assertRaises(ValueError):
                    client.download_job_file(1, Path(td) / "huge.stl")
        finally:
            httpd.shutdown()
            httpd.server_close()
            if old_no_proxy is None:
                os.environ.pop("NO_PROXY", None)
            else:
                os.environ["NO_PROXY"] = old_no_proxy

        # Also verify overnight auto-routing when est_minutes > daytime_cap_minutes
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            prusa_fake = root / "prusa-slicer"
            prusa_fake.write_text(
                "#!/usr/bin/env python3\n"
                "import pathlib, sys\n"
                "out = pathlib.Path(sys.argv[sys.argv.index('--output') + 1])\n"
                "out.write_text('; generated by PrusaSlicer 2.9.7\\n; total layers count = 350\\n; total filament used [g] = 112.4\\n; estimated printing time (normal mode) = 4h 15m 0s\\n')\n",
                encoding="utf-8",
            )
            prusa_fake.chmod(stat.S_IRWXU)
            stl = root / "tall.stl"
            _make_binary_stl_box(stl, 60.0, 60.0, 70.0)
            res = sw.slice_job_file(
                stl,
                root / "w",
                material="PETG Blue",
                slicer_bin=prusa_fake,
                profile_paths={},
                slicer_name="PrusaSlicer 2.9.7",
                slicer_mode="prusaslicer",
            )
            self.assertTrue(res["ok"])
            self.assertTrue(res["preflight"]["auto_overnight"])
            self.assertEqual(res["preflight"]["est_minutes"], 255)
            self.assertEqual(res["preflight"]["weight_g"], 112.4)
            self.assertEqual(res["preflight"]["layer_count"], 350)
            self.assertEqual(res["preflight"]["filament_type"], "PETG")
            self.assertIsNotNone(res["preview_png"])


class TestDualColorTimingAndMultiStlWorker(unittest.TestCase):
    def test_default_poll_interval_is_five_seconds(self) -> None:
        args = sw.parse_args([])
        self.assertEqual(args.interval, 5)

        sys.path.insert(0, str(PROJECT_ROOT / "deploy"))
        import deploy_slicer_worker as deploy_mod  # noqa: E402

        unit = deploy_mod.build_slicer_service_unit()
        self.assertIn("--interval 5", unit)

    def test_layer_swap_custom_gcode_xml_injection_and_two_tone_png(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stl = root / "badge.stl"
            _make_binary_stl_box(stl, 40.0, 40.0, 20.0)

            # Verify two-tone render differs from single-tone render
            tris = sw.load_stl_triangles(stl)
            png_single = sw.render_mesh_preview_png(
                tris, width=200, height=150, base_rgb=sw.pick_material_rgb("Green")
            )
            png_two_tone = sw.render_mesh_preview_png(
                tris,
                width=200,
                height=150,
                base_rgb=sw.pick_material_rgb("Green"),
                secondary_rgb=sw.pick_material_rgb("White"),
                swap_z_mm=10.0,
            )
            self.assertIsNotNone(png_single)
            self.assertIsNotNone(png_two_tone)
            self.assertTrue(png_two_tone.startswith(sw.PNG_MAGIC))  # type: ignore[union-attr]
            self.assertNotEqual(png_single, png_two_tone)

            # Fake BambuStudio that records CLI args and writes a valid 3MF (without custom_gcode_per_layer.xml)
            args_log = root / "bambu_args.json"
            fake_slicer = root / "fake_bambu_swap.py"
            fake_slicer.write_text(
                "#!/usr/bin/env python3\n"
                f"import json, pathlib, sys, zipfile\n"
                f"pathlib.Path({str(args_log)!r}).write_text(json.dumps(sys.argv[1:]))\n"
                "outdir = pathlib.Path(sys.argv[sys.argv.index('--outputdir') + 1])\n"
                "out3mf = outdir / sys.argv[sys.argv.index('--export-3mf') + 1]\n"
                "outdir.mkdir(parents=True, exist_ok=True)\n"
                "(outdir / 'result.json').write_text(json.dumps({\n"
                "    'return_code': 0, 'error_string': 'Success.',\n"
                "    'sliced_plates': [{'total_predication': 1800.0, 'filaments': [{'total_used_g': 12.0}], 'times': {'support_toolpath_time': 0}}]\n"
                "}))\n"
                "with zipfile.ZipFile(out3mf, 'w') as z:\n"
                "    z.writestr('Metadata/slice_info.config', "
                "'<?xml version=\"1.0\"?><config><plate><metadata key=\"printer_model_id\" value=\"\"/>"
                "<metadata key=\"prediction\" value=\"1800\"/><metadata key=\"weight\" value=\"12.0\"/>"
                "<filament id=\"1\" type=\"PLA\" used_g=\"12.0\"/></plate></config>')\n"
                "    z.writestr('Metadata/plate_1.gcode', '; total layer number: 100\\n; total estimated time: 30m 0s\\n; total filament weight [g] : 12.0\\n')\n",
                encoding="utf-8",
            )
            fake_slicer.chmod(stat.S_IRWXU)

            p_json = root / "p.json"
            p_json.write_text('{"filament_id": "GFA00"}', encoding="utf-8")
            res = sw.slice_job_file(
                stl,
                root / "work",
                material="Green + White",
                secondary_material="White",
                color_mode="layer_swap",
                color_swap_z_mm=10.4,
                slicer_bin=fake_slicer,
                profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                slicer_name="BambuStudio 02.09.02.62",
            )
            self.assertTrue(res["ok"])
            # Single-filament result gets calibrated +2 min (120s) + 2.5g AMS swap overhead
            self.assertEqual(res["preflight"]["est_minutes"], 32)
            self.assertAlmostEqual(res["preflight"]["weight_g"], 14.5, places=1)
            self.assertEqual(res["preflight"]["color_mode"], "layer_swap")
            self.assertEqual(res["preflight"]["swap_layer"], 52)
            self.assertEqual(res["preflight"]["colors"], ["Green", "White"])
            self.assertIsNotNone(res["preview_png"])
            self.assertTrue(res["preview_png"].startswith(sw.PNG_MAGIC))

            cli_args = json.loads(args_log.read_text(encoding="utf-8"))
            self.assertIn("--allow-multicolor-oneplate", cli_args)
            fil_arg = cli_args[cli_args.index("--load-filaments") + 1]
            self.assertIn(";", fil_arg)
            input_3mfs = [a for a in cli_args if a.endswith("layer_swap_assembly.3mf")]
            self.assertEqual(len(input_3mfs), 1)

            # Inspect generated layer_swap_assembly.3mf for single-nozzle AMS mapping + modifier_part
            with zipfile.ZipFile(input_3mfs[0], "r") as zin:
                ms_root = ET.fromstring(zin.read("Metadata/model_settings.config").decode("utf-8"))
                plate_meta = {
                    m.attrib.get("key"): m.attrib.get("value")
                    for m in ms_root.findall("./plate/metadata")
                }
                self.assertEqual(plate_meta.get("filament_map_mode"), "Manual")
                self.assertEqual(plate_meta.get("filament_maps"), "1 1")
                mod_parts = [p for p in ms_root.findall(".//part") if p.attrib.get("subtype") == "modifier_part"]
                self.assertEqual(len(mod_parts), 1)
                mod_ext = next(m.attrib["value"] for m in mod_parts[0].findall("metadata") if m.attrib.get("key") == "extruder")
                self.assertEqual(mod_ext, "2")

            # Fallback custom_gcode_per_layer.xml still injected when fake slicer only emits 1 filament
            assert res["sliced_3mf_path"] is not None
            with zipfile.ZipFile(res["sliced_3mf_path"], "r") as zf:
                self.assertIn("Metadata/custom_gcode_per_layer.xml", zf.namelist())
                cg_xml = zf.read("Metadata/custom_gcode_per_layer.xml").decode("utf-8")
                ET.fromstring(cg_xml)
                self.assertIn('top_z="10.4"', cg_xml)
                self.assertIn('extruder="2"', cg_xml)

    def test_two_part_multi_object_3mf_assembly_and_worker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "base.stl"
            p2 = root / "top.stl"
            _make_binary_stl_box(p1, 40.0, 30.0, 12.0)
            # Offset second box in CAD coordinates to verify relative alignment is preserved
            v = [
                (10.0, 5.0, 12.0), (30.0, 5.0, 12.0), (30.0, 25.0, 12.0), (10.0, 25.0, 12.0),
                (10.0, 5.0, 22.0), (30.0, 5.0, 22.0), (30.0, 25.0, 22.0), (10.0, 25.0, 22.0),
            ]
            faces = [
                (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
                (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
                (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
            ]
            with open(p2, "wb") as fh:
                fh.write(b"musz part2".ljust(80, b"\x00"))
                fh.write(struct.pack("<I", len(faces)))
                for a, b, c in faces:
                    fh.write(struct.pack("<12fH", 0.0, 0.0, 0.0, *v[a], *v[b], *v[c], 0))

            asm_path = root / "asm.3mf"
            info = sw.build_dual_part_3mf(p1, p2, asm_path, part1_name="base.stl", part2_name="top.stl")
            self.assertEqual(info["span_mm"], (40.0, 30.0, 22.0))
            self.assertEqual(info["part1_triangles"], 12)
            self.assertEqual(info["part2_triangles"], 12)

            with zipfile.ZipFile(asm_path, "r") as zf:
                model_root = ET.fromstring(zf.read("3D/3dmodel.model"))
                settings_xml = zf.read("Metadata/model_settings.config").decode("utf-8")
                settings_root = ET.fromstring(settings_xml)

            # Verify shared parent object id="3" with components 1 and 2 at identity transform
            objs = {el.attrib.get("id"): el for el in model_root.iter() if el.tag.endswith("object")}
            self.assertEqual(set(objs.keys()), {"1", "2", "3"})
            # Verify part 1 rests on Z=0 and part 2 starts at Z=12.0 (relative CAD coords preserved!)
            z1 = [float(el.attrib["z"]) for el in objs["1"].iter() if el.tag.endswith("vertex")]
            z2 = [float(el.attrib["z"]) for el in objs["2"].iter() if el.tag.endswith("vertex")]
            self.assertAlmostEqual(min(z1), 0.0, places=3)
            self.assertAlmostEqual(max(z1), 12.0, places=3)
            self.assertAlmostEqual(min(z2), 12.0, places=3)
            self.assertAlmostEqual(max(z2), 22.0, places=3)

            # Verify extruder assignments 1 and 2 in model_settings.config AND single-nozzle AMS plate lock
            parts = settings_root.findall(".//part")
            extruders = {
                pt.attrib["id"]: next(
                    m.attrib["value"] for m in pt.findall("metadata") if m.attrib.get("key") == "extruder"
                )
                for pt in parts
            }
            self.assertEqual(extruders, {"1": "1", "2": "2"})
            plate_meta = {
                m.attrib.get("key"): m.attrib.get("value")
                for m in settings_root.findall("./plate/metadata")
            }
            self.assertEqual(plate_meta.get("filament_map_mode"), "Manual")
            self.assertEqual(plate_meta.get("filament_maps"), "1 1")
            self.assertEqual(info["bed_center_mm"], (128.0, 128.0))

            # Verify two-tone dual preview render succeeds
            dual_png = sw.render_dual_mesh_preview_png(
                sw.load_stl_triangles(p1),
                sw.load_stl_triangles(p2),
                width=200,
                height=150,
                rgb_a=(54, 118, 218),
                rgb_b=(226, 232, 240),
            )
            self.assertIsNotNone(dual_png)
            self.assertTrue(dual_png.startswith(sw.PNG_MAGIC))  # type: ignore[union-attr]

    def test_multi_stl_worker_downloads_all_files_slices_one_plate_and_renders_preview(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            stl_paths = [root / "a.stl", root / "b.stl", root / "c.stl"]
            _make_binary_stl_box(stl_paths[0], 40.0, 30.0, 20.0)
            _make_binary_stl_box(stl_paths[1], 30.0, 25.0, 18.0)
            _make_binary_stl_box(stl_paths[2], 20.0, 20.0, 15.0)
            stl_blobs = [p.read_bytes() for p in stl_paths]

            captured_cli: list[list[str]] = []
            args_file = root / "multi_cli_args.json"
            fake_slicer = root / "fake_bambu_multi.py"
            fake_slicer.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys, zipfile\n"
                f"pathlib.Path({str(args_file)!r}).write_text(json.dumps(sys.argv[1:]))\n"
                "outdir = pathlib.Path(sys.argv[sys.argv.index('--outputdir') + 1])\n"
                "out3mf = outdir / sys.argv[sys.argv.index('--export-3mf') + 1]\n"
                "outdir.mkdir(parents=True, exist_ok=True)\n"
                "(outdir / 'result.json').write_text(json.dumps({\n"
                "    'return_code': 0, 'error_string': 'Success.',\n"
                "    'sliced_plates': [{'total_predication': 3120.0, 'filaments': [{'total_used_g': 31.4}], 'times': {'support_toolpath_time': 0}}]\n"
                "}))\n"
                "with zipfile.ZipFile(out3mf, 'w') as z:\n"
                "    z.writestr('Metadata/slice_info.config', "
                "'<?xml version=\"1.0\"?><config><plate><metadata key=\"printer_model_id\" value=\"\"/>"
                "<metadata key=\"prediction\" value=\"3120\"/><metadata key=\"weight\" value=\"31.4\"/>"
                "<filament id=\"1\" type=\"PLA\" used_g=\"31.4\"/></plate></config>')\n"
                "    z.writestr('Metadata/plate_1.gcode', '; BambuStudio 02.09.02.62\\n; total layer number: 100\\n; total estimated time: 52m 0s\\n; total filament weight [g] : 31.4\\n')\n",
                encoding="utf-8",
            )
            fake_slicer.chmod(stat.S_IRWXU)

            p_json = root / "p.json"
            p_json.write_text('{"filament_id": "GFA00"}', encoding="utf-8")

            downloaded_indices: list[int] = []
            uploaded: list[dict[str, Any]] = []

            class MultiFakeClient:
                def fetch_pending(self) -> list[dict[str, Any]]:
                    return [{
                        "id": 42,
                        "code": "SZ-042",
                        "track": "fdm",
                        "material": "Green + White",
                        "part_name": "Batch of 3",
                        "file_name": "a.stl",
                        "color_mode": "layer_swap",
                        "secondary_material": "White",
                        "color_swap_z_mm": 8.0,
                        "has_secondary_file": False,
                        "secondary_file_name": "",
                        "file_count": 3,
                        "files": [
                            {"index": 0, "file_name": "a.stl", "file_size": len(stl_blobs[0])},
                            {"index": 1, "file_name": "b.stl", "file_size": len(stl_blobs[1])},
                            {"index": 2, "file_name": "c.stl", "file_size": len(stl_blobs[2])},
                        ],
                        "preflight": None,
                    }]

                def download_job_file_by_index(
                    self, job_id: int, index: int, dest: Path, max_bytes: int = sw.MAX_FILE_BYTES
                ) -> int:
                    downloaded_indices.append(index)
                    dest.write_bytes(stl_blobs[index])
                    return len(stl_blobs[index])

                def upload_result(
                    self,
                    job_id: int,
                    preflight: dict[str, Any],
                    *,
                    sliced_3mf_path: Path | None = None,
                    sliced_filename: str | None = None,
                    preview_png: bytes | None = None,
                    upload_digest: str = "",
                ) -> dict[str, Any]:
                    has_cg = False
                    if sliced_3mf_path and sliced_3mf_path.is_file():
                        with zipfile.ZipFile(sliced_3mf_path, "r") as zf:
                            has_cg = "Metadata/custom_gcode_per_layer.xml" in zf.namelist()
                    uploaded.append({
                        "job_id": job_id,
                        "preflight": preflight,
                        "has_3mf": bool(sliced_3mf_path and sliced_3mf_path.is_file()),
                        "has_cg": has_cg,
                        "preview_png": preview_png,
                    })
                    return {"ok": True}

            worker = sw.SliceWorker(
                MultiFakeClient(),  # type: ignore[arg-type]
                slicer_bin=fake_slicer,
                profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                slicer_name="BambuStudio 02.09.02.62",
            )
            ok_n, other_n = worker.poll_once()
            self.assertEqual((ok_n, other_n), (1, 0))
            self.assertEqual(downloaded_indices, [0, 1, 2])

            cli_args = json.loads(args_file.read_text(encoding="utf-8"))
            captured_cli.append(cli_args)
            self.assertIn("--allow-multicolor-oneplate", cli_args)
            self.assertIn("--arrange", cli_args)
            asm_args = [a for a in cli_args if a.endswith("layer_swap_assembly.3mf")]
            self.assertEqual(len(asm_args), 1)
            # Also directly verify build_layer_swap_3mf packs all 3 STLs + 1 modifier_part locked to Nozzle 1
            packed_check = root / "packed_check.3mf"
            pack_info = sw.build_layer_swap_3mf(stl_paths, 8.0, packed_check)
            self.assertEqual(pack_info["part_count"], 3)
            with zipfile.ZipFile(packed_check, "r") as zp:
                p_root = ET.fromstring(zp.read("Metadata/model_settings.config").decode("utf-8"))
                normals = [p for p in p_root.findall(".//part") if p.attrib.get("subtype") == "normal_part"]
                mods = [p for p in p_root.findall(".//part") if p.attrib.get("subtype") == "modifier_part"]
                self.assertEqual(len(normals), 3)
                self.assertEqual(len(mods), 1)
                pm = {m.attrib.get("key"): m.attrib.get("value") for m in p_root.findall("./plate/metadata")}
                self.assertEqual(pm.get("filament_map_mode"), "Manual")
                self.assertEqual(pm.get("filament_maps"), "1 1")

            self.assertEqual(len(uploaded), 1)
            res_up = uploaded[0]
            self.assertTrue(res_up["has_3mf"])
            self.assertTrue(res_up["has_cg"])
            self.assertEqual(res_up["preflight"]["part_count"], 3)
            self.assertEqual(res_up["preflight"]["color_mode"], "layer_swap")
            self.assertTrue(res_up["preflight"]["estimated"])
            self.assertTrue(any("Bambu Studio" in w for w in res_up["preflight"]["warnings"]))
            self.assertEqual(res_up["preflight"]["est_minutes"], 54)  # 52m + 2m AMS swap
            self.assertIsNotNone(res_up["preview_png"])
            self.assertTrue(res_up["preview_png"].startswith(sw.PNG_MAGIC))

    def test_copies_expansion_for_dual_part_and_multi_stl_worker(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            p1 = root / "body.stl"
            p2 = root / "inlay.stl"
            _make_binary_stl_box(p1, 30.0, 25.0, 14.0)
            _make_binary_stl_box(p2, 20.0, 15.0, 10.0)
            out_dual = root / "dual_x3.3mf"
            info = sw.build_dual_part_3mf(p1, p2, out_dual, copies=3)
            self.assertEqual(info["copies"], 3)
            with zipfile.ZipFile(out_dual, "r") as zf:
                model_root = ET.fromstring(zf.read("3D/3dmodel.model").decode("utf-8"))
                build_items = model_root.findall(
                    ".//{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}build/"
                    "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}item"
                )
                self.assertEqual(len(build_items), 3)
                self.assertEqual(len({item.attrib["transform"] for item in build_items}), 3)
                ms_root = ET.fromstring(zf.read("Metadata/model_settings.config").decode("utf-8"))
                pm = {m.attrib.get("key"): m.attrib.get("value") for m in ms_root.findall("./plate/metadata")}
                self.assertEqual(pm.get("filament_map_mode"), "Manual")
                self.assertEqual(pm.get("filament_maps"), "1 1")

            # Verify render_dual_mesh_preview_png with copies=3 returns valid PNG
            dual_png = sw.render_dual_mesh_preview_png(
                sw.load_stl_triangles(p1),
                sw.load_stl_triangles(p2),
                width=200,
                height=150,
                copies=3,
            )
            self.assertIsNotNone(dual_png)
            self.assertTrue(dual_png.startswith(sw.PNG_MAGIC))  # type: ignore[union-attr]

            # Verify SliceWorker expands per-file copies=[2, 3] into 5 STL inputs for BambuStudio
            args_file = root / "copies_cli_args.json"
            fake_slicer = root / "fake_bambu_copies.py"
            fake_slicer.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys, zipfile\n"
                f"pathlib.Path({str(args_file)!r}).write_text(json.dumps(sys.argv[1:]))\n"
                "outdir = pathlib.Path(sys.argv[sys.argv.index('--outputdir') + 1])\n"
                "out3mf = outdir / sys.argv[sys.argv.index('--export-3mf') + 1]\n"
                "outdir.mkdir(parents=True, exist_ok=True)\n"
                "(outdir / 'result.json').write_text(json.dumps({\n"
                "    'return_code': 0, 'error_string': 'Success.',\n"
                "    'sliced_plates': [{'total_predication': 2400.0, 'filaments': [{'total_used_g': 22.5}], 'times': {'support_toolpath_time': 0}}]\n"
                "}))\n"
                "with zipfile.ZipFile(out3mf, 'w') as z:\n"
                "    z.writestr('Metadata/slice_info.config', "
                "'<?xml version=\"1.0\"?><config><plate><metadata key=\"printer_model_id\" value=\"\"/>"
                "<metadata key=\"prediction\" value=\"2400\"/><metadata key=\"weight\" value=\"22.5\"/>"
                "<filament id=\"1\" type=\"PLA\" used_g=\"22.5\"/></plate></config>')\n"
                "    z.writestr('Metadata/plate_1.gcode', '; BambuStudio 02.09.02.62\\n; total layer number: 70\\n; total estimated time: 40m 0s\\n; total filament weight [g] : 22.5\\n')\n",
                encoding="utf-8",
            )
            fake_slicer.chmod(stat.S_IRWXU)
            p_json = root / "p.json"
            p_json.write_text('{"filament_id": "GFA00"}', encoding="utf-8")
            blobs = [p1.read_bytes(), p2.read_bytes()]
            uploaded_res: list[dict[str, Any]] = []

            class CopiesClient:
                def fetch_pending(self) -> list[dict[str, Any]]:
                    return [{
                        "id": 99,
                        "code": "SZ-099",
                        "track": "fdm",
                        "material": "PLA Green",
                        "part_name": "Clip + Spacer",
                        "file_name": "body.stl",
                        "color_mode": "single",
                        "copies": 2,
                        "total_copies": 5,
                        "file_count": 2,
                        "files": [
                            {"index": 0, "file_name": "body.stl", "file_size": len(blobs[0]), "copies": 2},
                            {"index": 1, "file_name": "inlay.stl", "file_size": len(blobs[1]), "copies": 3},
                        ],
                        "preflight": None,
                    }]

                def download_job_file_by_index(
                    self, job_id: int, index: int, dest: Path, max_bytes: int = sw.MAX_FILE_BYTES
                ) -> int:
                    dest.write_bytes(blobs[index])
                    return len(blobs[index])

                def upload_result(self, job_id: int, preflight: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
                    uploaded_res.append(preflight)
                    return {"ok": True}

            worker = sw.SliceWorker(
                CopiesClient(),  # type: ignore[arg-type]
                slicer_bin=fake_slicer,
                profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                slicer_name="BambuStudio 02.09.02.62",
            )
            self.assertEqual(worker.poll_once(), (1, 0))
            cli_args = json.loads(args_file.read_text(encoding="utf-8"))
            stl_args = [a for a in cli_args if a.endswith(".stl")]
            self.assertEqual(len(stl_args), 5, stl_args)
            self.assertEqual(len(uploaded_res), 1)
            self.assertEqual(uploaded_res[0]["total_copies"], 5)
            self.assertEqual(uploaded_res[0]["part_count"], 5)

    def test_multi_plate_aggregation_clamped_swap_z_oversized_3mf_and_value_error(self) -> None:
        # 1. Multi-plate slice_info.config sums weights even when plate 2 lacks plate-level weight
        multi_xml = (
            b"<config>"
            b"<plate><metadata key='prediction' value='1200'/><metadata key='weight' value='15.0'/>"
            b"<filament id='1' type='PLA' used_g='15.0'/></plate>"
            b"<plate><metadata key='prediction' value='1800'/>"
            b"<filament id='1' type='PLA' used_g='10.5'/></plate>"
            b"</config>"
        )
        si = sw.parse_slice_info_xml(multi_xml)
        self.assertEqual(si["est_seconds"], 3000)
        self.assertEqual(si["weight_g"], 25.5)
        self.assertEqual(si["filament_count"], 1)

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            # 2. Multi-plate result.json + clamped swap_z_mm propagation
            box_stl = root / "short_box.stl"
            _make_binary_stl_box(box_stl, 20.0, 20.0, 10.0)
            p_json = root / "p.json"
            p_json.write_text('{"filament_id": "GFA00"}', encoding="utf-8")

            fake_slicer = root / "fake_multiplate.py"
            fake_slicer.write_text(
                "#!/usr/bin/env python3\n"
                "import json, pathlib, sys, zipfile\n"
                "args = sys.argv[1:]\n"
                "out_dir = pathlib.Path(args[args.index('--outputdir') + 1])\n"
                "out_3mf = out_dir / args[args.index('--export-3mf') + 1]\n"
                "(out_dir / 'result.json').write_text(json.dumps({\n"
                "  'return_code': 0,\n"
                "  'sliced_plates': [\n"
                "    {'total_predication': 600, 'filaments': [{'id': 1, 'total_used_g': 8.0}]},\n"
                "    {'total_predication': 900, 'filaments': [{'id': 1, 'total_used_g': 12.0}]}\n"
                "  ]\n"
                "}))\n"
                "with zipfile.ZipFile(out_3mf, 'w') as z:\n"
                "  z.writestr('Metadata/slice_info.config', '<config><plate><metadata key=\"prediction\" value=\"600\"/><filament id=\"1\" type=\"PLA\" used_g=\"8.0\"/></plate></config>')\n",
                encoding="utf-8",
            )
            fake_slicer.chmod(stat.S_IRWXU)

            res = sw.slice_job_file(
                box_stl,
                root / "work",
                material="Black + White",
                slicer_bin=fake_slicer,
                profile_paths={"machine": p_json, "process": p_json, "Bambu PLA Basic @BBL X2D 0.4 nozzle": p_json},
                slicer_name="BambuStudio 02.09.02.62",
                color_mode="layer_swap",
                secondary_material="White",
                color_swap_z_mm=99.0,  # far above 10mm box -> must clamp
            )
            self.assertTrue(res["ok"])
            # Summed 600 + 900 + 120s fallback = 1620s -> 27 min; 8 + 12 + 2.5g = 22.5g
            self.assertEqual(res["preflight"]["est_minutes"], 27)
            self.assertEqual(res["preflight"]["weight_g"], 22.5)
            self.assertTrue(res["preflight"]["estimated"])
            self.assertLess(res["preflight"]["color_swap_z_mm"], 10.0)
            self.assertEqual(
                res["preflight"]["swap_layer"],
                max(2, int(round(res["preflight"]["color_swap_z_mm"] / 0.2))),
            )

            # 3. Oversized .3mf upload sets slice_terminal + sliced=False instead of fake success
            oversized = root / "huge.3mf"
            oversized.write_bytes(b"PK\x03\x04" + b"x" * 2048)
            captured_payload: dict[str, Any] = {}

            class _FakeResp:
                def __enter__(self) -> "_FakeResp":
                    return self

                def __exit__(self, *a: Any) -> None:
                    pass

                def read(self) -> bytes:
                    return b'{"ok": true}'

            def _fake_urlopen(req: Any, timeout: int = 30) -> _FakeResp:
                fields, files = station_server.parse_multipart_form_data(
                    req.get_header("Content-type"), req.data
                )
                captured_payload["fields"] = fields
                captured_payload["files"] = files
                return _FakeResp()

            client = sw.StationClient("http://127.0.0.1:9", "pk", slicer_token="st")
            with mock.patch.object(sw, "MAX_MULTIPART_BYTES", 1024), \
                 mock.patch.object(sw.urllib.request, "urlopen", side_effect=_fake_urlopen):
                client.upload_result(
                    11,
                    {"ok": True, "sliced": True, "warnings": []},
                    sliced_3mf_path=oversized,
                    sliced_filename="huge.3mf",
                    upload_digest="dig123",
                )
            pf_sent = json.loads(captured_payload["fields"]["preflight_json"])
            self.assertFalse(pf_sent["sliced"])
            self.assertTrue(pf_sent["slice_failed"])
            self.assertTrue(pf_sent["slice_terminal"])
            self.assertEqual(pf_sent["slice_terminal_digest"], "dig123")
            self.assertNotIn("sliced_file", captured_payload["files"])

            # 4. SliceWorker catches ValueError from slice_job_file and marks job permanently failed
            reported: list[dict[str, Any]] = []

            class _BadMeshClient:
                def fetch_pending(self) -> list[dict[str, Any]]:
                    return [{
                        "id": 77,
                        "code": "SZ-077",
                        "track": "fdm",
                        "material": "PLA",
                        "part_name": "Broken",
                        "file_name": "broken.stl",
                        "color_mode": "single",
                        "upload_digest": "bad-dig",
                    }]

                def download_job_file(self, job_id: int, dest: Path, max_bytes: int = sw.MAX_FILE_BYTES) -> int:
                    dest.write_bytes(b"corrupt")
                    return 7

                def upload_result(self, job_id: int, preflight: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
                    reported.append(preflight)
                    return {"ok": True}

            worker = sw.SliceWorker(
                _BadMeshClient(),  # type: ignore[arg-type]
                slicer_bin=fake_slicer,
                profile_paths={"machine": p_json, "process": p_json},
                slicer_name="BambuStudio",
            )
            with mock.patch.object(sw, "slice_job_file", side_effect=ValueError("Empty STL triangle soup")):
                ok_n, other_n = worker.poll_once()
            self.assertEqual((ok_n, other_n), (0, 1))
            self.assertEqual(len(reported), 1)
            self.assertTrue(reported[0]["slice_terminal"])
            self.assertEqual(reported[0]["slice_terminal_digest"], "bad-dig")


if __name__ == "__main__":
    unittest.main()
