"""MCP 和面板都走 qx.execute 的命令。禁止远程修改连接、运行任意脚本或替用户接受提案。"""
import base64
import json
import os
from pathlib import Path
import bpy
from ..config import checked_path
from ..project import live
from . import workspace

JOBS={'compute_async','blender_fit_reference_camera','blender_diagnose_topology','blender_compare_reference',
      'blender_inspect_asset','blender_render_evidence','blender_render_scene','render_async'}
SPATIAL={'blender_describe_scene','blender_quality_report','blender_compare_scenes'}
VIEW={'viewport_restore','viewport_get','viewport_set','viewport_pick','viewport_capture','viewport_navigate','selection_set'}
COMMANDS=JOBS|VIEW|SPATIAL|{'editor_status','level_design_guide','asset_recipes','scene_get','scene_replace',
          'scene_manage','scene_export','scene_validate','catalog_details','blender_check_setup','blender_version',
          'measure','check_collisions','place_object','add_object','preview_image','bridge_selftest',
          'job_status','job_cancel','job_pause','job_list','bridge_tool','bridge_config','workshop_actions','workshop_button',
          'download_request','download_status','download_decide'}
DENIED={'connect','disconnect','accept','bridge_config','bridge_selftest','recovery_start','recovery_stop',
        'download_decide','bridge_tool'}


def status(doc):
    from ..workshop import _current_health
    from . import live as server
    health=_current_health()
    n=health['assetCount']
    ws=workspace.summary(doc)
    active=next(row for row in ws['scenes'] if row['id']==doc.project_uid)
    recent=[dict(revision=op.revision_after,actor=op.actor,id=op.op_id,summary=op.summary,
                 undone=op.undone) for op in doc.history[-20:]]
    result=dict(ws,projectSummary=active,revision=doc.revision,project=doc.project_uid,sceneId=doc.project_uid,
                **health,connected=bool(server._bridge),
                pid=os.getpid(),version=bpy.app.version_string,
                recent=recent,file=bpy.data.filepath,unsaved=bpy.data.is_dirty,background=bpy.app.background,
                localOnly=True,networkDownloads=False)
    if not result['connected']:
        from .client import HINT
        result['hint']=HINT
    result['message']=f"{doc.name} · 第 {doc.revision} 版 · 素材 {n} 件"
    return result


def picture(path):
    file=checked_path(path,{'.png','.jpg','.jpeg','.webp'})
    if file.stat().st_size>16*1024*1024:
        raise ValueError('图片超过 16 MiB，请先拍较小的一张')
    raw=file.read_bytes()
    if raw.startswith(b'\x89PNG\r\n\x1a\n'):mime='image/png'
    elif raw.startswith(b'\xff\xd8\xff'):mime='image/jpeg'
    elif raw.startswith(b'RIFF') and raw[8:12]==b'WEBP':mime='image/webp'
    else:raise ValueError('不能打开这张图片')
    return dict(type='image',mimeType=mime,data=base64.b64encode(raw).decode('ascii'))


def call_tool(name,args,actor):
    from .mcp_server import validate_tool,ROUTES,unpack,LEGACY
    validate_tool(name,args)
    if name in ROUTES:
        name,args=unpack(name,args)
        if name=='describe':
            from .routes import CONTRACTS
            key=args.get('action')
            if not key:return dict(groups=ROUTES,help='指定 params.action 读取该动作的参数和返回说明')
            if key not in CONTRACTS:raise ValueError('未开放的操作')
            row=dict(CONTRACTS[key])
            if not row['description']:
                from .catalogue import groups
                row['description']=next((table[key] for table in groups().values() if key in table),key)
            return row
        if name in {e['name'] for e in LEGACY}:
            return call_tool(name,args,actor)
        result=run_request(dict(args,cmd=name),actor)
        if name=='render_views' and result.get('picture'):
            try:result['media']=[picture(result['picture'])]
            except (OSError,ValueError) as exc:result['pictureNotice']=str(exc)
        if name in ('look','asset_sheet','kit_sheet') and result.get('picture'):
            result['media']=[picture(result[k]) for k in ('reference','picture') if result.get(k)]
        return result
    if name=='workshop':
        # 旧客户端只改变请求外壳。按公开动作重走相同的参数校验、权限、别名转换和图片返回。
        from .routes import CONTRACTS
        request=dict(args['request'])
        action=request.pop('cmd')
        return call_tool(CONTRACTS[action]['tool'],dict(action=action,params=request),actor)
    else:
        r=dict(args,cmd=name)
        if name=='catalog_search':
            aliases={'excludePrimitives':'exclude_primitives','minSize':'min_size','maxSize':'max_size'}
            r={aliases.get(k,k):v for k,v in r.items()}
            r.setdefault('ready',True)
            r.setdefault('limit',30)
        elif name=='catalog_inspect':
            r['cmd']='catalog_details'
        elif name=='scene_patch':
            from .mcp_server import PATCH_FIELDS
            edits={k:r.pop(k) for k in PATCH_FIELDS if k in r}
            if edits and 'ops' in r:
                raise ValueError('请把所有修改都放在 ops 里或都放在外面')
            if edits:r['ops']=edits
            if not r.get('ops'):raise ValueError('没有可提交的修改')
        elif name=='scene_rollback' and 'sceneId' in r:
            if r.get('project',r['sceneId'])!=r['sceneId']:raise ValueError('目标稿件编号不一致')
            r['project']=r.pop('sceneId')
    return run_request(r,actor)


