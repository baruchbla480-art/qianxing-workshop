"""只在由启动入口打开的本地 Blender 进程注册，无需安装或开启脚本自动执行。"""
import hashlib
import os
import sys
import json
import traceback
from pathlib import Path

import bpy
from bpy.props import StringProperty, EnumProperty, IntProperty
from mathutils import Vector

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage3_car import edit,identity,studio

TAB='改车'
COLORS=(('157978','青瓷'),('AA3928','琥珀红'),('294767','靛蓝'),('83837D','岩灰'))
_opened=None


def disk_state():
    """按钮只保存此进程实际加载的本项目车稿，校对期间不改文件。"""
    if not bpy.data.filepath or bpy.context.scene.get('s3_project')!='tideline-car':
        raise edit.EditError('请先把车稿另存到本项目的汽车目录。')
    file=Path(bpy.data.filepath).absolute()
    root=Path(__file__).resolve().parents[2]
    roots=(root/'样板'/'第三阶段'/'汽车',root/'草稿'/'第三阶段'/'Codex')
    if (file.resolve()!=file or file.suffix.lower()!='.blend' or not any(p in file.parents for p in roots)):
        raise edit.EditError('请先把车稿另存到本项目的汽车目录。')
    if not file.is_file():
        raise edit.EditError('原文件已移动，请将当前画面另存为新车稿。')
    with file.open('rb') as fp:stamp=hashlib.file_digest(fp,'sha256').hexdigest()
    return file,stamp


@bpy.app.handlers.persistent
def remember_disk(*args):
    global _opened
    if args and isinstance(args[0],str) and args[0] and bpy.data.filepath:
        # “保存副本”不会切换当前文件，不能顺便接受原路径上的外部修改。
        if Path(args[0]).absolute()!=Path(bpy.data.filepath).absolute():return
    try:_opened=disk_state()
    except (OSError,ValueError,AttributeError):_opened=None


def save_checked():
    if disk_state()!=_opened:
        raise edit.EditError('磁盘上的文件已另改，未覆盖。请用「文件 → 另存为」保留当前车稿。')
    if bpy.ops.wm.save_mainfile(check_existing=False)!={'FINISHED'}:
        raise edit.EditError('Blender 未完成保存。')
    remember_disk()


def select(ctx,o):
    if o.hide_get() or o.hide_viewport:
        raise edit.EditError('零件已隐藏。请先恢复可见。')
    for obj in ctx.selected_objects:obj.select_set(False)
    o.select_set(True)
    ctx.view_layer.objects.active=o


def focus(ctx,view='front',inst=None):
    sc=ctx.scene
    inst=inst or edit.current(ctx)
    data=edit.read(sc,inst)
    pos,target,lens=studio.VIEWS[view]
    for a in ctx.screen.areas:
        if a.type!='VIEW_3D':continue
        space=a.spaces.active
        v=space.region_3d
        v.view_rotation=(Vector(target)-Vector(pos)).to_track_quat('-Z','Y')
        v.view_location=Vector(target)+data['shell.l'].matrix_world.translation
        v.view_perspective='ORTHO' if view=='side' else 'PERSP'
        v.view_distance=6.06 if view in ('side','front','rear') else 3.68
        win=next((r for r in a.regions if r.type=='WINDOW'),None)
        if win and win.width>10 and win.height>10:
            v.view_distance*=max(1.,win.height/win.width*1.35)
        a.tag_redraw()


def refuse(op,err):
    if not isinstance(err,ValueError):
        traceback.print_exc()
    op.report({'ERROR'},str(err)[:340])
    return {'CANCELLED'}


