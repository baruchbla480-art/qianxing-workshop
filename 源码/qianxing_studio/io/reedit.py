"""G04。保留 GIA 里面的原始块，按稳定编号把活稿的变化写回去。

读取顺序沿用纳西妲 backend/core/gia_import.py 的模板、归属、展示分层，
组合时用 protocol.math3d 统一坐标。逐字段写入只调用 protocol.preserve。
"""
from __future__ import annotations
import base64
import copy
import hashlib
from collections import Counter
import bpy
from mathutils import Matrix
import numpy as np
from .. import protocol as P
from ..protocol import math3d as M
from ..assets import native,surface
from ..modeling import primitives
from ..project import live,transaction,scene_lights
from ..project.schema import PartRecord,new_uid
from ..project.fingerprint import _digest
from ..config import checked_path

def split_asset(request):
    """独立文件入口，保留原稿的整份写回规则不变。"""
    from .split_files import execute
    return execute(request)

def trs(e):
    return dict(position=e.position,rotation=e.rotation,scale=e.scale)

def binding(item,owner,source):
    return dict(gia_doc=source,source_guid=item.guid,source_name=item.name,
                source_owner=owner,source_type='entity' if isinstance(item,P.GiaEntity) else 'decoration')

def make_part(item,uid,source,group,owner=None,parent_uid=None):
    tid=item.template_id
    shape=P.PREFAB_ID_TO_PRIMITIVE.get(tid)
    if tid==P.TRIANGLE_PATCH_PREFAB_ID:
        shape='triangle_patch'
    if tid==P.HOST_PREFAB_ID:
        kind,shape='group','empty_host'
    elif shape:
        kind='primitive'
    else:
        kind='native'
        try:
            entry=native.entry(tid)
            if not native.file_of(tid).is_file():
                kind='proxy'
        except (ValueError,FileNotFoundError,KeyError):
            kind='proxy'
    world=trs(item) if owner is None else M.compose_native_trs(trs(owner),trs(item))
    loc=P.native_to_blender_pos(world['position'])
    rot=P.native_to_blender_rot_rad(world['rotation'])
    scale=P.native_to_blender_scale(world['scale'])
    return PartRecord(uid=uid,name=item.name or f'编号 {tid}',kind=kind,shape=shape,
              prefab_id=tid,location=list(loc),rotation_euler=list(rot),scale=list(scale),
              parent_uid=parent_uid,export_group=group,source_meta=binding(item,owner.guid if owner else None,source),
              semantic_role='宿主' if kind=='group' else '子装饰' if owner else '独立件',appearance=item.appearance.to_dict(),
              collision=item.collision,climbable=item.climbable,model_visible=item.model_visible,
              is_static=getattr(item,'is_static',True),out_of_range_display_mode=item.out_of_range_display_mode,
              enable_out_of_range_run=item.enable_out_of_range_run)

def read_parts(g,key):
    roots=[]
    children=[]
    resources=[]
    uids={}
    for e in g.entities:
        if e.guid in uids:
            raise ValueError(f'根件编号 {e.guid} 重复，无法确定归属')
        uid=new_uid()
        uids[e.guid]=uid
        roots.append(make_part(e,uid,key,e.name or str(e.guid)))
    for e in g.entities:
        for i,d in enumerate(e.decorations):
            child=make_part(d,new_uid(),key,e.name or str(e.guid),e,uids[e.guid])
            child.params.update(child_order=i,source_order=i)
            children.append(child)
    for d in g.loose_decorations:
        children.append(make_part(d,new_uid(),key,'无归属装饰'))
    for row in g.lights+g.environments:
        uid=new_uid()
        p=scene_lights.from_record(row,uid,uids)
        uids[row['guid']]=uid
        p.export_group='灯光和天色'
        p.source_meta.update(gia_doc=key,source_guid=row['guid'],source_type=p.kind,source_name=row['name'])
        resources.append(p)
    return roots+children+resources

def object_factory(fallback):
    """批量造件共享贴图和解析结果，每件保留独立且可编辑的网格。"""
    models={}
    materials={}
    created=[]
    def create(p):
        if p.kind not in ('native','primitive'):
            return fallback(p)
        key=(p.prefab_id,P.normalize_appearance(p.appearance).fingerprint_tuple() if p.kind=='native' else None)
        if key in models:
            me=models[key].copy()
        elif p.kind=='native':
            me=surface.raw_mesh(p.prefab_id,p.name)
            surface.load_surface(me,p.prefab_id,p.appearance,materials,created)
            models[key]=me
        else:
            me=primitives.make_mesh(p.shape)
            models[key]=me
        ob=bpy.data.objects.new(p.name,me)
        if p.shape in ('wire_box','wire_cylinder'):
            ob['qx_wire_note']='只核对外框，实际线粗未知'
        return ob
    return create

