"""本地“改车”侧栏。只注册在本次启动的独立 Blender，不写配置或安装扩展。"""
import sys
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bpy
from bpy.props import IntProperty,EnumProperty,FloatProperty,StringProperty,BoolProperty
from mathutils import Vector
from stage3_car import identity,edit,studio
from stage4_car import glazing,delivery
from stage4_car.paths import *

TAB='改车'
_opened=None


def own_file():
    session_guard(False)
    guard(bpy.data.filepath and bpy.context.scene.get('s3_project')==PROJECT and
          bpy.context.scene.get('s4_schema')==glazing.TEMPLATE,'请从第四阶段汽车入口打开一份车稿。')
    roots=EDITABLE+((DRAFT,) if bpy.app.background else
                    ((DRAFT/'独立实窗',) if '--enable-event-simulate' in sys.argv else ()))
    p=scoped(bpy.data.filepath,roots)
    guard(p.suffix.lower()=='.blend' and p.is_file(),'本地文件已移动。请把当前车稿另存进本项目的试改或续改目录。')
    return p


def disk_state():
    p=own_file()
    return p,sha(p)


@bpy.app.handlers.persistent
def remember(*args):
    global _opened
    if args and isinstance(args[0],str) and args[0] and bpy.data.filepath and Path(args[0]).absolute()!=Path(bpy.data.filepath).absolute():
        return
    try:_opened=disk_state()
    except (ValueError,OSError,KeyError,AttributeError):_opened=None


def save_checked(*,first=False):
    path,stamp=disk_state()
    guard(_opened==(path,stamp),'文件已在别处更新。保留当前画面，请另存一份再改。')
    snapshot=identity.snapshot(bpy.context.scene)
    if not first:
        backup=DRAFT/'保存前'/uuid.uuid4().hex/(path.stem+'.blend')
        write(backup,path.read_bytes())
        guard(sha(backup)==stamp,'核对期间车稿已变，未覆盖。')
    guard(disk_state()==_opened,'副本已另改，保留现状。')
    guard(bpy.ops.wm.save_mainfile(check_existing=False,compress=True)=={'FINISHED'},'保存未完成。')
    remember()
    guard(_opened and _opened[0]==path and snapshot==identity.snapshot(bpy.context.scene),'保存期间形体或路径变化。')
    return path


def fork(sc):
    """首次复制时只换工程代次。保留原部位 UID 和形体，避免另一独立试改用相同选择回写。"""
    p,stamp=disk_state()
    guard(p!=ART and stamp==sha(ART),'仅在刚复制的、未经改动的车稿上建立新代次。')
    before=identity.snapshot(sc)
    items=glazing.car(sc)
    old=before['lineage_id']
    new=uuid.uuid4().hex
    sc['s3_lineage']=new
    sc['s4_template_lineage']=old
    for o in items.values():o['s3_lineage']=new
    identity._write_registry(sc,{o['s3_uid']:[identity.key(o),o['s3_owner']] for o in items.values()},
                         {o['s3_uid']:o for o in items.values()})
    origin=json.loads(sc['_s3_origin'])
    origin['lineage_id']=new
    sc['_s3_origin']=edit.encode(origin)
    if 's4_delivery' in sc:del sc['s4_delivery']
    after=identity.snapshot(sc)
    guard(before['parts']==after['parts'] and after['lineage_id']==new,'复制后源件不一致。')
    guard(glazing.state(sc) and len(glazing.exclusions(sc))==42,'复制后的车窗状态异常。')
    save_checked(first=True)


def refuse(op,err):
    print('本次保留现场',str(err),flush=True)
    op.report({'ERROR'},str(err)[:360])
    return {'CANCELLED'}


def select(ctx,o):
    if o.hide_get() or o.hide_viewport:raise ValueError('部位已收起。先点恢复透窗，或在大纲视图恢复可见。')
    for q in ctx.selected_objects:q.select_set(False)
    o.select_set(True)
    ctx.view_layer.objects.active=o


