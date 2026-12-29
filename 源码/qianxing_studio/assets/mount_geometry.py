"""从作者原作反重力工作副本抽取，2026-12-28。保留算法，入口由工坊提供。"""
from __future__ import annotations
from typing import Any
import math
import numpy as np

class PlacementError(ValueError):pass

# 反重力 ag_studio/placement.py · SHA256 bb8521ee103e67777860450509d5f56df2cfaf4afb01ba575e1c1d8dce067b79

def rot_z_matrix(yaw_rad: float) -> np.ndarray:
    c, s = math.cos(yaw_rad), math.sin(yaw_rad)
    return np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)


def pin_hanging_origin(
    tip_local: tuple[float, float, float],
    anchor_world: tuple[float, float, float],
    scale: tuple[float, float, float] | float = (1.0, 1.0, 1.0),
    yaw_rad: float = 0.0,
    sink_m: float = 0.0,
) -> tuple[float, float, float]:
    """Place object origin so its eccentric hanging tip lands exactly on `anchor_world`.

    Generalized from `stage4_native/contact.py:pin_hanging` to accept any measured tip
    vector and optional embed `sink_m` into beam underside.
    """
    if isinstance(scale, (int, float)):
        scale = (float(scale),) * 3
    if any(s <= 0 or not math.isfinite(s) for s in scale):
        raise PlacementError("挂灯缩放必须为正且有限")
    u, v, w = (tip_local[i] * scale[i] for i in range(3))
    c, s = math.cos(yaw_rad), math.sin(yaw_rad)
    ax, ay, az = anchor_world
    return (
        round(ax - (c * u - s * v), 7),
        round(ay - (s * u + c * v), 7),
        round(az - w + sink_m, 7),
    )


def compute_sloped_beam_embed(
    hit_normal: tuple[float, float, float],
    *,
    top_spread_xy_m: tuple[float, float] = (0.0, 0.0),
    scale: tuple[float, float, float] | float = (1.0, 1.0, 1.0),
    yaw_rad: float = 0.0,
    beam_thickness_m: float | None = None,
    extra_sink_m: float = 0.0,
    top_clearance_margin_m: float = 0.005,
) -> dict[str, Any]:
    """Compute vertical embed (+Z) for a gravity-vertical hanging lamp under a sloped beam.

    Keeps the lamp hanging strictly vertical (rx=ry=0) while lifting its top rope/canopy
    just enough along +Z so its uphill edge touches the sloped underside with zero air gap,
    and verifies the downhill edge never pierces through the beam's top surface.
    """
    if isinstance(scale, (int, float)):
        scale = (float(scale),) * 3
    n = np.asarray(hit_normal, dtype=np.float64)
    n_len = float(np.linalg.norm(n))
    if n_len < 1e-8:
        n = np.array([0.0, 0.0, -1.0], dtype=np.float64)
    else:
        n = n / n_len
    # Ensure normal points downward from beam underside (n_z < 0)
    if n[2] > 0.0:
        n = -n

    cos_t = max(1e-4, min(1.0, abs(float(n[2]))))
    sin_t = math.hypot(float(n[0]), float(n[1]))
    slope_deg = math.degrees(math.acos(cos_t))
    tan_t = sin_t / cos_t

    hx = 0.5 * float(top_spread_xy_m[0]) * float(scale[0])
    hy = 0.5 * float(top_spread_xy_m[1]) * float(scale[1])
    if sin_t > 1e-6 and (hx > 0.0 or hy > 0.0):
        ux, uy = float(n[0]) / sin_t, float(n[1]) / sin_t
        c, s = math.cos(yaw_rad), math.sin(yaw_rad)
        # Project horizontal slope direction into lamp local XY
        ulx = c * ux + s * uy
        uly = -s * ux + c * uy
        r_slope = math.hypot(hx * ulx, hy * uly)
    else:
        r_slope = 0.0

    required_embed_z = r_slope * tan_t
    desired_sink_z = required_embed_z + float(extra_sink_m)
    clamped = False
    warnings: list[str] = []

    if beam_thickness_m is not None:
        max_allowed_perp = max(0.0, float(beam_thickness_m) - float(top_clearance_margin_m))
        max_allowed_sink_z = max(0.0, (max_allowed_perp - r_slope * sin_t) / cos_t)
        if desired_sink_z > max_allowed_sink_z + 1e-9:
            desired_sink_z = max_allowed_sink_z
            clamped = True
            warnings.append(
                f"斜梁厚度 {beam_thickness_m*1000:.1f}mm 不足以完全贴平顶盖，已限位嵌入避免穿出梁顶面"
            )

    center_perp_embed = desired_sink_z * cos_t
    max_perp_embed = desired_sink_z * cos_t + r_slope * sin_t
    uphill_air_gap = max(0.0, r_slope * sin_t - desired_sink_z * cos_t)
    pierces_top = bool(beam_thickness_m is not None and max_perp_embed > float(beam_thickness_m) - 1e-6)
    beam_top_clearance = (float(beam_thickness_m) - max_perp_embed) if beam_thickness_m is not None else None

    return {
        "slope_deg": round(slope_deg, 4),
        "r_slope_m": round(r_slope, 6),
        "auto_embed_z_m": round(required_embed_z, 7),
        "effective_sink_m": round(desired_sink_z, 7),
        "center_perp_embed_m": round(center_perp_embed, 6),
        "max_perp_embed_m": round(max_perp_embed, 6),
        "uphill_air_gap_m": round(uphill_air_gap, 6),
        "beam_thickness_m": round(float(beam_thickness_m), 6) if beam_thickness_m is not None else None,
        "beam_top_clearance_m": round(beam_top_clearance, 6) if beam_top_clearance is not None else None,
        "pierces_beam_top": pierces_top,
        "clamped_for_beam_top": clamped,
        "warnings": warnings,
    }

