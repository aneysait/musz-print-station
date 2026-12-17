(function () {
  "use strict";

  const MAX_RENDER_TRIS = 22000;
  const MAX_STL_TRIANGLES = 2000000;
  const MAX_CACHE_ENTRIES = 24;
  const DEFAULT_YAW = 0.68;
  const DEFAULT_PITCH = 0.48;
  const DEFAULT_ZOOM = 1.0;
  const MIN_ZOOM = 0.45;
  const MAX_ZOOM = 6.0;
  const OVERHANG_NZ = -0.707;
  const OVERHANG_Z_CLEARANCE = 0.6;
  const OVERHANG_SUPPORT_PCT = 6.0;
  const BUILD_VOLUME_FDM_MM = [256, 256, 256];
  const BUILD_VOLUME_SLA_MM = [200, 125, 210];

  const meshCache = new Map(); // url -> Promise<Mesh>
  const viewState = new Map(); // key -> { yaw, pitch, zoom, panX, panY, expanded }
  const bufferCleanups = new WeakMap(); // container -> () => void
  let activeDragCount = 0;

  function cacheSet(url, promise) {
    if (meshCache.size >= MAX_CACHE_ENTRIES && !meshCache.has(url)) {
      const oldest = meshCache.keys().next().value;
      if (oldest !== undefined) meshCache.delete(oldest);
    }
    meshCache.set(url, promise);
  }

  function getState(key) {
    let st = viewState.get(key);
    if (!st) {
      st = { yaw: DEFAULT_YAW, pitch: DEFAULT_PITCH, zoom: DEFAULT_ZOOM, panX: 0, panY: 0, expanded: false };
      viewState.set(key, st);
    }
    return st;
  }

  function resetCameraState(st) {
    st.yaw = DEFAULT_YAW;
    st.pitch = DEFAULT_PITCH;
    st.zoom = DEFAULT_ZOOM;
    st.panX = 0;
    st.panY = 0;
  }

  function clampPan(canvas, st) {
    const rect = canvas.getBoundingClientRect();
    const w = Math.max(160, rect.width || canvas.clientWidth || 220);
    const h = Math.max(120, rect.height || canvas.clientHeight || 160);
    const limX = w * 0.75 * Math.max(1, st.zoom * 0.55);
    const limY = h * 0.75 * Math.max(1, st.zoom * 0.55);
    st.panX = Math.max(-limX, Math.min(limX, st.panX));
    st.panY = Math.max(-limY, Math.min(limY, st.panY));
  }

  function attachPointerControls(canvas, st, scheduleDraw, isReady) {
    const pointers = new Map(); // pointerId -> { x, y }
    let dragMode = ""; // "orbit" | "pan" | "pinch"
    let lastX = 0;
    let lastY = 0;
    let lastPinchDist = 0;
    let lastPinchMidX = 0;
    let lastPinchMidY = 0;
    let countingDrag = false;

    function startCounting() {
      if (!countingDrag) {
        countingDrag = true;
        activeDragCount++;
      }
    }

    function stopCounting() {
      if (countingDrag) {
        countingDrag = false;
        activeDragCount = Math.max(0, activeDragCount - 1);
      }
    }

    function beginPinch() {
      const pts = Array.from(pointers.values());
      if (pts.length < 2) return;
      dragMode = "pinch";
      lastPinchDist = Math.max(1, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
      lastPinchMidX = (pts[0].x + pts[1].x) * 0.5;
      lastPinchMidY = (pts[0].y + pts[1].y) * 0.5;
    }

    function onPointerDown(ev) {
      if (!isReady()) return;
      pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      startCounting();
      if (pointers.size >= 2) {
        beginPinch();
      } else {
        const isPanButton = ev.button === 1 || ev.button === 2 || ev.shiftKey || ev.altKey;
        dragMode = isPanButton ? "pan" : "orbit";
        lastX = ev.clientX;
        lastY = ev.clientY;
      }
      try {
        canvas.setPointerCapture(ev.pointerId);
      } catch (_) {}
      ev.preventDefault();
    }

    function onPointerMove(ev) {
      if (!pointers.has(ev.pointerId) || !isReady()) return;
      pointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY });
      if (pointers.size >= 2) {
        const pts = Array.from(pointers.values());
        const dist = Math.max(1, Math.hypot(pts[1].x - pts[0].x, pts[1].y - pts[0].y));
        const midX = (pts[0].x + pts[1].x) * 0.5;
        const midY = (pts[0].y + pts[1].y) * 0.5;
        if (dragMode !== "pinch") {
          dragMode = "pinch";
        } else {
          const factor = dist / Math.max(1, lastPinchDist);
          const nextZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, st.zoom * factor));
          const ratio = nextZoom / st.zoom;
          const rect = canvas.getBoundingClientRect();
          const cx = rect.width * 0.5;
          const cy = rect.height * 0.52;
          const ox = midX - rect.left - cx;
          const oy = midY - rect.top - cy;
          const lastOx = lastPinchMidX - rect.left - cx;
          const lastOy = lastPinchMidY - rect.top - cy;
          st.panX = ox - (lastOx - st.panX) * ratio;
          st.panY = oy - (lastOy - st.panY) * ratio;
          st.zoom = nextZoom;
          clampPan(canvas, st);
          scheduleDraw();
        }
        lastPinchDist = dist;
        lastPinchMidX = midX;
        lastPinchMidY = midY;
        ev.preventDefault();
        return;
      }
      const dx = ev.clientX - lastX;
      const dy = ev.clientY - lastY;
      lastX = ev.clientX;
      lastY = ev.clientY;
      if (dragMode === "pan" || ev.shiftKey || ev.buttons === 2 || ev.buttons === 4) {
        st.panX += dx;
        st.panY += dy;
        clampPan(canvas, st);
      } else {
        st.yaw += dx * 0.012;
        st.pitch = Math.max(-1.35, Math.min(1.45, st.pitch + dy * 0.01));
      }
      scheduleDraw();
      ev.preventDefault();
    }

    function endPointer(ev) {
      if (ev && ev.pointerId !== undefined) {
        pointers.delete(ev.pointerId);
        try {
          canvas.releasePointerCapture(ev.pointerId);
        } catch (_) {}
      } else {
        pointers.clear();
      }
      if (pointers.size === 1) {
        const only = pointers.values().next().value;
        dragMode = "orbit";
        lastX = only.x;
        lastY = only.y;
      } else if (pointers.size === 0) {
        dragMode = "";
        stopCounting();
      }
    }

    function onWheel(ev) {
      if (!isReady()) return;
      ev.preventDefault();
      const raw = ev.deltaMode === 1 ? ev.deltaY * 16 : ev.deltaMode === 2 ? ev.deltaY * 120 : ev.deltaY;
      const step = ev.ctrlKey ? 0.01 : 0.0022;
      const factor = Math.exp(-raw * step);
      const nextZoom = Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, st.zoom * factor));
      if (Math.abs(nextZoom - st.zoom) > 1e-4) {
        const ratio = nextZoom / st.zoom;
        const rect = canvas.getBoundingClientRect();
        const cx = rect.width * 0.5;
        const cy = rect.height * 0.52;
        const ox = ev.clientX - rect.left - cx;
        const oy = ev.clientY - rect.top - cy;
        st.panX = ox - (ox - st.panX) * ratio;
        st.panY = oy - (oy - st.panY) * ratio;
        st.zoom = nextZoom;
        clampPan(canvas, st);
        scheduleDraw();
      }
    }

    function onContextMenu(ev) {
      ev.preventDefault();
    }

    function onDblClick(ev) {
      if (!isReady()) return;
      ev.preventDefault();
      resetCameraState(st);
      scheduleDraw();
    }

    canvas.addEventListener("pointerdown", onPointerDown);
    canvas.addEventListener("pointermove", onPointerMove);
    canvas.addEventListener("pointerup", endPointer);
    canvas.addEventListener("pointercancel", endPointer);
    canvas.addEventListener("wheel", onWheel, { passive: false });
    canvas.addEventListener("contextmenu", onContextMenu);
    canvas.addEventListener("dblclick", onDblClick);

    return function detach() {
      pointers.clear();
      dragMode = "";
      stopCounting();
      canvas.removeEventListener("pointerdown", onPointerDown);
      canvas.removeEventListener("pointermove", onPointerMove);
      canvas.removeEventListener("pointerup", endPointer);
      canvas.removeEventListener("pointercancel", endPointer);
      canvas.removeEventListener("wheel", onWheel);
      canvas.removeEventListener("contextmenu", onContextMenu);
      canvas.removeEventListener("dblclick", onDblClick);
    };
  }

  function unmount(container) {
    if (!container) return;
    const prev = bufferCleanups.get(container);
    if (typeof prev === "function") {
      prev();
      bufferCleanups.delete(container);
    }
    container.removeAttribute("data-stl-mounted");
  }

  function isBinaryStl(buffer) {
    if (buffer.byteLength < 84) return { binary: false, count: 0 };
    const dv = new DataView(buffer);
    const triCount = dv.getUint32(80, true);
    if (triCount > 0 && triCount <= MAX_STL_TRIANGLES && 84 + triCount * 50 === buffer.byteLength) {
      return { binary: true, count: triCount };
    }
    if (triCount > 0 && triCount <= MAX_STL_TRIANGLES && 84 + triCount * 50 <= buffer.byteLength) {
      const head = new Uint8Array(buffer, 0, Math.min(80, buffer.byteLength));
      for (let i = 0; i < head.length; i++) {
        if (head[i] === 0) return { binary: true, count: triCount };
      }
    }
    return { binary: false, count: 0 };
  }

  const VC_GRID_SHIFT1 = 131072; // 2^17
  const VC_GRID_SHIFT2 = 17179869184; // 2^34 (51-bit exact JS Number key for 0..131071 per axis)

  function estimateVcCellSize(sampleCoords, sampleTris, totalTris, targetTris, span) {
    if (!sampleTris || totalTris <= 0 || targetTris <= 0 || span <= 1e-9) {
      return Math.max(span / 64, 1e-6);
    }
    const edgeSamples = [];
    let areaSum = 0;
    for (let i = 0; i < sampleTris; i++) {
      const o = i * 9;
      const x0 = sampleCoords[o],     y0 = sampleCoords[o + 1], z0 = sampleCoords[o + 2];
      const x1 = sampleCoords[o + 3], y1 = sampleCoords[o + 4], z1 = sampleCoords[o + 5];
      const x2 = sampleCoords[o + 6], y2 = sampleCoords[o + 7], z2 = sampleCoords[o + 8];
      const e1x = x1 - x0, e1y = y1 - y0, e1z = z1 - z0;
      const e2x = x2 - x0, e2y = y2 - y0, e2z = z2 - z0;
      const e3x = x2 - x1, e3y = y2 - y1, e3z = z2 - z1;
      const d1 = e1x * e1x + e1y * e1y + e1z * e1z;
      const d2 = e2x * e2x + e2y * e2y + e2z * e2z;
      const d3 = e3x * e3x + e3y * e3y + e3z * e3z;
      const m = d1 < d2 ? (d1 < d3 ? d1 : d3) : (d2 < d3 ? d2 : d3);
      if (m > 0) edgeSamples.push(Math.sqrt(m));
      const cx = e1y * e2z - e1z * e2y;
      const cy = e1z * e2x - e1x * e2z;
      const cz = e1x * e2y - e1y * e2x;
      areaSum += 0.5 * Math.hypot(cx, cy, cz);
    }
    const estArea = areaSum * (totalTris / sampleTris);
    const sArea = Math.sqrt(Math.max(1e-12, (1.8 * estArea) / Math.max(1, targetTris)));
    let cell = sArea;
    if (edgeSamples.length > 0) {
      edgeSamples.sort((a, b) => a - b);
      const keepFrac = Math.min(0.95, Math.max(0.01, targetTris / totalTris));
      const qIdx = Math.min(
        edgeSamples.length - 1,
        Math.max(0, Math.floor((1 - keepFrac) * edgeSamples.length))
      );
      const sEdge = edgeSamples[qIdx] * 1.15;
      if (sEdge > 0 && sEdge < cell) cell = sEdge;
    }
    return Math.max(span / 65535, Math.min(span / 8, cell));
  }

  function vcFaceKey(c0, c1, c2, useNumKey, partTag) {
    let a = c0, b = c1, c = c2;
    if (c1 < c0 && c1 < c2) {
      a = c1; b = c2; c = c0;
    } else if (c2 < c0 && c2 < c1) {
      a = c2; b = c0; c = c1;
    }
    if (useNumKey && partTag === 0) {
      return a * VC_GRID_SHIFT2 + b * VC_GRID_SHIFT1 + c;
    }
    return partTag ? (partTag + ":" + a + "," + b + "," + c) : (a + "," + b + "," + c);
  }

  function reclusterIndexedJs(state, minX, minY, minZ, cellSize) {
    const sx = state.sx, sy = state.sy, sz = state.sz, cnt = state.cnt;
    const faces = state.faces;
    const fParts = state.fParts;
    const nV = sx.length;
    const inv = 1 / cellSize;
    const cells = new Map();
    const oldToNew = new Int32Array(nV);
    const nsx = [], nsy = [], nsz = [], ncnt = [];
    let nextCid = 0;

    for (let i = 0; i < nV; i++) {
      const w = cnt[i];
      const invW = 1 / w;
      let ix = Math.floor((sx[i] * invW - minX) * inv);
      let iy = Math.floor((sy[i] * invW - minY) * inv);
      let iz = Math.floor((sz[i] * invW - minZ) * inv);
      if (ix < 0) ix = 0;
      if (iy < 0) iy = 0;
      if (iz < 0) iz = 0;
      const k = ix * VC_GRID_SHIFT2 + iy * VC_GRID_SHIFT1 + iz;
      let cid = cells.get(k);
      if (cid === undefined) {
        cid = nextCid++;
        cells.set(k, cid);
        nsx.push(sx[i]); nsy.push(sy[i]); nsz.push(sz[i]); ncnt.push(w);
      } else {
        nsx[cid] += sx[i]; nsy[cid] += sy[i]; nsz[cid] += sz[i]; ncnt[cid] += w;
      }
      oldToNew[i] = cid;
    }

    const useNumKey = nextCid < VC_GRID_SHIFT1;
    const seen = new Set();
    const nfaces = [];
    const nfParts = fParts ? [] : null;
    const nF = faces.length;
    for (let i = 0; i < nF; i += 3) {
      const c0 = oldToNew[faces[i]];
      const c1 = oldToNew[faces[i + 1]];
      if (c0 === c1) continue;
      const c2 = oldToNew[faces[i + 2]];
      if (c0 === c2 || c1 === c2) continue;
      const pt = fParts ? fParts[i / 3] : 0;
      const fk = vcFaceKey(c0, c1, c2, useNumKey, pt);
      if (!seen.has(fk)) {
        seen.add(fk);
        nfaces.push(c0, c1, c2);
        if (nfParts) nfParts.push(pt);
      }
    }
    return { sx: nsx, sy: nsy, sz: nsz, cnt: ncnt, faces: nfaces, fParts: nfParts };
  }

  function trimClusteredState(state, maxTris, minX, minY, minZ, span, curCell) {
    let st = state;
    let cell = curCell;
    for (let iter = 0; iter < 6; iter++) {
      const curF = st.faces.length / 3;
      if (curF <= maxTris) break;
      const factor = Math.max(1.15, Math.sqrt(curF / (0.88 * maxTris)));
      cell = Math.min(span * 0.5, cell * factor);
      st = reclusterIndexedJs(st, minX, minY, minZ, cell);
    }
    return st;
  }

  function finalizeClusteredBuffers(state, midX, midY, baseZ) {
    const sx = state.sx, sy = state.sy, sz = state.sz, cnt = state.cnt;
    const faces = state.faces;
    const fParts = state.fParts;
    const nV = sx.length;
    const vx = new Float32Array(nV);
    const vy = new Float32Array(nV);
    const vz = new Float32Array(nV);
    for (let i = 0; i < nV; i++) {
      const invW = 1 / cnt[i];
      vx[i] = sx[i] * invW;
      vy[i] = sy[i] * invW;
      vz[i] = sz[i] * invW;
    }

    const nF = faces.length / 3;
    const verts = new Float32Array(nF * 9);
    const normals = new Float32Array(nF * 3);
    const flags = new Uint8Array(nF);
    const partIds = fParts ? new Uint8Array(nF) : null;
    let count = 0;
    let overhangCount = 0;

    for (let f = 0; f < nF; f++) {
      const fi = f * 3;
      const a = faces[fi], b = faces[fi + 1], c = faces[fi + 2];
      const x0 = vx[a], y0 = vy[a], z0 = vz[a];
      const x1 = vx[b], y1 = vy[b], z1 = vz[b];
      const x2 = vx[c], y2 = vy[c], z2 = vz[c];
      const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
      const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
      const cx = ay * bz - az * by;
      const cy = az * bx - ax * bz;
      const cz = ax * by - ay * bx;
      const len = Math.hypot(cx, cy, cz);
      if (len < 1e-12) continue;
      const inv = 1 / len;
      const nx = cx * inv, ny = cy * inv, nz = cz * inv;

      const vIdx = count * 9;
      verts[vIdx]     = x0 - midX; verts[vIdx + 1] = y0 - midY; verts[vIdx + 2] = z0 - baseZ;
      verts[vIdx + 3] = x1 - midX; verts[vIdx + 4] = y1 - midY; verts[vIdx + 5] = z1 - baseZ;
      verts[vIdx + 6] = x2 - midX; verts[vIdx + 7] = y2 - midY; verts[vIdx + 8] = z2 - baseZ;

      const nIdx = count * 3;
      normals[nIdx] = nx; normals[nIdx + 1] = ny; normals[nIdx + 2] = nz;

      const zMid = ((z0 + z1 + z2) / 3) - baseZ;
      if (nz < OVERHANG_NZ && zMid > OVERHANG_Z_CLEARANCE) {
        flags[count] = 1;
        overhangCount++;
      }
      if (partIds) partIds[count] = fParts[f];
      count++;
    }

    return {
      verts: verts.subarray(0, count * 9),
      normals: normals.subarray(0, count * 3),
      flags: flags.subarray(0, count),
      partIds: partIds ? partIds.subarray(0, count) : null,
      count,
      overhangCount
    };
  }

  function clusterBinaryStlForRender(dv, totalTris, validTris, maxTris, minX, minY, minZ, maxX, maxY, maxZ, midX, midY, baseZ) {
    const span = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 1e-6);
    const sampleStep = Math.max(1, Math.floor(totalTris / 2048));
    const maxSamples = Math.ceil(totalTris / sampleStep);
    const sampleCoords = new Float64Array(maxSamples * 9);
    let sampleCount = 0;
    for (let i = 0; i < totalTris; i += sampleStep) {
      const off = 84 + i * 50;
      const x0 = dv.getFloat32(off + 12, true), y0 = dv.getFloat32(off + 16, true), z0 = dv.getFloat32(off + 20, true);
      const x1 = dv.getFloat32(off + 24, true), y1 = dv.getFloat32(off + 28, true), z1 = dv.getFloat32(off + 32, true);
      const x2 = dv.getFloat32(off + 36, true), y2 = dv.getFloat32(off + 40, true), z2 = dv.getFloat32(off + 44, true);
      if (
        !Number.isFinite(x0) || !Number.isFinite(y0) || !Number.isFinite(z0) ||
        !Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(z1) ||
        !Number.isFinite(x2) || !Number.isFinite(y2) || !Number.isFinite(z2)
      ) continue;
      const o = sampleCount * 9;
      sampleCoords[o] = x0; sampleCoords[o + 1] = y0; sampleCoords[o + 2] = z0;
      sampleCoords[o + 3] = x1; sampleCoords[o + 4] = y1; sampleCoords[o + 5] = z1;
      sampleCoords[o + 6] = x2; sampleCoords[o + 7] = y2; sampleCoords[o + 8] = z2;
      sampleCount++;
    }

    const cell = estimateVcCellSize(sampleCoords, sampleCount, validTris, maxTris, span);

    function passRaw(cellSize) {
      const inv = 1 / cellSize;
      const cells = new Map();
      const sx = [], sy = [], sz = [], cnt = [];
      let nextCid = 0;
      const seen = new Set();
      const faces = [];

      for (let i = 0; i < totalTris; i++) {
        const off = 84 + i * 50;
        const x0 = dv.getFloat32(off + 12, true), y0 = dv.getFloat32(off + 16, true), z0 = dv.getFloat32(off + 20, true);
        const x1 = dv.getFloat32(off + 24, true), y1 = dv.getFloat32(off + 28, true), z1 = dv.getFloat32(off + 32, true);
        const x2 = dv.getFloat32(off + 36, true), y2 = dv.getFloat32(off + 40, true), z2 = dv.getFloat32(off + 44, true);
        if (
          !Number.isFinite(x0) || !Number.isFinite(y0) || !Number.isFinite(z0) ||
          !Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(z1) ||
          !Number.isFinite(x2) || !Number.isFinite(y2) || !Number.isFinite(z2)
        ) continue;

        const k0 = Math.floor((x0 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y0 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z0 - minZ) * inv);
        const k1 = Math.floor((x1 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y1 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z1 - minZ) * inv);
        const k2 = Math.floor((x2 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y2 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z2 - minZ) * inv);

        let c0 = cells.get(k0);
        if (c0 === undefined) { c0 = nextCid++; cells.set(k0, c0); sx.push(x0); sy.push(y0); sz.push(z0); cnt.push(1); }
        else { sx[c0] += x0; sy[c0] += y0; sz[c0] += z0; cnt[c0]++; }

        let c1 = cells.get(k1);
        if (c1 === undefined) { c1 = nextCid++; cells.set(k1, c1); sx.push(x1); sy.push(y1); sz.push(z1); cnt.push(1); }
        else { sx[c1] += x1; sy[c1] += y1; sz[c1] += z1; cnt[c1]++; }

        let c2 = cells.get(k2);
        if (c2 === undefined) { c2 = nextCid++; cells.set(k2, c2); sx.push(x2); sy.push(y2); sz.push(z2); cnt.push(1); }
        else { sx[c2] += x2; sy[c2] += y2; sz[c2] += z2; cnt[c2]++; }

        if (c0 === c1 || c1 === c2 || c0 === c2) continue;
        const fk = vcFaceKey(c0, c1, c2, nextCid < VC_GRID_SHIFT1, 0);
        if (!seen.has(fk)) {
          seen.add(fk);
          faces.push(c0, c1, c2);
        }
      }
      return { sx, sy, sz, cnt, faces, fParts: null };
    }

    let st = passRaw(cell);
    let nF = st.faces.length / 3;
    if (nF > maxTris) {
      st = trimClusteredState(st, maxTris, minX, minY, minZ, span, cell);
    } else if (nF < Math.floor(0.35 * maxTris) && validTris > maxTris) {
      const cell2 = Math.max(span / 65535, cell * Math.sqrt(Math.max(1, nF) / (0.78 * maxTris)));
      if (cell2 < cell * 0.85) {
        let st2 = passRaw(cell2);
        if (st2.faces.length / 3 > maxTris) {
          st2 = trimClusteredState(st2, maxTris, minX, minY, minZ, span, cell2);
        }
        const nF2 = st2.faces.length / 3;
        if (nF2 > nF && nF2 <= maxTris) st = st2;
      }
    }
    return finalizeClusteredBuffers(st, midX, midY, baseZ);
  }

  function clusterRawTrisForRender(rawTris, maxTris, minX, minY, minZ, maxX, maxY, maxZ, midX, midY, baseZ) {
    const totalTris = rawTris.length;
    const span = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 1e-6);
    const sampleStep = Math.max(1, Math.floor(totalTris / 2048));
    const maxSamples = Math.ceil(totalTris / sampleStep);
    const sampleCoords = new Float64Array(maxSamples * 9);
    let sampleCount = 0;
    for (let i = 0; i < totalTris; i += sampleStep) {
      const t = rawTris[i];
      const o = sampleCount * 9;
      for (let k = 0; k < 9; k++) sampleCoords[o + k] = t[k];
      sampleCount++;
    }

    const cell = estimateVcCellSize(sampleCoords, sampleCount, totalTris, maxTris, span);

    function passRaw(cellSize) {
      const inv = 1 / cellSize;
      const cells = new Map();
      const sx = [], sy = [], sz = [], cnt = [];
      let nextCid = 0;
      const seen = new Set();
      const faces = [];

      for (let i = 0; i < totalTris; i++) {
        const t = rawTris[i];
        const x0 = t[0], y0 = t[1], z0 = t[2];
        const x1 = t[3], y1 = t[4], z1 = t[5];
        const x2 = t[6], y2 = t[7], z2 = t[8];
        const k0 = Math.floor((x0 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y0 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z0 - minZ) * inv);
        const k1 = Math.floor((x1 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y1 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z1 - minZ) * inv);
        const k2 = Math.floor((x2 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y2 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z2 - minZ) * inv);

        let c0 = cells.get(k0);
        if (c0 === undefined) { c0 = nextCid++; cells.set(k0, c0); sx.push(x0); sy.push(y0); sz.push(z0); cnt.push(1); }
        else { sx[c0] += x0; sy[c0] += y0; sz[c0] += z0; cnt[c0]++; }

        let c1 = cells.get(k1);
        if (c1 === undefined) { c1 = nextCid++; cells.set(k1, c1); sx.push(x1); sy.push(y1); sz.push(z1); cnt.push(1); }
        else { sx[c1] += x1; sy[c1] += y1; sz[c1] += z1; cnt[c1]++; }

        let c2 = cells.get(k2);
        if (c2 === undefined) { c2 = nextCid++; cells.set(k2, c2); sx.push(x2); sy.push(y2); sz.push(z2); cnt.push(1); }
        else { sx[c2] += x2; sy[c2] += y2; sz[c2] += z2; cnt[c2]++; }

        if (c0 === c1 || c1 === c2 || c0 === c2) continue;
        const fk = vcFaceKey(c0, c1, c2, nextCid < VC_GRID_SHIFT1, 0);
        if (!seen.has(fk)) {
          seen.add(fk);
          faces.push(c0, c1, c2);
        }
      }
      return { sx, sy, sz, cnt, faces, fParts: null };
    }

    let st = passRaw(cell);
    let nF = st.faces.length / 3;
    if (nF > maxTris) {
      st = trimClusteredState(st, maxTris, minX, minY, minZ, span, cell);
    } else if (nF < Math.floor(0.35 * maxTris) && totalTris > maxTris) {
      const cell2 = Math.max(span / 65535, cell * Math.sqrt(Math.max(1, nF) / (0.78 * maxTris)));
      if (cell2 < cell * 0.85) {
        let st2 = passRaw(cell2);
        if (st2.faces.length / 3 > maxTris) {
          st2 = trimClusteredState(st2, maxTris, minX, minY, minZ, span, cell2);
        }
        const nF2 = st2.faces.length / 3;
        if (nF2 > nF && nF2 <= maxTris) st = st2;
      }
    }
    return finalizeClusteredBuffers(st, midX, midY, baseZ);
  }

  function clusterMeshObjectForCombine(mesh, targetTris) {
    if (!mesh || mesh.count <= targetTris) {
      return {
        verts: mesh.verts,
        normals: mesh.normals,
        flags: mesh.flags,
        partIds: mesh.partIds || null,
        count: mesh.count
      };
    }
    const nTris = mesh.count;
    const mVerts = mesh.verts;
    const mPartIds = mesh.partIds || null;
    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    for (let i = 0; i < nTris * 9; i += 3) {
      const x = mVerts[i], y = mVerts[i + 1], z = mVerts[i + 2];
      if (x < minX) minX = x; if (x > maxX) maxX = x;
      if (y < minY) minY = y; if (y > maxY) maxY = y;
      if (z < minZ) minZ = z; if (z > maxZ) maxZ = z;
    }
    const span = Math.max(maxX - minX, maxY - minY, maxZ - minZ, 1e-6);
    const sampleStep = Math.max(1, Math.floor(nTris / 2048));
    const maxSamples = Math.ceil(nTris / sampleStep);
    const sampleCoords = new Float64Array(maxSamples * 9);
    let sampleCount = 0;
    for (let i = 0; i < nTris; i += sampleStep) {
      const sv = i * 9, o = sampleCount * 9;
      for (let k = 0; k < 9; k++) sampleCoords[o + k] = mVerts[sv + k];
      sampleCount++;
    }
    const cell = estimateVcCellSize(sampleCoords, sampleCount, nTris, targetTris, span);

    function passMesh(cellSize) {
      const inv = 1 / cellSize;
      const cells = new Map();
      const sx = [], sy = [], sz = [], cnt = [];
      let nextCid = 0;
      const seen = new Set();
      const faces = [];
      const fParts = mPartIds ? [] : null;
      for (let i = 0; i < nTris; i++) {
        const sv = i * 9;
        const x0 = mVerts[sv],     y0 = mVerts[sv + 1], z0 = mVerts[sv + 2];
        const x1 = mVerts[sv + 3], y1 = mVerts[sv + 4], z1 = mVerts[sv + 5];
        const x2 = mVerts[sv + 6], y2 = mVerts[sv + 7], z2 = mVerts[sv + 8];
        const k0 = Math.floor((x0 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y0 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z0 - minZ) * inv);
        const k1 = Math.floor((x1 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y1 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z1 - minZ) * inv);
        const k2 = Math.floor((x2 - minX) * inv) * VC_GRID_SHIFT2 + Math.floor((y2 - minY) * inv) * VC_GRID_SHIFT1 + Math.floor((z2 - minZ) * inv);

        let c0 = cells.get(k0);
        if (c0 === undefined) { c0 = nextCid++; cells.set(k0, c0); sx.push(x0); sy.push(y0); sz.push(z0); cnt.push(1); }
        else { sx[c0] += x0; sy[c0] += y0; sz[c0] += z0; cnt[c0]++; }

        let c1 = cells.get(k1);
        if (c1 === undefined) { c1 = nextCid++; cells.set(k1, c1); sx.push(x1); sy.push(y1); sz.push(z1); cnt.push(1); }
        else { sx[c1] += x1; sy[c1] += y1; sz[c1] += z1; cnt[c1]++; }

        let c2 = cells.get(k2);
        if (c2 === undefined) { c2 = nextCid++; cells.set(k2, c2); sx.push(x2); sy.push(y2); sz.push(z2); cnt.push(1); }
        else { sx[c2] += x2; sy[c2] += y2; sz[c2] += z2; cnt[c2]++; }

        if (c0 === c1 || c1 === c2 || c0 === c2) continue;
        const pt = mPartIds ? mPartIds[i] : 0;
        const fk = vcFaceKey(c0, c1, c2, nextCid < VC_GRID_SHIFT1, pt);
        if (!seen.has(fk)) {
          seen.add(fk);
          faces.push(c0, c1, c2);
          if (fParts) fParts.push(pt);
        }
      }
      return { sx, sy, sz, cnt, faces, fParts };
    }

    let st = passMesh(cell);
    if (st.faces.length / 3 > targetTris) {
      st = trimClusteredState(st, targetTris, minX, minY, minZ, span, cell);
    }
    const packed = finalizeClusteredBuffers(st, 0, 0, 0);
    return packed.count > 0 ? packed : {
      verts: mesh.verts,
      normals: mesh.normals,
      flags: mesh.flags,
      partIds: mesh.partIds || null,
      count: mesh.count
    };
  }

  function parseBinaryStl(buffer, totalTris) {
    const dv = new DataView(buffer);

    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    let ox = 0, oy = 0, oz = 0, hasOrigin = false;
    let signedVol6 = 0;
    let totalAreaMm2 = 0;
    let validTris = 0;
    const downZ = [];
    const downArea = [];

    // Pass 1: exact bbox + signed volume + surface area + overhang area
    for (let i = 0; i < totalTris; i++) {
      const off = 84 + i * 50;
      const x0 = dv.getFloat32(off + 12, true);
      const y0 = dv.getFloat32(off + 16, true);
      const z0 = dv.getFloat32(off + 20, true);
      const x1 = dv.getFloat32(off + 24, true);
      const y1 = dv.getFloat32(off + 28, true);
      const z1 = dv.getFloat32(off + 32, true);
      const x2 = dv.getFloat32(off + 36, true);
      const y2 = dv.getFloat32(off + 40, true);
      const z2 = dv.getFloat32(off + 44, true);

      if (
        !Number.isFinite(x0) || !Number.isFinite(y0) || !Number.isFinite(z0) ||
        !Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(z1) ||
        !Number.isFinite(x2) || !Number.isFinite(y2) || !Number.isFinite(z2)
      ) {
        continue;
      }
      if (!hasOrigin) {
        ox = x0; oy = y0; oz = z0; hasOrigin = true;
      }
      if (x0 < minX) minX = x0; if (x1 < minX) minX = x1; if (x2 < minX) minX = x2;
      if (x0 > maxX) maxX = x0; if (x1 > maxX) maxX = x1; if (x2 > maxX) maxX = x2;
      if (y0 < minY) minY = y0; if (y1 < minY) minY = y1; if (y2 < minY) minY = y2;
      if (y0 > maxY) maxY = y0; if (y1 > maxY) maxY = y1; if (y2 > maxY) maxY = y2;
      if (z0 < minZ) minZ = z0; if (z1 < minZ) minZ = z1; if (z2 < minZ) minZ = z2;
      if (z0 > maxZ) maxZ = z0; if (z1 > maxZ) maxZ = z1; if (z2 > maxZ) maxZ = z2;

      const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
      const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
      const cx = ay * bz - az * by;
      const cy = az * bx - ax * bz;
      const cz = ax * by - ay * bx;
      const norm = Math.hypot(cx, cy, cz);
      const area = 0.5 * norm;
      totalAreaMm2 += area;
      signedVol6 += (x0 - ox) * cx + (y0 - oy) * cy + (z0 - oz) * cz;
      if (norm > 1e-12 && cz < OVERHANG_NZ * norm) {
        downZ.push((z0 + z1 + z2) / 3);
        downArea.push(area);
      }
      validTris++;
    }

    if (!hasOrigin || validTris === 0) return null;

    const zThresh = minZ + OVERHANG_Z_CLEARANCE;
    let overhangAreaMm2 = 0;
    for (let i = 0; i < downZ.length; i++) {
      if (downZ[i] > zThresh) overhangAreaMm2 += downArea[i];
    }

    const midX = (minX + maxX) * 0.5;
    const midY = (minY + maxY) * 0.5;
    const baseZ = minZ;

    let verts, normals, flags, count, overhangCount;
    if (validTris > MAX_RENDER_TRIS) {
      const clustered = clusterBinaryStlForRender(
        dv, totalTris, validTris, MAX_RENDER_TRIS,
        minX, minY, minZ, maxX, maxY, maxZ, midX, midY, baseZ
      );
      verts = clustered.verts;
      normals = clustered.normals;
      flags = clustered.flags;
      count = clustered.count;
      overhangCount = clustered.overhangCount;
    } else {
      verts = new Float32Array(validTris * 9);
      normals = new Float32Array(validTris * 3);
      flags = new Uint8Array(validTris);
      count = 0;
      overhangCount = 0;

      for (let i = 0; i < totalTris; i++) {
        const off = 84 + i * 50;
        const x0 = dv.getFloat32(off + 12, true);
        const y0 = dv.getFloat32(off + 16, true);
        const z0 = dv.getFloat32(off + 20, true);
        const x1 = dv.getFloat32(off + 24, true);
        const y1 = dv.getFloat32(off + 28, true);
        const z1 = dv.getFloat32(off + 32, true);
        const x2 = dv.getFloat32(off + 36, true);
        const y2 = dv.getFloat32(off + 40, true);
        const z2 = dv.getFloat32(off + 44, true);
        if (
          !Number.isFinite(x0) || !Number.isFinite(y0) || !Number.isFinite(z0) ||
          !Number.isFinite(x1) || !Number.isFinite(y1) || !Number.isFinite(z1) ||
          !Number.isFinite(x2) || !Number.isFinite(y2) || !Number.isFinite(z2)
        ) {
          continue;
        }
        const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
        const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
        const cx = ay * bz - az * by;
        const cy = az * bx - ax * bz;
        const cz = ax * by - ay * bx;
        const len = Math.hypot(cx, cy, cz);
        if (len < 1e-12) continue;
        const inv = 1 / len;
        const nx = cx * inv, ny = cy * inv, nz = cz * inv;

        const vIdx = count * 9;
        verts[vIdx] = x0 - midX;     verts[vIdx + 1] = y0 - midY; verts[vIdx + 2] = z0 - baseZ;
        verts[vIdx + 3] = x1 - midX; verts[vIdx + 4] = y1 - midY; verts[vIdx + 5] = z1 - baseZ;
        verts[vIdx + 6] = x2 - midX; verts[vIdx + 7] = y2 - midY; verts[vIdx + 8] = z2 - baseZ;

        const nIdx = count * 3;
        normals[nIdx] = nx; normals[nIdx + 1] = ny; normals[nIdx + 2] = nz;

        const zMid = ((z0 + z1 + z2) / 3) - baseZ;
        if (nz < OVERHANG_NZ && zMid > OVERHANG_Z_CLEARANCE) {
          flags[count] = 1;
          overhangCount++;
        }
        count++;
      }
      verts = verts.subarray(0, count * 9);
      normals = normals.subarray(0, count * 3);
      flags = flags.subarray(0, count);
    }

    return buildMeshObject(
      verts,
      normals,
      flags,
      count,
      overhangCount,
      maxX - minX,
      maxY - minY,
      maxZ - minZ,
      signedVol6,
      totalAreaMm2,
      overhangAreaMm2,
      validTris,
      { minX, maxX, minY, maxY, minZ, maxZ, midX, midY, baseZ }
    );
  }

  function parseAsciiStl(buffer) {
    const text = new TextDecoder("utf-8", { fatal: false }).decode(buffer);
    const lines = text.split(/\r?\n/);
    const rawTris = [];
    let vBuf = [];

    for (let i = 0; i < lines.length; i++) {
      const line = lines[i].trim();
      if (!line) continue;
      if (line.length >= 6 && (line[0] === "v" || line[0] === "V") && /^vertex\s+/i.test(line)) {
        const parts = line.split(/\s+/);
        if (parts.length >= 4) {
          const x = Number(parts[1]);
          const y = Number(parts[2]);
          const z = Number(parts[3]);
          if (Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(z)) {
            vBuf.push(x, y, z);
            if (vBuf.length === 9) {
              rawTris.push(vBuf);
              vBuf = [];
              if (rawTris.length >= MAX_STL_TRIANGLES) break;
            }
          }
        }
      } else if (/^end(loop|facet)/i.test(line)) {
        vBuf = [];
      }
    }

    const totalTris = rawTris.length;
    if (!totalTris) return null;

    let minX = Infinity, minY = Infinity, minZ = Infinity;
    let maxX = -Infinity, maxY = -Infinity, maxZ = -Infinity;
    const ox = rawTris[0][0], oy = rawTris[0][1], oz = rawTris[0][2];
    let signedVol6 = 0;
    let totalAreaMm2 = 0;
    const downZ = [];
    const downArea = [];

    for (let i = 0; i < totalTris; i++) {
      const t = rawTris[i];
      const x0 = t[0], y0 = t[1], z0 = t[2];
      const x1 = t[3], y1 = t[4], z1 = t[5];
      const x2 = t[6], y2 = t[7], z2 = t[8];
      if (x0 < minX) minX = x0; if (x1 < minX) minX = x1; if (x2 < minX) minX = x2;
      if (x0 > maxX) maxX = x0; if (x1 > maxX) maxX = x1; if (x2 > maxX) maxX = x2;
      if (y0 < minY) minY = y0; if (y1 < minY) minY = y1; if (y2 < minY) minY = y2;
      if (y0 > maxY) maxY = y0; if (y1 > maxY) maxY = y1; if (y2 > maxY) maxY = y2;
      if (z0 < minZ) minZ = z0; if (z1 < minZ) minZ = z1; if (z2 < minZ) minZ = z2;
      if (z0 > maxZ) maxZ = z0; if (z1 > maxZ) maxZ = z1; if (z2 > maxZ) maxZ = z2;

      const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
      const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
      const cx = ay * bz - az * by;
      const cy = az * bx - ax * bz;
      const cz = ax * by - ay * bx;
      const norm = Math.hypot(cx, cy, cz);
      const area = 0.5 * norm;
      totalAreaMm2 += area;
      signedVol6 += (x0 - ox) * cx + (y0 - oy) * cy + (z0 - oz) * cz;
      if (norm > 1e-12 && cz < OVERHANG_NZ * norm) {
        downZ.push((z0 + z1 + z2) / 3);
        downArea.push(area);
      }
    }

    const zThresh = minZ + OVERHANG_Z_CLEARANCE;
    let overhangAreaMm2 = 0;
    for (let i = 0; i < downZ.length; i++) {
      if (downZ[i] > zThresh) overhangAreaMm2 += downArea[i];
    }

    const midX = (minX + maxX) * 0.5;
    const midY = (minY + maxY) * 0.5;
    const baseZ = minZ;

    let verts, normals, flags, count, overhangCount;
    if (totalTris > MAX_RENDER_TRIS) {
      const clustered = clusterRawTrisForRender(
        rawTris, MAX_RENDER_TRIS,
        minX, minY, minZ, maxX, maxY, maxZ, midX, midY, baseZ
      );
      verts = clustered.verts;
      normals = clustered.normals;
      flags = clustered.flags;
      count = clustered.count;
      overhangCount = clustered.overhangCount;
    } else {
      verts = new Float32Array(totalTris * 9);
      normals = new Float32Array(totalTris * 3);
      flags = new Uint8Array(totalTris);
      count = 0;
      overhangCount = 0;

      for (let i = 0; i < totalTris; i++) {
        const t = rawTris[i];
        const x0 = t[0], y0 = t[1], z0 = t[2];
        const x1 = t[3], y1 = t[4], z1 = t[5];
        const x2 = t[6], y2 = t[7], z2 = t[8];
        const ax = x1 - x0, ay = y1 - y0, az = z1 - z0;
        const bx = x2 - x0, by = y2 - y0, bz = z2 - z0;
        const cx = ay * bz - az * by;
        const cy = az * bx - ax * bz;
        const cz = ax * by - ay * bx;
        const len = Math.hypot(cx, cy, cz);
        if (len < 1e-12) continue;
        const inv = 1 / len;
        const nx = cx * inv, ny = cy * inv, nz = cz * inv;

        const vIdx = count * 9;
        verts[vIdx] = x0 - midX;     verts[vIdx + 1] = y0 - midY; verts[vIdx + 2] = z0 - baseZ;
        verts[vIdx + 3] = x1 - midX; verts[vIdx + 4] = y1 - midY; verts[vIdx + 5] = z1 - baseZ;
        verts[vIdx + 6] = x2 - midX; verts[vIdx + 7] = y2 - midY; verts[vIdx + 8] = z2 - baseZ;

        const nIdx = count * 3;
        normals[nIdx] = nx; normals[nIdx + 1] = ny; normals[nIdx + 2] = nz;

        const zMid = ((z0 + z1 + z2) / 3) - baseZ;
        if (nz < OVERHANG_NZ && zMid > OVERHANG_Z_CLEARANCE) {
          flags[count] = 1;
          overhangCount++;
        }
        count++;
      }
      verts = verts.subarray(0, count * 9);
      normals = normals.subarray(0, count * 3);
      flags = flags.subarray(0, count);
    }

    return buildMeshObject(
      verts,
      normals,
      flags,
      count,
      overhangCount,
      maxX - minX,
      maxY - minY,
      maxZ - minZ,
      signedVol6,
      totalAreaMm2,
      overhangAreaMm2,
      totalTris,
      { minX, maxX, minY, maxY, minZ, maxZ, midX, midY, baseZ }
    );
  }

  function buildMeshObject(
    verts,
    normals,
    flags,
    count,
    overhangCount,
    w,
    d,
    h,
    signedVol6,
    totalAreaMm2,
    overhangAreaMm2,
    triangleCount,
    bounds
  ) {
    if (!count) return null;
    const safeW = Math.max(0, w);
    const safeD = Math.max(0, d);
    const safeH = Math.max(0, h);
    const maxDim = Math.max(safeW, safeD, safeH, 1e-3);
    const radius = Math.hypot(safeW * 0.5, safeD * 0.5, safeH * 0.5) || maxDim * 0.5;
    const bboxVolCm3 = (safeW * safeD * safeH) / 1000;
    const rawVolCm3 = Math.abs(signedVol6 || 0) / 6000;
    const volumeCm3 = bboxVolCm3 > 0 ? Math.min(rawVolCm3, bboxVolCm3) : 0;
    const surfaceAreaCm2 = (totalAreaMm2 || 0) / 100;
    const overhangPct = totalAreaMm2 > 0
      ? Math.round((1000 * (overhangAreaMm2 || 0)) / totalAreaMm2) / 10
      : 0;
    const b = bounds || {
      minX: -safeW * 0.5,
      maxX: safeW * 0.5,
      minY: -safeD * 0.5,
      maxY: safeD * 0.5,
      minZ: 0,
      maxZ: safeH,
      midX: 0,
      midY: 0,
      baseZ: 0
    };
    return {
      verts,
      normals,
      flags,
      partIds: null,
      count,
      triangleCount: triangleCount || count,
      overhangCount,
      overhangPct,
      volumeCm3,
      surfaceAreaCm2,
      totalAreaMm2: totalAreaMm2 || 0,
      overhangAreaMm2: overhangAreaMm2 || 0,
      w: safeW,
      d: safeD,
      h: safeH,
      minX: b.minX,
      maxX: b.maxX,
      minY: b.minY,
      maxY: b.maxY,
      minZ: b.minZ,
      maxZ: b.maxZ,
      midX: b.midX,
      midY: b.midY,
      baseZ: b.baseZ,
      maxDim,
      radius,
      outwardWinding: signedVol6 > 0,
      order: new Int32Array(count),
      depths: new Float32Array(count),
      proj: new Float32Array(count * 6),
      shades: new Float32Array(count)
    };
  }

  function combineMeshes(mesh1, mesh2) {
    if (!mesh1 && !mesh2) return null;
    if (!mesh2) return mesh1;
    if (!mesh1) return mesh2;

    const uMinX = Math.min(mesh1.minX, mesh2.minX);
    const uMaxX = Math.max(mesh1.maxX, mesh2.maxX);
    const uMinY = Math.min(mesh1.minY, mesh2.minY);
    const uMaxY = Math.max(mesh1.maxY, mesh2.maxY);
    const uMinZ = Math.min(mesh1.minZ, mesh2.minZ);
    const uMaxZ = Math.max(mesh1.maxZ, mesh2.maxZ);
    const uMidX = (uMinX + uMaxX) * 0.5;
    const uMidY = (uMinY + uMaxY) * 0.5;
    const uBaseZ = uMinZ;

    const dx1 = mesh1.midX - uMidX;
    const dy1 = mesh1.midY - uMidY;
    const dz1 = mesh1.baseZ - uBaseZ;
    const dx2 = mesh2.midX - uMidX;
    const dy2 = mesh2.midY - uMidY;
    const dz2 = mesh2.baseZ - uBaseZ;

    const rawTotal = mesh1.count + mesh2.count;
    let src1 = mesh1;
    let src2 = mesh2;
    if (rawTotal > MAX_RENDER_TRIS) {
      const b1 = Math.max(400, Math.floor((MAX_RENDER_TRIS * mesh1.count) / rawTotal));
      const b2 = Math.max(400, MAX_RENDER_TRIS - b1);
      src1 = clusterMeshObjectForCombine(mesh1, b1);
      src2 = clusterMeshObjectForCombine(mesh2, b2);
    }
    const cap = src1.count + src2.count;

    const verts = new Float32Array(cap * 9);
    const normals = new Float32Array(cap * 3);
    const flags = new Uint8Array(cap);
    const partIds = new Uint8Array(cap);

    let out = 0;
    let overhangCount = 0;

    for (let i = 0; i < src1.count && out < cap; i++) {
      const sv = i * 9, dv = out * 9;
      verts[dv]     = src1.verts[sv]     + dx1;
      verts[dv + 1] = src1.verts[sv + 1] + dy1;
      verts[dv + 2] = src1.verts[sv + 2] + dz1;
      verts[dv + 3] = src1.verts[sv + 3] + dx1;
      verts[dv + 4] = src1.verts[sv + 4] + dy1;
      verts[dv + 5] = src1.verts[sv + 5] + dz1;
      verts[dv + 6] = src1.verts[sv + 6] + dx1;
      verts[dv + 7] = src1.verts[sv + 7] + dy1;
      verts[dv + 8] = src1.verts[sv + 8] + dz1;

      const sn = i * 3, dn = out * 3;
      normals[dn] = src1.normals[sn];
      normals[dn + 1] = src1.normals[sn + 1];
      normals[dn + 2] = src1.normals[sn + 2];

      const fl = src1.flags[i];
      flags[out] = fl;
      if (fl === 1) overhangCount++;
      partIds[out] = 0;
      out++;
    }

    for (let i = 0; i < src2.count && out < cap; i++) {
      const sv = i * 9, dv = out * 9;
      verts[dv]     = src2.verts[sv]     + dx2;
      verts[dv + 1] = src2.verts[sv + 1] + dy2;
      verts[dv + 2] = src2.verts[sv + 2] + dz2;
      verts[dv + 3] = src2.verts[sv + 3] + dx2;
      verts[dv + 4] = src2.verts[sv + 4] + dy2;
      verts[dv + 5] = src2.verts[sv + 5] + dz2;
      verts[dv + 6] = src2.verts[sv + 6] + dx2;
      verts[dv + 7] = src2.verts[sv + 7] + dy2;
      verts[dv + 8] = src2.verts[sv + 8] + dz2;

      const sn = i * 3, dn = out * 3;
      normals[dn] = src2.normals[sn];
      normals[dn + 1] = src2.normals[sn + 1];
      normals[dn + 2] = src2.normals[sn + 2];

      const fl = src2.flags[i];
      flags[out] = fl;
      if (fl === 1) overhangCount++;
      partIds[out] = 1;
      out++;
    }

    const safeW = Math.max(0, uMaxX - uMinX);
    const safeD = Math.max(0, uMaxY - uMinY);
    const safeH = Math.max(0, uMaxZ - uMinZ);
    const maxDim = Math.max(safeW, safeD, safeH, 1e-3);
    const radius = Math.hypot(safeW * 0.5, safeD * 0.5, safeH * 0.5) || maxDim * 0.5;
    const totalAreaMm2 = (mesh1.totalAreaMm2 || 0) + (mesh2.totalAreaMm2 || 0);
    const overhangAreaMm2 = (mesh1.overhangAreaMm2 || 0) + (mesh2.overhangAreaMm2 || 0);
    const overhangPct = totalAreaMm2 > 0
      ? Math.round((1000 * overhangAreaMm2) / totalAreaMm2) / 10
      : Math.max(mesh1.overhangPct || 0, mesh2.overhangPct || 0);

    return {
      verts: verts.subarray(0, out * 9),
      normals: normals.subarray(0, out * 3),
      flags: flags.subarray(0, out),
      partIds: partIds.subarray(0, out),
      count: out,
      triangleCount: (mesh1.triangleCount || mesh1.count) + (mesh2.triangleCount || mesh2.count),
      overhangCount,
      overhangPct,
      volumeCm3: (mesh1.volumeCm3 || 0) + (mesh2.volumeCm3 || 0),
      surfaceAreaCm2: (mesh1.surfaceAreaCm2 || 0) + (mesh2.surfaceAreaCm2 || 0),
      totalAreaMm2,
      overhangAreaMm2,
      w: safeW,
      d: safeD,
      h: safeH,
      minX: uMinX,
      maxX: uMaxX,
      minY: uMinY,
      maxY: uMaxY,
      minZ: uMinZ,
      maxZ: uMaxZ,
      midX: uMidX,
      midY: uMidY,
      baseZ: uBaseZ,
      maxDim,
      radius,
      outwardWinding: Boolean(mesh1.outwardWinding && mesh2.outwardWinding),
      order: new Int32Array(out),
      depths: new Float32Array(out),
      proj: new Float32Array(out * 6),
      shades: new Float32Array(out)
    };
  }

  function runShelfPack(items, maxW, maxD, gap) {
    let curX = 0;
    let curY = 0;
    let rowD = 0;
    let packedW = 0;
    let maxH = 0;
    const placed = [];

    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (curX > 0 && curX + gap + it.w > maxW + 1e-6) {
        curX = 0;
        curY += rowD + gap;
        rowD = 0;
      }
      const x = curX;
      const y = curY;
      placed.push({ item: it, x, y });
      curX = x + it.w;
      if (curX > packedW) packedW = curX;
      curX += gap;
      if (it.d > rowD) rowD = it.d;
      if (it.h > maxH) maxH = it.h;
    }

    const packedD = placed.length ? (curY + rowD) : 0;
    const fitsBed = packedW <= maxW + 1e-6 && packedD <= maxD + 1e-6;
    const overflow = Math.max(0, packedW - maxW) + Math.max(0, packedD - maxD);

    const placements = placed.map(({ item, x, y }) => ({
      mesh: item.mesh,
      index: item.index,
      offsetX: (x + item.w * 0.5) - packedW * 0.5,
      offsetY: (y + item.d * 0.5) - packedD * 0.5,
      offsetZ: 0
    }));

    return {
      placements,
      packedW,
      packedD,
      maxH,
      fitsBed,
      overflow,
      bedWUsed: maxW,
      bedDUsed: maxD
    };
  }

  function packMeshesOnBed(meshes, bedW, bedD, gapMm) {
    const valid = [];
    if (Array.isArray(meshes)) {
      for (let i = 0; i < meshes.length; i++) {
        const m = resolveMeshInput(meshes[i]);
        if (m) {
          valid.push({ mesh: m, index: i, w: m.w, d: m.d, h: m.h });
        }
      }
    }
    const safeBedW = Number(bedW) > 0 ? Number(bedW) : BUILD_VOLUME_FDM_MM[0];
    const safeBedD = Number(bedD) > 0 ? Number(bedD) : BUILD_VOLUME_FDM_MM[1];
    const gap = Number.isFinite(gapMm) && gapMm >= 0 ? gapMm : 6;

    if (!valid.length) {
      return {
        placements: [],
        packedW: 0,
        packedD: 0,
        maxH: 0,
        fitsBed: true,
        bedWUsed: safeBedW,
        bedDUsed: safeBedD
      };
    }

    // Deterministic tallest-depth / largest-footprint first ordering
    const sorted = valid.slice().sort((a, b) => {
      const da = Math.max(a.d, a.w);
      const db = Math.max(b.d, b.w);
      if (Math.abs(db - da) > 1e-4) return db - da;
      const areaDiff = (b.w * b.d) - (a.w * a.d);
      if (Math.abs(areaDiff) > 1e-4) return areaDiff;
      return a.index - b.index;
    });

    let best = runShelfPack(sorted, safeBedW, safeBedD, gap);
    if (!best.fitsBed && Math.abs(safeBedW - safeBedD) > 1e-3) {
      const alt = runShelfPack(sorted, safeBedD, safeBedW, gap);
      if (alt.fitsBed || alt.overflow < best.overflow) {
        best = alt;
      }
    }

    return {
      placements: best.placements,
      packedW: best.packedW,
      packedD: best.packedD,
      maxH: best.maxH,
      fitsBed: best.fitsBed,
      bedWUsed: best.bedWUsed,
      bedDUsed: best.bedDUsed
    };
  }

  function combinePackedMeshes(placements, packedInfo) {
    if (!Array.isArray(placements) || !placements.length) return null;
    if (placements.length === 1) {
      return placements[0].mesh;
    }

    let rawTotal = 0;
    let totalTriCount = 0;
    let totalAreaMm2 = 0;
    let overhangAreaMm2 = 0;
    let volumeCm3 = 0;
    let surfaceAreaCm2 = 0;
    let allOutward = true;
    for (let i = 0; i < placements.length; i++) {
      const m = placements[i].mesh;
      rawTotal += m.count;
      totalTriCount += (m.triangleCount || m.count);
      totalAreaMm2 += (m.totalAreaMm2 || 0);
      overhangAreaMm2 += (m.overhangAreaMm2 || 0);
      volumeCm3 += (m.volumeCm3 || 0);
      surfaceAreaCm2 += (m.surfaceAreaCm2 || 0);
      if (!m.outwardWinding) allOutward = false;
    }

    const needCluster = rawTotal > MAX_RENDER_TRIS;
    const clusteredByMesh = new Map();
    const sources = [];
    let cap = 0;
    for (let i = 0; i < placements.length; i++) {
      const m = placements[i].mesh;
      let src = m;
      if (needCluster) {
        const budget = Math.max(400, Math.floor((MAX_RENDER_TRIS * m.count) / rawTotal));
        let cached = clusteredByMesh.get(m);
        if (!cached || cached.budget !== budget) {
          cached = { budget, data: clusterMeshObjectForCombine(m, budget) };
          clusteredByMesh.set(m, cached);
        }
        src = cached.data;
      }
      sources.push(src);
      cap += src.count;
    }

    const verts = new Float32Array(cap * 9);
    const normals = new Float32Array(cap * 3);
    const flags = new Uint8Array(cap);
    const hasPartIds = placements.some((pl) => pl && pl.mesh && pl.mesh.partIds);
    const partIds = hasPartIds ? new Uint8Array(cap) : null;
    const partFootprints = [];

    let out = 0;
    let overhangCount = 0;

    for (let p = 0; p < placements.length; p++) {
      const pl = placements[p];
      const m = pl.mesh;
      const src = sources[p];
      const dx = pl.offsetX;
      const dy = pl.offsetY;
      const dz = pl.offsetZ || 0;
      partFootprints.push({
        cx: dx,
        cy: dy,
        hw: m.w * 0.5,
        hd: m.d * 0.5
      });

      for (let i = 0; i < src.count && out < cap; i++) {
        const sv = i * 9, dv = out * 9;
        verts[dv]     = src.verts[sv]     + dx;
        verts[dv + 1] = src.verts[sv + 1] + dy;
        verts[dv + 2] = src.verts[sv + 2] + dz;
        verts[dv + 3] = src.verts[sv + 3] + dx;
        verts[dv + 4] = src.verts[sv + 4] + dy;
        verts[dv + 5] = src.verts[sv + 5] + dz;
        verts[dv + 6] = src.verts[sv + 6] + dx;
        verts[dv + 7] = src.verts[sv + 7] + dy;
        verts[dv + 8] = src.verts[sv + 8] + dz;

        const sn = i * 3, dn = out * 3;
        normals[dn]     = src.normals[sn];
        normals[dn + 1] = src.normals[sn + 1];
        normals[dn + 2] = src.normals[sn + 2];

        const fl = src.flags[i];
        flags[out] = fl;
        if (partIds) {
          partIds[out] = src.partIds ? src.partIds[i] : 0;
        }
        if (fl === 1) overhangCount++;
        out++;
      }
    }

    const safeW = Math.max(0, packedInfo ? packedInfo.packedW : 0);
    const safeD = Math.max(0, packedInfo ? packedInfo.packedD : 0);
    const safeH = Math.max(0, packedInfo ? packedInfo.maxH : 0);
    const maxDim = Math.max(safeW, safeD, safeH, 1e-3);
    const radius = Math.hypot(safeW * 0.5, safeD * 0.5, safeH * 0.5) || maxDim * 0.5;
    const overhangPct = totalAreaMm2 > 0
      ? Math.round((1000 * overhangAreaMm2) / totalAreaMm2) / 10
      : 0;

    return {
      verts: verts.subarray(0, out * 9),
      normals: normals.subarray(0, out * 3),
      flags: flags.subarray(0, out),
      partIds: partIds ? partIds.subarray(0, out) : null,
      partFootprints,
      count: out,
      triangleCount: totalTriCount,
      overhangCount,
      overhangPct,
      volumeCm3,
      surfaceAreaCm2,
      totalAreaMm2,
      overhangAreaMm2,
      w: safeW,
      d: safeD,
      h: safeH,
      minX: -safeW * 0.5,
      maxX: safeW * 0.5,
      minY: -safeD * 0.5,
      maxY: safeD * 0.5,
      minZ: 0,
      maxZ: safeH,
      midX: 0,
      midY: 0,
      baseZ: 0,
      maxDim,
      radius,
      outwardWinding: allOutward,
      order: new Int32Array(out),
      depths: new Float32Array(out),
      proj: new Float32Array(out * 6),
      shades: new Float32Array(out)
    };
  }

  function parseBuffer(buffer) {
    if (!buffer || !(buffer instanceof ArrayBuffer) || buffer.byteLength === 0) return null;
    const det = isBinaryStl(buffer);
    return det.binary ? parseBinaryStl(buffer, det.count) : parseAsciiStl(buffer);
  }

  function computeFdmPlasticWeightG(volCm3, surfaceAreaCm2) {
    const shellCm3 = surfaceAreaCm2 * 0.084;
    const plasticCm3 = shellCm3 + Math.max(0, volCm3 - shellCm3) * 0.15;
    const rawWeightG = plasticCm3 * 1.24;
    if (volCm3 > 0) {
      const minW = 0.22 * volCm3 * 1.24;
      const maxW = volCm3 * 1.24;
      return Math.max(minW, Math.min(maxW, rawWeightG));
    }
    return Math.max(0.1, rawWeightG);
  }

  function estimatePrint(mesh, track, daytimeCapMinutes, extraOpts) {
    if (!mesh) return null;
    const trackNorm = String(track || "").trim().toLowerCase() === "sla" ? "sla" : "fdm";
    const capMin = Number.isFinite(daytimeCapMinutes) && daytimeCapMinutes > 0 ? daytimeCapMinutes : 180;
    const bed = trackNorm === "sla" ? BUILD_VOLUME_SLA_MM : BUILD_VOLUME_FDM_MM;
    const w = mesh.w, d = mesh.d, h = mesh.h;
    const dims = [
      Math.round(w * 10) / 10,
      Math.round(d * 10) / 10,
      Math.round(h * 10) / 10
    ];
    const fitsBuildVolume =
      Math.max(w, d) <= Math.max(bed[0], bed[1]) + 1e-6 &&
      Math.min(w, d) <= Math.min(bed[0], bed[1]) + 1e-6 &&
      h <= bed[2] + 1e-6;
    const tooSmall = Math.max(w, d, h) < 5.0;
    const overhangPct = Number.isFinite(mesh.overhangPct) ? mesh.overhangPct : 0;
    const needsSupports = overhangPct >= OVERHANG_SUPPORT_PCT;
    const volCm3 = Number.isFinite(mesh.volumeCm3) ? mesh.volumeCm3 : 0;
    const surfaceAreaCm2 = Number.isFinite(mesh.surfaceAreaCm2) ? mesh.surfaceAreaCm2 : 0;
    const colorMode = extraOpts && extraOpts.colorMode ? String(extraOpts.colorMode) : "single";

    let weightG = null;
    let volumeMl = null;
    let estMinutes = 0;

    if (trackNorm === "fdm") {
      const weightGVal = computeFdmPlasticWeightG(volCm3, surfaceAreaCm2);
      const extrudedMm3 = (weightGVal / 1.24) * 1000;
      const extrusionSec = extrudedMm3 / 12.0;
      const layerSec = (h / 0.20) * 1.6;
      const swapSec = colorMode === "layer_swap" ? 90.0 : 0.0;
      const purgeG = colorMode === "layer_swap" ? 1.5 : 0.0;
      estMinutes = Math.max(8, Math.round((extrusionSec + layerSec + swapSec) / 60.0 + 6.0));
      weightG = Math.round((weightGVal + purgeG) * 10) / 10;
    } else {
      volumeMl = Math.round(volCm3 * 1.15 * 10) / 10;
      estMinutes = Math.max(12, Math.round(((h / 0.10) * 4.5) / 60.0 + 12.0));
    }

    const autoOvernight = estMinutes > capMin;
    const timeBucket = autoOvernight
      ? "overnight"
      : (estMinutes < 60 ? "<1h" : (estMinutes <= 180 ? "1-3h" : "3-6h"));

    return {
      track: trackNorm,
      colorMode: trackNorm === "fdm" ? colorMode : "single",
      dims,
      bedMm: bed.slice(),
      fitsBuildVolume,
      tooSmall,
      overhangPct,
      needsSupports,
      estMinutes,
      weightG,
      volumeMl,
      autoOvernight,
      timeBucket
    };
  }

  function estimateDualPrint(mesh1, mesh2, track, daytimeCapMinutes, extraOpts) {
    if (!mesh1 && !mesh2) return null;
    if (!mesh2) return estimatePrint(mesh1, track, daytimeCapMinutes);
    if (!mesh1) return estimatePrint(mesh2, track, daytimeCapMinutes);

    const trackNorm = String(track || "").trim().toLowerCase() === "sla" ? "sla" : "fdm";
    const capMin = Number.isFinite(daytimeCapMinutes) && daytimeCapMinutes > 0 ? daytimeCapMinutes : 180;
    const bed = trackNorm === "sla" ? BUILD_VOLUME_SLA_MM : BUILD_VOLUME_FDM_MM;
    const rawCopies = extraOpts && Number(extraOpts.copies);
    const copies = Number.isFinite(rawCopies) && rawCopies >= 1 ? Math.min(20, Math.round(rawCopies)) : 1;

    const uMinX = Math.min(mesh1.minX, mesh2.minX);
    const uMaxX = Math.max(mesh1.maxX, mesh2.maxX);
    const uMinY = Math.min(mesh1.minY, mesh2.minY);
    const uMaxY = Math.max(mesh1.maxY, mesh2.maxY);
    const uMinZ = Math.min(mesh1.minZ, mesh2.minZ);
    const uMaxZ = Math.max(mesh1.maxZ, mesh2.maxZ);

    const w = Math.max(0, uMaxX - uMinX);
    const d = Math.max(0, uMaxY - uMinY);
    const h = Math.max(0, uMaxZ - uMinZ);
    let dims = [
      Math.round(w * 10) / 10,
      Math.round(d * 10) / 10,
      Math.round(h * 10) / 10
    ];
    let fitsBuildVolume =
      Math.max(w, d) <= Math.max(bed[0], bed[1]) + 1e-6 &&
      Math.min(w, d) <= Math.min(bed[0], bed[1]) + 1e-6 &&
      h <= bed[2] + 1e-6;
    if (copies > 1) {
      const footprints = Array.from({ length: copies }, (_, index) => ({ w, d, h, index }));
      const packed = runShelfPack(footprints, bed[0], bed[1], 6);
      dims = [
        Math.round(packed.packedW * 10) / 10,
        Math.round(packed.packedD * 10) / 10,
        Math.round(h * 10) / 10
      ];
      fitsBuildVolume = Boolean(packed.fitsBed && h <= bed[2] + 1e-6);
    }
    const tooSmall = Math.max(w, d, h) < 5.0;

    const totalAreaMm2 = (mesh1.totalAreaMm2 || 0) + (mesh2.totalAreaMm2 || 0);
    const overhangAreaMm2 = (mesh1.overhangAreaMm2 || 0) + (mesh2.overhangAreaMm2 || 0);
    const overhangPct = totalAreaMm2 > 0
      ? Math.round((1000 * overhangAreaMm2) / totalAreaMm2) / 10
      : Math.max(mesh1.overhangPct || 0, mesh2.overhangPct || 0);
    const needsSupports = overhangPct >= OVERHANG_SUPPORT_PCT;

    const overlapZMm = Math.max(0, Math.min(mesh1.maxZ, mesh2.maxZ) - Math.max(mesh1.minZ, mesh2.minZ));
    const swapCount = overlapZMm <= 0.2 ? 1 : Math.max(1, Math.round(overlapZMm / 0.20));

    let weightG = null;
    let volumeMl = null;
    let estMinutes = 0;

    if (trackNorm === "fdm") {
      const w1 = computeFdmPlasticWeightG(mesh1.volumeCm3 || 0, mesh1.surfaceAreaCm2 || 0);
      const w2 = computeFdmPlasticWeightG(mesh2.volumeCm3 || 0, mesh2.surfaceAreaCm2 || 0);
      const baseWeightG = (w1 + w2) * copies;
      const extrudedMm3 = (baseWeightG / 1.24) * 1000;
      const extrusionSec = extrudedMm3 / 12.0;
      const layerSec = (h / 0.20) * 1.6;
      const swapSec = swapCount <= 1 ? 90.0 : swapCount * 65.0;
      const purgeG = swapCount <= 1 ? 1.5 : (1.5 + swapCount * 0.35);
      estMinutes = Math.max(10, Math.round((extrusionSec + layerSec + swapSec) / 60.0 + 6.0));
      weightG = Math.round((baseWeightG + purgeG) * 10) / 10;
    } else {
      const totalVol = ((mesh1.volumeCm3 || 0) + (mesh2.volumeCm3 || 0)) * copies;
      volumeMl = Math.round(totalVol * 1.15 * 10) / 10;
      estMinutes = Math.max(12, Math.round(((h / 0.10) * 4.5) / 60.0 + 12.0 + 2.0 * (copies - 1)));
    }

    const autoOvernight = estMinutes > capMin;
    const timeBucket = autoOvernight
      ? "overnight"
      : (estMinutes < 60 ? "<1h" : (estMinutes <= 180 ? "1-3h" : "3-6h"));

    return {
      track: trackNorm,
      colorMode: trackNorm === "fdm" ? "two_part" : "single",
      copies,
      partCount: copies,
      dims,
      bedMm: bed.slice(),
      fitsBuildVolume,
      tooSmall,
      overhangPct,
      needsSupports,
      estMinutes,
      weightG,
      volumeMl,
      overlapZMm: Math.round(overlapZMm * 10) / 10,
      swapCount,
      autoOvernight,
      timeBucket
    };
  }

  function estimateMultiPrint(meshes, track, daytimeCapMinutes, extraOpts) {
    const valid = [];
    if (Array.isArray(meshes)) {
      for (let i = 0; i < meshes.length; i++) {
        const m = resolveMeshInput(meshes[i]);
        if (m) valid.push(m);
      }
    }
    if (!valid.length) return null;
    if (valid.length === 1) {
      const single = estimatePrint(valid[0], track, daytimeCapMinutes, extraOpts);
      if (!single) return null;
      single.partCount = 1;
      single.parts = [
        {
          dims: single.dims.slice(),
          estMinutes: single.estMinutes,
          weightG: single.weightG,
          volumeMl: single.volumeMl
        }
      ];
      return single;
    }

    const trackNorm = String(track || "").trim().toLowerCase() === "sla" ? "sla" : "fdm";
    const capMin = Number.isFinite(daytimeCapMinutes) && daytimeCapMinutes > 0 ? daytimeCapMinutes : 180;
    const bed = trackNorm === "sla" ? BUILD_VOLUME_SLA_MM : BUILD_VOLUME_FDM_MM;
    const gapMm = extraOpts && Number.isFinite(extraOpts.gapMm) ? extraOpts.gapMm : 6;
    const colorMode = extraOpts && extraOpts.colorMode ? String(extraOpts.colorMode) : "single";

    const packed = packMeshesOnBed(valid, bed[0], bed[1], gapMm);
    const w = packed.packedW;
    const d = packed.packedD;
    const h = packed.maxH;
    const dims = [
      Math.round(w * 10) / 10,
      Math.round(d * 10) / 10,
      Math.round(h * 10) / 10
    ];
    const fitsBuildVolume = Boolean(packed.fitsBed && h <= bed[2] + 1e-6);
    const tooSmall = valid.every((m) => Math.max(m.w, m.d, m.h) < 5.0);

    let totalAreaMm2 = 0;
    let overhangAreaMm2 = 0;
    let totalVolCm3 = 0;
    let totalPlasticG = 0;
    const parts = [];

    for (let i = 0; i < valid.length; i++) {
      const m = valid[i];
      totalAreaMm2 += (m.totalAreaMm2 || 0);
      overhangAreaMm2 += (m.overhangAreaMm2 || 0);
      totalVolCm3 += (m.volumeCm3 || 0);
      const partEst = estimatePrint(m, trackNorm, capMin, { colorMode: "single" });
      if (trackNorm === "fdm") {
        totalPlasticG += computeFdmPlasticWeightG(m.volumeCm3 || 0, m.surfaceAreaCm2 || 0);
      }
      parts.push({
        dims: partEst ? partEst.dims : [Math.round(m.w * 10) / 10, Math.round(m.d * 10) / 10, Math.round(m.h * 10) / 10],
        estMinutes: partEst ? partEst.estMinutes : 0,
        weightG: partEst ? partEst.weightG : null,
        volumeMl: partEst ? partEst.volumeMl : null
      });
    }

    const overhangPct = totalAreaMm2 > 0
      ? Math.round((1000 * overhangAreaMm2) / totalAreaMm2) / 10
      : 0;
    const needsSupports = overhangPct >= OVERHANG_SUPPORT_PCT;

    let weightG = null;
    let volumeMl = null;
    let estMinutes = 0;

    if (trackNorm === "fdm") {
      // Single shared warmup (6 min) + combined extrusion + shared max-Z layers + light inter-part travel
      const extrudedMm3 = (totalPlasticG / 1.24) * 1000;
      const extrusionSec = extrudedMm3 / 12.0;
      const layerSec = (h / 0.20) * 1.6 + (valid.length - 1) * 45.0;
      const swapSec = colorMode === "layer_swap" ? 90.0 : 0.0;
      const purgeG = colorMode === "layer_swap" ? 1.5 : 0.0;
      estMinutes = Math.max(8, Math.round((extrusionSec + layerSec + swapSec) / 60.0 + 6.0));
      weightG = Math.round((totalPlasticG + purgeG) * 10) / 10;
    } else {
      // SLA cures full layers in parallel: time scales with max part height, volume sums all parts
      volumeMl = Math.round(totalVolCm3 * 1.15 * 10) / 10;
      estMinutes = Math.max(12, Math.round(((h / 0.10) * 4.5) / 60.0 + 12.0));
    }

    const autoOvernight = estMinutes > capMin;
    const timeBucket = autoOvernight
      ? "overnight"
      : (estMinutes < 60 ? "<1h" : (estMinutes <= 180 ? "1-3h" : "3-6h"));

    return {
      track: trackNorm,
      colorMode: trackNorm === "fdm" ? colorMode : "single",
      partCount: valid.length,
      dims,
      packed,
      bedMm: bed.slice(),
      fitsBuildVolume,
      tooSmall,
      overhangPct,
      needsSupports,
      estMinutes,
      weightG,
      volumeMl,
      autoOvernight,
      timeBucket,
      parts
    };
  }

  function loadMesh(url) {
    if (meshCache.has(url)) return meshCache.get(url);
    const p = fetch(url, { credentials: "same-origin" })
      .then((res) => {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.arrayBuffer();
      })
      .then((buf) => {
        const mesh = parseBuffer(buf);
        if (!mesh) throw new Error("Invalid STL geometry");
        return mesh;
      });
    cacheSet(url, p);
    return p;
  }

  function parseHexColor(hex) {
    if (typeof hex !== "string") return null;
    const clean = hex.trim();
    const m = /^#([0-9a-fA-F]{6})$/.exec(clean);
    if (!m) return null;
    const v = parseInt(m[1], 16);
    return [(v >> 16) & 255, (v >> 8) & 255, v & 255];
  }

  function clampByte(n) {
    return n < 0 ? 0 : (n > 255 ? 255 : Math.round(n));
  }

  function shadeColor(rgb, s, translucent) {
    if (translucent) {
      const br = rgb ? rgb[0] : 204;
      const bg = rgb ? rgb[1] : 226;
      const bb = rgb ? rgb[2] : 235;
      const spec = s > 0.62 ? Math.pow((s - 0.62) / 0.38, 1.6) * 58 : 0;
      const k = 0.66 + 0.36 * s;
      const r = clampByte(br * k + spec);
      const g = clampByte(bg * k + spec);
      const b = clampByte(bb * k + spec);
      return {
        fill: "rgba(" + r + "," + g + "," + b + ",0.62)",
        stroke: "rgba(64, 102, 120, 0.34)"
      };
    }
    if (!rgb) {
      // Crisp industrial ceramic/charcoal tones (default)
      const r = Math.round(44 + 148 * s);
      const g = Math.round(42 + 143 * s);
      const b = Math.round(39 + 134 * s);
      return {
        fill: "rgb(" + r + "," + g + "," + b + ")",
        stroke: "rgba(33, 33, 33, 0.14)"
      };
    }
    const br = rgb[0], bg = rgb[1], bb = rgb[2];
    const lum = (0.299 * br + 0.587 * bg + 0.114 * bb) / 255;

    if (lum < 0.22) {
      // Dark filaments (Black): lift ambient + satin specular sheen so facets stay crisp
      const spec = s > 0.52 ? Math.pow((s - 0.52) / 0.48, 1.55) * 86 : 0;
      const lift = 18 + 38 * s;
      const r = clampByte(br * 0.55 + lift + spec);
      const g = clampByte(bg * 0.55 + lift + spec);
      const b = clampByte(bb * 0.55 + lift + spec + 4);
      return {
        fill: "rgb(" + r + "," + g + "," + b + ")",
        stroke: "rgba(15, 16, 20, 0.32)"
      };
    }
    if (lum > 0.85) {
      // Very light filaments (White): soft architectural shading with clear facet edges
      const k = 0.58 + 0.42 * s;
      const r = clampByte(br * k);
      const g = clampByte(bg * k);
      const b = clampByte(bb * k * 0.99);
      return {
        fill: "rgb(" + r + "," + g + "," + b + ")",
        stroke: "rgba(68, 64, 56, 0.22)"
      };
    }
    // Mid / saturated colors (Purple, Green, Blue, Yellow, Grey, etc.)
    const k = 0.38 + 0.72 * s;
    const spec = s > 0.62 ? Math.pow((s - 0.62) / 0.38, 1.75) * 48 : 0;
    const r = clampByte(br * k + spec);
    const g = clampByte(bg * k + spec);
    const b = clampByte(bb * k + spec);
    const sr = Math.round(br * 0.35);
    const sg = Math.round(bg * 0.35);
    const sb = Math.round(bb * 0.35);
    return {
      fill: "rgb(" + r + "," + g + "," + b + ")",
      stroke: "rgba(" + sr + "," + sg + "," + sb + ",0.20)"
    };
  }

  function drawMesh(canvas, mesh, yaw, pitch, options) {
    const opts = options && typeof options === "object" ? options : null;
    const rect = canvas.getBoundingClientRect();
    const cssW = Math.max(160, Math.round(rect.width || canvas.clientWidth || 220));
    const cssH = Math.max(120, Math.round(rect.height || canvas.clientHeight || 160));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const pxW = Math.round(cssW * dpr);
    const pxH = Math.round(cssH * dpr);
    if (canvas.width !== pxW || canvas.height !== pxH) {
      canvas.width = pxW;
      canvas.height = pxH;
    }

    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

    // Warm studio backdrop matching muShenzhen off-white palette
    ctx.fillStyle = "#F4F2E7";
    ctx.fillRect(0, 0, cssW, cssH);

    const cy = Math.cos(yaw), sy = Math.sin(yaw);
    const cp = Math.cos(pitch), sp = Math.sin(pitch);

    const hasBed = Boolean(opts && Array.isArray(opts.bedSize) && opts.bedSize.length >= 2);
    const zoomToPart = Boolean(opts && opts.zoomToPart);
    const fitsBed = opts && typeof opts.fitsBed === "boolean" ? opts.fitsBed : true;

    let bedW = 0, bedD = 0, bedH = 256;
    if (hasBed) {
      const rawBedW = Number(opts.bedSize[0]) || 256;
      const rawBedD = Number(opts.bedSize[1]) || 256;
      bedH = Number(opts.bedSize[2]) || 256;
      // Align rectangular SLA plate's long axis with the part's long axis if helpful
      if (!opts.lockBedOrientation && rawBedW !== rawBedD && mesh.d > mesh.w && rawBedW > rawBedD) {
        bedW = rawBedD;
        bedD = rawBedW;
      } else {
        bedW = rawBedW;
        bedD = rawBedD;
      }
    }

    let centerZ;
    let camDist;
    let scale;
    const cxScreen = cssW * 0.5;
    let cyScreen = cssH * 0.53;

    if (hasBed && !zoomToPart) {
      const plateHalfX = bedW * 0.5;
      const plateHalfY = bedD * 0.5;
      const bx = Math.max(plateHalfX, mesh.w * 0.5);
      const by = Math.max(plateHalfY, mesh.d * 0.5);
      centerZ = Math.min(mesh.h, bedH * 1.2) * 0.42;
      const rXY = Math.hypot(bx, by);
      const maxZOff = Math.max(mesh.h - centerZ, centerZ, 18);
      const sceneRadius = Math.hypot(bx, by, maxZOff);
      camDist = Math.max(sceneRadius * 4.6, 120);
      const halfHoriz = rXY * 1.08;
      const halfVert = rXY * Math.sin(DEFAULT_PITCH) + maxZOff * Math.cos(DEFAULT_PITCH) + 6;
      const scaleX = (cssW * 0.45) / Math.max(halfHoriz, 1);
      const scaleY = (cssH * 0.43) / Math.max(halfVert, 1);
      scale = Math.min(scaleX, scaleY);
      cyScreen = cssH * 0.52;
    } else {
      centerZ = mesh.h * 0.5;
      camDist = Math.max(mesh.radius * 4.2, 20);
      scale = (Math.min(cssW, cssH) * 0.42) / Math.max(mesh.radius, 1e-3);
    }

    const zoomFactor = opts && Number.isFinite(opts.zoom)
      ? Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, opts.zoom))
      : DEFAULT_ZOOM;
    const panX = opts && Number.isFinite(opts.panX) ? opts.panX : 0;
    const panY = opts && Number.isFinite(opts.panY) ? opts.panY : 0;
    scale *= zoomFactor;
    const finalCx = cxScreen + panX;
    const finalCy = cyScreen + panY;

    function projectPt(x, y, z) {
      const zc = z - centerZ;
      const x1 = x * cy - y * sy;
      const y1 = x * sy + y * cy;
      const syUp = zc * cp + y1 * sp;
      const depth = -y1 * cp + zc * sp;
      const persp = camDist / Math.max(camDist * 0.25, camDist - depth);
      return [finalCx + x1 * scale * persp, finalCy - syUp * scale * persp, depth];
    }

    function drawBedGrid(wireframeOnly) {
      if (!hasBed) {
        const plateHalf = Math.max(mesh.w, mesh.d, mesh.maxDim * 0.65) * 0.72;
        const gridSteps = 6;
        ctx.lineWidth = 0.85;
        ctx.strokeStyle = "rgba(121, 94, 75, 0.24)";
        ctx.beginPath();
        for (let i = 0; i <= gridSteps; i++) {
          const t = -plateHalf + (2 * plateHalf * i) / gridSteps;
          const a = projectPt(t, -plateHalf, 0);
          const b = projectPt(t, plateHalf, 0);
          ctx.moveTo(a[0], a[1]);
          ctx.lineTo(b[0], b[1]);

          const c = projectPt(-plateHalf, t, 0);
          const d = projectPt(plateHalf, t, 0);
          ctx.moveTo(c[0], c[1]);
          ctx.lineTo(d[0], d[1]);
        }
        ctx.stroke();

        const c0 = projectPt(-plateHalf, -plateHalf, 0);
        const c1 = projectPt(plateHalf, -plateHalf, 0);
        const c2 = projectPt(plateHalf, plateHalf, 0);
        const c3 = projectPt(-plateHalf, plateHalf, 0);
        ctx.strokeStyle = "rgba(33, 33, 33, 0.36)";
        ctx.lineWidth = 1.1;
        ctx.beginPath();
        ctx.moveTo(c0[0], c0[1]);
        ctx.lineTo(c1[0], c1[1]);
        ctx.lineTo(c2[0], c2[1]);
        ctx.lineTo(c3[0], c3[1]);
        ctx.closePath();
        ctx.stroke();
        return;
      }

      const hx = bedW * 0.5;
      const hy = bedD * 0.5;
      const c0 = projectPt(-hx, -hy, 0);
      const c1 = projectPt(hx, -hy, 0);
      const c2 = projectPt(hx, hy, 0);
      const c3 = projectPt(-hx, hy, 0);

      // Subtle PEI build plate surface fill when viewed from above
      if (!wireframeOnly) {
        ctx.fillStyle = fitsBed ? "rgba(226, 221, 208, 0.62)" : "rgba(198, 40, 40, 0.08)";
        ctx.beginPath();
        ctx.moveTo(c0[0], c0[1]);
        ctx.lineTo(c1[0], c1[1]);
        ctx.lineTo(c2[0], c2[1]);
        ctx.lineTo(c3[0], c3[1]);
        ctx.closePath();
        ctx.fill();
      }

      // Metric grid scaled to actual machine bed (32mm on 256mm Bambu, 25mm on 200x125mm Formlabs)
      const stepMm = (bedW === 256 && bedD === 256) ? 32 : 25;
      ctx.lineWidth = 0.8;
      ctx.strokeStyle = wireframeOnly ? "rgba(121, 94, 75, 0.22)" : "rgba(121, 94, 75, 0.26)";
      ctx.beginPath();
      for (let x = -hx + stepMm; x < hx - 0.1; x += stepMm) {
        const a = projectPt(x, -hy, 0);
        const b = projectPt(x, hy, 0);
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
      }
      for (let y = -hy + stepMm; y < hy - 0.1; y += stepMm) {
        const a = projectPt(-hx, y, 0);
        const b = projectPt(hx, y, 0);
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
      }
      ctx.stroke();

      // Center axes crosshair
      const ax0 = projectPt(-hx, 0, 0), ax1 = projectPt(hx, 0, 0);
      const ay0 = projectPt(0, -hy, 0), ay1 = projectPt(0, hy, 0);
      ctx.lineWidth = 1.0;
      ctx.strokeStyle = "rgba(121, 94, 75, 0.42)";
      ctx.beginPath();
      ctx.moveTo(ax0[0], ax0[1]); ctx.lineTo(ax1[0], ax1[1]);
      ctx.moveTo(ay0[0], ay0[1]); ctx.lineTo(ay1[0], ay1[1]);
      ctx.stroke();

      // Soft footprint grounding shadow on plate
      if (!wireframeOnly) {
        ctx.fillStyle = "rgba(33, 33, 33, 0.09)";
        if (Array.isArray(mesh.partFootprints) && mesh.partFootprints.length) {
          for (let p = 0; p < mesh.partFootprints.length; p++) {
            const fp = mesh.partFootprints[p];
            const f0 = projectPt(fp.cx - fp.hw, fp.cy - fp.hd, 0);
            const f1 = projectPt(fp.cx + fp.hw, fp.cy - fp.hd, 0);
            const f2 = projectPt(fp.cx + fp.hw, fp.cy + fp.hd, 0);
            const f3 = projectPt(fp.cx - fp.hw, fp.cy + fp.hd, 0);
            ctx.beginPath();
            ctx.moveTo(f0[0], f0[1]);
            ctx.lineTo(f1[0], f1[1]);
            ctx.lineTo(f2[0], f2[1]);
            ctx.lineTo(f3[0], f3[1]);
            ctx.closePath();
            ctx.fill();
          }
        } else {
          const fw = mesh.w * 0.5, fd = mesh.d * 0.5;
          const f0 = projectPt(-fw, -fd, 0);
          const f1 = projectPt(fw, -fd, 0);
          const f2 = projectPt(fw, fd, 0);
          const f3 = projectPt(-fw, fd, 0);
          ctx.beginPath();
          ctx.moveTo(f0[0], f0[1]);
          ctx.lineTo(f1[0], f1[1]);
          ctx.lineTo(f2[0], f2[1]);
          ctx.lineTo(f3[0], f3[1]);
          ctx.closePath();
          ctx.fill();
        }

        // Highlight tiny part (< 15 mm) on full-bed scale so makers spot scale mistakes immediately
        if (!zoomToPart && mesh.maxDim < 15) {
          const rMark = 14;
          const m0 = projectPt(0, -rMark, 0);
          const m1 = projectPt(rMark, 0, 0);
          const m2 = projectPt(0, rMark, 0);
          const m3 = projectPt(-rMark, 0, 0);
          ctx.save();
          ctx.setLineDash([4, 3]);
          ctx.strokeStyle = "rgba(218, 92, 34, 0.85)";
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.moveTo(m0[0], m0[1]);
          ctx.lineTo(m1[0], m1[1]);
          ctx.lineTo(m2[0], m2[1]);
          ctx.lineTo(m3[0], m3[1]);
          ctx.closePath();
          ctx.stroke();
          ctx.restore();
        }
      }

      // Plate border (crisp red warning if part exceeds build volume)
      ctx.strokeStyle = fitsBed
        ? (wireframeOnly ? "rgba(33, 33, 33, 0.36)" : "rgba(33, 33, 33, 0.62)")
        : "rgba(198, 40, 40, 0.92)";
      ctx.lineWidth = fitsBed ? 1.4 : 2.1;
      ctx.beginPath();
      ctx.moveTo(c0[0], c0[1]);
      ctx.lineTo(c1[0], c1[1]);
      ctx.lineTo(c2[0], c2[1]);
      ctx.lineTo(c3[0], c3[1]);
      ctx.closePath();
      ctx.stroke();

      // Subtle front-edge accent bar along -Y edge
      ctx.strokeStyle = fitsBed ? "#795E4B" : "#C62828";
      ctx.lineWidth = 2.6;
      ctx.beginPath();
      ctx.moveTo(c0[0], c0[1]);
      ctx.lineTo(c1[0], c1[1]);
      ctx.stroke();
    }

    const plateBehind = !hasBed || pitch >= 0;
    if (plateBehind) {
      drawBedGrid(false);
    }

    // 2. Transform and cull triangles
    const verts = mesh.verts;
    const normals = mesh.normals;
    const flags = mesh.flags;
    const order = mesh.order;
    const depths = mesh.depths;
    const proj = mesh.proj;
    const shades = mesh.shades;
    const cullBack = mesh.outwardWinding;

    // Camera-space key light (upper-left-front) + rim light
    const lx = -0.34, ly = 0.56, lz = 0.75;
    const rx = 0.55, ry = -0.25, rz = 0.35;

    let drawCount = 0;
    for (let i = 0; i < mesh.count; i++) {
      const nIdx = i * 3;
      const nx = normals[nIdx], ny = normals[nIdx + 1], nz = normals[nIdx + 2];
      const nx1 = nx * cy - ny * sy;
      const ny1 = nx * sy + ny * cy;
      const vnx = nx1;
      const vny = nz * cp + ny1 * sp;
      const vnz = -ny1 * cp + nz * sp;

      if (cullBack && vnz < -0.06) continue;

      const vIdx = i * 9;
      const x0 = verts[vIdx],     y0 = verts[vIdx + 1], z0 = verts[vIdx + 2] - centerZ;
      const x1 = verts[vIdx + 3], y1 = verts[vIdx + 4], z1 = verts[vIdx + 5] - centerZ;
      const x2 = verts[vIdx + 6], y2 = verts[vIdx + 7], z2 = verts[vIdx + 8] - centerZ;

      const rx0 = x0 * cy - y0 * sy, ry0 = x0 * sy + y0 * cy;
      const rx1 = x1 * cy - y1 * sy, ry1 = x1 * sy + y1 * cy;
      const rx2 = x2 * cy - y2 * sy, ry2 = x2 * sy + y2 * cy;

      const d0 = -ry0 * cp + z0 * sp;
      const d1 = -ry1 * cp + z1 * sp;
      const d2 = -ry2 * cp + z2 * sp;

      const p0 = camDist / Math.max(camDist * 0.25, camDist - d0);
      const p1 = camDist / Math.max(camDist * 0.25, camDist - d1);
      const p2 = camDist / Math.max(camDist * 0.25, camDist - d2);

      const pIdx = i * 6;
      proj[pIdx]     = finalCx + rx0 * scale * p0;
      proj[pIdx + 1] = finalCy - (z0 * cp + ry0 * sp) * scale * p0;
      proj[pIdx + 2] = finalCx + rx1 * scale * p1;
      proj[pIdx + 3] = finalCy - (z1 * cp + ry1 * sp) * scale * p1;
      proj[pIdx + 4] = finalCx + rx2 * scale * p2;
      proj[pIdx + 5] = finalCy - (z2 * cp + ry2 * sp) * scale * p2;

      depths[i] = (d0 + d1 + d2) * 0.3333333;

      const dotKey = vnx * lx + vny * ly + vnz * lz;
      const dotRim = Math.max(0, vnx * rx + vny * ry + vnz * rz);
      const diff = dotKey >= 0 ? dotKey : -dotKey * 0.5;
      shades[i] = Math.min(1, 0.22 + 0.68 * diff + 0.16 * dotRim);

      order[drawCount++] = i;
    }

    // Painter's sort (back to front)
    const activeOrder = order.subarray(0, drawCount);
    activeOrder.sort((a, b) => depths[a] - depths[b]);

    const partRgb = opts ? parseHexColor(opts.partColor) : null;
    const partRgb2 = opts ? parseHexColor(opts.partColor2) : null;
    const isTranslucent = Boolean(opts && opts.translucent);
    const isTranslucent2 = Boolean(opts && opts.translucent2);
    const partIds = mesh.partIds || null;
    const hasDualParts = Boolean(partIds);
    const swapZ = opts && Number.isFinite(opts.colorSwapZ) ? opts.colorSwapZ : null;
    const hasSwapZ = !hasDualParts && swapZ !== null && swapZ > 0 && partRgb2 !== null;

    ctx.lineJoin = "round";
    ctx.lineWidth = isTranslucent ? 0.6 : 0.45;

    for (let k = 0; k < drawCount; k++) {
      const i = activeOrder[k];
      const pIdx = i * 6;
      const s = shades[i];
      if (flags[i] === 1) {
        // Steep overhang (>45 deg above bed): crisp amber/coral warning highlight
        const r = Math.round(146 + 104 * s);
        const g = Math.round(48 + 82 * s);
        const b = Math.round(16 + 26 * s);
        ctx.fillStyle = "rgb(" + r + "," + g + "," + b + ")";
        ctx.strokeStyle = "rgba(138, 38, 10, 0.36)";
      } else {
        let useSecond = false;
        if (hasDualParts) {
          useSecond = partIds[i] === 1;
        } else if (hasSwapZ) {
          const vIdx = i * 9;
          const zCent = (verts[vIdx + 2] + verts[vIdx + 5] + verts[vIdx + 8]) * 0.3333333;
          useSecond = zCent >= swapZ;
        }
        const styled = useSecond
          ? shadeColor(partRgb2, s, isTranslucent2)
          : shadeColor(partRgb, s, isTranslucent);
        ctx.fillStyle = styled.fill;
        ctx.strokeStyle = styled.stroke;
      }

      ctx.beginPath();
      ctx.moveTo(proj[pIdx], proj[pIdx + 1]);
      ctx.lineTo(proj[pIdx + 2], proj[pIdx + 3]);
      ctx.lineTo(proj[pIdx + 4], proj[pIdx + 5]);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    }

    // Crisp horizontal color-swap split ring/plane indicator at Z = swapZ
    if (hasSwapZ && swapZ > 0 && swapZ < mesh.h) {
      const pad = Math.max(3, Math.min(8, Math.max(mesh.w, mesh.d) * 0.08));
      const hx = mesh.w * 0.5 + pad;
      const hy = mesh.d * 0.5 + pad;
      const p0 = projectPt(-hx, -hy, swapZ);
      const p1 = projectPt(hx, -hy, swapZ);
      const p2 = projectPt(hx, hy, swapZ);
      const p3 = projectPt(-hx, hy, swapZ);

      ctx.save();
      ctx.fillStyle = "rgba(223, 255, 47, 0.10)";
      ctx.beginPath();
      ctx.moveTo(p0[0], p0[1]);
      ctx.lineTo(p1[0], p1[1]);
      ctx.lineTo(p2[0], p2[1]);
      ctx.lineTo(p3[0], p3[1]);
      ctx.closePath();
      ctx.fill();

      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 2.6;
      ctx.strokeStyle = "rgba(33, 33, 33, 0.85)";
      ctx.stroke();

      ctx.setLineDash([6, 4]);
      ctx.lineWidth = 1.3;
      ctx.strokeStyle = "#DFFF2F";
      ctx.stroke();
      ctx.setLineDash([]);

      const tick = Math.max(1.8, Math.min(4.2, mesh.h * 0.08));
      const corners = [
        [-hx, -hy],
        [hx, -hy],
        [hx, hy],
        [-hx, hy]
      ];
      ctx.lineWidth = 1.4;
      ctx.strokeStyle = "#212121";
      ctx.beginPath();
      for (let c = 0; c < corners.length; c++) {
        const a = projectPt(corners[c][0], corners[c][1], Math.max(0, swapZ - tick));
        const b = projectPt(corners[c][0], corners[c][1], Math.min(mesh.h, swapZ + tick));
        ctx.moveTo(a[0], a[1]);
        ctx.lineTo(b[0], b[1]);
      }
      ctx.stroke();

      const pts = [p0, p1, p2, p3];
      let anchor = pts[0];
      for (let c = 1; c < pts.length; c++) {
        if (pts[c][0] > anchor[0]) anchor = pts[c];
      }
      const tagText = "Z " + (Math.round(swapZ * 10) / 10).toFixed(1) + " mm";
      ctx.font = '700 10px "Chakra Petch", -apple-system, sans-serif';
      const tw = ctx.measureText(tagText).width;
      const boxW = tw + 10;
      const boxH = 16;
      const bx = Math.min(cssW - boxW - 6, Math.max(6, anchor[0] + 6));
      const by = Math.min(cssH - boxH - 6, Math.max(26, anchor[1] - boxH * 0.5));
      ctx.fillStyle = "#212121";
      ctx.fillRect(bx, by, boxW, boxH);
      ctx.strokeStyle = "#DFFF2F";
      ctx.lineWidth = 1;
      ctx.strokeRect(bx + 0.5, by + 0.5, boxW - 1, boxH - 1);
      ctx.fillStyle = "#DFFF2F";
      ctx.textBaseline = "middle";
      ctx.fillText(tagText, bx + 5, by + boxH * 0.5 + 0.5);
      ctx.restore();
    }

    if (!plateBehind) {
      drawBedGrid(true);
    }
  }

  function resolveMeshInput(bufferOrMesh) {
    if (!bufferOrMesh) return null;
    if (bufferOrMesh instanceof ArrayBuffer) return parseBuffer(bufferOrMesh);
    if (bufferOrMesh.verts && bufferOrMesh.count) return bufferOrMesh;
    return null;
  }

  function mountBuffer(container, bufferOrMesh, options) {
    if (!container) return null;
    const prevCleanup = bufferCleanups.get(container);
    if (typeof prevCleanup === "function") {
      prevCleanup();
      bufferCleanups.delete(container);
    }

    const canvas = container.querySelector("canvas");
    const statusEl = container.querySelector("[data-stl-status]");
    const resetBtn = container.querySelector("[data-stl-reset]");
    const zoomBtn = container.querySelector("[data-stl-zoom]");
    const overhangTag = container.querySelector("[data-stl-overhang-legend]");
    if (!canvas) return null;

    const mesh = resolveMeshInput(bufferOrMesh);

    const opts = Object.assign(
      {
        partColor: null,
        partColor2: null,
        colorSwapZ: null,
        translucent: false,
        translucent2: false,
        bedSize: BUILD_VOLUME_FDM_MM.slice(),
        fitsBed: true,
        zoomToPart: false,
        unavailableText: "3D preview unavailable"
      },
      options || {}
    );

    const st = {
      yaw: DEFAULT_YAW,
      pitch: DEFAULT_PITCH,
      zoom: DEFAULT_ZOOM,
      panX: 0,
      panY: 0
    };

    if (!mesh) {
      const ctx = canvas.getContext("2d");
      if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
      if (overhangTag) overhangTag.hidden = true;
      if (statusEl) {
        statusEl.textContent = opts.unavailableText;
        statusEl.hidden = false;
      }
      return null;
    }

    if (statusEl) statusEl.hidden = true;
    if (overhangTag) overhangTag.hidden = mesh.overhangCount === 0;

    let rafId = 0;
    let destroyed = false;

    function renderNow() {
      opts.zoom = st.zoom;
      opts.panX = st.panX;
      opts.panY = st.panY;
      drawMesh(canvas, mesh, st.yaw, st.pitch, opts);
    }

    function scheduleDraw() {
      if (destroyed || rafId) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        if (!destroyed && document.body.contains(canvas)) {
          renderNow();
        }
      });
    }

    const detachControls = attachPointerControls(canvas, st, scheduleDraw, () => !destroyed);

    function onReset(ev) {
      if (ev) ev.stopPropagation();
      resetCameraState(st);
      scheduleDraw();
    }

    function onZoomToggle(ev) {
      if (ev) ev.stopPropagation();
      opts.zoomToPart = !opts.zoomToPart;
      st.zoom = DEFAULT_ZOOM;
      st.panX = 0;
      st.panY = 0;
      if (typeof opts.onZoomChange === "function") {
        opts.onZoomChange(opts.zoomToPart);
      }
      scheduleDraw();
    }

    function onResize() {
      scheduleDraw();
    }

    if (resetBtn) resetBtn.addEventListener("click", onReset);
    if (zoomBtn) zoomBtn.addEventListener("click", onZoomToggle);
    window.addEventListener("resize", onResize);

    function destroy() {
      if (destroyed) return;
      destroyed = true;
      detachControls();
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      if (resetBtn) resetBtn.removeEventListener("click", onReset);
      if (zoomBtn) zoomBtn.removeEventListener("click", onZoomToggle);
      window.removeEventListener("resize", onResize);
    }

    bufferCleanups.set(container, destroy);

    // Draw synchronously on mount so pixels are immediately present
    renderNow();

    return {
      mesh,
      updateOptions(nextOpts) {
        if (destroyed || !nextOpts) return;
        Object.assign(opts, nextOpts);
        scheduleDraw();
      },
      setSwapZ(zMm) {
        if (destroyed) return;
        const val = Number(zMm);
        opts.colorSwapZ = Number.isFinite(val) && val > 0 ? val : null;
        scheduleDraw();
      },
      resetView() {
        onReset(null);
      },
      setZoomToPart(flag) {
        opts.zoomToPart = Boolean(flag);
        st.zoom = DEFAULT_ZOOM;
        st.panX = 0;
        st.panY = 0;
        if (typeof opts.onZoomChange === "function") {
          opts.onZoomChange(opts.zoomToPart);
        }
        scheduleDraw();
      },
      destroy
    };
  }

  function mountDualBuffer(container, mesh1OrBuf, mesh2OrBuf, options) {
    const m1 = resolveMeshInput(mesh1OrBuf);
    const m2 = resolveMeshInput(mesh2OrBuf);
    const combined = combineMeshes(m1, m2);
    const rawCopies = options && Number(options.copies);
    const copies = Number.isFinite(rawCopies) && rawCopies > 1 ? Math.min(20, Math.round(rawCopies)) : 1;
    if (copies > 1 && combined) {
      const arr = [];
      for (let i = 0; i < copies; i++) arr.push(combined);
      return mountMultiBuffer(container, arr, options);
    }
    return mountBuffer(container, combined, options);
  }

  function mountMultiBuffer(container, meshesOrBuffers, options) {
    const valid = [];
    if (Array.isArray(meshesOrBuffers)) {
      for (let i = 0; i < meshesOrBuffers.length; i++) {
        const m = resolveMeshInput(meshesOrBuffers[i]);
        if (m) valid.push(m);
      }
    }
    if (!valid.length) {
      return mountBuffer(container, null, options);
    }
    if (valid.length === 1) {
      return mountBuffer(container, valid[0], options);
    }

    const opts = Object.assign({}, options || {});
    const bed = Array.isArray(opts.bedSize) && opts.bedSize.length >= 2
      ? opts.bedSize
      : BUILD_VOLUME_FDM_MM;
    const bedW = Number(bed[0]) || BUILD_VOLUME_FDM_MM[0];
    const bedD = Number(bed[1]) || BUILD_VOLUME_FDM_MM[1];
    const bedH = Number(bed[2]) || BUILD_VOLUME_FDM_MM[2];
    const gapMm = Number.isFinite(opts.gapMm) ? opts.gapMm : 6;

    const packed = packMeshesOnBed(valid, bedW, bedD, gapMm);
    const combined = combinePackedMeshes(packed.placements, packed);
    const fitsBed = typeof opts.fitsBed === "boolean"
      ? opts.fitsBed
      : Boolean(packed.fitsBed && packed.maxH <= bedH + 1e-6);

    const handle = mountBuffer(
      container,
      combined,
      Object.assign({}, opts, {
        bedSize: [packed.bedWUsed, packed.bedDUsed, bedH],
        lockBedOrientation: true,
        fitsBed
      })
    );
    if (handle) {
      handle.packed = packed;
      handle.partCount = valid.length;
    }
    return handle;
  }

  function mountMulti(container, urls, options) {
    if (!container || !Array.isArray(urls) || !urls.length) return;
    const cleanUrls = urls.filter((u) => typeof u === "string" && u.trim());
    if (!cleanUrls.length) return;
    if (cleanUrls.length === 1) {
      mount(container, cleanUrls[0], options);
      return;
    }

    const opts = Object.assign(
      {
        partColor: null,
        partColor2: null,
        colorSwapZ: null,
        translucent: false,
        bedSize: BUILD_VOLUME_FDM_MM.slice(),
        gapMm: 6,
        stateKey: null
      },
      options || {}
    );
    unmount(container);
    const stateKey = opts.stateKey || container.getAttribute("data-stl-key") || cleanUrls.join("|");
    const st = getState(stateKey);

    container.setAttribute("data-stl-mounted", "1");
    if (st.expanded) container.classList.add("is-expanded");

    const canvas = container.querySelector("canvas");
    const statusEl = container.querySelector("[data-stl-status]");
    const resetBtn = container.querySelector("[data-stl-reset]");
    const expandBtn = container.querySelector("[data-stl-expand]");
    const overhangTag = container.querySelector("[data-stl-overhang-legend]");
    if (!canvas) return;

    const bed = Array.isArray(opts.bedSize) && opts.bedSize.length >= 2
      ? opts.bedSize
      : BUILD_VOLUME_FDM_MM;
    const bedW = Number(bed[0]) || BUILD_VOLUME_FDM_MM[0];
    const bedD = Number(bed[1]) || BUILD_VOLUME_FDM_MM[1];
    const bedH = Number(bed[2]) || BUILD_VOLUME_FDM_MM[2];
    const gapMm = Number.isFinite(opts.gapMm) ? opts.gapMm : 6;

    const drawOpts = {
      partColor: opts.partColor || null,
      partColor2: opts.partColor2 || null,
      colorSwapZ: Number.isFinite(Number(opts.colorSwapZ)) && Number(opts.colorSwapZ) > 0 ? Number(opts.colorSwapZ) : null,
      translucent: Boolean(opts.translucent),
      bedSize: [bedW, bedD, bedH],
      lockBedOrientation: true,
      fitsBed: true,
      zoomToPart: Boolean(opts.zoomToPart)
    };

    let loadedMesh = null;
    let rafId = 0;
    let destroyed = false;

    function renderNow() {
      drawOpts.zoom = st.zoom;
      drawOpts.panX = st.panX;
      drawOpts.panY = st.panY;
      drawMesh(canvas, loadedMesh, st.yaw, st.pitch, drawOpts);
    }

    function scheduleDraw() {
      if (destroyed || !loadedMesh || rafId) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        if (!destroyed && loadedMesh && document.body.contains(canvas)) {
          renderNow();
        }
      });
    }

    const detachControls = attachPointerControls(canvas, st, scheduleDraw, () => Boolean(loadedMesh) && !destroyed);

    function onReset(ev) {
      if (ev) ev.stopPropagation();
      resetCameraState(st);
      scheduleDraw();
    }

    function onExpand(ev) {
      ev.stopPropagation();
      st.expanded = !st.expanded;
      container.classList.toggle("is-expanded", st.expanded);
      expandBtn.textContent = st.expanded ? "Compact" : "Expand";
      scheduleDraw();
    }

    function onResize() {
      scheduleDraw();
    }

    if (resetBtn) resetBtn.addEventListener("click", onReset);
    if (expandBtn) {
      expandBtn.textContent = st.expanded ? "Compact" : "Expand";
      expandBtn.addEventListener("click", onExpand);
    }
    window.addEventListener("resize", onResize);

    bufferCleanups.set(container, () => {
      if (destroyed) return;
      destroyed = true;
      detachControls();
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      if (resetBtn) resetBtn.removeEventListener("click", onReset);
      if (expandBtn) expandBtn.removeEventListener("click", onExpand);
      window.removeEventListener("resize", onResize);
    });

    const uniqueUrls = Array.from(new Set(cleanUrls));
    Promise.all(uniqueUrls.map(loadMesh))
      .then((uniqueMeshes) => {
        if (destroyed || !document.body.contains(canvas)) return;
        const meshByUrl = new Map();
        uniqueUrls.forEach((u, idx) => meshByUrl.set(u, uniqueMeshes[idx]));
        const meshes = cleanUrls.map((u) => meshByUrl.get(u)).filter(Boolean);
        const packed = packMeshesOnBed(meshes, bedW, bedD, gapMm);
        const combined = combinePackedMeshes(packed.placements, packed);
        if (!combined) throw new Error("Invalid STL geometry");
        drawOpts.bedSize = [packed.bedWUsed, packed.bedDUsed, bedH];
        drawOpts.fitsBed = Boolean(packed.fitsBed && packed.maxH <= bedH + 1e-6);
        loadedMesh = combined;
        if (statusEl) statusEl.hidden = true;
        if (overhangTag) overhangTag.hidden = combined.overhangCount === 0;
        renderNow();
        if (typeof opts.onReady === "function") opts.onReady(combined);
      })
      .catch((err) => {
        if (destroyed || !document.body.contains(canvas)) return;
        if (statusEl) {
          statusEl.textContent = "3D preview unavailable";
          statusEl.hidden = false;
        }
        if (typeof opts.onError === "function") opts.onError(err);
      });
  }

  function mount(container, url, options) {
    if (!container || !url) return;
    unmount(container);
    const opts = Object.assign(
      {
        url2: null,
        partColor: null,
        partColor2: null,
        colorSwapZ: null,
        translucent: false,
        stateKey: null
      },
      options || {}
    );
    const stateKey = opts.stateKey || container.getAttribute("data-stl-key") || (opts.url2 ? url + "|" + opts.url2 : url);
    const st = getState(stateKey);

    container.setAttribute("data-stl-mounted", "1");
    if (st.expanded) container.classList.add("is-expanded");

    const canvas = container.querySelector("canvas");
    const statusEl = container.querySelector("[data-stl-status]");
    const resetBtn = container.querySelector("[data-stl-reset]");
    const expandBtn = container.querySelector("[data-stl-expand]");
    const overhangTag = container.querySelector("[data-stl-overhang-legend]");
    if (!canvas) return;

    const drawOpts = {
      partColor: opts.partColor || null,
      partColor2: opts.partColor2 || null,
      colorSwapZ: Number.isFinite(Number(opts.colorSwapZ)) && Number(opts.colorSwapZ) > 0 ? Number(opts.colorSwapZ) : null,
      translucent: Boolean(opts.translucent),
      bedSize: Array.isArray(opts.bedSize) && opts.bedSize.length >= 2 ? opts.bedSize : undefined,
      zoomToPart: Boolean(opts.zoomToPart)
    };

    let loadedMesh = null;
    let rafId = 0;
    let destroyed = false;

    function renderNow() {
      drawOpts.zoom = st.zoom;
      drawOpts.panX = st.panX;
      drawOpts.panY = st.panY;
      drawMesh(canvas, loadedMesh, st.yaw, st.pitch, drawOpts);
    }

    function scheduleDraw() {
      if (destroyed || !loadedMesh || rafId) return;
      rafId = window.requestAnimationFrame(() => {
        rafId = 0;
        if (!destroyed && loadedMesh && document.body.contains(canvas)) {
          renderNow();
        }
      });
    }

    const detachControls = attachPointerControls(canvas, st, scheduleDraw, () => Boolean(loadedMesh) && !destroyed);

    function onReset(ev) {
      if (ev) ev.stopPropagation();
      resetCameraState(st);
      scheduleDraw();
    }

    function onExpand(ev) {
      ev.stopPropagation();
      st.expanded = !st.expanded;
      container.classList.toggle("is-expanded", st.expanded);
      expandBtn.textContent = st.expanded ? "Compact" : "Expand";
      scheduleDraw();
    }

    function onResize() {
      scheduleDraw();
    }

    if (resetBtn) resetBtn.addEventListener("click", onReset);
    if (expandBtn) {
      expandBtn.textContent = st.expanded ? "Compact" : "Expand";
      expandBtn.addEventListener("click", onExpand);
    }
    window.addEventListener("resize", onResize);

    bufferCleanups.set(container, () => {
      if (destroyed) return;
      destroyed = true;
      detachControls();
      if (rafId) {
        window.cancelAnimationFrame(rafId);
        rafId = 0;
      }
      if (resetBtn) resetBtn.removeEventListener("click", onReset);
      if (expandBtn) expandBtn.removeEventListener("click", onExpand);
      window.removeEventListener("resize", onResize);
    });

    const copiesN = Number.isFinite(Number(opts.copies)) && Number(opts.copies) > 1
      ? Math.min(20, Math.round(Number(opts.copies)))
      : 1;
    const loadPromise = opts.url2
      ? Promise.all([loadMesh(url), loadMesh(opts.url2)]).then(([m1, m2]) => combineMeshes(m1, m2))
      : loadMesh(url);

    loadPromise
      .then((mesh) => {
        if (destroyed || !mesh || !document.body.contains(canvas)) return;
        let finalMesh = mesh;
        if (copiesN > 1) {
          const bed = Array.isArray(opts.bedSize) && opts.bedSize.length >= 2 ? opts.bedSize : BUILD_VOLUME_FDM_MM;
          const copiesArr = [];
          for (let i = 0; i < copiesN; i++) copiesArr.push(mesh);
          const packed = packMeshesOnBed(copiesArr, Number(bed[0]) || 256, Number(bed[1]) || 256, 6);
          const combined = combinePackedMeshes(packed.placements, packed);
          if (combined) {
            finalMesh = combined;
            drawOpts.bedSize = [packed.bedWUsed, packed.bedDUsed, Number(bed[2]) || 256];
            drawOpts.lockBedOrientation = true;
            drawOpts.fitsBed = Boolean(packed.fitsBed && packed.maxH <= (Number(bed[2]) || 256) + 1e-6);
          }
        }
        loadedMesh = finalMesh;
        if (statusEl) statusEl.hidden = true;
        if (overhangTag) overhangTag.hidden = finalMesh.overhangCount === 0;
        renderNow();
        if (typeof opts.onReady === "function") opts.onReady(finalMesh);
      })
      .catch((err) => {
        if (destroyed || !document.body.contains(canvas)) return;
        if (statusEl) {
          statusEl.textContent = "3D preview unavailable";
          statusEl.hidden = false;
        }
        if (typeof opts.onError === "function") opts.onError(err);
      });
  }

  function parseBedAttr(raw) {
    if (!raw) return null;
    const nums = String(raw).split(",").map((s) => Number(s.trim())).filter((n) => Number.isFinite(n) && n > 0);
    return nums.length >= 2 ? [nums[0], nums[1], nums[2] || 256] : null;
  }

  function mountViewer(container) {
    if (!container || container.getAttribute("data-stl-mounted") === "1") return;
    const swapAttr = container.getAttribute("data-stl-swap-z");
    const parsedSwap = swapAttr !== null && swapAttr !== "" ? Number(swapAttr) : null;
    const rawCopiesAttr = container.getAttribute("data-stl-copies");
    const parsedCopies = rawCopiesAttr !== null && rawCopiesAttr !== "" ? Number(rawCopiesAttr) : 1;
    const sharedOpts = {
      partColor: container.getAttribute("data-stl-color") || null,
      partColor2: container.getAttribute("data-stl-color2") || null,
      colorSwapZ: Number.isFinite(parsedSwap) && parsedSwap > 0 ? parsedSwap : null,
      translucent: container.getAttribute("data-stl-translucent") === "1",
      copies: Number.isFinite(parsedCopies) && parsedCopies > 1 ? Math.min(20, Math.round(parsedCopies)) : 1,
      stateKey: container.getAttribute("data-stl-key") || null
    };
    const bedSize = parseBedAttr(container.getAttribute("data-stl-bed"));
    if (bedSize) sharedOpts.bedSize = bedSize;

    const multiAttr = container.getAttribute("data-stl-urls");
    if (multiAttr) {
      try {
        const urls = JSON.parse(multiAttr);
        if (Array.isArray(urls) && urls.length > 1) {
          mountMulti(container, urls, sharedOpts);
          return;
        }
      } catch (_) {}
    }

    const url = container.getAttribute("data-stl-url");
    if (!url) return;
    mount(container, url, Object.assign(sharedOpts, {
      url2: container.getAttribute("data-stl-url2") || null,
      stateKey: sharedOpts.stateKey || url
    }));
  }

  function mountAll(root) {
    const scope = root || document;
    scope.querySelectorAll("[data-stl-viewer]").forEach(mountViewer);
  }

  window.MuszStlViewer = {
    mount,
    mountMulti,
    mountAll,
    unmount,
    mountBuffer,
    mountDualBuffer,
    mountMultiBuffer,
    parseBuffer,
    combineMeshes,
    packMeshesOnBed,
    estimatePrint,
    estimateDualPrint,
    estimateMultiPrint,
    isDragging: () => activeDragCount > 0,
    clearCache: () => meshCache.clear()
  };
})();
