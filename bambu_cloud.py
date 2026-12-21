#!/usr/bin/env python3
"""
Read-only Bambu Cloud (China / Global) & local LAN MQTT telemetry sync
for the mushenzhen 3D Print Station.

Pure Python 3.10+ stdlib (minimal TLS MQTT 3.1.1 subscriber — zero pip deps).
STRICTLY READ-ONLY: only subscribes to device/<serial>/report and updates SQLite
printer status, remaining ETA, progress, active subtask, and real loaded AMS spools.
Never sends print, motion, heat, or control commands to hardware.

Usage:
  Cloud email OTP flow (China region default):
    1) Request 6-digit email verification code:
         python3 bambu_cloud.py send-code --email you@example.com --region cn
    2) Exchange code for read-only token & list bound printers:
         python3 bambu_cloud.py verify --email you@example.com --code 123456 --region cn
    3) Map serial numbers to station printer IDs (01-amber, 02-cobalt, 03-jade):
         python3 bambu_cloud.py map --serial SERIAL1=01-amber --serial SERIAL2=02-cobalt --serial SERIAL3=03-jade
    4) Run continuous read-only telemetry sync daemon:
         python3 bambu_cloud.py sync

  Alternative cloud auth:
    - Password login (prompts or reads stdin/MUSZ_BAMBU_PASSWORD):
         python3 bambu_cloud.py password-login --email you@example.com --region cn
    - Import an existing access token (stdin, MUSZ_BAMBU_TOKEN, or --token):
         printf '%s' "$TOKEN" | python3 bambu_cloud.py import-token --token - --region cn

  Read-only LAN MQTT fallback (TLS port 8883, username bblp + 8-char Access Code):
    1) Register each printer on the local network:
         python3 bambu_cloud.py lan-add --printer-id 01-amber --serial SERIAL1 --ip 192.168.1.101
    2) Run continuous read-only LAN telemetry sync:
         python3 bambu_cloud.py lan-sync
"""
from __future__ import annotations

import argparse
import base64
import getpass
import hashlib
import hmac
import json
import logging
import os
import re
import socket
import sqlite3
import ssl
import struct
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from db import bambu_job_code

LOG = logging.getLogger("musz.bambu_cloud")

DEFAULT_CA_BUNDLE = "/etc/ssl/cert.pem"
_SENSITIVE_KEYS = frozenset(
    {
        "accesstoken",
        "access_token",
        "refreshtoken",
        "refresh_token",
        "token",
        "password",
        "tfakey",
        "tfa_key",
        "access_code",
        "dev_access_code",
        "cookie",
        "authorization",
    }
)

REPORT_FIELDS = (
    "gcode_state",
    "mc_percent",
    "mc_remaining_time",
    "layer_num",
    "total_layer_num",
    "subtask_name",
    "subtask_id",
    "nozzle_temper",
    "bed_temper",
    "ams",
    "vt_tray",
)

DEFAULT_CONFIG_PATH = Path(
    os.environ.get("MUSZ_BAMBU_CONFIG", os.path.expanduser("~/.config/musz-print-station/bambu_cloud.json"))
)
DEFAULT_DB_PATH = Path(
    os.environ.get("MUSZ_DATA_DIR", os.path.expanduser("~/musz_print_station/data"))
) / "print_queue.sqlite3"

REGION_ENDPOINTS = {
    "cn": {
        "api": "https://api.bambulab.cn",
        "mqtt_host": "cn.mqtt.bambulab.com",
        "mqtt_port": 8883,
    },
    "global": {
        "api": "https://api.bambulab.com",
        "mqtt_host": "us.mqtt.bambulab.com",
        "mqtt_port": 8883,
    },
}

BAMBU_ACTIVE_STATES = frozenset({"PREPARE", "RUNNING", "PAUSE", "FINISH"})
MAX_COVER_BYTES = 512 * 1024


def _subtask_id(value: Any) -> str:
    task_id = str(value or "")
    return task_id if re.fullmatch(r"[0-9]{1,24}", task_id) and int(task_id) else ""


class _NoCoverRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _download_cloud_cover(url: str) -> tuple[str, bytes] | None:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    bambu_host = (
        host in {"makerworld.bblmw.com", "cdn.bambulab.com", "cdn.bambulab.cn"}
        or re.fullmatch(r"bbl-prod-model\.oss-[a-z0-9-]+\.aliyuncs\.com", host)
    )
    if parts.scheme != "https" or not bambu_host or parts.username or parts.password or parts.port not in (None, 443):
        return None
    opener = urllib.request.build_opener(
        _NoCoverRedirects(), urllib.request.HTTPSHandler(context=create_tls_context())
    )
    with opener.open(url, timeout=8) as response:
        data = response.read(MAX_COVER_BYTES + 1)
    if len(data) > MAX_COVER_BYTES:
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png", data
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg", data
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp", data
    return None


def _cloud_filament_colors(task: dict[str, Any]) -> list[dict[str, str]]:
    colors = []
    mappings = task.get("amsDetailMapping")
    for entry in mappings if isinstance(mappings, list) else []:
        if not isinstance(entry, dict):
            continue
        source = re.fullmatch(r"#?([0-9A-Fa-f]{6})(?:([0-9A-Fa-f]{2}))?", str(entry.get("sourceColor") or ""))
        target = re.fullmatch(r"#?([0-9A-Fa-f]{6})(?:([0-9A-Fa-f]{2}))?", str(entry.get("targetColor") or ""))
        if source and target and (source[2] or "").upper() != "00" and (target[2] or "").upper() != "00":
            selected = "#" + target[1].upper()
            color = {"source": "#" + source[1].upper(), "selected": selected, "name": _hex_to_color_name(selected)}
            if color not in colors:
                colors.append(color)
    return colors


