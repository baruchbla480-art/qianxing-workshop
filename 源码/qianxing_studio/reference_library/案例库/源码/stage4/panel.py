"""新启动的 Blender 窗口中的小店操作。不会注册到日常偏好或接管其他窗口。"""
import sys,os,json,time
from pathlib import Path
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bpy
import numpy as np
from mathutils import Matrix,Vector
from bpy.props import StringProperty,FloatProperty,IntProperty,EnumProperty,BoolProperty
from stage4 import studio,live,edit,session
from stage4.house import MIN_WIDTH,max_width
from stage4.kit import world
from stage4.safe import check_path,digest,write_new,DRAFT

TAB='改店'
preview=None
start_time=time.perf_counter()


def give(op,exc):
    print('保留现场',str(exc),flush=True)
    op.report({'WARNING'},str(exc)[:260])
    return {'CANCELLED'}


def choose(ob):
    if not ob or ob.hide_get() or not ob.visible_get():raise ValueError('所指物件已隐藏。保留当前显隐')
    for o in bpy.context.selected_objects:o.select_set(False)
    ob.select_set(True)
    bpy.context.view_layer.objects.active=ob


def active(ctx):
    o=ctx.active_object
    if not o or not o.select_get() or not o.get('s4_id'):raise ValueError('请先点选一件店内物体')
    return o


def update(sc):
    st=live.state(sc)
    sc.s4_door=st['p']['door']
    sc.s4_awning=st['p']['awning']
    sc.s4_shore=st['p']['shore_shift']


def notify_report(op,ctx,r):
    global preview
    if r.get('applied'):
        preview=None
        update(ctx.scene)
        session.status=f"{r['title']} · 联动 {len(r['changed'])} 件"
        op.report({'INFO'},session.status+f"，其余 {r['untouched']} 件未动")
    else:op.report({'INFO'},'与当前稿相同，已保留')
    session.redraw()


def screen_ref(ctx):
    ob=active(ctx)
    ref=live.reference(ctx.scene,ob['s4_id'])
    rv=ctx.space_data.region_3d
    ref.update(target=list(rv.view_location),view=list(rv.view_rotation),distance=rv.view_distance,
               projection=rv.view_perspective,camera=ctx.scene.get('s4_view'),cut=bool(live.state(ctx.scene)['roof_hidden']),
               world_center=list(ob.matrix_world.translation))
    return ref


def match(ctx,kind):
    ob=active(ctx) if kind!='invert' else None
    obs=live.objects(ctx.scene)
    hit=[]
    def rgba(o):
        return tuple(round(v,5) for v in o.active_material.diffuse_color) if o.active_material else None
    for o in obs.values():
        if o.hide_select or not o.visible_get():continue
        on=(not o.select_get() if kind=='invert' else ob.get('s4_group')==o.get('s4_group') if kind=='group'
            else rgba(ob)==rgba(o) if kind=='color' else ob['s4_shape']==o['s4_shape'] and ob.get('s4_asset')==o.get('s4_asset'))
        o.select_set(on)
        if on:hit.append(o)
    if kind=='invert':ctx.view_layer.objects.active=hit[0] if hit else None
    return len(hit)


