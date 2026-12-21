#!/usr/bin/env python3
"""
Idempotent VPS deployer for mushenzhen 3D Print Station (Ubuntu 24.04 + Caddy HTTPS).

Deploys from Mac -> VPS over SSH using tar-over-SSH and stdin secret piping
(never puts keys or PINs in argv, logs, or repo files).

Usage:
    python3 deploy/deploy_vps.py --host root@<IP> --domain <ip-dashes>.sslip.io
    python3 deploy/deploy_vps.py --host root@<IP> --domain print.example.com --skip-bootstrap
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import tarfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PIN_LOCAL_FILE = PROJECT_ROOT / ".admin_pin.local"
APP_PORT = 5059
APP_USER = "musz"
APP_HOME = f"/home/{APP_USER}"
APP_DIR = f"{APP_HOME}/musz_print_station"
CONFIG_DIR = f"{APP_HOME}/.config/musz-print-station"
CONFIG_PATH = f"{CONFIG_DIR}/config.json"
PROXY_ENV_PATH = f"{CONFIG_DIR}/mu-proxy.env"
SERVICE_NAME = "musz-print-queue.service"
PBKDF2_ITERATIONS = 200_000

DEPLOY_ITEMS = (
    "db.py",
    "preflight.py",
    "bambu_cloud.py",
    "bambu_relay.py",
    "formlabs_cloud.py",
    "server.py",
    "tools/slice_worker.py",
    "tools/bark_queue.py",
    "CONTRACT.md",
    "static",
)

EXCLUDE_NAMES = frozenset({
    "__pycache__",
    ".DS_Store",
    ".git",
    ".admin_pin.local",
    "data",
    "IBMPlexSansSC-Medium.woff2",
    "IBMPlexSansSC-SemiBold.woff2",
})


def build_release_tarball(project_root: Path) -> tuple[bytes, list[str]]:
    buf = io.BytesIO()
    packed: list[str] = []

    def _skip(path: Path) -> bool:
        if path.name in EXCLUDE_NAMES:
            return True
        if path.suffix in (".pyc", ".pyo", ".sqlite3", ".sqlite3-wal", ".sqlite3-shm"):
            return True
        return False

    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for item_name in DEPLOY_ITEMS:
            src = project_root / item_name
            if not src.exists():
                continue
            if src.is_file():
                if not _skip(src):
                    tf.add(str(src), arcname=item_name, recursive=False)
                    packed.append(item_name)
            elif src.is_dir():
                for root, dirs, files in os.walk(src):
                    dirs[:] = sorted(d for d in dirs if not _skip(Path(root) / d))
                    for fname in sorted(files):
                        fpath = Path(root) / fname
                        if _skip(fpath):
                            continue
                        arcname = fpath.relative_to(project_root).as_posix()
                        tf.add(str(fpath), arcname=arcname, recursive=False)
                        packed.append(arcname)

    return buf.getvalue(), packed


def read_proxy_key() -> str:
    env_val = os.environ.get("MUSZ_PRINT_PROXY_KEY", "").strip()
    if not env_val:
        raise RuntimeError(
            "MUSZ_PRINT_PROXY_KEY is not set; export it in your environment for initial provisioning."
        )
    return env_val


def build_config_from_local_pin() -> dict[str, object]:
    env_pin = os.environ.get("MUSZ_ADMIN_PIN", "").strip()
    if env_pin:
        pin = env_pin
    elif PIN_LOCAL_FILE.is_file():
        pin = PIN_LOCAL_FILE.read_text(encoding="utf-8").strip()
    else:
        pin = f"{secrets.randbelow(900000) + 100000:06d}"
        fd = os.open(str(PIN_LOCAL_FILE), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(pin + "\n")
        print(f"      Generated new 6-digit Admin PIN and saved to {PIN_LOCAL_FILE} (mode 0600).")
    if not pin.isdigit() or len(pin) != 6:
        raise RuntimeError(f"Admin PIN must be 6 digits (from MUSZ_ADMIN_PIN or {PIN_LOCAL_FILE}).")
    salt_hex = secrets.token_hex(16)
    pin_hash = hashlib.pbkdf2_hmac(
        "sha256",
        pin.encode("utf-8"),
        bytes.fromhex(salt_hex),
        PBKDF2_ITERATIONS,
    ).hex()
    return {
        "pin_salt": salt_hex,
        "pin_hash": pin_hash,
        "pin_iterations": PBKDF2_ITERATIONS,
        "cookie_secret": secrets.token_hex(32),
        "snapshot_token": secrets.token_hex(24),
        "slicer_token": secrets.token_hex(24),
        "secure_cookies": True,
    }


def ssh_run(
    target: str,
    remote_cmd: str,
    *,
    identity: str | None = None,
    stdin_bytes: bytes | None = None,
    timeout: int = 180,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    cmd = [
        "/usr/bin/ssh",
        "-T",
        "-o", "BatchMode=yes",
        "-o", "StrictHostKeyChecking=accept-new",
        "-o", "ConnectTimeout=12",
        "-o", "ServerAliveInterval=15",
    ]
    if identity and os.path.isfile(identity):
        cmd.extend(["-i", identity, "-o", "IdentitiesOnly=yes"])
    cmd.extend([target, remote_cmd])
    proc = subprocess.run(cmd, input=stdin_bytes, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"SSH failed (rc={proc.returncode}): {remote_cmd[:120]}\n"
            f"STDOUT:\n{proc.stdout.decode('utf-8', 'replace')}\n"
            f"STDERR:\n{proc.stderr.decode('utf-8', 'replace')}"
        )
    return proc


def build_systemd_unit() -> str:
    return (
        "[Unit]\n"
        "Description=mushenzhen 3D Print & Formlabs Resin Station\n"
        "After=network-online.target\n"
        "Wants=network-online.target\n"
        "\n"
        "[Service]\n"
        "Type=simple\n"
        f"User={APP_USER}\n"
        f"Group={APP_USER}\n"
        f"WorkingDirectory={APP_DIR}\n"
        "Environment=MUSZ_HOST=127.0.0.1\n"
        f"Environment=MUSZ_PORT={APP_PORT}\n"
        f"Environment=MUSZ_DATA_DIR={APP_DIR}/data\n"
        f"Environment=MUSZ_STATIC_DIR={APP_DIR}/static\n"
        f"Environment=MUSZ_CONFIG={CONFIG_PATH}\n"
        f"EnvironmentFile={PROXY_ENV_PATH}\n"
        "Environment=PYTHONDONTWRITEBYTECODE=1\n"
        f"ExecStart=/usr/bin/python3 {APP_DIR}/server.py\n"
        "Restart=on-failure\n"
        "RestartSec=3\n"
        "UMask=0077\n"
        "NoNewPrivileges=yes\n"
        "PrivateTmp=yes\n"
        "ProtectSystem=strict\n"
        f"ReadWritePaths={APP_DIR}/data\n"
        "LimitNOFILE=1024\n"
        "TasksMax=64\n"
        "MemoryMax=512M\n"
        "\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def build_caddyfile(domain: str) -> str:
    return (
        f"{domain} {{\n"
        "    encode zstd gzip\n"
        f"    reverse_proxy 127.0.0.1:{APP_PORT} {{\n"
        "        header_up Host {upstream_hostport}\n"
        "        header_up -CF-Connecting-IP\n"
        "    }\n"
        "}\n"
    )


def detect_expected_assets() -> tuple[str, str]:
    index_html = (PROJECT_ROOT / "static" / "index.html").read_text(encoding="utf-8")
    js_match = re.search(r"app\.js\?v=\d+", index_html)
    css_match = re.search(r"app\.css\?v=\d+", index_html)
    return (
        js_match.group(0) if js_match else "app.js?v=9",
        css_match.group(0) if css_match else "app.css?v=9",
    )


def remote_secret_status(host: str, identity: str | None) -> tuple[bool, bool]:
    probe_sh = (
        f"test -s {shlex.quote(CONFIG_PATH)} && echo CONFIG_OK || echo CONFIG_MISSING; "
        f"test -s {shlex.quote(PROXY_ENV_PATH)} && echo PROXY_OK || echo PROXY_MISSING"
    )
    res = ssh_run(host, probe_sh, identity=identity)
    lines = {line.strip() for line in res.stdout.decode("utf-8", "replace").splitlines()}
    return ("CONFIG_OK" in lines, "PROXY_OK" in lines)


def deploy(
    host: str,
    domain: str,
    identity: str | None,
    skip_bootstrap: bool,
    *,
    manage_firewall: bool = False,
) -> None:
    expected_js, expected_css = detect_expected_assets()
    print(f"[1/6] Packaging project from {PROJECT_ROOT} ({expected_js}, {expected_css}) ...")
    tar_bytes, packed = build_release_tarball(PROJECT_ROOT)
    print(f"      Packed {len(packed)} files ({len(tar_bytes):,} bytes gzip).")

    if not skip_bootstrap:
        fw_note = ", ufw" if manage_firewall else ""
        print(f"[2/6] Bootstrapping Ubuntu packages (caddy{fw_note}, python3) and user '{APP_USER}' ...")
        fw_pkg = " ufw" if manage_firewall else ""
        fw_block = (
            "ufw allow 22/tcp >/dev/null\n"
            "ufw allow 80/tcp >/dev/null\n"
            "ufw allow 443/tcp >/dev/null\n"
            "ufw --force enable >/dev/null\n"
            if manage_firewall
            else ""
        )
        bootstrap_sh = f"""
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 caddy{fw_pkg} ca-certificates curl
id -u {APP_USER} >/dev/null 2>&1 || useradd --system --create-home --home-dir {APP_HOME} --shell /bin/bash {APP_USER}
install -d -m 0750 -o root -g {APP_USER} {APP_DIR}
install -d -m 0700 -o {APP_USER} -g {APP_USER} {APP_DIR}/data {CONFIG_DIR}
# Seed {APP_USER}'s authorized_keys only if absent (preserve existing restricted relay keys)
if [ -f /root/.ssh/authorized_keys ] && [ ! -s {APP_HOME}/.ssh/authorized_keys ]; then
  install -d -m 0700 -o {APP_USER} -g {APP_USER} {APP_HOME}/.ssh
  install -m 0600 -o {APP_USER} -g {APP_USER} /root/.ssh/authorized_keys {APP_HOME}/.ssh/authorized_keys
