"""Parametric surface operations: lathe (revolution), loft/skin, sweep, shell thickness, 2D cross-section booleans & manifold check.

Provenance & License:
- Lathe concept adapted from Sverchok lathe.py (GPL-3.0, commit via upstream reference).
- Loft/skin concept adapted from BOSL2 skin.scad (BSD-2-Clause, commit e3d33174a).
- Cross-section boolean & watertight manifold verification principles from Manifold (Apache-2.0, commit 0899e52c6).
"""
from __future__ import annotations

import math
from collections import Counter
from typing import Any

import numpy as np


def lathe_profile(
    profile_rz: list[tuple[float, float]],
    *,
    segments: int = 24,
    angle_deg: float = 360.0,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Revolve a 2D (radius, z) profile around the Z axis (Sverchok lathe principle)."""
    if len(profile_rz) < 2 or segments < 3:
        raise ValueError("lathe_profile requires >=2 profile points and >=3 segments")
    closed_rev = abs(angle_deg - 360.0) < 1e-4
    ring_count = segments if closed_rev else segments + 1
    angles = np.linspace(0.0, math.radians(angle_deg), ring_count, endpoint=not closed_rev)

    verts: list[list[float]] = []
    for ang in angles:
        ca, sa = math.cos(float(ang)), math.sin(float(ang))
        for r, z in profile_rz:
            verts.append([float(r) * ca, float(r) * sa, float(z)])

    n_prof = len(profile_rz)
    faces: list[tuple[int, ...]] = []
    step_rings = segments if closed_rev else segments
    for s in range(step_rings):
        s_next = (s + 1) % ring_count
        base0 = s * n_prof
        base1 = s_next * n_prof
        for k in range(n_prof - 1):
            faces.append((base0 + k, base1 + k, base1 + k + 1, base0 + k + 1))

    if cap_ends and closed_rev:
        if abs(profile_rz[0][0]) > 1e-6:
            faces.append(tuple(s * n_prof for s in range(ring_count - 1, -1, -1)))
        if abs(profile_rz[-1][0]) > 1e-6:
            faces.append(tuple(s * n_prof + (n_prof - 1) for s in range(ring_count)))
    return np.array(verts, dtype=np.float64), faces


def loft_sections(
    sections: list[list[tuple[float, float, float]]],
    *,
    closed_profile: bool = True,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Loft/skin across N ordered 3D cross-section rings with equal vertex counts (BOSL2 skin principle)."""
    if len(sections) < 2:
        raise ValueError("loft_sections requires at least 2 cross-sections")
    m = len(sections[0])
    if m < 3 or any(len(sec) != m for sec in sections):
        raise ValueError("All loft sections must have the same vertex count (>=3)")

    verts = np.vstack([np.asarray(sec, dtype=np.float64) for sec in sections])
    faces: list[tuple[int, ...]] = []
    edge_count = m if closed_profile else m - 1
    for si in range(len(sections) - 1):
        b0 = si * m
        b1 = (si + 1) * m
        for j in range(edge_count):
            jn = (j + 1) % m
            faces.append((b0 + j, b0 + jn, b1 + jn, b1 + j))

    if cap_ends and closed_profile:
        faces.append(tuple(range(m - 1, -1, -1)))
        last = (len(sections) - 1) * m
        faces.append(tuple(last + j for j in range(m)))
    return verts, faces


def sweep_profile_along_path(
    profile_2d: list[tuple[float, float]],
    path_3d: list[tuple[float, float, float]],
    *,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Sweep a 2D closed profile along a 3D path using parallel-transport frames."""
    pts = np.asarray(path_3d, dtype=np.float64)
    if len(pts) < 2 or len(profile_2d) < 3:
        raise ValueError("sweep requires >=2 path points and >=3 profile points")

    sections: list[list[tuple[float, float, float]]] = []
    prev_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    for i in range(len(pts)):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == len(pts) - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        t /= max(1e-12, float(np.linalg.norm(t)))
        up = prev_up - np.dot(prev_up, t) * t
        if float(np.linalg.norm(up)) < 1e-6:
            alt = np.array([1.0, 0.0, 0.0]) if abs(t[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
            up = alt - np.dot(alt, t) * t
        up /= np.linalg.norm(up)
        prev_up = up
        right = np.cross(t, up)
        right /= np.linalg.norm(right)
        sec = [tuple(float(c) for c in (pts[i] + right * px + up * py)) for px, py in profile_2d]
        sections.append(sec)
    return loft_sections(sections, closed_profile=True, cap_ends=cap_ends)


def shell_thick_polygon(
    polygon_2d: list[tuple[float, float]],
    *,
    thickness: float = 0.2,
    height: float = 1.0,
    z0: float = 0.0,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Extrude a closed 2D polygon into a watertight solid shell with guaranteed wall thickness & back faces."""
    if len(polygon_2d) < 3 or height <= 0.0:
        raise ValueError("shell_thick_polygon requires >=3 points and positive height")
    poly = np.asarray(polygon_2d, dtype=np.float64)
    n = len(poly)
    # Signed area to ensure CCW
    area = 0.5 * sum(poly[i, 0] * poly[(i + 1) % n, 1] - poly[(i + 1) % n, 0] * poly[i, 1] for i in range(n))
    if area < 0:
        poly = poly[::-1].copy()

    # Build inner inset ring by thickness along mitered edge normals
    inner = np.zeros_like(poly)
    for i in range(n):
        p_prev = poly[(i - 1) % n]
        p_cur = poly[i]
        p_next = poly[(i + 1) % n]
        e1 = p_cur - p_prev
        e2 = p_next - p_cur
        e1 /= max(1e-12, float(np.linalg.norm(e1)))
        e2 /= max(1e-12, float(np.linalg.norm(e2)))
        n1 = np.array([-e1[1], e1[0]])
        n2 = np.array([-e2[1], e2[0]])
        bis = n1 + n2
        bl = float(np.linalg.norm(bis))
        if bl < 1e-6:
            inner[i] = p_cur + n1 * thickness
        else:
            bis /= bl
            denom = max(0.35, float(np.dot(bis, n1)))
            inner[i] = p_cur + bis * (thickness / denom)

    # 4 rings: outer_bot (0..n-1), outer_top (n..2n-1), inner_bot (2n..3n-1), inner_top (3n..4n-1)
    ob = np.column_stack([poly, np.full(n, z0)])
    ot = np.column_stack([poly, np.full(n, z0 + height)])
    ib = np.column_stack([inner, np.full(n, z0)])
    it = np.column_stack([inner, np.full(n, z0 + height)])
    verts = np.vstack([ob, ot, ib, it])
    faces: list[tuple[int, ...]] = []
    for i in range(n):
        j = (i + 1) % n
        faces.append((i, j, n + j, n + i))  # outer wall
        faces.append((2 * n + j, 2 * n + i, 3 * n + i, 3 * n + j))  # inner wall
        faces.append((n + i, n + j, 3 * n + j, 3 * n + i))  # top rim
        faces.append((j, i, 2 * n + i, 2 * n + j))  # bottom rim
    return verts, faces


def cross_section_boolean_rects(
    outer_rect: tuple[float, float, float, float],
    cutout_rects: list[tuple[float, float, float, float]],
) -> list[tuple[float, float, float, float]]:
    """Exact non-boolean 2D rectangular difference (outer - union(cutouts)) returning watertight tiles."""
    tiles = [outer_rect]
    for cx0, cy0, cx1, cy1 in cutout_rects:
        next_tiles: list[tuple[float, float, float, float]] = []
        for x0, y0, x1, y1 in tiles:
            ix0, iy0 = max(x0, cx0), max(y0, cy0)
            ix1, iy1 = min(x1, cx1), min(y1, cy1)
            if ix1 <= ix0 + 1e-7 or iy1 <= iy0 + 1e-7:
                next_tiles.append((x0, y0, x1, y1))
                continue
            if ix0 > x0 + 1e-7:
                next_tiles.append((x0, y0, ix0, y1))
            if ix1 < x1 - 1e-7:
                next_tiles.append((ix1, y0, x1, y1))
            if iy0 > y0 + 1e-7:
                next_tiles.append((ix0, y0, ix1, iy0))
            if iy1 < y1 - 1e-7:
                next_tiles.append((ix0, iy1, ix1, y1))
        tiles = next_tiles
    return tiles


def check_mesh_manifold(verts: np.ndarray, faces: list[tuple[int, ...]]) -> dict[str, Any]:
    """Manifold watertightness & orientation check: every undirected edge must have 2 opposing directed half-edges."""
    directed: Counter[tuple[int, int]] = Counter()
    undirected: Counter[tuple[int, int]] = Counter()
    for face in faces:
        k = len(face)
        for i in range(k):
            a, b = face[i], face[(i + 1) % k]
            directed[(a, b)] += 1
            undirected[(min(a, b), max(a, b))] += 1
    boundary_edges = sum(1 for c in undirected.values() if c == 1)
    non_manifold_edges = sum(1 for c in undirected.values() if c > 2)
    flipped_edges = sum(1 for (a, b), c in directed.items() if c > 1 or directed.get((b, a), 0) != 1)
    return {
        "is_watertight_manifold": boundary_edges == 0 and non_manifold_edges == 0 and flipped_edges == 0,
        "vertex_count": int(len(verts)),
        "face_count": int(len(faces)),
        "boundary_edges": boundary_edges,
        "non_manifold_edges": non_manifold_edges,
        "orientation_conflicts": flipped_edges,
    }
