"""Atrium 1.17.0 规划入口。规划不改稿，摆放走现有的 batch。"""
from __future__ import annotations

from enum import IntEnum
import math
import re

from . import planner as P
from .profiles import NodeTable, vector

_ARRAYS = {'openings': P.RoomOpening, 'room_modules': P.DungeonRoomModule,
           'structural_prefabs': P.DungeonStructuralPrefab}
_ENUM = {'algorithm': P.DungeonConfig.Algorithm,'shape': P.RoomFootprint.Shape,
         'wall': P.RoomOpening.Wall,'kind': P.RoomOpening.Kind}


def _config(cls, data):
    obj=cls()
    if not isinstance(data,dict) or data.keys()-vars(obj).keys():
        raise ValueError(f'{cls.__name__} 字段不符，请按 describe 填写')
    for key,val in data.items():
        default=getattr(obj,key)
        if key in _ENUM:
            enum=_ENUM[key]
            try:
                if type(val) is int:val=enum(val)
                elif isinstance(val,str):val=enum[val.upper()]
                else:raise ValueError()
            except (ValueError,KeyError):
                raise ValueError(key+' 可选 '+', '.join(enum.__members__)) from None
        elif key in ('packed_room','visual_scene'):
            val=NodeTable(val)
        elif key in _ARRAYS:
            if not isinstance(val,list):raise ValueError(key+' 需要数组')
            val=[_config(_ARRAYS[key],item) for item in val]
        elif key=='grid_size':
            if not isinstance(val,list) or len(val)!=2 or any(type(x)!=int for x in val):
                raise ValueError('grid_size 需要两个整数')
            val=P.Vector2i(*val)
        elif isinstance(default,P.Vector3):
            val=vector(val)
        elif key.endswith('_material'):
            if val is not None and (not isinstance(val,str) or not re.fullmatch('#[0-9a-fA-F]{6}',val)):
                raise ValueError(key+' 需要 #RRGGBB')
        elif type(default)==float:
            if type(val) not in (float,int) or not math.isfinite(val):
                raise ValueError(key+' 需要有限数值')
        elif type(default) is not type(val):raise ValueError(key+' 类型不符')
        setattr(obj,key,val)
    return obj


def _plain(value):
    if isinstance(value,IntEnum):return value.name
    if isinstance(value,P.Vector2):return list(value)
    if isinstance(value,P.Transform3D):return dict(origin=list(value.origin),
        basis=[list(value.basis.x),list(value.basis.y),list(value.basis.z)])
    if isinstance(value,(P.DungeonStructuralPrefab,P.DungeonRoomModule)):return value.stable_id
    if isinstance(value,(tuple,list)):return [_plain(item) for item in value]
    if isinstance(value,dict):return {k:_plain(v) for k,v in value.items()}
    if hasattr(value,'__dict__'):return _plain(vars(value))
    return value


def _floor(layout,delta,access):
    # 规划保留原始 Y-up 数据，额外列出每个实际开口及每条走廊的端点。
    data=_plain(layout)
    data['floor_origin']=list(delta)
    data['stair_access']=access
    by_id={}
    for item,room in zip(data['rooms'],layout.rooms):
        by_id[room.stable_id]=room
        blueprint=P.DungeonPlanner.make_blueprint(layout,room)
        item['shape']=P.RoomFootprint.Shape(room.shape).name
        item['actual_size']=list(blueprint.room_size)
        item['openings']=_plain(blueprint.openings)
        if room.stable_id==access:
            opening=P.RoomOpening()
            opening.stable_id='building_stair_access'
            opening.width=layout.exterior_door_width
            opening.height=layout.exterior_door_height
            item['openings'].append(_plain(opening))
    for item,edge in zip(data['connections'],layout.connections):
        def socket(at):
            return P.DungeonFreeYawRouter.socket_pose(layout,by_id[getattr(edge,at+'_room_id')],
                    getattr(edge,at+'_wall'),getattr(edge,at+'_offset')).origin
        route=edge.route_points or [socket('from'),socket('to')]
        item['path']=[list(delta+point) for point in route]
    data['loops']=len(layout.connections)-len(layout.rooms)+1
    return data


