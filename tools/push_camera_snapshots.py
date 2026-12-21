#!/usr/bin/env python3
"""Push periodic live camera snapshots from Bambu Lab printers (or IP webcams) to musz-print-station.

Supports:
  - Bambu Lab RTSPS (port 322 via ffmpeg, when LAN Only Liveview is ON)
  - Bambu Lab TLS JPEG stream (port 6000, pure Python stdlib, no ffmpeg needed)
  - Automatic fallback (tries rtsps, then tls6000)
  - Generic HTTP/HTTPS JPEG URL (e.g. a phone/Pi camera pointed at Formlabs SLA bench)
  - Optional reverse-proxy gate header (X-Mu-Machines-Key) + X-Snapshot-Token loaded from 0600 env file

Example printers JSON config (printers.json, mode 0600):
  {
    "01-amber": {"ip": "192.168.1.101", "access_code": "12345678"},
    "02-cobalt": {"ip": "192.168.1.102", "access_code": "87654321"},
    "03-jade": {"ip": "192.168.1.103", "access_code": "11223344"}
  }
"""

from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import ipaddress
import json
import logging
import os
import re
import selectors
import shutil
import signal
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_STATION_URL = os.environ.get("MUSZ_STATION_URL", "https://print.example.com/musz-print")
DEFAULT_ENV_FILE = Path.home() / "Library" / "Application Support" / "musz-print-station" / "camera_pusher.env"
DEFAULT_CONFIG_FILE = Path.home() / "Library" / "Application Support" / "musz-print-station" / "camera_printers.json"
SYSTEM_CA_FILE = "/etc/ssl/cert.pem"
FALLBACK_FFMPEG_PATHS = ("/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg")
BAMBU_SERIAL_RE = re.compile(rb"[0-9A-Z]{15}")
BAMBU_SERIAL_PREFIXES = (b"20P", b"01P", b"039", b"00M", b"01S", b"030", b"094")
SSLIP_HOST_RE = re.compile(r"^(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.sslip\.io$", re.IGNORECASE)
REDISCOVERY_COOLDOWN_SEC = 300.0
JPEG_MAGIC = b"\xff\xd8\xff"
JPEG_EOI = b"\xff\xd9"
MAX_FRAME_BYTES = 1 * 1024 * 1024

LOG = logging.getLogger("push-camera-snapshots")


def build_https_ssl_context(ca_file: str = "") -> ssl.SSLContext:
    """Build a verified TLS context that works under macOS launchd Python 3.12."""
    candidate = ca_file.strip()
    if candidate:
        return ssl.create_default_context(cafile=candidate)
    if os.path.isfile(SYSTEM_CA_FILE):
        return ssl.create_default_context(cafile=SYSTEM_CA_FILE)
    return ssl.create_default_context()


def resolve_ffmpeg_binary(ffmpeg_bin: str = "ffmpeg") -> str:
    """Resolve ffmpeg path cleanly even under launchd's minimal PATH."""
    if os.path.isabs(ffmpeg_bin) or os.sep in ffmpeg_bin:
        return ffmpeg_bin
    found = shutil.which(ffmpeg_bin)
    if found:
        return found
    for candidate in FALLBACK_FFMPEG_PATHS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return ffmpeg_bin


def _redact_secret(text: str, secret: str) -> str:
    if not secret:
        return text
    out = text.replace(secret, "<REDACTED>")
    quoted = urllib.parse.quote(secret, safe="")
    if quoted and quoted != secret:
        out = out.replace(quoted, "<REDACTED>")
    return out


def _verify_tls_peer_serial(tls_sock: Any, expected_serial: str) -> None:
    """Verify the LAN printer's self-signed TLS certificate matches expected_serial before auth."""
    serial = expected_serial.strip()
    if not serial:
        return
    getpeercert = getattr(tls_sock, "getpeercert", None)
    der = getpeercert(binary_form=True) if callable(getpeercert) else None
    if not isinstance(der, (bytes, bytearray)) or not der:
        raise RuntimeError("Bambu LAN peer did not present a TLS certificate.")
    serial_bytes = serial.encode("ascii", errors="ignore").upper()
    if not serial_bytes or serial_bytes not in bytes(der).upper():
        raise RuntimeError(f"Bambu LAN peer TLS certificate does not match serial {serial}.")


