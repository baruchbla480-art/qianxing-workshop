"""常用入口以及面板内的选择、比对、试摆和局部重转。"""
import json, textwrap
import bpy
from .project import live

def assert_current(ctx,token):
    from .project import proposals
    pending=proposals.all_for(ctx.scene)
    if not pending or pending[0].token!=token:raise ValueError('当前提案已切换，请重新核对')

def remember_file(ctx,doc,result):
    from .preview.recent import stamp
    wm=ctx.window_manager
    ctx.scene.qx.status=''
    for key in ('qx_conversion','qx_estimate_scope'):
        if key in wm:del wm[key]
    wm['qx_file_loss']=json.dumps(dict(path=result['path'],project=doc.project_uid,scene=ctx.scene.session_uid,
        receipt=result['receipt'],stamp=stamp(result['path']),revision=result['revision'],checked=result['checked'],
        reason=result.get('reason'),losses=result.get('surface_losses',{}),antiZFight=result.get('antiZFight',{}),
        discrepancies=result.get('file_discrepancies',[])),ensure_ascii=False)

def file_result(ctx):
    from .io.receipts import chosen
    from .preview.recent import stamp
    sc=ctx.scene
    raw=ctx.window_manager.get('qx_file_loss')
    if not raw or live.KEY not in sc:return {}
    info=json.loads(raw)
    if info.get('scene')!=sc.session_uid or info['revision']!=sc.get('qx_revision'):return {}
    doc=live.read(sc)
    path=chosen(doc)
    record=doc.gia_mapping.get('exports',{}).get(path,doc.gia_mapping)
    if (info['project']!=doc.project_uid or info['path']!=path or record.get('receipt')!=info['receipt']
            or record.get('unit',1.)!=sc.unit_settings.scale_length):return {}
    try:return info if stamp(path)==info['stamp'] else {}
    except OSError:return {}

