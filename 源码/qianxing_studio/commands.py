"""按钮、Python、AI 走同一个校验和历史入口。"""
import json
import math
import os
import threading
from pathlib import Path
import bpy
import numpy as np
from . import protocol
from .config import CONNECTION,WORK,ROOT,checked_path,available
from .modeling import primitives,calibration
from .project import live,transaction,scene_lights,proposals,query,recovery,picking
from .project.fingerprint import _digest
from .io import exchange
from .assets import native
from .bridge import live as bridge

def factory(part):
    if part.source_meta.get('collection_sample') and not part.source_meta.get('free'):
        from .modeling.collection import instantiate
        return instantiate(part)
    if part.kind=='recipe_mesh':
        from .modeling import recipes
        return recipes.make_object(part)
    if part.source_meta.get('segments') and not part.source_meta.get('free'):
        from .modeling import surgery
        return bpy.data.objects.new(part.name,surgery.build(part))
    if part.kind=='manual' and part.source_meta.get('free'):
        from .modeling import free
        return bpy.data.objects.new(part.name,free.build(part))
    if part.kind in scene_lights.RESOURCE_KINDS:
        return scene_lights.make_object(part)
    if part.kind=='proxy':
        ob=bpy.data.objects.new(part.name,None)
        ob.empty_display_type='CUBE'
        ob.empty_display_size=.5
        ob.show_name=True
        ob['qx_missing']=str(part.prefab_id)
        return ob
    if part.kind=='native':
        from .assets import surface
        digest,identity=native.confirm_part(part)
        part.source_meta.update(model_sha256=digest,asset_identity=identity)
        mesh=surface.raw_mesh(part.prefab_id,part.name)
        surface.load_surface(mesh,part.prefab_id,part.appearance,{ },[])
        return bpy.data.objects.new(part.name,mesh)
    if part.kind in ('primitive','group'):
        data=primitives.make_mesh(part.shape)
        obj=bpy.data.objects.new(part.name,data)
        if part.kind=='group':
            obj.empty_display_type='PLAIN_AXES'
            obj.empty_display_size=.25
        if part.shape in ('wire_box','wire_cylinder'):
            obj['qx_wire_note']='只显示外框，实际线粗未知'
        return obj
    raise ValueError(f"{part.name} 需要原始网格，不能用白模替换")

def select(obs,ids):
    if not isinstance(ids,list) or any(k not in obs for k in ids):
        raise ValueError('未找到指定零件')
    layer=bpy.context.view_layer
    # 刚重开文件的计时器没有区域上下文。从当前层取选区，排除的集合不能改变活动对象。
    before=getattr(bpy.context,'selected_objects',None)
    if before is None:before=[o for o in layer.objects if o.select_get(view_layer=layer)]
    for ob in list(before):
        ob.select_set(False,view_layer=layer)
    selected=[]
    for k in ids:
        ob=obs[k]
        if layer.objects.get(ob.name)!=ob or not ob.visible_get(view_layer=layer) or ob.hide_select:continue
        ob.select_set(True,view_layer=layer)
        if ob.select_get(view_layer=layer):
            layer.objects.active=ob
            selected.append(k)
    from .desk import expire_scope
    expire_scope(bpy.context)
    return dict(selected=selected,skipped=[k for k in ids if k not in selected])

def clear_candidate(context,token,message):
    wm=context.window_manager
    cached=json.loads(wm.get('qx_conversion','{}')).get('proposal')==token
    if cached:del wm['qx_conversion']
    p=context.scene.qx
    if cached or token[-6:] in p.status or '试摆' in p.status:p.status=message
    for key in ('recent_shot','recent_pair'):
        raw=getattr(p,key)
        if raw and json.loads(raw).get('proposal')==token:setattr(p,key,'')

