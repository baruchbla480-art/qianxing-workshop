# 疯狂世界 058267536b99 · GPL-3.0 · scripts/render_preview.py，独立主稿相机、视野、灯和检查。
from __future__ import annotations
from collections import Counter
from pathlib import Path
import math,json
import bpy
from mathutils import Vector
from mathutils.bvhtree import BVHTree

def configure_camera_depth(camera, loc, lo, hi):
    """Keep the entire scene in depth range, including distant backdrop geometry."""
    farthest = (loc - (lo + hi) * .5).length + (hi - lo).length * .5
    camera.clip_end = max(1000., farthest * 1.05)


from ..project.colors import srgb_to_linear


def adjust_camera_sightline(bvh, face_names, loc: Vector, tgt: Vector, fit_span: float, view_name: str):
    """Nudge camera away from foreground occluders when a ray toward target hits within 38% of distance."""
    if bvh is None:
        return loc, None
    vec = tgt - loc
    total_dist = vec.length
    if total_dist < 0.5:
        return loc, None
    dir_v = vec.normalized()
    hit_loc, _norm, fidx, hit_dist = bvh.ray_cast(loc, dir_v, total_dist)
    if hit_loc is None or hit_dist >= 0.38 * total_dist:
        return loc, None

    occluder = face_names[fidx] if fidx is not None and fidx < len(face_names) else "unknown"
    back_vec = -dir_v
    up_vec = Vector((0.0, 0.0, 1.0))
    right_vec = dir_v.cross(up_vec)
    if right_vec.length < 1e-4:
        right_vec = Vector((1.0, 0.0, 0.0))
    else:
        right_vec.normalize()

    lift_1 = 0.8 if view_name in ("02_front_eye_level.png", "04_closeup_entry.png") else 1.8
    candidates = [
        loc + back_vec * (0.25 * fit_span) + Vector((0.0, 0.0, lift_1)),
        loc + right_vec * (0.22 * fit_span) + Vector((0.0, 0.0, 0.6)),
        loc - right_vec * (0.22 * fit_span) + Vector((0.0, 0.0, 0.6)),
    ]
    if view_name == "02_front_eye_level.png":
        candidates.append(loc + dir_v * min(1.8, total_dist * 0.35) + Vector((0.0, 0.0, 0.3)))
    candidates.append(loc + back_vec * (0.45 * fit_span) + Vector((0.0, 0.0, 2.0)))

    best_loc = loc
    best_frac = hit_dist / total_dist
    for cand in candidates:
        cvec = tgt - cand
        cdist = cvec.length
        if cdist < 0.5:
            continue
        c_hit, _, _, c_hdist = bvh.ray_cast(cand, cvec.normalized(), cdist)
        frac = 1.0 if c_hit is None else (c_hdist / cdist)
        if c_hit is None or c_hdist >= 0.45 * cdist:
            return cand, {"view": view_name, "occluder": occluder, "adjusted": True}
        if frac > best_frac:
            best_frac = frac
            best_loc = cand

    if best_loc != loc:
        return best_loc, {"view": view_name, "occluder": occluder, "adjusted": True}
    return loc, None


