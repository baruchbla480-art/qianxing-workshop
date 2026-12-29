"""BOSL2 七类基础形状的锚点、包围尺寸与棱线路径。

移植自 BelfrySCAD/BOSL2 attachments.scad 中的 _attach_geom_size、
_attach_geom_edge_path、_three_edge_corner_dir、_find_anchor、
_force_anchor_2d、_compute_spin。向量、旋转、采样和椭圆分别按
vectors.scad、affine.scad、utility.scad、shapes2d.scad 计算。
Copyright (c) 2017-2019, Revar Desmera. All rights reserved.
BSD-2-Clause，许可条款和免责声明见 ../../workshape/BOSL2-BSD.txt。
"""
import math

import numpy as np


_EPS = 1e-9
_RIGHT, _BACK, _UP = np.eye(3)
_ORIGIN = np.zeros(3)
_ZERO2 = np.zeros(2)


def _approx(a, b=0.):
    return bool(np.all(np.abs(np.asarray(a) - b) <= _EPS))


def _norm(v):
    return float(np.linalg.norm(v))


def _unit(v, fallback=None):
    v = np.asarray(v, dtype=float)
    length = _norm(v)
    if length < _EPS:
        if fallback is None:
            raise ValueError('零向量不能确定方向。')
        return np.asarray(fallback, dtype=float)
    return v / length


def _xyz(v):
    """point3d 的默认补零规则。"""
    point = np.zeros(3)
    point[:min(3, len(v))] = v[:3]
    return point


def _at(xy, z):
    return np.array([xy[0], xy[1], z], dtype=float)


def _radii(value, dimensions):
    if np.isscalar(value):
        return np.full(dimensions, value, dtype=float)
    return np.asarray(value, dtype=float)


def _angle(a, b):
    length = _norm(a) * _norm(b)
    if not length:
        raise ValueError('零向量没有夹角。')
    return math.degrees(math.acos(max(-1., min(1., float(a @ b) / length))))


def _sincos(degrees):
    # OpenSCAD 直角的零分量必须精确保留，随后会用它区分面、棱、角。
    q = round(degrees / 90)
    r = math.radians(degrees - q * 90)
    s, c = math.sin(r), math.cos(r)
    return ((s, c), (c, -s), (-s, -c), (-c, s))[q % 4]


def _turn(axis, degrees):
    axis = _unit(axis)
    x, y, z = axis
    s, c = _sincos(degrees)
    cross = np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])
    return c * np.eye(3) + (1 - c) * np.outer(axis, axis) + s * cross


def _align(source, target):
    """affine3d_rot_from_to 与 vector_axis，包括共线时选择的备用旋转轴。"""
    a, b = _unit(source), _unit(target)
    if _approx(a, b):
        return np.eye(3)
    if a[2] == b[2] == 0:
        da = math.degrees(math.atan2(a[1], a[0]))
        db = math.degrees(math.atan2(b[1], b[0]))
        return _turn(_UP, db - da)
    # vector_axis 在输入已归一化时仍按自身的 1e-6 阈值处理平行和反平行。
    v, w = _unit(a), _unit(b)
    if _norm(v - w) <= 1e-6 or _norm(v + w) <= 1e-6:
        w = _UP if _norm(np.abs(w) - _UP) > 1e-6 else _RIGHT
    return _turn(np.cross(v, w), _angle(a, b))


def _spin(direction, desired):
    native = _align(_UP, direction) @ _BACK
    tangent = desired - (desired @ direction) * direction
    if _approx(tangent):
        raise ValueError('旋转朝向与锚点方向平行。')
    angle = _angle(native, tangent)
    return -angle if np.cross(native, tangent) @ direction < 0 else angle


def _bisect(v1, v2):
    a, b = _unit(v1), _unit(v2)
    if _approx(a, -b):
        raise ValueError('相反的面法向没有唯一的夹角平分线。')
    return _unit(a + b)


