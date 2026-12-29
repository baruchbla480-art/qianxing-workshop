"""同一视口的机位、选区和影像。临时机位在 finally 中复原，矩阵随图交给指认工具。"""
import base64
from contextlib import contextmanager
import math
from pathlib import Path
import tempfile
import uuid

import bpy
import numpy as np
from mathutils import Vector
from . import live
from ..config import WORK
from ..project import picking
from ..project.transaction import vec3
from ..protocol.appearance import strict_bool
from ..protocol.files import atomic_write

MODES={'wireframe':'WIREFRAME','solid':'SOLID','material':'MATERIAL','rendered':'RENDERED','toon':'SOLID'}
ANGLES={'front':(0,-1,0),'back':(0,1,0),'left':(-1,0,0),'right':(1,0,0),
        'top':(0,0,1),'bottom':(0,0,-1),'iso':(1,-1,.82)}
FRAMING={'mode','shadows','outline','selectIds','frame','view','position','target','atmosphere'}


def info(doc,obs,space):
    rd=space.region_3d
    shading=space.shading
    return dict(sceneId=doc.project_uid,revision=doc.revision,mode=shading.type.lower(),
                selected=[k for k,o in obs.items() if o.select_get()],
                shadows=shading.show_shadows,outline=shading.show_object_outline,
                perspective=rd.view_perspective,lens=space.lens,distance=rd.view_distance,
                target=list(rd.view_location),position=list(rd.view_matrix.inverted().translation),
                rotation=list(rd.view_rotation),viewMatrix=[list(v) for v in rd.view_matrix],
                projectionMatrix=[list(v) for v in rd.window_matrix],
                message=f'{rd.view_perspective} · {space.lens:.1f} mm')


def _save(space):
    rd=space.region_3d
    fields=((rd,('view_location','view_rotation','view_distance','view_perspective',
                 'view_camera_offset','view_camera_zoom')),
            (space.shading,('type','light','color_type','show_cavity','show_shadows','show_object_outline')))
    values=[]
    for owner,keys in fields:
        for key in keys:
            value=getattr(owner,key)
            values.append((owner,key,value.copy() if hasattr(value,'copy') else value))
    return values


def _restore(space,state):
    for owner,key,value in state:
        if getattr(owner,key)!=value:setattr(owner,key,value)
    space.region_3d.update()


def change(r,obs,space,temporary):
    rd=space.region_3d
    if 'mode' in r:
        if r['mode'] not in MODES:raise ValueError("未知的着色模式")
        # 临时渲染使用独立摄影棚，不启动当前窗口的持续预览。
        if not temporary or r['mode']!='rendered':
            space.shading.type=MODES[r['mode']]
        if r['mode']=='toon':
            space.shading.light='STUDIO'
            space.shading.color_type='MATERIAL'
            space.shading.show_cavity=True
            space.shading.show_object_outline=True
    for key,attr in (('shadows','show_shadows'),('outline','show_object_outline')):
        if key in r:setattr(space.shading,attr,strict_bool(r[key],key))
    if 'view' in r:
        if r['view'] not in ANGLES:raise ValueError('未知观察方向')
        rd.view_perspective='ORTHO'
        rd.view_rotation=Vector(ANGLES[r['view']]).to_track_quat('Z','Y')
    if 'position' in r or 'target' in r:
        if 'view' in r or 'frame' in r:raise ValueError('精确取景不能与方向取景混用')
        position=Vector(vec3(r.get('position')))
        target=Vector(vec3(r.get('target')))
        delta=position-target
        if delta.length<.0001:raise ValueError('机位与目标不能相同')
        rd.view_perspective='PERSP'
        rd.view_location=target
        rd.view_rotation=delta.to_track_quat('Z','Y')
        rd.view_distance=delta.length
    if 'frame' in r:
        if r['frame'] not in ('selection','all'):raise ValueError("取景范围应为 all 或 selection")
        candidates=[o for o in obs.values() if o.visible_get(viewport=space) and
                    (r['frame']=='all' or o.select_get()) and o.type not in ('LIGHT','CAMERA','EMPTY')]
        points=[o.matrix_world@Vector(c) for o in candidates for c in o.bound_box]
        if not points:raise ValueError('取景范围没有可见模型')
        mn=Vector([min(p[i] for p in points) for i in range(3)])
        mx=Vector([max(p[i] for p in points) for i in range(3)])
        rd.view_location=(mn+mx)*.5
        if rd.view_perspective=='CAMERA':rd.view_perspective='PERSP'
        rd.view_distance=max(.001,(mx-mn).length*1.5)
        rd.update()
        distance=rd.view_distance
        # 保留十分之一画面留白。透视机位需检查近端顶点的齐次坐标。
        inv=rd.view_rotation.inverted()
        proj=rd.window_matrix
        distance=0.
        for p in points:
            v=inv@(p-rd.view_location)
            k=max(abs(v[0]*proj[0][0]),abs(v[1]*proj[1][1]))/.86
            distance=max(distance,k*rd.view_distance if rd.view_perspective=='ORTHO' else k+v.z)
        rd.view_distance=max(.001,distance)
    rd.update()