fi
{fw_block}echo "BOOTSTRAP_OK"
"""
        res = ssh_run(host, "bash -s", identity=identity, stdin_bytes=bootstrap_sh.encode("utf-8"), timeout=240)
        print("     ", res.stdout.decode("utf-8", "replace").strip().splitlines()[-1])
    else:
        print("[2/6] Skipping OS bootstrap (--skip-bootstrap).")

    print(f"[3/6] Uploading application bundle to {host}:{APP_DIR} ...")
    install_bundle_cmd = (
        f"tar -xzf - -C {shlex.quote(APP_DIR)} && "
        f"chown -R root:{APP_USER} {shlex.quote(APP_DIR)} && "
        f"find {shlex.quote(APP_DIR)} -path {shlex.quote(APP_DIR + '/data')} -prune -o -type d -exec chmod 0750 {{}} + && "
        f"find {shlex.quote(APP_DIR)} -path {shlex.quote(APP_DIR + '/data')} -prune -o -type f -exec chmod 0640 {{}} + && "
        f"install -d -m 0700 -o {APP_USER} -g {APP_USER} {shlex.quote(APP_DIR + '/data')} && "
        f"chown -R {APP_USER}:{APP_USER} {shlex.quote(APP_DIR + '/data')}"
    )
    ssh_run(
        host,
        install_bundle_cmd,
        identity=identity,
        stdin_bytes=tar_bytes,
    )

    print(f"[4/6] Provisioning admin PIN config and Mu proxy key (mode 0600, stdin-only) ...")
    has_remote_cfg, has_remote_proxy = remote_secret_status(host, identity)
    env_proxy_key = os.environ.get("MUSZ_PRINT_PROXY_KEY", "").strip()
    if env_proxy_key:
        proxy_key: str | None = env_proxy_key
    elif has_remote_proxy:
        proxy_key = None
    else:
        proxy_key = read_proxy_key()

    cfg_json: str | None = None
    if not has_remote_cfg:
        cfg_json = json.dumps(build_config_from_local_pin(), indent=2, sort_keys=True) + "\n"

    secret_payload = json.dumps({"proxy_key": proxy_key, "config_json": cfg_json})
    provision_py = f"""
