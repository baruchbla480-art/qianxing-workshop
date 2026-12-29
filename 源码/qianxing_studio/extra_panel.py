"""六页原操作下按任务展开。"""
import bpy
from .project import live

def section(layout,key,title):
    head,body=layout.panel('QX_MORE_'+key,default_closed=True)
    head.label(text=title)
    return body

def draw(context,layout,p,button):
    if p.page=='LIB' and (b:=section(layout,'TUMBLIFY','连续投放与逐件磁吸')):
        from .assets import tumblify
        tumblify.draw(b,context)
    if p.page=='FORM' and (b:=section(layout,'BUILDING_PLAN','楼内规划')):
        b.prop(p,'atrium_json')
        row=b.row(align=True)
        button(row,'看通达规划',dict(cmd='atrium_plan'))
        button(row,'试摆房间和楼梯',dict(cmd='atrium_plan',trial=True))
        b.prop(p,'architect_json')
        row=b.row(align=True)
        button(row,'检查原规划',dict(cmd='architect_plan'))
        button(row,'从规划试建整楼',dict(cmd='architect_plan',trial=True))
        b.prop(p,'building_tools_json')
        button(b,'试摆原版建筑、选面加工或道路阵列',dict(cmd='building_tools',trial=True))
    if p.page=='FORM' and (b:=section(layout,'BOSL_MATE','按锚点拼接')):
        b.label(text='先选要移动的件，最后选底座')
        b.prop(p,'anchor_mate_json')
        row=b.row(align=True)
        button(row,'列出底座锚点',dict(cmd='anchor_mate'))
        button(row,'试摆对接',dict(cmd='anchor_mate',trial=True))
    if p.page=='FORM' and (b:=section(layout,'SCENE','文字搭景')):
        b.prop(p,'layout_text')
        b.prop(p,'layout_replace')
        b.prop(p,'layout_json')
        row=b.row(align=True)
        button(row,'看草案',dict(cmd='scene_plan'))
        button(row,'试摆',dict(cmd='scene_plan',trial=True))
        b.label(text='重新解析描述前把草案参数还原为 {}')
    if p.page=='ART' and (b:=section(layout,'GRADE','贴图调色')):
        doc=live.read(context.scene) if live.KEY in context.scene else None
        keys=doc.settings.get('qx_textures',{}) if doc else {}
        b.prop(p,'texture_path')
        b.prop(p,'texture_name')
        button(b,'登记贴图',dict(cmd='texture_register',path=bpy.path.abspath(p.texture_path),key=p.texture_name))
        if not keys:b.label(text='先登记自由网格贴图')
        for key in keys:
            button(b,'选贴图 · '+key,dict(cmd='read_grade',key=key))
        if p.grade_key in keys:
            b.label(text='当前 · '+p.grade_key)
            values={}
            for k in ['hue','sat','bri','con','invert']:
                b.prop(p,'grade_'+k)
                values[k]=getattr(p,'grade_'+k)
            op=dict(cmd='texture_adjust',key=p.grade_key,preview_only=True,**values)
            row=b.row(align=True)
            button(row,'试调',op)
            button(row,'同步全部',dict(op,sync_all=True))
            button(row,'还原',dict(op,reset=True))
            from .project import proposals
            trials=proposals.all_for(context.scene)
            if trials and getattr(trials[0],'action','')=='texture_adjust':
                button(b,'调色前后对照',dict(cmd='look',source='proposal',proposal=trials[0].token,paired=True,mode='base',view=p.photo_view))
    if p.page=='CHECK' and (b:=section(layout,'PIECES','继续编辑拼装')):
        b.label(text='先导出，再按核对文件另建一份稿')
        button(b,'另存可编辑拼装',dict(cmd='editable_assembly'))
        draw_merge(b,context,p,button)
        if live.KEY in context.scene and live.read(context.scene).settings.get('qx_branch'):
            row=b.row(align=True)
            row.prop(p,'piece_operation',expand=True)
            row=b.row(align=True)
            button(row,'按形状',dict(cmd='piece_select',by='shape',operation=p.piece_operation,through=p.piece_through))
            button(row,'按颜色',dict(cmd='piece_select',by='color',operation=p.piece_operation,through=p.piece_through,tolerance=p.reduce_tol))
            button(row,'同形且近色',dict(cmd='piece_select',by='both',operation=p.piece_operation,through=p.piece_through,tolerance=p.reduce_tol))
            b.prop(p,'reduce_tol',text='颜色容差')
            b.prop(p,'piece_through')
            b.prop(p,'piece_kind')
            b.prop(p,'piece_hex')
            row=b.row(align=True)
            row.prop(p,'piece_box')
            row.operator('qx.piece_filter',text='按条件筛选')
            b.prop(p,'reduce_mode')
            args=dict(mode=p.reduce_mode)
            if p.reduce_mode=='target':
                b.prop(p,'reduce_target')
                b.label(text='有损，可能删除细节',icon='ERROR')
                args['target']=p.reduce_target
            if p.reduce_mode=='merge':
                b.prop(p,'reduce_tol')
                args['tolerance']=p.reduce_tol
            if p.reduce_mode=='hidden':
                b.prop(p,'reduce_resolution')
                b.label(text='仅检查外侧，内部视角仍需复看')
                args['resolution']=p.reduce_resolution
            button(b,'对照省件',dict(cmd='reduce_plan',options=args))
            import json
            data=json.loads(context.window_manager.get('qx_reduction','{}'))
            if data and data['proposal']==context.scene.get('qx_trial_token'):
                button(b,'省件前后同角度',dict(cmd='look',source='proposal',proposal=data['proposal'],paired=True,mode='base',view=p.photo_view))
                import textwrap
                for note in data.get('notes',[]):
                    for line in textwrap.wrap(note,width=17):b.label(text=line)
                for item in data['removed']+data.get('changes',[]):
                    for line in textwrap.wrap(str(item['id'])+' '+item['reason']+' '+str(item['position']),width=24):b.label(text=line)
    if p.page=='EXPORT' and (b:=section(layout,'TERRAIN','读地形与导出场景')):
        b.prop(p,'land_path')
        button(b,'试摆地形',dict(cmd='terrain_plan',trial=True))
        button(b,'另存可见场景 GLB',dict(cmd='scene_glb'))
        b.label(text='地形只用于预览，不写进游戏')
        for k in ('land_mode','land_center','land_radius'):b.prop(p,k)
        opts={}
        if p.land_mode=='paint':
            b.prop(p,'land_color')
            opts['color']=p.land_color
        button(b,'试刷',dict(cmd='terrain_brush',trial=True,mode=p.land_mode,center=list(p.land_center),radius=p.land_radius,options=opts))

    if p.page=='EXPORT' and (b:=section(layout,'MOTION','动画与文件工具')):
        b.prop(p,'motion_path')
        b.prop(p,'motion_file')
        b.prop(p,'motion_native')
        if p.motion_file:button(b,'打开动作工程',dict(cmd='animation',open_motion=True))
        if p.motion_native:
            b.prop(p,'motion_steps')
            if p.motion_file:b.label(text='以动作工程为准，清空此路径可从 GIA 开始')
        if not p.motion_native or not p.motion_file:
            b.prop(p,'motion_data')
            b.prop(p,'motion_extra')
            b.prop(p,'motion_slot')
        if p.motion_path or (p.motion_native and p.motion_file):
            button(b,'另存原版完整工程' if p.motion_native else '另存动作工程',dict(cmd='animation',save_project=True))
        button(b,'另存可播放副本',dict(cmd='animation',playback=True,write=False))
        button(b,'读动作与试算',dict(cmd='animation',write=False))
        button(b,'另存运动器和控制图',dict(cmd='animation',write=True))
        split_panel(context,b,p,button)

        b.operator('qx.import_sprite_sheet',text='导入 GIF 或帧图')
        b.prop(p,'sprite_data')
        row=b.row(align=True)
        button(row,'估图案动画',dict(cmd='sprite',write=False))
        button(row,'另存图案动画',dict(cmd='sprite',write=True))

