#!/usr/bin/env python3
"""Unit tests for read-only Bambu Cloud & LAN telemetry stack."""

from __future__ import annotations

import base64
import contextlib
import io
import json
import os
import socket
import sqlite3
import ssl
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import bambu_cloud
import bambu_relay


def _make_jwt(payload: dict) -> str:
    hdr = base64.urlsafe_b64encode(b'{"alg":"HS256","typ":"JWT"}').rstrip(b"=").decode("ascii")
    body = base64.urlsafe_b64encode(json.dumps(payload).encode("utf-8")).rstrip(b"=").decode("ascii")
    return f"{hdr}.{body}.fakesig"


def _build_mqtt_publish(topic: str, message: bytes, *, qos: int = 0, packet_id: int = 1) -> bytes:
    header_byte = 0x30 | ((qos & 0x03) << 1)
    body = bambu_cloud._mqtt_str(topic)
    if qos > 0:
        body += struct.pack("!H", packet_id)
    body += message
    return bytes([header_byte]) + bambu_cloud._encode_varint(len(body)) + body


def _parse_connect_packet(payload: bytes) -> tuple[str, str, str]:
    # Protocol name len + "MQTT" + level(1) + flags(1) + keepalive(2)
    plen = struct.unpack("!H", payload[:2])[0]
    idx = 2 + plen + 4
    fields = []
    for _ in range(3):
        flen = struct.unpack("!H", payload[idx : idx + 2])[0]
        idx += 2
        fields.append(payload[idx : idx + flen].decode("utf-8"))
        idx += flen
    return fields[0], fields[1], fields[2]


def _parse_subscribe_topics(payload: bytes) -> list[str]:
    idx = 2  # skip packet_id
    topics = []
    while idx < len(payload):
        tlen = struct.unpack("!H", payload[idx : idx + 2])[0]
        idx += 2
        topics.append(payload[idx : idx + tlen].decode("utf-8"))
        idx += tlen + 1  # skip QoS byte
    return topics


def _init_test_db(db_path: Path) -> None:
    con = sqlite3.connect(str(db_path))
    try:
        con.execute(
            """
            CREATE TABLE printers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                model TEXT NOT NULL DEFAULT '',
                track TEXT NOT NULL DEFAULT 'fdm',
                status TEXT NOT NULL DEFAULT 'free',
                material TEXT NOT NULL DEFAULT '',
                active_job_id INTEGER,
                started_at TEXT,
                plate_cleared_at TEXT,
                ends_at TEXT,
                telemetry_json TEXT,
                telemetry_updated_at TEXT
            )
            """
        )
        for pid in ("01-amber", "02-cobalt", "03-jade"):
            con.execute("INSERT INTO printers (id, name) VALUES (?, ?)", (pid, pid))
        con.commit()
    finally:
        con.close()


class _FakeTLSSocket:
    """In-memory bidirectional socket pair wrapper simulating TLS over socketpair."""

    def __init__(self, sock: socket.socket, *, peer_cert_der: bytes = b"CN=SN_LAN_01") -> None:
        self._sock = sock
        self._peer_cert_der = peer_cert_der

    def getpeercert(self, binary_form: bool = False) -> bytes | dict:
        if binary_form:
            return self._peer_cert_der
        return {}

    def settimeout(self, timeout: float | None) -> None:
        self._sock.settimeout(timeout)

    def sendall(self, data: bytes) -> None:
        self._sock.sendall(data)

    def recv(self, n: int) -> bytes:
        return self._sock.recv(n)

    def close(self) -> None:
        self._sock.close()