def top(context,layout,p,button,issues):
    grid=layout.grid_flow(columns=2,even_columns=True,align=True)
    for key,label,icon in [('FORM','搭形状','MESH_CUBE'),('LIB','找素材','ASSET_MANAGER'),('EDIT','改选中','EDITMODE_HLT'),
                           ('ART','看配色','COLOR'),('CHECK','看千星效果','VIEWZOOM'),('EXPORT','导出千星','EXPORT')]:
        grid.prop_enum(p,'page',key,text=label,icon=icon)
    for issue in issues:
        for line in textwrap.wrap(issue,20):layout.label(text=line,icon='INFO')
    active=context.active_object
    uid=active.get('qx_id') if active else None
    selected=[x.get('qx_id') for x in context.selected_objects if x.get('qx_id')]
    token=context.scene.get('qx_trial_token')
    if token:
        from .project import proposals
        active_trial=next((t for t in proposals.all_for(context.scene) if t.token==token),None)
        box=layout.box()
        if active_trial:
            shown=[o.name.removeprefix('千星 · ').removeprefix('试摆 · ') for o in context.scene.objects if o.get('qx_shell')]
            title=shown[0] if len(shown)==1 else f'{len(shown)} 件'
            box.label(text=f'试摆中 · {title[:14]} · {token[-6:]}',icon='HIDE_OFF')
            row=box.row(align=True)
            if active_trial.revision==context.scene.get('qx_revision'):
                button(row,'采用当前试摆',dict(cmd='accept',proposal=token,digest=active_trial.request_hash),'CHECKMARK')
            else:box.label(text='版本有变，请先核对手改',icon='INFO')
            button(row,'放弃当前试摆',dict(cmd='discard',proposal=token),'X')
        else:button(box,'提案已结束，回到原稿',dict(cmd='original'),'LOOP_BACK')
    elif 'qx_return' in context.scene:
        box=layout.box()
        box.label(text='拼装预览 · 仅供查看')
        if active and active.get('qx_shell'):
            box.label(text=active.name[:32])
            if 'qx_original_face' in active:box.label(text='原面序号 '+str(active['qx_original_face']))
        button(box,'点回原部位',dict(cmd='source_select'),'RESTRICT_SELECT_OFF')
        button(box,'回原稿',dict(cmd='original'),'LOOP_BACK')
    page=p.page
    wm=context.window_manager
    if page in ('ART','CHECK','EXPORT') and live.KEY in context.scene:
        from pathlib import Path
        from .io.receipts import chosen
        file=chosen(live.read(context.scene))
        layout.menu('QX_MT_review',text='核对文件 · '+(Path(file).name if file else '尚未导出'))
        checked=file_result(context)
        if checked:
            from .workart import panel
            z=checked['antiZFight']
            if 'after' in z and z.get('checked'):layout.label(text=f"文件回读 · 异色重叠 {z['after']} 处",icon='ERROR' if z['after'] else 'CHECKMARK')
            for reason in dict.fromkeys(z.get('unresolved',{}).values()):
                for line in textwrap.wrap(reason,18):layout.label(text=line,icon='INFO')
            for note in (z.get('warning'),checked.get('reason')):
                if note:
                    for line in textwrap.wrap(note,18):layout.label(text=line,icon='ERROR')
            for conflict in z.get('regions',[]):
                ids=conflict['parts']
                button(layout,'回读定位 · '+' / '.join(ids),dict(cmd='source_select',path=file,ids=ids))
            for part,notes in checked['losses'].items():
                if any(note.get('loss') for note in notes):
                    button(layout,'回读 · '+part,dict(cmd='source_select',path=file,id=part))
                    panel.draw_loss(layout,context.scene.qx_art,'file_'+part,notes)
    if page=='FORM':
        row=layout.row(align=True)
        row.prop(p,'form',text='')
        button(row,'按轮廓搭建','form_add')
        if p.form=='facade':
            row=layout.row(align=True)
            button(row,'门窗混排',dict(cmd='form_example',pattern='wdw'))
            button(row,'圆窗配门',dict(cmd='form_example',pattern='odo'))
        if p.form=='roof':
            row=layout.row(align=True)
            button(row,'双坡顶',dict(cmd='form_example',roof_type='gable'))
            button(row,'四坡顶',dict(cmd='form_example',roof_type='hip_cut'))
        if p.form=='floorplan':
            layout.prop(p,'plan_path')
            layout.prop(p,'plan_width')
            layout.label(text='按粗墙线起稿，请复看门、窗和缺口')
        from .modeling.structure import FIELDS
        for field in FIELDS.get(p.form,'').split():layout.prop(p,'form_'+field)
        if uid and active.type=='MESH':button(layout,'读取选中造型参数','form_load')
        row=layout.row(align=True)
        button(row,'先看新件','form_preview')
        if uid:button(row,'预演改选中','form_update')
        layout.prop(p,'more',icon='TRIA_DOWN' if p.more else 'TRIA_RIGHT',emboss=False)
        if p.more:
            layout.prop(p,'options')
    elif page=='EDIT':
        button(layout,'识别刚才的手改','sync','FILE_REFRESH')
        if context.scene.get('qx_edit_limit'):
            button(layout,'解除助手修改范围',dict(cmd='edit_scope',release=True),'LOCKED')
        if selected:
            row=layout.row(align=True)
            button(row,'助手只改选中件',dict(cmd='edit_scope'))
            button(row,'只改选中面',dict(cmd='edit_scope',faces=True))
        if not uid:
            layout.label(text='选中原稿零件后再操作')
            return
        layout.label(text=active.name)
        doc=live.read(context.scene)
        part=doc.parts.get(uid)
        pending=part.source_meta.get('uncertain') if part else None
        if pending:
            layout.label(text='合并时来源不清，已暂停转换',icon='ERROR')
            for k in pending:layout.label(text=doc.parts[k].name)
            button(layout,'确认这些都是来源',dict(cmd='confirm_source',id=uid,sources=pending))
        button(layout,'读取尺寸和颜色','info','EYEDROPPER')
        layout.prop(p,'size')
        layout.prop(p,'color')
        row=layout.row(align=True)
        button(row,'改尺寸','edit')
        button(row,'上色','color')
        if active.type=='MESH':
            box=layout.box()
            box.label(text='编辑模式选面，回物体模式拆出')
            button(box,'拆出选面并保留原稿',dict(cmd='split_faces',id=uid))
        if len(selected)>1:button(layout,'合并并记录来源',dict(cmd='join_parts',ids=selected))
        layout.prop(p,'arrange')
        layout.prop(p,'array_options')
        button(layout,'按参数排列','arrange_add')
        layout.prop(p,'restore_name')
        row=layout.row(align=True)
        button(row,'查看旧件',dict(cmd='restore_part',id=uid,checkpoint=p.restore_name,preview_only=True))
        plan=json.loads(wm.get('qx_restore_plan','{}'))
        if plan.get('id')==uid and plan.get('checkpoint')==p.restore_name and plan.get('revision')==context.scene.get('qx_revision'):
            for attr in plan['fields'][:8]:layout.label(text='将取回 '+attr)
            near=plan.get('neighbors',{})
            if near.get('unknown'):layout.label(text=near['unknown'],icon='INFO')
            for item in near.get('items',[])[:6]:
                gap='表面相交或接触' if item['intersects'] else f"间距约 {item['gap_mm']} mm"
                layout.label(text=item['name'][:14]+' · '+gap)
            button(layout,'只取回这件',dict(cmd='restore_part',id=uid,checkpoint=p.restore_name,confirm_revision=plan['revision']))
    elif page=='LIB':
        from .assets import controls
        controls.draw(context,layout,p,button)
        button(layout,'后台查找和拼图','async_sheet')
    elif page=='ART':
        from .workart import panel
        from .workart import cw_panel
        cw_panel.draw(context,layout,p,button)
        panel.draw(context,layout,p,button)
        button(layout,'后台拍摄本色','async_photo')
    elif page in ('CHECK','EXPORT'):
        if page=='CHECK' and uid and active.type=='MESH' and live.KEY in context.scene:
            part=live.read(context.scene).parts.get(uid)
            if part:
                head,body=layout.panel('QX_OPENING',default_closed=True)
                head.label(text='用选中方块检查通孔')
                if body:
                    if part.export_enabled:
                        button(body,'用作量规，不参与导出',dict(cmd='edit',id=uid,export_enabled=False,params={'qx_is_gauge':True}))
                    else:
                        body.prop(p,'hole_axis')
                        row=body.row(align=True)
                        for src,title in (('scene','查拼装'),('gia','查回读')):
                            button(row,title,'opening_'+src)
                        button(body,'局部重转时也查这个孔',dict(cmd='edit',id=uid,params={'qx_gauge':p.hole_axis}))
                        button(body,'恢复这件的导出',dict(cmd='edit',id=uid,export_enabled=True))
        layout.prop(p,'quality',expand=True)
        layout.prop(p,'anti_z')
        h,b=layout.panel('QX_QUALITY_DETAIL',default_closed=True)
        h.label(text='高级')
        if b:
            b.prop(p,'bottom_auto')
            b.prop(p,'cut_alpha')
            b.prop(p,'surface_mode')
            if p.surface_mode!='classic':
                b.prop(p,'surface_override')
                if p.surface_override:
                    b.prop(p,'surface_tolerance')
                    if p.surface_mode=='smart':b.prop(p,'surface_depth')
                    else:
                        b.prop(p,'surface_overdraw')
                        b.prop(p,'surface_texels')
            b.prop(p,'pack_blocks')
            b.prop(p,'grid_surface')
            if p.grid_surface in ('boxes','mc'):
                b.label(text='仅对当前选中的自由网格生效')
                b.prop(p,'grid_size')
                b.prop(p,'grid_keep')
                if p.grid_surface=='boxes':
                    b.prop(p,'grid_tolerance')
                    b.prop(p,'grid_cull')
                    b.prop(p,'grid_remerge')
                    if p.grid_remerge:b.prop(p,'grid_second_tolerance')
                else:
                    b.prop(p,'grid_offset')
                    b.prop(p,'grid_smooth')
        row=layout.row(align=True)
        button(row,'估件数','estimate')
        button(row,'看拼装','convert')
        button(layout,'原稿与拼装同机位对照','compare_assembly')
        from .preview.recent import latest
        if path:=latest(p,paired=True):layout.operator('qx.picture',text='打开最近对照图').path=path
        button(layout,'后台转换，可随时取消','async_estimate')
        if selected:
            row=layout.row(align=True)
            button(row,'选中件用此精度',dict(cmd='part_precision',ids=selected,quality=p.quality))
            button(row,'跟随全稿',dict(cmd='part_precision',ids=selected,quality='inherit'))
            button(layout,'只重转选中部位','refresh')
        data={} if expire_scope(context,True) else json.loads(wm.get('qx_conversion','{}'))
        if data.get('proposal'):
            from .project import proposals
            pending=proposals.all_for(context.scene)
            if not pending or pending[0].token!=data['proposal']:data={}
        if data and data.get('project')==live.read(context.scene).project_uid and data.get('revision')==context.scene.get('qx_revision'):
            target={'proposal':data['proposal']} if data.get('proposal') else {}
            if target:layout.label(text='提案拼装 · '+target['proposal'][-6:])
            elif file_result(context) or token:layout.label(text='正式稿估算')
            for k,n in data['groups'].items():layout.label(text=f'{k} · {n} 件')
            for item in data.get('bottom_auto',{}).get('groups',[]):
                layout.label(text=f"{item['group']} · 底面 {item['factor']} 倍")
                layout.label(text=f"{item['before']} → {item['after']} 件")
            for host in data.get('hosts',[])[:10]:
                if host['decorations']:layout.label(text=f"{host['name'][:14]} · 装饰 {host['decorations']}/999")
            for issue in data['warnings']:layout.label(text=issue,icon='ERROR')
            z=data.get('antiZFight',{})
            if coverage:=z.get('coverage'):
                layout.label(text=f"异色共面已核 {len(coverage['tested'])}/{coverage['total']} 件")
                for missed in coverage['excluded'][:10]:
                    button(layout,'未核 · '+missed['output'],dict(cmd='source_select' if target else 'select',ids=missed['parts'],**target))
            if z.get('before'):
                layout.label(text=f"异色重叠 {z['before']} 处 · 余 {z['after']} 处")
                button(layout,'修正前后对照',dict(cmd='compare_relief',**target))
                for reason in dict.fromkeys(z.get('unresolved',{}).values()):
                    for line in textwrap.wrap(reason,18):layout.label(text=line,icon='INFO')
                for conflict in z.get('regions',[]):
                    ids=conflict['parts']
                    button(layout,'定位 · '+' / '.join(ids),dict(cmd='source_select' if target else 'select',ids=ids,**target))
            layout.prop(p,'part_page')
            start=(p.part_page-1)*10
            for k,item in list(data['parts'].items())[start:start+10]:
                button(layout,item['name'][:18]+' · '+str(item['count'])+' 件',dict(cmd='source_select',id=k,**target))
                from .workart import panel
                panel.draw_loss(layout,context.scene.qx_art,target.get('proposal','')+k,item['loss'])
        if page=='EXPORT':layout.prop(p,'accept_loss')