from collections import OrderedDict
from copy import deepcopy
_requests=OrderedDict()

def run_request(r,actor):
    from .contracts import writing
    from ..project import proposals
    if not isinstance(r,dict) or not isinstance(r.get('cmd'),str):raise ValueError('需要具体动作')
    cmd=r['cmd']
    if actor=='user' or not writing(cmd,r):return _run(r,actor)
    if cmd in DENIED:raise ValueError('此操作只在 Blender 面板里提供')
    target=r.get('sceneId') if cmd=='scene_replace' else r.get('project',r.get('sceneId') if cmd!='scene_manage' else None)
    if cmd not in ('scene_manage','scene_replace') and r.get('sceneId',target)!=target:raise ValueError('目标稿件编号不一致')
    op=r.get('op_id')
    rid=r.get('request_id') if cmd in ('undo','redo','history_select') else op
    if type(r.get('revision'))!=int or not all(isinstance(i,str) and i.strip() and len(i)<=256 for i in (op,rid,target)):
        raise ValueError('请先读稿，提供 project、revision 和 op_id，撤销重做另需本次 request_id')
    # Blender 的原生场景复制会复用工程号。身份不唯一时先拒绝，避免把同步也写进副本。
    workspace.entries()
    doc,_,_=live.sync()
    workspace.entries(doc)
    if target!=doc.project_uid:raise ValueError('目标工程与当前稿件不同，请切换后重新读稿')
    key=(bpy.context.scene.as_pointer(),target,rid)
    digest=proposals.digest(r)
    if key in _requests:
        old,result=_requests[key]
        if old!=digest:raise ValueError('请求编号已用于另一项操作')
        if result.get('proposal') and result['proposal'] not in proposals._pending:
            raise ValueError('原提案已结束，需要新的操作编号')
        return dict(deepcopy(result),idempotent=True,current_revision=doc.revision)
    if r['revision']!=doc.revision:
        if cmd not in ('undo','redo','scene_replace'):
            prior=proposals.replay(doc,dict(r,project=target) if not r.get('project') else r)
            if prior:return prior
        raise ValueError('稿件已变，请重读当前版本')
    if cmd!='scene_replace' and 'project' not in r:r=dict(r,project=target)
    result=_run(r,actor)
    _requests[key]=(digest,deepcopy(result))
    while len(_requests)>128:_requests.popitem(last=False)
    return result

