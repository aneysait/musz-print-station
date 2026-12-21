#!/usr/bin/env python3
"""
Idempotent deployer for System 2: Headless Bambu Lab X2D Slicer Worker.

- Reads MUSZ_PRINT_PROXY_KEY and slicer_token directly from the Print Station
  VPS (/home/musz/.config/musz-print-station/) via SSH and pipes them strictly
  over stdin into the worker host's ~/.config/musz-print-station/slicer.env
  (mode 0600). Secrets are NEVER logged, printed, or written to local disk.
- Ensures BambuStudio Linux x86_64 AppImage (ubu22) is extracted under
  ~/musz_print_station/slicer/bin/squashfs-root/ (no FUSE or X11 needed).
- Deploys tools/slice_worker.py, pre-flattens Bambu Lab X2D profiles, installs
  and starts ~/.config/systemd/user/musz-print-slicer.service, and verifies
  active status + live poll connectivity.

Usage:
    python3 deploy/deploy_slicer_worker.py --vps-host root@<VPS_IP> --worker-host user@<WORKER_HOST> --station-url https://print.example.com/musz-print
    python3 deploy/deploy_slicer_worker.py --dry-run
    python3 deploy/deploy_slicer_worker.py --skip-secrets --worker-host user@<WORKER_HOST>
"""
from __future__ import annotations

import argparse
import base64
import os
import shlex
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WORKER_SRC = PROJECT_ROOT / "tools" / "slice_worker.py"

DEFAULT_VPS_HOST = os.environ.get("MUSZ_VPS_HOST", "root@your-vps.example.com")
DEFAULT_STATION_URL = os.environ.get("MUSZ_STATION_URL", "https://print.example.com/musz-print")
DEFAULT_WORKER_HOST = os.environ.get("MUSZ_SLICER_HOST", "slicer-worker")

BAMBU_APPIMAGE_URL = (
    "https://github.com/bambulab/BambuStudio/releases/download/"
    "v02.09.02.62/BambuStudio_ubu22-v02.09.02.62-20261124164959.AppImage"
)

REMOTE_SLICER_DIR = "$HOME/musz_print_station/slicer"
REMOTE_WORKER_PATH = "$HOME/musz_print_station/slicer/slice_worker.py"
REMOTE_BIN_DIR = "$HOME/musz_print_station/slicer/bin"
REMOTE_APPRUN = "$HOME/musz_print_station/slicer/bin/squashfs-root/AppRun"
REMOTE_PROFILES_DIR = "$HOME/musz_print_station/slicer/profiles"
REMOTE_CONFIG_DIR = "$HOME/.config/musz-print-station"
REMOTE_SLICER_ENV = "$HOME/.config/musz-print-station/slicer.env"
SERVICE_NAME = "musz-print-slicer.service"
REMOTE_UNIT_PATH = f"$HOME/.config/systemd/user/{SERVICE_NAME}"


def build_slicer_service_unit(station_url: str = DEFAULT_STATION_URL, interval: int = 5) -> str:
    clean_url = station_url.rstrip("/")
    return (
        "[Unit]\n"
        "Description=mushenzhen Headless 3D Slicer Worker (Bambu Lab X2D)\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=%h/musz_print_station/slicer\n"
        f"Environment=MUSZ_STATION_URL={clean_url}\n"
        "Environment=MUSZ_SLICER_ROOT=%h/musz_print_station/slicer/bin/squashfs-root\n"
        "Environment=MUSZ_SLICER_PROFILES_DIR=%h/musz_print_station/slicer/profiles\n"
        "Environment=PYTHONDONTWRITEBYTECODE=1\n"
        "Environment=PYTHONUNBUFFERED=1\n"
        "EnvironmentFile=%h/.config/musz-print-station/slicer.env\n"
        f"ExecStart=/usr/bin/python3 %h/musz_print_station/slicer/slice_worker.py --interval {interval} --slice-timeout 180\n"
        "Restart=on-failure\n"
        "RestartSec=5\n"
        "Nice=10\n"
        "UMask=0077\n"
        "NoNewPrivileges=yes\n"
        "LimitNOFILE=1024\n"
        "TasksMax=128\n"
        "MemoryMax=4G\n"
        "\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def run_worker_ssh(
    remote_cmd: str,
    *,
    host: str = DEFAULT_WORKER_HOST,
    identity: str | None = None,
    stdin_bytes: bytes | None = None,
    timeout: int = 120,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    cmd = [
        "/usr/bin/ssh",
        "-T",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=12",
        "-o", "ServerAliveInterval=15",
    ]
    if identity and os.path.isfile(identity):
        cmd.extend(["-i", identity, "-o", "IdentitiesOnly=yes"])
    cmd.extend([host, remote_cmd])
    proc = subprocess.run(
        cmd,
        input=stdin_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if check and proc.returncode != 0:
        out_s = proc.stdout.decode("utf-8", errors="replace").strip()
        err_s = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Worker SSH failed (rc={proc.returncode}): {remote_cmd[:120]}\n"
            f"STDOUT:\n{out_s}\nSTDERR:\n{err_s}"
        )
    return proc


def run_vps(
    vps_host: str,
    remote_cmd: str,
    *,
    identity: str | None = None,
    timeout: int = 30,
) -> subprocess.CompletedProcess[bytes]:
    cmd = [
        "/usr/bin/ssh",
        "-T",
        "-o", "BatchMode=yes",
        "-o", "ConnectTimeout=12",
        "-o", "ServerAliveInterval=15",
    ]
    if identity and os.path.isfile(identity):
        cmd.extend(["-i", identity, "-o", "IdentitiesOnly=yes"])
    cmd.extend([vps_host, remote_cmd])
    proc = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
        check=False,
    )
    if proc.returncode != 0:
        err_s = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"VPS SSH failed (rc={proc.returncode}) on {vps_host}: {err_s}")
    return proc


