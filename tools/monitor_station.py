#!/usr/bin/env python3
"""Check public proxy and HTTPS origin reachability for the mushenzhen Print Station."""

from __future__ import annotations

import argparse
from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import re
import socket
import ssl
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request
from zoneinfo import ZoneInfo

MU_URL = os.environ.get("MUSZ_PUBLIC_URL", "https://print.example.com/musz-print/")
ORIGIN_URL = os.environ.get("MUSZ_ORIGIN_URL", "https://origin.example.com/musz-print/")
AUTH_REDIRECT_HOST = os.environ.get("MUSZ_AUTH_REDIRECT_HOST", "pass.example.com")
CA_FILE = "/etc/ssl/cert.pem"
SSLIP_HOST_RE = re.compile(r"^(\d{1,3})-(\d{1,3})-(\d{1,3})-(\d{1,3})\.sslip\.io$", re.IGNORECASE)
STATE_PATH = Path.home() / "Library/Application Support/musz-print-station/monitor_state.json"
VENUE_TZ = ZoneInfo("Asia/Shanghai")
VENUE_OPEN_HOUR = 9
VENUE_CLOSE_HOUR = 21


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def resolve_sslip_direct_ip(host: str) -> str | None:
    """Decode a-b-c-d.sslip.io directly to IPv4 so slow/blocked UDP DNS cannot stall checks."""
    match = SSLIP_HOST_RE.match((host or "").strip())
    if not match:
        return None
    octets = [int(group) for group in match.groups()]
    if any(octet < 0 or octet > 255 for octet in octets):
        return None
    return ".".join(str(octet) for octet in octets)


def _build_ssl_context() -> ssl.SSLContext:
    if os.path.isfile(CA_FILE):
        return ssl.create_default_context(cafile=CA_FILE)
    return ssl.create_default_context()


def _probe_via_proxy(url: str, timeout: float = 10.0) -> tuple[int, dict[str, str], str]:
    ctx = _build_ssl_context()
    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=ctx),
        _NoRedirect,
    )
    req = urllib.request.Request(url, method="HEAD", headers={"Cache-Control": "no-cache"})
    try:
        with opener.open(req, timeout=timeout) as resp:
            headers = {k.lower(): v for k, v in resp.headers.items()}
            return resp.status, headers, ""
    except urllib.error.HTTPError as exc:
        headers = {k.lower(): v for k, v in exc.headers.items()}
        return exc.code, headers, ""
    except Exception as exc:
        return 0, {}, str(exc)


def _probe_direct(url: str, timeout: float = 10.0) -> tuple[int, dict[str, str], str]:
    """Probe URL directly over TCP/IPv4 with full TLS SNI + cert verification, bypassing system proxy."""
    parsed = urllib.parse.urlparse(url)
    scheme = (parsed.scheme or "https").lower()
    host = parsed.hostname or ""
    if not host:
        return 0, {}, f"Invalid URL host: {url}"
    port = parsed.port or (443 if scheme == "https" else 80)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    host_header = parsed.netloc
    connect_host = resolve_sslip_direct_ip(host) or host
    conn: http.client.HTTPConnection | None = None
    raw: socket.socket | None = None
    try:
        if scheme == "https":
            ctx = _build_ssl_context()
            raw = socket.create_connection((connect_host, port), timeout=timeout)
            raw.settimeout(timeout)
            tls = ctx.wrap_socket(raw, server_hostname=host)
            raw = None  # Ownership transferred to tls / conn
            conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ctx)
            conn.sock = tls
        else:
            conn = http.client.HTTPConnection(connect_host, port, timeout=timeout)
            conn.connect()
        conn.request(
            "HEAD",
            path,
            headers={
                "Host": host_header,
                "Cache-Control": "no-cache",
                "Connection": "close",
            },
        )
        resp = conn.getresponse()
        resp.read()
        headers = {k.lower(): v for k, v in resp.getheaders()}
        return resp.status, headers, ""
    except Exception as exc:
        return 0, {}, str(exc)
    finally:
        if conn is not None:
            try:
                conn.close()
            except OSError:
                pass
        if raw is not None:
            try:
                raw.close()
            except OSError:
                pass


