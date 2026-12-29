"""True-triangle raycast route clearance, camera corridor check, and interactive trigger stance & sweep zone audit.

Provenance & License:
- Real-triangle Möller–Trumbore raycasting and multi-foot support clearance integrated from local
  stage4_layout/clearance.py.
- Upgraded per 9_Gemini Review 4.2.8:
  1. Independent camera corridor clearance check (catches ceiling-clipping stairs & overhanging foliage).
  2. Interactive trigger stance & moving-part sweep zone check (e.g. door swing arc, chest front clearance).
  3. Any skipped check due to safety cap is explicitly marked `status='UNINSPECTED'` (never reports fake green).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..protocol.math3d import blender_euler_to_matrix


@dataclass
class TriMesh:
    id: str
    vertices: np.ndarray  # (N, 3) float64
    triangles: np.ndarray  # (M, 3) int64
    walkable: bool = False
    solid: bool = True
    blocks_camera: bool = True
    is_proxy: bool = False
    tags: set[str] = field(default_factory=set)

    def __post_init__(self) -> None:
        if self.is_proxy and self.walkable:
            raise ValueError(f"Proxy mesh {self.id!r} cannot be marked walkable=True (must use real triangles)")
        self.vertices = np.asarray(self.vertices, dtype=np.float64)
        self.triangles = np.asarray(self.triangles, dtype=np.int64)


def box_tri_mesh(
    mid: str,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    *,
    rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    walkable: bool = False,
    solid: bool = True,
    blocks_camera: bool = True,
    tags: set[str] | None = None,
) -> TriMesh:
    hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    local_v = np.array(
        [
            [-hx, -hy, -hz], [hx, -hy, -hz], [hx, hy, -hz], [-hx, hy, -hz],
            [-hx, -hy, hz], [hx, -hy, hz], [hx, hy, hz], [-hx, hy, hz],
        ],
        dtype=np.float64,
    )
    r = blender_euler_to_matrix(rotation_euler)
    world_v = (r @ local_v.T).T + np.asarray(center, dtype=np.float64)[np.newaxis, :]
    tris = np.array(
        [
            [0, 3, 2], [0, 2, 1],  # bottom
            [4, 5, 6], [4, 6, 7],  # top
            [0, 1, 5], [0, 5, 4],  # front
            [2, 3, 7], [2, 7, 6],  # back
            [1, 2, 6], [1, 6, 5],  # right
            [3, 0, 4], [3, 4, 7],  # left
        ],
        dtype=np.int64,
    )
    return TriMesh(mid, world_v, tris, walkable=walkable, solid=solid, blocks_camera=blocks_camera, tags=tags or set())


def ray_triangles_hit(
    meshes: list[TriMesh],
    origin: tuple[float, float, float],
    direction: tuple[float, float, float],
    max_dist: float,
    *,
    min_dist: float = 1e-4,
    camera_only: bool = False,
    walkable_only: bool = False,
    solid_only: bool = False,
    ignore_ids: set[str] | None = None,
) -> dict[str, Any] | None:
    """Vectorized Möller–Trumbore ray-triangle intersection returning closest hit."""
    orig = np.asarray(origin, dtype=np.float64)
    d = np.asarray(direction, dtype=np.float64)
    d_norm = float(np.linalg.norm(d))
    if d_norm < 1e-12:
        return None
    d = d / d_norm
    ignore = ignore_ids or set()

    best_t = float(max_dist)
    best_hit: dict[str, Any] | None = None

    for m in meshes:
        if m.id in ignore or len(m.triangles) == 0:
            continue
        if camera_only and not m.blocks_camera:
            continue
        if walkable_only and not m.walkable:
            continue
        if solid_only and not m.solid:
            continue

        v0 = m.vertices[m.triangles[:, 0]]
        v1 = m.vertices[m.triangles[:, 1]]
        v2 = m.vertices[m.triangles[:, 2]]
        e1 = v1 - v0
        e2 = v2 - v0
        pvec = np.cross(d[np.newaxis, :], e2)
        det = np.sum(e1 * pvec, axis=1)
        valid = np.abs(det) > 1e-10
        if not np.any(valid):
            continue
        inv_det = np.zeros_like(det)
        inv_det[valid] = 1.0 / det[valid]
        tvec = orig[np.newaxis, :] - v0
        u = np.sum(tvec * pvec, axis=1) * inv_det
        qvec = np.cross(tvec, e1)
        v = np.sum(d[np.newaxis, :] * qvec, axis=1) * inv_det
        t = np.sum(e2 * qvec, axis=1) * inv_det

        hits = valid & (u >= -1e-6) & (v >= -1e-6) & ((u + v) <= 1.0 + 1e-6) & (t >= min_dist) & (t <= best_t)
        if not np.any(hits):
            continue
        idxs = np.where(hits)[0]
        local_best = idxs[int(np.argmin(t[idxs]))]
        best_t = float(t[local_best])
        n = np.cross(e1[local_best], e2[local_best])
        nl = float(np.linalg.norm(n))
        n = n / nl if nl > 1e-12 else np.array([0.0, 0.0, 1.0])
        best_hit = {
            "mesh_id": m.id,
            "distance": best_t,
            "point": (orig + d * best_t).tolist(),
            "normal": n.tolist(),
        }
    return best_hit


def audit_route_clearance(
    meshes: list[TriMesh],
    waypoints: list[tuple[float, float, float]],
    *,
    radius: float = 0.32,
    height: float = 1.85,
    max_step: float = 0.25,
    spacing: float = 0.25,
    max_stations: int = 1000,
) -> dict[str, Any]:
    """Audit real-triangle walkability, headroom (low ceiling/lintel), and side clearance along a local path."""
    if len(waypoints) < 2:
        raise ValueError("Route requires >= 2 waypoints")

    stations: list[tuple[np.ndarray, np.ndarray]] = []
    for i in range(len(waypoints) - 1):
        a = np.asarray(waypoints[i], dtype=np.float64)
        b = np.asarray(waypoints[i + 1], dtype=np.float64)
        seg = b - a
        dist = float(np.linalg.norm(seg))
        if dist < 1e-6:
            continue
        fwd = seg / dist
        n_steps = max(2, int(math.ceil(dist / max(0.05, spacing))))
        for k in range(n_steps + 1):
            stations.append((a + seg * (k / n_steps), fwd))

    skipped = 0
    if len(stations) > max_stations:
        skipped = len(stations) - max_stations
        stations = stations[:max_stations]

    issues: list[dict[str, Any]] = []
    min_headroom = 999.0
    min_width = 999.0
    prev_floor: float | None = None

    for idx, (pt, fwd) in enumerate(stations):
        # Downward support probe from knee height
        down_hit = ray_triangles_hit(meshes, (pt[0], pt[1], pt[2] + 0.6), (0.0, 0.0, -1.0), 1.6, walkable_only=True)
        if down_hit is None:
            issues.append({"code": "NO_SUPPORT", "station": idx, "point": pt.tolist()})
            continue
        floor_z = float(down_hit["point"][2])
        if prev_floor is not None and abs(floor_z - prev_floor) > max_step:
            issues.append({"code": "STEP_TOO_HIGH", "station": idx, "delta_z": round(abs(floor_z - prev_floor), 4)})
        prev_floor = floor_z

        # Upward headroom probe (catches low beams / lintels inside templates - Counterexample #12)
        up_hit = ray_triangles_hit(meshes, (pt[0], pt[1], floor_z + 0.1), (0.0, 0.0, 1.0), 5.0, solid_only=True)
        headroom = (float(up_hit["point"][2]) - floor_z) if up_hit else 5.0
        min_headroom = min(min_headroom, headroom)
        if headroom < height:
            issues.append({
                "code": "HEADROOM_LOW",
                "station": idx,
                "headroom_m": round(headroom, 3),
                "blocker": up_hit["mesh_id"] if up_hit else None,
            })

        # Side clearance perpendicular to route (handles rotated doorways accurately - Counterexample #12!)
        side = np.array([-fwd[1], fwd[0], 0.0], dtype=np.float64)
        sl = float(np.linalg.norm(side))
        if sl > 1e-6:
            side /= sl
            l_hit = ray_triangles_hit(meshes, (pt[0], pt[1], floor_z + 1.0), tuple(side), 4.0, solid_only=True)
            r_hit = ray_triangles_hit(meshes, (pt[0], pt[1], floor_z + 1.0), tuple(-side), 4.0, solid_only=True)
            lw = float(l_hit["distance"]) if l_hit else 4.0
            rw = float(r_hit["distance"]) if r_hit else 4.0
            width = lw + rw
            min_width = min(min_width, width)
            if lw < radius or rw < radius:
                issues.append({
                    "code": "SIDE_CLEARANCE_NARROW",
                    "station": idx,
                    "width_m": round(width, 3),
                    "blockers": [h["mesh_id"] for h in (l_hit, r_hit) if h and h["distance"] < radius],
                })

    status = "UNINSPECTED_PARTIAL" if skipped > 0 else ("PASS" if not issues else "FAIL")
    return {
        "ok": len(issues) == 0 and skipped == 0,
        "status": status,
        "stations_checked": len(stations),
        "stations_skipped": skipped,
        "minimum_headroom_m": round(min_headroom, 3) if min_headroom < 900 else None,
        "minimum_width_m": round(min_width, 3) if min_width < 900 else None,
        "issues": issues,
        "in_game_verified": False,
    }


def audit_camera_corridor(
    meshes: list[TriMesh],
    waypoints: list[tuple[float, float, float]],
    *,
    eye_height: float = 1.60,
    camera_back_offset: float = 2.6,
    camera_up_offset: float = 0.55,
) -> dict[str, Any]:
    """Independent camera corridor audit (catches stairs ceiling clipping, tree canopy blocking camera, narrow alley pinch)."""
    issues: list[dict[str, Any]] = []
    checks = 0
    for i in range(len(waypoints) - 1):
        a = np.asarray(waypoints[i], dtype=np.float64)
        b = np.asarray(waypoints[i + 1], dtype=np.float64)
        seg = b - a
        dist = float(np.linalg.norm(seg))
        if dist < 1e-6:
            continue
        fwd = seg / dist
        for frac in (0.2, 0.5, 0.8):
            checks += 1
            p = a + seg * frac
            head = (float(p[0]), float(p[1]), float(p[2] + eye_height))
            cam = (
                float(p[0] - fwd[0] * camera_back_offset),
                float(p[1] - fwd[1] * camera_back_offset),
                float(p[2] + eye_height + camera_up_offset),
            )
            ray_vec = (cam[0] - head[0], cam[1] - head[1], cam[2] - head[2])
            ray_len = math.sqrt(sum(c * c for c in ray_vec))
            hit = ray_triangles_hit(meshes, head, ray_vec, ray_len - 0.05, camera_only=True)
            if hit is not None:
                issues.append({
                    "code": "CAMERA_CORRIDOR_BLOCKED",
                    "segment": i,
                    "blocker": hit["mesh_id"],
                    "distance_from_head_m": round(hit["distance"], 3),
                    "detail": f"跟随镜头走廊被 {hit['mesh_id']} 遮挡/切镜（距人头 {hit['distance']:.2f}m）",
                })
    return {
        "ok": len(issues) == 0,
        "checks_run": checks,
        "issues": issues,
    }


def audit_interactive_trigger_and_sweep(
    meshes: list[TriMesh],
    *,
    trigger_stance_point: tuple[float, float, float],
    approach_from_point: tuple[float, float, float],
    sweep_samples: list[tuple[float, float, float]] | None = None,
    stance_radius: float = 0.35,
    ignore_moving_ids: set[str] | None = None,
) -> dict[str, Any]:
    """Audit interactive trigger standing zone reachability AND moving-door/wheel sweep clearance."""
    issues: list[dict[str, Any]] = []
    ignore = ignore_moving_ids or set()
    tp = np.asarray(trigger_stance_point, dtype=np.float64)
    ap = np.asarray(approach_from_point, dtype=np.float64)

    # 1. Check line of approach from approach_from_point to trigger_stance_point at waist height
    vec = tp - ap
    dist = float(np.linalg.norm(vec))
    if dist > 1e-4:
        hit = ray_triangles_hit(
            meshes,
            (ap[0], ap[1], ap[2] + 0.9),
            (vec[0], vec[1], vec[2]),
            dist,
            solid_only=True,
            ignore_ids=ignore,
        )
        if hit is not None:
            issues.append({
                "code": "TRIGGER_APPROACH_BLOCKED",
                "blocker": hit["mesh_id"],
                "detail": f"交互接近方向被 {hit['mesh_id']} 阻挡，玩家无法站到触发点",
            })

    # 2. Check standing cylinder around trigger_stance_point (4 horizontal probes)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        hit = ray_triangles_hit(
            meshes,
            (tp[0], tp[1], tp[2] + 0.6),
            (float(dx), float(dy), 0.0),
            stance_radius,
            solid_only=True,
            ignore_ids=ignore,
        )
        if hit is not None:
            issues.append({
                "code": "TRIGGER_STANCE_OBSTRUCTED",
                "blocker": hit["mesh_id"],
                "detail": f"交互站位半径 {stance_radius}m 内被 {hit['mesh_id']} 占住",
            })

    # 3. Check moving-part sweep arc (e.g., door swing or front wheel steer arc)
    pts = sweep_samples or []
    for i in range(len(pts) - 1):
        p0 = np.asarray(pts[i], dtype=np.float64)
        p1 = np.asarray(pts[i + 1], dtype=np.float64)
        dv = p1 - p0
        dl = float(np.linalg.norm(dv))
        if dl < 1e-5:
            continue
        hit = ray_triangles_hit(meshes, tuple(p0), tuple(dv), dl, solid_only=True, ignore_ids=ignore)
        if hit is not None:
            issues.append({
                "code": "SWEEP_ZONE_COLLISION",
                "blocker": hit["mesh_id"],
                "segment": i,
                "detail": f"活动扫过区第 {i} 段与 {hit['mesh_id']} 发生碰撞",
            })

    return {"ok": len(issues) == 0, "issues": issues}
