"""命令在记录副本中排练，全部合法再改物体。只写涉及的属性。"""
import copy
import math
import re
from collections import defaultdict
import bpy
import numpy as np
from mathutils import Matrix,Euler,Vector
from . import live,scene_lights
from .schema import PartRecord, ProjectDocument, new_uid
from .fingerprint import _digest
from .colors import paint,paint_existing
from .undo import history_candidate, mark_replay, selective_undo_operation, set_attr_path, get_attr_path, _lock_aspect_for_path
from ..protocol import get_primitive_spec,normalize_appearance,primitive_local_scale_from_size_blender
from ..protocol.appearance import strict_bool

def vec3(v, name='三轴数据'):
    if not isinstance(v,(list,tuple)) or len(v)!=3 or any(type(n) not in (int,float) or not math.isfinite(n) for n in v):
        raise ValueError(f'{name}需要三个有限数值')
    return list(map(float,v))

def by_id(doc,k):
    if not k:
        ob=bpy.context.active_object
        k=ob.get('qx_id') if ob else None
    if k not in doc.parts or doc.parts[k].state=='deleted_by_user':
        raise ValueError("请先选中要改的零件，不能用重名物体代替")
    return doc.parts[k]

def appearance(base,r):
    incoming=dict(r.get('appearance',{}))
    if 'color' in r:
        incoming['color']=r['color']
    app=dict(base)
    if incoming.keys() & {'color','color_rgb','tint'}:
        for name in ('color','color_rgb','color_argb','tint'):
            app.pop(name,None)
        app['custom_color_enabled']=any(incoming.get(k) is not None for k in ('color','color_rgb','tint'))
    app.update(incoming)
    for field in ('color_strength','blend_mode','metallic','smoothness','fill_material','finish_mode',
                  'custom_color_enabled','custom_material_enabled','custom_finish_enabled',
                  'override_decor_color','override_decor_material','override_decor_finish'):
        if field in r:
            app[field]=r[field]
    supplied=incoming.keys()|r.keys()
    if 'fill_material' in supplied and 'custom_material_enabled' not in supplied:
        app['custom_material_enabled']=bool(app['fill_material'])
    if supplied&{'metallic','smoothness','finish_mode'} and 'custom_finish_enabled' not in supplied:
        app['custom_finish_enabled']=True
    return normalize_appearance(app).to_dict()

def new_part(r):
    try:
        spec=get_primitive_spec(r.get('kind','box'),include_extra=True)
    except KeyError as exc:
        raise ValueError(str(exc)) from exc
    uid=r.get('id') or new_uid()
    if not isinstance(uid,str) or not re.fullmatch(r'[\w.\-]{1,60}',uid) or len(uid.encode())>62:
        raise ValueError("零件编号请用不超过 60 字节的字母、数字或短横线")
    size=list(spec.get('unit_size_blender',[0.,0.,0.]))
    p=PartRecord(uid, str(r.get('name') or spec['zh']), 'group' if spec['category']=='host' else 'primitive',
                 shape=spec['name'],prefab_id=spec['prefab_id'],collision=False,size=size,
                 appearance=normalize_appearance({'color':'#E0D3B7'}).to_dict())
    if 'position' not in r and spec['category']!='host':
        height=r.get('size',size)
        if not isinstance(height,(tuple,list)) or len(height)!=3:
            raise ValueError("尺寸需要三个数")
        r=dict(r,position=[0.,0.,-spec['bounds_min_blender'][2]*(height[2]/size[2] if size[2] else 1.)])
    if 'climbable' not in r and p.kind=='primitive' and r.get('model_visible',True):
        prefs=getattr(bpy.context.scene,'qx_spatial',None)
        if prefs:p.climbable=prefs.climb
    edit(p,r)
    return p