class S4SHOP_OT_drag(bpy.types.Operator):
    bl_idname='s4shop.drag'
    bl_label='左右滑动改门宽'
    bl_description='点一下再左右移动。鼠标左键确认，右键或 Esc 取消'
    bl_options={'REGISTER','UNDO'}

    def invoke(self,ctx,event):
        try:
            session.own()
            if session.busy or ctx.mode!='OBJECT':raise ValueError('请先回到物体模式')
            sc=ctx.scene
            st=live.state(sc)
            orig=st['p']['door']
            self.source=orig
            self.high=max_width(st['p']['code'])
            value=self.high if abs(orig-self.high)>.1 else MIN_WIDTH
            pl=edit.prepare(sc,{'door':value},slide=True)
            self.low,self.high=pl['report']['door_limits']
            self.reason='    手摆件限位' if pl['report'].get('door_obstacles') else ''
            self.expected=pl['snap']['version']
            self.rows=[]
            self.end=orig
            self.drag_x=event.mouse_x
            for k in pl['report']['changed']:
                if pl['report']['changed'][k]!=['m']:raise ValueError('拖动只接受门墙的局部位移或尺寸变化')
                ob=pl['obs'][k]
                m=world(pl['old'][k])
                diff=(world(pl['new'][k])-m)/(value-orig)
                self.rows.append((ob,ob.location.copy(),ob.scale.copy(),m,diff))
            if not self.rows:raise ValueError('当前门框无可拖动的部位')
            self.selection=ctx.active_object
            if not self.selection or self.selection.get('s4_owner')!='front.gate':
                choose(pl['obs']['gate.jamb.L'])
            self.reference=live.reference(sc,ctx.active_object['s4_id'],pl['snap'])
            self.last=0.;self.events=[];session.busy=True
            ctx.window_manager.modal_handler_add(self)
            self.paint(ctx,orig)
            return {'RUNNING_MODAL'}
        except Exception as e:
            session.busy=False
            return give(self,e)

    def paint(self,ctx,value):
        self.end=value
        for ob,_,_,m,dm in self.rows:
            nxt=m+(value-self.source)*dm
            ob.location=nxt[:3,3]
            # 门墙各轴始终正交。带纹饰的斜件只平移，保留本来的转角。
            if np.any(dm[:3,:3]):ob.scale=np.linalg.norm(nxt[:3,:3],axis=0)
        ctx.area.header_text_set(f'门洞净宽 {value:.2f} 米    可拖 {self.low:.2f} 至 {self.high:.2f} 米{self.reason}    左键确认 · 右键取消')
        ctx.area.tag_redraw()

    def restore(self,ctx):
        for ob,loc,scale,_,_ in self.rows:ob.location=loc;ob.scale=scale
        ctx.area.header_text_set(None)
        ctx.view_layer.update()
        session.busy=False

    def modal(self,ctx,event):
        try:
            if event.type=='MOUSEMOVE':
                v=min(self.high,max(self.low,round(self.source+(event.mouse_x-self.drag_x)*.01,2)))
                if self.end!=v:self.paint(ctx,v)
                return {'RUNNING_MODAL'}
            if event.type in {'ESC','RIGHTMOUSE','WINDOW_DEACTIVATE'}:
                self.restore(ctx)
                return {'CANCELLED'}
            if event.type in {'LEFTMOUSE','RET','NUMPAD_ENTER'} and event.value=='PRESS':
                self.restore(ctx)
                session.own()
                rep=edit.execute(ctx.scene,{'door':self.end},expected=self.expected,ref=self.reference)
                notify_report(self,ctx,rep)
                return {'FINISHED'}
            return {'RUNNING_MODAL'}
        except Exception as e:
            if session.busy:self.restore(ctx)
            return give(self,e)