class TestTLSAndCAHelper(unittest.TestCase):
    def test_create_tls_context_uses_etc_ssl_cert_pem_when_present(self) -> None:
        fake_ctx = mock.MagicMock(spec=ssl.SSLContext)
        with (
            mock.patch.dict(os.environ, {}, clear=True),
            mock.patch("bambu_cloud.os.path.isfile", side_effect=lambda p: p == "/etc/ssl/cert.pem"),
            mock.patch("bambu_cloud.ssl.create_default_context", return_value=fake_ctx) as mk,
        ):
            ctx = bambu_cloud.create_tls_context()
        self.assertIs(ctx, fake_ctx)
        mk.assert_called_once_with(cafile="/etc/ssl/cert.pem")
        fake_ctx.load_verify_locations.assert_not_called()

    def test_create_tls_context_also_loads_ssl_cert_file_when_distinct(self) -> None:
        fake_ctx = mock.MagicMock(spec=ssl.SSLContext)
        with (
            mock.patch.dict(os.environ, {"SSL_CERT_FILE": "/tmp/custom-proxy.pem"}, clear=True),
            mock.patch(
                "bambu_cloud.os.path.isfile",
                side_effect=lambda p: p in ("/etc/ssl/cert.pem", "/tmp/custom-proxy.pem"),
            ),
            mock.patch("bambu_cloud.ssl.create_default_context", return_value=fake_ctx) as mk,
        ):
            ctx = bambu_cloud.create_tls_context()
        self.assertIs(ctx, fake_ctx)
        mk.assert_called_once_with(cafile="/etc/ssl/cert.pem")
        fake_ctx.load_verify_locations.assert_called_once_with(cafile="/tmp/custom-proxy.pem")

    def test_create_tls_context_falls_back_on_linux_without_etc_ssl_cert_pem(self) -> None:
        fake_ctx = mock.MagicMock(spec=ssl.SSLContext)
        with (
            mock.patch("bambu_cloud.os.path.isfile", return_value=False),
            mock.patch("bambu_cloud.ssl.create_default_context", return_value=fake_ctx) as mk,
        ):
            ctx = bambu_cloud.create_tls_context()
        self.assertIs(ctx, fake_ctx)
        mk.assert_called_once_with()

    def test_create_lan_tls_context_is_unverified_while_cloud_is_verified(self) -> None:
        lan_ctx = bambu_cloud.create_lan_tls_context()
        self.assertFalse(lan_ctx.check_hostname)
        self.assertEqual(lan_ctx.verify_mode, ssl.CERT_NONE)

        cloud_ctx = bambu_cloud.create_tls_context()
        self.assertTrue(cloud_ctx.check_hostname)
        self.assertEqual(cloud_ctx.verify_mode, ssl.CERT_REQUIRED)

    def test_http_json_passes_tls_context_to_urlopen(self) -> None:
        fake_ctx = mock.MagicMock(spec=ssl.SSLContext)
        fake_resp = mock.MagicMock()
        fake_resp.__enter__.return_value = fake_resp
        fake_resp.read.return_value = b'{"ok": true}'
        with (
            mock.patch("bambu_cloud.create_tls_context", return_value=fake_ctx),
            mock.patch("bambu_cloud.urllib.request.urlopen", return_value=fake_resp) as uopen,
        ):
            out = bambu_cloud._http_json("https://api.bambulab.cn/test")
        self.assertEqual(out, {"ok": True})
        _, kwargs = uopen.call_args
        self.assertIs(kwargs["context"], fake_ctx)