def edit(part,r):
    if 'size' in r and 'scale' in r:
        raise ValueError("尺寸和倍率只能选一个")
    if 'replacement' in r:
        from .patch import change_template
        change_template(part,r['replacement'])
    if 'position' in r:
        part.location=vec3(r['position'],'位置')
    if 'translate' in r:
        part.location=[v+x for v,x in zip(part.location,vec3(r['translate']))]
    if 'rotation' in r:
        part.rotation_euler=[math.radians(x) for x in vec3(r['rotation'],'角度')]
    if 'scale' in r:
        scale=vec3(r['scale'],'倍率')
        if min(map(abs,scale))<1e-7:
            raise ValueError('不支持零缩放')
        part.size=[abs(a*b/c) for a,b,c in zip(part.size,scale,part.scale)]
        part.scale=scale
    if 'size' in r:
        size=vec3(r['size'],'尺寸')
        if part.kind=='primitive' and (not part.mesh_digest or part.source_meta.get('canonical_mesh')==part.mesh_digest):
            values=primitive_local_scale_from_size_blender(part.shape,size)
            part.scale=[math.copysign(x,y) for x,y in zip(values,part.scale)]
        else:
            if any(x<=0 or y<=0 for x,y in zip(size,part.size)):
                raise ValueError('有一轴没有厚度，请改用倍率')
            part.scale=[a*b/c for a,b,c in zip(part.scale,size,part.size)]
        part.size=size
    for x in ('collision','climbable','is_static','model_visible','enable_out_of_range_run','export_enabled'):
        if x in r:
            setattr(part,x,strict_bool(r[x],x))
    for field,attr in [('name','name'),('group','export_group'),('role','semantic_role'),('state','state'),
                       ('parent','parent_uid'),('template','template_uid'),('material_slot','material_slot')]:
        if field in r:
            setattr(part,attr,r[field])
    if 'out_of_range_display_mode' in r:
        mode=r['out_of_range_display_mode']
        if type(mode)!=int or mode not in (0,1,2):
            raise ValueError("远处显示模式须为 0、1、2")
        part.out_of_range_display_mode=mode
    if 'params' in r:
        part.params.update(copy.deepcopy(r['params']))
    if part.kind in scene_lights.RESOURCE_KINDS:
        keys=scene_lights.LIGHT_FIELDS if part.kind=='light' else scene_lights.ENV_FIELDS+('light_ids',)
        part.params.update(scene_lights.clean_params(r,keys))
        scene_lights.validate(part)
    if r.get('evaluated_mesh') is True:
        part.kind='manual'
        part.shape=part.prefab_id=None
        part.params['qx_evaluated_mesh']=True
    if 'link' in r:
        from .linked import relation
        part.link=relation(r['link'])
    if 'anchors' in r:
        part.anchors=copy.deepcopy(r['anchors'])
    if 'locks' in r:
        for key,value in r['locks'].items():
            part.set_lock(key,value)
    if not isinstance(part.name,str) or not part.name.strip():
        raise ValueError("名称不能为空")
    part.appearance=appearance(part.appearance,r)
    part.__post_init__()

def allowed(p,path):
    if path.split('.')[0] in ('locks','lock_owners'):
        return
    aspect=_lock_aspect_for_path(path)
    if p.is_locked(aspect):
        lock=p.protecting_lock(aspect)
        who=p.lock_owners.get(lock,'未记录')
        caption={'size':'尺寸','all':'整件','position':'位置','rotation':'转角','color':'颜色','style':'风格','structure':'结构',
                 'delete':'删除','geometry':'造型','group':'分组','material':'材质','transform':'变换','appearance':'外观'}
        who={'user':'你','ai':'AI'}.get(who,who)
        raise ValueError(f"{p.name} 的{caption.get(lock,lock)}（{lock}）已被{who}锁定，整批未执行")

