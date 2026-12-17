#!/usr/bin/env python3
"""
Read-only Formlabs Dashboard Web API telemetry sync for the mushenzhen 3D Print Station.

Pure Python 3.10+ stdlib (zero pip deps).
STRICTLY READ-ONLY: only requests OAuth2 client_credentials tokens and polls
GET https://api.formlabs.com/developer/v1/printers/ to update SQLite telemetry
(printing state, ETA, layer progress, active print name, and freshness timestamp).
Never starts, cancels, or modifies print jobs or hardware state.

Usage:
  1) List Dashboard printers with saved credentials (mode 0600):
       python3 formlabs_cloud.py --config formlabs_cloud.json list
  2) Map Formlabs serial names to station printer IDs (04-ruby, 05-quartz):
       python3 formlabs_cloud.py --config formlabs_cloud.json map \
         --serial FormStudio1-ExampleRuby=04-ruby \
         --serial FormStudio1-ExampleQuartz=05-quartz
  3) Run continuous read-only telemetry poll daemon:
       python3 formlabs_cloud.py --config formlabs_cloud.json --db print_queue.sqlite3 sync
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

LOG = logging.getLogger("musz.formlabs_cloud")

DEFAULT_CA_BUNDLE = "/etc/ssl/cert.pem"
API_BASE = "https://api.formlabs.com/developer/v1"
TOKEN_URL = f"{API_BASE}/o/token/"
PRINTERS_URL = f"{API_BASE}/printers/"
USER_AGENT = "musz-print-station/1.0"

DEFAULT_CONFIG_PATH = Path(
    os.environ.get(
        "MUSZ_FORMLABS_CONFIG",
        os.path.expanduser("~/.config/musz-print-station/formlabs_cloud.json"),
    )
)
DEFAULT_DB_PATH = Path(
    os.environ.get("MUSZ_DATA_DIR", os.path.expanduser("~/musz_print_station/data"))
) / "print_queue.sqlite3"

_SENSITIVE_KEYS = frozenset(
    {
        "client_id",
        "client_secret",
        "access_token",
        "refresh_token",
        "token",
        "authorization",
        "password",
    }
)

_SLA_PROTECTED_STATUSES = frozenset({"washing", "curing", "done_clear_bed", "maintenance"})
_PRINTING_STATES = frozenset({"PRINTING", "PREPRINT", "PREHEAT", "PRECOAT", "POSTCOAT", "FINISHING"})
_ATTENTION_STATES = frozenset({
    "PAUSING", "PAUSED", "ABORTING", "ABORTED", "ERROR", "WAITING_FOR_RESOLUTION", "FIRMWARE_UPDATE",
})
_STATUS_MAX_AGE = timedelta(minutes=5)
_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
_JPEG_MAGIC = b"\xff\xd8\xff"
_MAX_IMAGE_BYTES = 5 * 1024 * 1024
_SZ_CODE_RE = re.compile(r"(?<![A-Z0-9])(SZ-\d+)(?![A-Z0-9])", re.IGNORECASE)
_VALID_GUID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def create_tls_context(*, ca_bundle: str = DEFAULT_CA_BUNDLE) -> ssl.SSLContext:
    """Build a verified TLS context, preferring /etc/ssl/cert.pem on macOS when present."""
    if ca_bundle and os.path.isfile(ca_bundle):
        ctx = ssl.create_default_context(cafile=ca_bundle)
        env_ca = os.environ.get("SSL_CERT_FILE", "").strip()
        if env_ca and os.path.isfile(env_ca) and os.path.abspath(env_ca) != os.path.abspath(ca_bundle):
            ctx.load_verify_locations(cafile=env_ca)
        return ctx
    return ssl.create_default_context()


def _redact_payload(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {
            k: ("<redacted>" if str(k).lower() in _SENSITIVE_KEYS else _redact_payload(v))
            for k, v in obj.items()
        }
    if isinstance(obj, list):
        return [_redact_payload(x) for x in obj]
    return obj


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


class FormlabsAPIClient:
    """Read-only Formlabs Dashboard Web API v1 client with automatic token refresh."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        tls_context: ssl.SSLContext | None = None,
        timeout: float = 35.0,
    ) -> None:
        self._client_id = client_id.strip()
        self._client_secret = client_secret.strip()
        if not self._client_id or not self._client_secret:
            raise ValueError("Formlabs client_id and client_secret must both be non-empty.")
        self._tls_context = tls_context or create_tls_context()
        self._timeout = timeout
        self._access_token: str | None = None
        self._expires_at: float = 0.0

    def _fetch_token(self) -> str:
        body = urllib.parse.urlencode(
            {
                "grant_type": "client_credentials",
                "client_id": self._client_id,
                "client_secret": self._client_secret,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            TOKEN_URL,
            data=body,
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout, context=self._tls_context) as resp:
                doc = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            err_text = exc.read().decode("utf-8", errors="replace")[:240]
            raise RuntimeError(f"Formlabs OAuth token request failed (HTTP {exc.code}): {err_text}") from exc

        token = str(doc.get("access_token") or "").strip()
        if not token:
            raise RuntimeError("Formlabs OAuth token response did not include access_token.")
        expires_in = int(doc.get("expires_in") or 86400)
        self._access_token = token
        self._expires_at = time.monotonic() + max(60, expires_in - 300)
        return token

    def get_token(self, *, force_refresh: bool = False) -> str:
        if force_refresh or not self._access_token or time.monotonic() >= self._expires_at:
            return self._fetch_token()
        return self._access_token

    def list_printers(self) -> list[dict[str, Any]]:
        for attempt in range(2):
            token = self.get_token(force_refresh=(attempt > 0))
            req = urllib.request.Request(
                PRINTERS_URL,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=self._timeout, context=self._tls_context) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(data, list):
                    return data
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    return data["results"]
                raise RuntimeError("Unexpected Formlabs /printers/ payload shape.")
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and attempt == 0:
                    self._access_token = None
                    continue
                if exc.code == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    raise RuntimeError(f"Formlabs API rate-limited (HTTP 429, Retry-After={retry_after}).") from exc
                err_text = exc.read().decode("utf-8", errors="replace")[:240]
                raise RuntimeError(f"Formlabs /printers/ failed (HTTP {exc.code}): {err_text}") from exc
        raise RuntimeError("Formlabs /printers/ failed after token refresh.")

    def get_latest_print(self, serial: str) -> dict[str, Any] | None:
        """Read-only fetch of the latest print run (including parts[], thumbnail, post-print photo)."""
        safe_serial = urllib.parse.quote(str(serial or "").strip(), safe="")
        if not safe_serial:
            return None
        url = f"{PRINTERS_URL}{safe_serial}/prints/?per_page=1"
        req_timeout = min(self._timeout, 20.0)
        for attempt in range(2):
            token = self.get_token(force_refresh=(attempt > 0))
            req = urllib.request.Request(
                url,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "User-Agent": USER_AGENT,
                },
                method="GET",
            )
            try:
                with urllib.request.urlopen(req, timeout=req_timeout, context=self._tls_context) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(data, list):
                    return data[0] if data and isinstance(data[0], dict) else None
                if isinstance(data, dict) and isinstance(data.get("results"), list):
                    results = data["results"]
                    return results[0] if results and isinstance(results[0], dict) else None
                return None
            except urllib.error.HTTPError as exc:
                if exc.code == 401 and attempt == 0:
                    self._access_token = None
                    continue
                if exc.code == 404:
                    return None
                if exc.code == 429:
                    retry_after = exc.headers.get("Retry-After") if exc.headers else None
                    raise RuntimeError(f"Formlabs /prints/ rate-limited (HTTP 429, Retry-After={retry_after}).") from exc
                err_text = exc.read().decode("utf-8", errors="replace")[:240]
                raise RuntimeError(f"Formlabs /prints/ failed (HTTP {exc.code}): {err_text}") from exc
        return None