def _refresh_cloud_preview(
    db_path: Path,
    cfg: dict[str, Any],
    printer_id: str,
    serial: str,
    task_id: str,
    subtask_name: str = "",
) -> bool:
    try:
        explicit_task_id = _subtask_id(task_id)
        clean_subtask = str(subtask_name or "").strip()
        if not explicit_task_id and (not clean_subtask or clean_subtask.lower().startswith("auto_cali")):
            return False
        with closing(sqlite3.connect(str(db_path), timeout=5)) as conn:
            cached = None
            if explicit_task_id:
                cached = conn.execute(
                    "SELECT mime_type, image, filament_colors_json FROM bambu_print_previews "
                    "WHERE printer_id = ? AND task_id = ?",
                    (printer_id, explicit_task_id),
                ).fetchone()
                if cached and cached[2] is not None:
                    return True
            base = REGION_ENDPOINTS[cfg.get("region", "cn")]["api"]
            query = urllib.parse.urlencode({"deviceId": serial, "limit": 8})
            history = _http_json(f"{base}/v1/user-service/my/tasks?{query}", token=cfg["access_token"])
            hits = history.get("hits", [])
            if explicit_task_id:
                task = next(
                    (item for item in hits
                     if item.get("deviceId") == serial and _subtask_id(item.get("id")) == explicit_task_id),
                    None,
                )
            else:
                task = next(
                    (item for item in hits
                     if item.get("deviceId") == serial
                     and str(item.get("title") or "").strip() == clean_subtask
                     and _subtask_id(item.get("id"))),
                    None,
                )
            if not task:
                return False
            resolved_task_id = explicit_task_id or _subtask_id(task.get("id"))
            if not resolved_task_id:
                return False
            if not explicit_task_id:
                cached = conn.execute(
                    "SELECT mime_type, image, filament_colors_json FROM bambu_print_previews "
                    "WHERE printer_id = ? AND task_id = ?",
                    (printer_id, resolved_task_id),
                ).fetchone()
            cover = cached[:2] if cached else None
            if not cover and isinstance(task.get("cover"), str):
                cover = _download_cloud_cover(task["cover"])
            if not cover:
                return False
            mime_type, image = cover
            weight = task.get("weight")
            if not isinstance(weight, (int, float)) or not 0 <= weight <= 10000:
                weight = None
            colors = _cloud_filament_colors(task)
            # Bambu can report the cover before it reports the selected AMS colors.
            colors_json = json.dumps(colors) if colors or not task.get("useAms") else None
            conn.execute("BEGIN IMMEDIATE")
            try:
                if not explicit_task_id:
                    row = conn.execute(
                        "SELECT telemetry_json FROM printers WHERE id = ?",
                        (printer_id,),
                    ).fetchone()
                    if not row or not row[0]:
                        conn.rollback()
                        return False
                    try:
                        cur_tel = json.loads(row[0])
                    except ValueError:
                        cur_tel = None
                    if (
                        not isinstance(cur_tel, dict)
                        or str(cur_tel.get("gcode_state") or "").upper() not in BAMBU_ACTIVE_STATES
                        or str(cur_tel.get("subtask_name") or "").strip() != clean_subtask
                        or _subtask_id(cur_tel.get("subtask_id")) not in ("", resolved_task_id)
                    ):
                        conn.rollback()
                        return False
                    if _subtask_id(cur_tel.get("subtask_id")) == "":
                        cur_tel["subtask_id"] = resolved_task_id
                        conn.execute(
                            "UPDATE printers SET telemetry_json = ? WHERE id = ?",
                            (json.dumps(cur_tel, ensure_ascii=False), printer_id),
                        )
                updated = conn.execute(
                    """
                    INSERT INTO bambu_print_previews
                        (printer_id, task_id, mime_type, image, weight_g, filament_colors_json)
                    SELECT id, ?, ?, ?, ?, ?
                    FROM printers
                    WHERE id = ? AND json_extract(telemetry_json, '$.subtask_id') = ?
                    ON CONFLICT(printer_id) DO UPDATE SET
                        task_id = excluded.task_id, mime_type = excluded.mime_type,
                        image = excluded.image, weight_g = excluded.weight_g,
                        filament_colors_json = CASE
                            WHEN bambu_print_previews.task_id = excluded.task_id
                            THEN COALESCE(excluded.filament_colors_json, bambu_print_previews.filament_colors_json)
                            ELSE excluded.filament_colors_json
                        END
                    """,
                    (resolved_task_id, mime_type, image, weight, colors_json, printer_id, resolved_task_id),
                )
                conn.commit()
                return updated.rowcount == 1 and colors_json is not None
            except Exception:
                conn.rollback()
                raise
    except (KeyError, ValueError, TypeError, AttributeError, OSError, RuntimeError, sqlite3.Error) as error:
        LOG.warning("Could not refresh the print preview for %s (%s).", printer_id, type(error).__name__)
        return False


def create_tls_context(*, ca_bundle: str = DEFAULT_CA_BUNDLE) -> ssl.SSLContext:
    """Build a verified TLS context, preferring /etc/ssl/cert.pem when present.

    python.org macOS Python 3.12 builds lack a compiled-in root bundle unless
    /etc/ssl/cert.pem is passed explicitly. On Linux (where /etc/ssl/cert.pem
    is absent), falls back to OpenSSL's system CA store. Also loads SSL_CERT_FILE
    when set so custom/proxy CAs remain trusted alongside system roots.
    """
    if ca_bundle and os.path.isfile(ca_bundle):
        ctx = ssl.create_default_context(cafile=ca_bundle)
        env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
        if env_ca and os.path.isfile(env_ca) and os.path.abspath(env_ca) != os.path.abspath(ca_bundle):
            ctx.load_verify_locations(cafile=env_ca)
        return ctx
    return ssl.create_default_context()


def create_lan_tls_context() -> ssl.SSLContext:
    """Create an unverified TLS context strictly for local Bambu LAN printer certs.

    Peer identity is verified immediately after the TLS handshake by
    _verify_lan_peer_cert() before sending any credentials.
    """
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _verify_lan_peer_cert(
    sock: Any,
    *,
    expected_serial: str = "",
    expected_sha256: str = "",
) -> None:
    """Verify the LAN printer's self-signed TLS certificate before sending access_code."""
    serial = expected_serial.strip()
    pinned_sha = re.sub(r"[^0-9a-fA-F]", "", expected_sha256 or "").lower()
    if not serial and not pinned_sha:
        return
    getpeercert = getattr(sock, "getpeercert", None)
    der = getpeercert(binary_form=True) if callable(getpeercert) else None
    if not isinstance(der, (bytes, bytearray)) or not der:
        raise ConnectionError("Bambu LAN peer did not present a TLS certificate.")
    if pinned_sha:
        actual_sha = hashlib.sha256(bytes(der)).hexdigest().lower()
        if not hmac.compare_digest(actual_sha, pinned_sha):
            raise ConnectionError("Bambu LAN peer TLS certificate SHA-256 mismatch.")
    if serial:
        serial_bytes = serial.encode("ascii", errors="ignore").upper()
        if not serial_bytes or serial_bytes not in bytes(der).upper():
            raise ConnectionError(
                f"Bambu LAN peer TLS certificate does not match expected serial {serial}."
            )