# 反重力 ag_studio/measure.py · SHA256 5a72bd8850460a40b99c8dea28ba39d1feeec5a4963c7233c2ab9c0d20febbd8

def unique_vertices(verts: np.ndarray, quant_m: float = 1e-5) -> np.ndarray:
    """Deduplicate seam/UV-split vertices within quant_m (default 0.01 mm)."""
    if len(verts) == 0:
        return verts
    q = np.round(verts / quant_m).astype(np.int64)
    _, idx = np.unique(q, axis=0, return_index=True)
    return verts[np.sort(idx)]


def extract_hanging_tip(verts: np.ndarray, top_band_m: float = 0.002) -> dict[str, Any]:
    """Compute exact hanging-rope/hook top anchor from independent top vertices."""
    uverts = unique_vertices(verts, quant_m=1e-5)
    z_max = float(uverts[:, 2].max())
    top_pts = uverts[uverts[:, 2] >= z_max - top_band_m]
    tip = np.array([float(top_pts[:, 0].mean()), float(top_pts[:, 1].mean()), z_max], dtype=float)
    ecc_xy = float(math.hypot(tip[0], tip[1]))
    spread_xy = [
        round(float(top_pts[:, 0].max() - top_pts[:, 0].min()), 6),
        round(float(top_pts[:, 1].max() - top_pts[:, 1].min()), 6),
    ]
    return {
        "local_xyz": [round(float(v), 7) for v in tip],
        "eccentric_xy_m": round(ecc_xy, 6),
        "top_vertex_count": int(len(top_pts)),
        "top_spread_xy_m": spread_xy,
        "band_m": top_band_m,
    }


