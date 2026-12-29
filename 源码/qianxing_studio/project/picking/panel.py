"""指认与标注。普通操作直接 qx.execute，模态交互只采鼠标，同一入口提交。"""
import json
import math
import bpy
from bpy.props import BoolProperty, EnumProperty, IntProperty, FloatProperty, PointerProperty, StringProperty
from ... import command
from .. import live
from . import frames, notes, overlay


def _items(rows):
    return [(key,value,value) for key,value in rows.items()]


def _outline(settings,context):
    overlay.set_outline(settings.orange and bool(context.selected_objects))
    overlay.refresh()


_DRAWINGS={'floor-plan':'平面图','foundation-plan':'基础图','reflected-ceiling-plan':'天花图',
           'roof-plan':'屋面图','site-plan':'总平面图'}


def _notation(p):
    values=dict(mode=p.dimension,chainMode=p.chain,terminator=p.terminator,
                unit='imperial' if p.units=='imperial' else 'metric',
                metricNotation='millimeters' if p.units=='millimeters' else 'meters',
                showCenterMark=p.center,featureCount=p.count,textPosition=p.text_position,
                extensionStartGap=p.gap,extensionOvershoot=p.overshoot,
                prefix=p.prefix,suffix=p.suffix,textOverride=p.override.strip() or None)
    if p.drawing!='all':
        values['drawingType']=p.drawing
    return values


class QX_PickSettings(bpy.types.PropertyGroup):
    opened:BoolProperty(name='指认')
    through:BoolProperty(name='穿透',description='点选时逐层切换，框选时包含被挡的件')
    skip_transparent:BoolProperty(name='略过透明',description='跳过半透明面，选后面的实物')
    show_notes:BoolProperty(name='显示标注',default=True)
    orange:BoolProperty(name='橙边',description='可见处为橙边，被挡住的边淡淡透出',default=True,update=_outline)
    more:BoolProperty(name='按条件选取')
    measures:BoolProperty(name='尺寸与圈注')
    mode:EnumProperty(name='选区',items=_items({'replace':'替换','add':'加选','subtract':'减选','toggle':'切换','intersect':'交集'}))
    axis:EnumProperty(name='方向',items=_items({'X':'X','Y':'Y','Z':'Z'}),default='Z')
    tolerance:IntProperty(name='色差',min=0,max=442,default=40)
    search:StringProperty(name='名称',description='输入零件名或编号的一部分')
    dimension:EnumProperty(name='尺寸',items=_items(notes.MODES))
    terminator:EnumProperty(name='箭头',items=_items(notes.TERMINATORS))
    chain:EnumProperty(name='连续方式',items=_items(notes.CHAINS))
    units:EnumProperty(name='单位',items=_items({'meters':'米','millimeters':'毫米','imperial':'英尺英寸'}))
    drawing:EnumProperty(name='图纸',items=_items({'all':'全部图纸',**_DRAWINGS}))
    advanced:BoolProperty(name='标注样式')
    gap:FloatProperty(name='引线留空',unit='LENGTH',min=0.,max=1.,default=.075)
    overshoot:FloatProperty(name='引线伸出',unit='LENGTH',min=0.,max=1.,default=.12)
    center:BoolProperty(name='圆心标记',default=True)
    count:IntProperty(name='数量',default=1,min=1,max=999)
    text_position:EnumProperty(name='文字位置',items=_items({'above':'线外','centered':'线中'}))
    prefix:StringProperty(name='前缀',maxlen=40)
    suffix:StringProperty(name='后缀',maxlen=40)
    override:StringProperty(name='替代文字',description='填写后以星号提示此处不是实测数字',maxlen=120)
    comment:StringProperty(name='意见',description='写意见后按住鼠标左键画圈，松开完成')
    helper:BoolProperty(name='辅助平面',description='点空时允许定位到光标高度，永远不会当成实物')


