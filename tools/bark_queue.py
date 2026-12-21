from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlsplit


LOG = logging.getLogger("print_station.bark")
BARK_PUSH_URL = "https://api.day.app/push"
PRINT_STATION_ADMIN_URL = os.environ.get("MUSZ_ADMIN_URL", "https://print.example.com/musz-print/admin")


@dataclass(frozen=True)
class QueueState:
    last_job_id: int
    waiting: tuple[str, ...]


class PushError(Exception):
    pass


def read_queue(database: Path, previous: QueueState | None) -> tuple[QueueState, list[tuple[str, str]]]:
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True, timeout=4)) as conn:
        conn.execute("BEGIN")
        cols = {row[1] for row in conn.execute("PRAGMA table_info(jobs)")}
        hw_filter = " AND COALESCE(non_hardware, 0) = 0" if "non_hardware" in cols else ""
        latest_id = conn.execute(
            f"SELECT COALESCE(MAX(id), 0) FROM jobs WHERE 1=1{hw_filter}"
        ).fetchone()[0]
        waiting = tuple(row[0] for row in conn.execute(
            f"SELECT code FROM jobs WHERE status = 'queued' AND printer_id IS NULL{hw_filter} ORDER BY id"
        ))
        submitted = []
        if previous is not None and latest_id > previous.last_job_id:
            submitted = conn.execute(
                f"SELECT code, track FROM jobs WHERE id > ?{hw_filter} ORDER BY id",
                (previous.last_job_id,),
            ).fetchall()
    return QueueState(latest_id, waiting), submitted


def format_codes(codes: tuple[str, ...], limit: int = 8) -> str:
    summary = ", ".join(codes[:limit])
    if len(codes) > limit:
        return f"{summary} +{len(codes) - limit} more"
    return summary


def queue_notice(state: QueueState, submitted: list[tuple[str, str]]) -> tuple[str, str]:
    queue = f"{len(state.waiting)} waiting · {format_codes(state.waiting)}" if state.waiting else "No prints waiting."
    if not submitted:
        return "Print Station queue", queue
    if len(submitted) == 1:
        code, track = submitted[0]
        return f"New print · {code}", f"{track.upper()} submission\n{queue}"
    codes = tuple(code for code, _ in submitted)
    return f"{len(submitted)} new prints", f"{format_codes(codes)}\n{queue}"


def save_state(path: Path, state: QueueState) -> None:
    output = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False)
    temp = Path(output.name)
    try:
        with output:
            json.dump({"last_job_id": state.last_job_id, "waiting": state.waiting}, output)
            output.flush()
            os.fsync(output.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def load_state(path: Path) -> QueueState | None:
    try:
        with path.open(encoding="utf-8") as source:
            saved = json.load(source)
    except FileNotFoundError:
        return None
    return QueueState(saved["last_job_id"], tuple(saved["waiting"]))


def load_device_key(path: Path) -> str:
    device_url = urlsplit(path.read_text(encoding="utf-8").strip())
    key = unquote(device_url.path.strip("/"))
    if device_url.scheme != "https" or device_url.netloc != "api.day.app" or not key or "/" in key:
        raise ValueError("The configured Bark credential must be an api.day.app device URL.")
    return key


def send_push(key: str, title: str, body: str) -> None:
    payload = {
        "device_key": key,
        "title": title,
        "body": body,
        "group": "muShenzhen Print Station",
        "url": PRINT_STATION_ADMIN_URL,
    }
    request = urllib.request.Request(
        BARK_PUSH_URL, method="POST", headers={"Content-Type": "application/json"},
        data=json.dumps(payload).encode("utf-8"),
    )
    try:
        with urllib.request.urlopen(request, timeout=7) as response:
            result = json.load(response)
    except urllib.error.HTTPError as exc:
        raise PushError(f"Bark returned HTTP {exc.code}.") from None
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise PushError("Bark did not return a valid acknowledgement.") from None
    if not isinstance(result, dict) or result.get("code") != 200:
        raise PushError("Bark rejected the push.")


def check_queue(
    database: Path,
    state_file: Path,
    previous: QueueState | None,
    send: Callable[[str, str], None],
) -> QueueState:
    state, submitted = read_queue(database, previous)
    if state == previous:
        return state
    title, body = queue_notice(state, submitted)
    send(title, body)
    save_state(state_file, state)
    LOG.info("Bark accepted an update. Waiting jobs: %d. New submissions: %d.", len(state.waiting), len(submitted))
    return state


def main() -> None:
    parser = argparse.ArgumentParser(description="Send Print Station queue updates to Bark.")
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    key = load_device_key(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "bark-url")
    state_file = Path(os.environ["STATE_DIRECTORY"]) / "queue.json"
    previous = load_state(state_file)
    poll_seconds = 12
    delay = poll_seconds
    while True:
        try:
            previous = check_queue(args.database, state_file, previous, lambda title, body: send_push(key, title, body))
            delay = poll_seconds
        except PushError as exc:
            LOG.warning("Queue notification pending. %s", exc)
            delay = min(delay * 2, 120)
        except (OSError, sqlite3.Error) as exc:
            LOG.warning("Queue notification pending. Local read or checkpoint failed (%s).", type(exc).__name__)
            delay = min(delay * 2, 120)
        time.sleep(delay)


if __name__ == "__main__":
    main()
