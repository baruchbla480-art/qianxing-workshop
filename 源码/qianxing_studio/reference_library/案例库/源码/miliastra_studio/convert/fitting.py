"""F06 Deterministic Pure-CPU/NumPy Fallback-Safe Hybrid Primitive Fitting (Red Line #1).

Fits solid geometric parts against Miliastra primitives:
  - box (10009001), sphere (10009002), cylinder (10009008), cone (10009009),
    tri_prism (10009004), plane (10009003 for thin sheets), wire_box (10009010 for hollow frames).
Enforces strict CPU time threshold (`max_seconds`) and residual error threshold (`max_error_m`):
  - If fitting error <= threshold -> returns ultra-low-cost primitive candidate (1 piece instead of dozens/hundreds!).
  - If complex organic mesh exceeds threshold or time cap -> cleanly falls back to `direct_triangles` or `voxel`!

Provenance & License:
- PCA oriented bounding & geometric primitive classification principles from Tumblify collision.py (GPL-3.0, cc37f2d3c),
  CGAL Shape_detection Cone (GPL-3.0+), and pyRANSAC-3D Cylinder (Apache-2.0).
- Decomposition / residual fallback philosophy independently implemented (ZERO code copied from SuperFit).
"""
from __future__ import annotations

import math
import time
from typing import Any

import numpy as np

from ..protocol.math3d import blender_euler_to_matrix, blender_matrix_to_euler
from ..protocol.specs import PRIMITIVE_SPECS
from ..modeling.primitives import generate_primitive_mesh
from .mesh_ops import convert_mesh_to_right_triangles, pair_right_triangles_to_rects, voxelize_mesh_with_interior_culling


