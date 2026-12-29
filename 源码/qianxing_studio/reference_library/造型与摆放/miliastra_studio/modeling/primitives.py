"""Unified 11-primitive generator, variable root, mirror, and output transform preview.

Provenance & License:
- Adapted from Miliastra-Blender-Toolkit primitives.py & prefabs.py (GPL-3.0, commit 97402a1e4).
- Fixed upstream bugs:
  1. Unified apex orientation across tri_prism/pent_prism/tri_pyramid/pent_pyramid (no +Y vs +X mismatch).
  2. Supports dual M/W tri_prism profiles explicitly without broken /0.075 conversion.
  3. Wireframe box/cylinder built as clean visible struts; works both headless NumPy and inside Blender 5.3.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..protocol.math3d import (
    blender_euler_to_matrix,
    blender_matrix_to_euler,
    blender_to_native_pos,
    blender_to_native_rot_deg,
    blender_to_native_scale,
    compose_native_trs,
    decompose_to_parent_native,
)
from ..protocol.specs import (
    HOST_PREFAB_ID,
    PRIMITIVE_SPECS,
    TRI_PRISM_PROFILES,
    get_primitive_spec,
    primitive_local_scale_from_size_blender,
)
from ..project.schema import PartRecord, new_uid


def _box_mesh(sx: float = 1.0, sy: float = 1.0, sz: float = 1.0) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    verts = np.array(
        [
            [-hx, -hy, -hz], [hx, -hy, -hz], [hx, hy, -hz], [-hx, hy, -hz],
            [-hx, -hy, hz], [hx, -hy, hz], [hx, hy, hz], [-hx, hy, hz],
        ],
        dtype=np.float64,
    )
    faces = [
        (0, 3, 2, 1), (4, 5, 6, 7),
        (0, 1, 5, 4), (2, 3, 7, 6),
        (1, 2, 6, 5), (3, 0, 4, 7),
    ]
    return verts, faces


def _regular_polygon_2d(sides: int, *, apex_dir: str = "+Y", radius: float = 0.5) -> np.ndarray:
    """Create regular polygon in XY plane with consistent apex along +Y or -Y (fixes Toolkit +X/+Y conflict)."""
    base_angle = math.pi * 0.5 if apex_dir == "+Y" else -math.pi * 0.5
    pts = []
    for i in range(sides):
        ang = base_angle + 2.0 * math.pi * i / sides
        pts.append([radius * math.cos(ang), radius * math.sin(ang)])
    arr = np.array(pts, dtype=np.float64)
    return arr


def _prism_mesh(sides: int, *, profile: str = "M", height: float = 1.0) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    apex = "+Y" if profile == "M" else "-Y"
    ring = _regular_polygon_2d(sides, apex_dir=apex, radius=0.5)
    if sides == 3 and profile == "M":
        # Center Y to [-0.375, +0.375] (MCP centered profile)
        y_mid = 0.5 * (ring[:, 1].min() + ring[:, 1].max())
        ring[:, 1] -= y_mid
    elif sides == 3 and profile == "W":
        # CrazyWorld profile: apex at -0.5, flat base at +0.25 -> [-0.5, +0.25]
        ring[:, 1] -= (ring[:, 1].min() + 0.5)
    hz = height * 0.5
    bot = np.column_stack([ring, np.full(sides, -hz)])
    top = np.column_stack([ring, np.full(sides, hz)])
    verts = np.vstack([bot, top])
    faces: list[tuple[int, ...]] = [
        tuple(range(sides - 1, -1, -1)),
        tuple(range(sides, 2 * sides)),
    ]
    for i in range(sides):
        j = (i + 1) % sides
        faces.append((i, j, sides + j, sides + i))
    return verts, faces


def _pyramid_mesh(sides: int, *, profile: str = "M", height: float = 1.0) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    apex = "+Y" if profile == "M" else "-Y"
    ring = _regular_polygon_2d(sides, apex_dir=apex, radius=0.5)
    if sides == 3 and profile == "M":
        ring[:, 1] -= 0.5 * (ring[:, 1].min() + ring[:, 1].max())
    hz = height * 0.5
    bot = np.column_stack([ring, np.full(sides, -hz)])
    tip = np.array([[0.0, 0.0, hz]], dtype=np.float64)
    verts = np.vstack([bot, tip])
    tip_idx = sides
    faces: list[tuple[int, ...]] = [tuple(range(sides - 1, -1, -1))]
    for i in range(sides):
        j = (i + 1) % sides
        faces.append((i, j, tip_idx))
    return verts, faces


def _cylinder_mesh(segments: int = 24, radius: float = 0.5, height: float = 1.0) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    xs, ys = radius * np.cos(angles), radius * np.sin(angles)
    hz = height * 0.5
    bot = np.column_stack([xs, ys, np.full(segments, -hz)])
    top = np.column_stack([xs, ys, np.full(segments, hz)])
    verts = np.vstack([bot, top])
    faces: list[tuple[int, ...]] = [
        tuple(range(segments - 1, -1, -1)),
        tuple(range(segments, 2 * segments)),
    ]
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((i, j, segments + j, segments + i))
    return verts, faces


def _cone_mesh(segments: int = 24, radius: float = 0.5, height: float = 1.0) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    xs, ys = radius * np.cos(angles), radius * np.sin(angles)
    hz = height * 0.5
    bot = np.column_stack([xs, ys, np.full(segments, -hz)])
    tip = np.array([[0.0, 0.0, hz]], dtype=np.float64)
    verts = np.vstack([bot, tip])
    faces: list[tuple[int, ...]] = [tuple(range(segments - 1, -1, -1))]
    for i in range(segments):
        j = (i + 1) % segments
        faces.append((i, j, segments))
    return verts, faces


def _sphere_mesh(u_seg: int = 16, v_seg: int = 10, radius: float = 0.5) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    verts_list: list[list[float]] = [[0.0, 0.0, radius]]
    for iv in range(1, v_seg):
        phi = math.pi * iv / v_seg
        z = radius * math.cos(phi)
        r = radius * math.sin(phi)
        for iu in range(u_seg):
            theta = 2.0 * math.pi * iu / u_seg
            verts_list.append([r * math.cos(theta), r * math.sin(theta), z])
    verts_list.append([0.0, 0.0, -radius])
    south = len(verts_list) - 1
    faces: list[tuple[int, ...]] = []
    for iu in range(u_seg):
        faces.append((0, 1 + iu, 1 + (iu + 1) % u_seg))
    for iv in range(v_seg - 2):
        r0 = 1 + iv * u_seg
        r1 = 1 + (iv + 1) * u_seg
        for iu in range(u_seg):
            jn = (iu + 1) % u_seg
            faces.append((r0 + iu, r1 + iu, r1 + jn, r0 + jn))
    last = 1 + (v_seg - 2) * u_seg
    for iu in range(u_seg):
        faces.append((last + iu, south, last + (iu + 1) % u_seg))
    return np.array(verts_list, dtype=np.float64), faces


def _beam_segment(a: np.ndarray, b: np.ndarray, width: float = 0.035) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    d = b - a
    L = float(np.linalg.norm(d))
    if L < 1e-8:
        return np.zeros((0, 3)), []
    z_ax = d / L
    ref = np.array([0.0, 0.0, 1.0]) if abs(z_ax[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    x_ax = np.cross(ref, z_ax)
    x_ax /= np.linalg.norm(x_ax)
    y_ax = np.cross(z_ax, x_ax)
    hw = width * 0.5
    offs = [(-hw * x_ax - hw * y_ax), (hw * x_ax - hw * y_ax), (hw * x_ax + hw * y_ax), (-hw * x_ax + hw * y_ax)]
    pts = [a + o for o in offs] + [b + o for o in offs]
    faces = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    return np.array(pts, dtype=np.float64), faces


def _wire_box_mesh(width: float = 0.035) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    corners = np.array(
        [
            [-0.5, -0.5, -0.5], [0.5, -0.5, -0.5], [0.5, 0.5, -0.5], [-0.5, 0.5, -0.5],
            [-0.5, -0.5, 0.5], [0.5, -0.5, 0.5], [0.5, 0.5, 0.5], [-0.5, 0.5, 0.5],
        ],
        dtype=np.float64,
    )
    edges = [
        (0, 1), (1, 2), (2, 3), (3, 0),
        (4, 5), (5, 6), (6, 7), (7, 4),
        (0, 4), (1, 5), (2, 6), (3, 7),
    ]
    all_v: list[np.ndarray] = []
    all_f: list[tuple[int, ...]] = []
    off = 0
    for i, j in edges:
        v, f = _beam_segment(corners[i], corners[j], width)
        all_v.append(v)
        all_f.extend(tuple(idx + off for idx in face) for face in f)
        off += len(v)
    return np.vstack(all_v), all_f


def _wire_cylinder_mesh(segments: int = 24, width: float = 0.03) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    angles = np.linspace(0.0, 2.0 * math.pi, segments, endpoint=False)
    top = np.column_stack([0.5 * np.cos(angles), 0.5 * np.sin(angles), np.full(segments, 0.5)])
    bot = np.column_stack([0.5 * np.cos(angles), 0.5 * np.sin(angles), np.full(segments, -0.5)])
    all_v: list[np.ndarray] = []
    all_f: list[tuple[int, ...]] = []
    off = 0
    segs: list[tuple[np.ndarray, np.ndarray]] = []
    for i in range(segments):
        j = (i + 1) % segments
        segs.append((top[i], top[j]))
        segs.append((bot[i], bot[j]))
    for i in range(0, segments, max(1, segments // 4)):
        segs.append((bot[i], top[i]))
    for a, b in segs:
        v, f = _beam_segment(a, b, width)
        all_v.append(v)
        all_f.extend(tuple(idx + off for idx in face) for face in f)
        off += len(v)
    return np.vstack(all_v), all_f


def generate_primitive_mesh(
    shape: str,
    size_blender: tuple[float, float, float] = (1.0, 1.0, 1.0),
    *,
    tri_prism_profile: str = "M",
) -> tuple[np.ndarray, list[tuple[int, ...]], dict[str, Any]]:
    """Generate unit-canonical mesh scaled to `size_blender` for any of the 11 official Miliastra primitives."""
    spec = get_primitive_spec(shape)
    sname = spec["name"]
    if sname == "box":
        v, f = _box_mesh(1.0, 1.0, 1.0)
    elif sname == "sphere":
        v, f = _sphere_mesh()
    elif sname == "plane":
        v = np.array([[-0.5, -0.5, 0.0], [0.5, -0.5, 0.0], [0.5, 0.5, 0.0], [-0.5, 0.5, 0.0]], dtype=np.float64)
        f = [(0, 1, 2, 3)]
    elif sname == "tri_prism":
        v, f = _prism_mesh(3, profile=tri_prism_profile)
    elif sname == "pent_prism":
        v, f = _prism_mesh(5, profile=tri_prism_profile)
    elif sname == "tri_pyramid":
        v, f = _pyramid_mesh(3, profile=tri_prism_profile)
    elif sname == "pent_pyramid":
        v, f = _pyramid_mesh(5, profile=tri_prism_profile)
    elif sname == "cylinder":
        v, f = _cylinder_mesh()
    elif sname == "cone":
        v, f = _cone_mesh()
    elif sname == "wire_box":
        v, f = _wire_box_mesh()
    elif sname == "wire_cylinder":
        v, f = _wire_cylinder_mesh()
    else:
        raise ValueError(f"Unsupported primitive {sname!r}")

    local_scale = primitive_local_scale_from_size_blender(sname, size_blender)
    scaled_v = v * np.array(local_scale, dtype=np.float64)[np.newaxis, :]
    meta = {
        "shape": sname,
        "prefab_id": spec["prefab_id"],
        "local_scale_blender": local_scale,
        "tri_prism_profile": tri_prism_profile if sname in ("tri_prism", "pent_prism", "tri_pyramid", "pent_pyramid") else None,
        "calibrated_in_game": spec["calibrated_in_game"],
    }
    return scaled_v, f, meta


def create_primitive_part(
    name: str,
    shape: str,
    *,
    location: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rotation_euler: tuple[float, float, float] = (0.0, 0.0, 0.0),
    size: tuple[float, float, float] = (1.0, 1.0, 1.0),
    color: str | None = None,
    tri_prism_profile: str = "M",
    export_group: str = "default",
    parent_uid: str | None = None,
) -> PartRecord:
    spec = get_primitive_spec(shape)
    local_scale = primitive_local_scale_from_size_blender(spec["name"], size)
    return PartRecord(
        uid=new_uid("prt"),
        name=name,
        kind="primitive",
        parent_uid=parent_uid,
        export_group=export_group,
        location=list(location),
        rotation_euler=list(rotation_euler),
        scale=list(local_scale),
        size=list(size),
        prefab_id=spec["prefab_id"],
        shape=spec["name"],
        appearance={"color": color} if color else {},
        params={"tri_prism_profile": tri_prism_profile},
    )


def mirror_part_across_plane(
    part: PartRecord,
    *,
    axis: str = "X",
    plane_coord: float = 0.0,
    suffix: str = "_mir",
) -> PartRecord | None:
    """Mirror a PartRecord across X/Y/Z plane while respecting `skip_mirror` / non-mirrorable text flags."""
    if part.params.get("skip_mirror") or part.params.get("no_mirror_text"):
        return None
    ax_idx = {"X": 0, "Y": 1, "Z": 2}[axis.upper()]
    loc = list(part.location)
    loc[ax_idx] = 2.0 * plane_coord - loc[ax_idx]
    # Mirror orientation properly via reflection matrix (keeping det=+1 by flipping local mirror axis if symmetric)
    r = blender_euler_to_matrix(part.rotation_euler)
    s = np.eye(3, dtype=np.float64)
    s[ax_idx, ax_idx] = -1.0
    r_mir = s @ r @ s
    new_rot = list(blender_matrix_to_euler(r_mir))
    mir = PartRecord.from_dict(part.to_dict())
    mir.uid = new_uid("mir")
    mir.cloned_from_uid = part.uid
    mir.name = f"{part.name}{suffix}"
    mir.location = loc
    mir.rotation_euler = new_rot
    return mir


def reparent_group_root_preserving_world(
    parts: list[PartRecord],
    old_root_trs_native: dict[str, Any],
    new_root_trs_native: dict[str, Any],
) -> list[dict[str, Any]]:
    """Change group root (variable root) while preserving every member's exact world transform."""
    updated: list[dict[str, Any]] = []
    for p in parts:
        local_native = {
            "position": blender_to_native_pos(p.location),
            "rotation": blender_to_native_rot_deg(p.rotation_euler),
            "scale": blender_to_native_scale(p.scale),
        }
        world = compose_native_trs(old_root_trs_native, local_native)
        new_local = decompose_to_parent_native(world, new_root_trs_native)
        updated.append({"uid": p.uid, "name": p.name, "world_native": world, "new_local_native": new_local})
    return updated


def create_blender_primitive_object(
    bpy_mod: Any,
    part: PartRecord,
    *,
    collection: Any = None,
) -> Any:
    """Instantiate a primitive PartRecord as a real Blender 5.3 mesh object with canonical metadata."""
    tri_prof = str(part.params.get("tri_prism_profile", "M"))
    verts, faces, _meta = generate_primitive_mesh(part.shape or "box", tuple(part.size), tri_prism_profile=tri_prof)
    mesh = bpy_mod.data.meshes.new(f"{part.name}_Mesh")
    mesh.from_pydata(verts.tolist(), [], faces)
    mesh.update()
    obj = bpy_mod.data.objects.new(part.name, mesh)
    obj.location = tuple(part.location)
    obj.rotation_euler = tuple(part.rotation_euler)
    obj.scale = (1.0, 1.0, 1.0)  # size already baked cleanly into vertices; scale stays 1.0 for clean editing
    obj["miliastra_uid"] = part.uid
    obj["miliastra_template_id"] = int(part.prefab_id or HOST_PREFAB_ID)
    obj["miliastra_shape"] = part.shape or "box"
    target_col = collection or bpy_mod.context.scene.collection
    target_col.objects.link(obj)
    return obj
