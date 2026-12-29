"""在当前视图切换实际千星件。原稿的隐藏、选择与活动物体单独保存。"""
from collections import Counter
import json
import bpy
from mathutils import Matrix
from ..assets import surface,native
from ..project import colors,live
from ..io import exchange
from .. import protocol as P

def hide(*_):
    sc=getattr(bpy.context,"scene",None)
    if not sc or 'qx_return' not in sc:return
    state=json.loads(sc['qx_return'])
    refs=sc.get(live.LINKS,{})
    loose=set()
    for obj in list(sc.objects):
        if obj.get('qx_shell'):
            loose.add(obj.data)
            bpy.data.objects.remove(obj,do_unlink=True)
    materials={m for mesh in loose for m in mesh.materials if m and m.get('qx_temporary_palette')}
    for mesh in loose:
        if mesh.users==0:bpy.data.meshes.remove(mesh)
    for material in materials:
        if not material.users:bpy.data.materials.remove(material)
    for key,(hidden,selected) in state['objects'].items():
        ob=refs.get(key)
        if ob and ob.name in bpy.context.view_layer.objects:
            ob.hide_set(hidden)
            ob.select_set(selected)
    if state['active'] in refs:bpy.context.view_layer.objects.active=refs[state['active']]
    del sc['qx_return']
    if 'qx_trial_token' in sc:del sc['qx_trial_token']

def join_view(ob):
    from ..project.trial_scene import viewport
    space=viewport()
    if space and space.local_view:
        ob.local_view_set(space,True)

def show(obs,sources,trial=None):
    sc=bpy.context.scene
    if bpy.context.mode!='OBJECT':raise ValueError('查看拼装前请先退出编辑模式')
    hide()
    active=bpy.context.active_object
    from ..project.trial_scene import viewport
    from uuid import uuid4
    space=viewport()
    blocked=[k for k,o in obs.items() if o.name in bpy.context.view_layer.objects and
             not o.visible_in_viewport_get(space)] if space and space.use_local_collections else []
    sc['qx_return']=json.dumps(dict(view=uuid4().hex,local_excluded=blocked,active=active.get('qx_id','') if active else '',
        objects={k:[o.hide_get(),o.select_get()] for k,o in obs.items() if o.name in bpy.context.view_layer.objects}))
    meshes={};tex={};owned=[]
    try:
        for key,ob in obs.items():
            if trial is not None and key not in (trial if isinstance(trial,set) else {trial}):continue
            if ob.type in ('MESH','FONT','CURVE','SURFACE','META') and ob.name in bpy.context.view_layer.objects:ob.hide_set(True)
        for x in sources:
            row=x['row']
            tid=row['template_id']
            app=row['appearance']
            key=(tid,app.fingerprint_tuple())
            if key not in meshes:
                if tid in P.PREFAB_ID_TO_PRIMITIVE or tid==P.TRIANGLE_PATCH_PREFAB_ID:
                    pts,faces=native.actual(tid)
                    me=bpy.data.meshes.new('拼装 · '+str(tid))
                    me.from_pydata(pts.tolist(),[],faces.tolist())
                    me.materials.append(colors.new_swatch(app,'拼装 · '))
                    me.materials[0]['qx_temporary_palette']=True
                else:
                    me=surface.raw_mesh(tid,row['name'])
                    surface.load_surface(me,tid,app,tex,owned)
                    for m in me.materials:
                        if m and m in owned:m['qx_temporary_palette']=True
                meshes[key]=me
            ob=bpy.data.objects.new('千星 · '+row['name'],meshes[key])
            ob['qx_preview']=True
            ids=x.get('source_ids') or (x['uid'],)
            ob['qx_shell']=ids[0]
            if len(ids)>1:ob['qx_sources']=json.dumps(ids,ensure_ascii=False)
            ob['qx_output_id']=x['uid']
            if x.get('face') is not None:ob['qx_original_face']=str(x['face'])
            ob.matrix_world=Matrix(x['matrix'])
            ob.hide_render=True
            ob.lock_location=ob.lock_scale=ob.lock_rotation=(True,True,True)
            if not x['extra']['model_visible']:ob.display_type='WIRE'
            sc.collection.objects.link(ob)
        bpy.context.view_layer.update()
        for ob in sc.objects:
            if ob.get('qx_shell'):join_view(ob)
    except Exception:
        hide()
        raise