def _corner_dir(faces):
    # 两个平面都过原点。plane_intersection 的方向为有序法向叉积。
    first = _bisect(faces[0], faces[2])
    second = _bisect(faces[1], faces[2])
    p1 = _unit(_turn(-_BACK, 90) @ first)
    p2 = _unit(_turn(-_RIGHT, -90) @ second)
    line = np.cross(p1, p2)
    if _approx(_norm(line)):
        raise ValueError('棱角的两个平分面没有唯一交线。')
    return _unit(line, _UP)


def _planar(a):
    if a[1] and a[2]:
        raise ValueError('二维形状的锚点必须有一个为零的 Y 或 Z 分量。')
    return a[[0, 2]] if not a[1] else a[:2]


def _grid(a):
    if not np.array_equal(a, np.sign(a)):
        raise ValueError('棱柱、棱台或梯形的锚点和棱分量只能是 -1、0 或 1。')


def _info(result, override, native=None):
    # None 沿用原始信息，空字典明确删除它。
    info = native if override[3] is None else override[3]
    if info is not None and not isinstance(info, dict):
        raise ValueError('锚点附加信息应为字典。')
    if info:
        result.append(info)
    return result


def _lerp(a, b, t):
    return (1 - t) * a + t * b


def _ends(xy, bottom, top, shift, h):
    return _at(bottom * xy / 2, -h / 2), _at(top * xy / 2 + shift, h / 2)


def _side_normal(axis, xy, edge, h):
    target = np.array([0., 0., max(.01, h)])
    target[axis] = edge[axis]
    normal = np.zeros(3)
    normal[axis] = xy[axis]
    return _unit(_align(_UP, target) @ normal, _UP)


def _edge_ends(xy, bottom, top, shift, h, edge):
    right = np.array([xy[1], -xy[0]])
    left = -right
    lo, hi = _ends(right, bottom, top, shift, h)
    first = _side_normal(0 if right[0] else 1, right, hi - lo, h)
    # 保持 attachments.scad 原来的 vec2 计算，分支看 raxy2.y，倾斜量取 edge。
    second = _side_normal(0 if left[1] else 1, left, edge, h)
    return [first.tolist(), second.tolist()]


def _prism(anchor, g, cp, offset, override):
    _grid(anchor)
    raw = np.maximum(g[1], 0.)
    bottom, h = raw[:2], raw[2]
    top = np.maximum(g[2], 0.)
    shift, axis = np.asarray(g[3], dtype=float), _xyz(g[4])
    local = _align(axis, _UP)
    world = _align(_UP, axis)
    a = local @ anchor
    xy, z = a[:2], a[2]
    lo, hi = _ends(xy, bottom, top, shift, h)
    edge = hi - lo
    degenerate = (np.abs(xy).sum() == 1 and
                  (not lo[:2].any() or not (top * xy / 2).any()))
    faces = [_side_normal(i, xy, edge, h) for i in (0, 1) if xy[i]]
    if z and not degenerate:
        faces.append(_unit(_UP * z, _UP))
    if z and degenerate:
        # 退化端的另一面由对侧斜棱决定。先移回上端中心再作镜像。
        n = _unit(_xyz(xy))
        mirror = np.eye(3) - 2 * np.outer(n, n)
        delta = _xyz(shift)
        other = delta + mirror @ (hi - delta) - mirror @ lo
        faces.extend(_side_normal(i, -xy, other, h) for i in (1, 0) if xy[i])
    is_center = not a.any()
    if is_center:
        direction = _UP
    elif len(faces) == 1:
        direction = world @ _unit(faces[0], _UP)
    elif len(faces) == 2:
        direction = world @ _bisect(*faces)
    else:
        direction = world @ (_corner_dir(faces) * z)
    pos = world @ (cp + _lerp(lo, hi, (z + 1) / 2) + local @ offset)
    if override[0] is not None:
        pos = np.asarray(override[0], dtype=float)
    if override[1] is not None:
        direction = np.asarray(override[1], dtype=float)
    native = None
    if len(faces) == 2:
        along = world @ _unit(np.cross(*faces))
        length = _norm(edge) if z == 0 else abs(float((top if z > 0 else bottom)[::-1] @ xy))
        ends = ([(-_UP).tolist(), _UP.tolist()] if z == 0 else
                _edge_ends(xy, bottom, top, shift, h, edge))
        native = dict(edge_angle=180 - _angle(*faces), edge_length=length, vec=ends)
        if degenerate:
            desired = _unit(((_BACK + _RIGHT) @ along) * along)
        elif not _approx(along[2]):
            desired = along if along[2] > 0 else -along
        else:
            outward = _unit(np.cross(_UP, along))
            radial = _unit(_xyz(direction[:2])) * anchor[2]
            desired = along if _approx(outward, radial) else -along
    else:
        desired = _BACK if np.array_equal(np.abs(direction), _UP) else _UP
    spin = _spin(direction, desired) if override[2] is None else override[2]
    return _info([anchor.tolist(), pos.tolist(), direction.tolist(), spin], override, native)


