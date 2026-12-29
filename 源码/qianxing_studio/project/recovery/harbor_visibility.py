"""从作者原作反重力工作副本抽取，2026-12-28。保留算法，入口由工坊提供。"""
from __future__ import annotations
from typing import Any
import math
import numpy as np

# 反重力 ag_studio/visual_qa.py · SHA256 d64b8401c8399b65fac1599b7c29b8a62223e820cd876f4542c01dc6d756d278

def _round_vec(vec, digits: int = 6) -> list[float]:
    return [round(float(v), digits) for v in vec]


def _normalize_vistas(vistas: list[dict[str, Any]] | dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(vistas, dict):
        for name, cfg in vistas.items():
            entry = dict(cfg)
            entry.setdefault("name", str(name))
            items.append(entry)
    else:
        for cfg in vistas:
            items.append(dict(cfg))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in items:
        name = str(entry.get("name") or "").strip()
        if not name:
            raise ValueError("Vista entry must define a non-empty 'name'")
        if name in seen:
            raise ValueError(f"Duplicate vista name: {name!r}")
        seen.add(name)
        loc = entry.get("camera_location", entry.get("location"))
        tgt = entry.get("camera_target", entry.get("target"))
        if loc is None or tgt is None or len(loc) != 3 or len(tgt) != 3:
            raise ValueError(f"Vista {name!r} requires 3D 'location'/'camera_location' and 'target'/'camera_target'")
        out.append({
            "name": name,
            "camera_location": _round_vec(loc, 6),
            "camera_target": _round_vec(tgt, 6),
            "lens": round(float(entry.get("lens", 35.0)), 4),
            "sensor_width": round(float(entry.get("sensor_width", 36.0)), 4),
            "clip_start": round(float(entry.get("clip_start", 0.05)), 4),
            "clip_end": round(float(entry.get("clip_end", 300.0)), 4),
            "hide_collections": sorted(str(c) for c in (entry.get("hide_collections") or [])),
            "cutaway": entry.get("cutaway", False),
            "hide_backdrop": bool(entry.get("hide_backdrop", False)),
            "scale_mannequin": bool(entry.get("scale_mannequin", False)),
        })
    return out


def _matches_id_or_prefix(obj, targets: set[str]) -> bool:
    pid = str(obj.get("ag_part_id") or "")
    name = obj.name
    if pid in targets or name in targets:
        return True
    for t in targets:
        if t and (pid.startswith(t) or name.startswith(t)):
            return True
    return False


def _is_obj_visible(obj) -> bool:
    if obj.hide_render:
        return False
    try:
        if not obj.visible_get():
            return False
    except Exception:
        if obj.hide_viewport:
            return False
    return True


def _camera_basis(
    cam_loc: tuple[float, float, float] | list[float],
    cam_target: tuple[float, float, float] | list[float],
    lens: float,
    resolution: tuple[int, int],
    sensor_width: float = 36.0,
) -> dict[str, Any]:
    origin = np.asarray(cam_loc, dtype=np.float64)
    target = np.asarray(cam_target, dtype=np.float64)
    fwd = target - origin
    f_len = float(np.linalg.norm(fwd))
    if f_len < 1e-9:
        raise ValueError("Camera location and target cannot coincide")
    fwd = fwd / f_len
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(fwd, world_up)
    if float(np.linalg.norm(right)) < 1e-6:
        right = np.cross(fwd, np.array([0.0, 1.0, 0.0], dtype=np.float64))
    right = right / float(np.linalg.norm(right))
    up = np.cross(right, fwd)
    up = up / float(np.linalg.norm(up))

    w, h = int(resolution[0]), int(resolution[1])
    if w >= h:
        tan_half_x = (float(sensor_width) * 0.5) / float(lens)
        tan_half_y = tan_half_x * (h / max(w, 1))
    else:
        tan_half_y = (float(sensor_width) * 0.5) / float(lens)
        tan_half_x = tan_half_y * (w / max(h, 1))

    return {
        "origin": origin,
        "forward": fwd,
        "right": right,
        "up": up,
        "tan_half_x": tan_half_x,
        "tan_half_y": tan_half_y,
        "width": w,
        "height": h,
    }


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

    return {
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
    else:
        u_m = u_m % 1.0
        v_m = v_m % 1.0

    w = sampler["width"]
    h = sampler["height"]
    ch = sampler["channel"]
    px = sampler["pixels"]

    # Bilinear sample (Blender img.pixels row 0 is v=0 bottom)
    fx = u_m * (w - 1)
    fy = v_m * (h - 1)
    x0 = int(math.floor(fx))
    y0 = int(math.floor(fy))
    dx = fx - x0
    dy = fy - y0
    if ext == "REPEAT":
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
            uv_layer = me.uv_layers.active
            uv_data = uv_layer.data if uv_layer is not None else None
            mat_samplers = [_extract_material_alpha_sampler(m, img_cache) for m in me.materials]

            base = len(verts)
            mw = ev.matrix_world
            wverts = [mw @ v.co for v in me.vertices]
            verts.extend(wverts)

            pid = str(obj.get("ag_part_id") or obj.name)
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


def analyze_visibility_bpy(
    scene,
    vista: dict[str, Any],
    subject_part_ids: list[str] | set[str] | tuple[str, ...] | str,
    *,
    placements_meta: Any = None,
    resolution: tuple[int, int] = (1280, 720),
    samples: int = 160,
    auto_refine_threshold: int = 25,
    alpha_threshold: float = 0.5,
    max_alpha_penetrations: int = 16,
    support_z_tol_m: float = 0.03,
) -> dict[str, Any]:
    """Dual-BVH visibility & occlusion attribution with real UV alpha-cutout sampling,
    legitimate support classification, out-of-frame detection, and 2x auto-refinement.
    """
    import bpy
    from mathutils import Vector

    if isinstance(subject_part_ids, str):
        subj_queries = {subject_part_ids}
    else:
        subj_queries = {str(s) for s in subject_part_ids if str(s)}
    if not subj_queries:
        raise ValueError("subject_part_ids 不能为空")

    v_norm = _normalize_vistas([dict(vista, name=vista.get("name", "unnamed"))])[0]
    cam = _camera_basis(
        v_norm["camera_location"],
        v_norm["camera_target"],
        v_norm["lens"],
        resolution,
        sensor_width=v_norm["sensor_width"],
    )
    placements_map = _normalize_placements_meta(placements_meta)

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()

    subj_objs = []
    world_objs = []
    for ob in scene.objects:
        if ob.type != "MESH" or not _is_obj_visible(ob):
            continue
        if _matches_id_or_prefix(ob, subj_queries):
            subj_objs.append(ob)
        else:
            world_objs.append(ob)

    img_cache: dict[int, np.ndarray] = {}
    subj_bvh, _, subj_part_bounds = _build_rich_bvh_bpy(subj_objs, deps, img_cache)
    world_bvh, world_tri_meta, world_part_bounds = _build_rich_bvh_bpy(world_objs, deps, img_cache)

    subj_actual_ids = set(subj_part_bounds.keys())
    subject_bounds = None
    if subj_part_bounds:
        smin = [min(b["min"][i] for b in subj_part_bounds.values()) for i in range(3)]
        smax = [max(b["max"][i] for b in subj_part_bounds.values()) for i in range(3)]
        subject_bounds = (smin, smax)

    support_map = _classify_legitimate_supports(
        subj_actual_ids,
        subject_bounds,
        world_part_bounds,
        placements_map,
        support_z_tol_m=support_z_tol_m,
    )

    cam_orig_v = Vector(cam["origin"].tolist())
    cam_fwd = cam["forward"]
    cam_right = cam["right"]
    cam_up = cam["up"]
    tx = cam["tan_half_x"]
    ty = cam["tan_half_y"]
    res_w, res_h = cam["width"], cam["height"]

    def _run_pass(sample_cols: int) -> dict[str, Any]:
        nx = max(4, int(sample_cols))
        ny = max(4, int(round(nx * res_h / max(res_w, 1))))

        isolated_hits = 0
        opaque_vis_hits = 0
        alpha_vis_hits = 0
        touches_edge = False
        alpha_pass_events = 0
        alpha_leaf_rays = 0
        solid_occ_rays = 0
        support_occ_rays = 0

        occ_stats: dict[str, dict[str, Any]] = {}
        pass_stats: dict[str, dict[str, Any]] = {}

        if subj_bvh is None:
            return {
                "samples_cols": nx,
                "grid_dims": [nx, ny],
                "isolated_hits": 0,
                "opaque_visible_hits": 0,
                "alpha_aware_visible_hits": 0,
                "opaque_bvh_visible_fraction": 0.0,
                "alpha_aware_visible_fraction": 0.0,
                "touches_frame_edge": False,
                "alpha_transparent_pass_events": 0,
                "alpha_leaf_occluded_rays": 0,
                "solid_occluded_rays": 0,
                "support_occluded_rays": 0,
                "occ_stats": occ_stats,
                "pass_stats": pass_stats,
            }

        def _ensure_entry(store: dict[str, dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
            pid = meta["part_id"]
            if pid not in store:
                pmeta = placements_map.get(pid) or {}
                pb = world_part_bounds.get(pid) or {}
                locked = bool(pmeta.get("locked", pb.get("locked_prop", False)))
                suid = str(meta["source_uid"] or pmeta.get("source_uid") or "")
                store[pid] = {
                    "part_id": pid,
                    "source_uid": suid,
                    "obj_name": meta["obj_name"],
                    "lost_rays": 0,
                    "solid_rays": 0,
                    "alpha_leaf_rays": 0,
                    "support_rays": 0,
                    "transparent_pass_rays": 0,
                    "locked": locked,
                    "support_reason": support_map.get(pid, ""),
                }
            return store[pid]

        max_ray_dist = float(v_norm["clip_end"])
        eps = 1e-4

        for iy in range(ny):
            ndc_y = 1.0 - 2.0 * ((iy + 0.5) / ny)
            for ix in range(nx):
                ndc_x = 2.0 * ((ix + 0.5) / nx) - 1.0
                d_np = cam_fwd + cam_right * (ndc_x * tx) + cam_up * (ndc_y * ty)
                d_np = d_np / float(np.linalg.norm(d_np))
                d_vec = Vector(d_np.tolist())

                sloc, _, sidx, sdist = subj_bvh.ray_cast(cam_orig_v, d_vec, max_ray_dist)
                if sloc is None or sidx is None:
                    continue

                isolated_hits += 1
                if ix == 0 or ix == nx - 1 or iy == 0 or iy == ny - 1:
                    touches_edge = True

                if world_bvh is None:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                target_dist = float(sdist) - eps
                if target_dist <= eps:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                # 1) Legacy opaque-BVH check (single first-hit)
                wloc0, _, widx0, wdist0 = world_bvh.ray_cast(cam_orig_v, d_vec, target_dist)
                if wloc0 is None or widx0 is None:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                # 2) Alpha-cutout UV-sampled marching check
                t_cur = 0.0
                blocked = False
                steps = 0
                cur_loc, cur_idx, cur_dist = wloc0, widx0, float(wdist0)

                while steps <= max_alpha_penetrations:
                    t_hit = t_cur + cur_dist
                    meta = world_tri_meta[cur_idx]
                    pid = meta["part_id"]

                    if not meta["has_alpha_cutout"]:
                        # Solid hit (either legitimate_support or solid_occluder)
                        ent = _ensure_entry(occ_stats, meta)
                        ent["lost_rays"] += 1
                        if pid in support_map:
                            ent["support_rays"] += 1
                            support_occ_rays += 1
                        else:
                            ent["solid_rays"] += 1
                            solid_occ_rays += 1
                        blocked = True
                        break

                    # Real UV barycentric interpolation + texture alpha lookup
                    w0, w1, w2 = _barycentric_weights(cur_loc, meta["v0"], meta["v1"], meta["v2"])
                    u = w0 * meta["uv0"][0] + w1 * meta["uv1"][0] + w2 * meta["uv2"][0]
                    v = w0 * meta["uv0"][1] + w1 * meta["uv1"][1] + w2 * meta["uv2"][1]
                    alpha_val = _sample_alpha_uv(meta["alpha_sampler"], u, v)

                    if alpha_val < alpha_threshold:
                        # Transparent texel! Pass straight through and keep marching.
                        alpha_pass_events += 1
                        pent = _ensure_entry(pass_stats, meta)
                        pent["transparent_pass_rays"] += 1
                        t_next = t_hit + 5e-4
                        rem = target_dist - t_next
                        if rem <= eps:
                            break
                        t_cur = t_next
                        next_orig = cam_orig_v + d_vec * t_cur
                        nloc, _, nidx, ndist = world_bvh.ray_cast(next_orig, d_vec, rem)
                        if nloc is None or nidx is None:
                            break
                        cur_loc, cur_idx, cur_dist = nloc, nidx, float(ndist)
                        steps += 1
                    else:
                        # Opaque leaf texel!
                        ent = _ensure_entry(occ_stats, meta)
                        ent["lost_rays"] += 1
                        if pid in support_map:
                            ent["support_rays"] += 1
                            support_occ_rays += 1
                        else:
                            ent["alpha_leaf_rays"] += 1
                            alpha_leaf_rays += 1
                        blocked = True
                        break

                if not blocked:
                    alpha_vis_hits += 1

        op_frac = (opaque_vis_hits / isolated_hits) if isolated_hits > 0 else 0.0
        al_frac = (alpha_vis_hits / isolated_hits) if isolated_hits > 0 else 0.0
        return {
            "samples_cols": nx,
            "grid_dims": [nx, ny],
            "isolated_hits": isolated_hits,
            "opaque_visible_hits": opaque_vis_hits,
            "alpha_aware_visible_hits": alpha_vis_hits,
            "opaque_bvh_visible_fraction": round(op_frac, 6),
            "alpha_aware_visible_fraction": round(al_frac, 6),
            "touches_frame_edge": touches_edge,
            "alpha_transparent_pass_events": alpha_pass_events,
            "alpha_leaf_occluded_rays": alpha_leaf_rays,
            "solid_occluded_rays": solid_occ_rays,
            "support_occluded_rays": support_occ_rays,
            "occ_stats": occ_stats,
            "pass_stats": pass_stats,
        }

    coarse = _run_pass(samples)
    final_pass = coarse
    insufficient = False
    coarse_summary = None
    refined_summary = None
    warnings: list[str] = []

    if coarse["isolated_hits"] == 0:
        status = "out_of_frame"
        warnings.append("no_subject_samples")
    else:
        if 0 < coarse["isolated_hits"] < auto_refine_threshold:
            insufficient = True
            warnings.append(
                f"insufficient_samples_coarse({coarse['isolated_hits']}<{auto_refine_threshold})_auto_refined_2x"
            )
            refined = _run_pass(samples * 2)
            coarse_summary = {
                "samples_cols": coarse["samples_cols"],
                "grid_dims": coarse["grid_dims"],
                "isolated_hits": coarse["isolated_hits"],
                "opaque_bvh_visible_fraction": coarse["opaque_bvh_visible_fraction"],
                "alpha_aware_visible_fraction": coarse["alpha_aware_visible_fraction"],
            }
            refined_summary = {
                "samples_cols": refined["samples_cols"],
                "grid_dims": refined["grid_dims"],
                "isolated_hits": refined["isolated_hits"],
                "opaque_bvh_visible_fraction": refined["opaque_bvh_visible_fraction"],
                "alpha_aware_visible_fraction": refined["alpha_aware_visible_fraction"],
            }
            final_pass = refined

        if final_pass["touches_frame_edge"]:
            warnings.append("touches_frame_edge")

        vis = final_pass["alpha_aware_visible_fraction"]
        if vis >= 0.85:
            status = "visible"
        elif vis >= 0.45:
            status = "partially_occluded"
        else:
            status = "heavily_occluded"

    iso = max(final_pass["isolated_hits"], 1)
    occluders_detail: list[dict[str, Any]] = []
    for pid, st in sorted(final_pass["occ_stats"].items(), key=lambda kv: -kv[1]["lost_rays"]):
        if st["support_rays"] > 0 or pid in support_map:
            cls = "legitimate_support"
        elif st["alpha_leaf_rays"] >= st["solid_rays"] and st["alpha_leaf_rays"] > 0:
            cls = "alpha_leaf_occluder"
        else:
            cls = "solid_occluder"
        pass_cnt = final_pass["pass_stats"].get(pid, {}).get("transparent_pass_rays", 0)
        can_auto_fix = (cls != "legitimate_support") and (not st["locked"])
        occluders_detail.append({
            "part_id": pid,
            "source_uid": st["source_uid"],
            "obj_name": st["obj_name"],
            "lost_rays": st["lost_rays"],
            "lost_fraction": round(st["lost_rays"] / iso, 6) if final_pass["isolated_hits"] > 0 else 0.0,
            "classification": cls,
            "locked": st["locked"],
            "can_auto_fix": can_auto_fix,
            "transparent_pass_rays": pass_cnt,
            "support_reason": st["support_reason"],
        })

    transparent_pass_detail = [
        {
            "part_id": pid,
            "source_uid": st["source_uid"],
            "obj_name": st["obj_name"],
            "classification": "alpha_transparent_pass",
            "transparent_pass_rays": st["transparent_pass_rays"],
        }
        for pid, st in sorted(final_pass["pass_stats"].items(), key=lambda kv: -kv[1]["transparent_pass_rays"])
    ]

    report: dict[str, Any] = {
        "vista_name": v_norm["name"],
        "subject_part_ids": sorted(subj_actual_ids) if subj_actual_ids else sorted(subj_queries),
        "status": status,
        "isolated_hits": final_pass["isolated_hits"],
        "opaque_visible_hits": final_pass["opaque_visible_hits"],
        "alpha_aware_visible_hits": final_pass["alpha_aware_visible_hits"],
        "opaque_bvh_visible_fraction": final_pass["opaque_bvh_visible_fraction"],
        "alpha_aware_visible_fraction": final_pass["alpha_aware_visible_fraction"],
        "alpha_recovery_gain": round(
            final_pass["alpha_aware_visible_fraction"] - final_pass["opaque_bvh_visible_fraction"], 6
        ),
        "alpha_transparent_pass_events": final_pass["alpha_transparent_pass_events"],
        "alpha_leaf_occluded_rays": final_pass["alpha_leaf_occluded_rays"],
        "solid_occluded_rays": final_pass["solid_occluded_rays"],
        "support_occluded_rays": final_pass["support_occluded_rays"],
        "samples_used": final_pass["samples_cols"],
        "grid_dims": final_pass["grid_dims"],
        "insufficient_samples": insufficient,
        "warnings": warnings,
        "occluders_detail": occluders_detail,
        "transparent_pass_detail": transparent_pass_detail,
        "camera": {
            "location": v_norm["camera_location"],
            "target": v_norm["camera_target"],
            "lens": v_norm["lens"],
            "resolution": [res_w, res_h],
        },
    }
    if coarse_summary is not None:
        report["coarse_pass"] = coarse_summary
        report["refined_pass"] = refined_summary
    return report