class QX_OT_point_to(bpy.types.Operator):
    bl_idname='qx.point_to'
    bl_label='指认三维部位'
    bl_description='在三维窗口中点选或拖动。Shift 加选，Ctrl 减选，Esc 取消'
    bl_options={'INTERNAL'}
    tool:StringProperty(options={'SKIP_SAVE'})

    def _finish(self,context,request=None):
        self.area.header_text_set(None)
        context.window.cursor_modal_restore()
        overlay.gesture=None
        overlay.redraw()
        if request is None:
            overlay.mark_scope(None)
            return {'CANCELLED'}
        try:
            return bpy.ops.qx.execute(payload=json.dumps(request,ensure_ascii=False))
        except RuntimeError as exc:
            self.report({'WARNING'},str(exc))
            return {'CANCELLED'}

    def invoke(self,context,event):
        p=context.scene.qx_pick
        if self.tool=='comment' and not p.comment.strip():
            self.report({'WARNING'},'请先写一条修改意见')
            return {'CANCELLED'}
        try:
            win,area,region,space=frames.bridge.viewport()
            if context.window!=win or context.area!=area:
                raise ValueError('请在工坊当前取景的三维窗口使用指认')
            self.area=area
            self.region=region
            self.points=[]
            self.dragging=False
            self.mode=p.mode
            overlay.mark_scope(None)
            result=command(dict(cmd='pick_capture',maxEdge=1536))
            self.frame=dict(seq=result['seq'],sessionId=result['sessionId'])
            if self.tool=='number':
                req=dict(cmd='pick_candidates',**self.frame)
                if p.search.strip():
                    req.update(by='name',name=p.search)
                self.choices=command(req)['choices']
            help_text=dict(point='左键点实物  ·  Shift 加选，Ctrl 减选',box='拖出选框  ·  Shift 加选，Ctrl 减选',
                           comment='按住左键圈出要改的地方，松开完成',
                           dimension='依次点实物表面，回车完成，退格撤回上一点',
                           number='点画面上的编号，或按数字键确认')
            self.area.header_text_set(help_text[self.tool]+'  ·  Esc 取消')
            overlay.gesture=dict(kind=self.tool,area=area.as_pointer(),points=self.points)
            context.window.cursor_modal_set('CROSSHAIR')
            context.window_manager.modal_handler_add(self)
            return {'RUNNING_MODAL'}
        except (ValueError,RuntimeError,OSError) as exc:
            self.report({'WARNING'},str(exc))
            return {'CANCELLED'}

    def modal(self,context,event):
        if event.type in ('ESC','RIGHTMOUSE','WINDOW_DEACTIVATE'):
            return self._finish(context)
        p=context.scene.qx_pick
        reg=self.region
        xy=[(event.mouse_x-reg.x)/reg.width,1-(event.mouse_y-reg.y)/reg.height]
        if self.tool=='dimension' and event.value=='PRESS':
            if event.type=='BACK_SPACE' and self.points:
                self.points.pop()
                self.area.tag_redraw()
            if event.type in ('RET','NUMPAD_ENTER'):
                return self._finish(context,dict(cmd='pick_dimension',points=self.points,
                                    skip_transparent=p.skip_transparent,**self.frame,**_notation(p)))
        if self.tool=='number' and event.value=='PRESS':
            digit=('ZERO','ONE','TWO','THREE','FOUR','FIVE','SIX','SEVEN','EIGHT','NINE')
            if event.type in digit:
                return self._finish(context,dict(cmd='pick_number',number=digit.index(event.type),**self.frame))
        if event.type=='LEFTMOUSE' and event.value=='PRESS':
            if not all(0<=v<=1 for v in xy):
                return {'RUNNING_MODAL'}
            self.mode='subtract' if event.ctrl else 'add' if event.shift else p.mode
            if self.tool=='number':
                distances=[(math.hypot((row['screen'][0]-xy[0])*reg.width,(row['screen'][1]-xy[1])*reg.height),row['number'])
                           for row in self.choices]
                distance,n=min(distances)
                if distance<23:
                    return self._finish(context,dict(cmd='pick_number',number=n,mode=self.mode,**self.frame))
                return {'RUNNING_MODAL'}
            if self.tool=='point':
                req=dict(cmd='pick_surface',x=xy[0],y=xy[1],mode=self.mode,select=True,through=p.through,
                         skip_transparent=p.skip_transparent,**self.frame)
                if p.helper:
                    req['plane']=dict(origin=list(context.scene.cursor.location))
                return self._finish(context,req)
            self.points.append(xy)
            self.dragging=self.tool in ('box','comment')
            self.area.tag_redraw()
        if self.dragging and (event.type=='MOUSEMOVE' or (event.type=='LEFTMOUSE' and event.value=='RELEASE')):
            xy=[min(1.,max(0.,v)) for v in xy]
            if self.tool=='box':
                self.points[1:]=[xy]
            elif math.dist(xy,self.points[-1])>.001:
                self.points.append(xy)
            self.area.tag_redraw()
            if event.type=='LEFTMOUSE':
                if self.tool=='box':
                    req=dict(cmd='pick_box',rect=self.points[0]+xy,mode=self.mode,through=p.through,
                             skip_transparent=p.skip_transparent,**self.frame)
                else:
                    req=dict(cmd='pick_annotate',points=self.points,text=p.comment,skip_transparent=p.skip_transparent,**self.frame)
                return self._finish(context,req)
        return {'RUNNING_MODAL'}

    def cancel(self,context):
        self._finish(context)


