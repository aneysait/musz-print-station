#!/usr/bin/env python3
"""Send Bambu telemetry from the authenticated Mac to the Print Station over SSH."""

from __future__ import annotations

import argparse
import json
import logging
import os
import select
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

import bambu_cloud

LOG = logging.getLogger("musz.bambu_relay")
PRINTER_IDS = frozenset({"01-amber", "02-cobalt", "03-jade"})
MAX_REPORT_BYTES = 256 * 1024


class StationConnection:
    def __init__(self, host: str) -> None:
        self.host = host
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
        if printer_id not in PRINTER_IDS:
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


def receive(db_path: Path) -> None:
    if not db_path.is_file():
        raise ValueError("The Print Station database is missing.")
    state_cache: dict[str, dict[str, Any]] = {}
    print("READY", flush=True)
    for line in iter(lambda: sys.stdin.buffer.readline(MAX_REPORT_BYTES + 1), b""):
        if len(line) > MAX_REPORT_BYTES or not line.endswith(b"\n"):
            raise ValueError("Invalid report size.")
        printer_id, report = json.loads(line)
        if not isinstance(printer_id, str) or printer_id not in PRINTER_IDS or not isinstance(report, dict):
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
        "--source",
        choices=("auto", "cloud", "lan"),
        default="auto",
        help="Telemetry source mode: auto (follow config), cloud, or lan.",
    )
    endpoint = commands.add_parser("receive")
    endpoint.add_argument("--db", type=Path, default=bambu_cloud.DEFAULT_DB_PATH)
    args = parser.parse_args()
    if args.mode == "receive":
        receive(args.db)
        return

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    station = StationConnection(args.host)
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
