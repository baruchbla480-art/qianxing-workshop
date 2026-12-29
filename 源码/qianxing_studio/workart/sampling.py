"""源自反重力 ag_studio/visual_qa.py 的选段。原文件和出处说明见资料库，改接 qx_art_id。"""
from __future__ import annotations
from typing import Any
import numpy as np
import math,hashlib

def _extract_material_alpha_sampler(mat, img_cache: dict[int, np.ndarray]) -> dict[str, Any] | None:
    """Inspect a Blender material node tree and build a fast UV->alpha sampler.

    Supports:
      - Yuanxing foliage style: TEX_COORD -> MAPPING -> TEX_IMAGE.Color -> SEPARATE_COLOR.Blue -> BSDF.Alpha
      - Standard PNG cutout style: TEX_IMAGE.Alpha -> BSDF.Alpha
      - Optional invert / subtract-from-1 math nodes along the path.
    """
    if mat is None:
        return None
    tree = getattr(mat, "node_tree", None)
    if tree is None:
        return None
    bsdf = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return None
    alpha_in = bsdf.inputs.get("Alpha")
    if alpha_in is not None and not alpha_in.is_linked and alpha_in.default_value<.5:
        return {'constant':float(alpha_in.default_value)}
    if alpha_in is None or not alpha_in.is_linked:
        return None

    # Trace backwards from BSDF.Alpha to TEX_IMAGE
    channel: int | None = None
    invert = False
    cur_link = alpha_in.links[0]
    tex_node = None
    for _ in range(12):
        fn = cur_link.from_node
        fs = cur_link.from_socket
        if fn.type == "TEX_IMAGE":
            tex_node = fn
            if channel is None:
                channel = 3 if fs.name == "Alpha" else 0
            break
        elif fn.type in ("SEPARATE_COLOR", "SEPRGB"):
            sname = fs.name.lower()
            if sname.startswith("r"):
                channel = 0
            elif sname.startswith("g"):
                channel = 1
            elif sname.startswith("b"):
                channel = 2
            else:
                channel = 3
            inp = fn.inputs[0]
            if not inp.is_linked:
                break
            cur_link = inp.links[0]
        elif fn.type == "INVERT":
            invert = not invert
            inp = fn.inputs.get("Color") or fn.inputs[-1]
            if not inp.is_linked:
                break
            cur_link = inp.links[0]
        elif fn.type in ("MATH", "MAP_RANGE", "VALTORGB", "CLAMP"):
            if fn.type == "MATH" and getattr(fn, "operation", "") == "SUBTRACT":
                # Check if 1.0 - x
                if not fn.inputs[0].is_linked and float(fn.inputs[0].default_value) >= 0.99 and fn.inputs[1].is_linked:
                    invert = not invert
                    cur_link = fn.inputs[1].links[0]
                    continue
            linked_in = next((i for i in fn.inputs if i.is_linked), None)
            if linked_in is None:
                break
            cur_link = linked_in.links[0]
        else:
            linked_in = next((i for i in fn.inputs if i.is_linked), None)
            if linked_in is None:
                break
            cur_link = linked_in.links[0]

    if tex_node is None or tex_node.image is None:
        return None

    img = tex_node.image
    w, h = img.size[0], img.size[1]
    if w <= 0 or h <= 0:
        return None

    ptr = img.as_pointer()
    if ptr not in img_cache:
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        img_cache[ptr] = buf.reshape((h, w, 4))

    # Extract optional MAPPING node connected to TEX_IMAGE.Vector
    mapping = {
        "vector_type": "POINT",
        "loc": (0.0, 0.0),
        "rot_z": 0.0,
        "scale": (1.0, 1.0),
    }
    vec_in = tex_node.inputs.get("Vector")
    if vec_in is not None and vec_in.is_linked:
        vn = vec_in.links[0].from_node
        if vn.type == "MAPPING":
            loc = vn.inputs["Location"].default_value
            rot = vn.inputs["Rotation"].default_value
            scl = vn.inputs["Scale"].default_value
            mapping = {
                "vector_type": getattr(vn, "vector_type", "POINT"),
                "loc": (float(loc[0]), float(loc[1])),
                "rot_z": float(rot[2]),
                "scale": (float(scl[0]), float(scl[1])),
            }

    uv_name=''
    if vec_in and vec_in.is_linked:
        upstream=vec_in.links[0].from_node
        if upstream.type=='MAPPING' and upstream.inputs['Vector'].is_linked:
            upstream=upstream.inputs['Vector'].links[0].from_node
        if upstream.type=='UVMAP':uv_name=upstream.uv_map
    return {
        "uv": uv_name, "interpolation": tex_node.interpolation,
        "image_name": img.name,
        "pixels": img_cache[ptr],
        "width": w,
        "height": h,
        "channel": int(channel if channel is not None else 3),
        "invert": invert,
        "extension": getattr(tex_node, "extension", "REPEAT"),
        "mapping": mapping,
    }


