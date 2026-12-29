"""Atrium 1.17.0 · dungeon_room_editing/overrides/module_painter/socket_room_stamp.gd.
Copyright (c) 2026 sempitern0, MIT, see ../../licenses/Atrium.txt.
Rehydrate the saved graph once. Only return the candidate after all edits validate.
"""
from __future__ import annotations

from copy import deepcopy
from enum import IntEnum
import math
from . import planner as P
from .profiles import vector, transform
from . import _config

Wall = P.RoomOpening.Wall
Shape = P.RoomFootprint.Shape
Planner = P.DungeonPlanner
EPS = P.DungeonRoomOverrides.EPS
LIMIT = P.DungeonRoomOverrides.MAX_TRANSLATION


def _require(valid, code, msg):
    if not valid:
        raise ValueError(f'{code}: {msg}')


def _check(report, code=''):
    if report.errors:
        raise ValueError((code + ': ' if code else '') + '\n'.join(report.errors))


def _enum(cls, value):
    try:
        if type(value) is int:
            return cls(value)
        if isinstance(value, str):
            return cls[value.upper()]
    except (KeyError, ValueError):
        pass
    raise ValueError('请选 ' + ', '.join(cls.__members__))


def _number(value):
    _require(type(value) in (int, float) and math.isfinite(value), 'PLAN_VALUE', '需要有限数字')
    return value


def _restore(cls, data, refs):
    # Only hydrate known source fields. Derived openings, paths and counts are rebuilt.
    obj = cls()
    _require(isinstance(data, dict) and vars(obj).keys() <= data.keys(),
             'PLAN_FIELDS', f'请传完整的 {cls.__name__}')
    for key, default in vars(obj).items():
        val = data[key]
        if key in refs:
            if val is not None:
                _require(val in refs[key], 'PLAN_PROFILE', f'缺少 {val} 的原始节点表，请一并传原 config')
                val = refs[key][val]
        elif key in ('rooms', 'connections'):
            typ = P.RoomPlacementData if key == 'rooms' else P.RoomConnectionData
            val = [_restore(typ, x, refs) for x in val]
        elif key == 'route_points':
            val = [vector(p) for p in val]
        elif key == 'exterior_wall':
            val = -1 if val == -1 else _enum(Wall, val)
        elif isinstance(default, IntEnum):
            val = _enum(type(default), val)
        elif isinstance(default, P.Vector2i):
            _require(len(val) == 2 and all(type(x) is int for x in val), 'PLAN_GRID', key)
            val = P.Vector2i(*val)
        elif isinstance(default, P.Vector3):
            val = vector(val)
        elif isinstance(default, P.Transform3D):
            val = transform(val)
        elif key in ('column_positions', 'row_positions'):
            val = [_number(x) for x in val]
        elif type(default) is float:
            val = _number(val)
        elif key.endswith('_material'):
            val = getattr(_config(P.RoomBlueprint, {key: val}), key)
        else:
            _require(type(val) is type(default), 'PLAN_TYPE', key)
        setattr(obj, key, val)
    return obj


def _load(data, config, extra):
    raw = data.get('floors')
    _require(isinstance(raw, list) and 1 <= len(raw) <= 8, 'LAYOUT_MISSING', '请传原规划 plan，含 floors')
    refs = dict(module_profile={m.stable_id: m for m in config.room_modules},
                structural_prefab={m.stable_id: m for m in config.structural_prefabs})
    for item in extra:
        module = _config(P.DungeonRoomModule, item)
        _require(module.stable_id not in refs['module_profile'], 'DUPLICATE_MODULE',
                 '请给不同模块使用不同编号')
        refs['module_profile'][module.stable_id] = module
    floors = [_restore(P.LevelLayout, f, refs) for f in raw]
    if len(floors) == 1:
        _require('access_room_ids' not in data and vector(raw[0]['floor_origin']) == P.Vector3.ZERO,
                 'PLAN_FLOOR', '单层规划层数或原点不符')
        return floors[0], refs['module_profile']
    building = P.BuildingLayout()
    building.seed = data['seed']
    building.floor_height = _number(data['floor_height'])
    building.stair_width = _number(data['stair_width'])
    building.access_room_ids = list(data['access_room_ids'])
    building.floor_origins = [vector(f['floor_origin']) for f in raw]
    building.floors = floors
    return building, refs['module_profile']


