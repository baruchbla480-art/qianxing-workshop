"""在隔离场景按求值网格做离线刚体排布，只把最终变换写进工坊提案。

对应 Tumblify 1.0 World.step、DropBakeJob、上方开口填充和最终冻结流程。
调用 Blender 内置 Bullet。静物用完整三角网，活动碰撞体可选。
不加载 Box3D、不运行参考脚本，物理参数和轨迹不与 Box3D 混用。
"""
from contextlib import contextmanager
from dataclasses import dataclass
import math
import time

import bpy
from mathutils import Euler, Matrix
import numpy as np

from ..project import transaction as tx
from ..spatial.clearance import blender_mesh
from .contact import TOL, _conflict
from . import emitter
from .settle import Body, _mass, _inside_rim, _section, _enclosed, _hull


FPS=30
SHAPES={'hull':'CONVEX_HULL','box':'BOX','cylinder':'CYLINDER','capsule':'CAPSULE',
        'sphere':'SPHERE','mesh':'MESH'}
RANGES={
    'friction':(.75,0.,1.), 'restitution':(.08,0.,1.), 'linear_damping':(.08,0.,1.),
    'angular_damping':(.18,0.,1.), 'gravity':(9.81,.1,100.), 'margin':(.0006,0.,.05),
    'seconds':(8.,.2,60.), 'substeps':(8,1,64), 'iterations':(20,1,100),
    'settle_frames':(15,3,120), 'seed':(0,0,2147483647),
    'jitter':(0.,0.,180.), 'interval':(0.,0.,10.), 'max_drop':(100.,.0001,1.e6)
}


def settings(ids,options):
    unknown=set(options)-RANGES.keys()-{'collider','masses','container','fill','bake','grab'}-emitter.OPTIONS
    if unknown:raise ValueError('物理下落不支持这些选项 '+str(unknown))
    cfg=dict(collider='hull',masses={},fill=False,container=None)
    cfg.update(options)
    if type(cfg.get('bake',False))!=bool:raise ValueError('另存下落动画需要布尔值')
    if not isinstance(cfg['collider'],str) or cfg['collider'] not in SHAPES:raise ValueError('未识别的活动碰撞体')
    for key,(default,low,high) in RANGES.items():
        v=cfg.setdefault(key,default)
        if type(v) not in (int,float) or type(default) is int and type(v) is not int or not low<=v<=high:
            raise ValueError(f'请核对 {key}，范围 {low} 至 {high}')
    container=cfg['container']
    if container is not None and (not isinstance(container,str) or not container or container in ids):
        raise ValueError('容器必须是未选作下落件的实物')
    if type(cfg['fill']) is not bool or (cfg['fill'] and not container):raise ValueError('自动装筐须先指定容器')
    masses=cfg['masses']
    if (not isinstance(masses,dict) or set(masses)-set(ids)
        or any(type(v) not in (int,float) or not .001<=v<=1.e6 for v in masses.values())):
        raise ValueError('质量仅适用于所选下落件，范围 0.001 至 1000000')
    if cfg['settle_frames']>=FPS*cfg['seconds']:raise ValueError('模拟时间太短，无法判断是否连续稳定')
    emitter.validate(ids,cfg)
    if 'grab' in cfg and (cfg['grab'] not in ids or cfg['grab'] in cfg.get('frozen',[]) or
                         any(cfg.get(k) for k in ('copies','stroke','interval','fill'))):
        raise ValueError('抓拖只支持未冻结且直接下落的活动件')
    return cfg


def _rotation(axis,reference):
    # Blender 单精度矩阵在侧倒接近 90 度时会丢失偏航角。先去掉累积的非正交误差，
    # 再用双精度分解 XYZ，以离原稿最近的一组等价转角写回。
    u,_,v=np.linalg.svd(np.asarray(axis,dtype=np.float64))
    r=u@v
    cy=math.hypot(r[0,0],r[1,0])
    y=math.atan2(-r[2,0],cy)
    if cy>1.e-10:
        x,z=math.atan2(r[2,1],r[2,2]),math.atan2(r[1,0],r[0,0])
    else:
        x,z=math.atan2(-r[1,2],r[1,1]),0.
    possible=np.array([[x,y,z],[x+math.pi,math.pi-y,z+math.pi]])
    shift=(possible-reference+math.pi)%(2*math.pi)-math.pi
    return np.asarray(reference)+shift[np.argmin(np.linalg.norm(shift,axis=1))]


