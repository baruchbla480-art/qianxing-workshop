"""On-demand real GLB mesh parser & measured_cache.json manager (replaces unlicensed description/search repos).

Computes real geometry directly from offline .glb binaries in pure Python + NumPy:
  - Exact Blender Z-up bounding box, center, dimensions
  - Multi-foot bottom contact cluster (for slope seating)
  - Top hanging socket point (for sloped beam hanging)
  - Vertical silhouette profile (for detecting asymmetric roofs/walls like 20001332 / 20002144)

License: GPL-3.0-or-later.
"""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path
from typing import Any

import numpy as np

_COMPONENT_DTYPES = {
    5120: np.int8,
    5121: np.uint8,
    5122: np.int16,
    5123: np.uint16,
    5125: np.uint32,
    5126: np.float32,
}
_TYPE_COUNTS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}


def _quat_to_mat3(q: list[float]) -> np.ndarray:
    x, y, z, w = [float(v) for v in q]
    xx, yy, zz = x * x, y * y, z * z
    xy, xz, yz = x * y, x * z, y * z
    wx, wy, wz = w * x, w * y, w * z
    return np.array(
        [
            [1 - 2 * (yy + zz), 2 * (xy - wz), 2 * (xz + wy)],
            [2 * (xy + wz), 1 - 2 * (xx + zz), 2 * (yz - wx)],
            [2 * (xz - wy), 2 * (yz + wx), 1 - 2 * (xx + yy)],
        ],
        dtype=np.float64,
    )


def _node_local_mat4(node: dict[str, Any]) -> np.ndarray:
    if "matrix" in node:
        return np.array(node["matrix"], dtype=np.float64).reshape((4, 4), order="F")
    m = np.eye(4, dtype=np.float64)
    s = np.array(node.get("scale", [1.0, 1.0, 1.0]), dtype=np.float64)
    r = _quat_to_mat3(node["rotation"]) if "rotation" in node else np.eye(3, dtype=np.float64)
    m[:3, :3] = r * s[np.newaxis, :]
    m[:3, 3] = np.array(node.get("translation", [0.0, 0.0, 0.0]), dtype=np.float64)
    return m


def _read_accessor(gltf: dict[str, Any], bin_blob: bytes, acc_idx: int) -> np.ndarray:
    acc = gltf["accessors"][acc_idx]
    bv = gltf["bufferViews"][acc["bufferView"]]
    dtype = np.dtype(_COMPONENT_DTYPES[acc["componentType"]]).newbyteorder("<")
    comps = _TYPE_COUNTS[acc["type"]]
    count = int(acc["count"])
    offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    stride = int(bv.get("byteStride") or (dtype.itemsize * comps))
    if stride == dtype.itemsize * comps:
        arr = np.frombuffer(bin_blob, dtype=dtype, count=count * comps, offset=offset)
        return arr.reshape((count, comps)) if comps > 1 else arr.copy()
    out = np.empty((count, comps), dtype=dtype)
    for i in range(count):
        base = offset + i * stride
        out[i] = np.frombuffer(bin_blob, dtype=dtype, count=comps, offset=base)
    return out if comps > 1 else out[:, 0]


def parse_glb_mesh(glb_path: str | Path) -> dict[str, Any]:
    """Parse a binary .glb (glTF 2.0) into Blender Z-up vertices, triangles, and node parts."""
    p = Path(glb_path)
    blob = p.read_bytes()
    if len(blob) < 20 or blob[:4] != b"glTF":
        raise ValueError(f"Not a valid GLB file: {p}")
    _magic, version, _total_len = struct.unpack("<3I", blob[:12])
    if version != 2:
        raise ValueError(f"Unsupported glTF version {version}")

    pos = 12
    json_chunk: bytes | None = None
    bin_chunk = b""
    while pos + 8 <= len(blob):
        clen, ctype = struct.unpack("<2I", blob[pos : pos + 8])
        pos += 8
        cdata = blob[pos : pos + clen]
        pos += clen
        if ctype == 0x4E4F534A:  # JSON
            json_chunk = cdata
        elif ctype == 0x004E4942:  # BIN
            bin_chunk = cdata
    if json_chunk is None:
        raise ValueError(f"GLB missing JSON chunk: {p}")
    gltf = json.loads(json_chunk.decode("utf-8"))

    nodes = gltf.get("nodes") or []
    scenes = gltf.get("scenes") or []
    root_indices = scenes[gltf.get("scene", 0)].get("nodes", []) if scenes else list(range(len(nodes)))

    # Convert glTF RH Y-up -> Blender RH Z-up: (x, y, z)_gltf -> (x, -z, y)_blender
    gltf_to_blender = np.array(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.0, 0.0, -1.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )

    all_verts: list[np.ndarray] = []
    all_tris: list[np.ndarray] = []
    parts_meta: list[dict[str, Any]] = []
    v_offset = 0

    def _visit(nidx: int, parent_m: np.ndarray) -> None:
        nonlocal v_offset
        node = nodes[nidx]
        wm = parent_m @ _node_local_mat4(node)
        if "mesh" in node:
            mesh = gltf["meshes"][node["mesh"]]
            for pidx, prim in enumerate(mesh.get("primitives") or []):
                attrs = prim.get("attributes") or {}
                if "POSITION" not in attrs:
                    continue
                v_raw = _read_accessor(gltf, bin_chunk, attrs["POSITION"]).astype(np.float64)
                if v_raw.ndim != 2 or v_raw.shape[1] != 3:
                    continue
                vh = np.hstack([v_raw, np.ones((len(v_raw), 1), dtype=np.float64)])
                vw_bl = (gltf_to_blender @ wm @ vh.T).T[:, :3]
                if "indices" in prim:
                    idx = _read_accessor(gltf, bin_chunk, prim["indices"]).astype(np.int64).reshape(-1)
                else:
                    idx = np.arange(len(vw_bl), dtype=np.int64)
                tri_count = len(idx) // 3
                tris = idx[: tri_count * 3].reshape((-1, 3))
                all_verts.append(vw_bl)
                all_tris.append(tris + v_offset)
                parts_meta.append({
                    "node_index": nidx,
                    "node_name": str(node.get("name") or f"node_{nidx}"),
                    "primitive_index": pidx,
                    "material_index": prim.get("material"),
                    "vertex_start": v_offset,
                    "vertex_count": int(len(vw_bl)),
                    "triangle_count": int(tri_count),
                })
                v_offset += len(vw_bl)
        for ch in node.get("children") or []:
            _visit(int(ch), wm)

    for ridx in root_indices:
        _visit(int(ridx), np.eye(4, dtype=np.float64))

    verts = np.vstack(all_verts) if all_verts else np.zeros((0, 3), dtype=np.float64)
    tris = np.vstack(all_tris) if all_tris else np.zeros((0, 3), dtype=np.int64)
    return {
        "vertices": verts,
        "triangles": tris,
        "parts": parts_meta,
        "materials": gltf.get("materials") or [],
    }