def write_worker_file_b64(
    remote_path: str,
    content: bytes,
    mode: str,
    *,
    host: str = DEFAULT_WORKER_HOST,
    identity: str | None = None,
) -> None:
    b64 = base64.b64encode(content)
    remote_cmd = (
        f'umask 077 && mkdir -p "$(dirname "{remote_path}")" && '
        f'base64 -d > "{remote_path}.tmp" && '
        f'chmod {mode} "{remote_path}.tmp" && '
        f'mv -f "{remote_path}.tmp" "{remote_path}"'
    )
    run_worker_ssh(remote_cmd, host=host, identity=identity, stdin_bytes=b64, timeout=60)


def fetch_slicer_env_from_vps(vps_host: str, identity: str | None = None) -> bytes:
    """
    Read proxy key & slicer_token directly from VPS into memory (never printed/logged).
    Returns UTF-8 bytes formatted for systemd EnvironmentFile (slicer.env).
    """
    extract_py = (
        "import json, pathlib, sys\n"
        "cfg_dir = pathlib.Path('/home/musz/.config/musz-print-station')\n"
        "raw_env = (cfg_dir / 'mu-proxy.env').read_text(encoding='utf-8')\n"
        "proxy_val = ''\n"
        "for line in raw_env.splitlines():\n"
        "    s = line.strip()\n"
        "    if s.startswith('MUSZ_PRINT_PROXY_KEY='):\n"
        "        v = s.split('=', 1)[1].strip().strip('\"\\' ')\n"
        "        proxy_val = next((k.strip() for k in v.split(',') if k.strip()), '')\n"
        "        break\n"
        "cfg = json.loads((cfg_dir / 'config.json').read_text(encoding='utf-8'))\n"
        "slicer_val = str(cfg.get('slicer_token') or '').strip()\n"
        "if not proxy_val or not slicer_val:\n"
        "    sys.stderr.write('Missing proxy_key or slicer_token on VPS.\\n')\n"
        "    sys.exit(2)\n"
        "if any(c in proxy_val + slicer_val for c in ('\\n', '\\r')):\n"
        "    sys.stderr.write('Invalid control char in secret.\\n')\n"
        "    sys.exit(2)\n"
        "sys.stdout.write(f'MUSZ_PRINT_PROXY_KEY={proxy_val}\\nMUSZ_SLICER_TOKEN={slicer_val}\\n')\n"
    )
    proc = run_vps(vps_host, "/usr/bin/python3 -B -c " + shlex.quote(extract_py), identity=identity)
    env_bytes = proc.stdout
    lines = [ln for ln in env_bytes.decode("utf-8", errors="strict").splitlines() if ln.strip()]
    if len(lines) != 2 or not lines[0].startswith("MUSZ_PRINT_PROXY_KEY=") or not lines[1].startswith("MUSZ_SLICER_TOKEN="):
        raise RuntimeError("Unexpected secret payload format returned by VPS.")
    return env_bytes