def _op(layout,label,cmd,**payload):
    op=layout.operator('qx.execute',text=label)
    op.payload=json.dumps(dict(cmd=cmd,**payload),ensure_ascii=False)


def _gesture(layout,label,tool):
    layout.operator('qx.point_to',text=label).tool=tool


def _fold(row,p,key):
    row.prop(p,key,icon='TRIA_DOWN' if getattr(p,key) else 'TRIA_RIGHT',emboss=False)
    return getattr(p,key)


def draw(layout,context):
    p=context.scene.qx_pick
    row=layout.row(align=True)
    opened=_fold(row,p,'opened')
    _gesture(row,'点选','point')
    _gesture(row,'框选','box')
    if not opened:
        return
    col=layout.column(align=True)
    row=col.row(align=True)
    row.prop(p,'through')
    row.prop(p,'skip_transparent',text='跳过透明')
    row.prop(p,'helper',text='平面')
    row=col.row(align=True)
    row.prop(p,'mode',text='')
    for by,label in (('all','全选'),('clear','清空'),('invert','反选')):
        _op(row,label,'pick_select',by=by)
    row=col.row(align=True)
    _op(row,'可改范围','pick_scope')
    _op(row,'联动范围','pick_scope',expand=True)
    _gesture(row,'编号','number')
    row=col.row(align=True)
    more=_fold(row,p,'more')
    row.prop(p,'orange')
    if more:
        row=col.row(align=True)
        row.prop(p,'search',text='',icon='VIEWZOOM')
        _op(row,'查找','pick_select',by='name',name=p.search,mode=p.mode)
        row=col.row(align=True)
        for by,label in (('type','同类型'),('asset','同素材'),('layer','同层')):
            _op(row,label,'pick_select',by=by,mode=p.mode)
        row=col.row(align=True)
        row.prop(p,'tolerance')
        _op(row,'同色','pick_select',by='color',tolerance=p.tolerance,mode=p.mode)
        for by,label in (('group','同组'),('linked','联动')):
            _op(row,label,'pick_select',by=by,mode=p.mode)
        row=col.row(align=True)
        for by,label in (('touching','碰到'),('inside','包含')):
            _op(row,label,'pick_select',by=by,mode=p.mode)
        row.prop(p,'axis',text='')
        _op(row,'穿过','pick_select',by='axis',axis=p.axis,mode=p.mode)
        for group in ((('isolate','只看它'),('hide','隐藏'),('show_all','全部显示')),(('lock','锁定'),('unlock','解锁'))):
            row=col.row(align=True)
            for action,label in group:
                _op(row,label,'pick_visibility',action=action)
    if _fold(col.row(),p,'measures'):
        row=col.row(align=True)
        row.prop(p,'dimension',text='')
        row.prop(p,'chain',text='')
        row.prop(p,'units',text='')
        row=col.row(align=True)
        row.prop(p,'terminator',text='')
        _gesture(row,'点尺寸','dimension')
        col.label(text='三点标角或弧，中间点为圆心' if p.dimension in ('angular','arc-length') else
                  '点直径的两个端点，回车确认' if p.dimension in ('diameter','radius') else '依次点表面，回车确认')
        row=col.row(align=True)
        row.prop(p,'comment',text='')
        _gesture(row,'圈画','comment')
        row=col.row(align=True)
        row.prop(p,'show_notes')
        row.prop(p,'drawing',text='')
        if _fold(col.row(),p,'advanced'):
            row=col.row(align=True)
            row.prop(p,'center')
            row.prop(p,'count')
            row.prop(p,'text_position',text='')
            for keys in (('prefix','suffix'),('gap','overshoot')):
                row=col.row(align=True)
                for key in keys:
                    row.prop(p,key)
            col.prop(p,'override')
        if live.KEY in context.scene:
            doc,_=overlay._doc(context)
            for note in reversed(doc.annotations):
                if note.get('kind') not in ('dimension','comment'):
                    continue
                key=note['id']
                row=col.row(align=True)
                if note['kind']=='comment':
                    _op(row,note['text'][:10],'pick_restore',note=key)
                    _op(row,'改意见','pick_edit',note=key,text=p.comment)
                else:
                    row.label(text=notes.MODES[note['mode']])
                    _op(row,'套用','pick_edit',note=key,**_notation(p))
                _op(row,'移除','pick_remove',note=key)


def register():
    bpy.utils.register_class(QX_PickSettings)
    bpy.utils.register_class(QX_OT_point_to)
    bpy.types.Scene.qx_pick=PointerProperty(type=QX_PickSettings)


def unregister():
    del bpy.types.Scene.qx_pick
    bpy.utils.unregister_class(QX_OT_point_to)
    bpy.utils.unregister_class(QX_PickSettings)