def _select(ids,obs):
    if not isinstance(ids,list) or len(ids)>100 or any(k not in obs or obs[k].hide_select or not obs[k].visible_get() for k in ids):
        raise ValueError('选区必须是最多 100 件可见、可选的物件')
    for o in list(bpy.context.selected_objects):o.select_set(False)
    for key in ids:obs[key].select_set(True)
    bpy.context.view_layer.objects.active=obs[ids[-1]] if ids else None


from collections import OrderedDict
_marks=OrderedDict()

def bookmark(doc,obs,space):
    # 拖动、切稿或切换场景后，同一帧读取时视口可能还保留着上一帧的矩阵。
    space.region_3d.update()
    token=uuid.uuid4().hex
    values=_save(space)
    values.extend((space,k,getattr(space,k)) for k in ('lens','clip_start','clip_end'))
    _marks[token]=(doc.project_uid,space.as_pointer(),values,
                   [o.get('qx_id') for o in bpy.context.selected_objects if o.get('qx_id')],
                   bpy.context.active_object.get('qx_id') if bpy.context.active_object else None)
    while len(_marks)>64:_marks.popitem(last=False)
    return dict(info(doc,obs,space),bookmark=token)

def dispatch(doc,obs,r,actor):
    from .. import command
    if r['cmd']=='selection_set':
        return command(dict(r,cmd='pick_select',by='ids' if r.get('ids') else 'clear'),actor=actor)
    if bpy.app.background:raise ValueError('请在有三维视图的工坊窗口中使用镜头命令')
    window,area,region,space=live.viewport()
    if window.scene!=bpy.context.scene:raise ValueError('当前稿与视口不一致')
    engine=picking.frames.engine()
    cmd=r['cmd']
    if cmd=='viewport_get':return bookmark(doc,obs,space)
    if cmd=='viewport_restore':
        mark=_marks.get(r.get('bookmark'))
        if not mark or (doc.project_uid,space.as_pointer())!=mark[:2]:raise ValueError('镜头与当前稿件或视图不符')
        with bpy.context.temp_override(window=window,area=area,region=region):
            _restore(space,mark[2])
            missing=[k for k in mark[3] if k not in obs or not obs[k].visible_get()]
            _restore_selection(([obs[k] for k in mark[3] if k not in missing],obs.get(mark[4])))
            area.tag_redraw()
        return dict(info(doc,obs,space),missing=missing)
    if cmd=='viewport_navigate':
        if r.get('sessionId')!=engine.session:raise ValueError('取景会话已更换，请重新截图')
        return engine.navigate(r)
    if cmd=='viewport_pick':
        request=dict(r,cmd='pick_surface')
        if r.get('fallbackToGround'):
            request.setdefault('plane',dict(origin=[0,0,doc.settings.get('groundHeight',0.)],normal=[0,0,1]))
        return command(request,actor=actor)
    if cmd=='viewport_capture' and not FRAMING.intersection(r):
        return engine.snapshot(r)
    state=_save(space)
    before=([o for o in bpy.context.selected_objects],window.view_layer.objects.active)
    temporary=cmd=='viewport_capture'
    keep=False
    image=None
    with bpy.context.temp_override(window=window,area=area,region=region):
        try:
            if 'selectIds' in r:
                _select(r['selectIds'],obs)
            change(r,obs,space,temporary)
            if temporary:
                image=engine.snapshot(dict(r,force=True))
                image['temporary']=True
                image['framing']=info(doc,obs,space)
                if actor=='user':
                    path=WORK/'看图'/('试光_'+uuid.uuid4().hex+'.png')
                    atomic_write(path,base64.b64decode(image['png']))
                    bpy.context.scene.qx.last_picture=str(path)
                    image.update(picture=str(path),message='已拍一张，原稿镜头和照明保留')
                return image
            if 'selectIds' in r:
                _restore_selection(before)
                command(dict(cmd='pick_select',by='ids' if r['selectIds'] else 'clear',ids=r['selectIds']),actor=actor)
            keep=True
            return info(doc,obs,space)
        finally:
            if not keep:
                if 'selectIds' in r:_restore_selection(before)
                _restore(space,state)
                # 试光后 flush 本次临时选区和摄影棚产生的更新。旧图只接受复原成功后的真实视口。
                window.view_layer.update()
                if image:
                    engine.signature=engine.state_key(window,space,region)
                    engine._temporary=True
            area.tag_redraw()


