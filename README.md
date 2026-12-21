<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="static/brand/logos/mushenzhen-full-white.svg">
  <source media="(prefers-color-scheme: light)" srcset="static/brand/logos/mushenzhen-full-black.svg">
  <img alt="mushenzhen" src="static/brand/logos/mushenzhen-full-black.svg" width="320">
</picture>

# 3D Print & Formlabs Resin Station

**Self-hosted makerspace print queue, real-time fleet dashboard, headless BambuStudio slicer pipeline, printable 3D designs, and venue signage kit built for [mushenzhen](https://github.com/aneysait/musz-print-station) (OCT-LOFT C2, Shenzhen).**

![Python 3.10+ Stdlib Only](https://img.shields.io/badge/Python_3.10%2B-Stdlib_Only-212121?style=flat-square&logo=python&logoColor=DFFF2F)
![Zero Pip Deps](https://img.shields.io/badge/Dependencies-Zero_Pip-DFFF2F?style=flat-square&labelColor=212121)
![Database](https://img.shields.io/badge/Storage-SQLite_WAL-795E4B?style=flat-square)
![Fleet](https://img.shields.io/badge/Fleet-3x_Bambu_X2D_%2B_2x_Form_Studio_1-212121?style=flat-square)
![UI](https://img.shields.io/badge/UI-EN_%2F_%E4%B8%AD%E6%96%87-00B3FA?style=flat-square&labelColor=212121)

[Station in Action](#the-station-in-action) · [Web App](#web-app--operator-console) · [Printable 3D Designs](#printable-mushenzhen-3d-designs) · [Stickers & Signage](#mineral-series-stickers--venue-signage) · [Architecture](#architecture) · [Quick Start](#quick-start-local-development)

<br>

<img src="docs/images/station/station-overview.jpg" alt="mushenzhen 3D Print Station at OCT-LOFT C2" width="100%">

</div>

---

## The Station in Action

Built to run **five machines** nonstop during mushenzhen without requiring makers to install slicers, pass USB sticks around, or ask staff which color is loaded. Makers scan the wall QR, drop 1–10 `.stl` files from their laptop or phone, preview the packed 3D plate right in the browser, and watch live telemetry until pickup.

<table>
  <tr>
    <td width="50%">
      <img src="docs/images/station/bambu-x2d-fleet.jpg" alt="Bambu Lab X2D Mineral Series Fleet with QR Plaques" width="100%">
      <sub><strong>FDM Bay (01–03):</strong> Three Bambu Lab X2D printers with AMS 2 Pro, Mineral Series vinyl badges, loaded-spool plaques, and station wall rules.</sub>
    </td>
    <td width="50%">
      <img src="docs/images/station/formlabs-sla-station.jpg" alt="Formlabs Form Studio 1 SLA Resin Station" width="100%">
      <sub><strong>SLA Resin Bay (04–05):</strong> Two Formlabs Form Studio 1 printers (Alpha Clear V1 &amp; Alpha Grey V1), Form Wash/Cure, and Shenzhen hardware sourcing wall guides.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/images/station/maker-pulling-fdm-print.jpg" alt="Maker pulling a finished print from 02 COBALT" width="100%">
      <sub><strong>02 · COBALT in production:</strong> Maker retrieving a finished FDM print with per-printer deep-link QR plaque mounted on the AMS.</sub>
    </td>
    <td width="50%">
      <img src="docs/images/station/makers-at-sla-station.jpg" alt="Makers inspecting Formlabs SLA resin runs" width="100%">
      <sub><strong>Batch SLA workflow:</strong> Staff and makers reviewing batched resin runs across 04 · RUBY and 05 · QUARTZ.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%">
      <img src="docs/images/station/clear-sla-resin-part.jpg" alt="Freshly cured optical clear SLA resin part" width="100%">
      <sub><strong>Optical clear resin:</strong> Post-processed Alpha Clear V1 mechanical part straight out of Form Cure.</sub>
    </td>
    <td width="50%">
      <img src="docs/images/station/builders-printed-robot-arm.jpg" alt="Builders testing a 3D-printed robotic arm" width="100%">
      <sub><strong>From STL to hardware:</strong> Builders assembling and testing a 3D-printed robotic arm at the open prototyping benches.</sub>
    </td>
  </tr>
</table>

---

## Web App & Operator Console

Self-hosted HTML/CSS/JS with zero external CDNs or Google Fonts (works reliably from mainland China). Styled directly from the **mushenzhen Brand Portal** (`#DFFF2F` acid lime, `#795E4B` machines brown, `#FAFAED` off-white paper, `#212121` ink, self-hosted `Chakra Petch`).

<table>
  <tr>
    <td width="56%">
      <img src="docs/images/ui/web-app-live-fleet.jpg" alt="Live fleet status board" width="100%">
      <sub><strong>Live Fleet Dashboard:</strong> Real-time Bambu MQTT &amp; Formlabs telemetry, loaded AMS spool swatches, active plate thumbnails, and interactive 3D previews.</sub>
    </td>
    <td width="44%">
      <img src="docs/images/ui/web-app-submit-modal.png" alt="Color-first STL upload modal" width="100%">
      <sub><strong>Color-First STL Intake:</strong> Auto-routes to free printers with matching filament, supports dual-color AMS swaps, multi-STL plate packing, and copy multipliers.</sub>
    </td>
  </tr>
</table>

<details>
<summary><strong>More UI views:</strong> Full public queue board (with live camera feed) &amp; mobile intake flow</summary>
<br>
<table>
  <tr>
    <td width="68%" valign="top">
      <img src="docs/images/ui/web-app-full-board.png" alt="Full public board with camera stream and queues" width="100%">
      <sub>Full public board showing Ready for Pickup, live chamber camera feed, SLA resin pools, and FDM queue.</sub>
    </td>
    <td width="32%" valign="top">
      <img src="docs/images/ui/web-app-mobile-submit.png" alt="Mobile submit form" width="100%">
      <sub>Mobile-first responsive submit form (390 px, EN / 中文).</sub>
    </td>
  </tr>
</table>
</details>

### Mineral Series Fleet

| ID | Badge | Accent | Hardware | Track |
| --- | --- | --- | --- | --- |
| `01-amber` | **01 · AMBER** | `#F58A00` | Bambu Lab X2D + AMS 2 Pro | FDM (256 × 256 × 256 mm) |
| `02-cobalt` | **02 · COBALT** | `#1B5CE8` | Bambu Lab X2D + AMS 2 Pro | FDM (256 × 256 × 256 mm) |
| `03-jade` | **03 · JADE** | `#008F5A` | Bambu Lab X2D + AMS 2 Pro | FDM (256 × 256 × 256 mm) |
| `04-ruby` | **04 · RUBY** | `#DC1E3C` | Formlabs Form Studio 1 | SLA Resin (200 × 125 × 235 mm) |
| `05-quartz` | **05 · QUARTZ** | `#7C3AED` | Formlabs Form Studio 1 | SLA Resin (200 × 125 × 235 mm) |

---

## Printable mushenzhen 3D Designs

All custom FDM and SLA designs created for the mushenzhen workshops and collectible booth are included ready-to-print in [`designs/`](designs/README.md), built from the four official mushenzhen symbols (**Hourglass**, **Machines**, **Life**, **Intelligence**).

<table>
  <tr>
    <td width="46%" valign="top">
      <img src="docs/images/designs/workshop-poster.png" alt="mushenzhen 3D Printing Workshop Poster" width="100%">
      <sub><strong>3D Printing Workshop Kit:</strong> Bilingual FDM + SLA hands-on workshop showcasing two-color keychains and resin desk sculptures.</sub>
    </td>
    <td width="54%" valign="top">
      <img src="docs/images/designs/key-tags-lineup.png" alt="mushenzhen Key Tag 9-Plate Print Lineup" width="100%">
      <sub><strong>Two-Color FDM Key Tags:</strong> 9-plate lineup (Common / Rare / Legendary) engineered for a single AMS filament swap per plate (<a href="designs/fdm/mushenzhen-key-tags.3mf"><code>.3mf</code></a>).</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/designs/collectible-pins-catalog.png" alt="mushenzhen Collectible Pins Catalog" width="100%">
      <sub><strong>Collectible Pins:</strong> Rounded-rim two-color pins in 28 mm, 34 mm, and 38 mm editions (<a href="designs/fdm/mushenzhen-all-nine-pins-x2d.3mf"><code>all-nine-pins.3mf</code></a>, <a href="designs/fdm/mushenzhen-rounded-pins-x2d.3mf"><code>rounded-pins.3mf</code></a>).</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/designs/key-tags-colorways.png" alt="mushenzhen 8 Colorways Sheet" width="100%">
      <sub><strong>8 AMS Colorways:</strong> Calibrated for Bambu PLA Basic/Matte spools (Yellow 10400, Purple 10700, Blue 10601, Green 10501, Black 10101, White 18100).</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/images/designs/resin-designs-trio.png" alt="Three mushenzhen Resin Sculptures" width="100%">
      <sub><strong>Three Formlabs SLA Sculptures:</strong> <a href="designs/sla/mushenzhen-resin-machines-bot.stl">Machines Bot</a> (39 mm), <a href="designs/sla/mushenzhen-resin-life-cable-rest.stl">Life Cable Rest</a> (42 mm), and <a href="designs/sla/mushenzhen-resin-turning-totem.stl">Turning Totem</a> (31 mm, Hourglass ↔ Intelligence at 90°).</sub>
    </td>
    <td width="50%" valign="top">
      <img src="docs/images/designs/form-studio-1-plates.png" alt="Form Studio 1 Full-Bed Plates" width="100%">
      <sub><strong>Full-Bed SLA Production Plates:</strong> Verified PreForm orientations (0 minima, 0% unsupported, 0 cups) for 18× Clear Cable Rests or 10× Grey Machines Bots per build.</sub>
    </td>
  </tr>
</table>

---

## Mineral Series Stickers & Venue Signage

Every sticker, safety decal, and wall guide used at the physical OCT-LOFT C2 station is included as 1:1 print-shop-ready A4 PDFs in [`printables/kits/`](printables/kits/) alongside HTML-to-PDF generators ([`printables/generate_signage.py`](printables/generate_signage.py), [`printables/generate_wall_kit.py`](printables/generate_wall_kit.py)).

<table>
  <tr>
    <td width="33%" valign="top">
      <img src="docs/images/signage/mineral-stickers-bambu.png" alt="Bambu X2D Mineral Series Vinyl Stickers A4" width="100%">
      <sub><strong>Bambu X2D Stickers (01–03):</strong> 6 mm grid, 100% vector outlines, waterproof PVC vinyl (<a href="printables/kits/mushenzhen-bambu-mineral-stickers-A4.pdf">PDF</a>).</sub>
    </td>
    <td width="33%" valign="top">
      <img src="docs/images/signage/mineral-stickers-formlabs.png" alt="Formlabs SLA & Wash/Cure Vinyl Stickers A4" width="100%">
      <sub><strong>Formlabs + Wash/Cure (04–05):</strong> IPA-safe vinyl chassis badges &amp; tank tags (<a href="printables/kits/mushenzhen-formlabs-mineral-stickers-A4.pdf">PDF</a>).</sub>
    </td>
    <td width="33%" valign="top">
      <img src="docs/images/signage/ipa-safety-poster.png" alt="99% IPA Flammable Chemical Safety Wall Poster" width="100%">
      <sub><strong>99% IPA Chemical Safety:</strong> Bilingual GHS02 wall poster (<a href="printables/kits/mushenzhen-ipa-warning-poster-A4.pdf">PDF</a>) &amp; <a href="printables/kits/mushenzhen-ipa-warning-decals-A4.pdf">machine decals</a>.</sub>
    </td>
  </tr>
  <tr>
    <td width="33%" valign="top">
      <img src="docs/images/signage/ipa-safety-decals.png" alt="99% IPA Form Wash Machine Decals" width="100%">
      <sub><strong>Form Wash Lid &amp; Bottle Decals:</strong> 176×122 mm primary lid sign, front strip, and pipette labels.</sub>
    </td>
    <td width="33%" valign="top">
      <img src="docs/images/signage/hardware-sourcing-01.png" alt="Buy Parts Fast - Huaqiangbei & Taobao Poster" width="100%">
      <sub><strong>Shenzhen Parts Guide (1/2):</strong> Huaqiangbei SEG Plaza metro directions &amp; Taobao/JD photo-search guide (<a href="printables/kits/mushenzhen-hardware-sourcing-01-where-to-buy-A4.pdf">PDF</a>).</sub>
    </td>
    <td width="33%" valign="top">
      <img src="docs/images/signage/hardware-sourcing-02.png" alt="Shipping & Nearby Makerspaces Poster" width="100%">
      <sub><strong>Shipping &amp; Labs (2/2):</strong> Hotel parcel rules &amp; local CNC/laser makerspaces (<a href="printables/kits/mushenzhen-hardware-sourcing-02-shipping-and-labs-A4.pdf">PDF</a>).</sub>
    </td>
  </tr>
</table>

---

## Architecture

The entire server, SQLite WAL layer, STL/3MF preflight engine, telemetry sync daemons, and headless slicer worker run on **Python 3.10+ standard library only** (zero `pip` packages required in production).

```text
Makers / Staff Browser
        │
        ▼
Auth Reverse Proxy (injects X-Mu-Machines-Key)
        │
        ▼
Caddy HTTPS ──► server.py (127.0.0.1:5059, stdlib HTTP + SQLite WAL)
                    ├── bambu_cloud.py      (read-only Bambu MQTT + AMS RFID telemetry)
                    ├── formlabs_cloud.py   (read-only Formlabs Web API v1 poller)
                    ├── tools/bark_queue.py (optional iOS Bark queue notifications)
                    └── API ◄── tools/slice_worker.py (headless BambuStudio X2D worker)
                            ◄── tools/push_camera_snapshots.py (LAN RTSPS / TLS camera pusher)
                            ◄── tools/sync_print_jobs.py (resumable zstd SSH STL sync)
```

### Engineering Highlights
- **Headless BambuStudio X2D Slicer (`tools/slice_worker.py` + `slicer/profiles/`):** Runs an extracted Linux `AppRun` without FUSE, X11, or Docker using 13 flattened Bambu Lab X2D 0.4 mm profiles. Handles single-STL, multi-STL (`--orient 1 --arrange 1`), copy multipliers, and dual-color AMS (`layer_swap` and `two_part`), writing `filament_map_mode=Manual` / `filament_maps=1 1` so single-AMS X2D machines keep both filaments on Nozzle 1.
- **Connected Vertex-Grid Mesh Decimation (`server.py`, `static/stl_viewer.js`, `tools/slice_worker.py`):** Renders hole-free isometric PNGs and compact gzipped preview STLs from multi-million-triangle uploads without native geometry libraries.
- **Zero-Alpha Transparent Filament Fix (`bambu_cloud.py`):** Handles Bambu RFID `#00000000` (`00` alpha) for PETG Translucent Clear / PC Transparent instead of mislabeling clear spools as black.
- **Direct HMAC-Signed Gzipped Downloads (`/dl/<token>/<filename>`):** Bypasses slow upstream auth proxies for 5-minute signed admin STL/ZIP downloads while failing closed (`404`, `Cache-Control: no-store`) on every unauthenticated route.
- **Operator Triage & Privacy Controls:** Supports `public_hidden` job/camera masking, collapsible `non_hardware` set-aside queues, SLA resin batching with plate-clear guards, and a full searchable `Archive` tab (`/api/admin/history`).

---

## Quick Start (Local Development)

Requires **Python 3.10+**.

1. Start the server with a local proxy gate key:

```bash
export MUSZ_PRINT_PROXY_KEY="dev-local-key"
export MUSZ_DATA_DIR="./data"
python3 server.py
```

On first startup, `server.py` creates `data/config.json` (mode `0600`, with a PBKDF2-SHA256 PIN hash, cookie secret, camera `snapshot_token`, and dedicated `slicer_token`) and prints the generated 6-digit Admin PIN to `stderr`.

2. Verify the fail-closed proxy gate:

```bash
curl -i http://127.0.0.1:5059/musz-print/api/health
# -> 404 Not Found (Cache-Control: no-store)

curl -s -H "X-Mu-Machines-Key: dev-local-key" http://127.0.0.1:5059/musz-print/api/health
# -> {"ok": true, ...}
```

3. Put a minimal reverse proxy (such as Caddy) in front of `127.0.0.1:5059` that injects `X-Mu-Machines-Key` (and strips untrusted client IP headers in production):

```caddyfile
:8080 {
    reverse_proxy 127.0.0.1:5059 {
        header_up X-Mu-Machines-Key dev-local-key
    }
}
```

Open `http://localhost:8080/musz-print/` (public board) or `http://localhost:8080/musz-print/admin` (operator console).

---

## Configuration & Deployment

Template files live in `examples/` (placeholder values containing `REPLACE_WITH_` are rejected at startup):

| File / Env Var | Purpose |
| --- | --- |
| `MUSZ_PRINT_PROXY_KEY` | Required shared secret checked against `X-Mu-Machines-Key` (comma-separated for zero-downtime key rotation). |
| `MUSZ_HOST` / `MUSZ_PORT` | Listen address and port (default `127.0.0.1:5059`). |
| `MUSZ_PREFIX` | URL mount prefix (default `/musz-print`; root `/` also works). |
| `MUSZ_DATA_DIR` | Directory for SQLite WAL DB, uploads, previews, and snapshots. |
| `MUSZ_CONFIG` | Path to `config.json` ([`examples/config.example.json`](examples/config.example.json)). |
| `MUSZ_TRUST_CF_CONNECTING_IP` | Set to `1` only behind Cloudflare when `CF-Connecting-IP` should be trusted for rate limiting (default off). |
| `MUSZ_DIRECT_DOWNLOAD_BASE` | Optional HTTPS origin URL for 5-minute HMAC-signed gzipped Admin downloads (`/dl/...`). |
| `examples/bambu_cloud.example.json` | Read-only Bambu Cloud MQTT / LAN mapping for [`deploy/musz-print-bambu.service`](deploy/musz-print-bambu.service). |
| `examples/formlabs_cloud.example.json` | Read-only Formlabs Web API v1 mapping for [`deploy/musz-print-formlabs.service`](deploy/musz-print-formlabs.service). |
| `examples/camera_printers.example.json` | LAN camera config for `tools/push_camera_snapshots.py`. |
| `examples/slicer.env.example` | Worker credentials for `tools/slice_worker.py`. |

### Production Services

Systemd units are provided in `deploy/`:
- [`deploy/musz-print-queue.service`](deploy/musz-print-queue.service) — main HTTP + SQLite station server
- [`deploy/musz-print-bambu.service`](deploy/musz-print-bambu.service) — read-only Bambu Lab MQTT telemetry sync
- [`deploy/musz-print-formlabs.service`](deploy/musz-print-formlabs.service) — read-only Formlabs Web API v1 telemetry sync
- [`deploy/musz-print-bark.service`](deploy/musz-print-bark.service) — optional iOS Bark queue notification watcher

```bash
# Deploy app server behind Caddy HTTPS origin (front with your authenticated proxy injecting X-Mu-Machines-Key)
export MUSZ_PRINT_PROXY_KEY="<64-hex-key>"
python3 deploy/deploy_vps.py --host root@<VPS_IP> --domain origin.example.com

# Deploy headless BambuStudio X2D slicer worker on an Ubuntu x86_64 host
python3 deploy/deploy_slicer_worker.py \
  --vps-host root@<VPS_IP> \
  --worker-host user@<WORKER_HOST> \
  --station-url https://origin.example.com/musz-print

# Regenerate custom-URL wall posters & QR stickers (requires qrcode + Pillow + Chrome)
pip install qrcode pillow
python3 printables/generate_signage.py --url https://print.example.com/musz-print
python3 printables/generate_wall_kit.py --url https://print.example.com/musz-print/
```

---

## Testing & Docs

```bash
python3 -m unittest discover -s tests -v
```

- [`CONTRACT.md`](CONTRACT.md) — URL prefix contract, schema enums, REST API reference, and brand tokens.
- [`designs/README.md`](designs/README.md) — printable FDM `.3mf` and SLA `.stl` model catalog & print settings.
- [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md) — SIL OFL 1.1 font licenses, BambuStudio profile provenance, and `mushenzhen` brand asset attribution (`视觉素材来源：mushenzhen`).

## License

Code in this repository is licensed under the [MIT License](LICENSE). Third-party fonts, BambuStudio profiles, and `mushenzhen` brand assets follow the terms documented in [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
