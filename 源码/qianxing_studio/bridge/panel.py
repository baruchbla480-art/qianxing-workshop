"""本机连接、任务和按工具名称执行的按钮，共用工坊命令。"""
import json
import os
import bpy
from bpy.props import StringProperty,PointerProperty,EnumProperty,IntProperty,BoolProperty
from . import live,approval
from .catalogue import TOOL_NAMES
from .recipes import PRESETS


class QX_BridgeOptions(bpy.types.PropertyGroup):
    draft:StringProperty(name="稿名",default="新稿")
    idea:StringProperty(name="要做什么",default="木桥")
    allow_primitives:BoolProperty(name="允许提交基元配方")
    preset:EnumProperty(name="已有配方",items=[('none','只查原生件','')]+[(k,v,'') for k,v in PRESETS.items()])
    baseline:StringProperty(name="对照留底",subtype='FILE_PATH')
    source:StringProperty(name="另查模型",subtype='FILE_PATH',description="留空则从当前活稿提取")
    reference:StringProperty(name="参考图",subtype='FILE_PATH')
    points:StringProperty(name="对照点",default='[]',description="每点填写 name、objectName、referenceUv 和可选 localPoint")
    edge:IntProperty(name="长边",min=256,max=1600,default=768)
    scene_view:EnumProperty(name="取景",items=[('iso','斜上',''),('front','正面',''),('back','背面',''),('left','左侧',''),
                   ('right','右侧',''),('top','顶面',''),('bottom','底面','')])
    light:EnumProperty(name="试光",items=[('studio','棚拍',''),('daylight','日光',''),('sunset','黄昏',''),('night','夜晚','')])
    tool:StringProperty(name="工具",default="qx_scene")
    arguments:StringProperty(name="参数",default='{"action":"snapshot","params":{}}')
    show_files:BoolProperty(name="查看本次文件、来源和核对码")
    show_reports:BoolProperty(name="展开命令说明")
    report_page:IntProperty(name="结果页",min=1,default=1,options={'SKIP_SAVE'})


def _approval(layout,context):
    from ..project import live as project
    sc=context.scene
    if project.KEY not in sc:return
    from . import workspace
    uid=workspace.metadata(sc)["id"]
    plans=approval.pending(uid)
    p=sc.qx_bridge
    for row in plans:
        if row['project']!=uid:continue
        box=layout.box()
        box.label(text=row['message'],icon='QUESTION')
        box.label(text='清单来自 '+('AI' if row['requestedBy']=='ai' else '本机面板'))
        for host in row['hosts']:box.label(text=host,icon='WORLD')
        box.prop(p,'show_files')
        if p.show_files:
            for file in row['files']:
                detail=box.box()
                detail.label(text=file['name'])
                detail.label(text=f"{file['size']:,} 字节")
                for txt in (file['url'],file['sha256']):
                    for n in range(0,len(txt),28):detail.label(text=txt[n:n+28])
        args=dict(requestId=row['requestId'],fingerprint=row['fingerprint'])
        box.label(text='只确认清单。当前未接入联网下载。')
        controls=box.row(align=True)
        if row['status']=='pending':
            _button(controls,'允许本次清单','download_decide','CHECKMARK',allow=True,**args)
        _button(controls,'拒绝' if row['status']=='pending' else '撤回许可',
                'download_decide','CANCEL',allow=False,**args)



def _button(layout,text,cmd,icon='NONE',**args):
    action=layout.operator('qx.execute',text=text,icon=icon)
    action.payload=json.dumps(dict(cmd=cmd,**args),ensure_ascii=False)


