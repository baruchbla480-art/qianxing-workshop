"""千星灯和天色使用和零件相同的 UID、操作台账及源记录。数值校验只在协议层做。"""
from __future__ import annotations
import math
from mathutils import Matrix,Euler
import bpy
from .schema import PartRecord,new_uid
from .colors import rgba,hex_color
from .. import protocol as P
from ..protocol import math3d as M
from ..protocol.appearance import strict_bool
from ..protocol.appearance import parse_hex_rgb

# Blender 的聚光沿局部 -Z，游戏前向 +Z 交换 Y/Z 后朝 Blender +Y。
LIGHT_BASIS=Matrix.Rotation(math.pi/2,3,'X')
# 工作室的能量换算仅供本地预览，原灯的强度数值以千星为准。
WATTS=100.
LIGHT_FIELDS=('kind','radius','intensity','draw_distance','angle','enabled')
ENV_FIELDS=('hour','stars','star_density','star_intensity','milky_way','milky_intensity',
            'clouds','cloud_intensity','follows_clock','applies_at_start')
RESOURCE_KINDS={'light','environment'}

def to_light_rotation(game):
    rotation=Euler(P.native_to_blender_rot_rad(game),'XYZ').to_matrix()
    return list((rotation@LIGHT_BASIS).to_euler('XYZ'))

def from_light_rotation(rot):
    m=Euler(rot,'XYZ').to_matrix()@LIGHT_BASIS.transposed()
    return P.blender_to_native_rot_deg(m.to_euler('XYZ'))

def clean_params(data,keys):
    return {k:data[k] for k in keys if k in data and data[k] is not None}

def from_record(row,uid,links=None):
    source=row['category']==48
    args=dict(name=row['name'],uid=uid,kind='light' if source else 'environment',shape=None,prefab_id=None,
              semantic_role='灯光' if source else '天色',size=[0.]*3,collision=False,is_static=True,
              params=clean_params(row,LIGHT_FIELDS if source else ENV_FIELDS))
    if source:
        args.update(location=list(P.native_to_blender_pos(row['position'])),rotation_euler=to_light_rotation(row['rotation']),
                    appearance=P.normalize_appearance(dict(color=row['color'])).to_dict())
    else:
        mapping=links or {}
        args['params']['light_ids']=[mapping.get(k,k) for k in row['light_ids']]
        args['source_meta']=dict(curve_fields=row.get('curve_fields',[]))
    return PartRecord(**args)

def resource(r):
    name=r.get('name') or ('天色' if r['cmd']=='environment' else '聚光灯' if r.get('kind')=='spot' else '点光灯')
    uid=r.get('id') or new_uid()
    data={**r.get('params',{}),**r}
    if r['cmd']=='environment':
        sky=P.make_environment(1,name,**clean_params(data,ENV_FIELDS))
        p=from_record(sky,uid)
        p.params['light_ids']=list(data.get('light_ids',[]))
        if 'day_curve' in data:
            from .day_cycle import validate as validate_curve
            validate_curve(data['day_curve'])
            p.params['day_curve']=data['day_curve']
    else:
        rotation=r.get('rotation')
        angle=from_light_rotation([math.radians(x) for x in rotation]) if rotation is not None else (90.,0.,0.)
        native=P.make_light(1,name,P.blender_to_native_pos(r.get('position',(0.,0.,3.))),
                            color=r.get('color','#FFF5DB'),rotation=angle,**clean_params(data,LIGHT_FIELDS))
        p=from_record(native,uid)
    p.export_group=r.get('group','灯光和天色')
    # 只保留摆景时的来源与初始值，供重排识别手改件。灯光协议字段仍由白名单生成。
    stamp=r.get('params',{}).get('qx_scene')
    if isinstance(stamp,dict):
        from copy import deepcopy
        p.params['qx_scene']=deepcopy(stamp)
    return p

