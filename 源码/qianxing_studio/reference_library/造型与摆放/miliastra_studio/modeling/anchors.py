"""BOSL2-style named anchors, occupancy tracking, orientation alignment, and ShapeAssembly dual-end bracing.

Provenance & License:
- Named anchor system & occupancy rules adapted from BOSL2 attachments.scad (BSD-2-Clause, commit e3d33174a)
  and Atrium dungeon_structural_prefab.gd (MIT, commit 33b4b5413).
- Dual-end brace/strut connection implemented independently from ShapeAssembly principles (zero upstream code copied).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from ..protocol.math3d import blender_euler_to_matrix, blender_matrix_to_euler


@dataclass
class Anchor:
    name: str
    local_pos: tuple[float, float, float]
    local_normal: tuple[float, float, float]
    local_up: tuple[float, float, float] = (0.0, 0.0, 1.0)
    occupied_by: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "local_pos": list(self.local_pos),
            "local_normal": list(self.local_normal),
            "local_up": list(self.local_up),
            "occupied_by": self.occupied_by,
        }


def default_box_anchors(size: tuple[float, float, float]) -> dict[str, Anchor]:
    hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
    return {
        "CENTER": Anchor("CENTER", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
        "TOP": Anchor("TOP", (0.0, 0.0, hz), (0.0, 0.0, 1.0), (0.0, 1.0, 0.0)),
        "BOTTOM": Anchor("BOTTOM", (0.0, 0.0, -hz), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
        "FRONT": Anchor("FRONT", (0.0, -hy, 0.0), (0.0, -1.0, 0.0), (0.0, 0.0, 1.0)),
        "BACK": Anchor("BACK", (0.0, hy, 0.0), (0.0, 1.0, 0.0), (0.0, 0.0, 1.0)),
        "LEFT": Anchor("LEFT", (-hx, 0.0, 0.0), (-1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
        "RIGHT": Anchor("RIGHT", (hx, 0.0, 0.0), (1.0, 0.0, 0.0), (0.0, 0.0, 1.0)),
    }


def _orthonormal_frame(normal: np.ndarray, up_hint: np.ndarray) -> np.ndarray:
    z = normal / max(1e-12, float(np.linalg.norm(normal)))
    ref = up_hint / max(1e-12, float(np.linalg.norm(up_hint)))
    if abs(float(np.dot(z, ref))) > 0.99:
        ref = np.array([1.0, 0.0, 0.0]) if abs(z[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    x = np.cross(ref, z)
    x /= max(1e-12, float(np.linalg.norm(x)))
    y = np.cross(z, x)
    return np.column_stack([x, y, z])


def anchor_world_frame(
    part_loc: tuple[float, float, float],
    part_rot_euler: tuple[float, float, float],
    anchor: Anchor,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Return (world_pos, world_normal, world_frame_3x3) for an anchor on a rotated part."""
    r = blender_euler_to_matrix(part_rot_euler)
    w_pos = np.array(part_loc, dtype=np.float64) + r @ np.array(anchor.local_pos, dtype=np.float64)
    w_norm = r @ np.array(anchor.local_normal, dtype=np.float64)
    w_up = r @ np.array(anchor.local_up, dtype=np.float64)
    frame = _orthonormal_frame(w_norm, w_up)
    return w_pos, frame[:, 2], frame


def attach_child_to_anchor(
    parent_loc: tuple[float, float, float],
    parent_rot_euler: tuple[float, float, float],
    parent_anchor: Anchor,
    child_anchor: Anchor,
    *,
    child_uid: str,
    spin_rad: float = 0.0,
    gap: float = 0.0,
    allow_reuse: bool = False,
) -> dict[str, Any]:
    """Attach child's anchor flush to parent's anchor (normals opposing), rejecting already-occupied anchors."""
    if parent_anchor.occupied_by is not None and not allow_reuse:
        raise ValueError(
            f"Parent anchor {parent_anchor.name!r} is already occupied by {parent_anchor.occupied_by!r}"
        )

    p_pos, p_norm, p_frame = anchor_world_frame(parent_loc, parent_rot_euler, parent_anchor)
    # Child anchor normal should oppose parent anchor normal (-p_norm)
    target_frame = _orthonormal_frame(-p_norm, p_frame[:, 1])
    if abs(spin_rad) > 1e-12:
        c, s = math.cos(spin_rad), math.sin(spin_rad)
        rz = np.array([[c, -s, 0.0], [s, c, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
        target_frame = target_frame @ rz

    c_local_frame = _orthonormal_frame(
        np.array(child_anchor.local_normal, dtype=np.float64),
        np.array(child_anchor.local_up, dtype=np.float64),
    )
    child_rot_mat = target_frame @ c_local_frame.T
    child_pos = p_pos + p_norm * float(gap) - child_rot_mat @ np.array(child_anchor.local_pos, dtype=np.float64)

    parent_anchor.occupied_by = child_uid
    child_anchor.occupied_by = f"attached:{parent_anchor.name}"
    return {
        "location": [float(x) for x in child_pos],
        "rotation_euler": [float(a) for a in blender_matrix_to_euler(child_rot_mat)],
        "contact_point": [float(x) for x in p_pos],
        "contact_normal": [float(x) for x in p_norm],
    }


def connect_two_points_brace(
    p_start: tuple[float, float, float],
    p_end: tuple[float, float, float],
    *,
    thickness_x: float = 0.12,
    thickness_y: float = 0.12,
    name: str = "Brace",
) -> dict[str, Any]:
    """Dual-end clamped strut/brace connecting any two 3D points (ShapeAssembly principle, independent impl)."""
    a = np.array(p_start, dtype=np.float64)
    b = np.array(p_end, dtype=np.float64)
    vec = b - a
    length = float(np.linalg.norm(vec))
    if length < 1e-5:
        raise ValueError("Brace endpoints are coincident")
    mid = 0.5 * (a + b)
    frame = _orthonormal_frame(vec / length, np.array([0.0, 0.0, 1.0]))
    return {
        "name": name,
        "shape": "box",
        "location": [float(x) for x in mid],
        "rotation_euler": [float(a) for a in blender_matrix_to_euler(frame)],
        "size": [float(thickness_x), float(thickness_y), float(length)],
        "endpoints": [list(p_start), list(p_end)],
    }