def validate(before,work,changes,*,actor='user'):
    from . import trials
    trials.check(before,work,changes)
    if actor!='user':
        for c in changes:
            p=before.parts.get(c['uid'])
            if p and c.get('path','').startswith(('locks.','lock_owners.')):
                key=c['path'].partition('.')[2]
                if p.locks.get(key) and p.lock_owners.get(key,'user')!=actor:
                    raise ValueError(f'{p.name} 的 {key} 锁属于其他人，请由本人解锁')
    scene_lights.validate_links(work)
    if any(p.anchors for p in work.parts.values() if p.state!='deleted_by_user'):
        from .rebuild import check_edges
        check_edges(work)
    live_ids={k for k,p in work.parts.items() if p.state!='deleted_by_user'}
    from .limits import capacity,MAX_PARTS
    if len(live_ids)>MAX_PARTS:
        capacity(len(live_ids),sum(p.uid in live_ids for p in before.active_parts()))
    checked_assets=set()
    for ch in changes:
        k=ch['uid']
        candidate=work.parts.get(k)
        if (k not in checked_assets and candidate and candidate.kind=='native' and k in live_ids
                and (ch['change_kind']=='add_part' or ch.get('path') in ('prefab_id','source_meta','appearance'))):
            from ..assets import native
            native.confirm_part(candidate)
            checked_assets.add(k)
        if k in before.parts:
            allowed(before.parts[k],ch.get('path','state'))
            if before.parts[k].source_meta.get('uncertain') and actor!='user':
                raise ValueError('面来源未确认，已暂停自动修改')
            if ch.get('path')=='source_meta' and (ch.get('before') or {}).get('free_token')!=(ch.get('after') or {}).get('free_token'):
                for key in ('mesh_digest','size'):allowed(before.parts[k],key)
            if ch.get('path')=='parent_uid':
                for parent in (ch.get('before'),ch.get('after')):
                    if parent in before.parts:allowed(before.parts[parent],'parent_uid')
        if ch['change_kind']=='add_part':
            parent=ch['after_part'].get('parent_uid')
            if parent in before.parts:allowed(before.parts[parent],'parent_uid')
        if ch['change_kind']=='delete_part':
            parent=ch['before_part'].get('parent_uid')
            if parent in before.parts:allowed(before.parts[parent],'parent_uid')
        p=work.parts.get(k)
        if p and k in live_ids:
            seen={k}
            target=p.parent_uid
            while target:
                if target not in live_ids or target in seen:
                    raise ValueError(f'{p.name} 缺少父件或产生循环，整批未执行')
                seen.add(target)
                target=work.parts[target].parent_uid
    if any(p.parent_uid and p.parent_uid not in live_ids for p in work.active_parts()):
        raise ValueError("请先把下属零件换到另一组，再移除这一组")

def transform(p):
    return Matrix.LocRotScale(Vector(p.location),Euler(p.rotation_euler,'XYZ'),Vector(p.scale))

def move_descendants(before,work):
    """算出父件变化造成的世界变换。子件与父件一起校锁、落盘、撤回。"""
    queue=[]
    descendants=defaultdict(list)
    for uid,p in work.parts.items():
        old=before.parts.get(uid)
        if old is None or p.state=='deleted_by_user':
            continue
        if p.parent_uid and p.parent_uid==old.parent_uid:
            descendants[p.parent_uid].append(uid)
        if any(not live.same(getattr(p,x),getattr(old,x)) for x in ('location','rotation_euler','scale')):
            queue.append(uid)
    explicit=set(queue)|{k for k,p in work.parts.items() if k in before.parts and
        p.params.get('keep_world_stamp')!=before.parts[k].params.get('keep_world_stamp')}
    directed=set()
    for parent_uid in queue:
        if parent_uid in directed:
            continue
        directed.add(parent_uid)
        if not descendants.get(parent_uid):
            continue
        old=transform(before.parts[parent_uid])
        new=transform(work.parts[parent_uid])
        delta=new@old.inverted()
        for uid in descendants[parent_uid]:
            if uid in explicit:
                continue
            part=work.parts[uid]
            m=delta@transform(part)
            pos,rot,scale=live.signed_trs(m,part.scale)
            clean=Matrix.LocRotScale(pos,rot,scale)
            if not np.allclose(m,clean,rtol=1e-6,atol=2e-6):
                raise ValueError(f"{part.name} 随父件变换会斜切，请统一父件倍率或拆开后再调")
            prev=part.scale
            part.location=list(pos)
            part.rotation_euler=list(rot.to_euler('XYZ',Euler(part.rotation_euler,'XYZ')))
            part.scale=list(scale)
            part.size=[abs(x*y/z) if abs(z)>1e-12 else x for x,y,z in zip(part.size,scale,prev)]
            queue.append(uid)