class S3_OT_gesture(bpy.types.Operator):
    bl_idname='stagecar.drag'
    bl_label='拖低后沿'
    bl_description='移鼠标上下调整，左键确定，右键或 Esc 取消。只改变顶板及其两条包边和密封圈'
    bl_options={'REGISTER','UNDO','BLOCKING'}

    def invoke(self,ctx,ev):
        try:
            inst=edit.current(ctx)
            select(ctx,edit.read(ctx.scene,inst)['roof.skin'])
            self.g=edit.RoofGesture(ctx.scene,inst)
            self.y=ev.mouse_y
            self.val=self.g.initial
            self.cap=ctx.scene['s3_max_cm']
            ctx.window_manager.modal_handler_add(self)
            ctx.window.cursor_modal_set('SCROLL_Y')
            ctx.workspace.status_text_set('上下移动鼠标改变高度     左键确认     右键或 Esc 取消')
            return {'RUNNING_MODAL'}
        except Exception as err:return refuse(self,err)

    def finish(self,ctx):
        ctx.workspace.status_text_set(None)
        ctx.window.cursor_modal_restore()
        if ctx.area:ctx.area.tag_redraw()

    def modal(self,ctx,ev):
        try:
            if ev.type in ('RIGHTMOUSE','ESC','WINDOW_DEACTIVATE'):
                self.g.cancel()
                self.finish(ctx)
                return {'CANCELLED'}
            if ev.type in ('LEFTMOUSE','RET','NUMPAD_ENTER') and ev.value=='PRESS':
                self.g.commit()
                self.finish(ctx)
                return {'FINISHED'}
            if ev.type=='MOUSEMOVE':
                v=min(self.cap,max(0,round((self.val+(self.y-ev.mouse_y)/10)*2)/2))
                self.g.preview(v)
                ctx.workspace.status_text_set(f'车顶后沿压低 {v:g} 厘米      左键确认     右键或 Esc 取消')
                ctx.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as err:
            self.g.cancel()
            self.finish(ctx)
            return refuse(self,err)

    def cancel(self,ctx):
        if hasattr(self,'g'):self.g.cancel()
        self.finish(ctx)


class S3_OT_action(bpy.types.Operator):
    bl_idname='stagecar.local'
    bl_label='局部调整'
    bl_options={'UNDO'}
    action:StringProperty()
    value:StringProperty(default='')

    def execute(self,ctx):
        try:
            sc=ctx.scene
            inst=edit.current(ctx)
            data=edit.read(sc,inst)
            a=self.action
            obj=ctx.active_object
            d=None
            if a=='lower':
                select(ctx,data['roof.skin'])
                d=edit.lower(sc,inst,float(self.value))
            elif a=='join':d=edit.join(sc,inst)
            elif a=='undo_join':d=edit.undo_join(sc,inst)
            elif a=='text':
                if not obj or not obj.get('s3_part'):raise edit.EditError('请先点车上的一个零件。')
                ref=identity.reference(sc,obj)
                d=edit.command(sc,ref,sc.stagecar_instruction)
            elif a=='copy':
                names={o.get('s3_instance') for o in sc.objects}
                new=next('copy'+str(j) for j in range(1,1000) if 'copy'+str(j) not in names)
                new_y=max(o.matrix_world.translation.y for o in sc.objects if o.get('s3_part')=='roof.skin')+2.55
                dy=new_y-data['roof.skin'].matrix_world.translation.y
                dst=edit.duplicate(sc,inst,new,offset=(0.,dy,0.))
                select(ctx,dst['roof.skin'])
                focus(ctx,'front',new)
                self.report({'INFO'},'副本已独立。可在侧栏切回原车。')
            elif a in ('track','hatch'): d=edit.move(sc,inst,a,float(self.value))
            elif a=='paint':d=edit.paint(sc,inst,self.value)
            elif a=='protect_part':
                if not obj or obj.get('s3_instance')!=inst:raise edit.EditError('请先选零件。')
                edit.protect(sc,inst,'part',not obj['s3_protected'],obj)
            elif a=='protect_hatch':edit.protect(sc,inst,'hatch',not data['hatch.skin']['s3_protected'])
            elif a=='protect_paint':edit.protect(sc,inst,'paint',not edit.protect_state(sc,inst))
            else:raise edit.EditError('没有匹配的调整。')
            if d is not None:self.report({'INFO'},f"只改了 {len(d['changed'])} 件，另 {len(d['unchanged'])} 件保持原样。")
            return {'FINISHED'}
        except Exception as err:return refuse(self,err)