def _restore_selection(saved):
    for o in list(bpy.context.selected_objects):o.select_set(False)
    for o in saved[0]:o.select_set(True)
    bpy.context.view_layer.objects.active=saved[1]


def render_pixels(width,height,view,projection,window,space,params):
    """与原视口投影一致的独立 Cycles 拍摄，复制求值网格并保留其材质。"""
    from ..preview import render,atmosphere
    shown=[o for o in window.view_layer.objects if o.visible_get(view_layer=window.view_layer,viewport=space)]
    stage=atmosphere.current(shown)
    preset=params.get('atmosphere')
    if preset and preset not in ('studio','daylight','sunset','night'):raise ValueError("未知的试光方案")
    WORK.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=WORK) as folder:
        batches=list(render.snapshot(shown))
        with render.studio() as (scene,owned):
            for mesh,matrix,name,key in batches:
                obj=bpy.data.objects.new(name,mesh)
                scene.collection.objects.link(obj)
                obj.matrix_world=matrix
            cam=render.create_camera()
            cam.matrix_world=view.inverted()
            data=cam.data
            data.sensor_fit='HORIZONTAL'
            data.clip_start=space.clip_start
            data.clip_end=space.clip_end
            if abs(projection[3][3])<.5:
                data.type='PERSP'
                data.lens=data.sensor_width*abs(projection[0][0])*.5
                data.shift_x=projection[0][2]*.5
                data.shift_y=projection[1][2]*.5*height/width
            else:
                data.type='ORTHO'
                data.ortho_scale=2/abs(projection[0][0])
                data.shift_x=-projection[0][3]*.5
                data.shift_y=-projection[1][3]*.5*height/width
                # 正交视口也显示观察点后面的几何，沿视线后移而不改变投影。
                cam.location+=cam.matrix_world.to_quaternion()@Vector((0.,0.,space.clip_end))
                data.clip_end=2.1*space.clip_end
            scene.camera=cam
            scene.render.engine='CYCLES'
            scene.cycles.samples=4
            scene.cycles.device='CPU'
            scene.cycles.max_bounces=3
            scene.cycles.use_denoising=True
            scene.render.threads_mode='FIXED'
            scene.render.threads=2
            scene.render.resolution_x=width
            scene.render.resolution_y=height
            scene.render.resolution_percentage=100
            scene.render.image_settings.file_format='PNG'
            scene.render.image_settings.color_mode='RGBA'
            scene.render.filepath=str(Path(folder)/'view.png')
            if preset:
                atmosphere.illuminate(scene,owned,stage,preset=preset,sky_resolution=512)
            else:
                if window.scene.world:
                    scene.world=window.scene.world.copy()
                    owned.append(scene.world)
                for original in shown:
                    if original.type=='LIGHT':
                        lamp=bpy.data.objects.new(original.name,original.data.copy())
                        scene.collection.objects.link(lamp)
                        lamp.matrix_world=original.matrix_world.copy()
            if 'FINISHED' not in bpy.ops.render.render(scene=scene.name,write_still=True):
                raise ValueError('没有拍到渲染图')
            img=bpy.data.images.load(scene.render.filepath,check_existing=False)
            owned.append(img)
            img.colorspace_settings.name='Non-Color'
            buf=np.empty(width*height*4,dtype=np.float32)
            img.pixels.foreach_get(buf)
            return (np.clip(buf,0,1)*255+.5).astype('uint8').tobytes()
