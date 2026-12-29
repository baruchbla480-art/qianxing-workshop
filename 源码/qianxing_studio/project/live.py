"""单一 .blend 主稿。借用 stage4/live 的实物快照和 stage3_car 的指针登记与指纹。"""
import base64
import copy
import json
import math
import zlib
import numpy as np
import bpy
from mathutils import Matrix, Euler, Vector
from .schema import PartRecord, OperationRecord, ProjectDocument, new_uid
from .fingerprint import _mesh_digest, _material_digest, _geometry, _digest, matrix_list, _json, _rna
from .colors import paint, material_color, hex_color
from .undo import get_attr_path, set_attr_path, _lock_aspect_for_path
from ..protocol import normalize_appearance

KEY='qx_project'
LINKS='qx_bindings'
TRANSFORMS={'location','rotation_euler','scale','size','parent_uid'}
FIELDS=('name','kind','shape','prefab_id','state','parent_uid','export_group','export_enabled',
        'location','rotation_euler','scale','size','collision','climbable','is_static','model_visible',
        'out_of_range_display_mode','enable_out_of_range_run','appearance','params','locks',
        'material_slot','semantic_role','template_uid','anchors','source_meta','mesh_digest','lock_owners','link',
        'generated_baseline')

def read(scene):
    text=scene.get(KEY)
    if text is None:
        return ProjectDocument(name=scene.name)
    try:
        data=json.loads(zlib.decompress(base64.b64decode(text,validate=True)))
        return ProjectDocument.from_dict(data)
    except Exception as exc:
        raise ValueError("稿件记录损坏，已停止修改并保留全部物体") from exc

def write(scene,doc,obs):
    raw=_json(doc.to_dict()).encode('utf8')
    value=base64.b64encode(zlib.compress(raw,2)).decode('ascii')
    scene[LINKS]={k:ob for k,ob in obs.items() if ob and ob.name in scene.objects}
    scene[KEY]=value
    scene["qx_revision"]=doc.revision
    scene["qx_steps"]=_json([[op.op_id,op.summary,op.actor,op.undone] for op in doc.history[-40:]])
    from . import recovery
    recovery.on_write(scene,doc,obs)

def vec(v):
    return [float(x) for x in v]

def same(a,b):
    if isinstance(a,(int,float)) and isinstance(b,(int,float)) and not isinstance(a,bool) and not isinstance(b,bool):
        return math.isclose(a,b,abs_tol=2e-6,rel_tol=3e-7)
    if isinstance(a,(tuple,list)) and isinstance(b,(tuple,list)):
        return len(a)==len(b) and all(same(x,y) for x,y in zip(a,b))
    return a==b

def signed_trs(m,preferred):
    """分解后选回有符号的三个局部轴，避免两个负号折进旋转而丢失操作身份。"""
    pos,q,mag=m.decompose()
    if all((mag[i]<0)==(preferred[i]<0) for i in range(3)):
        return pos,q,mag
    signs=[-1. if (mag[i]<0)!=(preferred[i]<0) else 1. for i in range(3)]
    if signs[0]*signs[1]*signs[2]>0:
        q=(q.to_matrix() @ Matrix.Diagonal(Vector(signs))).to_quaternion()
        mag=Vector([mag[i]*signs[i] for i in range(3)])
    return pos,q,mag

def _lineage_arrays(mesh):
    tag=mesh.attributes.get('qx_lineage')
    if not tag or tag.domain!='FACE' or tag.data_type!='INT' or not len(mesh.polygons):return
    ids=np.empty(len(mesh.polygons),np.int32)
    tag.data.foreach_get('value',ids)
    if ids.min()<=0:return
    offsets=np.empty(len(ids)+1,np.int32)
    mesh.polygons.foreach_get('loop_start',offsets[:-1])
    offsets[-1]=len(mesh.loops)
    indices=np.empty(len(mesh.loops),np.int32)
    mesh.loops.foreach_get('vertex_index',indices)
    positions=np.empty(len(mesh.vertices)*3,np.float32)
    mesh.vertices.foreach_get('co',positions)
    return ids,offsets,positions.reshape(-1,3)[indices]


