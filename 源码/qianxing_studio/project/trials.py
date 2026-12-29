"""在临时场景里用真实建件、上色与修改器重演提案。退出即释放本次拥有的数据。"""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import bpy
from . import live, rollback, proposals, transaction
from .fingerprint import _digest

_limit=ContextVar('qx_edit_limit',default=None)

def current():
    return _limit.get()

def selection(scene,faces=False):
    layer=bpy.context.view_layer
    selected=(o for o in layer.objects if o.select_get(view_layer=layer)) if scene.get('qx_trial_copy') else bpy.context.selected_objects
    chosen={o.get('qx_id'):o for o in selected if o.get('qx_id') and o.name in scene.objects}
    if not chosen:raise ValueError('当前没有选中零件，请重新选择')
    out={'ids':sorted(chosen)}
    if faces:
        out['faces']={}
        for k,o in chosen.items():
            if o.type!='MESH':raise ValueError('选面范围只适用于网格')
            if o.mode=='EDIT':o.update_from_editmode()
            picked=[p.index for p in o.data.polygons if p.select]
            if not picked:raise ValueError(o.name+' 没有选中面')
            out['faces'][k]=picked
    return out

def lock(scene,doc,r):
    if r.get('release'):
        if 'qx_edit_limit' in scene:del scene['qx_edit_limit']
        return dict(message='已解除助手修改范围')
    bounds=selection(scene,r.get('faces',False))
    bounds.update(project=doc.project_uid,revision=doc.revision)
    scene['qx_edit_limit']=json.dumps(bounds)
    return dict(scope=bounds,message=f"助手限改 {len(bounds['ids'])} 件，第 {doc.revision} 版")

@contextmanager
def restrict(doc,obs,r,actor):
    sc=bpy.context.scene
    key=r['cmd']
    stored=json.loads(sc.get('qx_edit_limit','null')) if actor!='user' else None
    inherited=current()
    if inherited:
        yield r
        return
    raw=r.get('scope')
    # 仅结构化 scope 是写范围。其他只读查询保留原来的筛选方式。
    if raw is not None and not isinstance(raw,dict) and key in ('edit','vertex_edit','batch','mesh','split_faces','join_parts'):
        raise ValueError('修改范围需要 ids 和可选的 faces')
    scope=raw if isinstance(raw,dict) and ('ids' in raw or 'faces' in raw) else None
    if isinstance(raw,dict) and scope is None and key in ('edit','mesh','batch','vertex_edit','split_faces','join_parts'):
        raise ValueError('编辑范围不能为空')
    # 拍摄和展示会在副本上重演实际操作。照原提案的选面校验，不能把看图当整件编辑。
    replays=(key in ('accept','adopt','rebase','revise','show_trial') or (key=='look' and r.get('source')=='proposal')
             or (key in ('estimate','convert','preflight','opening','look','source_select') and r.get('proposal')))
    if replays:
        pending=proposals._pending.get(r.get('proposal'))
        if pending:
            scope=getattr(pending,'bounds',None)
            if pending.actor!='user':
                stored=json.loads(sc.get('qx_edit_limit','null'))
                if (scope or {}).get('locked')!=stored:
                    raise ValueError('预演后作者修改范围有变，请核对新范围并重新预演')
    if r.get('selected_only'):
        picked=selection(sc)
        if scope and not set(scope.get('ids',[]))<=set(picked['ids']):raise ValueError('目标超出选区')
        scope=dict(scope or picked,selected_ids=picked['ids'])
    if stored:
        if scope and not set(scope.get('ids',[]))<=set(stored['ids']):raise ValueError('目标超出作者指定范围')
        scope=dict(scope or stored,locked=stored)
        if stored.get('faces'):
            requested=scope.get('faces',{})
            if not isinstance(requested,dict):raise ValueError('请按零件号指定选面')
            narrowed=dict(requested)
            for uid in scope['ids']:
                allowed=stored['faces'][uid]
                wanted=requested.get(uid,allowed)
                if not isinstance(wanted,list) or any(i not in allowed for i in wanted):
                    raise ValueError('目标面超出作者指定范围')
                narrowed[uid]=wanted
            scope['faces']=narrowed
    if not scope:
        yield r
        return
    ids=scope.get('ids')
    if not isinstance(ids,list) or not ids or any(not isinstance(k,str) for k in ids):raise ValueError('范围需要非空零件编号数组')
    faces=scope.get('faces',{})
    if not isinstance(faces,dict):raise ValueError('请按零件号指定选面')
    if not set(faces)<=set(ids):raise ValueError('选面对象不在修改范围')
    if any(not isinstance(v,list) or not v or any(type(i)!=int or i<0 for i in v) for v in faces.values()):
        raise ValueError('每件的选面应为非空的面号数组')
    if key in ('vertex_edit','mesh','split_faces') and faces:
        r=dict(r,scope=dict(ids=ids,faces=faces))
    action=scope.get('action',key) if replays else key
    if key=='batch' and faces:
        # 只有逐项改点才可继承外层面范围。混合动作不能借此获得整件权限。
        rows=r.get('operations') if 'operations' in r else r.get('calls')
        field='cmd' if 'operations' in r else 'tool'
        if isinstance(rows,list) and rows and all(isinstance(row,dict) and row.get(field)=='vertex_edit' for row in rows):
            action='vertex_edit'
    token=_limit.set(dict(scope,action=action))
    try:yield r
    finally:_limit.reset(token)