def load(doc,obs,r,factory):
    path=checked_path(r.get('path',''),{'.gia','.zip'})
    blob=path.read_bytes()
    # 单个 ZIP 可包含跨版本场景。让每一份保有自己的原始文件和编号空间。
    archive=blob.startswith(b'PK')
    docs=P.import_gia_archive(blob) if archive else [P.import_gia_bytes(blob,name=path.stem)]
    count=sum(len(d.entities)+len(d.all_decorations())+len(d.lights)+len(d.environments) for d in docs)
    if not count:
        raise ValueError("没有可编辑的实体、灯或天色")
    if count+len(doc.active_parts())>16000:
        raise ValueError("导入后超过 16,000 件，请分稿打开")
    work=copy.deepcopy(doc)
    imports=work.gia_mapping.setdefault('imports',{})
    report=[]
    keys=[]
    for g in docs:
        key=new_uid('gia')
        data=P.export_gia_bytes(g) if archive else blob
        parts=read_parts(g,key)
        if len({(p.source_meta['source_type'],p.source_meta['source_guid']) for p in parts})!=len(parts):
            raise ValueError('源稿中有重复的物件编号，保留文件并停止合并')
        for p in parts:
            work.add_part(p)
            keys.append(p.uid)
        info=dict(id=key,name=g.export_name,sha256=hashlib.sha256(data).hexdigest(),version=g.game_version,
                  roots=len(g.entities),decorations=len(g.all_decorations()),lights=len(g.lights),skies=len(g.environments),
                  proxies=[dict(id=p.uid,template_id=p.prefab_id,name=p.name) for p in parts if p.kind=='proxy'],
                  graphs=len(g.node_graphs),warnings=g.warnings,mode=g.mode)
        report.append(info)
        imports[key]=dict(info,bytes=base64.b64encode(data).decode('ascii'),source_path=str(path),
                          source_sha256=hashlib.sha256(blob).hexdigest(),archive=archive)
    if not doc.active_parts() and len(docs)==1:
        work.name=docs[0].export_name
    changes=live.compare(doc.parts,work.parts)
    transaction.validate(doc,work,changes)
    if r.get('preview_only'):
        return dict(count=len(keys),documents=report,preview=True,written=False,revision=doc.revision)
    op=live.record(work,changes,r.get('_actor','user'),'读回 · '+path.stem,_digest(r),r.get('op_id'))
    transaction.apply(doc,work,obs,changes,object_factory(factory))
    return dict(count=len(keys),documents=report,op_id=op.op_id,revision=work.revision,
                ids=keys,project=work.project_uid)

def source_document(doc,key):
    rec=doc.gia_mapping.get('imports',{}).get(key)
    if not rec:
        raise ValueError("稿件没有相应的原文件记录")
    data=base64.b64decode(rec['bytes'],validate=True)
    if hashlib.sha256(data).hexdigest()!=rec['sha256']:
        raise ValueError("源文件记录损坏，停止写回")
    return P.import_gia_bytes(data,name=rec['name'])

def actual_name(part):
    meta=part.source_meta
    if part.name==meta.get('gia_start',{}).get('name'):
        return meta.get('source_name',part.name)
    return part.name

def use_source(doc,r):
    if r.get('mode') not in (None,'preserve'):
        return None
    ids={p.source_meta.get('gia_doc') for p in doc.exportable_parts()}-{None}
    if not ids and r.get('mode')!='preserve':
        return None
    key=r.get('source')
    if not key and len(ids)==1:
        key=next(iter(ids))
    if key not in ids:
        raise ValueError("请先指定要改回哪一份原文件，或改选独立件和多组")
    if r.get('selected') or r.get('groups'):
        raise ValueError("保留原文件时请输出整份，选中导出请使用独立件或分组")
    return key