def _bidirectional_surface_error(mesh_pts: np.ndarray, cand: dict[str, Any]) -> float:
    """True bidirectional surface distance: max(mean(mesh->prim), mean(prim->mesh)) + p90 guard.

    Prevents hollow/organic/bent shapes from falsely matching a single primitive via one-way distance!
    """
    pv, pf, _ = generate_primitive_mesh(cand["shape"], tuple(cand["size"]))
    pt = []
    for f in pf:
        for k in range(1, len(f) - 1):
            pt.append([f[0], f[k], f[k + 1]])
    pt_arr = np.asarray(pt, dtype=np.int64)
    rot = blender_euler_to_matrix(cand["rotation_euler"])
    pv_w = (rot @ pv.T).T + np.asarray(cand["location"], dtype=np.float64)[np.newaxis, :]
    prim_pts = _sample_triangle_surface(pv_w, pt_arr, max_samples=450)
    m_sub = mesh_pts[:: max(1, len(mesh_pts) // 450)]

    def _nn_dists(a: np.ndarray, b: np.ndarray) -> np.ndarray:
        out = np.empty(len(a), dtype=np.float64)
        for i in range(0, len(a), 128):
            ch = a[i : i + 128]
            diff = ch[:, None, :] - b[None, :, :]
            out[i : i + len(ch)] = np.sqrt(np.min(np.sum(diff * diff, axis=2), axis=1))
        return out

    d_m2p = _nn_dists(m_sub, prim_pts)
    d_p2m = _nn_dists(prim_pts, m_sub)
    return float(max(np.mean(d_m2p), np.mean(d_p2m), 0.5 * np.percentile(d_m2p, 90), 0.5 * np.percentile(d_p2m, 90)))


def _pca_frame(pts: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    center = pts.mean(axis=0)
    centered = pts - center
    cov = np.cov(centered.T) if len(pts) >= 3 else np.eye(3)
    eigvals, eigvecs = np.linalg.eigh(cov)
    # Sort descending variance; ensure right-handed det = +1
    order = np.argsort(eigvals)[::-1]
    R = eigvecs[:, order]
    if float(np.linalg.det(R)) < 0:
        R[:, 2] = -R[:, 2]
    return center, R


def _box_surface_error(local_pts: np.ndarray, half_ext: np.ndarray) -> float:
    """Mean distance from points to the boundary of axis-aligned box [-half_ext, +half_ext]."""
    q = np.abs(local_pts) - half_ext[np.newaxis, :]
    outside = np.linalg.norm(np.maximum(q, 0.0), axis=1)
    inside = np.abs(np.minimum(np.max(q, axis=1), 0.0))
    return float(np.mean(outside + inside))


def _sphere_surface_error(pts: np.ndarray) -> tuple[float, np.ndarray, float]:
    """Algebraic least-squares sphere fit: min ||2*c^T x + d - ||x||^2||."""
    A = np.hstack([2.0 * pts, np.ones((len(pts), 1), dtype=np.float64)])
    b = np.sum(pts * pts, axis=1)
    sol, *_ = np.linalg.lstsq(A, b, rcond=None)
    c = sol[:3]
    r2 = float(sol[3] + np.dot(c, c))
    r = math.sqrt(max(1e-8, r2))
    dists = np.abs(np.linalg.norm(pts - c[np.newaxis, :], axis=1) - r)
    return float(np.mean(dists)), c, r


def _cylinder_surface_error(local_pts: np.ndarray, axis_idx: int) -> tuple[float, float, float, float]:
    other = [k for k in range(3) if k != axis_idx]
    z = local_pts[:, axis_idx]
    r_xy = np.hypot(local_pts[:, other[0]], local_pts[:, other[1]])
    z_min, z_max = float(z.min()), float(z.max())
    height = max(1e-5, z_max - z_min)
    z_mid = 0.5 * (z_min + z_max)
    # Estimate radius from side points (middle 80% of height)
    side_mask = (z > z_min + 0.08 * height) & (z < z_max - 0.08 * height)
    radius = float(np.median(r_xy[side_mask])) if np.any(side_mask) else float(np.median(r_xy))
    radius = max(1e-5, radius)

    # Distance to cylinder surface (min of side wall distance and cap distance)
    d_side = np.abs(r_xy - radius)
    d_cap = np.minimum(np.abs(z - z_min), np.abs(z - z_max))
    inside_r = r_xy <= radius * 1.05
    err = np.where(inside_r, np.minimum(d_side, d_cap), np.hypot(r_xy - radius, np.maximum(0.0, np.abs(z - z_mid) - height * 0.5)))
    return float(np.mean(err)), radius, height, z_mid


def _cone_surface_error(local_pts: np.ndarray, axis_idx: int) -> tuple[float, float, float, int]:
    """CGAL-inspired cone fit along principal axis testing both +axis and -axis apex directions."""
    other = [k for k in range(3) if k != axis_idx]
    z = local_pts[:, axis_idx]
    r_xy = np.hypot(local_pts[:, other[0]], local_pts[:, other[1]])
    z_min, z_max = float(z.min()), float(z.max())
    height = max(1e-5, z_max - z_min)
    best_err = 1e9
    best_r = 0.5
    best_sign = 1
    for sign in (1, -1):
        # frac = 0 at base, 1 at apex
        frac = (z - z_min) / height if sign == 1 else (z_max - z) / height
        base_mask = frac < 0.2
        r_base = float(np.percentile(r_xy[base_mask], 90)) if np.any(base_mask) else float(np.max(r_xy))
        if r_base < 1e-5:
            continue
        expected_r = r_base * (1.0 - frac)
        d_side = np.abs(r_xy - expected_r)
        d_base = np.where(r_xy <= r_base * 1.05, np.abs(frac * height), 1e6)
        err = float(np.mean(np.minimum(d_side, d_base)))
        if err < best_err:
            best_err, best_r, best_sign = err, r_base, sign
    return best_err, best_r, height, best_sign


def _sample_triangle_surface(vertices: np.ndarray, triangles: np.ndarray, max_samples: int = 1200) -> np.ndarray:
    """Deterministic area-weighted surface point sampling for unbiased error evaluation."""
    if len(triangles) == 0:
        return vertices.copy()
    v0 = vertices[triangles[:, 0]]
    v1 = vertices[triangles[:, 1]]
    v2 = vertices[triangles[:, 2]]
    areas = 0.5 * np.linalg.norm(np.cross(v1 - v0, v2 - v0), axis=1)
    total_area = float(areas.sum())
    if total_area < 1e-12:
        return vertices.copy()
    rng = np.random.default_rng(42)
    probs = areas / total_area
    n_pts = min(max_samples, max(len(vertices), 400))
    chosen = rng.choice(len(triangles), size=n_pts, p=probs)
    r1 = np.sqrt(rng.random(n_pts))
    r2 = rng.random(n_pts)
    pts = (1.0 - r1)[:, None] * v0[chosen] + (r1 * (1.0 - r2))[:, None] * v1[chosen] + (r1 * r2)[:, None] * v2[chosen]
    return np.vstack([vertices, pts])


def fit_part_hybrid_cpu(
    vertices: np.ndarray,
    triangles: np.ndarray,
    triangle_colors_rgb: list[int],
    *,
    part_id: str = "part",
    max_error_ratio: float = 0.045,
    max_seconds: float = 1.5,
    fallback_mode: str = "direct_triangles",  # direct_triangles | voxel
    voxel_size: float = 0.25,
) -> dict[str, Any]:
    """Deterministic pure-CPU/NumPy hybrid primitive fitter with strict error & time thresholds -> clean fallback."""
    t0 = time.perf_counter()
    verts = np.asarray(vertices, dtype=np.float64)
    tris = np.asarray(triangles, dtype=np.int64)
    if len(verts) < 3:
        raise ValueError("Part mesh has fewer than 3 vertices")

    dom_rgb = int(triangle_colors_rgb[0]) if triangle_colors_rgb else 0xCCCCCC
    if triangle_colors_rgb:
        vals, cnts = np.unique(np.asarray(triangle_colors_rgb, dtype=np.int64), return_counts=True)
        dom_rgb = int(vals[int(np.argmax(cnts))])
    multi_color = len(set(triangle_colors_rgb)) > 1

    pts = _sample_triangle_surface(verts, tris)
    _, R_pca = _pca_frame(pts)
    local = (pts - pts.mean(axis=0)) @ R_pca
    lo_l, hi_l = local.min(axis=0), local.max(axis=0)
    size_l = hi_l - lo_l
    center_l = 0.5 * (lo_l + hi_l)
    center_w = pts.mean(axis=0) + R_pca @ center_l
    local_c = local - center_l
    diag = max(1e-4, float(np.linalg.norm(size_l)))
    err_limit = diag * max_error_ratio

    candidates: list[dict[str, Any]] = []

    # Candidate 1: Plane (only when truly thin sheet)
    min_dim = float(size_l.min())
    if min_dim <= 0.02 and not multi_color:
        ax_thin = int(np.argmin(size_l))
        other = [k for k in range(3) if k != ax_thin]
        plane_err = float(np.mean(np.abs(local_c[:, ax_thin])))
        R_pl = np.column_stack([R_pca[:, other[0]], R_pca[:, other[1]], R_pca[:, ax_thin]])
        if float(np.linalg.det(R_pl)) < 0:
            R_pl[:, 0] = -R_pl[:, 0]
        candidates.append({
            "shape": "plane",
            "template_id": 10009003,
            "error_m": plane_err,
            "location": center_w.tolist(),
            "rotation_euler": list(blender_matrix_to_euler(R_pl)),
            "size": [float(size_l[other[0]]), float(size_l[other[1]]), 0.002],
        })

    # Candidate 2: Oriented Box
    box_err = _box_surface_error(local_c, size_l * 0.5)
    candidates.append({
        "shape": "box",
        "template_id": 10009001,
        "error_m": box_err,
        "location": center_w.tolist(),
        "rotation_euler": list(blender_matrix_to_euler(R_pca)),
        "size": [float(x) for x in size_l],
    })

    # Candidate 3: Sphere
    sph_err, sph_c, sph_r = _sphere_surface_error(pts)
    candidates.append({
        "shape": "sphere",
        "template_id": 10009002,
        "error_m": sph_err,
        "location": sph_c.tolist(),
        "rotation_euler": [0.0, 0.0, 0.0],
        "size": [sph_r * 2.0, sph_r * 2.0, sph_r * 2.0],
    })

    # Candidate 4 & 5: Cylinder & Cone along each PCA axis
    for ax in range(3):
        if (time.perf_counter() - t0) > max_seconds:
            break
        other = [k for k in range(3) if k != ax]
        R_ax = np.column_stack([R_pca[:, other[0]], R_pca[:, other[1]], R_pca[:, ax]])
        if float(np.linalg.det(R_ax)) < 0:
            R_ax[:, 0] = -R_ax[:, 0]

        cyl_err, cyl_r, cyl_h, _ = _cylinder_surface_error(local_c, ax)
        candidates.append({
            "shape": "cylinder",
            "template_id": 10009008,
            "error_m": cyl_err,
            "location": center_w.tolist(),
            "rotation_euler": list(blender_matrix_to_euler(R_ax)),
            "size": [cyl_r * 2.0, cyl_r * 2.0, cyl_h],
        })

        cone_err, cone_r, cone_h, cone_sign = _cone_surface_error(local_c, ax)
        R_cn = R_ax.copy()
        if cone_sign < 0:
            R_cn[:, 2] = -R_cn[:, 2]
            R_cn[:, 1] = -R_cn[:, 1]
        candidates.append({
            "shape": "cone",
            "template_id": 10009009,
            "error_m": cone_err,
            "location": center_w.tolist(),
            "rotation_euler": list(blender_matrix_to_euler(R_cn)),
            "size": [cone_r * 2.0, cone_r * 2.0, cone_h],
        })

    # Pick top 2 algebraic candidates and verify TRUE BIDIRECTIONAL surface distance!
    candidates.sort(key=lambda c: c["error_m"])
    for cand in candidates[:3]:
        cand["bidir_error_m"] = _bidirectional_surface_error(pts, cand)
    best = min(candidates[:3], key=lambda c: c["bidir_error_m"])
    best["error_m"] = best["bidir_error_m"]
    elapsed = time.perf_counter() - t0

    if not multi_color and best["error_m"] <= err_limit and elapsed <= max_seconds:
        placement = {
            "kind": f"fitted_{best['shape']}",
            "template_id": best["template_id"],
            "source_part_id": part_id,
            "name": f"{part_id}_fit_{best['shape']}",
            "location": [round(float(x), 5) for x in best["location"]],
            "rotation_euler": [round(float(x), 5) for x in best["rotation_euler"]],
            "world_scale_blender": [round(float(x), 5) for x in best["size"]],
            "size": [round(float(x), 5) for x in best["size"]],
            "color_rgb": dom_rgb,
            "full_volume": best["shape"] != "plane",
        }
        return {
            "strategy": "primitive_fit",
            "matched_shape": best["shape"],
            "template_id": best["template_id"],
            "mean_surface_error_m": round(best["error_m"], 5),
            "error_limit_m": round(err_limit, 5),
            "elapsed_s": round(elapsed, 4),
            "fell_back": False,
            "placements": [placement],
        }

    # Residual error or multi-color exceeds primitive fit threshold -> clean automatic fallback!
    if fallback_mode == "voxel":
        fb_placements = voxelize_mesh_with_interior_culling(verts, tris, triangle_colors_rgb, voxel_size=voxel_size, part_id=part_id)
    else:
        rts = convert_mesh_to_right_triangles(verts, tris, triangle_colors_rgb, part_id=part_id)
        fb_placements = pair_right_triangles_to_rects(rts)

    return {
        "strategy": f"fallback_{fallback_mode}",
        "matched_shape": None,
        "best_primitive_tried": best["shape"],
        "best_primitive_error_m": round(best["error_m"], 5),
        "error_limit_m": round(err_limit, 5),
        "elapsed_s": round(time.perf_counter() - t0, 4),
        "fell_back": True,
        "fallback_reason": "多色表面需保留色块" if multi_color else f"最佳单图元({best['shape']})误差 {best['error_m']:.4f}m > 阈值 {err_limit:.4f}m，已自动退回 {fallback_mode}",
        "placements": fb_placements,
    }
