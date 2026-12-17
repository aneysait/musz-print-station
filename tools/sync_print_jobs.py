#!/usr/bin/env python3
"""Automatically download new mushenzhen Print Station uploads to a local folder.

Runs as a lightweight macOS/Linux sync daemon:
- Polls the Print Station VPS SQLite queue every N seconds over SSH.
- Automatically rides the active macOS SOCKS5 proxy when enabled and
  falls back to direct SSH if the proxy is off or unreachable.
- Streams files with zstd (or gzip fallback) and exact byte-offset resume into a
  hidden .incoming directory, then atomically moves completed files into
  ~/PrintStation/ (outside macOS TCC-protected ~/Downloads).
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from typing import Any
from zoneinfo import ZoneInfo
import zlib

DEFAULT_SSH_HOST = os.environ.get("MUSZ_VPS_HOST", "print-station-vps")
DEFAULT_REMOTE_DB = "/home/musz/musz_print_station/data/print_queue.sqlite3"
DEFAULT_REMOTE_UPLOADS = "/home/musz/musz_print_station/data/uploads"
DEFAULT_OUT_DIR = Path.home() / "PrintStation"
DEFAULT_STATE_PATH = Path.home() / "Library" / "Application Support" / "musz-print-station" / "sync_state.json"
DEFAULT_LOCK_PATH = Path.home() / "Library" / "Application Support" / "musz-print-station" / "sync.lock"
DEFAULT_SSH_CONFIG = Path.home() / ".ssh" / "config"
DEFAULT_STATUSES = ("queued", "printing")

VENUE_TZ = ZoneInfo("Asia/Shanghai")
VENUE_OPEN_HOUR = 9
VENUE_CLOSE_HOUR = 21

LOCAL_ZSTD_CANDIDATES = ("/opt/homebrew/bin/zstd", "/usr/local/bin/zstd", "zstd")

REMOTE_POLL_SCRIPT = r"""
import json, os, sqlite3, sys

db_path, uploads_root, statuses_csv, include_sliced_s = sys.argv[1:5]
statuses = [s.strip() for s in statuses_csv.split(",") if s.strip()]
include_sliced = include_sliced_s == "1"
uploads_abs = os.path.realpath(uploads_root)

def safe_upload(path):
    if not path:
        return None
    raw_p = path if os.path.isabs(path) else os.path.join(uploads_abs, path)
    real = os.path.realpath(raw_p)
    if real != uploads_abs and not real.startswith(uploads_abs + os.sep):
        return None
    if not os.path.isfile(real):
        return None
    return real

def parse_extra(raw):
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
    except Exception:
        return []
    if not isinstance(parsed, list):
        return []
    out = []
    for item in parsed:
        if isinstance(item, dict) and item.get("file_path"):
            out.append(item)
    return out

