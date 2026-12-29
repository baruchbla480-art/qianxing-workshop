"""BOSL2 的 VNF、区域和挤出区域锚点。Copyright (c) 2017-2019, Revar Desmera.
All rights reserved. BSD-2-Clause，许可全文见 ../../workshape/BOSL2-BSD.txt。
来源为 attachments.scad 的 _get_cp、_attach_geom_size、_find_anchor、_compute_spin，
以及 geometry.scad、regions.scad、vnf.scad、math.scad、affine.scad 中的依赖。
沿用 BOSL2 的顺时针外表面、以度计的角度和分量绝对误差。
"""
from __future__ import annotations

from itertools import chain, product
import math

import numpy as np

_EPS = 1.e-9
_HIT_EPS = 1./2048
_RIGHT, _BACK, _UP = np.eye(3)
_ZERO = np.zeros(3)
_VNF = ('vnf_extent', 'vnf_isect')
_REGION = ('rgn_extent', 'rgn_isect')
_EXTRUSION = ('extrusion_extent', 'extrusion_isect')


def _near(a, b, eps=_EPS):
    return bool(np.all(np.abs(a-b) <= eps))


def _unit(value, fallback=None):
    length = np.linalg.norm(value)
    if length < _EPS:
        if fallback is None:
            raise ValueError('无法从零向量计算锚点朝向')
        return fallback
    return value / length


def _angle(a, b):
    scale = np.linalg.norm(a)*np.linalg.norm(b)
    if not scale:
        raise ValueError('零长度边不能确定夹角')
    return math.degrees(math.acos(max(-1., min(1., float((a @ b)/scale)))))


def _theta(p):
    return math.degrees(math.atan2(p[1], p[0]))


def _trig(degrees):
    # OpenSCAD 的整直角不带 cos(90°) 的舍入尾数，正负 180° 的取向依赖这一点。
    if degrees % 90. == 0.:
        return ((1., 0.), (0., 1.), (-1., 0.), (0., -1.))[int(degrees/90.) % 4]
    a = math.radians(degrees)
    return math.cos(a), math.sin(a)


def _rotation(src, dst):
    """affine3d_rot_from_to 和 vector_axis，包括反向及近似平行时的轴选择。"""
    a, b = _unit(src), _unit(dst)
    if _near(a, b):
        return np.eye(3)
    if a[2] == 0. and b[2] == 0.:
        c, s = _trig(_theta(b)-_theta(a))
        return np.array([[c, -s, 0.], [s, c, 0.], [0., 0., 1.]])
    ref = b
    if min(np.linalg.norm(a-b), np.linalg.norm(a+b)) <= 1.e-6:
        ref = _UP if np.linalg.norm(np.abs(b)-_UP) > 1.e-6 else _RIGHT
    axis = _unit(np.cross(a, ref))
    x, y, z = axis
    c, s = _trig(_angle(a, b))
    return (np.eye(3)*c + np.outer(axis, axis)*(1.-c) +
            np.array([[0., -z, y], [z, 0., -x], [-y, x, 0.]])*s)


def _spin(direction, target, backup=None):
    native = _rotation(_UP, direction) @ _BACK
    projected = target - (target @ direction)*direction
    if _near(projected, _ZERO) and backup is not None:
        projected = backup - (backup @ direction)*direction
    if _near(projected, _ZERO):
        raise ValueError('旋角的参考向量与锚点朝向平行')
    sign = -1 if np.cross(native, projected) @ direction < 0 else 1
    return sign * _angle(native, projected)


def _cross2(a, b):
    return a[..., 0]*b[..., 1] - a[..., 1]*b[..., 0]


def _vnf(data):
    if not isinstance(data, (list, tuple)) or len(data) != 2:
        raise ValueError('VNF 需要顶点表和面索引表')
    points, faces = data
    if not len(points) and not len(faces):
        return np.empty((0, 3)), []
    vertices = np.asarray(points, dtype=float)
    if (vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) < 3 or
            not np.isfinite(vertices).all()):
        raise ValueError('VNF 需要有限的三维顶点')
    count = len(vertices)
    for face in faces:
        if len(face) < 3 or any(type(i) is not int or not 0 <= i < count for i in face):
            raise ValueError('VNF 的面需要至少三个有效顶点编号')
    return vertices, faces