def check(doc,work,changes):
    scope=current()
    if not scope or not changes:return
    stored=scope.get('locked',scope)
    if stored.get('project',doc.project_uid)!=doc.project_uid or stored.get('revision',doc.revision)!=doc.revision:
        raise ValueError('作者限定范围已过期，请核对新稿和选区')
    if 'selected_ids' in scope and scope['selected_ids']!=selection(bpy.context.scene)['ids']:
        raise ValueError('预演后选区有变，请重新预演')
    ids=set(scope['ids'])
    faces=scope.get('faces',{})
    for c in changes:
        k=c['uid']
        if c['change_kind']=='add_part' and scope['action']=='split_faces':
            if set(c['after_part']['source_meta'].get('segments',{}))<=ids:continue
        if k=='@project' and scope['action'] in ('asset_place','asset_layout') and c.get('path')=='settings':
            if all(c['before'].get(a)==c['after'].get(a) for a in (set(c['before'])|set(c['after']))-{'qx_recent','qx_recent_origins'}):continue
        if k not in ids:raise ValueError('改动越过作者指定范围 '+str(k))
        if k in faces and scope['action'] not in ('vertex_edit','split_faces','mesh'):
            raise ValueError('范围仅允许选面局改，不能整件修改或联动')

def get(doc,token):
    p=proposals._pending.get(token)
    if not p or p.scene_id!=bpy.context.scene.as_pointer() or p.project!=doc.project_uid:
        raise ValueError('请指定当前稿件的有效提案')
    if p.revision!=doc.revision or any(k not in doc.parts or _digest(doc.parts[k].to_dict())!=v for k,v in p.dependencies.items()):
        raise ValueError('预演后稿件已变，请重新预演')
    return p

