# mushenzhen 3D Print Station

A self-hosted 3D print queue, fleet dashboard, operator console, and headless slicer pipeline built for the **mushenzhen** makerspace (five-printer fleet: three Bambu Lab X2D FDM printers with AMS 2 Pro and two Formlabs Form Studio 1 SLA resin printers).

The core server, SQLite data layer, STL/3MF preflight engine, telemetry daemons, and headless slicer worker run on **Python 3.10+ standard library only** with zero third-party `pip` dependencies. All frontend assets and fonts are self-hosted with no external CDN or Google Fonts dependencies.

## Features

- **Public Maker Board (`/` and `/musz-print/`)**
  - Bilingual English and Chinese UI (`EN / 中文`) with dedicated per-printer pages (`?machine=<id>`).
  - Live fleet overview with loaded AMS filament color swatches, SLA resin labels, active print previews, progress bars, and camera snapshots (`ETag` + `304` cached).
  - Color-first `.stl` upload workflow supporting single parts, multi-STL build plates (up to 10 parts, 30 MB combined), copy multipliers (up to 20 copies), and dual-color FDM modes (`layer_swap` Z-height split and `two_part` assembly).
  - Client-side interactive 3D STL viewer (`static/stl_viewer.js`) with connected vertex-grid mesh clustering, bounding-box checks, and immediate print-time estimates.
  - Resumable chunked uploads (`upload-part` / `finish-upload`) and ticket tracking in `My Tickets`.
- **Operator Console (`/admin` and `/musz-print/admin`)**
  - PBKDF2-SHA256 PIN authentication with `HttpOnly` signed session cookies.
  - Five operator tabs: **FDM Queue**, **SLA Resin Queue** (with resin batching), **Fleet & Settings**, **Issues**, and **Archive** (full searchable history with recovery actions).
  - Compatible-printer ranking (`✓` when loaded colors match), plate-clear confirmation guards, per-job public visibility masking (`public_hidden`), and 1-click non-hardware triage (`Set Aside` / `Move to Hardware`).
  - Direct HMAC-signed gzipped file downloads (`/dl/<token>/<filename>`) to bypass slow upstream proxies.
- **Read-Only Telemetry Integrations**
  - `bambu_cloud.py` & `bambu_relay.py`: Read-only Bambu Cloud MQTT (`cn`/`global`) and LAN port `8883` telemetry sync for live job progress, AMS tray RFID colors (including `00`-alpha transparent/clear filaments), and print previews.
  - `formlabs_cloud.py`: Read-only Formlabs Web API v1 poller for SLA print history, PreForm plate thumbnails, and post-print build-platform photos.
- **Headless Slicer Worker (`tools/slice_worker.py`)**
  - Polls `/api/admin/slicer/pending`, slices queued FDM jobs with extracted headless BambuStudio (`AppRun`, no FUSE/X11/Docker), applies flattened Bambu Lab X2D 0.4 mm profiles (`slicer/profiles/`), renders isometric shaded PNG previews, and uploads exact minutes, grams, layers, and ready-to-print `_X2D.3mf` plates.
  - Enforces single-AMS Nozzle 1 filament mapping (`filament_map_mode=Manual`, `filament_maps=1 1`) for dual-color X2D jobs.
- **Companion Tools & Signage**
  - `tools/push_camera_snapshots.py`: LAN camera pusher supporting Bambu RTSPS (port 322 via `ffmpeg` with MQTT `rtsp_url` pre-check), Bambu TLS JPEG stream (port 6000), and HTTP webcam URLs.
  - `tools/sync_print_jobs.py`: Resumable `zstd`-compressed SSH queue downloader for operator workstations.
  - `tools/bark_queue.py`: Read-only SQLite watcher pushing new job and queue alerts to Bark.
  - `tools/monitor_station.py`: Public proxy and origin HTTPS health probe.
  - `printables/generate_signage.py`: Printable A4 wall poster and per-machine QR sticker generator (requires `qrcode` and headless Chrome).

## Architecture