def _region(data):
    if not len(data):
        raise ValueError('需要非空二维区域')
    if len(data[0]) and np.isscalar(data[0][0]):
        data = [data]
    paths = [np.asarray(p, dtype=float) for p in data]
    if any(p.ndim != 2 or len(p) < 3 or p.shape[1] != 2 or not np.isfinite(p).all() for p in paths):
        raise ValueError('每条轮廓需要至少三个有限的二维点')
    return paths


def _point_in_polygon(p, poly, eps=_EPS):
    """BOSL2 偶奇规则，边界单独返回 0。"""
    if len(poly) < 3:
        raise ValueError('轮廓没有足够的顶点')
    if np.any(p < poly.min(0)-eps) or np.any(p > poly.max(0)+eps):
        return -1
    a = poly - p
    b = np.roll(a, -1, axis=0)
    d = b-a
    lengths = np.linalg.norm(d, axis=1)
    t = np.divide(-np.sum(a*d, axis=1), lengths**2, out=np.zeros(len(poly)), where=lengths > eps)
    if np.any((lengths > eps) & (np.abs(_cross2(a, d)) <= eps*lengths) &
              (t >= -eps) & (t <= 1.+eps)):
        return 0
    crosses = (b[:, 1] > eps) != (a[:, 1] > eps)
    x = a[crosses, 0] - a[crosses, 1]*d[crosses, 0]/d[crosses, 1]
    return 1 if np.count_nonzero(x > -eps) % 2 else -1


def _clockwise(poly):
    i = int(np.lexsort((poly[:, 1], poly[:, 0]))[0])
    return _cross2(poly[(i+1) % len(poly)]-poly[i], poly[i-1]-poly[i]) < 0.


def _polygon_center(poly, normal=None):
    """以首点为扇心保留有向权重，凹多边形的外部三角形需相互抵消。"""
    a, b = poly[1:-1]-poly[0], poly[2:]-poly[0]
    weights = _cross2(b, a) if normal is None else np.cross(b, a) @ normal
    total = float(weights.sum())
    if abs(total) <= _EPS:
        raise ValueError('多边形有向面积为零，无法计算重心')
    return (weights @ (poly[0]+poly[1:-1]+poly[2:])) / (3.*total), abs(total)*.5


def _region_center(paths):
    # regions.scad:region_parts 用每条轮廓首边中点核对包含关系，分清外框、洞和洞内岛。
    if len(paths) == 1:
        return _polygon_center(paths[0])[0]
    inside = np.zeros((len(paths), len(paths)), dtype=bool)
    for i, poly in enumerate(paths):
        probe = (poly[0]+poly[1])*.5
        for j, other in enumerate(paths):
            if i != j:
                inside[i, j] = _point_in_polygon(probe, other) >= 0
    levels = inside.sum(axis=1)
    weighted, area = np.zeros(2), 0.
    for i, level in enumerate(levels):
        if level % 2:
            continue
        center, mass = _polygon_center(paths[i])
        weighted += mass*center
        area += mass
        for j in np.flatnonzero((levels == level+1) & inside[:, i]):
            hole, removed = _polygon_center(paths[j])
            weighted -= removed*hole
            area -= removed
    if area == 0:
        raise ValueError('区域扣除孔洞后的面积为零')
    return weighted / area


def _volume_center(vertices, faces):
    # vnf.scad:_vnf_centroid，按各三角面与原点构成的有向四面体积分。
    if not len(faces):
        return _ZERO.copy()
    weighted, volume = np.zeros(3), 0.
    for face in faces:
        poly = vertices[list(face)]
        times_six = np.cross(poly[2:], poly[1:-1]) @ poly[0]
        volume += times_six.sum()
        weighted += times_six @ (poly[0]+poly[1:-1]+poly[2:])
    if abs(volume) <= _EPS:
        raise ValueError('VNF 的有向体积为零，无法计算重心')
    return weighted / (4.*volume)


def get_cp(g):
    """_get_cp。挤出体取原二维截面的基准点，扭转和平移留到定位时应用。"""
    cp = g[-3]
    if not isinstance(cp, str):
        return np.asarray(cp, dtype=float)
    if g[0] in _VNF:
        points, faces = _vnf(g[1])
        if cp == 'centroid':
            return _volume_center(points, faces)
    elif g[0] in _REGION + _EXTRUSION:
        paths = _region(g[1])
        if cp == 'centroid':
            return _region_center(paths)
        points = np.concatenate(paths)
    else:
        raise ValueError('只有 VNF、区域和挤出区域可以指定重心')
    if not len(points):
        raise ValueError('空点集没有平均点和包围盒')
    if cp == 'mean':
        return points.mean(axis=0)
    if cp == 'box':
        return (points.min(axis=0)+points.max(axis=0))*.5
    raise ValueError('中心请选择 centroid、mean、box 或坐标')