def read_bambu_cert_serials(ip: str, *, port: int = 8883, timeout: float = 2.0) -> set[str]:
    """Read Bambu hardware serial(s) from the printer's port-8883 TLS certificate."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((ip, port), timeout=timeout) as raw:
        raw.settimeout(timeout)
        with ctx.wrap_socket(raw, server_hostname=ip) as tls:
            der = tls.getpeercert(binary_form=True) or b""
    return {
        m.decode("ascii")
        for m in BAMBU_SERIAL_RE.findall(der)
        if m.startswith(BAMBU_SERIAL_PREFIXES)
    }


def _mqtt_varlen(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n % 128
        n //= 128
        if n > 0:
            b |= 0x80
        out.append(b)
        if n == 0:
            break
    return bytes(out)


def _mqtt_str(s: str) -> bytes:
    raw = s.encode("utf-8")
    return struct.pack("!H", len(raw)) + raw


def query_bambu_rtsp_url(
    ip: str,
    serial: str,
    access_code: str,
    *,
    port: int = 8883,
    timeout: float = 4.0,
) -> str | None:
    """Query read-only LAN MQTT pushall on port 8883 and return ipcam.rtsp_url (or None)."""
    if not serial or not access_code:
        return None
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    deadline = time.monotonic() + max(1.0, float(timeout))
    try:
        with socket.create_connection((ip, port), timeout=timeout) as raw:
            raw.settimeout(timeout)
            with ctx.wrap_socket(raw, server_hostname=ip) as tls:
                _verify_tls_peer_serial(tls, serial)
                vh = _mqtt_str("MQTT") + b"\x04\xc2\x00\x3c"
                pl = _mqtt_str(f"camchk-{serial[-6:]}") + _mqtt_str("bblp") + _mqtt_str(access_code)
                tls.sendall(b"\x10" + _mqtt_varlen(len(vh) + len(pl)) + vh + pl)
                connack = tls.recv(4)
                if len(connack) < 4 or connack[3] != 0:
                    return None
                sub_pl = struct.pack("!H", 1) + _mqtt_str(f"device/{serial}/report") + b"\x00"
                tls.sendall(b"\x82" + _mqtt_varlen(len(sub_pl)) + sub_pl)
                req_body = json.dumps({"pushing": {"sequence_id": "1", "command": "pushall"}}).encode("utf-8")
                pub_pl = _mqtt_str(f"device/{serial}/request") + req_body
                tls.sendall(b"\x30" + _mqtt_varlen(len(pub_pl)) + pub_pl)
                buf = bytearray()
                decoder = json.JSONDecoder()
                while time.monotonic() < deadline:
                    rem = max(0.2, deadline - time.monotonic())
                    tls.settimeout(rem)
                    chunk = tls.recv(65536)
                    if not chunk:
                        break
                    buf.extend(chunk)
                    search_from = 0
                    while True:
                        idx = buf.find(b'{"print":', search_from)
                        if idx < 0:
                            break
                        try:
                            text = buf[idx:].decode("utf-8", errors="ignore")
                            obj, _ = decoder.raw_decode(text)
                            if isinstance(obj, dict):
                                ipcam = (obj.get("print") or {}).get("ipcam")
                                if isinstance(ipcam, dict) and "rtsp_url" in ipcam:
                                    val = str(ipcam.get("rtsp_url") or "").strip()
                                    return val or "disable"
                        except ValueError:
                            break
                        search_from = idx + 9
                    if len(buf) > 512 * 1024:
                        del buf[:-65536]
    except (OSError, RuntimeError):
        return None
    return None


def local_host_in_subnet(subnet_cidr: str) -> bool:
    """Return True if this machine has a local route inside subnet_cidr (no packets sent)."""
    try:
        net = ipaddress.ip_network(subnet_cidr, strict=False)
        probe_ip = str(next(net.hosts()))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect((probe_ip, 9))
            local_ip = ipaddress.ip_address(s.getsockname()[0])
        return local_ip in net
    except (OSError, ValueError, StopIteration):
        return False


def discover_bambu_ips_by_serial(
    subnet_cidr: str,
    target_serials: set[str],
    *,
    port: int = 8883,
    connect_timeout: float = 1.5,
    max_workers: int = 128,
) -> dict[str, str]:
    """Locate Bambu printers on a LAN subnet by exact TLS certificate serial match."""
    if not target_serials:
        return {}
    net = ipaddress.ip_network(subnet_cidr, strict=False)
    if net.num_addresses > 1024:
        raise ValueError(f"Refusing to scan subnet larger than /22: {subnet_cidr}")
    hosts = [str(h) for h in net.hosts()]

    def _probe_port(host: str) -> str | None:
        try:
            with socket.create_connection((host, port), timeout=connect_timeout):
                return host
        except OSError:
            return None

    open_hosts: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as pool:
        for hit in pool.map(_probe_port, hosts):
            if hit:
                open_hosts.append(hit)

    found: dict[str, str] = {}
    for host in open_hosts:
        try:
            serials = read_bambu_cert_serials(host, port=port, timeout=5.0)
        except OSError:
            continue
        for serial in serials:
            if serial in target_serials:
                found[serial] = host
    return found


def check_tcp_port(ip: str, port: int, *, timeout: float = 3.0) -> tuple[bool, str]:
    """Check whether a TCP port accepts connections without sending credentials."""
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True, "open"
    except OSError as exc:
        return False, type(exc).__name__


def load_env_file(path: Path) -> dict[str, str]:
    """Load KEY=VALUE pairs from a 0600 env file without logging values."""
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k:
            out[k] = v
    return out


def load_printers_config(path: Path) -> dict[str, dict[str, str]]:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not data:
        raise ValueError("Config JSON must be a non-empty object mapping printer_id -> config.")
    printers: dict[str, dict[str, str]] = {}
    for pid, entry in data.items():
        if not isinstance(entry, dict):
            raise ValueError(f"Entry for '{pid}' must be an object.")
        url = str(entry.get("snapshot_url", "")).strip()
        ip = str(entry.get("ip", "")).strip()
        code = str(entry.get("access_code", "")).strip()
        proto = str(entry.get("protocol", "auto")).strip().lower()
        if proto not in ("auto", "rtsps", "tls6000", "url"):
            raise ValueError(f"Entry for '{pid}' has invalid protocol '{proto}'.")
        if url or proto == "url":
            if not url:
                raise ValueError(f"Entry for '{pid}' with protocol='url' requires 'snapshot_url'.")
            printers[str(pid).strip()] = {"protocol": "url", "snapshot_url": url}
        else:
            if not ip or not code:
                raise ValueError(f"Entry for '{pid}' requires non-empty 'ip' and 'access_code'.")
            item: dict[str, str] = {"protocol": proto, "ip": ip, "access_code": code}
            serial = str(entry.get("serial", "")).strip()
            subnet = str(entry.get("subnet", "")).strip()
            if serial:
                item["serial"] = serial
            if subnet:
                # Validate CIDR early
                ipaddress.ip_network(subnet, strict=False)
                item["subnet"] = subnet
            printers[str(pid).strip()] = item
    return printers


def build_tls6000_auth_packet(access_code: str, username: str = "bblp") -> bytes:
    """Build Bambu Lab's 80-byte local port-6000 TLS camera authentication packet."""
    user_b = username.encode("ascii")[:32].ljust(32, b"\x00")
    code_b = access_code.encode("ascii")[:32].ljust(32, b"\x00")
    return struct.pack("<IIII", 0x40, 0x3000, 0, 0) + user_b + code_b


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < n:
        part = sock.recv(n - len(chunks))
        if not part:
            raise RuntimeError(f"Connection closed after {len(chunks)}/{n} bytes.")
        chunks.extend(part)
    return bytes(chunks)


def read_tls6000_jpeg_frame(sock: socket.socket) -> bytes:
    """Read one framed JPEG image from an authenticated Bambu port-6000 TLS socket."""
    header = _recv_exact(sock, 16)
    payload_len = struct.unpack("<I", header[:4])[0]
    if payload_len <= 0 or payload_len > MAX_FRAME_BYTES:
        raise RuntimeError(f"Invalid port-6000 frame size: {payload_len} bytes.")
    payload = _recv_exact(sock, payload_len)
    if not payload.startswith(JPEG_MAGIC):
        raise RuntimeError(f"Port-6000 frame is not a JPEG ({len(payload)} bytes).")
    return payload