class TestAuthAndConfigHandling(unittest.TestCase):
    def test_import_token_fetches_bind_saves_0600_and_never_echoes_secret(self) -> None:
        secret_jwt = _make_jwt({"username": "987654321"})
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"
            # Seed existing serial_map & lan_printers to confirm preservation
            cfg_path.write_text(
                json.dumps({"serial_map": {"SN001": "01-amber"}, "lan_printers": {"02-cobalt": {"serial": "SN002", "ip": "10.0.0.2", "access_code": "11223344", "port": 8883}}}),
                encoding="utf-8",
            )

            def fake_http(url: str, **kwargs):
                self.assertEqual(kwargs.get("token"), secret_jwt)
                if url.endswith("/v1/iot-service/api/user/bind"):
                    return {
                        "devices": [
                            {
                                "dev_id": "SN001",
                                "name": "AMBER",
                                "dev_model_name": "Bambu Lab X2D",
                                "online": True,
                                "dev_access_code": "DO_NOT_PRINT_ME",
                            }
                        ]
                    }
                raise AssertionError(f"Unexpected URL: {url}")

            buf = io.StringIO()
            with (
                mock.patch("bambu_cloud._http_json", side_effect=fake_http),
                contextlib.redirect_stdout(buf),
            ):
                bambu_cloud.cmd_import_token(f"Bearer {secret_jwt}", "cn", cfg_path)

            stdout = buf.getvalue()
            self.assertNotIn(secret_jwt, stdout)
            self.assertNotIn("DO_NOT_PRINT_ME", stdout)
            self.assertIn("SN001", stdout)

            mode = os.stat(cfg_path).st_mode & 0o777
            self.assertEqual(mode, 0o600)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["mode"], "cloud")
            self.assertEqual(saved["region"], "cn")
            self.assertEqual(saved["uid"], "987654321")
            self.assertEqual(saved["access_token"], secret_jwt)
            self.assertEqual(saved["serial_map"], {"SN001": "01-amber"})
            self.assertIn("02-cobalt", saved["lan_printers"])

    def test_import_token_non_jwt_uses_preference_endpoint_and_stdin_cli(self) -> None:
        raw_token = "opaque-bambu-secret-token-xyz"
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"

            def fake_http(url: str, **kwargs):
                if url.endswith("/v1/design-user-service/my/preference"):
                    return {"uid": "5551234"}
                if url.endswith("/v1/iot-service/api/user/bind"):
                    return {"devices": []}
                raise AssertionError(f"Unexpected URL: {url}")

            buf = io.StringIO()
            with (
                mock.patch("bambu_cloud._http_json", side_effect=fake_http),
                mock.patch.object(sys, "stdin", io.StringIO(raw_token + "\n")),
                contextlib.redirect_stdout(buf),
            ):
                bambu_cloud.main(["--config", str(cfg_path), "import-token", "--token", "-", "--region", "global"])

            self.assertNotIn(raw_token, buf.getvalue())
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["region"], "global")
            self.assertEqual(saved["uid"], "5551234")
            self.assertEqual(saved["access_token"], raw_token)

    def test_password_login_verify_code_challenge_and_redaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"
            with mock.patch(
                "bambu_cloud._http_json",
                return_value={"loginType": "verifyCode", "tfaKey": "super-secret-tfa"},
            ):
                with self.assertRaises(RuntimeError) as cm:
                    bambu_cloud.cmd_password_login("ops@example.com", "super-secret-pw", "cn", cfg_path)
            msg = str(cm.exception)
            self.assertIn("send-code", msg)
            self.assertNotIn("super-secret-pw", msg)
            self.assertNotIn("super-secret-tfa", msg)

    def test_password_login_success_saves_0600_without_echoing_secrets(self) -> None:
        tok = _make_jwt({"uid": "444222"})
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"

            def fake_http(url: str, **kwargs):
                if url.endswith("/v1/user-service/user/login"):
                    self.assertEqual(kwargs["body"]["account"], "ops@example.com")
                    self.assertEqual(kwargs["body"]["password"], "my-secret-pw")
                    return {"accessToken": tok}
                if url.endswith("/v1/iot-service/api/user/bind"):
                    return {"devices": [{"dev_id": "SN999", "name": "JADE", "dev_model_name": "X2D", "online": True}]}
                raise AssertionError(f"Unexpected URL: {url}")

            buf = io.StringIO()
            with (
                mock.patch("bambu_cloud._http_json", side_effect=fake_http),
                contextlib.redirect_stdout(buf),
            ):
                bambu_cloud.cmd_password_login("ops@example.com", "my-secret-pw", "cn", cfg_path)

            out = buf.getvalue()
            self.assertNotIn("my-secret-pw", out)
            self.assertNotIn(tok, out)
            self.assertEqual(os.stat(cfg_path).st_mode & 0o777, 0o600)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["uid"], "444222")
            self.assertEqual(saved["access_token"], tok)

    def test_lan_add_saves_0600_and_never_prints_access_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"
            buf = io.StringIO()
            with (
                mock.patch.dict(os.environ, {"MUSZ_BAMBU_ACCESS_CODE": "87654321"}),
                contextlib.redirect_stdout(buf),
            ):
                bambu_cloud.main(
                    [
                        "--config",
                        str(cfg_path),
                        "lan-add",
                        "--printer-id",
                        "01-amber",
                        "--serial",
                        "01P00A000000001",
                        "--ip",
                        "192.168.10.101",
                    ]
                )
            out = buf.getvalue()
            self.assertNotIn("87654321", out)
            self.assertIn("01-amber", out)
            self.assertEqual(os.stat(cfg_path).st_mode & 0o777, 0o600)
            saved = json.loads(cfg_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["mode"], "lan")
            self.assertEqual(saved["lan_printers"]["01-amber"]["access_code"], "87654321")
            self.assertEqual(saved["lan_printers"]["01-amber"]["port"], 8883)


