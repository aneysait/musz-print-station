from __future__ import annotations

import base64
import email.message
import email.parser
import gzip
import hashlib
import hmac
import http.cookies
import io
import json
import logging
import math
import mimetypes
import os
import re
import secrets
import signal
import struct
import sys
import tempfile
import threading
import time
import urllib.parse
import uuid
import zipfile
import zlib
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from db import DBError, PrintStationDB, bucket_for_minutes, utc_now_iso
from preflight import MAX_PREVIEW_BYTES, inspect_3mf, inspect_dual_stl, inspect_multi_stl, inspect_stl

PREFIX = os.environ.get("MUSZ_PREFIX", "/musz-print").rstrip("/") or "/musz-print"
if not PREFIX.startswith("/"):
    PREFIX = "/" + PREFIX
KNOWN_PREFIXES = tuple(
    sorted(
        {PREFIX, "/musz-print-demo", "/musz-print", "/machines"},
        key=len,
        reverse=True,
    )
)
COOKIE_NAME = "musz_admin"
COOKIE_TTL_SECONDS = 86400  # 24 hours
DIRECT_DOWNLOAD_TTL_SECONDS = 300  # 5 minutes
COMPRESSIBLE_DOWNLOAD_EXTS = frozenset({".stl", ".obj", ".gcode", ".txt"})
DIRECT_DL_ROUTE_RE = re.compile(r"^/dl/([A-Za-z0-9_-]+\.[0-9a-f]{64})/[^/]+$")
PBKDF2_ITERATIONS = 200_000

MAX_UPLOAD_BODY_BYTES = 30 * 1024 * 1024
MAX_JOB_MULTIPART_BYTES = MAX_UPLOAD_BODY_BYTES + 64 * 1024
UPLOAD_CHUNK_BYTES = 512 * 1024
UPLOAD_PARTS_LIMIT = 48
UPLOAD_PART_MAX_AGE = 2 * 3600
UPLOAD_HEADER = struct.Struct("!I")
MAX_JSON_BODY_BYTES = 256 * 1024          # 256 KiB
MAX_SNAPSHOT_BODY_BYTES = 1 * 1024 * 1024 # 1 MiB
MAX_BATCH_ZIP_BYTES = 120 * 1024 * 1024   # 120 MiB aggregate uncompressed zip input cap
PREVIEW_TRIS_TIERS = (4000, 8000, 12000, 16000, 22000)
JPEG_MAGIC = b"\xff\xd8\xff"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

ALLOWED_EXTENSIONS = frozenset({".stl", ".3mf", ".obj", ".form", ".gcode", ".zip"})

SUBMIT_RATE_LIMIT = 6
SUBMIT_RATE_WINDOW = 600  # 10 minutes

LOGIN_FAIL_LIMIT = 10
LOGIN_FAIL_WINDOW = 600   # 10 minutes

ISSUE_RATE_LIMIT = 10
ISSUE_RATE_WINDOW = 600   # 10 minutes

JANITOR_INTERVAL_SECONDS = 6 * 3600  # 6 hours
UPLOAD_RETENTION_DAYS = 7

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "object-src 'none'"
)

STATIC_MIME_TYPES: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".woff2": "font/woff2",
    ".woff": "font/woff",
    ".otf": "font/otf",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".pdf": "application/pdf",
    ".txt": "text/plain; charset=utf-8",
}

IMMUTABLE_STATIC_EXTS = frozenset({
    ".svg",
    ".ttf",
    ".woff2",
    ".woff",
    ".otf",
    ".webp",
    ".png",
    ".jpg",
    ".jpeg",
    ".ico",
})

LOG = logging.getLogger("musz-print-station")


# ----------------------------------------------------------------------
# Auth & Config helpers
# ----------------------------------------------------------------------


def hash_pin(pin: str, salt_hex: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    dk = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt_hex),
        iterations,
    )
    return dk.hex()


def build_config_dict(pin: str, secure_cookies: bool = False) -> dict[str, Any]:
    salt_hex = secrets.token_hex(16)
    return {
        "pin_salt": salt_hex,
        "pin_hash": hash_pin(pin, salt_hex, PBKDF2_ITERATIONS),
        "pin_iterations": PBKDF2_ITERATIONS,
        "cookie_secret": secrets.token_hex(32),
        "snapshot_token": secrets.token_hex(24),
        "slicer_token": secrets.token_hex(24),
        "secure_cookies": bool(secure_cookies),
    }