def _root(f, a, b):
    """math.scad:root_find / _rootfind，保留括区、半分和逆插值的选择条件。"""
    ya, yb = f(a), f(b)
    low, high = min(ya, yb), max(ya, yb)

    def done(y):
        if not math.isfinite(y):
            raise ValueError('求挤出截面极值时遇到非有限导数')
        return y == 0. or abs(y) < 1.e-15*(high-low)

    if done(ya):
        return a
    if done(yb):
        return b
    if ya*yb >= 0:
        raise ValueError('求根区间两端需要异号')
    for _ in range(100):
        m = (a+b)*.5
        ym = f(m)
        low, high = min(low, ym), max(high, ym)
        if done(ym):
            return m
        if m == a or m == b:
            # 已经没有更靠近根的可表示浮点数。
            return a if abs(ya) <= abs(yb) else b
        if ym*ya >= 0:
            a, b, ya, yb = b, a, yb, ya
        if yb*(yb-ya) - 2.*ym*(ym-ya) <= 0:
            b, yb = m, ym
            continue
        linear = (m-a)/(ym-ya)
        quad = (-ya + 2.*ym-yb)/(yb-ym)/(yb-ya)
        x = a-linear*ya*(1.-quad*ym)
        y = f(x)
        low, high = min(low, y), max(high, y)
        if done(y):
            return x
        if y*ya < 0:
            b, yb = x, y
        else:
            a, b, ya, yb = x, m, y, ym
    raise ValueError('挤出截面极值求根未收敛')


def _bracket_roots(f, knots):
    knots = iter(knots)
    a = next(knots)
    fa = f(a)
    for b in knots:
        fb = f(b)
        if a < b:
            if fa == 0.:
                yield a
            elif fa*fb < 0:
                yield _root(f, a, b)
        a, fa = b, fb
    if fa == 0.:
        yield a


def _sweep_bounds(point, axis, k, shift, angle):
    # attachments.scad:_attach_sweep_coord_bounds。每 90° 隔离二阶导的根，
    # 再在一阶导单调的各段寻找驻点。尺度跨零、负扭转和多圈仍是同一条曲线。
    a = float(point[axis])
    b = float(-point[1] if axis == 0 else point[0])
    w = math.radians(angle)

    def value(u):
        c, s = _trig(angle*u)
        return (1.+k*u)*(a*c+b*s)+shift*u

    def first(u):
        c, s = _trig(angle*u)
        return k*(a*c+b*s)+(1.+k*u)*w*(-a*s+b*c)+shift

    def second(u):
        c, s = _trig(angle*u)
        return 2.*k*w*(-a*s+b*c)-(1.+k*u)*w*w*(a*c+b*s)

    n = max(1, math.ceil(abs(angle)/90.))
    inflections = _bracket_roots(second, (j/n for j in range(n+1)))
    stationary = _bracket_roots(first, chain((0.,), inflections, (1.,)))
    low, high = sorted((value(0.), value(1.)))
    for u in stationary:
        at = value(u)
        low, high = min(low, at), max(high, at)
    return low, high


def size(g):
    """_attach_geom_size。尺寸始终取原几何的跨度，与锚点偏置无关。"""
    if g[0] in _VNF:
        vertices, _ = _vnf(g[1])
        return np.ptp(vertices, axis=0) if len(vertices) else _ZERO.copy()
    if g[0] not in _REGION + _EXTRUSION:
        raise ValueError('无法识别该表面锚点类型')
    vertices = np.concatenate(_region(g[1]))
    if g[0] in _REGION:
        return np.ptp(vertices, axis=0)
    length, twist, scale, shift = g[2:6]
    if twist == 0:
        extent = np.ptp(np.concatenate((vertices, vertices*scale+shift)), axis=0)
    else:
        extent = []
        for axis in range(2):
            bounds = [_sweep_bounds(p, axis, scale[axis]-1., shift[axis], -twist) for p in vertices]
            extent.append(max(b[1] for b in bounds)-min(b[0] for b in bounds))
    return np.array([*extent, abs(length)], dtype=float)


