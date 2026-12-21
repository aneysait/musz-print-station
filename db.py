from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import re
import secrets
import sqlite3
import threading
import weakref
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

VALID_TRACKS = ("fdm", "sla")
VALID_PRINTER_STATUSES = (
    "free",
    "printing",
    "done_clear_bed",
    "washing",
    "curing",
    "maintenance",
)
VALID_JOB_STATUSES = (
    "queued",
    "printing",
    "washing",
    "curing",
    "ready",
    "picked_up",
    "failed",
    "cancelled",
)
VALID_BATCH_STATUSES = (
    "printing",
    "washing",
    "curing",
    "ready",
    "completed",
    "failed",
)
VALID_TIME_BUCKETS = ("<1h", "1-3h", "3-6h", "overnight")
VALID_DELIVERY_MODES = ("upload", "usb")
VALID_COLOR_MODES = ("single", "layer_swap", "two_part")

DEFAULT_EST_MINUTES: dict[str, int] = {
    "<1h": 45,
    "1-3h": 120,
    "3-6h": 240,
    "overnight": 480,
}

PRESETS: dict[str, list[str]] = {
    "resins": ["Alpha Clear V1", "Alpha Grey V1", "Alpha White V1", "Grey V5", "Tough 2000", "Clear", "Draft", "Any"],
    "filaments": ["PLA Any", "PLA Black", "PLA White", "PETG", "TPU"],
}

DEFAULT_PRINTERS: list[dict[str, Any]] = [
    {
        "id": "01-amber",
        "name": "01 · AMBER",
        "model": "Bambu Lab X2D",
        "track": "fdm",
        "status": "free",
        "material": "",
        "notes": "",
        "sort_order": 1,
    },
    {
        "id": "02-cobalt",
        "name": "02 · COBALT",
        "model": "Bambu Lab X2D",
        "track": "fdm",
        "status": "free",
        "material": "",
        "notes": "",
        "sort_order": 2,
    },
    {
        "id": "03-jade",
        "name": "03 · JADE",
        "model": "Bambu Lab X2D",
        "track": "fdm",
        "status": "free",
        "material": "",
        "notes": "",
        "sort_order": 3,
    },
    {
        "id": "04-ruby",
        "name": "04 · RUBY",
        "model": "Formlabs Form Studio",
        "track": "sla",
        "status": "free",
        "material": "",
        "notes": "",
        "sort_order": 4,
    },
    {
        "id": "05-quartz",
        "name": "05 · QUARTZ",
        "model": "Formlabs Form Studio",
        "track": "sla",
        "status": "free",
        "material": "",
        "notes": "",
        "sort_order": 5,
    },
]

DEFAULT_SETTINGS: dict[str, Any] = {
    "intake_open": True,
    "require_station_code": False,
    "station_code": "",
    "announcement": "",
    "daytime_cap_hours": 3,
}


def bucket_for_minutes(minutes: int, daytime_cap_minutes: int) -> str:
    """Classify print duration against the station daytime cap."""
    if minutes > daytime_cap_minutes:
        return "overnight"
    if minutes <= 60:
        return "<1h"
    if minutes <= 180:
        return "1-3h"
    return "3-6h"

PUBLIC_SETTING_KEYS = (
    "intake_open",
    "require_station_code",
    "announcement",
    "daytime_cap_hours",
)