def _scope(ctx):
    p=ctx.scene.qx
    key=[ctx.scene.session_uid,ctx.view_layer.name]
    if p.only_selected or p.grid_surface!='normal':
        if 'qx_return' in ctx.scene:
            state=json.loads(ctx.scene['qx_return'])
            ids=[k for k,row in state['objects'].items() if row[1]]
        else:
            chosen=getattr(ctx,'selected_objects',None)
            if chosen is None:chosen=[o for o in ctx.view_layer.objects if o.select_get()]
            ids=[o['qx_id'] for o in chosen if o.get('qx_id')]
        key.append(sorted(set(ids)))
    if p.mode in ('grouped_hosts','prefab','dynamic_auto_assemble'):
        if p.root=='EMPTY':key.extend(ctx.scene.cursor.location)
        if p.root=='OBJECT':
            ob=ctx.view_layer.objects.active
            active=ob.get('qx_id','') if ob else ''
            if 'qx_return' in ctx.scene:active=json.loads(ctx.scene['qx_return']).get('active','')
            key.append(active)
    return json.dumps(key)

def expire_scope(ctx,defer=False):
    wm=ctx.window_manager
    if 'qx_conversion' not in wm or 'qx_estimate_scope' not in wm or wm['qx_estimate_scope']==_scope(ctx):
        return False
    if defer:
        if not bpy.app.timers.is_registered(_clear_old):bpy.app.timers.register(_clear_old,first_interval=.02)
    else:
        from .ui import _conversion_changed
        _conversion_changed(ctx.scene.qx,ctx)
    return True