def update_item(item,part,world,parent,changed_parent):
    """未改过的原值不以 Blender 浮点数覆盖，尤其保留原欧拉角与原始强度。"""
    base=part.source_meta['gia_start']
    item.name=actual_name(part)
    item.source_id=part.uid
    for k in ('model_visible','out_of_range_display_mode','enable_out_of_range_run','collision','climbable'):
        setattr(item,k,getattr(part,k))
    if hasattr(item,'is_static') and item.is_static!=part.is_static:
        item.is_static=part.is_static
        item.dynamic=not part.is_static
    if item.appearance.fingerprint_tuple()!=P.normalize_appearance(part.appearance).fingerprint_tuple():
        item.appearance=P.normalize_appearance(part.appearance)
    if not changed_parent and all(live.same(base[k],getattr(part,k)) for k in ('location','rotation_euler','scale')):
        return
    local=M.decompose_to_parent_native(world,trs(parent)) if parent else world
    for key in ('position','rotation','scale'):
        val=local[key]
        if key=='rotation':
            if np.allclose(P.native_rotation_matrix(item.rotation),P.native_rotation_matrix(val),rtol=0,atol=1e-6):
                continue
        elif live.same(getattr(item,key),val):
            continue
        setattr(item,key,tuple(val))

def world_for(part,obs):
    graph=bpy.context.evaluated_depsgraph_get()
    return P.blender_matrix_to_native_trs(obs[part.uid].evaluated_get(graph).matrix_world,
                                           mirror_symmetric_x=part.kind=='primitive')

def repack(doc,obs,sources,key):
    g=source_document(doc,key)
    active={p.source_meta['source_guid']:p for p in doc.exportable_parts() if p.source_meta.get('gia_doc')==key
            and p.source_meta.get('source_guid') is not None}
    index={x['uid']:x for x in sources}
    roots={}
    detached=[]
    all_deco=list(g.loose_decorations)
    g.loose_decorations=[]
    for e in g.entities:
        all_deco.extend(e.decorations)
        e.decorations=[]
        part=active.get(e.guid)
        if not part:
            if e.graph_guid or g.node_graphs:
                raise ValueError(f"{e.name} 属于含节点图的旧工程，请先保留该根以免断开引用")
            continue
        if part.parent_uid:
            raise ValueError(f"{part.name} 原来是根，请改用多组导出新的父子关系")
        roots[part.uid]=e
        x=index.get(part.uid)
        if x:
            x.update(guid=e.guid,owner=None)
        update_item(e,part,world_for(part,obs),None,False)
    g.entities=list(roots.values())
    for d in all_deco:
        part=active.get(d.guid)
        if not part:
            continue
        before=part.source_meta
        parent=roots.get(part.parent_uid)
        if part.parent_uid and not parent:
            raise ValueError(f"{part.name} 的新宿主不在这份原文件里")
        if not parent and before.get('source_owner') is not None:
            raise ValueError(f"{part.name} 已脱离宿主，请另存为独立件或重新挂接")
        changed=False
        if parent:
            pp=doc.parts[part.parent_uid]
            base=pp.source_meta['gia_start']
            changed=parent.guid!=before.get('source_owner') or any(not live.same(base[k],getattr(pp,k)) for k in ('location','rotation_euler','scale'))
            parent.decorations.append(d)
            d.owner_id=parent.guid
        else:
            g.loose_decorations.append(d)
        if part.uid in index:
            index[part.uid].update(guid=d.guid,owner=d.owner_id)
        update_item(d,part,world_for(part,obs),parent,changed)
    taken={a.guid for a in g.entities+g.all_decorations()}
    for x in sources:
        if 'guid' in x:continue
        p=doc.parts[x['uid']]
        parent=roots.get(p.parent_uid)
        kind='decoration' if parent else 'entity'
        guid=P.reserve_ids(1,kind=kind,avoid=taken)[0]
        taken.add(guid)
        if parent:
            local=M.decompose_to_parent_native(x['row'],trs(parent))
            d=P.GiaDecoration(guid=guid,owner_id=parent.guid,**{**x['row'],**x['extra'],**local})
            parent.decorations.append(d)
        else:
            e=P.GiaEntity(guid=guid,is_static=p.is_static,dynamic=not p.is_static,**x['row'],**x['extra'])
            g.entities.append(e)
        x.update(guid=guid,owner=parent.guid if parent else None)
    for e in g.entities:
        if any('child_order' in active[d.guid].params for d in e.decorations if d.guid in active):
            original={d.guid:i for i,d in enumerate(e.decorations)}
            e.decorations.sort(key=lambda d:active[d.guid].params.get('child_order',original[d.guid]) if d.guid in active else original[d.guid])
        ids=[d.guid for d in e.decorations]
        if len(ids)>P.MAX_DECORATIONS_PER_HOST:
            raise ValueError(f"{e.name} 子件超过 999，请改用多组自动拆分")
        if set(e.dep_decoration_ids)!=set(ids) or (ids!=e.dep_decoration_ids and
                any(active[d.guid].params.get('child_order')!=active[d.guid].params.get('source_order')
                    for d in e.decorations if d.guid in active)):
            e.dep_decoration_ids=ids
    return g
