"""E01 视窗叠图。保留模型转千星 editor.js 的橙色可见边和淡透背边。
绘制不建立场景物件，也不覆盖材质与对象显示色。
"""
import math
import traceback
import bpy
import blf
from mathutils import Vector, Matrix
from bpy.app.handlers import persistent
from .. import live
from . import notes, frames
from .geometry import project, pieces

_handlers=[]
_cache={}
_original_outline={}
_scope=None
_choices=None
gesture=None
last_error=None
draws=0
ORANGE=(1.,.38,.045,1.)
TEAL=(.28,.94,.91,1.)
WHITE=(1.,.98,.86,1.)
INDIGO=(.025,.055,.08,.94)


def redraw():
    wm=bpy.context.window_manager
    for window in wm.windows if wm else ():
        for area in window.screen.areas if window.screen else ():
            if area.type=='VIEW_3D':
                area.tag_redraw()


@persistent
def refresh(*_):
    _cache.clear()
    if not _:
        redraw()


def clear():
    global _scope,_choices,gesture
    _scope=_choices=gesture=None
    restore_outline()
    refresh()


def restore_outline():
    """释放当前工坊临时接手的描边。不会更改偏好或其它窗口。"""
    for space,prior in _original_outline.values():
        try:
            if not space.overlay.show_outline_selected:
                space.overlay.show_outline_selected=prior
        except ReferenceError:
            continue
    _original_outline.clear()


def set_outline(enabled):
    if bpy.app.background:
        return
    if not enabled or not getattr(bpy.context.scene,'qx_pick',None) or not bpy.context.scene.qx_pick.orange:
        restore_outline()
        return
    space=bpy.context.space_data
    if not space or space.type!='VIEW_3D':
        try:
            win,area,region,space=frames.bridge.viewport()
        except ValueError:
            return
        if win!=bpy.context.window:
            return
    # Blender 默认轮廓也绘制被遮挡的边，会盖住 POST_VIEW 的淡线。
    _original_outline.setdefault(space.as_pointer(),(space,space.overlay.show_outline_selected))
    space.overlay.show_outline_selected=False


def mark_scope(scope):
    global _scope,_choices
    _scope=(bpy.context.scene.as_pointer(),bpy.context.scene.get('qx_revision'),
            frozenset(o.as_pointer() for o in bpy.context.selected_objects),scope) if scope else None
    _choices=None
    refresh()


def mark_choices(result):
    global _choices
    _choices=(frames.engine(),result['seq'],result['choices'])
    refresh()


def _doc(ctx):
    scene=ctx.scene
    key=(scene.as_pointer(),scene.get('qx_revision'))
    if key not in _cache:
        obs={k:o for k,o in scene.get(live.LINKS,{}).items() if o}
        _cache[key]=(live.read(scene),obs)
    return _cache[key]


def _lines(points,color,width=1.8,strip=False):
    if len(points)<2:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader=gpu.shader.from_builtin('POLYLINE_UNIFORM_COLOR')
    shader.bind()
    shader.uniform_float('viewportSize',gpu.state.viewport_get()[2:])
    shader.uniform_float('lineWidth',width)
    shader.uniform_float('color',color)
    batch_for_shader(shader,'LINE_STRIP' if strip else 'LINES',{'pos':points}).draw(shader)


def _fill(points,color):
    import gpu
    from gpu_extras.batch import batch_for_shader
    if not points:
        return
    shader=gpu.shader.from_builtin('UNIFORM_COLOR')
    shader.bind()
    shader.uniform_float('color',color)
    batch_for_shader(shader,'TRIS',{'pos':points}).draw(shader)


