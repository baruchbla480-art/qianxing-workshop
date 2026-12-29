"""把实际 Bullet 每帧运动写入独立 Blender 场景，不导入原稿脚本、驱动或动画。"""
import uuid
from pathlib import Path
import bpy
import numpy as np
from mathutils import Matrix,Quaternion
from ..config import WORK,checked_path


def _geometry(source,graph,scene,owner,cache,resources):
    obj=source.evaluated_get(graph)
    # 源稿里的脚本、驱动、对象引用和节点树不进入动画文件。
    # 同一份未变的网格允许共用数据块，保留各个物体的独立关键帧。
    key=(obj.data.as_pointer(),tuple(slot.material.as_pointer() if slot.material else 0
                                     for slot in obj.material_slots))
    mesh=cache.get(key)
    if mesh is None:
        data=obj.to_mesh()
        try:
            mesh=bpy.data.meshes.new(source.name+' · 实物')
            resources['meshes'].append(mesh)
            mesh.from_pydata([v.co[:] for v in data.vertices],[],[tuple(f.vertices) for f in data.polygons])
            for slot in obj.material_slots:
                src=slot.material
                mat=bpy.data.materials.new(src.name if src else '无底色')
                resources['materials'].append(mat)
                if src:mat.diffuse_color=src.diffuse_color[:]
                mesh.materials.append(mat)
            for src,dst in zip(data.polygons,mesh.polygons):
                dst.material_index=src.material_index
                dst.use_smooth=src.use_smooth
            mesh.update()
            cache[key]=mesh
        finally:obj.to_mesh_clear()
    out=bpy.data.objects.new(source.name+' · 下落',mesh)
    resources['objects'].append(out)
    scene.collection.objects.link(out)
    out['source_id']=owner
    out.rotation_mode='QUATERNION'
    world=obj.matrix_world.copy()
    out.matrix_world=world
    reconstructed=Matrix.LocRotScale(out.location,out.rotation_quaternion,out.scale)
    if not np.allclose(np.asarray(reconstructed),np.asarray(world),rtol=1.e-5,atol=1.e-5):
        # 不让剪切矩阵在分解中走样。
        mesh=mesh.copy()
        resources['meshes'].append(mesh)
        mesh.transform(world)
        out.data=mesh
        out.matrix_world=world=Matrix.Identity(4)
    return out,world


def save(obs,moving,fixed,tracks,fps,progress=None,*,emit=False):
    frames=len(tracks)
    if frames<2:raise ValueError('未得到完整的下落动画')
    directory=WORK/'下落动画'
    path=checked_path(directory/(uuid.uuid4().hex+'.blend'),{'.blend'},write=True)
    if path.parent!=directory or path.exists():raise ValueError('请核对动画副本目录')
    resources={k:[] for k in ('objects','meshes','actions','materials')}
    scene=bpy.data.scenes.new('物理下落 · 独立动画')
    try:
        scene.render.fps=fps
        scene.frame_start=1
        scene.frame_end=frames
        scene['description']='逐帧下落，保留求值后的可编辑几何和视口底色，不含原稿贴图、驱动、脚本及游戏逻辑'
        graph=bpy.context.evaluated_depsgraph_get()
        cache={}
        for uid in fixed:_geometry(obs[uid],graph,scene,uid,cache,resources)
        for i,(uid,body) in enumerate(moving.items()):
            if progress:progress(.93+.04*i/len(moving),f'烘焙运动 {i+1}/{len(moving)}')
            ob,original=_geometry(obs[uid],graph,scene,uid,cache,resources)
            base=Matrix(body.axis).to_4x4()
            base.translation=body.center
            local=base.inverted()@original
            prev=None
            first=None
            for n,track in enumerate(tracks[:,i],1):
                pose=Quaternion(track[3:]).to_matrix().to_4x4()
                pose.translation=track[:3]
                world=pose@local
                rot=world.to_quaternion()
                if prev is not None:rot.make_compatible(prev)
                prev=rot
                ob.location=world.translation
                ob.rotation_quaternion=rot
                if first is None:first=world.copy()
                if not ob.keyframe_insert(data_path='location',frame=n):raise ValueError(uid+' 写入位置失败')
                if n==1:resources['actions'].append(ob.animation_data.action)
                if not ob.keyframe_insert(data_path='rotation_quaternion',frame=n):raise ValueError(uid+' 写入旋转失败')
            ob.matrix_world=first
            ob['release_frame']=body.release
            if emit and body.release>1:
                for field in ('hide_render','hide_viewport'):
                    setattr(ob,field,True)
                    ob.keyframe_insert(data_path=field,frame=1)
                    setattr(ob,field,False)
                    ob.keyframe_insert(data_path=field,frame=body.release)
        directory.mkdir(parents=True,exist_ok=True)
        bpy.data.libraries.write(str(path),{scene},compress=True,fake_user=True)
        if not path.is_file() or path.stat().st_size<1024:raise ValueError('下落动画文件未完整生成')
        return dict(path=str(path),frames=frames,fps=fps,animated=list(moving),static=list(fixed),
                    details=scene['description'])
    finally:
        bpy.data.scenes.remove(scene)
        for group in ('objects','meshes','actions','materials'):
            for value in resources[group]:
                if not value.users:getattr(bpy.data,group).remove(value)


def as_project(info,folder):
    """仅在专用后台子进程内用空白工程装入刚烘焙的场景，补齐可播放的工作区。"""
    path=Path(info['path']).resolve()
    if (not bpy.app.background or folder!=WORK or folder!=Path.cwd().resolve() or
            not (folder/'任务.json').is_file() or path.parent!=folder/'下落动画' or
            path.suffix!='.blend' or uuid.UUID(path.stem).hex!=path.stem):
        raise ValueError('只能在独立下落任务内整理动画')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    blank=bpy.context.scene
    with bpy.data.libraries.load(str(path),link=False) as (src,dst):
        if len(src.scenes)!=1:raise ValueError('下落动画场景数量异常')
        dst.scenes=src.scenes
    scene=dst.scenes[0]
    if (not scene or bpy.data.texts or scene.frame_end!=info['frames'] or
            sorted(ob['source_id'] for ob in scene.objects)!=sorted(info['animated']+info['static'])):
        raise ValueError('重新载入的动画与计算结果不符')
    bpy.context.window.scene=scene
    bpy.data.scenes.remove(blank)
    scene.frame_set(1)
    target=path.with_name(uuid.uuid4().hex+'.blend')
    if target.exists():raise ValueError('目标文件已存在')
    result=bpy.ops.wm.save_as_mainfile(filepath=str(target),compress=True,check_existing=True)
    if 'FINISHED' not in result or target.stat().st_size<1024:raise ValueError('保存动画工程失败')
    target.replace(path)