def _ellipse_hit(r, ray):
    """射线与端椭圆的交点、对射线角度求得的顺时针切向量，保留导数的模长。"""
    if _approx(ray) or not r.any():
        return _ZERO2, _ZERO2
    dx, dy = _unit(ray)
    rx, ry = r
    den = dx * dx * ry * ry + dy * dy * rx * rx
    if not rx:
        point = np.array([0., np.sign(dy) * ry if _approx(dx) else 0.])
    elif not ry:
        point = np.array([np.sign(dx) * rx if _approx(dy) else 0., 0.])
    else:
        point = (rx * ry / math.sqrt(den)) * np.array([dx, dy])
    tangent = (_ZERO2 if not den else
               np.array([point[1] * rx * rx, -point[0] * ry * ry]) / den)
    return point, tangent


def _conoid(anchor, g, cp, offset, oang, override):
    r1, r2 = _radii(g[1], 2), _radii(g[2], 2)
    h, shift, axis = g[3], np.asarray(g[4], dtype=float), _xyz(g[5])
    local, world = _align(axis, _UP), _align(_UP, axis)
    a = local @ anchor
    xy, z = a[:2], a[2]
    if z != np.sign(z):
        raise ValueError('柱体或锥体锚点的轴向分量只能是 -1、0 或 1。')
    u = (z + 1) / 2
    bot, tb = _ellipse_hit(r1, xy)
    top, tt = _ellipse_hit(r2, xy)
    lo, hi = _at(bot, -h / 2), _at(top + shift, h / 2)
    tangent = _xyz(_lerp(tb, tt, u))
    pos = world @ (cp + _lerp(lo, hi, u) + local @ offset)
    side = _unit(np.cross(hi - lo, tangent), _xyz(_unit(xy, _ZERO2)))
    vertical = _unit(_UP * z, _UP)
    apex = (z == -1 and not r1.any()) or (z == 1 and not r2.any())
    if _approx(xy) or apex:
        normal = vertical
    elif _approx(z):
        normal = side
    else:
        normal = _unit(side + vertical, _UP)
    direction = world @ normal if a.any() else _UP
    # 原文用未覆盖的法向求自旋，然后分别接受三个覆盖值。
    if override[2] is not None:
        spin = override[2]
    elif apex:
        spin = _spin(direction, _BACK if np.array_equal(np.abs(direction), _UP) else _UP)
    elif z and not _approx(xy):
        spin = _spin(direction, world @ (tangent * z))
    elif not z and _norm(a) > _EPS:
        spin = _spin(direction, _BACK if _approx(direction, _UP) or _approx(direction, -_UP) else _UP)
    else:
        spin = oang
    return _info([anchor.tolist(), pos.tolist() if override[0] is None else override[0],
                  direction.tolist() if override[1] is None else override[1], spin], override)