def _adoption(p,r,actor):
    if r.get('digest')!=p.request_hash or p.actor=='user':raise ValueError('授权与本次试改不符')
    permit=(p.token,p.request_hash,p.project,p.revision)
    if r['cmd']=='allow_adopt':
        if actor!='user':raise PermissionError('只有作者可授权采用')
        p.permit=permit
    elif getattr(p,'permit',None)!=permit:raise PermissionError('请先由作者在工坊授权本次试改')

def execute(r,*,actor='user'):
    if threading.current_thread()!=threading.main_thread():
        raise ValueError('改稿只能在 Blender 主线程里进行')
    if not isinstance(r,dict) or not isinstance(r.get('cmd'),str):
        raise ValueError("请指定命令")
    cmd=r['cmd']
    if cmd=='look':
        if 'proposal' in (r.get('conversion') or {}):
            raise ValueError('提案编号请放在拍摄参数最外层，不能藏在拼装参数内')
        if 'proposal' in r and (not r['proposal'] or r.get('source') not in ('assembly','proposal')):
            raise ValueError('提案只可拍试改稿或试改拼装，请核对来源')
    if cmd in ('estimate','convert','preflight','opening','source_select') and 'proposal' in r and not r['proposal']:
        raise ValueError('缺少有效提案编号')
    if cmd=='choose_proposal':
        if actor!='user':raise ValueError('仅作者可切换面板中的当前提案')
        from .preview import assembly
        sc=bpy.context.scene
        if not any(p.token==r.get('proposal') for p in proposals.all_for(sc)):raise ValueError('提案已结束')
        if 'qx_return' in sc:assembly.hide()
        return proposals.choose(sc,r['proposal'])
    if actor!='user' and not bpy.context.scene.qx.pack_blocks:
        # 包含试改估件、看拼装的 conversion 和后台任务嵌套 request。
        pending=[r]
        while pending:
            node=pending.pop()
            if node.get('pack_blocks'):
                raise ValueError('跨件合并需要作者先勾选「合并紧贴的同部位白模块」')
            pending.extend(node[k] for k in ('request','conversion','options') if isinstance(node.get(k),dict))
    if cmd=='connect':
        bridge.stop()
        os.environ['BAS_VIEWPORT_CONNECTION']=str(CONNECTION)
        bridge.start()
        return dict(connected=bridge._bridge is not None,connection_file=str(CONNECTION))
    if cmd=='disconnect':
        bridge.stop()
        return dict(connected=False)
    if cmd=='primitives':
        return dict(items=[protocol.get_primitive_spec(k) for k in protocol.PRIMITIVE_SPECS],
                    extras=[protocol.get_primitive_spec(k,include_extra=True) for k in ('empty_host','triangle_patch')])
    if cmd in ('catalog_search','catalog_inspect'):
        lib=native.catalog()
        if cmd=='catalog_search':
            return lib.search_page(**{k:v for k,v in r.items() if k!='cmd'})
        keys=r.get('keys',[r.get('id')])
        if len(keys)>50:
            raise ValueError("一次最多核对 50 件")
        from .assets import luminous
        return {'items':[dict(lib.public(native.entry(k)),lighting=luminous.inspect(native.entry(k))) for k in keys]}
    if recovery.is_read_only(cmd):
        return recovery.read_only(r)
    from .preview import assembly as display
    from . import workshop
    if cmd in ('accept','adopt','allow_adopt','discard') and bpy.context.scene.get('qx_trial_token') not in (None,r.get('proposal')):
        raise ValueError('当前试摆与提案不同，请先切换到待处理的候选')
    if 'qx_return' in bpy.context.scene and cmd in ('accept','adopt'):
        # 授权、版本、作者限制未通过时，保留用户眼前的试摆和当前选区。
        from .project import trials
        current,visible,_=live.sync()
        candidate=trials.get(current,r.get('proposal'))
        if cmd=='adopt':_adoption(candidate,r,actor)
        elif actor!='user':raise PermissionError('采用提案需要在工坊里确认')
        if r.get('digest',candidate.request_hash)!=candidate.request_hash:raise ValueError('提案内容不一致')
        with trials.restrict(current,visible,r,actor):pass
    from .bridge.contracts import READ,JOBS,writing
    # 对当前画面取样时保留试摆、视口帧与原稿选区。只有用户明确回稿或实际切换状态才收起。
    observing=(cmd in READ|JOBS and cmd not in ('original','source_select','convert','sync')
               or cmd in ('allow_adopt','discard','job_cancel','job_pause','viewport_navigate','viewport_restore','viewport_set',
                          'pick_capture','pick_candidates','pick_notes')
               or cmd in ('viewport_pick','pick_box','pick_number','pick_scope','pick_surface') and not writing(cmd,r)
               or bool(r.get('proposal')) and cmd in ('convert','preflight','opening','estimate','source_select')
               or cmd=='convert' and not r.get('show',False))
    if 'qx_return' in bpy.context.scene and not observing:
        active=bpy.context.view_layer.objects.active
        if cmd=='source_select' and not {'id','ids','guid','path'}.intersection(r) and active and active.get('qx_shell'):
            r=dict(r,id=active['qx_shell'],_shown_ids=json.loads(active.get('qx_sources','[]')) or [active['qx_shell']])
        token=bpy.context.scene.get('qx_trial_token')
        display.hide()
        if token:clear_candidate(bpy.context,token,'已回到原稿')
    if cmd=='original':return dict(message='已回到原稿')
    doc,obs,manual=live.sync()
    from .project import trials
    if cmd=='preview':
        nested=r.get('request')
        if not isinstance(nested,dict) or nested.get('cmd') in (None,'preview','bridge_tool','connect','disconnect'):
            raise ValueError('请选择一项可预演的编辑')
        values={k:r[k] for k in ('project','revision','op_id','selected_only','scope') if k in r}
        if any(k in nested and nested[k]!=v for k,v in values.items()):raise ValueError('预演内外参数冲突')
        r=dict(nested,**values,preview_only=True)
    if r.get('cmd')=='edit_scope':
        if actor!='user':raise ValueError('只有作者可以指定助手修改范围')
        return trials.lock(bpy.context.scene,doc,r)
    with trials.restrict(doc,obs,r,actor) as request:
        from .io import trial_output
        if request['cmd']=='source_select' and request.get('proposal'):
            if 'path' in request or 'guid' in request:raise ValueError('提案未导出，不能混用文件编号')
            return trials.locate(doc,obs,request)
        if request.get('proposal') and (request['cmd'] in ('estimate','convert','preflight','opening')
                or request['cmd']=='look' and request.get('source')=='assembly'):
            return trial_output.run(doc,obs,request)
        pending=proposals._pending.get(request.get('proposal')) if cmd in ('accept','adopt') else None
        with transaction.branch_review(doc,actor,request):
            result=dispatch(doc,obs,manual,request,actor,workshop)
        if (pending and getattr(pending,'action','')=='asset_place' or
                cmd=='asset_place' and not request.get('preview_only') and not result.get('proposal')):
            from .assets import collections
            try:collections.shared_recent(live.read(bpy.context.scene).settings)
            except (OSError,ValueError) as exc:
                result['message']=result.get('message','已摆放')+' · 工作区最近使用未写入 '+str(exc)
        if cmd in ('accept','adopt'):
            clear_candidate(bpy.context,request['proposal'],'已采用提案，请按新稿重新核对')
        if cmd=='discard' and isinstance(result,dict) and result.get('discarded'):
            if bpy.context.scene.get('qx_trial_token')==result['discarded']:display.hide()
            clear_candidate(bpy.context,result['discarded'],result['message'])
        if (isinstance(result,dict) and result.get('proposal') and result.get('changes') and
                (request.get('preview_only') or request['cmd'] in ('revise','rebase'))):
            trial_output.attach(doc,obs,result)
        return result