def validate(p):
    if p.kind=='light':
        P.make_light(1,p.name,P.blender_to_native_pos(p.location),color=p.appearance['color'],
                     rotation=from_light_rotation(p.rotation_euler),**clean_params(p.params,LIGHT_FIELDS))
    if p.kind=='environment':
        P.make_environment(1,p.name,**clean_params(p.params,ENV_FIELDS))
        from .day_cycle import validate as validate_curve
        validate_curve(p.params.get('day_curve',[]))
        ids=p.params.get('light_ids',[])
        if not isinstance(ids,list) or not all(type(k) in (str,int) and k for k in ids) or len(set(ids))!=len(ids):
            raise ValueError("天色下的灯编号无效或重复")


def validate_links(doc):
    for sky in doc.active_parts():
        if sky.kind!='environment':continue
        validate(sky)
        for key in sky.params.get('light_ids',[]):
            if type(key)==int and sky.source_meta.get('gia_doc'):continue
            target=doc.parts.get(key)
            if not target or target.state=='deleted_by_user' or (target.kind!='light' and
                    target.source_meta.get('observed',{}).get('type')!='LIGHT'):
                raise ValueError(f"{sky.name} 指向不存在的灯 {key}")


def link(doc,obs,r,actor):
    from .. import command
    from .transaction import by_id
    sky=by_id(doc,r.get('id'))
    if sky.kind!='environment':
        raise ValueError('最后选择要修改的天色')
    selected=r.get('light_ids',[k for k,v in obs.items() if v.type=='LIGHT' and v.select_get()])
    mode=r.get('mode','add')
    if not isinstance(selected,list) or not all(isinstance(k,str) and k in obs and obs[k].type=='LIGHT' for k in selected):
        raise ValueError('请选择有效的灯')
    if len(set(selected))!=len(selected):raise ValueError('同一盏灯不必重复选择')
    if mode not in ('add','remove','set') or (not selected and mode!='set'):
        raise ValueError('请先选中需要挂入或移出的灯')
    previous=sky.params.get('light_ids',[])
    if mode=='add':keys=list(dict.fromkeys(previous+selected))
    if mode=='remove':keys=[k for k in previous if k not in selected]
    if mode=='set':keys=list(selected)
    result=command(dict(cmd='edit',id=sky.uid,light_ids=keys,label='调整天色关联灯',
                        **{k:r[k] for k in ('revision','project','op_id') if k in r}),actor=actor)
    return dict(result,light_ids=keys,message=f"{sky.name} · {len(keys)} 盏灯")


def after_copy(doc,uid,clone_uid):
    for p in doc.active_parts():
        if p.kind=='environment' and uid in p.params.get('light_ids',[]) and clone_uid not in p.params['light_ids']:
            p.params['light_ids'].append(clone_uid)


def unlink_light(doc,key):
    for p in doc.active_parts():
        if p.kind=='environment' and key in p.params.get('light_ids',[]):
            p.params['light_ids'].remove(key)

def sync_links(doc,new,obs,changes):
    """原生 Shift+D、新建关联组和 X 删除也走同一份灯表。一次手改算一步。"""
    from .live import compare
    from copy import deepcopy
    removed={c['uid'] for c in changes if c['change_kind']=='delete_part'}
    clones=[(p.cloned_from_uid,k) for k,p in new.items() if p.cloned_from_uid and obs[k].type=='LIGHT']
    if removed or clones:
        for sky in doc.active_parts():
            if sky.kind!='environment':continue
            ids=sky.params.get('light_ids',[])
            updated=list(dict.fromkeys([k for k in ids if k not in removed]+[k for src,k in clones if src in ids]))
            if updated==ids:continue
            old=deepcopy(sky)
            sky.params['light_ids']=updated
            if sky.uid in new:
                entry=next(c for c in changes if c['change_kind']=='add_part' and c['uid']==sky.uid)
                entry['after_part']=sky.to_dict()
            else:
                changes.extend(compare({sky.uid:old},{sky.uid:sky}))