def _probe(url: str, timeout: float = 10.0, *, prefer_direct: bool = False) -> tuple[int, dict[str, str], str, str]:
    if prefer_direct:
        code, headers, direct_err = _probe_direct(url, timeout=timeout)
        if code > 0:
            return code, headers, "", "direct"
        proxy_code, proxy_headers, proxy_err = _probe_via_proxy(url, timeout=timeout)
        if proxy_code > 0:
            return proxy_code, proxy_headers, "", "proxy"
        return 0, {}, f"direct: {direct_err}; proxy: {proxy_err}", "failed"
    code, headers, err = _probe_via_proxy(url, timeout=timeout)
    return code, headers, err, "proxy" if code > 0 else "failed"


def check_station(timeout: float = 10.0) -> dict[str, object]:
    mu_code, mu_headers, mu_err, _ = _probe(MU_URL, timeout=timeout, prefer_direct=False)
    mu_ok = mu_code in (200, 302) and (
        mu_code == 200 or AUTH_REDIRECT_HOST in mu_headers.get("location", "")
    )

    origin_code, origin_headers, origin_err, origin_via = _probe(
        ORIGIN_URL, timeout=timeout, prefer_direct=True
    )
    # Without X-Mu-Machines-Key, a healthy origin must fail closed with 404 + no-store.
    origin_ok = origin_code == 404 and "no-store" in origin_headers.get("cache-control", "").lower()

    return {
        "checked_at": datetime.now(VENUE_TZ).isoformat(timespec="seconds"),
        "ok": mu_ok and origin_ok,
        "mu_ok": mu_ok,
        "mu_status": mu_code,
        "mu_error": mu_err,
        "origin_ok": origin_ok,
        "origin_status": origin_code,
        "origin_error": origin_err,
        "origin_via": origin_via,
    }


def _load_state() -> dict[str, object]:
    if not STATE_PATH.is_file():
        return {"consecutive_failures": 0, "alerted": False}
    try:
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"consecutive_failures": 0, "alerted": False}


def _save_state(data: dict[str, object]) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(STATE_PATH.parent, 0o700)
    tmp = STATE_PATH.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
        fh.write("\n")
    os.replace(tmp, STATE_PATH)


def _notify_macos(title: str, message: str) -> None:
    script = (
        "on run argv\n"
        "  display notification (item 2 of argv) with title (item 1 of argv)\n"
        "end run\n"
    )
    subprocess.run(["/usr/bin/osascript", "-e", script, title, message], check=False, timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--once", action="store_true", help="Run a single station check and exit (default)")
    parser.add_argument("--timeout", type=float, default=10.0, help="HTTP timeout in seconds")
    parser.add_argument("--notify", action="store_true", help="Send macOS notification after 2 consecutive failures")
    parser.add_argument("--all-hours", action="store_true", help="Notify outside 09:00-21:00 CST venue hours too")
    args = parser.parse_args()

    result = check_station(timeout=args.timeout)
    print(json.dumps(result, ensure_ascii=False))

    if args.notify:
        state = _load_state()
        now_cst = datetime.now(VENUE_TZ)
        in_venue_hours = args.all_hours or (VENUE_OPEN_HOUR <= now_cst.hour < VENUE_CLOSE_HOUR)
        if result["ok"]:
            if state.get("alerted"):
                _notify_macos("mushenzhen Print Station", "Origin recovered and answers HTTPS again.")
            state = {"consecutive_failures": 0, "alerted": False, "last_ok": result["checked_at"]}
        else:
            failures = int(state.get("consecutive_failures", 0)) + 1
            alerted = bool(state.get("alerted", False))
            if failures >= 2 and not alerted and in_venue_hours:
                reason = f"Public={result['mu_status']} Origin={result['origin_status']}"
                _notify_macos("mushenzhen Print Station DOWN", f"Origin unreachable ({reason}). Check VPS.")
                alerted = True
            state = {
                "consecutive_failures": failures,
                "alerted": alerted,
                "last_failure": result["checked_at"],
                "last_error": result["origin_error"] or result["mu_error"],
            }
        _save_state(state)

    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