def extract_foot_contacts(
    verts: np.ndarray,
    foot_band_m: float = 0.025,
    cluster_radius_m: float = 0.14,
) -> dict[str, Any]:
    """Cluster independent bottom-band vertices into discrete foot contacts.

    Essential for multi-legged furniture (4-leg tables, 6-leg benches) so every
    foot is measured individually on flat or sloped floors instead of trusting AABB.
    """
    uverts = unique_vertices(verts, quant_m=1e-4)
    z_min = float(uverts[:, 2].min())
    low_pts = uverts[uverts[:, 2] <= z_min + foot_band_m]

    # Greedy connected-component clustering in XY
    n = len(low_pts)
    visited = np.zeros(n, dtype=bool)
    clusters: list[dict[str, Any]] = []
    for i in range(n):
        if visited[i]:
            continue
        queue = [i]
        visited[i] = True
        members = []
        while queue:
            cur = queue.pop()
            members.append(cur)
            dxy = np.hypot(low_pts[:, 0] - low_pts[cur, 0], low_pts[:, 1] - low_pts[cur, 1])
            nbrs = np.where((~visited) & (dxy <= cluster_radius_m))[0]
            for nb in nbrs.tolist():
                visited[nb] = True
                queue.append(nb)
        pts = low_pts[members]
        cz = float(pts[:, 2].min())
        lowest = pts[pts[:, 2] <= cz + 0.002]
        cx = float(lowest[:, 0].mean())
        cy = float(lowest[:, 1].mean())
        clusters.append({
            "local_xyz": [round(cx, 6), round(cy, 6), round(cz, 6)],
            "z_offset_from_min_m": round(cz - z_min, 6),
            "radius_xy_m": round(float(max(np.hypot(pts[:, 0] - cx, pts[:, 1] - cy).max(), 0.0)), 5),
            "vertex_count": int(len(pts)),
        })

    # Sort deterministically by (x, y)
    clusters.sort(key=lambda c: (round(c["local_xyz"][0], 2), round(c["local_xyz"][1], 2)))
    base_span_xy = [
        round(float(low_pts[:, 0].max() - low_pts[:, 0].min()), 5),
        round(float(low_pts[:, 1].max() - low_pts[:, 1].min()), 5),
    ]
    z_spread = round(max(c["z_offset_from_min_m"] for c in clusters), 6) if clusters else 0.0
    contact_type = "multi_foot" if len(clusters) >= 2 else "single_base"
    return {
        "contact_type": contact_type,
        "foot_count": len(clusters),
        "lowest_z_local_m": round(z_min, 6),
        "foot_z_spread_m": z_spread,
        "base_span_xy_m": base_span_xy,
        "feet": clusters,
    }


def raycast_surface_bpy(
    bvh,
    tri_owners: list[tuple[str, str]],
    origin_xyz: tuple[float, float, float],
    direction_xyz: tuple[float, float, float],
    max_dist: float = 50.0,
) -> dict[str, Any] | None:
    """Cast a ray against a built BVH and return world hit point, normal, distance, and owner."""
    from mathutils import Vector

    if bvh is None:
        return None
    orig = Vector(origin_xyz)
    d = Vector(direction_xyz).normalized()
    loc, normal, idx, dist = bvh.ray_cast(orig, d, max_dist)
    if loc is None or idx is None:
        return None
    part_id, obj_name = tri_owners[idx]
    return {
        "hit_point": [round(float(v), 6) for v in loc],
        "hit_normal": [round(float(v), 6) for v in normal.normalized()],
        "distance_m": round(float(dist), 6),
        "hit_part_id": part_id,
        "hit_object": obj_name,
        "game_physics_verified": False,
    }


def _align_up_to_normal_local(normal_xyz: tuple[float, float, float], yaw_rad: float = 0.0) -> tuple[float, float, float]:
    """Compute XYZ Euler angles aligning local +Z to a surface normal while preserving yaw."""
    n = np.asarray(normal_xyz, dtype=np.float64)
    n_len = float(np.linalg.norm(n))
    if n_len < 1e-8:
        return (0.0, 0.0, yaw_rad)
    z_axis = n / n_len
    ref_x = np.array([math.cos(yaw_rad), math.sin(yaw_rad), 0.0], dtype=np.float64)
    y_axis = np.cross(z_axis, ref_x)
    if float(np.linalg.norm(y_axis)) < 1e-6:
        ref_x = np.array([0.0, 1.0, 0.0], dtype=np.float64)
        y_axis = np.cross(z_axis, ref_x)
    y_axis /= float(np.linalg.norm(y_axis))
    x_axis = np.cross(y_axis, z_axis)
    x_axis /= float(np.linalg.norm(x_axis))
    rot = np.column_stack([x_axis, y_axis, z_axis])
    sy = max(-1.0, min(1.0, -float(rot[2, 0])))
    ry = math.asin(sy)
    if abs(abs(sy) - 1.0) > 1e-6:
        rx = math.atan2(float(rot[2, 1]), float(rot[2, 2]))
        rz = math.atan2(float(rot[1, 0]), float(rot[0, 0]))
    else:
        rx = math.atan2(-float(rot[1, 2]), float(rot[1, 1]))
        rz = 0.0
    return (rx, ry, rz)