def make_object(p):
    if p.kind=='environment':
        ob=bpy.data.objects.new(p.name,None)
        ob.empty_display_type='CIRCLE'
        ob.empty_display_size=.16
        ob.show_name=False
        return ob
    data=bpy.data.lights.new(p.name,'SPOT' if p.params.get('kind')=='spot' else 'POINT')
    return bpy.data.objects.new(p.name,data)

def write_light(ob,p):
    if ob.type!='LIGHT':
        return
    ps=p.params
    d=ob.data
    typ=ps.get('kind',d.type.lower()).upper()
    if typ not in ('POINT','SPOT'):
        raise ValueError("只有点光和聚光能作为千星灯")
    if d.type!=typ:
        d.type=typ
        d=ob.data
    d.color=rgba(p.appearance['color'])[:3]
    d.energy=ps['intensity']*WATTS if ps.get('enabled',True) else 0.
    d.use_custom_distance=True
    d.cutoff_distance=ps['radius']
    if d.type=='SPOT':
        d.spot_size=math.radians(ps.get('angle',60.))
    ob['qx_draw_distance']=ps['draw_distance']
    ob['qx_light_enabled']=ps.get('enabled',True)

def read_light(ob,part,prior):
    d=ob.data
    ps=part.params.copy()
    vals=dict(kind=d.type.lower(),radius=d.cutoff_distance if d.use_custom_distance else 10.,
              enabled=bool(ob.get('qx_light_enabled',True)),draw_distance=ob.get('qx_draw_distance',100.),
              intensity=d.energy/WATTS)
    if d.type=='SPOT':
        vals['angle']=math.degrees(d.spot_size)
    old=prior.get('lamp')
    if old:
        for k,v in vals.items():
            if v!=old.get(k):
                ps[k]=v
    elif part.kind!='light':
        ps.update(vals)
    if vals['kind']!='spot':
        ps.pop('angle',None)
    return ps,vals