class S4SHOP_OT_action(bpy.types.Operator):
    bl_idname='s4shop.action'
    bl_label='局部修改'
    bl_options={'REGISTER','UNDO'}
    action:StringProperty()

    def execute(self,ctx):
        global preview
        try:
            session.own()
            if ctx.mode!='OBJECT':raise ValueError('请先回到物体模式')
            sc=ctx.scene;st=live.state(sc);p=st['p'];a=self.action
            if a=='adopt':
                key=edit.adopt(sc,ctx.active_object)
                preview=None
                self.report({'INFO'},'登记为独立手工件并保护。'+key)
            elif a=='roof':edit.cut_roof(sc)
            elif a.startswith('lock.'):
                ob=active(ctx)
                if live.objects(sc,st).get(ob['s4_id'])!=ob:raise ValueError('物件身份已变')
                fields=set(filter(None,ob.get('s4_lock','').split(',')))
                key=a.split('.')[1]
                if key not in ('color','position','shape','all'):raise ValueError('未知锁定范围')
                fields.symmetric_difference_update([key])
                ob['s4_lock']=','.join(sorted(fields))
                preview=None
            elif a=='text':
                if not preview or preview['text']!=sc.s4_text or active(ctx)['s4_id']!=preview['ref']['part_id']:
                    raise ValueError('先按这段文字和选件预演一次')
                cost=preview['plan']['cost']
                if cost['level']!=sc.s4_level or cost['limit']!=sc.s4_budget:
                    raise ValueError('拼法或上限已变，请重新预演')
                rep=edit.execute(sc,sc.s4_text,expected=preview['version'],ref=preview['ref'])
                notify_report(self,ctx,rep)
                preview=None
            else:
                commands={'door':{'door':round(sc.s4_door,3)},'awning':{'awning':round(sc.s4_awning,3)},
                    'shore':{'shore_shift':round(sc.s4_shore,3)},'goods':{'region_seed':p['region_seed']+1},
                    'tree':'靠岸添一棵树','wall':{'wall':('EAD3AB' if p['wall']!='EAD3AB' else 'FFE4BA')},
                    'undoDoor':'拓门','undoAwning':'伸缩雨棚','undoShore':'岸线','undoGoods':'窄柜排货'}
                for side in ('L','R'):
                    key='lamp_'+side;old=p[key] or p['lamp']
                    commands[key]={key:20002641 if old!=20002641 else 20002525}
                report=edit.execute(sc,commands[a],undo=a.startswith('undo'))
                notify_report(self,ctx,report)
            return {'FINISHED'}
        except Exception as e:return give(self,e)


def button(lay,key,text,*,change=False,icon='NONE',depress=False):
    b=lay.operator('s4shop.action' if change else 's4shop.visit',text=text,icon=icon,depress=depress)
    b.action=key


class ShopTab:
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category=TAB

    @classmethod
    def poll(cls,ctx):return bool(ctx.scene and ctx.scene.get('s4_lineage') and session.opened and
                                  Path(bpy.data.filepath)==session.opened[0])


