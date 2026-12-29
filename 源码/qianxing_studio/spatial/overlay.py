"""按实际求值三角面绘制。叠层无 Blender 对象，无材质副本，不参与保存或导出。
选择、静态、动态三种筛选承接 Tumblify cc37f2d3 的界面。绘制及失效处理独立实现。
"""
import json
import math
import numpy as np
import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty,FloatProperty,FloatVectorProperty,EnumProperty,StringProperty,PointerProperty
from . import clearance,collisions
from ..project import live

_SCOPES=[('AIR','只看隐形块','看不见但能挡人或落脚的件'),('ALL','所有碰撞',''),
         ('SELECTED','当前选择',''),('DYNAMIC','动态件',''),('STATIC','静态件',''),('OFF','不显示','')]
_cache={}
_handler=None
_route=None
_dirty=True
_error=None
_draw_count=0


class QX_Spatial(bpy.types.PropertyGroup):
    open:BoolProperty(name='承托和通行',default=False)
    scope:EnumProperty(name='碰撞外形',items=_SCOPES,default='AIR')
    kind:EnumProperty(name='做法',items=[(k,v,v) for k,v in collisions.MODES.items()],default='auto')
    thickness:FloatProperty(name='厚度',min=.0001,default=.16,unit='LENGTH')
    wall_height:FloatProperty(name='墙高',min=2.4,default=2.4,unit='LENGTH')
    climb:BoolProperty(name='可见新件允许攀爬',default=False)
    minimum:FloatProperty(name='最长边至少',min=0.,default=3.,unit='LENGTH')
    points:StringProperty(default='[]',name='路线')
    height:FloatProperty(name='身高',min=.01,default=1.85,unit='LENGTH')
    width:FloatProperty(name='肩宽',min=.01,default=.64,unit='LENGTH')
    eye:FloatProperty(name='眼高',min=.01,default=1.6,unit='LENGTH')
    step:FloatProperty(name='步高',min=.001,default=.22,unit='LENGTH')
    show_path:BoolProperty(name='画出路线',default=True)


def mark(context,action):
    sc=context.scene
    props=sc.qx_spatial
    points=json.loads(props.points)
    if action=='append':
        new=list(sc.cursor.location)
        if points and math.dist(new[:2],points[-1][:2])<1e-6:raise ValueError('请把光标移到下一个落脚点')
        points.append(new)
    if action=='remove' and points:points.pop()
    if action=='clear':points=[]
    props.points=json.dumps(points)
    global _route
    _route=None
    redraw()
    return dict(message=f"已标 {len(points)} 个落脚点",points=points)


def redraw():
    wm=bpy.context.window_manager
    for win in wm.windows if wm else ():
        if not win.screen:continue
        for area in win.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()


def _matches(p,o,scope):
    if not o or o.type not in collisions.MESHES or not p.collision or scope=='OFF':return False
    if scope=='AIR':return not p.model_visible
    if scope=='SELECTED':return o.select_get()
    if scope=='DYNAMIC':return not p.is_static
    if scope=='STATIC':return p.is_static
    return True


def set_view(scope,doc,obs):
    if scope not in [s[0] for s in _SCOPES]:raise ValueError('未识别的预览范围')
    bpy.context.scene.qx_spatial.scope=scope
    count=sum(bool(_matches(p,obs.get(p.uid),scope)) for p in doc.exportable_parts())
    global _dirty
    _dirty=True
    redraw()
    return dict(scope=scope,count=count,message=f"{count} 件 · 按显示网格估计碰撞")


def route(doc,report):
    global _route
    _route=(doc.project_uid,doc.revision,report.get('samples',[]),report['criteria'],report.get('issues',[]))
    redraw()