def add_to(g,doc,obs,*,source=None,selected=False,assigned=None,request=None):
    """只覆盖有明确实物改动的字段，保留原始时间曲线和未知块。"""
    lights={e['guid']:e for e in g.lights}
    skies={e['guid']:e for e in g.environments}
    ids={}
    rows=[]
    skipped=[]
    request=request or {}
    scope=request.get('group_scope','AUTO')
    selected=selected or request.get('selected') or scope in ('SELECTED','ACTIVE','MULTI','EMPTY')
    def matches(p,o):
        if assigned is not None:return p.uid in assigned
        if request.get('groups') is not None and p.export_group not in request['groups']:return False
        if scope=='COLLECTION':
            from ..protocol.blender_groups.ownership import _collection_enabled
            pool=bpy.context.scene.collection
            if not any(_collection_enabled(c,request.get('collections',())) and o.name in c.all_objects for c in (pool,*pool.children_recursive)):return False
        if not selected or o.select_get():return True
        parent=o.parent
        while parent:
            if parent.select_get() and (parent.type=='EMPTY' or scope in ('ACTIVE','MULTI','EMPTY') and not request.get('selected')):return True
            parent=parent.parent
        return False
    linked={k for p in doc.exportable_parts() if p.kind=='environment' and p.uid in obs
            and matches(p,obs[p.uid]) for k in p.params.get('light_ids',[])}
    for part in doc.exportable_parts():
        ob=obs.get(part.uid)
        if ob is None or (part.kind!='environment' and ob.type!='LIGHT'):
            continue
        if source is not None and part.source_meta.get('gia_doc') not in (None,source):
            continue
        if not matches(part,ob) and part.uid not in linked:
            continue
        if ob.type=='LIGHT' and ob.data.type not in ('SPOT','POINT'):
            skipped.append(part.name+' · '+ob.data.type+' 没有对应的千星灯')
            continue
        guid=part.source_meta.get('source_guid') if source else (assigned or {}).get(part.uid)
        if not guid:
            guid=next(iter(P.reserve_ids(1,kind='environment' if part.kind=='environment' else 'light',
                                         avoid=(*lights,*skies,*ids.values()))))
        ids[part.uid]=guid
        rows.append((part,ob,guid))
    if skipped:
        raise ValueError("请先关闭这些预览灯的导出，避免无声丢失。"+'、'.join(skipped))
    seen=set()
    for p,ob,guid in rows:
        seen.add(guid)
        target=skies if p.kind=='environment' else lights
        original=target.get(guid)
        meta=p.source_meta.get('gia_start',{})
        name=original['name'] if original and p.name==meta.get('name') else p.name
        if p.kind=='environment':
            refs=p.params.get('light_ids',[])
            missing=[x for x in refs if x not in ids and x not in lights]
            if missing:
                raise ValueError(f"{p.name} 引用了不在本次导出的灯 {missing[:3]}")
            new=P.make_environment(guid,name,light_ids=[ids.get(x,x) for x in refs],**clean_params(p.params,ENV_FIELDS))
        else:
            unit=bpy.context.scene.unit_settings.scale_length
            from ..protocol.blender_groups.prefabs import output_matrix
            inherited=p.params.get('qx_output')
            parent=p
            while parent.parent_uid in doc.parts:
                parent=doc.parts[parent.parent_uid]
                inherited=parent.params.get('qx_output',inherited)
            spec=request.get('output_transform',inherited) if source is None else None
            transform=Matrix.Scale(unit,4) @ output_matrix(spec)
            world=ob.evaluated_get(bpy.context.evaluated_depsgraph_get()).matrix_world
            pos=P.blender_to_native_pos(transform @ world.translation)
            direction=(transform.to_3x3() @ world.to_quaternion().to_matrix())
            axis=-direction.col[2].normalized()
            orient=direction.to_quaternion()
            forward=-(orient.to_matrix().col[2])
            rotation=from_light_rotation((forward.rotation_difference(axis) @ orient).to_euler('XYZ'))
            if original:
                from .live import same
                if same(meta.get('location'),p.location):pos=original['position']
                if same(meta.get('rotation_euler'),p.rotation_euler):rotation=original['rotation']
            new=P.make_light(guid,name,pos,rotation=rotation,color=p.appearance['color'],
                            **clean_params(p.params,LIGHT_FIELDS))
        if original:
            original.update(new)
        else:
            target[guid]=new
    g.lights=[v for k,v in lights.items() if k in seen]
    g.environments=[v for k,v in skies.items() if k in seen]
    return ids

def settings_report(doc,obs):
    from ..assets import luminous
    warnings=[]
    lamps=[]
    skies=[]
    for p in doc.exportable_parts():
        ob=obs.get(p.uid)
        if p.kind=='environment':
            skies.append(dict(id=p.uid,name=p.name,curve_fields=p.source_meta.get('curve_fields',[]),**p.params))
        if ob and ob.type=='LIGHT':
            lamps.append(dict(id=p.uid,name=p.name,position=p.location,rotation=list(map(math.degrees,p.rotation_euler)),**p.params))
            if ob.data.type not in ('POINT','SPOT'):
                warnings.append(dict(id=p.uid,name=p.name,reason=ob.data.type+' 不支持，请改点灯或聚光'))
            else:
                warnings.append(dict(id=p.uid,name=p.name,reason='阴影软度、聚光边缘和 Blender 的节点仅供预览'))
    candidates=luminous.scene(doc,obs)
    return dict(warnings=warnings,lights=lamps,environments=skies,luminous=candidates,
                message=f"{len(lamps)} 盏灯 · {len(skies)} 套天色 · {len(candidates)} 件需核对自亮",
                scale='千星亮度每 1 单位在 Blender 预览为 100 W',game='没在游戏里看过')