def grab_frame_tls6000(
    ip: str,
    access_code: str,
    *,
    port: int = 6000,
    timeout: int = 12,
    expected_serial: str = "",
) -> bytes:
    """Capture one JPEG snapshot directly over Bambu LAN TLS port 6000 (pure stdlib)."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    raw_sock = socket.create_connection((ip, port), timeout=timeout)
    try:
        raw_sock.settimeout(timeout)
        with ctx.wrap_socket(raw_sock, server_hostname=ip) as tls_sock:
            _verify_tls_peer_serial(tls_sock, expected_serial)
            tls_sock.sendall(build_tls6000_auth_packet(access_code))
            return read_tls6000_jpeg_frame(tls_sock)
    finally:
        try:
            raw_sock.close()
        except OSError:
            pass


def grab_frame_rtsps(
    ip: str,
    access_code: str,
    *,
    ffmpeg_bin: str = "ffmpeg",
    timeout: int = 35,
    port: int = 322,
) -> bytes:
    """Capture one JPEG snapshot via ffmpeg from Bambu RTSPS port 322."""
    # An empty TCP probe can wedge the printer's camera server.
    resolved_ffmpeg = resolve_ffmpeg_binary(ffmpeg_bin)
    rtsp_url = f"rtsps://bblp:{urllib.parse.quote(access_code, safe='')}@{ip}:{port}/streaming/live/1"
    io_timeout_us = str(max(2, int(timeout)) * 1_000_000)
    cmd = [
        resolved_ffmpeg,
        "-nostdin",
        "-loglevel",
        "error",
        "-rtsp_transport",
        "tcp",
        "-allowed_media_types",
        "video",
        "-fflags",
        "nobuffer",
        "-probesize",
        "65536",
        "-analyzeduration",
        "1000000",
        "-timeout",
        io_timeout_us,
        "-i",
        rtsp_url,
        "-frames:v",
        "1",
        "-q:v",
        "4",
        "-vf",
        "scale='min(960,iw)':-2",
        "-strict",
        "unofficial",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "pipe:1",
    ]
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        raw_err = proc.stderr.decode("utf-8", errors="replace").strip()
        err_msg = _redact_secret(raw_err, access_code)
        raise RuntimeError(f"ffmpeg exited {proc.returncode}: {err_msg or 'no stderr'}")
    if not proc.stdout.startswith(JPEG_MAGIC):
        raise RuntimeError(f"ffmpeg output is not a valid JPEG ({len(proc.stdout)} bytes).")
    return proc.stdout


def grab_frame_http_url(
    snapshot_url: str,
    *,
    timeout: int = 12,
    ssl_context: ssl.SSLContext | None = None,
) -> bytes:
    """Fetch a single JPEG/PNG frame from a local webcam/phone HTTP snapshot URL."""
    req = urllib.request.Request(snapshot_url, method="GET")
    ctx = ssl_context if ssl_context is not None else build_https_ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        data = resp.read(MAX_FRAME_BYTES + 1)
    if len(data) > MAX_FRAME_BYTES:
        raise RuntimeError(f"HTTP snapshot exceeded {MAX_FRAME_BYTES // (1024 * 1024)} MB limit.")
    if not (data.startswith(JPEG_MAGIC) or data.startswith(b"\x89PNG\r\n\x1a\n")):
        raise RuntimeError("HTTP snapshot is neither JPEG nor PNG.")
    return data


def grab_frame_jpeg(
    ip: str,
    access_code: str,
    *,
    protocol: str = "auto",
    ffmpeg_bin: str = "ffmpeg",
    timeout: int = 20,
    expected_serial: str = "",
) -> bytes:
    """Capture one JPEG frame using the selected protocol (with auto fallback rtsps -> tls6000)."""
    if protocol == "tls6000":
        return grab_frame_tls6000(
            ip, access_code, timeout=min(timeout, 15), expected_serial=expected_serial
        )
    if protocol == "rtsps":
        return grab_frame_rtsps(ip, access_code, ffmpeg_bin=ffmpeg_bin, timeout=timeout)
    # auto: try official X2D RTSPS (port 322) first, then pure-stdlib TLS port 6000
    errors: list[str] = []
    try:
        return grab_frame_rtsps(ip, access_code, ffmpeg_bin=ffmpeg_bin, timeout=timeout)
    except Exception as exc:
        errors.append(f"rtsps: {exc}")
    try:
        return grab_frame_tls6000(
            ip, access_code, timeout=min(timeout, 12), expected_serial=expected_serial
        )
    except Exception as exc:
        errors.append(f"tls6000: {exc}")
    raise RuntimeError("; ".join(errors))


def push_snapshot(
    base_url: str,
    printer_id: str,
    image_bytes: bytes,
    token: str,
    *,
    proxy_key: str = "",
    timeout: int = 15,
    ssl_context: ssl.SSLContext | None = None,
) -> dict[str, Any]:
    endpoint = f"{base_url.rstrip('/')}/api/admin/printers/{urllib.parse.quote(printer_id, safe='')}/snapshot"
    content_type = "image/png" if image_bytes.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
    headers = {
        "Content-Type": content_type,
        "X-Snapshot-Token": token,
    }
    if proxy_key:
        headers["X-Mu-Machines-Key"] = proxy_key
    req = urllib.request.Request(
        endpoint,
        data=image_bytes,
        method="POST",
        headers=headers,
    )
    ctx = ssl_context if ssl_context is not None else build_https_ssl_context()
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}: {raw}")
        return json.loads(raw) if raw else {"ok": True}


def resolve_sslip_direct_ip(host: str) -> str | None:
    """Decode a-b-c-d.sslip.io directly to IPv4 so slow/blocked UDP DNS cannot stall uploads."""
    m = SSLIP_HOST_RE.match((host or "").strip())
    if not m:
        return None
    octets = [int(g) for g in m.groups()]
    if any(o < 0 or o > 255 for o in octets):
        return None
    return ".".join(str(o) for o in octets)


class KeepAliveSnapshotClient:
    """Persistent direct HTTP/HTTPS snapshot uploader with keep-alive and proxy fallback.

    Direct keep-alive bypasses macOS system proxies (e.g. a distant VPN node) and avoids
    per-frame TLS handshakes and sslip.io DNS stalls while keeping full TLS certificate
    and hostname verification intact. Falls back once to urllib (system proxy) if direct fails.
    """

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        proxy_key: str = "",
        timeout: int = 20,
        ssl_context: ssl.SSLContext | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        self.proxy_key = proxy_key
        self.timeout = max(5, int(timeout))
        self.ssl_context = ssl_context if ssl_context is not None else build_https_ssl_context()
        parsed = urllib.parse.urlparse(self.base_url)
        self.scheme = (parsed.scheme or "https").lower()
        self.host = parsed.hostname or ""
        self.port = parsed.port or (443 if self.scheme == "https" else 80)
        self.base_path = parsed.path.rstrip("/")
        self.host_header = parsed.netloc
        self.connect_host = resolve_sslip_direct_ip(self.host) or self.host
        self._conn: http.client.HTTPConnection | None = None
        self._lock = threading.Lock()

    def close(self) -> None:
        with self._lock:
            self._close_unlocked()

    def _close_unlocked(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
            self._conn = None

    def _ensure_conn_unlocked(self) -> http.client.HTTPConnection:
        if self._conn is not None and self._conn.sock is not None:
            return self._conn
        self._close_unlocked()
        if self.scheme == "https":
            raw = socket.create_connection((self.connect_host, self.port), timeout=self.timeout)
            try:
                raw.settimeout(self.timeout)
                tls = self.ssl_context.wrap_socket(raw, server_hostname=self.host)
            except Exception:
                try:
                    raw.close()
                except OSError:
                    pass
                raise
            conn: http.client.HTTPConnection = http.client.HTTPSConnection(
                self.host, self.port, timeout=self.timeout, context=self.ssl_context
            )
            conn.sock = tls
        else:
            conn = http.client.HTTPConnection(self.connect_host, self.port, timeout=self.timeout)
            conn.connect()
        self._conn = conn
        return conn

    def _post_direct_once_unlocked(self, printer_id: str, image_bytes: bytes) -> dict[str, Any]:
        conn = self._ensure_conn_unlocked()
        path = f"{self.base_path}/api/admin/printers/{urllib.parse.quote(printer_id, safe='')}/snapshot"
        content_type = "image/png" if image_bytes.startswith(b"\x89PNG\r\n\x1a\n") else "image/jpeg"
        headers = {
            "Host": self.host_header,
            "Content-Type": content_type,
            "Content-Length": str(len(image_bytes)),
            "X-Snapshot-Token": self.token,
            "Connection": "keep-alive",
        }
        if self.proxy_key:
            headers["X-Mu-Machines-Key"] = self.proxy_key
        conn.request("POST", path, body=image_bytes, headers=headers)
        resp = conn.getresponse()
        raw = resp.read().decode("utf-8", errors="replace")
        if resp.will_close:
            self._close_unlocked()
        if resp.status != 200:
            raise RuntimeError(f"HTTP {resp.status}: {raw}")
        return json.loads(raw) if raw else {"ok": True}

    def post(self, printer_id: str, image_bytes: bytes) -> dict[str, Any]:
        with self._lock:
            had_existing = self._conn is not None and self._conn.sock is not None
            try:
                return self._post_direct_once_unlocked(printer_id, image_bytes)
            except (http.client.HTTPException, OSError) as first_exc:
                self._close_unlocked()
                if had_existing:
                    # Stale keep-alive socket; retry once on a fresh direct connection.
                    try:
                        return self._post_direct_once_unlocked(printer_id, image_bytes)
                    except Exception:
                        self._close_unlocked()
                # Final fallback: honor system proxy via urllib if direct path is unavailable.
                try:
                    return push_snapshot(
                        self.base_url,
                        printer_id,
                        image_bytes,
                        self.token,
                        proxy_key=self.proxy_key,
                        timeout=self.timeout,
                        ssl_context=self.ssl_context,
                    )
                except Exception:
                    raise first_exc


def refresh_drifted_ips(
    printers: dict[str, dict[str, str]],
    *,
    default_subnet: str = "",
    last_scan_by_subnet: dict[str, float] | None = None,
    cooldown_sec: float = REDISCOVERY_COOLDOWN_SEC,
) -> dict[str, str]:
    """Verify configured Bambu IPs against port-8883 TLS cert serials and relocate drifted DHCP IPs."""
    missing_by_subnet: dict[str, list[tuple[str, str]]] = {}
    for pid, cfg in printers.items():
        if cfg.get("protocol") == "url":
            continue
        serial = cfg.get("serial", "").strip()
        subnet = cfg.get("subnet", "").strip() or default_subnet.strip()
        if not serial or not subnet:
            continue
        ip = cfg["ip"]
        try:
            seen = read_bambu_cert_serials(ip, port=8883, timeout=5.0)
            if serial in seen:
                continue
        except OSError:
            pass
        missing_by_subnet.setdefault(subnet, []).append((pid, serial))

    updated: dict[str, str] = {}
    now = time.monotonic()
    for subnet, items in missing_by_subnet.items():
        if not local_host_in_subnet(subnet):
            LOG.debug("Skipping %s scan: this Mac is not on that LAN subnet", subnet)
            continue
        if last_scan_by_subnet is not None:
            prev = last_scan_by_subnet.get(subnet, -cooldown_sec)
            if (now - prev) < cooldown_sec:
                continue
            last_scan_by_subnet[subnet] = now
        target_serials = {serial for _, serial in items}
        found = discover_bambu_ips_by_serial(subnet, target_serials)
        for pid, serial in items:
            new_ip = found.get(serial)
            if new_ip and new_ip != printers[pid]["ip"]:
                old_ip = printers[pid]["ip"]
                printers[pid]["ip"] = new_ip
                updated[pid] = new_ip
                LOG.info("Relocated %s (%s): %s -> %s", pid, serial, old_ip, new_ip)
    return updated


def check_readiness(
    printers: dict[str, dict[str, str]],
    *,
    base_url: str,
    proxy_key: str = "",
    default_subnet: str = "",
    ffmpeg_bin: str = "ffmpeg",
    http_timeout: int = 12,
    ssl_context: ssl.SSLContext | None = None,
) -> int:
    """Run read-only preflight check across VPS endpoint, ffmpeg, printer serials, and camera ports."""
    ctx = ssl_context if ssl_context is not None else build_https_ssl_context()
    resolved_ffmpeg = resolve_ffmpeg_binary(ffmpeg_bin)
    ffmpeg_ok = bool(shutil.which(resolved_ffmpeg) or (os.path.isfile(resolved_ffmpeg) and os.access(resolved_ffmpeg, os.X_OK)))
    LOG.info("ffmpeg: %s (%s)", resolved_ffmpeg, "OK" if ffmpeg_ok else "MISSING")

    state_url = f"{base_url.rstrip('/')}/api/state"
    headers = {"X-Mu-Machines-Key": proxy_key} if proxy_key else {}
    vps_ok = False
    try:
        req = urllib.request.Request(state_url, method="GET", headers=headers)
        with urllib.request.urlopen(req, timeout=http_timeout, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
        vps_ok = resp.status == 200 and isinstance(payload.get("printers"), list)
        LOG.info("VPS %s: HTTP %d (%d printers)", state_url, resp.status, len(payload.get("printers", [])))
    except Exception as exc:
        LOG.error("VPS %s: FAILED (%s)", state_url, exc)

    refresh_drifted_ips(printers, default_subnet=default_subnet)

    all_ready = vps_ok and ffmpeg_ok
    for pid, cfg in printers.items():
        proto = cfg.get("protocol", "auto")
        if proto == "url":
            parsed_u = urllib.parse.urlsplit(str(cfg["snapshot_url"]))
            safe_target = f"{parsed_u.scheme}://{parsed_u.hostname or '?'}{f':{parsed_u.port}' if parsed_u.port else ''}{parsed_u.path}"
            LOG.info("  %s: protocol=url target=%s", pid, safe_target)
            continue
        ip = cfg["ip"]
        serial = cfg.get("serial", "")
        cert_status = "unverified"
        serial_verified = False
        if serial:
            try:
                seen = read_bambu_cert_serials(ip, port=8883, timeout=2.0)
                if serial in seen:
                    serial_verified = True
                    cert_status = f"serial OK ({serial})"
                else:
                    cert_status = f"SERIAL MISMATCH (expected {serial}, got {sorted(seen)})"
                    all_ready = False
            except OSError as exc:
                cert_status = f"port 8883 unreachable ({type(exc).__name__})"
                all_ready = False
        port = 6000 if proto == "tls6000" else 322
        if port == 322:
            mqtt_rtsp = (
                query_bambu_rtsp_url(ip, serial, cfg.get("access_code", ""), timeout=4.0)
                if serial_verified else None
            )
            if mqtt_rtsp and mqtt_rtsp.lower().startswith("rtsps://"):
                LOG.info("  %s (%s): %s | LAN Liveview enabled", pid, ip, cert_status)
            else:
                all_ready = False
                LOG.warning("  %s (%s): %s | LAN Liveview disabled or unverified", pid, ip, cert_status)
        else:
            cam_ok, cam_reason = check_tcp_port(ip, port, timeout=2.5)
            if cam_ok:
                LOG.info("  %s (%s): %s | port %d OPEN (READY)", pid, ip, cert_status, port)
            else:
                all_ready = False
                LOG.warning("  %s (%s): %s | port %d CLOSED (%s)", pid, ip, cert_status, port, cam_reason)
    return 0 if all_ready else 1


def run_once(
    printers: dict[str, dict[str, str]],
    *,
    base_url: str,
    token: str,
    proxy_key: str = "",
    protocol_override: str = "",
    ffmpeg_bin: str = "ffmpeg",
    ffmpeg_timeout: int = 20,
    http_timeout: int = 15,
    ssl_context: ssl.SSLContext | None = None,
    default_subnet: str = "",
    last_scan_by_subnet: dict[str, float] | None = None,
) -> tuple[int, int]:
    ctx = ssl_context if ssl_context is not None else build_https_ssl_context()
    rediscover_lock = threading.Lock()

    def _process_one(item: tuple[str, dict[str, str]]) -> bool:
        pid, cfg = item
        try:
            proto = protocol_override or cfg.get("protocol", "auto")
            if proto == "url":
                img = grab_frame_http_url(cfg["snapshot_url"], timeout=http_timeout, ssl_context=ctx)
            else:
                expected_serial = cfg.get("serial", "").strip()
                if expected_serial:
                    try:
                        seen = read_bambu_cert_serials(cfg["ip"], port=8883, timeout=3.0)
                    except OSError:
                        seen = set()
                    if expected_serial not in seen:
                        with rediscover_lock:
                            try:
                                seen_again = read_bambu_cert_serials(cfg["ip"], port=8883, timeout=2.0)
                            except OSError:
                                seen_again = set()
                            if expected_serial not in seen_again:
                                relocated = refresh_drifted_ips(
                                    printers,
                                    default_subnet=default_subnet,
                                    last_scan_by_subnet=last_scan_by_subnet,
                                )
                                if pid not in relocated:
                                    raise RuntimeError(
                                        f"cached IP {cfg['ip']} did not verify serial {expected_serial} (printer offline or off venue LAN)"
                                    )
                if proto in ("rtsps", "auto"):
                    mqtt_rtsp = query_bambu_rtsp_url(cfg["ip"], expected_serial, cfg["access_code"], timeout=4.0)
                    if not mqtt_rtsp or not mqtt_rtsp.lower().startswith("rtsps://"):
                        if proto == "rtsps":
                            raise RuntimeError("LAN Liveview disabled or unverified.")
                        proto = "tls6000"
                img = grab_frame_jpeg(
                    cfg["ip"],
                    cfg["access_code"],
                    protocol=proto,
                    ffmpeg_bin=ffmpeg_bin,
                    timeout=ffmpeg_timeout,
                    expected_serial=expected_serial,
                )
            res = push_snapshot(
                base_url,
                pid,
                img,
                token,
                proxy_key=proxy_key,
                timeout=http_timeout,
                ssl_context=ctx,
            )
            LOG.info(
                "Pushed %s (%d bytes) -> updated_at=%s",
                pid,
                len(img),
                res.get("updated_at", "?"),
            )
            return True
        except (subprocess.TimeoutExpired, urllib.error.URLError, Exception) as exc:
            raw_url = str(cfg.get("snapshot_url") or "")
            if raw_url:
                parsed_u = urllib.parse.urlsplit(raw_url)
                target = f"{parsed_u.scheme}://{parsed_u.hostname or '?'}{f':{parsed_u.port}' if parsed_u.port else ''}{parsed_u.path}"
            else:
                target = cfg.get("ip") or "?"
            LOG.warning("Failed %s (%s): %s", pid, target, _redact_secret(str(exc), cfg.get("access_code", "")))
            return False

    items = list(printers.items())
    if len(items) <= 1:
        results = [_process_one(it) for it in items]
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(items))) as pool:
            results = list(pool.map(_process_one, items))
    ok_count = sum(1 for r in results if r)
    fail_count = len(results) - ok_count
    return ok_count, fail_count


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Grab periodic Bambu LAN camera snapshots (RTSPS / TLS6000) and push to musz-print-station."
    )
    p.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_FILE,
        help=f"Path to printers JSON file, mode 0600 (default: {DEFAULT_CONFIG_FILE}).",
    )
    p.add_argument(
        "--env-file",
        type=Path,
        default=DEFAULT_ENV_FILE,
        help="Optional 0600 env file containing MUSZ_PRINT_PROXY_KEY and MUSZ_SNAPSHOT_TOKEN.",
    )
    p.add_argument(
        "--url",
        default="",
        help=f"Base station URL (default: {DEFAULT_STATION_URL}).",
    )
    p.add_argument("--token", default="", help="X-Snapshot-Token (prefer env var or --env-file).")
    p.add_argument("--proxy-key", default="", help="X-Mu-Machines-Key (prefer env var or --env-file).")
    p.add_argument("--ca-file", default="", help=f"Optional CA bundle path (default: {SYSTEM_CA_FILE} if present).")
    p.add_argument(
        "--discover-subnet",
        default="",
        help="Optional CIDR subnet (e.g. 192.168.1.0/24) for serial-verified DHCP IP relocation.",
    )
    p.add_argument(
        "--protocol",
        choices=("auto", "rtsps", "tls6000"),
        default="",
        help="Override capture protocol for Bambu printers (default: per-printer or auto).",
    )
    p.add_argument("--interval", type=int, default=60, help="Seconds between snapshot cycles (default: 60).")
    p.add_argument("--once", action="store_true", help="Run a single capture-and-push cycle and exit.")
    p.add_argument("--check", action="store_true", help="Run read-only readiness check (VPS, serials, camera ports) and exit.")
    p.add_argument("--ffmpeg", default="ffmpeg", help="Path to ffmpeg binary (default: auto-resolved ffmpeg).")
    p.add_argument("--ffmpeg-timeout", type=int, default=30, help="Per-camera connect/first-frame timeout in seconds (default: 30).")
    p.add_argument("--http-timeout", type=int, default=20, help="HTTP POST timeout in seconds (default: 20).")
    return p.parse_args(argv)


def extract_next_jpeg(buf: bytearray) -> bytes | None:
    """Extract the next complete JPEG frame from a raw MJPEG byte stream buffer."""
    soi = buf.find(JPEG_MAGIC)
    if soi < 0:
        if len(buf) > 2:
            del buf[:-2]
        return None
    if soi > 0:
        del buf[:soi]

    n = len(buf)
    if n < 4:
        return None
    i = 2
    while i + 1 < n:
        if buf[i] != 0xFF:
            # Resync on corrupt data
            del buf[:2]
            return extract_next_jpeg(buf)
        while i < n and buf[i] == 0xFF:
            i += 1
        if i >= n:
            return None
        marker = buf[i]
        i += 1
        if marker == 0xD9:  # EOI
            frame = bytes(buf[:i])
            del buf[:i]
            return frame
        if marker == 0x00 or marker == 0x01 or (0xD0 <= marker <= 0xD7):
            continue
        if marker == 0xDA:  # SOS -> scan entropy-coded data until EOI (0xFF 0xD9)
            if i + 2 > n:
                return None
            seg_len = (buf[i] << 8) | buf[i + 1]
            if seg_len < 2 or i + seg_len > n:
                return None
            i += seg_len
            while True:
                eoi = buf.find(JPEG_EOI, i)
                if eoi < 0:
                    if n > MAX_FRAME_BYTES:
                        del buf[:2]
                    return None
                frame = bytes(buf[: eoi + 2])
                del buf[: eoi + 2]
                return frame
        # Standard length-prefixed marker segment
        if i + 2 > n:
            return None
        seg_len = (buf[i] << 8) | buf[i + 1]
        if seg_len < 2:
            del buf[:2]
            return extract_next_jpeg(buf)
        if i + seg_len > n:
            return None
        i += seg_len
    if len(buf) > MAX_FRAME_BYTES:
        del buf[:2]
    return None


def _terminate_proc_gracefully(proc: subprocess.Popen[bytes]) -> None:
    """Send SIGTERM first so ffmpeg issues RTSP TEARDOWN before falling back to SIGKILL."""
    if proc.poll() is not None:
        return
    try:
        proc.terminate()
    except OSError:
        return
    try:
        proc.wait(timeout=3.0)
        return
    except subprocess.TimeoutExpired:
        pass
    try:
        proc.kill()
        proc.wait(timeout=2.0)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _stream_rtsps_printer_worker(
    pid: str,
    printers: dict[str, dict[str, str]],
    *,
    stop_event: threading.Event,
    rediscover_lock: threading.Lock,
    last_scan_by_subnet: dict[str, float],
    base_url: str,
    token: str,
    proxy_key: str,
    interval: int,
    ffmpeg_bin: str,
    ffmpeg_timeout: int,
    http_timeout: int,
    ssl_context: ssl.SSLContext,
    default_subnet: str,
    start_delay: float = 0.0,
    max_session_sec: int = 480,
) -> None:
    """Maintain one persistent RTSPS ffmpeg reader + decoupled keep-alive uploader per printer.

    Proactively rotates each RTSPS session via ffmpeg `-t <max_session_sec>` (default 8 min)
    so ffmpeg sends a clean RTSP TEARDOWN + TLS close_notify well before Bambu X2D's ~19 min
    server-side abort, and avoids raw non-TLS TCP pokes on port 322 that can wedge LIVE555.
    """
    backoff_steps = (20.0, 45.0, 90.0, 120.0)
    fail_streak = 0
    resolved_ffmpeg = resolve_ffmpeg_binary(ffmpeg_bin)

    client = KeepAliveSnapshotClient(
        base_url,
        token,
        proxy_key=proxy_key,
        timeout=http_timeout,
        ssl_context=ssl_context,
    )
    upload_lock = threading.Lock()
    upload_cv = threading.Condition(upload_lock)
    upload_slot: dict[str, Any] = {"frame": None, "code": "", "done": False}

    def _upload_loop() -> None:
        try:
            while True:
                with upload_cv:
                    while upload_slot["frame"] is None and not upload_slot["done"] and not stop_event.is_set():
                        upload_cv.wait(timeout=1.0)
                    if upload_slot["frame"] is None:
                        if upload_slot["done"] or stop_event.is_set():
                            return
                        continue
                    frame_bytes: bytes = upload_slot["frame"]
                    redact_code: str = upload_slot["code"]
                    upload_slot["frame"] = None
                try:
                    res = client.post(pid, frame_bytes)
                    LOG.info(
                        "Pushed %s (%d bytes) -> updated_at=%s",
                        pid,
                        len(frame_bytes),
                        res.get("updated_at", "?"),
                    )
                except Exception as exc:
                    LOG.warning(
                        "Upload failed %s: %s",
                        pid,
                        _redact_secret(str(exc), redact_code),
                    )
        finally:
            client.close()

    uploader = threading.Thread(target=_upload_loop, name=f"up-{pid}", daemon=True)
    uploader.start()

    try:
        if start_delay > 0 and stop_event.wait(start_delay):
            return

        while not stop_event.is_set():
            cfg = printers[pid]
            ip = cfg["ip"]
            code = cfg["access_code"]
            expected_serial = cfg.get("serial", "").strip()

            # Verify hardware serial on cached IP before connecting; relocate if DHCP moved
            if expected_serial:
                try:
                    seen = read_bambu_cert_serials(ip, port=8883, timeout=8.0)
                except OSError:
                    seen = set()
                if expected_serial not in seen:
                    with rediscover_lock:
                        try:
                            seen_again = read_bambu_cert_serials(cfg["ip"], port=8883, timeout=8.0)
                        except OSError:
                            seen_again = set()
                        if expected_serial not in seen_again:
                            relocated = refresh_drifted_ips(
                                printers,
                                default_subnet=default_subnet,
                                last_scan_by_subnet=last_scan_by_subnet,
                            )
                            if pid not in relocated:
                                wait_s = backoff_steps[min(fail_streak, len(backoff_steps) - 1)]
                                fail_streak += 1
                                LOG.warning(
                                    "Stream %s (%s): serial %s unreachable (retry in %.0fs)",
                                    pid,
                                    ip,
                                    expected_serial,
                                    wait_s,
                                )
                                stop_event.wait(wait_s)
                                continue
                    ip = printers[pid]["ip"]

            # Open port 322 only after LAN MQTT confirms RTSPS is enabled.
            mqtt_rtsp: str | None = None
            if expected_serial:
                mqtt_rtsp = query_bambu_rtsp_url(ip, expected_serial, code, timeout=4.0)
                if mqtt_rtsp is not None and mqtt_rtsp.lower() == "disable":
                    LOG.warning(
                        "Stream %s (%s): LAN Only Liveview is OFF (rtsp_url=disable); "
                        "toggle Settings > LAN Only > LAN Only Liveview ON on printer screen (rechecking in 30s)",
                        pid,
                        ip,
                    )
                    fail_streak = 0
                    stop_event.wait(30.0)
                    continue

            if not mqtt_rtsp or not mqtt_rtsp.lower().startswith("rtsps://"):
                wait_s = backoff_steps[min(fail_streak, len(backoff_steps) - 1)]
                fail_streak += 1
                LOG.warning("Stream %s (%s): LAN Liveview unverified (retry in %.0fs)", pid, ip, wait_s)
                stop_event.wait(wait_s)
                continue

            # Do NOT poke port 322 with a raw non-TLS TCP connect before ffmpeg:
            # an abrupt empty TCP connection can wedge Bambu X2D's embedded TLS/RTSP accept loop.
            planned_sec = max(60, int(max_session_sec))
            rtsp_url = f"rtsps://bblp:{urllib.parse.quote(code, safe='')}@{ip}:322/streaming/live/1"
            io_timeout_us = str(max(20, int(ffmpeg_timeout)) * 1_000_000)
            cmd = [
                resolved_ffmpeg,
                "-nostdin",
                "-loglevel",
                "error",
                "-rtsp_transport",
                "tcp",
                "-allowed_media_types",
                "video",
                "-fflags",
                "nobuffer",
                "-probesize",
                "65536",
                "-analyzeduration",
                "1000000",
                "-timeout",
                io_timeout_us,
                "-i",
                rtsp_url,
                "-t",
                str(planned_sec),
                "-vf",
                f"select='eq(n,0)+isnan(prev_selected_t)+gte(t-prev_selected_t,{interval})',scale='min(960,iw)':-2",
                "-fps_mode",
                "passthrough",
                "-flush_packets",
                "1",
                "-q:v",
                "4",
                "-strict",
                "unofficial",
                "-f",
                "image2pipe",
                "-vcodec",
                "mjpeg",
                "pipe:1",
            ]
            LOG.info(
                "Stream %s (%s): opening persistent RTSPS feed (every %ds, rotate %ds)",
                pid,
                ip,
                interval,
                planned_sec,
            )
            session_started = time.monotonic()
            proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=0,
            )
            assert proc.stdout is not None and proc.stderr is not None
            sel = selectors.DefaultSelector()
            sel.register(proc.stdout, selectors.EVENT_READ)
            buf = bytearray()
            got_first_frame = False
            last_frame_at = time.monotonic()
            first_frame_limit = max(60.0, float(ffmpeg_timeout))
            stall_limit = max(60.0, float(interval) * 3.0 + 15.0)
            exit_reason = "eof"

            try:
                while not stop_event.is_set():
                    events = sel.select(timeout=1.0)
                    now = time.monotonic()
                    if events:
                        chunk = os.read(proc.stdout.fileno(), 65536)
                        if not chunk:
                            exit_reason = "stream closed"
                            break
                        buf.extend(chunk)
                        latest_frame: bytes | None = None
                        while True:
                            frame = extract_next_jpeg(buf)
                            if frame is None:
                                break
                            latest_frame = frame
                        if latest_frame is not None:
                            got_first_frame = True
                            last_frame_at = time.monotonic()
                            if last_frame_at - session_started >= min(60.0, planned_sec * 0.5):
                                fail_streak = 0
                            # Hand off to async uploader; overwrite any unuploaded older frame so pipe never stalls.
                            with upload_cv:
                                upload_slot["frame"] = latest_frame
                                upload_slot["code"] = code
                                upload_cv.notify()
                    else:
                        if proc.poll() is not None:
                            exit_reason = f"ffmpeg exited {proc.returncode}"
                            break
                        idle = now - last_frame_at
                        limit = stall_limit if got_first_frame else first_frame_limit
                        if idle >= limit:
                            exit_reason = (
                                f"no frames for {idle:.0f}s"
                                if got_first_frame
                                else f"no first frame within {idle:.0f}s (check LAN Only Liveview on printer)"
                            )
                            break
            finally:
                sel.close()
                if exit_reason == "stream closed" and proc.poll() is None:
                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        pass
                _terminate_proc_gracefully(proc)
                try:
                    raw_err = proc.stderr.read().decode("utf-8", errors="replace").strip()
                except OSError:
                    raw_err = ""
                try:
                    proc.stdout.close()
                    proc.stderr.close()
                except OSError:
                    pass

            if stop_event.is_set():
                break

            # Clean planned rotation (`-t planned_sec` -> ffmpeg exited 0 with RTSP TEARDOWN).
            # Require at least 80% of planned_sec elapsed so premature Wi-Fi/server EOFs
            # do not reset fail_streak and hammer port 322 every 10s.
            session_elapsed = time.monotonic() - session_started
            if (
                got_first_frame
                and proc.returncode == 0
                and exit_reason in ("stream closed", "ffmpeg exited 0", "eof")
                and session_elapsed >= planned_sec * 0.8
            ):
                fail_streak = 0
                LOG.info(
                    "Stream %s (%s): planned %ds RTSPS rotation complete (%.0fs); reopening in 10s",
                    pid,
                    ip,
                    planned_sec,
                    session_elapsed,
                )
                stop_event.wait(10.0)
                continue

            wait_s = backoff_steps[min(fail_streak, len(backoff_steps) - 1)]
            fail_streak += 1
            err_note = f" | {_redact_secret(raw_err, code)}" if raw_err else ""
            wedge_hint = (
                " [port 322 wedged; toggle LAN Only Liveview OFF 3s then ON on touchscreen]"
                if (mqtt_rtsp and mqtt_rtsp.lower().startswith("rtsps://") and "timed out" in raw_err.lower())
                else ""
            )
            LOG.warning(
                "Stream %s (%s) stopped after %.0fs (%s%s)%s; reconnecting in %.0fs",
                pid,
                ip,
                session_elapsed,
                exit_reason,
                err_note,
                wedge_hint,
                wait_s,
            )
            stop_event.wait(wait_s)
    finally:
        with upload_cv:
            upload_slot["done"] = True
            upload_cv.notify_all()
        uploader.join(timeout=5.0)


def _poll_printer_worker(
    pid: str,
    printers: dict[str, dict[str, str]],
    *,
    stop_event: threading.Event,
    rediscover_lock: threading.Lock,
    last_scan_by_subnet: dict[str, float],
    base_url: str,
    token: str,
    proxy_key: str,
    protocol_override: str,
    interval: int,
    ffmpeg_bin: str,
    ffmpeg_timeout: int,
    http_timeout: int,
    ssl_context: ssl.SSLContext,
    default_subnet: str,
) -> None:
    """Periodic polling loop for non-RTSPS printers (url / tls6000)."""
    while not stop_event.is_set():
        t0 = time.monotonic()
        with rediscover_lock:
            single = {pid: printers[pid]}
        ok, fail = run_once(
            single,
            base_url=base_url,
            token=token,
            proxy_key=proxy_key,
            protocol_override=protocol_override,
            ffmpeg_bin=ffmpeg_bin,
            ffmpeg_timeout=ffmpeg_timeout,
            http_timeout=http_timeout,
            ssl_context=ssl_context,
            default_subnet=default_subnet,
            last_scan_by_subnet=last_scan_by_subnet,
        )
        elapsed = time.monotonic() - t0
        sleep_s = max(60.0, float(interval)) if (ok == 0 and fail > 0) else max(2.0, interval - elapsed)
        stop_event.wait(sleep_s)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)
    file_env = load_env_file(args.env_file) if args.env_file else {}

    base_url = (
        args.url
        or os.environ.get("MUSZ_STATION_URL")
        or file_env.get("MUSZ_STATION_URL")
        or DEFAULT_STATION_URL
    ).strip()
    token = (
        args.token
        or os.environ.get("MUSZ_SNAPSHOT_TOKEN")
        or file_env.get("MUSZ_SNAPSHOT_TOKEN")
        or ""
    ).strip()
    proxy_key_raw = (
        args.proxy_key
        or os.environ.get("MUSZ_PRINT_PROXY_KEY")
        or file_env.get("MUSZ_PRINT_PROXY_KEY")
        or ""
    ).strip()
    proxy_key = next((k.strip() for k in proxy_key_raw.split(",") if k.strip()), "")
    ssl_ctx = build_https_ssl_context(args.ca_file)
    resolved_ffmpeg = resolve_ffmpeg_binary(args.ffmpeg)

    if not token and not args.check:
        LOG.error("Missing snapshot token. Set MUSZ_SNAPSHOT_TOKEN or populate %s.", args.env_file)
        return 2

    try:
        printers = load_printers_config(args.config)
    except Exception as exc:
        LOG.error("Failed to load config %s: %s", args.config, exc)
        return 2

    if args.check:
        return check_readiness(
            printers,
            base_url=base_url,
            proxy_key=proxy_key,
            default_subnet=args.discover_subnet,
            ffmpeg_bin=resolved_ffmpeg,
            http_timeout=args.http_timeout,
            ssl_context=ssl_ctx,
        )

    stop_event = threading.Event()

    def _stop(_signum: int, _frame: Any) -> None:
        stop_event.set()
        LOG.info("Shutdown signal received.")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    if args.once:
        last_scan: dict[str, float] = {}
        ok, fail = run_once(
            printers,
            base_url=base_url,
            token=token,
            proxy_key=proxy_key,
            protocol_override=args.protocol,
            ffmpeg_bin=resolved_ffmpeg,
            ffmpeg_timeout=args.ffmpeg_timeout,
            http_timeout=args.http_timeout,
            ssl_context=ssl_ctx,
            default_subnet=args.discover_subnet,
            last_scan_by_subnet=last_scan,
        )
        return 0 if ok > 0 and fail == 0 else 1

    interval = max(10, args.interval)
    last_scan_map: dict[str, float] = {}
    rediscover_lock = threading.Lock()
    LOG.info(
        "Starting persistent camera workers for %d printer(s) every %ds -> %s (ffmpeg=%s)",
        len(printers),
        interval,
        base_url,
        resolved_ffmpeg,
    )
    threads: list[threading.Thread] = []
    for idx, (pid, cfg) in enumerate(printers.items()):
        proto = args.protocol or cfg.get("protocol", "auto")
        if proto == "rtsps":
            th = threading.Thread(
                target=_stream_rtsps_printer_worker,
                args=(pid, printers),
                kwargs=dict(
                    stop_event=stop_event,
                    rediscover_lock=rediscover_lock,
                    last_scan_by_subnet=last_scan_map,
                    base_url=base_url,
                    token=token,
                    proxy_key=proxy_key,
                    interval=interval,
                    ffmpeg_bin=resolved_ffmpeg,
                    ffmpeg_timeout=args.ffmpeg_timeout,
                    http_timeout=args.http_timeout,
                    ssl_context=ssl_ctx,
                    default_subnet=args.discover_subnet,
                    start_delay=float(idx * 5),
                ),
                name=f"cam-{pid}",
                daemon=True,
            )
        else:
            th = threading.Thread(
                target=_poll_printer_worker,
                args=(pid, printers),
                kwargs=dict(
                    stop_event=stop_event,
                    rediscover_lock=rediscover_lock,
                    last_scan_by_subnet=last_scan_map,
                    base_url=base_url,
                    token=token,
                    proxy_key=proxy_key,
                    protocol_override=args.protocol,
                    interval=interval,
                    ffmpeg_bin=resolved_ffmpeg,
                    ffmpeg_timeout=args.ffmpeg_timeout,
                    http_timeout=args.http_timeout,
                    ssl_context=ssl_ctx,
                    default_subnet=args.discover_subnet,
                ),
                name=f"cam-{pid}",
                daemon=True,
            )
        th.start()
        threads.append(th)

    while not stop_event.is_set():
        stop_event.wait(0.5)
    for th in threads:
        th.join(timeout=5.0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