def _line_parameters(a, b, p, q, eps):
    u, v = b-a, q-p
    den = _cross2(u, v)
    if abs(den) <= eps*np.linalg.norm(u)*np.linalg.norm(v):
        return None
    return _cross2(p-a, v)/den, _cross2(p-a, u)/den


def _line_normal(p, q):
    d = q-p
    if np.linalg.norm(d) <= _EPS*max(np.linalg.norm(p), np.linalg.norm(q)):
        raise ValueError('区域轮廓有零长度边')
    return _unit(np.array([-d[1], d[0]]))


def _region_isect(anchor, paths, cp):
    # triplet(path,true) 首个三元组从末点跨到首点。顶点命中只计一次。
    best = None
    for path in paths:
        local = path - cp[:2]
        for i, q in enumerate(local):
            p, r = local[i-1], local[(i+1) % len(local)]
            if np.linalg.norm(q-p) <= _EPS*max(np.linalg.norm(p), np.linalg.norm(q)):
                raise ValueError('区域求交时遇到零长度边')
            params = _line_parameters(_ZERO[:2], anchor, p, q, _EPS)
            if params is None:
                continue
            t, u = params
            if t < -_EPS or not -_EPS <= u <= 1.+_EPS:
                continue
            hit = t*anchor
            if _near(hit, p):
                continue
            normal = _line_normal(p, q)
            if _near(hit, q):
                normal = _unit((normal+_line_normal(q, r))*.5, _BACK[:2])
            if _angle(anchor, normal) > 90.:
                normal = -normal
            distance = np.linalg.norm(hit)
            if best is None or distance > best[0]:
                best = distance, hit, normal
    if best is None:
        raise ValueError('锚点射线没有与区域轮廓相交')
    return [anchor, cp[:2]+best[1], _unit(best[2], _BACK[:2]), 0.]


def _region_extent(anchor, paths):
    rot = _rotation(np.r_[anchor, 0.], _RIGHT)[:2, :2]
    projected = np.concatenate(paths) @ rot.T
    far = projected[:, 0].max()
    indices = np.flatnonzero(np.abs(projected[:, 0]-far) <= _EPS)
    transverse = projected[indices, 1]
    pos = rot.T @ [far, .5*(transverse.min()+transverse.max())]
    if len(indices) > 1:
        return [anchor, pos, _unit(anchor), 0.]
    index = int(indices[0])
    for path in paths:
        if index < len(path):
            a, b, c = path[index-1], path[index], path[(index+1) % len(path)]
            normal = _unit(_line_normal(a, b)+_line_normal(b, c))
            return [anchor, pos, normal if _clockwise(path) else -normal, 0.,
                    dict(corner_angle=_angle(a-b, c-b))]
        index -= len(path)
    raise ValueError('找不到轮廓上的最远顶点')


def _flat(anchor, paths, cp, extent):
    if len(anchor) == 3:
        if anchor[1] != 0 and anchor[2] != 0:
            raise ValueError('二维锚点的 Y 或 Z 分量至少有一个必须为零')
        anchor = anchor[[0, 2]] if anchor[1] == 0 else anchor[:2]
    if _near(anchor, _ZERO[:2]):
        return [anchor, cp, _BACK.copy(), 0.]
    return _region_extent(anchor, paths) if extent else _region_isect(anchor, paths, cp)


def _extruded(anchor, g, cp, oang):
    z = anchor[2]
    if z not in (-1., 0., 1.):
        raise ValueError('挤出区域的 Z 锚点分量只接受 -1、0 或 1')
    paths = _region(g[1])
    length, twist = g[2:4]
    scale, shift = (np.asarray(v, dtype=float) for v in g[4:6])
    u = (z+1.)*.5
    sc = (1.-u)+u*scale
    c, s = _trig(-twist*u)
    matrix = sc[:, None]*np.array([[c, -s], [s, c]])
    center = u*shift
    height = z*length*.5
    if _near(anchor[:2], _ZERO[:2]):
        return [anchor, np.r_[matrix @ cp[:2]+center, height], _unit(anchor, _UP), oang]
    if (sc == 0).all():
        return [anchor, np.r_[center, height], _unit(z*_UP, _UP), 0.]
    section = [poly @ matrix.T + center for poly in paths]
    hit = _flat(anchor[:2], section, cp[:2], g[0] == 'extrusion_extent')
    xy, normal = hit[1], hit[2][:2]
    # 截面先绕原点扭转，再沿两轴分别缩放和偏移。法线需计入三者对扫掠速度的贡献。
    rp = np.divide(xy-center, sc, out=np.zeros(2), where=sc != 0.)
    velocity = shift + (scale-1.)*rp - math.radians(twist)*sc*[-rp[1], rp[0]]
    side = _unit(np.r_[length*normal, -(normal @ velocity)], np.r_[normal, 0.])
    direction = side if z == 0. else _unit(side+z*_UP, _UP)
    tangent = np.array([normal[1], -normal[0], 0.])
    spin = _spin(direction, _UP) if z == 0. else _spin(direction, tangent, _UP)
    return [anchor, np.r_[xy, height], direction, spin]


