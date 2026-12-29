"""Exact 3D coordinate transforms & parent-scale-safe reparenting math.

Canonical internal space: Blender RH Z-up meters (Euler XYZ radians: Rz @ Ry @ Rx).
Miliastra native space:   Unity LH Y-up meters (Euler ZXY degrees: Ry @ Rx @ Rz).
glTF / Three.js space:    RH Y-up meters (S_gltf = diag(-1, 1, 1) from native).

Provenance & License:
- Similarity basis transforms adapted from miliastra_scene/math3d.py (project internal) and
  Nahida-GIAStudio coordinates.py (GPL-3.0, commit 59216889c).
- Exact parent-child transform composition and inverse reparenting math (handling parent scale 0.1 vs 1.0
  without 10x drift) ported from miliastra-decoration-splitter js/transforms.js (GPL-3.0, commit 11f13de64).
- Merged the reconstruction checks from stage3_fallback/geometry.py:direct_part, the raw
  vertex measurement from Toolkit 97402a1e49f1 conversion.py, and the non-uniform-parent
  indicator from splitter 11f13de640d1 js/gil/split.js. All conversion paths use this basis.
"""
from __future__ import annotations

import math
from typing import Any, Sequence

import numpy as np

ROTATION_TOLERANCE = 1e-4


def vec3(v: Sequence[float] | dict[str, float] | None, default: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> np.ndarray:
    if v is None:
        return np.array(default, dtype=np.float64)
    if isinstance(v, dict):
        arr = np.array(
            [float(v.get("x", default[0])), float(v.get("y", default[1])), float(v.get("z", default[2]))],
            dtype=np.float64,
        )
    else:
        if len(v) != 3:
            raise ValueError(f"Expected 3-element vector, got {v!r}")
        arr = np.array([float(v[0]), float(v[1]), float(v[2])], dtype=np.float64)
    if not np.all(np.isfinite(arr)):
        raise ValueError(f"Non-finite vector component in {v!r}")
    return arr


def native_rotation_matrix(rot_deg: Sequence[float] | dict[str, float]) -> np.ndarray:
    """Miliastra/Unity ZXY Euler degrees -> 3x3 matrix Ry @ Rx @ Rz."""
    r = vec3(rot_deg)
    rx, ry, rz = (math.radians(math.remainder(float(a), 360.0)) for a in r)
    sx, cx = math.sin(rx), math.cos(rx)
    sy, cy = math.sin(ry), math.cos(ry)
    sz, cz = math.sin(rz), math.cos(rz)
    return np.array(
        [
            [cy * cz + sy * sx * sz, -cy * sz + sy * sx * cz, sy * cx],
            [cx * sz, cx * cz, -sx],
            [-sy * cz + cy * sx * sz, sy * sz + cy * sx * cz, cy * cx],
        ],
        dtype=np.float64,
    )


def matrix_to_native_euler_deg(mat: np.ndarray) -> tuple[float, float, float]:
    """Extract Unity ZXY Euler degrees (Ry @ Rx @ Rz) from a 3x3 proper rotation matrix."""
    m = np.asarray(mat, dtype=np.float64)
    cx = math.hypot(m[0, 2], m[2, 2])
    rx = math.atan2(-m[1, 2], cx)
    if cx > 1e-10:
        ry = math.atan2(m[0, 2], m[2, 2])
        rz = math.atan2(m[1, 0], m[1, 1])
    else:
        ry = math.atan2(-m[2, 0], m[0, 0])
        rz = 0.0
    return (math.degrees(rx), math.degrees(ry), math.degrees(rz))


def blender_euler_to_matrix(rot_rad: Sequence[float]) -> np.ndarray:
    """Blender XYZ Euler radians -> 3x3 matrix Rz @ Ry @ Rx."""
    r = vec3(rot_rad)
    rx, ry, rz = float(r[0]), float(r[1]), float(r[2])
    sx, cx = math.sin(rx), math.cos(rx)
    sy, cy = math.sin(ry), math.cos(ry)
    sz, cz = math.sin(rz), math.cos(rz)
    return np.array(
        [
            [cz * cy, cz * sy * sx - sz * cx, cz * sy * cx + sz * sx],
            [sz * cy, sz * sy * sx + cz * cx, sz * sy * cx - cz * sx],
            [-sy, cy * sx, cy * cx],
        ],
        dtype=np.float64,
    )


def blender_matrix_to_euler(mat: np.ndarray) -> tuple[float, float, float]:
    """Extract Blender XYZ Euler radians (Rz @ Ry @ Rx) from a 3x3 proper rotation matrix."""
    m = np.asarray(mat, dtype=np.float64)
    cy = math.hypot(m[0, 0], m[1, 0])
    ry = math.atan2(-m[2, 0], cy)
    if cy > 1e-10:
        rx = math.atan2(m[2, 1], m[2, 2])
        rz = math.atan2(m[1, 0], m[0, 0])
    else:
        rx = math.atan2(-m[1, 2], m[1, 1])
        rz = 0.0
    return (rx, ry, rz)


def _swap_yz_basis(mat: np.ndarray) -> np.ndarray:
    m = np.asarray(mat, dtype=np.float64)
    if m.shape not in ((3, 3), (4, 4)) or not np.isfinite(m).all():
        raise ValueError("坐标变换需要有限的 3×3 或 4×4 矩阵")
    axes = [0, 2, 1] if m.shape == (3, 3) else [0, 2, 1, 3]
    return m[np.ix_(axes, axes)]


blender_to_native_matrix = native_to_blender_matrix = _swap_yz_basis


def native_to_blender_pos(pos: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    p = vec3(pos)
    return (float(p[0]), float(p[2]), float(p[1]))


def blender_to_native_pos(pos: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    return native_to_blender_pos(pos)


def native_to_blender_scale(scale: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    return native_to_blender_pos(vec3(scale, (1.0, 1.0, 1.0)))


def blender_to_native_scale(scale: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    return native_to_blender_scale(scale)


def native_to_blender_rot_rad(rot_deg: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    return blender_matrix_to_euler(_swap_yz_basis(native_rotation_matrix(rot_deg)))


def blender_to_native_rot_deg(rot_rad: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    return matrix_to_native_euler_deg(_swap_yz_basis(blender_euler_to_matrix(rot_rad)))


_S_GLTF = np.diag([-1.0, 1.0, 1.0])


def native_to_gltf_pos(pos: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    p = vec3(pos)
    return (float(-p[0]), float(p[1]), float(p[2]))


def gltf_to_native_pos(pos: Sequence[float] | dict[str, float]) -> tuple[float, float, float]:
    p = vec3(pos)
    return (float(-p[0]), float(p[1]), float(p[2]))


def rotation_matrix_to_quat_xyzw(mat: np.ndarray) -> tuple[float, float, float, float]:
    m = np.asarray(mat, dtype=np.float64)
    trace = m[0, 0] + m[1, 1] + m[2, 2]
    if trace > 0.0:
        s = 2.0 * math.sqrt(trace + 1.0)
        w = 0.25 * s
        x = (m[2, 1] - m[1, 2]) / s
        y = (m[0, 2] - m[2, 0]) / s
        z = (m[1, 0] - m[0, 1]) / s
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2])
        w = (m[2, 1] - m[1, 2]) / s
        x = 0.25 * s
        y = (m[0, 1] + m[1, 0]) / s
        z = (m[0, 2] + m[2, 0]) / s
    elif m[1, 1] > m[2, 2]:
        s = 2.0 * math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2])
        w = (m[0, 2] - m[2, 0]) / s
        x = (m[0, 1] + m[1, 0]) / s
        y = 0.25 * s
        z = (m[1, 2] + m[2, 1]) / s
    else:
        s = 2.0 * math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1])
        w = (m[1, 0] - m[0, 1]) / s
        x = (m[0, 2] + m[2, 0]) / s
        y = (m[1, 2] + m[2, 1]) / s
        z = 0.25 * s
    norm = math.sqrt(x * x + y * y + z * z + w * w)
    if norm <= 0.0:
        return (0.0, 0.0, 0.0, 1.0)
    return (x / norm, y / norm, z / norm, w / norm)


def native_to_gltf_quat_xyzw(rot_deg: Sequence[float] | dict[str, float]) -> tuple[float, float, float, float]:
    r = native_rotation_matrix(rot_deg)
    return rotation_matrix_to_quat_xyzw(_S_GLTF @ r @ _S_GLTF)


def compose_native_matrix(pos: Sequence[float], rot_deg: Sequence[float], scale: Sequence[float]) -> np.ndarray:
    p = vec3(pos)
    s = vec3(scale, (1.0, 1.0, 1.0))
    r = native_rotation_matrix(rot_deg)
    m = np.eye(4, dtype=np.float64)
    m[:3, :3] = r * s[np.newaxis, :]
    m[:3, 3] = p
    return m


def decompose_native_trs(
    mat: np.ndarray, *, shear_tol: float = 2e-6, allow_negative_scale: bool = False
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    m = np.asarray(mat, dtype=np.float64)
    if (m.shape != (4, 4) or not np.isfinite(m).all()
            or not np.array_equal(m[3], [0., 0., 0., 1.])):
        raise ValueError("需要有限的 4×4 仿射矩阵，末行应为 [0,0,0,1]")
    pos = (float(m[0, 3]), float(m[1, 3]), float(m[2, 3]))
    lin = m[:3, :3]
    sx = float(np.linalg.norm(lin[:, 0]))
    sy = float(np.linalg.norm(lin[:, 1]))
    sz = float(np.linalg.norm(lin[:, 2]))
    if sx <= 1e-9 or sy <= 1e-9 or sz <= 1e-9:
        raise ValueError(f"Degenerate scale in native transform: {(sx, sy, sz)}")
    r = np.column_stack([lin[:, 0] / sx, lin[:, 1] / sy, lin[:, 2] / sz])
    det = float(np.linalg.det(r))
    if det < 0.0:
        if not allow_negative_scale:
            raise ValueError("Negative determinant (mirrored scale) cannot be losslessly stored in static Miliastra TRS")
        sx = -sx
        r[:, 0] = -r[:, 0]
    ortho_err = float(np.max(np.abs(r.T @ r - np.eye(3))))
    if ortho_err > shear_tol:
        raise ValueError(f"Shear detected in transform (ortho_err={ortho_err:.6f})")
    # Respect the measured X mirror symmetry of all four polygonal solids.
    # Float32 Blender matrices are nearly orthogonal. Extract the nearest rotation,
    # and verify both unit axes and absolute scale before trusting the Euler angles.
    u, _, vt = np.linalg.svd(r)
    ortho = u @ vt
    rot = matrix_to_native_euler_deg(ortho)
    scale = (sx, sy, sz)
    rebuilt = compose_native_matrix(pos, rot, scale)
    if (not np.allclose(r, rebuilt[:3, :3] / scale, atol=shear_tol, rtol=0)
            or not np.allclose(m, rebuilt, atol=shear_tol, rtol=shear_tol)):
        if math.hypot(ortho[0, 2], ortho[2, 2]) < 2e-7:
            rot = (math.copysign(90., -ortho[1, 2]),
                   math.degrees(math.atan2(-ortho[2, 0], ortho[0, 0])), 0.)
            rebuilt = compose_native_matrix(pos, rot, scale)
        if (not np.allclose(r, rebuilt[:3, :3] / scale, atol=shear_tol, rtol=0)
                or not np.allclose(m, rebuilt, atol=shear_tol, rtol=shear_tol)):
            raise ValueError("分解后无法还原原矩阵，请在副本中应用变换再转为网格")
    return pos, rot, scale


def blender_matrix_to_native_trs(
    matrix_world: Sequence[Sequence[float]], *, mirror_symmetric_x: bool = False
) -> dict[str, tuple[float, float, float]]:
    """Take the final evaluated world matrix, with constraints, parents and delta already applied."""
    mat = blender_to_native_matrix(matrix_world)
    if mirror_symmetric_x and np.linalg.det(mat[:3, :3]) < 0:
        mat[:3, 0] *= -1
    p, r, s = decompose_native_trs(mat)
    return {"position": p, "rotation": r, "scale": s}


def primitive_placement_from_object(obj, prim, export_transform=None, world_matrix=None):
    """Measure edited local vertices, preserving the original off-centre polygon pivot.

    Applies only if the mesh is still a translated/scaled version of the source.
    The modelling layer must check topology and shape before treating an arbitrary mesh as a primitive.
    """
    from .specs import get_primitive_spec
    spec = get_primitive_spec(prim, include_extra=True)
    if spec["category"] == "host":
        raise ValueError("空宿主不能当作可见网格")
    vertices = np.asarray([tuple(v.co) for v in obj.data.vertices], dtype=float)
    if not len(vertices) or not np.isfinite(vertices).all():
        raise ValueError(f"{obj.name} 没有有效网格顶点")
    lo, hi = vertices.min(axis=0), vertices.max(axis=0)
    unit = np.asarray(spec["unit_size_blender"])
    # A plane in the asset pack has an extraction shell of about 0.1 mm.
    if np.any((unit == 0) & ((hi - lo) > 0.0002)):
        raise ValueError("平面没有厚度，请换薄长方体")
    size = np.divide(hi - lo, unit, out=np.ones(3), where=unit > 0)
    origin = lo - np.array(spec["bounds_min_blender"]) * size
    origin[unit == 0] = ((lo + hi) * .5)[unit == 0]
    local = np.diag([*size, 1.])
    local[:3, 3] = origin
    transform = np.asarray(obj.matrix_world if world_matrix is None else world_matrix, dtype=float) @ local
    native = blender_to_native_matrix(transform)
    if export_transform is not None:
        from mathutils import Vector
        native[:3, 3] = export_transform["point"](Vector(native[:3, 3]))
        for axis in range(3):
            native[:3, axis] = export_transform["vector"](Vector(native[:3, axis]))
    if np.linalg.det(native[:3, :3]) < 0:
        native[:3, 0] *= -1
    p, r, s = decompose_native_trs(native)
    return {"position": p, "rotation": r, "scale": s, "template_id": spec["prefab_id"]}


def shear_risk(parent, local) -> bool:
    if parent is None:
        return False
    s = vec3(parent.get("scale"), (1., 1., 1.))
    return bool(np.ptp(s) > 1e-6 and not rotations_equivalent(local.get("rotation", (0., 0., 0.)), (0., 0., 0.), 1e-9))


def compose_native_trs(
    parent: dict[str, Any] | None,
    local: dict[str, Any],
) -> dict[str, tuple[float, float, float]]:
    """Exact Miliastra/Unity hierarchy composition (ported from miliastra-decoration-splitter transforms.js).

    worldPos   = parentPos + parentRot @ (parentScale * localPos)
    worldRot   = parentRot @ localRot
    worldScale = parentScale * localScale
    """
    lp = vec3(local.get("position", (0.0, 0.0, 0.0)))
    lr = native_rotation_matrix(local.get("rotation", (0.0, 0.0, 0.0)))
    ls = vec3(local.get("scale", (1.0, 1.0, 1.0)), (1.0, 1.0, 1.0))
    if parent is None:
        return {
            "position": (float(lp[0]), float(lp[1]), float(lp[2])),
            "rotation": matrix_to_native_euler_deg(lr),
            "scale": (float(ls[0]), float(ls[1]), float(ls[2])),
        }
    pp = vec3(parent.get("position", (0.0, 0.0, 0.0)))
    pr = native_rotation_matrix(parent.get("rotation", (0.0, 0.0, 0.0)))
    ps = vec3(parent.get("scale", (1.0, 1.0, 1.0)), (1.0, 1.0, 1.0))

    wp = pp + pr @ (ps * lp)
    wr = pr @ lr
    ws = ps * ls
    return {
        "position": (float(wp[0]), float(wp[1]), float(wp[2])),
        "rotation": matrix_to_native_euler_deg(wr),
        "scale": (float(ws[0]), float(ws[1]), float(ws[2])),
    }


def decompose_to_parent_native(
    world: dict[str, Any],
    parent: dict[str, Any] | None,
) -> dict[str, tuple[float, float, float]]:
    """Exact inverse of compose_native_trs — safely converts world TRS to host-local TRS for host scale 0.1 or 1.0."""
    wp = vec3(world.get("position", (0.0, 0.0, 0.0)))
    wr = native_rotation_matrix(world.get("rotation", (0.0, 0.0, 0.0)))
    ws = vec3(world.get("scale", (1.0, 1.0, 1.0)), (1.0, 1.0, 1.0))
    if parent is None:
        return {
            "position": (float(wp[0]), float(wp[1]), float(wp[2])),
            "rotation": matrix_to_native_euler_deg(wr),
            "scale": (float(ws[0]), float(ws[1]), float(ws[2])),
        }
    pp = vec3(parent.get("position", (0.0, 0.0, 0.0)))
    pr = native_rotation_matrix(parent.get("rotation", (0.0, 0.0, 0.0)))
    ps = vec3(parent.get("scale", (1.0, 1.0, 1.0)), (1.0, 1.0, 1.0))
    if np.any(np.abs(ps) < 1e-12):
        raise ValueError(f"Degenerate parent scale: {ps.tolist()}")

    inv_pr = pr.T
    lp = (inv_pr @ (wp - pp)) / ps
    lr = inv_pr @ wr
    ls = ws / ps
    return {
        "position": (float(lp[0]), float(lp[1]), float(lp[2])),
        "rotation": matrix_to_native_euler_deg(lr),
        "scale": (float(ls[0]), float(ls[1]), float(ls[2])),
    }


def world_to_host_local_native(
    world_pos: Sequence[float],
    world_rot_deg: Sequence[float],
    world_scale: Sequence[float],
    host_pos: Sequence[float] = (0.0, 0.0, 0.0),
    host_rot_deg: Sequence[float] = (0.0, 0.0, 0.0),
    host_scale: Sequence[float] = (1.0, 1.0, 1.0),
) -> dict[str, tuple[float, float, float]]:
    return decompose_to_parent_native(
        {"position": world_pos, "rotation": world_rot_deg, "scale": world_scale},
        {"position": host_pos, "rotation": host_rot_deg, "scale": host_scale},
    )


def reparent_native_local(
    local: dict[str, Any],
    from_parent: dict[str, Any] | None,
    to_parent: dict[str, Any] | None,
) -> dict[str, tuple[float, float, float]]:
    world = compose_native_trs(from_parent, local)
    return decompose_to_parent_native(world, to_parent)


def rotations_equivalent(
    rot_a_deg: Sequence[float] | dict[str, float],
    rot_b_deg: Sequence[float] | dict[str, float],
    tol: float = ROTATION_TOLERANCE,
) -> bool:
    ma = native_rotation_matrix(rot_a_deg)
    mb = native_rotation_matrix(rot_b_deg)
    return float(np.max(np.abs(ma - mb))) <= tol


def eval_blender_matrix_with_delta(
    location: Sequence[float],
    rotation_euler: Sequence[float],
    scale: Sequence[float],
    delta_location: Sequence[float] = (0.0, 0.0, 0.0),
    delta_rotation_euler: Sequence[float] = (0.0, 0.0, 0.0),
    delta_scale: Sequence[float] = (1.0, 1.0, 1.0),
) -> np.ndarray:
    """Compute Blender's object local matrix including delta_location/delta_rotation_euler/delta_scale.

    Blender combines delta transforms as:
      loc = delta_location + location
      rot = R(delta_rotation) @ R(rotation)
      scl = delta_scale * scale
    """
    loc = vec3(location) + vec3(delta_location)
    r_tot = blender_euler_to_matrix(delta_rotation_euler) @ blender_euler_to_matrix(rotation_euler)
    s_tot = vec3(scale, (1.0, 1.0, 1.0)) * vec3(delta_scale, (1.0, 1.0, 1.0))
    m = np.eye(4, dtype=np.float64)
    m[:3, :3] = r_tot * s_tot[np.newaxis, :]
    m[:3, 3] = loc
    return m