class S3_OT_view(bpy.types.Operator):
    bl_idname='stagecar.view'
    bl_label='查看与定位'
    action:StringProperty()
    value:StringProperty(default='')
    def execute(self,ctx):
        try:
            sc=ctx.scene
            inst=edit.current(ctx)
            if self.action=='focus':focus(ctx,self.value)
            elif self.action=='select':
                select(ctx,edit.read(sc,inst)[self.value])
            elif self.action=='switch':
                select(ctx,edit.read(sc,self.value)['roof.skin'])
                sc['s3_active']=self.value
                focus(ctx,'front',self.value)
            elif self.action=='ref':
                if not ctx.active_object:raise edit.EditError('请先点选零件。')
                ref=identity.reference(sc,ctx.active_object)
                ctx.window_manager.clipboard=edit.encode(ref)
                self.report({'INFO'},'已复制这件零件的定位信息，可贴给 AI。')
            elif self.action=='overlay':
                ctx.space_data.overlay.show_overlays=not ctx.space_data.overlay.show_overlays
            elif self.action=='save':
                save_checked()
                self.report({'INFO'},'已保存到当前工程。')
            elif self.action=='request':
                from stage3_car.export import export_new
                path,summary=export_new(sc,inst,sc.stagecar_lod,sc.stagecar_budget or None)
                self.report({'INFO'},'已从当前画面生成本地请求，未进游戏。'+str(path))
            elif self.action=='convert':
                from stage3_car.delivery import convert_live
                ctx.window.cursor_set('WAIT')
                try:
                    path,counts=convert_live(sc,inst,sc.stagecar_lod,sc.stagecar_budget or None)
                finally:
                    ctx.window.cursor_set('DEFAULT')
                self.report({'INFO'},f"文件已回读，共 {counts['pieces']} 件。保存车稿可保留对应表。"+str(path))
            elif self.action=='compare':
                from stage3_car.live_compare import publish
                ctx.window.cursor_set('WAIT')
                try:
                    path=publish(sc,inst)
                finally:
                    ctx.window.cursor_set('DEFAULT')
                if not bpy.app.background:
                    try:os.startfile(str(path))
                    except OSError:
                        self.report({'WARNING'},'请双击本地对照网页。'+str(path))
                        return {'FINISHED'}
                self.report({'INFO'},'已生成可转动的同角度对照。'+str(path))
            elif self.action=='where':
                from stage3_car.delivery import current,ROOT
                item=current(sc,inst)
                if not item:raise edit.EditError('请先从当前车稿生成候选。')
                ctx.window_manager.clipboard=str(ROOT/item['package'])
                self.report({'INFO'},'已复制当前离线结果文件夹的完整路径。')
            else:raise edit.EditError('不支持此操作。')
            return {'FINISHED'}
        except Exception as err:return refuse(self,err)


def button(layout,text,action,value='',view=False,icon='NONE'):
    op=layout.operator('stagecar.view' if view else 'stagecar.local',text=text,icon=icon)
    op.action=action
    op.value=str(value)
    return op


class BasePanel:
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category=TAB
    @classmethod
    def poll(cls,ctx):
        return bool(ctx.scene and ctx.scene.get('s3_project')=='tideline-car')


