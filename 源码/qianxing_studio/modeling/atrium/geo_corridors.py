"""Atrium 1.17.0，Copyright (c) 2026 sempitern0，MIT 见 ../../licenses/Atrium.txt。
移植 addons/room_creator/src/next/dungeon/dungeon_connector_builder.gd 和
dungeon_free_yaw_corridor_builder.gd。沿规划时的走廊包络建模，拐弯处只在外圈建墙。
"""
from __future__ import annotations

import math

from .math3d import Vector2
from .planner import DungeonCorridorRouter, DungeonPlanner, RoomOpening


def _along_x(edge):
    return edge.from_wall in (RoomOpening.Wall.LEFT, RoomOpening.Wall.RIGHT)


def _slabs(part, cx, cz, width, depth, suffix=''):
    layout = part.metrics
    label = 'Route' if suffix else ''
    part.box(label+'Floor'+suffix, (cx, -layout.floor_thickness*.5, cz),
             (width, layout.floor_thickness, depth), 'floor')
    if layout.include_ceiling:
        part.box(label+'Ceiling'+suffix, (cx, layout.room_size.y+layout.ceiling_thickness*.5, cz),
                 (width, layout.ceiling_thickness, depth), 'ceiling')


def _straight(part, edge, a, b):
    layout = part.metrics
    sa, sb = DungeonPlanner.actual_size(layout, a), DungeonPlanner.actual_size(layout, b)
    pa, pb = a.world_transform.origin, b.world_transform.origin
    along_x = _along_x(edge)
    axis, lateral = (0, 2) if along_x else (2, 0)
    delta = pb[axis] - pa[axis]
    gap = abs(delta) - (sa[axis]+sb[axis])*.5
    if gap <= .0001:
        # 两房贴墙时，互为对面的两个门洞已经直接相通。
        return
    sign = 1. if delta > 0. else -1.
    center = list((pa+pb)*.5)
    center[axis] += sign*(sa[axis]-sb[axis])*.25
    center[lateral] += (edge.from_offset+edge.to_offset)*.5
    part = part.at(center)
    thick, high = layout.wall_thickness, layout.room_size.y
    width = edge.clear_width + 2.*thick
    _slabs(part, 0., 0., gap if along_x else width, width if along_x else gap)
    for direction in (-1, 1):
        offset = direction*(edge.clear_width+thick)*.5
        pos = (0., high*.5, offset) if along_x else (offset, high*.5, 0.)
        dims = (gap, high, thick) if along_x else (thick, high, gap)
        part.box(f'SideWall_{direction}', pos, dims)


def _occupied(x, z, rects):
    for rect in rects:
        center, half = rect['center'], rect['half']
        if abs(x-center.x) < half.x-.0001 and abs(z-center.z) < half.y-.0001:
            return True
    return False


def _bounds(rects, axis):
    values = []
    for rect in rects:
        center = rect['center'][axis*2]
        half = rect['half'][axis]
        for value in (center-half, center+half):
            if all(abs(v-value) >= .001 for v in values):
                values.append(value)
    return sorted(values)


def _dogleg(part, edge):
    layout, route = part.metrics, edge.route_points
    rects = DungeonCorridorRouter.rectangles(layout, edge, route)
    if not rects:
        raise ValueError(f'曲折走廊 {edge.stable_id} 需要四个有效路径点')
    xs, zs = _bounds(rects, 0), _bounds(rects, 1)
    horizontal = _along_x(edge)
    h, t = layout.room_size.y, layout.wall_thickness
    # 以每个矩形的边切分整片并集。原版的局部原点平移在此已展开至楼层坐标。
    for i, (left, right) in enumerate(zip(xs, xs[1:])):
        for j, (front, back) in enumerate(zip(zs, zs[1:])):
            dx, dz = right-left, back-front
            x, z = (left+right)*.5, (front+back)*.5
            if dx <= .001 or dz <= .001 or not _occupied(x, z, rects):
                continue
            _slabs(part, x, z, dx, dz, f'_{i}_{j}')
            for side, face in enumerate((left, right, front, back)):
                x_face = side < 2
                probe = face + (-.002 if side in (0, 2) else .002)
                axis = 0 if x_face else 2
                if horizontal == x_face and any(abs(face-route[k][axis]) < .001 for k in (0, 3)):
                    continue
                px, pz = (probe, z) if x_face else (x, probe)
                if _occupied(px, pz, rects):
                    continue
                pos = (face, h*.5, z) if x_face else (x, h*.5, face)
                dims = (t, h, dz) if x_face else (dx, h, t)
                part.box(f'RouteWall_{i}_{j}_{side}', pos, dims)


def _cross(a, b, p):
    return (b[0]-a[0])*(p[1]-a[1]) - (b[1]-a[1])*(p[0]-a[0])


def _edges(row):
    return zip(row, row[1:]+row[:1])