class DBError(Exception):
    """Domain error with an associated HTTP status code."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def utc_now_iso() -> str:
    return format_iso(utc_now())


def parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def slugify_printer_id(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    slug = slug[:40].strip("-")
    return slug or "printer"


def bambu_job_code(task_name: str) -> str | None:
    match = re.match(r"^(SZ-\d+)(?=$|[_.\s-])", task_name.strip(), re.IGNORECASE)
    return match[1].upper() if match else None


def printer_tracks_bambu(printer: sqlite3.Row) -> bool:
    return printer["track"] == "fdm" and printer["model"].lower().startswith("bambu lab")


def printer_has_assignment(printer: sqlite3.Row) -> bool:
    active_id = printer["active_job_id"] if printer["track"] == "fdm" else printer["active_batch_id"]
    return active_id is not None and not printer["started_at"]


def job_is_assigned(job: sqlite3.Row) -> bool:
    return job["status"] == "queued" and job["printer_id"] is not None


class _ThreadConnection:
    """Own one thread-local SQLite connection without pinning dead threads."""

    __slots__ = ("conn", "__weakref__")

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn: sqlite3.Connection | None = conn

    def close(self) -> None:
        conn = self.conn
        if conn is None:
            return
        self.conn = None
        try:
            conn.close()
        except Exception:
            pass

    def __del__(self) -> None:
        self.close()


class PrintStationDB:
    """Thread-safe SQLite WAL persistence layer for mushenzhen 3D Print Station."""

    def __init__(self, data_dir: str | Path) -> None:
        self.data_dir = Path(data_dir).resolve()
        self.uploads_dir = self.data_dir / "uploads"
        self.snapshots_dir = self.data_dir / "snapshots"
        self.db_path = self.data_dir / "print_queue.sqlite3"

        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.uploads_dir.mkdir(parents=True, exist_ok=True)
        self.snapshots_dir.mkdir(parents=True, exist_ok=True)
        try:
            os.chmod(self.data_dir, 0o700)
            os.chmod(self.uploads_dir, 0o700)
            os.chmod(self.snapshots_dir, 0o700)
        except OSError:
            pass

        self._write_lock = threading.RLock()
        self._local = threading.local()
        self._connections: weakref.WeakSet[_ThreadConnection] = weakref.WeakSet()
        self._conn_list_lock = threading.Lock()

        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        holder: _ThreadConnection | None = getattr(self._local, "holder", None)
        if holder is not None and holder.conn is not None:
            return holder.conn
        conn = sqlite3.connect(
            str(self.db_path),
            timeout=5.0,
            isolation_level=None,
            check_same_thread=False,
        )
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.execute("PRAGMA busy_timeout=5000;")
            conn.execute("PRAGMA synchronous=NORMAL;")
        except Exception:
            conn.close()
            raise
        holder = _ThreadConnection(conn)
        self._local.holder = holder
        with self._conn_list_lock:
            self._connections.add(holder)
        return conn

    def close_thread_connection(self) -> None:
        holder: _ThreadConnection | None = getattr(self._local, "holder", None)
        if holder is None:
            return
        try:
            delattr(self._local, "holder")
        except AttributeError:
            pass
        with self._conn_list_lock:
            self._connections.discard(holder)
        holder.close()

    def close(self) -> None:
        with self._conn_list_lock:
            holders = list(self._connections)
            self._connections.clear()
        for holder in holders:
            holder.close()
        if hasattr(self._local, "holder"):
            delattr(self._local, "holder")

    def _init_schema(self) -> None:
        with self._write_lock:
            conn = self._connect()
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS printers (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    model TEXT NOT NULL DEFAULT '',
                    track TEXT NOT NULL CHECK(track IN ('fdm', 'sla')),
                    status TEXT NOT NULL DEFAULT 'free'
                        CHECK(status IN ('free', 'printing', 'done_clear_bed', 'washing', 'curing', 'maintenance')),
                    material TEXT NOT NULL DEFAULT '',
                    active_job_id INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
                    active_batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
                    active_maker TEXT,
                    started_at TEXT,
                    ends_at TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    sort_order INTEGER NOT NULL DEFAULT 100
                );

                CREATE TABLE IF NOT EXISTS bambu_print_previews (
                    printer_id TEXT PRIMARY KEY REFERENCES printers(id) ON DELETE CASCADE,
                    task_id TEXT NOT NULL,
                    mime_type TEXT NOT NULL,
                    image BLOB NOT NULL,
                    weight_g REAL,
                    filament_colors_json TEXT
                );

                CREATE TABLE IF NOT EXISTS batches (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    printer_id TEXT REFERENCES printers(id) ON DELETE SET NULL,
                    resin TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'printing'
                        CHECK(status IN ('printing', 'washing', 'curing', 'ready', 'completed', 'failed')),
                    pending_start_minutes INTEGER,
                    started_at TEXT,
                    ends_at TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    code TEXT NOT NULL UNIQUE,
                    track TEXT NOT NULL CHECK(track IN ('fdm', 'sla')),
                    maker_name TEXT NOT NULL,
                    contact TEXT NOT NULL DEFAULT '',
                    part_name TEXT NOT NULL,
                    material TEXT NOT NULL DEFAULT '',
                    time_bucket TEXT NOT NULL
                        CHECK(time_bucket IN ('<1h', '1-3h', '3-6h', 'overnight')),
                    est_minutes INTEGER,
                    preferred_printer_id TEXT REFERENCES printers(id) ON DELETE SET NULL,
                    delivery_mode TEXT NOT NULL CHECK(delivery_mode IN ('upload', 'usb')),
                    file_name TEXT,
                    file_path TEXT,
                    file_size INTEGER,
                    status TEXT NOT NULL DEFAULT 'queued'
                        CHECK(status IN ('queued', 'printing', 'washing', 'curing', 'ready', 'picked_up', 'failed', 'cancelled')),
                    printer_id TEXT REFERENCES printers(id) ON DELETE SET NULL,
                    batch_id INTEGER REFERENCES batches(id) ON DELETE SET NULL,
                    notes TEXT NOT NULL DEFAULT '',
                    cancel_token TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    started_at TEXT,
                    ends_at TEXT,
                    completed_at TEXT,
                    public_hidden INTEGER NOT NULL DEFAULT 0,
                    non_hardware INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS issues (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    printer_id TEXT REFERENCES printers(id) ON DELETE SET NULL,
                    job_code TEXT NOT NULL DEFAULT '',
                    reporter TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    resolved INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    resolved_at TEXT
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS counters (
                    name TEXT PRIMARY KEY,
                    value INTEGER NOT NULL DEFAULT 0
                );

                CREATE INDEX IF NOT EXISTS idx_jobs_status_track ON jobs(status, track, created_at);
                CREATE INDEX IF NOT EXISTS idx_jobs_batch_id ON jobs(batch_id);
                CREATE INDEX IF NOT EXISTS idx_batches_status ON batches(status);
                CREATE INDEX IF NOT EXISTS idx_issues_resolved ON issues(resolved, created_at);
                """
            )
            conn.execute("BEGIN IMMEDIATE")
            try:
                # Seed only once when DB is freshly created.
                seeded_row = conn.execute(
                    "SELECT value FROM settings WHERE key = '_seeded'"
                ).fetchone()
                printer_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM printers"
                ).fetchone()["c"]
                setting_count = conn.execute(
                    "SELECT COUNT(*) AS c FROM settings"
                ).fetchone()["c"]

                if seeded_row is None and printer_count == 0 and setting_count == 0:
                    for p in DEFAULT_PRINTERS:
                        conn.execute(
                            """
                            INSERT INTO printers (id, name, model, track, status, material, notes, sort_order)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                p["id"],
                                p["name"],
                                p["model"],
                                p["track"],
                                p["status"],
                                p["material"],
                                p["notes"],
                                p["sort_order"],
                            ),
                        )
                    for k, v in DEFAULT_SETTINGS.items():
                        if k == "station_code":
                            rand_code = f"{secrets.randbelow(9000) + 1000:04d}"
                            conn.execute(
                                "INSERT OR IGNORE INTO settings (key, value) VALUES ('station_code', ?)",
                                (json.dumps(rand_code),),
                            )
                            continue
                        conn.execute(
                            "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                            (k, json.dumps(v)),
                        )
                    conn.execute(
                        "INSERT OR IGNORE INTO settings (key, value) VALUES ('_seeded', 'true')"
                    )

                # Ensure default counters and missing setting keys exist.
                conn.execute(
                    "INSERT OR IGNORE INTO counters (name, value) VALUES ('job', 0)"
                )
                conn.execute(
                    "INSERT OR IGNORE INTO counters (name, value) VALUES ('batch', 0)"
                )
                for k, v in DEFAULT_SETTINGS.items():
                    if k == "station_code":
                        existing_sc = conn.execute(
                            "SELECT value FROM settings WHERE key = 'station_code'"
                        ).fetchone()
                        if existing_sc is None:
                            rand_code = f"{secrets.randbelow(9000) + 1000:04d}"
                            conn.execute(
                                "INSERT OR IGNORE INTO settings (key, value) VALUES ('station_code', ?)",
                                (json.dumps(rand_code),),
                            )
                        continue
                    conn.execute(
                        "INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)",
                        (k, json.dumps(v)),
                    )

                # Safe additive column migrations for pre-flight metadata & live telemetry.
                job_cols = {r[1] for r in conn.execute("PRAGMA table_info(jobs)").fetchall()}
                if "preflight_json" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN preflight_json TEXT")
                if "preview_path" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN preview_path TEXT")
                if "queue_notice" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN queue_notice TEXT")
                if "sliced_file_path" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN sliced_file_path TEXT DEFAULT ''")
                if "sliced_file_name" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN sliced_file_name TEXT DEFAULT ''")
                if "color_mode" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN color_mode TEXT NOT NULL DEFAULT 'single'")
                if "secondary_material" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN secondary_material TEXT NOT NULL DEFAULT ''")
                if "color_swap_z_mm" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN color_swap_z_mm REAL")
                if "secondary_file_path" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN secondary_file_path TEXT NOT NULL DEFAULT ''")
                if "secondary_file_name" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN secondary_file_name TEXT NOT NULL DEFAULT ''")
                if "extra_files_json" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN extra_files_json TEXT NOT NULL DEFAULT '[]'")
                if "copies" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN copies INTEGER NOT NULL DEFAULT 1")
                if "upload_digest" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN upload_digest TEXT")
                if "public_hidden" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN public_hidden INTEGER NOT NULL DEFAULT 0")
                if "non_hardware" not in job_cols:
                    conn.execute("ALTER TABLE jobs ADD COLUMN non_hardware INTEGER NOT NULL DEFAULT 0")
                conn.execute(
                    "CREATE UNIQUE INDEX IF NOT EXISTS jobs_upload_digest ON jobs(upload_digest) "
                    "WHERE upload_digest IS NOT NULL"
                )
                batch_cols = {r[1] for r in conn.execute("PRAGMA table_info(batches)").fetchall()}
                if "pending_start_minutes" not in batch_cols:
                    conn.execute("ALTER TABLE batches ADD COLUMN pending_start_minutes INTEGER")
                preview_cols = {r[1] for r in conn.execute("PRAGMA table_info(bambu_print_previews)")}
                if "filament_colors_json" not in preview_cols:
                    conn.execute("ALTER TABLE bambu_print_previews ADD COLUMN filament_colors_json TEXT")
                printer_cols = {r[1] for r in conn.execute("PRAGMA table_info(printers)").fetchall()}
                if "telemetry_json" not in printer_cols:
                    conn.execute("ALTER TABLE printers ADD COLUMN telemetry_json TEXT")
                if "telemetry_updated_at" not in printer_cols:
                    conn.execute("ALTER TABLE printers ADD COLUMN telemetry_updated_at TEXT")
                if "snapshot_updated_at" not in printer_cols:
                    conn.execute("ALTER TABLE printers ADD COLUMN snapshot_updated_at TEXT")
                if "snapshot_hidden" not in printer_cols:
                    conn.execute("ALTER TABLE printers ADD COLUMN snapshot_hidden INTEGER NOT NULL DEFAULT 0")
                if "plate_cleared_at" not in printer_cols:
                    conn.execute("ALTER TABLE printers ADD COLUMN plate_cleared_at TEXT")
                conn.execute("COMMIT")
            except Exception:
                if conn.in_transaction:
                    conn.execute("ROLLBACK")
                raise

        try:
            os.chmod(self.db_path, 0o600)
        except OSError:
            pass

    def _next_counter(self, conn: sqlite3.Connection, name: str) -> int:
        conn.execute(
            "INSERT OR IGNORE INTO counters (name, value) VALUES (?, 0)",
            (name,),
        )
        conn.execute(
            "UPDATE counters SET value = value + 1 WHERE name = ?",
            (name,),
        )
        row = conn.execute(
            "SELECT value FROM counters WHERE name = ?",
            (name,),
        ).fetchone()
        return int(row["value"])

    # ------------------------------------------------------------------
    # Serializers (NEVER expose cancel_token, file_path, or station_code)
    # ------------------------------------------------------------------

    def _serialize_printer(self, row: sqlite3.Row) -> dict[str, Any]:
        keys = set(row.keys())
        raw_tel = row["telemetry_json"] if "telemetry_json" in keys else None
        telemetry = None
        if raw_tel:
            try:
                telemetry = json.loads(raw_tel)
            except Exception:
                telemetry = None
        print_preview = None
        if not isinstance(telemetry, dict):
            telemetry = None
        elif telemetry.get("source") in ("bambu_cloud", "bambu_lan"):
            telemetry["job_code"] = bambu_job_code(str(telemetry.get("subtask_name") or ""))
            task_id = telemetry.get("subtask_id")
            if telemetry["source"] == "bambu_cloud" and task_id:
                preview = self._connect().execute(
                    "SELECT task_id, weight_g, filament_colors_json FROM bambu_print_previews "
                    "WHERE printer_id = ? AND task_id = ?",
                    (row["id"], task_id),
                ).fetchone()
                if preview:
                    print_preview = {"task_id": preview["task_id"], "weight_g": preview["weight_g"]}
                    if preview["filament_colors_json"]:
                        try:
                            colors = json.loads(preview["filament_colors_json"])
                        except json.JSONDecodeError:
                            colors = None
                        if isinstance(colors, list):
                            print_preview["filament_colors"] = colors
        elif telemetry.get("source") == "formlabs_cloud":
            if not telemetry.get("job_code"):
                extracted = self._extract_telemetry_job_codes_ordered(telemetry)
                if extracted:
                    telemetry["job_code"] = extracted[0]
            task_id = str(telemetry.get("subtask_id") or telemetry.get("print_guid") or "").strip()
            if task_id:
                preview = self._connect().execute(
                    "SELECT task_id, weight_g, filament_colors_json FROM bambu_print_previews "
                    "WHERE printer_id = ? AND task_id = ?",
                    (row["id"], task_id),
                ).fetchone()
                if preview:
                    print_preview = {"task_id": preview["task_id"], "weight_g": preview["weight_g"]}
                    if preview["filament_colors_json"]:
                        try:
                            colors = json.loads(preview["filament_colors_json"])
                        except json.JSONDecodeError:
                            colors = None
                        if isinstance(colors, list):
                            print_preview["filament_colors"] = colors
        tel_at = row["telemetry_updated_at"] if "telemetry_updated_at" in keys else None
        snap_at = row["snapshot_updated_at"] if "snapshot_updated_at" in keys else None
        snap_path = self.snapshots_dir / f"{row['id']}.jpg"
        has_snapshot = bool(snap_path and snap_path.is_file())
        snapshot_kind: str | None = None
        if has_snapshot:
            snapshot_kind = "live"
            if (
                row["track"] == "sla"
                and isinstance(telemetry, dict)
                and telemetry.get("source") == "formlabs_cloud"
            ):
                fin_iso = telemetry.get("last_print_finished_at")
                if snap_at and fin_iso:
                    try:
                        if parse_iso(snap_at) <= parse_iso(str(fin_iso)) + timedelta(minutes=2):
                            snapshot_kind = "post_print"
                    except Exception:
                        snapshot_kind = "post_print"
                elif not snap_at or fin_iso:
                    snapshot_kind = "post_print"
        assigned = printer_has_assignment(row)
        return {
            "id": row["id"],
            "name": row["name"],
            "model": row["model"],
            "track": row["track"],
            "status": "assigned" if assigned else row["status"],
            "physical_status": row["status"],
            "requires_plate_confirmation": printer_tracks_bambu(row),
            "plate_cleared_at": row["plate_cleared_at"],
            "material": row["material"],
            "active_job_id": row["active_job_id"],
            "active_batch_id": row["active_batch_id"],
            "active_maker": row["active_maker"],
            "started_at": row["started_at"],
            "ends_at": None if assigned else row["ends_at"],
            "notes": row["notes"],
            "sort_order": row["sort_order"],
            "linked": bool(telemetry),
            "telemetry": telemetry,
            "telemetry_updated_at": tel_at,
            "print_preview": print_preview,
            "has_snapshot": has_snapshot,
            "snapshot_updated_at": snap_at,
            "snapshot_kind": snapshot_kind,
        }

    def _live_bambu_telemetry(self, row: sqlite3.Row, now: datetime) -> dict[str, Any]:
        updated_at = row["telemetry_updated_at"]
        if not printer_tracks_bambu(row) or not updated_at or now - parse_iso(updated_at) > timedelta(minutes=5):
            return {}
        data = self._serialize_printer(row)["telemetry"] or {}
        return data if data.get("source") in ("bambu_cloud", "bambu_lan") else {}

    def _parse_extra_files(self, raw_json: str | None) -> list[dict[str, Any]]:
        if not raw_json:
            return []
        try:
            parsed = json.loads(raw_json)
        except Exception:
            return []
        if not isinstance(parsed, list):
            return []
        cleaned: list[dict[str, Any]] = []
        for entry in parsed:
            if not isinstance(entry, dict):
                continue
            fpath = str(entry.get("file_path") or "").strip()
            fname = str(entry.get("file_name") or "").strip()
            if not fpath:
                continue
            raw_sz = entry.get("file_size")
            fsize = int(raw_sz) if isinstance(raw_sz, int) and not isinstance(raw_sz, bool) and raw_sz >= 0 else 0
            raw_cp = entry.get("copies", 1)
            cp = int(raw_cp) if isinstance(raw_cp, int) and not isinstance(raw_cp, bool) and 1 <= raw_cp <= 20 else 1
            cleaned.append({
                "file_name": fname or os.path.basename(fpath),
                "file_path": fpath,
                "file_size": fsize,
                "copies": cp,
            })
        return cleaned

    def _serialize_job(self, row: sqlite3.Row, *, public: bool = False) -> dict[str, Any]:
        keys = set(row.keys())
        raw_path = row["file_path"]
        has_file = bool(raw_path and os.path.isfile(raw_path))
        prev_path = row["preview_path"] if "preview_path" in keys else None
        has_preview = bool(prev_path and os.path.isfile(prev_path))
        sliced_path = row["sliced_file_path"] if "sliced_file_path" in keys else ""
        has_sliced_file = bool(sliced_path and os.path.isfile(sliced_path))
        sliced_file_name = (
            (row["sliced_file_name"] if "sliced_file_name" in keys else "") or ""
        ) if has_sliced_file else ""
        color_mode = (row["color_mode"] if "color_mode" in keys else None) or "single"
        secondary_material = (row["secondary_material"] if "secondary_material" in keys else None) or ""
        raw_swap_z = row["color_swap_z_mm"] if "color_swap_z_mm" in keys else None
        color_swap_z_mm = float(raw_swap_z) if raw_swap_z is not None else None
        sec_path = (row["secondary_file_path"] if "secondary_file_path" in keys else "") or ""
        has_secondary_file = bool(sec_path and os.path.isfile(sec_path))
        secondary_file_name = (
            ((row["secondary_file_name"] if "secondary_file_name" in keys else "") or "")
            if has_secondary_file
            else ""
        )
        raw_primary_copies = row["copies"] if "copies" in keys else 1
        primary_copies = (
            int(raw_primary_copies)
            if isinstance(raw_primary_copies, int) and not isinstance(raw_primary_copies, bool) and 1 <= raw_primary_copies <= 20
            else 1
        )
        files_meta: list[dict[str, Any]] = []
        if has_file:
            p_size = row["file_size"]
            if p_size is None:
                try:
                    p_size = os.path.getsize(raw_path)
                except OSError:
                    p_size = 0
            files_meta.append({
                "index": 0,
                "file_name": row["file_name"] or os.path.basename(raw_path),
                "file_size": int(p_size),
                "copies": primary_copies,
            })
        raw_extras = row["extra_files_json"] if "extra_files_json" in keys else "[]"
        for extra_idx, entry in enumerate(self._parse_extra_files(raw_extras), start=1):
            if os.path.isfile(entry["file_path"]):
                fsize = entry["file_size"]
                if not fsize:
                    try:
                        fsize = os.path.getsize(entry["file_path"])
                    except OSError:
                        fsize = 0
                files_meta.append({
                    "index": extra_idx,
                    "file_name": entry["file_name"],
                    "file_size": int(fsize),
                    "copies": entry.get("copies", 1),
                })
        total_copies = (
            primary_copies
            if color_mode == "two_part" or not files_meta
            else sum(int(f.get("copies", 1)) for f in files_meta)
        )
        preflight = None
        raw_pf = row["preflight_json"] if "preflight_json" in keys else None
        if raw_pf:
            try:
                preflight = json.loads(raw_pf)
            except Exception:
                preflight = None
        payload: dict[str, Any] = {
            "id": row["id"],
            "code": row["code"],
            "track": row["track"],
            "maker_name": row["maker_name"],
            "part_name": row["part_name"],
            "material": row["material"],
            "color_mode": color_mode,
            "secondary_material": secondary_material,
            "color_swap_z_mm": color_swap_z_mm,
            "time_bucket": row["time_bucket"],
            "est_minutes": row["est_minutes"],
            "preferred_printer_id": row["preferred_printer_id"],
            "delivery_mode": row["delivery_mode"],
            "file_name": row["file_name"],
            "file_size": row["file_size"],
            "copies": primary_copies,
            "total_copies": total_copies,
            "has_file": has_file,
            "files": files_meta,
            "file_count": len(files_meta),
            "has_secondary_file": has_secondary_file,
            "secondary_file_name": secondary_file_name,
            "has_sliced_file": has_sliced_file,
            "sliced_file_name": sliced_file_name,
            "has_preview": has_preview,
            "preflight": preflight,
            "status": "assigned" if job_is_assigned(row) else row["status"],
            "printer_id": row["printer_id"],
            "batch_id": row["batch_id"],
            "queue_notice": row["queue_notice"] if row["status"] == "queued" else None,
            "public_hidden": bool(row["public_hidden"]) if "public_hidden" in keys else False,
            "non_hardware": bool(row["non_hardware"]) if "non_hardware" in keys else False,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "started_at": row["started_at"],
            "ends_at": row["ends_at"],
            "completed_at": row["completed_at"],
        }
        if not public:
            payload["contact"] = row["contact"]
            payload["notes"] = row["notes"]
        return payload

    def _serialize_batch(
        self, conn: sqlite3.Connection, row: sqlite3.Row, *, include_hidden: bool = True
    ) -> dict[str, Any]:
        hidden_sql = "" if include_hidden else " AND COALESCE(public_hidden, 0) = 0"
        job_rows = conn.execute(
            f"SELECT id, code FROM jobs WHERE batch_id = ?{hidden_sql} ORDER BY id ASC",
            (row["id"],),
        ).fetchall()
        return {
            "id": row["id"],
            "code": row["code"],
            "printer_id": row["printer_id"],
            "resin": row["resin"],
            "status": "assigned" if row["pending_start_minutes"] is not None else row["status"],
            "job_ids": [int(r["id"]) for r in job_rows],
            "job_codes": [str(r["code"]) for r in job_rows],
            "started_at": row["started_at"],
            "ends_at": row["ends_at"],
            "created_at": row["created_at"],
        }

    def _serialize_issue(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "printer_id": row["printer_id"],
            "job_code": row["job_code"],
            "reporter": row["reporter"],
            "reason": row["reason"],
            "resolved": bool(row["resolved"]),
            "created_at": row["created_at"],
        }

    # ------------------------------------------------------------------
    # Settings
    # ------------------------------------------------------------------

    def get_settings(self, include_secret: bool = False) -> dict[str, Any]:
        conn = self._connect()
        rows = conn.execute("SELECT key, value FROM settings").fetchall()
        raw: dict[str, Any] = dict(DEFAULT_SETTINGS)
        for row in rows:
            k = row["key"]
            if k.startswith("_"):
                continue
            try:
                raw[k] = json.loads(row["value"])
            except Exception:
                raw[k] = row["value"]
        if include_secret:
            return {
                "intake_open": bool(raw.get("intake_open", True)),
                "require_station_code": bool(raw.get("require_station_code", False)),
                "station_code": str(raw.get("station_code", "")),
                "announcement": str(raw.get("announcement", "")),
                "daytime_cap_hours": int(raw.get("daytime_cap_hours", 3)),
            }
        return {
            k: raw[k]
            for k in PUBLIC_SETTING_KEYS
            if k in raw
        }

    def verify_station_code(self, provided_code: str | None) -> bool:
        settings = self.get_settings(include_secret=True)
        if not settings["require_station_code"]:
            return True
        expected = settings["station_code"].strip()
        got = (provided_code or "").strip()
        if not got:
            return False
        return hmac.compare_digest(got, expected)

    def update_settings(self, updates: dict[str, Any]) -> dict[str, Any]:
        allowed_keys = set(DEFAULT_SETTINGS.keys())
        cleaned: dict[str, Any] = {}
        for key, value in updates.items():
            if key not in allowed_keys:
                continue
            if key in ("intake_open", "require_station_code"):
                if not isinstance(value, bool):
                    raise DBError(f"{key} must be a boolean.", 400)
                cleaned[key] = value
            elif key == "station_code":
                text = str(value).strip()
                if not text or len(text) > 32:
                    raise DBError("station_code must be 1 to 32 characters.", 400)
                cleaned[key] = text
            elif key == "announcement":
                text = str(value).strip()
                if len(text) > 500:
                    raise DBError("announcement must be at most 500 characters.", 400)
                cleaned[key] = text
            elif key == "daytime_cap_hours":
                if isinstance(value, bool) or not isinstance(value, int) or not (1 <= value <= 48):
                    raise DBError("daytime_cap_hours must be an integer between 1 and 48.", 400)
                cleaned[key] = value

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if cleaned.get("require_station_code") is True and "station_code" not in cleaned:
                    cur_sc = conn.execute(
                        "SELECT value FROM settings WHERE key = 'station_code'"
                    ).fetchone()
                    existing_code = ""
                    if cur_sc is not None:
                        try:
                            existing_code = str(json.loads(cur_sc["value"])).strip()
                        except Exception:
                            existing_code = str(cur_sc["value"]).strip()
                    if not existing_code:
                        raise DBError("Set a non-empty station_code before enabling station-code protection.", 400)
                for key, value in cleaned.items():
                    conn.execute(
                        "INSERT INTO settings (key, value) VALUES (?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                        (key, json.dumps(value)),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self.get_settings(include_secret=True)

    # ------------------------------------------------------------------
    # State snapshots
    # ------------------------------------------------------------------

    def _hidden_job_refs(self, conn: sqlite3.Connection) -> tuple[set[int], set[str]]:
        rows = conn.execute(
            "SELECT id, code FROM jobs WHERE COALESCE(public_hidden, 0) != 0"
        ).fetchall()
        hidden_ids = {int(r["id"]) for r in rows}
        hidden_codes = {str(r["code"]).strip().upper() for r in rows if r["code"]}
        return hidden_ids, hidden_codes

    @staticmethod
    def _extract_telemetry_job_codes_ordered(tel: Any) -> list[str]:
        if not isinstance(tel, dict):
            return []
        found: list[str] = []
        seen: set[str] = set()

        def _scan(text: Any) -> None:
            if not text:
                return
            raw = str(text).strip().upper()
            if not raw:
                return
            for code in re.findall(r"(?<![A-Z0-9])(SZ-\d+)(?![A-Z0-9])", raw):
                if code not in seen:
                    seen.add(code)
                    found.append(code)

        _scan(tel.get("job_code"))
        raw_codes = tel.get("job_codes")
        if isinstance(raw_codes, list):
            for item in raw_codes:
                _scan(item)
        _scan(tel.get("subtask_name"))
        raw_parts = tel.get("part_names")
        if isinstance(raw_parts, list):
            for part in raw_parts:
                _scan(part)
        return found

    def is_printer_hidden_from_public(
        self, printer_id: str, conn: sqlite3.Connection | None = None
    ) -> bool:
        db_conn = conn or self._connect()
        printer_row = db_conn.execute(
            "SELECT id, active_job_id, active_batch_id, telemetry_json FROM printers WHERE id = ?",
            (printer_id,),
        ).fetchone()
        if printer_row is None:
            return False
        hidden_ids, hidden_codes = self._hidden_job_refs(db_conn)
        if not hidden_ids and not hidden_codes:
            return False
        if printer_row["active_job_id"] in hidden_ids:
            return True
        active_batch_id = printer_row["active_batch_id"]
        if active_batch_id is not None:
            batch_hidden = db_conn.execute(
                "SELECT 1 FROM jobs WHERE batch_id = ? AND COALESCE(public_hidden, 0) != 0 LIMIT 1",
                (active_batch_id,),
            ).fetchone()
            if batch_hidden is not None:
                return True
        linked_hidden = db_conn.execute(
            "SELECT 1 FROM jobs WHERE printer_id = ? AND COALESCE(public_hidden, 0) != 0 "
            "AND status IN ('queued', 'printing', 'washing', 'curing') LIMIT 1",
            (printer_id,),
        ).fetchone()
        if linked_hidden is not None:
            return True
        raw_tel = printer_row["telemetry_json"]
        if raw_tel and hidden_codes:
            try:
                tel = json.loads(raw_tel)
            except Exception:
                tel = None
            tel_codes = set(self._extract_telemetry_job_codes_ordered(tel))
            if tel_codes and (tel_codes & hidden_codes):
                return True
        return False

    @staticmethod
    def _is_cleared_idle_bed(
        status: Any, plate_cleared_at: Any, tel: Any
    ) -> bool:
        if status != "free" or not plate_cleared_at:
            return False
        if isinstance(tel, dict):
            gcode_state = str(tel.get("gcode_state") or "").strip().upper()
            if gcode_state in ("RUNNING", "PREPARE", "PAUSE"):
                return False
            fl_status = str(tel.get("printer_status") or "").strip().lower()
            if fl_status == "printing":
                return False
        return True

    def _is_printer_bed_hidden(
        self, printer_id: str, conn: sqlite3.Connection | None = None
    ) -> bool:
        db_conn = conn or self._connect()
        printer_row = db_conn.execute(
            "SELECT id, status, plate_cleared_at, active_job_id, active_batch_id, telemetry_json "
            "FROM printers WHERE id = ?",
            (printer_id,),
        ).fetchone()
        if printer_row is None:
            return False
        hidden_ids, hidden_codes = self._hidden_job_refs(db_conn)
        if not hidden_ids and not hidden_codes:
            return False
        if printer_row["active_job_id"] in hidden_ids:
            return True
        active_batch_id = printer_row["active_batch_id"]
        if active_batch_id is not None:
            batch_hidden = db_conn.execute(
                "SELECT 1 FROM jobs WHERE batch_id = ? AND COALESCE(public_hidden, 0) != 0 LIMIT 1",
                (active_batch_id,),
            ).fetchone()
            if batch_hidden is not None:
                return True
        linked_hidden = db_conn.execute(
            "SELECT 1 FROM jobs WHERE printer_id = ? AND COALESCE(public_hidden, 0) != 0 "
            "AND status IN ('queued', 'printing', 'washing', 'curing') LIMIT 1",
            (printer_id,),
        ).fetchone()
        if linked_hidden is not None:
            return True
        raw_tel = printer_row["telemetry_json"]
        if raw_tel and hidden_codes:
            try:
                tel = json.loads(raw_tel)
            except Exception:
                tel = None
            tel_codes = set(self._extract_telemetry_job_codes_ordered(tel))
            if tel_codes and (tel_codes & hidden_codes):
                return not self._is_cleared_idle_bed(
                    printer_row["status"], printer_row["plate_cleared_at"], tel
                )
        return False

    def is_printer_snapshot_hidden_from_public(
        self, printer_id: str, conn: sqlite3.Connection | None = None
    ) -> bool:
        db_conn = conn or self._connect()
        if self._is_printer_bed_hidden(printer_id, conn=db_conn):
            return True
        row = db_conn.execute(
            "SELECT COALESCE(snapshot_hidden, 0) AS snapshot_hidden FROM printers WHERE id = ?",
            (printer_id,),
        ).fetchone()
        return bool(row and int(row["snapshot_hidden"]) != 0)

    @staticmethod
    def _mask_printer_if_hidden(
        printer: dict[str, Any],
        hidden_ids: set[int],
        hidden_codes: set[str],
        hidden_batch_ids: set[int],
        partial_batch_labels: dict[int, str] | None = None,
        hidden_printer_ids: set[str] | None = None,
        hidden_snapshot_printer_ids: set[str] | None = None,
        *,
        admin_viewer: bool = False,
    ) -> dict[str, Any]:
        tel = printer.get("telemetry")
        tel_codes = set(PrintStationDB._extract_telemetry_job_codes_ordered(tel))
        active_job_hidden = printer.get("active_job_id") in hidden_ids
        active_batch_id = printer.get("active_batch_id")
        active_batch_hidden = active_batch_id in hidden_batch_ids
        partial_label = (
            partial_batch_labels.get(active_batch_id)
            if partial_batch_labels and isinstance(active_batch_id, int)
            else None
        )
        tel_hidden = bool(tel_codes and (tel_codes & hidden_codes))
        printer_job_hidden = bool(hidden_printer_ids and printer.get("id") in hidden_printer_ids)
        snapshot_sticky_hidden = bool(
            hidden_snapshot_printer_ids and printer.get("id") in hidden_snapshot_printer_ids
        )
        if not (
            active_job_hidden
            or active_batch_hidden
            or tel_hidden
            or partial_label
            or printer_job_hidden
            or snapshot_sticky_hidden
        ):
            return printer
        masked = dict(printer)
        if active_job_hidden:
            masked["active_job_id"] = None
            masked["active_maker"] = None
        if active_batch_hidden:
            masked["active_batch_id"] = None
            masked["active_maker"] = None
        elif partial_label:
            masked["active_maker"] = partial_label
        elif printer_job_hidden and not active_job_hidden:
            masked["active_maker"] = None
        if admin_viewer:
            # Authenticated admin keeps camera snapshot, print preview, and telemetry on the
            # main board with an explicit badge so they know public visitors remain masked.
            masked["hidden_from_public"] = True
            return masked
        # Any active/uncleared hidden job or sticky hidden snapshot masks camera snapshot.
        cleared_idle_bed = PrintStationDB._is_cleared_idle_bed(
            printer.get("status"), printer.get("plate_cleared_at"), tel
        )
        hide_snapshot = (
            active_job_hidden
            or active_batch_hidden
            or partial_label
            or printer_job_hidden
            or snapshot_sticky_hidden
            or (tel_hidden and not cleared_idle_bed)
        )
        if hide_snapshot:
            masked["has_snapshot"] = False
            masked["snapshot_updated_at"] = None
            masked["snapshot_kind"] = None
        if active_job_hidden or active_batch_hidden or tel_hidden or partial_label or printer_job_hidden:
            masked["print_preview"] = None
            if isinstance(tel, dict):
                tel_copy = dict(tel)
                tel_copy.pop("subtask_name", None)
                tel_copy.pop("subtask_id", None)
                tel_copy.pop("part_names", None)
                tel_copy.pop("print_guid", None)
                tel_copy.pop("job_codes", None)
                tel_copy["job_code"] = None
                masked["telemetry"] = tel_copy
        return masked

    def _build_state(self, *, include_hidden: bool, admin_viewer: bool = False) -> dict[str, Any]:
        conn = self._connect()
        is_public = not include_hidden
        hidden_sql = "" if include_hidden else " AND COALESCE(public_hidden, 0) = 0"
        hidden_ids, hidden_codes = (
            (set(), set()) if include_hidden else self._hidden_job_refs(conn)
        )
        printers = [
            self._serialize_printer(r)
            for r in conn.execute(
                "SELECT * FROM printers ORDER BY sort_order ASC, id ASC"
            ).fetchall()
        ]
        active_jobs = [
            self._serialize_job(r, public=is_public)
            for r in conn.execute(
                "SELECT * FROM jobs WHERE ("
                "status IN ('printing', 'washing', 'curing') "
                "OR (status = 'queued' AND printer_id IS NOT NULL)"
                f"){hidden_sql} "
                "ORDER BY started_at ASC, id ASC"
            ).fetchall()
        ]
        queued_fdm = [
            self._serialize_job(r, public=is_public)
            for r in conn.execute(
                f"SELECT * FROM jobs WHERE track = 'fdm' AND status = 'queued' AND printer_id IS NULL{hidden_sql} "
                "ORDER BY created_at ASC, id ASC"
            ).fetchall()
        ]
        queued_sla = [
            self._serialize_job(r, public=is_public)
            for r in conn.execute(
                f"SELECT * FROM jobs WHERE track = 'sla' AND status = 'queued' AND printer_id IS NULL{hidden_sql} "
                "ORDER BY created_at ASC, id ASC"
            ).fetchall()
        ]
        ready_jobs = [
            self._serialize_job(r, public=is_public)
            for r in conn.execute(
                f"SELECT * FROM jobs WHERE status = 'ready'{hidden_sql} "
                "ORDER BY updated_at DESC, id DESC"
            ).fetchall()
        ]
        batch_rows = conn.execute(
            "SELECT * FROM batches WHERE status IN ('printing', 'washing', 'curing', 'ready') "
            "ORDER BY id DESC"
        ).fetchall()
        batches: list[dict[str, Any]] = []
        hidden_batch_ids: set[int] = set()
        partial_batch_labels: dict[int, str] = {}
        for r in batch_rows:
            serialized = self._serialize_batch(conn, r, include_hidden=include_hidden)
            if not include_hidden:
                total_in_batch = conn.execute(
                    "SELECT COUNT(*) AS c FROM jobs WHERE batch_id = ?",
                    (r["id"],),
                ).fetchone()["c"]
                visible_count = len(serialized["job_ids"])
                if visible_count == 0 and total_in_batch > 0:
                    hidden_batch_ids.add(int(r["id"]))
                    continue
                if 0 < visible_count < total_in_batch:
                    unit = "part" if visible_count == 1 else "parts"
                    partial_batch_labels[int(r["id"])] = f"{serialized['code']} ({visible_count} {unit})"
            batches.append(serialized)
        hidden_printer_ids: set[str] = set()
        if not include_hidden and (hidden_ids or hidden_codes):
            hidden_printer_ids = {
                str(r["printer_id"])
                for r in conn.execute(
                    "SELECT DISTINCT printer_id FROM jobs "
                    "WHERE COALESCE(public_hidden, 0) != 0 AND printer_id IS NOT NULL "
                    "AND status IN ('queued', 'printing', 'washing', 'curing')"
                ).fetchall()
                if r["printer_id"]
            }
        hidden_snapshot_printer_ids: set[str] = set()
        if not include_hidden:
            hidden_snapshot_printer_ids = {
                str(r["id"])
                for r in conn.execute(
                    "SELECT id FROM printers WHERE COALESCE(snapshot_hidden, 0) != 0"
                ).fetchall()
            }
        if not include_hidden and (
            hidden_ids
            or hidden_codes
            or hidden_batch_ids
            or partial_batch_labels
            or hidden_printer_ids
            or hidden_snapshot_printer_ids
        ):
            printers = [
                self._mask_printer_if_hidden(
                    p,
                    hidden_ids,
                    hidden_codes,
                    hidden_batch_ids,
                    partial_batch_labels,
                    hidden_printer_ids,
                    hidden_snapshot_printer_ids,
                    admin_viewer=admin_viewer,
                )
                for p in printers
            ]
        open_issues = [
            self._serialize_issue(r)
            for r in conn.execute(
                "SELECT * FROM issues WHERE resolved = 0 ORDER BY created_at DESC, id DESC"
            ).fetchall()
            if include_hidden
            or str(r["job_code"] or "").strip().upper() not in hidden_codes
        ]
        return {
            "server_time": utc_now_iso(),
            "settings": self.get_settings(include_secret=False),
            "printers": printers,
            "jobs": {
                "active": active_jobs,
                "queued_fdm": queued_fdm,
                "queued_sla": queued_sla,
                "ready": ready_jobs,
            },
            "batches": batches,
            "open_issues": open_issues,
            "presets": {
                "resins": list(PRESETS["resins"]),
                "filaments": list(PRESETS["filaments"]),
            },
        }

    def get_public_state(self, *, admin_viewer: bool = False) -> dict[str, Any]:
        return self._build_state(include_hidden=False, admin_viewer=admin_viewer)

    def _get_history_counts(self, conn: sqlite3.Connection) -> dict[str, int]:
        counts = {
            "total": 0,
            "picked_up": 0,
            "cancelled": 0,
            "failed": 0,
            "fdm": 0,
            "sla": 0,
            "hidden": 0,
        }
        rows = conn.execute(
            "SELECT status, track, COALESCE(public_hidden, 0) AS public_hidden, COUNT(*) AS c "
            "FROM jobs WHERE status IN ('picked_up', 'failed', 'cancelled') "
            "GROUP BY status, track, COALESCE(public_hidden, 0)"
        ).fetchall()
        for row in rows:
            c = int(row["c"])
            counts["total"] += c
            st = str(row["status"])
            if st in counts:
                counts[st] += c
            tr = str(row["track"])
            if tr in ("fdm", "sla"):
                counts[tr] += c
            if int(row["public_hidden"]) != 0:
                counts["hidden"] += c
        return counts

    def get_admin_state(self) -> dict[str, Any]:
        state = self._build_state(include_hidden=True)
        conn = self._connect()
        state["settings"] = self.get_settings(include_secret=True)
        history = [
            self._serialize_job(r)
            for r in conn.execute(
                "SELECT * FROM jobs WHERE status IN ('picked_up', 'failed', 'cancelled') "
                "ORDER BY updated_at DESC, id DESC LIMIT 30"
            ).fetchall()
        ]
        state["history"] = history
        state["jobs"]["history"] = history
        state["history_counts"] = self._get_history_counts(conn)
        state["issues"] = list(state["open_issues"])
        return state

    def get_admin_history(
        self,
        *,
        status: str = "all",
        track: str = "all",
        sort: str = "archived_desc",
        query: str = "",
    ) -> dict[str, Any]:
        status_clean = str(status or "all").strip().lower()
        if status_clean not in ("all", "picked_up", "cancelled", "failed"):
            raise DBError(
                "status must be one of 'all', 'picked_up', 'cancelled', or 'failed'.",
                400,
            )
        track_clean = str(track or "all").strip().lower()
        if track_clean not in ("all", "fdm", "sla"):
            raise DBError("track must be one of 'all', 'fdm', or 'sla'.", 400)

        order_map = {
            "archived_desc": "ORDER BY updated_at DESC, id DESC",
            "archived_asc": "ORDER BY updated_at ASC, id ASC",
            "completed_desc": "ORDER BY COALESCE(completed_at, updated_at, created_at) DESC, id DESC",
            "completed_asc": "ORDER BY COALESCE(completed_at, updated_at, created_at) ASC, id ASC",
            "code_desc": "ORDER BY id DESC",
            "code_asc": "ORDER BY id ASC",
        }
        sort_clean = str(sort or "archived_desc").strip().lower()
        order_sql = order_map.get(sort_clean)
        if not order_sql:
            raise DBError(
                "sort must be one of 'archived_desc', 'archived_asc', "
                "'completed_desc', 'completed_asc', 'code_desc', or 'code_asc'.",
                400,
            )

        clauses: list[str] = []
        params: list[Any] = []
        if status_clean == "all":
            clauses.append("status IN ('picked_up', 'failed', 'cancelled')")
        else:
            clauses.append("status = ?")
            params.append(status_clean)
        if track_clean != "all":
            clauses.append("track = ?")
            params.append(track_clean)

        q_clean = str(query or "").strip().lower()
        if q_clean:
            like = f"%{q_clean}%"
            clauses.append(
                "("
                "LOWER(COALESCE(code, '')) LIKE ? OR "
                "LOWER(COALESCE(maker_name, '')) LIKE ? OR "
                "LOWER(COALESCE(contact, '')) LIKE ? OR "
                "LOWER(COALESCE(part_name, '')) LIKE ? OR "
                "LOWER(COALESCE(material, '')) LIKE ? OR "
                "LOWER(COALESCE(secondary_material, '')) LIKE ? OR "
                "LOWER(COALESCE(notes, '')) LIKE ? OR "
                "LOWER(COALESCE(file_name, '')) LIKE ?"
                ")"
            )
            params.extend([like] * 8)

        conn = self._connect()
        counts = self._get_history_counts(conn)
        sql = f"SELECT * FROM jobs WHERE {' AND '.join(clauses)} {order_sql}"
        jobs = [self._serialize_job(r) for r in conn.execute(sql, params).fetchall()]
        return {
            "server_time": utc_now_iso(),
            "jobs": jobs,
            "total": len(jobs),
            "counts": counts,
            "filters": {
                "status": status_clean,
                "track": track_clean,
                "sort": sort_clean,
                "query": q_clean,
            },
        }

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def create_job(
        self,
        *,
        track: str,
        maker_name: str,
        contact: str,
        part_name: str,
        material: str,
        time_bucket: str,
        est_minutes: int | None = None,
        preferred_printer_id: str | None = None,
        delivery_mode: str = "upload",
        file_name: str | None = None,
        file_path: str | None = None,
        file_size: int | None = None,
        preflight_json: str | None = None,
        preview_path: str | None = None,
        notes: str = "",
        color_mode: str = "single",
        secondary_material: str = "",
        color_swap_z_mm: float | None = None,
        secondary_file_path: str = "",
        secondary_file_name: str = "",
        extra_files: list[dict[str, Any]] | None = None,
        copies: int = 1,
        upload_token: str | None = None,
    ) -> tuple[dict[str, Any], str]:
        if track not in VALID_TRACKS:
            raise DBError("track must be 'fdm' or 'sla'.", 400)
        maker_name = maker_name.strip()
        if not maker_name or len(maker_name) > 80:
            raise DBError("maker_name is required (max 80 chars).", 400)
        contact = contact.strip()[:100]
        part_name = part_name.strip()
        if not part_name or len(part_name) > 120:
            raise DBError("part_name is required (max 120 chars).", 400)
        material = material.strip()[:60]
        if not material:
            material = "PLA Any" if track == "fdm" else "Grey V5"
        if time_bucket not in VALID_TIME_BUCKETS:
            raise DBError(
                "time_bucket must be one of '<1h', '1-3h', '3-6h', 'overnight'.",
                400,
            )
        if delivery_mode not in VALID_DELIVERY_MODES:
            raise DBError("delivery_mode must be 'upload' or 'usb'.", 400)
        if est_minutes is None:
            est_minutes = DEFAULT_EST_MINUTES[time_bucket]
        elif not isinstance(est_minutes, int) or isinstance(est_minutes, bool) or not (1 <= est_minutes <= 4320):
            raise DBError("est_minutes must be an integer between 1 and 4320.", 400)

        color_mode_norm = str(color_mode or "single").strip().lower() or "single"
        if color_mode_norm not in VALID_COLOR_MODES:
            raise DBError(
                "color_mode must be one of 'single', 'layer_swap', or 'two_part'.",
                400,
            )
        if track != "fdm" and color_mode_norm != "single":
            raise DBError("Double-color mode is only supported for FDM printers.", 400)

        sec_mat_clean = ""
        swap_z_clean: float | None = None
        sec_path_clean = ""
        sec_name_clean = ""

        if color_mode_norm in ("layer_swap", "two_part"):
            raw_sec = str(secondary_material or "").strip()
            if not raw_sec or len(raw_sec) > 40:
                raise DBError(
                    "secondary_material is required for double-color mode (max 40 chars).",
                    400,
                )
            primary_part = material.split("+", 1)[0].strip() if "+" in material else material.strip()
            if not primary_part:
                primary_part = "PLA Any"
            if primary_part.lower() == raw_sec.lower():
                raise DBError(
                    "Secondary color must be different from primary color.",
                    400,
                )
            sec_mat_clean = raw_sec
            material = f"{primary_part} + {sec_mat_clean}"[:85]

            if color_mode_norm == "layer_swap":
                if (
                    color_swap_z_mm is None
                    or isinstance(color_swap_z_mm, bool)
                ):
                    raise DBError(
                        "color_swap_z_mm is required for layer_swap mode (0.2 to 255.8 mm).",
                        400,
                    )
                try:
                    z_val = float(color_swap_z_mm)
                except (TypeError, ValueError):
                    raise DBError(
                        "color_swap_z_mm must be a number between 0.2 and 255.8 mm.",
                        400,
                    )
                if not math.isfinite(z_val) or not (0.2 <= z_val <= 255.8):
                    raise DBError(
                        "color_swap_z_mm must be between 0.2 and 255.8 mm.",
                        400,
                    )
                swap_z_clean = round(z_val, 2)
            else:
                sec_path_clean = str(secondary_file_path or "").strip()
                sec_name_clean = str(secondary_file_name or "").strip()
                if delivery_mode == "upload" and not sec_path_clean:
                    raise DBError(
                        "A second aligned STL file (file2) is required for two_part mode.",
                        400,
                    )

        notes = notes.strip()[:500]

        if isinstance(copies, bool) or not isinstance(copies, int) or not (1 <= copies <= 20):
            raise DBError("copies must be an integer between 1 and 20.", 400)
        primary_copies = copies

        extra_files_clean: list[dict[str, Any]] = []
        if extra_files:
            if not isinstance(extra_files, list):
                raise DBError("extra_files must be a list.", 400)
            if color_mode_norm == "two_part":
                raise DBError("Multi-STL batch upload cannot be combined with two_part mode.", 400)
            if len(extra_files) > 9:
                raise DBError("At most 10 STL files may be uploaded per job.", 400)
            for item in extra_files:
                if not isinstance(item, dict):
                    raise DBError("Invalid extra_files entry.", 400)
                ef_name = str(item.get("file_name") or "").strip()
                ef_path = str(item.get("file_path") or "").strip()
                ef_size = item.get("file_size", 0)
                ef_copies = item.get("copies", 1)
                if not ef_name or not ef_path:
                    raise DBError("Each extra_files entry requires file_name and file_path.", 400)
                if isinstance(ef_size, bool) or not isinstance(ef_size, int) or ef_size < 0:
                    raise DBError("extra_files file_size must be a non-negative integer.", 400)
                if isinstance(ef_copies, bool) or not isinstance(ef_copies, int) or not (1 <= ef_copies <= 20):
                    raise DBError("Each file copy count must be an integer between 1 and 20.", 400)
                extra_files_clean.append({
                    "file_name": ef_name,
                    "file_path": ef_path,
                    "file_size": ef_size,
                    "copies": ef_copies,
                })
        total_copies_check = primary_copies + sum(e["copies"] for e in extra_files_clean)
        if total_copies_check > 20:
            raise DBError("At most 20 total part copies may be submitted on one build plate.", 400)
        extra_files_json = json.dumps(extra_files_clean, ensure_ascii=False)

        pref_id = (preferred_printer_id or "").strip() or None
        upload_digest = hash_token(upload_token) if upload_token else None
        raw_cancel_token = self._upload_cancel_token(upload_token) if upload_token else secrets.token_urlsafe(24)
        token_digest = hash_token(raw_cancel_token)
        now = utc_now_iso()

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if upload_digest and conn.execute(
                    "SELECT 1 FROM jobs WHERE upload_digest = ?", (upload_digest,)
                ).fetchone():
                    raise DBError("This upload already has a ticket.", 409)
                if pref_id is not None:
                    p_row = conn.execute(
                        "SELECT id FROM printers WHERE id = ?", (pref_id,)
                    ).fetchone()
                    if p_row is None:
                        raise DBError(f"Unknown preferred_printer_id '{pref_id}'.", 400)

                seq = self._next_counter(conn, "job")
                code = f"SZ-{seq:03d}"
                cur = conn.execute(
                    """
                    INSERT INTO jobs (
                        code, track, maker_name, contact, part_name, material,
                        time_bucket, est_minutes, preferred_printer_id, delivery_mode,
                        file_name, file_path, file_size, copies, preflight_json, preview_path,
                        color_mode, secondary_material, color_swap_z_mm,
                        secondary_file_path, secondary_file_name, extra_files_json,
                        status, notes, cancel_token, created_at, updated_at, upload_digest
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?, ?, ?, ?, ?)
                    """,
                    (
                        code,
                        track,
                        maker_name,
                        contact,
                        part_name,
                        material,
                        time_bucket,
                        est_minutes,
                        pref_id,
                        delivery_mode,
                        file_name,
                        file_path,
                        file_size,
                        primary_copies,
                        preflight_json,
                        preview_path,
                        color_mode_norm,
                        sec_mat_clean,
                        swap_z_clean,
                        sec_path_clean,
                        sec_name_clean,
                        extra_files_json,
                        notes,
                        token_digest,
                        now,
                        now,
                        upload_digest,
                    ),
                )
                job_id = cur.lastrowid
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return self._serialize_job(row), raw_cancel_token

    @staticmethod
    def _upload_cancel_token(upload_token: str) -> str:
        return hash_token("print-upload-cancel:" + upload_token)

    def get_upload_receipt(self, upload_token: str) -> dict[str, Any] | None:
        row = self._connect().execute(
            "SELECT * FROM jobs WHERE upload_digest = ?", (hash_token(upload_token),)
        ).fetchone()
        if row is None:
            return None
        return {"job": self._serialize_job(row), "cancel_token": self._upload_cancel_token(upload_token)}

    def cancel_job_with_token(self, job_id: int, cancel_token: str) -> dict[str, Any]:
        if not cancel_token or not isinstance(cancel_token, str):
            raise DBError("cancel_token is required.", 403)
        provided_digest = hash_token(cancel_token.strip())
        now = utc_now_iso()

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if row is None:
                    raise DBError("Job not found.", 404)
                if not hmac.compare_digest(str(row["cancel_token"]), provided_digest):
                    raise DBError("Invalid cancel token.", 403)
                if row["status"] != "queued" or job_is_assigned(row):
                    raise DBError(
                        "Only jobs still waiting in the queue can be self-cancelled.",
                        409,
                    )
                conn.execute(
                    "UPDATE jobs SET status = 'cancelled', updated_at = ? WHERE id = ?",
                    (now, job_id),
                )
                updated = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self._serialize_job(updated)

    def get_job_file_info(self, job_id: int) -> dict[str, Any] | None:
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, maker_name, file_name, file_path, file_size FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def get_job_secondary_file_info(self, job_id: int) -> dict[str, Any] | None:
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, maker_name, secondary_file_name AS file_name, "
            "secondary_file_path AS file_path FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def get_job_file_by_index(self, job_id: int, index: int) -> dict[str, Any] | None:
        if isinstance(index, bool) or not isinstance(index, int) or index < 0:
            return None
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, maker_name, file_name, file_path, file_size, extra_files_json "
            "FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        if index == 0:
            if not row["file_path"]:
                return None
            return {
                "id": row["id"],
                "code": row["code"],
                "maker_name": row["maker_name"],
                "file_name": row["file_name"],
                "file_path": row["file_path"],
                "file_size": row["file_size"],
            }
        extras = self._parse_extra_files(row["extra_files_json"])
        pos = index - 1
        if pos >= len(extras):
            return None
        entry = extras[pos]
        return {
            "id": row["id"],
            "code": row["code"],
            "maker_name": row["maker_name"],
            "file_name": entry["file_name"],
            "file_path": entry["file_path"],
            "file_size": entry["file_size"],
        }

    def get_job_all_files(self, job_id: int) -> list[dict[str, Any]]:
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, maker_name, file_name, file_path, file_size, copies, "
            "extra_files_json, secondary_file_name, secondary_file_path "
            "FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return []
        primary_copies = int(row["copies"] or 1) if "copies" in row.keys() else 1
        out: list[dict[str, Any]] = []
        if row["file_path"]:
            out.append({
                "id": row["id"],
                "code": row["code"],
                "maker_name": row["maker_name"],
                "index": 0,
                "role": "primary",
                "file_name": row["file_name"] or os.path.basename(row["file_path"]),
                "file_path": row["file_path"],
                "file_size": row["file_size"],
                "copies": primary_copies,
            })
        for idx, entry in enumerate(self._parse_extra_files(row["extra_files_json"]), start=1):
            out.append({
                "id": row["id"],
                "code": row["code"],
                "maker_name": row["maker_name"],
                "index": idx,
                "role": "extra",
                "file_name": entry["file_name"],
                "file_path": entry["file_path"],
                "file_size": entry["file_size"],
                "copies": entry.get("copies", 1),
            })
        if row["secondary_file_path"]:
            out.append({
                "id": row["id"],
                "code": row["code"],
                "maker_name": row["maker_name"],
                "index": None,
                "role": "secondary",
                "file_name": row["secondary_file_name"] or os.path.basename(row["secondary_file_path"]),
                "file_path": row["secondary_file_path"],
                "file_size": None,
            })
        return out

    def get_job_sliced_file_info(self, job_id: int) -> dict[str, Any] | None:
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, maker_name, file_name, sliced_file_name, sliced_file_path FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        return dict(row)

    def get_job_preview_path(
        self, job_id: int, *, include_hidden: bool = True
    ) -> str | None:
        conn = self._connect()
        row = conn.execute(
            "SELECT preview_path, status, COALESCE(public_hidden, 0) AS public_hidden FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None or not row["preview_path"]:
            return None
        if not include_hidden:
            if int(row["public_hidden"]) != 0:
                return None
            if row["status"] in ("picked_up", "cancelled", "failed"):
                return None
        return str(row["preview_path"])

    def get_job_stl_info(
        self,
        job_id: int,
        *,
        index: int = 0,
        secondary: bool = False,
        include_hidden: bool = False,
    ) -> dict[str, Any] | None:
        if not secondary and (isinstance(index, bool) or not isinstance(index, int) or index < 0):
            return None
        conn = self._connect()
        row = conn.execute(
            "SELECT id, code, status, file_name, file_path, secondary_file_name, secondary_file_path, "
            "extra_files_json, COALESCE(public_hidden, 0) AS public_hidden FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return None
        if not include_hidden:
            if int(row["public_hidden"]) != 0:
                return None
            if row["status"] in ("picked_up", "cancelled", "failed"):
                return None
        if secondary:
            fp = row["secondary_file_path"]
            fn = row["secondary_file_name"]
        elif index == 0:
            fp = row["file_path"]
            fn = row["file_name"]
        else:
            extras = self._parse_extra_files(row["extra_files_json"])
            pos = index - 1
            if pos >= len(extras):
                return None
            fp = extras[pos].get("file_path")
            fn = extras[pos].get("file_name")
        if not fp:
            return None
        check_name = str(fn or os.path.basename(str(fp))).lower()
        if not (check_name.endswith(".stl") and str(fp).lower().endswith(".stl")):
            return None
        return {
            "id": row["id"],
            "code": row["code"],
            "file_name": fn or os.path.basename(str(fp)),
            "file_path": str(fp),
        }

    def get_bambu_print_preview(
        self, printer_id: str, task_id: str, *, include_hidden: bool = False
    ) -> tuple[str, bytes] | None:
        conn = self._connect()
        if not include_hidden and self.is_printer_hidden_from_public(printer_id, conn=conn):
            return None
        row = conn.execute(
            "SELECT mime_type, image FROM bambu_print_previews WHERE printer_id = ? AND task_id = ?",
            (printer_id, task_id),
        ).fetchone()
        return (row["mime_type"], row["image"]) if row else None

    def get_job_preflight(self, job_id: int) -> dict[str, Any]:
        conn = self._connect()
        row = conn.execute(
            "SELECT preflight_json FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None or not row["preflight_json"]:
            return {}
        try:
            parsed = json.loads(row["preflight_json"])
            return parsed if isinstance(parsed, dict) else {}
        except Exception:
            return {}

    def is_job_slicer_eligible(self, job_id: int) -> bool:
        conn = self._connect()
        row = conn.execute(
            "SELECT track, status, COALESCE(non_hardware, 0) AS non_hardware FROM jobs WHERE id = ?",
            (job_id,),
        ).fetchone()
        if row is None:
            return False
        return (
            row["track"] == "fdm"
            and row["status"] == "queued"
            and int(row["non_hardware"]) == 0
        )

    def get_slicer_pending_jobs(self) -> list[dict[str, Any]]:
        conn = self._connect()
        rows = conn.execute(
            "SELECT * FROM jobs WHERE status = 'queued' AND track = 'fdm' "
            "AND COALESCE(non_hardware, 0) = 0 "
            "ORDER BY created_at ASC, id ASC"
        ).fetchall()
        pending: list[dict[str, Any]] = []
        for row in rows:
            job = self._serialize_job(row)
            pf = job["preflight"] or {}
            if not job["has_file"] or job["has_sliced_file"] or pf.get("sliced"):
                continue
            if pf.get("slice_terminal") is True:
                term_digest = str(pf.get("slice_terminal_digest") or "").strip()
                cur_digest = str(row["upload_digest"] or "").strip()
                if not term_digest or term_digest == cur_digest:
                    continue
            pending.append({
                "id": job["id"],
                "code": job["code"],
                "track": job["track"],
                "material": job["material"],
                "part_name": job["part_name"],
                "file_name": job["file_name"],
                "color_mode": job["color_mode"],
                "secondary_material": job["secondary_material"],
                "color_swap_z_mm": job["color_swap_z_mm"],
                "has_secondary_file": job["has_secondary_file"],
                "secondary_file_name": job["secondary_file_name"],
                "file_count": job["file_count"],
                "files": job["files"],
                "copies": job["copies"],
                "total_copies": job["total_copies"],
                "upload_digest": str(row["upload_digest"] or ""),
                "has_preview": bool(job.get("has_preview")),
                "preflight": job["preflight"],
            })
        return pending

    list_pending_slicer_jobs = get_slicer_pending_jobs

    def update_job_slicer_result(
        self,
        job_id: int,
        *,
        preflight_patch: dict[str, Any] | None = None,
        est_minutes: int | None = None,
        daytime_cap_minutes: int | None = None,
        sliced_file_path: str | None = None,
        sliced_file_name: str | None = None,
        preview_path: str | None = None,
    ) -> dict[str, Any]:
        if est_minutes is not None:
            if isinstance(est_minutes, bool) or not isinstance(est_minutes, int) or not (1 <= est_minutes <= 4320):
                raise DBError("est_minutes must be an integer between 1 and 4320.", 400)

        now = utc_now_iso()
        old_files_to_remove: list[str] = []
        uploads_real = os.path.realpath(self.uploads_dir)

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if row is None:
                    raise DBError("Job not found.", 404)

                existing_pf: dict[str, Any] = {}
                if row["preflight_json"]:
                    try:
                        parsed = json.loads(row["preflight_json"])
                        if isinstance(parsed, dict):
                            existing_pf = parsed
                    except Exception:
                        existing_pf = {}

                merged_pf: dict[str, Any] = dict(existing_pf)
                is_sliced_success = bool(
                    sliced_file_path is not None or (preflight_patch and preflight_patch.get("sliced"))
                )
                if preflight_patch:
                    stale_err_tokens = (
                        "exceeds bambu lab x2d",
                        "could not be placed on bed",
                        "slicer error:",
                        "slicer timed out",
                        "slicer exited with code",
                    )
                    old_warns = [
                        w for w in (existing_pf.get("warnings") or [])
                        if isinstance(w, str)
                        and "daytime cap" not in w.lower()
                        and (not is_sliced_success or not any(tok in w.lower() for tok in stale_err_tokens))
                    ]
                    new_warns = [
                        w for w in (preflight_patch.get("warnings") or [])
                        if isinstance(w, str)
                    ]
                    for k, v in preflight_patch.items():
                        if k == "warnings":
                            continue
                        if k in ("color_mode", "color_swap_z_mm", "swap_layer", "colors", "part_count", "parts"):
                            if v not in (None, "", []):
                                merged_pf[k] = v
                            elif k not in merged_pf:
                                merged_pf[k] = v
                            continue
                        if v is not None or k not in merged_pf:
                            merged_pf[k] = v
                    combined_warns: list[str] = []
                    for w in old_warns + new_warns:
                        if w and w not in combined_warns:
                            combined_warns.append(w)
                    merged_pf["warnings"] = combined_warns
                if is_sliced_success:
                    for clear_key in (
                        "slice_failed",
                        "slice_error",
                        "slice_terminal",
                        "slice_terminal_digest",
                        "slice_attempts",
                        "slice_failed_at",
                    ):
                        merged_pf.pop(clear_key, None)

                for keep_key in ("color_mode", "color_swap_z_mm", "swap_layer", "colors", "part_count", "parts"):
                    if keep_key in existing_pf and existing_pf[keep_key] not in (None, "", []):
                        if merged_pf.get(keep_key) in (None, "", []):
                            merged_pf[keep_key] = existing_pf[keep_key]

                final_est: int | None = est_minutes
                if final_est is None and isinstance(merged_pf.get("est_minutes"), int):
                    cand = merged_pf["est_minutes"]
                    if not isinstance(cand, bool) and 1 <= cand <= 4320:
                        final_est = cand
                if final_est is None:
                    final_est = row["est_minutes"]

                new_time_bucket = row["time_bucket"]
                if daytime_cap_minutes is not None and isinstance(final_est, int):
                    new_time_bucket = bucket_for_minutes(final_est, daytime_cap_minutes)
                    if final_est > daytime_cap_minutes:
                        merged_pf["auto_overnight"] = True
                        warns = list(merged_pf.get("warnings") or [])
                        if not any("daytime cap" in w.lower() for w in warns if isinstance(w, str)):
                            hrs = final_est // 60
                            mins = final_est % 60
                            warns.append(
                                f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
                            )
                            merged_pf["warnings"] = warns
                    else:
                        merged_pf["auto_overnight"] = False
                        merged_pf["warnings"] = [
                            w for w in (merged_pf.get("warnings") or [])
                            if isinstance(w, str) and "daytime cap" not in w.lower()
                        ]

                new_preflight_json = (
                    json.dumps(merged_pf, ensure_ascii=False)
                    if merged_pf
                    else row["preflight_json"]
                )

                new_sliced_path = row["sliced_file_path"] or ""
                new_sliced_name = row["sliced_file_name"] or ""
                if sliced_file_path is not None:
                    if new_sliced_path and new_sliced_path != sliced_file_path:
                        old_files_to_remove.append(new_sliced_path)
                    new_sliced_path = sliced_file_path
                    new_sliced_name = sliced_file_name or os.path.basename(sliced_file_path)

                new_preview_path = row["preview_path"]
                if preview_path is not None:
                    if new_preview_path and new_preview_path != preview_path:
                        old_files_to_remove.append(new_preview_path)
                    new_preview_path = preview_path

                conn.execute(
                    """
                    UPDATE jobs
                    SET preflight_json = ?,
                        est_minutes = ?,
                        time_bucket = ?,
                        sliced_file_path = ?,
                        sliced_file_name = ?,
                        preview_path = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        new_preflight_json,
                        final_est,
                        new_time_bucket,
                        new_sliced_path,
                        new_sliced_name,
                        new_preview_path,
                        now,
                        job_id,
                    ),
                )
                updated = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        for old_p in old_files_to_remove:
            try:
                real_old = os.path.realpath(old_p)
                if os.path.commonpath([uploads_real, real_old]) == uploads_real and os.path.isfile(real_old):
                    os.unlink(real_old)
            except (OSError, ValueError):
                pass

        return self._serialize_job(updated)

    def start_job(
        self,
        job_id: int,
        printer_id: str,
        est_minutes: int | None = None,
    ) -> dict[str, Any]:
        now_dt = utc_now()
        now = format_iso(now_dt)

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                job = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if job is None:
                    raise DBError("Job not found.", 404)
                if job["status"] in ("picked_up", "cancelled"):
                    raise DBError(
                        f"Cannot start job in terminal status '{job['status']}'.", 409
                    )
                if "non_hardware" in job.keys() and int(job["non_hardware"] or 0) != 0:
                    raise DBError(
                        "Move this set-aside item back to Hardware before assigning a printer.",
                        409,
                    )

                printer = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                if printer is None:
                    raise DBError("Printer not found.", 404)
                if printer["track"] != job["track"]:
                    raise DBError("The job and printer must use the same print track.", 400)
                if job["status"] in ("queued", "printing") and job["printer_id"] not in (None, printer_id):
                    raise DBError("Re-queue this job before assigning it to a different printer.", 409)
                if printer["active_job_id"] not in (None, job_id) or printer["active_batch_id"] is not None:
                    raise DBError(f"Printer '{printer['name']}' has another job assigned.", 409)

                track_bambu = printer_tracks_bambu(printer)
                telemetry = self._live_bambu_telemetry(printer, now_dt)
                physical_running = telemetry.get("gcode_state") in ("PREPARE", "RUNNING", "PAUSE")
                live_job = physical_running and telemetry.get("job_code") == job["code"]
                if track_bambu and printer["active_job_id"] == job_id and (
                    (job_is_assigned(job) and not live_job) or (job["status"] == "printing" and live_job)
                ):
                    conn.execute("COMMIT")
                    return {"job": self._serialize_job(job), "printer": self._serialize_printer(printer)}
                if track_bambu and not live_job and (physical_running or printer["status"] != "free"):
                    raise DBError(f"Printer '{printer['name']}' must be free before assigning this job.", 409)
                if track_bambu and not live_job and not printer["plate_cleared_at"]:
                    raise DBError(f"Confirm the build plate is clear on '{printer['name']}' before assigning this job.", 409)
                if not track_bambu and printer["status"] in ("printing", "washing", "curing", "maintenance"):
                    raise DBError(
                        f"Printer '{printer['name']}' is currently '{printer['status']}'.",
                        409,
                    )

                minutes = est_minutes
                if minutes is None:
                    minutes = job["est_minutes"] or DEFAULT_EST_MINUTES.get(
                        job["time_bucket"], 60
                    )
                if isinstance(minutes, bool) or not isinstance(minutes, int) or not (1 <= minutes <= 4320):
                    raise DBError("est_minutes must be an integer between 1 and 4320.", 400)

                awaiting_printer = track_bambu and not live_job
                started_at = None if awaiting_printer else now
                ends_at = None if awaiting_printer else format_iso(now_dt + timedelta(minutes=minutes))

                conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        printer_id = ?,
                        batch_id = NULL,
                        est_minutes = ?,
                        started_at = ?,
                        ends_at = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    ("queued" if awaiting_printer else "printing", printer_id, minutes, started_at, ends_at, now, job_id),
                )
                conn.execute(
                    """
                    UPDATE printers
                    SET status = ?,
                        active_job_id = ?,
                        active_batch_id = NULL,
                        active_maker = ?,
                        started_at = ?,
                        ends_at = ?,
                        plate_cleared_at = NULL
                    WHERE id = ?
                    """,
                    ("free" if awaiting_printer else "printing", job_id, job["maker_name"], started_at, ends_at, printer_id),
                )
                updated_job = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                updated_printer = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return {
            "job": self._serialize_job(updated_job),
            "printer": self._serialize_printer(updated_printer),
        }

    def _active_formlabs_run(self, printer: sqlite3.Row, now: datetime) -> dict[str, Any]:
        updated_at = printer["telemetry_updated_at"]
        if printer["track"] != "sla" or not updated_at or now - parse_iso(updated_at) > timedelta(minutes=5):
            return {}
        telemetry = self._serialize_printer(printer)["telemetry"] or {}
        if telemetry.get("source") != "formlabs_cloud":
            return {}
        if telemetry.get("printer_status") == "printing" or (
            telemetry.get("printer_status") == "maintenance" and telemetry.get("subtask_name")
        ):
            return telemetry
        return {}

    def _bambu_job_is_active(self, printer: sqlite3.Row, code: str, now: datetime) -> bool:
        telemetry = self._live_bambu_telemetry(printer, now)
        return telemetry.get("job_code") == code and telemetry.get("gcode_state") in ("PREPARE", "RUNNING", "PAUSE")

    def _check_manual_job_completion(
        self, conn: sqlite3.Connection, job: sqlite3.Row, now: datetime
    ) -> None:
        if job["status"] not in ("queued", "cancelled", "failed", "ready"):
            raise DBError("Open the current job to change its status.", 409)
        if job["batch_id"] is not None and conn.execute(
            "SELECT 1 FROM batches WHERE id = ? AND status IN ('printing', 'washing', 'curing')",
            (job["batch_id"],),
        ).fetchone():
            raise DBError("Use the batch controls to mark this job ready.", 409)

        for printer in conn.execute("SELECT * FROM printers WHERE track = ?", (job["track"],)):
            if job["track"] == "fdm":
                running = self._bambu_job_is_active(printer, job["code"], now)
            else:
                telemetry = self._active_formlabs_run(printer, now)
                running = str(job["code"]).strip().upper() in set(
                    self._extract_telemetry_job_codes_ordered(telemetry)
                )
            if running:
                raise DBError("This print is active. Wait for it to finish.", 409)

    def update_job_status(
        self,
        job_id: int,
        status: str,
        *,
        est_minutes: int | None = None,
        clear_printer: bool | None = None,
        printer_status: str | None = None,
        manual_completion: bool = False,
    ) -> dict[str, Any]:
        if manual_completion and (status != "ready" or est_minutes is not None):
            raise DBError("Manual completion sets a job to Ready for Pickup.", 400)
        if status not in VALID_JOB_STATUSES:
            raise DBError(f"Invalid job status '{status}'.", 400)
        if est_minutes is not None:
            if isinstance(est_minutes, bool) or not isinstance(est_minutes, int) or not (1 <= est_minutes <= 4320):
                raise DBError("est_minutes must be an integer between 1 and 4320.", 400)
        if printer_status is not None and printer_status not in ("free", "done_clear_bed"):
            raise DBError("printer_status must be 'free' or 'done_clear_bed'.", 400)

        now_dt = utc_now()
        now = format_iso(now_dt)

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                job = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if job is None:
                    raise DBError("Job not found.", 404)

                if manual_completion:
                    self._check_manual_job_completion(conn, job, now_dt)
                assigned = job_is_assigned(job)
                if assigned and job["batch_id"] is not None:
                    raise DBError("Use the assigned batch to confirm or requeue these jobs.", 409)
                if assigned and not manual_completion and status not in ("queued", "failed", "cancelled"):
                    raise DBError("Wait for the printer to confirm this job before changing its print status.", 409)
                new_ends_at = None if manual_completion else job["ends_at"]
                new_est_minutes = job["est_minutes"]
                if est_minutes is not None:
                    new_est_minutes = est_minutes
                    new_ends_at = format_iso(now_dt + timedelta(minutes=est_minutes))

                completed_at = job["completed_at"]
                if status in ("ready", "picked_up") and not completed_at:
                    completed_at = now

                linked_printer = conn.execute(
                    "SELECT * FROM printers WHERE active_job_id = ?", (job_id,)
                ).fetchone()
                linked_printer_id = linked_printer["id"] if linked_printer else None
                if (
                    not manual_completion and status in ("queued", "ready", "picked_up", "failed", "cancelled")
                    and linked_printer is not None and self._bambu_job_is_active(linked_printer, job["code"], now_dt)
                ):
                    raise DBError(
                        "This print is active. Wait for the printer to stop before you change the job status.",
                        409,
                    )

                if status == "queued":
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued',
                            printer_id = NULL,
                            batch_id = NULL,
                            started_at = NULL,
                            ends_at = NULL,
                            completed_at = NULL,
                            est_minutes = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (new_est_minutes, now, job_id),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = ?,
                            est_minutes = ?,
                            ends_at = ?,
                            completed_at = ?,
                            updated_at = ?
                        WHERE id = ?
                        """,
                        (status, new_est_minutes, new_ends_at, completed_at, now, job_id),
                    )

                if linked_printer is not None:
                    if assigned or manual_completion:
                        conn.execute(
                            "UPDATE printers SET active_job_id = NULL, active_maker = NULL WHERE id = ?",
                            (linked_printer_id,),
                        )
                    elif status in ("washing", "curing"):
                        if clear_printer is True:
                            conn.execute(
                                """
                                UPDATE printers
                                SET status = 'free', active_job_id = NULL, active_batch_id = NULL,
                                    active_maker = NULL, started_at = NULL, ends_at = NULL
                                WHERE id = ?
                                """,
                                (linked_printer_id,),
                            )
                        else:
                            conn.execute(
                                "UPDATE printers SET status = ?, ends_at = ? WHERE id = ?",
                                (status, new_ends_at, linked_printer_id),
                            )
                    elif status in ("ready", "picked_up", "failed", "cancelled", "queued"):
                        should_clear = True if clear_printer is None else clear_printer
                        if printer_status == "done_clear_bed" or (
                            not should_clear and status in ("ready", "failed")
                        ):
                            is_hidden_job = "public_hidden" in job.keys() and int(job["public_hidden"] or 0) != 0
                            conn.execute(
                                """
                                UPDATE printers
                                SET status = 'done_clear_bed', active_job_id = NULL, active_batch_id = NULL,
                                    active_maker = CASE WHEN ? THEN NULL ELSE active_maker END,
                                    ends_at = NULL
                                WHERE id = ?
                                """,
                                (1 if is_hidden_job else 0, linked_printer_id),
                            )
                        else:
                            conn.execute(
                                """
                                UPDATE printers
                                SET status = 'free', active_job_id = NULL, active_batch_id = NULL,
                                    active_maker = NULL, started_at = NULL, ends_at = NULL
                                WHERE id = ?
                                """,
                                (linked_printer_id,),
                            )

                updated_job = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                updated_printer = (
                    conn.execute(
                        "SELECT * FROM printers WHERE id = ?", (linked_printer_id,)
                    ).fetchone()
                    if linked_printer_id
                    else None
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return {
            "job": self._serialize_job(updated_job),
            "printer": self._serialize_printer(updated_printer) if updated_printer else None,
        }

    def set_job_flags(
        self,
        job_id: int,
        *,
        public_hidden: bool | None = None,
        non_hardware: bool | None = None,
    ) -> dict[str, Any]:
        updates: list[tuple[str, int]] = []
        if public_hidden is not None:
            if not isinstance(public_hidden, bool):
                raise DBError("public_hidden must be a boolean.", 400)
            updates.append(("public_hidden", 1 if public_hidden else 0))
        if non_hardware is not None:
            if not isinstance(non_hardware, bool):
                raise DBError("non_hardware must be a boolean.", 400)
            updates.append(("non_hardware", 1 if non_hardware else 0))
        if not updates:
            raise DBError("No job flag updates provided.", 400)
        now = utc_now_iso()
        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT id, printer_id FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                if existing is None:
                    raise DBError(f"Job {job_id} not found.", 404)
                set_sql = ", ".join(f"{col} = ?" for col, _ in updates) + ", updated_at = ?"
                params = [val for _, val in updates] + [now, job_id]
                conn.execute(f"UPDATE jobs SET {set_sql} WHERE id = ?", params)
                if public_hidden is True and existing["printer_id"]:
                    conn.execute(
                        "UPDATE printers SET snapshot_hidden = 1 WHERE id = ?",
                        (existing["printer_id"],),
                    )
                updated_job = conn.execute(
                    "SELECT * FROM jobs WHERE id = ?", (job_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return {"job": self._serialize_job(updated_job)}

    def set_job_public_hidden(self, job_id: int, public_hidden: bool) -> dict[str, Any]:
        return self.set_job_flags(job_id, public_hidden=public_hidden)

    # ------------------------------------------------------------------
    # Batches (Formlabs SLA plate batching)
    # ------------------------------------------------------------------

    def create_batch(
        self,
        *,
        printer_id: str,
        resin: str,
        job_ids: list[int],
        est_minutes: int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(job_ids, list) or not job_ids:
            raise DBError("job_ids must be a non-empty list of job IDs.", 400)
        dedup_ids: list[int] = []
        seen: set[int] = set()
        for raw_id in job_ids:
            if isinstance(raw_id, bool) or not isinstance(raw_id, int):
                raise DBError("Every job_id must be an integer.", 400)
            if raw_id not in seen:
                seen.add(raw_id)
                dedup_ids.append(raw_id)

        now_dt = utc_now()
        now = format_iso(now_dt)

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                printer = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                if printer is None:
                    raise DBError("Printer not found.", 404)
                if printer["track"] != "sla":
                    raise DBError("Choose an SLA printer for this batch.", 400)
                if printer["active_batch_id"] is not None or printer["active_job_id"] is not None:
                    raise DBError("This printer already has an assigned job or batch.", 409)
                if printer["status"] in ("printing", "washing", "curing", "maintenance"):
                    raise DBError(
                        f"Printer '{printer['name']}' is currently '{printer['status']}'.",
                        409,
                    )
                if self._active_formlabs_run(printer, now_dt):
                    raise DBError(
                        f"Printer '{printer['name']}' reports an active Formlabs print. Wait for it to finish.",
                        409,
                    )

                placeholders = ",".join("?" for _ in dedup_ids)
                job_rows = conn.execute(
                    f"SELECT * FROM jobs WHERE id IN ({placeholders}) ORDER BY id ASC",
                    tuple(dedup_ids),
                ).fetchall()
                if len(job_rows) != len(dedup_ids):
                    found_ids = {int(r["id"]) for r in job_rows}
                    missing = [jid for jid in dedup_ids if jid not in found_ids]
                    raise DBError(f"Jobs not found: {missing}", 404)

                for j in job_rows:
                    if j["track"] != "sla":
                        raise DBError(
                            f"Job {j['code']} is track '{j['track']}', not 'sla'.", 400
                        )
                    if j["status"] != "queued":
                        raise DBError(
                            f"Job {j['code']} is '{j['status']}', not 'queued'.", 409
                        )
                    if job_is_assigned(j) or j["batch_id"] is not None:
                        raise DBError(f"Job {j['code']} is already assigned.", 409)
                    if "non_hardware" in j.keys() and int(j["non_hardware"] or 0) != 0:
                        raise DBError(
                            f"Move set-aside job {j['code']} back to Hardware before batching.",
                            409,
                        )

                minutes = est_minutes
                if minutes is None:
                    minutes = max(
                        (j["est_minutes"] or DEFAULT_EST_MINUTES.get(j["time_bucket"], 120))
                        for j in job_rows
                    )
                if isinstance(minutes, bool) or not isinstance(minutes, int) or not (1 <= minutes <= 4320):
                    raise DBError("est_minutes must be an integer between 1 and 4320.", 400)

                raw_resin = resin.strip()[:60]
                loaded_resin = str(printer["material"] or "").strip()[:60]
                specific_resin = raw_resin if (raw_resin and raw_resin.lower() != "any") else ""
                resin_clean = specific_resin or loaded_resin or "Grey V5"
                next_printer_material = loaded_resin or specific_resin or resin_clean

                seq = self._next_counter(conn, "batch")
                batch_code = f"BATCH-{seq:02d}"
                # Keep older rows and the batch status constraint compatible.
                # A saved estimate with no start time represents an assignment.
                cur = conn.execute(
                    """
                    INSERT INTO batches (code, printer_id, resin, pending_start_minutes, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (batch_code, printer_id, resin_clean, minutes, now, now),
                )
                batch_id = int(cur.lastrowid)

                conn.execute(
                    f"""
                    UPDATE jobs
                    SET batch_id = ?,
                        printer_id = ?,
                        started_at = NULL,
                        ends_at = NULL,
                        updated_at = ?
                    WHERE id IN ({placeholders})
                    """,
                    (batch_id, printer_id, now, *dedup_ids),
                )

                active_label = f"{batch_code} ({len(dedup_ids)} parts)"
                conn.execute(
                    """
                    UPDATE printers
                    SET material = ?,
                        active_batch_id = ?,
                        active_maker = ?,
                        started_at = NULL,
                        ends_at = NULL
                    WHERE id = ?
                    """,
                    (next_printer_material, batch_id, active_label, printer_id),
                )

                batch_row = conn.execute(
                    "SELECT * FROM batches WHERE id = ?", (batch_id,)
                ).fetchone()
                printer_row = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                updated_jobs = conn.execute(
                    "SELECT * FROM jobs WHERE batch_id = ? ORDER BY id ASC",
                    (batch_id,),
                ).fetchall()
                batch_payload = self._serialize_batch(conn, batch_row)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return {
            "batch": batch_payload,
            "printer": self._serialize_printer(printer_row),
            "jobs": [self._serialize_job(r) for r in updated_jobs],
        }

    def transition_batch_stage(
        self,
        batch_id: int,
        status: str,
        *,
        est_minutes: int | None = None,
        free_printer: bool = False,
        manual_completion: bool = False,
    ) -> dict[str, Any]:
        if manual_completion and (status != "ready" or est_minutes is not None):
            raise DBError("Manual completion sets a batch to Ready for Pickup.", 400)
        requeue = status == "queued"
        if status not in VALID_BATCH_STATUSES and not requeue:
            raise DBError(f"Invalid batch status '{status}'.", 400)
        if est_minutes is not None:
            if isinstance(est_minutes, bool) or not isinstance(est_minutes, int) or not (1 <= est_minutes <= 4320):
                raise DBError("est_minutes must be an integer between 1 and 4320.", 400)

        now_dt = utc_now()
        now = format_iso(now_dt)

        target_job_status = "picked_up" if status == "completed" else status

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                batch = conn.execute(
                    "SELECT * FROM batches WHERE id = ?", (batch_id,)
                ).fetchone()
                if batch is None:
                    raise DBError("Batch not found.", 404)

                pending_minutes = batch["pending_start_minutes"]
                if batch["status"] == "failed" and batch["started_at"] is None:
                    raise DBError("This batch assignment was released.", 409)
                if requeue and pending_minutes is None:
                    raise DBError("Requeue is available only before print confirmation.", 409)
                if manual_completion and pending_minutes is None and batch["status"] != "ready":
                    raise DBError("Open the current batch to change its status.", 409)
                if pending_minutes is not None and not manual_completion and status not in ("printing", "queued"):
                    raise DBError("Confirm that the printer has started before updating this batch.", 409)

                linked_printer = conn.execute(
                    "SELECT * FROM printers WHERE active_batch_id = ?", (batch_id,)
                ).fetchone()
                linked_printer_id = linked_printer["id"] if linked_printer else None
                releases_printer = bool(
                    manual_completion or requeue or status in ("ready", "completed", "failed") or free_printer
                )
                if releases_printer and linked_printer and self._active_formlabs_run(linked_printer, now_dt):
                    raise DBError("The printer reports an active print. Wait for it to finish.", 409)
                confirm_start = pending_minutes is not None and status == "printing"
                if confirm_start and (
                    not linked_printer or linked_printer["status"] == "maintenance" or free_printer
                ):
                    raise DBError("Assign the batch to an available SLA printer before confirming.", 409)
                if requeue and linked_printer and linked_printer["status"] == "printing":
                    raise DBError("The printer reports an active print. Check the printer before requeueing.", 409)

                if confirm_start and est_minutes is None:
                    est_minutes = pending_minutes
                started_at = now if confirm_start else None
                if est_minutes is not None:
                    new_ends_at: str | None = format_iso(
                        now_dt + timedelta(minutes=est_minutes)
                    )
                elif status == "printing":
                    new_ends_at = batch["ends_at"]
                else:
                    new_ends_at = None

                conn.execute(
                    """
                    UPDATE batches
                    SET status = ?, pending_start_minutes = NULL,
                        started_at = COALESCE(?, started_at), ends_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    ("failed" if requeue else status, started_at, new_ends_at, now, batch_id),
                )

                if requeue:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'queued', batch_id = NULL, printer_id = NULL,
                            started_at = NULL, ends_at = NULL, completed_at = NULL, updated_at = ?
                        WHERE batch_id = ?
                        """,
                        (now, batch_id),
                    )
                elif target_job_status in ("ready", "picked_up"):
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = ?,
                            ends_at = ?,
                            completed_at = COALESCE(completed_at, ?),
                            updated_at = ?
                        WHERE batch_id = ?
                          AND status NOT IN ('cancelled', 'failed')
                          AND (? != 'ready' OR status != 'picked_up')
                        """,
                        (target_job_status, new_ends_at, now, now, batch_id, target_job_status),
                    )
                else:
                    conn.execute(
                        """
                        UPDATE jobs
                        SET status = ?,
                            started_at = COALESCE(?, started_at),
                            ends_at = ?,
                            updated_at = ?
                        WHERE batch_id = ?
                          AND status NOT IN ('cancelled', 'picked_up')
                        """,
                        (target_job_status, started_at, new_ends_at, now, batch_id),
                    )

                if linked_printer is not None:
                    if manual_completion:
                        conn.execute(
                            "UPDATE printers SET active_batch_id = NULL, active_maker = NULL WHERE id = ?",
                            (linked_printer_id,),
                        )
                    elif requeue or status in ("ready", "completed", "failed") or free_printer:
                        conn.execute(
                            """
                            UPDATE printers
                            SET status = ?,
                                active_job_id = NULL,
                                active_batch_id = NULL,
                                active_maker = NULL,
                                started_at = NULL,
                                ends_at = NULL
                            WHERE id = ?
                            """,
                            (linked_printer["status"] if requeue else "free", linked_printer_id),
                        )
                    else:
                        if status == "printing":
                            conn.execute(
                                "UPDATE printers SET status = ?, started_at = COALESCE(?, started_at), ends_at = ?, plate_cleared_at = NULL WHERE id = ?",
                                (status, started_at, new_ends_at, linked_printer_id),
                            )
                        else:
                            conn.execute(
                                "UPDATE printers SET status = ?, started_at = COALESCE(?, started_at), ends_at = ? WHERE id = ?",
                                (status, started_at, new_ends_at, linked_printer_id),
                            )

                updated_batch = conn.execute(
                    "SELECT * FROM batches WHERE id = ?", (batch_id,)
                ).fetchone()
                updated_jobs = conn.execute(
                    "SELECT * FROM jobs WHERE batch_id = ? ORDER BY id ASC",
                    (batch_id,),
                ).fetchall()
                updated_printer = (
                    conn.execute(
                        "SELECT * FROM printers WHERE id = ?", (linked_printer_id,)
                    ).fetchone()
                    if linked_printer_id
                    else None
                )
                batch_payload = self._serialize_batch(conn, updated_batch)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return {
            "batch": batch_payload,
            "printer": self._serialize_printer(updated_printer) if updated_printer else None,
            "jobs": [self._serialize_job(r) for r in updated_jobs],
        }

    def get_batch_files(
        self,
        *,
        batch_id: int | None = None,
        job_ids: list[int] | None = None,
    ) -> tuple[str, list[dict[str, Any]]]:
        conn = self._connect()
        if batch_id is not None:
            batch = conn.execute(
                "SELECT id, code FROM batches WHERE id = ?", (batch_id,)
            ).fetchone()
            if batch is None:
                raise DBError("Batch not found.", 404)
            rows = conn.execute(
                "SELECT id, code, maker_name, file_name, file_path, file_size, copies, "
                "extra_files_json, secondary_file_name, secondary_file_path "
                "FROM jobs WHERE batch_id = ? ORDER BY id ASC",
                (batch_id,),
            ).fetchall()
            return str(batch["code"]), [dict(r) for r in rows]

        if not job_ids:
            raise DBError("job_ids query parameter is required.", 400)
        placeholders = ",".join("?" for _ in job_ids)
        rows = conn.execute(
            f"SELECT id, code, maker_name, file_name, file_path, file_size, copies, "
            f"extra_files_json, secondary_file_name, secondary_file_path "
            f"FROM jobs WHERE id IN ({placeholders}) ORDER BY id ASC",
            tuple(job_ids),
        ).fetchall()
        if not rows:
            raise DBError("No matching jobs found.", 404)
        return f"jobs_{'_'.join(str(i) for i in job_ids[:6])}", [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Printers (live fleet CRUD + extend_minutes)
    # ------------------------------------------------------------------

    def create_printer(
        self,
        *,
        name: str,
        track: str,
        model: str = "",
        material: str = "",
        printer_id: str | None = None,
        notes: str = "",
    ) -> dict[str, Any]:
        name = name.strip()
        if not name or len(name) > 60:
            raise DBError("Printer name is required (max 60 chars).", 400)
        if track not in VALID_TRACKS:
            raise DBError("track must be 'fdm' or 'sla'.", 400)
        model = model.strip()[:80] or ("FDM Printer" if track == "fdm" else "Formlabs SLA")
        material = material.strip()[:60] or ("PLA Any" if track == "fdm" else "Grey V5")
        notes = notes.strip()[:300]

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if printer_id is not None and printer_id.strip():
                    pid = printer_id.strip().lower()
                    if not re.match(r"^[a-z0-9][a-z0-9_-]{0,48}$", pid):
                        raise DBError(
                            "Printer id must match ^[a-z0-9][a-z0-9_-]{0,48}$.", 400
                        )
                    exists = conn.execute(
                        "SELECT 1 FROM printers WHERE id = ?", (pid,)
                    ).fetchone()
                    if exists:
                        raise DBError(f"Printer id '{pid}' already exists.", 409)
                else:
                    base = slugify_printer_id(name)
                    pid = base
                    suffix = 2
                    while conn.execute(
                        "SELECT 1 FROM printers WHERE id = ?", (pid,)
                    ).fetchone():
                        pid = f"{base}-{suffix}"
                        suffix += 1

                max_order_row = conn.execute(
                    "SELECT COALESCE(MAX(sort_order), 0) AS m FROM printers"
                ).fetchone()
                sort_order = int(max_order_row["m"]) + 1

                conn.execute(
                    """
                    INSERT INTO printers (id, name, model, track, status, material, notes, sort_order)
                    VALUES (?, ?, ?, ?, 'free', ?, ?, ?)
                    """,
                    (pid, name, model, track, material, notes, sort_order),
                )
                row = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (pid,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self._serialize_printer(row)

    def update_printer(
        self,
        printer_id: str,
        updates: dict[str, Any],
    ) -> dict[str, Any]:
        now_dt = utc_now()
        now = format_iso(now_dt)

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                printer = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                if printer is None:
                    raise DBError("Printer not found.", 404)

                fields: dict[str, Any] = {}
                if "name" in updates:
                    name = str(updates["name"]).strip()
                    if not name or len(name) > 60:
                        raise DBError("name must be 1 to 60 chars.", 400)
                    fields["name"] = name
                if "model" in updates:
                    fields["model"] = str(updates["model"]).strip()[:80]
                if "material" in updates:
                    fields["material"] = str(updates["material"]).strip()[:60]
                if "notes" in updates:
                    fields["notes"] = str(updates["notes"]).strip()[:300]
                if "sort_order" in updates:
                    so = updates["sort_order"]
                    if isinstance(so, bool) or not isinstance(so, int):
                        raise DBError("sort_order must be an integer.", 400)
                    fields["sort_order"] = so

                if "status" in updates:
                    st = str(updates["status"]).strip()
                    if st not in VALID_PRINTER_STATUSES:
                        raise DBError(f"Invalid printer status '{st}'.", 400)
                    if st == "free":
                        telemetry = self._live_bambu_telemetry(printer, now_dt)
                        if telemetry.get("gcode_state") in ("PREPARE", "RUNNING", "PAUSE"):
                            raise DBError(
                                "This printer has an active print. Wait for the print to stop before you set the status to Free.",
                                409,
                            )
                        if self._active_formlabs_run(printer, now_dt):
                            raise DBError(
                                "This printer reports an active Formlabs print. Wait for it to finish before setting the status to Free.",
                                409,
                            )
                        if printer["active_job_id"] is not None or printer["active_batch_id"] is not None:
                            if not printer_has_assignment(printer):
                                raise DBError(
                                    "Resolve, complete, or re-queue the linked job or batch before setting the printer to Free.",
                                    409,
                                )
                    fields["status"] = st
                    if st != printer["status"]:
                        fields["plate_cleared_at"] = None
                    if st == "free" and not printer_has_assignment(printer):
                        fields["active_job_id"] = None
                        fields["active_batch_id"] = None
                        fields["active_maker"] = None
                        fields["started_at"] = None
                        fields["ends_at"] = None

                if "confirm_plate_clear" in updates:
                    confirm_val = updates["confirm_plate_clear"]
                    is_bambu = printer_tracks_bambu(printer)
                    is_sla = printer["track"] == "sla"
                    if not isinstance(confirm_val, bool) or not (is_bambu or is_sla):
                        raise DBError("Plate confirmation requires a Bambu FDM or SLA printer.", 400)
                    if not confirm_val:
                        fields["plate_cleared_at"] = None
                    elif is_bambu:
                        telemetry = self._live_bambu_telemetry(printer, now_dt)
                        if (
                            printer["status"] not in ("free", "done_clear_bed")
                            or printer["active_job_id"] is not None or printer["active_batch_id"] is not None
                            or telemetry.get("gcode_state") in ("PREPARE", "RUNNING", "PAUSE")
                        ):
                            raise DBError("Resolve the current print before confirming the plate is clear.", 409)
                        fields["status"] = "free"
                        fields["plate_cleared_at"] = now
                    else:
                        if (
                            printer["status"] == "printing"
                            or printer["active_job_id"] is not None
                            or printer["active_batch_id"] is not None
                            or self._active_formlabs_run(printer, now_dt)
                        ):
                            raise DBError("Resolve the current print before confirming the plate is empty.", 409)
                        fields["status"] = "free"
                        fields["ends_at"] = None
                        fields["plate_cleared_at"] = now

                if "extend_minutes" in updates and updates["extend_minutes"] is not None:
                    if printer_has_assignment(printer):
                        raise DBError("The print timer starts when the printer confirms this job.", 409)
                    delta = updates["extend_minutes"]
                    if isinstance(delta, bool) or not isinstance(delta, int) or not (-1440 <= delta <= 1440):
                        raise DBError(
                            "extend_minutes must be an integer between -1440 and 1440.",
                            400,
                        )
                    cur_ends = printer["ends_at"]
                    if cur_ends:
                        base_dt = parse_iso(cur_ends)
                        if delta > 0 and base_dt < now_dt:
                            base_dt = now_dt
                    else:
                        base_dt = now_dt
                    new_ends_at = format_iso(base_dt + timedelta(minutes=delta))
                    fields["ends_at"] = new_ends_at

                    if printer["active_job_id"] is not None:
                        conn.execute(
                            """
                            UPDATE jobs
                            SET ends_at = ?,
                                est_minutes = MAX(1, COALESCE(est_minutes, 0) + ?),
                                updated_at = ?
                            WHERE id = ?
                            """,
                            (new_ends_at, delta, now, printer["active_job_id"]),
                        )
                    if printer["active_batch_id"] is not None:
                        conn.execute(
                            "UPDATE batches SET ends_at = ?, updated_at = ? WHERE id = ?",
                            (new_ends_at, now, printer["active_batch_id"]),
                        )
                        conn.execute(
                            """
                            UPDATE jobs
                            SET ends_at = ?, updated_at = ?
                            WHERE batch_id = ? AND status NOT IN ('cancelled', 'picked_up', 'failed')
                            """,
                            (new_ends_at, now, printer["active_batch_id"]),
                        )

                if fields:
                    set_clause = ", ".join(f"{col} = ?" for col in fields)
                    conn.execute(
                        f"UPDATE printers SET {set_clause} WHERE id = ?",
                        (*fields.values(), printer_id),
                    )

                updated = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return self._serialize_printer(updated)

    def delete_printer(self, printer_id: str) -> None:
        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                printer = conn.execute(
                    "SELECT * FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                if printer is None:
                    raise DBError("Printer not found.", 404)
                if (
                    printer["status"] in ("printing", "washing", "curing")
                    or printer["active_job_id"] is not None
                    or printer["active_batch_id"] is not None
                ):
                    raise DBError(
                        f"Cannot delete active printer '{printer['name']}' while status is '{printer['status']}'.",
                        409,
                    )
                conn.execute("DELETE FROM printers WHERE id = ?", (printer_id,))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def printer_exists(self, printer_id: str) -> bool:
        conn = self._connect()
        row = conn.execute(
            "SELECT 1 FROM printers WHERE id = ?", (printer_id,)
        ).fetchone()
        return row is not None

    def set_printer_snapshot_time(self, printer_id: str, ts_iso: str) -> None:
        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT id FROM printers WHERE id = ?", (printer_id,)
                ).fetchone()
                if row is None:
                    raise DBError(f"Unknown printer_id '{printer_id}'.", 404)
                hidden_flag = 1 if self._is_printer_bed_hidden(printer_id, conn=conn) else 0
                conn.execute(
                    "UPDATE printers SET snapshot_updated_at = ?, snapshot_hidden = ? WHERE id = ?",
                    (ts_iso, hidden_flag, printer_id),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

    def get_printer_snapshot_path(
        self, printer_id: str, *, include_hidden: bool = False
    ) -> Path | None:
        if not printer_id or "/" in printer_id or "\\" in printer_id or ".." in printer_id:
            return None
        if not self.printer_exists(printer_id):
            return None
        if not include_hidden and self.is_printer_snapshot_hidden_from_public(printer_id):
            return None
        candidate = (self.snapshots_dir / f"{printer_id}.jpg").resolve()
        snapshots_root = self.snapshots_dir.resolve()
        try:
            if os.path.commonpath([str(snapshots_root), str(candidate)]) != str(snapshots_root):
                return None
        except ValueError:
            return None
        if not candidate.is_file():
            return None
        return candidate

    # ------------------------------------------------------------------
    # Issues
    # ------------------------------------------------------------------

    def create_issue(
        self,
        *,
        printer_id: str | None,
        reporter: str,
        reason: str,
        job_code: str | None = None,
    ) -> dict[str, Any]:
        reporter = reporter.strip()
        if not reporter or len(reporter) > 80:
            raise DBError("reporter is required (max 80 chars).", 400)
        reason = reason.strip()
        if not reason or len(reason) > 300:
            raise DBError("reason is required (max 300 chars).", 400)

        pid = (printer_id or "").strip() or None
        resolved_job_code = (job_code or "").strip()[:32]
        now = utc_now_iso()

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                if pid is not None:
                    printer = conn.execute(
                        "SELECT * FROM printers WHERE id = ?", (pid,)
                    ).fetchone()
                    if printer is None:
                        raise DBError(f"Unknown printer_id '{pid}'.", 404)
                    if not resolved_job_code:
                        if printer["active_job_id"] is not None:
                            j = conn.execute(
                                "SELECT code FROM jobs WHERE id = ?",
                                (printer["active_job_id"],),
                            ).fetchone()
                            if j:
                                resolved_job_code = str(j["code"])
                        elif printer["active_batch_id"] is not None:
                            b = conn.execute(
                                "SELECT code FROM batches WHERE id = ?",
                                (printer["active_batch_id"],),
                            ).fetchone()
                            if b:
                                resolved_job_code = str(b["code"])

                cur = conn.execute(
                    """
                    INSERT INTO issues (printer_id, job_code, reporter, reason, resolved, created_at)
                    VALUES (?, ?, ?, ?, 0, ?)
                    """,
                    (pid, resolved_job_code, reporter, reason, now),
                )
                row = conn.execute(
                    "SELECT * FROM issues WHERE id = ?", (cur.lastrowid,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        return self._serialize_issue(row)

    def resolve_issue(self, issue_id: int) -> dict[str, Any]:
        now = utc_now_iso()
        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute(
                    "SELECT * FROM issues WHERE id = ?", (issue_id,)
                ).fetchone()
                if row is None:
                    raise DBError("Issue not found.", 404)
                conn.execute(
                    "UPDATE issues SET resolved = 1, resolved_at = ? WHERE id = ?",
                    (now, issue_id),
                )
                updated = conn.execute(
                    "SELECT * FROM issues WHERE id = ?", (issue_id,)
                ).fetchone()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return self._serialize_issue(updated)

    # ------------------------------------------------------------------
    # 7-Day Upload Auto-Purge (keeps job rows intact)
    # ------------------------------------------------------------------

    def _remove_preview_meshes_for_path(self, real_upload_path: str) -> int:
        preview_dir = self.data_dir / "preview_meshes"
        if not preview_dir.is_dir():
            return 0
        prefix = hashlib.sha256(real_upload_path.encode("utf-8")).hexdigest()[:12] + "_"
        removed = 0
        try:
            for entry in os.scandir(preview_dir):
                if entry.is_file() and entry.name.startswith(prefix):
                    try:
                        os.unlink(entry.path)
                        removed += 1
                    except OSError:
                        pass
        except OSError:
            pass
        return removed

    def purge_old_uploads(self, max_age_days: int = 7) -> int:
        cutoff_dt = utc_now() - timedelta(days=max_age_days)
        cutoff_iso = format_iso(cutoff_dt)
        cutoff_ts = cutoff_dt.timestamp()
        uploads_real = os.path.realpath(self.uploads_dir)
        removed_count = 0

        def _try_unlink(fpath: str) -> tuple[bool, bool]:
            """Return (cleared_safe, deleted_from_disk)."""
            real_f = os.path.realpath(fpath)
            try:
                if os.path.commonpath([uploads_real, real_f]) != uploads_real:
                    return True, False
            except ValueError:
                return True, False
            if not os.path.isfile(real_f):
                self._remove_preview_meshes_for_path(real_f)
                return True, False
            try:
                os.unlink(real_f)
                self._remove_preview_meshes_for_path(real_f)
                return True, True
            except OSError:
                return False, False

        with self._write_lock:
            conn = self._connect()
            conn.execute("BEGIN IMMEDIATE")
            try:
                rows = conn.execute(
                    "SELECT id, file_path, secondary_file_path, sliced_file_path, preview_path, extra_files_json FROM jobs "
                    "WHERE status IN ('picked_up', 'cancelled', 'failed') "
                    "AND (file_path IS NOT NULL "
                    "OR (secondary_file_path IS NOT NULL AND secondary_file_path != '') "
                    "OR (sliced_file_path IS NOT NULL AND sliced_file_path != '') "
                    "OR preview_path IS NOT NULL "
                    "OR (extra_files_json IS NOT NULL AND extra_files_json != '' AND extra_files_json != '[]')) "
                    "AND COALESCE(completed_at, updated_at, created_at) < ?",
                    (cutoff_iso,),
                ).fetchall()
                for row in rows:
                    next_file_path = row["file_path"]
                    if next_file_path:
                        cleared, deleted = _try_unlink(str(next_file_path))
                        if deleted:
                            removed_count += 1
                        if cleared:
                            next_file_path = None

                    next_sec_path = row["secondary_file_path"] or ""
                    if next_sec_path:
                        cleared, deleted = _try_unlink(str(next_sec_path))
                        if deleted:
                            removed_count += 1
                        if cleared:
                            next_sec_path = ""

                    next_sliced_path = row["sliced_file_path"] or ""
                    if next_sliced_path:
                        cleared, deleted = _try_unlink(str(next_sliced_path))
                        if deleted:
                            removed_count += 1
                        if cleared:
                            next_sliced_path = ""

                    next_prev_path = row["preview_path"]
                    if next_prev_path:
                        cleared, deleted = _try_unlink(str(next_prev_path))
                        if deleted:
                            removed_count += 1
                        if cleared:
                            next_prev_path = None

                    remaining_extras: list[dict[str, Any]] = []
                    for entry in self._parse_extra_files(row["extra_files_json"]):
                        ep = entry.get("file_path")
                        if not ep:
                            continue
                        cleared, deleted = _try_unlink(str(ep))
                        if deleted:
                            removed_count += 1
                        if not cleared:
                            remaining_extras.append(entry)

                    conn.execute(
                        "UPDATE jobs SET file_path = ?, secondary_file_path = ?, "
                        "sliced_file_path = ?, preview_path = ?, extra_files_json = ? WHERE id = ?",
                        (
                            next_file_path,
                            next_sec_path,
                            next_sliced_path,
                            next_prev_path,
                            json.dumps(remaining_extras, ensure_ascii=False),
                            row["id"],
                        ),
                    )

                referenced: set[str] = set()
                for r in conn.execute(
                    "SELECT file_path, secondary_file_path, sliced_file_path, preview_path, extra_files_json FROM jobs "
                    "WHERE file_path IS NOT NULL "
                    "OR (secondary_file_path IS NOT NULL AND secondary_file_path != '') "
                    "OR (sliced_file_path IS NOT NULL AND sliced_file_path != '') "
                    "OR preview_path IS NOT NULL "
                    "OR (extra_files_json IS NOT NULL AND extra_files_json != '' AND extra_files_json != '[]')"
                ).fetchall():
                    for col in ("file_path", "secondary_file_path", "sliced_file_path", "preview_path"):
                        if r[col]:
                            referenced.add(os.path.realpath(r[col]))
                    for entry in self._parse_extra_files(r["extra_files_json"]):
                        if entry.get("file_path"):
                            referenced.add(os.path.realpath(entry["file_path"]))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise

        # Also clean any unreferenced orphan files older than max_age_days.
        try:
            for entry in os.scandir(self.uploads_dir):
                if not entry.is_file():
                    continue
                real_entry = os.path.realpath(entry.path)
                if real_entry in referenced:
                    continue
                try:
                    if entry.stat().st_mtime < cutoff_ts:
                        os.unlink(real_entry)
                        self._remove_preview_meshes_for_path(real_entry)
                        removed_count += 1
                except OSError:
                    pass
        except OSError:
            pass

        # Clean stale preview mesh caches older than max_age_days.
        preview_dir = self.data_dir / "preview_meshes"
        if preview_dir.is_dir():
            try:
                for entry in os.scandir(preview_dir):
                    if not entry.is_file():
                        continue
                    try:
                        if entry.stat().st_mtime < cutoff_ts:
                            os.unlink(entry.path)
                    except OSError:
                        pass
            except OSError:
                pass

        return removed_count