@contextmanager
def sandbox(doc,obs):
    sc=bpy.context.scene
    before=rollback.ids()
    scene=bpy.data.scenes.new('工坊试改副本')
    scene['qx_trial_copy']=True
    for key in sc.keys():
        if key.startswith('qx_swap_') or key=='qx_recovery_content':scene[key]=sc[key]
    scene.world=sc.world
    scene.unit_settings.scale_length=sc.unit_settings.scale_length
    scene.frame_set(sc.frame_current,subframe=sc.frame_subframe)
    copies={}
    try:
        for uid,ob in obs.items():
            dup=ob.copy()
            if ob.data is not None:dup.data=ob.data.copy()
            copies[uid]=dup
        from . import trial_scene
        mapping={obs[k]:v for k,v in copies.items()}
        trial_scene.remap(scene,sc,mapping)
        prior=json.loads(sc.get('qx_return','{}')).get('objects',{})
        visible=trial_scene.eligible()
        hidden={k:o not in visible for k,o in obs.items()}
        selected={k:prior[k][1] if k in prior else o.select_get() for k,o in obs.items()}
        active=bpy.context.active_object
        with bpy.context.temp_override(scene=scene,view_layer=scene.view_layers[0]):
            bpy.context.view_layer.update()
            for k,o in copies.items():
                o.hide_set(hidden[k])
                o.select_set(selected[k] and not hidden[k])
            if active in mapping:bpy.context.view_layer.objects.active=mapping[active]
            live.write(scene,doc,copies)
            yield copies
    finally:
        bpy.data.scenes.remove(scene)
        # 只移除临时场景创建的副本，包括为试改暂时退休的物体。
        for o in list(bpy.data.objects):
            if o.as_pointer() not in before and not o.users_scene:bpy.data.objects.remove(o,do_unlink=True)
        # 集合、节点组可能互相嵌套，沿无主链从父到子释放。
        for attr in ('collections','node_groups'):
            while orphan:=[item for item in getattr(bpy.data,attr) if item.as_pointer() not in before and not item.users]:
                bpy.data.batch_remove(ids=orphan)
        rollback.remove_new_owned(before)

def look(doc,obs,r):
    from .. import workshop
    from ..commands import factory
    p=get(doc,r.get('proposal'))
    work,changes,conflicts=proposals.merge(doc,p,{})
    if conflicts:raise ValueError('试改已发生冲突，请重读稿件')
    original=None
    if r.get('paired') and not r.get('before'):
        if r.get('ids') and set(r['ids'])-set(obs):
            raise ValueError('新件在原稿没有对应物，请选共同部位或先单看试稿')
        # 自动对照从尚未试改的场景取第一张。两侧复用完整相机，包括主点和宽高。
        first=dict(r,source='scene',paired=False)
        for k in ('proposal','reference'):first.pop(k,None)
        try:original=workshop.look(doc,obs,first)
        except ValueError as exc:
            if '没有能拍摄的网格' in str(exc):raise ValueError('原稿没有可见网格可对照，请先单看试稿') from exc
            raise
        r=dict(r,before=original['picture'])
        r.pop('camera',None)
    with sandbox(doc,obs) as copies:
        result=transaction.apply(doc,work,copies,changes,factory)
        if r.get('ids') and set(r['ids'])-set(result):
            raise ValueError('试稿缺少指定部位，请改用仍存在的共同部位取景')
        shot=workshop.look(work,result,dict(r,source='scene'))
        if original:
            shot.update(original_audit=original.get('audit',{}),original_included=original.get('included',[]))
            shot['message']='原稿、试改'+('、参考图' if r.get('reference') else '')+' · 从左到右'
        shot.update(proposal=p.token,source='proposal',project=doc.project_uid,revision=doc.revision,
                    positions={k:list(o.matrix_world.translation) for k,o in result.items() if k in {c['uid'] for c in changes}})
    from ..preview.recent import keep
    keep(doc,shot['picture'],'proposal',proposal=p.token,paired=bool(r.get('before')))
    return shot

def revise(doc,obs,r,actor):
    p=get(doc,r.get('proposal'))
    if p.actor!=actor and actor!='user':raise ValueError('助手不能接管未授权的手动候选')
    inherited=current()
    if inherited and inherited.get('faces'):raise ValueError('限面修改需用原选面重新提案')
    work,_,conflicts=proposals.merge(doc,p,{})
    if conflicts:raise ValueError('候选冲突，请重新预演')
    next_step=dict(cmd='batch',operations=r['operations'],revision=doc.revision,project=doc.project_uid)
    revised,_,_=transaction.prepare(work,next_step,actor)
    changes=live.diff(doc,revised)
    transaction.validate(doc,revised,changes,actor=actor)
    return proposals.offer(doc,revised,changes,r,actor,'继续试改 · '+p.summary)