def prepare(doc,r,actor='user'):
    work=copy.deepcopy(doc)
    cmd=r.get('cmd')
    target=r.get('op_id')
    from . import proposals
    digest=proposals.digest(r)
    if cmd in ('undo','redo'):
        if type(r.get('revision',doc.revision))!=int or r.get('revision',doc.revision)!=doc.revision or r.get('project',doc.project_uid)!=doc.project_uid:
            raise ValueError(f"稿件或版本不一致，当前版本 {doc.revision}，请重新读取后撤回或重做")
        redo=cmd=='redo'
        op=history_candidate(work,redo,target)
        if not op:
            raise ValueError("没有相符的可操作记录")
        if any(ch['change_kind']=='observed' or ch.get('path')=='mesh_digest' for ch in op.changes):
            raise ValueError("原始顶点或节点由 Blender 管理，请用 Ctrl+Z 或恢复稿，不能以旧尺寸覆盖手改")
        if redo:
            for ch in op.changes:
                uid=ch['uid']
                if ch['change_kind']=='project_attr':
                    if ch['path'] not in live.PROJECT_FIELDS or getattr(work,ch['path'])!=ch['before']:
                        raise ValueError('工程设置已经改变，不可直接重做')
                    setattr(work,ch['path'],copy.deepcopy(ch['after']))
                elif ch['change_kind']=='attr':
                    part=by_id(work,uid)
                    from . import fields as paths
                    if not paths.matches(part,ch,'before',live.same):
                        raise ValueError(f"{part.name} 的 {ch['path']} 已经改动，无法安全重做")
                    try:
                        paths.write(part,ch,'after')
                    except (PermissionError,KeyError) as exc:
                        raise ValueError(f"{part.name} 的 {ch['path']} 受保护，不能重做") from exc
                elif ch['change_kind']=='add_part':
                    work.add_part(PartRecord.from_dict(ch['after_part']))
                elif ch['change_kind']=='delete_part':
                    part=by_id(work,uid)
                    if ch.get('before_part'):
                        previous=PartRecord.from_dict(ch['before_part'])
                        if live.compare({uid:previous},{uid:part}):
                            raise ValueError(f'{part.name} 恢复后又有改动，不能直接移除')
                    if 'after_part' in ch and ch['after_part'] is None:
                        work.parts.pop(uid)
                    else:part.state='deleted_by_user'
            mark_replay(work,op,True)
        else:
            try:
                selective_undo_operation(work,op.op_id)
            except (PermissionError,KeyError) as exc:
                raise ValueError(str(exc)) from exc
        changes=live.diff(doc,work)
        validate(doc,work,changes,actor=actor)
        # 先比世界坐标，只有父系和同一属性的其它轴都没变，才可逐字恢复原来的局部量。
        side='basis_after' if redo else 'basis_before'
        work._basis_replay={(c['uid'],c['path'].split('.')[0]):c[side] for c in op.changes if side in c}
        return work,changes,op.op_id
    if proposals.replay(doc,r):
        return doc,[],target
    if type(r.get('revision',doc.revision))!=int or r.get('revision',doc.revision)!=doc.revision or r.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError(f"画面已变，当前版本 {doc.revision}，请重新读取后合并")
    from . import batches
    batches.run(work,r,actor)
    move_descendants(doc,work)
    if doc.definitions and doc.definitions!=work.definitions:
        from .assembly import revised_definitions
        revised_definitions(doc,work)
    if any(p.link or live.is_linked_wall(doc,p) for p in doc.parts.values()):
        from .linked import propagate
        propagate(doc,work)
    changes=live.diff(doc,work)
    validate(doc,work,changes,actor=actor)
    if changes:
        title={'create':'新建','edit':'修改','batch':'组合操作','hide':'显隐','lock':'保护','delete':'移除','copy':'复制',
               'light':'新建灯光','environment':'新建天色','native':'放入素材','settings':'工程设置'}[cmd]
        first=(work if changes[0]['uid']=='@project' else work.parts[changes[0]['uid']]).name
        op=live.record(work,changes,actor,r.get('label') or f"{title} · {first}",digest,target)
        target=batches.combine(work,op,r.get('gesture')).op_id
    return work,changes,target