def _run(r,actor):
    from .. import command
    if not isinstance(r,dict) or r.get('cmd')=='bridge_tool' or (actor!='user' and r.get('cmd') in DENIED):
        raise ValueError('此操作只在 Blender 面板里提供')
    if actor!='user':
        from .routes import ROUTES
        from .. import workshop
        from ..modeling import recipes
        cmd=r.get('cmd')
        if cmd in ('mesh','shape','vertex_edit'):
            fields={'mesh':{'mesh','update','source','unit'},'shape':{'kind','options','update','source','unit'},'vertex_edit':{'points','selected_only'}}
            allowed={'cmd','request_id','scope','selected_only','project','revision','op_id','id','preview_only','name','group','position','rotation','scale','parent','collision','climbable'}
            if set(r)-allowed-fields[cmd]:raise ValueError('造型命令只接受登记的网格和变换字段')
        if cmd not in set().union(*ROUTES.values())|{'catalog_details'}:raise ValueError('该命令没有开放给本机助手')
    if actor!='user' and str(r.get('cmd','')).startswith('blender_'):
        from .mcp_server import validate_tool
        params={k:v for k,v in r.items() if k!='cmd'}
        if r['cmd'] in ('blender_inspect_motion','blender_inspect_attachments'):
            validate_tool('qx_model',dict(action=r['cmd'],params=params))
        else:validate_tool(r['cmd'],params)
    if actor!='user' and (r.get('replace') or r.get('overwrite')):
        raise ValueError('请提供新的输出文件名，不允许通过本机连接覆盖旧文件')
    if r.get('cmd') in ('undo','redo','scene_rollback') and 'sceneId' in r:
        if r.get('project',r['sceneId'])!=r['sceneId']:
            raise ValueError('目标稿件编号不一致')
        r=dict(r,project=r['sceneId'])
    if actor=='user' or r['cmd'] in VIEW|{'scene_manage','select','piece_select','source_select','history_select','select_root','select_group'} or str(r['cmd']).startswith('pick_'):
        return command(r,actor=actor)
    scene=bpy.context.scene
    preview=scene.get('qx_return')
    selected={o.as_pointer() for o in bpy.context.selected_objects}
    active=bpy.context.active_object
    active_key=active.as_pointer() if active else None
    try:
        return command(r,actor=actor)
    finally:
        if bpy.context.scene==scene and bpy.context.mode=='OBJECT':
            layer=bpy.context.view_layer
            # 预览期间原件被临时隐藏。退出时要恢复进预览前的选区，
            # 不能用拼装画面中的空选择覆盖 display.hide() 还原的原稿。
            if preview and 'qx_return' not in scene:
                saved=json.loads(preview)
                refs=scene.get(live.LINKS,{})
                for uid,(_,was_selected) in saved['objects'].items():
                    ob=refs.get(uid)
                    if ob is None:continue
                    if was_selected:selected.add(ob.as_pointer())
                    else:selected.discard(ob.as_pointer())
                if saved['active']:
                    current=refs.get(saved['active'])
                    active_key=current.as_pointer() if current else None
            for ob in layer.objects:
                want=ob.as_pointer() in selected
                if ob.select_get()!=want and not ob.hide_get():ob.select_set(want)
                if ob.as_pointer()==active_key:layer.objects.active=ob
            if active_key is None:layer.objects.active=None


