#!/usr/bin/env python3
"""
Pure-stdlib .3mf and .stl pre-flight inspector and 3D preview thumbnail extractor
for the mushenzhen 3D Print & Formlabs Resin Station.

Inspects Bambu Studio / OrcaSlicer / PrusaSlicer .3mf packages safely:
- Extracts Metadata/slice_info.config (print time, weight_g, filament_type, printer_model, layer_count)
- Flags daytime cap (> 180 min -> overnight) and non-Bambu / mismatched printer warnings
- Extracts Metadata/plate_1.png (or first Metadata/plate_*.png) for live "what's printing" display

Inspects binary and ASCII .stl meshes safely:
- Exact bounding box, triangle count, closed-mesh signed volume, surface area
- Build-volume fit check (Bambu X2D 256x256x256 mm, Form Studio 200x125x210 mm)
- Overhang analysis (>45 deg downward faces above min_z + 0.6 mm)
- Calibrated FDM (weight_g, est_minutes) and SLA (volume_ml, est_minutes) estimates
"""
from __future__ import annotations

import math
import os
import secrets
import struct
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

MAX_XML_BYTES = 2 * 1024 * 1024
MAX_PREVIEW_BYTES = 2 * 1024 * 1024
MAX_STL_BYTES = 50 * 1024 * 1024
MAX_STL_TRIANGLES = 2_000_000
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
DAYTIME_CAP_MINUTES = 180

BUILD_VOLUME_FDM_MM = (256.0, 256.0, 256.0)
BUILD_VOLUME_SLA_MM = (200.0, 125.0, 210.0)
OVERHANG_NZ_THRESHOLD = -0.707
OVERHANG_BED_CLEARANCE_MM = 0.6
OVERHANG_SUPPORT_PCT = 6.0


def _safe_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        parsed = float(value.strip())
        if not math.isfinite(parsed):
            return None
        return int(round(parsed))
    except (ValueError, TypeError, OverflowError):
        return None


def _safe_float(value: str | None) -> float | None:
    if value is None:
        return None
    try:
        parsed = float(value.strip())
        if not math.isfinite(parsed):
            return None
        return round(parsed, 1)
    except (ValueError, TypeError, OverflowError):
        return None