class STAGECAR_PT_main(BasePanel,bpy.types.Panel):
    bl_label='车身试作'
    bl_idname='STAGECAR_PT_main'
    bl_order=0
    def draw(self,ctx):
        sc=ctx.scene
        la=self.layout
        la.use_property_split=False
        la.label(text=sc['s3_design'],icon='AUTO')
        inst=edit.current(ctx)
        try:
            data=edit.read(sc,inst)
            roof=edit.height(data['roof.skin'])
            other=edit.height(data['post.C.l'])
        except Exception as e:
            la.label(text='连接待核对，已暂停改动',icon='ERROR')
            la.label(text=str(e)[:25])
            return
        names=sorted({o['s3_instance'] for o in sc.objects if o.get('s3_part')=='roof.skin'})
        if len(names)>1:
            row=la.row(align=True)
            for name in names:button(row,'原车' if name.startswith('car') else '副本 '+name[4:],'switch',name,True)
        la.label(text='按住鼠标中键转动，滚轮缩放')
        row=la.row(align=True)
        for v,t in [('front','前斜'),('side','正侧'),('rear','后斜'),('roof','近看')]:button(row,t,'focus',v,True)
        box=la.box()
        row=box.row(align=True)
        row.label(text=f'后沿压低  {roof:g} / {sc["s3_max_cm"]} 厘米')
        row=box.row()
        row.scale_y=1.42
        row.operator('stagecar.drag',text='①  拖低后沿',icon='MOUSE_MOVE')
        box.label(text='上下移鼠标，点左键确认')
        row=box.row(align=True)
        for cm in (0,4,8,sc['s3_max_cm']):
            button(row,'原高' if not cm else f'{cm} cm','lower',cm)
        row=box.row()
        row.scale_y=1.24
        button(row,'②  接好窗柱','join',icon='CON_TRACKTO')
        if abs(roof-other)>.002:
            box.label(text='风挡和窗柱待接回',icon='INFO')
        else:box.label(text='窗柱与车顶同一高度档',icon='CHECKMARK')
        row=box.row()
        row.enabled=bool(sc.get('_s3_join_undo_'+inst))
        button(row,'只撤销接柱','undo_join',icon='LOOP_BACK')
        button(la,'保存当前车稿','save',view=True,icon='FILE_TICK')
        obj=ctx.active_object
        if obj and obj.get('s3_part'):
            la.label(text='选中  '+obj.get('s3_label',obj.name),icon='RESTRICT_SELECT_OFF')
            row=la.row(align=True)
            button(row,'选车顶','select','roof.skin',True)
            button(row,'复制定位','ref',view=True)
            button(row,'解锁' if obj['s3_protected'] else '保护','protect_part')
        else:button(la,'选中车顶','select','roof.skin',True)
        la.prop(sc,'stagecar_instruction',text='')
        button(la,'按这句话改选中处','text',icon='CHECKMARK')


class STAGECAR_PT_more(BasePanel,bpy.types.Panel):
    bl_label='车漆、尾门和轮距'
    bl_idname='STAGECAR_PT_more'
    bl_options={'DEFAULT_CLOSED'}
    bl_order=1
    def draw(self,ctx):
        sc=ctx.scene;inst=edit.current(ctx)
        la=self.layout
        try:data=edit.read(sc,inst)
        except ValueError:return
        for block in (COLORS[:2],COLORS[2:]):
            row=la.row(align=True)
            for color,name in block:button(row,name,'paint',color)
        button(la,'解锁车漆' if edit.protect_state(sc,inst) else '保护车漆','protect_paint',icon='LOCKED' if edit.protect_state(sc,inst) else 'UNLOCKED')
        la.label(text=f"尾门宽度  {sc.get('_s3_hatch_'+inst,0.):+g} 厘米")
        row=la.row(align=True)
        for cm in (-4,0,4):button(row,f'{cm:+} cm' if cm else '原宽','hatch',cm)
        button(la,'解锁尾门' if data['hatch.skin']['s3_protected'] else '保护尾门','protect_hatch')
        la.label(text=f"总轮距  {sc.get('_s3_track_'+inst,0.):+g} 厘米")
        row=la.row(align=True)
        for cm in (-2,0,4,6):button(row,f'{cm:+} cm' if cm else '还原','track',cm)


