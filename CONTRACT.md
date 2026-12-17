# mushenzhen 3D Print & Formlabs Resin Station — Shared Contract

Default Subpath Prefix: `/musz-print` (also works at root `/` for localhost or standalone domains)
Loopback Bind: `127.0.0.1:5059`
Python Runtime: Python 3.10+ stdlib ONLY (`server.py`, `db.py`, `preflight.py`, `bambu_cloud.py`, `formlabs_cloud.py` require zero third-party pip packages).

## 1. Path Prefix Compatibility (CRITICAL)
The server MUST accept every route BOTH with prefix `/musz-print` AND without prefix `/` (for Cloudflare Tunnel and localhost).
Examples:
- `GET /` and `GET /musz-print` and `GET /musz-print/` -> serves `static/index.html`
- `GET /admin` and `GET /musz-print/admin` and `GET /musz-print/admin/` -> serves `static/admin.html`
- `GET /static/<path>` and `GET /musz-print/static/<path>` -> serves files from `static/` with `Cache-Control: public, max-age=3600` (fonts/SVGs `max-age=86400`), preventing path traversal.
- `GET /api/state` and `GET /musz-print/api/state` -> JSON state payload.

Client JS MUST compute base path cleanly:
```js
const BASE = window.location.pathname.startsWith('/musz-print') ? '/musz-print' : '';
```
All fetch calls use `${BASE}/api/...` and all static asset URLs in HTML use relative `./static/...` or are rewritten cleanly so BOTH `/musz-print/` and `/` work (NOTE: if browser hits `/musz-print` without trailing slash, server MUST `301/302` redirect `/musz-print` -> `/musz-print/` OR serve HTML with relative links prefixed properly! Best practice: redirect exact `/musz-print` (no trailing slash) -> `/musz-print/` with `307`, AND redirect `/musz-print/admin` -> `/musz-print/admin/` or resolve assets via JS/server injection. Even cleaner: server serves `index.html` and `admin.html` replacing `__BASE__` placeholder with `'/musz-print'` if request path starts with `/musz-print`, else `''`! That guarantees zero broken relative paths whether trailing slash is present or not!).

## 2. Data Model & Enums

### Printer (`printers` table)
```json
{
  "id": "fdm-1",
  "name": "FDM-01",
  "model": "FDM Printer #1",
  "track": "fdm",
  "status": "free",
  "material": "PLA Black",
  "active_job_id": null,
  "active_batch_id": null,
  "active_maker": null,
  "started_at": null,
  "ends_at": null,
  "notes": "",
  "sort_order": 1
}
```
- `track`: `"fdm"` | `"sla"`
- `status`: `"free"` | `"printing"` | `"done_clear_bed"` | `"washing"` | `"curing"` | `"maintenance"`
- Default seeded printers (when DB is empty):
  1. `fdm-1`: `FDM-01`, model `FDM Printer #1`, track `fdm`, status `free`, material `PLA Black`
  2. `fdm-2`: `FDM-02`, model `FDM Printer #2`, track `fdm`, status `free`, material `PLA White`
  3. `formlabs-1`: `Formlabs SLA-01`, model `Formlabs SLA`, track `sla`, status `free`, material `Grey V5`

### Job (`jobs` table)
```json
{
  "id": 14,
  "code": "SZ-014",
  "track": "sla",
  "maker_name": "Alex Chen",
  "contact": "@alex_maker",
  "part_name": "Sensor Mount v3",
  "material": "Grey V5",
  "time_bucket": "1-3h",
  "est_minutes": 120,
  "preferred_printer_id": "formlabs-1",
  "delivery_mode": "upload",
  "file_name": "sensor_mount_v3.stl",
  "file_size": 4404019,
  "has_file": true,
  "status": "queued",
  "printer_id": null,
  "batch_id": null,
  "notes": "",
  "created_at": "2026-11-28T12:15:00Z",
  "updated_at": "2026-11-28T12:15:00Z",
  "started_at": null,
  "ends_at": null,
  "completed_at": null
}
```
- `track`: `"fdm"` | `"sla"`
- `time_bucket`: `"<1h"` | `"1-3h"` | `"3-6h"` | `"overnight"`
- `delivery_mode`: `"upload"` | `"usb"`
- `status`:
  - `"queued"`
  - `"printing"`
  - `"washing"` (SLA)
  - `"curing"` (SLA)
  - `"ready"` (Ready for Pickup!)
  - `"picked_up"` (Archived done)
  - `"failed"`
  - `"cancelled"`