class TestReadOnlyMQTTAndLANReports(unittest.TestCase):
    def test_subscribe_strictly_rejects_non_report_topics(self) -> None:
        pkt = bambu_cloud._build_subscribe(1, ["device/SN001/report"])
        self.assertEqual(pkt[0], 0x82)
        for forbidden in ("device/SN001/request", "device/+/report", "#", "device/SN001/report/extra", ""):
            with self.assertRaises(ValueError):
                bambu_cloud._build_subscribe(1, [forbidden])

    def test_extract_report_from_publish_qos0_and_qos1_and_filtering(self) -> None:
        smap = {"SN001": "01-amber"}
        payload_json = json.dumps({"print": {"gcode_state": "RUNNING", "mc_percent": 33}}).encode("utf-8")

        # QoS 0 valid report
        pkt0 = _build_mqtt_publish("device/SN001/report", payload_json, qos=0)
        res0 = bambu_cloud._extract_report_from_publish(pkt0[0], pkt0[2:], smap)
        self.assertEqual(res0, ("01-amber", {"gcode_state": "RUNNING", "mc_percent": 33}))

        # QoS 1 valid report (with 2-byte packet id)
        pkt1 = _build_mqtt_publish("device/SN001/report", payload_json, qos=1, packet_id=42)
        res1 = bambu_cloud._extract_report_from_publish(pkt1[0], pkt1[2:], smap)
        self.assertEqual(res1, ("01-amber", {"gcode_state": "RUNNING", "mc_percent": 33}))

        # Request topic ignored
        pkt_req = _build_mqtt_publish("device/SN001/request", payload_json, qos=0)
        self.assertIsNone(bambu_cloud._extract_report_from_publish(pkt_req[0], pkt_req[2:], smap))

        # Unknown serial ignored
        pkt_unk = _build_mqtt_publish("device/SN999/report", payload_json, qos=0)
        self.assertIsNone(bambu_cloud._extract_report_from_publish(pkt_unk[0], pkt_unk[2:], smap))

        # Corrupt JSON ignored safely
        pkt_bad = _build_mqtt_publish("device/SN001/report", b"{not-json", qos=0)
        self.assertIsNone(bambu_cloud._extract_report_from_publish(pkt_bad[0], pkt_bad[2:], smap))

    def test_sync_reports_lan_mode_end_to_end_read_only_and_db_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "bambu_cloud.json"
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)

            bambu_cloud.cmd_lan_add(
                "01-amber",
                "SN_LAN_01",
                "192.168.50.11",
                "12345678",
                cfg_path,
            )

            client_sock, broker_sock = socket.socketpair()
            observed: dict[str, object] = {"packets": [], "server_hostname": "UNSET"}
            received_reports: list[tuple[str, dict]] = []
            stop_event = threading.Event()
            state_cache: dict[str, dict] = {}

            def handle_report(pid: str, report: dict) -> None:
                received_reports.append((pid, report))
                bambu_cloud._apply_telemetry_to_db(db_path, pid, report, state_cache, source="bambu_lan")
                if len(received_reports) >= 2:
                    stop_event.set()

            def fake_broker() -> None:
                try:
                    broker_sock.settimeout(5.0)
                    # 1) Read CONNECT
                    ptype, pl = bambu_cloud._read_packet(broker_sock)
                    observed["packets"].append(ptype >> 4)
                    observed["connect"] = _parse_connect_packet(pl)
                    broker_sock.sendall(b"\x20\x02\x00\x00")  # CONNACK OK

                    # 2) Read SUBSCRIBE
                    ptype, pl = bambu_cloud._read_packet(broker_sock)
                    observed["packets"].append(ptype >> 4)
                    observed["topics"] = _parse_subscribe_topics(pl)
                    # SUBACK packet_id=1, granted QoS=0
                    broker_sock.sendall(b"\x90\x03\x00\x01\x00")

                    # 3) Push two incremental LAN telemetry reports (status + AMS, then layers)
                    r1 = {
                        "print": {
                            "gcode_state": "RUNNING",
                            "mc_percent": 45,
                            "mc_remaining_time": 38,
                            "subtask_name": "bracket_v2.3mf",
                            "ams": {
                                "ams": [
                                    {
                                        "id": "0",
                                        "tray": [
                                            {
                                                "id": "0",
                                                "tray_type": "PLA",
                                                "tray_color": "FFAA00FF",
                                                "tray_sub_brands": "PLA Basic",
                                            }
                                        ],
                                    }
                                ]
                            },
                        }
                    }
                    r2 = {"print": {"layer_num": 120, "total_layer_num": 260}}
                    broker_sock.sendall(
                        _build_mqtt_publish("device/SN_LAN_01/report", json.dumps(r1).encode("utf-8"))
                    )
                    broker_sock.sendall(
                        _build_mqtt_publish("device/SN_LAN_01/report", json.dumps(r2).encode("utf-8"))
                    )
                    stop_event.wait(5.0)
                finally:
                    broker_sock.close()

            class FakeLANContext:
                check_hostname = False
                verify_mode = ssl.CERT_NONE

                def wrap_socket(self, sock, server_hostname=None):
                    observed["server_hostname"] = server_hostname
                    return _FakeTLSSocket(sock)

            broker_thread = threading.Thread(target=fake_broker, daemon=True)
            broker_thread.start()

            # Deliberately pass a verified cloud_ctx into sync_reports to ensure LAN mode
            # does NOT use the verified cloud context for self-signed local printers.
            verified_cloud_ctx = bambu_cloud.create_tls_context()
            with mock.patch("bambu_cloud.socket.create_connection", return_value=client_sock) as conn_mock:
                bambu_cloud.sync_reports(
                    cfg_path,
                    handle_report,
                    tls_context=verified_cloud_ctx,
                    lan_tls_context=FakeLANContext(),
                    stop_event=stop_event,
                )

            broker_thread.join(timeout=3.0)
            conn_mock.assert_called_once_with(("192.168.50.11", 8883), timeout=20.0)
            self.assertIsNone(observed["server_hostname"])
            # Strictly read-only: ONLY CONNECT (1) and SUBSCRIBE (8), NEVER PUBLISH (3)
            self.assertEqual(observed["packets"], [1, 8])
            _, user, pw = observed["connect"]
            self.assertEqual(user, "bblp")
            self.assertEqual(pw, "12345678")
            self.assertEqual(observed["topics"], ["device/SN_LAN_01/report"])
            self.assertEqual(len(received_reports), 2)

            # Verify SQLite state reflects both merged LAN reports
            con = sqlite3.connect(str(db_path))
            try:
                row = con.execute(
                    "SELECT status, material, ends_at, telemetry_json FROM printers WHERE id = '01-amber'"
                ).fetchone()
            finally:
                con.close()
            self.assertIsNotNone(row)
            status, material, ends_at, raw_tel = row
            self.assertEqual(status, "printing")
            self.assertEqual(material, "Orange")
            self.assertIsNotNone(ends_at)
            tel = json.loads(raw_tel)
            self.assertEqual(tel["source"], "bambu_lan")
            self.assertEqual(tel["percent"], 45)
            self.assertEqual(tel["layer_num"], 120)
            self.assertEqual(tel["total_layer_num"], 260)
            self.assertEqual(tel["subtask_name"], "bracket_v2.3mf")
            self.assertEqual(tel["ams_trays"][0]["color"], "#FFAA00")
            self.assertEqual(tel["ams_trays"][0]["color_name"], "Orange")

    def test_bambu_relay_send_and_receive_lan_report_compatibility(self) -> None:
        """Verify bambu_relay.StationConnection.send filters fields and receive updates SQLite."""
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)

            # Simulate StationConnection piping a LAN report with extra unknown Bambu fields
            lan_report = {
                "command": "push_status",
                "gcode_state": "FINISH",
                "mc_percent": 100,
                "mc_remaining_time": 0,
                "extra_lan_only_field": "must_be_filtered_out",
            }
            captured_packets: list[bytes] = []

            class FakeProc:
                def __init__(self) -> None:
                    self.stdin = self
                    self._r_fd, self._w_fd = os.pipe()
                    self.stdout = os.fdopen(self._r_fd, "rb", buffering=0)
                    self._w = os.fdopen(self._w_fd, "wb", buffering=0)

                def write(self, data: bytes) -> int:
                    captured_packets.append(data)
                    self._w.write(b"OK\n")
                    self._w.flush()
                    return len(data)

                def flush(self) -> None:
                    pass

                def close(self) -> None:
                    try:
                        self._w.close()
                    except OSError:
                        pass

                def wait(self, timeout: float | None = None) -> int:
                    return 0

                def kill(self) -> None:
                    pass

            station = bambu_relay.StationConnection("print-station-vps")
            station.process = FakeProc()
            try:
                station.send("01-amber", lan_report)
            finally:
                station.close()

            self.assertEqual(len(captured_packets), 1)
            sent_pid, sent_details = json.loads(captured_packets[0].decode("utf-8"))
            self.assertEqual(sent_pid, "01-amber")
            self.assertNotIn("extra_lan_only_field", sent_details)
            self.assertNotIn("command", sent_details)
            self.assertEqual(sent_details["gcode_state"], "FINISH")

            # Feed the exact relayed wire packet into bambu_relay.receive()
            out_buf = io.StringIO()
            fake_stdin = mock.MagicMock()
            fake_stdin.buffer = io.BytesIO(captured_packets[0])
            with (
                mock.patch.object(sys, "stdin", fake_stdin),
                contextlib.redirect_stdout(out_buf),
            ):
                bambu_relay.receive(db_path)

            self.assertEqual(out_buf.getvalue().splitlines(), ["READY", "OK"])
            con = sqlite3.connect(str(db_path))
            try:
                status, ends_at = con.execute(
                    "SELECT status, ends_at FROM printers WHERE id = '01-amber'"
                ).fetchone()
            finally:
                con.close()
            self.assertEqual(status, "done_clear_bed")
            self.assertIsNone(ends_at)

    def test_station_connection_send_is_thread_safe_for_multi_printer_lan(self) -> None:
        captured: list[tuple[str, dict]] = []

        class SlowFakeProc:
            def __init__(self) -> None:
                self.stdin = self
                self._r_fd, self._w_fd = os.pipe()
                self.stdout = os.fdopen(self._r_fd, "rb", buffering=0)
                self._w = os.fdopen(self._w_fd, "wb", buffering=0)

            def write(self, data: bytes) -> int:
                pid, details = json.loads(data.decode("utf-8"))
                captured.append((pid, details))
                self._w.write(b"OK\n")
                self._w.flush()
                return len(data)

            def flush(self) -> None:
                pass

            def close(self) -> None:
                try:
                    self._w.close()
                except OSError:
                    pass

            def wait(self, timeout: float | None = None) -> int:
                return 0

            def kill(self) -> None:
                pass

        station = bambu_relay.StationConnection("print-station-vps")
        station.process = SlowFakeProc()
        errors: list[Exception] = []

        def sender(pid: str, pct: int) -> None:
            try:
                for i in range(5):
                    station.send(pid, {"gcode_state": "RUNNING", "mc_percent": pct + i})
            except Exception as exc:
                errors.append(exc)

        t1 = threading.Thread(target=sender, args=("01-amber", 10))
        t2 = threading.Thread(target=sender, args=("02-cobalt", 50))
        t3 = threading.Thread(target=sender, args=("03-jade", 80))
        for t in (t1, t2, t3):
            t.start()
        for t in (t1, t2, t3):
            t.join(timeout=5.0)
        station.close()

        self.assertEqual(errors, [])
        self.assertEqual(len(captured), 15)
        self.assertEqual({pid for pid, _ in captured}, {"01-amber", "02-cobalt", "03-jade"})

    def test_pushall_builder_and_calibration_finish_handling(self) -> None:
        pkt = bambu_cloud._build_pushall_request("20P00A000000001")
        self.assertEqual(pkt[0], 0x30)
        self.assertIn(b"device/20P00A000000001/request", pkt)
        self.assertIn(b'"command":"pushall"', pkt)
        with self.assertRaises(ValueError):
            bambu_cloud._build_pushall_request("bad/serial")

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)
            cache: dict[str, dict] = {}
            # Calibration finish stays free and resolves 4 real X2D AMS spool colors
            bambu_cloud._apply_telemetry_to_db(
                db_path,
                "01-amber",
                {
                    "gcode_state": "FINISH",
                    "subtask_name": "auto_cali_for_user_param.gcode",
                    "mc_percent": 100,
                    "ams": {
                        "ams": [
                            {
                                "id": "0",
                                "tray": [
                                    {"id": "0", "tray_type": "PLA", "tray_color": "00AE42FF", "tray_sub_brands": "PLA Basic"},
                                    {"id": "1", "tray_type": "PLA", "tray_color": "0A2989FF", "tray_sub_brands": "PLA Basic"},
                                    {"id": "2", "tray_type": "PLA", "tray_color": "000000FF", "tray_sub_brands": "PLA Basic"},
                                    {"id": "3", "tray_type": "PLA", "tray_color": "FFFFFFFF", "tray_sub_brands": "PLA Palette"},
                                ],
                            }
                        ]
                    },
                },
                cache,
            )
            con = sqlite3.connect(str(db_path))
            try:
                status, mat = con.execute(
                    "SELECT status, material FROM printers WHERE id = '01-amber'"
                ).fetchone()
                self.assertEqual(status, "free")
                self.assertEqual(mat, "Green, Blue, Black, White")
            finally:
                con.close()

            # Real print finish sets done_clear_bed once, then respects manual free reset on repeated pushall
            bambu_cloud._apply_telemetry_to_db(
                db_path,
                "01-amber",
                {"gcode_state": "FINISH", "subtask_name": "part.3mf", "mc_percent": 100},
                cache,
            )
            con = sqlite3.connect(str(db_path))
            try:
                self.assertEqual(
                    con.execute("SELECT status FROM printers WHERE id = '01-amber'").fetchone()[0],
                    "done_clear_bed",
                )
                con.execute("UPDATE printers SET status = 'free' WHERE id = '01-amber'")
                con.commit()
            finally:
                con.close()

            bambu_cloud._apply_telemetry_to_db(
                db_path,
                "01-amber",
                {"gcode_state": "FINISH", "subtask_name": "part.3mf", "mc_percent": 100},
                {},  # The next report can arrive after the service reconnects.
            )
            con = sqlite3.connect(str(db_path))
            try:
                self.assertEqual(
                    con.execute("SELECT status FROM printers WHERE id = '01-amber'").fetchone()[0],
                    "free",
                )
            finally:
                con.close()

    def test_lan_cert_mismatch_empty_ams_split_packet_eta_sync_and_custom_relay_ids(self) -> None:
        # 1. LAN MQTT rejects mismatched peer TLS cert BEFORE sending CONNECT (#14)
        client_sock, broker_sock = socket.socketpair()
        try:
            class _WrongCertContext:
                check_hostname = False
                verify_mode = ssl.CERT_NONE

                def wrap_socket(self, sock, server_hostname=None):
                    return _FakeTLSSocket(sock, peer_cert_der=b"CN=OTHER_PRINTER_99")

            with mock.patch("bambu_cloud.socket.create_connection", return_value=client_sock):
                with self.assertRaises(ConnectionError):
                    bambu_cloud._run_mqtt_report_session(
                        host="192.168.50.11",
                        port=8883,
                        username="bblp",
                        password="SECRET_ACCESS_CODE",
                        serial_map={"SN_LAN_01": "01-amber"},
                        handle_report=lambda _p, _r: None,
                        tls_context=_WrongCertContext(),
                        client_prefix="test",
                        label="test-lan",
                        expected_cert_serial="SN_LAN_01",
                    )
            broker_sock.settimeout(0.2)
            self.assertEqual(broker_sock.recv(1024), b"")
        finally:
            broker_sock.close()

        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "print_queue.sqlite3"
            _init_test_db(db_path)
            con = sqlite3.connect(str(db_path))
            try:
                con.execute(
                    """
                    CREATE TABLE jobs (
                        id INTEGER PRIMARY KEY,
                        code TEXT,
                        printer_id TEXT,
                        status TEXT,
                        est_minutes INTEGER,
                        started_at TEXT,
                        ends_at TEXT,
                        updated_at TEXT
                    )
                    """
                )
                con.execute(
                    "INSERT INTO jobs (id, code, printer_id, status, est_minutes) "
                    "VALUES (1, 'SZ-104', '01-amber', 'queued', 60)"
                )
                con.execute("UPDATE printers SET active_job_id = 1, material = 'Green, Blue' WHERE id = '01-amber'")
                con.execute("INSERT INTO printers (id, name, track) VALUES ('06-copper', '06 Copper', 'fdm')")
                con.commit()
            finally:
                con.close()

            cache: dict[str, dict] = {}
            # 2. Split packet: packet 1 sends subtask_name, packet 2 sends RUNNING (#22)
            bambu_cloud._apply_telemetry_to_db(
                db_path, "01-amber", {"subtask_name": "SZ-104_bracket.3mf"}, cache
            )
            bambu_cloud._apply_telemetry_to_db(
                db_path, "01-amber", {"gcode_state": "RUNNING", "mc_remaining_time": 42}, cache
            )
            con = sqlite3.connect(str(db_path))
            try:
                j_status, j_end1 = con.execute("SELECT status, ends_at FROM jobs WHERE id = 1").fetchone()
                self.assertEqual(j_status, "printing")
                self.assertIsNotNone(j_end1)
            finally:
                con.close()

            # 3. Live remaining_time updates already-printing job's ends_at (#38)
            bambu_cloud._apply_telemetry_to_db(
                db_path, "01-amber", {"gcode_state": "RUNNING", "mc_remaining_time": 12}, cache
            )
            con = sqlite3.connect(str(db_path))
            try:
                p_end, = con.execute("SELECT ends_at FROM printers WHERE id = '01-amber'").fetchone()
                j_end2, = con.execute("SELECT ends_at FROM jobs WHERE id = 1").fetchone()
                self.assertEqual(j_end2, p_end)
                self.assertNotEqual(j_end2, j_end1)
            finally:
                con.close()

            # 4. Explicit empty AMS report clears stale printers.material (#20)
            bambu_cloud._apply_telemetry_to_db(
                db_path, "01-amber", {"ams": {"ams": [{"id": "0", "tray": []}]}}, cache
            )
            con = sqlite3.connect(str(db_path))
            try:
                mat_after, = con.execute("SELECT material FROM printers WHERE id = '01-amber'").fetchone()
                self.assertEqual(mat_after, "")
            finally:
                con.close()

            # 5. bambu_relay receive accepts custom FDM printer ID present in SQLite (#43)
            packet = json.dumps(["06-copper", {"gcode_state": "IDLE"}]).encode("utf-8") + b"\n"
            out_buf = io.StringIO()
            fake_stdin = mock.MagicMock()
            fake_stdin.buffer = io.BytesIO(packet)
            with mock.patch.object(sys, "stdin", fake_stdin), contextlib.redirect_stdout(out_buf):
                bambu_relay.receive(db_path)
            self.assertEqual(out_buf.getvalue().splitlines(), ["READY", "OK"])


if __name__ == "__main__":
    unittest.main()
