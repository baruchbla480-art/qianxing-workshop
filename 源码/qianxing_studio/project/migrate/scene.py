"""旧模板稿，保留原始参数、模板实例、隶属关系和零件级覆盖。"""
from __future__ import annotations
import copy
import json
import numpy as np
from . import v1
from .parts import Package, unique
from ...config import ROOT,checked_path
from ...protocol import math3d as M
from ...protocol.specs import HOST_PREFAB_ID
from ...assets import native

def catalog():
    # 旧稿只用原目录的支点值。没有记录时从现用版本原件实测，禁止回到代理盒。
    path=ROOT/'资产/catalog.json'
    if not path.is_file():return {}
    return json.loads(checked_path(path,{'.json'}).read_bytes())['assets']

def measure(doc):
    known=catalog()
    ids={str(p.prefab_id) for p in v1.compile_scene(doc,catalog=known).parts if p.shape.startswith('native_')}
    for key in ids:
        v,_=native.actual(key)
        lo=v.min(axis=0)[[0,2,1]]
        hi=v.max(axis=0)[[0,2,1]]
        row=known.setdefault(key,dict(ground_contact_offset_y=float(lo[1])))
        row.update(local_bbox_min=lo.tolist(),local_bbox_max=hi.tolist(),local_bbox_size=(hi-lo).tolist(),
                   mesh_verified=True,confidence='measured_glb')
    return known

def parameters(doc,o):
    if o['kind']!='template_instance':return o.get('params',{})
    template=doc['templates'][o['template_id']]
    overrides=o.get('overrides',{})
    result=v1.parametric._deep_merge(template.get('params',{}),overrides.get('params',{}))
    for key in o.get('locked_fields',()):
        if key in overrides.get('locked_values',{}):result[key]=copy.deepcopy(overrides['locked_values'][key])
    return result

def compile_old(pack,doc,*,cameras=True):
    pack.name=doc['name']
    pack.format='miliastra-scene.v1'
    result=v1.compile_scene(doc,catalog=measure(doc))
    objects={o['id']:o for o in doc['objects']}
    pack.meta=dict(document=copy.deepcopy(doc),openings=[{k:v.tolist() if isinstance(v,np.ndarray) else v
        for k,v in row.items()} for row in result.openings],revision=result.revision,
        project=result.project_id,lineage=result.lineage_id)
    # 一扇带洞的墙仍能整墙移动，也能直接选具体窗框。位置以原始父件支点为准。
    def parent(key):return ['owner',key] if key is not None else None
    for oid,o in objects.items():
        name=o.get('name',oid)
        lock={'all':True} if o.get('management') in ('protected','readonly_ref') else {}
        pack.add(parent(oid),name+' · 部件',M.native_to_blender_matrix(result.object_world_matrices[oid]),
            parent=parent(o.get('parent_id')),tid=HOST_PREFAB_ID,role=o['kind'],group=name,visible=False,locks=lock,
            params=dict(qx_tree='ASSEMBLY',qx_root_kind='EMPTY',qx_root_size=[.1]*3,
                        legacy_parameters=parameters(doc,o),legacy_overrides=o.get('overrides',{})),
            metadata=dict(owner_id=oid,legacy_uid=oid,management=o.get('management','generated')))
    for row in result.parts:
        o=objects[row.owner_id]
        params=dict(part_id=row.part_id,ground_mode=row.ground_mode,
                    legacy_geometry=row.metadata)
        p=pack.add(row.part_id,row.name,M.native_to_blender_matrix(row.world_matrix),tid=row.prefab_id,
            role=row.semantic_role,group=row.export_group or row.owner_name,parent=parent(row.owner_id),params=params,
            appearance=row.appearance,locks={'all':True} if row.management in ('protected','readonly_ref') else {},
            collision=row.collision['is_active'],climb=row.collision['penetrable'],static=row.is_static,template=row.template_id,
            metadata=dict(legacy_uid=row.part_id,legacy_parent=row.root_object_id,owner_id=row.owner_id,
                          management=row.management,legacy_shape=row.shape))
    if cameras and doc.get('cameras'):
        from .rig import add_cameras
        add_cameras(pack,doc['cameras'])
    return pack