def _walls(level, room):
    return [o.wall for o in Planner.make_blueprint(level, room).openings]


def _compatible(config, room, walls):
    return [m for m in config.room_modules
            if m.shape == room.shape and m.supports(walls, room.shape_rotation)]


def _weighted(rng, options):
    total = sum(weight for _, weight in options)
    _require(0 < total <= 2**32, 'ROOM_EDIT_WEIGHT', '抽取权重超出随机数范围')
    ticket = rng.randi_range(0, total - 1)
    for value, weight in options:
        ticket -= weight
        if ticket < 0:
            return value


def _reroll(level, config, seed):
    _check(Planner.validate_config(config), 'ROOM_EDIT_CONFIG')
    rng = P.RandomNumberGenerator()
    rng.seed = seed
    weights = (config.rectangle_weight, config.cross_weight, config.l_shape_weight, config.t_shape_weight)
    available = changed = 0
    for room in level.rooms:
        if room.edit_locked or room.authored_override_active or room.structural_prefab:
            continue
        available += 1
        before = (room.shape, room.shape_rotation)
        previous = room.module_profile
        walls = _walls(level, room)
        candidates = []
        for shape, weight in zip(Shape, weights):
            if weight <= 0:
                continue
            for turns in range(4):
                if not all(P.RoomFootprint.supports_wall(shape, turns, w) for w in walls):
                    continue
                room.shape, room.shape_rotation = shape, turns
                if not P.RoomGeometryBuilder.validate(Planner.make_blueprint(level, room)).is_valid():
                    continue
                if config.require_room_modules and not _compatible(config, room, walls):
                    continue
                candidates.append(((shape, turns), weight))
        _require(candidates, 'ROOM_EDIT_NO_CANDIDATE', f'{room.stable_id} 找不到能接上门洞的房形和模块')
        alternatives = [item for item in candidates if item[0] != before]
        room.shape, room.shape_rotation = _weighted(rng, alternatives or candidates)
        room.module_profile = None
        modules = _compatible(config, room, walls)
        if modules and (config.require_room_modules or rng.randf() < config.module_chance):
            room.module_profile = _weighted(rng, [(m, m.weight) for m in modules])
        if (room.shape, room.shape_rotation) != before or room.module_profile is not previous:
            changed += 1
    _require(available, 'ROOM_EDIT_NO_UNLOCKED', '没有可重抽的房间，锁定、手改、结构预制房都会保留')
    _check(Planner.validate_layout(level), 'ROOM_EDIT_ABORTED')
    _require(changed, 'ROOM_EDIT_NO_CHANGE', '这个种子和配置未产生变化')
    return changed


def _reroute(level, edge, a, b, stamp=False):
    if level.free_yaw_enabled:
        router = P.DungeonFreeYawRouter
        edge.route_points = router.build_route(level, edge, a, b)
        if not stamp:
            _require(router.valid_route(level, edge, edge.route_points, a, b),
                     'ROOM_OVERRIDE_ROUTE', f'{a.stable_id} 和 {b.stable_id} 间无法布置通路')
        return
    if stamp and not level.independent_room_offsets_enabled:
        return
    axis = 'z' if edge.from_wall in (Wall.LEFT, Wall.RIGHT) else 'x'
    lateral = (getattr(b.world_transform.origin, axis) + edge.to_offset
               - getattr(a.world_transform.origin, axis) - edge.from_offset)
    if abs(lateral) > EPS or edge.route_points:
        if stamp:
            _require(level.dogleg_corridors_enabled, 'STAMP_UNROUTABLE', '需要启用折廊')
        router = P.DungeonCorridorRouter
        edge.route_points = router.build_route(level, edge, a, b)
        if not stamp:
            _require(router.validate_route(level, edge, edge.route_points, a, b),
                     'ROOM_OVERRIDE_ROUTE', f'走廊 {edge.stable_id} 接不上')
    else:
        edge.route_points = []


