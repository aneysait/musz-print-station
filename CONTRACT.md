# mushenzhen 3D Print & Formlabs Resin Station — Shared Contract

Default Subpath Prefix: `/musz-print` (configurable via `MUSZ_PREFIX`; root `/` also works for localhost and standalone domains)
Loopback Bind: `127.0.0.1:5059`
Python Runtime: Python 3.10+ stdlib ONLY (`server.py`, `db.py`, `preflight.py`, `bambu_cloud.py`, `formlabs_cloud.py` require zero third-party `pip` packages).

## 1. Path Prefix Compatibility

The server accepts every route with the configured prefix (`/musz-print` or custom `MUSZ_PREFIX`) and without prefix (`/`):
- `GET /`, `GET /musz-print`, `GET /musz-print/` -> serves `static/index.html` (`Cache-Control: private, no-store`, `Vary: Cookie`)
- `GET /admin`, `GET /musz-print/admin`, `GET /musz-print/admin/` -> serves `static/admin.html` (`Cache-Control: private, no-store`)
- `GET /static/<path>` and `GET /musz-print/static/<path>` -> serves files from `static/` with `Cache-Control: public, max-age=3600` (fonts/SVGs `max-age=86400`), rejecting path traversal.
- `GET /api/state` and `GET /musz-print/api/state` -> JSON state payload.

HTML templates replace `__BASE__` dynamically with the matched prefix (`'/musz-print'` or `''`) so relative assets work with or without trailing slashes.

## 2. Proxy Gate & Authentication

- Every request (except signed `/dl/<token>/<filename>` downloads when `direct_download_base` is set) requires `X-Mu-Machines-Key` matching `MUSZ_PRINT_PROXY_KEY` (supports comma-separated keys for rotation) in constant time (`hmac.compare_digest`). Missing or invalid keys fail closed with empty HTTP `404` and `Cache-Control: no-store`.
- Operator endpoints require the `HttpOnly; SameSite=Lax` HMAC-SHA256 `musz_admin` cookie minted via `POST /api/admin/login` (PBKDF2-SHA256 PIN verification, 200,000 iterations, rate-limited).
- Placeholder secrets (`REPLACE_WITH_...`) in `config.json` or `MUSZ_PRINT_PROXY_KEY` are rejected at startup.

## 3. Data Model & Enums

### Printer (`printers` table)
- `track`: `"fdm"` | `"sla"`
- `status`: `"free"` | `"printing"` | `"done_clear_bed"` | `"washing"` | `"curing"` | `"maintenance"`
- Default Mineral Series fleet (5 printers):
  1. `01-amber`: `01 · AMBER`, Bambu Lab X2D (`fdm`)
  2. `02-cobalt`: `02 · COBALT`, Bambu Lab X2D (`fdm`)
  3. `03-jade`: `03 · JADE`, Bambu Lab X2D (`fdm`)
  4. `04-ruby`: `04 · RUBY`, Formlabs Form Studio 1 (`sla`)
  5. `05-quartz`: `05 · QUARTZ`, Formlabs Form Studio 1 (`sla`)

### Job (`jobs` table)
- `track`: `"fdm"` | `"sla"`
- `time_bucket`: `"<1h"` | `"1-3h"` | `"3-6h"` | `"overnight"`
- `delivery_mode`: `"upload"` | `"usb"`
- `color_mode`: `"single"` | `"layer_swap"` | `"two_part"`
- `status`: `"queued"` | `"assigned"` | `"printing"` | `"washing"` | `"curing"` | `"ready"` | `"picked_up"` | `"failed"` | `"cancelled"`
- Visibility & triage flags:
  - `public_hidden` (`0` | `1`): hides job, preview, and active printer telemetry/snapshots from unauthenticated visitors while remaining visible to signed-in admins.
  - `non_hardware` (`0` | `1`): routes queued non-hardware items out of the primary FDM/SLA queues into the public Set-Aside section and collapsible Admin triage pools.
- Public `/api/state` never exposes `cancel_token` or raw disk `file_path`.

### Batch (`batches` table — Formlabs SLA plate batching)
- `status`: `"assigned"` | `"printing"` | `"washing"` | `"curing"` | `"ready"` | `"completed"` | `"failed"`