def recompile(work,uid,changes):
    from .. import transaction as tx,live
    from ..undo import three_way_merge_part
    part=tx.by_id(work,uid)
    stamp=part.source_meta
    if stamp.get('legacy_format')!='miliastra-scene.v1' or 'owner_id' not in stamp:
        raise ValueError('请选择旧模板稿里的墙、门、街道、楼梯或其他参数件')
    inst=stamp['legacy_instance']
    old_record=work.settings['legacy_sources'][inst]
    source=old_record['data']['document']
    new=copy.deepcopy(source)
    o=next(row for row in new['objects'] if row['id']==stamp['owner_id'])
    if not isinstance(changes,dict) or not changes:raise ValueError('请填写要调整的旧稿参数')
    if set(changes)&set(o.get('locked_fields',())) or o.get('management') in ('protected','readonly_ref'):
        raise ValueError('这部分已由旧稿作者保护，未自动放开')
    if o['kind']=='template_instance' and changes.keys()-parameters(new,o).keys():
        raise ValueError('未在旧模板中找到参数 '+'、'.join(sorted(changes.keys()-parameters(new,o).keys())))
    dst=o.setdefault('overrides',{}) if o['kind']=='template_instance' else o
    dst.setdefault('params',{}).update(copy.deepcopy(changes))
    def plan(data):
        return compile_old(Package(old_record['source'],old_record['sha256'],inst),data,cameras=False)
    from ..limits import LimitError,bounded_value,stairs
    if o['kind']=='stairs':stairs(o['params'],o['id'])
    before=plan(source)
    try:after=plan(new)
    except v1.ParametricConstraintError as exc:
        known=parameters(source,next(v for v in source['objects'] if v['id']==o['id']))
        names=dict(opening_width='门宽',opening_height='门高',width='宽度',sill_height='窗台高度',
                   height='高度',total_height='总高度',available_depth='进深',count='数量')
        if len(changes)==1:
            key=next(iter(changes))
            target,base=changes[key],known.get(key)
            if key in names and all(type(x) in (int,float) and np.isfinite(x) for x in (base,target)) and target!=base:
                entries=measure(source)
                def accepts(value):
                    dst['params'][key]=value
                    try:v1.compile_scene(new,catalog=entries)
                    except (TypeError,ValueError,KeyError,ArithmeticError):return False
                    return True
                bound=bounded_value(base,target,accepts,integer=key=='count')
                high=target>base
                detail={('max_' if high else 'min_')+key:bound,'requested':target}
                other='可增大墙面或移动相邻洞口' if o['kind']=='wall_opening' else '也可减少重复件或调整相邻构件的间距'
                unit=' 份' if key=='count' else ' 米'
                raise LimitError(f"{o.get('name',o['id'])} 的{names[key]}{'最多' if high else '至少'} {bound:.9g}{unit}",
                    detail,[f'可改为 {bound:.9g}{unit}',other],object_id=o['id']) from exc
        limits=exc.feasible_range
        hints={'available_right_bay':'右侧可用净宽','available_left_bay':'左侧可用净宽',
               'max_opening_width':'当前门心的最大门宽','max_opening_width_with_windows':'保留相邻窗时对应的门宽上限',
               'max_opening_height':'最大洞高','min_available_depth':'建议最小进深'}
        suggestions=[f'{hints[key]} {v:g} 米' for key,v in limits.items() if key in hints]
        raise LimitError(o.get('name',o['id'])+' 的尺寸放不下',limits,
             [*suggestions,'保持原尺寸，分开调整宽度、高度和留白'],object_id=o['id']) from exc
    used={p.name for p in work.active_parts()}
    touched=[]
    for key,p in before.parts.items():
        current=work.parts.get(key)
        if current is None or current.state=='deleted_by_user':continue
        if key not in after.parts:
            modified=set(current.manual_override_fields)
            modified.update(ch['path'] for ch in live.compare({key:p},{key:current})
                            if ch['path'] not in ('name','source_meta','mesh_digest'))
            if current.state=='temp_hidden':
                old_record.setdefault('hidden_slots',{})[key]=True
                modified.discard('state')
            if current.is_locked('delete'):modified.add('移除锁')
            if modified:
                raise ValueError('重算会删除改过的部件，保留现稿 '+current.name+' · '+'、'.join(sorted(modified)))
            # 自动缩减的槽位从当前配方释放。只有人明确删掉的槽位保留删除标记。
            work.parts.pop(key)
            touched.append(key)
            continue
        planned=after.parts[key]
        if not live.compare({key:p},{key:planned}):continue
        merged,conflicts=three_way_merge_part(p,current,planned)
        if conflicts:raise ValueError('参数变动与后来手改或保护冲突，保留原稿 '+current.name+' · '+str(conflicts[0]['field']))
        if current.mesh_digest and current.source_meta.get('canonical_mesh') not in (None,current.mesh_digest):
            raise ValueError('保留手改网格，未重算 '+current.name)
        work.parts[key]=merged
        touched.append(key)
    for key in after.parts:
        if key in before.parts:continue
        if key in work.parts:
            if work.parts[key].state=='deleted_by_user':continue
            raise ValueError('重算身份冲突，已保留原稿')
        p=after.parts[key]
        if old_record.get('hidden_slots',{}).pop(key,None):
            p.state='temp_hidden'
            if not old_record['hidden_slots']:old_record.pop('hidden_slots')
        p.name=unique(p.name,used)
        work.add_part(p)
        touched.append(key)
    old_record['data']=after.meta
    return touched