def download_s3_image(
    url: str,
    *,
    tls_context: ssl.SSLContext | None = None,
    timeout: float = 15.0,
    max_bytes: int = _MAX_IMAGE_BYTES,
) -> tuple[str, bytes] | None:
    """Bounded read-only GET of a Formlabs S3 presigned PNG/JPEG without Authorization headers."""
    clean_url = str(url or "").strip()
    parsed = urllib.parse.urlsplit(clean_url)
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    safe_log_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    req = urllib.request.Request(
        clean_url,
        headers={"Accept": "image/png, image/jpeg, */*;q=0.5", "User-Agent": USER_AGENT},
        method="GET",
    )
    ctx = tls_context or create_tls_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            chunks: list[bytes] = []
            total = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    LOG.warning("Skipping oversized Formlabs image (>%d bytes) at %s.", max_bytes, safe_log_url)
                    return None
                chunks.append(chunk)
        data = b"".join(chunks)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        LOG.warning("Formlabs image download failed for %s (%s).", safe_log_url, type(exc).__name__)
        return None

    if data.startswith(_PNG_MAGIC):
        return ("image/png", data)
    if data.startswith(_JPEG_MAGIC):
        return ("image/jpeg", data)
    return None


def _clean_print_guid(value: Any) -> str | None:
    raw = str(value or "").strip()
    if raw and _VALID_GUID_RE.fullmatch(raw):
        return raw
    return None