def draw(layout,context):
    p=context.scene.qx_bridge
    row=layout.row(align=True)
    _button(row,'连接自检','bridge_selftest','CHECKMARK')
    _button(row,'接入配置','bridge_config','PREFERENCES')
    layout.label(text=f"只连本机 · 进程 {os.getpid()}",icon='LINKED' if live._bridge else 'UNLINKED')
    _approval(layout,context)
    head,body=layout.panel('QX_BRIDGE_DOCS',default_closed=True)
    head.label(text='切换稿件',icon='SCENE_DATA')
    if body:
        row=body.row(align=True)
        row.prop(p,'draft',text='')
        _button(row,'新建','scene_manage','ADD',action='open',name=p.draft)
        _button(body,'刷新稿件列表','scene_manage','FILE_REFRESH',action='list')
        docs=context.window_manager.get('qx_bridge_docs')
        if docs:
            info=json.loads(docs)
            for group in ('scenes','archived'):
                for item in info[group]:
                    row=body.row(align=True)
                    _button(row,item['name']+' · '+str(item['revision']),'scene_manage',
                            'CHECKMARK' if item['id']==info['activeSceneId'] else ('FILE_BACKUP' if group=='archived' else 'SCENE_DATA'),
                            action='activate',sceneId=item['id'])
                    if group=='scenes':
                        _button(row,'收起','scene_manage','HIDE_ON',action='close',sceneId=item['id'])
    head,body=layout.panel('QX_BRIDGE_VISUAL',default_closed=True)
    head.label(text='镜头、试光和量尺寸',icon='VIEW_CAMERA')
    if body:
        row=body.row(align=True)
        row.prop(p,'scene_view',text='')
        row.prop(p,'light',text='')
        body.prop(p,'edge')
        row=body.row(align=True)
        _button(row,'镜头信息','viewport_get')
        _button(row,'转到此面','viewport_set',view=p.scene_view,frame='all')
        _button(row,'只试一张','viewport_capture',view=p.scene_view,frame='all',atmosphere=p.light,maxEdge=p.edge)
        row=body.row(align=True)
        _button(row,'量选中的件','measure','DRIVER_DISTANCE')
        _button(row,'碰撞检查','check_collisions')
        body.prop(p,'baseline')
        row=body.row(align=True)
        _button(row,'看接缝','blender_describe_scene')
        _button(row,'留作对照','blender_describe_scene',save=True)
        ids=[o.get('qx_id') for o in context.selected_objects if o.get('qx_id')]
        if p.baseline:
            opts=dict(invariantObjects=ids,requiredObjects=ids,maxCenterShift=0,maxDimensionChange=0,
                      preserveParenting=True,preserveSemanticRoles=True,forbidNewTopologyFindings=True)
            _button(body,'对比留底 · 所选件不许动','blender_compare_scenes',baseline=bpy.path.abspath(p.baseline),options=opts)
    head,body=layout.panel('QX_BRIDGE_JOBS',default_closed=True)
    head.label(text='参考图与后台出图',icon='RENDER_STILL')
    if body:
        body.prop(p,'source')
        args={'input':bpy.path.abspath(p.source)} if p.source else {}
        row=body.row(align=True)
        _button(row,'检查资产','blender_inspect_asset',**args)
        _button(row,'找破面','blender_diagnose_topology',**args)
        _button(row,'多面图','blender_render_evidence',resolution=min(p.edge,1024),**args)
        body.prop(p,'reference')
        body.prop(p,'points')
        try:
            points=json.loads(p.points)
        except ValueError:
            body.label(text='请用 JSON 数组填写对照点',icon='ERROR')
        else:
            row=body.row(align=True)
            _button(row,'按点配相机','blender_fit_reference_camera',landmarks=points,width=p.edge,height=p.edge,**args)
            _button(row,'对照参考图','blender_compare_reference',reference=bpy.path.abspath(p.reference),landmarks=points,**args)
        row=body.row(align=True)
        _button(row,'正式渲染','blender_render_scene',resolution=p.edge,**args)
        _button(row,'工坊五面图','render_async',width=p.edge,mode=p.light,views=['正面','侧面','背面','底面','人眼'])
        from . import jobs
        for job in jobs.recent(5):
            row=body.row(align=True)
            row.label(text=job['message'][:32])
            if job['state']=='running':
                _button(row,'取消','job_cancel','CANCEL',job=job['job'])
            else:
                _button(row,'详情','job_status',job=job['job'])
            if job.get('picture'):
                row.operator('qx.picture',text='',icon='IMAGE_DATA').path=job['picture']
    head,body=layout.panel('QX_BRIDGE_TOOLS',default_closed=True)
    head.label(text='素材引导和全部 AI 命令',icon='CONSOLE')
    if body:
        body.prop(p,'idea')
        body.prop(p,'allow_primitives')
        source={}
        if p.allow_primitives:
            body.prop(p,'preset')
            if p.preset!='none':source['preset']=p.preset
            body.label(text='自定义组合请在命令中填写 components')
        row=body.row(align=True)
        _button(row,'整理需求','level_design_guide',brief=dict(idea=p.idea))
        _button(row,'读所选配方' if source else '查原生件','asset_recipes',idea=p.idea,allowPrimitives=p.allow_primitives,**source)
        from .mcp_server import TOOLS
        row=body.row(align=True)
        row.menu('QX_MT_bridge',text=TOOL_NAMES.get(p.tool,p.tool))
        row.operator('qx.bridge_choose',text='',icon='FILE_REFRESH').tool=p.tool
        body.prop(p,'arguments')
        entry=next((item for item in TOOLS if item['name']==p.tool),None)
        if entry:
            body.prop(p,'show_reports',text=p.tool)
            if p.show_reports:
                description=entry['description']
                for i in range(0,len(description),21):body.label(text=description[i:i+21])
                required=entry['inputSchema'].get('required',[])
                for label in entry['inputSchema']['properties']:
                    body.label(text=('必填 · ' if label in required else '可选 · ')+label)
        try:
            args=json.loads(p.arguments)
            if not isinstance(args,dict):raise ValueError()
        except ValueError:
            body.label(text='请填写 JSON 对象',icon='ERROR')
        else:
            _button(body,'执行这条命令','bridge_tool','PLAY',tool=p.tool,arguments=args)
    report=context.window_manager.get('qx_bridge_report','')
    if report:
        head,body=layout.panel('QX_BRIDGE_REPORT',default_closed=True)
        head.label(text='查看上次结果',icon='TEXT')
        if body:
            body.prop(context.window_manager,'qx_bridge_output',text='')
            pages=max(1,(len(report)+419)//420)
            start=(min(p.report_page,pages)-1)*420
            if pages>1:body.prop(p,'report_page',text=f'结果页 · 共 {pages} 页')
            for row in report[start:start+420].splitlines():
                for n in range(0,len(row),23):body.label(text=row[n:n+23])
            from ..preview.recent import latest
            if path:=latest(context.scene.qx):
                body.operator('qx.picture',text='打开上次看图',icon='IMAGE_DATA').path=path


class QX_MT_bridge(bpy.types.Menu):
    bl_label='全部本机命令'
    def draw(self,context):
        from .mcp_server import TOOLS
        columns=self.layout.row()
        for i,tool in enumerate(TOOLS):
            if i%15==0:column=columns.column()
            op=column.operator('qx.bridge_choose',text=TOOL_NAMES.get(tool['name'],tool['name']))
            op.tool=tool['name']


class QX_OT_bridge_choose(bpy.types.Operator):
    bl_idname='qx.bridge_choose'
    bl_label='按当前稿和选中件填写命令'
    bl_description='填写参数，检查后再执行。不会立即改稿'
    tool:StringProperty(options={'SKIP_SAVE'})
    def execute(self,context):
        from .mcp_server import TOOLS
        from ..project import live as project
        entry=next((t for t in TOOLS if t['name']==self.tool),None)
        if not entry:return {'CANCELLED'}
        p=context.scene.qx_bridge
        p.tool=self.tool
        c=context.scene
        keys=[obj.get('qx_id') for obj in context.selected_objects if obj.get('qx_id')]
        props=entry['inputSchema']['properties']
        args={}
        if 'action' in props and props['action'].get('enum'):
            preferred=dict(qx_scene='snapshot',qx_light='light_report',qx_model='mesh_read',qx_edit='proposals',qx_assembly='groups',
              qx_linked='link_report',qx_recipe='list_recipes',qx_library='asset_sheet',qx_art='art_query',
              qx_check='collision_report',qx_output='estimate',qx_history='list_revisions',qx_task='job_list',
              qx_files='check_sources',qx_variants='list_variants',qx_mark='pick_notes',qx_camera='viewport_get')
            action=preferred[self.tool]
            params={}
            if action in ('mesh_read','link_report') and keys:params['id']=keys[0]
            if action=='asset_sheet':params['query']=p.idea
            if action=='art_query':params['question']=p.idea
            args=dict(action=action,params=params)
        if project.KEY in c:
            doc=project.read(c)
            if 'sceneId' in props and self.tool!='scene_manage':args['sceneId']=doc.project_uid
            if 'revision' in props:args['revision']=doc.revision
        if 'ids' in props:args['ids']=keys
        if 'nodeIds' in props:args['nodeIds']=keys
        if 'input' in props and p.source:args['input']=bpy.path.abspath(p.source)
        values=dict(
            workshop=dict(request=dict(cmd='status')),workshop_button=dict(action='create',dryRun=True),
            scene_manage=dict(action='list'),asset_recipes=dict(idea=p.idea,allowPrimitives=p.allow_primitives),
            viewport_capture=dict(maxEdge=p.edge),viewport_set=dict(view=p.scene_view,frame='all'),
            level_design_guide=dict(brief=dict(idea=p.idea)),checkpoint=dict(name=p.draft),
            catalog_search=dict(query=p.idea),blender_compare_scenes=dict(baseline=bpy.path.abspath(p.baseline)),
            blender_compare_reference=dict(reference=bpy.path.abspath(p.reference)),
            add_object=dict(kind=c.qx.kind),render_async=dict(width=p.edge,mode=p.light),
            blender_fit_reference_camera=dict(width=p.edge,height=p.edge),
            scene_patch=dict(ops=dict(updateNodes=[dict(id=k) for k in keys]),preview_only=True))
        args.update(values.get(self.tool,{}))
        if self.tool=='asset_recipes' and p.allow_primitives and p.preset!='none':
            args['preset']=p.preset
        if 'landmarks' in props:
            try:args['landmarks']=json.loads(p.points)
            except ValueError:args['landmarks']=[]
        if self.tool in ('viewport_navigate','viewport_pick'):
            from ..project.picking import frames
            frame=frames.engine()
            if frame.capture:args.update(seq=frame.sequence,sessionId=frame.session)
        if self.tool in ('job_status','job_cancel'):
            from . import jobs
            recent=jobs.recent(1)
            if recent:args['job']=recent[0]['job']
        for key in entry['inputSchema'].get('required',[]):
            if key not in args:
                kind=props[key]['type']
                args[key]={'array':[],'integer':0,'number':.5,'object':{},'boolean':False}.get(str(kind),'')
        p.arguments=json.dumps(args,ensure_ascii=False,separators=(',',':'))
        return {'FINISHED'}


def remember(cmd,result):
    wm=bpy.context.window_manager
    if cmd=='scene_manage':
        wm['qx_bridge_docs']=json.dumps(result,ensure_ascii=False)
    report=json.dumps({k:v for k,v in result.items() if k not in ('png','jpeg','thumbnails','media')},
                      ensure_ascii=False,indent=2,default=str)
    wm['qx_bridge_report']=report[:32768]
    wm.qx_bridge_output=report[:524288]
    bpy.context.scene.qx_bridge.report_page=1


def register():
    if hasattr(bpy.types.Scene,'qx_bridge'):return
    for cls in (QX_BridgeOptions,QX_OT_bridge_choose,QX_MT_bridge):bpy.utils.register_class(cls)
    bpy.types.Scene.qx_bridge=PointerProperty(type=QX_BridgeOptions)
    bpy.types.WindowManager.qx_bridge_output=StringProperty(options={'SKIP_SAVE'})


def unregister():
    if hasattr(bpy.types.Scene,'qx_bridge'):
        del bpy.types.WindowManager.qx_bridge_output
        del bpy.types.Scene.qx_bridge
        for cls in (QX_MT_bridge,QX_OT_bridge_choose,QX_BridgeOptions):bpy.utils.unregister_class(cls)