def focus(ctx,view):
    data=glazing.car(ctx.scene)
    pos,target,_=studio.VIEWS[view]
    for area in ctx.screen.areas:
        if area.type!='VIEW_3D':continue
        rv=area.spaces.active.region_3d
        rv.view_rotation=(Vector(target)-Vector(pos)).to_track_quat('-Z','Y')
        rv.view_location=Vector(target)+data['shell.l'].matrix_world.translation
        rv.view_perspective='ORTHO' if view=='side' else 'PERSP'
        rv.view_distance=6.06
        r=next((r for r in area.regions if r.type=='WINDOW'),None)
        if r and r.width>10 and r.height>10:rv.view_distance*=max(1.,r.height/r.width*1.35)
        area.tag_redraw()


class S4CAR_OT_drag(bpy.types.Operator):
    bl_idname='s4car.drag'
    bl_label='上下拖车顶'
    bl_description='上下移动鼠标，左键确定，右键或 Esc 撤回。本步只动顶部五件，再接回窗柱和玻璃'
    bl_options={'UNDO','BLOCKING'}

    def invoke(self,ctx,event):
        try:
            own_file()
            select(ctx,glazing.car(ctx.scene)['roof.skin'])
            self.gesture=edit.RoofGesture(ctx.scene,'carB')
            self.start_y=event.mouse_y
            ctx.window_manager.modal_handler_add(self)
            ctx.window.cursor_modal_set('SCROLL_Y')
            ctx.workspace.status_text_set('上下拖顶　左键确定　右键或 Esc 取消')
            return {'RUNNING_MODAL'}
        except Exception as e:return refuse(self,e)

    def finish(self,ctx):
        ctx.window.cursor_modal_restore()
        ctx.workspace.status_text_set(None)
        if ctx.area:ctx.area.tag_redraw()

    def cancel(self,ctx):
        if hasattr(self,'gesture'):self.gesture.cancel()
        self.finish(ctx)

    def modal(self,ctx,event):
        try:
            if event.type in {'RIGHTMOUSE','ESC','WINDOW_DEACTIVATE'}:
                self.cancel(ctx)
                return {'CANCELLED'}
            if event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'} and event.value=='PRESS':
                own_file()
                self.gesture.commit()
                self.finish(ctx)
                return {'FINISHED'}
            if event.type=='MOUSEMOVE':
                cm=round((self.gesture.initial+(self.start_y-event.mouse_y)/10)*2)/2
                cm=max(0.,min(ctx.scene['s3_max_cm'],cm))
                self.gesture.preview(cm)
                ctx.workspace.status_text_set(f'顶后沿下压 {cm:g} 厘米　左键确定后接回玻璃')
                ctx.area.tag_redraw()
            return {'RUNNING_MODAL'}
        except Exception as e:
            self.cancel(ctx)
            return refuse(self,e)


class S4CAR_OT_change(bpy.types.Operator):
    bl_idname='s4car.change'
    bl_label='改当前副本'
    bl_options={'UNDO'}
    action:StringProperty()

    def execute(self,ctx):
        try:
            own_file()
            sc=ctx.scene
            items=glazing.car(sc)
            a=self.action
            if a in {'open','close'}:glazing.switch(sc,a=='close')
            elif a=='lower':edit.lower(sc,'carB',sc.s4car_cm)
            elif a=='zero':edit.lower(sc,'carB',0.)
            elif a=='join':edit.join(sc,'carB')
            elif a=='undo':edit.undo_join(sc,'carB')
            elif a=='lock':
                o=ctx.active_object
                guard(o and o in items.values(),'先点选要保护的部件。')
                edit.protect(sc,'carB','part',not o['s3_protected'],o)
            elif a=='paint-lock':edit.protect(sc,'carB','paint',not edit.protect_state(sc,'carB'))
            elif a=='text':
                o=ctx.active_object
                guard(o and o in items.values() and o.get('s3_motion') in ('roof','post'),
                      '先选车顶或窗柱，再输入压低或接回指令。')
                edit.command(sc,identity.reference(sc,o),sc.s4car_text)
            else:raise ValueError('没有此项改动。')
            return {'FINISHED'}
        except Exception as e:return refuse(self,e)