def _ribbon(data):
    _,_,points,criteria,issues=data
    problem_marks={e['sample'] for e in issues}
    if not points:return []
    prev=None
    radius=criteria['radius']
    batches={}
    for i,s in enumerate(points):
        p=np.array(s['point'],float);p[2]+=.026
        ground=s['ground']
        danger=(i in problem_marks or None in ground or
                (s.get('height') is not None and s['height']<criteria['height']-clearance.EPS) or
                min(s.get('left',math.inf),s.get('right',math.inf))<radius-clearance.EPS or
                (None not in ground and max(ground)-min(ground)>criteria['step']+clearance.EPS))
        if prev is not None:
            a,bad=prev
            axis=p-a
            dist=np.linalg.norm(axis[:2])
            if dist>1e-7:
                shoulder=np.array([-axis[1],axis[0],0.])*(radius/dist)
                color=(1.,.09,.035,.84) if danger or bad else (.085,.95,.44,.70)
                batches.setdefault(color,[]).extend((a-shoulder,p-shoulder,p+shoulder,a-shoulder,p+shoulder,a+shoulder))
        if i in problem_marks:
            top=p+np.array([0.,0.,.42])
            batches.setdefault((1.,.20,.035,.96),[]).extend((p,top+(.09,0.,.14),top-(.09,0.,-.14),
                                                             p,top+(0.,.09,.14),top-(0.,.09,-.14)))
        prev=(p,danger)
    return [(c,np.asarray(points,dtype=np.float32)) for c,points in batches.items()]


def _batches(ctx):
    import gpu
    from gpu_extras.batch import batch_for_shader
    global _dirty
    sc=ctx.scene
    props=sc.qx_spatial
    selected=tuple(sorted(o.as_pointer() for o in ctx.selected_objects)) if props.scope=='SELECTED' else ()
    key=(sc.as_pointer(),sc.get('qx_revision',-1),props.scope,selected,props.points,props.show_path,
         id(_route),ctx.view_layer.as_pointer())
    if not _dirty and _cache.get('key')==key:return _cache['data']
    graph=ctx.evaluated_depsgraph_get()
    source=live.read(sc)
    groups={}
    obs=sc.get(live.LINKS,{})
    for p in source.exportable_parts():
        ob=obs.get(p.uid)
        if not _matches(p,ob,props.scope) or not ob.visible_get():continue
        mesh=clearance.blender_mesh(ob,graph,id=p.uid)
        color=(.03,.63,1.,.23) if not p.model_visible else ((.98,.45,.065,.23) if p.climbable else (.07,.97,.55,.20))
        groups.setdefault(color,[]).append(mesh['triangles'].astype(np.float32).reshape(-1,3))
    shader=gpu.shader.from_builtin('UNIFORM_COLOR')
    data=[]
    def add(col,verts,mode='TRIS'):
        if len(verts):
            data.append((col,shader,batch_for_shader(shader,mode,{'pos':verts})))
    for c,v in groups.items():
        add(c,np.concatenate(v))
    if props.show_path:
        if _route and _route[:2]==(source.project_uid,source.revision):
            for c,v in _ribbon(_route):add(c,v)
        else:
            path=json.loads(props.points)
            for point in path:
                a=np.array(point);z=np.array((0,0,.35));d=np.array((.055,0.,0.))
                add((1.,.76,.09,.98),[a,a+z-d,a+z+d,a,a+z-np.roll(d,1),a+z+np.roll(d,1)])
            if len(path)>1:add((1.,.75,.09,1.),path,'LINE_STRIP')
    _cache.update(key=key,data=data)
    _dirty=False
    return data


def _draw():
    global _error,_draw_count
    ctx=bpy.context
    if not ctx.scene or not hasattr(ctx.scene,'qx_spatial') or not ctx.space_data.overlay.show_overlays:return
    if not ctx.scene.get(live.KEY) and ctx.scene.qx_spatial.points=='[]':return
    import gpu
    try:
        rows=_batches(ctx)
        if not rows:return
        state=gpu.state
        blend=state.blend_get()
        depth=state.depth_test_get()
        mask=state.depth_mask_get()
        try:
            state.blend_set('ALPHA')
            state.depth_test_set('LESS_EQUAL')
            state.depth_mask_set(False)
            for color,shader,batch in rows:
                shader.bind()
                shader.uniform_float('color',color)
                batch.draw(shader)
            _draw_count+=1
            _error=None
        finally:
            state.blend_set(blend)
            state.depth_test_set(depth)
            state.depth_mask_set(mask)
    except Exception as exc:
        if _error!=str(exc):
            print('千星碰撞预览失败',repr(exc))
            _error=str(exc)