def ensure_bambustudio_installed(
    *, host: str, identity: str | None = None, force_reinstall: bool = False
) -> None:
    if not force_reinstall:
        chk = run_worker_ssh(f'test -x "{REMOTE_APPRUN}" && echo OK || echo MISSING', host=host, identity=identity)
        if chk.stdout.decode("utf-8", errors="replace").strip() == "OK":
            print("      BambuStudio AppRun already extracted on worker host (skipping download).")
            return

    print("      Downloading & extracting BambuStudio v02.09.02.62 (ubu22 AppImage) on worker host ...")
    install_sh = (
        "set -euo pipefail\n"
        f'mkdir -p "{REMOTE_BIN_DIR}"\n'
        f'cd "{REMOTE_BIN_DIR}"\n'
        f'curl -fL -C - -sS -o BambuStudio.AppImage {shlex.quote(BAMBU_APPIMAGE_URL)}\n'
        "chmod +x BambuStudio.AppImage\n"
        "rm -rf squashfs-root\n"
        "./BambuStudio.AppImage --appimage-extract >/dev/null\n"
        "rm -f BambuStudio.AppImage\n"
        'test -x squashfs-root/AppRun && echo "EXTRACT_OK"\n'
    )
    run_worker_ssh("bash -s", host=host, identity=identity, stdin_bytes=install_sh.encode("utf-8"), timeout=600)
    print("      BambuStudio extracted cleanly.")