def _face_witness(arrays,start=0,end=None):
    """把每个原面标签、角数、各角控制点一起核对。允许仅顶点号变化和焊接。"""
    if arrays is None:return
    import hashlib
    ids,offsets,points=arrays
    if end is None:end=len(ids)
    h=hashlib.sha256()
    h.update(ids[start:end])
    h.update(np.diff(offsets[start:end+1]))
    h.update(points[offsets[start]:offsets[end]])
    return [int(ids[start]),end-start,h.hexdigest(),hashlib.sha256(ids[start:end]).hexdigest()]


def _rejoin_witness(doc,part,prior,removed,mesh):
    """只在同一个控制网格分离的各块有可核实的合并前记录时继承。
    编辑器合并依次追加各来源的面，按各块首标签识别次序，不按删除顺序猜。
    """
    meta=part.source_meta
    owner=meta.get('face_owner')
    table=meta.get('face_origins')
    count=len(table or (meta.get('free') or {}).get('faces',[]))
    if not count or not (table or owner) or len(mesh.polygons)!=count:return
    members=[part]+[doc.parts[k] for k in removed]
    family={x.uid for x in members}
    if len([x for x in members if x.cloned_from_uid not in family])!=1:return
    blocks={}
    for x in members:
        info=x.source_meta
        if (info.get('uncertain') or info.get('confirmed_mesh') or info.get('face_owner')!=owner
                or info.get('face_origins')!=table):return
        old=prior if x is part else info.get('observed',{})
        if old.get('matrix')!=meta['observed'].get('matrix') or old.get('face_labels_changed'):return
        proof=old.get('face_witness')
        if not proof or proof[0] in blocks:return
        blocks[proof[0]]=proof
    arrays=_lineage_arrays(mesh)
    if arrays is None:return
    ids=arrays[0]
    if ids.max()>count or len(np.unique(ids))!=count:return
    start=0
    while start<count:
        proof=blocks.pop(int(ids[start]),None)
        if not proof or start+proof[1]>count or _face_witness(arrays,start,start+proof[1])!=proof:return
        start+=proof[1]
    if not blocks:return [part.mesh_digest,meta['observed']['face_witness'],list(removed)]


def observe(ob,graph,cache,part):
    if ob.mode=='EDIT':
        ob.update_from_editmode()
    evaluated=ob.evaluated_get(graph)
    if evaluated==ob and ob.hide_viewport:
        raise ValueError(f"{ob.name} 已被视图层停用，不能读取最终网格。请改用 H 临时隐藏")
    m=evaluated.matrix_world.copy()
    try:
        transform=matrix_list(m)
    except ValueError as exc:
        raise ValueError(f"{ob.name} · {exc}") from exc
    local=[x*y for x,y in zip(ob.scale,ob.delta_scale)]
    p,q,s=signed_trs(m,part.scale if ob.parent else local)
    kind=ob.type
    md=None
    if kind in ('MESH','FONT','CURVE','SURFACE'):
        key=(evaluated.data.as_pointer(),ob.data.as_pointer(),kind)
        if key not in cache:
            cache[key]=_geometry(evaluated,graph)
        md=cache[key]
    elif kind=='LIGHT':
        d=evaluated.data
        md=_digest([d.type,_rna(d,{'name','use_fake_user','show_expanded','use_extra_user'}),list(d.color)])
    elif kind=='CAMERA':
        d=evaluated.data
        md=_digest([d.type,_rna(d,{'name','use_fake_user','show_expanded','use_extra_user'}),
                    _rna(d.dof,set()),getattr(d.dof.focus_object,'name_full',None)])
    elif kind!='EMPTY':
        md=_digest([kind,ob.name_full,getattr(ob.data,'name',None)])
    mats=[_material_digest(sl.material,cache) for sl in evaluated.material_slots]
    color=material_color(evaluated.active_material) if mats else None
    rgb=hex_color(evaluated.color)
    if kind=='LIGHT':
        color=hex_color(evaluated.data.color)
    prior=part.source_meta.get('observed',{})
    appearance=part.appearance.copy()
    if not prior and part.kind=='manual':
        appearance=normalize_appearance({'color':color or rgb}).to_dict()
    elif prior and (prior.get('mat_color')!=color or prior.get('object_color')!=rgb):
        selected=color if color and prior.get('mat_color')!=color else rgb
        from ..protocol.appearance import replace_color
        appearance=replace_color(appearance,selected).to_dict()
    mod_signature=[]
    for mod in ob.modifiers:
        mod_signature.append((mod.type,mod.name,mod.show_viewport,mod.show_render,_rna(mod,{'name','show_expanded'})))
    info=dict(mesh=md,materials=_digest(mats),mat_color=color,object_color=rgb,
              modifiers=_digest(mod_signature),matrix=transform,
              basis=_digest([matrix_list(ob.matrix_basis),matrix_list(ob.matrix_parent_inverse),
                             [c.type for c in ob.constraints]]),
              hidden=bool(ob.hide_get() or (ob.hide_render and not ob.get('qx_invisible'))),type=kind)
    if kind=='MESH' and (part.source_meta.get('face_owner') or part.source_meta.get('face_origins')):
        marker=('face_witness',ob.data.as_pointer())
        if marker not in cache:cache[marker]=_face_witness(_lineage_arrays(ob.data))
        previous=prior.get('face_witness')
        witness=cache[marker]
        if witness:info['face_witness']=witness
        if prior.get('face_labels_changed') or (previous and (not witness or
                (previous[1]==witness[1] and previous[3:]!=witness[3:]))):
            # 保留上次观察与本次之间的标签改动。不能靠再同步一次就重置信任。
            info['face_labels_changed']=True
    extras={}
    if kind=='LIGHT':
        from .scene_lights import read_light
        extras['params'],info['lamp']=read_light(evaluated,part,prior)
    parent=ob.parent.get('qx_id') if ob.parent else None
    if 'qx_return' in bpy.context.scene:
        preset=json.loads(bpy.context.scene['qx_return'])['objects'].get(part.uid)
        if preset:info['hidden']=preset[0] or (ob.hide_render and not ob.get('qx_invisible'))
    state='temp_hidden' if info['hidden'] else 'normal'
    rot=q.to_euler('XYZ',Euler(part.rotation_euler,'XYZ'))
    size=vec(evaluated.dimensions) if kind not in ('EMPTY','LIGHT','CAMERA') else vec(part.size)
    return dict(name=ob.name,location=vec(p),rotation_euler=vec(rot),scale=vec(s),size=size,
                mesh_digest=md,appearance=appearance,parent_uid=parent,state=state,**extras),info