def _area_vector(poly):
    # OpenSCAD 的 VNF 从外面看是顺时针。反向叉乘才给出向外的法线。
    return -np.cross(poly[1:-1]-poly[0], poly[2:]-poly[1:-1]).sum(axis=0)


def _normal(poly):
    return _unit(_area_vector(poly))


def _support_face(poly):
    area_vector = _area_vector(poly)
    if np.linalg.norm(area_vector)*.5 <= _EPS:
        return None
    normal = _unit(area_vector)
    if len(poly) > 3 and np.max(np.abs((poly-poly[0]) @ normal)) > _EPS:
        raise ValueError('VNF 的支承面不共面，无法计算面积重心')
    return _polygon_center(poly, normal)


def _edge_faces(faces, edges):
    # vnf.scad:_vnf_find_edge_faces。两个方向可以有不同编号的重合端点。
    end_ids = sorted(set(i for edge in edges for i in edge))
    for j, face in enumerate(faces):
        positions = [face.index(i) for i in end_ids if i in face]
        if len(positions) == 2 and abs(positions[0]-positions[1]) in (1, len(face)-1):
            yield j


def _single_edge(vertices, faces, edges):
    edge = vertices[edges[0]]
    face_ids = list(_edge_faces(faces, edges))
    if len(face_ids) < 2:
        raise ValueError('VNF 的棱没有两侧相邻面')
    normals = np.array([_normal(vertices[list(faces[i])]) for i in face_ids])
    direction = _unit(normals.mean(axis=0))
    plane = np.cross(normals[0], normals[1])
    projected = normals[:2] @ _rotation(plane, _UP).T
    angle = 180.-((_theta(projected[1])-_theta(projected[0])) % 360.)
    horizontal = next((i for i in (0, 1) if _near(np.abs(normals[i]), _UP)), None)
    if horizontal is None:
        tangent = edge[1]-edge[0]
        nonzero = np.flatnonzero(np.abs(tangent) > _EPS)
        sign = -1 if tangent[nonzero[-1]] < 0 else 1
    else:
        # 水平面决定沿棱的顺时针方向。索引跨越面的首尾也要识别。
        face = faces[face_ids[horizontal]]
        start, end = edges[0] if edges[0][0] in face else edges[1]
        tangent = vertices[end]-vertices[start]
        sign = 1 if face[(face.index(start)+1) % len(face)] == end else -1
    info = dict(edge_angle=angle, edge_length=float(np.linalg.norm(edge[1]-edge[0])))
    return edge.mean(axis=0), direction, _spin(direction, sign*tangent), info


def _distinct_vertices(vertices, indices):
    # unique_approx_indexed 以欧氏距离判断邻居。记录所有前驱，包括自身已重合的点。
    # 空间分桶只排除不可能相邻的点，保留原遍历顺序和首次出现的编号。
    bins = {}
    for i in dict.fromkeys(indices):
        p = vertices[i]
        key = tuple(math.floor(float(c)/_EPS) for c in p)
        nearby = product(*(range(k-1, k+2) for k in key))
        if not any(np.linalg.norm(p-q) <= _EPS for cell in nearby for q in bins.get(cell, ())):
            yield i
        bins.setdefault(key, []).append(p)


def _vertex_support(vertices, faces, indices):
    # _vnf_find_corner_faces 允许一个几何角在网格中有多个重合的顶点。
    unique = set(indices)
    total = np.zeros(3)
    for face in faces:
        present = unique.intersection(face)
        if not present:
            continue
        index = face.index(min(present))
        a, b, c = vertices[[face[index-1], face[index], face[(index+1) % len(face)]]]
        total += _angle(a-b, c-b) * _normal(vertices[list(face)])
    direction = _unit(total)
    return vertices[indices[0]], direction, _theta(direction)+90.