@dataclass
class Moving:
    source:Body
    axis:np.ndarray
    center:np.ndarray
    start:np.ndarray
    initial:np.ndarray
    local:np.ndarray
    release:int
    mass:float
    method:str

    def world(self,pos,axis):
        return self.local@axis.T+pos

    def result(self,part,pose):
        axis=np.array(pose.to_3x3(),dtype=np.float64)
        pos=np.array(pose.translation)
        delta=axis@self.axis.T
        original=np.array(Euler(part.rotation_euler,'XYZ').to_matrix())
        euler=_rotation(delta@original,part.rotation_euler)
        point=pos+delta@(np.array(part.location)-self.center)
        return dict(id=part.uid,position=point.tolist(),rotation=np.degrees(euler).tolist(),
                    center=pos.tolist(),mass=self.mass,mass_method=self.method,
                    drop=float(self.start[2]-pos[2]),release=self.release,
                    start=self.start.tolist(),rotation_change=float(np.degrees(
                        np.arccos(np.clip((np.trace(delta)-1.)*.5,-1.,1.)))))


def _gather(work,obs,ids,cfg):
    graph=bpy.context.evaluated_depsgraph_get()
    fixed={}
    selected={}
    for part in work.active_parts():
        k=part.uid
        ob=obs.get(k)
        if part.parent_uid in ids:raise ValueError('下落会带动挂接子件，须先核对父子关系')
        if (ob is None or ob.type not in ('MESH','CURVE','FONT','SURFACE','META')
            or not ob.visible_get() or not part.model_visible or not part.export_enabled
            or ob.get('qx_shell') or ob.get('qx_preview')):
            if k in ids:raise ValueError(k+' 不是可见的原稿实物')
            continue
        if k in ids:
            if any(part.is_locked(field) for field in ('transform','position','rotation')):
                raise ValueError(k+' 锁定了位置或朝向，不能参与物理下落')
            if ob.rigid_body or ob.constraints or ob.animation_data or ob.mode!='OBJECT':
                raise ValueError(k+' 正受动画、实时刚体、约束或编辑模式控制，无法安全冻结姿态')
        tri=blender_mesh(ob,graph)['triangles']
        if not len(tri) and k not in ids:continue
        (selected if k in ids else fixed)[k]=Body(k,tri)
    if set(selected)!=set(ids):raise ValueError('要下落的实物已变化')
    if cfg['container'] is not None and cfg['container'] not in fixed:raise ValueError('请指定可见的实物容器')
    if not fixed:raise ValueError('没有实际承托面，请先放置地面或容器')
    return selected,fixed