def setup_lighting(scene, mode: str, lantern_centers: list[Vector], interior_center: Vector | None = None, interior_span: float = 10.0):
    if not scene.world:
        scene.world = bpy.data.worlds.new("QAWorld")
    bg = next((n for n in scene.world.node_tree.nodes if n.type=='BACKGROUND'),None) if scene.world.node_tree else None

    if mode == "overcast":
        bg_col, bg_str = (0.80, 0.84, 0.88, 1.0), 1.15
        sun_col, sun_en, sun_rot = (0.96, 0.97, 1.0), 1.4, (62, 10, -25)
        fill_en = 1.1
    elif mode == "dusk":
        bg_col, bg_str = (0.26, 0.30, 0.46, 1.0), 0.55
        sun_col, sun_en, sun_rot = (1.0, 0.68, 0.38), 2.2, (74, 12, -50)
        fill_en = 0.35
    elif mode == "night":
        bg_col, bg_str = (0.05, 0.08, 0.16, 1.0), 0.30
        sun_col, sun_en, sun_rot = (0.62, 0.74, 1.0), 0.65, (50, -15, 120)
        fill_en = 0.20
    elif mode == "interior":
        bg_col, bg_str = (0.35, 0.32, 0.30, 1.0), 0.60
        sun_col, sun_en, sun_rot = (1.0, 0.92, 0.80), 1.2, (55, 10, -30)
        fill_en = 0.55
    else:  # day
        bg_col, bg_str = (0.74, 0.84, 0.96, 1.0), 0.85
        sun_col, sun_en, sun_rot = (1.0, 0.93, 0.82), 3.6, (46, 15, -36)
        fill_en = 0.75

    if bg:
        bg.inputs[0].default_value = bg_col
        bg.inputs[1].default_value = bg_str

    sun_data = bpy.data.lights.new("QASun", type="SUN")
    sun_data.energy = sun_en
    sun_data.color = sun_col
    sun_obj = bpy.data.objects.new("QASun", sun_data)
    scene.collection.objects.link(sun_obj)
    sun_obj.rotation_euler = tuple(math.radians(a) for a in sun_rot)

    fill_data = bpy.data.lights.new("QAFill", type="SUN")
    fill_data.energy = fill_en
    fill_data.color = (0.84, 0.90, 1.0)
    fill_obj = bpy.data.objects.new("QAFill", fill_data)
    scene.collection.objects.link(fill_obj)
    fill_obj.rotation_euler = (math.radians(55), math.radians(-10), math.radians(140))

    if mode in ("night", "dusk", "interior"):
        for idx, lpos in enumerate(lantern_centers[:16]):
            pt_data = bpy.data.lights.new(f"QALanternGlow_{idx}", type="POINT")
            pt_data.energy = 160.0 if mode in ("night", "interior") else 45.0
            pt_data.color = (1.0, 0.68, 0.34)
            pt_data.shadow_soft_size = 0.35
            pt_obj = bpy.data.objects.new(f"QALanternGlow_{idx}", pt_data)
            scene.collection.objects.link(pt_obj)
            pt_obj.location = lpos
    if interior_center is not None and mode in ("interior", "night"):
        bounce_energy = max(250.0, interior_span * interior_span * (2.5 if mode == "interior" else 1.4))
        b_data = bpy.data.lights.new("QAInteriorFill", type="POINT")
        b_data.energy = bounce_energy
        b_data.color = (1.0, 0.84, 0.66)
        b_data.shadow_soft_size = max(1.0, interior_span * 0.15)
        b_obj = bpy.data.objects.new("QAInteriorFill", b_data)
        scene.collection.objects.link(b_obj)
        b_obj.location = interior_center


def extract_qa_overlay_targets(report_data: dict) -> dict[str, set[str]]:
    """Extract entity ID/name keys per diagnostic category from an audit_report.json payload."""
    checks = report_data.get("checks", {}) if isinstance(report_data, dict) else {}
    buckets = {category: set() for category in ("unexpected_float", "planting", "clipping", "coplanar")}

    def add(category, *keys):
        # A numeric entity ID is definitive. A repeated label cannot identify a second entity.
        for key in keys:
            if key is not None and str(key).strip():
                buckets[category].add(str(key))
                break

    grounding = checks.get("grounding") or {}
    for row in grounding.get("full_float_candidates") or []:
        if isinstance(row, dict) and not row.get("expected", False):
            add("unexpected_float", row.get("entity_id"), row.get("key"), row.get("name"))
    for row in grounding.get("planting_candidates") or []:
        if isinstance(row, dict):
            add("planting", row.get("key"), row.get("entity_id"), row.get("name"))
    for category in ("clipping", "coplanar"):
        for row in (checks.get(category) or {}).get(category + "_candidates") or []:
            if isinstance(row, dict):
                for side in ("a", "b"):
                    value = row.get(side)
                    if isinstance(value, (list, tuple)):
                        add(category, *value)
                    else:
                        add(category, value)
    return buckets


def compute_prop_pivot_check(lo_xyz: tuple[float, float, float], hi_xyz: tuple[float, float, float]) -> dict:
    """Evaluate whether a single prop's bounding box is grounded near Z=0 and centered near XY=(0,0)."""
    cx = (lo_xyz[0] + hi_xyz[0]) * 0.5
    cy = (lo_xyz[1] + hi_xyz[1]) * 0.5
    sx = hi_xyz[0] - lo_xyz[0]
    sy = hi_xyz[1] - lo_xyz[1]
    xy_off = math.hypot(cx, cy)
    tol_xy = max(0.08, max(sx, sy) * 0.12)
    return {
        "bottom_z_m": round(lo_xyz[2], 3),
        "origin_offset_xy_m": round(xy_off, 3),
        "pivot_grounded": abs(lo_xyz[2]) <= 0.05,
        "pivot_centered_xy": xy_off <= tol_xy,
    }


