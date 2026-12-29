"""NahidaGIAStudio 59216889c06b backend/core/scene.py transform_nodes, GPL-3.0.

Blender uses Z-up. Keep full precision until Blender consumes the matrix. A
group is seated once, by the lowest evaluated vertex of its whole subtree.
"""
from __future__ import annotations

import math

from mathutils import Matrix
import numpy as np

from ...project.transaction import vec3
from ..appearance import strict_bool
from ..math3d import blender_euler_to_matrix


def vector(value, label, default=(0., 0., 0.), *, scale=False):
    if scale and type(value) in (float, int):
        value = [value] * 3
    values = vec3(default if value is None else value, label)
    if scale and any(n < .001 or n > 10000. for n in values):
        raise ValueError("缩放必须在 0.001 至 10000 之间")
    if any(abs(n) > 1_000_000 for n in values):
        raise ValueError(f"{label} 超出可处理范围")
    return np.array(values, dtype=float)


def around(pivot, rotation, translation, scale=None):
    """Scale about the common pivot, rotate about it, then translate by a world offset."""
    matrix = np.eye(4)
    linear = rotation if scale is None else rotation @ np.diag(scale)
    matrix[:3, :3] = linear
    matrix[:3, 3] = pivot - linear @ pivot + translation
    return matrix


def steps(count, pivot, delta, angle):
    """Yield only the copies. The original is k=0 and is never transformed by this loop."""
    step_matrix = blender_euler_to_matrix(np.radians(angle))
    accumulated = np.eye(3)
    for step in range(1, count):
        accumulated = step_matrix @ accumulated
        yield around(np.asarray(pivot, float), accumulated, np.asarray(delta, float) * step)


def parameters(request, parts):
    average = np.mean([p.location for p in parts], axis=0)
    pivot = vector(request.get('pivot'), "支点", average.tolist())
    delta = vector(request.get('translate'), "位移")
    angle = vector(request.get('rotate'), "旋转")
    scale = vector(request.get('scale'), "倍率", (1.,)*3, scale=True)
    transform = around(pivot, blender_euler_to_matrix(np.radians(angle)), delta, scale)
    ground = request.get('groundZ', request.get('groundY', request.get('ground_y')))
    if ground is None:
        ground = 0.
    if type(ground) not in (int, float) or not math.isfinite(ground) or abs(ground) > 1_000_000:
        raise ValueError("地面高度必须是绝对值不超过一百万的有限数值")
    try:
        align = strict_bool(request.get('alignToGround', request.get('align_to_ground', False)), '贴地')
    except ValueError as exc:
        raise ValueError("贴地参数必须是布尔值，请传 true 或 false") from exc
    return pivot, transform, ground if align else None


def array_parameters(request):
    raw = request.get('array')
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("array 必须是对象")
    unknown = set(raw) - {'count', 'stepPosition', 'stepRotation'}
    if unknown:
        raise ValueError(f"阵列参数无法识别 {sorted(unknown)}")
    count = raw.get('count', 1)
    if type(count) is not int or count < 1:
        raise ValueError("array.count 表示新增份数，至少为 1")
    if request.get('cmd') == 'scene_transform' and count > 100:
        raise ValueError("兼容接口 array.count 请填写 1 至 100。更多份请用 transform_nodes")
    return (count + 1, vector(raw.get('stepPosition'), "阵列步长"),
            vector(raw.get('stepRotation'), "每步旋转"))


def target_matrices(plan, ids, transform, ground):
    """Collect evaluated minimum heights. Unknown supports cannot be treated as zero-height points."""
    from ...io.exchange import vertices
    transformed = {}
    for uid in ids:
        members = list(plan.h.descendants(uid, include_self=True))
        matrix = transform.copy()
        if ground is not None:
            low = math.inf
            for k in members:
                obj = plan.obs[k]
                if plan.h.part(k).kind == 'group':
                    continue
                if obj.type != 'MESH':
                    raise ValueError(f"{obj.name} 缺少实际网格，不能确认贴地高度")
                ev = obj.evaluated_get(plan.graph)
                raw = vertices(ev.data)
                if not len(raw):
                    raise ValueError(f"{obj.name} 没有可用于贴地的顶点")
                world = transform @ np.asarray(ev.matrix_world, dtype=float)
                lowest = float(np.min(raw @ world[2, :3] + world[2, 3]))
                if not math.isfinite(lowest):
                    raise ValueError(f"{obj.name} 的网格高度无效")
                low = min(low, lowest)
            if not math.isfinite(low):
                raise ValueError(f"{plan.h.part(uid).name} 里没有可用于贴地的网格")
            matrix[2, 3] += ground - low
        result = Matrix(matrix)
        for k in members:
            transformed[k] = result
    _check_mirror_axes(plan, transformed)
    return transformed


def _check_mirror_axes(plan, changes):
    """An unselected external mirror may keep half of the model at the original coordinates."""
    for uid, delta in changes.items():
        obj = plan.obs[uid]
        for modifier in obj.modifiers:
            if modifier.type != 'MIRROR' or not modifier.show_viewport or not modifier.mirror_object:
                continue
            ref = modifier.mirror_object
            other = changes.get(ref.get('qx_id'))
            if other is delta:
                continue
            old = np.asarray(ref.evaluated_get(plan.graph).matrix_world, dtype=float)
            expected = np.asarray(delta) @ old
            actual = np.asarray(other) @ old if other is not None else old
            if abs(np.linalg.det(actual)) < 1.e-10 or abs(np.linalg.det(expected)) < 1.e-10:
                raise ValueError(f"{obj.name} 的镜像参照倍率无效")
            for axis, used in enumerate(modifier.use_axis):
                if not used:
                    continue
                flip = np.eye(4)
                flip[axis, axis] = -1.
                desired = expected @ flip @ np.linalg.inv(expected)
                result = actual @ flip @ np.linalg.inv(actual)
                if not np.allclose(desired, result, rtol=1.e-6, atol=2.e-6):
                    raise ValueError(f"{obj.name} 的镜像参照 {ref.name} 没有一起变换，请把参照一并选中或挂入组内")