def _sample_alpha_uv(sampler: dict[str, Any], u: float, v: float) -> float:
    """Evaluate real texture alpha value at triangle UV with Blender MAPPING node support."""
    if 'constant' in sampler:return sampler['constant']
    m = sampler["mapping"]
    sx, sy = m["scale"]
    lx, ly = m["loc"]
    rz = m["rot_z"]

    if m["vector_type"] == "TEXTURE":
        # Inverse transform
        du, dv = u - lx, v - ly
        if abs(rz) > 1e-8:
            c, s = math.cos(-rz), math.sin(-rz)
            du, dv = c * du - s * dv, s * du + c * dv
        u_m = du / sx if abs(sx) > 1e-9 else du
        v_m = dv / sy if abs(sy) > 1e-9 else dv
    else:
        # POINT / VECTOR: scale -> rotate -> translate
        u_m, v_m = u * sx, v * sy
        if abs(rz) > 1e-8:
            c, s = math.cos(rz), math.sin(rz)
            u_m, v_m = c * u_m - s * v_m, s * u_m + c * v_m
        if m["vector_type"] == "POINT":
            u_m += lx
            v_m += ly

    ext = sampler["extension"]
    if ext == "CLIP":
        if u_m < 0.0 or u_m > 1.0 or v_m < 0.0 or v_m > 1.0:
            val = 0.0
            return (1.0 - val) if sampler["invert"] else val
    elif ext == "EXTEND":
        u_m = max(0.0, min(1.0, u_m))
        v_m = max(0.0, min(1.0, v_m))
    elif ext=="MIRROR":
        u_m=1-abs(u_m%2-1)
        v_m=1-abs(v_m%2-1)
    else:
        u_m = u_m % 1.0
        v_m = v_m % 1.0

    w = sampler["width"]
    h = sampler["height"]
    ch = sampler["channel"]
    px = sampler["pixels"]

    # Bilinear sample (Blender img.pixels row 0 is v=0 bottom)
    if sampler.get("interpolation")=="Closest":
        val=float(px[min(h-1,int(v_m*h)),min(w-1,int(u_m*w)),ch])
        return 1.-val if sampler['invert'] else val
    fx = u_m*w-.5
    fy = v_m*h-.5
    x0 = int(math.floor(fx))
    y0 = int(math.floor(fy))
    dx = fx - x0
    dy = fy - y0
    if ext == "REPEAT":
        x0%=w
        y0%=h
        x1 = (x0 + 1) % w
        y1 = (y0 + 1) % h
    else:
        x1 = min(x0 + 1, w - 1)
        y1 = min(y0 + 1, h - 1)
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))

    c00 = float(px[y0, x0, ch])
    c10 = float(px[y0, x1, ch])
    c01 = float(px[y1, x0, ch])
    c11 = float(px[y1, x1, ch])
    val = (c00 * (1.0 - dx) + c10 * dx) * (1.0 - dy) + (c01 * (1.0 - dx) + c11 * dx) * dy
    if sampler["invert"]:
        val = 1.0 - val
    return val


