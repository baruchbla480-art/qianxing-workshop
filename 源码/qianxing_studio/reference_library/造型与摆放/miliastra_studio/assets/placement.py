"""Multi-foot slope seating, sloped-beam hanging contact band & edge-cut check, Tumblify-style static drop trial, and purpose-preserving swap.

Provenance & License:
- Foot-to-plane evaluation & sloped beam embed math integrated from local AG ag_studio/placement.py and harbor.
- Static drop settling principle adapted from Tumblify snap.py / emitter.py (GPL-3.0, commit cc37f2d3c; zero Windows DLLs).
"""
from __future__ import annotations

import copy
import math
from typing import Any

import numpy as np

from ..protocol.math3d import blender_euler_to_matrix, blender_matrix_to_euler


def _plane_z_at(xy: tuple[float, float], origin: np.ndarray, normal: np.ndarray) -> float:
    if abs(float(normal[2])) < 1e-6:
        raise ValueError("Support surface normal is vertical (cannot project Z)")
    dx, dy = xy[0] - origin[0], xy[1] - origin[1]
    return float(origin[2] - (normal[0] * dx + normal[1] * dy) / normal[2])


def seat_multi_foot_on_surface(
    foot_contacts_local: list[tuple[float, float, float]],
    target_xy: tuple[float, float],
    surface_origin: tuple[float, float, float],
    surface_normal: tuple[float, float, float],
    *,
    yaw_rad: float = 0.0,
    slope_mode: str = "upright_embed_all",  # upright | align_slope | upright_embed_all
    floating_tol_m: float = 0.015,
) -> dict[str, Any]:
    """Seat a multi-foot asset (table/chair/building) onto a sloped surface, reporting every foot's gap/embed error."""
    if not foot_contacts_local:
        raise ValueError("foot_contacts_local must be non-empty")
    orig = np.asarray(surface_origin, dtype=np.float64)
    norm = np.asarray(surface_normal, dtype=np.float64)
    norm /= max(1e-12, float(np.linalg.norm(norm)))
    if norm[2] <= 0.1:
        raise ValueError(f"Surface normal {norm.tolist()} is not an upward-facing support (nz <= 0.1)")

    if slope_mode == "align_slope":
        z_ax = norm
        fwd = np.array([math.cos(yaw_rad), math.sin(yaw_rad), 0.0], dtype=np.float64)
        fwd -= np.dot(fwd, z_ax) * z_ax
        fwd /= max(1e-12, float(np.linalg.norm(fwd)))
        y_ax = np.cross(z_ax, fwd)
        rot_mat = np.column_stack([fwd, y_ax, z_ax])
    else:
        rot_mat = blender_euler_to_matrix((0.0, 0.0, yaw_rad))

    feet = np.asarray(foot_contacts_local, dtype=np.float64)
    rot_feet = (rot_mat @ feet.T).T

    # Solve base_z so feet touch surface without floating
    required_zs = []
    for rf in rot_feet:
        wx, wy = target_xy[0] + rf[0], target_xy[1] + rf[1]
        surf_z = _plane_z_at((wx, wy), orig, norm)
        required_zs.append(surf_z - rf[2])

    if slope_mode == "upright":
        base_z = float(np.mean(required_zs))
    else:
        # Embed slightly on uphill side so NO downhill foot floats above slope!
        base_z = float(min(required_zs))

    per_foot_errors: list[dict[str, float]] = []
    max_float = 0.0
    max_embed = 0.0
    for idx, rf in enumerate(rot_feet):
        wx, wy, wz = target_xy[0] + rf[0], target_xy[1] + rf[1], base_z + rf[2]
        surf_z = _plane_z_at((wx, wy), orig, norm)
        delta = wz - surf_z  # >0 floating, <0 embedded
        max_float = max(max_float, max(0.0, delta))
        max_embed = max(max_embed, max(0.0, -delta))
        per_foot_errors.append({"foot_index": idx, "delta_z_m": round(delta, 5)})

    return {
        "ok": max_float <= floating_tol_m,
        "location": [round(float(target_xy[0]), 5), round(float(target_xy[1]), 5), round(base_z, 5)],
        "rotation_euler": [round(float(a), 5) for a in blender_matrix_to_euler(rot_mat)],
        "slope_mode": slope_mode,
        "max_float_m": round(max_float, 5),
        "max_embed_m": round(max_embed, 5),
        "per_foot": per_foot_errors,
    }