def compare(before,after):
    changes=[]
    for k in dict.fromkeys((*before,*after)):
        a=before.get(k)
        b=after.get(k)
        if a is None:
            changes.append(dict(change_kind='add_part',uid=k,after_part=b.to_dict()))
            continue
        if b is None or (a.state!='deleted_by_user' and b.state=='deleted_by_user'):
            changes.append(dict(change_kind='delete_part',uid=k,before_part=a.to_dict(),after_part=b.to_dict() if b else None))
            continue
        for field in FIELDS:
            old=getattr(a,field)
            new=getattr(b,field)
            if field=='source_meta':
                from .fields import authored_source
                old=authored_source(old)
                new=authored_source(new)
            if same(old,new):
                continue
            if field in ('location','size','scale','rotation_euler'):
                pairs=[(field+'.'+str(i),v,w) for i,(v,w) in enumerate(zip(old,new))]
            elif field in ('appearance','locks','params','lock_owners','anchors'):
                from .fields import leaves
                changes.extend(leaves(k,field,old,new,same))
                continue
            else:
                pairs=[(field,old,new)]
            for path,v,w in pairs:
                if not same(v,w):
                    changes.append(dict(change_kind='attr',uid=k,path=path,before=copy.deepcopy(v),after=copy.deepcopy(w)))
    return changes

PROJECT_FIELDS=('name','settings','definitions','design','variants','active_variant')

def diff(before,after):
    changes=compare(before.parts,after.parts)
    for field in PROJECT_FIELDS:
        a,b=getattr(before,field),getattr(after,field)
        if a!=b:
            changes.append(dict(change_kind='project_attr',uid='@project',path=field,
                                before=copy.deepcopy(a),after=copy.deepcopy(b)))
    return changes


def record(doc,changes,actor,summary,payload_hash,op_id=None):
    n=doc.revision
    op=OperationRecord(op_id or new_uid('edit'),n,n+1,summary,payload_hash,actor,changes=changes)
    doc.history.append(op)
    doc.parent_revision,doc.revision=n,n+1
    return op