def _make_diagnostic_material(name: str, rgb: tuple[float, float, float], emit: float = 0.0, alpha: float = 1.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = next((n for n in mat.node_tree.nodes if n.type=='BSDF_PRINCIPLED'),None)
    if bsdf:
        lin = (srgb_to_linear(rgb[0]), srgb_to_linear(rgb[1]), srgb_to_linear(rgb[2]), 1.0)
        bsdf.inputs["Base Color"].default_value = lin
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = 0.75
        if emit > 0.0 and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = lin
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emit
        if alpha < 0.999 and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
            if hasattr(mat, "surface_render_method"):
                mat.surface_render_method = "DITHERED"
    return mat


def _spawn_scale_mannequin(scene, base_x: float, base_y: float, base_z: float):
    """Create a temporary non-exported translucent 1.65m human-scale silhouette."""
    mat = _make_diagnostic_material("QAScaleMannequinMat", (0.20, 0.75, 0.95), emit=0.35, alpha=0.55)
    objs = []
    bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.20, depth=1.38, location=(base_x, base_y, base_z + 0.69))
    body = bpy.context.active_object
    body.name = "__QAScaleMannequin_Body"
    body.data.materials.append(mat)
    objs.append(body)

    bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=12, radius=0.135, location=(base_x, base_y, base_z + 1.515))
    head = bpy.context.active_object
    head.name = "__QAScaleMannequin_Head"
    head.data.materials.append(mat)
    objs.append(head)
    return objs


def load_custom_vistas(args) -> list[dict]:
    """Load custom vista cameras from --cameras or companion `<request>.vistas.json`."""
    cam_path = Path(args.cameras).resolve() if args.cameras else None
    if cam_path is None and args.request:
        cam_path = Path(str(args.request) + ".vistas.json").resolve()
    vistas = []
    if cam_path and (args.cameras or cam_path.exists()):
        try:
            data = json.loads(cam_path.read_bytes())
        except ValueError as exc:
            raise ValueError(f"{cam_path}: {exc}") from exc
        rows = data.get("vistas") if isinstance(data, dict) else data
        if not isinstance(rows, list):
            raise ValueError(f"{cam_path}: expected a list or an object containing a 'vistas' list")
        for i, row in enumerate(rows):
            try:
                vistas.append(_parse_vista(row, i))
            except ValueError as exc:
                raise ValueError(f"{cam_path}: vistas[{i}]: {exc}") from exc
    required = set(getattr(args, "require_vista", ()))
    counts = Counter(v["name"] for v in vistas)
    missing = required - counts.keys()
    if missing:
        raise ValueError(f"Missing required vista(s): {sorted(missing)}. Check {cam_path or '--cameras / --request'}.")
    duplicates = sorted(name for name in required if counts[name] > 1)
    if duplicates:
        raise ValueError(f"{cam_path}: duplicate required vista(s): {duplicates}")
    return vistas


def _parse_vista(row, index):
    if not isinstance(row, dict):
        raise ValueError("expected a camera object")
    name = row.get("name", f"vista_{index}")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("name must be a non-empty string")
    vista = {"name": name}
    for key in ("location", "target"):
        xyz = row.get(key)
        if not isinstance(xyz, list) or len(xyz) != 3 or not all(type(x) in (int, float) and math.isfinite(x) for x in xyz):
            raise ValueError(f"{name}: {key} must contain three finite coordinates")
        vista[key] = xyz
    if vista["location"] == vista["target"]:
        raise ValueError(f"{name}: location and target must differ")
    lens = row.get("lens", 35.0)
    if type(lens) not in (int, float) or not math.isfinite(lens) or lens <= 0:
        raise ValueError(f"{name}: lens must be finite and positive")
    vista["lens"] = lens
    return vista


def qa_overlay_coverage(report: dict) -> dict:
    checks = report["checks"]
    coverage = report.get("coverage") or {
        "complete": None, "missing": sorted({"grounding", "clipping", "coplanar"} - checks.keys()),
        "truncated": None,
    }
    return {
        **coverage,
        "total_candidate_counts": {
            key: checks[key].get("total_candidate_count")
            for key in ("grounding", "clipping", "coplanar") if key in checks
        },
    }
