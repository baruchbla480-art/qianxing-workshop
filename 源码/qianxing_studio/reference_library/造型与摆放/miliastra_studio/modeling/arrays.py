"""All array distributors: linear, arc, 3D curve (with Blender Geometry Nodes Sample Curve), grid, sphere, mirror.

Provenance & License:
- Distributor math adapted from BOSL2 distributors.scad (BSD-2-Clause, commit e3d33174a) and
  CrazyWorld scene_builder.py (GPL-3.0, commit 058267536).
- Hard Nail #5: 3D curve placement uses true 3D tangent + normal frames (parallel transport in Python and
  native Blender 5.3 Geometry Nodes `Sample Curve` in Blender) — never 2D horizontal-only yaw!
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..protocol.math3d import blender_matrix_to_euler


def _apply_exceptions(
    items: list[dict[str, Any]],
    *,
    skip_indices: set[int] | None = None,
    item_overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    skip = skip_indices or set()
    overrides = item_overrides or {}
    out: list[dict[str, Any]] = []
    for item in items:
        idx = item["index"]
        if idx in skip:
            continue
        if idx in overrides:
            merged = dict(item)
            merged.update(overrides[idx])
            merged["has_override"] = True
            out.append(merged)
        else:
            out.append(item)
    return out


def linear_array(
    count: int,
    step: tuple[float, float, float],
    *,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    centered: bool = False,
    skip_indices: set[int] | None = None,
    item_overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if count < 1:
        raise ValueError("linear_array count must be >= 1")
    off = -0.5 * (count - 1) if centered else 0.0
    items = []
    for i in range(count):
        t = off + i
        items.append({
            "index": i,
            "location": [origin[k] + step[k] * t for k in range(3)],
            "rotation_euler": [0.0, 0.0, 0.0],
        })
    return _apply_exceptions(items, skip_indices=skip_indices, item_overrides=item_overrides)


def arc_array(
    count: int,
    radius: float,
    *,
    start_deg: float = 0.0,
    end_deg: float = 360.0,
    endpoint: bool = False,
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    align_radial: bool = True,
    skip_indices: set[int] | None = None,
    item_overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    if count < 1 or radius <= 0.0:
        raise ValueError("arc_array requires count >= 1 and radius > 0")
    denom = max(1, count - 1) if endpoint and count > 1 else count
    items = []
    for i in range(count):
        ang_deg = start_deg + (end_deg - start_deg) * (i / denom)
        rad = math.radians(ang_deg)
        loc = [center[0] + radius * math.cos(rad), center[1] + radius * math.sin(rad), center[2]]
        rot = [0.0, 0.0, rad] if align_radial else [0.0, 0.0, 0.0]
        items.append({"index": i, "location": loc, "rotation_euler": rot, "angle_deg": ang_deg})
    return _apply_exceptions(items, skip_indices=skip_indices, item_overrides=item_overrides)


def grid_array(
    nx: int,
    ny: int,
    dx: float,
    dy: float,
    *,
    nz: int = 1,
    dz: float = 0.0,
    origin: tuple[float, float, float] = (0.0, 0.0, 0.0),
    centered: bool = False,
    skip_indices: set[int] | None = None,
    item_overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    ox = -0.5 * (nx - 1) * dx if centered else 0.0
    oy = -0.5 * (ny - 1) * dy if centered else 0.0
    oz = -0.5 * (nz - 1) * dz if centered else 0.0
    items = []
    idx = 0
    for ix in range(nx):
        for iy in range(ny):
            for iz in range(nz):
                items.append({
                    "index": idx,
                    "grid": (ix, iy, iz),
                    "location": [origin[0] + ox + ix * dx, origin[1] + oy + iy * dy, origin[2] + oz + iz * dz],
                    "rotation_euler": [0.0, 0.0, 0.0],
                })
                idx += 1
    return _apply_exceptions(items, skip_indices=skip_indices, item_overrides=item_overrides)


def sphere_array(
    count: int,
    radius: float,
    *,
    center: tuple[float, float, float] = (0.0, 0.0, 0.0),
    skip_indices: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Fibonacci sphere distribution with outward radial normal orientation."""
    if count < 1 or radius <= 0.0:
        raise ValueError("sphere_array requires count >= 1 and radius > 0")
    golden = math.pi * (3.0 - math.sqrt(5.0))
    items = []
    for i in range(count):
        z_u = 1.0 - (2.0 * (i + 0.5) / count)
        r_xy = math.sqrt(max(0.0, 1.0 - z_u * z_u))
        theta = golden * i
        normal = np.array([math.cos(theta) * r_xy, math.sin(theta) * r_xy, z_u], dtype=np.float64)
        normal /= np.linalg.norm(normal)
        ref = np.array([0.0, 0.0, 1.0]) if abs(normal[2]) < 0.95 else np.array([1.0, 0.0, 0.0])
        x_ax = np.cross(ref, normal)
        x_ax /= np.linalg.norm(x_ax)
        y_ax = np.cross(normal, x_ax)
        rot_mat = np.column_stack([x_ax, y_ax, normal])
        loc = np.array(center, dtype=np.float64) + normal * radius
        items.append({
            "index": i,
            "location": [float(v) for v in loc],
            "rotation_euler": [float(a) for a in blender_matrix_to_euler(rot_mat)],
            "normal": [float(v) for v in normal],
        })
    return _apply_exceptions(items, skip_indices=skip_indices)