class S4SHOP_PT_home(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_home'
    bl_label='听潮 · 临水茶铺'
    bl_order=0

    def draw(self,ctx):
        l=self.layout;sc=ctx.scene
        st=live.state(sc);p=st['p'];selection=ctx.active_object
        row=l.row(align=True)
        for v in ('main','gate','inside','plan'):button(row,'v.'+v,studio.TITLES[v] if v!='plan' else '俯视')
        row=l.row(align=True)
        button(row,'v.look','窗边看水')
        button(row,'roof','合上屋顶' if st['roof_hidden'] else '剖开屋顶',change=True,icon='HIDE_OFF')
        box=l.box()
        box.label(text=f"净宽 {p['door']:.2f} 米   ·   结构上限 {max_width(p['code']):.2f} 米")
        row=box.row(align=True)
        button(row,'gate','选门框')
        row.operator('s4shop.drag',text='左右拖宽',icon='ORIENTATION_VIEW')
        row=box.row(align=True)
        row.prop(sc,'s4_door',text='米')
        button(row,'door','改门',change=True)
        button(box,'undoDoor','只撤拓门',change=True,icon='LOOP_BACK')
        row=l.row(align=True)
        row.prop(sc,'s4_awning',text='棚深')
        button(row,'awning','拉雨棚',change=True)
        row=l.row(align=True)
        for s in ('L','R'):
            key='lamp_'+s
            button(row,key,('换回' if (p[key] or p['lamp'])!=20002641 else '换')+('左灯' if s=='L' else '右灯'),change=True)
        row=l.row(align=True)
        button(row,'wall','换墙色',change=True)
        button(row,'tree','添岸树',change=True)
        button(l,'save','保存当前副本',icon='FILE_TICK')
        if selection and selection.get('s4_id'):
            l.label(text=selection.get('s4_label','当前选件')+(' · 整件' if selection.get('s4_asset') else ''))
        if session.status:l.label(text=session.status[:30])


class S4SHOP_PT_command(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_command'
    bl_label='点选后用中文改'
    bl_order=1

    def draw(self,ctx):
        l=self.layout;ob=ctx.active_object
        if ob and ob.get('s4_id'):
            l.label(text=ob['s4_id']+'  ·  '+ob['s4_owner'])
            if ob.get('s4_asset'):l.label(text=f"原生整件 {ob['s4_asset']} · 印花不单拆")
        l.prop(ctx.scene,'s4_text',text='')
        row=l.row(align=True)
        button(row,'preview','预演')
        button(row,'text','按预演改',change=True)
        if (preview and not session.busy and ctx.scene.s4_text==preview['text'] and ob and ob.select_get()
                and ob.get('s4_id')==preview['ref']['part_id']):
            r=preview['plan']
            cost=r['cost']
            if cost['level']!=ctx.scene.s4_level or cost['limit']!=ctx.scene.s4_budget:
                l.label(text='拼法或上限已变，请重新预演',icon='INFO')
            else:
                l.label(text=f"{r['title']}   {r['before']} → {r['after']}")
                l.label(text=f"改 {len(r['changed'])} 件   保留 {r['untouched']} 件")
                if r.get('door_obstacles'):l.label(text=f"障碍限宽 {r['door_limits'][1]:.2f} 米")
                if cost['known']:
                    a,b=cost['before'],cost['after']
                    mode={'near':'近看','light':'轻量','sign':'保细招'}[cost['level']]
                    l.label(text=f"{mode}预估 {a['decorations']} → {b['decorations']} 件，{b['hosts']} 组")
                    if cost['over_by']:l.label(text=f"估计超出 {cost['over_by']} 件，导出时实算",icon='ERROR')
                else:l.label(text=cost['reason'][:22],icon='INFO')
        row=l.row(align=True);button(row,'copy','复制部位');button(row,'locate','按引用找')


class S4SHOP_PT_tools(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_tools'
    bl_label='手摆、选件与保护'
    bl_order=2
    bl_options={'DEFAULT_CLOSED'}

    def draw(self,ctx):
        l=self.layout;sc=ctx.scene;o=ctx.active_object
        row=l.row(align=True)
        for k,t in [('move','移'),('rotate','转'),('scale','缩放'),('focus','聚焦')]:button(row,k,t)
        row=l.row(align=True)
        for k,t in [('select_box','框选'),('invert','反选'),('group','同组')]:button(row,k,t)
        row=l.row(align=True)
        for k,t in [('color','同色'),('shape','同形')]:button(row,k,t)
        r=ctx.space_data
        row=l.row(align=True)
        row.prop(r.shading,'show_xray',text='穿透',toggle=True)
        row.prop(r.overlay,'show_text',text='视图提示',toggle=True)
        if o and o.get('s4_id'):
            locks=o.get('s4_lock','').split(',')
            for items in ([('position','位置'),('color','颜色')],[('shape','形状'),('all','全部')]):
                row=l.row(align=True)
                for k,t in items:button(row,'lock.'+k,t,change=True,icon='LOCKED' if k in locks else 'UNLOCKED',depress=k in locks)
        l.label(text='保护只约束联动。手改另核。')
        button(l,'adopt','登记所选手工网格或副本',change=True)
        button(l,'backup','另存现场并复制路径')
        button(l,'backups','本次留底目录')
        row=l.row(align=True)
        button(row,'folder','打开目录');button(row,'where','复制路径')


class S4SHOP_PT_layout(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_layout'
    bl_label='岸线与窄柜'
    bl_order=3
    bl_options={'DEFAULT_CLOSED'}

    def draw(self,ctx):
        l=self.layout
        row=l.row(align=True);row.prop(ctx.scene,'s4_shore',text='移岸')
        button(row,'shore','应用',change=True)
        row=l.row(align=True)
        button(row,'undoShore','撤移岸',change=True)
        button(row,'undoAwning','撤拉棚',change=True)
        row=l.row(align=True)
        button(row,'goods','重排茶罐',change=True)
        button(row,'undoGoods','撤重排',change=True)


class S4SHOP_PT_views(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_views'
    bl_label='看近景与灯光'
    bl_order=4
    bl_options={'DEFAULT_CLOSED'}

    def draw(self,ctx):
        l=self.layout
        for choices in (('approach','shore'),('sign','out'),('back','main')):
            row=l.row(align=True)
            for v in choices:button(row,'v.'+v,studio.TITLES[v])
        button(l,'light','切回白天' if ctx.scene.get('s4_night') else '切到灯下')
        l.label(text='灯光只在本机渲染视图生效。')
        l.prop(ctx.space_data.overlay,'show_floor',text='米制网格')
        if ctx.active_object:l.prop(ctx.active_object,'show_name',text='显示当前名称及编号')


class S4SHOP_PT_output(ShopTab,bpy.types.Panel):
    bl_idname='S4SHOP_PT_output'
    bl_label='本地千星候选'
    bl_order=5
    bl_options={'DEFAULT_CLOSED'}

    def draw(self,ctx):
        l=self.layout
        l.prop(ctx.scene,'s4_level',text='拼法')
        l.prop(ctx.scene,'s4_budget',text='装饰上限')
        l.label(text='0 不限件数。不会装入游戏。')
        if session.running:button(l,'cancel','取消本次',icon='CANCEL')
        else:button(l,'build','生成并核对新包',icon='CHECKMARK')
        if session.status:l.label(text=session.status[:25])
        if session.latest:
            row=l.row(align=True)
            button(row,'view','看上次对照');button(row,'path','复制路径')


def activate():
    if not bpy.context.screen or not bpy.context.scene.get('s4_lineage'):return
    for a in bpy.context.screen.areas:
        if a.type!='VIEW_3D':continue
        a.spaces.active.show_region_ui=True
        reg=next(r for r in a.regions if r.type=='UI')
        if reg.width>1:
            try:
                with bpy.context.temp_override(area=a,region=reg):reg.active_panel_category=TAB
            except (RuntimeError,TypeError,AttributeError):print('按 N 后在右侧选择“改店”。')
        a.tag_redraw()


def first_view():
    if bpy.context.scene.get('s4_lineage') and os.environ.get('STAGE4_FORK')=='1':
        studio.focus(bpy.context.scene,'main')
    activate()


def start():
    session.initialize()
    prefs=bpy.context.preferences
    prefs.system.use_region_overlap=False; prefs.view.language='zh_HANS'
    prefs.view.use_translate_new_dataname=False
    t=bpy.types.Scene
    t.s4_text=StringProperty(name='局部改动',default='把门拓宽到2.44米',maxlen=120)
    t.s4_door=FloatProperty(name='净宽',min=MIN_WIDTH,max=max_width(live.state(bpy.context.scene)['p']['code']),precision=2)
    t.s4_awning=FloatProperty(name='雨棚伸出',min=1.,max=2.65,precision=2)
    t.s4_shore=FloatProperty(name='岸线偏移',min=-.35,max=.16,precision=2)
    t.s4_budget=IntProperty(name='装饰件上限',min=0,default=0)
    t.s4_level=EnumProperty(name='拼法',items=[('near','近看','保留贴近能看到的细节'),
                ('light','轻量','远看时减稀瓦垄和茶罐装饰'),('sign','轻量保细招','保住茶招圆弧，其他用轻量')])
    for cls in (S4SHOP_OT_drag,S4SHOP_OT_action,S4SHOP_OT_visit,S4SHOP_PT_home,S4SHOP_PT_command,
                S4SHOP_PT_tools,S4SHOP_PT_layout,S4SHOP_PT_views,S4SHOP_PT_output):
        bpy.utils.register_class(cls)
    update(bpy.context.scene)
    config=bpy.context.window_manager.keyconfigs.addon
    if config:
        km=config.keymaps.new(name='Window',space_type='EMPTY')
        km.keymap_items.new('s4shop.visit','S','PRESS',ctrl=True,head=True).properties.action='save'
    bpy.app.timers.register(first_view,first_interval=.5)
    bpy.app.timers.register(lambda:activate(),first_interval=1.5)
    print('改店侧栏就绪',time.perf_counter()-start_time,bpy.data.filepath,flush=True)


class S4SHOP_OT_visit(bpy.types.Operator):
    bl_idname='s4shop.visit'
    bl_label='查看与保存'
    action:StringProperty()

    def execute(self,ctx):
        global preview
        try:
            session.own(disk=False)
            sc=ctx.scene;a=self.action
            if a=='save':
                f=session.save()
                session.status='已保存 · '+time.strftime('%H:%M:%S')
                self.report({'INFO'},'已保留历史并保存 '+f.name)
            elif a=='backup':
                p,warning=session.keep_scene(sc)
                ctx.window_manager.clipboard=str(p)
                if warning:self.report({'WARNING'},'已另存待核对现场并复制路径，先人工核对。'+warning)
                else:self.report({'INFO'},'已另存现场并复制路径')
            elif a=='backups':os.startfile(str(check_path(session.folder,roots=(DRAFT,))))
            elif a=='where':ctx.window_manager.clipboard=bpy.data.filepath
            elif a=='folder':os.startfile(str(session.own(disk=False).parent))
            elif a=='preview':
                preview=None
                ref=screen_ref(ctx)
                plan=edit.execute(sc,sc.s4_text,preview=True,ref=ref)
                if plan.get('replayed'):raise ValueError('本来就是这个数值')
                preview=dict(text=sc.s4_text,ref=ref,version=plan['version'],plan=plan)
                self.report({'INFO'},f"将改 {len(plan['changed'])} 件，保留 {plan['untouched']} 件")
            elif a.startswith('v.'):
                key=a[2:]
                if (key=='plan')!=bool(live.state(sc)['roof_hidden']):edit.cut_roof(sc)
                studio.focus(sc,key)
            elif a=='copy':
                ctx.window_manager.clipboard=json.dumps(screen_ref(ctx),ensure_ascii=False)
                self.report({'INFO'},'已复制代次、实物、选件和视角')
            elif a=='locate':
                data=json.loads(ctx.window_manager.clipboard)
                choose(live.locate_copy(sc,data))
                self.report({'INFO'},'已按来源定位。网页试拖不会写入副本')
            elif a=='focus':
                active(ctx)
                reg=next(r for r in ctx.area.regions if r.type=='WINDOW')
                with ctx.temp_override(region=reg):bpy.ops.view3d.view_selected(use_all_regions=False)
            elif a=='gate':choose(live.objects(sc)['gate.jamb.L'])
            elif a in ('group','color','shape','invert'):
                n=match(ctx,a);self.report({'INFO'},f'选中 {n} 件')
            elif a=='light':
                studio.lighting(sc,not bool(sc.get('s4_night')))
                self.report({'INFO'},'灯光已切换，可在渲染视图中检查')
            elif a in ('move','rotate','scale','select_box'):
                with ctx.temp_override(region=next(r for r in ctx.area.regions if r.type=='WINDOW')):
                    bpy.ops.wm.tool_set_by_id(name='builtin.'+a)
            elif a=='build':session.start_build(sc)
            elif a=='cancel':session.cancel_build()
            elif a in ('view','path'):
                d=check_path(session.latest,roots=(session.folder/'本地候选',))
                if a=='path':ctx.window_manager.clipboard=str(d)
                else:
                    h=check_path(d/'实物对照.html',file=True)
                    if digest(h.read_bytes())!=json.loads(check_path(d/'结果.json',file=True).read_bytes())['html']:
                        raise ValueError('对照已经改变，请重新核对')
                    os.startfile(str(h))
            else:raise ValueError('未登记的操作')
            session.redraw()
            return {'FINISHED'}
        except Exception as e:return give(self,e)


if __name__=='__main__':start()