def _barycentric_weights(p, a, b, c) -> tuple[float, float, float]:
    v0 = b - a
    v1 = c - a
    v2 = p - a
    d00 = v0.dot(v0)
    d01 = v0.dot(v1)
    d11 = v1.dot(v1)
    d20 = v2.dot(v0)
    d21 = v2.dot(v1)
    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-18:
        return (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
    inv = 1.0 / denom
    v_w = (d11 * d20 - d01 * d21) * inv
    w_w = (d00 * d21 - d01 * d20) * inv
    u_w = 1.0 - v_w - w_w
    u_w = max(0.0, min(1.0, u_w))
    v_w = max(0.0, min(1.0, v_w))
    w_w = max(0.0, min(1.0, w_w))
    s = u_w + v_w + w_w
    if s <= 1e-12:
        return (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
    return (u_w / s, v_w / s, w_w / s)


def _normalize_placements_meta(placements_meta) -> dict[str, dict[str, Any]]:
    if placements_meta is None:
        return {}
    if hasattr(placements_meta, "placements") and isinstance(placements_meta.placements, dict):
        return placements_meta.placements
    if isinstance(placements_meta, dict):
        if "placements" in placements_meta and isinstance(placements_meta["placements"], dict):
            return placements_meta["placements"]
        return placements_meta
    if isinstance(placements_meta, list):
        return {str(r["part_id"]): r for r in placements_meta if isinstance(r, dict) and "part_id" in r}
    return {}


def _build_rich_bvh_bpy(objects, depsgraph, img_cache: dict[int, np.ndarray]):
    """Build world-space BVH with per-triangle UV, world vertices, owner, and alpha sampler."""
    from mathutils.bvhtree import BVHTree

    verts: list = []
    tris: list[tuple[int, int, int]] = []
    tri_meta: list[dict[str, Any]] = []
    part_bounds: dict[str, dict[str, Any]] = {}

    for obj in objects:
        ev = obj.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            if not me.polygons:
                continue
            me.calc_loop_triangles()
            uv_layer = next((layer for layer in me.uv_layers if layer.active_render),me.uv_layers.active)
            uv_data = uv_layer.data if uv_layer is not None else None
            mat_samplers = [_extract_material_alpha_sampler(m, img_cache) for m in me.materials]

            base = len(verts)
            mw = ev.matrix_world
            wverts = [mw @ v.co for v in me.vertices]
            verts.extend(wverts)

            pid = str(obj.get("qx_art_id") or obj.name)
            suid = str(obj.get("ag_source_uid") or "")
            role = str(obj.get("ag_role") or "")
            locked_prop = bool(obj.get("ag_locked", False))
            sup_prop = obj.get("ag_is_support_of")
            sup_list = list(sup_prop) if isinstance(sup_prop, (list, tuple)) else ([str(sup_prop)] if sup_prop else [])

            # Update per-part world bounds
            xs = [v.x for v in wverts]
            ys = [v.y for v in wverts]
            zs = [v.z for v in wverts]
            bmin = [min(xs), min(ys), min(zs)]
            bmax = [max(xs), max(ys), max(zs)]
            if pid not in part_bounds:
                part_bounds[pid] = {
                    "min": bmin,
                    "max": bmax,
                    "obj_name": obj.name,
                    "source_uid": suid,
                    "role": role,
                    "locked_prop": locked_prop,
                    "is_support_of_prop": sup_list,
                }
            else:
                pb = part_bounds[pid]
                pb["min"] = [min(pb["min"][i], bmin[i]) for i in range(3)]
                pb["max"] = [max(pb["max"][i], bmax[i]) for i in range(3)]

            for t in me.loop_triangles:
                vi0, vi1, vi2 = t.vertices[0], t.vertices[1], t.vertices[2]
                tris.append((base + vi0, base + vi1, base + vi2))
                if uv_data is not None:
                    l0, l1, l2 = t.loops[0], t.loops[1], t.loops[2]
                    uv0 = (float(uv_data[l0].uv[0]), float(uv_data[l0].uv[1]))
                    uv1 = (float(uv_data[l1].uv[0]), float(uv_data[l1].uv[1]))
                    uv2 = (float(uv_data[l2].uv[0]), float(uv_data[l2].uv[1]))
                else:
                    uv0 = uv1 = uv2 = (0.0, 0.0)
                mi = int(t.material_index)
                sampler = mat_samplers[mi] if 0 <= mi < len(mat_samplers) else None
                if sampler and sampler.get("uv"):
                    layer=me.uv_layers.get(sampler['uv'])
                    if layer:uv0,uv1,uv2=(tuple(layer.data[k].uv) for k in t.loops)
                tri_meta.append({
                    "v0": wverts[vi0],
                    "v1": wverts[vi1],
                    "v2": wverts[vi2],
                    "uv0": uv0,
                    "uv1": uv1,
                    "uv2": uv2,
                    "part_id": pid,
                    "source_uid": suid,
                    "obj_name": obj.name,
                    "role": role,
                    "has_alpha_cutout": sampler is not None,
                    "alpha_sampler": sampler,
                })
        finally:
            ev.to_mesh_clear()

    if not tris:
        return None, [], part_bounds
    return BVHTree.FromPolygons(verts, tris, all_triangles=True), tri_meta, part_bounds


def _classify_legitimate_supports(
    subject_part_ids_actual: set[str],
    subject_bounds: tuple[list[float], list[float]] | None,
    world_part_bounds: dict[str, dict[str, Any]],
    placements_map: dict[str, dict[str, Any]],
    support_z_tol_m: float = 0.03,
) -> dict[str, str]:
    """Return mapping {part_id: reason} for all legitimate support objects underneath the subject."""
    supports: dict[str, str] = {}

    # 1. Explicit metadata declarations (placements_meta.is_support_of, subject.hit_part_id, Blender custom prop)
    for pid, meta in placements_map.items():
        if pid in subject_part_ids_actual:
            continue
        sup_of = set(str(x) for x in (meta.get("is_support_of") or []))
        if sup_of & subject_part_ids_actual:
            supports[pid] = f"placements_meta.is_support_of 声明承托 {sorted(sup_of & subject_part_ids_actual)}"

    for spid in subject_part_ids_actual:
        smeta = placements_map.get(spid) or {}
        hpid = smeta.get("hit_part_id")
        if hpid and hpid not in subject_part_ids_actual and hpid in world_part_bounds:
            supports.setdefault(str(hpid), f"主体 {spid} 落座于 hit_part_id={hpid}")

    for pid, pb in world_part_bounds.items():
        sup_prop = set(str(x) for x in pb.get("is_support_of_prop") or [])
        if sup_prop & subject_part_ids_actual:
            supports.setdefault(pid, f"对象属性 ag_is_support_of 声明承托 {sorted(sup_prop & subject_part_ids_actual)}")

    # 2. Geometric bottom-contact check: occluder top surface meets subject bottom within support_z_tol_m
    #    AND horizontal XY footprints overlap AND occluder sits underneath (not towering above)
    if subject_bounds is not None:
        smin, smax = subject_bounds
        for pid, pb in world_part_bounds.items():
            if pid in supports:
                continue
            omin, omax = pb["min"], pb["max"]
            z_gap = abs(omax[2] - smin[2])
            xy_overlap = (
                min(omax[0], smax[0]) - max(omin[0], smin[0]) > 1e-4
                and min(omax[1], smax[1]) - max(omin[1], smin[1]) > 1e-4
            )
            is_underneath = omin[2] <= smin[2] + 0.005 and omax[2] <= smin[2] + support_z_tol_m
            if xy_overlap and is_underneath and z_gap <= support_z_tol_m:
                supports[pid] = (
                    f"几何底面承托匹配（顶面 Z={omax[2]:.4f}m 与主体底面 Z={smin[2]:.4f}m 间距 {z_gap*1000:.1f}mm <= {support_z_tol_m*1000:.0f}mm 且水平投影重叠）"
                )

    return supports


def _voxel_signature_z_up(pts: np.ndarray, grid_n: int = 6) -> dict[str, Any]:
    """Compute name-independent, Z-rotation-invariant, and mirror-invariant 6x6x6 voxel signature."""
    centroid_xy = pts[:, :2].mean(axis=0)
    xy = pts[:, :2] - centroid_xy
    cov = (xy.T @ xy) / max(len(pts), 1)
    evals, evecs = np.linalg.eigh(cov)
    # Sort descending so e1 is major XY axis, e2 is minor XY axis
    order = np.argsort(evals)[::-1]
    evals = evals[order]
    evecs = evecs[:, order]
    e1 = evecs[:, 0]
    e2 = evecs[:, 1]

    z_vals = pts[:, 2]
    z_min, z_max = float(z_vals.min()), float(z_vals.max())
    dz = max(z_max - z_min, 1e-6)

    # Candidate orthogonal XY frames covering ALL 4 sign/mirror symmetries (+/-e1, +/-e2)
    # Plus 90-deg swap (+/-e2, +/-e1) if nearly square in XY
    frames = [
        (e1, e2),
        (-e1, e2),
        (e1, -e2),
        (-e1, -e2),
    ]
    u_raw = xy @ e1
    v_raw = xy @ e2
    du_raw = max(float(u_raw.max() - u_raw.min()), 1e-6)
    dv_raw = max(float(v_raw.max() - v_raw.min()), 1e-6)
    if max(du_raw, dv_raw) / min(du_raw, dv_raw) < 1.12 or (evals[0] / max(evals[1], 1e-12) < 1.15):
        frames.extend([
            (e2, e1),
            (-e2, e1),
            (e2, -e1),
            (-e2, -e1),
        ])

    grids: list[np.ndarray] = []
    bitstrings: list[str] = []
    for ax_u, ax_v in frames:
        u = xy @ ax_u
        v = xy @ ax_v
        u_min, u_max = float(u.min()), float(u.max())
        v_min, v_max = float(v.min()), float(v.max())
        du = max(u_max - u_min, 1e-6)
        dv = max(v_max - v_min, 1e-6)
        nu = np.clip(np.floor(((u - u_min) / du) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        nv = np.clip(np.floor(((v - v_min) / dv) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        nz = np.clip(np.floor(((z_vals - z_min) / dz) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        occ = np.zeros((grid_n, grid_n, grid_n), dtype=bool)
        occ[nu, nv, nz] = True
        flat = occ.reshape(-1)
        grids.append(flat)
        bitstrings.append("".join("1" if b else "0" for b in flat.tolist()))

    best_bits = min(bitstrings)
    canon_hash = hashlib.sha256(best_bits.encode("ascii")).hexdigest()[:16]
    d_major = max(du_raw, dv_raw)
    d_minor = min(du_raw, dv_raw)
    return {
        "canonical_size_xyz": [round(d_major, 4), round(d_minor, 4), round(dz, 4)],
        "aspect_ratios": [
            round(d_major / dz, 4),
            round(d_minor / dz, 4),
            round(d_major / max(d_minor, 1e-6), 4),
        ],
        "canonical_voxel_hash": canon_hash,
        "symmetry_grids": grids,
    }


def _max_symmetry_iou(grids_a: list[np.ndarray], grids_b: list[np.ndarray]) -> float:
    best = 0.0
    ga0 = grids_a[0]
    for gb in grids_b:
        inter = int(np.logical_and(ga0, gb).sum())
        union = int(np.logical_or(ga0, gb).sum())
        iou = (inter / union) if union > 0 else 1.0
        if iou > best:
            best = iou
    return best