def local_basis(ob,p,field):
    """避免由单精度世界矩阵反算局部坐标引入逐次累积的回滚误差。"""
    if field=='rotation_euler':
        attr={'QUATERNION':'rotation_quaternion','AXIS_ANGLE':'rotation_axis_angle'}.get(ob.rotation_mode,field)
    else:attr=field
    parent=ob.parent
    relation=_digest([parent.get('qx_id') if parent else None,list(map(list,parent.matrix_world)) if parent else None,
                      list(map(list,ob.matrix_parent_inverse)),ob.rotation_mode,list(ob.delta_location),
                      list(ob.delta_scale),list(ob.delta_rotation_euler),list(ob.delta_rotation_quaternion)])
    return dict(relation=relation,attr=attr,local=list(getattr(ob,attr)),world=list(getattr(p,field)))


def place(ob,p,write_fields,*,rebase=False):
    parent=ob.parent
    wanted=transform(p)
    if parent and not rebase:
        m=(parent.matrix_world @ ob.matrix_parent_inverse).inverted() @ wanted
        pos,rot,scale=live.signed_trs(m,p.scale)
    else:
        pos,rot,scale=Vector(p.location),Euler(p.rotation_euler,'XYZ').to_quaternion(),Vector(p.scale)
    if 'location' in write_fields or 'parent_uid' in write_fields:
        ob.location=pos-ob.delta_location
    if 'rotation_euler' in write_fields or 'parent_uid' in write_fields:
        dq=ob.delta_rotation_quaternion if ob.rotation_mode=='QUATERNION' else ob.delta_rotation_euler.to_quaternion()
        q=dq.inverted() @ rot
        if ob.rotation_mode=='QUATERNION':
            ob.rotation_quaternion=q
        elif ob.rotation_mode=='AXIS_ANGLE':
            axis,angle=q.to_axis_angle()
            ob.rotation_axis_angle=(angle,*axis)
        elif ((not parent or rebase) and ob.rotation_mode=='XYZ'
              and not any(ob.delta_rotation_euler)):
            # 世界与本地朝向一致。侧倒接近 ±90° 时经单精度四元数回转会改变实际支点。
            ob.rotation_euler=p.rotation_euler
        else:
            ob.rotation_euler=q.to_euler(ob.rotation_mode)
    if 'scale' in write_fields or 'size' in write_fields or 'parent_uid' in write_fields:
        ob.scale=[v/w for v,w in zip(scale,ob.delta_scale)]

from contextvars import ContextVar
from contextlib import contextmanager

_review_scene=ContextVar('qx_review_scene',default=None)
@contextmanager
def branch_review(doc,actor,request):
    # 不依赖命令名识别省件方案。单件、批量、重组和恢复若最终写同一份拼装稿，走同一关。
    if actor=='user' or request['cmd']=='adopt' or not doc.settings.get('qx_branch'):
        yield
        return
    token=_review_scene.set(bpy.context.scene.as_pointer())
    try:yield
    finally:_review_scene.reset(token)