def _authored(room):
    if not room.authored_override_active:
        room.authored_override_origin = room.world_transform.origin
    room.authored_override_active = True


def _override(level, room, edit):
    delta = vector(edit.get('translation', [0, 0, 0]))
    size = edit.get('size', [0, 0])
    _require(abs(delta.y) <= EPS and max(abs(delta.x), abs(delta.z)) <= LIMIT
             and len(size) == 2 and all(_number(n) >= 0 for n in size),
             'ROOM_OVERRIDE_VALUES', '只准水平移动，每轴不超过 3 米。宽、深须非负')
    shape = edit.get('shape', -1)
    shape = room.shape if shape == -1 else _enum(Shape, shape)
    turns = edit.get('turns', -1)
    _require(type(turns) is int and -1 <= turns <= 3, 'ROOM_OVERRIDE_SHAPE', '旋转填 0 至 3，-1 保留原值')
    turns = room.shape_rotation if turns == -1 else turns
    _authored(room)
    origin = room.world_transform.origin
    moved = origin + delta
    distance = moved - room.authored_override_origin
    _require(max(abs(distance.x), abs(distance.z)) <= LIMIT + EPS, 'ROOM_OVERRIDE_LIMIT', '累计偏移超过 3 米')
    old = Planner.actual_size(level, room)
    target = P.Vector3(size[0] if size[0] > EPS else old.x, old.y, size[1] if size[1] > EPS else old.z)
    resized = not target.is_equal_approx(old)
    new_pose = not moved.is_equal_approx(origin)
    changed = resized or shape != room.shape or turns != room.shape_rotation
    _require(new_pose or changed, 'ROOM_OVERRIDE_NO_CHANGE', '位置、大小、形状和朝向都没有变化')
    _require(all(level.room_size[i] * .5 <= target[i] <= level.room_size[i] + EPS for i in (0, 2)),
             'ROOM_OVERRIDE_SIZE', '宽和深各在标准房间的 50% 至 100% 内')
    _require(not room.structural_prefab or not changed, 'ROOM_OVERRIDE_STRUCTURAL', '结构预制房只能平移')
    room.world_transform.origin = moved
    if resized:
        room.room_size = target
    room.shape, room.shape_rotation = shape, turns
    module = room.module_profile
    _require(not module or (module.shape == shape and module.supports(_walls(level, room), turns)),
             'ROOM_OVERRIDE_MODULE', '原模块与新房形或门洞不合，请先移除或更换模块')
    if new_pose:
        shift = moved - P.DungeonSpatialEmbedder.expected_origin(level, room.cell)
        extent = max(abs(shift.x), abs(shift.z))
        if not level.free_yaw_enabled:
            level.independent_room_offsets_enabled = level.dogleg_corridors_enabled = True
            level.maximum_room_offset = min(6., max(level.maximum_room_offset, extent + EPS))
        elif not level.offgrid_socket_packing_enabled:
            level.maximum_free_yaw_shift = min(5., max(level.maximum_free_yaw_shift, extent - level.maximum_room_offset + EPS))
    rooms = {r.stable_id: r for r in level.rooms}
    count = 0
    for edge in level.connections:
        if room.stable_id in (edge.from_room_id, edge.to_room_id):
            _reroute(level, edge, rooms[edge.from_room_id], rooms[edge.to_room_id])
            count += 1
    return count


def _next_id(items, prefix):
    existing = {item.stable_id for item in items}
    n = len(items)
    while f'{prefix}_{n:04d}' in existing:
        n += 1
    return f'{prefix}_{n:04d}'


