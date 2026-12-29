"""旧模板稿中的具名相机。保留取景、投影和光圈资料，不切换当前视口。"""
import math
from pathlib import Path
from uuid import uuid4
import bpy
from mathutils import Vector
from ...protocol.math3d import native_to_blender_pos

def add_cameras(pack,cameras):
    for key,cam in cameras.items():
        eye=Vector(native_to_blender_pos(cam['eye']))
        target=Vector(native_to_blender_pos(cam['target']))
        d=bpy.data.cameras.new(cam.get('label',key))
        d.type='ORTHO' if cam.get('projection')=='orthographic' else 'PERSP'
        d.ortho_scale=2.*cam.get('ortho_half_width',5.)
        d.angle=math.radians(cam.get('fov_deg',50.))
        ob=bpy.data.objects.new(d.name,d)
        ob.location=eye
        ob.rotation_euler=(target-eye).to_track_quat('-Z','Y').to_euler()
        pack.add(['camera',key],d.name,ob.matrix_basis,kind='manual',role='camera',group='取景',
                 params=dict(camera=cam,frame=[int(cam.get('width',960)),int(cam.get('height',640))]),
                 metadata=dict(legacy_uid=key),export=False,raw=ob)

def capture(doc,obs,r):
    """用旧相机自身的投影、移轴和姿态取景。临时场景共用实物，不改当前相机或窗口。"""
    from ..transaction import by_id
    from ...config import WORK,filename,checked_path
    part=by_id(doc,r.get('id'))
    ob=obs[part.uid]
    if ob.type!='CAMERA' or not part.source_meta.get('legacy_instance'):
        raise ValueError('请先选中从旧工程迁入的相机')
    frame=part.params.get('frame',(16,9))
    width=r.get('width',1040)
    samples=r.get('samples',8)
    if type(width)!=int or not 256<=width<=4096 or type(samples)!=int or not 1<=samples<=4096:
        raise ValueError('画面宽度应在 256 到 4096，采样应在 1 到 4096')
    height=round(width*frame[1]/frame[0])
    if not 1<=height<=8192:raise ValueError('旧相机画幅无效')
    folder=Path(r.get('folder') or WORK/'看图')/('旧机位_'+uuid4().hex[:10])
    dest=checked_path(folder/(filename(ob.name)+'.png'),{'.png'},write=True)
    dest.parent.mkdir(parents=True)
    scene=bpy.data.scenes.new('工坊 · 旧机位')
    world=bpy.data.worlds.new('旧机位 · 环境光')
    owned=[]
    try:
        scene.world=world
        world.color=(.2,.2,.2)
        if not any(x.type=='LIGHT' and not x.hide_render and x.data.energy>0 for x in obs.values()):
            # 新项目没有灯时，Cycles 只会照到默认世界的暗灰色。共用工坊的日光预览。
            from ...preview.atmosphere import illuminate
            try:
                illuminate(scene,owned,({},[]),preset='daylight')
            finally:
                for temp in scene.objects:owned.extend((temp,temp.data))
        for item in obs.values():scene.collection.objects.link(item)
        scene.camera=ob
        scene.render.engine='CYCLES'
        scene.cycles.samples=samples
        scene.cycles.device='CPU'
        scene.cycles.use_denoising=True
        scene.cycles.max_bounces=4
        scene.render.filepath=str(dest)
        scene.render.image_settings.file_format='PNG'
        scene.render.resolution_percentage=100
        scene.render.resolution_x=width
        scene.render.resolution_y=height
        with bpy.context.temp_override(scene=scene,view_layer=scene.view_layers[0]):
            if 'FINISHED' not in bpy.ops.render.render(write_still=True,scene=scene.name):
                raise ValueError('旧机位未能拍摄')
    finally:
        bpy.data.scenes.remove(scene)
        if not world.users:bpy.data.worlds.remove(world)
        if owned:bpy.data.batch_remove(ids=tuple(owned))
    if hasattr(bpy.context.scene,'qx'):bpy.context.scene.qx.last_picture=str(dest)
    return dict(picture=str(dest),images=[str(dest)],id=part.uid,revision=doc.revision,
                message='旧机位 · '+ob.name,game='没在游戏里看过')