def _clear_old():
    if getattr(bpy.context,'scene',None) and hasattr(bpy.context.scene,'qx'):
        expire_scope(bpy.context)

def _estimate_settings(ctx,request=None):
    from .ui import invoke_button,source_ids
    req=dict(request) if request is not None else invoke_button(ctx,'estimate')
    for key in ('cmd','show','accept_loss','loss_token','project','revision','op_id'):req.pop(key,None)
    for k,v in dict(mode='static_entities',quality='balanced',selected=False,budget=999,antiZFight=False,alpha_cutoff=0.0).items():
        req.setdefault(k,v)
    if req.get('alpha_cutoff')==0:req['alpha_cutoff']=0.
    if isinstance(req.get('voxel'),dict):req['voxel']=dict(req['voxel'],parts=list(req['voxel'].get('parts') or []))
    if req.get('selected'):req['selection']=sorted(source_ids(ctx))
    if req.get('voxel'):req['voxel']['parts'].sort()
    return json.dumps(req,sort_keys=True)

def register_job(ctx,job,req):
    wm=ctx.window_manager
    jobs=json.loads(wm.get('qx_estimate_jobs','{}'))
    jobs[job]=_estimate_settings(ctx,req)
    wm['qx_estimate_jobs']=json.dumps(dict(list(jobs.items())[-120:]))