def _spawn(work,ids,cfg,selected,fixed,generated):
    rng=np.random.default_rng(cfg['seed'])
    started={}
    moving={}
    if cfg['fill']:
        basket=fixed[cfg['container']]
        top=basket.hi[2]
        section=_section(basket.mesh,top-max(4*TOL,(top-basket.lo[2])*.005))
        if not len(section):raise ValueError('容器顶端没有可核对的开口')
    for i,k in enumerate(ids):
        part=tx.by_id(work,k)
        source=selected[k]
        center,weight,method=_mass(source.mesh)
        base=np.array(Euler(part.rotation_euler,'XYZ').to_matrix(),dtype=np.float64)
        shape=cfg['collider']
        if shape not in ('hull','mesh'):
            local=(source.mesh-center)@base
            center=center+base@((local.max((0,1))+local.min((0,1)))*.5)
            method+='，代理形体按局部包围中心转动'
            if shape in ('capsule','cylinder'):
                longest=int(np.argmax(np.ptp(local,axis=(0,1))))
                base=np.roll(base,2-longest,axis=1)
        local=(source.mesh-center)@base
        span=np.ptp(local,axis=(0,1))
        if span.min()<1.e-6:raise ValueError(k+' 是无厚度的活动碰撞体，请先添加厚度')
        if cfg['margin']*2>=span.min():raise ValueError(k+' 碰撞余量大于等于半厚度，请降低余量')
        angle=np.deg2rad(rng.uniform(-cfg['jitter'],cfg['jitter'],3))
        initial=np.array(Euler(angle,'XYZ').to_matrix())@base
        start=center.copy()
        if 'stroke' in cfg:
            start[:]=emitter.point(cfg['stroke'],i,len(ids))
        if cfg['fill']:
            rotated=local@initial.T
            xy=np.unique(rotated[:,:,:2].reshape(-1,2),axis=0)
            probes=xy[_hull(xy)]
            extra=cfg['margin']+.0001
            low=basket.lo[:2]-probes.min(0)+extra
            high=basket.hi[:2]-probes.max(0)-extra
            if np.any(high<=low):raise ValueError(k+' 大于容器口，不能装入')
            # 以实物截面筛选投放点，已占位置在更高一层释放。
            best=None
            for attempt in range(48):
                point=rng.uniform(low,high)
                if not _enclosed(section,probes+point):continue
                floor=top
                lo,hi=point+probes.min(0),point+probes.max(0)
                for other in started.values():
                    if (lo<=other.hi[:2]+extra).all() and (hi>=other.lo[:2]-extra).all():
                        floor=max(floor,other.hi[2])
                if best is None or floor<best[0]:best=(floor,point)
                if floor==top:break
            if best is None:raise ValueError(k+' 未找到能通过容器口的投放位置')
            start[:2]=best[1]
            start[2]=best[0]-rotated[:,:,2].min()+max(.05,extra*3)
        spawn=Body(k,local@initial.T+start)
        release=1+round(FPS*i*cfg['interval'])
        for other in (*fixed.values(),*started.values()):
            if other.uid in moving and release>moving[other.uid].release and 'stroke' in cfg:continue
            if _conflict(spawn.mesh,other.mesh,0):
                raise ValueError(f'{k} 下落前已与 {other.uid} 相交，请分开后重试')
        started[k]=spawn
        origin=generated.get(k,k)
        mass=float(cfg['masses'].get(origin,max(.001,min(1.e6,weight))))
        moving[k]=Moving(source,base,center,start,initial,local,release,
                         mass,'指定' if origin in cfg['masses'] else method)
    return moving


def _field_end(last,cfg):
    # 落位采用后只有真实重力和承托。约束撤掉后仍需重新核实连续落稳。
    return last-min(int(cfg['seconds']*FPS*.5),max(1,math.ceil(cfg['seconds']*FPS)-cfg['settle_frames']-1))


@contextmanager
def _world(cfg,last):
    scene=bpy.data.scenes.new('工坊 · 物理试排')
    view=scene.view_layers[0]
    objects,meshes,actions=[],[],[]
    scene.frame_start=1
    scene.frame_end=last
    scene.render.fps=FPS
    scene.gravity=(0.,0.,-cfg['gravity'])
    try:
        with bpy.context.temp_override(scene=scene,view_layer=view):
            if bpy.ops.rigidbody.world_add()!={'FINISHED'}:raise ValueError('当前 Blender 不支持刚体计算')
            world=scene.rigidbody_world
            world.substeps_per_frame=cfg['substeps']
            world.solver_iterations=cfg['iterations']
            world.point_cache.frame_start=1
            world.point_cache.frame_end=last
            if 'magnet' in cfg:
                bpy.ops.object.effector_add(type='HARMONIC',location=cfg['magnet'])
                attractor=view.objects.active
                objects.append(attractor)
                # Blender 的调和场单位与 Box3D 点弹簧不同。强度按工坊刻度，阻尼按百分数。
                attractor.field.strength=cfg['strength']*4
                attractor.field.harmonic_damping=cfg['damping']*.01
                attractor.field.rest_length=0
                end=_field_end(last,cfg)
                for field in ('strength','harmonic_damping'):
                    path='field.'+field
                    attractor.keyframe_insert(data_path=path,frame=max(1,end-8))
                    setattr(attractor.field,field,0.)
                    attractor.keyframe_insert(data_path=path,frame=end)
                actions.append(attractor.animation_data.action)
            def add(triangles,center,axis,body=None):
                vertices,idx=np.unique(triangles.reshape(-1,3),axis=0,return_inverse=True)
                mesh=bpy.data.meshes.new('试排碰撞体')
                meshes.append(mesh)
                mesh.from_pydata(vertices.tolist(),[],idx.reshape(-1,3).tolist())
                mesh.update()
                ob=bpy.data.objects.new('工坊 · 临时刚体',mesh)
                objects.append(ob)
                scene.collection.objects.link(ob)
                ob.location=center
                ob.rotation_mode='QUATERNION'
                ob.rotation_quaternion=Matrix(axis).to_quaternion()
                view.update()
                with bpy.context.temp_override(object=ob,active_object=ob,selected_objects=[ob],
                                               selected_editable_objects=[ob]):
                    if bpy.ops.rigidbody.object_add(type='ACTIVE' if body else 'PASSIVE')!={'FINISHED'}:
                        raise ValueError('无法在临时场景建立碰撞体')
                rb=ob.rigid_body
                rb.collision_shape=SHAPES[cfg['collider']] if body else 'MESH'
                rb.use_margin=True
                rb.collision_margin=cfg['margin']
                rb.friction=cfg['friction']
                rb.restitution=cfg['restitution']
                if body:
                    rb.mass=body.mass
                    rb.use_deactivation=False
                    rb.linear_damping=cfg['linear_damping']
                    rb.angular_damping=cfg['angular_damping']
                    if body.release>1:
                        if 'stroke' in cfg:
                            # 等待发射的副本不能提前挡住已经释放的物件。
                            rb.collision_collections=(False,)*19+(True,)
                            ob.keyframe_insert(data_path='rigid_body.collision_collections',frame=1)
                            rb.collision_collections=(True,)+(False,)*19
                            ob.keyframe_insert(data_path='rigid_body.collision_collections',frame=body.release)
                        rb.kinematic=True
                        ob.keyframe_insert(data_path='rigid_body.kinematic',frame=1)
                        actions.append(ob.animation_data.action)
                        rb.kinematic=False
                        ob.keyframe_insert(data_path='rigid_body.kinematic',frame=body.release)
                return ob
            yield scene,add
    finally:
        collection=scene.rigidbody_world.collection if scene.rigidbody_world else None
        bpy.data.scenes.remove(scene)
        for ob in objects:bpy.data.objects.remove(ob,do_unlink=True)
        for mesh in meshes:
            if not mesh.users:bpy.data.meshes.remove(mesh)
        for action in actions:
            if not action.users:bpy.data.actions.remove(action)
        if collection and not collection.users:bpy.data.collections.remove(collection)


