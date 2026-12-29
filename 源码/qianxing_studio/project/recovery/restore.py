"""合并恢复。原稿只读，所有恢复均作为当前活稿的一次操作，仍走同一套锁和撤回。
参考自家 miliastra_studio.project.undo、miliastra_scene.engine，纳西妲 scene.rollback。
"""
from __future__ import annotations
from copy import deepcopy
import bpy
from . import archive as store, assets, sources
from .. import live, transaction, proposals, fields
from ..schema import STRUCTURED_RESTORE_ROOTS
from ..undo import get_attr_path, set_attr_path, history_candidate, history_order, mark_replay

from ..colors import paint

def active(doc):
    return {p.uid:p for p in doc.active_parts()}

def diff(doc,work):
    old,new=active(doc),active(work)
    changes=live.compare(old,new)
    for key in live.PROJECT_FIELDS:
        prev,now=getattr(doc,key),getattr(work,key)
        if prev!=now:changes.append(dict(uid='@project',change_kind='project_attr',path=key,before=deepcopy(prev),after=deepcopy(now)))
    accounted={c['uid'] for c in changes if c.get('path','').startswith('appearance.') or c.get('path')=='mesh_digest'}
    for k in old.keys() & new.keys():
        a,b=old[k],new[k]
        ao=a.source_meta.get('observed',{})
        bo=b.source_meta.get('observed',{})
        fields=[name for name in ('materials','modifiers','mesh') if ao.get(name)!=bo.get(name)]
        if 'materials' in fields and a.appearance==b.appearance:
            transaction.allowed(a,'material_slot')
        if 'modifiers' in fields or 'mesh' in fields and a.kind not in ('light','environment'):
            transaction.allowed(a,'mesh_digest')
        if not fields:continue
        if k not in accounted:
            changes.append(dict(change_kind='observed',uid=k,path='observed',fields=fields))
    return changes

def target(doc,request):
    scene=bpy.context.scene
    token=store.choose(scene,doc.project_uid,request)
    prior,meta=store.load(doc.project_uid,token,scene)
    if 'expected_source_revision' in request and (type(request['expected_source_revision'])!=int or request['expected_source_revision']!=prior.revision):
        raise ValueError('选定的旧版与当前所指的快照不一致')
    return token,prior,meta

def _restore_attr(work,source,request):
    p=transaction.by_id(work,request.get('id'))
    if p.uid not in source.parts or source.parts[p.uid].state=='deleted_by_user':
        raise ValueError('这个版本没有该零件，未按名字替换')
    old=source.parts[p.uid]
    path=request.get('path') or request.get('attribute')
    if not isinstance(path,str) or not path:raise ValueError('请选择要取回的属性')
    path={'color':'appearance.color','position':'location','rotation':'rotation_euler'}.get(path,path)
    root,*rest=path.split('.')
    if root not in STRUCTURED_RESTORE_ROOTS|{'location','rotation_euler','scale'} or root=='state':
        raise ValueError('只能取回登记的属性。顶点、修改器、材质节点和删除状态请用整版恢复')
    if any(not seg or seg.startswith('__') for seg in rest):raise ValueError('属性路径无效')
    if root=='transform':
        if rest:raise ValueError('变换的单轴请使用位置、转角或倍率')
        p.location,p.rotation_euler=old.location.copy(),old.rotation_euler.copy()
        transaction.edit(p,dict(scale=old.scale))
    elif root in ('location','rotation_euler','scale','size'):
        if rest and (len(rest)!=1 or rest[0] not in ('0','1','2')):raise ValueError('轴应为 0、1 或 2')
        values=getattr(p,root).copy()
        for i in ([int(rest[0])] if rest else range(3)):
            values[i]=getattr(old,root)[i]
        if root in ('scale','size'):transaction.edit(p,{root:values})
        else:setattr(p,root,values)
    elif path in ('appearance.color','appearance.color_argb','appearance.color_rgb'):
        for field in ('color','color_argb','color_rgb','custom_color_enabled'):
            p.appearance[field]=old.appearance[field]
    else:
        value=fields.property_value(old,path)
        current=fields.property_value(p,path)
        if value is fields.ABSENT and current is fields.ABSENT:raise ValueError('该零件没有这个属性')
        if root=='locks' and len(rest)>1:raise ValueError('锁定项没有子属性')
        try:
            set_attr_path(p,path,value if value is not fields.ABSENT else None,
                          check_lock=False,present=value is not fields.ABSENT)
        except (IndexError,KeyError,TypeError,AttributeError) as exc:
            raise ValueError('当前零件的参数结构有变化，请取回上一级属性') from exc
        if root=='locks':
            if not rest:p.lock_owners=deepcopy(old.lock_owners)
            elif rest[0] in old.lock_owners:p.lock_owners[rest[0]]=old.lock_owners[rest[0]]
            else:p.lock_owners.pop(rest[0],None)
    p.__post_init__()
    return p.uid