def _stamp(level, base, side, module):
    _require(not base.edit_locked, 'STAMP_LOCKED', '先解锁这间房才能开门')
    _require(not (side == base.exterior_wall and level.exterior_doors_enabled),
             'STAMP_EXTERIOR', '这一面要保留外门')
    _require(side not in _walls(level, base), 'STAMP_WALL_OCCUPIED', '这一面已有连通门')
    _require(P.RoomFootprint.supports_wall(base.shape, base.shape_rotation, side),
             'STAMP_SILHOUETTE', '此房形在所选方向没有可接的墙')
    cell = base.cell + Planner._delta_for_wall(side)
    _require(Planner._inside(cell, level.grid_size), 'STAMP_GRID_BORDER', '相邻房间超出网格')
    for other in level.rooms:
        _require(other.cell != cell, 'STAMP_CELL_TAKEN', f'相邻格已有 {other.stable_id}')
    child = P.RoomPlacementData()
    child.stable_id = _next_id(level.rooms, 'room')
    child.role = P.RoomPlacementData.Role.BRANCH
    child.cell, child.room_size = cell, level.room_size
    pose = child.world_transform
    pose.origin = P.DungeonSpatialEmbedder.expected_origin(level, cell)
    opposite = Wall(int(side) ^ 1)
    if level.offgrid_socket_packing_enabled:
        pose.basis = base.world_transform.basis
        socket = P.DungeonFreeYawRouter.socket_pose
        start = socket(level, base, side, 0.)
        offset = socket(level, child, opposite, 0.).origin - pose.origin
        gap = max(8., min(level.maximum_socket_pack_gap, 12.))
        pose.origin = start.origin + start.basis * P.Vector3.FORWARD * gap - offset
    _authored(child)
    if module is not None:
        _check(module.validate(), 'STAMP_MODULE')
        _require(module.shape == Shape.RECTANGLE, 'STAMP_MODULE', '新房只接矩形模块')
        _require(module.supports([opposite], 0), 'STAMP_MODULE_SOCKETS', '新房模块在接入侧缺门')
        child.module_profile = module
    edge = P.RoomConnectionData()
    edge.stable_id = _next_id(level.connections, 'edge')
    edge.from_room_id, edge.to_room_id = base.stable_id, child.stable_id
    edge.from_wall, edge.to_wall = side, opposite
    if level.connections:
        first = level.connections[0]
        edge.clear_width, edge.clear_height = first.clear_width, first.clear_height
    else:
        edge.clear_width, edge.clear_height = level.exterior_door_width, level.exterior_door_height
    level.rooms.append(child)
    level.connections.append(edge)
    level.expected_room_count += 1
    _reroute(level, edge, base, child, stamp=True)
    return child.stable_id


def _paint(level, room, module):
    _require(not room.structural_prefab, 'ROOM_PAINT_STRUCTURAL', '不能在结构预制房上覆盖外观模块')
    _require(room.module_profile is not module, 'ROOM_PAINT_UNCHANGED', '该房已是这个设置')
    if module is not None:
        _check(module.validate(), 'ROOM_PAINT_MODULE')
        _require(room.shape == module.shape, 'ROOM_PAINT_SHAPE', '模块形状不匹配')
        _require(module.supports(_walls(level, room), room.shape_rotation),
                 'ROOM_PAINT_SOCKETS', '转向后模块门洞无法对齐')
    room.module_profile = module
    _authored(room)


_FIELDS = {'lock': (), 'unlock': (), 'reroll': ('variation_seed',),
           'override': ('translation', 'size', 'shape', 'turns'),
           'stamp': ('wall', 'module'), 'paint': ('module',)}