- Note: Public `/api/state` MUST NEVER expose `cancel_token` or raw disk `file_path`! Only `POST /api/jobs` returns `{ "job": {...}, "cancel_token": "..." }` once to the submitter so the browser saves it in `localStorage`.

### Batch (`batches` table — for Formlabs SLA plate batching)
```json
{
  "id": 5,
  "code": "BATCH-05",
  "printer_id": "formlabs-1",
  "resin": "Grey V5",
  "status": "printing",
  "job_ids": [14, 16, 19],
  "job_codes": ["SZ-014", "SZ-016", "SZ-019"],
  "started_at": "2026-11-28T12:30:00Z",
  "ends_at": "2026-11-28T16:45:00Z",
  "created_at": "2026-11-28T12:30:00Z"
}
```
- `status`: `"printing"` | `"washing"` | `"curing"` | `"ready"` | `"completed"` | `"failed"`

### Issue / Failure Flag (`issues` table)
```json
{
  "id": 1,
  "printer_id": "fdm-1",
  "job_code": "SZ-012",
  "reporter": "Maya",
  "reason": "Spaghetti / detached from bed",
  "resolved": false,
  "created_at": "2026-11-28T12:20:00Z"
}
```

### Station Settings (`settings` table)
```json
{
  "intake_open": true,
  "require_station_code": true,
  "station_code": "4829",
  "announcement": "",
  "daytime_cap_hours": 3
}
```
- Public `/api/state` includes `settings.intake_open`, `settings.require_station_code`, `settings.announcement`, `settings.daytime_cap_hours`, `server_time` (ISO UTC), and `resins` preset list `["Grey V5", "Tough 2000", "Clear", "Draft", "Any"]` + `filaments` preset list `["PLA Any", "PLA Black", "PLA White", "PETG", "TPU"]`.
- Public `/api/state` MUST NOT leak `station_code`! Only authenticated `/api/admin/state` returns `station_code`.

## 3. REST API Endpoints

### Public Endpoints
- `GET /api/health` -> `200 {"ok": true, "service": "musz-print-station", "time": "..."}`
- `GET /api/state` -> `200 { "server_time": "...", "settings": {...}, "printers": [...], "jobs": { "active": [...], "queued_fdm": [...], "queued_sla": [...], "ready": [...] }, "batches": [...], "open_issues": [...], "presets": { "resins": [...], "filaments": [...] } }`
- `POST /api/jobs` (JSON body OR `multipart/form-data` with optional `file` field ≤ 30 MB, allowed extensions `.stl`, `.3mf`, `.obj`, `.form`, `.gcode`, `.zip`):
  - Fields: `track`, `maker_name`, `contact`, `part_name`, `material`, `time_bucket`, `preferred_printer_id` (optional), `delivery_mode` (`"upload"` | `"usb"`), `notes` (optional), `station_code` (required when `require_station_code` is true), `resin_rules_ok` (must be true when `track == "sla"`).
  - Rate limit: max 6 submissions per IP per 10 minutes (`429`).
  - Returns `201 { "job": {...}, "cancel_token": "..." }`.
- `POST /api/jobs/<id>/cancel` — JSON `{ "cancel_token": "..." }` -> cancels only if status is `"queued"` -> `200 { "job": {...} }`.
- `POST /api/issues` — JSON `{ "printer_id": "...", "reporter": "...", "reason": "...", "station_code": "..." }` -> creates an issue flag (`201 { "issue": {...} }`).

### Admin Auth Endpoints
- `POST /api/admin/login` — JSON `{ "pin": "..." }` -> verifies salted PBKDF2-SHA256 hash from config, sets `HttpOnly; SameSite=Lax; Path=/` HMAC-signed cookie `musz_admin` (24h expiry), returns `200 { "ok": true }`. Rate-limited (10 failed attempts / 10 min -> 429).
- `POST /api/admin/logout` -> clears cookie -> `200 { "ok": true }`.
- `GET /api/admin/state` -> requires admin cookie (`401` if missing/invalid). Returns full state INCLUDING `station_code`, recent `picked_up`/`failed` history (last 30), and all unresolved `issues`.