def _spheroid(anchor, g, cp, offset):
    radii = _radii(g[1], 3)
    a = _unit(anchor, _ORIGIN)
    present = radii != 0
    outside = np.any((~present) & (a != 0))
    den = _norm(a[present] / radii[present])
    surface = _ORIGIN if outside or not den else a / den
    gradient = np.zeros(3)
    gradient[present] = surface[present] / np.square(radii[present])
    direction = _unit(gradient, _unit(a, _UP))
    spin = 0. if _approx(direction[:2]) else math.degrees(math.atan2(direction[1], direction[0])) + 90
    return [a.tolist(), (cp + surface + offset).tolist(), direction.tolist(), spin]


def _trapezoid(anchor, g, cp, offset, override):
    _grid(anchor)
    a = _planar(anchor)
    x, y = a
    width, depth = g[1]
    front = np.array([width * x / 2, -depth / 2])
    rear = np.array([g[2] * x / 2 + g[3], depth / 2])
    pos = override[0]
    if pos is None:
        pos = (cp[:2] + _lerp(front, rear, (y + 1) / 2) + offset[:2]).tolist()
    if _approx(rear, front):
        side = _RIGHT * x
    else:
        side = _unit([rear[1] - front[1], front[0] - rear[0], 0.]) * x
    direction = override[1]
    if direction is None:
        if not y:
            direction = (_BACK if not x else side).tolist()
        elif not x:
            direction = (_BACK * y).tolist()
        else:
            direction = _unit((side + _BACK * y) / 2, _BACK * y).tolist()
    # 梯形的原始分支固定输出 0，和椭圆允许覆盖自旋的行为不同。
    return _info([a.tolist(), pos, direction, 0.], override)


def _ellipse(anchor, g, cp, offset, override):
    a = _unit(_planar(anchor), _ZERO2)
    rx, ry = _radii(g[1], 2)
    small = _approx(min(rx, ry))
    if _approx(a[0]):
        hit = np.array([0., np.sign(a[1]) * ry])
    else:
        slope = a[1] / a[0]
        px = (0. if small else
              np.sign(a[0]) * math.sqrt(1 / (1 / (rx * rx) + slope * slope / (ry * ry))))
        hit = np.array([px, slope * px])
    if small:
        direction = _BACK if _approx(_norm(a)) else a
    else:
        direction = _unit([ry / rx * hit[0], rx / ry * hit[1]], _BACK)
    return _info([a.tolist(), (cp[:2] + offset[:2] + hit).tolist() if override[0] is None else override[0],
                  direction.tolist() if override[1] is None else override[1],
                  0. if override[2] is None else override[2]], override)


def find(anchor, g, cp, offset, oang, override):
    """解析已遮去零分量偏移的向量锚点。名锚点和覆盖表由外层按原接口解析。"""
    kind = g[0]
    a, cp, offset = _xyz(anchor), _xyz(cp), _xyz(offset)
    if kind == 'prismoid':
        return _prism(a, g, cp, offset, override)
    if kind == 'conoid':
        return _conoid(a, g, cp, offset, oang, override)
    if kind == 'spheroid':
        return _spheroid(a, g, cp, offset)
    if kind == 'trapezoid':
        return _trapezoid(a, g, cp, offset, override)
    if kind == 'ellipse':
        return _ellipse(a, g, cp, offset, override)
    if kind == 'point':
        a = _unit(a, _ORIGIN)
        return [a.tolist(), (cp + offset).tolist(), _unit(a, _UP).tolist(), oang]
    if kind == 'point2d':
        a = _unit(_planar(a), _ZERO2)
        return [a.tolist(), (cp[:2] + offset[:2]).tolist(), _unit(a, _BACK).tolist(), oang]
    raise ValueError('未知的基础锚点几何类型：' + str(kind))