def _extract_thumbnail_url(run: dict[str, Any] | None) -> str | None:
    if not isinstance(run, dict):
        return None
    pt = run.get("print_thumbnail")
    if isinstance(pt, dict):
        url = str(pt.get("thumbnail") or "").strip()
        return url if url.startswith("https://") else None
    if isinstance(pt, str):
        url = pt.strip()
        return url if url.startswith("https://") else None
    return None


def _extract_post_print_photo_url(run: dict[str, Any] | None) -> str | None:
    if not isinstance(run, dict):
        return None
    url = str(run.get("post_print_photo_url") or "").strip()
    return url if url.startswith("https://") else None


def _extract_part_names(run: dict[str, Any] | None) -> list[str]:
    if not isinstance(run, dict):
        return []
    raw_parts = run.get("parts")
    if not isinstance(raw_parts, list):
        return []
    names: list[str] = []
    seen: set[str] = set()
    for item in raw_parts:
        if isinstance(item, dict):
            val = item.get("display_name") or item.get("name") or item.get("file_name") or ""
        elif isinstance(item, str):
            val = item
        else:
            val = ""
        clean = " ".join(str(val).strip().split())[:120]
        if not clean:
            continue
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        names.append(clean)
        if len(names) >= 20:
            break
    return names


def _extract_sz_codes(texts: list[str]) -> list[str]:
    codes: list[str] = []
    seen: set[str] = set()
    for txt in texts:
        if not txt:
            continue
        for match in _SZ_CODE_RE.findall(str(txt)):
            code = match.upper()
            if code not in seen:
                seen.add(code)
                codes.append(code)
    return codes


def _build_subtask_name(raw_name: str, part_names: list[str]) -> str:
    clean_raw = " ".join(str(raw_name or "").strip().split())
    if clean_raw and _SZ_CODE_RE.search(clean_raw):
        return clean_raw[:140]
    if part_names:
        with_code = [p for p in part_names if _SZ_CODE_RE.search(p)]
        without_code = [p for p in part_names if not _SZ_CODE_RE.search(p)]
        ordered = with_code + without_code
        shown = ordered[:4]
        label = ", ".join(shown)
        if len(ordered) > len(shown):
            label = f"{label} (+{len(ordered) - len(shown)})"
        return label[:140]
    return clean_raw[:140]


def _merge_run_with_latest(
    base_run: dict[str, Any],
    latest_print: dict[str, Any] | None,
    *,
    allow_unmatched: bool = False,
) -> dict[str, Any]:
    merged = dict(base_run) if isinstance(base_run, dict) else {}
    if not isinstance(latest_print, dict):
        return merged
    base_guid = _clean_print_guid(merged.get("guid"))
    latest_guid = _clean_print_guid(latest_print.get("guid"))
    if base_guid and latest_guid and base_guid != latest_guid:
        return merged
    if not base_guid and not allow_unmatched:
        return merged
    for key, val in latest_print.items():
        if val not in (None, "", []):
            if key not in merged or merged.get(key) in (None, "", []):
                merged[key] = val
    if latest_print.get("parts"):
        merged["parts"] = latest_print["parts"]
    if latest_print.get("print_thumbnail") and not merged.get("print_thumbnail"):
        merged["print_thumbnail"] = latest_print["print_thumbnail"]
    if latest_print.get("post_print_photo_url") and not merged.get("post_print_photo_url"):
        merged["post_print_photo_url"] = latest_print["post_print_photo_url"]
    return merged


def _source_time(value: Any, now: datetime, *, max_skew: timedelta = timedelta(0)) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None or parsed > now + max_skew:
        return None
    return parsed.astimezone(timezone.utc)