def preview(doc,r):
    token,prior,meta=target(doc,r)
    old,new=active(doc),active(prior)
    changes=live.compare(old,new)
    modified={c['uid'] for c in changes if c['change_kind']=='attr'}
    modified.update(k for k in old.keys()&new.keys() if old[k].source_meta.get('observed')!=new[k].source_meta.get('observed'))
    out=dict(store.describe(token,meta),current_revision=doc.revision,created=sorted(new.keys()-old.keys()),
             removed=sorted(old.keys()-new.keys()),modified=sorted(modified),
             message=f"第 {prior.revision} 版 · 取回 {len(new.keys()-old.keys())} 件，改 {len(modified)} 件，移除 {len(old.keys()-new.keys())} 件")
    if r.get('full'):out['changes']=changes
    if r.get('id'):
        p=transaction.by_id(prior,r['id'])
        out['record']=p.to_dict()
        if r.get('attribute'):out['value']=get_attr_path(p,r['attribute'])
    return out

def _changed_raw(doc,work,ids,meta,previous):
    before=active(doc)
    after=active(work)
    raw={}
    rebuild=[]
    for k in ids:
        if k not in after:continue
        p=after[k]
        s=meta['assets'].get(k)
        b=previous['assets'].get(k)
        if s and (k not in before or not b or s['signature']!=b['signature']):
            raw[k]=s
        elif not s and b and k in before:
            if p.kind=='manual':raise ValueError('找不到手改原件，不能用白模替换')
            rebuild.append(k)
        elif p.kind=='manual' and k not in before and not s:
            raise ValueError('恢复资料没有保存这个手改原件')
    return raw,rebuild

def _normal_materialize(factory,p):
    from .. import scene_lights
    obj=factory(p)
    if obj.type=='LIGHT':scene_lights.write_light(obj,p)
    elif p.kind=='primitive':paint(obj,p.appearance)
    obj['qx_id']=p.uid
    return obj

def _apply(doc,work,obs,changes,meta,previous,*,whole,actor):
    from ...commands import factory
    if not changes:return
    transaction.validate(doc,work,changes,actor=actor)
    sources.check_sources(work,obs,changes)
    if not whole:
        transaction.apply(doc,work,obs,changes,factory)
        return
    scene=bpy.context.scene
    from .. import impact
    initial=impact.start(doc,work,obs,changes)
    make=assets.with_edges(factory,work.project_uid,meta,scene)
    ids={c['uid'] for c in changes}
    raw,rebuild=_changed_raw(doc,work,ids,meta,previous)
    retained=set()
    with assets.loaded(scene,work,raw,retained) as loaded:
        temporary=[]
        try:
            for k in rebuild:
                loaded[k]=_normal_materialize(make,work.parts[k])
                temporary.append(loaded[k])
            with assets.swap(scene,work,obs,loaded):
                transaction.apply(doc,work,obs,changes,make,restored=loaded,prior_evaluation=initial)
            retained.update(k for k in loaded if k not in obs)
        finally:
            for obj in temporary:
                if not obj.users:bpy.data.objects.remove(obj)