def write_secure_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(path.parent, 0o700)
    except OSError:
        pass
    tmp_path = path.with_suffix(path.suffix + f".tmp.{os.getpid()}.{secrets.token_hex(4)}")
    raw = (json.dumps(payload, indent=2, sort_keys=True) + "\n").encode("utf-8")
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        os.replace(str(tmp_path), str(path))
        os.chmod(path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _is_placeholder_secret(value: str) -> bool:
    v = value.strip()
    return not v or "REPLACE_WITH_" in v.upper()


def _validate_loaded_config(cfg: dict[str, Any]) -> None:
    for req in ("pin_salt", "pin_hash", "cookie_secret"):
        if req not in cfg or not isinstance(cfg[req], str) or _is_placeholder_secret(cfg[req]):
            raise ValueError(f"Config missing valid secret string for '{req}'.")
    try:
        salt_raw = bytes.fromhex(cfg["pin_salt"].strip())
        hash_raw = bytes.fromhex(cfg["pin_hash"].strip())
    except ValueError as exc:
        raise ValueError("Config 'pin_salt' and 'pin_hash' must be valid hex strings.") from exc
    if len(salt_raw) < 8 or len(hash_raw) < 16:
        raise ValueError("Config 'pin_salt' or 'pin_hash' is too short.")
    if len(cfg["cookie_secret"].strip()) < 16:
        raise ValueError("Config 'cookie_secret' must be at least 16 characters.")
    for tok_key in ("snapshot_token", "slicer_token"):
        tok_val = cfg.get(tok_key)
        if isinstance(tok_val, str) and tok_val.strip() and (_is_placeholder_secret(tok_val) or len(tok_val.strip()) < 16):
            raise ValueError(f"Config '{tok_key}' must be a valid non-placeholder token (>= 16 chars).")


def load_or_create_config(config_path: Path) -> tuple[dict[str, Any], str | None]:
    """Load config JSON or create a fresh one with a random 6-digit PIN."""
    if config_path.is_file():
        with open(config_path, "r", encoding="utf-8") as fh:
            cfg = json.load(fh)
        _validate_loaded_config(cfg)
        cfg.setdefault("pin_iterations", PBKDF2_ITERATIONS)
        cfg.setdefault("secure_cookies", False)
        dirty = False
        if not isinstance(cfg.get("snapshot_token"), str) or not cfg["snapshot_token"].strip():
            cfg["snapshot_token"] = secrets.token_hex(24)
            dirty = True
        if not isinstance(cfg.get("slicer_token"), str) or not cfg["slicer_token"].strip():
            cfg["slicer_token"] = secrets.token_hex(24)
            dirty = True
        if dirty:
            try:
                write_secure_json(config_path, cfg)
            except OSError as exc:
                LOG.warning("Could not persist generated tokens to %s: %s", config_path, exc)
        return cfg, None

    generated_pin = f"{secrets.randbelow(900000) + 100000:06d}"
    cfg = build_config_dict(generated_pin, secure_cookies=False)
    write_secure_json(config_path, cfg)
    return cfg, generated_pin


def verify_pin(pin: str, cfg: dict[str, Any]) -> bool:
    if not isinstance(pin, str) or not pin:
        return False
    try:
        computed = hash_pin(
            pin.strip(),
            str(cfg["pin_salt"]),
            int(cfg.get("pin_iterations", PBKDF2_ITERATIONS)),
        )
    except Exception:
        return False
    return hmac.compare_digest(computed, str(cfg["pin_hash"]))


def sign_admin_cookie(cookie_secret: str, ttl_seconds: int = COOKIE_TTL_SECONDS) -> str:
    now = int(time.time())
    exp = now + ttl_seconds
    nonce = secrets.token_hex(12)
    payload = f"v1.{now}.{exp}.{nonce}"
    sig = hmac.new(
        cookie_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{sig}"


def verify_admin_cookie(cookie_value: str | None, cookie_secret: str) -> bool:
    if not cookie_value or not isinstance(cookie_value, str):
        return False
    parts = cookie_value.strip().split(".")
    if len(parts) != 5 or parts[0] != "v1":
        return False
    ver, iat_s, exp_s, nonce, provided_sig = parts
    try:
        iat = int(iat_s)
        exp = int(exp_s)
    except ValueError:
        return False
    now = int(time.time())
    if now >= exp or iat > now + 60:
        return False
    payload = f"{ver}.{iat_s}.{exp_s}.{nonce}"
    expected_sig = hmac.new(
        cookie_secret.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(provided_sig, expected_sig)


def sign_direct_download_token(
    payload: dict[str, Any],
    cookie_secret: str,
    ttl_seconds: int = DIRECT_DOWNLOAD_TTL_SECONDS,
) -> str:
    body = dict(payload)
    body["v"] = 1
    body["exp"] = int(time.time()) + max(10, int(ttl_seconds))
    raw = json.dumps(body, separators=(",", ":"), sort_keys=True).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    sig = hmac.new(
        cookie_secret.encode("utf-8"),
        b"direct-dl-v1:" + payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload_b64}.{sig}"


def verify_direct_download_token(
    token: str | None,
    cookie_secret: str,
) -> dict[str, Any] | None:
    if not token or not isinstance(token, str) or len(token) > 1024:
        return None
    parts = token.strip().split(".")
    if len(parts) != 2:
        return None
    payload_b64, provided_sig = parts
    if not payload_b64 or len(provided_sig) != 64:
        return None
    expected_sig = hmac.new(
        cookie_secret.encode("utf-8"),
        b"direct-dl-v1:" + payload_b64.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        return None
    try:
        pad = "=" * (-len(payload_b64) % 4)
        decoded = base64.urlsafe_b64decode(payload_b64 + pad)
        data = json.loads(decoded.decode("utf-8"))
    except Exception:
        return None
    if not isinstance(data, dict) or data.get("v") != 1:
        return None
    try:
        exp = int(data["exp"])
    except (KeyError, TypeError, ValueError):
        return None
    if int(time.time()) > exp:
        return None
    return data


# ----------------------------------------------------------------------
# Sliding-window rate limiter
# ----------------------------------------------------------------------


class SlidingWindowLimiter:
    def __init__(self, max_events: int, window_seconds: int) -> None:
        self.max_events = max_events
        self.window_seconds = window_seconds
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = {}

    def _prune(self, dq: deque[float], now: float) -> None:
        cutoff = now - self.window_seconds
        while dq and dq[0] <= cutoff:
            dq.popleft()

    def allow_and_record(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            dq = self._events.setdefault(key, deque())
            self._prune(dq, now)
            if len(dq) >= self.max_events:
                return False
            dq.append(now)
            return True

    def is_limited(self, key: str) -> bool:
        now = time.monotonic()
        with self._lock:
            dq = self._events.get(key)
            if not dq:
                return False
            self._prune(dq, now)
            return len(dq) >= self.max_events

    def record(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            dq = self._events.setdefault(key, deque())
            self._prune(dq, now)
            dq.append(now)

    def clear(self, key: str) -> None:
        with self._lock:
            self._events.pop(key, None)


# ----------------------------------------------------------------------
# Filename & multipart helpers (stdlib-only, no deprecated `cgi`)
# ----------------------------------------------------------------------


def sanitize_filename(raw_name: str) -> tuple[str, str]:
    """Return (safe_filename, lowercased_extension) or raise ValueError."""
    base = raw_name.replace("\\", "/").split("/")[-1].strip()
    if not base:
        raise ValueError("Uploaded file has an empty filename.")
    stem, ext = os.path.splitext(base)
    ext_lower = ext.lower()
    if ext_lower not in ALLOWED_EXTENSIONS:
        allowed_str = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ValueError(f"Unsupported file extension '{ext_lower or '(none)'}'. Allowed: {allowed_str}")
    clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
    clean_stem = re.sub(r"_+", "_", clean_stem).strip("._-")
    if not clean_stem:
        clean_stem = "model"
    clean_stem = clean_stem[:80]
    return f"{clean_stem}{ext_lower}", ext_lower


def sanitize_zip_segment(text: str, fallback: str = "maker") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", text.strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")
    return (cleaned[:40] or fallback)


def sanitize_header_filename(name: str) -> str:
    base = name.replace("\\", "/").split("/")[-1]
    cleaned = re.sub(r'[^A-Za-z0-9._ -]+', "_", base).strip()
    return cleaned or "download.bin"


def parse_bool_field(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return False


def parse_multipart_form_data(
    content_type: str,
    body: bytes,
) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """
    Pure-stdlib binary-exact RFC 7578 multipart/form-data parser.
    Returns (text_fields, files) where files maps field_name -> (filename, data_bytes).
    """
    ct_msg = email.message.Message()
    ct_msg["content-type"] = content_type
    boundary = ct_msg.get_param("boundary")
    if not boundary:
        raise ValueError("Missing multipart boundary in Content-Type.")
    if isinstance(boundary, tuple):
        boundary = boundary[2]
    boundary_bytes = str(boundary).encode("latin-1", errors="strict")

    first_delim = b"--" + boundary_bytes
    pos = body.find(first_delim)
    if pos == -1:
        raise ValueError("Invalid multipart payload: start boundary not found.")
    pos += len(first_delim)

    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    header_parser = email.parser.BytesHeaderParser()

    crlf_delim = b"\r\n--" + boundary_bytes
    lf_delim = b"\n--" + boundary_bytes

    while pos < len(body):
        if body[pos : pos + 2] == b"--":
            break
        if body[pos : pos + 2] == b"\r\n":
            pos += 2
        elif body[pos : pos + 1] == b"\n":
            pos += 1
        else:
            raise ValueError("Malformed multipart boundary line ending.")

        next_crlf = body.find(crlf_delim, pos)
        next_lf = body.find(lf_delim, pos)
        if next_crlf != -1 and (next_lf == -1 or next_crlf <= next_lf):
            part = body[pos:next_crlf]
            pos = next_crlf + len(crlf_delim)
        elif next_lf != -1:
            part = body[pos:next_lf]
            pos = next_lf + len(lf_delim)
        else:
            raise ValueError("Malformed multipart payload: closing boundary not found.")

        sep_idx = part.find(b"\r\n\r\n")
        sep_len = 4
        if sep_idx == -1:
            sep_idx = part.find(b"\n\n")
            sep_len = 2
        if sep_idx == -1:
            continue

        raw_headers = part[:sep_idx]
        part_data = part[sep_idx + sep_len :]
        headers = header_parser.parsebytes(raw_headers)

        field_name = headers.get_param("name", header="content-disposition")
        if isinstance(field_name, tuple):
            field_name = email.utils.collapse_rfc2231_value(field_name)
        if not field_name:
            continue
        field_name_str = str(field_name)

        filename = headers.get_param("filename", header="content-disposition")
        if isinstance(filename, tuple):
            filename = email.utils.collapse_rfc2231_value(filename)

        if filename is not None:
            filename_str = str(filename)
            if filename_str != "" or len(part_data) > 0:
                files[field_name_str] = (filename_str, part_data)
        else:
            fields[field_name_str] = part_data.decode("utf-8", errors="replace")

    if body[pos : pos + 2] != b"--":
        raise ValueError("The upload ended before the server received the full request.")
    return fields, files


def strip_path_prefix(path: str) -> tuple[str, str]:
    """Return (base_prefix, internal_route)."""
    for pref in KNOWN_PREFIXES:
        if path == pref:
            return pref, ""
        if path.startswith(pref + "/"):
            return pref, path[len(pref) :]
    return "", path


def _sanitize_json_value(val: Any) -> Any:
    """Replace non-finite floats (NaN/Inf) with None so JSON stays browser-valid."""
    if isinstance(val, float):
        return val if math.isfinite(val) else None
    if isinstance(val, dict):
        return {k: _sanitize_json_value(v) for k, v in val.items()}
    if isinstance(val, list):
        return [_sanitize_json_value(v) for v in val]
    if isinstance(val, tuple):
        return [_sanitize_json_value(v) for v in val]
    return val


def serialize_json_for_html_script(payload: dict[str, Any]) -> str:
    """Serialize JSON safely for embedding inside <script type="application/json">."""
    raw = json.dumps(_sanitize_json_value(payload), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return (
        raw.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("</", "<\\/")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


# ----------------------------------------------------------------------
# Server state & HTTP handler
# ----------------------------------------------------------------------


def save_sla_stl_preview(paths: list[Path], uploads_dir: Path) -> str | None:
    from tools.slice_worker import load_stl_triangles, render_mesh_preview_png, render_multi_mesh_preview_png

    if not paths:
        return None
    budget = max(1000, 16000 // len(paths))
    size_and_color = {"width": 320, "height": 240, "base_rgb": (201, 217, 230)}
    try:
        meshes = [
            [tri for tri in load_stl_triangles(path, max_triangles=budget)
             if all(math.isfinite(value) for vertex in tri for value in vertex)]
            for path in paths
        ]
        if len(meshes) == 1:
            image = render_mesh_preview_png(meshes[0], **size_and_color)
        else:
            image = render_multi_mesh_preview_png(meshes, **size_and_color)
    except (OSError, ValueError, OverflowError, struct.error) as error:
        LOG.warning("Could not render the SLA preview (%s).", type(error).__name__)
        return None
    if not image:
        return None

    destination = uploads_dir / f"{secrets.token_hex(12)}_sla_preview.png"
    try:
        fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as file:
            file.write(image)
    except OSError as error:
        LOG.warning("Could not save the SLA preview (%s).", type(error).__name__)
        return None
    return str(destination)


class PrintStationHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        db: PrintStationDB,
        config: dict[str, Any],
        static_dir: Path,
    ) -> None:
        self.db = db
        self.config = config
        self.static_dir = static_dir.resolve()
        self.proxy_keys = tuple(
            key.strip().encode()
            for key in os.environ.get("MUSZ_PRINT_PROXY_KEY", "").split(",")
            if key.strip() and not _is_placeholder_secret(key)
        )
        if not self.proxy_keys:
            LOG.warning("proxy key missing")
        raw_dl_base = (
            os.environ.get("MUSZ_DIRECT_DOWNLOAD_BASE")
            or str(config.get("direct_download_base", ""))
        ).strip().rstrip("/")
        self.direct_download_base = (
            raw_dl_base if raw_dl_base.startswith(("https://", "http://")) else ""
        )
        self.upload_parts_dir = db.data_dir / "upload-parts"
        self.upload_parts_dir.mkdir(mode=0o700, exist_ok=True)
        self.upload_parts_lock = threading.Lock()
        self.finishing_uploads: set[Path] = set()
        self.submit_limiter = SlidingWindowLimiter(SUBMIT_RATE_LIMIT, SUBMIT_RATE_WINDOW)
        self.login_limiter = SlidingWindowLimiter(LOGIN_FAIL_LIMIT, LOGIN_FAIL_WINDOW)
        self.issue_limiter = SlidingWindowLimiter(ISSUE_RATE_LIMIT, ISSUE_RATE_WINDOW)
        self._stop_event = threading.Event()
        self._janitor_thread = threading.Thread(
            target=self._janitor_loop,
            name="musz-upload-janitor",
            daemon=True,
        )
        super().__init__(server_address, PrintStationHandler)
        self._janitor_thread.start()

    def purge_upload_parts(self) -> list[Path]:
        """Call with upload_parts_lock held."""
        cutoff = time.time() - UPLOAD_PART_MAX_AGE
        parts = []
        for path in self.upload_parts_dir.glob("*.part"):
            if path not in self.finishing_uploads and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
            else:
                parts.append(path)
        return parts

    def _janitor_loop(self) -> None:
        # Initial purge shortly after startup, then every 6 hours.
        while not self._stop_event.is_set():
            try:
                with self.upload_parts_lock:
                    self.purge_upload_parts()
                removed = self.db.purge_old_uploads(UPLOAD_RETENTION_DAYS)
                if removed:
                    LOG.info("Purged %d expired upload file(s).", removed)
            except Exception as exc:
                LOG.warning("Upload janitor error: %s", exc)
            finally:
                self.db.close_thread_connection()
            self._stop_event.wait(JANITOR_INTERVAL_SECONDS)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.db.close_thread_connection()

    def server_close(self) -> None:
        self._stop_event.set()
        super().server_close()
        self.db.close()


class PrintStationHandler(BaseHTTPRequestHandler):
    server: PrintStationHTTPServer
    protocol_version = "HTTP/1.1"

    def parse_request(self) -> bool:
        return super().parse_request() and self._require_proxy()

    def handle_expect_100(self) -> bool:
        return self._require_proxy() and super().handle_expect_100()

    def _require_proxy(self) -> bool:
        self._direct_dl_payload: dict[str, Any] | None = None
        values = self.headers.get_all("X-Mu-Machines-Key", [])
        received = values[0].encode() if len(values) == 1 else b""
        matches = [hmac.compare_digest(received, key) for key in self.server.proxy_keys]
        if any(matches):
            return True
        if self.command in ("GET", "HEAD") and self.server.direct_download_base:
            raw_path = urllib.parse.urlsplit(self.path).path
            _, route = strip_path_prefix(raw_path)
            m_dl = DIRECT_DL_ROUTE_RE.fullmatch(route)
            if m_dl:
                payload = verify_direct_download_token(
                    m_dl.group(1),
                    str(self.server.config["cookie_secret"]),
                )
                if payload is not None:
                    self._direct_dl_payload = payload
                    return True
        self.close_connection = True
        self.send_response_only(404)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.send_header("Connection", "close")
        self.end_headers()
        return False

    def log_message(self, format: str, *args: Any) -> None:
        msg = format % args
        msg = re.sub(r"(/dl/)[A-Za-z0-9_-]+\.[0-9a-f]{64}(/)", r"\1[redacted]\2", msg)
        msg = re.sub(r"(\?[^\s\"]+)", "?[redacted]", msg)
        LOG.info("%s - %s", self._client_ip(), msg)

    # ------------------------------------------------------------------
    # Request utilities
    # ------------------------------------------------------------------

    def _client_ip(self) -> str:
        peer = self.client_address[0] if self.client_address else "0.0.0.0"
        if peer in ("127.0.0.1", "::1"):
            if os.environ.get("MUSZ_TRUST_CF_CONNECTING_IP") == "1":
                cf_ip = self.headers.get("CF-Connecting-IP", "").strip()
                if cf_ip:
                    return cf_ip[:64]
            xff = self.headers.get("X-Forwarded-For", "").strip()
            if xff:
                # Use trailing entry appended by our trusted local proxy.
                parts = [p.strip() for p in xff.split(",") if p.strip()]
                if parts:
                    return parts[-1][:64]
        return peer

    def _is_https_request(self) -> bool:
        if self.server.config.get("secure_cookies"):
            return True
        proto = self.headers.get("X-Forwarded-Proto", "").strip().lower()
        return proto == "https"

    def _is_admin(self) -> bool:
        raw_cookie = self.headers.get("Cookie", "")
        if not raw_cookie:
            return False
        jar = http.cookies.SimpleCookie()
        try:
            jar.load(raw_cookie)
        except http.cookies.CookieError:
            return False
        morsel = jar.get(COOKIE_NAME)
        if morsel is None:
            return False
        return verify_admin_cookie(morsel.value, str(self.server.config["cookie_secret"]))

    def _is_snapshot_token_valid(self) -> bool:
        expected = self.server.config.get("snapshot_token")
        if not isinstance(expected, str) or not expected:
            return False
        provided = (self.headers.get("X-Snapshot-Token") or "").strip()
        if not provided:
            return False
        return hmac.compare_digest(provided, expected)

    def _is_slicer_token_valid(self) -> bool:
        expected = self.server.config.get("slicer_token")
        if not isinstance(expected, str) or not expected:
            return False
        provided = (
            (self.headers.get("X-Slicer-Token") or "").strip()
            or (self.headers.get("X-Snapshot-Token") or "").strip()
        )
        if not provided:
            return False
        return hmac.compare_digest(provided, expected)

    def _send_security_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP_HEADER)

    def _send_bytes(
        self,
        status: int,
        body: bytes,
        content_type: str,
        *,
        extra_headers: list[tuple[str, str]] | None = None,
        head_only: bool = False,
    ) -> None:
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        has_connection_header = False
        if extra_headers:
            for k, v in extra_headers:
                if k.lower() == "connection":
                    has_connection_header = True
                self.send_header(k, v)
        if self.close_connection and not has_connection_header:
            self.send_header("Connection", "close")
        try:
            self.end_headers()
            if not head_only and body:
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            LOG.info("Connection closed during the response.")

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        extra_headers: list[tuple[str, str]] | None = None,
        head_only: bool = False,
    ) -> None:
        raw = json.dumps(_sanitize_json_value(payload), ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        headers: list[tuple[str, str]] = []
        if extra_headers:
            headers.extend(extra_headers)
        if not any(k.lower() == "cache-control" for k, _ in headers):
            headers.insert(0, ("Cache-Control", "no-store"))
        self._send_bytes(
            status,
            raw,
            "application/json; charset=utf-8",
            extra_headers=headers,
            head_only=head_only,
        )

    def _send_error_json(self, status: int, message: str) -> None:
        if status >= 500 or self.command in ("POST", "PATCH", "PUT", "DELETE"):
            self.close_connection = True
        self._send_json(status, {"error": message})

    def _send_redirect(self, location: str, status: int = 307) -> None:
        self.send_response(status)
        self._send_security_headers()
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _read_body_limited(self, max_bytes: int) -> bytes:
        """Read request body enforcing max_bytes BEFORE buffering into memory."""
        cl_header = self.headers.get("Content-Length")
        if cl_header is not None:
            try:
                content_length = int(cl_header.strip())
            except ValueError:
                raise DBError("Invalid Content-Length header.", 400)
            if content_length < 0:
                raise DBError("Invalid negative Content-Length header.", 400)
            if content_length > max_bytes:
                self.close_connection = True
                raise DBError(
                    f"Request body exceeds limit of {max_bytes // (1024 * 1024)} MB.",
                    413,
                )
            if content_length == 0:
                return b""
            chunks: list[bytes] = []
            remaining = content_length
            while remaining > 0:
                chunk = self.rfile.read(min(remaining, 65536))
                if not chunk:
                    break
                chunks.append(chunk)
                remaining -= len(chunk)
            if remaining:
                raise DBError("The server received an incomplete request. Try again.", 400)
            return b"".join(chunks)

        # Handle chunked Transfer-Encoding safely if ever used.
        te = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in te:
            buf = bytearray()
            while True:
                line = self.rfile.readline(1024)
                if not line:
                    raise DBError("The server received an incomplete request. Try again.", 400)
                size_str = line.split(b";", 1)[0].strip()
                try:
                    chunk_size = int(size_str, 16)
                except ValueError:
                    raise DBError("Malformed chunked request body.", 400)
                if chunk_size == 0:
                    self.rfile.readline(1024)
                    break
                if chunk_size < 0:
                    raise DBError("Malformed chunked request body.", 400)
                if len(buf) + chunk_size > max_bytes:
                    self.close_connection = True
                    raise DBError("Request body exceeds size limit.", 413)
                data = self.rfile.read(chunk_size)
                if len(data) != chunk_size or self.rfile.read(2) != b"\r\n":
                    raise DBError("The server received an incomplete request. Try again.", 400)
                buf.extend(data)
            return bytes(buf)

        return b""

    def _read_json_body(self) -> dict[str, Any]:
        raw = self._read_body_limited(MAX_JSON_BODY_BYTES)
        if not raw:
            return {}
        try:
            obj = json.loads(raw.decode("utf-8"))
        except Exception:
            raise DBError("Invalid JSON request body.", 400)
        if not isinstance(obj, dict):
            raise DBError("JSON body must be an object.", 400)
        return obj

    def _require_admin(self) -> bool:
        if not self._is_admin():
            self._send_error_json(401, "Admin authentication required.")
            return False
        return True

    def _require_admin_or_snapshot_token(self) -> bool:
        if self._is_admin() or self._is_snapshot_token_valid():
            return True
        self._send_error_json(401, "Admin cookie or valid X-Snapshot-Token required.")
        return False

    def _require_admin_or_slicer_token(self) -> bool:
        if self._is_admin() or self._is_slicer_token_valid():
            return True
        self._send_error_json(401, "Admin cookie or valid X-Slicer-Token required.")
        return False

    def _ensure_slicer_job_access(self, job_id: int) -> None:
        if self._is_admin():
            return
        if not self.server.db.is_job_slicer_eligible(job_id):
            raise DBError("Job is not an eligible queued FDM print for slicing.", 409)

    # ------------------------------------------------------------------
    # Static & HTML serving
    # ------------------------------------------------------------------

    def _serve_html_page(self, filename: str, head_only: bool = False) -> None:
        target = (self.server.static_dir / filename).resolve()
        try:
            if os.path.commonpath([str(self.server.static_dir), str(target)]) != str(self.server.static_dir):
                self._send_error_json(403, "Forbidden.")
                return
        except ValueError:
            self._send_error_json(403, "Forbidden.")
            return

        if not target.is_file():
            self._send_error_json(404, f"Page '{filename}' not found.")
            return

        html_text = target.read_text(encoding="utf-8")
        rendered = html_text.replace("__BASE__", PREFIX)
        if filename == "index.html" and "__INITIAL_STATE__" in rendered:
            initial_state_json = serialize_json_for_html_script(
                self.server.db.get_public_state(admin_viewer=self._is_admin())
            )
            rendered = rendered.replace("__INITIAL_STATE__", initial_state_json)
        self._send_bytes(
            200,
            rendered.encode("utf-8"),
            "text/html; charset=utf-8",
            extra_headers=[("Cache-Control", "private, no-store"), ("Vary", "Cookie")],
            head_only=head_only,
        )

    def _serve_static(
        self, rel_path: str, head_only: bool = False, *, versioned: bool = False
    ) -> None:
        unquoted = urllib.parse.unquote(rel_path)
        if "\x00" in unquoted or "\\" in unquoted:
            self._send_error_json(403, "Invalid static path.")
            return
        parts = [p for p in unquoted.split("/") if p]
        if not parts or any(p in (".", "..") for p in parts):
            self._send_error_json(403, "Invalid static path.")
            return

        static_root = os.path.realpath(self.server.static_dir)
        candidate = os.path.realpath(os.path.join(static_root, *parts))
        try:
            if os.path.commonpath([static_root, candidate]) != static_root:
                self._send_error_json(403, "Forbidden.")
                return
        except ValueError:
            self._send_error_json(403, "Forbidden.")
            return

        if not os.path.isfile(candidate):
            self._send_error_json(404, "Static file not found.")
            return

        ext = os.path.splitext(candidate)[1].lower()
        mime = STATIC_MIME_TYPES.get(ext) or mimetypes.guess_type(candidate)[0] or "application/octet-stream"
        if versioned or ext in IMMUTABLE_STATIC_EXTS:
            cache_ctrl = "public, max-age=31536000, immutable"
        else:
            cache_ctrl = "public, max-age=3600"

        with open(candidate, "rb") as fh:
            data = fh.read()
        if ext == ".css":
            data = data.replace(b"__BASE__", PREFIX.encode())
        self._send_bytes(
            200,
            data,
            mime,
            extra_headers=[("Cache-Control", cache_ctrl)],
            head_only=head_only,
        )

    # ------------------------------------------------------------------
    # HTTP method dispatchers
    # ------------------------------------------------------------------

    def do_HEAD(self) -> None:
        self._dispatch_get(head_only=True)

    def do_GET(self) -> None:
        self._dispatch_get(head_only=False)

    def do_POST(self) -> None:
        self._safe_dispatch(self._handle_post)

    def do_PATCH(self) -> None:
        self._safe_dispatch(self._handle_patch)

    def do_DELETE(self) -> None:
        self._safe_dispatch(self._handle_delete)

    def do_PUT(self) -> None:
        self._send_error_json(405, "Method not allowed.")

    def do_OPTIONS(self) -> None:
        self._send_error_json(405, "Method not allowed.")

    def _safe_dispatch(self, fn: Any) -> None:
        try:
            fn()
        except DBError as err:
            self._send_error_json(err.status_code, err.message)
        except Exception as exc:
            LOG.exception("Unhandled error during %s %s: %s", self.command, self.path, exc)
            self._send_error_json(500, "Internal server error.")

    def _dispatch_get(self, head_only: bool = False) -> None:
        try:
            parsed = urllib.parse.urlsplit(self.path)
            raw_path = parsed.path
            query = urllib.parse.parse_qs(parsed.query)

            # Exact /musz-print (without trailing slash) -> 307 to /musz-print/
            if raw_path == PREFIX:
                loc = PREFIX + "/"
                if parsed.query:
                    loc += "?" + parsed.query
                self._send_redirect(loc, status=307)
                return

            _, route = strip_path_prefix(raw_path)

            m_dl = DIRECT_DL_ROUTE_RE.fullmatch(route)
            if m_dl:
                payload = getattr(self, "_direct_dl_payload", None)
                if payload is None:
                    payload = verify_direct_download_token(
                        m_dl.group(1),
                        str(self.server.config["cookie_secret"]),
                    )
                if payload is None:
                    self._send_error_json(404, "Download link expired or invalid.")
                    return
                self._handle_direct_download_token(payload, head_only=head_only)
                return

            if route == "/":
                self._serve_html_page("index.html", head_only=head_only)
                return

            if route in ("/admin", "/admin/"):
                self._serve_html_page("admin.html", head_only=head_only)
                return

            if route.startswith("/static/"):
                versioned = any(v.strip() for v in query.get("v", []))
                self._serve_static(
                    route[len("/static/") :],
                    head_only=head_only,
                    versioned=versioned,
                )
                return

            if route == "/api/health":
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "musz-print-station",
                        "time": utc_now_iso(),
                    },
                    head_only=head_only,
                )
                return

            if route == "/api/state":
                self._send_json(
                    200,
                    self.server.db.get_public_state(admin_viewer=self._is_admin()),
                    extra_headers=[("Cache-Control", "private, no-store"), ("Vary", "Cookie")],
                    head_only=head_only,
                )
                return

            m_prev = re.fullmatch(r"/api/jobs/(\d+)/preview", route)
            if m_prev:
                self._handle_job_preview(int(m_prev.group(1)), head_only=head_only)
                return

            m_pub_file = re.fullmatch(r"/api/jobs/(\d+)/file", route)
            if m_pub_file:
                self._handle_public_job_stl(int(m_pub_file.group(1)), index=0, head_only=head_only)
                return

            m_pub_file2 = re.fullmatch(r"/api/jobs/(\d+)/file2", route)
            if m_pub_file2:
                self._handle_public_job_stl(int(m_pub_file2.group(1)), secondary=True, head_only=head_only)
                return

            m_pub_fidx = re.fullmatch(r"/api/jobs/(\d+)/files/(\d+)", route)
            if m_pub_fidx:
                self._handle_public_job_stl(
                    int(m_pub_fidx.group(1)), index=int(m_pub_fidx.group(2)), head_only=head_only
                )
                return

            m_print_preview = re.fullmatch(r"/api/printers/([A-Za-z0-9_-]+)/print-preview/([A-Za-z0-9_-]{1,64})", route)
            if m_print_preview:
                preview = self.server.db.get_bambu_print_preview(
                    *m_print_preview.groups(), include_hidden=self._is_admin()
                )
                if not preview:
                    self._send_error_json(404, "Print preview not available.")
                    return
                mime_type, image = preview
                self._send_bytes(
                    200, image, mime_type, head_only=head_only,
                    extra_headers=[("Cache-Control", "private, max-age=3600")],
                )
                return

            m_snap = re.fullmatch(r"/api/printers/([A-Za-z0-9_-]+)/snapshot", route)
            if m_snap:
                self._handle_printer_snapshot(m_snap.group(1), head_only=head_only)
                return

            if route == "/api/admin/state":
                if not self._require_admin():
                    return
                self._send_json(200, self.server.db.get_admin_state(), head_only=head_only)
                return

            if route == "/api/admin/history":
                if not self._require_admin():
                    return
                payload = self.server.db.get_admin_history(
                    status=(query.get("status") or ["all"])[0],
                    track=(query.get("track") or ["all"])[0],
                    sort=(query.get("sort") or ["archived_desc"])[0],
                    query=(query.get("q") or [""])[0],
                )
                self._send_json(
                    200,
                    payload,
                    extra_headers=[("Cache-Control", "private, no-store"), ("Vary", "Cookie")],
                    head_only=head_only,
                )
                return

            m_file = re.fullmatch(r"/api/admin/jobs/(\d+)/file", route)
            if m_file:
                if not self._require_admin():
                    return
                self._handle_download_job_file(
                    int(m_file.group(1)),
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            m_file2 = re.fullmatch(r"/api/admin/jobs/(\d+)/file2", route)
            if m_file2:
                if not self._require_admin():
                    return
                self._handle_download_job_secondary_file(
                    int(m_file2.group(1)),
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            m_file_idx = re.fullmatch(r"/api/admin/jobs/(\d+)/files/(\d+)", route)
            if m_file_idx:
                if not self._require_admin():
                    return
                self._handle_download_job_file_by_index(
                    int(m_file_idx.group(1)),
                    int(m_file_idx.group(2)),
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            m_files_zip = re.fullmatch(r"/api/admin/jobs/(\d+)/files\.zip", route)
            if m_files_zip:
                if not self._require_admin():
                    return
                self._handle_download_job_files_zip(
                    int(m_files_zip.group(1)),
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            m_sliced = re.fullmatch(r"/api/admin/jobs/(\d+)/sliced", route)
            if m_sliced:
                if not self._require_admin():
                    return
                self._handle_download_job_sliced_file(
                    int(m_sliced.group(1)),
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            if route == "/api/admin/slicer/pending":
                if not self._require_admin_or_slicer_token():
                    return
                self._send_json(
                    200,
                    {"jobs": self.server.db.get_slicer_pending_jobs()},
                    head_only=head_only,
                )
                return

            m_slicer_file = re.fullmatch(r"/api/admin/slicer/jobs/(\d+)/file", route)
            if m_slicer_file:
                if not self._require_admin_or_slicer_token():
                    return
                jid = int(m_slicer_file.group(1))
                self._ensure_slicer_job_access(jid)
                self._handle_download_job_file(jid, head_only=head_only)
                return

            m_slicer_file2 = re.fullmatch(r"/api/admin/slicer/jobs/(\d+)/file2", route)
            if m_slicer_file2:
                if not self._require_admin_or_slicer_token():
                    return
                jid = int(m_slicer_file2.group(1))
                self._ensure_slicer_job_access(jid)
                self._handle_download_job_secondary_file(jid, head_only=head_only)
                return

            m_slicer_file_idx = re.fullmatch(r"/api/admin/slicer/jobs/(\d+)/files/(\d+)", route)
            if m_slicer_file_idx:
                if not self._require_admin_or_slicer_token():
                    return
                jid = int(m_slicer_file_idx.group(1))
                self._ensure_slicer_job_access(jid)
                self._handle_download_job_file_by_index(
                    jid, int(m_slicer_file_idx.group(2)), head_only=head_only
                )
                return

            if route == "/api/admin/batches/zip":
                if not self._require_admin():
                    return
                raw_ids = ",".join(query.get("job_ids", []))
                job_ids = self._parse_int_csv(raw_ids)
                self._handle_download_batch_zip(
                    batch_id=None,
                    job_ids=job_ids,
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            m_bzip = re.fullmatch(r"/api/admin/batches/(\d+)/zip", route)
            if m_bzip:
                if not self._require_admin():
                    return
                self._handle_download_batch_zip(
                    batch_id=int(m_bzip.group(1)),
                    job_ids=None,
                    head_only=head_only,
                    query=query,
                    allow_redirect=True,
                )
                return

            self._send_error_json(404, "Route not found.")
        except DBError as err:
            self._send_error_json(err.status_code, err.message)
        except Exception as exc:
            LOG.exception("Unhandled error during %s %s: %s", self.command, self.path, exc)
            self._send_error_json(500, "Internal server error.")

    def _parse_int_csv(self, raw: str) -> list[int]:
        if not raw.strip():
            raise DBError("job_ids query parameter is required.", 400)
        result: list[int] = []
        seen: set[int] = set()
        for token in raw.split(","):
            t = token.strip()
            if not t:
                continue
            if not t.isdigit():
                raise DBError(f"Invalid integer job id '{t}'.", 400)
            val = int(t)
            if val not in seen:
                seen.add(val)
                result.append(val)
        if not result:
            raise DBError("job_ids query parameter must contain at least one job ID.", 400)
        return result

    # ------------------------------------------------------------------
    # File & Batch ZIP downloads
    # ------------------------------------------------------------------

    def _safe_upload_path(self, raw_path: str | None) -> str | None:
        if not raw_path:
            return None
        uploads_real = os.path.realpath(self.server.db.uploads_dir)
        target_real = os.path.realpath(raw_path)
        try:
            if os.path.commonpath([uploads_real, target_real]) != uploads_real:
                return None
        except ValueError:
            return None
        if not os.path.isfile(target_real):
            return None
        return target_real

    def _maybe_redirect_direct_download(
        self,
        payload: dict[str, Any],
        filename: str,
        *,
        query: dict[str, list[str]] | None = None,
        head_only: bool = False,
    ) -> bool:
        base = self.server.direct_download_base
        if not base or head_only:
            return False
        q = query or {}
        if any(v.strip().lower() in ("0", "false", "no") for v in q.get("direct", [])):
            return False
        if any(v.strip().lower() in ("1", "true", "yes") for v in q.get("raw", [])):
            return False
        token = sign_direct_download_token(payload, str(self.server.config["cookie_secret"]))
        if len(token) > 1024:
            return False
        safe_url_name = urllib.parse.quote(sanitize_header_filename(filename), safe=".-_")
        location = f"{base}/dl/{token}/{safe_url_name}"
        self.send_response(302)
        self._send_security_headers()
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return True

    def _handle_direct_download_token(
        self,
        payload: dict[str, Any],
        *,
        head_only: bool = False,
    ) -> None:
        kind = str(payload.get("k") or "")
        if kind == "file":
            self._handle_download_job_file(int(payload["j"]), head_only=head_only, allow_redirect=False)
            return
        if kind == "file2":
            self._handle_download_job_secondary_file(int(payload["j"]), head_only=head_only, allow_redirect=False)
            return
        if kind == "idx":
            self._handle_download_job_file_by_index(
                int(payload["j"]), int(payload["i"]), head_only=head_only, allow_redirect=False
            )
            return
        if kind == "zip":
            self._handle_download_job_files_zip(int(payload["j"]), head_only=head_only, allow_redirect=False)
            return
        if kind == "sliced":
            self._handle_download_job_sliced_file(int(payload["j"]), head_only=head_only, allow_redirect=False)
            return
        if kind == "batch":
            batch_id = int(payload["b"]) if payload.get("b") is not None else None
            raw_ids = payload.get("ids")
            job_ids = [int(x) for x in raw_ids] if isinstance(raw_ids, list) else None
            self._handle_download_batch_zip(
                batch_id=batch_id,
                job_ids=job_ids,
                head_only=head_only,
                allow_redirect=False,
            )
            return
        raise DBError("Invalid download token kind.", 404)

    def _send_download_file(
        self,
        real_path: str,
        dl_name: str,
        *,
        head_only: bool = False,
    ) -> None:
        file_size = os.path.getsize(real_path)
        accept_enc = self.headers.get("Accept-Encoding", "").lower()
        ext = os.path.splitext(dl_name)[1].lower()
        want_gzip = (
            (not head_only)
            and ("gzip" in accept_enc)
            and (ext in COMPRESSIBLE_DOWNLOAD_EXTS)
            and (file_size >= 4096)
        )
        if want_gzip:
            with tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024) as gz_tmp:
                comp = zlib.compressobj(level=1, method=zlib.DEFLATED, wbits=31)
                with open(real_path, "rb") as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        out = comp.compress(chunk)
                        if out:
                            gz_tmp.write(out)
                tail = comp.flush()
                if tail:
                    gz_tmp.write(tail)
                gz_size = gz_tmp.tell()
                if gz_size < int(file_size * 0.95):
                    gz_tmp.seek(0)
                    self.send_response(200)
                    self._send_security_headers()
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
                    self.send_header("Content-Encoding", "gzip")
                    self.send_header("Vary", "Accept-Encoding")
                    self.send_header("Content-Length", str(gz_size))
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    while True:
                        chunk = gz_tmp.read(65536)
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                    return

        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Disposition", f'attachment; filename="{dl_name}"')
        self.send_header("Content-Length", str(file_size))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if head_only:
            return
        with open(real_path, "rb") as fh:
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                self.wfile.write(chunk)

    def _handle_download_job_file(
        self,
        job_id: int,
        head_only: bool = False,
        *,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        info = self.server.db.get_job_file_info(job_id)
        if info is None:
            raise DBError("Job not found.", 404)
        real_path = self._safe_upload_path(info.get("file_path"))
        if real_path is None:
            raise DBError("No uploaded file available for this job.", 404)

        orig_name = info.get("file_name") or os.path.basename(real_path)
        dl_name = sanitize_header_filename(f"{info['code']}_{orig_name}")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "file", "j": job_id}, dl_name, query=query, head_only=head_only
        ):
            return
        self._send_download_file(real_path, dl_name, head_only=head_only)

    def _handle_download_job_secondary_file(
        self,
        job_id: int,
        head_only: bool = False,
        *,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        info = self.server.db.get_job_secondary_file_info(job_id)
        if info is None:
            raise DBError("Job not found.", 404)
        real_path = self._safe_upload_path(info.get("file_path"))
        if real_path is None:
            raise DBError("No secondary uploaded file available for this job.", 404)

        orig_name = info.get("file_name") or os.path.basename(real_path)
        dl_name = sanitize_header_filename(f"{info['code']}_{orig_name}")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "file2", "j": job_id}, dl_name, query=query, head_only=head_only
        ):
            return
        self._send_download_file(real_path, dl_name, head_only=head_only)

    def _handle_download_job_file_by_index(
        self,
        job_id: int,
        file_index: int,
        head_only: bool = False,
        *,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        if self.server.db.get_job_file_info(job_id) is None:
            raise DBError("Job not found.", 404)
        info = self.server.db.get_job_file_by_index(job_id, file_index)
        if info is None:
            raise DBError(f"Uploaded file #{file_index} not found for this job.", 404)
        real_path = self._safe_upload_path(info.get("file_path"))
        if real_path is None:
            raise DBError(f"Uploaded file #{file_index} is not available on disk.", 404)

        orig_name = info.get("file_name") or os.path.basename(real_path)
        dl_name = sanitize_header_filename(f"{info['code']}_{orig_name}")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "idx", "j": job_id, "i": file_index}, dl_name, query=query, head_only=head_only
        ):
            return
        self._send_download_file(real_path, dl_name, head_only=head_only)

    def _handle_download_job_files_zip(
        self,
        job_id: int,
        head_only: bool = False,
        *,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        job_info = self.server.db.get_job_file_info(job_id)
        if job_info is None:
            raise DBError("Job not found.", 404)
        all_files = self.server.db.get_job_all_files(job_id)
        if not all_files:
            raise DBError("No uploaded files available for this job.", 404)

        code_seg = sanitize_zip_segment(str(job_info["code"]), "JOB")
        zip_filename = sanitize_header_filename(f"{code_seg}_files.zip")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "zip", "j": job_id}, zip_filename, query=query, head_only=head_only
        ):
            return
        used_names: set[str] = set()
        added = 0
        total_raw_bytes = 0

        with tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024) as spool:
            with zipfile.ZipFile(spool, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in all_files:
                    real_path = self._safe_upload_path(item.get("file_path"))
                    if real_path is None:
                        continue
                    try:
                        fsize = os.path.getsize(real_path)
                    except OSError:
                        continue
                    if total_raw_bytes + fsize > MAX_BATCH_ZIP_BYTES:
                        raise DBError("Selected files exceed the 120 MB batch ZIP limit.", 413)
                    total_raw_bytes += fsize
                    orig_name = item.get("file_name") or os.path.basename(real_path)
                    try:
                        safe_orig, _ = sanitize_filename(orig_name)
                    except ValueError:
                        safe_orig = sanitize_zip_segment(orig_name, "model.stl")

                    item_copies = int(item.get("copies") or 1)
                    if item_copies > 1:
                        s_stem, s_ext = os.path.splitext(safe_orig)
                        safe_orig = f"{s_stem}_x{item_copies}{s_ext}"
                    arc_name = f"{code_seg}_{safe_orig}"
                    if arc_name in used_names:
                        stem, ext = os.path.splitext(arc_name)
                        dup_idx = 2
                        while f"{stem}_{dup_idx}{ext}" in used_names:
                            dup_idx += 1
                        arc_name = f"{stem}_{dup_idx}{ext}"
                    used_names.add(arc_name)
                    zf.write(real_path, arcname=arc_name)
                    added += 1

            if added == 0:
                raise DBError("No uploaded files available for this job.", 404)

            spool.seek(0, io.SEEK_END)
            zip_len = spool.tell()
            spool.seek(0)
            self._send_spooled_zip(spool, zip_len, zip_filename, head_only=head_only)

    def _send_spooled_zip(
        self,
        spool: Any,
        zip_len: int,
        zip_filename: str,
        *,
        head_only: bool = False,
    ) -> None:
        self.send_response(200)
        self._send_security_headers()
        self.send_header("Content-Type", "application/zip")
        self.send_header("Content-Length", str(zip_len))
        self.send_header("Content-Disposition", f'attachment; filename="{zip_filename}"')
        self.send_header("Cache-Control", "no-store")
        if self.close_connection:
            self.send_header("Connection", "close")
        try:
            self.end_headers()
            if not head_only:
                while True:
                    chunk = spool.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
            LOG.info("Connection closed during ZIP stream.")

    def _handle_download_job_sliced_file(
        self,
        job_id: int,
        head_only: bool = False,
        *,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        info = self.server.db.get_job_sliced_file_info(job_id)
        if info is None:
            raise DBError("Job not found.", 404)
        real_path = self._safe_upload_path(info.get("sliced_file_path"))
        if real_path is None:
            raise DBError("No sliced file available for this job.", 404)

        orig_name = info.get("sliced_file_name") or os.path.basename(real_path)
        code = str(info["code"])
        if orig_name.startswith(code + "_"):
            dl_name = sanitize_header_filename(orig_name)
        else:
            dl_name = sanitize_header_filename(f"{code}_{orig_name}")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "sliced", "j": job_id}, dl_name, query=query, head_only=head_only
        ):
            return
        self._send_download_file(real_path, dl_name, head_only=head_only)

    def _handle_download_batch_zip(
        self,
        *,
        batch_id: int | None,
        job_ids: list[int] | None,
        head_only: bool = False,
        query: dict[str, list[str]] | None = None,
        allow_redirect: bool = False,
    ) -> None:
        label, jobs = self.server.db.get_batch_files(batch_id=batch_id, job_ids=job_ids)
        zip_filename = sanitize_header_filename(f"musz_{label}.zip")
        if allow_redirect and self._maybe_redirect_direct_download(
            {"k": "batch", "b": batch_id, "ids": job_ids},
            zip_filename,
            query=query,
            head_only=head_only,
        ):
            return
        used_names: set[str] = set()
        added_files = 0
        total_raw_bytes = 0
        missing_notes: list[str] = []

        with tempfile.SpooledTemporaryFile(max_size=16 * 1024 * 1024) as spool:
            with zipfile.ZipFile(spool, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
                for item in jobs:
                    code_seg = sanitize_zip_segment(str(item["code"]), "JOB")
                    maker_seg = sanitize_zip_segment(str(item["maker_name"]), "maker")
                    primary_cp = int(item.get("copies") or 1)
                    item_entries: list[tuple[str | None, str | None, int]] = [
                        (item.get("file_path"), item.get("file_name"), primary_cp),
                    ]
                    for extra in self.server.db._parse_extra_files(item.get("extra_files_json")):
                        item_entries.append((extra.get("file_path"), extra.get("file_name"), int(extra.get("copies") or 1)))
                    if item.get("secondary_file_path"):
                        item_entries.append((item.get("secondary_file_path"), item.get("secondary_file_name"), primary_cp))

                    job_added = 0
                    for raw_p, raw_n, entry_cp in item_entries:
                        real_path = self._safe_upload_path(raw_p)
                        if real_path is None:
                            continue
                        try:
                            fsize = os.path.getsize(real_path)
                        except OSError:
                            continue
                        if total_raw_bytes + fsize > MAX_BATCH_ZIP_BYTES:
                            raise DBError("Selected batch files exceed the 120 MB ZIP limit.", 413)
                        total_raw_bytes += fsize
                        orig_name = raw_n or os.path.basename(real_path)
                        try:
                            safe_orig, _ = sanitize_filename(orig_name)
                        except ValueError:
                            safe_orig = sanitize_zip_segment(orig_name, "model.bin")

                        if entry_cp > 1:
                            s_stem, s_ext = os.path.splitext(safe_orig)
                            safe_orig = f"{s_stem}_x{entry_cp}{s_ext}"
                        arc_name = f"{code_seg}_{maker_seg}_{safe_orig}"
                        if arc_name in used_names:
                            stem, ext = os.path.splitext(arc_name)
                            idx = 2
                            while f"{stem}_{idx}{ext}" in used_names:
                                idx += 1
                            arc_name = f"{stem}_{idx}{ext}"
                        used_names.add(arc_name)

                        zf.write(real_path, arcname=arc_name)
                        added_files += 1
                        job_added += 1

                    if job_added == 0:
                        missing_notes.append(f"{item['code']} ({item['maker_name']}): no uploaded file (USB or purged)")

                if added_files == 0:
                    raise DBError("No uploaded files found for the selected jobs.", 404)

                if missing_notes:
                    zf.writestr(
                        "MISSING_OR_USB_JOBS.txt",
                        ("\n".join(missing_notes) + "\n").encode("utf-8"),
                    )

            spool.seek(0, io.SEEK_END)
            zip_len = spool.tell()
            spool.seek(0)
            self._send_spooled_zip(spool, zip_len, zip_filename, head_only=head_only)

    # ------------------------------------------------------------------
    # POST endpoints
    # ------------------------------------------------------------------

    def _handle_job_preview(self, job_id: int, head_only: bool = False) -> None:
        prev_str = self.server.db.get_job_preview_path(
            job_id, include_hidden=self._is_admin()
        )
        if not prev_str:
            self._send_error_json(404, "Preview not available.")
            return
        prev_path = Path(prev_str).resolve()
        uploads_root = self.server.db.uploads_dir.resolve()
        try:
            if os.path.commonpath([str(uploads_root), str(prev_path)]) != str(uploads_root):
                self._send_error_json(403, "Forbidden.")
                return
        except ValueError:
            self._send_error_json(403, "Forbidden.")
            return
        if not prev_path.is_file():
            self._send_error_json(404, "Preview not found.")
            return
        self._send_bytes(
            200,
            prev_path.read_bytes(),
            "image/png",
            extra_headers=[("Cache-Control", "private, max-age=3600")],
            head_only=head_only,
        )

    def _get_or_build_preview_stl_gz(self, real_path: str, max_tris: int) -> bytes:
        """Build and disk-cache a compact, connected gzipped binary STL for interactive 3D previews."""
        from tools.slice_worker import decimate_stl_bytes_to_binary

        snapped_tris = min(PREVIEW_TRIS_TIERS, key=lambda tier: abs(tier - max_tris))
        st = os.stat(real_path)
        cache_dir = self.server.db.data_dir / "preview_meshes"
        cache_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(cache_dir, 0o700)
        except OSError:
            pass
        path_prefix = hashlib.sha256(real_path.encode("utf-8")).hexdigest()[:12]
        key_raw = f"{real_path}:{st.st_mtime_ns}:{st.st_size}:{snapped_tris}:v3".encode("utf-8")
        cache_file = cache_dir / f"{path_prefix}_{hashlib.sha256(key_raw).hexdigest()[:16]}.stl.gz"
        if cache_file.is_file():
            try:
                return cache_file.read_bytes()
            except OSError:
                pass

        data = Path(real_path).read_bytes()
        try:
            payload = decimate_stl_bytes_to_binary(data, snapped_tris)
        except (ValueError, OverflowError, struct.error):
            raise DBError("3D preview mesh could not be generated from this file.", 422)
        if not payload or len(payload) <= 84:
            raise DBError("3D preview mesh could not be generated from this file.", 422)

        gz_bytes = gzip.compress(payload, compresslevel=6)
        tmp = cache_dir / f".{cache_file.name}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
        try:
            fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(gz_bytes)
            os.replace(str(tmp), str(cache_file))
            os.chmod(cache_file, 0o600)
        except OSError:
            try:
                os.unlink(tmp)
            except OSError:
                pass
        return gz_bytes

    def _handle_public_job_stl(
        self,
        job_id: int,
        *,
        index: int = 0,
        secondary: bool = False,
        head_only: bool = False,
    ) -> None:
        info = self.server.db.get_job_stl_info(
            job_id, index=index, secondary=secondary, include_hidden=self._is_admin()
        )
        if info is None:
            self._send_error_json(404, "3D model not available.")
            return
        real_path = self._safe_upload_path(info.get("file_path"))
        if real_path is None:
            self._send_error_json(404, "3D model not available.")
            return

        parsed = urllib.parse.urlsplit(self.path)
        query = urllib.parse.parse_qs(parsed.query)
        raw_max = (query.get("max_tris") or ["12000"])[0].strip()
        try:
            max_tris = max(2000, min(22000, int(raw_max)))
        except ValueError:
            max_tris = 12000

        gz_bytes = self._get_or_build_preview_stl_gz(real_path, max_tris)
        accept_enc = (self.headers.get("Accept-Encoding") or "").lower()
        use_gzip = "gzip" in accept_enc
        body = gz_bytes if use_gzip else gzip.decompress(gz_bytes)
        extra_headers = [
            ("Content-Disposition", "inline"),
            ("Cache-Control", "private, max-age=86400"),
            ("Vary", "Accept-Encoding"),
        ]
        if use_gzip:
            extra_headers.append(("Content-Encoding", "gzip"))
        self._send_bytes(
            200,
            body,
            "application/octet-stream",
            extra_headers=extra_headers,
            head_only=head_only,
        )

    def _handle_printer_snapshot(self, printer_id: str, head_only: bool = False) -> None:
        snap_path = self.server.db.get_printer_snapshot_path(
            printer_id, include_hidden=self._is_admin()
        )
        if snap_path is None:
            self._send_error_json(404, "Snapshot not found.")
            return
        try:
            st = snap_path.stat()
        except OSError:
            self._send_error_json(404, "Snapshot not found.")
            return
        etag = f'"snap-{st.st_mtime_ns}-{st.st_size}"'
        parsed = urllib.parse.urlsplit(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        has_version_token = bool((qs.get("t") or [""])[0].strip())
        cache_ctl = "private, max-age=300" if has_version_token else "private, no-cache"
        common_headers = [
            ("Cache-Control", cache_ctl),
            ("ETag", etag),
            ("Vary", "Cookie"),
        ]
        inm = (self.headers.get("If-None-Match") or "").strip()
        if inm and (inm == "*" or etag in [part.strip() for part in inm.split(",")]):
            self.send_response(304)
            self._send_security_headers()
            for k, v in common_headers:
                self.send_header(k, v)
            if self.close_connection:
                self.send_header("Connection", "close")
            self.end_headers()
            return
        data = snap_path.read_bytes()
        mime = "image/png" if data.startswith(PNG_MAGIC) else "image/jpeg"
        self._send_bytes(
            200,
            data,
            mime,
            extra_headers=common_headers,
            head_only=head_only,
        )

    def _handle_upload_printer_snapshot(self, printer_id: str) -> None:
        if not (self._is_admin() or self._is_snapshot_token_valid()):
            self._send_error_json(401, "Admin cookie or valid X-Snapshot-Token required.")
            return
        if not self.server.db.printer_exists(printer_id):
            raise DBError(f"Unknown printer_id '{printer_id}'.", 404)
        raw = self._read_body_limited(MAX_SNAPSHOT_BODY_BYTES)
        if not (raw.startswith(JPEG_MAGIC) or raw.startswith(PNG_MAGIC)):
            raise DBError("Snapshot body must be a valid JPEG or PNG image.", 400)

        dest_path = self.server.db.snapshots_dir / f"{printer_id}.jpg"
        tmp_path = self.server.db.snapshots_dir / f".{printer_id}.tmp.{os.getpid()}.{secrets.token_hex(4)}"
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(raw)
            os.replace(str(tmp_path), str(dest_path))
            os.chmod(dest_path, 0o600)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        ts = utc_now_iso()
        self.server.db.set_printer_snapshot_time(printer_id, ts)
        self._send_json(200, {"ok": True, "printer_id": printer_id, "updated_at": ts})

    def _sanitize_sliced_filename(self, raw_name: str) -> str:
        base = raw_name.replace("\\", "/").split("/")[-1].strip()
        if not base:
            raise DBError("sliced_file has an empty filename.", 400)
        low = base.lower()
        if low.endswith(".gcode.3mf"):
            stem = base[: -len(".gcode.3mf")]
            ext = ".gcode.3mf"
        elif low.endswith(".3mf"):
            stem = base[: -len(".3mf")]
            ext = ".3mf"
        else:
            raise DBError("sliced_file must have a .3mf or .gcode.3mf extension.", 400)
        clean_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
        clean_stem = re.sub(r"_+", "_", clean_stem).strip("._-")
        if not clean_stem:
            clean_stem = "sliced"
        clean_stem = clean_stem[:80]
        return f"{clean_stem}{ext}"

    def _handle_slicer_job_result(self, job_id: int) -> None:
        if not self._require_admin_or_slicer_token():
            return
        if self.server.db.get_job_file_info(job_id) is None:
            raise DBError("Job not found.", 404)
        self._ensure_slicer_job_access(job_id)

        content_type = self.headers.get("Content-Type", "")
        is_multipart = content_type.lower().startswith("multipart/form-data")

        fields: dict[str, Any] = {}
        files: dict[str, tuple[str, bytes]] = {}
        if is_multipart:
            raw_body = self._read_body_limited(MAX_UPLOAD_BODY_BYTES)
            try:
                fields, files = parse_multipart_form_data(content_type, raw_body)
            except ValueError as err:
                raise DBError(str(err), 400)
        else:
            fields = self._read_json_body()

        worker_pf: dict[str, Any] = {}
        raw_pf = fields.get("preflight_json")
        if raw_pf is None and not is_multipart:
            raw_pf = fields.get("preflight")
        if raw_pf not in (None, ""):
            if isinstance(raw_pf, str):
                try:
                    parsed_pf = json.loads(raw_pf)
                except Exception:
                    raise DBError("preflight_json must be valid JSON.", 400)
            elif isinstance(raw_pf, dict):
                parsed_pf = raw_pf
            else:
                raise DBError("preflight_json must be a JSON object.", 400)
            if not isinstance(parsed_pf, dict):
                raise DBError("preflight_json must decode to a JSON object.", 400)
            for k, v in parsed_pf.items():
                if k in ("preview_path", "file_path", "secondary_file_path", "sliced_file_path"):
                    continue
                worker_pf[k] = v

        existing_pf = self.server.db.get_job_preflight(job_id)
        settings = self.server.db.get_settings(include_secret=False)
        cap_min = int(settings.get("daytime_cap_hours", 3) or 3) * 60

        saved_sliced_path: Path | None = None
        safe_sliced_name: str | None = None
        saved_preview_path: Path | None = None
        auto_preview_path: str | None = None
        parsed_3mf: dict[str, Any] | None = None

        try:
            if "sliced_file" in files:
                sf_name, sf_bytes = files["sliced_file"]
                if not sf_bytes:
                    raise DBError("sliced_file is empty.", 400)
                if len(sf_bytes) > MAX_UPLOAD_BODY_BYTES:
                    raise DBError("sliced_file exceeds 30 MB limit.", 413)
                safe_sliced_name = self._sanitize_sliced_filename(sf_name)
                disk_name = f"{uuid.uuid4().hex}_{safe_sliced_name}"
                saved_sliced_path = self.server.db.uploads_dir / disk_name
                fd = os.open(str(saved_sliced_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(sf_bytes)
                os.chmod(saved_sliced_path, 0o600)

                parsed_3mf = inspect_3mf(
                    saved_sliced_path,
                    self.server.db.uploads_dir,
                    daytime_cap_minutes=cap_min,
                )
                auto_preview_path = parsed_3mf.pop("preview_path", None)

            if "preview_png" in files:
                _, png_bytes = files["preview_png"]
                if not png_bytes:
                    raise DBError("preview_png is empty.", 400)
                if len(png_bytes) > MAX_PREVIEW_BYTES:
                    raise DBError("preview_png exceeds 2 MB limit.", 413)
                if not png_bytes.startswith(PNG_MAGIC):
                    raise DBError("preview_png must be a valid PNG image.", 400)
                out_name = f"{secrets.token_hex(12)}_preview.png"
                saved_preview_path = self.server.db.uploads_dir / out_name
                fd = os.open(str(saved_preview_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(png_bytes)
                os.chmod(saved_preview_path, 0o600)
                if auto_preview_path:
                    try:
                        os.unlink(auto_preview_path)
                    except OSError:
                        pass
                    auto_preview_path = None
            elif auto_preview_path:
                saved_preview_path = Path(auto_preview_path)
                auto_preview_path = None

            preflight_patch: dict[str, Any] = {}
            if parsed_3mf:
                for k, v in parsed_3mf.items():
                    if k == "warnings":
                        continue
                    if v not in (None, ""):
                        preflight_patch[k] = v
                warns_3mf = [w for w in (parsed_3mf.get("warnings") or []) if isinstance(w, str)]
                if worker_pf.get("sliced") or worker_pf.get("est_minutes"):
                    warns_3mf = [w for w in warns_3mf if "unsliced .3mf" not in w.lower()]
                if warns_3mf:
                    preflight_patch["warnings"] = warns_3mf

            if worker_pf:
                existing_patch_warns = list(preflight_patch.get("warnings") or [])
                for k, v in worker_pf.items():
                    if k == "warnings" and isinstance(v, list):
                        for w in v:
                            if isinstance(w, str) and w and w not in existing_patch_warns:
                                existing_patch_warns.append(w)
                        preflight_patch["warnings"] = existing_patch_warns
                    else:
                        preflight_patch[k] = v

            if saved_sliced_path is not None:
                preflight_patch["sliced"] = True
                preflight_patch["estimated"] = False
            elif preflight_patch.get("sliced"):
                preflight_patch["estimated"] = False

            for keep_key in ("color_mode", "color_swap_z_mm", "swap_layer", "colors", "part_count", "parts"):
                if keep_key in existing_pf and existing_pf[keep_key] not in (None, "", []):
                    if preflight_patch.get(keep_key) in (None, "", []):
                        preflight_patch[keep_key] = existing_pf[keep_key]

            est_minutes: int | None = None
            raw_est = preflight_patch.get("est_minutes")
            if isinstance(raw_est, (int, float)) and not isinstance(raw_est, bool):
                est_int = int(round(raw_est))
                if 1 <= est_int <= 4320:
                    est_minutes = est_int
                    preflight_patch["est_minutes"] = est_int

            updated_job = self.server.db.update_job_slicer_result(
                job_id,
                preflight_patch=preflight_patch or None,
                est_minutes=est_minutes,
                daytime_cap_minutes=cap_min,
                sliced_file_path=str(saved_sliced_path) if saved_sliced_path is not None else None,
                sliced_file_name=safe_sliced_name,
                preview_path=str(saved_preview_path) if saved_preview_path is not None else None,
            )
        except Exception:
            for p in (saved_sliced_path, saved_preview_path, Path(auto_preview_path) if auto_preview_path else None):
                if p is not None:
                    try:
                        os.unlink(p)
                    except OSError:
                        pass
            raise

        self._send_json(200, {"ok": True, "job": updated_job})

    def _handle_post(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        _, route = strip_path_prefix(parsed.path)

        if route == "/api/jobs":
            self._handle_create_job()
            return
        if route == "/api/jobs/upload-part":
            self._handle_upload_part()
            return
        if route == "/api/jobs/finish-upload":
            self._handle_finish_upload()
            return

        m_cancel = re.fullmatch(r"/api/jobs/(\d+)/cancel", route)
        if m_cancel:
            body = self._read_json_body()
            job = self.server.db.cancel_job_with_token(
                int(m_cancel.group(1)),
                str(body.get("cancel_token", "")),
            )
            self._send_json(200, {"job": job})
            return

        if route == "/api/issues":
            self._handle_create_issue()
            return

        if route == "/api/admin/login":
            self._handle_admin_login()
            return

        if route == "/api/admin/logout":
            self._handle_admin_logout()
            return

        m_snap_up = re.fullmatch(r"/api/admin/printers/([A-Za-z0-9_-]+)/snapshot", route)
        if m_snap_up:
            self._handle_upload_printer_snapshot(m_snap_up.group(1))
            return

        m_slicer_res = re.fullmatch(r"/api/admin/slicer/jobs/(\d+)/result", route)
        if m_slicer_res:
            self._handle_slicer_job_result(int(m_slicer_res.group(1)))
            return

        # All remaining POST /api/admin/* require admin cookie.
        if route.startswith("/api/admin/"):
            if not self._require_admin():
                return

            m_start = re.fullmatch(r"/api/admin/jobs/(\d+)/start", route)
            if m_start:
                body = self._read_json_body()
                printer_id = str(body.get("printer_id", "")).strip()
                if not printer_id:
                    raise DBError("printer_id is required.", 400)
                est_min = body.get("est_minutes")
                result = self.server.db.start_job(
                    int(m_start.group(1)),
                    printer_id=printer_id,
                    est_minutes=est_min,
                )
                self._send_json(200, result)
                return

            m_status = re.fullmatch(r"/api/admin/jobs/(\d+)/status", route)
            if m_status:
                body = self._read_json_body()
                status = str(body.get("status", "")).strip()
                if not status:
                    raise DBError("status is required.", 400)
                clear_printer = body.get("clear_printer")
                if clear_printer is not None and not isinstance(clear_printer, bool):
                    raise DBError("clear_printer must be a boolean.", 400)
                result = self.server.db.update_job_status(
                    int(m_status.group(1)),
                    status,
                    est_minutes=body.get("est_minutes"),
                    clear_printer=clear_printer,
                    printer_status=body.get("printer_status"),
                    manual_completion=body.get("manual_completion") is True,
                )
                self._send_json(200, result)
                return

            if route == "/api/admin/batches":
                body = self._read_json_body()
                printer_id = str(body.get("printer_id", "")).strip()
                if not printer_id:
                    raise DBError("printer_id is required.", 400)
                result = self.server.db.create_batch(
                    printer_id=printer_id,
                    resin=str(body.get("resin", "")),
                    job_ids=body.get("job_ids"),
                    est_minutes=body.get("est_minutes"),
                )
                self._send_json(201, result)
                return

            m_stage = re.fullmatch(r"/api/admin/batches/(\d+)/stage", route)
            if m_stage:
                body = self._read_json_body()
                status = str(body.get("status", "")).strip()
                if not status:
                    raise DBError("status is required.", 400)
                free_printer = bool(body.get("free_printer", False))
                result = self.server.db.transition_batch_stage(
                    int(m_stage.group(1)),
                    status,
                    est_minutes=body.get("est_minutes"),
                    free_printer=free_printer,
                    manual_completion=body.get("manual_completion") is True,
                )
                self._send_json(200, result)
                return

            if route == "/api/admin/printers":
                body = self._read_json_body()
                printer = self.server.db.create_printer(
                    name=str(body.get("name", "")),
                    track=str(body.get("track", "")).strip(),
                    model=str(body.get("model", "")),
                    material=str(body.get("material", "")),
                    printer_id=body.get("id"),
                    notes=str(body.get("notes", "")),
                )
                self._send_json(201, {"printer": printer})
                return

            m_issue = re.fullmatch(r"/api/admin/issues/(\d+)/resolve", route)
            if m_issue:
                issue = self.server.db.resolve_issue(int(m_issue.group(1)))
                self._send_json(200, {"issue": issue})
                return

        self._send_error_json(404, "Route not found.")

    def _upload_part_path(self, token: Any) -> Path:
        if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
            raise DBError("Invalid upload session. Start the upload again.", 400)
        digest = hashlib.sha256(token.encode()).hexdigest()
        return self.server.upload_parts_dir / f"{digest}.part"

    def _handle_upload_part(self) -> None:
        if not self.server.db.get_settings(include_secret=False)["intake_open"]:
            raise DBError("Print submissions are closed. No new prints will be accepted.", 403)
        content_type = self.headers.get("Content-Type", "")
        raw = self._read_body_limited(UPLOAD_CHUNK_BYTES + 4096)
        try:
            fields, files = parse_multipart_form_data(content_type, raw)
            offset = int(fields["offset"])
            total = int(fields["total"])
            _, data = files["part"]
        except (ValueError, KeyError):
            raise DBError("The server received an incomplete upload part. Try again.", 400) from None
        path = self._upload_part_path(fields.get("token"))
        if total < 1 or total > MAX_JOB_MULTIPART_BYTES:
            raise DBError("The upload exceeds the size limit.", 413)
        if (
            not 0 <= offset < total or offset % UPLOAD_CHUNK_BYTES != 0
            or len(data) != min(UPLOAD_CHUNK_BYTES, total - offset)
        ):
            raise DBError("The server received an incomplete upload part. Try again.", 400)

        with self.server.upload_parts_lock:
            if not path.exists():
                if offset != 0:
                    raise DBError("The upload session expired. Start the upload again.", 410)
                if len(self.server.purge_upload_parts()) >= UPLOAD_PARTS_LIMIT:
                    raise DBError("The upload service is busy. Try again in a few minutes.", 503)
                with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as file:
                    file.write(UPLOAD_HEADER.pack(total))
            with path.open("r+b") as file:
                if file.read(UPLOAD_HEADER.size) != UPLOAD_HEADER.pack(total):
                    raise DBError("The upload size changed. Start the upload again.", 409)
                end = file.seek(0, os.SEEK_END) - UPLOAD_HEADER.size
                if offset == end:
                    try:
                        file.write(data)
                        file.flush()
                    except OSError:
                        file.truncate(UPLOAD_HEADER.size + end)
                        raise
                    end += len(data)
                elif offset < end:
                    file.seek(UPLOAD_HEADER.size + offset)
                    if offset + len(data) > end or file.read(len(data)) != data:
                        raise DBError("The upload changed. Start the upload again.", 409)
                else:
                    raise DBError("The upload has a missing part. Start the upload again.", 409)
                os.utime(path)

        self._send_json(200, {"received": end})

    def _handle_finish_upload(self) -> None:
        if not self.server.db.get_settings(include_secret=False)["intake_open"]:
            raise DBError("Print submissions are closed. No new prints will be accepted.", 403)
        payload = self._read_json_body()
        token = payload.get("token")
        path = self._upload_part_path(token)
        content_type = payload.get("content_type")
        if not isinstance(content_type, str) or not content_type.startswith("multipart/form-data;"):
            raise DBError("The upload format is invalid. Start the upload again.", 400)

        with self.server.upload_parts_lock:
            existing = self.server.db.get_upload_receipt(token)
            if path in self.server.finishing_uploads or existing is not None:
                raw = None
            elif not path.is_file():
                raise DBError("The upload session expired. Start the upload again.", 410)
            else:
                with path.open("rb") as file:
                    header = file.read(UPLOAD_HEADER.size)
                    total = UPLOAD_HEADER.unpack(header)[0] if len(header) == UPLOAD_HEADER.size else 0
                    if not 0 < total <= MAX_JOB_MULTIPART_BYTES or path.stat().st_size != UPLOAD_HEADER.size + total:
                        raise DBError("The upload has a missing part. Start the upload again.", 409)
                    raw = file.read(total)
                self.server.finishing_uploads.add(path)

        if existing is not None:
            self._send_json(200, existing)
            return
        if raw is None:
            self._send_json(202, {"pending": True})
            return
        try:
            self._handle_create_job(content_type=content_type, raw_upload=raw, upload_token=token)
        finally:
            with self.server.upload_parts_lock:
                self.server.finishing_uploads.discard(path)
                if self.server.db.get_upload_receipt(token) is not None:
                    path.unlink(missing_ok=True)

    def _handle_create_job(
        self, *, content_type: str | None = None, raw_upload: bytes | None = None,
        upload_token: str | None = None,
    ) -> None:
        client_ip = self._client_ip()
        settings = self.server.db.get_settings(include_secret=True)
        if not settings["intake_open"]:
            raise DBError("Print submissions are closed. No new prints will be accepted.", 403)

        content_type = content_type or self.headers.get("Content-Type", "")
        is_multipart = content_type.lower().startswith("multipart/form-data")

        uploaded_file_name: str | None = None
        uploaded_file_bytes: bytes | None = None
        uploaded_file2_name: str | None = None
        uploaded_file2_bytes: bytes | None = None
        uploaded_extra_files: list[tuple[int, str, bytes]] = []

        if is_multipart:
            raw_body = raw_upload if raw_upload is not None else self._read_body_limited(MAX_JOB_MULTIPART_BYTES)
            try:
                fields, files = parse_multipart_form_data(content_type, raw_body)
            except (ValueError, TypeError):
                raise DBError("The server received an incomplete upload. Try again.", 400) from None
            payload: dict[str, Any] = dict(fields)
            if "file" in files:
                uploaded_file_name, uploaded_file_bytes = files["file"]
            if "file2" in files:
                uploaded_file2_name, uploaded_file2_bytes = files["file2"]
            raw_extras: list[tuple[int, str, bytes]] = []
            for fkey, (ef_name, ef_bytes) in files.items():
                m_ex = re.fullmatch(r"extra_file_(\d+)", fkey)
                if m_ex:
                    raw_extras.append((int(m_ex.group(1)), ef_name, ef_bytes))
            raw_extras.sort(key=lambda item: item[0])
            uploaded_extra_files = raw_extras
        else:
            payload = self._read_json_body()

        # Verify station code BEFORE burning rate limit? No — check station code,
        # and enforce rate limit on submissions so spam cannot flood queue.
        if not self.server.db.verify_station_code(payload.get("station_code")):
            raise DBError("Invalid station code.", 403)

        if not self.server.submit_limiter.allow_and_record(client_ip):
            raise DBError(
                "Rate limit exceeded: max 6 submissions per 10 minutes.", 429
            )

        track = str(payload.get("track", "")).strip().lower()
        if track == "sla" and not parse_bool_field(payload.get("resin_rules_ok")):
            raise DBError(
                "Formlabs SLA jobs require resin_rules_ok confirmation.", 400
            )

        color_mode = str(payload.get("color_mode", "") or "single").strip().lower() or "single"
        secondary_material = str(payload.get("secondary_material", "") or "").strip()
        swap_z_raw = payload.get("color_swap_z_mm")
        color_swap_z_mm: float | None = None
        if swap_z_raw not in (None, ""):
            try:
                if isinstance(swap_z_raw, bool):
                    raise ValueError()
                color_swap_z_mm = float(swap_z_raw)
            except (TypeError, ValueError):
                raise DBError("color_swap_z_mm must be a valid number.", 400)

        est_minutes_raw = payload.get("est_minutes")
        est_minutes: int | None = None
        if est_minutes_raw not in (None, ""):
            try:
                if isinstance(est_minutes_raw, bool):
                    raise ValueError()
                est_minutes = int(est_minutes_raw)
            except (TypeError, ValueError):
                raise DBError("est_minutes must be an integer.", 400)

        delivery_mode = str(payload.get("delivery_mode", "")).strip().lower()
        if not delivery_mode:
            delivery_mode = "upload" if uploaded_file_bytes is not None else "usb"

        if is_multipart and delivery_mode == "upload" and not uploaded_file_bytes:
            raise DBError("Attach a file before you submit the job.", 400)

        saved_path: Path | None = None
        safe_name: str | None = None
        file_size: int | None = None
        saved_path2: Path | None = None
        safe_name2: str | None = None
        extra_saved_paths: list[Path] = []
        extra_files_meta: list[dict[str, Any]] = []
        preview_path: str | None = None

        def _cleanup_uploads() -> None:
            for p in (preview_path, saved_path, saved_path2, *extra_saved_paths):
                if p:
                    try:
                        os.unlink(p)
                    except OSError:
                        pass

        def _bucket_for_minutes(mins: int, cap_m: int) -> str:
            return bucket_for_minutes(mins, cap_m)

        try:
            if uploaded_extra_files:
                if color_mode == "two_part":
                    raise DBError(
                        "Multi-STL batch upload is not available in two_part dual-color mode.",
                        400,
                    )
                if uploaded_file_name is None or uploaded_file_bytes is None:
                    raise DBError(
                        "Primary file is required when uploading additional STL files.",
                        400,
                    )
                if len(uploaded_extra_files) > 9 or any(
                    idx < 1 or idx > 9 for idx, _, _ in uploaded_extra_files
                ):
                    raise DBError(
                        "At most 10 STL files may be uploaded per job.",
                        400,
                    )

            total_upload_bytes = (
                (len(uploaded_file_bytes) if uploaded_file_bytes is not None else 0)
                + (len(uploaded_file2_bytes) if uploaded_file2_bytes is not None else 0)
                + sum(len(b) for _, _, b in uploaded_extra_files)
            )
            if total_upload_bytes > MAX_UPLOAD_BODY_BYTES:
                raise DBError("Combined uploaded files exceed 30 MB limit.", 413)

            if uploaded_file_name is not None and uploaded_file_bytes is not None:
                if len(uploaded_file_bytes) > MAX_UPLOAD_BODY_BYTES:
                    raise DBError("Uploaded file exceeds 30 MB limit.", 413)
                try:
                    safe_name, primary_ext = sanitize_filename(uploaded_file_name)
                except ValueError as err:
                    raise DBError(str(err), 400)
                if uploaded_extra_files and primary_ext != ".stl":
                    raise DBError(
                        "Multi-STL batch uploads only accept .stl files.",
                        400,
                    )
                if color_mode == "two_part" and primary_ext != ".stl":
                    raise DBError(
                        "Primary file must be an .stl file for two_part mode.",
                        400,
                    )

                disk_name = f"{uuid.uuid4().hex}_{safe_name}"
                saved_path = self.server.db.uploads_dir / disk_name
                fd = os.open(str(saved_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as fh:
                    fh.write(uploaded_file_bytes)
                os.chmod(saved_path, 0o600)
                file_size = len(uploaded_file_bytes)

            def _parse_copy_int(raw_val: Any, label: str = "copies") -> int:
                if raw_val in (None, ""):
                    return 1
                if isinstance(raw_val, bool):
                    raise DBError(f"{label} must be an integer between 1 and 20.", 400)
                try:
                    val_i = int(str(raw_val).strip())
                except (TypeError, ValueError):
                    raise DBError(f"{label} must be an integer between 1 and 20.", 400)
                if not (1 <= val_i <= 20):
                    raise DBError(f"{label} must be an integer between 1 and 20.", 400)
                return val_i

            parsed_file_copies: list[int] | None = None
            raw_fc = payload.get("file_copies")
            if raw_fc not in (None, ""):
                if isinstance(raw_fc, list):
                    raw_fc_list = raw_fc
                else:
                    fc_str = str(raw_fc).strip()
                    if fc_str.startswith("["):
                        try:
                            raw_fc_list = json.loads(fc_str)
                        except json.JSONDecodeError:
                            raise DBError("file_copies must be a JSON list of integers (1..20).", 400)
                    else:
                        raw_fc_list = [tok.strip() for tok in fc_str.split(",") if tok.strip()]
                if not isinstance(raw_fc_list, list) or not raw_fc_list:
                    raise DBError("file_copies must be a non-empty list of integers (1..20).", 400)
                parsed_file_copies = [_parse_copy_int(v, "file_copies") for v in raw_fc_list]

            primary_copies = (
                parsed_file_copies[0]
                if parsed_file_copies
                else _parse_copy_int(payload.get("copies"), "copies")
            )

            if uploaded_extra_files:
                for pos, (idx, ef_name, ef_bytes) in enumerate(uploaded_extra_files, start=1):
                    if len(ef_bytes) == 0:
                        raise DBError(f"Additional file (extra_file_{idx}) is empty.", 400)
                    try:
                        safe_extra_name, extra_ext = sanitize_filename(ef_name)
                    except ValueError as err:
                        raise DBError(str(err), 400)
                    if extra_ext != ".stl":
                        raise DBError(
                            f"Additional file (extra_file_{idx}) must be an .stl file.",
                            400,
                        )
                    if parsed_file_copies and pos < len(parsed_file_copies):
                        ef_copies = parsed_file_copies[pos]
                    else:
                        ef_copies = _parse_copy_int(payload.get(f"extra_copies_{idx}"), f"extra_copies_{idx}")
                    disk_extra = f"{uuid.uuid4().hex}_{safe_extra_name}"
                    extra_path = self.server.db.uploads_dir / disk_extra
                    fd_ex = os.open(str(extra_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    with os.fdopen(fd_ex, "wb") as fh:
                        fh.write(ef_bytes)
                    os.chmod(extra_path, 0o600)
                    extra_saved_paths.append(extra_path)
                    extra_files_meta.append({
                        "file_name": safe_extra_name,
                        "file_path": str(extra_path),
                        "file_size": len(ef_bytes),
                        "copies": ef_copies,
                    })

            total_plate_copies = primary_copies + sum(int(e.get("copies", 1)) for e in extra_files_meta)
            if total_plate_copies > 20:
                raise DBError("At most 20 total part copies may be submitted on one build plate.", 400)

            if color_mode == "two_part" and uploaded_file2_name is not None and uploaded_file2_bytes is not None:
                if len(uploaded_file2_bytes) == 0:
                    raise DBError("Secondary file (file2) is empty.", 400)
                if len(uploaded_file2_bytes) > MAX_UPLOAD_BODY_BYTES:
                    raise DBError("Secondary file (file2) exceeds 30 MB limit.", 413)
                try:
                    safe_name2, ext2 = sanitize_filename(uploaded_file2_name)
                except ValueError as err:
                    raise DBError(str(err), 400)
                if ext2 != ".stl":
                    raise DBError("Secondary file (file2) must be an .stl file.", 400)

                disk_name2 = f"{uuid.uuid4().hex}_{safe_name2}"
                saved_path2 = self.server.db.uploads_dir / disk_name2
                fd2 = os.open(str(saved_path2), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd2, "wb") as fh:
                    fh.write(uploaded_file2_bytes)
                os.chmod(saved_path2, 0o600)

            preflight_json: str | None = None
            time_bucket = str(payload.get("time_bucket", "")).strip()
            material_val = str(payload.get("material", ""))
            primary_mat = material_val.split("+", 1)[0].strip() if "+" in material_val else material_val.strip()
            cap_min = int(settings.get("daytime_cap_hours", 3) or 3) * 60

            if (
                saved_path is not None
                and color_mode != "two_part"
                and (extra_saved_paths or (primary_copies > 1 and saved_path.suffix.lower() == ".stl"))
            ):
                all_paths = [saved_path, *extra_saved_paths]
                all_names = [safe_name or saved_path.name, *[ef["file_name"] for ef in extra_files_meta]]
                all_copies = [primary_copies, *[int(ef.get("copies", 1)) for ef in extra_files_meta]]
                pf = inspect_multi_stl(
                    all_paths,
                    track=track,
                    daytime_cap_minutes=cap_min,
                    color_mode=color_mode,
                    color_swap_z_mm=color_swap_z_mm,
                    primary_material=primary_mat,
                    secondary_material=secondary_material,
                    part_names=all_names,
                    part_copies=all_copies,
                )
                if pf.get("ok") or pf.get("warnings"):
                    preflight_json = json.dumps(pf, ensure_ascii=False)
                if est_minutes is None and isinstance(pf.get("est_minutes"), int):
                    est_minutes = pf["est_minutes"]
                if isinstance(pf.get("est_minutes"), int):
                    time_bucket = _bucket_for_minutes(pf["est_minutes"], cap_min)
            elif saved_path is not None and saved_path.suffix.lower() == ".3mf":
                pf = inspect_3mf(saved_path, self.server.db.uploads_dir, daytime_cap_minutes=cap_min)
                preview_path = pf.pop("preview_path", None)
                if pf.get("ok") or pf.get("warnings"):
                    preflight_json = json.dumps(pf, ensure_ascii=False)
                if est_minutes is None and isinstance(pf.get("est_minutes"), int):
                    est_minutes = pf["est_minutes"]
                if isinstance(pf.get("est_minutes"), int):
                    time_bucket = _bucket_for_minutes(pf["est_minutes"], cap_min)
                elif pf.get("auto_overnight") and track == "fdm":
                    time_bucket = "overnight"
                if not material_val.strip() and pf.get("filament_type"):
                    material_val = str(pf["filament_type"])[:60]
            elif (
                color_mode == "two_part"
                and saved_path is not None
                and saved_path2 is not None
                and saved_path.suffix.lower() == ".stl"
                and saved_path2.suffix.lower() == ".stl"
            ):
                pf = inspect_dual_stl(
                    saved_path,
                    saved_path2,
                    track=track,
                    daytime_cap_minutes=cap_min,
                    primary_material=primary_mat,
                    secondary_material=secondary_material,
                    copies=primary_copies,
                )
                if pf.get("ok") or pf.get("warnings"):
                    preflight_json = json.dumps(pf, ensure_ascii=False)
                if est_minutes is None and isinstance(pf.get("est_minutes"), int):
                    est_minutes = pf["est_minutes"]
                if isinstance(pf.get("est_minutes"), int):
                    time_bucket = _bucket_for_minutes(pf["est_minutes"], cap_min)
            elif saved_path is not None and saved_path.suffix.lower() == ".stl":
                pf = inspect_stl(
                    saved_path,
                    track=track,
                    daytime_cap_minutes=cap_min,
                    color_mode=color_mode,
                    color_swap_z_mm=color_swap_z_mm,
                    primary_material=primary_mat,
                    secondary_material=secondary_material,
                )
                if pf.get("ok") or pf.get("warnings"):
                    preflight_json = json.dumps(pf, ensure_ascii=False)
                if est_minutes is None and isinstance(pf.get("est_minutes"), int):
                    est_minutes = pf["est_minutes"]
                if isinstance(pf.get("est_minutes"), int):
                    time_bucket = _bucket_for_minutes(pf["est_minutes"], cap_min)

            if track == "sla" and not preview_path and saved_path is not None and saved_path.suffix.lower() == ".stl":
                preview_path = save_sla_stl_preview([saved_path, *extra_saved_paths], self.server.db.uploads_dir)

            job, cancel_token = self.server.db.create_job(
                track=track,
                maker_name=str(payload.get("maker_name", "")),
                contact=str(payload.get("contact", "")),
                part_name=str(payload.get("part_name", "")),
                material=material_val,
                time_bucket=time_bucket,
                est_minutes=est_minutes,
                preferred_printer_id=payload.get("preferred_printer_id"),
                delivery_mode=delivery_mode,
                file_name=safe_name,
                file_path=str(saved_path) if saved_path is not None else None,
                file_size=file_size,
                preflight_json=preflight_json,
                preview_path=preview_path,
                notes=str(payload.get("notes", "")),
                color_mode=color_mode,
                secondary_material=secondary_material,
                color_swap_z_mm=color_swap_z_mm,
                secondary_file_path=str(saved_path2) if saved_path2 is not None else "",
                secondary_file_name=safe_name2 or "",
                extra_files=extra_files_meta or None,
                copies=primary_copies,
                upload_token=upload_token,
            )
        except Exception:
            _cleanup_uploads()
            raise

        self._send_json(201, {"job": job, "cancel_token": cancel_token})

    def _handle_create_issue(self) -> None:
        client_ip = self._client_ip()
        body = self._read_json_body()
        if not self.server.db.verify_station_code(body.get("station_code")):
            raise DBError("Invalid station code.", 403)
        if not self.server.issue_limiter.allow_and_record(client_ip):
            raise DBError("Too many issue reports. Please wait a few minutes.", 429)

        issue = self.server.db.create_issue(
            printer_id=body.get("printer_id"),
            reporter=str(body.get("reporter", "")),
            reason=str(body.get("reason", "")),
            job_code=body.get("job_code"),
        )
        self._send_json(201, {"issue": issue})

    def _handle_admin_login(self) -> None:
        client_ip = self._client_ip()
        if self.server.login_limiter.is_limited(client_ip):
            raise DBError(
                "Too many failed admin login attempts. Try again in 10 minutes.",
                429,
            )
        body = self._read_json_body()
        pin = str(body.get("pin", ""))
        if not verify_pin(pin, self.server.config):
            self.server.login_limiter.record(client_ip)
            raise DBError("Invalid admin PIN.", 401)

        self.server.login_limiter.clear(client_ip)
        token = sign_admin_cookie(str(self.server.config["cookie_secret"]))
        cookie_parts = [
            f"{COOKIE_NAME}={token}",
            "HttpOnly",
            "SameSite=Lax",
            "Path=/",
            f"Max-Age={COOKIE_TTL_SECONDS}",
        ]
        if self._is_https_request():
            cookie_parts.append("Secure")

        self._send_json(
            200,
            {"ok": True},
            extra_headers=[("Set-Cookie", "; ".join(cookie_parts))],
        )

    def _handle_admin_logout(self) -> None:
        cookie_parts = [
            f"{COOKIE_NAME}=",
            "HttpOnly",
            "SameSite=Lax",
            "Path=/",
            "Max-Age=0",
        ]
        if self._is_https_request():
            cookie_parts.append("Secure")
        self._send_json(
            200,
            {"ok": True},
            extra_headers=[("Set-Cookie", "; ".join(cookie_parts))],
        )

    # ------------------------------------------------------------------
    # PATCH & DELETE endpoints
    # ------------------------------------------------------------------

    def _handle_patch(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        _, route = strip_path_prefix(parsed.path)

        if not route.startswith("/api/admin/"):
            self._send_error_json(404, "Route not found.")
            return
        if not self._require_admin():
            return

        if route == "/api/admin/settings":
            body = self._read_json_body()
            settings = self.server.db.update_settings(body)
            self._send_json(200, {"settings": settings})
            return

        m_printer = re.fullmatch(r"/api/admin/printers/([A-Za-z0-9_-]+)", route)
        if m_printer:
            body = self._read_json_body()
            printer = self.server.db.update_printer(m_printer.group(1), body)
            self._send_json(200, {"printer": printer})
            return

        m_job = re.fullmatch(r"/api/admin/jobs/(\d+)", route)
        if m_job:
            body = self._read_json_body()
            has_hidden = "public_hidden" in body
            has_non_hw = "non_hardware" in body
            if not has_hidden and not has_non_hw:
                raise DBError("public_hidden or non_hardware boolean is required.", 400)
            if has_hidden and not isinstance(body["public_hidden"], bool):
                raise DBError("public_hidden must be a boolean.", 400)
            if has_non_hw and not isinstance(body["non_hardware"], bool):
                raise DBError("non_hardware must be a boolean.", 400)
            result = self.server.db.set_job_flags(
                int(m_job.group(1)),
                public_hidden=body["public_hidden"] if has_hidden else None,
                non_hardware=body["non_hardware"] if has_non_hw else None,
            )
            self._send_json(200, result)
            return

        self._send_error_json(404, "Route not found.")

    def _handle_delete(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        _, route = strip_path_prefix(parsed.path)

        if not route.startswith("/api/admin/"):
            self._send_error_json(404, "Route not found.")
            return
        if not self._require_admin():
            return

        m_printer = re.fullmatch(r"/api/admin/printers/([A-Za-z0-9_-]+)", route)
        if m_printer:
            pid = m_printer.group(1)
            self.server.db.delete_printer(pid)
            self._send_json(200, {"ok": True, "deleted_id": pid})
            return

        self._send_error_json(404, "Route not found.")


# ----------------------------------------------------------------------
# Factory & CLI entrypoint
# ----------------------------------------------------------------------


def create_server(
    *,
    host: str = "127.0.0.1",
    port: int = 5059,
    data_dir: str | Path,
    config_path: str | Path,
    static_dir: str | Path,
) -> tuple[PrintStationHTTPServer, str | None]:
    cfg_path = Path(config_path).resolve()
    cfg, generated_pin = load_or_create_config(cfg_path)
    db = PrintStationDB(data_dir)
    httpd = PrintStationHTTPServer(
        (host, port),
        db=db,
        config=cfg,
        static_dir=Path(static_dir),
    )
    return httpd, generated_pin


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    base_dir = Path(__file__).resolve().parent
    host = os.environ.get("MUSZ_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int(os.environ.get("MUSZ_PORT", "5059"))
    data_dir = Path(os.environ.get("MUSZ_DATA_DIR", str(base_dir / "data")))
    static_dir = Path(os.environ.get("MUSZ_STATIC_DIR", str(base_dir / "static")))
    config_path = Path(
        os.environ.get("MUSZ_CONFIG", str(data_dir / "config.json"))
    )

    httpd, generated_pin = create_server(
        host=host,
        port=port,
        data_dir=data_dir,
        config_path=config_path,
        static_dir=static_dir,
    )

    if generated_pin is not None:
        print(
            f"[musz-print-station] Created new admin config at {config_path.resolve()} (mode 0600).",
            file=sys.stderr,
        )
        print(
            f"[musz-print-station] Initial Admin PIN: {generated_pin}",
            file=sys.stderr,
        )

    def _handle_signal(signum: int, _frame: Any) -> None:
        LOG.info("Received signal %d; shutting down.", signum)
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    actual_host, actual_port = httpd.server_address
    LOG.info(
        "Serving mushenzhen 3D Print Station on http://%s:%d (data=%s, static=%s)",
        actual_host,
        actual_port,
        data_dir.resolve(),
        static_dir.resolve(),
    )
    try:
        httpd.serve_forever(poll_interval=0.5)
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