def _vnf_extent(anchor, cp, vertices, faces):
    rotated = (vertices-cp) @ _rotation(anchor, _RIGHT).T
    support = np.abs(rotated[:, 0]-rotated[:, 0].max()) <= _EPS
    tips, edges, areas = [], [], []
    for face in faces:
        far = [i for i in face if support[i]]
        if len(far) == 1:
            tips.append(far[0])
        elif len(far) == 2:
            if far[0] == face[0] and far[1] == face[-1]:
                far.reverse()
            if not _near(rotated[far[0]], rotated[far[1]]):
                edges.append(far)
        elif len(far) > 2:
            piece = _support_face(vertices[far])
            if piece is not None:
                areas.append(piece)
    total = sum(a for _, a in areas)
    if total > _EPS:
        position = sum(c*a for c, a in areas)/total
    elif len(edges) == 2:
        # 一条公共棱在两个相邻面上各出现一次。
        return _single_edge(vertices, faces, edges)
    elif len(edges) > 2:
        position = vertices[[i for edge in edges for i in edge]].mean(axis=0)
    elif not tips:
        raise ValueError('VNF 上找不到与该方向对应的支承面、棱或顶点')
    else:
        distinct = list(_distinct_vertices(vertices, tips))
        if len(distinct) == 1:
            return _vertex_support(vertices, faces, tips)
        position = vertices[distinct].mean(axis=0)
    reference = _BACK if np.array_equal(np.abs(anchor), _UP) else _UP
    return position, anchor, _spin(anchor, reference)


def _deduplicate(poly, eps):
    # deduplicate(..., closed=false) 对相邻的近似重复点保留最后一个。
    distinct = np.any(np.abs(poly[1:]-poly[:-1]) > eps, axis=1)
    return poly[np.r_[distinct, True]]


def _plane(poly, eps):
    """geometry.scad:_noncollinear_triple 和 plane3pt。用距首点最远的点定基线。"""
    if len(poly) < 3:
        return None
    relative = poly-poly[0]
    lengths = np.linalg.norm(relative, axis=1)
    i = int(np.argmax(lengths))
    if lengths[i] <= eps:
        return None
    direction = relative[i]/lengths[i]
    distances = np.linalg.norm(relative-np.outer(relative @ direction, direction), axis=1)
    j = int(np.argmax(distances))
    if distances[j] <= eps*lengths[i]:
        return None
    n = _unit(np.cross(relative[j], relative[i]))
    return n, float(n @ poly[0])


def _line_parts(poly, start, delta, eps):
    """二维 polygon_line_intersection 的无界直线支路。

    用投影范围加两侧余量截出有限线段，按轮廓穿越点分段。保留边界切点，
    并按顺序合并连续片段，凹面可能返回几个互不相交的区间。
    """
    poly = _deduplicate(poly, eps)
    along = _unit(delta)
    projected = (poly-start) @ along
    margin = max(1., float(np.ptp(projected)))
    a = start + (projected.min()-margin)*along
    b = start + (projected.max()+margin)*along
    tangent = b-a
    normal = np.array([-along[1], along[0]])
    side = (poly-a) @ normal
    signs = np.where(np.abs(side) < eps, 0., np.sign(side))
    crossings = []
    for i, p in enumerate(poly):
        j = (i+1) % len(poly)
        if signs[i] == signs[j]:
            continue
        params = _line_parameters(a, b, p, poly[j], eps)
        if params is not None and all(-eps <= u <= 1.+eps for u in params):
            crossings.append(params[0])
    cuts = [0., *sorted(crossings), 1.]
    cuts = [u for i, u in enumerate(cuts) if i == len(cuts)-1 or abs(u-cuts[i+1]) > eps]
    pieces = []
    for u, v in zip(cuts, cuts[1:]):
        p, q = a+u*tangent, a+v*tangent
        if _near(p, q, eps):
            continue
        if _point_in_polygon((p+q)*.5, poly, eps) >= 0:
            pieces.append([p, q])
        elif _point_in_polygon(q, poly, eps) == 0:
            pieces.append([q])
    merged = []
    for piece in pieces:
        if merged and _near(merged[-1][-1], piece[0], eps):
            merged[-1] = [merged[-1][0], piece[-1]]
        else:
            merged.append(piece)
    return [point for piece in merged for point in piece]