class S4CAR_OT_file(bpy.types.Operator):
    bl_idname='s4car.file'
    bl_label='查看或保存当前副本'
    action:StringProperty()

    def execute(self,ctx):
        try:
            own_file()
            sc=ctx.scene
            a=self.action
            if a in ('front','rear','side'):focus(ctx,a)
            elif a=='roof':select(ctx,glazing.car(sc)['roof.skin'])
            elif a=='copy':
                guard(ctx.active_object is not None,'先选中一块。')
                ctx.window_manager.clipboard=edit.encode(identity.reference(sc,ctx.active_object))
                self.report({'INFO'},'已复制当前部位。')
            elif a=='locate':
                ref=json.loads(ctx.window_manager.clipboard)
                guard(ref.get('liveMatch',True) is True,'该视图来自对照版本，请在活稿重新选择。')
                select(ctx,identity.resolve(sc,ref,for_write=False))
            elif a=='save':
                p=save_checked()
                self.report({'INFO'},'已保存到 '+str(p))
            elif a=='build':
                target=DRAFT/'面板实测' if DRAFT in own_file().parents else OUTPUT
                ctx.window.cursor_set('WAIT') if ctx.window else None
                try:
                    base,info=delivery.create(sc,sc.s4car_lod,optimize=sc.s4car_reduce,roof=sc.s4car_roof,
                                              budget=sc.s4car_budget,output=target)
                finally:
                    if ctx.window:ctx.window.cursor_set('DEFAULT')
                n=info['counts']
                self.report({'INFO'},f"本地回读 {n['decorations']} 件 / {n['hosts']} 组。请保存当前副本以记录关联。")
            elif a in ('where','view'):
                current=delivery.get_delivery(sc)
                guard(current,'先生成本次改动的本地对照。')
                folder,_=current
                if a=='where':ctx.window_manager.clipboard=str(folder)
                else:
                    page=scoped(folder/'同角度对照.html',(folder,))
                    bpy.ops.wm.url_open(url=page.as_uri())
            else:raise ValueError('未识别的操作。')
            return {'FINISHED'}
        except Exception as e:return refuse(self,e)


def button(row,label,action,*,file=False,icon='NONE'):
    op=row.operator('s4car.file' if file else 's4car.change',text=label,icon=icon)
    op.action=action
    return op


class RootPanel:
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category=TAB

    @classmethod
    def poll(cls,ctx):
        return ctx.scene.get('s3_project')==PROJECT and ctx.scene.get('s4_schema')==glazing.TEMPLATE


class S4CAR_PT_editor(RootPanel,bpy.types.Panel):
    bl_idname='S4CAR_PT_editor'
    bl_label='青瓷白顶 · 车稿副本'
    bl_order=0

    def draw(self,ctx):
        la=self.layout
        sc=ctx.scene
        try:
            items=glazing.car(sc)
            h=edit.height(items['roof.skin'])
            changed=any(abs(edit.height(o)-h)>.0001 for o in edit.motion(items,'post'))
        except ValueError as exc:
            la.label(text=str(exc)[:55],icon='ERROR')
            return
        row=la.row(align=True)
        for t,k in (('前斜','front'),('正侧','side'),('后斜','rear')):button(row,t,k,file=True)
        closed=sc['s4_closed']
        la.label(text='烟蓝实窗 · 座舱已收起' if closed else '透窗 · 座舱已恢复')
        button(la,'恢复透窗和座舱' if closed else '升窗遮光，收起座舱','open' if closed else 'close',icon='HIDE_OFF')
        box=la.box()
        box.label(text=f'后沿压低 {h:g} 厘米'+('　待接柱' if changed else '　已对齐'))
        row=box.row(align=True)
        button(row,'选车顶','roof',file=True)
        row.operator('s4car.drag',text='拖动后沿',icon='ORIENTATION_VIEW')
        row=box.row(align=True)
        row.prop(sc,'s4car_cm',text='厘米')
        button(row,'应用','lower')
        button(row,'原高','zero')
        button(box,'接回窗柱和玻璃','join',icon='LINKED')
        if sc.get('_s3_join_undo_carB'):button(box,'只撤销上次接柱','undo',icon='LOOP_BACK')
        o=ctx.active_object
        if o and o.get('s3_uid'):
            la.label(text=o.get('s3_label',o.name))
            row=la.row(align=True)
            button(row,'解锁此件' if o.get('s3_protected') else '保护此件','lock',icon='LOCKED' if o.get('s3_protected') else 'UNLOCKED')
            button(row,'复制部位','copy',file=True)
        button(la,'按剪贴板定位','locate',file=True)
        button(la,'保存当前副本','save',file=True,icon='FILE_TICK')