def _highlight(ctx):
    import gpu
    if not ctx.scene.qx_pick.orange:
        return
    doc,obs=_doc(ctx)
    scope=_scope[3] if _scope and _scope[:3]==(ctx.scene.as_pointer(),doc.revision,
                 frozenset(o.as_pointer() for o in ctx.selected_objects)) else None
    selected={ob.get('qx_id') for ob in ctx.selected_objects if ob.get('qx_id') in obs}
    if scope:
        selected.update(scope['minimum_editable_uids'])
        selected.update(scope.get('linked_uids',()))
    if not selected:
        return
    key=('outlines',ctx.space_data.as_pointer(),frozenset(selected))
    if key not in _cache:
        strokes,face,ring=[],[],[]
        for piece in pieces(doc,obs,ctx.space_data,selected):
            edges={}
            for tri,poly in zip(piece.triangles,piece.faces):
                if scope and piece.uid==scope['target_uid'] and scope.get('face') is not None:
                    if scope['face']==poly:
                        face.extend(piece.coords[i] for i in tri)
                    elif poly in scope.get('transition_faces',()):
                        ring.extend(piece.coords[i] for i in tri)
                for a,b in zip(tri,tri[1:]+tri[:1]):
                    edge=(min(a,b),max(a,b))
                    edges.setdefault(edge,[]).append(poly)
            for (a,b),adjacent in edges.items():
                if len(adjacent)==2:
                    i,j=adjacent
                    if i==j or piece.normals[i].dot(piece.normals[j])>.99995:
                        continue
                strokes.extend([piece.coords[a],piece.coords[b]])
        _cache[key]=(strokes,face,ring)
    strokes,face,ring=_cache[key]
    gpu.state.depth_test_set('GREATER')
    _lines(strokes,(*ORANGE[:3],.19),1.35)
    gpu.state.depth_test_set('LESS_EQUAL')
    _lines(strokes,ORANGE,2.35)
    if face or ring:
        gpu.state.depth_test_set('NONE')
        _fill(ring,(.28,.83,1.,.17))
        _fill(face,(1.,.63,.15,.53))


def _label(text,pt,color=WHITE,size=14):
    if not text:
        return
    blf.size(0,size)
    width,height=blf.dimensions(0,text)
    x,y=pt.x-width/2,pt.y-height/2
    a,b,c,d=(x-6,y-5),(x+width+6,y-5),(x+width+6,y+height+6),(x-6,y+height+6)
    _fill([a,b,c,a,c,d],INDIGO)
    blf.position(0,x,y,0)
    blf.color(0,*color)
    blf.draw(0,text)


def _arrow(a,b,kind):
    d=(b-a).normalized()
    n=Vector((-d.y,d.x))
    if kind=='dot':
        _fill([v for i in range(12) for v in
               (a,a+3.5*Vector((math.cos(i*math.pi/6),math.sin(i*math.pi/6))),
                a+3.5*Vector((math.cos((i+1)*math.pi/6),math.sin((i+1)*math.pi/6))))],TEAL)
    elif kind=='architectural-tick':
        _lines([a-5*(d+n),a+5*(d+n)],TEAL,2.35)
    else:
        p,q=a+11*d+4*n,a+11*d-4*n
        if kind=='filled-arrow':
            _fill([a,p,q],TEAL)
        else:
            _lines([p,a,q],TEAL,1.8,True)