def dispatch(doc,obs,manual,r,actor,workshop):
    from .project import trials
    from .modeling import recipes
    cmd=r['cmd']
    if 'preview_only' in r and type(r['preview_only'])!=bool:raise ValueError('preview_only 必须为布尔值')
    if r.get('preview_only'):
        if cmd in ('edit','create','native','copy','lock','light','environment','hide','delete','batch','settings'):
            return proposals.preview(doc,obs,r,actor)
        if cmd in ('export','scene_export'):return exchange.export(doc,obs,dict(r,cmd='preflight'))
        from .protocol import blender_groups
        from .project import variants,assembly,rebuild,linked
        supported={'support','collision_policy','distance_policy','frame','calibration','restore_part','restore_checkpoint','restore_revision','restore_attribute','restore_property','scene_rollback',
                   'scene_patch','scene_replace','add_object','place_object','import_gia','export_prefabs','preflight'}
        if cmd not in supported and cmd not in (set(workshop.ACTIONS)-{'library_settings','confirm_source'}) and not (
                recipes.handles(cmd) or blender_groups.handles(cmd) or cmd in variants.TITLES or cmd in assembly.TITLES
                or cmd in rebuild.TITLES or cmd in linked.TITLES):
            raise ValueError('该操作没有安全预演，未执行。请使用只读查询或预演可编辑动作')
    if cmd in ('allow_adopt','adopt'):
        p=trials.get(doc,r.get('proposal'))
        _adoption(p,r,actor)
        if cmd=='allow_adopt':
            return dict(message='已授权助手采用本次预演，改稿后自动失效')
        return calibration.resolve(doc,obs,dict(r,cmd='accept'),'user',factory)
    if cmd=='revise':return trials.revise(doc,obs,r,actor)
    if cmd=='show_trial':return trials.display(doc,obs,r.get('proposal'))
    if cmd=='look' and r.get('source')=='proposal':return trials.look(doc,obs,r)
    if cmd in ('look','render_views','render_async','opening') and r.get('source')=='gia':
        m=exchange.require_current(doc,r)
        from copy import copy
        if not m.get('pieces') and m.get('lamp_ids'):
            raise ValueError('选中的是独立灯光与天色文件，不能当作模型拍摄或检查通孔')
        doc=copy(doc)
        doc.gia_mapping=dict(doc.gia_mapping,**m)
        r=dict(r,path=m['path'])
    if recipes.handles(cmd):return recipes.dispatch(doc,obs,r,actor)
    if cmd in workshop.ACTIONS:
        return workshop.dispatch(doc,obs,r,actor)
    if cmd=='fit_space':
        from .project import limits
        return limits.inspect(doc,obs,r)
    if bridge.handles(cmd):
        return bridge.dispatch(doc,obs,r,actor)
    if recovery.handles(cmd) or recovery.replaying(doc,r):
        return recovery.dispatch(doc,obs,r,actor)
    if picking.handles(cmd) or picking.replaying(doc,r):
        return picking.dispatch(doc,obs,r,actor)
    from .project import linked,migrate,rebuild,assembly,variants
    if cmd in variants.TITLES:return variants.dispatch(doc,obs,r,actor)
    if cmd in assembly.TITLES:
        return assembly.dispatch(doc,obs,r,actor)
    if cmd in rebuild.TITLES:
        return rebuild.dispatch(doc,obs,r,actor)
    if migrate.handles(cmd):
        return migrate.dispatch(doc,obs,r,actor)
    if cmd in linked.TITLES:
        return linked.dispatch(doc,obs,r,actor)
    if cmd=='preview':
        return proposals.preview(doc,obs,r.get('request',{}),actor)
    if cmd in ('accept','discard','rebase'):
        return calibration.resolve(doc,obs,r,actor,factory)
    if cmd=='proposals':
        return dict(items=[p.report() for p in proposals.all_for(bpy.context.scene) if p.project==doc.project_uid])
    if cmd=='history_select':
        return proposals.history_targets(doc,obs,r)
    if cmd in ('query_nodes','query_parts','scene_query'):
        return query.query(doc,obs,r)
    if cmd=='scene_patch':
        from .project import patch
        return patch.run(doc,obs,r,actor,preview_only=r.get('preview_only') is True)
    from .protocol import blender_groups
    if blender_groups.handles(cmd):
        return blender_groups.dispatch(doc,obs,r,actor)
    from .io import file_tools
    if file_tools.handles(cmd):
        return file_tools.dispatch(doc,obs,r,actor)
    from .spatial import collisions
    if cmd=='route_point':
        from .spatial import overlay
        return overlay.mark(bpy.context,r['action'])
    if cmd in collisions.COMMANDS:
        return collisions.dispatch(doc,obs,r,actor)
    if cmd in ('snapshot','sync','status'):
        result=live.summary(doc,obs,full=r.get('full',False))
        result.update(scope=json.loads(bpy.context.scene.get('qx_edit_limit','null')),changes=manual,connected=bool(bridge._bridge),file=bpy.data.filepath,
                      review_file=exchange.receipts.chosen(doc),
                      exports=[dict(path=k,revision=m.get('revision'),parts=m.get('scope',[]),lights=list(m.get('lamp_ids',{}))) for k,m in doc.gia_mapping.get('exports',{}).items()],
                      stale=bool(doc.gia_mapping and doc.revision!=doc.gia_mapping.get('revision')))
        if cmd=='status':
            health=workshop._current_health()
            result.update(library=health['library'],count=len(result.pop('objects')),recent=result['history'][-5:])
            if health['libraryMessage']:result['libraryMessage']=health['libraryMessage']
        return result
    if cmd in ('calibration','frame'):
        request=(calibration.frame(r) if cmd=='frame' else
                 dict(cmd='batch',label='方向与材质校准',operations=calibration.scene(r.get('position',(0.,0.,0.)))))
        request.update({k:r[k] for k in ('op_id','request_id','revision','project','preview_only','scope','selected_only') if k in r})
        changed=execute(proposals.wrap(r,request),actor=actor)
        if cmd=='frame':return changed
        if changed.get('proposal'):proposals._pending[changed['proposal']].action=cmd
        return calibration.complete(changed,preview=r.get('preview_only',False))
    if cmd=='import_gia':
        from .io import reedit
        return reedit.load(doc,obs,dict(r,_actor=actor),factory)
    if cmd=='light_links':
        return scene_lights.link(doc,obs,r,actor)
    if cmd=='render_views':
        from .preview import render
        images=render.inspect_views(doc,obs,r)
        if r.get('source')=='gia':
            images.update(checked_file=r['path'],file_scope=doc.gia_mapping.get('scope',[]),receipt=doc.gia_mapping.get('receipt'))
        return images
    if cmd=='light_report':
        return scene_lights.settings_report(doc,obs)
    if cmd=='select':
        return select(obs,r.get('ids',[r.get('id')]))
    if cmd in ('export','preflight'):
        return exchange.export(doc,obs,r)
    if cmd=='verify':
        verified=exchange.verify(doc,obs,r)
        if verified.get('path') and verified.get('receipt'):
            from . import desk
            if actor=='user' and r.get('path'):
                bpy.context.scene.qx.path=verified['path']
            if verified['path']==exchange.receipts.chosen(doc):
                desk.remember_file(bpy.context,doc,verified)
        return verified

    if cmd=='info':
        target=transaction.by_id(doc,r.get('id'))
        return dict(part=target.to_dict())
    if cmd not in ('undo','redo'):
        prior=proposals.replay(doc,r)
        if prior:return prior
    work,changes,op_id=transaction.prepare(doc,r,actor)
    if changes:
        obs=transaction.apply(doc,work,obs,changes,factory)
    return dict(proposals.result(work,op_id,changes),achieved=getattr(work,'_achieved',proposals.counts([])),
                calls=getattr(work,'_reports',[]))