### Station Settings (`settings` table)
```json
{
  "intake_open": true,
  "require_station_code": false,
  "station_code": "4829",
  "announcement": "",
  "daytime_cap_hours": 3
}
```
- Public `/api/state` omits `station_code`; only authenticated `/api/admin/state` returns it.
- When `intake_open` is `false`, `POST /api/jobs`, `POST /api/jobs/upload-part`, and `POST /api/jobs/finish-upload` reject with HTTP `403` before reading upload bodies.

## 4. REST API Endpoints

### Public Endpoints
- `GET /api/health` -> `200 {"ok": true, "service": "musz-print-station", "time": "..."}`
- `GET /api/state` -> live fleet, queues (`active`, `queued_fdm`, `queued_sla`, `non_hardware`, `ready`), batches, open issues, and presets.
- `POST /api/jobs` -> direct multipart or JSON job submission (up to 10 `.stl` files / 30 MB combined, up to 20 copies, optional dual-color `layer_swap` or `two_part`). Rate-limited (6/10 min per IP).
- `POST /api/jobs/upload-part` & `POST /api/jobs/finish-upload` -> resumable chunked upload workflow.
- `GET /api/jobs/<id>/preview` & `GET /api/jobs/<id>/preview.stl` -> 2D PNG and decimated 3D STL previews (`404` when `public_hidden = 1` without admin cookie).
- `GET /api/printers/<id>/snapshot` & `GET /api/printers/<id>/print-preview/<task_id>` -> cached camera stills (`ETag` / `304`) and cloud plate renders.
- `POST /api/jobs/<id>/cancel` -> cancel queued job with submitter `cancel_token`.
- `POST /api/issues` -> report printer issue.

### Admin & Worker Endpoints
- `POST /api/admin/login` / `POST /api/admin/logout` / `GET /api/admin/state`
- `GET /api/admin/history?status=&track=&sort=&q=` -> full searchable archive (`picked_up`, `cancelled`, `failed`).
- `POST /api/admin/jobs/<id>/start`, `POST /api/admin/jobs/<id>/status`, `PATCH /api/admin/jobs/<id>` (`public_hidden`, `non_hardware`).
- `GET /api/admin/jobs/<id>/file`, `/file2`, `/files/<idx>`, `/files.zip`, `/sliced` -> downloads (302 to 5-min HMAC-signed gzipped `/dl/<token>/<filename>` when `direct_download_base` is configured; `?direct=0` forces direct streaming).
- `POST /api/admin/batches`, `POST /api/admin/batches/<id>/stage`, `GET /api/admin/batches/zip`, `GET /api/admin/batches/<id>/zip`.
- `POST /api/admin/printers`, `PATCH /api/admin/printers/<id>` (`confirm_plate_clear`, `extend_minutes`, `material`, `status`, `notes`), `DELETE /api/admin/printers/<id>`.
- `PATCH /api/admin/settings`, `POST /api/admin/issues/<id>/resolve`.
- `POST /api/admin/printers/<id>/snapshot` -> authenticated (`X-Snapshot-Token`) camera still upload.
- `GET /api/admin/slicer/pending`, `GET /api/admin/slicer/jobs/<id>/file`, `/file2`, `/files/<idx>`, `POST /api/admin/slicer/jobs/<id>/result` -> headless slicer worker API (`X-Snapshot-Token`).

## 5. Brand Identity Compliance

- Palette: `#DFFF2F` (acid lime on `#212121` or `#795E4B` only), `#795E4B` (machines brown), `#FAFAED` (off-white paper), `#212121` (ink), `#00B3FA` (wash/cure accent).
- Mineral Series accents: `01 AMBER #F58A00`, `02 COBALT #1B5CE8`, `03 JADE #008F5A`, `04 RUBY #DC1E3C`, `05 QUARTZ #7C3AED`.
- Logos: Official unmodified SVGs from `static/brand/logos/`. Attribution `视觉素材来源：mushenzhen` in footers and printables.
- Typography: Self-hosted `Chakra Petch` (web) and `IBM Plex Sans SC` (printables). Zero external Google Fonts `<link>` dependencies.