def draw_day(ctx,b,p,button):
    from .project import live,day_cycle
    b.label(text='选中天色 · 曲线只存工程')
    b.prop(p,'day_weather')
    b.prop(p,'day_hour')
    row=b.row(align=True)
    row.prop(p,'day_sun')
    row.prop(p,'day_cloud')
    b.prop(p,'day_lamps')
    row=b.row(align=True)
    for action,label in [('set','记这一刻'),('inspect','查看整天'),('drop','删这一刻')]:
        button(row,label,dict(cmd='day_cycle',action=action))
    button(b,'同镜头拍照',dict(cmd='day_cycle',action='shoot'))
    if p.day_show and ctx.active_object:
        part=live.read(ctx.scene).parts.get(ctx.active_object.get('qx_id'))
        if not part or part.kind!='environment':return
        keys=part.params.get('day_curve',[])
        if not keys:b.label(text='还没记时刻')
        else:
            b.label(text='日照 / 云量 / 灯光 · 整点')
            for h in range(24):
                k=day_cycle.sample(keys,h)
                b.label(text=f"{h:02d}  {day_cycle.WEATHER[k['weather']][0]}  {k['sun']:.2f} / {k['cloud']:.2f} / {k['lamps']:.2f}")
            b.label(text='已记时刻')
            for key in keys:
                m=round(key['hour']*60)
                b.label(text=f"{m//60:02d}:{m%60:02d}  {day_cycle.WEATHER[key['weather']][0]}")