def _utc_iso(value: datetime | None) -> str | None:
    return value.strftime("%Y-%m-%dT%H:%M:%SZ") if value else None


def _extract_printer_snapshot(
    record: dict[str, Any],
    now: datetime,
    *,
    latest_print: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Use the time of the printer report, not the time of the HTTP poll."""
    ps = record.get("printer_status")
    ps = ps if isinstance(ps, dict) else {}
    cur_run = ps.get("current_print_run")
    cur_run = cur_run if isinstance(cur_run, dict) else {}
    prev_run = record.get("previous_print_run")
    prev_run = prev_run if isinstance(prev_run, dict) else {}
    raw_status = str(ps.get("status") or "UNKNOWN").strip().upper()
    run_status = str(cur_run.get("status") or "").strip().upper()
    reported_at = _source_time(ps.get("last_modified"), now)

    enriched_prev = _merge_run_with_latest(prev_run, latest_print, allow_unmatched=not bool(prev_run))
    finished_at = (
        _source_time(enriched_prev.get("print_finished_at"), now)
        if str(enriched_prev.get("status") or "").upper() == "FINISHED"
        else None
    )

    mapped_status = None
    if raw_status in _ATTENTION_STATES or run_status in _ATTENTION_STATES:
        mapped_status = "maintenance"
    elif raw_status in _PRINTING_STATES or run_status in _PRINTING_STATES:
        mapped_status = "printing"
    elif raw_status in ("FINISHED", "PRINT_FINISHED") or run_status == "FINISHED":
        mapped_status = "done_clear_bed"
    elif raw_status in ("IDLE", "READY", "READY_TO_PRINT"):
        mapped_status = "free"
    elif (
        not cur_run and ps.get("build_platform_contents") == "BUILD_PLATFORM_CONTENTS_POST_PRINT"
        and finished_at and reported_at and finished_at <= reported_at
    ):
        # Form Studio can report UNKNOWN while its platform still reports a finished print.
        mapped_status = "done_clear_bed"

    remaining_minutes = None
    ends_at = None
    layer_num = None
    total_layer_num = None
    percent = None
    if mapped_status == "printing":
        raw_layer = cur_run.get("currently_printing_layer")
        raw_total = cur_run.get("layer_count")
        if isinstance(raw_layer, (int, float)) and raw_layer >= 0:
            layer_num = int(raw_layer)
        if isinstance(raw_total, (int, float)) and raw_total > 0:
            total_layer_num = int(raw_total)
        rem_ms = cur_run.get("estimated_time_remaining_ms")
        est_ms = cur_run.get("estimated_duration_ms")
        elap_ms = cur_run.get("elapsed_duration_ms")
        if isinstance(rem_ms, (int, float)) and rem_ms > 0:
            remaining_minutes = max(1, int(math.ceil(rem_ms / 60000.0)))
            if reported_at:
                ends_at = _utc_iso(reported_at + timedelta(milliseconds=rem_ms))
        if total_layer_num and layer_num is not None:
            percent = max(0, min(100, int(round(100 * layer_num / total_layer_num))))
        elif isinstance(est_ms, (int, float)) and est_ms > 0 and isinstance(elap_ms, (int, float)):
            percent = max(0, min(100, int(round(100 * elap_ms / est_ms))))

    # Enrich part names, SZ-XXX codes, print_guid, and PreForm thumbnail URL without
    # altering UNKNOWN status freshness semantics (updated_at remains None for UNKNOWN).
    if cur_run:
        latest_is_printing = (
            isinstance(latest_print, dict)
            and str(latest_print.get("status") or "").strip().upper() in _PRINTING_STATES
        )
        active_run = _merge_run_with_latest(cur_run, latest_print, allow_unmatched=latest_is_printing)
    elif mapped_status == "free":
        active_run = {}
    else:
        active_run = enriched_prev

    part_names = _extract_part_names(active_run)
    raw_run_name = str(active_run.get("name") or "").strip()
    job_codes = _extract_sz_codes([raw_run_name, *part_names])
    subtask_name = _build_subtask_name(raw_run_name, part_names) if active_run else ""
    print_guid = _clean_print_guid(active_run.get("guid")) if active_run else None
    thumbnail_url = _extract_thumbnail_url(active_run) if print_guid else None

    finished_guid = _clean_print_guid(enriched_prev.get("guid")) if finished_at else None
    post_print_photo_url = _extract_post_print_photo_url(enriched_prev) if finished_at else None
    finished_part_names = _extract_part_names(enriched_prev) if finished_at else []
    finished_job_codes = (
        _extract_sz_codes([str(enriched_prev.get("name") or ""), *finished_part_names])
        if finished_at
        else []
    )

    updated_at = _utc_iso(reported_at) if mapped_status else None
    telemetry = {
        "source": "formlabs_cloud",
        "printer_status": mapped_status if updated_at else None,
        "gcode_state": "RUNNING" if mapped_status == "printing" else raw_status,
        "raw_status": raw_status,
        "ready_to_print": ps.get("ready_to_print"),
        "percent": percent,
        "remaining_minutes": remaining_minutes,
        "estimated_end_at": ends_at,
        "layer_num": layer_num,
        "total_layer_num": total_layer_num,
        "subtask_name": subtask_name,
        "subtask_id": print_guid,
        "print_guid": print_guid,
        "job_code": job_codes[0] if job_codes else None,
        "job_codes": job_codes,
        "part_names": part_names,
        "machine_type_id": record.get("machine_type_id") or "",
        "last_print_finished_at": _utc_iso(finished_at),
        "updated_at": updated_at,
    }
    return {
        "telemetry": telemetry,
        "confirmed": bool(mapped_status and reported_at and now - reported_at <= _STATUS_MAX_AGE),
        "ends_at": ends_at,
        "print_guid": print_guid,
        "thumbnail_url": thumbnail_url,
        "finished_guid": finished_guid,
        "finished_at": finished_at,
        "post_print_photo_url": post_print_photo_url,
        "finished_job_codes": finished_job_codes,
    }


def _is_printer_or_codes_hidden(
    con: sqlite3.Connection,
    printer_id: str,
    candidate_codes: list[str],
) -> bool:
    """Return True if the printer or any candidate SZ-XXX code matches a public_hidden=1 job."""
    try:
        hidden_rows = con.execute(
            "SELECT id, code FROM jobs WHERE COALESCE(public_hidden, 0) != 0"
        ).fetchall()
    except sqlite3.OperationalError:
        return False
    if not hidden_rows:
        return False
    hidden_ids = {int(r[0]) for r in hidden_rows}
    hidden_codes = {str(r[1]).strip().upper() for r in hidden_rows if r[1]}
    if candidate_codes and ({c.upper() for c in candidate_codes} & hidden_codes):
        return True
    p_row = con.execute(
        "SELECT active_job_id, active_batch_id FROM printers WHERE id = ?",
        (printer_id,),
    ).fetchone()
    if p_row is not None:
        active_job_id, active_batch_id = p_row
        if active_job_id in hidden_ids:
            return True
        if active_batch_id is not None:
            bh = con.execute(
                "SELECT 1 FROM jobs WHERE batch_id = ? AND COALESCE(public_hidden, 0) != 0 LIMIT 1",
                (active_batch_id,),
            ).fetchone()
            if bh is not None:
                return True
    linked = con.execute(
        "SELECT 1 FROM jobs WHERE printer_id = ? AND COALESCE(public_hidden, 0) != 0 "
        "AND status IN ('queued', 'printing', 'washing', 'curing') LIMIT 1",
        (printer_id,),
    ).fetchone()
    return linked is not None


def _write_snapshot_atomic(snapshots_dir: Path, printer_id: str, data: bytes) -> Path:
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    dest_path = snapshots_dir / f"{printer_id}.jpg"
    tmp_path = snapshots_dir / f".{printer_id}.tmp.{os.getpid()}.{secrets.token_hex(4)}"
    fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(str(tmp_path), str(dest_path))
        os.chmod(dest_path, 0o600)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise
    return dest_path


def _apply_formlabs_telemetry_to_db(
    db_path: Path,
    printer_id: str,
    record: dict[str, Any],
    *,
    now: datetime | None = None,
    latest_print: dict[str, Any] | None = None,
    image_fetcher: Callable[[str], tuple[str, bytes] | None] | None = None,
    cache_post_print_photo: bool = True,
    snapshots_dir: Path | None = None,
) -> dict[str, Any]:
    ts = now or datetime.now(timezone.utc)
    snap = _extract_printer_snapshot(record, ts, latest_print=latest_print)
    telemetry = snap["telemetry"]
    snap_dir = snapshots_dir or (db_path.parent / "snapshots")

    need_thumbnail = False
    need_post_photo = False
    print_guid = snap.get("print_guid")
    thumbnail_url = snap.get("thumbnail_url")
    finished_guid = snap.get("finished_guid")
    finished_at_dt: datetime | None = snap.get("finished_at")
    post_photo_url = snap.get("post_print_photo_url")
    finished_job_codes: list[str] = list(snap.get("finished_job_codes") or [])

    with closing(sqlite3.connect(str(db_path), timeout=5.0)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        cols = {r[1] for r in con.execute("PRAGMA table_info(printers)").fetchall()}
        has_snap_col = "snapshot_updated_at" in cols
        has_plate_clear_col = "plate_cleared_at" in cols
        sel_cols = ["status", "telemetry_json"]
        if has_snap_col:
            sel_cols.append("snapshot_updated_at")
        if has_plate_clear_col:
            sel_cols.append("plate_cleared_at")
        r0 = con.execute(
            f"SELECT {', '.join(sel_cols)} FROM printers WHERE id = ?",
            (printer_id,),
        ).fetchone()
        if r0 is None:
            return snap
        row_map = dict(zip(sel_cols, r0))
        db_status = row_map["status"]
        previous_json = row_map["telemetry_json"]
        existing_snap_raw = row_map.get("snapshot_updated_at")
        existing_cleared_raw = row_map.get("plate_cleared_at")
        try:
            previous = json.loads(previous_json or "{}")
        except json.JSONDecodeError:
            previous = {}
        previous = previous if isinstance(previous, dict) else {}

        prev_photo_guid = _clean_print_guid(previous.get("post_print_photo_guid"))
        if prev_photo_guid:
            telemetry["post_print_photo_guid"] = prev_photo_guid

        previous_finished_at = _source_time(previous.get("last_print_finished_at"), ts)
        finished_at = _source_time(telemetry["last_print_finished_at"], ts)
        new_finish = bool(finished_at and (not previous_finished_at or finished_at > previous_finished_at))
        if previous_finished_at and not new_finish:
            telemetry["last_print_finished_at"] = _utc_iso(previous_finished_at)

        mapped_status = telemetry["printer_status"]
        if (
            snap["confirmed"] and mapped_status == "free" and previous.get("printer_status") == "printing"
            and new_finish and finished_at and ts - finished_at <= _STATUS_MAX_AGE
        ):
            mapped_status = telemetry["printer_status"] = "done_clear_bed"

        fields = ["telemetry_json = ?", "telemetry_updated_at = ?"]
        values: list[Any] = [json.dumps(telemetry, ensure_ascii=False), telemetry["updated_at"]]

        if snap["confirmed"]:
            state_changed = mapped_status != previous.get("printer_status")
            if mapped_status == "printing":
                fields.append("status = ?")
                values.append(mapped_status)
                if snap["ends_at"]:
                    fields.append("ends_at = ?")
                    values.append(snap["ends_at"])
            elif (
                mapped_status == "done_clear_bed"
                and (db_status == "printing" or (state_changed and db_status not in _SLA_PROTECTED_STATUSES))
            ) or (
                state_changed and mapped_status == "free" and db_status not in _SLA_PROTECTED_STATUSES
            ):
                fields.extend(("status = ?", "ends_at = NULL"))
                values.append(mapped_status)
            elif state_changed and mapped_status == "maintenance" and db_status not in ("washing", "curing"):
                fields.append("status = ?")
                values.append(mapped_status)
        elif (
            db_status == "printing"
            and mapped_status is None
            and new_finish
            and finished_at is not None
            and ts - finished_at <= timedelta(minutes=15)
        ):
            # Form Studio 1 units without build-platform sensing (e.g. 04-ruby)
            # jump straight to status=UNKNOWN once a print finishes; clear the
            # stale printing status without emitting a misleading Live timestamp.
            fields.extend(("status = ?", "ends_at = NULL"))
            values.append("done_clear_bed")

        if has_plate_clear_col and existing_cleared_raw:
            existing_cleared_at = _source_time(existing_cleared_raw, ts, max_skew=timedelta(minutes=2))
            if mapped_status == "printing" or (
                new_finish
                and finished_at is not None
                and (existing_cleared_at is None or finished_at > existing_cleared_at)
            ):
                fields.append("plate_cleared_at = NULL")

        con.execute(f"UPDATE printers SET {', '.join(fields)} WHERE id = ?", (*values, printer_id))

        if image_fetcher is not None and print_guid and thumbnail_url:
            try:
                cached = con.execute(
                    "SELECT 1 FROM bambu_print_previews WHERE printer_id = ? AND task_id = ?",
                    (printer_id, print_guid),
                ).fetchone()
                need_thumbnail = cached is None
            except sqlite3.OperationalError:
                need_thumbnail = False

        if (
            image_fetcher is not None
            and cache_post_print_photo
            and has_snap_col
            and post_photo_url
            and finished_guid
            and finished_at_dt is not None
        ):
            existing_snap_at = _source_time(existing_snap_raw, ts, max_skew=timedelta(minutes=2))
            snap_file = snap_dir / f"{printer_id}.jpg"
            already_cached_same = prev_photo_guid == finished_guid and snap_file.is_file()
            external_is_fresher = existing_snap_at is not None and existing_snap_at >= finished_at_dt
            if not already_cached_same and not external_is_fresher:
                if not _is_printer_or_codes_hidden(con, printer_id, finished_job_codes):
                    need_post_photo = True

    thumbnail_cached = False
    if need_thumbnail and image_fetcher is not None and print_guid and thumbnail_url:
        fetched = image_fetcher(thumbnail_url)
        if fetched is not None:
            mime_type, img_bytes = fetched
            with closing(sqlite3.connect(str(db_path), timeout=5.0)) as con, con:
                con.execute("BEGIN IMMEDIATE")
                updated = con.execute(
                    """
                    INSERT INTO bambu_print_previews
                        (printer_id, task_id, mime_type, image, weight_g, filament_colors_json)
                    SELECT id, ?, ?, ?, NULL, NULL
                    FROM printers
                    WHERE id = ? AND json_extract(telemetry_json, '$.subtask_id') = ?
                    ON CONFLICT(printer_id) DO UPDATE SET
                        task_id = excluded.task_id,
                        mime_type = excluded.mime_type,
                        image = excluded.image,
                        weight_g = excluded.weight_g,
                        filament_colors_json = excluded.filament_colors_json
                    """,
                    (print_guid, mime_type, img_bytes, printer_id, print_guid),
                )
                thumbnail_cached = updated.rowcount == 1

    post_photo_cached = False
    if (
        need_post_photo
        and image_fetcher is not None
        and post_photo_url
        and finished_guid
        and finished_at_dt is not None
    ):
        fetched_photo = image_fetcher(post_photo_url)
        if fetched_photo is not None:
            _, photo_bytes = fetched_photo
            with closing(sqlite3.connect(str(db_path), timeout=5.0)) as con, con:
                con.execute("BEGIN IMMEDIATE")
                recheck = con.execute(
                    "SELECT snapshot_updated_at, telemetry_json FROM printers WHERE id = ?",
                    (printer_id,),
                ).fetchone()
                if recheck is not None:
                    cur_snap_at = _source_time(recheck[0], ts, max_skew=timedelta(minutes=2))
                    if (cur_snap_at is None or cur_snap_at < finished_at_dt) and not _is_printer_or_codes_hidden(
                        con, printer_id, finished_job_codes
                    ):
                        _write_snapshot_atomic(snap_dir, printer_id, photo_bytes)
                        try:
                            cur_tel = json.loads(recheck[1] or "{}")
                        except json.JSONDecodeError:
                            cur_tel = {}
                        if not isinstance(cur_tel, dict):
                            cur_tel = {}
                        cur_tel["post_print_photo_guid"] = finished_guid
                        con.execute(
                            "UPDATE printers SET snapshot_updated_at = ?, telemetry_json = ? WHERE id = ?",
                            (_utc_iso(finished_at_dt), json.dumps(cur_tel, ensure_ascii=False), printer_id),
                        )
                        telemetry["post_print_photo_guid"] = finished_guid
                        post_photo_cached = True

    snap["thumbnail_cached"] = thumbnail_cached
    snap["post_photo_cached"] = post_photo_cached
    return snap


def _load_config(config_path: Path) -> dict[str, Any]:
    if not config_path.is_file():
        raise RuntimeError(f"Formlabs config missing at {config_path}.")
    return json.loads(config_path.read_text(encoding="utf-8"))


def cmd_list(config_path: Path) -> None:
    cfg = _load_config(config_path)
    client = FormlabsAPIClient(cfg["client_id"], cfg["client_secret"])
    printers = client.list_printers()
    print(f"Found {len(printers)} Formlabs printer(s):")
    for p in printers:
        ps = p.get("printer_status") or {}
        grp = (p.get("group") or {}).get("name") or ""
        cur = ps.get("current_print_run") or {}
        print(
            f"  - serial={p.get('serial')}  group={grp!r}  alias={p.get('alias')!r}  "
            f"status={ps.get('status')}  printing={bool(cur)}"
        )


def cmd_map(mappings: list[str], config_path: Path) -> None:
    cfg = _load_config(config_path)
    smap = dict(cfg.get("serial_map") or {})
    for item in mappings:
        if "=" not in item:
            raise ValueError(f"Expected SERIAL=PRINTER_ID, got: {item}")
        serial, pid = item.split("=", 1)
        smap[serial.strip()] = pid.strip()
    cfg["serial_map"] = smap
    cfg["updated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    _save_config(config_path, cfg)
    print("Updated serial_map:", json.dumps(smap, indent=2))


def sync_loop(
    config_path: Path,
    db_path: Path,
    *,
    interval_seconds: float = 60.0,
    once: bool = False,
    stop_event: threading.Event | None = None,
    client: FormlabsAPIClient | None = None,
    image_fetcher: Callable[[str], tuple[str, bytes] | None] | None = None,
    cache_post_print_photo: bool = True,
) -> int:
    cfg = _load_config(config_path)
    serial_map: dict[str, str] = cfg.get("serial_map") or {}
    if not serial_map:
        raise RuntimeError("Formlabs config requires a non-empty serial_map.")
    api = client or FormlabsAPIClient(cfg["client_id"], cfg["client_secret"])
    tls_ctx = getattr(api, "_tls_context", None)
    fetcher = image_fetcher or (lambda url: download_s3_image(url, tls_context=tls_ctx))
    stop = stop_event or threading.Event()
    updated_count = 0

    LOG.info(
        "Starting read-only Formlabs Cloud telemetry sync for %d printer(s) (interval=%.0fs).",
        len(serial_map),
        interval_seconds,
    )

    while not stop.is_set():
        try:
            printers = api.list_printers()
            by_serial = {str(p.get("serial") or ""): p for p in printers if isinstance(p, dict)}
            cycle_hits = 0
            confirmed = 0
            for serial, printer_id in serial_map.items():
                rec = by_serial.get(serial)
                if rec is None:
                    LOG.warning("No Formlabs record for %s.", printer_id)
                    continue
                latest_print: dict[str, Any] | None = None
                if hasattr(api, "get_latest_print"):
                    try:
                        latest_print = api.get_latest_print(serial)
                    except Exception as p_exc:
                        LOG.warning("Formlabs /prints/ lookup failed for %s: %s", printer_id, p_exc)
                result = _apply_formlabs_telemetry_to_db(
                    db_path,
                    printer_id,
                    rec,
                    latest_print=latest_print,
                    image_fetcher=fetcher,
                    cache_post_print_photo=cache_post_print_photo,
                )
                confirmed += int(result["confirmed"])
                cycle_hits += 1
                updated_count += 1
            LOG.info("Read %d/%d Formlabs records. Current status for %d printers.", cycle_hits, len(serial_map), confirmed)
        except Exception as exc:
            LOG.warning("Formlabs Cloud poll error: %s", exc)
            if once:
                raise
        if once:
            break
        stop.wait(interval_seconds)

    return updated_count


def main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    ap = argparse.ArgumentParser(description="Read-only Formlabs Cloud telemetry sync for mushenzhen 3D Print Station.")
    ap.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    p_map = sub.add_parser("map")
    p_map.add_argument("--serial", action="append", required=True, help="SERIAL=PRINTER_ID")

    p_sync = sub.add_parser("sync")
    p_sync.add_argument("--interval", type=float, default=60.0)
    p_sync.add_argument("--once", action="store_true")

    args = ap.parse_args(argv)
    if args.cmd == "list":
        cmd_list(args.config)
    elif args.cmd == "map":
        cmd_map(args.serial, args.config)
    elif args.cmd == "sync":
        sync_loop(args.config, args.db, interval_seconds=args.interval, once=args.once)


if __name__ == "__main__":
    main()
