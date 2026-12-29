"""场景检查共用工坊命令和原有美术问题、适用条件、原文查看区。"""
def draw(context,layout,p,button):
    head,body=layout.panel('QX_CW_SCENE',default_closed=True)
    head.label(text='场景检查')
    if body:
        body.prop(p,'question',text='题材')
        button(body,'读创作规程',dict(cmd='art_query',question=p.question,context={'crazyworld':{'mode':'guide'}}),'TEXT')
        button(body,'检查当前稿',dict(cmd='art_query',context={'crazyworld':{'mode':'audit'}}),'VIEWZOOM')
        button(body,'离线转看',dict(cmd='art_query',context={'crazyworld':{'mode':'web'}}),'ORIENTATION_VIEW')
        body.prop(p,'style_preset',expand=True)
        row=body.row(align=True)
        for key in ('outline','bloom','wind'):row.prop(p,'style_'+key)
        button(body,'纳西妲风格预览',dict(cmd='scene_style',preset=p.style_preset,outline=p.style_outline,
                 bloom=p.style_bloom,wind=p.style_wind),'SHADING_RENDERED')
        body.label(text='离线网页效果，不写进 GIA')
        body.label(text='详细结果在美术做法下方')
        body.label(text='指定地标或镜头请填适用条件')
        body.operator('qx.art_argument',text='多视图对照',icon='IMAGE_DATA').action='cw_compare'
        from ..project import live
        from .panel import _json
        if live.KEY not in context.scene:return
        doc=live.read(context.scene)
        advice=_json(context.window_manager,'qx_art_results',doc)
        if advice.get('operations') and advice.get('revision')==doc.revision:
            body.operator('qx.art_argument',text='试摆这批',icon='DUPLICATE').action='cw_trial'
        files=advice.get('files',{})
        for key,label in (('foreground','打开抠图'),('background','打开补景')):
            if key in files:body.operator('qx.picture',text=label,icon='IMAGE_DATA').path=files[key]


def action(ctx,key):
    import bpy,json
    from .. import command
    from ..project import live
    from .panel import _json
    if key=='cw_compare':
        options=json.loads(ctx.scene.qx_art.context or '{}')
        cw=options.get('crazyworld') if isinstance(options,dict) else None
        if isinstance(cw,dict) and cw.get('mode') in ('landmark','review'):
            return bpy.ops.qx.execute(payload=json.dumps(dict(cmd='art_query',context=options),ensure_ascii=False))
        # 沿用既有相机和拼图入口，原尺寸单图也保留在工作区。
        args=dict(cmd='render_views',views=['正面','侧面','斜前','俯视'],samples=2,
                  mode='studio',source='scene',width=ctx.scene.qx_art.width)
        result=command(args)
        ctx.scene.qx.status='已拍摄原稿四个方向，单图保存在 '+str(result['folder'])
        return bpy.ops.qx.picture(path=result['picture'])
    doc=live.sync()[0]
    advice=_json(ctx.window_manager,'qx_art_results',doc)
    if not advice.get('operations') or advice.get('revision')!=doc.revision:
        raise ValueError('方案已过期，请按最新稿重新计算')
    # 只重算已验结构参数。计划中的随机编号不会写入源稿，目录变化导致结果不同时须再确认。
    options=advice.get('cw_context',{})
    if options.get('crazyworld',{}).get('mode') not in ('build','voxel'):
        raise ValueError('请选择搭建或体素方案')
    plan=command(dict(cmd='art_query',context=options))
    def payload(ops):return [dict(op,id='') for op in ops]
    if payload(plan['operations'])!=payload(advice['operations']):
        raise ValueError('实际搭建清单已变化，请重新查看')
    trial=command(dict(cmd='batch',operations=plan['operations'],preview_only=True))
    if not trial.get('proposal'):raise ValueError('没有可显示的试摆方案')
    command(dict(cmd='show_trial',proposal=trial['proposal']))
    ctx.scene.qx.status=f"正在试摆 {plan['count']} 件。请在提案区选择采用或放弃。"
    return {'FINISHED'}