conn = sqlite3.connect("file:" + db_path + "?mode=ro", uri=True, timeout=4.0)
conn.row_factory = sqlite3.Row
try:
    max_id = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM jobs").fetchone()[0])
    if not statuses:
        rows = []
    else:
        ph = ",".join("?" for _ in statuses)
        rows = conn.execute(
            f"SELECT id, code, track, status, maker_name, part_name, material, "
            f"file_name, file_path, file_size, copies, "
            f"secondary_file_name, secondary_file_path, extra_files_json, "
            f"sliced_file_name, sliced_file_path, upload_digest, created_at "
            f"FROM jobs WHERE status IN ({ph}) ORDER BY id DESC",
            statuses,
        ).fetchall()
    jobs = []
    for r in rows:
        files = []
        primary_copies = int(r["copies"] or 1)
        p_main = safe_upload(r["file_path"])
        if p_main:
            files.append({
                "role": "primary",
                "file_name": r["file_name"] or os.path.basename(p_main),
                "file_path": p_main,
                "actual_size": os.path.getsize(p_main),
                "copies": primary_copies,
            })
        for entry in parse_extra(r["extra_files_json"]):
            p_ex = safe_upload(entry.get("file_path"))
            if p_ex:
                files.append({
                    "role": "extra",
                    "file_name": entry.get("file_name") or os.path.basename(p_ex),
                    "file_path": p_ex,
                    "actual_size": os.path.getsize(p_ex),
                    "copies": int(entry.get("copies") or 1),
                })
        p_sec = safe_upload(r["secondary_file_path"])
        if p_sec:
            files.append({
                "role": "secondary",
                "file_name": r["secondary_file_name"] or os.path.basename(p_sec),
                "file_path": p_sec,
                "actual_size": os.path.getsize(p_sec),
                "copies": 1,
            })
        sliced = None
        if include_sliced:
            p_sl = safe_upload(r["sliced_file_path"])
            if p_sl:
                sliced = {
                    "role": "sliced",
                    "file_name": r["sliced_file_name"] or os.path.basename(p_sl),
                    "file_path": p_sl,
                    "actual_size": os.path.getsize(p_sl),
                    "copies": 1,
                }
        jobs.append({
            "id": int(r["id"]),
            "code": str(r["code"] or f"JOB-{r['id']}"),
            "track": str(r["track"] or ""),
            "status": str(r["status"] or ""),
            "maker_name": str(r["maker_name"] or ""),
            "part_name": str(r["part_name"] or ""),
            "material": str(r["material"] or ""),
            "upload_digest": str(r["upload_digest"] or ""),
            "created_at": str(r["created_at"] or ""),
            "files": files,
            "sliced": sliced,
        })
    print(json.dumps({"max_id": max_id, "jobs": jobs}, ensure_ascii=False))
finally:
    conn.close()
"""

REMOTE_STREAM_SCRIPT = r"""
import os, shutil, subprocess, sys, zlib

uploads_root, target_path, offset_s, codec = sys.argv[1:5]
offset = max(0, int(offset_s))
uploads_abs = os.path.realpath(uploads_root)
real = os.path.realpath(target_path)
if real != uploads_abs and not real.startswith(uploads_abs + os.sep):
    sys.stderr.write("forbidden path\n")
    sys.exit(2)
if not os.path.isfile(real):
    sys.stderr.write("missing file\n")
    sys.exit(3)

if codec == "zstd" and shutil.which("zstd"):
    proc = subprocess.Popen(
        ["zstd", "-1", "-q", "-c"],
        stdin=subprocess.PIPE,
        stdout=sys.stdout.buffer,
        stderr=sys.stderr.buffer,
    )
    try:
        with open(real, "rb") as fh:
            if offset:
                fh.seek(offset)
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                proc.stdin.write(chunk)
        proc.stdin.close()
        rc = proc.wait()
        sys.exit(rc)
    except BrokenPipeError:
        proc.kill()
        proc.wait()
        sys.exit(0)
else:
    comp = zlib.compressobj(level=1, method=zlib.DEFLATED, wbits=16 + zlib.MAX_WBITS)
    out = sys.stdout.buffer
    try:
        with open(real, "rb") as fh:
            if offset:
                fh.seek(offset)
            while True:
                chunk = fh.read(65536)
                if not chunk:
                    break
                data = comp.compress(chunk)
                if data:
                    out.write(data)
        tail = comp.flush()
        if tail:
            out.write(tail)
        out.flush()
    except BrokenPipeError:
        sys.exit(0)