def _intersect_face(poly, cp, anchor):
    eps = _HIT_EPS
    poly = _deduplicate(poly, eps)
    plane = _plane(poly, eps)
    if plane is None:
        return []
    n, distance = plane
    separation = float(n @ cp)-distance
    rate = float(n @ anchor)
    parallel = abs(rate) <= eps*np.linalg.norm(anchor)
    if parallel and abs(separation) > eps:
        return []
    # project_plane 和 lift_plane 共用同一个正交基。面内直线要返回各段端点。
    origin = distance*n
    project = _rotation(n, _UP)[:2]
    planar = (poly-origin) @ project.T
    if parallel:
        parts = _line_parts(planar, project @ (cp-origin), project @ anchor, eps)
        return [origin+project.T @ point for point in parts]
    point = cp-(separation/rate)*anchor
    if _point_in_polygon(project @ (point-origin), planar, eps) < 0:
        return []
    return [point]


def _vnf_isect(anchor, cp, vertices, faces):
    eps = _HIT_EPS
    # 把求交线转到 +X，按面逐个剔除完全位于 Y/Z 轴一侧的多边形。
    rotated = (vertices-cp) @ _rotation(anchor, _RIGHT).T
    y, z = rotated[:, 1], rotated[:, 2]
    codes = ((y < -eps).astype(np.uint8) | ((y > eps).astype(np.uint8) << 1) |
             ((z < -eps).astype(np.uint8) << 2) | ((z > eps).astype(np.uint8) << 3)).tolist()
    too_short = np.linalg.norm(anchor) <= eps*max(np.linalg.norm(cp), np.linalg.norm(cp+anchor))
    hits = []
    for face in faces:
        outside = codes[face[0]]
        for i in face[1:]:
            if not outside:
                break
            outside &= codes[i]
        if outside:
            continue
        if too_short:
            raise ValueError('VNF 求交线相对基准点过短，无法分辨方向')
        poly = vertices[list(face)]
        points = _intersect_face(poly, cp, anchor)
        if points:
            normal = _normal(poly)
            hits.extend((float(anchor @ (point-cp)), normal, point) for point in points)
    if not hits:
        raise ValueError('锚点方向没有与 VNF 相交')
    # 原版在整条直线上按有向距离取最大值。同一处共面的多块三角面只算一票。
    distance, _, position = max(hits, key=lambda row: row[0])
    normals = [n for d, n, _ in hits if abs(d-distance) <= eps]
    distinct = [n for i, n in enumerate(normals) if not any(_near(n, q) for q in normals[i+1:])]
    direction = _unit(np.sum(distinct, axis=0))
    spin = 0. if _near(direction[:2], _ZERO[:2]) else _theta(direction)+90.
    return position, direction, spin


def _resolved(anchor, result, override, empty=False):
    # 空 VNF 的非中心锚固定在原点，只允许覆盖附加信息。空字典主动清掉原生信息。
    native = result[3] if len(result) > 3 else None
    info = native if override[3] is None else override[3]
    if info is not None and not isinstance(info, dict):
        raise ValueError('锚点的 info 需要字典')
    resolved = [anchor, *(result[i] if empty or override[i] is None else override[i] for i in range(3))]
    if info:
        resolved.append(info.copy())
    return resolved


def find(anchor, g, cp, offset, oang, override):
    """对应 attachments.scad:3610–3769、3805–3890。原版这三族不累加 offset。"""
    anchor = np.asarray(anchor, dtype=float)
    cp = np.asarray(cp, dtype=float)
    kind = g[0]
    if kind in _REGION:
        return _flat(anchor, _region(g[1]), cp, kind == 'rgn_extent')
    if kind in _EXTRUSION:
        return _extruded(anchor, g, cp, oang)
    if kind not in _VNF:
        raise ValueError('无法识别该表面锚点类型')
    vertices, faces = _vnf(g[1])
    if _near(anchor, _ZERO):
        return _resolved(anchor, (cp, _UP.copy(), 0.), override)
    if not len(vertices):
        return _resolved(anchor, (_ZERO.copy(), _unit(anchor), 0.), override, empty=True)
    solve = _vnf_extent if kind == 'vnf_extent' else _vnf_isect
    return _resolved(anchor, solve(anchor, cp, vertices, faces), override)
