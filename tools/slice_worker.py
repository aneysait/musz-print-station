#!/usr/bin/env python3
"""
Headless 3D slicer worker for mushenzhen 3D Print Station (System 2).

Runs on a headless Linux x86_64 host (Ubuntu 22.04+) using pure Python 3 stdlib (zero pip deps)
and BambuStudio CLI (with PrusaSlicer CLI fallback) to:
  1. Poll GET /api/admin/slicer/pending for unsliced queued FDM jobs
  2. Download each job's .stl / .3mf (<= 30 MB) into an isolated temp directory
  3. Slice with native Bambu Lab X2D 0.4mm nozzle + calibrated 0.20mm profile
     (2 walls, 15% gyroid infill, auto-orient, auto-arrange, auto tree supports)
  4. Sanitize and enrich the exported .3mf (valid XML + Metadata/plate_1.png)
  5. Render a clean isometric shaded PNG preview when running headless without GPU/X11
  6. Upload sliced .3mf + preview PNG + exact metrics (minutes, grams, layers)
     via multipart/form-data to POST /api/admin/slicer/jobs/<id>/result

Strictly read-only toward physical printers: NEVER connects to any printer.
NEVER prints or logs proxy keys, snapshot tokens, PINs, or cloud credentials.
"""
from __future__ import annotations

import argparse
import binascii
import json
import logging
import math
import os
import re
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape as _xml_escape
import zipfile
import zlib
from pathlib import Path
from typing import Any

DEFAULT_STATION_URL = os.environ.get("MUSZ_STATION_URL", "https://print.example.com/musz-print")
DEFAULT_SLICER_ROOT = Path.home() / "musz_print_station" / "slicer" / "bin" / "squashfs-root"
DEFAULT_PROFILES_DIR = Path.home() / "musz_print_station" / "slicer" / "profiles"

DEFAULT_PRINTER_MODEL = "Bambu Lab X2D"
DEFAULT_MACHINE_PRESET = "Bambu Lab X2D 0.4 nozzle"
DEFAULT_PROCESS_PRESET = "0.20mm Standard @BBL X2D"
DEFAULT_DAYTIME_CAP_MINUTES = 180

MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_MULTIPART_BYTES = 29 * 1024 * 1024
MAX_PREVIEW_BYTES = 2 * 1024 * 1024
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"

ALLOWED_INPUT_EXTS = frozenset({".stl", ".3mf", ".obj", ".step", ".stp"})

PROCESS_OVERRIDES: dict[str, Any] = {
    "layer_height": "0.2",
    "initial_layer_print_height": "0.2",
    "wall_loops": "2",
    "sparse_infill_density": "15%",
    "sparse_infill_pattern": "gyroid",
    "enable_support": "1",
    "support_type": "tree(auto)",
    "support_threshold_angle": "30",
    "support_on_build_plate_only": "0",
}

# Material keyword -> (canonical_filament_type, BambuStudio X2D 0.4 nozzle preset name)
FILAMENT_PRESET_MAP: tuple[tuple[str, str, str], ...] = (
    ("petg-cf", "PETG-CF", "Bambu PETG-CF @BBL X2D 0.4 nozzle"),
    ("petg cf", "PETG-CF", "Bambu PETG-CF @BBL X2D 0.4 nozzle"),
    ("petg", "PETG", "Bambu PETG HF @BBL X2D 0.4 nozzle"),
    ("abs-gf", "ABS-GF", "Bambu ABS-GF @BBL X2D 0.4 nozzle"),
    ("abs", "ABS", "Bambu ABS @BBL X2D 0.4 nozzle"),
    ("asa-cf", "ASA-CF", "Bambu ASA-CF @BBL X2D 0.4 nozzle"),
    ("asa", "ASA", "Bambu ASA @BBL X2D 0.4 nozzle"),
    ("tpu", "TPU", "Bambu TPU 95A HF @BBL X2D 0.4 nozzle"),
    ("pla-cf", "PLA-CF", "Bambu PLA-CF @BBL X2D 0.4 nozzle"),
    ("pla cf", "PLA-CF", "Bambu PLA-CF @BBL X2D 0.4 nozzle"),
    ("pla matte", "PLA", "Bambu PLA Matte @BBL X2D 0.4 nozzle"),
    ("pla silk", "PLA", "Bambu PLA Silk+ @BBL X2D 0.4 nozzle"),
    ("pla", "PLA", "Bambu PLA Basic @BBL X2D 0.4 nozzle"),
)

MATERIAL_RGB_HINTS: tuple[tuple[str, tuple[int, int, int]], ...] = (
    ("green", (46, 184, 102)),
    ("jade", (38, 178, 126)),
    ("blue", (66, 138, 224)),
    ("cobalt", (54, 118, 218)),
    ("purple", (152, 92, 222)),
    ("violet", (142, 86, 216)),
    ("yellow", (228, 186, 48)),
    ("amber", (232, 152, 42)),
    ("orange", (234, 122, 48)),
    ("red", (214, 72, 72)),
    ("ruby", (204, 62, 78)),
    ("black", (84, 92, 104)),
    ("white", (226, 232, 240)),
    ("grey", (148, 156, 168)),
    ("gray", (148, 156, 168)),
    ("silver", (174, 184, 196)),
)

LOG = logging.getLogger("musz-slice-worker")


# ---------------------------------------------------------------------------
# Secret sanitization helpers
# ---------------------------------------------------------------------------

def redact_secrets(text: str, secrets_to_hide: tuple[str, ...]) -> str:
    """Ensure secret tokens never leak into logs or error strings."""
    cleaned = text
    for sec in secrets_to_hide:
        if sec and len(sec) >= 4:
            cleaned = cleaned.replace(sec, "[REDACTED]")
    return cleaned


# ---------------------------------------------------------------------------
# BambuStudio profile flattening & material selection
# ---------------------------------------------------------------------------

def resolve_material_preset(material: str | None) -> tuple[str, str]:
    """Map a job's material text to (canonical_type, Bambu X2D 0.4 filament preset)."""
    low = (material or "").strip().lower()
    for needle, ftype, preset in FILAMENT_PRESET_MAP:
        if needle in low:
            return ftype, preset
    return "PLA", "Bambu PLA Basic @BBL X2D 0.4 nozzle"


def pick_material_rgb(material: str | None) -> tuple[int, int, int]:
    """Select an aesthetic filament base RGB tint for preview renders."""
    low = (material or "").strip().lower()
    for needle, rgb in MATERIAL_RGB_HINTS:
        if needle in low:
            return rgb
    return (52, 188, 168)  # clean teal default


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    """Format an (R, G, B) tuple as `#RRGGBB`."""
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def split_primary_secondary_material(
    material: str | None,
    secondary_material: str | None = None,
) -> tuple[str, str]:
    """Split combined `'Primary + Secondary'` material strings cleanly."""
    sec = (secondary_material or "").strip()
    raw = (material or "").strip()
    if sec:
        primary = raw.split("+", 1)[0].strip() if "+" in raw else raw
        return (primary or "PLA"), sec
    if "+" in raw:
        p1, p2 = raw.split("+", 1)
        return (p1.strip() or "PLA"), p2.strip()
    return (raw or "PLA"), ""