def _parse_slice_info_xml(raw_xml: bytes) -> dict[str, Any]:
    root = ET.fromstring(raw_xml)
    est_seconds: int | None = None
    weight_g: float | None = None
    layer_count: int | None = None
    printer_model = ""
    filaments: list[dict[str, str]] = []
    plate_count = 0

    for plate in root.findall(".//plate"):
        plate_count += 1
        plate_weight_g: float | None = None
        for meta in plate.findall("metadata"):
            key = (meta.attrib.get("key") or "").strip()
            val = (meta.attrib.get("value") or "").strip()
            if key == "prediction":
                secs = _safe_int(val)
                if secs is not None and secs > 0:
                    est_seconds = (est_seconds or 0) + secs
            elif key == "weight":
                w = _safe_float(val)
                if w is not None and w > 0:
                    plate_weight_g = round((plate_weight_g or 0.0) + w, 1)
            elif key in ("total_layer_number", "layer_count", "layers"):
                lc = _safe_int(val)
                if lc is not None and lc > 0:
                    layer_count = (layer_count or 0) + lc
            elif key in ("printer_model_id", "printer_settings_id") and val and not printer_model:
                printer_model = val

        filament_weight_sum = 0.0
        for fil in plate.findall("filament"):
            ftype = (fil.attrib.get("type") or "").strip()
            fcolor = (fil.attrib.get("color") or "").strip()
            used_g = _safe_float(fil.attrib.get("used_g"))
            if used_g is not None and used_g > 0:
                filament_weight_sum = round(filament_weight_sum + used_g, 1)
            if ftype:
                filaments.append({
                    "type": ftype,
                    "color": fcolor,
                    "used_g": f"{used_g}" if used_g is not None else "",
                })
        if plate_weight_g is not None:
            weight_g = round((weight_g or 0.0) + plate_weight_g, 1)
        elif filament_weight_sum > 0:
            weight_g = round((weight_g or 0.0) + filament_weight_sum, 1)

    est_minutes = max(1, (est_seconds + 59) // 60) if est_seconds else None
    unique_types = []
    for f in filaments:
        if f["type"] and f["type"] not in unique_types:
            unique_types.append(f["type"])

    parsed: dict[str, Any] = {
        "sliced": bool(est_minutes or filaments or printer_model),
        "est_minutes": est_minutes,
        "weight_g": weight_g,
        "filament_types": unique_types,
        "filament_type": ", ".join(unique_types) if unique_types else "",
        "printer_model": printer_model,
        "plate_count": plate_count,
    }
    if layer_count is not None:
        parsed["layer_count"] = layer_count
    return parsed


def inspect_3mf(
    file_path: Path,
    uploads_dir: Path,
    *,
    daytime_cap_minutes: int = DAYTIME_CAP_MINUTES,
) -> dict[str, Any]:
    """
    Safely inspect a .3mf archive and optionally extract its plate preview PNG.

    Returns a dict with:
      - ok: bool
      - sliced: bool
      - est_minutes: int | None
      - weight_g: float | None
      - filament_type: str
      - printer_model: str
      - warnings: list[str]
      - auto_overnight: bool
      - preview_path: str | None (absolute path on disk, never sent to public API)
    """
    result: dict[str, Any] = {
        "ok": False,
        "sliced": False,
        "est_minutes": None,
        "weight_g": None,
        "filament_type": "",
        "printer_model": "",
        "warnings": [],
        "auto_overnight": False,
        "preview_path": None,
    }

    if not file_path.is_file() or file_path.suffix.lower() != ".3mf":
        return result

    try:
        with zipfile.ZipFile(file_path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > 500:
                result["warnings"].append("Archive contains too many entries to inspect.")
                return result

            names_lower = {info.filename.lower(): info for info in infos}

            # 1. Inspect Metadata/slice_info.config
            slice_info = names_lower.get("metadata/slice_info.config")
            if slice_info and slice_info.file_size <= MAX_XML_BYTES:
                raw_xml = zf.read(slice_info.filename)
                parsed = _parse_slice_info_xml(raw_xml)
                result.update(parsed)
                result["ok"] = True
            else:
                result["ok"] = True
                result["warnings"].append("Unsliced .3mf (missing slice_info.config). Operator will slice before printing.")

            # 2. Check duration cap and printer profile
            est_m = result.get("est_minutes")
            if isinstance(est_m, int) and est_m > daytime_cap_minutes:
                result["auto_overnight"] = True
                hrs = est_m // 60
                mins = est_m % 60
                result["warnings"].append(
                    f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
                )

            pmodel = (result.get("printer_model") or "").upper()
            if pmodel and not any(tok in pmodel for tok in ("X2D", "X1", "BAMBU", "BL-P", "C11", "C12", "O1D", "H2D")):
                result["warnings"].append(f"Sliced for '{result['printer_model']}'; verify Bambu X2D compatibility.")

            # 3. Extract plate preview thumbnail PNG
            preview_info = names_lower.get("metadata/plate_1.png")
            if preview_info is None:
                for lname, info in sorted(names_lower.items()):
                    if lname.startswith("metadata/plate_") and lname.endswith(".png") and "no_light" not in lname and "small" not in lname:
                        preview_info = info
                        break
            if preview_info is None:
                preview_info = names_lower.get("auxiliaries/.thumbnails/thumbnail_300x300.png")

            if preview_info and 0 < preview_info.file_size <= MAX_PREVIEW_BYTES:
                raw_png = zf.read(preview_info.filename)
                if raw_png.startswith(PNG_MAGIC):
                    uploads_dir.mkdir(parents=True, exist_ok=True)
                    out_name = f"{secrets.token_hex(12)}_preview.png"
                    out_path = uploads_dir / out_name
                    fd = os.open(str(out_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
                    with os.fdopen(fd, "wb") as fh:
                        fh.write(raw_png)
                    os.chmod(out_path, 0o600)
                    result["preview_path"] = str(out_path)
    except (zipfile.BadZipFile, ET.ParseError, OSError, ValueError):
        result["warnings"].append("Could not parse .3mf metadata; file saved for manual review.")

    return result


_BIN_TRI_STRUCT = struct.Struct("<12fH")
_BIN_CHUNK_TRIS = 20_000


def _iter_binary_stl_triangles(file_path: Path, tri_count: int):
    with open(file_path, "rb") as fh:
        fh.seek(84)
        remaining = tri_count
        while remaining > 0:
            batch = min(remaining, _BIN_CHUNK_TRIS)
            raw = fh.read(batch * 50)
            if len(raw) < 50:
                break
            usable = (len(raw) // 50) * 50
            if usable != len(raw):
                raw = raw[:usable]
            for tup in _BIN_TRI_STRUCT.iter_unpack(raw):
                # tup[0..2] is stored normal; tup[3..11] are v0, v1, v2
                yield (
                    tup[3], tup[4], tup[5],
                    tup[6], tup[7], tup[8],
                    tup[9], tup[10], tup[11],
                )
            remaining -= usable // 50


def _iter_ascii_stl_triangles(file_path: Path):
    verts: list[tuple[float, float, float]] = []
    emitted = 0
    with open(file_path, "rb") as fh:
        for raw_line in fh:
            line = raw_line.strip()
            if not line:
                continue
            low = line.lower()
            if low.startswith(b"vertex"):
                parts = line.split()
                if len(parts) < 4:
                    continue
                try:
                    x = float(parts[1])
                    y = float(parts[2])
                    z = float(parts[3])
                except ValueError:
                    continue
                verts.append((x, y, z))
                if len(verts) == 3:
                    v0, v1, v2 = verts
                    verts.clear()
                    yield (
                        v0[0], v0[1], v0[2],
                        v1[0], v1[1], v1[2],
                        v2[0], v2[1], v2[2],
                    )
                    emitted += 1
                    if emitted >= MAX_STL_TRIANGLES:
                        break
            elif low.startswith((b"endloop", b"endfacet")):
                verts.clear()


def _detect_binary_stl_count(file_path: Path, file_size: int) -> int | None:
    """Return binary STL triangle count if file is binary STL, else None."""
    if file_size < 84:
        return None
    with open(file_path, "rb") as fh:
        head = fh.read(512)
    if len(head) < 84:
        return None
    tri_count = struct.unpack_from("<I", head, 80)[0]
    if 0 < tri_count <= MAX_STL_TRIANGLES and 84 + tri_count * 50 == file_size:
        return tri_count
    # Tolerate trailing padding on binary STLs containing NUL bytes in header.
    if (
        0 < tri_count <= MAX_STL_TRIANGLES
        and 84 + tri_count * 50 <= file_size
        and b"\x00" in head[:80]
    ):
        return tri_count
    return None


def _scan_stl_mesh(file_path: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Parse a binary or ASCII STL file into geometric summary stats."""
    if not file_path.is_file() or file_path.suffix.lower() != ".stl":
        return None, None

    try:
        file_size = file_path.stat().st_size
    except OSError:
        return None, "Could not read .stl file; saved for manual review."

    if file_size <= 0:
        return None, "Uploaded .stl file is empty."
    if file_size > MAX_STL_BYTES:
        return None, "STL file exceeds pre-flight inspection size limit; saved for manual review."

    min_x = min_y = min_z = math.inf
    max_x = max_y = max_z = -math.inf
    ox = oy = oz = 0.0
    have_origin = False
    valid_tris = 0
    total_area_mm2 = 0.0
    signed_vol6 = 0.0
    downward_faces: list[tuple[float, float]] = []

    try:
        bin_count = _detect_binary_stl_count(file_path, file_size)
        if bin_count is not None:
            tri_iter = _iter_binary_stl_triangles(file_path, bin_count)
        else:
            tri_iter = _iter_ascii_stl_triangles(file_path)

        isfinite = math.isfinite
        sqrt = math.sqrt
        overhang_nz = OVERHANG_NZ_THRESHOLD

        for x0, y0, z0, x1, y1, z1, x2, y2, z2 in tri_iter:
            if not (
                isfinite(x0) and isfinite(y0) and isfinite(z0)
                and isfinite(x1) and isfinite(y1) and isfinite(z1)
                and isfinite(x2) and isfinite(y2) and isfinite(z2)
            ):
                continue

            if not have_origin:
                ox, oy, oz = x0, y0, z0
                have_origin = True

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

            ax = x1 - x0
            ay = y1 - y0
            az = z1 - z0
            bx = x2 - x0
            by = y2 - y0
            bz = z2 - z0

            cx = ay * bz - az * by
            cy = az * bx - ax * bz
            cz = ax * by - ay * bx

            norm = sqrt(cx * cx + cy * cy + cz * cz)
            area = 0.5 * norm
            total_area_mm2 += area

            signed_vol6 += (x0 - ox) * cx + (y0 - oy) * cy + (z0 - oz) * cz

            if norm > 1e-12 and cz < overhang_nz * norm:
                downward_faces.append(((z0 + z1 + z2) / 3.0, area))

            valid_tris += 1
    except (OSError, struct.error, ValueError):
        return None, "Could not parse .stl geometry; file saved for manual review."

    if valid_tris == 0:
        return None, "Could not parse .stl geometry; file saved for manual review."

    w = max(0.0, max_x - min_x)
    d = max(0.0, max_y - min_y)
    h = max(0.0, max_z - min_z)
    bbox_vol_cm3 = (w * d * h) / 1000.0
    raw_vol_cm3 = abs(signed_vol6) / 6000.0
    vol_cm3 = min(raw_vol_cm3, bbox_vol_cm3) if bbox_vol_cm3 > 0.0 else 0.0

    return {
        "min_x": min_x,
        "max_x": max_x,
        "min_y": min_y,
        "max_y": max_y,
        "min_z": min_z,
        "max_z": max_z,
        "w": w,
        "d": d,
        "h": h,
        "valid_tris": valid_tris,
        "total_area_mm2": total_area_mm2,
        "vol_cm3": vol_cm3,
        "downward_faces": downward_faces,
    }, None


def _estimate_fdm_base(vol_cm3: float, surface_area_cm2: float, height_mm: float) -> tuple[int, float]:
    """Return calibrated single-extruder FDM `(est_minutes, weight_g)`."""
    shell_cm3 = surface_area_cm2 * 0.084
    plastic_cm3 = shell_cm3 + max(0.0, vol_cm3 - shell_cm3) * 0.15
    raw_weight_g = plastic_cm3 * 1.24
    if vol_cm3 > 0.0:
        min_w = 0.22 * vol_cm3 * 1.24
        max_w = vol_cm3 * 1.24
        weight_g_val = max(min_w, min(max_w, raw_weight_g))
    else:
        weight_g_val = max(0.1, raw_weight_g)
    extruded_mm3 = (weight_g_val / 1.24) * 1000.0
    extrusion_sec = extruded_mm3 / 12.0
    layer_sec = (height_mm / 0.20) * 1.6
    est_minutes = max(8, int(round((extrusion_sec + layer_sec) / 60.0 + 6.0)))
    return est_minutes, round(weight_g_val, 1)


def inspect_stl(
    file_path: Path,
    *,
    track: str = "fdm",
    daytime_cap_minutes: int = DAYTIME_CAP_MINUTES,
    color_mode: str = "single",
    color_swap_z_mm: float | None = None,
    primary_material: str = "",
    secondary_material: str = "",
) -> dict[str, Any]:
    """
    Safely inspect a binary or ASCII .stl mesh for dimensions, volume, overhangs,
    build-volume fit, and calibrated FDM/SLA time and material estimates.
    Supports optional `color_mode="layer_swap"` with `color_swap_z_mm`.
    """
    track_norm = "sla" if str(track or "").strip().lower() == "sla" else "fdm"
    mode_norm = str(color_mode or "single").strip().lower() or "single"
    result: dict[str, Any] = {
        "ok": False,
        "format": "stl",
        "sliced": False,
        "estimated": True,
        "dimensions_mm": None,
        "triangle_count": 0,
        "volume_cm3": None,
        "surface_area_cm2": None,
        "fits_build_volume": None,
        "overhang_pct": None,
        "needs_supports": False,
        "est_minutes": None,
        "weight_g": None,
        "volume_ml": None,
        "auto_overnight": False,
        "warnings": [],
    }

    mesh, err_warn = _scan_stl_mesh(file_path)
    if mesh is None:
        if err_warn:
            result["warnings"].append(err_warn)
        return result

    w = mesh["w"]
    d = mesh["d"]
    h = mesh["h"]
    dims = [round(w, 1), round(d, 1), round(h, 1)]
    vol_cm3 = mesh["vol_cm3"]
    total_area_mm2 = mesh["total_area_mm2"]
    surface_area_cm2 = total_area_mm2 / 100.0

    z_threshold = mesh["min_z"] + OVERHANG_BED_CLEARANCE_MM
    overhang_area_mm2 = sum(area for z_mid, area in mesh["downward_faces"] if z_mid > z_threshold)
    overhang_pct = round(100.0 * overhang_area_mm2 / total_area_mm2, 1) if total_area_mm2 > 0.0 else 0.0
    needs_supports = overhang_pct >= OVERHANG_SUPPORT_PCT

    bx, by, bz = BUILD_VOLUME_SLA_MM if track_norm == "sla" else BUILD_VOLUME_FDM_MM
    fits_build_volume = (
        max(w, d) <= max(bx, by) + 1e-6
        and min(w, d) <= min(bx, by) + 1e-6
        and h <= bz + 1e-6
    )

    warnings: list[str] = []
    if max(w, d, h) < 5.0:
        warnings.append("Model max dimension is under 5 mm (possible meter-scale export); verify scale.")
    if not fits_build_volume:
        printer_label = (
            "Form Studio 1 (200x125x210 mm)"
            if track_norm == "sla"
            else "Bambu X2D (256x256x256 mm)"
        )
        warnings.append(
            f"Dimensions {dims[0]}x{dims[1]}x{dims[2]} mm exceed {printer_label} build volume."
        )

    weight_g: float | None = None
    volume_ml: float | None = None
    if track_norm == "fdm":
        est_minutes, weight_g = _estimate_fdm_base(vol_cm3, surface_area_cm2, h)
    else:
        volume_ml = round(vol_cm3 * 1.15, 1)
        est_minutes = max(12, int(round(((h / 0.10) * 4.5) / 60.0 + 12.0)))

    extra_fields: dict[str, Any] = {}
    if track_norm == "fdm" and mode_norm == "layer_swap" and color_swap_z_mm is not None:
        try:
            z_swap = float(color_swap_z_mm)
        except (TypeError, ValueError):
            z_swap = 0.0
        if math.isfinite(z_swap) and z_swap > 0.0:
            swap_layer = max(2, int(round(z_swap / 0.2)))
            est_minutes = min(4320, est_minutes + 3)
            weight_g = round((weight_g or 0.0) + 2.5, 1)
            extra_fields["color_mode"] = "layer_swap"
            extra_fields["color_swap_z_mm"] = round(z_swap, 2)
            extra_fields["swap_layer"] = swap_layer
            colors = [c for c in (primary_material.strip(), secondary_material.strip()) if c]
            if colors:
                extra_fields["colors"] = colors
            if z_swap >= h - 0.2:
                warnings.append(
                    f"Color swap height ({round(z_swap, 2)} mm) is near or above part height ({round(h, 1)} mm); verify swap Z."
                )

    auto_overnight = est_minutes > daytime_cap_minutes
    if auto_overnight:
        hrs = est_minutes // 60
        mins = est_minutes % 60
        warnings.append(
            f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
        )

    result.update({
        "ok": True,
        "format": "stl",
        "sliced": False,
        "estimated": True,
        "dimensions_mm": dims,
        "triangle_count": mesh["valid_tris"],
        "volume_cm3": round(vol_cm3, 2),
        "surface_area_cm2": round(surface_area_cm2, 2),
        "fits_build_volume": fits_build_volume,
        "overhang_pct": overhang_pct,
        "needs_supports": needs_supports,
        "est_minutes": est_minutes,
        "weight_g": weight_g,
        "volume_ml": volume_ml,
        "auto_overnight": auto_overnight,
        "warnings": warnings,
    })
    if extra_fields:
        result.update(extra_fields)
    return result


def inspect_dual_stl(
    path1: Path,
    path2: Path,
    *,
    track: str = "fdm",
    daytime_cap_minutes: int = DAYTIME_CAP_MINUTES,
    primary_material: str = "",
    secondary_material: str = "",
    copies: int = 1,
) -> dict[str, Any]:
    """
    Inspect two aligned STL meshes in their shared CAD coordinate frame for
    Bambu Lab X2D dual-color (`two_part`) printing (1..20 copies on one plate).
    """
    copies_n = max(1, min(20, int(copies or 1)))
    result: dict[str, Any] = {
        "ok": False,
        "format": "stl",
        "color_mode": "two_part",
        "copies": copies_n,
        "total_copies": copies_n,
        "part_count": copies_n,
        "sliced": False,
        "estimated": True,
        "dimensions_mm": None,
        "part1_dims_mm": None,
        "part2_dims_mm": None,
        "triangle_count": 0,
        "volume_cm3": None,
        "surface_area_cm2": None,
        "fits_build_volume": None,
        "overhang_pct": None,
        "needs_supports": False,
        "est_minutes": None,
        "weight_g": None,
        "volume_ml": None,
        "auto_overnight": False,
        "warnings": [],
    }

    m1, err1 = _scan_stl_mesh(path1)
    m2, err2 = _scan_stl_mesh(path2)
    if m1 is None or m2 is None:
        if err1:
            result["warnings"].append(f"Part 1: {err1}")
        elif m1 is None:
            result["warnings"].append("Part 1 could not be inspected as .stl.")
        if err2:
            result["warnings"].append(f"Part 2: {err2}")
        elif m2 is None:
            result["warnings"].append("Part 2 could not be inspected as .stl.")
        return result

    u_min_x = min(m1["min_x"], m2["min_x"])
    u_max_x = max(m1["max_x"], m2["max_x"])
    u_min_y = min(m1["min_y"], m2["min_y"])
    u_max_y = max(m1["max_y"], m2["max_y"])
    u_min_z = min(m1["min_z"], m2["min_z"])
    u_max_z = max(m1["max_z"], m2["max_z"])

    w = max(0.0, u_max_x - u_min_x)
    d = max(0.0, u_max_y - u_min_y)
    h = max(0.0, u_max_z - u_min_z)
    dims = [round(w, 1), round(d, 1), round(h, 1)]
    part1_dims = [round(m1["w"], 1), round(m1["d"], 1), round(m1["h"], 1)]
    part2_dims = [round(m2["w"], 1), round(m2["d"], 1), round(m2["h"], 1)]

    valid_tris = m1["valid_tris"] + m2["valid_tris"]
    vol_cm3 = m1["vol_cm3"] + m2["vol_cm3"]
    total_area_mm2 = m1["total_area_mm2"] + m2["total_area_mm2"]
    surface_area_cm2 = total_area_mm2 / 100.0

    z_threshold = u_min_z + OVERHANG_BED_CLEARANCE_MM
    overhang_area_mm2 = (
        sum(area for z_mid, area in m1["downward_faces"] if z_mid > z_threshold)
        + sum(area for z_mid, area in m2["downward_faces"] if z_mid > z_threshold)
    )
    overhang_pct = round(100.0 * overhang_area_mm2 / total_area_mm2, 1) if total_area_mm2 > 0.0 else 0.0
    needs_supports = overhang_pct >= OVERHANG_SUPPORT_PCT

    bx, by, bz = BUILD_VOLUME_FDM_MM
    if copies_n > 1:
        pack_fits, packed_w, packed_d = _shelf_pack_footprints(
            [(w, d)] * copies_n, bx, by, gap=MULTI_STL_GAP_MM
        )
        fits_build_volume = bool(pack_fits and h <= bz + 1e-6)
        dims = [round(packed_w, 1), round(packed_d, 1), round(h, 1)]
    else:
        fits_build_volume = (
            max(w, d) <= max(bx, by) + 1e-6
            and min(w, d) <= min(bx, by) + 1e-6
            and h <= bz + 1e-6
        )

    warnings: list[str] = []
    if max(w, d, h) < 5.0:
        warnings.append("Combined model max dimension is under 5 mm (possible meter-scale export); verify scale.")
    if not fits_build_volume:
        if copies_n > 1:
            warnings.append(
                f"{copies_n} copies ({dims[0]}x{dims[1]}x{dims[2]} mm) exceed Bambu X2D (256x256x256 mm) build plate; reduce copies."
            )
        else:
            warnings.append(
                f"Combined dimensions {dims[0]}x{dims[1]}x{dims[2]} mm exceed Bambu X2D (256x256x256 mm) build volume."
            )

    overlap_z_mm = max(0.0, min(m1["max_z"], m2["max_z"]) - max(m1["min_z"], m2["min_z"]))
    est_changes = min(120, max(2, int(round(overlap_z_mm / 0.6))))
    purge_minutes = min(90.0, est_changes * 0.55)
    flush_weight_g = round(est_changes * 0.45, 1)

    single_base_minutes, single_base_weight_g = _estimate_fdm_base(vol_cm3, surface_area_cm2, h)
    # Multiple copies on one plate share warmup & every layer-change color purge!
    total_base_minutes = max(single_base_minutes, single_base_minutes * copies_n - 5.0 * max(0, copies_n - 1))
    est_minutes = min(4320, max(10, int(round(total_base_minutes + purge_minutes))))
    weight_g = round(single_base_weight_g * copies_n + flush_weight_g, 1)

    auto_overnight = est_minutes > daytime_cap_minutes
    if auto_overnight:
        hrs = est_minutes // 60
        mins = est_minutes % 60
        warnings.append(
            f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
        )

    colors = [c for c in (primary_material.strip(), secondary_material.strip()) if c]
    result.update({
        "ok": True,
        "format": "stl",
        "color_mode": "two_part",
        "copies": copies_n,
        "total_copies": copies_n,
        "sliced": False,
        "estimated": True,
        "dimensions_mm": dims,
        "part1_dims_mm": part1_dims,
        "part2_dims_mm": part2_dims,
        "triangle_count": valid_tris * copies_n,
        "volume_cm3": round(vol_cm3 * copies_n, 2),
        "surface_area_cm2": round(surface_area_cm2 * copies_n, 2),
        "fits_build_volume": fits_build_volume,
        "overhang_pct": overhang_pct,
        "needs_supports": needs_supports,
        "overlap_z_mm": round(overlap_z_mm, 2),
        "est_color_changes": est_changes,
        "flush_weight_g": flush_weight_g,
        "est_minutes": est_minutes,
        "weight_g": weight_g,
        "volume_ml": None,
        "auto_overnight": auto_overnight,
        "warnings": warnings,
    })
    if colors:
        result["colors"] = colors
    return result


MULTI_STL_GAP_MM = 6.0


def _shelf_pack_once(
    footprints: list[tuple[float, float]],
    bed_w: float,
    bed_d: float,
    gap: float,
    *,
    prefer_wide: bool,
) -> tuple[bool, float, float]:
    """Run deterministic First-Fit-Decreasing-Height 2D shelf packing onto (bed_w, bed_d)."""
    indexed = list(enumerate(footprints))
    indexed.sort(key=lambda item: (-max(item[1][0], item[1][1]), -(item[1][0] * item[1][1]), item[0]))

    # Each shelf: [y_start, shelf_depth, cur_x]
    shelves: list[list[float]] = []
    packed_w = 0.0
    packed_d = 0.0
    eps = 1e-6

    for _, (w, d) in indexed:
        w = max(0.0, float(w))
        d = max(0.0, float(d))
        if abs(w - d) <= eps:
            orientations = [(w, d)]
        elif prefer_wide:
            orientations = [(max(w, d), min(w, d)), (min(w, d), max(w, d))]
        else:
            orientations = [(min(w, d), max(w, d)), (max(w, d), min(w, d))]

        placed = False
        best_choice: tuple[int, float, float] | None = None
        for shelf_idx, shelf in enumerate(shelves):
            _, sh_d, cur_x = shelf
            for ow, od in orientations:
                if cur_x + gap + ow <= bed_w + eps and od <= sh_d + eps:
                    if best_choice is None or ow < best_choice[1]:
                        best_choice = (shelf_idx, ow, od)

        if best_choice is not None:
            s_idx, ow, _ = best_choice
            shelves[s_idx][2] = shelves[s_idx][2] + gap + ow
            packed_w = max(packed_w, shelves[s_idx][2])
            placed = True

        if not placed:
            # Open a new shelf, choosing an orientation that fits bed_w and minimizes depth
            fitting_orients = [(ow, od) for ow, od in orientations if ow <= bed_w + eps]
            if fitting_orients:
                ow, od = min(fitting_orients, key=lambda pair: (pair[1], pair[0]))
            else:
                ow, od = min(orientations, key=lambda pair: (pair[0], pair[1]))
            y_start = 0.0 if not shelves else (shelves[-1][0] + shelves[-1][1] + gap)
            shelves.append([y_start, od, ow])
            packed_w = max(packed_w, ow)
            packed_d = max(packed_d, y_start + od)

    fits = (packed_w <= bed_w + eps) and (packed_d <= bed_d + eps)
    return fits, packed_w, packed_d


def _shelf_pack_footprints(
    footprints: list[tuple[float, float]],
    bed_w: float,
    bed_d: float,
    gap: float = MULTI_STL_GAP_MM,
) -> tuple[bool, float, float]:
    """Try deterministic shelf-pack orientations and return best (fits, packed_w, packed_d)."""
    candidates: list[tuple[bool, float, float]] = []
    bed_orients = [(bed_w, bed_d)]
    if abs(bed_w - bed_d) > 1e-6:
        bed_orients.append((bed_d, bed_w))

    for bw, bd in bed_orients:
        for prefer_wide in (True, False):
            fits, pw, pd = _shelf_pack_once(footprints, bw, bd, gap, prefer_wide=prefer_wide)
            # Map back to canonical (bed_w, bed_d) axes when bed was rotated
            if abs(bw - bed_d) <= 1e-6 and abs(bed_w - bed_d) > 1e-6:
                pw, pd = pd, pw
            candidates.append((fits, pw, pd))

    fitting = [c for c in candidates if c[0]]
    if fitting:
        return min(fitting, key=lambda c: (c[1] * c[2], max(c[1], c[2])))
    return min(candidates, key=lambda c: (max(c[1] - bed_w, 0.0) + max(c[2] - bed_d, 0.0), c[1] * c[2]))


def inspect_multi_stl(
    file_paths: list[Path],
    *,
    track: str = "fdm",
    daytime_cap_minutes: int = DAYTIME_CAP_MINUTES,
    color_mode: str = "single",
    color_swap_z_mm: float | None = None,
    primary_material: str = "",
    secondary_material: str = "",
    part_names: list[str] | None = None,
    part_copies: list[int] | None = None,
) -> dict[str, Any]:
    """
    Inspect 1..10 STL meshes (each with 1..20 copies, <= 20 total instances)
    packed onto a single build plate via deterministic 2D shelf-packing (6.0 mm gap),
    returning combined envelope, per-part specs, material totals, build-plate fit
    check, and calibrated print time.
    """
    track_norm = "sla" if str(track or "").strip().lower() == "sla" else "fdm"
    mode_norm = str(color_mode or "single").strip().lower() or "single"
    copies_list = [
        max(1, min(20, int(part_copies[i])))
        if (part_copies is not None and i < len(part_copies) and part_copies[i] is not None)
        else 1
        for i in range(len(file_paths))
    ]
    total_instances_init = sum(copies_list)
    result: dict[str, Any] = {
        "ok": False,
        "format": "stl",
        "sliced": False,
        "estimated": True,
        "file_count": len(file_paths),
        "part_count": total_instances_init,
        "total_copies": total_instances_init,
        "parts": [],
        "dimensions_mm": None,
        "triangle_count": 0,
        "volume_cm3": None,
        "surface_area_cm2": None,
        "fits_build_volume": None,
        "overhang_pct": None,
        "needs_supports": False,
        "est_minutes": None,
        "weight_g": None,
        "volume_ml": None,
        "auto_overnight": False,
        "warnings": [],
    }
    if not file_paths:
        result["warnings"].append("No STL files provided for inspection.")
        return result

    part_pfs: list[tuple[dict[str, Any], int]] = []
    parts_summary: list[dict[str, Any]] = []
    footprints: list[tuple[float, float]] = []
    warnings: list[str] = []
    any_tiny = False
    all_individual_fit = True
    max_h = 0.0

    for idx, fpath in enumerate(file_paths):
        display_name = (
            part_names[idx]
            if (part_names is not None and idx < len(part_names) and part_names[idx])
            else fpath.name
        )
        c_i = copies_list[idx]
        pf = inspect_stl(
            fpath,
            track=track_norm,
            daytime_cap_minutes=daytime_cap_minutes,
            color_mode="single",
        )
        if not pf.get("ok") or not pf.get("dimensions_mm"):
            err_msg = (
                pf["warnings"][0]
                if pf.get("warnings")
                else "Could not parse .stl geometry; file saved for manual review."
            )
            result["warnings"].append(f"{display_name}: {err_msg}")
            return result

        dims_i = pf["dimensions_mm"]
        w_i, d_i, h_i = float(dims_i[0]), float(dims_i[1]), float(dims_i[2])
        for _ in range(c_i):
            footprints.append((w_i, d_i))
        max_h = max(max_h, h_i)
        if not pf.get("fits_build_volume"):
            all_individual_fit = False
        if max(w_i, d_i, h_i) < 5.0:
            any_tiny = True

        part_entry: dict[str, Any] = {
            "name": display_name,
            "copies": c_i,
            "dims_mm": dims_i,
            "est_minutes": pf["est_minutes"],
            "weight_g": pf["weight_g"],
            "volume_cm3": pf["volume_cm3"],
        }
        if pf.get("volume_ml") is not None:
            part_entry["volume_ml"] = pf["volume_ml"]
        parts_summary.append(part_entry)
        part_pfs.append((pf, c_i))

    bx, by, bz = BUILD_VOLUME_SLA_MM if track_norm == "sla" else BUILD_VOLUME_FDM_MM
    pack_fits, packed_w, packed_d = _shelf_pack_footprints(
        footprints, bx, by, gap=MULTI_STL_GAP_MM
    )
    fits_build_volume = bool(pack_fits and all_individual_fit and (max_h <= bz + 1e-6))

    if any_tiny:
        warnings.append("One or more models have max dimension under 5 mm (possible meter-scale export); verify scale.")
    if not fits_build_volume:
        if total_instances_init > len(file_paths):
            warnings.append("Parts exceed single build plate; reduce copies or split into 2 submissions.")
        else:
            warnings.append("Parts exceed single build plate; split into 2 submissions.")

    total_tris = sum(int(pf.get("triangle_count") or 0) * c_i for pf, c_i in part_pfs)
    total_vol_cm3 = sum(float(pf.get("volume_cm3") or 0.0) * c_i for pf, c_i in part_pfs)
    total_area_cm2 = sum(float(pf.get("surface_area_cm2") or 0.0) * c_i for pf, c_i in part_pfs)

    if total_area_cm2 > 0.0:
        overhang_pct = round(
            sum(
                float(pf.get("overhang_pct") or 0.0) * float(pf.get("surface_area_cm2") or 0.0) * c_i
                for pf, c_i in part_pfs
            )
            / total_area_cm2,
            1,
        )
    else:
        overhang_pct = 0.0
    needs_supports = any(bool(pf.get("needs_supports")) for pf, _ in part_pfs) or (
        overhang_pct >= OVERHANG_SUPPORT_PCT
    )

    n_instances = sum(c_i for _, c_i in part_pfs)
    part_minutes = [int(pf.get("est_minutes") or 0) for pf, c_i in part_pfs for _ in range(c_i)]
    max_part_min = max(part_minutes) if part_minutes else 8

    weight_g: float | None = None
    volume_ml: float | None = None
    if track_norm == "fdm":
        weight_g = round(sum(float(pf.get("weight_g") or 0.0) * c_i for pf, c_i in part_pfs), 1)
        raw_sum = sum(part_minutes)
        shared_warmup_savings = 5 * max(0, n_instances - 1)
        est_minutes = min(4320, max(8, max_part_min, raw_sum - shared_warmup_savings))
    else:
        volume_ml = round(sum(float(pf.get("volume_ml") or 0.0) * c_i for pf, c_i in part_pfs), 1)
        est_minutes = min(
            4320,
            max(12, int(round(((max_h / 0.10) * 4.5) / 60.0 + 12.0 + 2.0 * max(0, n_instances - 1)))),
        )

    extra_fields: dict[str, Any] = {}
    if track_norm == "fdm" and mode_norm == "layer_swap" and color_swap_z_mm is not None:
        try:
            z_swap = float(color_swap_z_mm)
        except (TypeError, ValueError):
            z_swap = 0.0
        if math.isfinite(z_swap) and z_swap > 0.0:
            swap_layer = max(2, int(round(z_swap / 0.2)))
            est_minutes = min(4320, est_minutes + 3)
            weight_g = round((weight_g or 0.0) + 2.5, 1)
            extra_fields["color_mode"] = "layer_swap"
            extra_fields["color_swap_z_mm"] = round(z_swap, 2)
            extra_fields["swap_layer"] = swap_layer
            colors = [c for c in (primary_material.strip(), secondary_material.strip()) if c]
            if colors:
                extra_fields["colors"] = colors
            if z_swap >= max_h - 0.2:
                warnings.append(
                    f"Color swap height ({round(z_swap, 2)} mm) is near or above tallest part height ({round(max_h, 1)} mm); verify swap Z."
                )

    auto_overnight = est_minutes > daytime_cap_minutes
    if auto_overnight:
        hrs = est_minutes // 60
        mins = est_minutes % 60
        warnings.append(
            f"Estimated {hrs}h {mins:02d}m exceeds {daytime_cap_minutes // 60}h daytime cap; routed to Overnight queue."
        )

    result.update({
        "ok": True,
        "format": "stl",
        "sliced": False,
        "estimated": True,
        "file_count": len(file_paths),
        "part_count": n_instances,
        "total_copies": n_instances,
        "parts": parts_summary,
        "dimensions_mm": [round(packed_w, 1), round(packed_d, 1), round(max_h, 1)],
        "triangle_count": total_tris,
        "volume_cm3": round(total_vol_cm3, 2),
        "surface_area_cm2": round(total_area_cm2, 2),
        "fits_build_volume": fits_build_volume,
        "overhang_pct": overhang_pct,
        "needs_supports": needs_supports,
        "est_minutes": est_minutes,
        "weight_g": weight_g,
        "volume_ml": volume_ml,
        "auto_overnight": auto_overnight,
        "warnings": warnings,
    })
    if extra_fields:
        result.update(extra_fields)
    return result