"""

_STOP_REQUESTED = False


def _handle_signal(signum: int, _frame: Any) -> None:
    global _STOP_REQUESTED
    _STOP_REQUESTED = True
    _log(f"Received signal {signum}, stopping after current step.")


def _log(msg: str) -> None:
    ts = datetime.now(VENUE_TZ).strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def sanitize_segment(name: str, fallback: str = "model.stl") -> str:
    """Sanitize a single filename segment matching server.py download conventions."""
    base = os.path.basename((name or "").replace("\\", "/")).strip()
    base = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "_", base)
    base = base.lstrip(".")
    base = re.sub(r"\s+", "_", base)
    if not base or base in {".", ".."}:
        return fallback
    return base[:180]


def plan_job_targets(job: dict[str, Any], out_dir: Path) -> list[dict[str, Any]]:
    """Return ordered list of {key, remote_path, actual_size, dest_path, digest, role, label}."""
    job_id = int(job["id"])
    code = sanitize_segment(str(job.get("code") or f"JOB-{job_id}"), f"JOB-{job_id}")
    files = list(job.get("files") or [])
    digest = str(job.get("upload_digest") or "")
    plans: list[dict[str, Any]] = []

    multi = len(files) > 1
    target_dir = out_dir / f"{code}_files" if multi else out_dir
    used_names_fold: set[str] = set()

    for idx, item in enumerate(files):
        raw_name = sanitize_segment(str(item.get("file_name") or "model.stl"))
        copies = int(item.get("copies") or 1)
        if copies > 1:
            stem, ext = os.path.splitext(raw_name)
            raw_name = f"{stem}_x{copies}{ext}"
        if raw_name.startswith(code + "_"):
            candidate = raw_name
        else:
            candidate = f"{code}_{raw_name}"
        if candidate.casefold() in used_names_fold:
            stem, ext = os.path.splitext(candidate)
            dup = 2
            while f"{stem}_{dup}{ext}".casefold() in used_names_fold:
                dup += 1
            candidate = f"{stem}_{dup}{ext}"
        used_names_fold.add(candidate.casefold())

        remote_path = str(item["file_path"])
        actual_size = int(item.get("actual_size") or 0)
        # Digest applies safely to single-file primary upload only.
        item_digest = digest if (not multi and idx == 0 and digest) else ""
        plans.append(
            {
                "key": f"{job_id}:{remote_path}",
                "remote_path": remote_path,
                "actual_size": actual_size,
                "dest_path": target_dir / candidate,
                "digest": item_digest,
                "role": str(item.get("role") or "primary"),
                "label": candidate,
            }
        )

    sliced = job.get("sliced")
    if isinstance(sliced, dict) and sliced.get("file_path"):
        s_name = sanitize_segment(str(sliced.get("file_name") or f"{code}_sliced.3mf"))
        if not s_name.startswith(code + "_"):
            s_name = f"{code}_{s_name}"
        remote_path = str(sliced["file_path"])
        plans.append(
            {
                "key": f"{job_id}:{remote_path}",
                "remote_path": remote_path,
                "actual_size": int(sliced.get("actual_size") or 0),
                "dest_path": out_dir / "sliced" / s_name,
                "digest": "",
                "role": "sliced",
                "label": s_name,
            }
        )

    return plans


def detect_socks_proxy() -> tuple[str, int] | None:
    """Read macOS active SOCKS5 proxy (e.g. 127.0.0.1:1080) via scutil."""
    try:
        out = subprocess.check_output(["/usr/sbin/scutil", "--proxy"], text=True, timeout=3)
    except Exception:
        return None
    enabled = re.search(r"\bSOCKSEnable\s*:\s*1\b", out)
    host_m = re.search(r"\bSOCKSProxy\s*:\s*([^\s]+)", out)
    port_m = re.search(r"\bSOCKSPort\s*:\s*(\d+)", out)
    if enabled and host_m and port_m:
        host = host_m.group(1).strip()
        port = int(port_m.group(1))
        if port > 0:
            return (host, port)
    return None


def find_local_zstd() -> str | None:
    for cand in LOCAL_ZSTD_CANDIDATES:
        resolved = shutil.which(cand) if os.sep not in cand else (cand if os.access(cand, os.X_OK) else None)
        if resolved:
            return resolved
    return None


def build_ssh_base_cmd(
    ssh_host: str,
    ssh_config: Path,
    proxy: tuple[str, int] | None,
    control_path: Path | None = None,
    connect_timeout: int = 10,
) -> list[str]:
    cmd = [
        "/usr/bin/ssh",
        "-n",
        "-F",
        str(ssh_config),
        "-o",
        "BatchMode=yes",
        "-o",
        f"ConnectTimeout={connect_timeout}",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=2",
        "-o",
        "StrictHostKeyChecking=accept-new",
        "-o",
        "ClearAllForwardings=yes",
    ]
    if control_path is not None:
        cmd.extend(
            [
                "-o",
                "ControlMaster=auto",
                "-o",
                "ControlPersist=90",
                "-o",
                f"ControlPath={control_path}",
            ]
        )
    else:
        cmd.extend(["-o", "ControlMaster=no", "-S", "none"])

    if proxy is not None:
        p_host, p_port = proxy
        cmd.extend(["-o", f"ProxyCommand=/usr/bin/nc -X 5 -x {p_host}:{p_port} %h %p"])

    cmd.append(ssh_host)
    return cmd


def _control_socket_path(proxy: tuple[str, int] | None) -> Path:
    uid = os.getuid()
    tag = f"socks_{proxy[0]}_{proxy[1]}" if proxy else "direct"
    safe = re.sub(r"[^a-zA-Z0-9_.-]", "_", tag)
    return Path(f"/tmp/musz-sync-{uid}-{safe}.sock")


def _close_control_socket(ssh_host: str, ssh_config: Path, sock: Path) -> None:
    if not sock.exists():
        return
    try:
        subprocess.run(
            ["/usr/bin/ssh", "-F", str(ssh_config), "-S", str(sock), "-O", "exit", ssh_host],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
    except Exception:
        pass
    try:
        sock.unlink(missing_ok=True)
    except OSError:
        pass


def candidate_transports() -> list[tuple[str, tuple[str, int] | None]]:
    proxy = detect_socks_proxy()
    if proxy is not None:
        return [(f"socks:{proxy[0]}:{proxy[1]}", proxy), ("direct", None)]
    return [("direct", None)]


def fetch_active_jobs(
    ssh_host: str,
    ssh_config: Path,
    remote_db: str,
    remote_uploads: str,
    statuses: tuple[str, ...],
    include_sliced: bool,
    timeout: float = 15.0,
) -> tuple[dict[str, Any], str, tuple[str, int] | None]:
    """Fetch active queue metadata from VPS; returns (payload, transport_name, proxy_used)."""
    b64_script = base64.b64encode(REMOTE_POLL_SCRIPT.encode("utf-8")).decode("ascii")
    remote_cmd = (
        "python3 -c 'import base64,sys; code=base64.b64decode(sys.argv.pop(1)); exec(code)' "
        f"{b64_script} {shlex_quote(remote_db)} {shlex_quote(remote_uploads)} "
        f"{shlex_quote(','.join(statuses))} {'1' if include_sliced else '0'}"
    )
    last_err = "no transports"
    for name, proxy in candidate_transports():
        sock = _control_socket_path(proxy)
        cmd = build_ssh_base_cmd(ssh_host, ssh_config, proxy, control_path=sock, connect_timeout=10)
        cmd.append(remote_cmd)
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
            if proc.returncode == 0 and proc.stdout.strip():
                payload = json.loads(proc.stdout)
                return payload, name, proxy
            last_err = f"{name} rc={proc.returncode} err={proc.stderr.strip()[:160]}"
            _close_control_socket(ssh_host, ssh_config, sock)
        except Exception as exc:
            last_err = f"{name} exc={exc}"
            _close_control_socket(ssh_host, ssh_config, sock)
    raise RuntimeError(f"Failed to poll VPS queue: {last_err}")


def shlex_quote(val: str) -> str:
    return "'" + val.replace("'", "'\"'\"'") + "'"


def _terminate_proc(proc: subprocess.Popen[Any] | None) -> None:
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.kill()
        proc.wait(timeout=3)
    except Exception:
        pass


def download_file_resumable(
    *,
    ssh_host: str,
    ssh_config: Path,
    proxy: tuple[str, int] | None,
    remote_uploads: str,
    remote_path: str,
    expected_size: int,
    part_path: Path,
    dest_path: Path,
    stall_timeout: float = 45.0,
) -> tuple[bool, int, float, str]:
    """Stream remote file from byte offset with zstd/gzip compression into part_path, then atomic move.

    Returns (completed, bytes_written_this_call, elapsed_sec, note).
    """
    part_path.parent.mkdir(parents=True, exist_ok=True)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    offset = part_path.stat().st_size if part_path.exists() else 0
    if offset > expected_size:
        part_path.unlink(missing_ok=True)
        offset = 0

    if expected_size == 0:
        part_path.write_bytes(b"")
        os.replace(part_path, dest_path)
        return True, 0, 0.0, "empty"

    if offset == expected_size:
        os.replace(part_path, dest_path)
        return True, 0, 0.0, "already-staged"

    zstd_bin = find_local_zstd()
    codec = "zstd" if zstd_bin else "gzip"
    b64_script = base64.b64encode(REMOTE_STREAM_SCRIPT.encode("utf-8")).decode("ascii")
    remote_cmd = (
        "python3 -c 'import base64,sys; code=base64.b64decode(sys.argv.pop(1)); exec(code)' "
        f"{b64_script} {shlex_quote(remote_uploads)} {shlex_quote(remote_path)} {offset} {codec}"
    )
    ssh_cmd = build_ssh_base_cmd(ssh_host, ssh_config, proxy, control_path=None, connect_timeout=12)
    ssh_cmd.append(remote_cmd)

    t0 = time.monotonic()
    written = 0
    ssh_proc: subprocess.Popen[bytes] | None = None
    dec_proc: subprocess.Popen[bytes] | None = None

    try:
        ssh_proc = subprocess.Popen(ssh_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert ssh_proc.stdout is not None

        if codec == "zstd" and zstd_bin:
            dec_proc = subprocess.Popen(
                [zstd_bin, "-d", "-q", "-c"],
                stdin=ssh_proc.stdout,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            ssh_proc.stdout.close()
            assert dec_proc.stdout is not None
            stream_fd = dec_proc.stdout.fileno()
            decomp = None
        else:
            stream_fd = ssh_proc.stdout.fileno()
            decomp = zlib.decompressobj(16 + zlib.MAX_WBITS)

        last_progress = time.monotonic()
        with open(part_path, "ab") as fh:
            while not _STOP_REQUESTED:
                remaining_wait = max(0.5, min(2.0, stall_timeout - (time.monotonic() - last_progress)))
                rlist, _, _ = select.select([stream_fd], [], [], remaining_wait)
                if not rlist:
                    if time.monotonic() - last_progress >= stall_timeout:
                        return False, written, time.monotonic() - t0, f"stalled after {stall_timeout:.0f}s"
                    continue
                raw = os.read(stream_fd, 65536)
                if not raw:
                    break
                if decomp is not None:
                    out_bytes = decomp.decompress(raw)
                else:
                    out_bytes = raw
                if out_bytes:
                    fh.write(out_bytes)
                    written += len(out_bytes)
                    last_progress = time.monotonic()
            if decomp is not None:
                tail = decomp.flush()
                if tail:
                    fh.write(tail)
                    written += len(tail)
            fh.flush()

        if _STOP_REQUESTED:
            return False, written, time.monotonic() - t0, "interrupted"

        rc_dec = dec_proc.wait(timeout=10) if dec_proc is not None else 0
        rc_ssh = ssh_proc.wait(timeout=10)
        final_size = part_path.stat().st_size if part_path.exists() else 0

        if final_size == expected_size and rc_dec == 0 and rc_ssh == 0:
            os.replace(part_path, dest_path)
            return True, written, time.monotonic() - t0, codec

        err_msg = ""
        if ssh_proc.stderr:
            err_msg += ssh_proc.stderr.read().decode("utf-8", errors="replace").strip()[:120]
        if dec_proc and dec_proc.stderr:
            err_msg += " " + dec_proc.stderr.read().decode("utf-8", errors="replace").strip()[:120]
        if final_size > expected_size:
            part_path.unlink(missing_ok=True)
        return (
            False,
            written,
            time.monotonic() - t0,
            f"incomplete ({final_size}/{expected_size}B rc_ssh={rc_ssh} rc_dec={rc_dec} {err_msg.strip()})",
        )
    except Exception as exc:
        return False, written, time.monotonic() - t0, f"error: {exc}"
    finally:
        _terminate_proc(dec_proc)
        _terminate_proc(ssh_proc)


def load_state(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {"downloaded": {}, "digests": {}, "notify_after_job_id": None}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("downloaded", {})
            data.setdefault("digests", {})
            data.setdefault("notify_after_job_id", None)
            return data
    except Exception:
        pass
    return {"downloaded": {}, "digests": {}, "notify_after_job_id": None}


def save_state(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".sync_state_", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def notify_macos(title: str, message: str) -> None:
    script = (
        "on run argv\n"
        "  display notification (item 2 of argv) with title (item 1 of argv)\n"
        "end run\n"
    )
    try:
        subprocess.run(["/usr/bin/osascript", "-e", script, title, message], check=False, timeout=5)
    except Exception:
        pass


def _try_local_digest_copy(
    state: dict[str, Any],
    digest: str,
    expected_size: int,
    dest_path: Path,
    incoming_dir: Path,
) -> bool:
    if not digest or expected_size <= 0:
        return False
    prev_path_s = state.get("digests", {}).get(digest)
    if not prev_path_s:
        return False
    prev_path = Path(prev_path_s)
    try:
        if not prev_path.is_file() or prev_path.stat().st_size != expected_size:
            return False
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        incoming_dir.mkdir(parents=True, exist_ok=True)
        tmp = incoming_dir / f"copy_{hashlib.sha1(str(dest_path).encode()).hexdigest()[:12]}.tmp"
        shutil.copy2(prev_path, tmp)
        os.replace(tmp, dest_path)
        return True
    except OSError:
        return False


def sync_once(
    *,
    ssh_host: str,
    ssh_config: Path,
    remote_db: str,
    remote_uploads: str,
    out_dir: Path,
    state_path: Path,
    statuses: tuple[str, ...],
    include_sliced: bool,
    notify: bool,
    all_hours: bool,
    stall_timeout: float = 45.0,
    max_files: int = 0,
) -> dict[str, int]:
    """Run one sync cycle. Returns stats dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    incoming_dir = out_dir / ".incoming"
    incoming_dir.mkdir(parents=True, exist_ok=True)

    state = load_state(state_path)
    payload, transport_name, proxy = fetch_active_jobs(
        ssh_host=ssh_host,
        ssh_config=ssh_config,
        remote_db=remote_db,
        remote_uploads=remote_uploads,
        statuses=statuses,
        include_sliced=include_sliced,
    )

    jobs = payload.get("jobs") or []
    max_id = int(payload.get("max_id") or 0)
    if state.get("notify_after_job_id") is None:
        # First run: download active backlog silently, notify on all future uploads.
        state["notify_after_job_id"] = max_id
        save_state(state_path, state)

    notify_after = int(state.get("notify_after_job_id") or 0)
    downloaded_map: dict[str, Any] = state["downloaded"]
    digests_map: dict[str, str] = state["digests"]

    stats = {"checked_jobs": len(jobs), "downloaded": 0, "copied": 0, "failed": 0, "skipped": 0}
    files_attempted = 0

    for job in jobs:
        if _STOP_REQUESTED:
            break
        plans = plan_job_targets(job, out_dir)
        if not plans:
            continue

        job_id = int(job["id"])
        job_code = str(job.get("code") or f"JOB-{job_id}")
        job_track = str(job.get("track") or "").upper()
        job_newly_completed = 0
        job_all_done = True
        job_total_bytes = 0

        for plan in plans:
            if _STOP_REQUESTED:
                job_all_done = False
                break
            key = plan["key"]
            expected_size = int(plan["actual_size"])
            dest_path: Path = plan["dest_path"]
            prev = downloaded_map.get(key)
            if isinstance(prev, dict) and int(prev.get("size") or -1) == expected_size:
                stats["skipped"] += 1
                continue

            if max_files > 0 and files_attempted >= max_files:
                job_all_done = False
                break
            files_attempted += 1

            # Check if identical digest already exists locally on disk.
            if _try_local_digest_copy(state, plan["digest"], expected_size, dest_path, incoming_dir):
                downloaded_map[key] = {
                    "job_id": job_id,
                    "code": job_code,
                    "size": expected_size,
                    "dest": str(dest_path),
                    "downloaded_at": datetime.now(VENUE_TZ).isoformat(timespec="seconds"),
                    "method": "local-digest-copy",
                }
                if plan["digest"]:
                    digests_map[plan["digest"]] = str(dest_path)
                save_state(state_path, state)
                stats["copied"] += 1
                job_newly_completed += 1
                job_total_bytes += expected_size
                _log(f"Copied locally (duplicate digest): {plan['label']} ({expected_size/1024/1024:.2f} MB)")
                continue

            part_name = hashlib.sha1(key.encode("utf-8")).hexdigest()[:16] + ".part"
            part_path = incoming_dir / part_name
            ok, nbytes, dt, note = download_file_resumable(
                ssh_host=ssh_host,
                ssh_config=ssh_config,
                proxy=proxy,
                remote_uploads=remote_uploads,
                remote_path=plan["remote_path"],
                expected_size=expected_size,
                part_path=part_path,
                dest_path=dest_path,
                stall_timeout=stall_timeout,
            )
            if ok:
                speed_kbs = (nbytes / dt / 1024.0) if dt > 0 else 0.0
                downloaded_map[key] = {
                    "job_id": job_id,
                    "code": job_code,
                    "size": expected_size,
                    "dest": str(dest_path),
                    "downloaded_at": datetime.now(VENUE_TZ).isoformat(timespec="seconds"),
                    "transport": transport_name,
                    "codec": note,
                }
                if plan["digest"]:
                    digests_map[plan["digest"]] = str(dest_path)
                save_state(state_path, state)
                stats["downloaded"] += 1
                job_newly_completed += 1
                job_total_bytes += expected_size
                _log(
                    f"Downloaded {plan['label']} ({expected_size/1024/1024:.2f} MB) "
                    f"in {dt:.1f}s ({speed_kbs:.1f} KB/s via {transport_name}, {note})"
                )
            else:
                stats["failed"] += 1
                job_all_done = False
                _log(f"Partial/failed {plan['label']} (+{nbytes/1024:.1f} KB in {dt:.1f}s): {note}")
                # Do not hammer the link with more files in the same tick if a transfer just stalled.
                break

        if job_all_done and job_newly_completed > 0 and notify and job_id > notify_after:
            now_cst = datetime.now(VENUE_TZ)
            in_hours = all_hours or (VENUE_OPEN_HOUR <= now_cst.hour < VENUE_CLOSE_HOUR)
            if in_hours:
                if len(plans) == 1:
                    body = f"{job_track} · {plans[0]['label']} ({job_total_bytes/1024/1024:.2f} MB)"
                else:
                    body = f"{job_track} · {len(plans)} files in {job_code}_files/ ({job_total_bytes/1024/1024:.2f} MB)"
                notify_macos(f"Print Ready · {job_code}", body)

        if stats["failed"] > 0 or (max_files > 0 and files_attempted >= max_files):
            break

    if max_id > notify_after and stats["failed"] == 0 and (max_files == 0):
        state["notify_after_job_id"] = max_id
        save_state(state_path, state)

    return stats