def draw_merge(box,context,p,button):
    import json
    sc=context.scene
    if live.KEY not in sc or len(bpy.data.scenes)<2:return
    doc=live.read(sc)
    if not doc.gia_mapping.get('exports'):return
    box.prop_search(p,'previous_scene',bpy.data,'scenes',text='旧拼装稿')
    other=bpy.data.scenes.get(p.previous_scene)
    if not other or other==sc or live.KEY not in other:return
    prev=live.read(other)
    if prev.settings.get('qx_branch',{}).get('project')!=doc.project_uid:
        box.label(text='请选择这份原稿的拼装副本');return
    op=dict(cmd='merge_ui',previous=prev.project_uid)
    button(box,'检查冲突',dict(op,action='check'))
    data=json.loads(context.window_manager.get('qx_merge','{}'))
    if data.get('previous')!=prev.project_uid or data.get('version')!=[doc.project_uid,doc.revision,prev.revision,p.path]:return
    box.label(text=data['message'])
    for conflict in data['conflicts']:
        key=conflict['id']
        box.label(text='、'.join(doc.parts[i].name if i in doc.parts else i for i in conflict['parts']))
        row=box.row(align=True)
        for label,choice in [('留手改','keep'),('用新转换','new')]:
            col=row.column()
            col.enabled=choice=='keep' or not conflict['locked']
            button(col,('✓ ' if data['choices'].get(key)==choice else '')+label,dict(op,action='choose',id=key,choice=choice))
    row=box.row()
    row.enabled=len(data['choices'])==len(data['conflicts'])
    button(row,'另存合并稿',dict(op,action='save'))

def merge_action(context,p,r):
    import json
    from . import command
    wm=context.window_manager
    op=dict(cmd='editable_assembly',previous=r['previous'])
    if r['action']=='check':
        data=command(dict(op,inspect=True))
        doc=live.read(context.scene)
        data.update(previous=r['previous'],choices={},version=[doc.project_uid,doc.revision,data['old_revision'],p.path])
        p.status=data['message']
    else:
        data=json.loads(wm.get('qx_merge','{}'))
        if data.get('previous')!=r['previous']:raise ValueError('请重新检查冲突')
        if r['action']=='choose':data['choices'][r['id']]=r['choice']
        else:
            out=command(dict(op,merge_token=data['token'],choices=data['choices']))
            context.scene.qx.status=out['message']
            data={}
    wm['qx_merge']=json.dumps(data,ensure_ascii=False)
    return {'FINISHED'}


def split_panel(context,b,p,button):
    import json
    b.prop(p,'split_path')
    if not p.split_path:return
    button(b,'读列表',dict(cmd='split_asset',action='list'))
    b.prop(p,'split_data')
    b.label(text='装饰转挂点用 attachments，root 填预制件编号')
    b.label(text='自填挂点用 attachment_add，填 root、name、display_name')
    button(b,'预演',dict(cmd='split_asset',action='preview'))
    cache=json.loads(context.window_manager.get('qx_split','{}'))
    if cache.get('path')!=p.split_path:return
    if cache['preview'] and cache['args']==p.split_data:button(b,'另存',dict(cmd='split_asset',action='save'))
    for row in cache['lines']:b.label(text=row)

def split_action(context,p,r):
    import json,bpy
    from . import command
    from .bridge.mcp_server import validate_tool
    wm=context.window_manager
    opts=json.loads(p.split_data) if r['action']!='list' else {}
    if not isinstance(opts,dict):raise ValueError('操作参数应为 JSON 对象')
    save=r['action']=='save'
    if save:
        cache=json.loads(wm.get('qx_split','{}'))
        if not cache.get('preview') or cache['path']!=p.split_path or cache['args']!=p.split_data:
            raise ValueError('请按当前参数重新预演')
        opts['sha256']=cache['sha256']
    data=dict(path=bpy.path.abspath(p.split_path),options=opts,preview_only=not save)
    validate_tool('qx_files',dict(action='split_asset',params=data))
    out=command(dict(cmd='split_asset',**data))
    lines=[str(out.get('summary',''))[:100]]
    if out.get('mode') in ('attachments','attachment_add'):
        lines.extend(str(warning) for warning in out['details'].get('warnings',[]))
    for item in (out.get('rows') or out.get('roots') or [])[:100]:
        if out.get('mode') in ('attachments','attachment_add'):
            lines.append(' '.join(f'{key}={item[key]}' for key in ('name','display','x','y','rx','ry') if key in item))
        else:
            text=' '.join(str(item[k]) for k in ('guid','id','name','count') if k in item)
            if item.get('prefabId'):text+='  预制件 '+str(item['prefabId'])
            lines.append(text or str(item)[:90])
    wm['qx_split']=json.dumps(dict(path=p.split_path,args=p.split_data,lines=lines,
        preview=r['action']=='preview' and opts.get('mode','list')!='list',sha256=out['source_sha256']),ensure_ascii=False)
    p.status='已另存 '+out['path'] if save else lines[0]
    return {'FINISHED'}