def measure_glb_file(glb_path: str | Path) -> dict[str, Any]:
    """Compute real bounding box, foot contacts, top hang socket, and silhouette profile from a GLB."""
    p = Path(glb_path)
    parsed = parse_glb_mesh(p)
    verts = parsed["vertices"]
    if len(verts) == 0:
        raise ValueError(f"GLB contains 0 vertices: {p}")
    lo = verts.min(axis=0)
    hi = verts.max(axis=0)
    size = hi - lo
    center = 0.5 * (lo + hi)

    # Bottom foot contacts (vertices within 0.025m of lo[2], clustered onto 0.15m grid)
    foot_mask = verts[:, 2] <= lo[2] + max(0.025, size[2] * 0.02)
    foot_pts = verts[foot_mask]
    foot_buckets: dict[tuple[int, int], list[np.ndarray]] = {}
    for pt in foot_pts:
        bk = (int(round(pt[0] / 0.18)), int(round(pt[1] / 0.18)))
        foot_buckets.setdefault(bk, []).append(pt)
    foot_contacts = [
        [round(float(c), 4) for c in np.mean(pts, axis=0)]
        for _, pts in sorted(foot_buckets.items(), key=lambda kv: -len(kv[1]))[:9]
    ]

    # Top hanging socket (centroid of vertices within 0.025m of hi[2])
    top_mask = verts[:, 2] >= hi[2] - max(0.025, size[2] * 0.02)
    top_socket = [round(float(c), 4) for c in verts[top_mask].mean(axis=0)]

    # 5-band vertical width profile (detects tapering roofs, triangles, flared bases)
    profile_5: list[float] = []
    for i in range(5):
        z0 = lo[2] + size[2] * (i / 5.0)
        z1 = lo[2] + size[2] * ((i + 1) / 5.0) + 1e-6
        band = verts[(verts[:, 2] >= z0) & (verts[:, 2] <= z1)]
        if len(band) >= 2:
            span = float(max(band[:, 0].max() - band[:, 0].min(), band[:, 1].max() - band[:, 1].min()))
            profile_5.append(round(span / max(1e-4, float(max(size[0], size[1]))), 3))
        else:
            profile_5.append(0.0)

    st = p.stat()
    return {
        "file": p.name,
        "file_size": st.st_size,
        "mtime_ns": st.st_mtime_ns,
        "vertex_count": int(len(verts)),
        "triangle_count": int(len(parsed["triangles"])),
        "min_blender": [round(float(x), 5) for x in lo],
        "max_blender": [round(float(x), 5) for x in hi],
        "size_blender": [round(float(x), 5) for x in size],
        "center_blender": [round(float(x), 5) for x in center],
        "foot_offset_z": round(float(-lo[2]), 5),
        "foot_contacts": foot_contacts,
        "top_hang_socket": top_socket,
        "silhouette_profile_5": profile_5,
        "evidence": "measured_real_glb",
    }


class MeasuredCache:
    """On-demand persistent JSON cache (`measured_cache.json`) invalidated automatically when GLB changes."""

    def __init__(self, cache_path: str | Path) -> None:
        self.cache_path = Path(cache_path)
        self._data: dict[str, dict[str, Any]] = {}
        if self.cache_path.is_file():
            try:
                raw = json.loads(self.cache_path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._data = raw
            except Exception:
                self._data = {}

    def get_or_measure(self, key: str, glb_path: str | Path) -> dict[str, Any]:
        p = Path(glb_path)
        st = p.stat()
        cached = self._data.get(key)
        if cached and cached.get("file_size") == st.st_size and cached.get("mtime_ns") == st.st_mtime_ns:
            return cached
        measured = measure_glb_file(p)
        self._data[key] = measured
        self.save()
        return measured

    def save(self) -> None:
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.cache_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.cache_path)