def _union(rects):
    """用 Blender 的约束三角剖分实现原版 Geometry2D.merge_polygons。

    先将五个矩形的所有交点纳入同一张平面网，保留落在任意矩形中的小面。
    共享边彼此消去，只允许余下一个闭合外圈。去共线点再剖分，使拐点内的
    临时交线既不生成隔墙，也不增加成品地面的三角片。
    """
    from mathutils import Vector
    from mathutils.geometry import delaunay_2d_cdt
    epsilon = 1.e-6
    center = rects[0][0]
    coords, edges, regions = [], [], []
    for rect in rects:
        polygon = [(p.x-center.x, p.y-center.y) for p in rect]
        if _cross(*polygon[:3]) < 0:
            polygon.reverse()
        indices = list(range(len(coords), len(coords)+4))
        edges.extend(_edges(indices))
        coords.extend(Vector(p) for p in polygon)
        regions.append(polygon)
    vertices, _, faces, *_ = delaunay_2d_cdt(coords, edges, [], 0, epsilon, False)
    # 判断面心时沿用未切分的凸四边形，不把多重覆盖区域变成孔洞。
    outer = set()
    for tri in faces:
        a, b, c = (vertices[i] for i in tri)
        mid = ((a.x+b.x+c.x)/3., (a.y+b.y+c.y)/3.)
        if not any(all(_cross(v, w, mid) >= -1.e-10 for v, w in _edges(poly)) for poly in regions):
            continue
        tri = list(tri)
        if _cross(a, b, c) < 0:
            tri.reverse()
        for i, j in _edges(tri):
            if (j, i) in outer:
                outer.remove((j, i))
            else:
                outer.add((i, j))
    links = dict(outer)
    if len(links) < 4 or len(links) != len(outer) or set(links) != set(links.values()):
        raise ValueError('斜廊并集没有形成单一闭合外圈')
    start = min(links, key=lambda i: tuple(vertices[i]))
    outline = []
    current = start
    while current in links:
        outline.append(vertices[current])
        current = links.pop(current)
    if current != start or links:
        raise ValueError('斜廊并集有孤岛或内部空洞')
    # 对共线边只保留两个端点，消除直段的碎墙。局部计算避免大世界坐标损失精度。
    index = 0
    while len(outline) > 3 and index < len(outline):
        a, b, c = outline[index-1], outline[index], outline[(index+1) % len(outline)]
        if abs(_cross(a, c, b)) <= epsilon*(c-a).length and (b-a).dot(c-b) >= 0:
            outline.pop(index)
            index = max(0, index-1)
        else:
            index += 1
    if len(outline) < 4:
        raise ValueError('斜廊外圈不足四个顶点')
    boundary = list(_edges(list(range(len(outline)))))
    points, _, faces, *_ = delaunay_2d_cdt(outline, boundary, [], 1, epsilon, False)
    if not faces:
        raise ValueError('斜廊没有可用的地面')
    triangles = []
    for tri in faces:
        a, b, c = (points[i] for i in tri)
        triangles.append(list(tri) if _cross(a, b, c) > 0 else list(reversed(tri)))
    return ([Vector2(v.x+center.x, v.y+center.y) for v in outline],
            [(v.x+center.x, v.y+center.y) for v in points], triangles)


def _free_yaw(part, edge):
    layout = part.metrics
    route = edge.route_points
    if len(route) != 4:
        raise ValueError(f'斜廊 {edge.stable_id} 需要四个路径点')
    half = edge.clear_width*.5 + layout.wall_thickness
    points = [Vector2(p.x, p.z) for p in route]
    rects = []
    for i in range(3):
        if route[i].distance_to(route[i+1]) <= .01:
            raise ValueError(f'斜廊 {edge.stable_id} 的第 {i+1} 段过短')
        a, b = points[i], points[i+1]
        along = (b-a).normalized()
        across = Vector2(-along.y, along.x)*half
        rects.append([a+across, b+across, b-across, a-across])
    for joint in points[1:3]:
        r = half*.9
        rects.append([joint+Vector2(x, z) for x, z in ((-r, -r), (r, -r), (r, r), (-r, r))])
    outline, vertices, faces = _union(rects)
    high = layout.room_size.y
    part.polygon('Floor', vertices, faces, 0., 'floor')
    if layout.include_ceiling:
        part.polygon('Ceiling', vertices, faces, high, 'ceiling')
    caps = ((points[0], (points[1]-points[0]).normalized()),
            (points[3], (points[2]-points[3]).normalized()))
    for i, (a, b) in enumerate(_edges(outline)):
        direction = b-a
        length = direction.length()
        if length < .01:
            continue
        mid = (a+b)*.5
        tangent = direction.normalized()
        if any(abs((mid-end).dot(normal)) < .015 and abs(tangent.dot(normal)) < .015
               for end, normal in caps):
            continue
        # 沿用原斜廊侧墙的单层过滤。地面和顶面仍按整层碰撞掩码。
        part.box(f'Wall_{i:03d}', (mid.x, high*.5, mid.y), (layout.wall_thickness, high, length),
                 yaw=math.atan2(-direction.x, -direction.y), mask=layout.collision_layer)


def connector(part, edge, a, b):
    if part.metrics.free_yaw_enabled:
        _free_yaw(part, edge)
    elif edge.route_points:
        _dogleg(part, edge)
    else:
        _straight(part, edge, a, b)