def hang_under_sloped_beam(
    top_socket_local: tuple[float, float, float],
    mount_radius_m: float,
    beam_hit_point: tuple[float, float, float],
    beam_underside_normal: tuple[float, float, float],
    beam_thickness_m: float,
    *,
    yaw_rad: float = 0.0,
    extra_sink_m: float = 0.005,
) -> dict[str, Any]:
    """Hang an upright fixture (e.g. lantern) beneath a sloped beam/eave with contact-band embed & beam-piercing rejection."""
    n = np.asarray(beam_underside_normal, dtype=np.float64)
    n /= max(1e-12, float(np.linalg.norm(n)))
    if n[2] >= -0.05:
        return {
            "ok": False,
            "rejected": True,
            "reason": f"命中面法线 nz={n[2]:.3f} 不朝下，拒绝反向/顶面斜挂",
        }
    slope_tan = math.hypot(n[0], n[1]) / max(1e-6, abs(float(n[2])))
    required_sink = float(mount_radius_m) * slope_tan + float(extra_sink_m)
    if required_sink >= beam_thickness_m * 0.85:
        return {
            "ok": False,
            "rejected": True,
            "required_sink_m": round(required_sink, 4),
            "reason": f"斜挂所需埋深 {required_sink:.3f}m 接近/穿透梁厚 {beam_thickness_m:.3f}m，拒绝穿梁切边",
        }

    rot = blender_euler_to_matrix((0.0, 0.0, yaw_rad))
    tip_rot = rot @ np.asarray(top_socket_local, dtype=np.float64)
    # Raise object by required_sink so entire contact band embeds cleanly under sloped underside
    anchor = np.asarray(beam_hit_point, dtype=np.float64) + np.array([0.0, 0.0, required_sink])
    origin = anchor - tip_rot
    return {
        "ok": True,
        "rejected": False,
        "location": [round(float(v), 5) for v in origin],
        "rotation_euler": [0.0, 0.0, float(yaw_rad)],
        "contact_band_sink_m": round(required_sink, 5),
        "beam_clearance_remaining_m": round(beam_thickness_m - required_sink, 5),
    }


def static_drop_trial(
    items: list[dict[str, Any]],
    support_z_fn: Any,
    *,
    commit: bool = False,
    min_gap: float = 0.02,
) -> dict[str, Any]:
    """Tumblify-inspired deterministic static drop trial on a copy (supports clean cancel with zero mutation)."""
    before = copy.deepcopy(items)
    settled = copy.deepcopy(items)

    # Drop each item vertically onto support_z_fn(x, y) and resolve XY overlaps greedily
    placed_boxes: list[tuple[float, float, float, float, float]] = []
    for item in settled:
        loc = list(item.get("location", [0.0, 0.0, 0.0]))
        sz = list(item.get("size", [0.4, 0.4, 0.4]))
        hx, hy, hz = sz[0] * 0.5, sz[1] * 0.5, sz[2] * 0.5
        ground_z = float(support_z_fn(loc[0], loc[1]))
        # Check if landing on top of an already-dropped item
        z_support = ground_z
        for px, py, phx, phy, ptop in placed_boxes:
            if abs(loc[0] - px) < (hx + phx - min_gap) and abs(loc[1] - py) < (hy + phy - min_gap):
                z_support = max(z_support, ptop)
        loc[2] = z_support + hz
        item["location"] = [round(v, 5) for v in loc]
        placed_boxes.append((loc[0], loc[1], hx, hy, z_support + sz[2]))

    if commit:
        items[:] = settled
    return {
        "committed": commit,
        "count": len(settled),
        "preview_items": settled if commit else settled,
        "original_unchanged": (items == before) if not commit else False,
    }


def swap_asset_in_place(
    part_dict: dict[str, Any],
    *,
    new_template_id: int,
    new_name: str,
    old_foot_offset_z: float,
    new_foot_offset_z: float,
    keep_custom_color: bool = True,
) -> dict[str, Any]:
    """Replace an asset in-place while keeping its foot on the exact same floor elevation, plus locks & history."""
    updated = copy.deepcopy(part_dict)
    hist = list(updated.get("source_meta", {}).get("replace_history", []))
    hist.append({"prev_template_id": updated.get("prefab_id"), "prev_name": updated.get("name")})
    updated.setdefault("source_meta", {})["replace_history"] = hist
    updated["prefab_id"] = int(new_template_id)
    updated["name"] = new_name
    dz = float(new_foot_offset_z) - float(old_foot_offset_z)
    updated["location"][2] = round(float(updated["location"][2]) + dz, 5)
    if not keep_custom_color and not updated.get("locks", {}).get("appearance", False):
        updated["appearance"] = {}
    return updated