def remember(ctx,r,result):
    wm=ctx.window_manager
    cmd=r['cmd']
    if cmd=='mesh_read' and r.get('load_form'):
        form=result.get('form')
        if not form:raise ValueError('选中件没有造型参数，请按自由网格修改')
        settings=ctx.scene.qx
        settings.form=form['kind']
        options=form.get('options',{})
        settings.options=json.dumps(options,ensure_ascii=False,separators=(',',':'))
        if form['kind']=='floorplan':
            settings.plan_path=options.get('image','')
            settings.plan_width=options.get('known_width_m',0)
        result['message']='已读取生成时的参数，后续手捏细节请先预演核对'
    if cmd=='job_status' and result.get('state')=='completed' and result.get('tool')=='compute_async':
        doc=live.read(ctx.scene)
        if (doc.project_uid,doc.revision)!=(result['project'],result['revision']):
            raise ValueError('后台结果来自另一份稿或旧版，请重算')
        value=result['result']
        action=value['computed']
        if action in ('estimate','convert'):
            jobs=json.loads(wm.get('qx_estimate_jobs','{}'))
            if jobs.get(result['job'])!=_estimate_settings(ctx):
                raise ValueError('后台计算范围或参数与当前不同，请重新估件')
        if action=='look' and value.get('picture'):
            from .preview.recent import keep,visible_view
            source=value.get('source','scene')
            if source=='visible' and result.get('visible_view')!=visible_view(ctx.scene):
                raise ValueError('拍摄时的试摆或拼装已经切换，请重新拍摄')
            path=value.get('checked_file')
            if source=='gia':
                from .io.receipts import current,chosen
                if path!=chosen(doc) or current(doc,{})['receipt']!=value.get('receipt'):
                    raise ValueError('后台照片对应的文件已经变化，请重新拍摄')
            keep(doc,value['picture'],source,path,paired=source in ('gia','assembly') and bool(value.get('original_audit')))
        if action in ('asset_sheet','convert','estimate','look'):
            remember(ctx,dict(cmd=action),value)
        return
    if cmd in ('convert','estimate'):
        wm['qx_checked_loss']=result.get('loss_token','') if cmd=='convert' and not result.get('proposal') else ''
        ctx.scene['qx_current_project']=live.read(ctx.scene).project_uid
        wm['qx_estimate_scope']=_scope(ctx)
        wm['qx_conversion']=json.dumps(dict(result,project=ctx.scene['qx_current_project']),ensure_ascii=False)
        ctx.scene.qx.accept_loss=False
    if cmd=='asset_sheet':wm['qx_sheet']=json.dumps(result,ensure_ascii=False)
    if cmd=='restore_part' and result.get('preview'):
        wm['qx_restore_plan']=json.dumps(dict(id=r['id'],checkpoint=r['checkpoint'],revision=result['revision'],neighbors=result['neighbors'],
          fields=[x.get('path',x['change_kind']) for x in result['changes']]),ensure_ascii=False)
    from .workart import panel
    panel.remember(ctx,r,result)