def size(g):
    """_attach_geom_size。返回世界坐标轴包围尺寸，二维形状只返回两个分量。"""
    kind = g[0]
    if kind == 'point':
        return [0., 0., 0.]
    if kind == 'point2d':
        return [0., 0.]
    if kind == 'prismoid':
        raw = np.maximum(g[1], 0.)
        top, shift = np.maximum(g[2], 0.), np.asarray(g[3], dtype=float)
        world = _align(_UP, _xyz(g[4]))
        corners = [world @ _at(half * (x, y) + delta, z)
                   for half, delta, z in ((raw[:2] / 2, _ZERO2, -raw[2] / 2),
                                          (top / 2, shift, raw[2] / 2))
                   for x in (-1, 1) for y in (-1, 1)]
        return np.ptp(corners, axis=0).tolist()
    if kind == 'conoid':
        r1, r2 = _radii(g[1], 2), _radii(g[2], 2)
        world = _align(_UP, _xyz(g[5]))
        bottom = world @ _at(_ZERO2, -g[3] / 2)
        top = world @ _at(g[4], g[3] / 2)
        # 沿每根世界轴直接求两端椭圆的投影半径，尺寸不受棱线分段数影响。
        rb = np.linalg.norm(world[:, :2] * r1, axis=1)
        rt = np.linalg.norm(world[:, :2] * r2, axis=1)
        return (np.maximum(bottom + rb, top + rt) - np.minimum(bottom - rb, top - rt)).tolist()
    if kind == 'spheroid':
        return (2 * _radii(g[1], 3)).tolist()
    if kind == 'trapezoid':
        w, d = g[1]
        return [max(w / 2, g[3] + g[2] / 2) - min(-w / 2, g[3] - g[2] / 2), abs(d)]
    if kind == 'ellipse':
        return (2 * _radii(g[1], 2)).tolist()
    raise ValueError('未知的基础锚点几何类型：' + str(kind))


def _prism_edge(g, edge):
    # 棱线路径取原始尺寸。原版只在 find 和 size 中将负尺寸截到零。
    raw = np.asarray(g[1], dtype=float)
    base, h = raw[:2], raw[2]
    top, shift = np.asarray(g[2], dtype=float), np.asarray(g[3], dtype=float)

    def endpoint(default):
        v = np.where(edge != 0, edge, default)
        u = (v[2] + 1) / 2
        xy = _lerp(base, top, u) * v[:2] / 2 + shift * u
        return _at(xy, v[2] * h / 2)

    p1, p2 = endpoint(-1.), endpoint(1.)
    center = (p1 + p2) / 2
    bottom_point, top_point = _ends(edge[:2], base, top, shift, h)
    delta = top_point - bottom_point
    normals = []
    if edge[0]:
        x_angle = math.degrees(math.atan2(h, delta[0]))
        normals.append(_turn(_BACK, 90 - x_angle) @ (np.sign(edge[0]) * _RIGHT))
    if edge[1]:
        y_angle = math.degrees(math.atan2(h, delta[1]))
        normals.append(_turn(_RIGHT, y_angle - 90) @ (np.sign(edge[1]) * _BACK))
    if edge[2]:
        normals.append(np.sign(edge[2]) * _UP)
    if len(normals) < 2:
        raise ValueError('变换到局部轴后无法确定棱两边的面。')
    tangent = _unit(np.cross(_unit(normals[1]), _unit(normals[0])), _unit(p2 - p1, _RIGHT))
    half = tangent * (_norm(p2 - p1) / 2)
    return np.array([center - half, center + half]), np.array([normals])


def _segments(radius, fn=0, fa=12., fs=2., fe=None):
    """utility.scad 的整圆 segs，默认取 OpenSCAD 未设置特殊变量时的分段。"""
    if fn > 0:
        return max(fn, 3)
    r = abs(radius) if math.isfinite(radius) else 0.
    if fe is not None and math.isfinite(fe) and fe >= 1 / 1048576:
        if not r or fe / r >= .1909830056:
            return 5
        by_error = 180 / math.degrees(math.acos(1 - fe / r))
        return math.ceil(min(max(5, min(360 / .01, math.tau * r / .01)), by_error))
    return math.ceil(max(5, min(360 / fa, math.tau * r / fs)))