def _redact_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        out: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).lower() in _SENSITIVE_KEYS:
                out[k] = "<redacted>"
            else:
                out[k] = _redact_payload(v)
        return out
    if isinstance(obj, list):
        return [_redact_payload(x) for x in obj]
    return obj


def _http_json(
    url: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
    token: str | None = None,
    tls_context: ssl.SSLContext | None = None,
) -> dict[str, Any]:
    headers = {
        "User-Agent": "bambu_network_agent/01.09.05.01",
        "Accept": "application/json",
    }
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    ctx = tls_context or create_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=20, context=ctx) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code} from {url}: {err_body}") from exc


def _save_config(path: Path, cfg: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except PermissionError:
        pass
    tmp = path.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def _decode_jwt_uid(token: str) -> str:
    parts = token.split(".")
    if len(parts) < 2:
        return ""
    payload = parts[1] + "=" * ((4 - len(parts[1]) % 4) % 4)
    try:
        data = json.loads(base64.urlsafe_b64decode(payload.encode("ascii")).decode("utf-8"))
        return str(data.get("username") or data.get("sub") or data.get("uid") or "")
    except Exception:
        return ""


def _read_secret_arg(value: str | None, env_var: str, prompt: str) -> str:
    """Resolve a secret from CLI arg, stdin ('-'), env var, or interactive prompt."""
    if value is not None:
        if value == "-":
            secret = sys.stdin.read().strip()
        else:
            secret = value.strip()
    elif os.environ.get(env_var):
        secret = os.environ[env_var].strip()
    elif not sys.stdin.isatty():
        secret = sys.stdin.read().strip()
    else:
        secret = getpass.getpass(prompt).strip()
    return secret


def _save_cloud_session(
    token: str,
    region: str,
    config_path: Path,
    *,
    uid_override: str = "",
) -> dict[str, Any]:
    clean_token = token.strip()
    if clean_token.lower().startswith("bearer "):
        clean_token = clean_token[7:].strip()
    if not clean_token:
        raise RuntimeError("Bambu Cloud access token is empty.")

    api = REGION_ENDPOINTS[region]["api"]
    uid = uid_override.strip() or _decode_jwt_uid(clean_token)
    if not uid:
        pref = _http_json(f"{api}/v1/design-user-service/my/preference", token=clean_token)
        uid = str(pref.get("uid") or "").strip()
    if not uid:
        raise RuntimeError("Could not determine Bambu Cloud uid from token or preference API; pass --uid explicitly.")

    bind = _http_json(f"{api}/v1/iot-service/api/user/bind", token=clean_token)
    devices = bind.get("devices") or []
    device_summary = [
        {
            "dev_id": d.get("dev_id"),
            "name": d.get("name"),
            "model": d.get("dev_model_name") or d.get("dev_product_name"),
            "online": d.get("online"),
        }
        for d in devices
    ]

    existing = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    cfg: dict[str, Any] = {
        "mode": "cloud",
        "region": region,
        "uid": uid,
        "access_token": clean_token,
        "devices": device_summary,
        "serial_map": existing.get("serial_map") or {},
        "updated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if existing.get("lan_printers"):
        cfg["lan_printers"] = existing["lan_printers"]
    _save_config(config_path, cfg)
    print(f"Saved read-only Bambu Cloud token to {config_path} (mode 0600, region={region}, uid={uid}).")
    print("Bound devices:")
    for d in device_summary:
        print(f"  - serial={d['dev_id']}  name={d['name']}  model={d['model']}  online={d['online']}")
    return cfg


def cmd_send_code(email: str, region: str) -> None:
    api = REGION_ENDPOINTS[region]["api"]
    resp = _http_json(
        f"{api}/v1/user-service/user/sendemail/code",
        method="POST",
        body={"email": email, "type": "codeLogin"},
    )
    print("Verification code requested:", json.dumps(_redact_payload(resp), ensure_ascii=False))


def cmd_verify(email: str, code: str, region: str, config_path: Path) -> None:
    api = REGION_ENDPOINTS[region]["api"]
    login = {"account": email, "code": code}
    if region == "cn":
        login["type"] = "codeLogin"
    resp = _http_json(
        f"{api}/v1/user-service/user/login",
        method="POST",
        body=login,
    )
    token = resp.get("accessToken") or resp.get("token")
    if not token:
        raise RuntimeError(f"No accessToken returned: {json.dumps(_redact_payload(resp), ensure_ascii=False)}")
    _save_cloud_session(str(token), region, config_path)


def cmd_password_login(email: str, password: str, region: str, config_path: Path) -> None:
    if not password.strip():
        raise RuntimeError("Password is empty.")
    api = REGION_ENDPOINTS[region]["api"]
    resp = _http_json(
        f"{api}/v1/user-service/user/login",
        method="POST",
        body={"account": email, "password": password, "apiError": ""},
    )
    token = resp.get("accessToken") or resp.get("token")
    if token:
        _save_cloud_session(str(token), region, config_path)
        return
    if resp.get("loginType") == "verifyCode":
        raise RuntimeError(
            "Bambu Cloud requires an email verification code for this login. "
            f"Run: bambu_cloud.py send-code --email {email} --region {region} "
            f"then: bambu_cloud.py verify --email {email} --code <6-digit> --region {region}"
        )
    if resp.get("tfaKey"):
        raise RuntimeError(
            "Bambu Cloud requires 2FA verification for this account. "
            "Use send-code + verify or import-token instead."
        )
    raise RuntimeError(
        f"Password login did not return an accessToken: {json.dumps(_redact_payload(resp), ensure_ascii=False)}"
    )


def cmd_import_token(token: str, region: str, config_path: Path, *, uid: str = "") -> dict[str, Any]:
    return _save_cloud_session(token, region, config_path, uid_override=uid)


def cmd_lan_add(
    printer_id: str,
    serial: str,
    ip: str,
    access_code: str,
    config_path: Path,
    *,
    port: int = 8883,
    set_mode: bool = True,
) -> dict[str, Any]:
    pid = printer_id.strip()
    sn = serial.strip()
    host = ip.strip()
    code = access_code.strip()
    if not pid or not sn or not host or not code:
        raise ValueError("printer_id, serial, ip, and access_code must all be non-empty.")
    if not (1 <= int(port) <= 65535):
        raise ValueError("port must be between 1 and 65535.")

    existing = json.loads(config_path.read_text(encoding="utf-8")) if config_path.is_file() else {}
    lan_printers = dict(existing.get("lan_printers") or {})
    lan_printers[pid] = {
        "serial": sn,
        "ip": host,
        "access_code": code,
        "port": int(port),
    }
    cfg = dict(existing)
    cfg["lan_printers"] = lan_printers
    if set_mode:
        cfg["mode"] = "lan"
    cfg["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _save_config(config_path, cfg)
    print(
        f"Saved read-only LAN printer entry to {config_path} (mode 0600): "
        f"printer_id={pid} serial={sn} ip={host}:{int(port)} mode={cfg.get('mode', 'lan')}"
    )
    return cfg


def cmd_map(mappings: list[str], config_path: Path) -> None:
    if not config_path.is_file():
        raise RuntimeError(f"Config not found at {config_path}. Run verify or import-token first.")
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    smap = dict(cfg.get("serial_map") or {})
    for item in mappings:
        if "=" not in item:
            raise ValueError(f"Expected SERIAL=PRINTER_ID, got: {item}")
        serial, pid = item.split("=", 1)
        smap[serial.strip()] = pid.strip()
    cfg["serial_map"] = smap
    _save_config(config_path, cfg)
    print("Updated serial_map:", json.dumps(smap, indent=2))


# ---------------------------------------------------------------------------
# Minimal pure-stdlib TLS MQTT 3.1.1 read-only client
# ---------------------------------------------------------------------------

def _encode_varint(n: int) -> bytes:
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        if n > 0:
            byte |= 0x80
        out.append(byte)
        if n == 0:
            break
    return bytes(out)


def _mqtt_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack("!H", len(b)) + b


def _recv_exact(sock: ssl.SSLSocket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(n - len(buf))
        if not chunk:
            raise ConnectionError("MQTT socket closed")
        buf.extend(chunk)
    return bytes(buf)


def _read_packet(sock: ssl.SSLSocket) -> tuple[int, bytes]:
    first = _recv_exact(sock, 1)[0]
    mult = 1
    rem_len = 0
    while True:
        b = _recv_exact(sock, 1)[0]
        rem_len += (b & 0x7F) * mult
        if (b & 0x80) == 0:
            break
        mult *= 128
        if mult > 128 * 128 * 128:
            raise ValueError("Malformed MQTT remaining length")
    payload = _recv_exact(sock, rem_len) if rem_len > 0 else b""
    return first, payload


def _build_connect(client_id: str, username: str, password: str, keepalive: int = 45) -> bytes:
    vh = _mqtt_str("MQTT") + b"\x04\xC2" + struct.pack("!H", keepalive)
    pl = _mqtt_str(client_id) + _mqtt_str(username) + _mqtt_str(password)
    body = vh + pl
    return b"\x10" + _encode_varint(len(body)) + body


def _build_subscribe(packet_id: int, topics: list[str]) -> bytes:
    if not topics:
        raise ValueError("At least one read-only report topic is required.")
    body = struct.pack("!H", packet_id)
    for topic in topics:
        parts = topic.split("/")
        if (
            len(parts) != 3
            or parts[0] != "device"
            or not parts[1]
            or "+" in parts[1]
            or "#" in parts[1]
            or parts[2] != "report"
        ):
            raise ValueError(f"Refusing non-read-only MQTT subscription topic: {topic}")
        body += _mqtt_str(topic) + b"\x00"
    return b"\x82" + _encode_varint(len(body)) + body


_PUSHALL_PAYLOAD = b'{"pushing":{"sequence_id":"0","command":"pushall","version":1,"push_target":1}}'


def _build_pushall_request(serial: str) -> bytes:
    """Build a strictly allowlisted read-only telemetry snapshot query (pushall)."""
    sn = serial.strip()
    if not sn or any(ch in sn for ch in ("/", "+", "#")):
        raise ValueError(f"Invalid printer serial for pushall: {serial!r}")
    body = _mqtt_str(f"device/{sn}/request") + _PUSHALL_PAYLOAD
    return b"\x30" + _encode_varint(len(body)) + body


def _parse_publish_packet(pkt_type: int, payload: bytes) -> tuple[str, bytes] | None:
    if (pkt_type >> 4) != 3 or len(payload) < 2:
        return None
    qos = (pkt_type >> 1) & 0x03
    tlen = struct.unpack("!H", payload[:2])[0]
    header_end = 2 + tlen + (2 if qos > 0 else 0)
    if header_end > len(payload):
        return None
    topic = payload[2 : 2 + tlen].decode("utf-8", errors="replace")
    return topic, payload[header_end:]


def _extract_report_from_publish(
    pkt_type: int,
    payload: bytes,
    serial_map: dict[str, str],
) -> tuple[str, dict[str, Any]] | None:
    parsed = _parse_publish_packet(pkt_type, payload)
    if parsed is None:
        return None
    topic, msg_bytes = parsed
    parts = topic.split("/")
    if len(parts) != 3 or parts[0] != "device" or parts[2] != "report":
        return None
    pid = serial_map.get(parts[1])
    if not pid:
        return None
    try:
        doc = json.loads(msg_bytes.decode("utf-8", errors="replace"))
    except json.JSONDecodeError:
        LOG.warning("Invalid Bambu report for %s.", pid)
        return None
    if isinstance(doc, dict) and isinstance(doc.get("print"), dict):
        return pid, doc["print"]
    return None


_BAMBU_COLOR_PALETTE: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("Green", (0x00, 0xAE, 0x42)),
    ("Blue", (0x0A, 0x29, 0x89)),
    ("Blue", (0x24, 0x53, 0xCC)),
    ("Black", (0x00, 0x00, 0x00)),
    ("White", (0xFF, 0xFF, 0xFF)),
    ("Purple", (0x5E, 0x43, 0xB7)),
    ("Yellow", (0xF4, 0xEE, 0x2A)),
    ("Red", (0xC1, 0x2E, 0x1F)),
    ("Orange", (0xFF, 0x6A, 0x13)),
    ("Orange", (0xFF, 0xAA, 0x00)),
    ("Pink", (0xF5, 0x5A, 0x74)),
    ("Cyan", (0x00, 0x86, 0xD6)),
    ("Brown", (0x7D, 0x5A, 0x44)),
    ("Grey", (0x8E, 0x90, 0x89)),
    ("Silver", (0xA6, 0xA9, 0xAA)),
)


def _hex_to_color_name(color_hex: str) -> str:
    raw = (color_hex or "").strip().lstrip("#")
    if len(raw) >= 8 and raw[6:8].upper() == "00":
        return "Clear"
    if len(raw) < 6:
        return ""
    try:
        r, g, b = int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)
    except ValueError:
        return ""
    best_name = ""
    best_dist = 10**9
    for name, (pr, pg, pb) in _BAMBU_COLOR_PALETTE:
        dist = (r - pr) ** 2 + (g - pg) ** 2 + (b - pb) ** 2
        if dist < best_dist:
            best_dist = dist
            best_name = name
    return best_name


def _parse_tray_color(color_raw: str) -> tuple[str, str]:
    raw = (color_raw or "").strip().lstrip("#")
    if len(raw) >= 8 and raw[6:8].upper() == "00":
        return "#D6EAEE", "Clear"
    color_hex = f"#{raw[:6]}" if len(raw) >= 6 else ""
    return color_hex, _hex_to_color_name(color_hex)


def _format_tray_label(ftype: str, color_name: str, sub_brand: str) -> str:
    clean_type = (ftype or "").strip()
    if color_name:
        if not clean_type or clean_type.upper() == "PLA":
            return color_name
        return f"{clean_type} {color_name}"
    return sub_brand or clean_type


def _extract_ams_materials(print_obj: dict[str, Any]) -> tuple[str, list[dict[str, str]]]:
    trays_out: list[dict[str, str]] = []
    ams_root = print_obj.get("ams") or {}
    for unit in ams_root.get("ams") or []:
        for tray in unit.get("tray") or []:
            ftype = (tray.get("tray_type") or "").strip()
            if not ftype:
                continue
            color_hex, color_name = _parse_tray_color(tray.get("tray_color") or "")
            trays_out.append({
                "slot": f"AMS-{unit.get('id', 0)}:{tray.get('id', 0)}",
                "type": ftype,
                "color": color_hex,
                "color_name": color_name,
                "sub_brand": (tray.get("tray_sub_brands") or "").strip(),
            })
    # Also check external spool (vt_tray)
    vt = print_obj.get("vt_tray") or {}
    vt_type = (vt.get("tray_type") or "").strip()
    if vt_type and not trays_out:
        color_hex, color_name = _parse_tray_color(vt.get("tray_color") or "")
        trays_out.append({
            "slot": "EXT",
            "type": vt_type,
            "color": color_hex,
            "color_name": color_name,
            "sub_brand": (vt.get("tray_sub_brands") or "").strip(),
        })
    labels: list[str] = []
    for t in trays_out:
        label = _format_tray_label(t["type"], t.get("color_name") or "", t["sub_brand"])
        if label and label not in labels:
            labels.append(label)
    return ", ".join(labels[:4]), trays_out


def _has_explicit_ams_inventory(print_obj: dict[str, Any]) -> bool:
    ams_root = print_obj.get("ams")
    if isinstance(ams_root, dict) and isinstance(ams_root.get("ams"), list):
        return True
    if isinstance(print_obj.get("vt_tray"), dict):
        return True
    return False


def _map_gcode_state(gcode_state: str, subtask_name: str = "") -> str | None:
    s = (gcode_state or "").upper()
    if s in ("RUNNING", "PREPARE"):
        return "printing"
    if s == "FINISH":
        if (subtask_name or "").strip().lower().startswith("auto_cali"):
            return "free"
        return "done_clear_bed"
    if s == "IDLE":
        return "free"
    if s in ("PAUSE", "FAILED"):
        return "maintenance"
    return None


def _apply_telemetry_to_db(
    db_path: Path,
    printer_id: str,
    print_obj: dict[str, Any],
    state_cache: dict[str, dict[str, Any]],
    *,
    source: str = "bambu_cloud",
) -> None:
    prev = state_cache.setdefault(printer_id, {})
    prev_gcode_state = prev.get("_applied_gcode_state")
    was_cold = prev_gcode_state is None
    prev_subtask = prev.get("_applied_subtask")
    reported_subtask = str(print_obj.get("subtask_name") or "")
    reported_task_id = _subtask_id(print_obj.get("subtask_id"))
    entering_print = (
        prev_gcode_state not in ("PREPARE", "RUNNING", "PAUSE")
        and str(print_obj.get("gcode_state") or "").upper() in ("PREPARE", "RUNNING")
    )
    if (
        entering_print
        or (reported_subtask and reported_subtask != prev_subtask)
        or (reported_task_id and reported_task_id != _subtask_id(prev.get("subtask_id")))
    ):
        for field in ("mc_percent", "mc_remaining_time", "layer_num", "total_layer_num", "subtask_id"):
            prev.pop(field, None)
    for key in REPORT_FIELDS:
        if key in print_obj:
            if key == "subtask_id" and not reported_task_id:
                continue
            prev[key] = print_obj[key]

    now = datetime.now(timezone.utc)
    now_iso = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    cur_gcode_state = str(prev.get("gcode_state") or "").upper()
    if cur_gcode_state == "IDLE":
        prev.pop("subtask_id", None)
    cur_subtask = str(prev.get("subtask_name") or "")
    mapped_status = _map_gcode_state(cur_gcode_state, cur_subtask)
    mat_str, ams_trays = _extract_ams_materials(prev)

    rem_min = prev.get("mc_remaining_time")
    ends_at = None
    if mapped_status == "printing" and isinstance(rem_min, (int, float)) and rem_min > 0:
        ends_at = (now + timedelta(minutes=int(rem_min))).strftime("%Y-%m-%dT%H:%M:%SZ")

    telemetry = {
        "source": source,
        "gcode_state": prev.get("gcode_state"),
        "percent": prev.get("mc_percent"),
        "remaining_minutes": rem_min,
        "layer_num": prev.get("layer_num"),
        "total_layer_num": prev.get("total_layer_num"),
        "subtask_name": cur_subtask,
        "subtask_id": _subtask_id(prev.get("subtask_id")),
        "ams_trays": ams_trays,
        "updated_at": now_iso,
    }

    con = sqlite3.connect(str(db_path), timeout=5.0)
    try:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute("SELECT status, active_job_id, telemetry_json FROM printers WHERE id = ?", (printer_id,)).fetchone()
        db_status = row[0] if row else None
        previous = None
        if row and row[2]:
            try:
                parsed_prev = json.loads(row[2])
            except ValueError:
                parsed_prev = None
            if isinstance(parsed_prev, dict):
                previous = parsed_prev
        if prev_gcode_state is None and previous is not None:
            prev_gcode_state = str(previous.get("gcode_state") or "").upper() or None
            prev_subtask = str(previous.get("subtask_name") or "")
        if not telemetry["subtask_id"] and previous is not None and cur_gcode_state in BAMBU_ACTIVE_STATES:
            db_prev_gcode = str(previous.get("gcode_state") or "").upper()
            db_prev_subtask = str(previous.get("subtask_name") or "")
            db_prev_task_id = _subtask_id(previous.get("subtask_id"))
            cold_entering_print = (
                db_prev_gcode not in ("PREPARE", "RUNNING", "PAUSE")
                and cur_gcode_state in ("PREPARE", "RUNNING")
            )
            if (
                (not entering_print or was_cold)
                and not cold_entering_print
                and db_prev_task_id
                and cur_subtask
                and cur_subtask == db_prev_subtask
            ):
                telemetry["subtask_id"] = db_prev_task_id
                prev["subtask_id"] = db_prev_task_id
        state_changed = (
            cur_gcode_state != prev_gcode_state
            or (cur_gcode_state == "FINISH" and cur_subtask != prev_subtask)
        )

        fields = ["telemetry_json = ?", "telemetry_updated_at = ?"]
        vals: list[Any] = [json.dumps(telemetry, ensure_ascii=False), now_iso]

        apply_status = False
        if mapped_status == "printing":
            apply_status = True
        elif mapped_status == "done_clear_bed":
            apply_status = state_changed or db_status == "printing"
        elif mapped_status == "free":
            apply_status = state_changed and db_status != "maintenance"
        elif mapped_status == "maintenance":
            apply_status = state_changed

        if mapped_status and apply_status:
            fields.append("status = ?")
            vals.append(mapped_status)
            if mapped_status in ("printing", "done_clear_bed", "maintenance"):
                fields.append("plate_cleared_at = NULL")
            if mapped_status == "printing" and ends_at:
                fields.append("ends_at = ?")
                vals.append(ends_at)
            elif mapped_status in ("free", "done_clear_bed"):
                fields.append("ends_at = NULL")
        code = bambu_job_code(cur_subtask)
        if row and row[1] is not None and mapped_status == "printing":
            promoted_job = False
            if code:
                job = con.execute(
                    """
                    SELECT id, est_minutes FROM jobs
                    WHERE id = ? AND printer_id = ? AND code = ? AND status = 'queued'
                    """,
                    (row[1], printer_id, code),
                ).fetchone()
                if job:
                    promoted_job = True
                    job_end = ends_at or (now + timedelta(minutes=job[1] or 60)).strftime("%Y-%m-%dT%H:%M:%SZ")
                    con.execute(
                        "UPDATE jobs SET status = 'printing', started_at = ?, ends_at = ?, updated_at = ? WHERE id = ?",
                        (now_iso, job_end, now_iso, job[0]),
                    )
                    fields.append("started_at = ?")
                    vals.append(now_iso)
                    if not ends_at:
                        fields.append("ends_at = ?")
                        vals.append(job_end)
            if not promoted_job and ends_at:
                con.execute(
                    """
                    UPDATE jobs SET ends_at = ?, updated_at = ?
                    WHERE id = ? AND printer_id = ? AND status = 'printing'
                      AND (? = '' OR code = ?)
                    """,
                    (ends_at, now_iso, row[1], printer_id, code, code),
                )
        if mat_str:
            fields.append("material = ?")
            vals.append(mat_str)
        elif _has_explicit_ams_inventory(print_obj):
            fields.append("material = ?")
            vals.append("")
        vals.append(printer_id)
        con.execute(f"UPDATE printers SET {', '.join(fields)} WHERE id = ?", vals)
        con.commit()
        if cur_gcode_state:
            prev["_applied_gcode_state"] = cur_gcode_state
            prev["_applied_subtask"] = cur_subtask
    finally:
        con.close()


def _resolve_config_mode(cfg: dict[str, Any]) -> str:
    mode = str(cfg.get("mode") or "").strip().lower()
    if mode in ("cloud", "lan"):
        return mode
    if cfg.get("lan_printers") and not cfg.get("access_token"):
        return "lan"
    return "cloud"


def _load_lan_printers(cfg: dict[str, Any]) -> list[dict[str, Any]]:
    raw = cfg.get("lan_printers")
    if not isinstance(raw, dict) or not raw:
        raise RuntimeError("Config requires a non-empty lan_printers object for LAN telemetry mode.")
    printers: list[dict[str, Any]] = []
    for pid, entry in raw.items():
        if not isinstance(entry, dict):
            raise RuntimeError(f"LAN printer entry '{pid}' must be an object.")
        printer_id = str(pid).strip()
        serial = str(entry.get("serial") or "").strip()
        ip = str(entry.get("ip") or entry.get("host") or "").strip()
        access_code = str(entry.get("access_code") or "").strip()
        port = int(entry.get("port", 8883))
        if not printer_id or not serial or not ip or not access_code:
            raise RuntimeError(
                f"LAN printer entry '{pid}' requires non-empty serial, ip, and access_code."
            )
        if not (1 <= port <= 65535):
            raise RuntimeError(f"LAN printer entry '{pid}' has invalid port {port}.")
        printers.append(
            {
                "printer_id": printer_id,
                "serial": serial,
                "ip": ip,
                "access_code": access_code,
                "port": port,
                "cert_sha256": str(entry.get("cert_sha256") or "").strip(),
            }
        )
    return printers


def _run_mqtt_report_session(
    *,
    host: str,
    port: int,
    username: str,
    password: str,
    serial_map: dict[str, str],
    handle_report: Callable[[str, dict[str, Any]], None],
    tls_context: ssl.SSLContext,
    client_prefix: str,
    label: str,
    stop_event: threading.Event | None = None,
    connect_timeout: float = 20.0,
    socket_timeout: float = 30.0,
    keepalive: int = 45,
    pushall_interval: float | None = None,
    expected_cert_serial: str = "",
    expected_cert_sha256: str = "",
) -> None:
    topics = [f"device/{sn}/report" for sn in serial_map]
    sock = None
    try:
        LOG.info("Connecting read-only to %s (%d printer(s))...", label, len(topics))
        raw_sock = socket.create_connection((host, port), timeout=connect_timeout)
        try:
            server_hostname = host if tls_context.check_hostname else None
            sock = tls_context.wrap_socket(raw_sock, server_hostname=server_hostname)
        except OSError:
            raw_sock.close()
            raise
        sock.settimeout(socket_timeout)
        if expected_cert_serial or expected_cert_sha256:
            _verify_lan_peer_cert(
                sock,
                expected_serial=expected_cert_serial,
                expected_sha256=expected_cert_sha256,
            )

        client_id = f"{client_prefix}-{int(time.time())}"
        sock.sendall(_build_connect(client_id, username, password, keepalive=keepalive))
        pkt_type, pl = _read_packet(sock)
        if (pkt_type >> 4) != 2 or len(pl) < 2 or pl[1] != 0:
            raise ConnectionError(f"MQTT CONNACK failed: type={pkt_type >> 4} rc={pl[1] if len(pl) > 1 else -1}")

        sock.sendall(_build_subscribe(1, topics))
        last_ping = time.monotonic()
        last_pushall: float | None = None

        def send_pushall() -> None:
            for sn in serial_map:
                sock.sendall(_build_pushall_request(sn))

        while stop_event is None or not stop_event.is_set():
            now_mono = time.monotonic()
            if now_mono - last_ping >= 30:
                sock.sendall(b"\xC0\x00")  # PINGREQ
                last_ping = now_mono
            if pushall_interval and last_pushall is not None and (now_mono - last_pushall) >= pushall_interval:
                send_pushall()
                last_pushall = now_mono
            try:
                pkt_type, payload = _read_packet(sock)
            except socket.timeout:
                continue
            ptype = pkt_type >> 4
            if ptype == 9:  # SUBACK
                if len(payload) != 2 + len(topics) or payload[:2] != b"\x00\x01":
                    raise ConnectionError("Invalid Bambu MQTT subscription acknowledgement.")
                if any(code not in (0, 1, 2) for code in payload[2:]):
                    raise ConnectionError(f"{label} declined a printer subscription.")
                LOG.info("Subscribed read-only on %s to %d printer(s).", label, len(topics))
                if pushall_interval:
                    send_pushall()
                    last_pushall = time.monotonic()
            elif ptype == 3:  # PUBLISH
                extracted = _extract_report_from_publish(pkt_type, payload, serial_map)
                if extracted is not None:
                    pid, print_report = extracted
                    handle_report(pid, print_report)
    finally:
        if sock is not None:
            try:
                sock.close()
            except Exception:
                pass


def sync_cloud_reports(
    config_path: Path,
    handle_report: Callable[[str, dict[str, Any]], None],
    *,
    tls_context: ssl.SSLContext | None = None,
    stop_event: threading.Event | None = None,
    reconnect_delay: float = 10.0,
    socket_timeout: float = 30.0,
    pushall_interval: float | None = 210.0,
) -> None:
    if not config_path.is_file():
        raise RuntimeError(f"Bambu config missing at {config_path}. Run send-code + verify or import-token first.")
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    region = cfg.get("region", "cn")
    if region not in REGION_ENDPOINTS:
        raise RuntimeError(f"Unsupported Bambu Cloud region: {region}")
    uid = cfg.get("uid")
    token = cfg.get("access_token")
    serial_map: dict[str, str] = cfg.get("serial_map") or {}
    if not uid or not token or not serial_map:
        raise RuntimeError("Config requires uid, access_token, and non-empty serial_map.")

    ep = REGION_ENDPOINTS[region]
    username = uid if str(uid).startswith("u_") else f"u_{uid}"
    ctx = tls_context or create_tls_context()
    stop = stop_event or threading.Event()

    while not stop.is_set():
        try:
            _run_mqtt_report_session(
                host=ep["mqtt_host"],
                port=ep["mqtt_port"],
                username=username,
                password=str(token),
                serial_map=serial_map,
                handle_report=handle_report,
                tls_context=ctx,
                client_prefix="musz-ro",
                label=f"Bambu Cloud MQTT {ep['mqtt_host']}:{ep['mqtt_port']}",
                stop_event=stop,
                socket_timeout=socket_timeout,
                pushall_interval=pushall_interval,
            )
        except Exception as exc:
            if stop.is_set():
                break
            LOG.warning("Bambu Cloud MQTT loop error: %s; reconnecting in %.0fs...", exc, reconnect_delay)
            stop.wait(reconnect_delay)


def sync_lan_reports(
    config_path: Path,
    handle_report: Callable[[str, dict[str, Any]], None],
    *,
    tls_context: ssl.SSLContext | None = None,
    stop_event: threading.Event | None = None,
    reconnect_delay: float = 10.0,
    socket_timeout: float = 30.0,
) -> None:
    """Strictly read-only LAN MQTT reader across one or more local Bambu printers."""
    if not config_path.is_file():
        raise RuntimeError(f"Bambu config missing at {config_path}. Run lan-add first.")
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    printers = _load_lan_printers(cfg)
    ctx = tls_context or create_lan_tls_context()
    stop = stop_event or threading.Event()
    dispatch_lock = threading.Lock()

    def serialized_handle(printer_id: str, report: dict[str, Any]) -> None:
        with dispatch_lock:
            handle_report(printer_id, report)

    def worker(entry: dict[str, Any]) -> None:
        pid = entry["printer_id"]
        serial = entry["serial"]
        host = entry["ip"]
        port = entry["port"]
        access_code = entry["access_code"]
        cert_sha256 = str(entry.get("cert_sha256") or "")
        serial_map = {serial: pid}
        while not stop.is_set():
            try:
                _run_mqtt_report_session(
                    host=host,
                    port=port,
                    username="bblp",
                    password=access_code,
                    serial_map=serial_map,
                    handle_report=serialized_handle,
                    tls_context=ctx,
                    client_prefix=f"musz-lan-ro-{pid}",
                    label=f"Bambu LAN ({pid} @ {host}:{port})",
                    stop_event=stop,
                    socket_timeout=socket_timeout,
                    expected_cert_serial=serial,
                    expected_cert_sha256=cert_sha256,
                )
            except Exception as exc:
                if stop.is_set():
                    break
                LOG.warning(
                    "Bambu LAN MQTT loop error for %s (%s:%s): %s; reconnecting in %.0fs...",
                    pid,
                    host,
                    port,
                    exc,
                    reconnect_delay,
                )
                stop.wait(reconnect_delay)

    threads: list[threading.Thread] = []
    for entry in printers:
        thread = threading.Thread(
            target=worker,
            args=(entry,),
            name=f"bambu-lan-{entry['printer_id']}",
            daemon=True,
        )
        thread.start()
        threads.append(thread)

    try:
        while any(t.is_alive() for t in threads):
            if stop.wait(0.2):
                break
    except KeyboardInterrupt:
        stop.set()
    finally:
        for t in threads:
            t.join(timeout=2.0)


def sync_reports(
    config_path: Path,
    handle_report: Callable[[str, dict[str, Any]], None],
    *,
    tls_context: ssl.SSLContext | None = None,
    lan_tls_context: ssl.SSLContext | None = None,
    stop_event: threading.Event | None = None,
) -> None:
    if not config_path.is_file():
        raise RuntimeError(f"Bambu config missing at {config_path}. Run send-code + verify, import-token, or lan-add first.")
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    if _resolve_config_mode(cfg) == "lan":
        sync_lan_reports(
            config_path,
            handle_report,
            tls_context=lan_tls_context,
            stop_event=stop_event,
        )
        return
    sync_cloud_reports(
        config_path,
        handle_report,
        tls_context=tls_context,
        stop_event=stop_event,
    )


def cmd_sync(config_path: Path, db_path: Path) -> None:
    if not config_path.is_file():
        raise RuntimeError(f"Bambu config missing at {config_path}. Run send-code + verify, import-token, or lan-add first.")
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    source = "bambu_lan" if _resolve_config_mode(cfg) == "lan" else "bambu_cloud"
    state_cache: dict[str, dict[str, Any]] = {}
    serial_by_printer = {printer_id: serial for serial, printer_id in cfg.get("serial_map", {}).items()}
    preview_attempts = {}

    def apply_report(printer_id: str, report: dict[str, Any]) -> None:
        _apply_telemetry_to_db(db_path, printer_id, report, state_cache, source=source)
        serial = serial_by_printer.get(printer_id)
        state = state_cache.get(printer_id, {})
        task_id = _subtask_id(state.get("subtask_id"))
        subtask_name = str(state.get("subtask_name") or "").strip()
        if (
            source != "bambu_cloud"
            or not serial
            or str(state.get("gcode_state") or "").upper() not in BAMBU_ACTIVE_STATES
            or (not task_id and (not subtask_name or subtask_name.lower().startswith("auto_cali")))
        ):
            return
        attempt_key = task_id or f"name:{subtask_name}"
        last = preview_attempts.get(printer_id)
        now = time.monotonic()
        if last:
            last_key, last_time, future = last
            if not future.done() or (last_key == attempt_key and (future.result() or now - last_time < 60)):
                return
        preview_attempts[printer_id] = (
            attempt_key,
            now,
            pool.submit(_refresh_cloud_preview, db_path, cfg, printer_id, serial, task_id, subtask_name),
        )

    with ThreadPoolExecutor(max_workers=3, thread_name_prefix="bambu-cover") as pool:
        sync_reports(config_path, apply_report)


def cmd_lan_sync(config_path: Path, db_path: Path) -> None:
    state_cache: dict[str, dict[str, Any]] = {}

    def apply_report(printer_id: str, report: dict[str, Any]) -> None:
        _apply_telemetry_to_db(db_path, printer_id, report, state_cache, source="bambu_lan")

    sync_lan_reports(config_path, apply_report)


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Read-only Bambu Cloud / LAN helper for mushenzhen 3D Print Station.")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_send = sub.add_parser("send-code")
    p_send.add_argument("--email", required=True)
    p_send.add_argument("--region", choices=("cn", "global"), default="cn")

    p_ver = sub.add_parser("verify")
    p_ver.add_argument("--email", required=True)
    p_ver.add_argument("--code", required=True)
    p_ver.add_argument("--region", choices=("cn", "global"), default="cn")

    p_pw = sub.add_parser("password-login")
    p_pw.add_argument("--email", required=True)
    p_pw.add_argument("--password", default=None, help="Password (use '-' to read stdin, or set MUSZ_BAMBU_PASSWORD)")
    p_pw.add_argument("--region", choices=("cn", "global"), default="cn")

    p_tok = sub.add_parser("import-token")
    p_tok.add_argument("--token", default=None, help="Access token (use '-' to read stdin, or set MUSZ_BAMBU_TOKEN)")
    p_tok.add_argument("--region", choices=("cn", "global"), default="cn")
    p_tok.add_argument("--uid", default="", help="Optional uid override if not embedded in JWT")

    p_map = sub.add_parser("map")
    p_map.add_argument("--serial", action="append", required=True, help="SERIAL=PRINTER_ID")

    p_lan_add = sub.add_parser("lan-add")
    p_lan_add.add_argument("--printer-id", required=True, help="Station printer ID (e.g. 01-amber)")
    p_lan_add.add_argument("--serial", required=True, help="Bambu printer serial number")
    p_lan_add.add_argument("--ip", required=True, help="Printer local LAN IP address")
    p_lan_add.add_argument(
        "--access-code",
        default=None,
        help="8-char LAN Access Code (use '-' for stdin, or set MUSZ_BAMBU_ACCESS_CODE)",
    )
    p_lan_add.add_argument("--port", type=int, default=8883)
    p_lan_add.add_argument("--keep-mode", action="store_true", help="Do not switch config mode to 'lan'")

    sub.add_parser("sync")
    sub.add_parser("lan-sync")

    args = ap.parse_args(argv)
    if args.cmd == "send-code":
        cmd_send_code(args.email, args.region)
    elif args.cmd == "verify":
        cmd_verify(args.email, args.code, args.region, args.config)
    elif args.cmd == "password-login":
        pw = _read_secret_arg(args.password, "MUSZ_BAMBU_PASSWORD", "Bambu Cloud password: ")
        cmd_password_login(args.email, pw, args.region, args.config)
    elif args.cmd == "import-token":
        tok = _read_secret_arg(args.token, "MUSZ_BAMBU_TOKEN", "Bambu Cloud access token: ")
        cmd_import_token(tok, args.region, args.config, uid=args.uid)
    elif args.cmd == "map":
        cmd_map(args.serial, args.config)
    elif args.cmd == "lan-add":
        code = _read_secret_arg(args.access_code, "MUSZ_BAMBU_ACCESS_CODE", "Bambu LAN Access Code: ")
        cmd_lan_add(
            args.printer_id,
            args.serial,
            args.ip,
            code,
            args.config,
            port=args.port,
            set_mode=not args.keep_mode,
        )
    elif args.cmd == "sync":
        cmd_sync(args.config, args.db)
    elif args.cmd == "lan-sync":
        cmd_lan_sync(args.config, args.db)


if __name__ == "__main__":
    main()
