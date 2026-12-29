"""仅在新窗口注册，不安装插件。"""
import bpy,json,sys
from bpy.props import StringProperty
from uuid import uuid4
from .model import *
from mathutils import Vector

def run(code):
    sc=bpy.context.scene;st=B['get']('state');ob=bpy.context.active_object
    if code=='save':
        f=WORK/'续改'/('手改-'+uuid4().hex[:9]+'.blend')
        f.parent.mkdir(parents=True,exist_ok=True)
        B['save'](f);return '已保存 '+f.name
    if code=='cut':
        for o in sc.objects:
            if o.get('s4_group')=='roof':o.hide_set(not o.hide_get())
        return '只切换屋顶显示'
    if code=='restore':
        view=B['get']('view');p=view['pose']
        from math import sin,cos
        a,b=p['yaw'],p['pitch']
        rv=bpy.context.space_data.region_3d
        rv.view_rotation=Vector((-cos(b)*sin(a),cos(b)*cos(a),-sin(b))).to_track_quat('-Z','Y')
        rv.view_location=Vector(p['target'])
        rv.view_distance=p['r'];rv.view_perspective='ORTHO' if p['ortho'] else 'PERSP'
        for o in sc.objects:
            if o.get('harbor'):o.select_set(o['harbor'] in view['sel']);o.hide_set(o['harbor'] in view['hidden'])
        return '已定位网页选件与视向'
    if code=='night':
        for o in sc.objects:
            if o.type=='LIGHT' and o.data.type=='SUN':o.data.energy=.15 if o.data.energy>1 else 2.5
        bpy.context.space_data.shading.type='RENDERED'
        return '切换场景日光'
    if code in ('more','less'):st['n']+=1 if code=='more' else -1
    elif code=='undo_length':
        before=B['previous_length']()
        if before is None:raise ValueError('没有更早的棚长')
        st['n']=before
    elif code=='other':st['style']='stone' if st['style']=='wood' else 'wood'
    elif code in ('lock','color'):
        for ob in bpy.context.selected_objects:
            k=ob.get('harbor')
            if not k:continue
            if k in st['locks']:del st['locks'][k]
            else:st['locks'][k]='all' if code=='lock' else 'color'
    elif code=='light':
        key=ob.get('harbor') if ob else None
        r=build(st).get(key,{})
        if r.get('a') not in LAMPS:raise ValueError('请先点挂灯')
        n=next(a for a in LAMPS if a!=r['a'])
        st['placed'][key]=dict(host=r['host'],local=r['local'],angle=r['angle'],scale=.93/measure(n)['size'][2],code=n)
    else:raise ValueError('未知动作')
    return '联动 %d 件'%B['change'](st)

class HarborEdit(bpy.types.Operator):
    bl_idname='harbor.edit'
    bl_label='渡口试改'
    bl_options={'REGISTER','UNDO'}
    action:StringProperty()
    def execute(self,context):
        try:self.report({'INFO'},run(self.action))
        except Exception as e:self.report({'WARNING'},str(e));return {'CANCELLED'}
        return {'FINISHED'}

class HarborPanel(bpy.types.Panel):
    bl_label='潮汐渡口 · 独立试改'
    bl_space_type='VIEW_3D'
    bl_region_type='UI'
    bl_category='渡口'
    def draw(self,context):
        layout=self.layout;st=B['get']('state');o=context.active_object
        layout.label(text='第 %d 版  ·  %s 米'%(B['get']('identity')['revision'],2*st['n']))
        if o and o.get('harbor'):
            layout.label(text=o['harbor']);layout.label(text=o['s4_owner']+' · '+(o.get('s4_lock') or '选中部件'))
        for a,b in [('more','加一间'),('less','减一间'),('undo_length','只撤棚长'),('light','原位换灯'),('lock','保护 / 解除'),('color','只锁颜色 / 解除'),('other','换结构'),('cut','剖顶'),('night','日夜渲染'),('restore','回到网页选件'),('save','另存手改副本')]:
            if a=='restore' and 'view' not in context.scene:continue
            layout.operator('harbor.edit',text=b).action=a

def register(env,probe):
    global B
    B=env
    for cls in [HarborEdit,HarborPanel]:bpy.utils.register_class(cls)
    if probe:
        win=bpy.context.window
        area=next(a for a in win.screen.areas if a.type=='VIEW_3D')
        region=next(a for a in area.regions if a.type=='WINDOW')
        from bpy_extras.view3d_utils import location_3d_to_region_2d
        phase=[0]
        def tick():
            if not phase[0]:
                p=location_3d_to_region_2d(region,area.spaces.active.region_3d,B['live']()['post.right.0.2'].location)
                for event,value in [('MOUSEMOVE','NOTHING'),('LEFTMOUSE','PRESS'),('LEFTMOUSE','RELEASE')]:
                    win.event_simulate(type=event,value=value,x=int(region.x+p.x),y=int(region.y+p.y))
                phase[0]+=1;return .8
            selected=[o.get('harbor') for o in B['sc'].objects if o.select_get()]
            with bpy.context.temp_override(window=win,area=area,region=region):
                run('more');run('undo_length')
            write(B['d']/'result.json',dict(selected=selected,n=B['get']('state')['n'],window=[win.width,win.height]))
            bpy.ops.wm.quit_blender()
        bpy.app.timers.register(tick,first_interval=1.3)