def _near(a,b,gap):
    if np.any(a.lo>b.hi+gap) or np.any(b.lo>a.hi+gap):return False
    return _conflict(a.mesh,b.mesh,gap) is not None


def _check_result(moving,fixed,landed,cfg,results):
    # 检查真实几何，不拿碰撞代理或睡眠标志代替实物接触。
    near={k:[] for k in moving}
    grounded=set()
    threshold=max(.002,cfg['margin']*2.1+.0001)
    for k,a in landed.items():
        for other,b in (*fixed.items(),*landed.items()):
            if other==k:continue
            if other in landed and other<k:continue
            if _conflict(a.mesh,b.mesh,0):raise ValueError(f'{k} 落稳后实物与 {other} 穿插，请增加子步、调整碰撞体或余量')
            if _near(a,b,threshold):
                near[k].append(other)
                if other in landed:near[other].append(k)
                elif not cfg['container'] or other==cfg['container']:grounded.add(k)
    # 排除静止在无关台面上的件、漂浮的互相接触群。
    pending=list(grounded)
    while pending:
        for other in near[pending.pop()]:
            if other in moving and other not in grounded:
                grounded.add(other)
                pending.append(other)
    for k,a in landed.items():
        if k not in grounded:raise ValueError(k+' 未接触真实承托，可能因碰撞代理悬空或未落在指定容器内')
        if cfg['container']:
            basket=fixed[cfg['container']]
            if np.any(a.lo<basket.lo-TOL) or np.any(a.hi>basket.hi+TOL):
                raise ValueError(k+' 超出实物容器，整批保留原位')
            _inside_rim(basket,a)
        results[k].update(near=sorted(near[k]),contact_tolerance=threshold,
                          lowest=float(a.lo[2]),highest=float(a.hi[2]))