def sample_curve_3d_array(
    control_points: list[tuple[float, float, float]],
    *,
    count: int | None = None,
    spacing: float | None = None,
    up_hint: tuple[float, float, float] = (0.0, 0.0, 1.0),
    skip_indices: set[int] | None = None,
    item_overrides: dict[int, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """3D curve placement computing true 3D tangent + parallel-transport normal (handles 3D pitch & roll!)."""
    pts = np.asarray(control_points, dtype=np.float64)
    if len(pts) < 2:
        raise ValueError("sample_curve_3d_array needs at least 2 control points")
    segs = np.diff(pts, axis=0)
    seg_lens = np.linalg.norm(segs, axis=1)
    cum = np.concatenate([[0.0], np.cumsum(seg_lens)])
    total_len = float(cum[-1])
    if total_len < 1e-8:
        raise ValueError("Curve has zero total length")

    if count is None:
        if spacing is None or spacing <= 0.0:
            raise ValueError("Specify either count or positive spacing")
        count = max(2, int(round(total_len / spacing)) + 1)

    dists = np.linspace(0.0, total_len, count) if count > 1 else np.array([0.0])
    up_v = np.array(up_hint, dtype=np.float64)
    up_v /= max(1e-12, float(np.linalg.norm(up_v)))

    items: list[dict[str, Any]] = []
    prev_up: np.ndarray | None = None
    for idx, d in enumerate(dists):
        si = int(np.searchsorted(cum, d, side="right") - 1)
        si = max(0, min(si, len(segs) - 1))
        seg_l = max(1e-12, float(seg_lens[si]))
        u = (float(d) - float(cum[si])) / seg_l
        pos = pts[si] + segs[si] * u
        tangent = segs[si] / seg_l

        # Parallel transport frame minimizing twist while following true 3D pitch!
        ref_up = up_v if prev_up is None else prev_up
        proj_up = ref_up - np.dot(ref_up, tangent) * tangent
        if float(np.linalg.norm(proj_up)) < 1e-6:
            alt = np.array([1.0, 0.0, 0.0]) if abs(tangent[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
            proj_up = alt - np.dot(alt, tangent) * tangent
        normal_up = proj_up / np.linalg.norm(proj_up)
        prev_up = normal_up
        right = np.cross(tangent, normal_up)
        right /= np.linalg.norm(right)
        # Local +Y = tangent (forward along curve), +X = right, +Z = normal_up
        rot_mat = np.column_stack([right, tangent, normal_up])
        items.append({
            "index": idx,
            "factor": float(d / total_len),
            "location": [float(v) for v in pos],
            "tangent": [float(v) for v in tangent],
            "normal": [float(v) for v in normal_up],
            "rotation_euler": [float(a) for a in blender_matrix_to_euler(rot_mat)],
        })
    return _apply_exceptions(items, skip_indices=skip_indices, item_overrides=item_overrides)


def build_blender_sample_curve_gn(
    bpy_mod: Any,
    curve_obj: Any,
    instance_obj: Any,
    *,
    count: int = 8,
    modifier_name: str = "Miliastra_SampleCurve3D",
) -> Any:
    """Create a real Blender 5.3 Geometry Nodes modifier using `GeometryNodeSampleCurve` (Hard Nail #5).

    Uses tangent + normal directly from Sample Curve for true 3D pitched/banked surface instancing.
    """
    mod = curve_obj.modifiers.new(name=modifier_name, type="NODES")
    ng = bpy_mod.data.node_groups.new(f"{modifier_name}_Tree", "GeometryNodeTree")
    mod.node_group = ng
    ng.interface.new_socket(name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry")
    ng.interface.new_socket(name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry")

    nodes = ng.nodes
    links = ng.links
    n_in = nodes.new("NodeGroupInput")
    n_out = nodes.new("NodeGroupOutput")
    n_resample = nodes.new("GeometryNodeResampleCurve")
    if "Mode" in n_resample.inputs:
        n_resample.inputs["Mode"].default_value = "Count"
    elif hasattr(n_resample, "mode"):
        n_resample.mode = "COUNT"
    n_resample.inputs["Count"].default_value = max(2, int(count))

    n_sample = nodes.new("GeometryNodeSampleCurve")
    if hasattr(n_sample, "mode"):
        n_sample.mode = "FACTOR"
    n_spline_param = nodes.new("GeometryNodeSplineParameter")
    align_type = "FunctionNodeAlignRotationToVector"
    n_align = nodes.new(align_type)
    n_align.axis = "Y"
    n_align.pivot_axis = "AUTO"
    n_align_up = nodes.new(align_type)
    n_align_up.axis = "Z"
    n_align_up.pivot_axis = "Y"

    n_obj_info = nodes.new("GeometryNodeObjectInfo")
    n_obj_info.inputs["Object"].default_value = instance_obj
    n_inst = nodes.new("GeometryNodeInstanceOnPoints")

    links.new(n_in.outputs["Geometry"], n_resample.inputs["Curve"])
    links.new(n_in.outputs["Geometry"], n_sample.inputs["Curves"])
    links.new(n_spline_param.outputs["Factor"], n_sample.inputs["Factor"])
    links.new(n_sample.outputs["Tangent"], n_align.inputs["Vector"])
    links.new(n_align.outputs["Rotation"], n_align_up.inputs["Rotation"])
    links.new(n_sample.outputs["Normal"], n_align_up.inputs["Vector"])
    links.new(n_resample.outputs["Curve"], n_inst.inputs["Points"])
    links.new(n_obj_info.outputs["Geometry"], n_inst.inputs["Instance"])
    links.new(n_align_up.outputs["Rotation"], n_inst.inputs["Rotation"])
    links.new(n_inst.outputs["Instances"], n_out.inputs["Geometry"])
    return mod