def _acquire_lock(lock_path: Path) -> Any:
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(lock_path.parent, 0o700)
    fh = open(lock_path, "w", encoding="utf-8")
    try:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        fh.close()
        return None
    fh.write(f"{os.getpid()}\n")
    fh.flush()
    return fh


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-host", default=DEFAULT_SSH_HOST)
    parser.add_argument("--ssh-config", type=Path, default=DEFAULT_SSH_CONFIG)
    parser.add_argument("--remote-db", default=DEFAULT_REMOTE_DB)
    parser.add_argument("--remote-uploads", default=DEFAULT_REMOTE_UPLOADS)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--state-path", type=Path, default=DEFAULT_STATE_PATH)
    parser.add_argument("--lock-path", type=Path, default=DEFAULT_LOCK_PATH)
    parser.add_argument("--statuses", default=",".join(DEFAULT_STATUSES))
    parser.add_argument("--include-sliced", action="store_true", help="Also download headless-sliced _X2D.3mf files")
    parser.add_argument("--daemon", action="store_true", help="Poll continuously")
    parser.add_argument("--poll-interval", type=float, default=10.0, help="Seconds between polls in daemon mode")
    parser.add_argument("--stall-timeout", type=float, default=45.0, help="Seconds without bytes before aborting a transfer")
    parser.add_argument("--max-files", type=int, default=0, help="Limit files downloaded per cycle (0=unlimited)")
    parser.add_argument("--notify", action="store_true", help="Send macOS notification when a new upload finishes downloading")
    parser.add_argument("--all-hours", action="store_true", help="Notify outside 09:00-21:00 CST venue hours too")
    args = parser.parse_args(argv)

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    lock_fh = _acquire_lock(args.lock_path)
    if lock_fh is None:
        _log("Another sync_print_jobs instance holds the lock; exiting.")
        return 0

    statuses = tuple(s.strip() for s in args.statuses.split(",") if s.strip())
    consecutive_errors = 0
    _log(
        f"sync_print_jobs started (mode={'daemon' if args.daemon else 'once'}, "
        f"out={args.out_dir}, interval={args.poll_interval:.0f}s, zstd={'yes' if find_local_zstd() else 'gzip-fallback'})"
    )

    try:
        while not _STOP_REQUESTED:
            try:
                stats = sync_once(
                    ssh_host=args.ssh_host,
                    ssh_config=args.ssh_config,
                    remote_db=args.remote_db,
                    remote_uploads=args.remote_uploads,
                    out_dir=args.out_dir,
                    state_path=args.state_path,
                    statuses=statuses,
                    include_sliced=args.include_sliced,
                    notify=args.notify,
                    all_hours=args.all_hours,
                    stall_timeout=args.stall_timeout,
                    max_files=args.max_files,
                )
                if consecutive_errors > 0:
                    _log(f"VPS sync recovered after {consecutive_errors} failed poll(s).")
                consecutive_errors = 0
                if not args.daemon:
                    _log(f"Sync complete: {json.dumps(stats)}")
                    return 0 if stats["failed"] == 0 else 1
                # If a transfer was partial/failed, retry quickly to resume; otherwise sleep poll_interval.
                wait_s = 5.0 if stats["failed"] > 0 else max(3.0, args.poll_interval)
            except Exception as exc:
                consecutive_errors += 1
                if consecutive_errors <= 3 or consecutive_errors % 12 == 0:
                    _log(f"Poll error (#{consecutive_errors}): {exc}")
                if not args.daemon:
                    return 1
                wait_s = min(60.0, max(5.0, args.poll_interval) * min(consecutive_errors, 4))

            deadline = time.monotonic() + wait_s
            while not _STOP_REQUESTED and time.monotonic() < deadline:
                time.sleep(min(0.5, deadline - time.monotonic()))
    finally:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            lock_fh.close()
        except Exception:
            pass
    _log("sync_print_jobs stopped cleanly.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
