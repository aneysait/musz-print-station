#!/usr/bin/env python3
"""Unit tests for tools/push_camera_snapshots.py (VPS proxy gate, TLS6000 framing, fallback)."""
from __future__ import annotations

import os
import socket
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "tools"))

import db as db_mod
import push_camera_snapshots as pcs
import server as server_mod

SAMPLE_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


class _FakeSock:
    def __init__(self, payload: bytes) -> None:
        self._buf = bytearray(payload)

    def recv(self, n: int) -> bytes:
        chunk = bytes(self._buf[:n])
        del self._buf[:n]
        return chunk


class TestCameraSnapshotPusher(unittest.TestCase):
    def test_tls6000_auth_packet_and_frame_parser(self) -> None:
        pkt = pcs.build_tls6000_auth_packet("12345678")
        self.assertEqual(len(pkt), 80)
        magic, cmd, z1, z2 = struct.unpack("<IIII", pkt[:16])
        self.assertEqual((magic, cmd, z1, z2), (0x40, 0x3000, 0, 0))
        self.assertTrue(pkt[16:48].startswith(b"bblp\x00"))
        self.assertTrue(pkt[48:80].startswith(b"12345678\x00"))

        framed = struct.pack("<IIII", len(SAMPLE_JPEG), 0, 0, 0) + SAMPLE_JPEG
        out = pcs.read_tls6000_jpeg_frame(_FakeSock(framed))  # type: ignore[arg-type]
        self.assertEqual(out, SAMPLE_JPEG)

    def test_auto_protocol_falls_back_from_rtsps_to_tls6000(self) -> None:
        with mock.patch.object(pcs, "grab_frame_rtsps", side_effect=RuntimeError("port 322 refused")), \
             mock.patch.object(pcs, "grab_frame_tls6000", return_value=SAMPLE_JPEG) as m_tls:
            data = pcs.grab_frame_jpeg("192.168.50.229", "12345678", protocol="auto")
        self.assertEqual(data, SAMPLE_JPEG)
        m_tls.assert_called_once()

    def test_push_snapshot_with_proxy_key_and_token_end_to_end(self) -> None:
        with tempfile.TemporaryDirectory(prefix="musz_cam_test_") as tmp_str:
            tmp = Path(tmp_str)
            os.environ["MUSZ_PRINT_PROXY_KEY"] = "test-cam-proxy-key"
            db = db_mod.PrintStationDB(tmp / "data")
            cfg, _ = server_mod.load_or_create_config(tmp / "config.json")
            cfg["secure_cookies"] = False
            snap_token = cfg["snapshot_token"]
            srv = server_mod.PrintStationHTTPServer(
                ("127.0.0.1", 0), db=db, config=cfg, static_dir=REPO / "static"
            )
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                base = f"http://127.0.0.1:{port}"
                res = pcs.push_snapshot(
                    base, "01-amber", SAMPLE_JPEG, snap_token, proxy_key="test-cam-proxy-key"
                )
                self.assertTrue(res["ok"])
                self.assertEqual(res["printer_id"], "01-amber")

                state = db.get_public_state()
                amber = next(p for p in state["printers"] if p["id"] == "01-amber")
                self.assertTrue(amber["has_snapshot"])
                self.assertTrue(amber["snapshot_updated_at"])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_env_file_loader(self) -> None:
        with tempfile.TemporaryDirectory(prefix="musz_env_") as tmp_str:
            ef = Path(tmp_str) / "cam.env"
            ef.write_text("# comment\nMUSZ_PRINT_PROXY_KEY=abc,def\nMUSZ_SNAPSHOT_TOKEN='tok123'\n")
            parsed = pcs.load_env_file(ef)
            self.assertEqual(parsed["MUSZ_PRINT_PROXY_KEY"], "abc,def")
            self.assertEqual(parsed["MUSZ_SNAPSHOT_TOKEN"], "tok123")

    def test_load_printers_config_preserves_serial_and_subnet(self) -> None:
        with tempfile.TemporaryDirectory(prefix="musz_cfg_") as tmp_str:
            cf = Path(tmp_str) / "printers.json"
            cf.write_text(
                '{"01-amber":{"ip":"192.168.50.229","access_code":"12345678","protocol":"rtsps",'
                '"serial":"20P00A000000001","subnet":"192.168.50.0/24"}}'
            )
            parsed = pcs.load_printers_config(cf)
            self.assertEqual(parsed["01-amber"]["serial"], "20P00A000000001")
            self.assertEqual(parsed["01-amber"]["subnet"], "192.168.50.0/24")

    def test_rtsps_skips_raw_tcp_probe_and_redacts_access_code(self) -> None:
        fake_proc = mock.Mock(
            returncode=1,
            stdout=b"",
            stderr=b"rtsps://bblp:s3cr3t%219@192.168.50.229:322/streaming/live/1: 401 Unauthorized",
        )
        with mock.patch.object(pcs, "check_tcp_port") as m_probe, \
             mock.patch.object(pcs.subprocess, "run", return_value=fake_proc):
            with self.assertRaises(RuntimeError) as ctx2:
                pcs.grab_frame_rtsps("192.168.50.229", "s3cr3t!9")
        m_probe.assert_not_called()
        self.assertNotIn("s3cr3t", str(ctx2.exception))
        self.assertIn("<REDACTED>", str(ctx2.exception))

    def test_run_once_relocates_drifted_ip_by_exact_serial(self) -> None:
        printers = {
            "01-amber": {
                "ip": "192.168.50.10",
                "access_code": "12345678",
                "protocol": "rtsps",
                "serial": "20P00A000000001",
                "subnet": "192.168.50.0/24",
            }
        }
        with mock.patch.object(pcs, "read_bambu_cert_serials", side_effect=OSError("down")), \
             mock.patch.object(pcs, "local_host_in_subnet", return_value=True), \
             mock.patch.object(pcs, "discover_bambu_ips_by_serial", return_value={"20P00A000000001": "192.168.50.229"}) as m_disc, \
             mock.patch.object(pcs, "query_bambu_rtsp_url", return_value="rtsps://printer:322/streaming/live/1") as m_query, \
             mock.patch.object(pcs, "grab_frame_jpeg", return_value=SAMPLE_JPEG) as m_grab, \
             mock.patch.object(pcs, "push_snapshot", return_value={"ok": True, "updated_at": "2026-12-06T00:00:00Z"}):
            ok, fail = pcs.run_once(printers, base_url="https://example.test", token="tok", last_scan_by_subnet={})
        self.assertEqual((ok, fail), (1, 0))
        self.assertEqual(printers["01-amber"]["ip"], "192.168.50.229")
        m_disc.assert_called_once()
        self.assertEqual(m_query.call_args.args[0], "192.168.50.229")
        self.assertEqual(m_grab.call_args[0][0], "192.168.50.229")

    def test_refresh_drifted_ips_skips_scan_when_off_subnet(self) -> None:
        printers = {
            "01-amber": {
                "ip": "192.168.50.10",
                "access_code": "12345678",
                "protocol": "rtsps",
                "serial": "20P00A000000001",
                "subnet": "192.168.50.0/24",
            }
        }
        with mock.patch.object(pcs, "read_bambu_cert_serials", side_effect=OSError("down")), \
             mock.patch.object(pcs, "local_host_in_subnet", return_value=False), \
             mock.patch.object(pcs, "discover_bambu_ips_by_serial") as m_disc:
            updated = pcs.refresh_drifted_ips(printers, last_scan_by_subnet={})
        self.assertEqual(updated, {})
        m_disc.assert_not_called()

    def test_stream_worker_skips_ffmpeg_without_mqtt_rtsp_confirmation(self) -> None:
        printers = {
            "01-amber": {
                "ip": "192.168.50.229",
                "access_code": "12345678",
                "protocol": "rtsps",
                "serial": "20P00A000000001",
                "subnet": "192.168.50.0/24",
            }
        }
        for report, retry_delay in (("disable", 30.0), (None, 20.0)):
            with self.subTest(report=report):
                stop_event = threading.Event()
                waits: list[float] = []

                def fake_wait(sec: float) -> bool:
                    waits.append(sec)
                    stop_event.set()
                    return True

                with mock.patch.object(pcs, "read_bambu_cert_serials", return_value={"20P00A000000001"}), \
                     mock.patch.object(pcs, "query_bambu_rtsp_url", return_value=report), \
                     mock.patch.object(pcs.subprocess, "Popen") as m_popen, \
                     mock.patch.object(stop_event, "wait", side_effect=fake_wait):
                    pcs._stream_rtsps_printer_worker(
                        "01-amber",
                        printers,
                        stop_event=stop_event,
                        rediscover_lock=threading.Lock(),
                        last_scan_by_subnet={},
                        base_url="http://127.0.0.1:9",
                        token="tok",
                        proxy_key="pk",
                        interval=15,
                        ffmpeg_bin="ffmpeg",
                        ffmpeg_timeout=30,
                        http_timeout=10,
                        ssl_context=pcs.build_https_ssl_context(),
                        default_subnet="192.168.50.0/24",
                    )
                m_popen.assert_not_called()
                self.assertEqual(waits, [retry_delay])

    def test_stream_worker_early_exit_zero_uses_backoff_not_10s_rotation(self) -> None:
        printers = {
            "01-amber": {
                "ip": "192.168.50.229",
                "access_code": "12345678",
                "protocol": "rtsps",
                "serial": "20P00A000000001",
                "subnet": "192.168.50.0/24",
            }
        }
        stop_event = threading.Event()
        waits: list[float] = []

        def fake_wait(sec: float) -> bool:
            waits.append(sec)
            stop_event.set()
            return True

        r_fd, w_fd = os.pipe()
        os.write(w_fd, SAMPLE_JPEG)
        os.close(w_fd)
        stdout_file = os.fdopen(r_fd, "rb", buffering=0)
        stderr_r, stderr_w = os.pipe()
        os.close(stderr_w)
        stderr_file = os.fdopen(stderr_r, "rb", buffering=0)

        fake_proc = mock.Mock()
        fake_proc.stdout = stdout_file
        fake_proc.stderr = stderr_file
        fake_proc.returncode = 0
        fake_proc.poll.return_value = 0

        with mock.patch.object(pcs, "read_bambu_cert_serials", return_value={"20P00A000000001"}), \
             mock.patch.object(pcs, "query_bambu_rtsp_url", return_value="rtsps://192.168.50.229:322/streaming/live/1"), \
             mock.patch.object(pcs.subprocess, "Popen", return_value=fake_proc), \
             mock.patch.object(pcs.KeepAliveSnapshotClient, "post", return_value={"ok": True, "updated_at": "2026-12-08T00:00:00Z"}), \
             mock.patch.object(stop_event, "wait", side_effect=fake_wait):
            pcs._stream_rtsps_printer_worker(
                "01-amber",
                printers,
                stop_event=stop_event,
                rediscover_lock=threading.Lock(),
                last_scan_by_subnet={},
                base_url="http://127.0.0.1:9",
                token="tok",
                proxy_key="pk",
                interval=15,
                ffmpeg_bin="ffmpeg",
                ffmpeg_timeout=30,
                http_timeout=10,
                ssl_context=pcs.build_https_ssl_context(),
                default_subnet="192.168.50.0/24",
                max_session_sec=480,
            )
        # Early exit after ~0s must use backoff (20s), not 10s planned rotation
        self.assertEqual(waits, [20.0])

    def test_run_once_refuses_wrong_serial_on_cached_ip(self) -> None:
        printers = {
            "01-amber": {
                "ip": "192.168.50.229",
                "access_code": "12345678",
                "protocol": "rtsps",
                "serial": "20P00A000000001",
                "subnet": "192.168.50.0/24",
            }
        }
        with mock.patch.object(pcs, "read_bambu_cert_serials", return_value={"20P00A000000003"}), \
             mock.patch.object(pcs, "discover_bambu_ips_by_serial", return_value={}), \
             mock.patch.object(pcs, "grab_frame_jpeg") as m_grab:
            ok, fail = pcs.run_once(printers, base_url="https://example.test", token="tok", last_scan_by_subnet={})
        self.assertEqual((ok, fail), (0, 1))
        m_grab.assert_not_called()

    def test_extract_next_jpeg_handles_chunks_garbage_and_back_to_back_frames(self) -> None:
        buf = bytearray(b"junk" + SAMPLE_JPEG[:10])
        self.assertIsNone(pcs.extract_next_jpeg(buf))
        buf.extend(SAMPLE_JPEG[10:] + SAMPLE_JPEG)
        f1 = pcs.extract_next_jpeg(buf)
        f2 = pcs.extract_next_jpeg(buf)
        self.assertEqual(f1, SAMPLE_JPEG)
        self.assertEqual(f2, SAMPLE_JPEG)
        self.assertEqual(len(buf), 0)

    def test_resolve_sslip_direct_ip(self) -> None:
        self.assertEqual(pcs.resolve_sslip_direct_ip("203-0-113-10.sslip.io"), "203.0.113.10")
        self.assertIsNone(pcs.resolve_sslip_direct_ip("999-1-1-1.sslip.io"))
        self.assertIsNone(pcs.resolve_sslip_direct_ip("print.example.com"))

    def test_published_example_camera_config_loads(self) -> None:
        example_cfg = Path(__file__).resolve().parent.parent / "examples" / "camera_printers.example.json"
        parsed = pcs.load_printers_config(example_cfg)
        self.assertIn("01-amber", parsed)
        self.assertIn("04-ruby", parsed)
        self.assertEqual(parsed["04-ruby"]["protocol"], "url")
        self.assertTrue(parsed["04-ruby"]["snapshot_url"].startswith("http://"))

    def test_keepalive_snapshot_client_posts_multiple_frames(self) -> None:
        with tempfile.TemporaryDirectory(prefix="musz_ka_test_") as tmp_str:
            tmp = Path(tmp_str)
            os.environ["MUSZ_PRINT_PROXY_KEY"] = "test-ka-proxy-key"
            db = db_mod.PrintStationDB(tmp / "data")
            cfg, _ = server_mod.load_or_create_config(tmp / "config.json")
            cfg["secure_cookies"] = False
            snap_token = cfg["snapshot_token"]
            srv = server_mod.PrintStationHTTPServer(
                ("127.0.0.1", 0), db=db, config=cfg, static_dir=REPO / "static"
            )
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            client = pcs.KeepAliveSnapshotClient(
                f"http://127.0.0.1:{port}",
                snap_token,
                proxy_key="test-ka-proxy-key",
                timeout=5,
            )
            try:
                res1 = client.post("01-amber", SAMPLE_JPEG)
                res2 = client.post("02-cobalt", SAMPLE_JPEG)
                self.assertTrue(res1["ok"])
                self.assertTrue(res2["ok"])
                state = db.get_public_state()
                for pid in ("01-amber", "02-cobalt"):
                    p = next(x for x in state["printers"] if x["id"] == pid)
                    self.assertTrue(p["has_snapshot"])
            finally:
                client.close()
                srv.shutdown()
                srv.server_close()

    def test_max_frame_bytes_aligned_and_tls_peer_serial_verified_before_auth(self) -> None:
        self.assertEqual(pcs.MAX_FRAME_BYTES, 1 * 1024 * 1024)

        sent_bytes: list[bytes] = []

        class _WrongCertTLS:
            def __enter__(self) -> "_WrongCertTLS":
                return self

            def __exit__(self, *a: object) -> None:
                pass

            def getpeercert(self, binary_form: bool = False) -> bytes:
                return b"CN=WRONG_SERIAL_999"

            def sendall(self, data: bytes) -> None:
                sent_bytes.append(data)

            def settimeout(self, timeout: float | None) -> None:
                pass

        class _FakeRawSock:
            def __enter__(self) -> "_FakeRawSock":
                return self

            def __exit__(self, *a: object) -> None:
                pass

            def settimeout(self, timeout: float | None) -> None:
                pass

            def close(self) -> None:
                pass

        with mock.patch.object(pcs.socket, "create_connection", return_value=_FakeRawSock()), \
             mock.patch.object(pcs.ssl.SSLContext, "wrap_socket", return_value=_WrongCertTLS()):
            with self.assertRaises(RuntimeError):
                pcs.grab_frame_tls6000("192.168.50.10", "SECRET_CODE", expected_serial="20P00A000000001")
            self.assertEqual(sent_bytes, [])
            rtsp = pcs.query_bambu_rtsp_url("192.168.50.10", "20P00A000000001", "SECRET_CODE")
            self.assertIsNone(rtsp)
            self.assertEqual(sent_bytes, [])


if __name__ == "__main__":
    unittest.main()