def probe_feet_on_bvh_bpy(
    feet_local: list[dict[str, Any]],
    origin: tuple[float, float, float],
    rotation_xyz_rad: tuple[float, float, float],
    scale: tuple[float, float, float],
    bvh,
    tri_owners: list[tuple[str, str]],
    ray_height: float = 1.2,
    max_dist: float = 3.0,
) -> list[dict[str, Any]]:
    """Route B: cast an independent downward world-space BVH ray above every foot contact.

    Supports curved terrain, steps, and discontinuous/uneven floors where a single-plane
    normal approximation hides overhanging or floating feet.
    """
    from mathutils import Euler, Matrix, Vector

    mat = (
        Matrix.Translation(Vector(origin))
        @ Euler(rotation_xyz_rad, "XYZ").to_matrix().to_4x4()
        @ Matrix.Diagonal((float(scale[0]), float(scale[1]), float(scale[2]), 1.0))
    )
    results: list[dict[str, Any]] = []
    for idx, f in enumerate(feet_local):
        wp = mat @ Vector(f["local_xyz"])
        ray_origin = (float(wp.x), float(wp.y), float(wp.z) + float(ray_height))
        hit = raycast_surface_bpy(bvh, tri_owners, ray_origin, (0.0, 0.0, -1.0), max_dist=float(max_dist))
        if hit is None:
            results.append({
                "foot_index": idx,
                "world_xyz": [round(float(wp.x), 6), round(float(wp.y), 6), round(float(wp.z), 6)],
                "hit": False,
                "surface_xyz": None,
                "surface_normal": None,
                "hit_part_id": None,
                "hit_object": None,
                "vertical_gap_m": None,
                "signed_gap_m": None,
            })
            continue
        hp = Vector(hit["hit_point"])
        hn = Vector(hit["hit_normal"]).normalized()
        vgap = float(wp.z - hp.z)
        ngap = float((wp - hp).dot(hn))
        results.append({
            "foot_index": idx,
            "world_xyz": [round(float(wp.x), 6), round(float(wp.y), 6), round(float(wp.z), 6)],
            "hit": True,
            "surface_xyz": hit["hit_point"],
            "surface_normal": hit["hit_normal"],
            "hit_part_id": hit["hit_part_id"],
            "hit_object": hit["hit_object"],
            "vertical_gap_m": round(vgap, 6),
            "signed_gap_m": round(ngap, 6),
        })
    return results