def _neighbors(doc,obs,prior,meta,uid):
    from mathutils.bvhtree import BVHTree
    from ...assets.native import actual
    from ...io.exchange import tx,vertices
    import numpy as np
    p=prior.parts[uid]
    world=transaction.transform(p)
    entry=meta['assets'].get(uid)
    graph=bpy.context.evaluated_depsgraph_get()
    if entry:
        with assets.loaded(bpy.context.scene,prior,{uid:entry},set()) as loaded:
            obj=loaded[uid]
            if obj.type!='MESH' or obj.modifiers:
                return dict(unknown='旧件带修改器或不是网格，请在恢复副本核对接缝')
            pts=tx(vertices(obj.data),world)
            faces=[list(f.vertices) for f in obj.data.polygons]
    elif p.kind in ('primitive','native'):
        v,f=actual(p.prefab_id)
        pts=tx(v,world)
        faces=f.tolist()
    elif p.mesh_digest==doc.parts[uid].mesh_digest and obs[uid].type=='MESH':
        me=obs[uid].evaluated_get(graph).data
        pts=tx(vertices(me),world)
        faces=[list(f.vertices) for f in me.polygons]
    else:return dict(unknown='缺可比的旧表面，请在恢复副本核对接缝')
    if not faces:return dict(unknown='无面，无法计算接缝')
    tree=BVHTree.FromPolygons(pts.tolist(),faces)
    lo,hi=pts.min(0),pts.max(0)
    rows=[]
    for other,ob in obs.items():
        if other==uid or ob.type!='MESH' or not doc.parts[other].should_export():continue
        ev=ob.evaluated_get(graph)
        box=tx(ev.bound_box,ev.matrix_world)
        if (box.min(0)>hi+.5).any() or (box.max(0)<lo-.5).any() or not len(ev.data.polygons):continue
        q=tx(vertices(ev.data),ev.matrix_world)
        t=BVHTree.FromPolygons(q.tolist(),[list(f.vertices) for f in ev.data.polygons])
        touch=bool(tree.overlap(t))
        def nearest(b,v):
            return min((r[3] for x in v[::max(1,len(v)//1000)] if (r:=b.find_nearest(x))[0] is not None),default=float('inf'))
        gap=0 if touch else min(nearest(t,pts),nearest(tree,q))
        if gap<=.5:rows.append(dict(id=other,name=ob.name,intersects=touch,gap_mm=round(gap*1000,2)))
    return dict(items=sorted(rows,key=lambda x:x['gap_mm']),method='0.5 米内的网格，表面交叠或顶点到表面的抽样间距')

def _check_preview(doc,work,obs,changes,meta,whole,actor):
    from .. import trials,impact
    transaction.validate(doc,work,changes,actor=actor)
    if not whole:return impact.preview(doc,work,changes)
    previous=dict(assets={k:dict(signature=assets.signature(doc.parts[k],o))
                          for k,o in obs.items() if assets.needs_blob(doc.parts[k],o)})
    trial=deepcopy(work)
    with trials.sandbox(doc,obs) as copies:
        _apply(doc,trial,copies,changes,meta,previous,whole=True,actor=actor)
        return trial._achieved.get('indirect',{})

def restore(doc,obs,r,actor,save):
    duplicate=proposals.replay(doc,r)
    if duplicate:return duplicate
    if type(r.get('revision',doc.revision))!=int or r.get('revision',doc.revision)!=doc.revision or r.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError('当前工程或版本变化，请重新读稿后再恢复')
    token,prior,meta=target(doc,r)
    work=deepcopy(doc)
    whole=r['cmd'] not in ('restore_attribute','restore_property')
    if r['cmd']=='restore_part':
        uid=r.get('id')
        old=transaction.by_id(prior,uid)
        now=doc.parts.get(uid)
        if not now or old.parent_uid!=now.parent_uid or old.link or now.link or old.kind in ('group','light','environment') or any(p.parent_uid==uid for p in doc.active_parts()):
            raise ValueError('该件的归属或关联不明，请先检查父子件和联动关系')
        if any(now.locks.values()) or old.locks!=now.locks:raise ValueError('旧件和当前保护冲突，请先核对锁')
        work.parts[uid]=deepcopy(old)
        label=f'取回第 {prior.revision} 版 · {old.name}'
        changes=diff(doc,work)
        if not changes:return dict(message='这件与快照相同',count=0)
        if r.get('preview_only') or r.get('confirm_revision')!=doc.revision:
            indirect=_check_preview(doc,work,obs,changes,meta,whole,actor)
            return dict(id=uid,revision=doc.revision,changes=changes,preview=True,indirect=indirect,neighbors=_neighbors(doc,obs,prior,meta,uid),
                        message='只取回该件会覆盖列出的后续改动。核对后传 confirm_revision 为当前版号')
        if actor!='user' and now.manual_override_fields:raise ValueError('这件包含手改，请由作者在面板确认取回')
    elif whole:
        for field in live.PROJECT_FIELDS:setattr(work,field,deepcopy(getattr(prior,field)))
        for k,p in work.parts.items():
            if k not in prior.parts or prior.parts[k].state=='deleted_by_user':
                p.state='deleted_by_user'
        for p in prior.active_parts():work.parts[p.uid]=deepcopy(p)
        # 保留现有绑定和回编历史，补回断电前新导入的版本。
        for key,record in prior.gia_mapping.get('imports',{}).items():
            dst=work.gia_mapping.setdefault('imports',{})
            if key in dst and dst[key]['sha256']!=record['sha256']:
                raise ValueError('同编号来源的内容相冲突，已停止')
            dst[key]=deepcopy(record)
        label=f'取回第 {prior.revision} 版'
        changes=diff(doc,work)
    else:
        uid=_restore_attr(work,prior,r)
        transaction.move_descendants(doc,work)
        label=f"取回第 {prior.revision} 版 · {work.parts[uid].name} · {r.get('attribute') or r.get('path')}"
        changes=live.compare(doc.parts,work.parts)
    transaction.validate(doc,work,changes,actor=actor)
    if r.get('preview_only'):
        indirect=_check_preview(doc,work,obs,changes,meta,whole,actor) if changes else {}
        return dict(changes=changes,revision=doc.revision,preview=True,written=False,message=label,indirect=indirect)
    if not changes:
        return dict(proposals.result(doc,None,[]),restoredFromRevision=prior.revision,
                    message='当前内容和所选版本相同')
    op=live.record(work,changes,actor,label,proposals.digest(r),r.get('op_id'))
    # 锁和依赖检查先于历史落盘。手改数据的撤回同时保留两个完整、只读的版本。
    before,previous=save(bpy.context.scene,doc,obs)
    if whole:op.recovery=dict(before=before,after=token)
    _apply(doc,work,obs,changes,meta,previous,whole=whole,actor=actor)
    return dict(proposals.result(work,op.op_id,changes),restoredFromRevision=prior.revision,
                snapshot=token,achieved=op.achieved,message=label)

def replay_target(doc,r):
    if r.get('cmd') not in ('undo','redo'):return None
    redo=r['cmd']=='redo'
    op=history_candidate(doc,redo,r.get('op_id'))
    return op if op and op.recovery else None

def _overlap(path,other):
    if not path or not other:return True
    if path=='observed' or other=='observed':
        field=other if path=='observed' else path
        return field.split('.')[0] in ('appearance','mesh_digest','observed','material_slot')
    return path==other or path.startswith(other+'.') or other.startswith(path+'.')

def _verify_redo_input(doc,op,scene):
    """指定重做也必须处于当时的起点，尤其不能跳过同一属性的前置编辑。"""
    origin=None
    for change in op.changes:
        k,kind=change['uid'],change['change_kind']
        part=doc.parts.get(k)
        exists=part is not None and part.state!='deleted_by_user'
        if kind=='project_attr':
            path=change['path']
            ok=path in live.PROJECT_FIELDS and getattr(doc,path)==change['before']
        elif kind=='attr':
            ok=exists and fields.matches(part,change,'before',live.same)
        elif kind=='add_part':
            ok=not exists
        elif kind in ('observed','delete_part'):
            if origin is None:
                origin,_=store.load(doc.project_uid,op.recovery['before'],scene)
            old=origin.parts.get(k)
            ok=exists and old is not None
            if ok:
                before=old.source_meta.get('observed',{})
                now=part.source_meta.get('observed',{})
                ok=all(before.get(key)==now.get(key) for key in change.get('fields',('materials','mesh','modifiers')))
                if kind=='delete_part' and live.compare({k:old},{k:part}):
                    ok=False
        else:
            ok=False
        if not ok:
            raise ValueError(f"{k} 与恢复前的状态不符，请先重做前置操作")


def replay(doc,obs,r,actor,save):
    op=replay_target(doc,r)
    if not op:raise ValueError('未找到对应恢复操作')
    if type(r.get('revision',doc.revision))!=int or r.get('revision',doc.revision)!=doc.revision or r.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError('稿件或版本不一致，请重新核对')
    redo=r['cmd']=='redo'
    scene=bpy.context.scene
    source,meta=store.load(doc.project_uid,op.recovery['after' if redo else 'before'],scene)
    work=deepcopy(doc)
    pos=doc.history.index(op)
    # 重做时，先重做的前置步骤也会有新时戳。用原操作次序查冲突，并核对实际起点。
    if redo:
        later=defaultdict_paths(doc.history[pos+1:])
        _verify_redo_input(doc,op,scene)
    else:
        later=defaultdict_paths(other for other in doc.history if history_order(other)>history_order(op))
    for change in op.changes:
        k,kind=change['uid'],change['change_kind']
        path=change.get('path')
        if any(_overlap(path,x) for x in later.get(k,())):
            raise ValueError('恢复后这个属性又被修改，请先处理后面的操作')
        if kind=='project_attr':
            if path not in live.PROJECT_FIELDS:raise ValueError('工程字段不在可恢复清单')
            setattr(work,path,deepcopy(getattr(source,path)))
            continue
        if kind in ('add_part','delete_part'):
            if k in source.parts and source.parts[k].state!='deleted_by_user':
                work.parts[k]=deepcopy(source.parts[k])
            elif k in work.parts:
                work.parts[k].state='deleted_by_user'
            continue
        p=transaction.by_id(work,k)
        old=source.parts[k]
        if kind=='attr':
            fields.write(p,change,'after' if redo else 'before',check_lock=False)
        if kind=='observed' or path in ('mesh_digest','source_meta') or (path or '').startswith('appearance.'):
            p.source_meta['observed']=deepcopy(old.source_meta.get('observed',{}))
            p.manual_override_fields=deepcopy(old.manual_override_fields)
    changed=diff(doc,work)
    for p in {c['uid'] for c in changed if c['uid'] in work.parts}:work.parts[p].__post_init__()
    mark_replay(work,work.history[pos],redo)
    # 撤回、重做使用本次请求的身份。作者的历史操作不能替助手解除作者的锁。
    transaction.validate(doc,work,changed,actor=actor)
    _,previous=save(scene,doc,obs)
    _apply(doc,work,obs,changed,meta,previous,whole=True,actor=actor)
    return dict(proposals.result(work,op.op_id,changed),message=('重做' if redo else '撤回')+' · '+op.summary)

def defaultdict_paths(ops):
    touched={}
    for op in ops:
        if not op.undone:
            for c in op.changes:touched.setdefault(c['uid'],set()).add(c.get('path'))
    return touched