def apply(doc,work,obs,changes,factory,*,restored=None,prior_evaluation=None):
    if changes and _review_scene.get()==bpy.context.scene.as_pointer():
        raise ValueError('拼装稿的改动请先预演，再由作者确认或授权采用指定提案')
    from . import rollback,recovery
    from . import trials
    trials.check(doc,work,changes)
    recovery.check_sources(doc,obs,changes)
    from . import impact
    baseline=impact.start(doc,work,obs,changes) if prior_evaluation is None else prior_evaluation
    restored=restored or {}
    sc=bpy.context.scene
    initial_ids=rollback.ids()
    groups=defaultdict(set)
    for ch in changes:
        if ch['change_kind']=='project_attr':continue
        groups[ch['uid']].add(ch.get('path','*').split('.')[0])
        if ch.get('path')=='params.keep_world_stamp':
            groups[ch['uid']].add('keep_world')
    old={}
    added={}
    keep_surface=set()
    replaced=set()
    unlinked=[]
    initial_swaps={key for key in sc.keys() if key.startswith('qx_swap_')}
    previous_basis={}
    replay=getattr(work,'_basis_replay',{})
    backup={k:sc.get(k) for k in (live.KEY,'qx_revision','qx_steps')}
    bindings=dict(sc.get(live.LINKS,{}))
    result=dict(obs)
    layer=bpy.context.view_layer
    selection=[ob for ob in layer.objects if ob.select_get(view_layer=layer)]
    active=layer.objects.active
    try:
        from ..modeling import collection as samples
        from ..modeling import surgery_stack
        cuts=surgery_stack.capture(doc,work,obs,groups)
        if work.definitions!=doc.definitions:samples.capture_assets(sc,doc,work,obs)
        for k,fields in groups.items():
            p=work.parts.get(k)
            ob=obs.get(k)
            if not p or p.state=='deleted_by_user':
                if ob:
                    if ob.library or len(ob.users_scene)>1:
                        raise ValueError("不能移除外链或跨场景共用物体")
                    unlinked.append((ob,list(ob.users_collection),ob.use_fake_user))
                    for collection in list(ob.users_collection):
                        collection.objects.unlink(ob)
                    ob.use_fake_user=True
                    sc['qx_retired_'+k]=ob
                    result.pop(k)
                continue
            if not ob:
                ob=restored.get(k) or sc.get('qx_retired_'+k)
                if k in restored:
                    keep_surface.add(k)
                elif ob is not None:
                    if ob.name in sc.objects or ob.get('qx_id')!=k:
                        raise ValueError('历史零件的绑定已变，停止恢复')
                    keep_surface.add(k)
                elif p.cloned_from_uid in result:
                    parent_source=work.parts[p.cloned_from_uid]
                    p.source_meta.setdefault('face_owner',parent_source.source_meta.get('face_owner') or parent_source.cloned_from_uid or parent_source.uid)
                    ob=result[p.cloned_from_uid].copy()
                    if p.appearance==work.parts[p.cloned_from_uid].appearance:
                        keep_surface.add(k)
                    if ob.data:
                        ob.data=ob.data.copy()
                    ob.name=p.name
                else:
                    ob=surgery_stack.build(p,doc,obs) if k in cuts else factory(p)
                    if p.source_meta.get("free") or p.source_meta.get("segments") or p.source_meta.get('collection_sample'):keep_surface.add(k)
                added[k]=ob
                ob['qx_id']=k
                if ob.name not in sc.objects:
                    sc.collection.objects.link(ob)
                result[k]=ob
                fields.update(live.FIELDS)
            else:
                if ob.mode!='OBJECT' or ob.library:
                    raise ValueError(f"{ob.name} 仍在编辑或属于外链，请先回到物体模式")
                swap=k not in restored and 'prefab_id' in fields and p.kind in ('native','primitive') and doc.parts[k].kind in ('native','primitive')
                manual_swap=(k not in restored and 'source_meta' in fields and
                             doc.parts[k].source_meta.get('author_mesh')!=p.source_meta.get('author_mesh'))
                old[k]=rollback.Original(ob,paint='appearance' in fields or swap or manual_swap or 'source_meta' in fields)
                if k not in restored and p.kind=='recipe_mesh' and 'params' in fields:
                    from ..modeling import recipes
                    if recipes.replace_mesh(ob,doc.parts[k],p):replaced.add(k)
                if k not in restored and 'source_meta' in fields and doc.parts[k].source_meta.get('free_token')!=p.source_meta.get('free_token'):
                    from ..modeling import free
                    free.swap(sc,ob,doc.parts[k],p)
                    keep_surface.add(k)
                elif manual_swap:
                    from . import own
                    own.swap(sc,ob,doc.parts[k],p,work,obs)
                    keep_surface.add(k)
                elif swap:
                    from .patch import apply_template
                    apply_template(ob,p,doc.parts[k],factory)
                    fields.add('appearance')
                    replaced.add(k)
        if added:samples.remap_modifiers(work,result,added)
        if added and any(work.parts[k].cloned_from_uid for k in added):
            from ..protocol.blender_groups import prepare_copies
            prepare_copies(work,result,added)
        def depth(k):
            n=0
            while k in work.parts and work.parts[k].parent_uid:
                n+=1
                k=work.parts[k].parent_uid
            return n
        for k in sorted(groups,key=depth):
            if k not in result:
                continue
            fields=groups[k]
            p,ob=work.parts[k],result[k]
            if 'name' in fields:
                ob.name=p.name
            rebase='keep_world' in fields or ('parent_uid' in fields and ob.parent!=result.get(p.parent_uid)) or (
                p.parent_uid is not None and bool(live.TRANSFORMS & groups.get(p.parent_uid,set())))
            if rebase:
                ob.parent=result.get(p.parent_uid)
                ob.matrix_parent_inverse=transform(work.parts[p.parent_uid]).inverted() if ob.parent else Matrix.Identity(4)
                fields.add('parent_uid')
            if k in cuts:
                # 原生副本保留精确局部变换。多轴旋转或负倍率不能再分解重写一遍。
                src=doc.parts[p.source_meta['segment_order'][0]]
                if rebase or any(not live.same(getattr(p,a),getattr(src,a)) for a in ('location','rotation_euler','scale')):
                    raise ValueError('带修改器的拆合与变换请分两步执行')
            elif live.TRANSFORMS & fields:
                pending=fields&{'location','rotation_euler','scale'} if not rebase and k in doc.parts else set()
                for field in pending:
                    previous_basis[k,field]=local_basis(ob,doc.parts[k],field)
                place(ob,p,fields,rebase=rebase)
                for field in pending:
                    saved=replay.get((k,field))
                    prior=previous_basis[k,field]
                    if (saved and prior['relation']==saved['relation'] and prior['attr']==saved['attr'] and
                            live.same(saved['world'],getattr(p,field))):
                        setattr(ob,prior['attr'],saved['local'])
            if k in restored:
                keep_surface.add(k)
            elif ob.type=='LIGHT' and fields & {'appearance','params'}:
                if ob.data.users>1:ob.data=ob.data.copy()
                scene_lights.write_light(ob,p)
            elif p.kind=='native':
                if 'appearance' in fields and k not in added and k not in replaced:
                    from ..assets.surface import apply_tint
                    apply_tint(ob,p.prefab_id,p.appearance)
            elif 'appearance' in fields and k not in keep_surface and (p.kind=='primitive' or p.appearance.get('custom_color_enabled')):
                # 首次添加材质槽会写入网格，不能连带改掉共用空网格的其他物体。
                if ob.data and ob.data.users>1 and not ob.material_slots:ob.data=ob.data.copy()
                slot=int(p.source_meta.get('slot',0))
                if k not in added and k not in replaced and len(ob.material_slots)>slot and (
                        'materials' in p.manual_override_fields or p.kind=='manual' or
                        (ob.material_slots[slot].material and 'qx_palette' not in ob.material_slots[slot].material)):
                    paint_existing(ob,p.appearance,doc.parts[k].appearance,slot=slot)
                else:
                    paint(ob,p.appearance,slot=slot)
            if 'recipe_emission' in p.params or (k in doc.parts and 'recipe_emission' in doc.parts[k].params):
                from ..modeling import recipes
                recipes.apply_emission(ob,p)
            if 'state' in fields:
                ob.hide_set(p.state=='temp_hidden')
            ob['qx_group']=p.export_group
            ob['qx_role']=p.kind
            if 'model_visible' in fields and ob.type=='MESH':
                if not p.model_visible:
                    ob['qx_invisible']=True
                    ob.display_type='WIRE'
                    ob.hide_render=True
                elif ob.get('qx_invisible'):
                    ob.hide_render=False
                    ob.display_type='TEXTURED'
                    del ob['qx_invisible']
            ob['qx_prefab']=str(p.prefab_id or '')
        if cuts:surgery_stack.verify(cuts,work,result)
        indirect=impact.finish(doc,work,result,groups,baseline)
        live.update_observed(work,result,groups.keys()|indirect.keys())
        for k in groups:
            if k in result and work.parts[k].source_meta.get('free_token') and ('source_meta' in groups[k] or k in added):
                work.parts[k].source_meta['free_observed']=work.parts[k].mesh_digest
        for k in replaced:
            work.parts[k].source_meta['canonical_mesh']=work.parts[k].mesh_digest
        from .proposals import actual
        measured=actual(doc,work,changes)
        measured['indirect']=indirect
        work._achieved=measured
        for op in work.history[-1:]:
            if op.revision_after==work.revision:
                op.achieved=measured
            remembered=set()
            for ch in op.changes:
                uid=ch['uid']
                field=ch.get('path','').split('.')[0]
                key=(uid,field)
                if op.revision_after==work.revision and key in previous_basis and key not in remembered:
                    ch.setdefault('basis_before',previous_basis[key])
                    ch['basis_after']=local_basis(result[uid],work.parts[uid],field)
                    remembered.add(key)
                if ch['change_kind']=='add_part' and ch['uid'] in added and op.revision_after==work.revision:
                    ch['after_part']=work.parts[ch['uid']].to_dict()
        if added:
            for ob in selection:
                ob.select_set(False)
            for ob in added.values():
                if not ob.hide_get():
                    ob.select_set(True)
                    bpy.context.view_layer.objects.active=ob
        live.write(sc,work,result)
        return result
    except Exception:
        for k,ob in added.items():
            for c in list(ob.users_collection):
                c.objects.unlink(ob)
            if ob.as_pointer() not in initial_ids and not ob.users:
                bpy.data.objects.remove(ob)
        for ob,collections,fake in unlinked:
            for c in collections:
                if ob.name not in c.objects:
                    c.objects.link(ob)
            ob.use_fake_user=fake
            k=ob.get('qx_id')
            if k and ('qx_retired_'+k) in sc:
                del sc['qx_retired_'+k]
        # Free temporary names first (also covers a failed name swap).
        for prev in old.values():
            if prev.ob.name!=prev.name:prev.ob.name=new_uid('rollback')
        for prev in old.values():
            prev.restore()
        for key in list(sc.keys()):
            if key.startswith('qx_swap_') and key not in initial_swaps:del sc[key]
        rollback.remove_new_owned(initial_ids)
        for k,v in backup.items():
            if v is None:
                if k in sc:del sc[k]
            else:
                sc[k]=v
        sc[live.LINKS]=bindings
        layer.update()
        for ob in layer.objects:
            if ob.select_get(view_layer=layer) and ob not in selection:ob.select_set(False,view_layer=layer)
        for ob in selection:
            ob.select_set(True,view_layer=layer)
        layer.objects.active=active
        bpy.context.view_layer.update()
        raise