def is_linked_wall(doc,part):
    """只接受同一已登记变体中有原始连接记录的墙，不以接触或名称判断。"""
    if not doc.variants or part.params.get('variant_role')!='wall' or part.state=='deleted_by_user':
        return False
    group=doc.parts.get(part.parent_uid)
    source=group and group.params.get('variant_source')
    node=part.params.get('variant_node')
    if not isinstance(node,str) or not isinstance(source,str) or source not in doc.variants:
        return False
    original=doc.parts.get(part.cloned_from_uid)
    if original and part.parent_uid==original.parent_uid:
        return False
    data=doc.variants[source]['graph']['nodes'].get(node,{})
    return ('qx_wall_level' in part.params or
            (data.get('type')=='wall' and any(isinstance(e,dict) and e.get('mode')=='linked'
                                             for e in data.get('links',[]))))


def sync(*,scene=None, persist=True):
    sc=scene or bpy.context.scene
    doc=read(sc)
    if sc!=bpy.context.scene:
        raise ValueError("请先切换到这份稿件")
    layer=bpy.context.view_layer
    layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    registered=sc.get(LINKS,{})
    obs={}
    new={}
    cache={}
    for ob in sc.objects:
        if ob.get('qx_helper') or ob.get('qx_preview'):
            continue
        key=ob.get('qx_id')
        if not key or key not in doc.parts or key in obs or registered.get(key)!=ob:
            source=doc.parts.get(key)
            clone=copy.deepcopy(source) if source else PartRecord(new_uid(),ob.name,'manual',shape=None,prefab_id=None,collision=False)
            if source:
                clone.cloned_from_uid=key
                clone.source_meta.setdefault('face_owner',source.cloned_from_uid or key)
                clone.uid=new_uid()
                clone.locks={}
                clone.lock_owners={}
                clone.link={}
                clone.generated_baseline=None
                from .rebuild import remap_ports
                remap_ports(clone,{},detach=True)
                clone.source_meta.pop('source_guid',None)
            clone.source_meta['added_by']='user'
            clone.export_enabled=ob.type in ('MESH','CURVE','FONT','SURFACE','LIGHT','META') or (source and source.export_enabled) or False
            key=clone.uid
            new[key]=clone
            if persist and not ob.library:
                ob['qx_id']=key
        obs[key]=ob
    changes=[]
    touched={}
    prior_mesh={}
    original_linked={}
    for key,ob in obs.items():
        part=new.get(key) or doc.parts[key]
        old=copy.deepcopy(part)
        row,info=observe(ob,graph,cache,part)
        prior=part.source_meta.get('observed',{})
        for name,value in row.items():
            if not same(getattr(part,name),value):
                setattr(part,name,value)
        part.source_meta['observed']=info
        if ob.type=='MESH' and (part.source_meta.get('face_origins') or part.source_meta.get('segments')):
            from ..modeling.surgery import origins
            if not part.source_meta.get('uncertain'):
                try:origins(part,ob.data)
                except ValueError:
                    # 手改导致原面记录丢失。保留网格和原始记录，暂停自动替换与导出。
                    part.source_meta['uncertain']=sorted(part.source_meta.get('segments') or [part.uid])
        if key in new:
            doc.add_part(part)
            changes.extend(compare({},{key:part}))
        else:
            direct=compare({key:old},{key:part})
            detailed=[v for v in ('materials','modifiers','basis','matrix','mesh') if info.get(v)!=prior.get(v)]
            if direct or detailed:
                if old.link or is_linked_wall(doc,old):original_linked[key]=old
                touched[key]=detailed
                if 'mesh' in detailed:prior_mesh[key]=prior
                part.manual_override_fields=sorted(set(part.manual_override_fields)|{c.get('path','state') for c in direct}|set(detailed))
                changes.extend(direct)
                if not direct or any(item in detailed for item in ('materials','modifiers')) and not any(c.get('path','').startswith('appearance') for c in direct):
                    changes.append(dict(change_kind='observed',uid=key,path='observed',fields=detailed))
    for key,part in doc.parts.items():
        if key not in obs and part.state!='deleted_by_user':
            changes.append(dict(change_kind='delete_part',uid=key,before_part=part.to_dict()))
            part.state='deleted_by_user'
    removed=[c['uid'] for c in changes if c['change_kind']=='delete_part' and c['before_part']['kind'] not in ('group','light','environment')]
    if removed:
        for uid,changed in touched.items():
            if 'mesh' in changed and obs[uid].type=='MESH' and len(obs[uid].data.polygons):
                part=doc.parts[uid]
                old=copy.deepcopy(part)
                part.source_meta.pop('rejoin_witness',None)
                witness=_rejoin_witness(doc,part,prior_mesh[uid],removed,obs[uid].data)
                if witness:part.source_meta['rejoin_witness']=witness
                part.source_meta['uncertain']=removed
                changes.extend(compare({uid:old},{uid:part}))
    if changes:
        from .scene_lights import sync_links
        sync_links(doc,new,obs,changes)
        summary='手改 · '+str(len({x['uid'] for x in changes}))+' 件'
        if persist and original_linked:
            from . import linked,transaction
            from ..commands import factory
            before=copy.copy(doc)
            before.parts={**doc.parts,**original_linked}
            work=copy.deepcopy(doc)
            try:
                linked.propagate(before,work)
                derived=diff(doc,work)
                if derived:
                    transaction.validate(doc,work,derived)
                    all_changes=changes+derived
                    count=len({c['uid'] for c in derived})
                    record(work,all_changes,'user',summary+f'，联动 {count} 件',_digest(all_changes))
                    result=transaction.apply(doc,work,obs,derived,factory)
                    return work,result,all_changes
            except (ValueError,RuntimeError,PermissionError) as exc:
                # 实物手改已发生。保住它，拒绝写不完整的一组联动，并在历史和面板说明。
                summary+=' · 联动暂停，'+str(exc)
                if hasattr(sc,'qx'):sc.qx.status=summary
        record(doc,changes,'user',summary,_digest(changes))
    if persist and (changes or KEY not in sc):
        write(sc,doc,obs)
    return doc,obs,changes

