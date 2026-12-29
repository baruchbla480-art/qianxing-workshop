"""Atrium 1.17.0 房间、楼层与楼梯的几何编译。Copyright (c) 2026 sempitern0.
MIT，原许可见 ../../licenses/Atrium.txt。移植自 addons/room_creator/src/next/
room_geometry_builder.gd、dungeon/dungeon_scene_compiler.gd 和
building/building_scene_compiler.gd。走廊算法见 geo_corridors.py。

对已通过规划校验的布局只读。整个计算保留 Godot 的米制 Y 向上坐标，
仅发往工坊的操作、碰撞和插槽使用 Blender 坐标 (x, -z, y)。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field, replace

from .math3d import Vector3

_EPS = .0001
_FRONT, _BACK, _LEFT, _RIGHT = range(4)
_NEIGHBORS = ((0, -1), (0, 1), (-1, 0), (1, 0))
_DOOR, _WINDOW, _ARCH = range(3)
# 上游空材质使用中性色。在工坊用三种中性色区分可行走面、墙和封顶。
_DEFAULTS = dict(floor='#CDBB9C', wall='#DBE1DF', ceiling='#E6E8E1')


def _color(metrics, surface):
    value = getattr(metrics, surface + '_material', None)
    if value is None or value == '':
        return _DEFAULTS[surface]
    if not isinstance(value, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
        raise ValueError('工坊材质请给出 #RRGGBB，不能将 Godot 材质资源当作颜色')
    return value


@dataclass
class _Output:
    prefix: str
    with_collisions: bool = True
    operations: list = field(default_factory=list)
    sockets: list = field(default_factory=list)
    collisions: list = field(default_factory=list)

    def next_id(self):
        return f'{self.prefix}_{len(self.operations):05d}'


@dataclass(frozen=True)
class _Section:
    """展开 Godot Node3D 的父变换。各件仍独立可改，同一房间共用一个导出组。"""
    out: _Output
    origin: tuple
    metrics: object
    group: str
    meta: dict
    yaw: float = 0.

    def axis(self, vec):
        x, y, z = vec
        c, s = math.cos(self.yaw), math.sin(self.yaw)
        return [c*x + s*z, s*x - c*z, y]

    def point(self, pos):
        return [a+b for a, b in zip(self.origin, self.axis(pos))]

    def at(self, pos, yaw=0., **fields):
        return replace(self, origin=tuple(self.point(pos)), yaw=self.yaw + yaw, **fields)

    def physics(self, mask=None):
        # 工坊的实体碰撞是开关。原版过滤位另存入构件参数，不能当作游戏端已应用。
        return dict(collision_layer=self.metrics.collision_layer,
                    collision_mask=self.metrics.collision_mask if mask is None else mask)

    def hit(self, shape, uid, *, mask=None, **fields):
        self.out.collisions.append(dict(id=uid, shape=shape, **self.physics(mask), **fields))

    def box(self, label, point, size, surface='wall', *, role=None, yaw=0., solid=True,
            visible=True, kind='box', mask=None, record=True):
        x, y, z = size
        solid = solid and self.out.with_collisions
        row = dict(cmd='create', kind=kind, id=self.out.next_id(), group=self.group,
                   name=label, role=role or surface, position=self.point(point), size=[x, z, y],
                   rotation=[0., 0., math.degrees(self.yaw + yaw)], color=_color(self.metrics, surface),
                   collision=solid, climbable=False, is_static=True, model_visible=visible,
                   params=dict(qx_atrium={**self.meta, **self.physics(mask)}))
        self.out.operations.append(row)
        if solid and record:
            self.hit('box', row['id'], position=row['position'], size=row['size'],
                     rotation=row['rotation'], mask=mask)
        return row

    def polygon(self, label, xz, faces, height, surface):
        # XZ 的逆时针经 (x,-z) 换轴后朝下。地面需翻面，天花板朝下。
        triangles = [list(reversed(f)) if surface == 'floor' else list(f) for f in faces]
        center = (sum(x for x, z in xz)/len(xz), height, sum(z for x, z in xz)/len(xz))
        local = [self.axis((x-center[0], 0., z-center[2])) for x, z in xz]
        mesh = dict(vertices=local, faces=triangles, colors=[_color(self.metrics, surface)]*len(faces))
        row = dict(cmd='mesh', id=self.out.next_id(), group=self.group, name=label,
                   position=self.point(center), mesh=mesh, collision=self.out.with_collisions, climbable=False)
        self.out.operations.append(row)
        # 自由网格入口只认建模字段。角色和来源随同一批次写回这块新网格。
        self.out.operations.append(dict(cmd='edit', id=row['id'], role=surface, is_static=True,
                                        params=dict(qx_atrium={**self.meta, **self.physics()})))
        if self.out.with_collisions:
            self.hit('concave_polygon', row['id'], backface_collision=True, faces=triangles,
                     vertices=[self.point((x, height, z)) for x, z in xz])


def _wall(section, side, cx, cz, width, depth, tile=None):
    """矩形整墙和三等分形状墙共用同一个开口分格，保留各自的边角厚度。"""
    bp = section.metrics
    height, thick = bp.room_size.y, bp.wall_thickness
    along_x = side in (_FRONT, _BACK)
    axis = cx if along_x else cz
    length = width if along_x else depth
    if tile is None and not along_x:
        length -= thick * 2.
    plane = (cz if along_x else cx) + (-1 if side in (_FRONT, _LEFT) else 1) * (
        (depth if along_x else width) - thick) * .5
    outer = tile is None or (tile[1], tile[1], tile[0], tile[0])[side] == (0, 2, 0, 2)[side]
    span, levels, cutouts = [-length*.5, length*.5], [0., height], []
    if outer:
        for opening in bp.openings:
            if opening is None or not opening.enabled or opening.wall != side:
                continue
            offset = opening.offset - axis
            if tile is not None and abs(offset) > length*.5:
                continue
            cutouts.append(opening)
            span.extend((offset - opening.width*.5, offset + opening.width*.5))
            levels.extend((opening.sill_height, opening.sill_height + opening.height))
    # 原版保留同一标高的重复分界，忽略零面积格子。这样原始格号也能保留。
    span.sort()
    levels.sort()
    name = f'Wall_{side}' if tile is None else f'TileWall_{tile[0]}_{tile[1]}_{side}'
    for i, (a, b) in enumerate(zip(span, span[1:])):
        if b - a <= _EPS:
            continue
        mid = axis + (a+b)*.5
        for j, (low, high) in enumerate(zip(levels, levels[1:])):
            if high - low <= _EPS:
                continue
            cy = (low+high)*.5
            if any(abs(mid-o.offset) < o.width*.5 - _EPS and
                   o.sill_height + _EPS < cy < o.sill_height + o.height - _EPS for o in cutouts):
                continue
            pos = (mid, cy, plane) if along_x else (plane, cy, mid)
            size = (b-a, high-low, thick) if along_x else (thick, high-low, b-a)
            section.box(f'{name}_{i}_{j}', pos, size)


def _socket(section, floors, opening):
    """把原版门槛 Marker3D 放到实际地板的局部插槽，并返回世界坐标。"""
    sx, _, sz = section.metrics.room_size
    off, level, side = opening.offset, opening.sill_height, opening.wall
    pos = ((off, level, -sz*.5), (off, level, sz*.5),
           (-sx*.5, level, off), (sx*.5, level, off))[side]
    nx, nz = _NEIGHBORS[side]
    host, cx, cz = min(floors, key=lambda r: (r[1]-pos[0])**2 + (r[2]-pos[2])**2)
    w, d, h = host['size']
    key = opening.stable_id
    info = dict(stable_id=key, wall=int(side), kind=int(opening.kind), up=[0., 0., 1.],
                clear_width=opening.width, clear_height=opening.height)
    host.setdefault('anchors', {})[key] = dict(info, normal=[nx, -nz, 0.],
        position=[(pos[0]-cx)/w, (cz-pos[2])/d, level/h+.5])
    section.out.sockets.append(dict(info, id=host['id'], port=key, group=section.group,
        floor=section.meta.get('floor'), room_id=section.meta.get('room_id'),
        position=section.point(pos), normal=section.axis((nx, 0., nz)),
        yaw=math.degrees(section.yaw + (0., math.pi, math.pi*.5, -math.pi*.5)[side])))


def _room(section):
    from .planner import RoomFootprint, RoomGeometryBuilder
    bp = section.metrics
    report = RoomGeometryBuilder.validate(bp)
    if not report.is_valid():
        raise ValueError(f'{section.group} 的房间开口或尺寸无效，{report.errors}')
    size = bp.room_size
    floors = []
    if bp.shape == RoomFootprint.Shape.RECTANGLE:
        tiles = [None]
        dx, dz = size.x, size.z
    else:
        tiles = [tuple(cell) for cell in RoomFootprint.cells(bp.shape, bp.shape_rotation)]
        dx, dz = size.x/3., size.z/3.
    for tile in tiles:
        cx = 0. if tile is None else -size.x*.5 + (tile[0]+.5)*dx
        cz = 0. if tile is None else -size.z*.5 + (tile[1]+.5)*dz
        suffix = '' if tile is None else f'_{tile[0]}_{tile[1]}'
        floor = section.box('Floor'+suffix, (cx, -bp.floor_thickness*.5, cz),
                            (dx, bp.floor_thickness, dz), 'floor')
        floors.append((floor, cx, cz))
        if bp.include_ceiling:
            section.box('Ceiling'+suffix, (cx, size.y+bp.ceiling_thickness*.5, cz),
                        (dx, bp.ceiling_thickness, dz), 'ceiling')
        for side, (ox, oz) in enumerate(_NEIGHBORS):
            if tile is not None and (tile[0]+ox, tile[1]+oz) in tiles:
                continue
            _wall(section, side, cx, cz, dx, dz, tile)
    for opening in bp.openings:
        if opening is not None and opening.enabled and opening.kind != _WINDOW:
            _socket(section, floors, opening)


def _level(root, index, extra_openings):
    from .planner import DungeonPlanner
    from .geo_corridors import connector
    layout = root.metrics
    by_id = {room.stable_id: room for room in layout.rooms}
    for room in layout.rooms:
        if room.structural_prefab is not None or room.module_profile is not None:
            raise ValueError(f'{room.stable_id} 需要 Godot 的 PackedScene，不能用普通墙体替代原场景')
        blueprint = DungeonPlanner.make_blueprint(layout, room)
        if room.stable_id in extra_openings:
            # make_blueprint 创建本房间独有的蓝图，附加门不写回规划。
            blueprint.openings.extend(extra_openings[room.stable_id])
        transform = room.world_transform
        info = dict(floor=index, room_id=room.stable_id, role=int(room.role), purpose=room.purpose,
                    cell=list(room.cell), shape=int(room.shape), shape_rotation=room.shape_rotation)
        context = root.at(transform.origin, transform.basis.get_euler().y, metrics=blueprint,
                          group=f'{root.group}·{room.stable_id}', meta=info)
        _room(context)
    for edge in layout.connections:
        info = dict(floor=index, connection_id=edge.stable_id,
                    from_room_id=edge.from_room_id, to_room_id=edge.to_room_id)
        if edge.route_points:
            info['route_points'] = [root.point(p) for p in edge.route_points]
        context = replace(root, group=f'{root.group}·Connector_{edge.stable_id}', meta=info)
        connector(context, edge, by_id[edge.from_room_id], by_id[edge.to_room_id])


def _close_storey_gap(root, building, index):
    from .planner import DungeonPlanner
    level = root.metrics
    if not level.include_ceiling:
        return
    bottom = level.room_size.y + level.ceiling_thickness
    top = building.floor_height - building.floors[index + 1].floor_thickness
    if top <= bottom:
        return
    for room in level.rooms:
        size = DungeonPlanner.actual_size(level, room)
        center = room.world_transform.origin + Vector3(0., (bottom+top)*.5, 0.)
        # 上游在层间封堵整间房的外接矩形，走廊不额外封堵。
        context = replace(root, group=f'{root.group}·{room.stable_id}',
                          meta=dict(floor=index, room_id=room.stable_id))
        context.box('StoreyClosure_'+room.stable_id, center, (size.x, top-bottom, size.z),
                    role='closure')


def _flight(section, direction, width, run, rise):
    steps = math.ceil(rise/.18)
    depth = run/steps
    for i in range(steps):
        height = rise*(i+1)/steps
        section.box(f'Tread_{i:02d}', (0., height*.5, direction*depth*(i+.5)),
                    (width, height, depth), 'floor', role='stairs', solid=False)
    if not section.out.with_collisions:
        return
    # 原凸包的底比坡脚低 0.1 m。千星直角片的支点在直角，长腿向局部 -Y，
    # 故高端处落支点，折返的一段转 180°。底板与三角体正好拼出同一个凸包。
    end = direction*run
    base = section.box('RampBase', (0., -.05, end*.5), (width, .1, run), 'floor',
                       role='ramp', visible=False, record=False)
    wedge = section.box('WalkableRamp', (0., 0., end), (width, rise, run), 'floor',
                        role='ramp', visible=False, record=False, kind='triangle_patch',
                        yaw=math.pi if direction > 0 else 0.)
    points = [section.point((x, y, z)) for x in (-width*.5, width*.5)
              for y, z in ((-.1, 0.), (0., 0.), (-.1, end), (rise, end))]
    section.hit('convex_polygon', wedge['id'], ids=[base['id'], wedge['id']], points=points)


def landing_depth(width):
    return max(3., width+.4)


def _stairwell(root, building):
    from .planner import RoomBlueprint, RoomOpening
    first = building.floors[0]
    width = building.stair_width
    landing = landing_depth(width)
    half = building.floor_height*.5
    run = half / math.tan(math.radians(30.))
    span = width*2. + .2
    length = landing*2. + run
    # 楼梯间是单独的整高房间。上游使用 RoomBlueprint 本身的墙厚、板厚和封顶默认值。
    shell = RoomBlueprint()
    shell.room_size = Vector3(span+.4, (len(building.floors)-1)*building.floor_height +
                              max(f.room_size.y for f in building.floors), length)
    shell.agent_radius = first.player_radius
    shell.agent_height = first.player_height
    shell.collision_layer, shell.collision_mask = first.collision_layer, first.collision_mask
    shell.floor_material, shell.wall_material = first.floor_material, first.wall_material
    shell.ceiling_material = first.ceiling_material
    for i, level in enumerate(building.floors):
        door = RoomOpening()
        door.stable_id = f'floor_access_{i:02d}'
        door.wall = _BACK
        # 上层洞口在这间通高房的高处。用窗户规则允许非零窗台，楼层侧仍是真门。
        door.kind = _DOOR if i == 0 else _WINDOW
        door.sill_height = i * building.floor_height
        door.width, door.height = level.exterior_door_width, level.exterior_door_height
        shell.openings.append(door)
    entrance = RoomOpening()
    entrance.stable_id = 'building_entrance'
    entrance.wall = _LEFT
    entrance.offset = (length-landing)*.5
    entrance.width, entrance.height = first.exterior_door_width, first.exterior_door_height
    shell.openings.append(entrance)
    _room(root.at((0., 0., -length*.5), metrics=shell, group='Stairwell',
                  meta=dict(room_id='Stairwell', floor=0)))
    for i in range(len(building.floors)):
        height = i*building.floor_height
        group = f'Floor_{i:02d}·Flights'
        flights = replace(root, metrics=first, group=group, meta=dict(floor=i, room_id='Stairwell'))
        flights.box(f'Landing_{i:02d}', (0., height-.1, -landing*.5), (span, .2, landing),
                    'floor', role='stairs')
        if i == len(building.floors)-1:
            continue
        flights.box(f'Turn_{i:02d}', (0., height+half-.1, -landing-run-landing*.5),
                    (span, .2, landing), 'floor', role='stairs')
        x = (width+.2)*.5
        _flight(flights.at((x, height, -landing), group=group+f'·Flight_{5*i+2}'),
                -1., width, run, half)
        _flight(flights.at((-x, height+half, -landing-run), group=group+f'·Flight_{5*i+3}'),
                1., width, run, half)
        flights.box(f'Divider_{i:02d}', (0., height+half, -landing-run*.5),
                    (.2, building.floor_height, run), 'floor', role='stairs')


def compile_layout(layout, origin=(0., 0., 0.), prefix=None, with_collisions=True):
    """将规划器已校验的楼房、单层或独立房间编成工坊批量操作。origin 按工坊 XYZ。"""
    from .planner import BuildingLayout, BuildingPlanner, RoomBlueprint
    if prefix is None:
        prefix = f"atr_{int(getattr(layout, 'seed', 0)) & 0xffffffff:08x}"
    if not isinstance(prefix, str) or not re.fullmatch(r'[\w.\-]{1,45}', prefix) or len(prefix.encode()) > 48:
        raise ValueError('Atrium 前缀请用 1 到 45 个字母、数字、点或横线，最多 48 字节')
    if (not isinstance(origin, (tuple, list)) or len(origin) != 3 or
            any(type(v) not in (int, float) or not math.isfinite(v) for v in origin)):
        raise ValueError('请给工坊坐标下的三维原点，单位为米')
    if type(with_collisions) is not bool:
        raise ValueError('是否生成碰撞请给布尔值')
    result = _Output(prefix, with_collisions)
    root = _Section(result, tuple(origin), layout, 'Floor_00', dict(floor=0))
    if isinstance(layout, BuildingLayout):
        for i, level in enumerate(layout.floors):
            floor = root.at(layout.floor_origins[i], metrics=level,
                            group=f'Floor_{i:02d}', meta=dict(floor=i))
            _level(floor, i, BuildingPlanner.access_openings(layout, i))
            if i < len(layout.floors)-1:
                _close_storey_gap(floor, layout, i)
        _stairwell(root, layout)
    elif isinstance(layout, RoomBlueprint):
        _room(replace(root, group=layout.stable_id, meta=dict(floor=0, room_id=layout.stable_id)))
    else:
        _level(root, 0, {})
    return dict(operations=result.operations, sockets=result.sockets, collisions=result.collisions)