import json, os, pwd, secrets, subprocess, sys
from pathlib import Path

data = json.load(sys.stdin)
pw = pwd.getpwnam({APP_USER!r})
uid, gid = pw.pw_uid, pw.pw_gid

cfg_dir = Path({CONFIG_DIR!r})
cfg_dir.mkdir(parents=True, exist_ok=True)
os.chmod(cfg_dir, 0o700)
os.chown(cfg_dir, uid, gid)

cfg_path = Path({CONFIG_PATH!r})
if not cfg_path.is_file() or cfg_path.stat().st_size == 0:
    if not data.get("config_json"):
        raise RuntimeError("Missing config_json for initial provisioning.")
    tmp_cfg = cfg_path.with_suffix(".tmp")
    fd = os.open(str(tmp_cfg), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(data["config_json"])
    os.chown(tmp_cfg, uid, gid)
    os.replace(tmp_cfg, cfg_path)
    print("Wrote new config.json (matching local admin PIN).")
else:
    existing = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not str(existing.get("slicer_token") or "").strip():
        existing["slicer_token"] = secrets.token_hex(24)
        tmp_cfg = cfg_path.with_suffix(".tmp")
        fd = os.open(str(tmp_cfg), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(existing, fh, indent=2, sort_keys=True)
            fh.write("\\n")
        os.chown(tmp_cfg, uid, gid)
        os.replace(tmp_cfg, cfg_path)
        print("Preserved existing config.json and added dedicated slicer_token.")
    else:
        os.chmod(cfg_path, 0o600)
        os.chown(cfg_path, uid, gid)
        print("Preserved existing config.json.")

env_path = Path({PROXY_ENV_PATH!r})
if data.get("proxy_key"):
    tmp_env = env_path.with_suffix(".tmp")
    fd = os.open(str(tmp_env), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("MUSZ_PRINT_PROXY_KEY=" + data["proxy_key"] + "\\n")
    os.chown(tmp_env, uid, gid)
    os.replace(tmp_env, env_path)
    print("Provisioned mu-proxy.env (mode 0600).")
elif env_path.is_file() and env_path.stat().st_size > 0:
    os.chmod(env_path, 0o600)
    os.chown(env_path, uid, gid)
    print("Preserved existing mu-proxy.env (mode 0600).")
else:
    raise RuntimeError("Missing remote mu-proxy.env and MUSZ_PRINT_PROXY_KEY not supplied.")

# Initialize SQLite DB as unprivileged app user (never import app code as root)
init_code = (
    "import sys; from pathlib import Path; "
    "sys.path.insert(0, " + repr({APP_DIR!r}) + "); "
    "import db as db_mod; "
    "st_db = db_mod.PrintStationDB(Path(" + repr({APP_DIR!r}) + ") / 'data'); "
    "st_db.close()"
)
subprocess.run(
    ["/usr/sbin/runuser", "-u", {APP_USER!r}, "--", "/usr/bin/python3", "-B", "-c", init_code],
    check=True,
)
print("Initialized SQLite DB as", {APP_USER!r})
"""
    res_p = ssh_run(
        host,
        "/usr/bin/python3 -B -c " + shlex.quote(provision_py),
        identity=identity,
        stdin_bytes=secret_payload.encode("utf-8"),
    )
    for line in res_p.stdout.decode("utf-8", "replace").splitlines():
        if line.strip():
            print("     ", line)

    print(f"[5/6] Installing systemd unit and Caddy site config for {domain} ...")
    unit_b64 = base64.b64encode(build_systemd_unit().encode("utf-8")).decode("ascii")
    caddy_b64 = base64.b64encode(build_caddyfile(domain).encode("utf-8")).decode("ascii")
    install_sh = f"""
set -euo pipefail
echo {shlex.quote(unit_b64)} | base64 -d > /etc/systemd/system/{SERVICE_NAME}
chmod 0644 /etc/systemd/system/{SERVICE_NAME}
systemctl daemon-reload
systemctl enable {SERVICE_NAME}
systemctl restart {SERVICE_NAME}
sleep 1
systemctl is-active {SERVICE_NAME}
if systemctl is-enabled musz-print-bambu.service >/dev/null 2>&1; then
  systemctl restart musz-print-bambu.service
  systemctl is-active musz-print-bambu.service
fi
if systemctl is-enabled musz-print-formlabs.service >/dev/null 2>&1; then
  systemctl restart musz-print-formlabs.service
  systemctl is-active musz-print-formlabs.service
fi

install -d -m 0755 /etc/caddy/conf.d
SITE_FRAG=/etc/caddy/conf.d/musz-print-station.caddy
STAGE_DIR=$(mktemp -d /tmp/musz-caddy-validate.XXXXXX)
trap 'rm -rf "$STAGE_DIR"' EXIT
echo {shlex.quote(caddy_b64)} | base64 -d > "$STAGE_DIR/musz-print-station.caddy"
chmod 0644 "$STAGE_DIR/musz-print-station.caddy"
if [ -f /etc/caddy/Caddyfile ]; then
  cp /etc/caddy/Caddyfile "$STAGE_DIR/Caddyfile"
else
  : > "$STAGE_DIR/Caddyfile"
fi
if ! grep -Fq "import /etc/caddy/conf.d/*.caddy" "$STAGE_DIR/Caddyfile"; then
  printf '\\nimport /etc/caddy/conf.d/*.caddy\\n' >> "$STAGE_DIR/Caddyfile"
fi
# Validate staged config without overwriting existing sites
cp -f /etc/caddy/conf.d/*.caddy "$STAGE_DIR/" 2>/dev/null || true
echo {shlex.quote(caddy_b64)} | base64 -d > "$STAGE_DIR/musz-print-station.caddy"
sed "s|import /etc/caddy/conf.d/\\*.caddy|import $STAGE_DIR/*.caddy|g" "$STAGE_DIR/Caddyfile" > "$STAGE_DIR/Caddyfile.validate"
caddy validate --config "$STAGE_DIR/Caddyfile.validate" >/dev/null
mv "$STAGE_DIR/musz-print-station.caddy" "$SITE_FRAG"
chmod 0644 "$SITE_FRAG"
if [ ! -f /etc/caddy/Caddyfile ] || ! grep -Fq "import /etc/caddy/conf.d/*.caddy" /etc/caddy/Caddyfile; then
  mv "$STAGE_DIR/Caddyfile" /etc/caddy/Caddyfile
  chmod 0644 /etc/caddy/Caddyfile
fi
caddy validate --config /etc/caddy/Caddyfile >/dev/null
systemctl enable caddy
systemctl reload-or-restart caddy
systemctl is-active caddy
"""
    res_s = ssh_run(host, "bash -s", identity=identity, stdin_bytes=install_sh.encode("utf-8"))
    print("      Services:", " / ".join(res_s.stdout.decode("utf-8", "replace").strip().splitlines()))

    print("[6/6] Verifying local origin proxy gate and live state ...")
    verify_py = f"""
import http.client, json
from pathlib import Path

env = Path({PROXY_ENV_PATH!r}).read_text().strip().split("=", 1)[1].strip("'\\"")
key = next(k.strip() for k in env.split(",") if k.strip())
conn = http.client.HTTPConnection("127.0.0.1", {APP_PORT}, timeout=5)
conn.request("GET", "/musz-print/api/health")
r0 = conn.getresponse(); b0 = r0.read()
assert r0.status == 404 and r0.getheader("Cache-Control") == "no-store" and not b0, (r0.status, b0)
conn.request("GET", "/musz-print/api/health", headers={{"X-Mu-Machines-Key": key}})
r1 = conn.getresponse(); h = json.loads(r1.read())
assert r1.status == 200 and h.get("ok") is True
conn.request("GET", "/musz-print/", headers={{"X-Mu-Machines-Key": key}})
r2 = conn.getresponse(); html = r2.read().decode("utf-8")
assert r2.status == 200 and {expected_js!r} in html and {expected_css!r} in html
conn.request("GET", "/musz-print/api/state", headers={{"X-Mu-Machines-Key": key}})
r3 = conn.getresponse(); st = json.loads(r3.read())
print("ORIGIN_OK", {expected_js!r}, h["time"], [(p["id"], p["material"]) for p in st["printers"]])
conn.close()
"""
    res_v = ssh_run(host, "/usr/bin/python3 -B -c " + shlex.quote(verify_py), identity=identity)
    print("     ", res_v.stdout.decode("utf-8", "replace").strip())
    print(f"\nVPS deploy complete! HTTPS origin: https://{domain}/musz-print/")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", required=True, help="SSH target, e.g. root@1.2.3.4")
    parser.add_argument("--domain", required=True, help="HTTPS domain for Caddy, e.g. 1-2-3-4.sslip.io")
    parser.add_argument("--identity", default=None, help="Optional SSH private key path (otherwise uses ~/.ssh/config)")
    parser.add_argument("--skip-bootstrap", action="store_true", help="Skip apt/user setup on subsequent deploys")
    parser.add_argument(
        "--manage-firewall",
        action="store_true",
        help="Install and enable UFW rules for ports 22/80/443 during bootstrap (opt-in).",
    )
    args = parser.parse_args()
    deploy(args.host, args.domain, args.identity, args.skip_bootstrap, manage_firewall=args.manage_firewall)
    return 0


if __name__ == "__main__":
    sys.exit(main())