class S4CAR_PT_output(RootPanel,bpy.types.Panel):
    bl_idname='S4CAR_PT_output'
    bl_label='本地千星候选'
    bl_order=1
    def draw(self,ctx):
        sc=ctx.scene
        la=self.layout
        la.prop(sc,'s4car_lod',text='档位')
        la.prop(sc,'s4car_reduce',text='轮拱、翼门和前盖精简')
        la.prop(sc,'s4car_roof',text='只把顶面换成精细做法')
        la.prop(sc,'s4car_budget',text='装饰上限')
        if not sc.s4car_budget:la.label(text='0 表示不限件数。')
        button(la,'生成并核对本地包','build',file=True,icon='CHECKMARK')
        if sc.get('s4_delivery'):
            try:
                n=json.loads(sc['s4_delivery'])['counts']
                la.label(text=f"上次生成 {n['decorations']} 件，{n['hosts']} 组")
                row=la.row(align=True)
                button(row,'打开对照','view',file=True)
                button(row,'复制路径','where',file=True)
            except (ValueError,TypeError,KeyError):la.label(text='上次登记异常，请另生成。')
        la.label(text='只生成本地文件，不写入游戏。')


class S4CAR_PT_direct(RootPanel,bpy.types.Panel):
    bl_idname='S4CAR_PT_direct'
    bl_label='选中顶部后用中文改'
    bl_options={'DEFAULT_CLOSED'}
    bl_order=2
    def draw(self,ctx):
        la=self.layout
        sc=ctx.scene
        la.prop(sc,'s4car_text',text='')
        button(la,'按当前选件修改','text')
        la.label(text='可填“压低8厘米”或“只接窗柱”。')
        button(la,'解除车漆保护' if edit.protect_state(sc,'carB') else '保护车漆','paint-lock')


def activate():
    if not bpy.context.screen or bpy.context.scene.get('s3_project')!=PROJECT:return
    for a in bpy.context.screen.areas:
        if a.type!='VIEW_3D':continue
        space=a.spaces.active
        space.show_region_ui=True
        region=next((r for r in a.regions if r.type=='UI'),None)
        if region and region.width>1:
            try:
                with bpy.context.temp_override(area=a,region=region):region.active_panel_category=TAB
            except (TypeError,RuntimeError,AttributeError):print('按 N 后点右侧的“改车”。')
            a.tag_redraw()


def start(initial=False):
    session_guard(False)
    own_file()
    glazing.car(bpy.context.scene)
    pref=bpy.context.preferences
    pref.filepaths.file_preview_type='NONE';pref.filepaths.save_version=0
    pref.use_preferences_save=False;pref.view.show_splash=False
    pref.system.use_region_overlap=False;pref.view.language='zh_HANS'
    pref.view.use_translate_new_dataname=False
    for c in (S4CAR_OT_drag,S4CAR_OT_change,S4CAR_OT_file,S4CAR_PT_editor,S4CAR_PT_output,S4CAR_PT_direct):
        bpy.utils.register_class(c)
    t=bpy.types.Scene
    t.s4car_text=StringProperty(name='局部指令',default='压低8厘米',maxlen=90)
    t.s4car_cm=FloatProperty(name='后沿离原高',default=8.,min=0,max=float(bpy.context.scene['s3_max_cm']),precision=1)
    t.s4car_lod=EnumProperty(name='原档位',items=[('balanced','均衡','保留较细的外形'),
             ('light','省件','使用简化的控制面和轮辋')],default='balanced')
    t.s4car_reduce=BoolProperty(name='外壳额外精简',default=True)
    t.s4car_roof=BoolProperty(name='换回细顶',default=False)
    t.s4car_budget=IntProperty(name='件数上限',default=0,min=0)
    bpy.app.handlers.load_post.append(remember);bpy.app.handlers.save_post.append(remember)
    remember()
    if initial:fork(bpy.context.scene)
    if not bpy.app.background:
        bpy.app.timers.register(activate,first_interval=.5)
        bpy.app.timers.register(lambda:activate(),first_interval=1.3)
    print('第四阶段改车侧栏就绪',bpy.data.filepath,flush=True)

if __name__=='__main__':start('--initial' in sys.argv[sys.argv.index('--')+1:] if '--' in sys.argv else False)