def _simulate(work,ids,cfg,moving,fixed,progress=None,obs=None):
    released=max(body.release for body in moving.values())
    last=released+math.ceil(cfg['seconds']*FPS)
    tracks=None
    if cfg.get('bake'):
        if last*len(moving)>250000:
            raise ValueError('预计超过 25 万个物件帧，逐帧生成七条曲线可能耗尽内存，请分批或缩短释放间隔')
        tracks=np.empty((last,len(moving),7),dtype=np.float32)
    with _world(cfg,last) as (scene,add):
        for obstacle in fixed.values():
            center=(obstacle.lo+obstacle.hi)*.5
            add(obstacle.mesh-center,center,np.eye(3))
        objects={k:add(b.local,b.start,b.initial,b) for k,b in moving.items()}
        steady=0
        from .grab import Handle
        handle=Handle(cfg,objects,moving) if 'grab' in cfg else None
        trajectory=[]
        prev={}
        wm=bpy.context.window_manager
        wm.progress_begin(0,last)
        next_update=0.
        try:
            for frame in range(1,last+1):
                emitter.pause_frame(frame,last,progress)
                if handle:handle.step(frame)
                wm.progress_update(frame)
                scene.frame_set(frame)
                if progress and time.monotonic()>=next_update:
                    progress(.35+.55*frame/last,f'下落帧 {frame}/{last}')
                    next_update=time.monotonic()+.08
                graph=bpy.context.evaluated_depsgraph_get()
                poses={k:ob.evaluated_get(graph).matrix_world.copy() for k,ob in objects.items()}
                if tracks is not None:
                    tracks[frame-1]=[(*p.translation,*p.to_quaternion()) for p in poses.values()]
                speed=spin=0.
                for k,pose in poses.items():
                    if not np.isfinite(np.array(pose)).all():raise ValueError(k+' 物理计算发散，请核对尺度和质量')
                    if moving[k].start[2]-pose.translation.z>cfg['max_drop']+TOL:
                        raise ValueError(k+' 超过最大下落距离，整批保留原位')
                    if k in prev:
                        speed=max(speed,(prev[k].translation-pose.translation).length*FPS)
                        # 小角度用双精度旋转矩阵差，避免单精度四元数 acos 在 0 附近跳动。
                        delta=np.array(prev[k].to_3x3())-np.array(pose.to_3x3())
                        spin=max(spin,float(2*np.arcsin(min(1.,np.linalg.norm(delta)/math.sqrt(8)))*FPS))
                free_after=_field_end(last,cfg) if 'magnet' in cfg else released
                if not (handle and handle.active) and frame>free_after and speed<.008 and spin<.03:steady+=1
                else:steady=0
                if (frame<=2 or frame==released or frame%max(1,last//24)==0 or
                        steady>=cfg['settle_frames']):
                    trajectory.append(dict(frame=frame,speed=speed,spin=spin,
                        poses=[[round(x,7) for x in (*p.translation,*p.to_quaternion())] for p in poses.values()]))
                prev=poses
                if steady>=cfg['settle_frames']:break
            else:raise ValueError(f'模拟结束仍未连续落稳，最大平移速度 {speed:.4f} 米/秒，转速 {spin:.4f} 弧度/秒。增加时长或阻尼后重试')
        finally:wm.progress_end()
        # 临时矩阵转回原稿支点，保持原始缩放、表面和网格。
        landed={k:Body(k,body.world(np.array(poses[k].translation),np.array(poses[k].to_3x3())))
                for k,body in moving.items()}
        results={k:body.result(tx.by_id(work,k),poses[k]) for k,body in moving.items()}
    if progress:progress(.92,f'第 {frame} 帧落稳，复查实物接触')
    _check_result(moving,fixed,landed,cfg,results)
    if all(abs(row['drop'])<TOL and row['rotation_change']<.01
           and np.linalg.norm(np.array(row['position'])-tx.by_id(work,k).location)<TOL for k,row in results.items()):
        raise ValueError('物件已经落稳，没有可采用的姿态变化')
    animation={}
    if tracks is not None:
        from . import motion
        animation['animation']=motion.save(obs,moving,fixed,tracks[:frame],FPS,progress,emit=bool(cfg.get('copies')))
    for k,row in results.items():
        tx.edit(tx.by_id(work,k),dict(position=row['position'],rotation=row['rotation']))
    return dict(layout=list(results.values()),skipped=[],
                placement=dict(warnings=[],method='Blender 刚体，实物复查，采用后只保留落稳姿态',
                    engine='Bullet',fps=FPS,steps=frame,stable_frames=steady,options=cfg,
                    sample_order=list(ids),sample_format='世界重心 XYZ 与四元数 WXYZ',
                    trajectory=trajectory,grab_events=handle.events if handle else [],**animation))


def plan(work,obs,ids,options,*,progress=None):
    cfg=settings(ids,options)
    if 'grab' in cfg and not progress:raise ValueError('请用后台任务抓拖')
    ids,generated=emitter.prepare(work,ids,cfg)
    if generated:obs={**obs,**{k:obs[src] for k,src in generated.items()}}
    if progress:progress(.25,'读取实物和承托面')
    selected,fixed=_gather(work,obs,ids,cfg)
    if progress:progress(.28,f'核对 {len(ids)} 件的投放位置')
    missing=set(cfg.get('frozen',()))-fixed.keys()
    if missing:raise ValueError('冻结件必须是可见实物 '+str(sorted(missing)))
    moving=_spawn(work,ids,cfg,selected,fixed,generated)
    if progress:progress(.32,'建立刚体和碰撞面')
    result=_simulate(work,ids,cfg,moving,fixed,progress,obs)
    for row in result['layout']:
        if generated:row['emittedFrom']=generated[row['id']]
    result['skipped']=[dict(id=k,reason='本次冻结为静态碰撞体') for k in cfg.get('frozen',())]
    return result


class Computed(dict):
    """只有本地任务能附上已算好的姿态，外部 JSON 不接受该字段。"""
    def apply(self,work):
        rows=self.result['layout']
        cfg=settings(self['ids'],self['options'])
        ids,_=emitter.prepare(work,self['ids'],cfg,rows)
        if [r['id'] for r in rows]!=ids or self.result['placement']['options']!=cfg:
            raise ValueError('落稳姿态与发起的任务不符')
        for row in rows:
            tx.edit(tx.by_id(work,row['id']),dict(position=row['position'],rotation=row['rotation']))
        return {k:self.result[k] for k in ('layout','placement','skipped')}


def snapshot(doc,request,actor):
    from ..project.fingerprint import _digest
    ctx=bpy.context
    sc=ctx.scene
    if ctx.mode!='OBJECT' or 'qx_return' in sc:
        raise ValueError('请先回到物体模式的原稿再试排')
    if request['kind']!='physics' or request.get('preview_only') is not True:
        raise ValueError('后台排布仅限物理下落预演，请传 kind=physics 和 preview_only=true')
    if actor!='user':
        if not request.get('op_id','').strip() or 'project' not in request or 'revision' not in request:
            raise ValueError('请先读稿，在 request 中提供 project、revision 和 op_id')
    if request.get('project',doc.project_uid)!=doc.project_uid or request.get('revision',doc.revision)!=doc.revision:
        raise ValueError('稿件或版本已变化，请重新读稿')
    ids=request['ids']
    if not isinstance(ids,list) or not 1<=len(ids)<=400:raise ValueError('物理下落每次选择 1 至 400 件')
    if len(set(ids))!=len(ids) or not all(k in doc.parts for k in ids):
        raise ValueError('请选择稿内可移动的零件，每件只列一次')
    settings(ids,request['options'])
    # 除版号外再核对同版分叉、临时隐藏和授权范围。只读查询不写回原稿。
    return _digest([sc.as_pointer(),ctx.view_layer.as_pointer(),doc.project_uid,doc.revision,
                    [p.to_dict() for p in doc.active_parts()],sc.frame_current,
                    sc.get('qx_edit_limit') if actor!='user' else None,
                    sorted(ob.name for ob in ctx.view_layer.objects if ob.visible_get()),
                    sorted(ob.name for ob in ctx.view_layer.objects if ob.select_get())
                    if request.get('selected_only') else None])


def complete(job,result):
    from ..project import live
    from ..bridge import api
    from contextvars import Context
    request=Computed(job['_physics'])
    actor=job['_actor']
    doc,_,manual=live.sync(persist=False)
    if (manual or snapshot(doc,request,actor)!=job['_snapshot'] or
            (result['project'],result['revision'])!=(job['project'],job['revision'])):
        raise ValueError('物理下落期间稿件或范围已变化，请重新试排')
    request.result=result
    # 用发起者身份走原来的限制、联动、提案和实算入口。不能继承轮询者的权限。
    offer=Context().run(api.run_request,request,actor)
    if not offer.get('proposal'):raise ValueError('当前任务没有可试摆的变化')
    if request['options'].get('bake'):
        info=offer['placement']['animation']
        offer['message']+=' · 另存下落动画 '+info['path']
    if actor=='user':bpy.context.scene.qx.status=offer['message']
    return dict(offer,computed='asset_layout')