def plan(doc,obs,r):
    rows=exchange.collect(doc,obs,r)
    from ..io import receipts,reedit
    from ..project import scene_lights
    from ..spatial.collisions import overlaps
    if not rows and r.get('_empty_surfaces'):
        return P.GiaDocument(),rows
    if reedit.use_source(doc,r):
        g=reedit.repack(doc,obs,rows,reedit.use_source(doc,r))
        scene_lights.add_to(g,doc,obs,source=reedit.use_source(doc,r))
    else:
        resources=P.GiaDocument()
        scene_lights.add_to(resources,doc,obs,request=r)
        g=exchange.build('千星预览',rows,dict(r,lights=resources.lights,environments=resources.environments))
    return g,rows

def report(doc,obs,r):
    from ..io import receipts
    from ..spatial.collisions import overlaps
    from ..project.limits import check_budget
    budget=r.pop('budget',None)
    check_budget(0,budget)
    try:g,rows=plan(doc,obs,r)
    finally:
        if budget is not None:r['budget']=budget
    confirmation=receipts.check_loss(doc,rows,r)
    hosts=receipts.groups(g)
    parts={};groups=Counter()
    for x in rows:
        ids=receipts.owners(x)
        for k in ids:
            entry=parts.setdefault(k,dict(name=doc.parts[k].name,count=0,loss=[],cached=x.get('cached',False),converted=bool(x.get('converted'))))
            entry['quality']=x.get('quality','native')
            # 每个来源都能回选和重转，统计总件数时只计一次。
            entry['count']+=int(k==ids[0])
            if len(ids)>1:
                entry.setdefault('shared_outputs',[]).append(x['uid'])
                entry['shared_with']=ids
            entry['loss'].extend(x.get('loss',[]))
        groups[x['group']]+=1
    for uid in r.get('_empty_surfaces',[]):
        parts[uid]=dict(name=doc.parts[uid].name,count=0,loss=r.get('_empty_losses',{}).get(uid,[]),cached=False,converted=True,
                        transparent=True,quality=r.get('quality','balanced'))
    warnings=[f"{h['name']} 超出单宿主 {h['decorations']-999} 件，需要拆组" for h in hosts if h['decorations']>999]
    # 候选拼法和完整保留的透明孔也是核对明细，不能把它们当成损失。
    excess=max(0,len(rows)-budget) if budget is not None else 0
    if excess:warnings.append(f'需要 {len(rows)} 件，超过预算 {excess} 件，未删除任何物体')
    affected=0
    for entry in parts.values():
        notes=entry['loss']
        if any(x.get('notes') or x.get('loss',{}).get('loss_pixels') for x in notes):
            affected+=1
        for x in notes:
            warning=x.get('reduction',{}).get('unavailable')
            if warning and warning not in warnings:warnings.append(warning)
    z=confirmation.get('antiZFight',{})
    if z.get('warning'):warnings.append(z['warning'])
    if confirmation['internal_seams']['issues']:warnings.append('请核对部件内部接缝 '+str(len(confirmation['internal_seams']['issues']))+' 处')
    if z.get('exposedAfter'):warnings.append(f"还有 {z['exposedAfter']} 处异色共面，需核对")
    refresh=r.get('refresh',[])
    if set(refresh)-set(parts):raise ValueError('局部重转包含未导出的部位')
    if refresh:
        from ..io.neighbors import examine
        local=examine(rows,set(refresh),doc,obs,r)
        warnings.extend(local['warnings'])
    else:local={}
    if r.get('show'):show(obs,rows)
    conflicts=f" · 异色重叠 {z['before']} → {z['after']} 处" if z.get('checked') and 'after' in z else (' · '+z.get('warning','') if z.get('warning') else '')
    message=f'{len(rows)} 件 · {len(groups)} 个来源组 · {len(hosts)} 根{conflicts} · 外观损失 {affected} 处需对照'
    return dict(count=len(rows),budget=budget,excess=excess,lights=len(g.lights),environments=len(g.environments),hosts=hosts,local=local,overlaps=overlaps(rows),**confirmation,parts=parts,groups=dict(groups),warnings=warnings,revision=doc.revision,
                message=message,game='仅本机还原，未实机校准')

@bpy.app.handlers.persistent
def before_save(*args):
    hide()

def register():
    if before_save not in bpy.app.handlers.save_pre:bpy.app.handlers.save_pre.insert(0,before_save)
def unregister():
    hide()
    if before_save in bpy.app.handlers.save_pre:bpy.app.handlers.save_pre.remove(before_save)