def _plan(layout):
    if isinstance(layout,P.RoomBlueprint):
        return dict(room=_plain(layout))
    if isinstance(layout,P.BuildingLayout):
        return dict(seed=layout.seed,floor_height=layout.floor_height,stair_width=layout.stair_width,
            access_room_ids=list(layout.access_room_ids),
            floors=[_floor(f,d,a) for f,d,a in zip(layout.floors,layout.floor_origins,layout.access_room_ids)])
    return dict(seed=layout.seed,floors=[_floor(layout,P.Vector3.ZERO,None)])


def plan(request):
    if 'plan' not in request:
        if 'edits' in request:
            raise ValueError('局部调整需要上次返回的 plan')
        return _make(request)
    try:
        return _make(request)
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError) as exc:
        errors = (str(exc) or '规划数据不完整').splitlines()
        return dict(success=False, errors=errors, warnings=[], operations=[], attempts=0, expansions=0,
                    plan=request['plan'], message='未改原规划 · ' + errors[0])


def _make(request):
    if 'room' in request and 'config' in request:raise ValueError('单个房间与楼内规划分开提交')
    origin=list(vector(request.get('origin',[0,0,0])))
    prefix=request.get('prefix')
    if prefix is not None and (not isinstance(prefix,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_-]{0,23}',prefix)):
        raise ValueError('prefix 需要 1–24 位字母、数字、横线或下划线，以字母开头')
    events = extra = []
    raw = request.get('config', {})
    if 'plan' in request and 'room' in request:
        raise ValueError('已有规划和新房间不能同时提交')
    if 'plan' in request and 'room' not in request['plan']:
        from .editing import resume
        layout, raw, extra, events = resume(request)
        report = P.RoomValidationReport()
        attempts = sum(e['op'] in ('override','stamp','reroll') for e in events)
        expansions = sum(e['expansions'] for e in events)
    elif 'room' in request or 'plan' in request:
        if 'plan' in request and (request.get('edits') or 'config' in request):
            raise ValueError('单间蓝图请改 room 字段。局部操作需要含 floors 的楼层规划')
        single = request.get('plan',request)['room']
        layout=_config(P.RoomBlueprint,single)
        report=P.RoomGeometryBuilder.validate(layout)
        attempts=expansions=0
    else:
        config=_config(P.DungeonConfig,request.get('config',{}))
        result=P.DungeonPlanner.generate_layout(config)
        report,layout=result.report,result.layout
        attempts,expansions=result.attempts,result.expansions
    answer=dict(success=report.is_valid() and layout is not None,errors=list(report.errors),
        warnings=list(report.warnings),attempts=attempts,expansions=expansions,operations=[])
    if not answer['success']:
        if 'plan' in request:
            answer['plan'] = request['plan']
        answer['message']=report.summary()
        return answer
    data=_plan(layout)
    if 'floors' in data:
        data['config'] = raw
        if extra:
            data['painted_modules'] = extra
        if events:
            answer['edits'] = events
    floors=data.get('floors',[])
    rooms=[room for f in floors for room in f['rooms']]
    count=len(rooms) if floors else 1
    edges=sum(len(f['connections']) for f in floors)
    loops=sum(f['loops'] for f in floors)
    stairs=max(len(floors)-1,0)
    answer.update(plan=data,origin=origin,coordinates='plan 用原生 X/Y/Z，Y 向上，米。path 已含楼层偏移。摆放时转 (X,-Z,Y) 加 origin。',
        counts=dict(rooms=count,connections=edges,loops=loops,stair_links=stairs),
        message=f'{count} 间，{edges} 处平层连通，{loops} 个回路，{stairs} 段楼层连接')
    if request.get('geometry',True):
        if any(x['structural_prefab'] or x['module_profile'] for x in rooms):
            answer['warnings'].append('已按提供的原场景节点算插座和通路。Blender 不能实例化 Godot PackedScene，此规划不返回替身。')
            answer['message']+=' · 含引擎预制，只有规划'
        else:
            from .geometry import compile_layout
            built=compile_layout(layout,origin=origin,with_collisions=request.get('with_collisions',True),prefix=prefix)
            answer.update(built)
            answer['counts']['parts']=sum(op['cmd'] in ('create','mesh') for op in built['operations'])
    return answer