def flatten_bbl_profile(
    bbl_dir: Path,
    subdir: str,
    preset_name: str,
    *,
    extra_overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Recursively flatten a BambuStudio profile JSON inheritance chain.

    Also merges sibling `<preset_name> template *.json` G-code template files
    for machine presets (critical for Bambu Lab X2D start/end/layer G-codes).
    """
    chain: list[dict[str, Any]] = []
    cur_name: str | None = preset_name
    seen: set[str] = set()
    profile_dir = bbl_dir / subdir

    while cur_name and cur_name not in seen:
        seen.add(cur_name)
        fname = cur_name if cur_name.endswith(".json") else f"{cur_name}.json"
        fpath = profile_dir / fname
        if not fpath.is_file():
            raise FileNotFoundError(f"Missing BambuStudio profile: {fpath}")
        data = json.loads(fpath.read_text(encoding="utf-8"))
        chain.append(data)
        inh = data.get("inherits")
        cur_name = str(inh).strip() if inh else None

    merged: dict[str, Any] = {}
    for layer in reversed(chain):
        merged.update(layer)

    if subdir == "machine":
        stem = preset_name[:-5] if preset_name.endswith(".json") else preset_name
        for tmpl_path in sorted(profile_dir.glob(f"{stem} template *.json")):
            tmpl_data = json.loads(tmpl_path.read_text(encoding="utf-8"))
            for key, val in tmpl_data.items():
                if key.endswith("_gcode") and isinstance(val, str) and val:
                    merged[key] = val

    merged.pop("inherits", None)
    if isinstance(merged.get("printable_area"), list):
        merged["printable_area"] = [str(pt).strip() for pt in merged["printable_area"]]

    if extra_overrides:
        merged.update(extra_overrides)
    return merged


def _slug_filename(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")
    return f"{slug}.json"


def prepare_x2d_profiles(slicer_root: Path, profiles_dir: Path) -> dict[str, Path]:
    """
    Generate and cache flattened Bambu Lab X2D machine, process, and filament JSONs.

    If `slicer_root/resources/profiles/BBL` is absent but `profiles_dir` already
    holds pre-generated flattened profiles, reuses those directly.
    """
    bbl_dir = slicer_root / "resources" / "profiles" / "BBL"
    if not bbl_dir.is_dir():
        cached_machine = profiles_dir / "machine_x2d_04.json"
        cached_process = profiles_dir / "process_x2d_020_standard.json"
        if cached_machine.is_file() and cached_process.is_file():
            paths: dict[str, Path] = {"machine": cached_machine, "process": cached_process}
            for _, _, preset_name in FILAMENT_PRESET_MAP:
                cand = profiles_dir / f"filament_{_slug_filename(preset_name)}"
                if cand.is_file():
                    paths[preset_name] = cand
            if len(paths) >= 3:
                return paths
        raise FileNotFoundError(f"BambuStudio BBL profiles directory not found: {bbl_dir}")

    profiles_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}

    def _write_atomic(dest: Path, payload: dict[str, Any]) -> None:
        tmp = dest.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        os.replace(tmp, dest)

    machine_data = flatten_bbl_profile(bbl_dir, "machine", DEFAULT_MACHINE_PRESET)
    machine_path = profiles_dir / "machine_x2d_04.json"
    _write_atomic(machine_path, machine_data)
    paths["machine"] = machine_path

    process_data = flatten_bbl_profile(
        bbl_dir,
        "process",
        DEFAULT_PROCESS_PRESET,
        extra_overrides=PROCESS_OVERRIDES,
    )
    process_path = profiles_dir / "process_x2d_020_standard.json"
    _write_atomic(process_path, process_data)
    paths["process"] = process_path

    seen_presets: set[str] = set()
    for _, _, preset_name in FILAMENT_PRESET_MAP:
        if preset_name in seen_presets:
            continue
        seen_presets.add(preset_name)
        src = bbl_dir / "filament" / f"{preset_name}.json"
        if not src.is_file():
            continue
        fila_data = flatten_bbl_profile(bbl_dir, "filament", preset_name)
        fila_path = profiles_dir / f"filament_{_slug_filename(preset_name)}"
        _write_atomic(fila_path, fila_data)
        paths[preset_name] = fila_path

    return paths


def detect_slicer_version(slicer_bin: Path, timeout: int = 15) -> str:
    """Query `--help` or `--version` to return a clean slicer_name string."""
    try:
        proc = subprocess.run(
            [str(slicer_bin), "--help"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=timeout,
            check=False,
        )
        out = (proc.stdout + b"\n" + proc.stderr).decode("utf-8", errors="replace")
        for line in out.splitlines()[:10]:
            m = re.search(r"(BambuStudio|OrcaSlicer|PrusaSlicer)[\s\-_v]*([0-9]+(?:\.[0-9]+)+)", line, re.IGNORECASE)
            if m:
                return f"{m.group(1)} {m.group(2)}"
    except Exception:
        pass
    return "BambuStudio"


# ---------------------------------------------------------------------------
# Pure-stdlib 3D mesh loader & isometric shaded PNG preview renderer
# ---------------------------------------------------------------------------

Triangle = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]

_BIN_STL_TRI_STRUCT = struct.Struct("<12x9f2x")
_MAX_DECIMATE_STL_TRIS = 2_000_000


def _detect_binary_stl_tri_count(raw: bytes) -> int | None:
    """Return binary STL triangle count if raw bytes represent a binary STL, else None."""
    raw_len = len(raw)
    if raw_len < 84:
        return None
    tri_count = struct.unpack_from("<I", raw, 80)[0]
    if 0 < tri_count <= _MAX_DECIMATE_STL_TRIS and 84 + tri_count * 50 == raw_len:
        return tri_count
    if (
        0 < tri_count <= _MAX_DECIMATE_STL_TRIS
        and 84 + tri_count * 50 <= raw_len
        and b"\x00" in raw[:80]
    ):
        return tri_count
    return None


def _estimate_initial_cell_size(
    sample_tris: list[tuple[float, float, float, float, float, float, float, float, float]],
    total_tris: int,
    max_tris: int,
    span: float,
) -> float:
    """Pick a conservative initial isotropic grid cell size from sampled edge lengths & area."""
    if total_tris <= 0 or max_tris <= 0 or span <= 1e-9:
        return max(span / 64.0, 1e-6)
    edge_samples: list[float] = []
    area_sum = 0.0
    n_samp = 0
    sqrt = math.sqrt
    for x0, y0, z0, x1, y1, z1, x2, y2, z2 in sample_tris:
        e1x, e1y, e1z = x1 - x0, y1 - y0, z1 - z0
        e2x, e2y, e2z = x2 - x0, y2 - y0, z2 - z0
        e3x, e3y, e3z = x2 - x1, y2 - y1, z2 - z1
        d1 = e1x * e1x + e1y * e1y + e1z * e1z
        d2 = e2x * e2x + e2y * e2y + e2z * e2z
        d3 = e3x * e3x + e3y * e3y + e3z * e3z
        m = d1 if d1 < d2 else d2
        if d3 < m:
            m = d3
        if m > 0.0:
            edge_samples.append(sqrt(m))
        cx = e1y * e2z - e1z * e2y
        cy = e1z * e2x - e1x * e2z
        cz = e1x * e2y - e1y * e2x
        area_sum += 0.5 * sqrt(cx * cx + cy * cy + cz * cz)
        n_samp += 1

    est_area = area_sum * (total_tris / max(1, n_samp))
    s_area = sqrt(max(1e-12, 1.8 * est_area / max(1, max_tris)))
    if edge_samples:
        edge_samples.sort()
        keep_frac = min(0.95, max(0.01, max_tris / total_tris))
        q_idx = min(len(edge_samples) - 1, max(0, int((1.0 - keep_frac) * len(edge_samples))))
        s_edge = edge_samples[q_idx] * 1.15
        cell = min(s_area, s_edge) if s_edge > 0.0 else s_area
    else:
        cell = s_area
    return max(span / 65535.0, min(span / 8.0, cell))


def _recluster_indexed_mesh(
    sx: list[float],
    sy: list[float],
    sz: list[float],
    cnt: list[int],
    faces: list[tuple[int, int, int]],
    min_x: float,
    min_y: float,
    min_z: float,
    cell_size: float,
) -> tuple[list[float], list[float], list[float], list[int], list[tuple[int, int, int]]]:
    """Coarsen an already-clustered indexed mesh with weight-preserving centroids."""
    inv = 1.0 / cell_size
    _int = int
    cells: dict[int, int] = {}
    old_to_new = [0] * len(sx)
    nsx: list[float] = []
    nsy: list[float] = []
    nsz: list[float] = []
    ncnt: list[int] = []
    next_cid = 0
    for i in range(len(sx)):
        w = cnt[i]
        inv_w = 1.0 / w
        ix = _int((sx[i] * inv_w - min_x) * inv)
        iy = _int((sy[i] * inv_w - min_y) * inv)
        iz = _int((sz[i] * inv_w - min_z) * inv)
        if ix < 0:
            ix = 0
        if iy < 0:
            iy = 0
        if iz < 0:
            iz = 0
        k = (ix << 40) | (iy << 20) | iz
        cid = cells.get(k)
        if cid is None:
            cid = next_cid
            cells[k] = cid
            next_cid += 1
            nsx.append(sx[i])
            nsy.append(sy[i])
            nsz.append(sz[i])
            ncnt.append(w)
        else:
            nsx[cid] += sx[i]
            nsy[cid] += sy[i]
            nsz[cid] += sz[i]
            ncnt[cid] += w
        old_to_new[i] = cid

    use_int_fk = next_cid < 4_194_304
    seen: set[Any] = set()
    nfaces: list[tuple[int, int, int]] = []
    for a, b, c in faces:
        c0 = old_to_new[a]
        c1 = old_to_new[b]
        if c0 == c1:
            continue
        c2 = old_to_new[c]
        if c0 == c2 or c1 == c2:
            continue
        if c1 < c0 and c1 < c2:
            fk = ((c1 << 44) | (c2 << 22) | c0) if use_int_fk else (c1, c2, c0)
        elif c2 < c0 and c2 < c1:
            fk = ((c2 << 44) | (c0 << 22) | c1) if use_int_fk else (c2, c0, c1)
        else:
            fk = ((c0 << 44) | (c1 << 22) | c2) if use_int_fk else (c0, c1, c2)
        if fk not in seen:
            seen.add(fk)
            nfaces.append((c0, c1, c2))
    return nsx, nsy, nsz, ncnt, nfaces


def _cluster_binary_stl_mesh(
    raw: bytes,
    n_tris: int,
    max_tris: int,
) -> tuple[list[float], list[float], list[float], list[tuple[int, int, int]]]:
    """
    Pure-stdlib Rossignac-Borrel vertex-grid clustering directly on a binary STL.
    Preserves a connected, hole-free solid mesh and outward triangle winding.
    """
    mv = memoryview(raw)[84 : 84 + n_tris * 50]
    iter_unpack = _BIN_STL_TRI_STRUCT.iter_unpack
    unpack_from = _BIN_STL_TRI_STRUCT.unpack_from
    isfinite = math.isfinite

    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    valid_count = 0
    for x0, y0, z0, x1, y1, z1, x2, y2, z2 in iter_unpack(mv):
        if not (
            isfinite(x0) and isfinite(y0) and isfinite(z0)
            and isfinite(x1) and isfinite(y1) and isfinite(z1)
            and isfinite(x2) and isfinite(y2) and isfinite(z2)
        ):
            continue
        if x0 < min_x: min_x = x0
        if x1 < min_x: min_x = x1
        if x2 < min_x: min_x = x2
        if x0 > max_x: max_x = x0
        if x1 > max_x: max_x = x1
        if x2 > max_x: max_x = x2
        if y0 < min_y: min_y = y0
        if y1 < min_y: min_y = y1
        if y2 < min_y: min_y = y2
        if y0 > max_y: max_y = y0
        if y1 > max_y: max_y = y1
        if y2 > max_y: max_y = y2
        if z0 < min_z: min_z = z0
        if z1 < min_z: min_z = z1
        if z2 < min_z: min_z = z2
        if z0 > max_z: max_z = z0
        if z1 > max_z: max_z = z1
        if z2 > max_z: max_z = z2
        valid_count += 1

    if valid_count == 0:
        return [], [], [], []
    span = max(max_x - min_x, max_y - min_y, max_z - min_z)
    if not isfinite(span) or span <= 1e-9:
        return [], [], [], []

    sample_step = max(1, n_tris // 2048)
    samples: list[tuple[float, float, float, float, float, float, float, float, float]] = []
    for i in range(0, n_tris, sample_step):
        tup = unpack_from(mv, i * 50)
        if all(isfinite(v) for v in tup):
            samples.append(tup)

    cell = _estimate_initial_cell_size(samples, valid_count, max_tris, span)

    def _pass_raw(cell_size: float) -> tuple[list[float], list[float], list[float], list[int], list[tuple[int, int, int]]]:
        inv = 1.0 / cell_size
        mx, my, mz = min_x, min_y, min_z
        _int = int
        cells: dict[int, int] = {}
        c_sx: list[float] = []
        c_sy: list[float] = []
        c_sz: list[float] = []
        c_cnt: list[int] = []
        next_cid = 0
        seen: set[Any] = set()
        faces: list[tuple[int, int, int]] = []
        for x0, y0, z0, x1, y1, z1, x2, y2, z2 in iter_unpack(mv):
            if not (
                isfinite(x0) and isfinite(y0) and isfinite(z0)
                and isfinite(x1) and isfinite(y1) and isfinite(z1)
                and isfinite(x2) and isfinite(y2) and isfinite(z2)
            ):
                continue
            k0 = (_int((x0 - mx) * inv) << 40) | (_int((y0 - my) * inv) << 20) | _int((z0 - mz) * inv)
            k1 = (_int((x1 - mx) * inv) << 40) | (_int((y1 - my) * inv) << 20) | _int((z1 - mz) * inv)
            k2 = (_int((x2 - mx) * inv) << 40) | (_int((y2 - my) * inv) << 20) | _int((z2 - mz) * inv)

            c0 = cells.get(k0)
            if c0 is None:
                c0 = next_cid
                cells[k0] = c0
                next_cid += 1
                c_sx.append(x0); c_sy.append(y0); c_sz.append(z0); c_cnt.append(1)
            else:
                c_sx[c0] += x0; c_sy[c0] += y0; c_sz[c0] += z0; c_cnt[c0] += 1

            c1 = cells.get(k1)
            if c1 is None:
                c1 = next_cid
                cells[k1] = c1
                next_cid += 1
                c_sx.append(x1); c_sy.append(y1); c_sz.append(z1); c_cnt.append(1)
            else:
                c_sx[c1] += x1; c_sy[c1] += y1; c_sz[c1] += z1; c_cnt[c1] += 1

            c2 = cells.get(k2)
            if c2 is None:
                c2 = next_cid
                cells[k2] = c2
                next_cid += 1
                c_sx.append(x2); c_sy.append(y2); c_sz.append(z2); c_cnt.append(1)
            else:
                c_sx[c2] += x2; c_sy[c2] += y2; c_sz[c2] += z2; c_cnt[c2] += 1

            if c0 == c1 or c1 == c2 or c0 == c2:
                continue
            if c0 < 4_194_304 and c1 < 4_194_304 and c2 < 4_194_304:
                if c1 < c0 and c1 < c2:
                    fk: Any = (c1 << 44) | (c2 << 22) | c0
                elif c2 < c0 and c2 < c1:
                    fk = (c2 << 44) | (c0 << 22) | c1
                else:
                    fk = (c0 << 44) | (c1 << 22) | c2
            else:
                if c1 < c0 and c1 < c2:
                    fk = (c1, c2, c0)
                elif c2 < c0 and c2 < c1:
                    fk = (c2, c0, c1)
                else:
                    fk = (c0, c1, c2)
            if fk not in seen:
                seen.add(fk)
                faces.append((c0, c1, c2))
        return c_sx, c_sy, c_sz, c_cnt, faces

    def _trim_down(
        sx: list[float], sy: list[float], sz: list[float], cnt: list[int],
        faces: list[tuple[int, int, int]], cur_cell: float,
    ) -> tuple[list[float], list[float], list[float], list[int], list[tuple[int, int, int]]]:
        c_cur = cur_cell
        for _ in range(6):
            if len(faces) <= max_tris:
                break
            c_cur = min(span * 0.5, c_cur * max(1.15, math.sqrt(len(faces) / (0.88 * max_tris))))
            sx, sy, sz, cnt, faces = _recluster_indexed_mesh(
                sx, sy, sz, cnt, faces, min_x, min_y, min_z, c_cur
            )
        return sx, sy, sz, cnt, faces

    sx, sy, sz, cnt, faces = _pass_raw(cell)
    if len(faces) > max_tris:
        sx, sy, sz, cnt, faces = _trim_down(sx, sy, sz, cnt, faces, cell)
    elif len(faces) < int(0.35 * max_tris) and valid_count > max_tris:
        cell2 = max(
            span / 65535.0,
            cell * math.sqrt(max(1, len(faces)) / (0.78 * max_tris)),
        )
        if cell2 < cell * 0.85:
            sx2, sy2, sz2, cnt2, faces2 = _pass_raw(cell2)
            if len(faces2) > max_tris:
                sx2, sy2, sz2, cnt2, faces2 = _trim_down(sx2, sy2, sz2, cnt2, faces2, cell2)
            if len(faces) < len(faces2) <= max_tris:
                sx, sy, sz, cnt, faces = sx2, sy2, sz2, cnt2, faces2

    n_v = len(sx)
    vx = [sx[i] / cnt[i] for i in range(n_v)]
    vy = [sy[i] / cnt[i] for i in range(n_v)]
    vz = [sz[i] / cnt[i] for i in range(n_v)]
    return vx, vy, vz, faces


def _cluster_triangle_list(
    tris: list[Triangle],
    max_tris: int,
) -> tuple[list[float], list[float], list[float], list[tuple[int, int, int]]]:
    """Pure-stdlib Rossignac-Borrel vertex-grid clustering on a list of Triangles."""
    n_tris = len(tris)
    if n_tris == 0:
        return [], [], [], []
    isfinite = math.isfinite
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    valid: list[tuple[float, float, float, float, float, float, float, float, float]] = []
    for a, b, c in tris:
        x0, y0, z0 = a
        x1, y1, z1 = b
        x2, y2, z2 = c
        if not (
            isfinite(x0) and isfinite(y0) and isfinite(z0)
            and isfinite(x1) and isfinite(y1) and isfinite(z1)
            and isfinite(x2) and isfinite(y2) and isfinite(z2)
        ):
            continue
        if x0 < min_x: min_x = x0
        if x1 < min_x: min_x = x1
        if x2 < min_x: min_x = x2
        if x0 > max_x: max_x = x0
        if x1 > max_x: max_x = x1
        if x2 > max_x: max_x = x2
        if y0 < min_y: min_y = y0
        if y1 < min_y: min_y = y1
        if y2 < min_y: min_y = y2
        if y0 > max_y: max_y = y0
        if y1 > max_y: max_y = y1
        if y2 > max_y: max_y = y2
        if z0 < min_z: min_z = z0
        if z1 < min_z: min_z = z1
        if z2 < min_z: min_z = z2
        if z0 > max_z: max_z = z0
        if z1 > max_z: max_z = z1
        if z2 > max_z: max_z = z2
        valid.append((x0, y0, z0, x1, y1, z1, x2, y2, z2))

    valid_count = len(valid)
    if valid_count == 0:
        return [], [], [], []
    span = max(max_x - min_x, max_y - min_y, max_z - min_z)
    if not isfinite(span) or span <= 1e-9:
        return [], [], [], []

    sample_step = max(1, valid_count // 2048)
    samples = [valid[i] for i in range(0, valid_count, sample_step)]
    cell = _estimate_initial_cell_size(samples, valid_count, max_tris, span)

    def _pass_list(cell_size: float) -> tuple[list[float], list[float], list[float], list[int], list[tuple[int, int, int]]]:
        inv = 1.0 / cell_size
        mx, my, mz = min_x, min_y, min_z
        _int = int
        cells: dict[int, int] = {}
        c_sx: list[float] = []
        c_sy: list[float] = []
        c_sz: list[float] = []
        c_cnt: list[int] = []
        next_cid = 0
        seen: set[Any] = set()
        faces: list[tuple[int, int, int]] = []
        for x0, y0, z0, x1, y1, z1, x2, y2, z2 in valid:
            k0 = (_int((x0 - mx) * inv) << 40) | (_int((y0 - my) * inv) << 20) | _int((z0 - mz) * inv)
            k1 = (_int((x1 - mx) * inv) << 40) | (_int((y1 - my) * inv) << 20) | _int((z1 - mz) * inv)
            k2 = (_int((x2 - mx) * inv) << 40) | (_int((y2 - my) * inv) << 20) | _int((z2 - mz) * inv)

            c0 = cells.get(k0)
            if c0 is None:
                c0 = next_cid; cells[k0] = c0; next_cid += 1
                c_sx.append(x0); c_sy.append(y0); c_sz.append(z0); c_cnt.append(1)
            else:
                c_sx[c0] += x0; c_sy[c0] += y0; c_sz[c0] += z0; c_cnt[c0] += 1

            c1 = cells.get(k1)
            if c1 is None:
                c1 = next_cid; cells[k1] = c1; next_cid += 1
                c_sx.append(x1); c_sy.append(y1); c_sz.append(z1); c_cnt.append(1)
            else:
                c_sx[c1] += x1; c_sy[c1] += y1; c_sz[c1] += z1; c_cnt[c1] += 1

            c2 = cells.get(k2)
            if c2 is None:
                c2 = next_cid; cells[k2] = c2; next_cid += 1
                c_sx.append(x2); c_sy.append(y2); c_sz.append(z2); c_cnt.append(1)
            else:
                c_sx[c2] += x2; c_sy[c2] += y2; c_sz[c2] += z2; c_cnt[c2] += 1

            if c0 == c1 or c1 == c2 or c0 == c2:
                continue
            if c0 < 4_194_304 and c1 < 4_194_304 and c2 < 4_194_304:
                if c1 < c0 and c1 < c2:
                    fk: Any = (c1 << 44) | (c2 << 22) | c0
                elif c2 < c0 and c2 < c1:
                    fk = (c2 << 44) | (c0 << 22) | c1
                else:
                    fk = (c0 << 44) | (c1 << 22) | c2
            else:
                if c1 < c0 and c1 < c2:
                    fk = (c1, c2, c0)
                elif c2 < c0 and c2 < c1:
                    fk = (c2, c0, c1)
                else:
                    fk = (c0, c1, c2)
            if fk not in seen:
                seen.add(fk)
                faces.append((c0, c1, c2))
        return c_sx, c_sy, c_sz, c_cnt, faces

    def _trim_down(
        sx: list[float], sy: list[float], sz: list[float], cnt: list[int],
        faces: list[tuple[int, int, int]], cur_cell: float,
    ) -> tuple[list[float], list[float], list[float], list[int], list[tuple[int, int, int]]]:
        c_cur = cur_cell
        for _ in range(6):
            if len(faces) <= max_tris:
                break
            c_cur = min(span * 0.5, c_cur * max(1.15, math.sqrt(len(faces) / (0.88 * max_tris))))
            sx, sy, sz, cnt, faces = _recluster_indexed_mesh(
                sx, sy, sz, cnt, faces, min_x, min_y, min_z, c_cur
            )
        return sx, sy, sz, cnt, faces

    sx, sy, sz, cnt, faces = _pass_list(cell)
    if len(faces) > max_tris:
        sx, sy, sz, cnt, faces = _trim_down(sx, sy, sz, cnt, faces, cell)
    elif len(faces) < int(0.35 * max_tris) and valid_count > max_tris:
        cell2 = max(
            span / 65535.0,
            cell * math.sqrt(max(1, len(faces)) / (0.78 * max_tris)),
        )
        if cell2 < cell * 0.85:
            sx2, sy2, sz2, cnt2, faces2 = _pass_list(cell2)
            if len(faces2) > max_tris:
                sx2, sy2, sz2, cnt2, faces2 = _trim_down(sx2, sy2, sz2, cnt2, faces2, cell2)
            if len(faces) < len(faces2) <= max_tris:
                sx, sy, sz, cnt, faces = sx2, sy2, sz2, cnt2, faces2

    n_v = len(sx)
    vx = [sx[i] / cnt[i] for i in range(n_v)]
    vy = [sy[i] / cnt[i] for i in range(n_v)]
    vz = [sz[i] / cnt[i] for i in range(n_v)]
    return vx, vy, vz, faces


def _pack_indexed_to_binary_stl(
    vx: list[float],
    vy: list[float],
    vz: list[float],
    faces: list[tuple[int, int, int]],
) -> bytes:
    """Pack an indexed triangle mesh into a compact binary STL with clean unit face normals."""
    out = bytearray(84 + len(faces) * 50)
    out[:16] = b"musz-preview-stl"
    pack_into = struct.pack_into
    sqrt = math.sqrt
    off = 84
    kept = 0
    for a, b, c in faces:
        ax, ay, az = vx[a], vy[a], vz[a]
        bx, by, bz = vx[b], vy[b], vz[b]
        cx, cy, cz = vx[c], vy[c], vz[c]
        e1x, e1y, e1z = bx - ax, by - ay, bz - az
        e2x, e2y, e2z = cx - ax, cy - ay, cz - az
        nx = e1y * e2z - e1z * e2y
        ny = e1z * e2x - e1x * e2z
        nz = e1x * e2y - e1y * e2x
        nlen = sqrt(nx * nx + ny * ny + nz * nz)
        if nlen <= 1e-12:
            continue
        inv_n = 1.0 / nlen
        pack_into(
            "<12f",
            out,
            off,
            nx * inv_n, ny * inv_n, nz * inv_n,
            ax, ay, az, bx, by, bz, cx, cy, cz,
        )
        off += 50
        kept += 1
    struct.pack_into("<I", out, 80, kept)
    return bytes(out[:off])


def _parse_ascii_stl_triangles(raw: bytes) -> list[Triangle]:
    """Parse finite triangles from ASCII STL bytes."""
    text = raw.decode("utf-8", errors="replace")
    verts: list[tuple[float, float, float]] = []
    tris: list[Triangle] = []
    isfinite = math.isfinite
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        low = s.lower()
        if low.startswith("vertex "):
            parts = s.split()
            if len(parts) >= 4:
                try:
                    x = float(parts[1])
                    y = float(parts[2])
                    z = float(parts[3])
                except ValueError:
                    continue
                if isfinite(x) and isfinite(y) and isfinite(z):
                    verts.append((x, y, z))
                    if len(verts) == 3:
                        tris.append((verts[0], verts[1], verts[2]))
                        verts.clear()
                        if len(tris) >= _MAX_DECIMATE_STL_TRIS:
                            break
        elif low.startswith(("endloop", "endfacet")):
            verts.clear()
    return tris


def decimate_stl_bytes_to_binary(raw: bytes, max_tris: int) -> bytes:
    """
    Build a compact, solid, connected binary STL for interactive 3D previews.
    Keeps meshes <= max_tris lossless; decimates larger binary or ASCII STLs
    via connected vertex-grid clustering (zero confetti holes).
    """
    target = max(1000, int(max_tris))
    bin_count = _detect_binary_stl_tri_count(raw)
    if bin_count is not None:
        if bin_count <= target:
            # Already within triangle budget: keep all triangles intact (clean normals, lossless verts)
            mv = memoryview(raw)[84 : 84 + bin_count * 50]
            out = bytearray(84 + bin_count * 50)
            out[:16] = b"musz-preview-stl"
            pack_into = struct.pack_into
            isfinite = math.isfinite
            sqrt = math.sqrt
            off = 84
            kept = 0
            for x0, y0, z0, x1, y1, z1, x2, y2, z2 in _BIN_STL_TRI_STRUCT.iter_unpack(mv):
                if not (
                    isfinite(x0) and isfinite(y0) and isfinite(z0)
                    and isfinite(x1) and isfinite(y1) and isfinite(z1)
                    and isfinite(x2) and isfinite(y2) and isfinite(z2)
                ):
                    continue
                e1x, e1y, e1z = x1 - x0, y1 - y0, z1 - z0
                e2x, e2y, e2z = x2 - x0, y2 - y0, z2 - z0
                nx = e1y * e2z - e1z * e2y
                ny = e1z * e2x - e1x * e2z
                nz = e1x * e2y - e1y * e2x
                nlen = sqrt(nx * nx + ny * ny + nz * nz)
                if nlen <= 1e-12:
                    continue
                inv_n = 1.0 / nlen
                pack_into(
                    "<12f",
                    out,
                    off,
                    nx * inv_n, ny * inv_n, nz * inv_n,
                    x0, y0, z0, x1, y1, z1, x2, y2, z2,
                )
                off += 50
                kept += 1
            if kept == 0:
                raise ValueError("No valid triangles found in binary STL.")
            struct.pack_into("<I", out, 80, kept)
            return bytes(out[:off])

        vx, vy, vz, faces = _cluster_binary_stl_mesh(raw, bin_count, target)
        if not faces:
            raise ValueError("Binary STL decimation produced no faces.")
        packed = _pack_indexed_to_binary_stl(vx, vy, vz, faces)
        if len(packed) <= 84:
            raise ValueError("Binary STL decimation produced empty output.")
        return packed

    # ASCII STL fallback -> always emit compact binary STL
    tris = _parse_ascii_stl_triangles(raw)
    if not tris:
        raise ValueError("Input is neither a valid binary nor ASCII STL.")
    if len(tris) <= target:
        out = bytearray(84 + len(tris) * 50)
        out[:16] = b"musz-preview-stl"
        pack_into = struct.pack_into
        sqrt = math.sqrt
        off = 84
        kept = 0
        for (x0, y0, z0), (x1, y1, z1), (x2, y2, z2) in tris:
            e1x, e1y, e1z = x1 - x0, y1 - y0, z1 - z0
            e2x, e2y, e2z = x2 - x0, y2 - y0, z2 - z0
            nx = e1y * e2z - e1z * e2y
            ny = e1z * e2x - e1x * e2z
            nz = e1x * e2y - e1y * e2x
            nlen = sqrt(nx * nx + ny * ny + nz * nz)
            if nlen <= 1e-12:
                continue
            inv_n = 1.0 / nlen
            pack_into(
                "<12f",
                out,
                off,
                nx * inv_n, ny * inv_n, nz * inv_n,
                x0, y0, z0, x1, y1, z1, x2, y2, z2,
            )
            off += 50
            kept += 1
        if kept == 0:
            raise ValueError("No valid triangles found in ASCII STL.")
        struct.pack_into("<I", out, 80, kept)
        return bytes(out[:off])

    vx, vy, vz, faces = _cluster_triangle_list(tris, target)
    if not faces:
        raise ValueError("ASCII STL decimation produced no faces.")
    packed = _pack_indexed_to_binary_stl(vx, vy, vz, faces)
    if len(packed) <= 84:
        raise ValueError("ASCII STL decimation produced empty output.")
    return packed


def load_stl_triangles(stl_path: Path, max_triangles: int = 24000) -> list[Triangle]:
    """Load triangles from a binary or ASCII STL file using connected vertex-grid clustering above budget."""
    raw = stl_path.read_bytes()
    if len(raw) < 15:
        return []

    budget = max(500, int(max_triangles))
    tri_count = _detect_binary_stl_tri_count(raw)
    if tri_count is not None:
        if tri_count <= budget:
            mv = memoryview(raw)[84 : 84 + tri_count * 50]
            return [
                ((x0, y0, z0), (x1, y1, z1), (x2, y2, z2))
                for x0, y0, z0, x1, y1, z1, x2, y2, z2 in _BIN_STL_TRI_STRUCT.iter_unpack(mv)
            ]
        vx, vy, vz, faces = _cluster_binary_stl_mesh(raw, tri_count, budget)
        verts = [(vx[i], vy[i], vz[i]) for i in range(len(vx))]
        return [(verts[a], verts[b], verts[c]) for a, b, c in faces]

    # Fallback: ASCII STL
    tris = _parse_ascii_stl_triangles(raw)
    if len(tris) <= budget:
        return tris
    vx, vy, vz, faces = _cluster_triangle_list(tris, budget)
    verts = [(vx[i], vy[i], vz[i]) for i in range(len(vx))]
    return [(verts[a], verts[b], verts[c]) for a, b, c in faces]


def _apply_3mf_transform(
    pt: tuple[float, float, float],
    mat12: tuple[float, ...],
) -> tuple[float, float, float]:
    """Apply a 3MF 12-float affine row-major 4x3 transform (m00..m32) to a vertex."""
    x, y, z = pt
    m00, m01, m02, m10, m11, m12, m20, m21, m22, tx, ty, tz = mat12
    return (
        x * m00 + y * m10 + z * m20 + tx,
        x * m01 + y * m11 + z * m21 + ty,
        x * m02 + y * m12 + z * m22 + tz,
    )


def load_3mf_triangles(threemf_path: Path, max_triangles: int = 24000) -> list[Triangle]:
    """Load oriented triangles from a 3MF archive (respecting build/component transforms)."""
    try:
        with zipfile.ZipFile(threemf_path, "r") as zf:
            names = set(zf.namelist())
            mesh_by_path: dict[str, tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]] = {}

            def _parse_model_meshes(model_path: str) -> dict[str, tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]]:
                found: dict[str, tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]] = {}
                if model_path not in names:
                    return found
                root = ET.fromstring(zf.read(model_path))
                for obj in root.iter():
                    if not obj.tag.endswith("}object") and obj.tag != "object":
                        continue
                    oid = obj.attrib.get("id", "")
                    mesh_el = None
                    for child in obj:
                        if child.tag.endswith("}mesh") or child.tag == "mesh":
                            mesh_el = child
                            break
                    if mesh_el is None:
                        continue
                    verts: list[tuple[float, float, float]] = []
                    faces: list[tuple[int, int, int]] = []
                    for child in mesh_el:
                        if child.tag.endswith("}vertices") or child.tag == "vertices":
                            for v in child:
                                verts.append((float(v.attrib["x"]), float(v.attrib["y"]), float(v.attrib["z"])))
                        elif child.tag.endswith("}triangles") or child.tag == "triangles":
                            for t in child:
                                faces.append((int(t.attrib["v1"]), int(t.attrib["v2"]), int(t.attrib["v3"])))
                    if verts and faces:
                        found[oid] = (verts, faces)
                return found

            # Parse root 3D/3dmodel.model and referenced component models
            if "3D/3dmodel.model" not in names:
                return []
            root = ET.fromstring(zf.read("3D/3dmodel.model"))
            root_meshes = _parse_model_meshes("3D/3dmodel.model")

            # Collect component references per object id
            obj_components: dict[str, list[tuple[str, str, tuple[float, ...] | None]]] = {}
            for obj in root.iter():
                if not obj.tag.endswith("}object") and obj.tag != "object":
                    continue
                oid = obj.attrib.get("id", "")
                comps: list[tuple[str, str, tuple[float, ...] | None]] = []
                for child in obj:
                    if child.tag.endswith("}components") or child.tag == "components":
                        for comp in child:
                            c_oid = comp.attrib.get("objectid", "")
                            c_path = ""
                            for k, v in comp.attrib.items():
                                if k.endswith("}path") or k == "path":
                                    c_path = v.lstrip("/")
                            tf_str = comp.attrib.get("transform", "")
                            tf = tuple(float(x) for x in tf_str.split()) if tf_str else None
                            if tf is not None and len(tf) != 12:
                                tf = None
                            comps.append((c_path, c_oid, tf))
                if comps:
                    obj_components[oid] = comps

            # Collect build items
            build_items: list[tuple[str, tuple[float, ...] | None]] = []
            for el in root.iter():
                if el.tag.endswith("}build") or el.tag == "build":
                    for item in el:
                        if item.tag.endswith("}item") or item.tag == "item":
                            oid = item.attrib.get("objectid", "")
                            tf_str = item.attrib.get("transform", "")
                            tf = tuple(float(x) for x in tf_str.split()) if tf_str else None
                            if tf is not None and len(tf) != 12:
                                tf = None
                            build_items.append((oid, tf))

            # Resolve mesh triangles
            raw_sets: list[tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]] = []
            for oid, item_tf in build_items:
                if oid in root_meshes:
                    verts, faces = root_meshes[oid]
                    if item_tf:
                        verts = [_apply_3mf_transform(v, item_tf) for v in verts]
                    raw_sets.append((verts, faces))
                for c_path, c_oid, comp_tf in obj_components.get(oid, ()):
                    cache_key = f"{c_path}#{c_oid}"
                    if cache_key not in mesh_by_path:
                        parsed = _parse_model_meshes(c_path)
                        for k_id, mf in parsed.items():
                            mesh_by_path[f"{c_path}#{k_id}"] = mf
                    if cache_key in mesh_by_path:
                        verts, faces = mesh_by_path[cache_key]
                        if comp_tf:
                            verts = [_apply_3mf_transform(v, comp_tf) for v in verts]
                        if item_tf:
                            verts = [_apply_3mf_transform(v, item_tf) for v in verts]
                        raw_sets.append((verts, faces))

            # Fallback if no build items resolved
            if not raw_sets:
                for n in sorted(names):
                    if n.startswith("3D/") and n.endswith(".model"):
                        for mf in _parse_model_meshes(n).values():
                            raw_sets.append(mf)

            total_faces = sum(len(f) for _, f in raw_sets)
            if total_faces == 0:
                return []
            all_tris: list[Triangle] = []
            for verts, faces in raw_sets:
                n_v = len(verts)
                for a, b, c in faces:
                    if 0 <= a < n_v and 0 <= b < n_v and 0 <= c < n_v:
                        all_tris.append((verts[a], verts[b], verts[c]))
            budget = max(500, int(max_triangles))
            if len(all_tris) <= budget:
                return all_tris
            vx, vy, vz, c_faces = _cluster_triangle_list(all_tris, budget)
            c_verts = [(vx[i], vy[i], vz[i]) for i in range(len(vx))]
            return [(c_verts[a], c_verts[b], c_verts[c]) for a, b, c in c_faces]
    except Exception:
        return []


def encode_rgb_png(width: int, height: int, rgb: bytearray) -> bytes:
    """Encode a 24-bit RGB bytearray (width * height * 3) as a valid PNG image."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = binascii.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    row_stride = width * 3
    raw_rows = bytearray()
    for y in range(height):
        raw_rows.append(0)  # filter type 0 (None)
        start = y * row_stride
        raw_rows.extend(rgb[start : start + row_stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(raw_rows), level=6)
    return PNG_MAGIC + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", idat) + _chunk(b"IEND", b"")


def _load_stl_indexed_mesh(
    stl_path: Path,
) -> tuple[list[tuple[float, float, float]], list[tuple[int, int, int]]]:
    """
    Load ALL triangles from a binary or ASCII STL into a deduplicated indexed mesh
    (vertices, face_indices) without downsampling, preserving exact CAD coordinates.
    """
    raw = stl_path.read_bytes()
    if len(raw) < 84:
        return [], []

    vert_map: dict[tuple[float, float, float], int] = {}
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []

    def _add_vert(x: float, y: float, z: float) -> int:
        key = (round(x, 4), round(y, 4), round(z, 4))
        idx = vert_map.get(key)
        if idx is None:
            idx = len(verts)
            vert_map[key] = idx
            verts.append((x, y, z))
        return idx

    tri_count = struct.unpack_from("<I", raw, 80)[0]
    expected_bin_size = 84 + tri_count * 50
    is_bin = tri_count > 0 and (
        expected_bin_size == len(raw)
        or (expected_bin_size <= len(raw) and b"\x00" in raw[:80])
    )
    if is_bin:
        offset = 84
        for _ in range(tri_count):
            if offset + 50 > len(raw):
                break
            v1x, v1y, v1z, v2x, v2y, v2z, v3x, v3y, v3z = struct.unpack_from("<9f", raw, offset + 12)
            offset += 50
            if not (
                math.isfinite(v1x) and math.isfinite(v1y) and math.isfinite(v1z)
                and math.isfinite(v2x) and math.isfinite(v2y) and math.isfinite(v2z)
                and math.isfinite(v3x) and math.isfinite(v3y) and math.isfinite(v3z)
            ):
                continue
            i0 = _add_vert(v1x, v1y, v1z)
            i1 = _add_vert(v2x, v2y, v2z)
            i2 = _add_vert(v3x, v3y, v3z)
            if i0 != i1 and i1 != i2 and i0 != i2:
                faces.append((i0, i1, i2))
        return verts, faces

    text = raw.decode("utf-8", errors="replace")
    tri_buf: list[tuple[float, float, float]] = []
    for line in text.splitlines():
        s = line.strip()
        if s.lower().startswith("vertex "):
            parts = s.split()
            if len(parts) >= 4:
                try:
                    pt = (float(parts[1]), float(parts[2]), float(parts[3]))
                except ValueError:
                    continue
                if all(math.isfinite(c) for c in pt):
                    tri_buf.append(pt)
                if len(tri_buf) == 3:
                    i0 = _add_vert(*tri_buf[0])
                    i1 = _add_vert(*tri_buf[1])
                    i2 = _add_vert(*tri_buf[2])
                    tri_buf.clear()
                    if i0 != i1 and i1 != i2 and i0 != i2:
                        faces.append((i0, i1, i2))
        elif s.lower().startswith(("endloop", "endfacet")):
            tri_buf.clear()
    return verts, faces


def build_custom_gcode_per_layer_xml(
    color_swap_z_mm: float,
    *,
    color_hex: str = "#FFFFFF",
    extruder: int = 2,
) -> bytes:
    """Build native BambuStudio `Metadata/custom_gcode_per_layer.xml` for layer-height AMS swap."""
    z_clean = f"{round(float(color_swap_z_mm), 2):g}"
    safe_color = _xml_escape(color_hex or "#FFFFFF", {'"': "&quot;"})
    xml_str = (
        '<?xml version="1.0" encoding="utf-8"?>\n'
        "<custom_gcodes_per_layer>\n"
        "<plate>\n"
        '<plate_info id="1"/>\n'
        f'<layer top_z="{z_clean}" type="2" extruder="{int(extruder)}" '
        f'color="{safe_color}" extra="" gcode="tool_change"/>\n'
        '<mode value="MultiExtruder"/>\n'
        "</plate>\n"
        "</custom_gcodes_per_layer>\n"
    )
    return xml_str.encode("utf-8")


def build_custom_gcode_cli_json(
    color_swap_z_mm: float,
    *,
    color_hex: str = "#FFFFFF",
    extruder: int = 2,
) -> dict[str, Any]:
    """Build BambuStudio `--load-custom-gcodes` JSON payload for layer-height tool change."""
    return {
        "gcodes": [
            {
                "print_z": round(float(color_swap_z_mm), 2),
                "type": "ToolChange",
                "extruder": int(extruder),
                "color": color_hex or "#FFFFFF",
                "gcode": "",
            }
        ]
    }


def build_dual_part_3mf(
    stl_path_1: Path,
    stl_path_2: Path,
    out_3mf_path: Path,
    *,
    part1_name: str = "part1.stl",
    part2_name: str = "part2.stl",
    copies: int = 1,
    gap_mm: float = 6.0,
) -> dict[str, Any]:
    """
    Package two aligned STL meshes into a single multi-part BambuStudio `.3mf` assembly
    (with 1..20 copies shelf-packed on the build plate).

    Both parts keep their exact relative CAD coordinates inside a shared parent
    assembly object (`object id="3"`), centered on Bambu Lab X2D's main Direct-Drive
    nozzle plate (`256 x 256 mm`, resting on `Z = 0`), with `Metadata/model_settings.config`
    assigning Filament 1 (`extruder="1"`) to Part 1, Filament 2 (`extruder="2"`) to Part 2,
    and `<plate>` locked to `filament_map_mode="Manual"` + `filament_maps="1 1"` so BOTH
    colors print from the single AMS 2 Pro on Nozzle 1 (no external spool required).
    """
    copies_n = max(1, min(20, int(copies or 1)))
    v1, f1 = _load_stl_indexed_mesh(stl_path_1)
    v2, f2 = _load_stl_indexed_mesh(stl_path_2)
    if not v1 or not f1:
        raise ValueError("Primary STL mesh is empty or invalid.")
    if not v2 or not f2:
        raise ValueError("Secondary STL mesh is empty or invalid.")

    all_v = v1 + v2
    min_x = min(p[0] for p in all_v)
    max_x = max(p[0] for p in all_v)
    min_y = min(p[1] for p in all_v)
    max_y = max(p[1] for p in all_v)
    min_z = min(p[2] for p in all_v)
    max_z = max(p[2] for p in all_v)

    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    span_x = max(1e-3, max_x - min_x)
    span_y = max(1e-3, max_y - min_y)
    span_z = max_z - min_z

    # Center on X2D main Direct-Drive nozzle plate (extruder 1, full 256 x 256 mm)
    bed_cx = 128.0
    bed_cy = 128.0

    # Compute 1..N shelf-packed placement centers on the 256 x 256 mm plate
    if copies_n == 1:
        placements = [(bed_cx, bed_cy)]
        packed_span_x = span_x
        packed_span_y = span_y
    else:
        cols = max(1, min(copies_n, int((244.0 + gap_mm) // (span_x + gap_mm))))
        rows = (copies_n + cols - 1) // cols
        packed_span_x = cols * span_x + max(0, cols - 1) * gap_mm
        packed_span_y = rows * span_y + max(0, rows - 1) * gap_mm
        start_x = bed_cx - 0.5 * packed_span_x + 0.5 * span_x
        start_y = bed_cy - 0.5 * packed_span_y + 0.5 * span_y
        placements = []
        for idx in range(copies_n):
            r_i, c_i = divmod(idx, cols)
            placements.append((start_x + c_i * (span_x + gap_mm), start_y + r_i * (span_y + gap_mm)))

    def _mesh_xml_chunks(
        verts: list[tuple[float, float, float]],
        faces: list[tuple[int, int, int]],
    ) -> str:
        v_lines = [
            f'      <vertex x="{x - cx:.4f}" y="{y - cy:.4f}" z="{z - min_z:.4f}"/>'
            for x, y, z in verts
        ]
        t_lines = [
            f'      <triangle v1="{a}" v2="{b}" v3="{c}"/>'
            for a, b, c in faces
        ]
        return (
            "    <mesh>\n"
            "     <vertices>\n"
            + "\n".join(v_lines)
            + "\n     </vertices>\n"
            "     <triangles>\n"
            + "\n".join(t_lines)
            + "\n     </triangles>\n"
            "    </mesh>"
        )

    build_items = "\n".join(
        f'  <item objectid="3" transform="1 0 0 0 1 0 0 0 1 {px:.4f} {py:.4f} 0"/>'
        for px, py in placements
    )
    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        " <resources>\n"
        '  <object id="1" type="model">\n'
        + _mesh_xml_chunks(v1, f1)
        + "\n  </object>\n"
        '  <object id="2" type="model">\n'
        + _mesh_xml_chunks(v2, f2)
        + "\n  </object>\n"
        '  <object id="3" type="model">\n'
        "   <components>\n"
        '    <component objectid="1" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
        '    <component objectid="2" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n'
        "   </components>\n"
        "  </object>\n"
        " </resources>\n"
        " <build>\n"
        + build_items
        + "\n </build>\n"
        "</model>\n"
    )

    safe_p1 = _xml_escape(part1_name or "part1.stl", {'"': "&quot;"})
    safe_p2 = _xml_escape(part2_name or "part2.stl", {'"': "&quot;"})
    model_settings_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        '  <object id="3">\n'
        '    <metadata key="name" value="dual_color_assembly"/>\n'
        '    <metadata key="extruder" value="1"/>\n'
        '    <part id="1" subtype="normal_part">\n'
        f'      <metadata key="name" value="{safe_p1}"/>\n'
        '      <metadata key="extruder" value="1"/>\n'
        "    </part>\n"
        '    <part id="2" subtype="normal_part">\n'
        f'      <metadata key="name" value="{safe_p2}"/>\n'
        '      <metadata key="extruder" value="2"/>\n'
        "    </part>\n"
        "  </object>\n"
        "  <plate>\n"
        '    <metadata key="plater_id" value="1"/>\n'
        '    <metadata key="filament_map_mode" value="Manual"/>\n'
        '    <metadata key="filament_maps" value="1 1"/>\n'
        "  </plate>\n"
        "</config>\n"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        "</Types>\n"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2015/02/3dmodel"/>\n'
        "</Relationships>\n"
    )

    with zipfile.ZipFile(out_3mf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)

    # Pick a collision-free prime-tower corner on X2D's 256 x 256 plate
    part_x0 = bed_cx - 0.5 * packed_span_x
    part_x1 = bed_cx + 0.5 * packed_span_x
    part_y0 = bed_cy - 0.5 * packed_span_y
    part_y1 = bed_cy + 0.5 * packed_span_y
    tower_candidates = [(210, 210), (210, 30), (35, 210), (35, 30)]
    wt_x, wt_y = 210, 210
    for tx, ty in tower_candidates:
        if (tx + 22 < part_x0 or tx - 22 > part_x1) or (ty + 22 < part_y0 or ty - 22 > part_y1):
            wt_x, wt_y = tx, ty
            break

    return {
        "span_mm": (round(packed_span_x, 2), round(packed_span_y, 2), round(span_z, 2)),
        "bed_center_mm": (bed_cx, bed_cy),
        "wipe_tower_xy": (wt_x, wt_y),
        "copies": copies_n,
        "part1_triangles": len(f1),
        "part2_triangles": len(f2),
    }


def build_layer_swap_3mf(
    stl_paths: list[Path],
    color_swap_z_mm: float,
    out_3mf_path: Path,
    *,
    gap_mm: float = 6.0,
) -> dict[str, Any]:
    """
    Package 1..N STL files with a native BambuStudio `modifier_part` height box
    spanning `Z >= color_swap_z_mm` assigned to Filament 2 (`extruder="2"`), and
    lock `<plate>` to `filament_map_mode="Manual"` + `filament_maps="1 1"` so BOTH
    colors print through the single AMS 2 Pro on Nozzle 1 (no external spool required).
    """
    loaded: list[tuple[str, list[tuple[float, float, float]], list[tuple[int, int, int]], float, float, float, float, float, float]] = []
    mesh_cache: dict[str, tuple[list[tuple[float, float, float]], list[tuple[int, int, int]], float, float, float, float, float, float]] = {}
    for p in stl_paths:
        cache_key = str(p.resolve())
        cached = mesh_cache.get(cache_key)
        if cached is None:
            verts, faces = _load_stl_indexed_mesh(p)
            if not verts or not faces:
                raise ValueError(f"STL mesh is empty or invalid: {p.name}")
            min_x = min(v[0] for v in verts)
            max_x = max(v[0] for v in verts)
            min_y = min(v[1] for v in verts)
            max_y = max(v[1] for v in verts)
            min_z = min(v[2] for v in verts)
            max_z = max(v[2] for v in verts)
            cached = (verts, faces, min_x, max_x, min_y, max_y, min_z, max_z)
            mesh_cache[cache_key] = cached
        loaded.append((p.name, *cached))

    if not loaded:
        raise ValueError("No valid STL meshes provided for layer_swap.")

    # Shelf-pack when multiple STLs are batched; keep single STL centered cleanly on Z=0
    placed: list[tuple[str, list[tuple[float, float, float]], list[tuple[int, int, int]]]] = []
    if len(loaded) == 1:
        name, verts, faces, min_x, max_x, min_y, max_y, min_z, max_z = loaded[0]
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        shifted = [(x - cx, y - cy, z - min_z) for x, y, z in verts]
        placed.append((name, shifted, faces))
        span_x = max_x - min_x
        span_y = max_y - min_y
        span_z = max_z - min_z
    else:
        total_area = sum(((it[4] - it[3]) + gap_mm) * ((it[6] - it[5]) + gap_mm) for it in loaded)
        max_w = max(it[4] - it[3] for it in loaded)
        row_limit = max(max_w, min(244.0, math.sqrt(total_area) * 1.35))
        ordered = sorted(
            loaded,
            key=lambda it: (-max(it[4] - it[3], it[6] - it[5]), -((it[4] - it[3]) * (it[6] - it[5]))),
        )
        cur_x = 0.0
        cur_y = 0.0
        row_depth = 0.0
        raw_placed: list[tuple[str, list[tuple[float, float, float]], list[tuple[int, int, int]]]] = []
        for name, verts, faces, min_x, max_x, min_y, max_y, min_z, _ in ordered:
            w = max(1e-3, max_x - min_x)
            d = max(1e-3, max_y - min_y)
            if cur_x > 0.0 and (cur_x + w) > row_limit + 1e-6:
                cur_x = 0.0
                cur_y += row_depth + gap_mm
                row_depth = 0.0
            dx = cur_x - min_x
            dy = cur_y - min_y
            dz = -min_z
            raw_placed.append((name, [(x + dx, y + dy, z + dz) for x, y, z in verts], faces))
            cur_x += w + gap_mm
            row_depth = max(row_depth, d)
        all_v = [v for _, vs, _ in raw_placed for v in vs]
        min_x = min(v[0] for v in all_v)
        max_x = max(v[0] for v in all_v)
        min_y = min(v[1] for v in all_v)
        max_y = max(v[1] for v in all_v)
        max_z = max(v[2] for v in all_v)
        cx = 0.5 * (min_x + max_x)
        cy = 0.5 * (min_y + max_y)
        for name, vs, fs in raw_placed:
            placed.append((name, [(x - cx, y - cy, z) for x, y, z in vs], fs))
        span_x = max_x - min_x
        span_y = max_y - min_y
        span_z = max_z

    z_swap_clamped = round(max(0.2, min(float(color_swap_z_mm), max(0.2, span_z - 0.2))), 2)
    hx = 0.5 * span_x + 2.0
    hy = 0.5 * span_y + 2.0
    z1 = span_z + 2.0
    mod_verts = [
        (-hx, -hy, z_swap_clamped), (hx, -hy, z_swap_clamped),
        (hx, hy, z_swap_clamped), (-hx, hy, z_swap_clamped),
        (-hx, -hy, z1), (hx, -hy, z1), (hx, hy, z1), (-hx, hy, z1),
    ]
    mod_faces = [
        (0, 2, 1), (0, 3, 2), (4, 5, 6), (4, 6, 7),
        (0, 1, 5), (0, 5, 4), (2, 3, 7), (2, 7, 6),
        (0, 4, 7), (0, 7, 3), (1, 2, 6), (1, 6, 5),
    ]

    def _mesh_xml_chunks(
        verts: list[tuple[float, float, float]],
        faces: list[tuple[int, int, int]],
    ) -> str:
        v_lines = [f'      <vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in verts]
        t_lines = [f'      <triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in faces]
        return (
            "    <mesh>\n"
            "     <vertices>\n"
            + "\n".join(v_lines)
            + "\n     </vertices>\n"
            "     <triangles>\n"
            + "\n".join(t_lines)
            + "\n     </triangles>\n"
            "    </mesh>"
        )

    bed_cx = 128.0
    bed_cy = 128.0
    mod_id = len(placed) + 1
    parent_id = len(placed) + 2

    obj_chunks: list[str] = []
    comp_chunks: list[str] = []
    part_chunks: list[str] = []
    for idx, (name, vs, fs) in enumerate(placed, start=1):
        obj_chunks.append(f'  <object id="{idx}" type="model">\n' + _mesh_xml_chunks(vs, fs) + "\n  </object>")
        comp_chunks.append(f'    <component objectid="{idx}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>')
        safe_nm = _xml_escape(name or f"part_{idx}.stl", {'"': "&quot;"})
        part_chunks.append(
            f'    <part id="{idx}" subtype="normal_part">\n'
            f'      <metadata key="name" value="{safe_nm}"/>\n'
            f'      <metadata key="extruder" value="1"/>\n'
            f"    </part>"
        )

    obj_chunks.append(f'  <object id="{mod_id}" type="model">\n' + _mesh_xml_chunks(mod_verts, mod_faces) + "\n  </object>")
    comp_chunks.append(f'    <component objectid="{mod_id}" transform="1 0 0 0 1 0 0 0 1 0 0 0"/>')
    part_chunks.append(
        f'    <part id="{mod_id}" subtype="modifier_part">\n'
        f'      <metadata key="name" value="color_swap_z_{z_swap_clamped:g}mm"/>\n'
        f'      <metadata key="extruder" value="2"/>\n'
        f"    </part>"
    )

    model_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<model unit="millimeter" xml:lang="en-US" '
        'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">\n'
        " <resources>\n"
        + "\n".join(obj_chunks)
        + f'\n  <object id="{parent_id}" type="model">\n'
        + "   <components>\n"
        + "\n".join(comp_chunks)
        + "\n   </components>\n"
        + "  </object>\n"
        " </resources>\n"
        " <build>\n"
        f'  <item objectid="{parent_id}" transform="1 0 0 0 1 0 0 0 1 {bed_cx:.4f} {bed_cy:.4f} 0"/>\n'
        " </build>\n"
        "</model>\n"
    )

    root_name = _xml_escape(placed[0][0] if len(placed) == 1 else "layer_swap_plate", {'"': "&quot;"})
    model_settings_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        "<config>\n"
        f'  <object id="{parent_id}">\n'
        f'    <metadata key="name" value="{root_name}"/>\n'
        '    <metadata key="extruder" value="1"/>\n'
        + "\n".join(part_chunks)
        + "\n  </object>\n"
        "  <plate>\n"
        '    <metadata key="plater_id" value="1"/>\n'
        '    <metadata key="filament_map_mode" value="Manual"/>\n'
        '    <metadata key="filament_maps" value="1 1"/>\n'
        "  </plate>\n"
        "</config>\n"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        '  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        '  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        "</Types>\n"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        '  <Relationship Target="/3D/3dmodel.model" Id="rel-1" '
        'Type="http://schemas.microsoft.com/3dmanufacturing/2015/02/3dmodel"/>\n'
        "</Relationships>\n"
    )

    with zipfile.ZipFile(out_3mf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)
        zf.writestr("Metadata/model_settings.config", model_settings_xml)

    part_x0 = bed_cx - 0.5 * span_x
    part_x1 = bed_cx + 0.5 * span_x
    part_y0 = bed_cy - 0.5 * span_y
    part_y1 = bed_cy + 0.5 * span_y
    tower_candidates = [(210, 210), (210, 30), (35, 210), (35, 30)]
    wt_x, wt_y = 210, 210
    for tx, ty in tower_candidates:
        if (tx + 22 < part_x0 or tx - 22 > part_x1) or (ty + 22 < part_y0 or ty - 22 > part_y1):
            wt_x, wt_y = tx, ty
            break

    return {
        "span_mm": (round(span_x, 2), round(span_y, 2), round(span_z, 2)),
        "bed_center_mm": (bed_cx, bed_cy),
        "wipe_tower_xy": (wt_x, wt_y),
        "part_count": len(placed),
        "swap_z_mm": z_swap_clamped,
    }


def _render_colored_triangles_png(
    colored_triangles: list[tuple[Triangle, tuple[int, int, int]]],
    *,
    width: int = 480,
    height: int = 360,
    swap_z_mm: float | None = None,
    swap_rgb: tuple[int, int, int] | None = None,
) -> bytes | None:
    """
    Core pure-stdlib isometric z-buffer scanline rasterizer supporting both
    per-triangle colors (for two-part dual-color) and per-pixel Z-height
    color splitting (for layer-swap dual-color).
    """
    if not colored_triangles:
        return None

    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for tri, _ in colored_triangles:
        for x, y, z in tri:
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
            if z < min_z:
                min_z = z
            if z > max_z:
                max_z = z

    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    cz = 0.5 * (min_z + max_z)
    span_x = max(1e-3, max_x - min_x)
    span_y = max(1e-3, max_y - min_y)
    span_z = max(1e-3, max_z - min_z)
    diag = math.sqrt(span_x * span_x + span_y * span_y + span_z * span_z)
    if not math.isfinite(diag) or diag <= 1e-6:
        return None

    az = math.radians(38.0)
    el = math.radians(28.0)
    ca, sa = math.cos(az), math.sin(az)
    ce, se = math.cos(el), math.sin(el)

    rx, ry, rz = ca, -sa, 0.0
    ux, uy, uz = -sa * se, -ca * se, ce
    vx, vy, vz = sa * ce, ca * ce, se

    def _project(x: float, y: float, z: float) -> tuple[float, float, float]:
        dx, dy, dz = x - cx, y - cy, z - cz
        px = dx * rx + dy * ry + dz * rz
        py = dx * ux + dy * uy + dz * uz
        pz = dx * vx + dy * vy + dz * vz
        return px, py, pz

    p_min_x = p_min_y = float("inf")
    p_max_x = p_max_y = float("-inf")
    for sx in (min_x, max_x):
        for sy in (min_y, max_y):
            for sz in (min_z, max_z):
                px, py, _ = _project(sx, sy, sz)
                if px < p_min_x:
                    p_min_x = px
                if px > p_max_x:
                    p_max_x = px
                if py < p_min_y:
                    p_min_y = py
                if py > p_max_y:
                    p_max_y = py

    pad = 0.16 * max(p_max_x - p_min_x, p_max_y - p_min_y, 1.0)
    p_span_x = max(1e-3, (p_max_x - p_min_x) + 2.0 * pad)
    p_span_y = max(1e-3, (p_max_y - p_min_y) + 2.0 * pad)
    scale = min((width - 24) / p_span_x, (height - 24) / p_span_y)
    mid_px = 0.5 * (p_min_x + p_max_x)
    mid_py = 0.5 * (p_min_y + p_max_y)
    half_w = width * 0.5
    half_h = height * 0.5

    def _to_screen(x: float, y: float, z: float) -> tuple[float, float, float]:
        px, py, pz = _project(x, y, z)
        sx = half_w + (px - mid_px) * scale
        sy = half_h - (py - mid_py) * scale
        return sx, sy, pz

    rgb = bytearray(b"\xff\xff\xff" * (width * height))

    zbuf = [-1e18] * (width * height)

    def _draw_line(p0: tuple[float, float, float], p1: tuple[float, float, float], col: tuple[int, int, int]) -> None:
        x0, y0, _ = p0
        x1, y1, _ = p1
        steps = int(max(abs(x1 - x0), abs(y1 - y0)))
        if steps <= 0:
            return
        cr, cg, cb = col
        inv = 1.0 / steps
        for s in range(steps + 1):
            xi = int(x0 + (x1 - x0) * s * inv)
            yi = int(y0 + (y1 - y0) * s * inv)
            if 0 <= xi < width and 0 <= yi < height:
                idx = (yi * width + xi) * 3
                rgb[idx] = cr
                rgb[idx + 1] = cg
                rgb[idx + 2] = cb

    grid_half = max(span_x, span_y) * 0.75
    grid_step = max(5.0, round(grid_half / 4.0 / 5.0) * 5.0) or 10.0
    n_lines = min(8, max(2, int(grid_half / grid_step)))
    extent = n_lines * grid_step
    for i in range(-n_lines, n_lines + 1):
        off = i * grid_step
        col = (206, 210, 216) if i == 0 else (232, 234, 238)
        _draw_line(_to_screen(cx - extent, cy + off, min_z), _to_screen(cx + extent, cy + off, min_z), col)
        _draw_line(_to_screen(cx + off, cy - extent, min_z), _to_screen(cx + off, cy + extent, min_z), col)

    lx1, ly1, lz1 = 0.45, -0.35, 0.82
    l1_len = math.sqrt(lx1 * lx1 + ly1 * ly1 + lz1 * lz1)
    lx1, ly1, lz1 = lx1 / l1_len, ly1 / l1_len, lz1 / l1_len

    lx2, ly2, lz2 = -0.65, 0.55, 0.35
    l2_len = math.sqrt(lx2 * lx2 + ly2 * ly2 + lz2 * lz2)
    lx2, ly2, lz2 = lx2 / l2_len, ly2 / l2_len, lz2 / l2_len

    split_world_z: float | None = (
        (min_z + float(swap_z_mm))
        if (swap_z_mm is not None and swap_rgb is not None)
        else None
    )
    sr0, sg0, sb0 = swap_rgb if swap_rgb is not None else (0, 0, 0)
    w_m1 = width - 1
    h_m1 = height - 1

    for (a, b, c), base_rgb in colored_triangles:
        abx, aby, abz = b[0] - a[0], b[1] - a[1], b[2] - a[2]
        acx, acy, acz = c[0] - a[0], c[1] - a[1], c[2] - a[2]
        nx = aby * acz - abz * acy
        ny = abz * acx - abx * acz
        nz = abx * acy - aby * acx
        nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
        if nlen <= 1e-12:
            continue
        inv_n = 1.0 / nlen
        nx *= inv_n
        ny *= inv_n
        nz *= inv_n

        view_dot = nx * vx + ny * vy + nz * vz
        if view_dot < 0.0:
            nx, ny, nz = -nx, -ny, -nz

        d1 = max(0.0, nx * lx1 + ny * ly1 + nz * lz1)
        d2 = max(0.0, nx * lx2 + ny * ly2 + nz * lz2)
        shade = min(1.18, 0.28 + 0.68 * d1 + 0.22 * d2)
        br0, bg0, bb0 = base_rgb
        pr1 = min(255, int(br0 * shade))
        pg1 = min(255, int(bg0 * shade))
        pb1 = min(255, int(bb0 * shade))

        use_split = False
        pr2 = pg2 = pb2 = 0
        az_w, bz_w, cz_w = a[2], b[2], c[2]
        if split_world_z is not None:
            if min(az_w, bz_w, cz_w) >= split_world_z:
                pr1 = min(255, int(sr0 * shade))
                pg1 = min(255, int(sg0 * shade))
                pb1 = min(255, int(sb0 * shade))
            elif max(az_w, bz_w, cz_w) >= split_world_z:
                use_split = True
                pr2 = min(255, int(sr0 * shade))
                pg2 = min(255, int(sg0 * shade))
                pb2 = min(255, int(sb0 * shade))

        x0, y0, z0 = _to_screen(*a)
        x1, y1, z1 = _to_screen(*b)
        x2, y2, z2 = _to_screen(*c)

        ix_min = max(0, int(min(x0, x1, x2)))
        ix_max = min(w_m1, int(max(x0, x1, x2)))
        iy_min = max(0, int(min(y0, y1, y2)))
        iy_max = min(h_m1, int(max(y0, y1, y2)))
        if ix_min > ix_max or iy_min > iy_max:
            continue

        if (ix_max - ix_min) <= 1 and (iy_max - iy_min) <= 1:
            zc = (z0 + z1 + z2) * 0.3333333333
            pidx = iy_min * width + ix_min
            if zc > zbuf[pidx]:
                zbuf[pidx] = zc
                cidx = pidx * 3
                if use_split and ((az_w + bz_w + cz_w) * 0.3333333333) >= split_world_z:  # type: ignore[operator]
                    rgb[cidx] = pr2
                    rgb[cidx + 1] = pg2
                    rgb[cidx + 2] = pb2
                else:
                    rgb[cidx] = pr1
                    rgb[cidx + 1] = pg1
                    rgb[cidx + 2] = pb1
            continue

        denom = (y1 - y2) * (x0 - x2) + (x2 - x1) * (y0 - y2)
        if abs(denom) < 1e-6:
            continue
        inv_d = 1.0 / denom
        dy12 = y1 - y2
        dx21 = x2 - x1
        dy20 = y2 - y0
        dx02 = x0 - x2

        for py in range(iy_min, iy_max + 1):
            fy = py + 0.5
            row_off = py * width
            w0_base = dx21 * (fy - y2)
            w1_base = dx02 * (fy - y2)
            for px in range(ix_min, ix_max + 1):
                fx = px + 0.5
                w0 = (dy12 * (fx - x2) + w0_base) * inv_d
                if w0 < -1e-4:
                    continue
                w1 = (dy20 * (fx - x2) + w1_base) * inv_d
                if w1 < -1e-4:
                    continue
                w2 = 1.0 - w0 - w1
                if w2 < -1e-4:
                    continue
                pz = w0 * z0 + w1 * z1 + w2 * z2
                pidx = row_off + px
                if pz > zbuf[pidx]:
                    zbuf[pidx] = pz
                    cidx = pidx * 3
                    if use_split and (w0 * az_w + w1 * bz_w + w2 * cz_w) >= split_world_z:  # type: ignore[operator]
                        rgb[cidx] = pr2
                        rgb[cidx + 1] = pg2
                        rgb[cidx + 2] = pb2
                    else:
                        rgb[cidx] = pr1
                        rgb[cidx + 1] = pg1
                        rgb[cidx + 2] = pb1

    bg_z = -1e17
    for py in range(height):
        row_off = py * width
        for px in range(width):
            pidx = row_off + px
            if zbuf[pidx] <= bg_z:
                continue
            if (
                (px > 0 and zbuf[pidx - 1] <= bg_z)
                or (px + 1 < width and zbuf[pidx + 1] <= bg_z)
                or (py > 0 and zbuf[pidx - width] <= bg_z)
                or (py + 1 < height and zbuf[pidx + width] <= bg_z)
            ):
                cidx = pidx * 3
                r0, g0, b0 = rgb[cidx], rgb[cidx + 1], rgb[cidx + 2]
                if (0.299 * r0 + 0.587 * g0 + 0.114 * b0) > 165.0:
                    rgb[cidx] = int(r0 * 0.68)
                    rgb[cidx + 1] = int(g0 * 0.68)
                    rgb[cidx + 2] = int(b0 * 0.70)

    return encode_rgb_png(width, height, rgb)


def render_mesh_preview_png(
    triangles: list[Triangle],
    *,
    width: int = 480,
    height: int = 360,
    base_rgb: tuple[int, int, int] = (52, 188, 168),
    secondary_rgb: tuple[int, int, int] | None = None,
    swap_z_mm: float | None = None,
) -> bytes | None:
    """
    Render an isometric 3D shaded PNG of triangles resting on a build-plate grid.
    Optionally splits shading into a crisp two-tone render at `swap_z_mm` above min_z.
    """
    if not triangles:
        return None
    colored = [(tri, base_rgb) for tri in triangles]
    return _render_colored_triangles_png(
        colored,
        width=width,
        height=height,
        swap_z_mm=swap_z_mm,
        swap_rgb=secondary_rgb,
    )


def render_dual_mesh_preview_png(
    triangles_a: list[Triangle],
    triangles_b: list[Triangle],
    *,
    width: int = 480,
    height: int = 360,
    rgb_a: tuple[int, int, int] = (52, 188, 168),
    rgb_b: tuple[int, int, int] = (226, 232, 240),
    copies: int = 1,
    gap_mm: float = 6.0,
) -> bytes | None:
    """
    Render a two-tone isometric 3D shaded PNG combining Part 1 (rgb_a) and
    Part 2 (rgb_b) in their shared CAD coordinate frame with unified z-buffering
    (supports 1..20 shelf-packed assembly copies).
    """
    copies_n = max(1, min(20, int(copies or 1)))
    base_colored: list[tuple[Triangle, tuple[int, int, int]]] = [
        (tri, rgb_a) for tri in triangles_a
    ] + [
        (tri, rgb_b) for tri in triangles_b
    ]
    if not base_colored:
        return None
    if copies_n == 1:
        return _render_colored_triangles_png(base_colored, width=width, height=height)

    min_x = min_y = float("inf")
    max_x = max_y = float("-inf")
    for tri, _ in base_colored:
        for x, y, _ in tri:
            if x < min_x:
                min_x = x
            if x > max_x:
                max_x = x
            if y < min_y:
                min_y = y
            if y > max_y:
                max_y = y
    span_x = max(1e-3, max_x - min_x)
    span_y = max(1e-3, max_y - min_y)
    cols = max(1, min(copies_n, int((244.0 + gap_mm) // (span_x + gap_mm))))
    colored: list[tuple[Triangle, tuple[int, int, int]]] = []
    for idx in range(copies_n):
        r_i, c_i = divmod(idx, cols)
        ox = c_i * (span_x + gap_mm)
        oy = r_i * (span_y + gap_mm)
        for (a, b, c), col in base_colored:
            colored.append((
                ((a[0] + ox, a[1] + oy, a[2]), (b[0] + ox, b[1] + oy, b[2]), (c[0] + ox, c[1] + oy, c[2])),
                col,
            ))
    return _render_colored_triangles_png(colored, width=width, height=height)


def render_multi_mesh_preview_png(
    meshes: list[list[Triangle]],
    *,
    width: int = 480,
    height: int = 360,
    base_rgb: tuple[int, int, int] = (52, 188, 168),
    secondary_rgb: tuple[int, int, int] | None = None,
    swap_z_mm: float | None = None,
    gap_mm: float = 6.0,
) -> bytes | None:
    """
    Pack N meshes side-by-side on Z=0 with `gap_mm` clearance and render a single
    isometric 3D shaded PNG preview (optionally two-tone split at `swap_z_mm`).
    """
    part_info: list[tuple[list[Triangle], float, float, float, float, float]] = []
    total_area = 0.0
    max_w = 0.0

    for tris in meshes:
        if not tris:
            continue
        min_x = min_y = min_z = float("inf")
        max_x = max_y = float("-inf")
        for tri in tris:
            for x, y, z in tri:
                if x < min_x:
                    min_x = x
                if x > max_x:
                    max_x = x
                if y < min_y:
                    min_y = y
                if y > max_y:
                    max_y = y
                if z < min_z:
                    min_z = z
        w = max(1e-3, max_x - min_x)
        d = max(1e-3, max_y - min_y)
        total_area += (w + gap_mm) * (d + gap_mm)
        max_w = max(max_w, w)
        part_info.append((tris, min_x, min_y, min_z, w, d))

    if not part_info:
        return None

    # Sort largest footprints first for compact shelf packing
    part_info.sort(key=lambda item: (-max(item[4], item[5]), -(item[4] * item[5])))
    row_limit = max(max_w, min(256.0, math.sqrt(total_area) * 1.35))

    cur_x = 0.0
    cur_y = 0.0
    row_depth = 0.0
    colored: list[tuple[Triangle, tuple[int, int, int]]] = []

    for tris, min_x, min_y, min_z, w, d in part_info:
        if cur_x > 0.0 and (cur_x + w) > row_limit + 1e-6:
            cur_x = 0.0
            cur_y += row_depth + gap_mm
            row_depth = 0.0
        dx = cur_x - min_x
        dy = cur_y - min_y
        dz = -min_z
        for a, b, c in tris:
            shifted: Triangle = (
                (a[0] + dx, a[1] + dy, a[2] + dz),
                (b[0] + dx, b[1] + dy, b[2] + dz),
                (c[0] + dx, c[1] + dy, c[2] + dz),
            )
            colored.append((shifted, base_rgb))
        cur_x += w + gap_mm
        row_depth = max(row_depth, d)

    return _render_colored_triangles_png(
        colored,
        width=width,
        height=height,
        swap_z_mm=swap_z_mm,
        swap_rgb=secondary_rgb,
    )


# ---------------------------------------------------------------------------
# Slicer output parsers & 3MF post-processing
# ---------------------------------------------------------------------------

def parse_duration_seconds(text: str) -> int | None:
    """Parse slicer time expressions like '1h 23m 45s', '2d 3h 4m 5s', or '16m 34s'."""
    if not text:
        return None
    total = 0
    matched = False
    for val, unit in re.findall(r"(\d+(?:\.\d+)?)\s*([dhms])", text.lower()):
        matched = True
        num = float(val)
        if unit == "d":
            total += int(round(num * 86400))
        elif unit == "h":
            total += int(round(num * 3600))
        elif unit == "m":
            total += int(round(num * 60))
        elif unit == "s":
            total += int(round(num))
    return total if matched and total > 0 else None


def parse_gcode_header_metrics(gcode_text: str) -> dict[str, Any]:
    """
    Parse exact print time, filament weight, and layer count from BambuStudio,
    OrcaSlicer, or PrusaSlicer G-code comments.
    """
    est_seconds: int | None = None
    weight_g: float | None = None
    layer_count: int | None = None
    slicer_name: str | None = None

    lines = gcode_text.splitlines()
    # Inspect header (first 80 lines) + footer (last 120 lines, where PrusaSlicer puts stats)
    sample = lines[:80] + (lines[-120:] if len(lines) > 80 else [])

    for line in sample:
        s = line.strip()
        if not s.startswith(";"):
            continue

        if slicer_name is None:
            m_sl = re.search(r";.*?\b(BambuStudio|OrcaSlicer|PrusaSlicer)[\s\-_v]+([0-9]+(?:\.[0-9]+)+)", s, re.IGNORECASE)
            if m_sl:
                slicer_name = f"{m_sl.group(1)} {m_sl.group(2)}"

        # BambuStudio / OrcaSlicer: ; model printing time: 16m 8s; total estimated time: 21m 17s
        m_tot_time = re.search(r"total estimated time\s*[:=]\s*([^;]+)", s, re.IGNORECASE)
        if m_tot_time:
            secs = parse_duration_seconds(m_tot_time.group(1))
            if secs:
                est_seconds = secs
        elif est_seconds is None:
            # PrusaSlicer: ; estimated printing time (normal mode) = 1h 23m 45s
            m_ps_time = re.search(r"estimated printing time(?:\s*\([^)]*\))?\s*[:=]\s*(.+)", s, re.IGNORECASE)
            if m_ps_time:
                secs = parse_duration_seconds(m_ps_time.group(1))
                if secs:
                    est_seconds = secs

        # BambuStudio / OrcaSlicer: ; total filament weight [g] : 8.67
        # PrusaSlicer: ; total filament used [g] = 12.34  or ; filament used [g] = 12.34
        m_wt = re.search(r"(?:total\s+)?filament\s+(?:weight|used)\s*\[g\]\s*[:=]\s*([0-9]+(?:\.[0-9]+)?)", s, re.IGNORECASE)
        if m_wt:
            val = float(m_wt.group(1))
            if val > 0:
                weight_g = round(val, 2)

        # BambuStudio / OrcaSlicer: ; total layer number: 100
        # PrusaSlicer: ; total layers count = 100
        m_lay = re.search(r"total\s+layer(?:s)?\s+(?:number|count)\s*[:=]\s*(\d+)", s, re.IGNORECASE)
        if m_lay:
            lc = int(m_lay.group(1))
            if lc > 0:
                layer_count = lc

    return {
        "est_seconds": est_seconds,
        "weight_g": weight_g,
        "layer_count": layer_count,
        "slicer_name": slicer_name,
    }


def parse_slice_info_xml(raw_xml: bytes) -> dict[str, Any]:
    """Parse BambuStudio/OrcaSlicer Metadata/slice_info.config XML."""
    root = ET.fromstring(raw_xml)
    est_seconds = 0
    weight_g = 0.0
    filament_types: list[str] = []
    filament_ids: set[str] = set()
    max_plate_filaments = 0
    max_layer = 0
    support_used = False
    slicer_ver = ""

    for hi in root.findall(".//header/header_item"):
        if (hi.attrib.get("key") or "") == "X-BBL-Client-Version":
            slicer_ver = (hi.attrib.get("value") or "").strip()

    for plate in root.findall(".//plate"):
        plate_weight_g = 0.0
        for meta in plate.findall("metadata"):
            key = (meta.attrib.get("key") or "").strip()
            val = (meta.attrib.get("value") or "").strip()
            if key == "prediction" and val:
                try:
                    est_seconds += max(0, int(round(float(val))))
                except ValueError:
                    pass
            elif key == "weight" and val:
                try:
                    plate_weight_g += max(0.0, float(val))
                except ValueError:
                    pass
            elif key == "support_used" and val.lower() == "true":
                support_used = True

        plate_fils = plate.findall("filament")
        max_plate_filaments = max(max_plate_filaments, len(plate_fils))
        plate_fil_weight_g = 0.0
        for fil in plate_fils:
            fid = (fil.attrib.get("id") or "").strip()
            if fid:
                filament_ids.add(fid)
            ftype = (fil.attrib.get("type") or "").strip()
            if ftype and ftype not in filament_types:
                filament_types.append(ftype)
            used_g = (fil.attrib.get("used_g") or "").strip()
            if used_g:
                try:
                    plate_fil_weight_g += max(0.0, float(used_g))
                except ValueError:
                    pass

        weight_g += plate_weight_g if plate_weight_g > 0.0 else plate_fil_weight_g

        for lfl in plate.findall(".//layer_filament_list"):
            ranges = (lfl.attrib.get("layer_ranges") or "").strip().split()
            for tok in ranges:
                if tok.isdigit():
                    max_layer = max(max_layer, int(tok) + 1)

    filament_count = len(filament_ids) if filament_ids else max_plate_filaments
    return {
        "est_seconds": est_seconds or None,
        "weight_g": round(weight_g, 2) if weight_g > 0 else None,
        "filament_type": ", ".join(filament_types),
        "filament_count": filament_count,
        "layer_count": max_layer or None,
        "support_used": support_used,
        "slicer_version": slicer_ver,
    }


def _sanitize_model_settings_xml(raw_bytes: bytes) -> bytes:
    """
    Fix BambuStudio 02.09 CLI bug where `compatible_printers` is written with
    unescaped double quotes (`value=""Bambu Lab X2D 0.4 nozzle""`).
    """
    text = raw_bytes.decode("utf-8", errors="replace")
    fixed_lines: list[str] = []
    for line in text.splitlines():
        m = re.match(r'^(\s*<metadata\s+key="[^"]+"\s+value=")(.*)("/>\s*)$', line)
        if m and '"' in m.group(2):
            escaped = m.group(2).replace('"', "&quot;")
            fixed_lines.append(m.group(1) + escaped + m.group(3))
        else:
            fixed_lines.append(line)
    out = ("\n".join(fixed_lines) + "\n").encode("utf-8")
    # Validate XML parses cleanly after sanitization
    ET.fromstring(out)
    return out


def _enrich_slice_info_xml(raw_bytes: bytes, printer_settings_id: str) -> bytes:
    """Ensure slice_info.config identifies Bambu Lab X2D so preflight.inspect_3mf has zero false warnings."""
    text = raw_bytes.decode("utf-8", errors="replace")
    if "printer_settings_id" in text:
        return raw_bytes
    marker = '<metadata key="printer_model_id" value=""/>'
    replacement = (
        f'{marker}\n    <metadata key="printer_settings_id" value="{printer_settings_id}"/>'
    )
    if marker in text:
        updated = text.replace(marker, replacement, 1).encode("utf-8")
        ET.fromstring(updated)
        return updated
    return raw_bytes


def postprocess_3mf(
    src_3mf: Path,
    dst_3mf: Path,
    *,
    preview_png: bytes | None = None,
    printer_settings_id: str = DEFAULT_MACHINE_PRESET,
    custom_gcode_xml: bytes | None = None,
) -> bytes | None:
    """
    Cleanly rewrite an exported .3mf to:
      1. Fix unescaped XML quotes in Metadata/model_settings.config
      2. Ensure Metadata/slice_info.config carries printer_settings_id
      3. Extract existing Metadata/plate_1.png OR embed the provided preview_png
      4. Ensure Metadata/custom_gcode_per_layer.xml is embedded when provided

    Returns the final PNG preview bytes (extracted or provided), if any.
    """
    final_preview: bytes | None = None
    has_plate_png = False
    has_custom_gcode = False

    with zipfile.ZipFile(src_3mf, "r") as zin:
        names = zin.namelist()
        if "Metadata/custom_gcode_per_layer.xml" in names:
            try:
                has_custom_gcode = b"<layer " in zin.read("Metadata/custom_gcode_per_layer.xml")
            except Exception:
                has_custom_gcode = False
        for cand in ("Metadata/plate_1.png", "Metadata/plate_1_small.png"):
            if cand in names:
                data = zin.read(cand)
                if data.startswith(PNG_MAGIC) and len(data) <= MAX_PREVIEW_BYTES:
                    final_preview = data
                    has_plate_png = (cand == "Metadata/plate_1.png")
                    break

        if final_preview is None and preview_png and preview_png.startswith(PNG_MAGIC):
            final_preview = preview_png

        with zipfile.ZipFile(dst_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            for item in zin.infolist():
                if (
                    item.filename == "Metadata/custom_gcode_per_layer.xml"
                    and custom_gcode_xml
                    and not has_custom_gcode
                ):
                    continue
                data = zin.read(item.filename)
                if item.filename == "Metadata/model_settings.config":
                    try:
                        data = _sanitize_model_settings_xml(data)
                    except ET.ParseError:
                        pass
                elif item.filename == "Metadata/slice_info.config":
                    try:
                        data = _enrich_slice_info_xml(data, printer_settings_id)
                    except ET.ParseError:
                        pass
                zout.writestr(item.filename, data)

            if not has_plate_png and final_preview is not None:
                zout.writestr("Metadata/plate_1.png", final_preview)
            if not has_custom_gcode and custom_gcode_xml:
                zout.writestr("Metadata/custom_gcode_per_layer.xml", custom_gcode_xml)

    return final_preview


# ---------------------------------------------------------------------------
# Slicer execution engine
# ---------------------------------------------------------------------------

def _run_subprocess_bounded(cmd: list[str], *, timeout: int, cwd: Path | None = None) -> tuple[int, str, str]:
    """Run a slicer subprocess in its own process group with a strict timeout."""
    proc = subprocess.Popen(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out_b, err_b = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.communicate()
        raise TimeoutError(f"Slicer timed out after {timeout}s")
    return (
        proc.returncode,
        out_b.decode("utf-8", errors="replace"),
        err_b.decode("utf-8", errors="replace"),
    )


def _is_bed_placement_error(
    result_json: dict[str, Any] | None, stderr: str, stdout: str
) -> bool:
    err_str = ""
    ret_code = None
    if isinstance(result_json, dict):
        err_str = str(result_json.get("error_string") or "").strip()
        ret_code = result_json.get("return_code")
    combined = f"{err_str} {stderr} {stdout}".lower()
    if ret_code == -102:
        return True
    return any(
        tok in combined
        for tok in (
            "no object fully inside",
            "plate is empty",
            "outside the printable",
            "out of print",
            "exceeds",
            "cannot fit",
            "arrange",
            "wipe_tower",
            "prime tower",
        )
    )


def _is_permanent_slice_error(
    result_json: dict[str, Any] | None, stderr: str, stdout: str
) -> bool:
    err_str = ""
    if isinstance(result_json, dict):
        err_str = str(result_json.get("error_string") or "").strip()
    combined = f"{err_str} {stderr} {stdout}".lower()
    if _is_bed_placement_error(result_json, stderr, stdout):
        return True
    return any(
        tok in combined
        for tok in (
            "loading of a model file failed",
            "corrupted",
            "unsupported",
            "empty mesh",
            "no valid",
            "zero triangles",
        )
    )


def _friendly_slicer_error(result_json: dict[str, Any] | None, stderr: str, stdout: str, rc: int) -> str:
    err_str = ""
    if isinstance(result_json, dict):
        err_str = str(result_json.get("error_string") or "").strip()
    combined = f"{err_str} {stderr} {stdout}".lower()
    if "no object fully inside" in combined or "plate is empty" in combined:
        return "Model exceeds Bambu Lab X2D 256x256x256 mm build plate or could not be placed on bed."
    if "loading of a model file failed" in combined or "invalid" in combined and "stl" in combined:
        return "Model mesh could not be loaded (corrupted or unsupported geometry)."
    if err_str and err_str.lower() != "success.":
        return f"Slicer error: {err_str[:220]}"
    return f"Slicer exited with code {rc}."


def _write_single_process_override(
    base_process_json: Path,
    out_path: Path,
    *,
    disable_prime_tower: bool = True,
    disable_brim: bool = False,
) -> Path:
    """Write a job-scoped single-color X2D process JSON for tight bed-fit retries."""
    try:
        proc_data = json.loads(base_process_json.read_text(encoding="utf-8"))
        if not isinstance(proc_data, dict):
            proc_data = {}
    except Exception:
        proc_data = {}
    if disable_prime_tower:
        proc_data["enable_prime_tower"] = "0"
    if disable_brim:
        proc_data["brim_type"] = "no_brim"
        proc_data["brim_width"] = "0"
    out_path.write_text(json.dumps(proc_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out_path


def _center_stl_for_x2d_bed(
    src_stl: Path,
    dst_stl: Path,
    *,
    rotate_z_90_if_wider: bool = True,
    bed_xy_mm: float = 256.0,
    bed_z_mm: float = 256.0,
    right_extruder_x_min_mm: float = 20.5,
) -> dict[str, Any] | None:
    """
    Losslessly shift (and optionally Z-rotate 90 deg) a binary STL onto Z=0 centered
    inside Bambu Lab X2D's right-extruder printable zone [20.5..256] x [0..256].
    Returns placement metadata dict if the model fits 256x256x256, else None.
    """
    try:
        raw = src_stl.read_bytes()
    except OSError:
        return None
    n_tris = _detect_binary_stl_tri_count(raw)
    if n_tris is None or n_tris <= 0:
        return None

    mv = memoryview(raw)[84 : 84 + n_tris * 50]
    tri_struct = struct.Struct("<12fH")
    isfinite = math.isfinite
    min_x = min_y = min_z = float("inf")
    max_x = max_y = max_z = float("-inf")
    for rec in tri_struct.iter_unpack(mv):
        x0, y0, z0, x1, y1, z1, x2, y2, z2 = rec[3:12]
        if not (
            isfinite(x0) and isfinite(y0) and isfinite(z0)
            and isfinite(x1) and isfinite(y1) and isfinite(z1)
            and isfinite(x2) and isfinite(y2) and isfinite(z2)
        ):
            return None
        if x0 < min_x: min_x = x0
        if x1 < min_x: min_x = x1
        if x2 < min_x: min_x = x2
        if x0 > max_x: max_x = x0
        if x1 > max_x: max_x = x1
        if x2 > max_x: max_x = x2
        if y0 < min_y: min_y = y0
        if y1 < min_y: min_y = y1
        if y2 < min_y: min_y = y2
        if y0 > max_y: max_y = y0
        if y1 > max_y: max_y = y1
        if y2 > max_y: max_y = y2
        if z0 < min_z: min_z = z0
        if z1 < min_z: min_z = z1
        if z2 < min_z: min_z = z2
        if z0 > max_z: max_z = z0
        if z1 > max_z: max_z = z1
        if z2 > max_z: max_z = z2

    span_x = max_x - min_x
    span_y = max_y - min_y
    span_z = max_z - min_z
    if span_x <= 0.0 or span_y <= 0.0 or span_z <= 0.0:
        return None
    if max(span_x, span_y) > bed_xy_mm or span_z > bed_z_mm:
        return None

    rotate_z_90 = bool(rotate_z_90_if_wider and span_x > span_y)
    placed_x = span_y if rotate_z_90 else span_x
    placed_y = span_x if rotate_z_90 else span_y
    right_span_x = bed_xy_mm - right_extruder_x_min_mm
    if placed_x <= right_span_x - 0.5:
        cx = 0.5 * (right_extruder_x_min_mm + bed_xy_mm)
    else:
        cx = 0.5 * bed_xy_mm
    cy = 0.5 * bed_xy_mm
    mid_x = 0.5 * (min_x + max_x)
    mid_y = 0.5 * (min_y + max_y)

    out_buf = bytearray(84 + n_tris * 50)
    out_buf[0:80] = raw[0:80]
    struct.pack_into("<I", out_buf, 80, n_tris)
    pack_into = tri_struct.pack_into
    off = 84
    if rotate_z_90:
        for nx, ny, nz, x0, y0, z0, x1, y1, z1, x2, y2, z2, attr in tri_struct.iter_unpack(mv):
            pack_into(
                out_buf,
                off,
                -ny, nx, nz,
                cx - (y0 - mid_y), cy + (x0 - mid_x), z0 - min_z,
                cx - (y1 - mid_y), cy + (x1 - mid_x), z1 - min_z,
                cx - (y2 - mid_y), cy + (x2 - mid_x), z2 - min_z,
                attr,
            )
            off += 50
    else:
        dx = cx - mid_x
        dy = cy - mid_y
        dz = -min_z
        for nx, ny, nz, x0, y0, z0, x1, y1, z1, x2, y2, z2, attr in tri_struct.iter_unpack(mv):
            pack_into(
                out_buf,
                off,
                nx, ny, nz,
                x0 + dx, y0 + dy, z0 + dz,
                x1 + dx, y1 + dy, z1 + dz,
                x2 + dx, y2 + dy, z2 + dz,
                attr,
            )
            off += 50

    dst_stl.write_bytes(out_buf)
    return {
        "rotated_z_90": rotate_z_90,
        "placed_span_mm": (round(placed_x, 2), round(placed_y, 2), round(span_z, 2)),
        "center_xy": (round(cx, 2), round(cy, 2)),
    }


def _render_job_preview_png(
    *,
    input_path: Path,
    all_inputs: list[Path],
    mode_norm: str,
    material: str,
    rgb1: tuple[int, int, int],
    rgb2: tuple[int, int, int],
    swap_z: float | None,
    secondary_input_path: Path | None,
    total_instances: int,
    raw_3mf: Path | None = None,
) -> bytes | None:
    """Render a clean white-background isometric PNG preview from STL/3MF inputs."""
    rendered_png: bytes | None = None
    if mode_norm == "two_part" and secondary_input_path is not None and secondary_input_path.is_file():
        per_tri_budget = max(2000, 12000 // max(1, total_instances))
        tris1 = load_stl_triangles(input_path, max_triangles=per_tri_budget)
        tris2 = load_stl_triangles(secondary_input_path, max_triangles=per_tri_budget)
        if tris1 or tris2:
            try:
                rendered_png = render_dual_mesh_preview_png(
                    tris1, tris2, rgb_a=rgb1, rgb_b=rgb2, copies=total_instances
                )
            except Exception as exc:
                LOG.warning("Dual-part preview PNG render failed (%s); continuing.", exc)
        return rendered_png

    if len(all_inputs) > 1:
        per_part_budget = max(1500, 24000 // len(all_inputs))
        meshes = [
            load_stl_triangles(p, max_triangles=per_part_budget)
            for p in all_inputs
            if p.is_file() and p.suffix.lower() == ".stl"
        ]
        meshes = [m for m in meshes if m]
        if meshes:
            try:
                if mode_norm == "layer_swap" and swap_z is not None:
                    rendered_png = render_multi_mesh_preview_png(
                        meshes,
                        base_rgb=rgb1,
                        secondary_rgb=rgb2,
                        swap_z_mm=swap_z,
                    )
                else:
                    rendered_png = render_multi_mesh_preview_png(
                        meshes,
                        base_rgb=pick_material_rgb(material),
                    )
            except Exception as exc:
                LOG.warning("Multi-STL preview PNG render failed (%s); continuing.", exc)
        if rendered_png is None and raw_3mf is not None and raw_3mf.is_file():
            tris = load_3mf_triangles(raw_3mf)
            if tris:
                try:
                    rendered_png = render_mesh_preview_png(
                        tris,
                        base_rgb=rgb1 if mode_norm == "layer_swap" else pick_material_rgb(material),
                        secondary_rgb=rgb2 if (mode_norm == "layer_swap" and swap_z is not None) else None,
                        swap_z_mm=swap_z if mode_norm == "layer_swap" else None,
                    )
                except Exception as exc:
                    LOG.warning("Fallback 3MF preview PNG render failed (%s); continuing.", exc)
        return rendered_png

    tris: list[Triangle] = []
    if mode_norm == "layer_swap" and input_path.is_file() and input_path.suffix.lower() == ".stl":
        tris = load_stl_triangles(input_path)
    if not tris and raw_3mf is not None and raw_3mf.is_file():
        tris = load_3mf_triangles(raw_3mf)
    if not tris and input_path.is_file() and input_path.suffix.lower() == ".stl":
        tris = load_stl_triangles(input_path)
    if not tris and input_path.is_file() and input_path.suffix.lower() == ".3mf":
        tris = load_3mf_triangles(input_path)
    if tris:
        try:
            if mode_norm == "layer_swap" and swap_z is not None:
                rendered_png = render_mesh_preview_png(
                    tris,
                    base_rgb=rgb1,
                    secondary_rgb=rgb2,
                    swap_z_mm=swap_z,
                )
            else:
                rendered_png = render_mesh_preview_png(
                    tris, base_rgb=pick_material_rgb(material)
                )
        except Exception as exc:
            LOG.warning("Preview PNG render failed (%s); continuing without preview.", exc)
    return rendered_png


def _read_filament_id(fila_path: Path) -> str:
    try:
        data = json.loads(fila_path.read_text(encoding="utf-8"))
        fid = str(data.get("filament_id") or "").strip()
        if fid:
            return fid
    except Exception:
        pass
    return "GFA00"


def _write_dual_process_profile(
    base_process_json: Path,
    out_path: Path,
    *,
    hex1: str,
    hex2: str,
    fila1_json: Path,
    fila2_json: Path,
    wipe_tower_xy: tuple[int, int] | None = None,
    enable_prime_tower: bool = True,
) -> Path:
    """
    Create a job-scoped dual-filament X2D process JSON.

    BambuStudio 02.09 CLI requires `flush_volumes_matrix`, `flush_volumes_vector`,
    `filament_colour`, and `filament_ids` for 2-filament X2D slicing, plus a
    `wipe_tower_x >= 25` position inside X2D's dual-extruder overlap (`X >= 20.5`).
    """
    try:
        proc_data = json.loads(base_process_json.read_text(encoding="utf-8"))
        if not isinstance(proc_data, dict):
            proc_data = {}
    except Exception:
        proc_data = {}

    proc_data["flush_volumes_matrix"] = ["0", "280", "280", "0"]
    proc_data["flush_volumes_vector"] = ["140", "140", "140", "140"]
    proc_data["filament_colour"] = [hex1, hex2]
    proc_data["filament_ids"] = [_read_filament_id(fila1_json), _read_filament_id(fila2_json)]
    proc_data["filament_map_mode"] = "Manual"
    proc_data["filament_map"] = ["1", "1"]
    if enable_prime_tower:
        proc_data["enable_prime_tower"] = "1"
        if wipe_tower_xy is not None:
            proc_data["wipe_tower_x"] = [str(int(wipe_tower_xy[0]))]
            proc_data["wipe_tower_y"] = [str(int(wipe_tower_xy[1]))]
    else:
        proc_data["enable_prime_tower"] = "0"

    out_path.write_text(json.dumps(proc_data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return out_path


def slice_job_file(
    input_path: Path,
    work_dir: Path,
    *,
    material: str = "PLA",
    slicer_bin: Path,
    profile_paths: dict[str, Path],
    slicer_name: str,
    slicer_mode: str = "bambu",
    timeout: int = 180,
    daytime_cap_minutes: int = DEFAULT_DAYTIME_CAP_MINUTES,
    color_mode: str = "single",
    secondary_material: str = "",
    color_swap_z_mm: float | None = None,
    secondary_input_path: Path | None = None,
    extra_input_paths: list[Path] | None = None,
    input_copies: list[int] | None = None,
    copies: int = 1,
) -> dict[str, Any]:
    """
    Slice `input_path` (plus optional `extra_input_paths` for multi-STL batch
    packing or `secondary_input_path` for `two_part`) inside `work_dir` and return:
      - ok: bool
      - preflight: dict[str, Any] (matching Print Station API contract)
      - sliced_3mf_path: Path | None
      - preview_png: bytes | None
      - elapsed_ms: int
      - error: str | None
    """
    t0 = time.monotonic()
    mode_norm = str(color_mode or "single").strip().lower() or "single"
    primary_mat, sec_mat = split_primary_secondary_material(material, secondary_material)
    filament_type, filament_preset = resolve_material_preset(primary_mat)
    sec_filament_type, sec_filament_preset = resolve_material_preset(sec_mat or primary_mat)
    rgb1 = pick_material_rgb(primary_mat)
    rgb2 = pick_material_rgb(sec_mat or "White")
    hex1 = rgb_to_hex(rgb1)
    hex2 = rgb_to_hex(rgb2)

    out_dir = work_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    datadir = work_dir / "datadir"
    datadir.mkdir(parents=True, exist_ok=True)

    raw_3mf = out_dir / "raw_sliced.3mf"
    final_3mf = out_dir / "sliced.3mf"
    gcode_path = out_dir / "plate_1.gcode"

    swap_z: float | None = None
    swap_layer: int | None = None
    custom_gcode_xml: bytes | None = None
    asm_info: dict[str, Any] | None = None
    unique_inputs: list[Path] = [input_path] + [
        p for p in (extra_input_paths or []) if p is not None
    ]
    if input_copies is not None and len(input_copies) >= len(unique_inputs):
        copies_per_input = [max(1, min(20, int(c or 1))) for c in input_copies[: len(unique_inputs)]]
    else:
        primary_cp = max(1, min(20, int(copies or 1)))
        copies_per_input = [primary_cp] + [1 for _ in unique_inputs[1:]]

    # Expand per-file copies into distinct sibling links so BambuStudio CLI names and arranges every copy
    all_inputs: list[Path] = []
    if mode_norm == "two_part":
        all_inputs = [input_path]
        total_instances = copies_per_input[0]
    else:
        for p, cp in zip(unique_inputs, copies_per_input):
            all_inputs.append(p)
            for copy_num in range(2, cp + 1):
                if len(all_inputs) >= 20:
                    break
                link_path = work_dir / f"{p.stem}_copy{copy_num:02d}{p.suffix}"
                if not link_path.exists():
                    try:
                        os.link(p, link_path)
                    except OSError:
                        try:
                            os.symlink(p.resolve(), link_path)
                        except OSError:
                            shutil.copy2(p, link_path)
                all_inputs.append(link_path)
        total_instances = len(all_inputs)

    slice_targets: list[Path] = list(all_inputs)

    if mode_norm == "layer_swap" and color_swap_z_mm is not None:
        swap_z = round(float(color_swap_z_mm), 2)
        swap_layer = max(2, int(round(swap_z / 0.2)))
        custom_gcode_xml = build_custom_gcode_per_layer_xml(
            swap_z, color_hex=hex2, extruder=2
        )

    if mode_norm == "two_part":
        if secondary_input_path is None or not secondary_input_path.is_file():
            msg = "Missing secondary STL file for two-part dual-color job."
            return {
                "ok": False,
                "error": msg,
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "sliced_3mf_path": None,
                "preview_png": None,
                "preflight": {
                    "ok": False,
                    "sliced": False,
                    "estimated": False,
                    "color_mode": "two_part",
                    "slicer_name": slicer_name,
                    "filament_type": filament_type,
                    "printer_model": DEFAULT_PRINTER_MODEL,
                    "warnings": [msg],
                    "auto_overnight": False,
                },
            }
        assembly_3mf = work_dir / "dual_assembly.3mf"
        try:
            asm_info = build_dual_part_3mf(
                input_path,
                secondary_input_path,
                assembly_3mf,
                part1_name=input_path.name,
                part2_name=secondary_input_path.name,
                copies=total_instances,
            )
        except Exception as exc:
            msg = f"Failed to assemble two-part dual-color 3MF: {exc}"
            return {
                "ok": False,
                "error": msg,
                "elapsed_ms": int((time.monotonic() - t0) * 1000),
                "sliced_3mf_path": None,
                "preview_png": None,
                "preflight": {
                    "ok": False,
                    "sliced": False,
                    "estimated": False,
                    "color_mode": "two_part",
                    "slicer_name": slicer_name,
                    "filament_type": filament_type,
                    "printer_model": DEFAULT_PRINTER_MODEL,
                    "warnings": [msg],
                    "auto_overnight": False,
                },
            }
        slice_targets = [assembly_3mf]

    def _run_bambu_cmd(
        proc_json_path: Path,
        filaments_arg: str,
        extra_flags: list[str],
        target_paths: list[Path],
    ) -> tuple[int, str, str, dict[str, Any] | None]:
        for stale in (out_dir / "result.json", raw_3mf):
            try:
                if stale.exists():
                    stale.unlink()
            except OSError:
                pass
        cmd = [
            str(slicer_bin),
            "--datadir", str(datadir),
            "--load-settings", f"{profile_paths['machine']};{proc_json_path}",
            "--load-filaments", filaments_arg,
            *extra_flags,
            "--ensure-on-bed",
            "--slice", "0",
            "--outputdir", str(out_dir),
            "--export-3mf", raw_3mf.name,
            *[str(p) for p in target_paths],
        ]
        rc_i, out_i, err_i = _run_subprocess_bounded(cmd, timeout=timeout, cwd=work_dir)
        rj_i: dict[str, Any] | None = None
        rj_p = out_dir / "result.json"
        if rj_p.is_file():
            try:
                rj_i = json.loads(rj_p.read_text(encoding="utf-8"))
            except Exception:
                rj_i = None
        return rc_i, out_i, err_i, rj_i

    if slicer_mode == "prusaslicer":
        cmd = [
            str(slicer_bin),
            "--export-gcode",
            "--center", "128,128",
            "--layer-height", "0.2",
            "--perimeters", "2",
            "--fill-density", "15%",
            "--fill-pattern", "gyroid",
            "--support-material",
            "--support-material-auto",
            "--output", str(gcode_path),
            *[str(p) for p in slice_targets],
        ]
        rc, stdout, stderr = _run_subprocess_bounded(cmd, timeout=timeout, cwd=work_dir)
        result_json = None
    else:
        process_json = profile_paths["process"]
        default_fila = profile_paths.get("Bambu PLA Basic @BBL X2D 0.4 nozzle")
        filament_json = profile_paths.get(filament_preset) or default_fila
        filament2_json = profile_paths.get(sec_filament_preset) or default_fila or filament_json
        if filament_json is None:
            raise RuntimeError("No flattened filament profile available for BambuStudio.")

        if mode_norm == "two_part":
            dual_proc = _write_dual_process_profile(
                process_json,
                work_dir / "process_dual.json",
                hex1=hex1,
                hex2=hex2,
                fila1_json=filament_json,
                fila2_json=filament2_json or filament_json,
                wipe_tower_xy=asm_info["wipe_tower_xy"] if asm_info else (210, 210),
                enable_prime_tower=True,
            )
            filaments_arg = f"{filament_json};{filament2_json or filament_json}"
            extra_flags = ["--allow-multicolor-oneplate", "--arrange", "0"]
            rc, stdout, stderr, result_json = _run_bambu_cmd(
                dual_proc, filaments_arg, extra_flags, slice_targets
            )
            if rc != 0 and isinstance(result_json, dict) and result_json.get("return_code") == -102:
                # Retry once without prime tower if large multi-part assembly collides with tower zone
                dual_proc_nopt = _write_dual_process_profile(
                    process_json,
                    work_dir / "process_dual_nopt.json",
                    hex1=hex1,
                    hex2=hex2,
                    fila1_json=filament_json,
                    fila2_json=filament2_json or filament_json,
                    enable_prime_tower=False,
                )
                rc, stdout, stderr, result_json = _run_bambu_cmd(
                    dual_proc_nopt, filaments_arg, extra_flags, slice_targets
                )
        elif mode_norm == "layer_swap" and swap_z is not None:
            filaments_arg = f"{filament_json};{filament2_json or filament_json}"
            all_stl_inputs = bool(all_inputs) and all(
                p.is_file() and p.suffix.lower() == ".stl" for p in all_inputs
            )
            if all_stl_inputs:
                swap_3mf = work_dir / "layer_swap_assembly.3mf"
                swap_info = build_layer_swap_3mf(all_inputs, swap_z, swap_3mf)
                clamped_swap_z = swap_info.get("swap_z_mm")
                if isinstance(clamped_swap_z, (int, float)) and clamped_swap_z > 0:
                    swap_z = round(float(clamped_swap_z), 2)
                    swap_layer = max(2, int(round(swap_z / 0.2)))
                    custom_gcode_xml = build_custom_gcode_per_layer_xml(
                        swap_z, color_hex=hex2, extruder=2
                    )
                dual_proc = _write_dual_process_profile(
                    process_json,
                    work_dir / "process_layer_swap.json",
                    hex1=hex1,
                    hex2=hex2,
                    fila1_json=filament_json,
                    fila2_json=filament2_json or filament_json,
                    wipe_tower_xy=swap_info["wipe_tower_xy"],
                    enable_prime_tower=True,
                )
                extra_flags = ["--allow-multicolor-oneplate", "--arrange", "0"]
                rc, stdout, stderr, result_json = _run_bambu_cmd(
                    dual_proc, filaments_arg, extra_flags, [swap_3mf]
                )
                if rc != 0 and isinstance(result_json, dict) and result_json.get("return_code") == -102:
                    dual_proc_nopt = _write_dual_process_profile(
                        process_json,
                        work_dir / "process_layer_swap_nopt.json",
                        hex1=hex1,
                        hex2=hex2,
                        fila1_json=filament_json,
                        fila2_json=filament2_json or filament_json,
                        enable_prime_tower=False,
                    )
                    rc, stdout, stderr, result_json = _run_bambu_cmd(
                        dual_proc_nopt, filaments_arg, extra_flags, [swap_3mf]
                    )
            else:
                dual_proc = _write_dual_process_profile(
                    process_json,
                    work_dir / "process_layer_swap.json",
                    hex1=hex1,
                    hex2=hex2,
                    fila1_json=filament_json,
                    fila2_json=filament2_json or filament_json,
                    enable_prime_tower=False,
                )
                cg_json_path = work_dir / "custom_gcodes.json"
                cg_json_path.write_text(
                    json.dumps(build_custom_gcode_cli_json(swap_z, color_hex=hex2, extruder=2)),
                    encoding="utf-8",
                )
                extra_flags = [
                    "--load-custom-gcodes", str(cg_json_path),
                    "--orient", "1",
                    "--arrange", "1",
                ]
                rc, stdout, stderr, result_json = _run_bambu_cmd(
                    dual_proc, filaments_arg, extra_flags, slice_targets
                )
                if rc != 0 and any(
                    tok in f"{stderr} {stdout}".lower()
                    for tok in ("load-custom-gcodes", "unrecognised option", "unknown option")
                ):
                    rc, stdout, stderr, result_json = _run_bambu_cmd(
                        dual_proc,
                        filaments_arg,
                        ["--orient", "1", "--arrange", "1"],
                        slice_targets,
                    )
        else:
            extra_flags = ["--orient", "1", "--arrange", "1"]
            rc, stdout, stderr, result_json = _run_bambu_cmd(
                process_json, str(filament_json), extra_flags, slice_targets
            )
            if rc != 0 and _is_bed_placement_error(result_json, stderr, stdout):
                # Fallback 1: keep uploaded orientation and disable X2D prime tower for single-color.
                single_proc_nopt = _write_single_process_override(
                    process_json,
                    work_dir / "process_single_nopt.json",
                    disable_prime_tower=True,
                    disable_brim=False,
                )
                rc, stdout, stderr, result_json = _run_bambu_cmd(
                    single_proc_nopt,
                    str(filament_json),
                    ["--orient", "0", "--arrange", "1"],
                    slice_targets,
                )
            if rc != 0 and _is_bed_placement_error(result_json, stderr, stdout):
                # Fallback 2: disable brim & prime tower, and for a single STL center/fit
                # inside X2D's right-extruder [20.5..256] x [0..256] printable zone directly.
                single_proc_nobrim = _write_single_process_override(
                    process_json,
                    work_dir / "process_single_nobrim.json",
                    disable_prime_tower=True,
                    disable_brim=True,
                )
                if len(slice_targets) == 1 and slice_targets[0].suffix.lower() == ".stl":
                    centered_stl = work_dir / f"{slice_targets[0].stem}_x2d_bed.stl"
                    placed_meta = _center_stl_for_x2d_bed(slice_targets[0], centered_stl)
                    if placed_meta is not None:
                        LOG.info(
                            "Retrying tight-fit STL %s centered on X2D bed (span=%s, rot90=%s, center=%s)...",
                            slice_targets[0].name,
                            placed_meta["placed_span_mm"],
                            placed_meta["rotated_z_90"],
                            placed_meta["center_xy"],
                        )
                        rc, stdout, stderr, result_json = _run_bambu_cmd(
                            single_proc_nobrim,
                            str(filament_json),
                            ["--orient", "0", "--arrange", "0"],
                            [centered_stl],
                        )
                else:
                    rc, stdout, stderr, result_json = _run_bambu_cmd(
                        single_proc_nobrim,
                        str(filament_json),
                        ["--orient", "0", "--arrange", "1"],
                        slice_targets,
                    )

    if rc != 0:
        msg = _friendly_slicer_error(result_json, stderr, stdout, rc)
        permanent_fail = _is_permanent_slice_error(result_json, stderr, stdout)
        raw_rc_code = result_json.get("return_code") if isinstance(result_json, dict) else None
        raw_err_str = str(result_json.get("error_string") or "").strip()[:160] if isinstance(result_json, dict) else ""
        if raw_rc_code is not None or raw_err_str:
            LOG.warning(
                "Slicer CLI diagnostic (rc=%s, return_code=%s, error_string=%r)",
                rc, raw_rc_code, raw_err_str,
            )
        fallback_png = _render_job_preview_png(
            input_path=input_path,
            all_inputs=all_inputs,
            mode_norm=mode_norm,
            material=material,
            rgb1=rgb1,
            rgb2=rgb2,
            swap_z=swap_z,
            secondary_input_path=secondary_input_path,
            total_instances=total_instances,
            raw_3mf=None,
        )
        err_pf: dict[str, Any] = {
            "ok": False,
            "sliced": False,
            "estimated": False,
            "slice_failed": True,
            "slice_error": msg,
            "slicer_name": slicer_name,
            "filament_type": filament_type,
            "printer_model": DEFAULT_PRINTER_MODEL,
            "warnings": [msg],
            "auto_overnight": False,
        }
        if mode_norm != "single":
            err_pf["color_mode"] = mode_norm
        return {
            "ok": False,
            "error": msg,
            "permanent_failure": permanent_fail,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "sliced_3mf_path": None,
            "preview_png": fallback_png,
            "preflight": err_pf,
        }

    # Extract metrics from result.json, Metadata/slice_info.config, and G-code header
    est_seconds: int | None = None
    weight_g: float | None = None
    layer_count: int | None = None
    detected_slicer = slicer_name
    detected_ftype = filament_type
    used_filament_count = 0
    warnings: list[str] = []
    support_generated = False

    if isinstance(result_json, dict):
        plates = [p for p in (result_json.get("sliced_plates") or []) if isinstance(p, dict)]
        if plates:
            plate_est_sum = 0
            plate_weight_sum = 0.0
            plate_fil_ids: set[str] = set()
            max_plate_fils = 0
            for plate_item in plates:
                pred = plate_item.get("total_predication") or plate_item.get("main_predication")
                if isinstance(pred, (int, float)) and pred > 0:
                    plate_est_sum += int(round(pred))
                fils = plate_item.get("filaments") or []
                if isinstance(fils, list):
                    valid_fils = [f for f in fils if isinstance(f, dict)]
                    max_plate_fils = max(max_plate_fils, len(valid_fils))
                    for f in valid_fils:
                        fid = str(f.get("id") or "").strip()
                        if fid:
                            plate_fil_ids.add(fid)
                        plate_weight_sum += max(0.0, float(f.get("total_used_g") or 0.0))
                times_info = plate_item.get("times") or {}
                if isinstance(times_info, dict) and (times_info.get("support_toolpath_time") or 0) > 0:
                    support_generated = True
                wmsg = str(plate_item.get("warning_message") or "").strip()[:220]
                if wmsg and wmsg not in warnings:
                    warnings.append(wmsg)
            if plate_est_sum > 0:
                est_seconds = plate_est_sum
            if plate_weight_sum > 0:
                weight_g = round(plate_weight_sum, 1)
            plate_fil_count = len(plate_fil_ids) if plate_fil_ids else max_plate_fils
            used_filament_count = max(used_filament_count, plate_fil_count)

    if raw_3mf.is_file():
        with zipfile.ZipFile(raw_3mf, "r") as zf:
            if "Metadata/slice_info.config" in zf.namelist():
                si = parse_slice_info_xml(zf.read("Metadata/slice_info.config"))
                if est_seconds is None and si["est_seconds"]:
                    est_seconds = si["est_seconds"]
                if weight_g is None and si["weight_g"]:
                    weight_g = round(si["weight_g"], 1)
                if si["layer_count"]:
                    layer_count = si["layer_count"]
                if si["filament_type"]:
                    detected_ftype = si["filament_type"]
                if si.get("filament_count"):
                    used_filament_count = max(used_filament_count, int(si["filament_count"]))
                if si["slicer_version"] and " " not in detected_slicer:
                    detected_slicer = f"{detected_slicer} {si['slicer_version']}"

            gc_est_sum = 0
            gc_weight_sum = 0.0
            for name in sorted(zf.namelist()):
                if name.endswith(".gcode"):
                    gc_metrics = parse_gcode_header_metrics(zf.read(name).decode("utf-8", errors="replace"))
                    if gc_metrics["est_seconds"]:
                        gc_est_sum += int(gc_metrics["est_seconds"])
                    if gc_metrics["weight_g"]:
                        gc_weight_sum += float(gc_metrics["weight_g"])
                    if gc_metrics["layer_count"]:
                        layer_count = max(int(layer_count or 0), int(gc_metrics["layer_count"]))
                    if gc_metrics["slicer_name"]:
                        detected_slicer = gc_metrics["slicer_name"]
            if est_seconds is None and gc_est_sum > 0:
                est_seconds = gc_est_sum
            if weight_g is None and gc_weight_sum > 0:
                weight_g = round(gc_weight_sum, 1)
    elif gcode_path.is_file():
        gc_metrics = parse_gcode_header_metrics(gcode_path.read_text(encoding="utf-8", errors="replace"))
        est_seconds = est_seconds or gc_metrics["est_seconds"]
        if weight_g is None and gc_metrics["weight_g"]:
            weight_g = round(gc_metrics["weight_g"], 1)
        layer_count = layer_count or gc_metrics["layer_count"]
        if gc_metrics["slicer_name"]:
            detected_slicer = gc_metrics["slicer_name"]

    if est_seconds is None or est_seconds <= 0:
        msg = "Slicer completed but produced no valid print time estimate."
        fallback_png = _render_job_preview_png(
            input_path=input_path,
            all_inputs=all_inputs,
            mode_norm=mode_norm,
            material=material,
            rgb1=rgb1,
            rgb2=rgb2,
            swap_z=swap_z,
            secondary_input_path=secondary_input_path,
            total_instances=total_instances,
            raw_3mf=raw_3mf if raw_3mf.is_file() else None,
        )
        return {
            "ok": False,
            "error": msg,
            "permanent_failure": False,
            "elapsed_ms": int((time.monotonic() - t0) * 1000),
            "sliced_3mf_path": None,
            "preview_png": fallback_png,
            "preflight": {
                "ok": False,
                "sliced": False,
                "estimated": False,
                "slice_failed": True,
                "slice_error": msg,
                "slicer_name": detected_slicer,
                "filament_type": detected_ftype,
                "printer_model": DEFAULT_PRINTER_MODEL,
                "warnings": [msg],
                "auto_overnight": False,
            },
        }

    # For layer_swap, add calibrated AMS swap overhead (+2 min, +2.5 g flush) if
    # BambuStudio sliced as a single-extruder toolpath without accounting for swap,
    # and mark the result estimated so staff verify the swap before printing.
    layer_swap_fallback = mode_norm == "layer_swap" and used_filament_count < 2
    if layer_swap_fallback:
        est_seconds += 120
        weight_g = round((weight_g or 0.0) + 2.5, 1)
        warnings.append(
            "Layer color swap fell back to single-extruder slicing; verify swap height and second filament in Bambu Studio before printing."
        )

    est_minutes = min(4320, max(1, (est_seconds + 59) // 60))
    if weight_g is not None:
        weight_g = max(0.1, round(float(weight_g), 1))
    else:
        weight_g = 0.0

    auto_overnight = est_minutes > daytime_cap_minutes
    if auto_overnight:
        hrs, mins = divmod(est_minutes, 60)
        warnings.append(
            f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
        )
    if support_generated:
        warnings.append("Auto tree supports enabled for detected overhangs.")

    # Render isometric shaded PNG preview (two-tone for layer_swap / two_part, packed for multi-STL / copies)
    rendered_png = _render_job_preview_png(
        input_path=input_path,
        all_inputs=all_inputs,
        mode_norm=mode_norm,
        material=material,
        rgb1=rgb1,
        rgb2=rgb2,
        swap_z=swap_z,
        secondary_input_path=secondary_input_path,
        total_instances=total_instances,
        raw_3mf=raw_3mf if raw_3mf.is_file() else None,
    )

    final_preview: bytes | None = rendered_png
    out_3mf_path: Path | None = None
    if raw_3mf.is_file():
        final_preview = postprocess_3mf(
            raw_3mf,
            final_3mf,
            preview_png=rendered_png,
            printer_settings_id=DEFAULT_MACHINE_PRESET,
            custom_gcode_xml=custom_gcode_xml if used_filament_count < 2 else None,
        )
        out_3mf_path = final_3mf

    final_ftype = detected_ftype or filament_type
    if mode_norm in ("layer_swap", "two_part") and sec_filament_type and sec_filament_type not in final_ftype:
        final_ftype = f"{final_ftype}, {sec_filament_type}"

    preflight: dict[str, Any] = {
        "ok": True,
        "sliced": True,
        "estimated": bool(layer_swap_fallback),
        "slicer_name": detected_slicer,
        "est_minutes": est_minutes,
        "weight_g": weight_g,
        "layer_count": int(layer_count or 0),
        "filament_type": final_ftype,
        "printer_model": DEFAULT_PRINTER_MODEL,
        "copies": copies_per_input[0],
        "total_copies": total_instances,
        "warnings": warnings,
        "auto_overnight": auto_overnight,
    }
    if total_instances > 1 and mode_norm != "two_part":
        preflight["part_count"] = total_instances
    if mode_norm == "layer_swap":
        preflight["color_mode"] = "layer_swap"
        if swap_z is not None:
            preflight["color_swap_z_mm"] = swap_z
        if swap_layer is not None:
            preflight["swap_layer"] = swap_layer
        colors = [c for c in (primary_mat, sec_mat) if c]
        if colors:
            preflight["colors"] = colors
    elif mode_norm == "two_part":
        preflight["color_mode"] = "two_part"
        colors = [c for c in (primary_mat, sec_mat) if c]
        if colors:
            preflight["colors"] = colors

    return {
        "ok": True,
        "error": None,
        "elapsed_ms": int((time.monotonic() - t0) * 1000),
        "sliced_3mf_path": out_3mf_path,
        "preview_png": final_preview,
        "preflight": preflight,
    }


# ---------------------------------------------------------------------------
# Multipart encoder & HTTP client
# ---------------------------------------------------------------------------

def build_multipart_body(
    fields: dict[str, str],
    files: list[tuple[str, str, str, bytes]],
    *,
    boundary: str | None = None,
) -> tuple[str, bytes]:
    """
    Build an RFC 7578 multipart/form-data payload in pure stdlib.

    `files` is a list of `(field_name, filename, content_type, data_bytes)`.
    """
    bnd = boundary or f"----MuszSlicer{secrets.token_hex(12)}"
    chunks: list[bytes] = []
    b_bnd = bnd.encode("ascii")

    for name, value in fields.items():
        chunks.append(b"--" + b_bnd + b"\r\n")
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("utf-8"))
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")

    for field_name, filename, content_type, data in files:
        safe_fn = re.sub(r'["\r\n\\]', "_", filename) or "file.bin"
        chunks.append(b"--" + b_bnd + b"\r\n")
        chunks.append(
            f'Content-Disposition: form-data; name="{field_name}"; filename="{safe_fn}"\r\n'.encode("utf-8")
        )
        chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode("ascii"))
        chunks.append(data)
        chunks.append(b"\r\n")

    chunks.append(b"--" + b_bnd + b"--\r\n")
    return f"multipart/form-data; boundary={bnd}", b"".join(chunks)


class StationClient:
    """Pure-stdlib HTTPS client for Print Station slicer endpoints."""

    def __init__(
        self,
        base_url: str,
        proxy_key: str,
        snapshot_token: str = "",
        *,
        slicer_token: str = "",
        timeout: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self._proxy_key = proxy_key.strip()
        self._slicer_token = (slicer_token or snapshot_token or "").strip()
        self._snapshot_token = self._slicer_token
        self.timeout = timeout
        self._secrets = (self._proxy_key, self._slicer_token)

    def _auth_headers(self) -> dict[str, str]:
        headers = {
            "X-Slicer-Token": self._slicer_token,
            "User-Agent": "musz-slice-worker/1.0",
        }
        if self._proxy_key:
            headers["X-Mu-Machines-Key"] = self._proxy_key
        return headers

    def fetch_pending(self) -> list[dict[str, Any]]:
        url = f"{self.base_url}/api/admin/slicer/pending"
        req = urllib.request.Request(url, method="GET", headers=self._auth_headers())
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                data = json.loads(raw) if raw else {}
                jobs = data.get("jobs")
                return jobs if isinstance(jobs, list) else []
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:200]
            raise RuntimeError(
                redact_secrets(f"GET pending failed HTTP {exc.code}: {body}", self._secrets)
            ) from None
        except Exception as exc:
            raise RuntimeError(redact_secrets(f"GET pending failed: {exc}", self._secrets)) from None

    def _download_endpoint(
        self,
        url_path: str,
        label: str,
        dest_path: Path,
        *,
        max_bytes: int = MAX_FILE_BYTES,
    ) -> int:
        url = f"{self.base_url}{url_path}"
        req = urllib.request.Request(url, method="GET", headers=self._auth_headers())
        written = 0
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 60)) as resp:
                cl = resp.headers.get("Content-Length")
                if cl and cl.isdigit() and int(cl) > max_bytes:
                    raise ValueError(f"{label} exceeds {max_bytes // (1024 * 1024)} MB limit ({int(cl)} bytes).")
                with open(dest_path, "wb") as fh:
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        written += len(chunk)
                        if written > max_bytes:
                            raise ValueError(f"{label} exceeds {max_bytes // (1024 * 1024)} MB limit.")
                        fh.write(chunk)
            if written == 0:
                raise ValueError(f"Downloaded {label.lower()} is empty.")
            return written
        except ValueError:
            raise
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", errors="replace")[:200]
            raise RuntimeError(
                redact_secrets(f"GET {label} failed HTTP {exc.code}: {body}", self._secrets)
            ) from None
        except Exception as exc:
            raise RuntimeError(redact_secrets(f"GET {label} failed: {exc}", self._secrets)) from None

    def download_job_file(self, job_id: int, dest_path: Path, *, max_bytes: int = MAX_FILE_BYTES) -> int:
        return self._download_endpoint(
            f"/api/admin/slicer/jobs/{job_id}/file",
            f"Job {job_id} file",
            dest_path,
            max_bytes=max_bytes,
        )

    def download_secondary_file(self, job_id: int, dest_path: Path, *, max_bytes: int = MAX_FILE_BYTES) -> int:
        return self._download_endpoint(
            f"/api/admin/slicer/jobs/{job_id}/file2",
            f"Job {job_id} secondary file",
            dest_path,
            max_bytes=max_bytes,
        )

    def download_job_file_by_index(
        self,
        job_id: int,
        index: int,
        dest_path: Path,
        *,
        max_bytes: int = MAX_FILE_BYTES,
    ) -> int:
        return self._download_endpoint(
            f"/api/admin/slicer/jobs/{job_id}/files/{int(index)}",
            f"Job {job_id} file #{int(index)}",
            dest_path,
            max_bytes=max_bytes,
        )

    def upload_result(
        self,
        job_id: int,
        preflight: dict[str, Any],
        *,
        sliced_3mf_path: Path | None = None,
        sliced_filename: str | None = None,
        preview_png: bytes | None = None,
        upload_digest: str = "",
    ) -> dict[str, Any]:
        url = f"{self.base_url}/api/admin/slicer/jobs/{job_id}/result"
        files: list[tuple[str, str, str, bytes]] = []
        pf_copy = dict(preflight)

        if sliced_3mf_path is not None and sliced_3mf_path.is_file():
            sf_bytes = sliced_3mf_path.read_bytes()
            if len(sf_bytes) + (len(preview_png) if preview_png else 0) <= MAX_MULTIPART_BYTES:
                files.append((
                    "sliced_file",
                    sliced_filename or "sliced.3mf",
                    "model/3mf",
                    sf_bytes,
                ))
            else:
                msg = (
                    f"Sliced .3mf ({len(sf_bytes) / (1024 * 1024):.1f} MB) exceeded "
                    f"{MAX_MULTIPART_BYTES // (1024 * 1024)} MB upload cap; slice locally in Bambu Studio."
                )
                warns = list(pf_copy.get("warnings") or [])
                warns.append(msg)
                pf_copy["warnings"] = warns
                pf_copy["ok"] = False
                pf_copy["sliced"] = False
                pf_copy["slice_failed"] = True
                pf_copy["slice_terminal"] = True
                pf_copy["slice_error"] = msg
                if upload_digest:
                    pf_copy["slice_terminal_digest"] = upload_digest

        if preview_png and preview_png.startswith(PNG_MAGIC) and len(preview_png) <= MAX_PREVIEW_BYTES:
            files.append(("preview_png", "plate_1.png", "image/png", preview_png))

        ctype, body = build_multipart_body(
            {"preflight_json": json.dumps(pf_copy, ensure_ascii=False)},
            files,
        )
        headers = self._auth_headers()
        headers["Content-Type"] = ctype
        headers["Content-Length"] = str(len(body))

        req = urllib.request.Request(url, data=body, method="POST", headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=max(self.timeout, 90)) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw else {"ok": True}
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")[:200]
            raise RuntimeError(
                redact_secrets(f"POST job {job_id} result failed HTTP {exc.code}: {err_body}", self._secrets)
            ) from None
        except Exception as exc:
            raise RuntimeError(redact_secrets(f"POST job {job_id} result failed: {exc}", self._secrets)) from None


# ---------------------------------------------------------------------------
# Worker loop & cooldown state
# ---------------------------------------------------------------------------

def _safe_input_filename(raw_name: str | None, job_id: int) -> str:
    base = Path(str(raw_name or f"job_{job_id}.stl")).name
    ext = Path(base).suffix.lower()
    if ext not in ALLOWED_INPUT_EXTS:
        ext = ".stl"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(base).stem).strip("._") or f"job_{job_id}"
    return f"{stem[:64]}{ext}"


def _make_sliced_filename(raw_name: str | None, code: str | None, job_id: int) -> str:
    stem = Path(str(raw_name or f"job_{job_id}")).stem
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._") or f"job_{job_id}"
    prefix = re.sub(r"[^A-Za-z0-9-]+", "", str(code or ""))
    if prefix:
        return f"{prefix}_{stem[:48]}_X2D.3mf"
    return f"{stem[:56]}_X2D.3mf"


class SliceWorker:
    """Polls Print Station pending queue, slices jobs, and uploads results."""

    def __init__(
        self,
        client: StationClient,
        *,
        slicer_bin: Path,
        profile_paths: dict[str, Path],
        slicer_name: str,
        slicer_mode: str = "bambu",
        slice_timeout: int = 180,
        daytime_cap_minutes: int = DEFAULT_DAYTIME_CAP_MINUTES,
        max_failures_per_job: int = 3,
        failure_cooldown_sec: int = 3600,
    ) -> None:
        self.client = client
        self.slicer_bin = slicer_bin
        self.profile_paths = profile_paths
        self.slicer_name = slicer_name
        self.slicer_mode = slicer_mode
        self.slice_timeout = slice_timeout
        self.daytime_cap_minutes = daytime_cap_minutes
        self.max_failures_per_job = max(1, int(max_failures_per_job))
        self.failure_cooldown_sec = max(60, int(failure_cooldown_sec))
        # job_id -> (failure_count, next_retry_monotonic, is_terminal)
        self._failures: dict[int, tuple[int, float, bool]] = {}
        self._last_job_outcome: str = ""
        self.last_cooldown_skipped: int = 0

    def process_job(self, job: dict[str, Any]) -> bool:
        job_id = int(job["id"])
        code = str(job.get("code") or f"#{job_id}")
        material = str(job.get("material") or "PLA")
        file_name = str(job.get("file_name") or f"job_{job_id}.stl")
        color_mode = str(job.get("color_mode") or "single").strip().lower() or "single"
        secondary_material = str(job.get("secondary_material") or "").strip()
        raw_swap_z = job.get("color_swap_z_mm")
        color_swap_z_mm = float(raw_swap_z) if raw_swap_z is not None else None
        has_secondary_file = bool(job.get("has_secondary_file"))
        secondary_file_name = str(job.get("secondary_file_name") or f"job_{job_id}_part2.stl")
        files_meta = job.get("files") if isinstance(job.get("files"), list) else []
        raw_fc = job.get("file_count")
        file_count = int(raw_fc) if isinstance(raw_fc, int) and raw_fc > 0 else max(1, len(files_meta))
        raw_primary_copies = job.get("copies")
        primary_copies = (
            max(1, min(20, int(raw_primary_copies)))
            if isinstance(raw_primary_copies, int) and not isinstance(raw_primary_copies, bool) and raw_primary_copies >= 1
            else 1
        )
        upload_digest = str(job.get("upload_digest") or "").strip()
        job_has_preview = bool(job.get("has_preview"))

        now = time.monotonic()
        fail_count, retry_after, is_terminal = self._failures.get(job_id, (0, 0.0, False))
        if is_terminal or retry_after > now:
            self._last_job_outcome = "skipped_cooldown"
            return False

        in_name = _safe_input_filename(file_name, job_id)
        out_name = _make_sliced_filename(file_name, code, job_id)

        with tempfile.TemporaryDirectory(prefix=f"musz_slice_{job_id}_") as tmp_str:
            work_dir = Path(tmp_str)
            in_path = work_dir / f"part1_{in_name}"
            in_path2: Path | None = None
            extra_in_paths: list[Path] = []
            input_copies_list: list[int] = [primary_copies]
            size = 0

            if color_mode != "two_part" and file_count > 1:
                download_specs: list[tuple[int, str, int]] = []
                if files_meta:
                    for item in files_meta:
                        if isinstance(item, dict) and isinstance(item.get("index"), int):
                            raw_cp = item.get("copies")
                            cp_val = (
                                max(1, min(20, int(raw_cp)))
                                if isinstance(raw_cp, int) and not isinstance(raw_cp, bool) and raw_cp >= 1
                                else 1
                            )
                            download_specs.append((
                                int(item["index"]),
                                str(item.get("file_name") or f"job_{job_id}_part{item['index']}.stl"),
                                cp_val,
                            ))
                    download_specs.sort(key=lambda tup: tup[0])
                if not download_specs:
                    download_specs = [
                        (idx, file_name if idx == 0 else f"job_{job_id}_part{idx}.stl", primary_copies if idx == 0 else 1)
                        for idx in range(file_count)
                    ]

                downloaded_paths: list[Path] = []
                downloaded_copies: list[int] = []
                try:
                    for idx, raw_fn, cp_val in download_specs:
                        part_dest = work_dir / f"part{idx:02d}_{_safe_input_filename(raw_fn, job_id)}"
                        part_sz = self.client.download_job_file_by_index(job_id, idx, part_dest)
                        size += part_sz
                        if size > MAX_FILE_BYTES:
                            raise ValueError(
                                f"Job {job_id} combined multi-STL files exceed {MAX_FILE_BYTES // (1024 * 1024)} MB limit."
                            )
                        downloaded_paths.append(part_dest)
                        downloaded_copies.append(cp_val)
                except ValueError as exc:
                    LOG.warning("Job %s (%s) multi-STL file rejected: %s", job_id, code, exc)
                    new_count, became_terminal = self._record_failure(job_id, permanent=True)
                    self._report_failure_warning(
                        job_id, str(exc), material,
                        attempts=new_count, terminal=became_terminal, upload_digest=upload_digest,
                    )
                    self._last_job_outcome = "failed"
                    return False

                in_path = downloaded_paths[0]
                extra_in_paths = downloaded_paths[1:]
                input_copies_list = downloaded_copies
            else:
                if files_meta and isinstance(files_meta[0], dict):
                    raw_c0 = files_meta[0].get("copies")
                    if isinstance(raw_c0, int) and not isinstance(raw_c0, bool) and raw_c0 >= 1:
                        primary_copies = max(1, min(20, int(raw_c0)))
                        input_copies_list = [primary_copies]
                try:
                    size = self.client.download_job_file(job_id, in_path)
                except ValueError as exc:
                    # Permanent size / empty-file issue
                    LOG.warning("Job %s (%s) file rejected: %s", job_id, code, exc)
                    new_count, became_terminal = self._record_failure(job_id, permanent=True)
                    self._report_failure_warning(
                        job_id, str(exc), material,
                        attempts=new_count, terminal=became_terminal, upload_digest=upload_digest,
                    )
                    self._last_job_outcome = "failed"
                    return False

                if color_mode == "two_part":
                    if not has_secondary_file:
                        msg = "Two-part dual-color job is missing its second STL file."
                        LOG.warning("Job %s (%s): %s", job_id, code, msg)
                        new_count, became_terminal = self._record_failure(job_id, permanent=True)
                        self._report_failure_warning(
                            job_id, msg, material,
                            attempts=new_count, terminal=became_terminal, upload_digest=upload_digest,
                        )
                        self._last_job_outcome = "failed"
                        return False
                    sec_in_name = f"part2_{_safe_input_filename(secondary_file_name, job_id)}"
                    in_path2 = work_dir / sec_in_name
                    try:
                        size2 = self.client.download_secondary_file(job_id, in_path2)
                        size += size2
                    except ValueError as exc:
                        LOG.warning("Job %s (%s) secondary file rejected: %s", job_id, code, exc)
                        new_count, became_terminal = self._record_failure(job_id, permanent=True)
                        self._report_failure_warning(
                            job_id, str(exc), material,
                            attempts=new_count, terminal=became_terminal, upload_digest=upload_digest,
                        )
                        self._last_job_outcome = "failed"
                        return False

            total_cp = sum(input_copies_list) if color_mode != "two_part" else primary_copies
            LOG.info(
                "Slicing job %s (%s, %s, mode=%s, files=%d, copies=%d, %d bytes)...",
                job_id, code, material, color_mode, 1 + len(extra_in_paths) + (1 if in_path2 else 0), total_cp, size,
            )
            try:
                res = slice_job_file(
                    in_path,
                    work_dir,
                    material=material,
                    slicer_bin=self.slicer_bin,
                    profile_paths=self.profile_paths,
                    slicer_name=self.slicer_name,
                    slicer_mode=self.slicer_mode,
                    timeout=self.slice_timeout,
                    daytime_cap_minutes=self.daytime_cap_minutes,
                    color_mode=color_mode,
                    secondary_material=secondary_material,
                    color_swap_z_mm=color_swap_z_mm,
                    secondary_input_path=in_path2,
                    extra_input_paths=extra_in_paths or None,
                    input_copies=input_copies_list,
                    copies=primary_copies,
                )
            except TimeoutError as exc:
                LOG.warning("Job %s (%s) timed out: %s", job_id, code, exc)
                new_count, became_terminal = self._record_failure(job_id, permanent=False)
                primary_mat, sec_mat = split_primary_secondary_material(material, secondary_material)
                fallback_png = _render_job_preview_png(
                    input_path=in_path,
                    all_inputs=[in_path, *extra_in_paths],
                    mode_norm=color_mode,
                    material=material,
                    rgb1=pick_material_rgb(primary_mat),
                    rgb2=pick_material_rgb(sec_mat or "White"),
                    swap_z=round(float(color_swap_z_mm), 2) if color_swap_z_mm is not None else None,
                    secondary_input_path=in_path2,
                    total_instances=total_cp,
                    raw_3mf=None,
                )
                self._report_failure_warning(
                    job_id,
                    str(exc),
                    material,
                    preview_png=fallback_png,
                    attempts=new_count,
                    terminal=became_terminal,
                    upload_digest=upload_digest,
                )
                self._last_job_outcome = "failed"
                return False
            except ValueError as exc:
                LOG.warning("Job %s (%s) invalid mesh or geometry: %s", job_id, code, exc)
                new_count, became_terminal = self._record_failure(job_id, permanent=True)
                self._report_failure_warning(
                    job_id,
                    str(exc),
                    material,
                    attempts=new_count,
                    terminal=became_terminal,
                    upload_digest=upload_digest,
                )
                self._last_job_outcome = "failed"
                return False

            if not res["ok"]:
                is_perm = bool(res.get("permanent_failure"))
                new_count, became_terminal = self._record_failure(job_id, permanent=is_perm)
                preview_png = res.get("preview_png")
                LOG.warning(
                    "Job %s (%s) slice failed (%dms, attempt=%d, terminal=%s, preview=%s): %s",
                    job_id,
                    code,
                    res["elapsed_ms"],
                    new_count,
                    "yes" if became_terminal else "no",
                    "yes" if preview_png else "no",
                    res["error"],
                )
                if fail_count == 0 or became_terminal or (preview_png and not job_has_preview):
                    pf_fail = dict(res["preflight"])
                    pf_fail["slice_failed"] = True
                    pf_fail["slice_error"] = str(res.get("error") or "")
                    pf_fail["slice_attempts"] = new_count
                    pf_fail["slice_failed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
                    if became_terminal:
                        pf_fail["slice_terminal"] = True
                        if upload_digest:
                            pf_fail["slice_terminal_digest"] = upload_digest
                    try:
                        self.client.upload_result(
                            job_id,
                            pf_fail,
                            preview_png=preview_png,
                        )
                    except Exception as up_exc:
                        LOG.warning("Could not upload failure notice for job %s: %s", job_id, up_exc)
                self._last_job_outcome = "failed"
                return False

            pf = res["preflight"]
            upload_kwargs: dict[str, Any] = {
                "sliced_3mf_path": res["sliced_3mf_path"],
                "sliced_filename": out_name,
                "preview_png": res["preview_png"],
            }
            if upload_digest:
                upload_kwargs["upload_digest"] = upload_digest
            self.client.upload_result(
                job_id,
                pf,
                **upload_kwargs,
            )
            self._failures.pop(job_id, None)
            self._last_job_outcome = "sliced"
            LOG.info(
                "Sliced job %s (%s) in %dms: %d min, %.1fg %s, %d layers (preview=%s, 3mf=%s)",
                job_id,
                code,
                res["elapsed_ms"],
                pf["est_minutes"],
                pf["weight_g"],
                pf["filament_type"],
                pf["layer_count"],
                "yes" if res["preview_png"] else "no",
                "yes" if res["sliced_3mf_path"] else "no",
            )
            return True

    def _record_failure(self, job_id: int, *, permanent: bool) -> tuple[int, bool]:
        count, _, _ = self._failures.get(job_id, (0, 0.0, False))
        count += 1
        terminal = bool(permanent or count >= self.max_failures_per_job)
        if terminal:
            retry_at = float("inf")
        else:
            # Escalating bounded cooldown: 60s -> 600s -> failure_cooldown_sec
            delay = min(self.failure_cooldown_sec, 60 * (10 ** max(0, count - 1)))
            retry_at = time.monotonic() + delay
        self._failures[job_id] = (count, retry_at, terminal)
        return count, terminal

    def _report_failure_warning(
        self,
        job_id: int,
        message: str,
        material: str,
        *,
        preview_png: bytes | None = None,
        attempts: int = 1,
        terminal: bool = False,
        upload_digest: str = "",
    ) -> None:
        ftype, _ = resolve_material_preset(material)
        pf: dict[str, Any] = {
            "ok": False,
            "sliced": False,
            "estimated": False,
            "slice_failed": True,
            "slice_error": message,
            "slice_attempts": attempts,
            "slice_failed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "slicer_name": self.slicer_name,
            "filament_type": ftype,
            "printer_model": DEFAULT_PRINTER_MODEL,
            "warnings": [message],
            "auto_overnight": False,
        }
        if terminal:
            pf["slice_terminal"] = True
            if upload_digest:
                pf["slice_terminal_digest"] = upload_digest
        try:
            self.client.upload_result(job_id, pf, preview_png=preview_png)
        except Exception as exc:
            LOG.warning("Could not post warning for job %s: %s", job_id, exc)

    def poll_once(self) -> tuple[int, int]:
        """Run one poll cycle. Returns `(processed_ok, attempted_failed)`.
        Jobs quietly skipped in cooldown/terminal state are tracked in
        `self.last_cooldown_skipped` and do NOT spam poll logs every 5s.
        """
        pending = self.client.fetch_pending()
        self.last_cooldown_skipped = 0
        if not pending:
            return 0, 0
        # Prune stale failure entries for jobs no longer pending
        active_ids = {int(j["id"]) for j in pending if "id" in j}
        for old_id in list(self._failures):
            if old_id not in active_ids:
                self._failures.pop(old_id, None)

        ok_n = 0
        failed_n = 0
        for job in pending:
            try:
                self._last_job_outcome = ""
                if self.process_job(job):
                    ok_n += 1
                elif self._last_job_outcome == "skipped_cooldown":
                    self.last_cooldown_skipped += 1
                else:
                    failed_n += 1
            except Exception as exc:
                LOG.warning("Unexpected error processing job %s: %s", job.get("id"), exc)
                failed_n += 1
        return ok_n, failed_n


# ---------------------------------------------------------------------------
# CLI entrypoint
# ---------------------------------------------------------------------------

def resolve_slicer_binary(slicer_root: Path, slicer_cmd: str | None) -> tuple[Path, str]:
    """Return `(binary_path, mode)` where mode is `'bambu'` or `'prusaslicer'`."""
    if slicer_cmd:
        p = Path(slicer_cmd)
        if not p.is_file():
            found = shutil.which(slicer_cmd)
            if not found:
                raise FileNotFoundError(f"Slicer binary not found: {slicer_cmd}")
            p = Path(found)
        mode = "prusaslicer" if "prusa" in p.name.lower() else "bambu"
        return p, mode

    apprun = slicer_root / "AppRun"
    if apprun.is_file() and os.access(apprun, os.X_OK):
        return apprun, "bambu"

    for cand, mode in (("bambu-studio", "bambu"), ("orca-slicer", "bambu"), ("prusa-slicer", "prusaslicer")):
        found = shutil.which(cand)
        if found:
            return Path(found), mode

    raise FileNotFoundError(
        f"No slicer binary found at {apprun} or on PATH (bambu-studio/orca-slicer/prusa-slicer)."
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Headless Bambu Lab X2D slicer worker for musz-print-station.")
    p.add_argument(
        "--url",
        default=os.environ.get("MUSZ_STATION_URL", DEFAULT_STATION_URL),
        help=f"Base Print Station URL (default: {DEFAULT_STATION_URL}).",
    )
    p.add_argument(
        "--proxy-key",
        default=os.environ.get("MUSZ_PRINT_PROXY_KEY", ""),
        help="X-Mu-Machines-Key header value (prefer MUSZ_PRINT_PROXY_KEY env var).",
    )
    p.add_argument(
        "--slicer-token",
        default=os.environ.get("MUSZ_SLICER_TOKEN", ""),
        help="X-Slicer-Token header value (prefer MUSZ_SLICER_TOKEN env var).",
    )
    p.add_argument(
        "--snapshot-token",
        default=os.environ.get("MUSZ_SNAPSHOT_TOKEN", ""),
        help="Legacy fallback token option; prefer --slicer-token / MUSZ_SLICER_TOKEN.",
    )
    p.add_argument(
        "--slicer-root",
        type=Path,
        default=Path(os.environ.get("MUSZ_SLICER_ROOT", str(DEFAULT_SLICER_ROOT))),
        help="Path to extracted BambuStudio/OrcaSlicer squashfs-root directory.",
    )
    p.add_argument(
        "--profiles-dir",
        type=Path,
        default=Path(os.environ.get("MUSZ_SLICER_PROFILES_DIR", str(DEFAULT_PROFILES_DIR))),
        help="Directory to store flattened Bambu Lab X2D profiles.",
    )
    p.add_argument(
        "--slicer-cmd",
        default=os.environ.get("MUSZ_SLICER_CMD", ""),
        help="Optional explicit slicer executable override.",
    )
    p.add_argument("--interval", type=int, default=5, help="Seconds between idle poll cycles (default: 5).")
    p.add_argument("--slice-timeout", type=int, default=180, help="Max seconds per slice job (default: 180).")
    p.add_argument("--http-timeout", type=int, default=30, help="HTTP request timeout in seconds (default: 30).")
    p.add_argument(
        "--daytime-cap-minutes",
        type=int,
        default=DEFAULT_DAYTIME_CAP_MINUTES,
        help="Minutes above which jobs auto-route to Overnight (default: 180).",
    )
    p.add_argument("--once", action="store_true", help="Run a single poll cycle and exit.")
    p.add_argument(
        "--prepare-profiles-only",
        action="store_true",
        help="Flatten BambuStudio X2D profiles into --profiles-dir and exit.",
    )
    p.add_argument(
        "--benchmark",
        type=Path,
        default=None,
        help="Slice a local STL/3MF file once and print JSON metrics (no HTTP).",
    )
    p.add_argument("--material", default="PLA", help="Material string for --benchmark mode.")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    args = parse_args(argv)

    try:
        slicer_bin, slicer_mode = resolve_slicer_binary(args.slicer_root, args.slicer_cmd or None)
    except Exception as exc:
        LOG.error("Slicer setup failed: %s", exc)
        return 2

    slicer_name = detect_slicer_version(slicer_bin)
    profile_paths: dict[str, Path] = {}
    if slicer_mode == "bambu":
        try:
            profile_paths = prepare_x2d_profiles(args.slicer_root, args.profiles_dir)
        except Exception as exc:
            LOG.error("Failed to prepare Bambu Lab X2D profiles: %s", exc)
            return 2

    if args.prepare_profiles_only:
        LOG.info("Prepared %d flattened X2D profiles in %s (%s)", len(profile_paths), args.profiles_dir, slicer_name)
        return 0

    if args.benchmark is not None:
        if not args.benchmark.is_file():
            LOG.error("Benchmark file not found: %s", args.benchmark)
            return 2
        with tempfile.TemporaryDirectory(prefix="musz_bench_") as tmp_str:
            res = slice_job_file(
                args.benchmark,
                Path(tmp_str),
                material=args.material,
                slicer_bin=slicer_bin,
                profile_paths=profile_paths,
                slicer_name=slicer_name,
                slicer_mode=slicer_mode,
                timeout=args.slice_timeout,
                daytime_cap_minutes=args.daytime_cap_minutes,
            )
            summary = {
                "ok": res["ok"],
                "elapsed_ms": res["elapsed_ms"],
                "error": res["error"],
                "sliced_3mf_bytes": res["sliced_3mf_path"].stat().st_size if res["sliced_3mf_path"] else 0,
                "preview_png_bytes": len(res["preview_png"]) if res["preview_png"] else 0,
                "preflight": res["preflight"],
            }
            print(json.dumps(summary, indent=2))
            return 0 if res["ok"] else 1

    proxy_key = args.proxy_key.strip()
    slicer_token = args.slicer_token.strip() or args.snapshot_token.strip()
    if not slicer_token:
        LOG.error("Missing MUSZ_SLICER_TOKEN (or --slicer-token).")
        return 2

    # Allow comma-separated MUSZ_PRINT_PROXY_KEY (pick first active key)
    if "," in proxy_key:
        proxy_key = next((k.strip() for k in proxy_key.split(",") if k.strip()), "")

    client = StationClient(
        args.url,
        proxy_key=proxy_key,
        slicer_token=slicer_token,
        timeout=args.http_timeout,
    )
    worker = SliceWorker(
        client,
        slicer_bin=slicer_bin,
        profile_paths=profile_paths,
        slicer_name=slicer_name,
        slicer_mode=slicer_mode,
        slice_timeout=args.slice_timeout,
        daytime_cap_minutes=args.daytime_cap_minutes,
    )

    if args.once:
        try:
            ok_n, other_n = worker.poll_once()
            LOG.info("Single poll complete (%s): sliced=%d other=%d", slicer_name, ok_n, other_n)
            return 0
        except Exception as exc:
            LOG.error("Single poll failed: %s", exc)
            return 1

    stopping = False

    def _stop(_signum: int, _frame: Any) -> None:
        nonlocal stopping
        stopping = True
        LOG.info("Shutdown signal received.")

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    base_interval = max(3, args.interval)
    backoff = base_interval
    LOG.info(
        "Starting headless slicer worker (%s, mode=%s) polling %s every %ds",
        slicer_name,
        slicer_mode,
        args.url,
        base_interval,
    )

    while not stopping:
        try:
            ok_n, other_n = worker.poll_once()
            if ok_n or other_n:
                LOG.info("Poll cycle done: sliced=%d skipped_or_failed=%d", ok_n, other_n)
            backoff = base_interval
        except Exception as exc:
            LOG.warning("Poll error (retry in %ds): %s", backoff, exc)
            sleep_for = backoff
            backoff = min(120, max(base_interval, backoff * 2))
        else:
            sleep_for = base_interval

        deadline = time.monotonic() + sleep_for
        while not stopping and time.monotonic() < deadline:
            time.sleep(min(0.5, deadline - time.monotonic()))

    return 0


if __name__ == "__main__":
    sys.exit(main())