class STAGECAR_PT_copy(BasePanel,bpy.types.Panel):
    bl_label='独立副本与千星'
    bl_idname='STAGECAR_PT_copy'
    bl_options={'DEFAULT_CLOSED'}
    bl_order=2
    def draw(self,ctx):
        la=self.layout
        button(la,'复制整车，单改副本','copy',icon='DUPLICATE')
        button(la,'切换网格和选择描边','overlay',view=True,icon='OVERLAY')
        la.prop(sc,'stagecar_lod',text='转换精度')
        la.prop(sc,'stagecar_budget',text='件数上限')
        if not sc.stagecar_budget:la.label(text='填 0 不限件数，超出时保留上一份。')
        button(la,'生成并核对千星候选','convert',view=True,icon='CHECKMARK')
        button(la,'打开这份候选的旋转对照','compare',view=True,icon='IMAGE_DATA')
        button(la,'复制对应的结果目录','where',view=True,icon='COPYDOWN')
        button(la,'从当前车稿生成转换请求','request',view=True,icon='EXPORT')
        la.label(text='只生成本地文件，不写入游戏。')


CLASSES=(S3_OT_gesture,S3_OT_action,S3_OT_view,STAGECAR_PT_main,STAGECAR_PT_more,STAGECAR_PT_copy)
def register():
    for c in CLASSES:bpy.utils.register_class(c)
    bpy.types.Scene.stagecar_instruction=StringProperty(name='中文提改',default='压低8厘米',maxlen=140)
    bpy.types.Scene.stagecar_lod=EnumProperty(name='转换精度',items=[
        ('balanced','均衡','保留车身转折和细部，按现有车稿生成'),
        ('light','省件','简化弧面、轮缘和窄边，锁定形体仍按实物导出'),
        ('roof','车顶加细','只加细白顶、边线和密封条')],default='balanced')
    bpy.types.Scene.stagecar_budget=IntProperty(name='件数上限',default=0,min=0,
        description='只计装饰件，0 表示不设上限。超限会说明原因，不会代你删件')
    bpy.app.handlers.load_post.append(remember_disk)
    bpy.app.handlers.save_post.append(remember_disk)
    remember_disk()


def activate_panel():
    if bpy.context.scene.get('s3_project')!='tideline-car':return
    for area in bpy.context.screen.areas:
        if area.type!='VIEW_3D':continue
        area.spaces.active.show_region_ui=True
        region=next((r for r in area.regions if r.type=='UI'),None)
        if region and region.width>1:
            try:
                with bpy.context.temp_override(area=area,region=region):region.active_panel_category=TAB
                area.tag_redraw()
            except (TypeError,RuntimeError,AttributeError) as e:print('侧栏需手动点「改车」',e)
    return None


def start():
    if '--factory-startup' not in sys.argv or '--disable-autoexec' not in sys.argv:
        raise RuntimeError('只在工厂配置的新进程内注册')
    sc=bpy.context.scene
    if sc.get('s3_project')!='tideline-car':
        raise RuntimeError('文件不是第三阶段登记的车稿。')
    bpy.context.preferences.filepaths.file_preview_type='NONE'
    bpy.context.preferences.filepaths.save_version=2
    bpy.context.preferences.use_preferences_save=False
    bpy.context.preferences.view.show_splash=False
    bpy.context.preferences.system.use_region_overlap=False
    bpy.context.preferences.view.language='zh_HANS'
    bpy.context.preferences.view.use_translate_new_dataname=False
    register()
    if not bpy.app.background:
        for area in bpy.context.screen.areas:
            if area.type=='VIEW_3D':
                s=area.spaces.active
                s.shading.show_object_outline=False
                s.shading.background_color=(.21,.239,.249)
        bpy.app.timers.register(activate_panel,first_interval=.45)
        bpy.app.timers.register(lambda:activate_panel(),first_interval=1.4)

if __name__=='__main__':start()