@persistent
def _updates(scene,graph):
    global _dirty,_route
    for u in graph.updates:
        if (u.is_updated_geometry or u.is_updated_transform) and isinstance(u.id,(bpy.types.Object,bpy.types.Mesh)):
            _dirty=True
            _route=None
            return


@persistent
def _reset(*args):
    global _dirty,_route
    _cache.clear();_dirty=True;_route=None


def register():
    global _handler
    bpy.utils.register_class(QX_Spatial)
    bpy.types.Scene.qx_spatial=PointerProperty(type=QX_Spatial)
    if not bpy.app.background:
        _handler=bpy.types.SpaceView3D.draw_handler_add(_draw,(),'WINDOW','POST_VIEW')
        bpy.app.handlers.depsgraph_update_post.append(_updates)
        for h in (bpy.app.handlers.load_pre,bpy.app.handlers.undo_pre,bpy.app.handlers.redo_pre):h.append(_reset)


def unregister():
    global _handler
    if _handler is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_handler,'WINDOW')
        _handler=None
    for h,fn in [(bpy.app.handlers.depsgraph_update_post,_updates),(bpy.app.handlers.load_pre,_reset),
                 (bpy.app.handlers.undo_pre,_reset),(bpy.app.handlers.redo_pre,_reset)]:
        if fn in h:h.remove(fn)
    _reset()
    del bpy.types.Scene.qx_spatial
    bpy.utils.unregister_class(QX_Spatial)


def draw(layout,context,button):
    sc=context.scene
    p=sc.qx_spatial
    layout.prop(p,'open',icon='TRIA_DOWN' if p.open else 'TRIA_RIGHT',emboss=False)
    if not p.open:return
    box=layout.box()
    box.prop(p,'scope')
    box.label(text='按显示网格估计，没在游戏里看过',icon='INFO')
    if _error:box.label(text=_error[:36],icon='ERROR')
    box.prop(p,'kind')
    if p.kind not in ('direct','none'):box.prop(p,'thickness')
    if p.kind in ('wall','rail'):box.prop(p,'wall_height')
    button(box,'按选中件生成',dict(cmd='support',mode=p.kind,thickness=p.thickness,wall_height=p.wall_height),'MOD_PHYSICS')
    row=box.row(align=True)
    button(row,'检查重叠','collision_report')
    button(row,'检查落脚','bearings')
    box.prop(p,'climb')
    button(box,'统一当前可见件的攀爬',dict(cmd='collision_policy',all=True,visible_only=True,climbable=p.climb))
    box.prop(p,'minimum')
    box.prop(sc.qx,'distant')
    box.prop(sc.qx,'run_far')
    button(box,'按尺寸批量设置',dict(cmd='distance_policy',all=True,minimum=p.minimum,
           out_of_range_display_mode=int(sc.qx.distant),enable_out_of_range_run=sc.qx.run_far))
    box=layout.box()
    points=json.loads(p.points)
    box.label(text=f"光标放在脚下 · {len(points)} 个路点",icon='CURSOR')
    row=box.row(align=True)
    for action,title in (('append','加点'),('remove','退一点'),('clear','清空')):
        button(row,title,dict(cmd='route_point',action=action))
    for left,right in (('height','width'),('eye','step')):
        row=box.row(align=True);row.prop(p,left);row.prop(p,right)
    box.prop(p,'show_path')
    row=box.row(align=True);row.enabled=len(points)>1
    button(row,'测整条路',dict(cmd='route',points=points,height=p.height,radius=p.width/2,eye=p.eye,max_step=p.step))
    button(row,'测前两点视线',dict(cmd='sightline',points=points[:2]))
