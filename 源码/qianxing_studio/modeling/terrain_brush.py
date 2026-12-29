"""在现有格网副本上试刷。原组只暂藏，未确认不变更，手改或缺件则拒绝。"""
from copy import deepcopy
import json
import math
import re
from . import terrain_plan as terrain
from .scene_contract import BRUSH
from .scene_layout import _check


def _active(doc,key):
    available={}
    for p in doc.parts.values():
        stamp=p.params.get('qx_terrain')
        if isinstance(stamp,dict) and stamp.get('group') and p.state=='normal':
            available.setdefault(stamp['group'],{})[p.uid]=p
    candidates=[parts for parts in available.values() if key is None or key in parts]
    if not candidates:
        raise ValueError('没有找到可见的完整地形预览。请先读取地形。')
    if len(candidates)!=1:
        raise ValueError('有多组地形，请指定要刷的一件地形的 id。')
    parts=candidates[0]
    owners=[p.params['qx_terrain'] for p in parts.values() if 'grid' in p.params['qx_terrain']]
    if len(owners)!=1 or set(owners[0].get('members',[]))!=set(parts):
        raise ValueError('原地形组有隐藏、删除或复制件。保留原稿，请先恢复完整组。')
    parents={p.parent_uid for p in doc.parts.values() if p.state!='deleted_by_user'}
    for p in parts.values():
        tag=p.params['qx_terrain']
        pos=tag.get('position',[])
        if (tag.get('uid')!=p.uid or p.kind!='manual' or p.export_enabled or p.manual_override_fields
            or p.parent_uid or p.uid in parents or p.cloned_from_uid or p.link or p.anchors or p.gameplay_mounts
            or p.template_uid or any(p.locks.values()) or p.export_group!='地形预览'
            or p.source_meta.get('free_previous') or p.source_meta.get('vertex_edits')
            or p.source_meta.get('uncertain') or not p.source_meta.get('free')
            or p.scale!=[1,1,1] or p.delta_scale!=[1,1,1] or any(p.rotation_euler)
            or any(p.delta_location) or any(p.delta_rotation_euler) or len(pos)!=3
            or any(not math.isclose(v,w,abs_tol=1e-5,rel_tol=1e-6) for v,w in zip(pos,p.location))):
            raise ValueError('地形已有手改、锁定、挂接或用途变化，保留原稿。请用未改副本试刷。'+p.uid)
    return parts,owners[0]


def _base(cell,grid):
    return cell.get('origin',grid['origin'])[1]


def _refresh(grid):
    terrain.validate_terrain(grid)
    for c in grid['cells']:
        z=_base(c,grid)
        if '_height' in c:
            h=c['topY']=c['_height']
            u,v=c.get('_slope',[0.,0.])
            low=h-2.5*(abs(u)+abs(v))-z
            if not all(math.isfinite(a) for a in (h,u,v,low)) or low<=.001:
                raise ValueError('地表最低点须高于地形底部，请降低坡度或提高中心。')
            c['layers']=math.ceil((low-1e-5)/2.5)
            if not 1<=c['layers']<=65535:
                raise ValueError('地表高度超限')
        if '_water_level' in c:
            c['waterY']=c['_water_level']
            if not math.isfinite(c['waterY']) or c['waterY']<=z+.125:
                raise ValueError('水面须高于水底地砖。')


def generate(doc,mode='raise',center=None,radius=5.,options=None):
    center=[0,0] if center is None else center
    options={} if options is None else options
    for k,val in dict(mode=mode,center=center,radius=radius,options=options).items():
        _check(val,BRUSH[k],k)
    color=options.get('color','#83A557').upper()
    if not re.fullmatch(r'#[A-F0-9]{6}',color):
        raise ValueError('涂色使用 #RRGGBB')
    parts,owner=_active(doc,options.get('id'))
    grid=deepcopy(owner['grid'])
    _refresh(grid)
    def distance(c):
        return math.hypot(-c['x']-center[0],c['z']-center[1])
    hits=[c for c in grid['cells'] if distance(c)<=radius+1e-7]
    if not hits:
        raise ValueError('笔刷没有覆盖现有格心，请调整中心或半径。每格边长 5 米。')
    ref=min(hits,key=distance)
    step=options.get('step',2.5)
    a=math.radians(options.get('direction',0))
    u,v=step/5*math.cos(a),step/5*math.sin(a)
    height=options.get('height',ref['waterY'] if ref['water'] else ref['topY'])
    water=options.get('height',ref['waterY'])
    changes=[]
    for cell in hits:
        was=deepcopy(cell)
        base=_base(cell,grid)
        if mode=='erase':
            cell['_erase']=True
        elif mode=='water':
            cell.update(water=True,_water_level=water)
        elif mode in ('raise','lower'):
            delta=step if mode=='raise' else -step
            if cell['water']:
                cell['_water_level']=cell['waterY']+delta
            else:
                cell['_height']=cell['topY']+delta
        elif mode in ('slope','flatten'):
            gradient=[u,v] if mode=='slope' else [0.,0.]
            h=height+gradient[0]*(-cell['x']-center[0])+gradient[1]*(cell['z']-center[1])
            cell.update(water=False,_height=h,_slope=gradient,surface=True)
            cell.pop('_water_level',None)
        else:
            if cell['water'] or cell['topY']<=base:
                raise ValueError('道路和涂色只刷陆地，请避开水面或先平整。')
            if mode=='road':
                cell.update(biome=1,surface=True)
                cell.pop('_paint',None)
            else:
                cell['_paint']=color
        if cell!=was:
            changes.append([-cell['x'],cell['z']])
    if not changes:
        raise ValueError('这次笔刷没有改动。')
    if mode=='erase':
        grid['cells']=[c for c in grid['cells'] if not c.get('_erase')]
    if not grid['cells']:
        raise ValueError('擦除会移走整组地形，请减小范围或使用隐藏。')
    _refresh(grid)
    result=terrain.build(doc,grid,owner['source'])
    result['operations'][:0]=[dict(cmd='hide',id=k,hidden=True) for k in parts]
    if len(json.dumps(result['operations'],ensure_ascii=False).encode())>7*1024**2:
        raise ValueError('笔刷操作超过单批次容量，未改变原稿。')
    result['summary'].update(mode=mode,center=center,radius=radius,hits=len(hits),changed=len(changes),
                             previous=owner['uid'],samples=changes[:16])
    result['notes'].append('试刷只处理圆内现有格心。采用后旧组暂藏，可撤销。道路使用石质地砖，涂色换成纯色表层。')
    return result