def update_observed(doc,obs,keys):
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    cache={}
    for k in keys:
        if k not in obs or k not in doc.parts:
            continue
        part=doc.parts[k]
        row,info=observe(obs[k],graph,cache,part)
        part.mesh_digest=info['mesh']
        # 试改副本同原件共用 Blender 名字空间，保留工作稿里的原名或提议的新名。
        if not bpy.context.scene.get('qx_trial_copy'):part.name=obs[k].name
        part.source_meta['observed']=info
        if part.kind in ('primitive','native','recipe_mesh'):
            part.source_meta.setdefault('canonical_mesh',part.mesh_digest)
        if part.source_meta.get('source_guid') and 'gia_start' not in part.source_meta:
            part.source_meta['gia_start']=dict(name=part.name,location=row['location'],rotation_euler=row['rotation_euler'],
                                              scale=row['scale'],parent_uid=part.parent_uid)
        for x in ('location','rotation_euler','scale','size'):
            if not same(getattr(part,x),row[x]):
                setattr(part,x,row[x])

def summary(doc,obs,*,full=False):
    rows=[]
    for part in doc.active_parts():
        ob=obs.get(part.uid)
        row=dict(id=part.uid,name=part.name,kind=part.shape or part.kind,template_id=part.prefab_id,
                 position=part.location,rotation=[math.degrees(a) for a in part.rotation_euler],
                 scale=part.scale,size=part.size,color=part.appearance.get('color'),
                  locks=part.locks,group=part.export_group,state=part.state,parent=part.parent_uid,
                  linked=part.link.get('family'),exceptions=part.link.get('exceptions',[]),variant=part.link.get('variant'),
                 collision=part.collision,climbable=part.climbable,export=part.export_enabled,
                 selected=bool(ob and ob.select_get()),manual=part.manual_override_fields,
                 mesh=part.mesh_digest,material=part.source_meta.get('observed',{}).get('materials'))
        if ob and ob.mode=='EDIT' and ob.type=='MESH':
            ob.update_from_editmode()
            row.update(selected_faces=[f.index for f in ob.data.polygons if f.select],
                       selected_vertices=[v.index for v in ob.data.vertices if v.select])
        if full:
            row['record']=part.to_dict()
        rows.append(row)
    return dict(project=doc.project_uid,name=doc.name,revision=doc.revision,objects=rows,
                history=[dict(id=o.op_id,actor=o.actor,summary=o.summary,undone=o.undone,
                              revision=o.revision_after,ids=sorted({c['uid'] for c in o.changes})) for o in doc.history[-40:]])