```text
Makers / Staff Browser
        │
        ▼
Auth Reverse Proxy (injects X-Mu-Machines-Key)
        │
        ▼
Caddy HTTPS ──► server.py (127.0.0.1:5059, stdlib HTTP + SQLite WAL)
                    ├── bambu_cloud.py      (read-only Bambu MQTT telemetry)
                    ├── formlabs_cloud.py   (read-only Formlabs Web API v1)
                    ├── tools/bark_queue.py (optional queue push alerts)
                    └── API ◄── tools/slice_worker.py (headless BambuStudio worker)
                            ◄── tools/push_camera_snapshots.py (LAN camera pusher)
```

## Quick Start (Local Development)

Requires **Python 3.10+**.

1. Start the server with a local proxy gate key:

```bash
export MUSZ_PRINT_PROXY_KEY="dev-local-key"
export MUSZ_DATA_DIR="./data"
python3 server.py
```

On first startup, `server.py` creates `data/config.json` (mode `0600`) and prints the generated 6-digit Admin PIN to `stderr`.

2. Verify the health endpoint (requests without `X-Mu-Machines-Key` fail closed with HTTP `404` and `Cache-Control: no-store`):

```bash
curl -i http://127.0.0.1:5059/musz-print/api/health
# -> 404 Not Found

curl -s -H "X-Mu-Machines-Key: dev-local-key" http://127.0.0.1:5059/musz-print/api/health
# -> {"ok": true, ...}
```

3. To browse the UI locally, put a minimal reverse proxy (for example Caddy) in front of `127.0.0.1:5059` that injects `X-Mu-Machines-Key`:

```caddyfile
:8080 {
    reverse_proxy 127.0.0.1:5059 {
        header_up X-Mu-Machines-Key dev-local-key
    }
}
```

Then open `http://localhost:8080/musz-print/` (public board) or `http://localhost:8080/musz-print/admin` (operator console).

## Configuration

Template files live in `examples/` (never commit real secrets, PINs, or `data/`):

| File / Env Var | Purpose |
| --- | --- |
| `MUSZ_PRINT_PROXY_KEY` | Required shared secret checked against `X-Mu-Machines-Key`. Accepts comma-separated keys for rotation. |
| `MUSZ_HOST` / `MUSZ_PORT` | Listen address and port (default `127.0.0.1:5059`). |
| `MUSZ_PREFIX` | URL mount prefix (default `/musz-print`; root `/` also works). |
| `MUSZ_DATA_DIR` | Directory for SQLite WAL DB, uploads, previews, and snapshots. |
| `MUSZ_CONFIG` | Path to `config.json` (`examples/config.example.json`). |
| `MUSZ_DIRECT_DOWNLOAD_BASE` | Optional HTTPS origin base URL for signed gzipped Admin downloads (`/dl/...`). |
| `examples/camera_printers.example.json` | Printer IP, access code, and serial mapping for `tools/push_camera_snapshots.py`. |
| `examples/slicer.env.example` | Credentials for `tools/slice_worker.py` (`MUSZ_STATION_URL`, `MUSZ_PRINT_PROXY_KEY`, `MUSZ_SNAPSHOT_TOKEN`). |

## Production Deployment

- **App Server (Ubuntu + systemd + Caddy):**
  ```bash
  export MUSZ_PRINT_PROXY_KEY="<64-hex-key>"
  python3 deploy/deploy_vps.py --host root@<VPS_IP> --domain print.example.com
  ```
- **Headless Slicer Worker (Ubuntu x86_64 + BambuStudio AppImage):**
  ```bash
  python3 deploy/deploy_slicer_worker.py \
    --vps-host root@<VPS_IP> \
    --worker-host user@<WORKER_HOST> \
    --station-url https://print.example.com/musz-print
  ```
- **Printable Signage (A4 Wall Poster + QR Machine Stickers):**
  ```bash
  pip install qrcode
  python3 printables/generate_signage.py --url https://print.example.com/musz-print --code 4829
  ```

## Running Tests

```bash
python3 -m unittest discover -s tests -v
```

See [CONTRACT.md](CONTRACT.md) for the route prefix contract, schema summary, and security invariants.

## Attribution

Brand elements and visual assets in `static/brand/` follow the mushenzhen Brand Portal (`视觉素材来源：mushenzhen`).