def deploy(
    *,
    vps_host: str,
    vps_identity: str | None,
    worker_host: str,
    worker_identity: str | None,
    station_url: str,
    interval: int,
    dry_run: bool,
    skip_secrets: bool,
    reinstall_slicer: bool,
) -> None:
    if not WORKER_SRC.is_file():
        raise RuntimeError(f"Worker script not found: {WORKER_SRC}")

    unit_text = build_slicer_service_unit(station_url=station_url, interval=interval)
    worker_bytes = WORKER_SRC.read_bytes()

    print(f"[1/6] Validated local worker ({len(worker_bytes):,} bytes) and systemd unit for {station_url}")
    if dry_run:
        print("[DRY RUN] Skipping SSH commands.")
        print(f"--- {SERVICE_NAME} ---")
        print(unit_text)
        return

    print(f"[2/6] Verifying BambuStudio headless binary on {worker_host} ...")
    ensure_bambustudio_installed(host=worker_host, identity=worker_identity, force_reinstall=reinstall_slicer)

    print(f"[3/6] Provisioning {REMOTE_SLICER_ENV} (mode 0600, stdin-only, zero local persistence) ...")
    if skip_secrets:
        run_worker_ssh(
            f'test -s "{REMOTE_SLICER_ENV}" && chmod 600 "{REMOTE_SLICER_ENV}"',
            host=worker_host,
            identity=worker_identity,
        )
        print("      Preserved existing slicer.env (--skip-secrets).")
    else:
        env_bytes = fetch_slicer_env_from_vps(vps_host, identity=vps_identity)
        run_worker_ssh(
            f'umask 077 && mkdir -p "{REMOTE_CONFIG_DIR}" && chmod 700 "{REMOTE_CONFIG_DIR}"',
            host=worker_host,
            identity=worker_identity,
        )
        write_worker_file_b64(REMOTE_SLICER_ENV, env_bytes, "600", host=worker_host, identity=worker_identity)
        del env_bytes
        print("      Synced MUSZ_PRINT_PROXY_KEY + MUSZ_SLICER_TOKEN from VPS -> worker slicer.env (0600).")

    print("[4/6] Uploading slice_worker.py and flattening native Bambu Lab X2D profiles ...")
    run_worker_ssh(
        f'umask 077 && mkdir -p "{REMOTE_SLICER_DIR}" "{REMOTE_PROFILES_DIR}" && chmod 700 "{REMOTE_SLICER_DIR}"',
        host=worker_host,
        identity=worker_identity,
    )
    write_worker_file_b64(REMOTE_WORKER_PATH, worker_bytes, "700", host=worker_host, identity=worker_identity)
    prep = run_worker_ssh(
        f'/usr/bin/python3 "{REMOTE_WORKER_PATH}" --prepare-profiles-only',
        host=worker_host,
        identity=worker_identity,
        timeout=60,
    )
    for line in (prep.stdout + prep.stderr).decode("utf-8", errors="replace").splitlines():
        if line.strip():
            print(f"      {line.strip()}")

    print(f"[5/6] Installing and restarting user systemd unit {SERVICE_NAME} ...")
    write_worker_file_b64(REMOTE_UNIT_PATH, unit_text.encode("utf-8"), "600", host=worker_host, identity=worker_identity)
    run_worker_ssh(
        f"systemctl --user daemon-reload && "
        f"systemctl --user enable {SERVICE_NAME} && "
        f"systemctl --user restart {SERVICE_NAME}",
        host=worker_host,
        identity=worker_identity,
    )
    time.sleep(1.5)
    active = run_worker_ssh(f"systemctl --user is-active {SERVICE_NAME}", host=worker_host, identity=worker_identity)
    status = active.stdout.decode("utf-8", errors="replace").strip()
    print(f"      {SERVICE_NAME} status: {status}")

    print("[6/6] Running read-only authenticated GET /api/admin/slicer/pending probe ...")
    probe_py = (
        "import json, os, sys, urllib.request\n"
        "url = os.environ['MUSZ_STATION_URL'].rstrip('/') + '/api/admin/slicer/pending'\n"
        "tok = (os.environ.get('MUSZ_SLICER_TOKEN') or os.environ.get('MUSZ_SNAPSHOT_TOKEN') or '').strip()\n"
        "pk = (os.environ.get('MUSZ_PRINT_PROXY_KEY') or '').strip()\n"
        "if ',' in pk:\n"
        "    pk = next((k.strip() for k in pk.split(',') if k.strip()), '')\n"
        "headers = {'X-Slicer-Token': tok, 'User-Agent': 'musz-slice-probe/1.0'}\n"
        "if pk:\n"
        "    headers['X-Mu-Machines-Key'] = pk\n"
        "req = urllib.request.Request(url, method='GET', headers=headers)\n"
        "with urllib.request.urlopen(req, timeout=20) as resp:\n"
        "    data = json.loads(resp.read().decode('utf-8', errors='replace'))\n"
        "    if resp.status != 200 or not isinstance(data.get('jobs'), list):\n"
        "        sys.exit(2)\n"
        "    print(f'SLICER_ENDPOINT_OK pending={len(data[\"jobs\"])}')\n"
    )
    probe = run_worker_ssh(
        "systemd-run --user --quiet --wait --pipe --collect "
        f'--property=EnvironmentFile="{REMOTE_SLICER_ENV}" '
        f'--property=Environment=MUSZ_STATION_URL={shlex.quote(station_url.rstrip("/"))} '
        f"/usr/bin/python3 -B -c {shlex.quote(probe_py)}",
        host=worker_host,
        identity=worker_identity,
        timeout=45,
        check=False,
    )
    probe_out = (probe.stdout + probe.stderr).decode("utf-8", errors="replace").strip()
    for line in probe_out.splitlines():
        if line.strip():
            print(f"      {line.strip()}")
    if probe.returncode != 0:
        raise RuntimeError(
            f"Read-only slicer endpoint check failed (rc={probe.returncode}). "
            "Verify VPS /api/admin/slicer/pending is reachable and slicer_token matches."
        )
    print("      Live VPS slicer endpoint auth check OK!")

    print("\nDeploy complete.")


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--vps-host", default=DEFAULT_VPS_HOST, help=f"VPS SSH target (default: {DEFAULT_VPS_HOST}).")
    p.add_argument("--vps-identity", default=None, help="Optional SSH identity file for VPS.")
    p.add_argument("--worker-host", default=DEFAULT_WORKER_HOST, help=f"Slicer worker SSH target (default: {DEFAULT_WORKER_HOST}).")
    p.add_argument("--worker-identity", default=None, help="Optional SSH identity file for worker host.")
    p.add_argument("--station-url", default=DEFAULT_STATION_URL, help=f"Print Station URL (default: {DEFAULT_STATION_URL}).")
    p.add_argument("--interval", type=int, default=5, help="Worker poll interval in seconds (default: 5).")
    p.add_argument("--dry-run", action="store_true", help="Print generated unit and exit without SSH.")
    p.add_argument("--skip-secrets", action="store_true", help="Keep existing slicer.env on worker host.")
    p.add_argument("--reinstall-slicer", action="store_true", help="Re-download and re-extract BambuStudio AppImage.")
    args = p.parse_args(argv)

    deploy(
        vps_host=args.vps_host,
        vps_identity=args.vps_identity,
        worker_host=args.worker_host,
        worker_identity=args.worker_identity,
        station_url=args.station_url,
        interval=args.interval,
        dry_run=args.dry_run,
        skip_secrets=args.skip_secrets,
        reinstall_slicer=args.reinstall_slicer,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