def resume(request):
    data = request['plan']
    raw = deepcopy(data.get('config', {}))
    overrides = request.get('config', {})
    # 配置决定下一次抽取，不能借同编号重定义别层或锁定房间正在用的场景。
    for table, field, default_id in (('room_modules', 'module_profile', 'room_module'),
                                     ('structural_prefabs', 'structural_prefab', 'structural_room')):
        if table not in overrides:
            continue
        active = {r.get(field) for f in data.get('floors', []) for r in f['rooms']}
        previous = {v.get('stable_id', default_id): v for v in raw.get(table, [])}
        seen = set()
        for v in overrides[table]:
            key = v.get('stable_id', default_id)
            _require(key not in seen, 'PLAN_PROFILE', f'场景编号重复 {key}')
            seen.add(key)
            if key in active and key in previous:
                def definition(row):
                    return {k: val for k, val in row.items() if k not in ('weight', 'stable_id')}
                _require(definition(v) == definition(previous[key]), 'PLAN_PROFILE',
                         f'{key} 正在使用。请给新场景换编号，再用 paint 改指定房间')
    raw.update(overrides)
    config = _config(P.DungeonConfig, raw)
    extra = deepcopy(data.get('painted_modules', []))
    layout, modules = _load(data, config, extra)
    floors = layout.floors if isinstance(layout, P.BuildingLayout) else [layout]
    steps = request.get('edits', [])
    events = []
    for i, edit in enumerate(steps):
        op = edit['op']
        index = edit.get('floor', 0)
        _require(type(index) is int and 0 <= index < len(floors), 'ROOM_FLOOR', '楼层号从 0 开始，不能超出已有楼层')
        level = floors[index]
        _require(op in _FIELDS and not edit.keys() - set(_FIELDS[op]) - {'op', 'floor', 'room_id'},
                 'ROOM_EDIT_FIELDS', f'第 {i+1} 步参数与 {op} 不符')
        event = dict(op=op, floor=index, expansions=0)
        if op not in ('lock', 'unlock'):
            _check(Planner.validate_layout(level))
        if op == 'reroll':
            _require('room_id' not in edit, 'ROOM_EDIT_SCOPE', '重抽作用于指定层的全部可重抽房间')
            event['expansions'] = _reroll(level, config, edit.get('variation_seed', 20001))
        else:
            rid = edit.get('room_id', 'room_0000').strip()
            room = next((r for r in level.rooms if r.stable_id == rid), None)
            _require(room, 'ROOM_ID_UNKNOWN', f'第 {index+1} 层找不到 {rid}')
            event['room_id'] = rid
            if op in ('lock', 'unlock'):
                # Unlocking can resolve a stale signature. Validate after changing it.
                room.edit_locked = op == 'lock'
                room.lock_topology_signature = P.DungeonRoomEditing.topology_signature(level, room) if room.edit_locked else ''
            elif op == 'override':
                event['expansions'] = _override(level, room, edit)
            else:
                item = edit.get('module')
                if isinstance(item, dict):
                    profile = _config(P.DungeonRoomModule, item)
                    item_id = profile.stable_id
                    previous = next((v for v in raw.get('room_modules', []) + extra
                                     if v.get('stable_id', 'room_module') == item_id), None)
                    _require(previous is None or previous == item, 'DUPLICATE_MODULE', '不同模块须用不同编号')
                    if previous is None:
                        modules[item_id] = profile
                        extra.append(deepcopy(item))
                    item = item_id
                _require(item is None or item in modules, 'ROOM_MODULE', f'没有模块 {item}')
                module = modules.get(item)
                if op == 'stamp':
                    event['added'] = _stamp(level, room, _enum(Wall, edit.get('wall', 0)), module)
                else:
                    _paint(level, room, module)
                event['expansions'] = 1
        _check(Planner.validate_layout(level), {'stamp': 'STAMP_COLLISION', 'override': 'ROOM_OVERRIDE_CONFLICT',
                                               'paint': 'ROOM_PAINT_REJECTED'}.get(op, ''))
        if isinstance(layout, P.BuildingLayout):
            _check(P.BuildingPlanner.validate(layout))
        events.append(event)
    if not events:
        _check(Planner.validate_layout(layout))
    return layout, raw, extra, events