def _dimension(note,segments,to_screen):
    for seg in segments:
        if seg['center'] is not None:
            p=to_screen(seg['center'])
            if p is not None:
                _lines([p+Vector(t) for t in ((-7,0),(7,0),(0,-7),(0,7))],TEAL,1.8)
        path=[to_screen(p) for p in seg['path']]
        if not path or None in path or (path[0]-path[-1]).length<.1:
            continue
        for a,b in seg['witness']:
            p,q=to_screen(a),to_screen(b)
            if p is not None and q is not None:
                _lines([p,q],(*TEAL[:3],.72),1.1)
        _lines(path,INDIGO,3.4,True)
        _lines(path,TEAL,1.6,True)
        _arrow(path[0],path[1],note['terminator'])
        _arrow(path[-1],path[-2],note['terminator'])
        pt=to_screen(seg['labelPoint']) if seg.get('labelPoint') else (path[len(path)//2] if len(path)>2 else (path[0]+path[1])/2)
        if pt is None:
            continue
        if note['textPosition']=='above' and not seg.get('labelPoint'):
            pt=pt+Vector((0,16))
        _label(seg['label'],pt)


def _same_camera(cam,ctx):
    saved=Matrix(cam['projection']) @ Matrix(cam['view'])
    return (ctx.view_layer.name==cam['layer'] and ctx.scene.frame_current==cam['frame'] and
            all(abs(a-b)<1.e-4 for u,v in zip(saved,ctx.region_data.perspective_matrix) for a,b in zip(u,v)))


def _labels(ctx):
    doc,obs=_doc(ctx)
    width,height=ctx.region.width,ctx.region.height
    def pixel(xy):
        return Vector((xy[0]*width,(1.-xy[1])*height))
    def to_screen(point):
        xy=project(ctx.region_data.perspective_matrix,Vector(point))
        return pixel(xy) if xy is not None else None
    if getattr(ctx.scene,'qx_pick',None) and ctx.scene.qx_pick.show_notes:
        for note in doc.annotations:
            if note.get('kind') not in ('comment','dimension'):
                continue
            try:
                if note['kind']=='comment' and not _same_camera(note['camera'],ctx):
                    continue
                active=ctx.scene.qx_pick.drawing
                segments=notes.check(doc,obs,note,None if active=='all' else active)
            except (ValueError,ReferenceError,OSError,KeyError):
                continue
            if note['kind']=='dimension':
                _dimension(note,segments,to_screen)
            else:
                line=[pixel(p) for p in note['points']]
                _lines(line,INDIGO,4.5,True)
                _lines(line,ORANGE,2.8,True)
                _label(note['text'],Vector((pixel(note['xy']).x,max(p.y for p in line)+16)))
    if _choices:
        frame,seq,rows=_choices
        if (frame.sequence==seq and frame.view and frame.capture and frame.view[4]==ctx.space_data
                and _same_camera(frame._qx_camera,ctx)):
            import gpu
            import numpy as np
            from gpu_extras.presets import draw_texture_2d
            key=('numbered',frame.session,seq)
            if key not in _cache:
                w,h=frame.capture['width'],frame.capture['height']
                raw=np.frombuffer(frame.pixels,dtype=np.uint8).astype(np.float32)/255.
                buf=gpu.types.Buffer('FLOAT',len(raw),raw)
                _cache[key]=gpu.types.GPUTexture((w,h),format='RGBA8',data=buf)
            x,y,w,h=frames.inset(ctx.area,ctx.region,frame)
            _fill([(0,0),(width,0),(width,height),(0,0),(width,height),(0,height)],INDIGO)
            draw_texture_2d(_cache[key],(x,y),w,h)
            for row in rows:
                _label(str(row['number']),pixel(row['screen']),(1.,.78,.2,1.),19)
    if gesture and gesture['area']==ctx.area.as_pointer():
        pts=[pixel(pt) for pt in gesture['points']]
        if len(pts)==2 and gesture['kind']=='box':
            a,b=pts
            pts=[a,(a.x,b.y),b,(b.x,a.y),a]
        if len(pts)>1:
            _lines(pts,TEAL,2.2,True)
        if pts and gesture['kind']=='dimension':
            for i,p in enumerate(pts):
                _label(str(i+1),p,TEAL,12)


def _draw(func):
    global last_error,draws
    ctx=bpy.context
    if (not ctx.scene or not ctx.region_data or live.KEY not in ctx.scene or
            not ctx.space_data.overlay.show_overlays or not getattr(ctx.scene,'qx_pick',None)):
        return
    import gpu
    old=gpu.state.blend_get(),gpu.state.depth_test_get(),gpu.state.depth_mask_get()
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_mask_set(False)
        gpu.state.depth_test_set('NONE')
        func(ctx)
        draws+=1
    except Exception:
        error=traceback.format_exc()
        if last_error!=error:
            print(error)
        last_error=error
    finally:
        gpu.state.depth_mask_set(old[2])
        gpu.state.depth_test_set(old[1])
        gpu.state.blend_set(old[0])


def register():
    if not _handlers and not bpy.app.background:
        for stage,fn in (('POST_VIEW',_highlight),('POST_PIXEL',_labels)):
            _handlers.append(bpy.types.SpaceView3D.draw_handler_add(_draw,(fn,),'WINDOW',stage))
    for group in (bpy.app.handlers.depsgraph_update_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if refresh not in group:
            group.append(refresh)


def unregister():
    for group in (bpy.app.handlers.depsgraph_update_post,bpy.app.handlers.undo_post,bpy.app.handlers.redo_post):
        if refresh in group:
            group.remove(refresh)
    while _handlers:
        bpy.types.SpaceView3D.draw_handler_remove(_handlers.pop(),'WINDOW')
    clear()
