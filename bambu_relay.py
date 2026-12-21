#!/usr/bin/env python3
"""Send Bambu telemetry from the authenticated Mac to the Print Station over SSH."""

from __future__ import annotations

import argparse
import json
import logging
import os
import select
import sqlite3
import subprocess
import sys
import threading
from contextlib import closing
from pathlib import Path
from typing import Any, Iterable

import bambu_cloud

LOG = logging.getLogger("musz.bambu_relay")
PRINTER_IDS = frozenset({"01-amber", "02-cobalt", "03-jade"})
MAX_REPORT_BYTES = 256 * 1024


def _parse_printer_ids(raw: str) -> frozenset[str]:
    return frozenset(part.strip() for part in (raw or "").split(",") if part.strip())


def _load_config_printer_ids(config_path: Path) -> frozenset[str]:
    if not config_path.is_file():
        return PRINTER_IDS
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PRINTER_IDS
    ids: set[str] = set()
    serial_map = cfg.get("serial_map")
    if isinstance(serial_map, dict):
        for pid in serial_map.values():
            clean = str(pid or "").strip()
            if clean:
                ids.add(clean)
    lan_printers = cfg.get("lan_printers")
    if isinstance(lan_printers, dict):
        for pid in lan_printers:
            clean = str(pid or "").strip()
            if clean:
                ids.add(clean)
    return frozenset(ids) if ids else PRINTER_IDS


def _load_db_printer_ids(db_path: Path) -> frozenset[str]:
    with closing(sqlite3.connect(str(db_path), timeout=4.0)) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(printers)")}
        if "track" in cols:
            rows = conn.execute(
                "SELECT id FROM printers WHERE COALESCE(track, 'fdm') = 'fdm'"
            ).fetchall()
        else:
            rows = conn.execute("SELECT id FROM printers").fetchall()
    ids = frozenset(str(row[0]).strip() for row in rows if row and row[0])
    return ids or PRINTER_IDS


class StationConnection:
    def __init__(
        self,
        host: str,
        allowed_printer_ids: Iterable[str] | None = None,
    ) -> None:
        self.host = host
        self.allowed_printer_ids = (
            frozenset(str(pid).strip() for pid in allowed_printer_ids if str(pid).strip())
            if allowed_printer_ids is not None
            else PRINTER_IDS
        )
        self.process = None
        self._lock = threading.Lock()

    def _expect(self, expected: bytes) -> None:
        output = self.process.stdout
        if not select.select([output], [], [], 8)[0] or output.readline(16) != expected:
            raise ConnectionError("Print Station did not acknowledge the relay.")

    def _close_locked(self) -> None:
        process, self.process = self.process, None
        if process is None:
            return
        try:
            try:
                process.stdin.close()
            except OSError:
                pass
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        finally:
            process.stdout.close()

    def close(self) -> None:
        with self._lock:
            self._close_locked()

    def start(self) -> None:
        self.process = subprocess.Popen(
            [
                "/usr/bin/ssh", "-T",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=7",
                "-o", "ServerAliveInterval=5",
                "-o", "ServerAliveCountMax=2",
                self.host,
                "exec /usr/bin/python3 -B ~/musz_print_station/bambu_relay.py receive",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        self._expect(b"READY\n")
        LOG.info("Print Station relay connected.")

    def send(self, printer_id: str, report: dict[str, Any]) -> None:
        if printer_id not in self.allowed_printer_ids:
            raise ValueError("The printer is outside the event fleet.")
        details = {field: report[field] for field in bambu_cloud.REPORT_FIELDS if field in report}
        if not details:
            return
        packet = json.dumps([printer_id, details], separators=(",", ":")).encode("utf-8") + b"\n"
        if len(packet) > MAX_REPORT_BYTES:
            raise ValueError("The printer report is too large.")
        with self._lock:
            try:
                if self.process is None:
                    self.start()
                self.process.stdin.write(packet)
                self.process.stdin.flush()
                self._expect(b"OK\n")
            except (OSError, ValueError):
                self._close_locked()
                raise


def receive(
    db_path: Path,
    allowed_printer_ids: Iterable[str] | None = None,
) -> None:
    if not db_path.is_file():
        raise ValueError("The Print Station database is missing.")
    explicit_ids = (
        frozenset(str(pid).strip() for pid in allowed_printer_ids if str(pid).strip())
        if allowed_printer_ids is not None
        else None
    )
    allowed_ids = explicit_ids if explicit_ids is not None else _load_db_printer_ids(db_path)
    state_cache: dict[str, dict[str, Any]] = {}
    print("READY", flush=True)
    for line in iter(lambda: sys.stdin.buffer.readline(MAX_REPORT_BYTES + 1), b""):
        if len(line) > MAX_REPORT_BYTES or not line.endswith(b"\n"):
            raise ValueError("Invalid report size.")
        printer_id, report = json.loads(line)
        if isinstance(printer_id, str) and printer_id not in allowed_ids and explicit_ids is None:
            allowed_ids = _load_db_printer_ids(db_path)
        if not isinstance(printer_id, str) or printer_id not in allowed_ids or not isinstance(report, dict):
            raise ValueError("Invalid event printer report.")
        if not report or set(report) - set(bambu_cloud.REPORT_FIELDS):
            raise ValueError("Invalid printer report fields.")
        bambu_cloud._apply_telemetry_to_db(db_path, printer_id, report, state_cache)
        print("OK", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="mode", required=True)
    push = commands.add_parser("push")
    push.add_argument("--host", default=os.environ.get("MUSZ_VPS_HOST", "print-station-vps"))
    push.add_argument("--config", type=Path, required=True)
    push.add_argument(
        "--printer-ids",
        default=os.environ.get("MUSZ_PRINTER_IDS", ""),
        help="Optional comma-separated allowed printer IDs (defaults to IDs configured in --config).",
    )
    push.add_argument(
        "--source",
        choices=("auto", "cloud", "lan"),
        default="auto",
        help="Telemetry source mode: auto (follow config), cloud, or lan.",
    )
    endpoint = commands.add_parser("receive")
    endpoint.add_argument("--db", type=Path, default=bambu_cloud.DEFAULT_DB_PATH)
    endpoint.add_argument(
        "--printer-ids",
        default=os.environ.get("MUSZ_PRINTER_IDS", ""),
        help="Optional comma-separated allowed printer IDs (defaults to FDM printers in SQLite).",
    )
    args = parser.parse_args()
    cli_ids = _parse_printer_ids(args.printer_ids)
    if args.mode == "receive":
        receive(args.db, allowed_printer_ids=cli_ids or None)
        return

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    allowed_ids = cli_ids or _load_config_printer_ids(args.config)
    station = StationConnection(args.host, allowed_printer_ids=allowed_ids)
    try:
        if args.source == "lan":
            bambu_cloud.sync_lan_reports(args.config, station.send)
        elif args.source == "cloud":
            bambu_cloud.sync_cloud_reports(
                args.config,
                station.send,
                tls_context=bambu_cloud.create_tls_context(),
            )
        else:
            bambu_cloud.sync_reports(
                args.config,
                station.send,
                tls_context=bambu_cloud.create_tls_context(),
            )
    finally:
        station.close()


if __name__ == "__main__":
    main()