def locate(doc,obs,r):
    from ..commands import select
    p=get(doc,r['proposal'])
    ids=r.get('ids',[r.get('id')])
    if not isinstance(ids,list) or not ids or not all(isinstance(k,str) and k for k in ids):
        raise ValueError('请指定提案部位')
    work,_,conflicts=proposals.merge(doc,p,{})
    if conflicts or set(ids)-{part.uid for part in work.active_parts()}:raise ValueError('试改已变化或缺少该部位')
    # 选中提案中的临时实物，未改部分仍然在原位置。不得把新件编号退回正式稿查询。
    from ..preview import assembly
    assembly.hide()
    display(doc,obs,p.token)
    visible=dict(obs)
    visible.update({o['qx_shell']:o for o in bpy.context.scene.objects if o.get('qx_shell')})
    return dict(select(visible,ids),proposal=p.token)

def display(doc,obs,token):
    from ..preview import assembly
    from ..protocol import normalize_appearance
    p=get(doc,token)
    work,changes,conflicts=proposals.merge(doc,p,{})
    if conflicts:raise ValueError('提案冲突，请先重新定位')
    keys=list(dict.fromkeys(c['uid'] for c in changes if c['uid'] in work.parts))
    from .trial_scene import eligible
    visible=eligible()
    keys=[k for k in keys if k not in obs or obs[k] in visible]
    if not keys:raise ValueError('此提案没有可见的试摆件，请核对集合和当前视图层')
    # 删除墓碑只隐藏原件。重建试件时只取仍存在的部位。
    replaced=set(keys)
    keys=[k for k in keys if work.parts[k].state!='deleted_by_user']
    if any(work.parts[k].kind not in ('native','primitive') or k in obs and len(obs[k].modifiers) for k in keys):
        from ..commands import factory
        target=bpy.context.scene
        assembly.show(obs,[],trial=replaced)
        try:
            with sandbox(doc,obs) as copies:
                trial=transaction.apply(doc,work,copies,changes,factory)
                bpy.context.view_layer.update()
                graph=bpy.context.evaluated_depsgraph_get()
                for k in keys:
                    source=trial[k].evaluated_get(graph)
                    me=bpy.data.meshes.new_from_object(source,depsgraph=graph,preserve_all_data_layers=True)
                    for i,slot in enumerate(source.material_slots):
                        if i<len(me.materials):
                            # 求值图里的材质会随临时场景一起释放，预览只能保留主数据库里的原数据。
                            me.materials[i]=slot.material.original if slot.material else None
                    sample=bpy.data.objects.new('试摆 · '+work.parts[k].name,me)
                    sample.matrix_world=source.matrix_world
                    sample['qx_preview']=True
                    sample['qx_shell']=sample['qx_output_id']=k
                    sample.hide_render=True
                    target.collection.objects.link(sample)
            bpy.context.view_layer.update()
            for ob in target.objects:
                if ob.get('qx_shell'):assembly.join_view(ob)
        except Exception:
            assembly.hide()
            raise
        target['qx_trial_token']=token
        return dict(p.report(),message=f'正在试摆 {len(keys)} 件 · {token[-6:]}，可采用或放弃')
    samples=[]
    for k in keys:
        part=work.parts[k]
        samples.append(dict(row=dict(template_id=part.prefab_id,appearance=normalize_appearance(part.appearance),name='试摆 · '+part.name),
                    uid=k,matrix=transaction.transform(part),extra=dict(model_visible=True)))
    assembly.show(obs,samples,trial=replaced)
    bpy.context.scene['qx_trial_token']=p.token
    return dict(p.report(),message=f'正在试摆 {len(keys)} 件 · {token[-6:]}，可采用或放弃')