def dispatch(doc,obs,r,actor):
    from .. import command
    from . import parameters
    r=parameters.canonical(r)
    cmd=r['cmd']
    if r.get('blenderPath') and Path(r['blenderPath']).resolve()!=Path(bpy.app.binary_path).resolve():
        raise ValueError('只允许使用本次工坊启动的 Blender')
    if cmd=='bridge_tool':
        return call_tool(r.get('tool'),r.get('arguments',{}),actor)
    if cmd in ('download_request','download_status','download_decide'):
        from . import approval
        return approval.dispatch(doc,r,actor)
    if cmd=='workshop_actions':
        from .catalogue import inventory
        return inventory(doc,r,actor)
    if cmd=='workshop_button':
        from .catalogue import button
        return button(doc,r,actor)
    if cmd=='scene_manage':
        result=workspace.manage(doc,r)
        if hasattr(bpy.types.Scene,'qx_bridge'):
            bpy.context.window_manager['qx_bridge_docs']=json.dumps(result,ensure_ascii=False)
        return result
    if cmd=='scene_get':
        return workspace.get(doc,obs,r)
    if cmd in {'job_list','job_cancel','job_pause','job_status'}:
        from . import jobs
        return jobs.control(r,actor=actor,doc=doc)
    if 'sceneId' in r and r['sceneId']!=doc.project_uid:
        raise ValueError('请切换到目标稿件')
    if 'revision' in r and (type(r['revision']) is not int or r['revision']!=doc.revision):
        if cmd in ('add_object','place_object','scene_replace'):
            from ..project import proposals
            tracked=proposals.wrap(r,dict(project=doc.project_uid)) if cmd=='scene_replace' else r
            prior=proposals.replay(doc,tracked)
            if prior:return prior
        raise ValueError('稿件已变，请重新读取场景版本')
    if cmd in ('editor_status','blender_check_setup','blender_version'):
        return status(doc)
    if cmd in ('bridge_config','bridge_selftest'):
        if actor!='user':
            raise PermissionError('请在 Blender 的本机连接面板中操作')
        from . import client
        from . import live as server
        if cmd=='bridge_config':
            return client.configuration()
        if not server._bridge:
            raise ValueError(client.HINT)
        return client.loopback(server._bridge)
    if cmd=='level_design_guide':
        from .guide import guide
        reply=guide(r.get('brief',{}),r.get('stage','brief'))
        return dict(reply,message=reply['currentStage']['title']+' · '+reply['currentStage']['output'])
    if cmd=='asset_recipes':
        from .recipes import asset_recipe
        from ..assets.native import catalog
        asset=asset_recipe(r.get('idea',''),catalog(),r.get('allowPrimitives',False),
                           preset=r.get('preset'),components=r.get('components'))
        if 'components' in asset:
            from ..project.patch import validate_definitions
            validate_definitions({asset['id']:asset})
        return dict(asset=asset,message=asset['name']+' · '+asset['description'])
    if cmd=='catalog_details':
        from ..assets import native
        ids=r.get('assetIds',[r.get('assetId')])
        result=command(dict(cmd='catalog_inspect',keys=ids),actor=actor)
        if r.get('includeThumbnails',False):
            thumbs=[]
            for row in result['items']:
                image=native.catalog().read_thumbnail_b64(row['id'])
                if image:thumbs.append(dict(id=row['id'],name=row['name'],webp=image))
                if len(thumbs)>=6:break
            result['thumbnails']=thumbs
        return result
    if cmd=='preview_image':
        path=r.get('path') or bpy.context.scene.qx.last_picture
        return dict(media=[picture(path)],picture=path,message='已读取预览图')
    if cmd in VIEW:
        from . import camera
        return camera.dispatch(doc,obs,r,actor)
    if cmd in SPATIAL or cmd=='measure':
        if cmd in SPATIAL and (r.get('input') or r.get('baselineAssetPath') or r.get('candidateAssetPath') or 'frame' in r):
            from . import jobs
            return jobs.start(doc,r)
        from . import relations
        return relations.measure(doc,obs,r) if cmd=='measure' else relations.dispatch(doc,obs,r)
    if cmd in JOBS:
        if cmd=='compute_async':
            from .mcp_server import validate_tool,CONTRACTS
            inner=r.get('request')
            if not isinstance(inner,dict) or inner.get('cmd') not in ('convert','look','estimate','asset_sheet','preflight','asset_layout'):
                raise ValueError('仅支持副本转换、预检、看图、素材拼图和物理下落试排')
            if set(r)-{'cmd','request','waitForResult','timeoutMs','project','revision'}:raise ValueError('后台操作含未登记参数')
            entry=CONTRACTS[inner['cmd']]
            if inner.get('source')=='proposal' or inner.get('proposal'):raise ValueError('临时提案请在当前会话直接估件或查看')
            validate_tool(entry['tool'],dict(action=inner['cmd'],params={k:v for k,v in inner.items() if k!='cmd'}))
            if inner['cmd']=='asset_layout':
                from . import jobs
                return jobs.start(doc,r,actor=actor)
            r=dict(r,request=dict(inner,show=False))
        from . import jobs
        return jobs.start(doc,r)
    if cmd in ('add_object','place_object'):
        from ..project import proposals
        translated=dict(r,cmd='native' if cmd=='place_object' else 'create')
        translated.pop('sceneId',None)
        translated['project']=doc.project_uid
        return command(proposals.wrap(r,translated),actor=actor)
    if cmd=='check_collisions':
        return command(dict(r,cmd='collision_report'),actor=actor)
    if cmd=='scene_replace':
        from ..project import patch,proposals
        request=workspace.replacement(doc,r)
        request=proposals.wrap(r,request)
        return patch.run(doc,obs,request,actor,preview_only=r.get('preview_only',False))
    if cmd in ('scene_export','scene_validate'):
        if cmd=='scene_validate' and 'project' in r:
            return workspace.preflight(r,actor)
        if r.get('replace') and actor!='user':
            raise ValueError('请指定新的导出文件名')
        request=dict(r,cmd='preflight' if cmd=='scene_validate' else 'export')
        result=command(request,actor=actor)
        if cmd=='scene_validate':
            result['collisions']=command(dict(cmd='collision_report'),actor=actor)
        result['exportReady']=not result.get('geometry',{}).get('unchecked')
        return result
    raise ValueError('没有对应的工坊操作')
