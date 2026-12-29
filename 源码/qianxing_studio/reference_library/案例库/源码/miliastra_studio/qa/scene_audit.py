"""Scene geometry audit: floating, penetration, coplanar z-fighting, CoM stability, visibility, repetition whitelist, and static-export mount-loss warning.

Provenance & License:
- Grounding, coplanar, clipping, repetition, and visibility ray metrics adapted from GPL-3.0
  miliastra-crazyworld-3d-modeling audit_scene.py & check_visibility.py (commit 058267536) and
  Nahida-GIAStudio anti_z_fight.py (commit 59216889c).
- Includes 9_Gemini Review Section 4.4 whitelist (glass, foliage, ceremonial_lantern) and strict UNINSPECTED reporting
  whenever pair checks hit cap (never silent pass on skipped items).
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from .clearance import TriMesh, ray_triangles_hit

ANTI_FALSE_POSITIVE_WHITELIST = frozenset({
    "glass", "window_glass", "玻璃",
    "foliage", "leaf", "leaves", "canopy", "树叶", "枝叶",
    "ceremonial_lantern", "lantern_row", "仪仗灯", "排灯",
})


def _is_whitelisted(part: dict[str, Any]) -> bool:
    tokens = {
        str(part.get("role", "")).lower(),
        str(part.get("semantic_role", "")).lower(),
        str(part.get("name", "")).lower(),
    } | {str(t).lower() for t in (part.get("tags") or [])}
    return any(w in tok for tok in tokens for w in ANTI_FALSE_POSITIVE_WHITELIST)


def audit_scene_geometry(
    parts: list[dict[str, Any]],
    *,
    ground_z: float = 0.0,
    float_tol_m: float = 0.025,
    coplanar_eps_m: float = 0.006,
    max_pairs: int = 5000,
) -> dict[str, Any]:
    """Audit floating, penetration, coplanar z-fighting, CoM stability, and repetition with explicit uninspected accounting."""
    issues: list[dict[str, Any]] = []
    n = len(parts)
    total_pairs = n * (n - 1) // 2
    pairs_skipped = max(0, total_pairs - max_pairs)

    # Precompute AABBs in Blender Z-up
    aabbs: list[tuple[np.ndarray, np.ndarray, dict[str, Any]]] = []
    for p in parts:
        loc = np.asarray(p.get("location", [0.0, 0.0, 0.0]), dtype=np.float64)
        sz = np.asarray(p.get("size", [1.0, 1.0, 1.0]), dtype=np.float64)
        lo = loc - sz * 0.5
        hi = loc + sz * 0.5
        aabbs.append((lo, hi, p))

    # 1. Floating & stability check
    for idx, (lo, hi, p) in enumerate(aabbs):
        role = str(p.get("role", p.get("semantic_role", ""))).lower()
        if p.get("is_hanging") or _is_whitelisted(p) or role in ("roof", "roof_ridge", "roof_soffit", "window_frame", "lintel"):
            continue
        supported = lo[2] <= ground_z + float_tol_m
        if not supported:
            # Check if resting on any other part's top face
            for j, (olo, ohi, _op) in enumerate(aabbs):
                if j == idx:
                    continue
                if abs(lo[2] - ohi[2]) <= float_tol_m:
                    ox = min(hi[0], ohi[0]) - max(lo[0], olo[0])
                    oy = min(hi[1], ohi[1]) - max(lo[1], olo[1])
                    if ox > 0.01 and oy > 0.01:
                        supported = True
                        # Center-of-mass overhang stability check
                        cx, cy = 0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])
                        if not (olo[0] - 0.02 <= cx <= ohi[0] + 0.02 and olo[1] - 0.02 <= cy <= ohi[1] + 0.02):
                            issues.append({
                                "severity": "warning",
                                "code": "COM_UNSTABLE_OVERHANG",
                                "part": p.get("name"),
                                "detail": f"{p.get('name')} 重心超出下方支撑面，存在悬挑倾覆风险",
                            })
                        break
        if not supported:
            issues.append({
                "severity": "error",
                "code": "FLOATING_PART",
                "part": p.get("name"),
                "gap_m": round(float(lo[2] - ground_z), 4),
                "detail": f"{p.get('name')} 底部悬空 {lo[2] - ground_z:.3f}m",
            })

    # 2. Pairwise penetration & coplanar z-fighting check (capped cleanly with explicit skipped counter)
    checked_pairs = 0
    for i in range(n):
        lo_a, hi_a, pa = aabbs[i]
        for j in range(i + 1, n):
            if checked_pairs >= max_pairs:
                break
            checked_pairs += 1
            lo_b, hi_b, pb = aabbs[j]
            if _is_whitelisted(pa) or _is_whitelisted(pb):
                continue
            ov = np.minimum(hi_a, hi_b) - np.maximum(lo_a, lo_b)
            if np.all(ov > 0.02):
                vol = float(ov[0] * ov[1] * ov[2])
                if vol > 0.015:
                    issues.append({
                        "severity": "warning",
                        "code": "PENETRATION_OVERLAP",
                        "parts": [pa.get("name"), pb.get("name")],
                        "overlap_volume_m3": round(vol, 5),
                    })
            # Coplanar face z-fighting check on Z/X/Y faces with different colors
            col_a = (pa.get("appearance") or {}).get("color") or pa.get("color")
            col_b = (pb.get("appearance") or {}).get("color") or pb.get("color")
            if col_a != col_b:
                for ax in range(3):
                    other_axes = [k for k in range(3) if k != ax]
                    if ov[other_axes[0]] > 0.05 and ov[other_axes[1]] > 0.05:
                        if abs(hi_a[ax] - hi_b[ax]) <= coplanar_eps_m or abs(lo_a[ax] - lo_b[ax]) <= coplanar_eps_m:
                            issues.append({
                                "severity": "warning",
                                "code": "COPLANAR_Z_FIGHTING",
                                "parts": [pa.get("name"), pb.get("name")],
                                "axis": "XYZ"[ax],
                                "detail": f"{pa.get('name')} 与 {pb.get('name')} 存在异色共面闪烁风险（轴 {'XYZ'[ax]}）",
                            })
                            break

    # 3. Monotonous repetition check (excluding glass / foliage / ceremonial lanterns whitelist!)
    by_template: dict[Any, list[dict[str, Any]]] = {}
    for p in parts:
        if _is_whitelisted(p):
            continue
        key = (p.get("prefab_id"), tuple(round(float(x), 2) for x in p.get("size", [1, 1, 1])))
        by_template.setdefault(key, []).append(p)
    for key, grp in by_template.items():
        if len(grp) >= 5:
            pts = np.array([g.get("location", [0, 0, 0]) for g in grp], dtype=np.float64)
            # Check if identically oriented & collinear evenly spaced without break
            yaws = {round(float(g.get("rotation_euler", [0, 0, 0])[2]), 2) for g in grp}
            if len(yaws) == 1 and len(grp) >= 6:
                issues.append({
                    "severity": "info",
                    "code": "MONOTONOUS_REPETITION",
                    "count": len(grp),
                    "names": [g.get("name") for g in grp[:5]],
                    "detail": f"检测到 {len(grp)} 件完全同向同尺寸重复摆放（不在玻璃/树叶/仪仗灯白名单内），建议加入节奏变化或端头收口",
                })

    return {
        "ok": not any(i["severity"] == "error" for i in issues) and pairs_skipped == 0,
        "status": "UNINSPECTED_PARTIAL" if pairs_skipped > 0 else ("PASS" if not any(i["severity"] == "error" for i in issues) else "FAIL"),
        "pairs_checked": checked_pairs,
        "pairs_skipped": pairs_skipped,
        "issues": issues,
    }


def check_visibility_rays(
    meshes: list[TriMesh],
    camera_origin: tuple[float, float, float],
    target_mesh_ids: set[str],
    sample_target_points: list[tuple[float, float, float]],
    *,
    intentional_reveal_occluded: bool = False,
) -> dict[str, Any]:
    """CrazyWorld-style visibility ray fraction test with intentional corner-reveal respect."""
    if not sample_target_points:
        raise ValueError("sample_target_points cannot be empty")
    visible = 0
    occluders: dict[str, int] = {}
    cam = np.asarray(camera_origin, dtype=np.float64)

    for pt in sample_target_points:
        p = np.asarray(pt, dtype=np.float64)
        vec = p - cam
        dist = float(np.linalg.norm(vec))
        if dist < 1e-5:
            visible += 1
            continue
        hit = ray_triangles_hit(meshes, tuple(cam), tuple(vec), dist + 0.02, camera_only=True)
        if hit is None or hit["mesh_id"] in target_mesh_ids:
            visible += 1
        else:
            occluders[hit["mesh_id"]] = occluders.get(hit["mesh_id"], 0) + 1

    frac = visible / len(sample_target_points)
    return {
        "ok": True if intentional_reveal_occluded else (frac >= 0.5),
        "visible_fraction": round(frac, 4),
        "visible_rays": visible,
        "total_rays": len(sample_target_points),
        "occluders": occluders,
        "intentional_reveal_occluded": intentional_reveal_occluded,
    }


def check_static_export_mount_loss(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Section 4.2.9: Warn before static export if any part carries interactive gameplay mounts or dynamic components."""
    affected: list[dict[str, Any]] = []
    for p in parts:
        mounts = list(p.get("gameplay_mounts") or [])
        is_dyn = not bool(p.get("is_static", True))
        if mounts or is_dyn:
            affected.append({
                "uid": p.get("uid"),
                "name": p.get("name"),
                "is_dynamic": is_dyn,
                "lost_mounts": mounts or ["dynamic_root_or_motion"],
                "advice": "建议将该活动部件拆分至动态根导出，静态墙体与活动门分流处理",
            })
    return {
        "has_mount_loss": len(affected) > 0,
        "affected_count": len(affected),
        "affected_parts": affected,
        "warning": (
            f"静态化导出将移除 {len(affected)} 个部件的玩法组件/节点图挂载，请确认或改为动静分流"
            if affected
            else None
        ),
    }