### Admin Action Endpoints (all require valid `musz_admin` cookie)
- `POST /api/admin/jobs/<id>/start` accepts `printer_id` and `est_minutes`. Confirm that the Bambu build plate is clear before assignment. A Bambu FDM job reports `assigned` until the printer reports that the matching job has started. Keep the ticket code at the start of the Bambu Studio job name. `started_at` and `ends_at` stay empty during assignment. Other printers use manual status tracking.
- `GET /api/admin/jobs/<id>/cloud-plate?printer_id=<id>` checks the assigned Bambu printer, sliced plate, and current AMS slots. It returns the plate type and revision for the operator to confirm.
- `POST /api/admin/jobs/<id>/cloud-start` accepts `printer_id`, `revision`, and `plate_clear: true`. It submits the confirmed slice through the signed-in Bambu driver. The dashboard waits for printer telemetry before showing the job as printing.
- `POST /api/admin/jobs/<id>/cloud-release` accepts `printer_id` and `vendor_checked: true`. Use this after you check for pending jobs in Bambu Studio. The printer must report that it is idle.
- `POST /api/admin/jobs/<id>/status` — JSON `{ "status": "washing"|"curing"|"ready"|"picked_up"|"failed"|"queued"|"cancelled", "est_minutes": optional, "clear_printer": true }` -> updates job (and frees printer if moving to `ready`/`failed`/`cancelled`/`queued` unless printer moved to `done_clear_bed`).
- `GET /api/admin/jobs/<id>/file` -> downloads uploaded 3D file with safe `Content-Disposition: attachment; filename="..."`.
- `POST /api/admin/batches` accepts `printer_id`, `resin`, `job_ids`, and `est_minutes`. It reserves the SLA printer and jobs as `assigned` with empty start and end times.
- `POST /api/admin/batches/<id>/stage` updates the batch, jobs, and printer together. After starting the print in PreForm, send `{"status":"printing"}` to start the estimate. Before confirmation, `{"status":"queued"}` releases the printer and returns the jobs to the queue. After confirmation, use `washing`, `curing`, `ready`, `completed`, or `failed`. Optionally send `est_minutes` for a timed stage or `free_printer: true` to release the printer during washing or curing.
- `GET /api/admin/batches/zip?job_ids=14,16,19` (and `GET /api/admin/batches/<id>/zip`) -> streams an in-memory `.zip` containing all uploaded files renamed cleanly as `<SZ-014>_<maker>_<orig_filename>`!
- `POST /api/admin/printers` — JSON `{ "id": optional, "name": "...", "model": "...", "track": "fdm"|"sla", "material": "..." }` -> adds a printer live.
- `PATCH /api/admin/printers/<id>` — JSON `{ "name"?, "model"?, "status"?, "material"?, "extend_minutes"?, "notes"? }` -> updates printer live (`extend_minutes` adds minutes to `ends_at` on printer + active job/batch).
- `PATCH /api/admin/printers/<id>` also accepts `{"confirm_plate_clear": true}` for an idle Bambu FDM printer. This records `plate_cleared_at` for the next assignment.
- `DELETE /api/admin/printers/<id>` -> deletes printer (refuses `409` if currently printing).
- `PATCH /api/admin/settings` — JSON `{ "intake_open"?, "require_station_code"?, "station_code"?, "announcement"?, "daytime_cap_hours"? }` -> updates settings live.
- `POST /api/admin/issues/<id>/resolve` -> marks issue resolved.

## 4. Official Brand Compliance (Vee's `muShenzhen-Brand-Portal`)
- Palette (`colors.json`):
  - `brand-green`: `#DFFF2F` (on `#212121` or `#795E4B` ONLY; NEVER green text on white!)
  - `machines-brown`: `#795E4B`
  - `shared-offwhite`: `#FAFAED`
  - `ink`: `#212121`
  - `logo-black`: `#000000`, `white`: `#FFFFFF`
  - Optional secondary wash/cure accent if needed: `life-blue` `#00B3FA` (with `#212121` ink, high contrast)
- Logos: Official SVG files from `static/brand/logos/` (`mushenzhen-simple-white.svg`, `garage-simple-white.svg`, `machines-full-white.svg`, `mushenzhen-full-white.svg`). NEVER retype brand name as logo! Respect clear space & min widths (`≥ 160 px` simple, `≥ 200 px` full).
- Copy naming: Always lowercase `mushenzhen` and slogan `a city for makers`. Never `muShenzhen`, `Mushenzhen`, or `muSZ` in official brand copy.
- Attribution: Include `视觉素材来源：mushenzhen` in app footer and A4 poster footer.
- Fonts: Self-hosted `ChakraPetch-*.ttf` (`font-display: swap`) for English headings, queue codes & timers; system CJK (`PingFang SC`, `Noto Sans CJK SC`, sans-serif) in web app so mobile avoids downloading 7.6 MB CJK fonts over Funnel; local `IBMPlexSansSC-Medium.woff2` / `SemiBold.woff2` used when rendering the printable PDFs!
- Zero Google Fonts `<link>` anywhere. Zero em-dashes in UI copy.