def seat_furniture_on_bvh_bpy(
    measurement: dict[str, Any],
    anchor_world: tuple[float, float, float],
    bvh,
    tri_owners: list[tuple[str, str]],
    *,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    yaw_rad: float = 0.0,
    slope_mode: str = "upright",
    ray_height: float = 1.2,
    max_dist: float = 3.0,
    floating_tol_m: float = 0.015,
) -> dict[str, Any]:
    """Route B seating: seat multi-legged furniture using per-foot BVH rays.

    Works on stepped ledges, curved terrain, and under canopies (when BVH is built with
    `exclude_roles={"canopy"}`, rays pass through tree foliage to the true ground).
    """
    if slope_mode not in ("upright", "align_slope", "upright_embed_all"):
        raise ValueError(f"Unsupported slope_mode: {slope_mode}")

    feet = measurement.get("mount_points", {}).get("floor_contacts", {}).get("feet") or []
    if not feet:
        lo = measurement.get("bounds_min", [0.0, 0.0, 0.0])
        feet = [{"local_xyz": [0.0, 0.0, float(lo[2])]}]

    rot: tuple[float, float, float] = (0.0, 0.0, float(yaw_rad))
    init_probe = probe_feet_on_bvh_bpy(
        feet, anchor_world, rot, scale, bvh, tri_owners, ray_height=ray_height, max_dist=max_dist
    )
    init_hits = [p for p in init_probe if p["hit"]]
    if not init_hits:
        return {
            "route": "bvh_per_foot_raycast",
            "origin": [round(float(v), 7) for v in anchor_world],
            "rotation_xyz_rad": [round(float(v), 7) for v in rot],
            "scale": [round(float(v), 7) for v in scale],
            "slope_mode": slope_mode,
            "slope_deg": 0.0,
            "foot_contacts": init_probe,
            "all_feet_hit": False,
            "hit_foot_count": 0,
            "missed_foot_count": len(init_probe),
            "max_gap_m": None,
            "min_gap_m": None,
            "surface_z_span_m": 0.0,
            "one_foot_floating": True,
            "floating_foot_count": len(init_probe),
            "embedded_foot_count": 0,
            "hit_objects": [],
            "warnings": ["所有脚下方的 BVH 射线均未命中表面"],
        }

    # Estimate effective surface normal from hit points (for align_slope & reporting)
    pts = np.array([p["surface_xyz"] for p in init_hits], dtype=np.float64)
    if len(pts) >= 3:
        centered = pts - pts.mean(axis=0)
        _, svals, vh = np.linalg.svd(centered)
        if svals[1] > 1e-4:
            fit_n = vh[-1]
            if fit_n[2] < 0.0:
                fit_n = -fit_n
        else:
            fit_n = np.mean([p["surface_normal"] for p in init_hits], axis=0)
    else:
        fit_n = np.mean([p["surface_normal"] for p in init_hits], axis=0)
    fit_n = fit_n / max(float(np.linalg.norm(fit_n)), 1e-12)
    if fit_n[2] < 0.0:
        fit_n = -fit_n
    slope_deg = math.degrees(math.acos(max(-1.0, min(1.0, float(fit_n[2])))))

    if slope_mode == "align_slope":
        rot = _align_up_to_normal_local((float(fit_n[0]), float(fit_n[1]), float(fit_n[2])), float(yaw_rad))
        probe_after_rot = probe_feet_on_bvh_bpy(
            feet, anchor_world, rot, scale, bvh, tri_owners, ray_height=ray_height, max_dist=max_dist
        )
        rot_hits = [p for p in probe_after_rot if p["hit"]] or init_hits
        shift_z = -min(float(p["vertical_gap_m"]) for p in rot_hits)
    elif slope_mode == "upright_embed_all":
        shift_z = -max(float(p["vertical_gap_m"]) for p in init_hits)
    else:
        # Upright: rest the highest-supported foot flush (min vertical_gap == 0)
        shift_z = -min(float(p["vertical_gap_m"]) for p in init_hits)

    origin = (float(anchor_world[0]), float(anchor_world[1]), float(anchor_world[2]) + shift_z)
    # Re-probe at final origin with ray starting above any hit surface
    reprobe_ray_h = max(float(ray_height), abs(shift_z) + 0.5)
    reprobe_max_d = max(float(max_dist), reprobe_ray_h + abs(shift_z) + 1.5)
    final_feet = probe_feet_on_bvh_bpy(
        feet, origin, rot, scale, bvh, tri_owners, ray_height=reprobe_ray_h, max_dist=reprobe_max_d
    )

    hit_feet = [f for f in final_feet if f["hit"]]
    missed_feet = [f for f in final_feet if not f["hit"]]
    v_gaps = [float(f["vertical_gap_m"]) for f in hit_feet]
    max_gap = max(v_gaps) if v_gaps else 0.0
    min_gap = min(v_gaps) if v_gaps else 0.0
    surf_zs = [float(f["surface_xyz"][2]) for f in hit_feet]
    surf_span = (max(surf_zs) - min(surf_zs)) if surf_zs else 0.0

    floating = [f for f in hit_feet if float(f["vertical_gap_m"]) > floating_tol_m]
    embedded = [f for f in hit_feet if float(f["vertical_gap_m"]) < -floating_tol_m]
    hit_objects = sorted({str(f["hit_object"]) for f in hit_feet if f["hit_object"]})

    warnings: list[str] = []
    if missed_feet:
        warnings.append(f"{len(missed_feet)} 只脚下方无承托面（完全悬空）")
    if floating:
        warnings.append(
            f"{len(floating)} 只脚悬空（最大悬空 {max_gap * 1000.0:.1f}mm，表面高差 {surf_span * 1000.0:.1f}mm）"
        )
    if embedded:
        warnings.append(f"{len(embedded)} 只脚埋入承托面（最大埋深 {-min_gap * 1000.0:.1f}mm）")

    return {
        "route": "bvh_per_foot_raycast",
        "origin": [round(float(v), 7) for v in origin],
        "rotation_xyz_rad": [round(float(v), 7) for v in rot],
        "scale": [round(float(v), 7) for v in scale],
        "slope_mode": slope_mode,
        "slope_deg": round(slope_deg, 3),
        "foot_contacts": final_feet,
        "all_feet_hit": len(missed_feet) == 0,
        "hit_foot_count": len(hit_feet),
        "missed_foot_count": len(missed_feet),
        "max_gap_m": round(max_gap, 6),
        "min_gap_m": round(min_gap, 6),
        "surface_z_span_m": round(surf_span, 6),
        "one_foot_floating": (len(floating) > 0) or (len(missed_feet) > 0),
        "floating_foot_count": len(floating) + len(missed_feet),
        "embedded_foot_count": len(embedded),
        "hit_objects": hit_objects,
        "warnings": warnings,
    }