def _ring(radii, sides, shift, z):
    # 对应 ellipse(r=..., $fn=sides) 的默认内接、非均匀周长、顺时针路径。
    if np.any(radii <= 0):
        raise ValueError('按椭圆生成圆周棱线时，两端的各分量半径都必须为正。')
    angles = np.array([_sincos(360 - i * 360 / sides) for i in range(sides)])
    result = np.empty((sides, 3))
    result[:, :2] = angles[:, ::-1] * radii + shift
    result[:, 2] = z
    return result


def _unit_rows(vectors):
    lengths = np.linalg.norm(vectors, axis=1)
    if np.any(lengths < _EPS):
        raise ValueError('棱线中存在无法确定法向的退化线段。')
    return vectors / lengths[:, None]


def _conoid_edge(g, edge):
    r1, r2 = _radii(g[1], 2), _radii(g[2], 2)
    h, shift = g[3], np.asarray(g[4], dtype=float)
    sides = _segments(max(float(r1.max()), float(r2.max())))
    top = _ring(r2, sides, shift, h / 2)
    bottom = _ring(r1, sides, _ZERO2, -h / 2)
    if edge[2] < 0:
        path, other = bottom, top
        center = _at(_ZERO2, -h / 2)
    else:
        path, other = top, bottom
        center = _at(shift, h / 2)
    # 每段的两个向量都在同一对弦中点上计算，不能用光滑椭圆的法向代替。
    here = (path + np.roll(path, -1, axis=0)) / 2
    there = (other + np.roll(other, -1, axis=0)) / 2
    inward = _unit_rows(center - here)
    across = _unit_rows(there - here)
    perpendicular = _unit_rows(np.cross(inward, across))
    normals = np.stack((np.cross(perpendicular, across), np.cross(inward, perpendicular)), axis=1)
    if not _approx(path[0], path[-1]):
        path = np.vstack((path, path[0]))
    if edge[2] > 0:
        return path[::-1], normals[::-1]
    return path, normals


def edge_path(g, edge):
    """返回 [局部路径, 各段对应的面法向, 4×4 后变换]。其它形状没有这种棱线。"""
    values = np.asarray(edge)
    if (values.ndim != 1 or not len(values) or values.dtype.kind not in 'iuf'
            or any(isinstance(c, (bool, np.bool_)) for c in edge) or not np.isfinite(values).all()):
        raise ValueError('棱方向需要有限数值向量。')
    kind = g[0]
    if kind not in ('prismoid', 'conoid'):
        return None
    # 和 _find_anchor 一样，先按输入分量舍去偏移，再转到局部轴。
    offset = _xyz(g[-2])
    for i, value in enumerate(values[:3]):
        if value == 0:
            offset[i] = 0.
    a = _xyz(values)
    if kind == 'prismoid':
        _grid(a)
        if np.count_nonzero(a) != 2:
            raise ValueError('棱柱和棱台的棱方向必须恰好有两个非零分量。')
        axis = _xyz(g[4])
    else:
        if abs(a[2]) != 1:
            raise ValueError('柱体或锥体的棱方向 Z 分量只能为 -1 或 1。')
        axis = _xyz(g[5])
    local = _align(axis, _UP)
    path, normals = (_prism_edge if kind == 'prismoid' else _conoid_edge)(g, local @ a)
    # 原程序的 m = rot(from=UP,to=axis) * move(offset)。路径中点由端点给出。
    matrix = np.eye(4)
    matrix[:3, :3] = _align(_UP, axis)
    matrix[:3, 3] = matrix[:3, :3] @ (local @ offset)
    return [path.tolist(), normals.tolist(), matrix.tolist()]
