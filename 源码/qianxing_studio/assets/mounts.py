"""按指定实物重新试贴。只返回整批通过的提案，测量当前求值网格，不写回原素材。"""
import numpy as np
from mathutils import Euler
from ..project import transaction as tx
from . import mount_geometry as ag
from . import settle
from .support_chain import _check_collision
from .contact import TOL


def _pose(part,ob,body):
    if ob.parent or part.parent_uid or ob.constraints or part.link:
        raise ValueError(part.name+' 有父级、约束或联动，不能只贴这一件')
    if any(k<=0 for k in part.scale):raise ValueError(part.name+' 先处理镜像或零缩放')
    # 待测网格已含缩放和修改器。只去掉平移与旋转，保留实物的米制尺寸。
    axis=np.asarray(Euler(part.rotation_euler,'XYZ').to_matrix())
    if not np.allclose(ob.matrix_world.translation,part.location,atol=TOL):
        raise ValueError(part.name+' 的当前姿态与工坊记录不一致')
    return (body.mesh-np.asarray(part.location))@axis


def _hang(part,mesh,host,anchor,explicit):
    key=part.uid
    if any(abs(a)>TOL for a in part.rotation_euler[:2]):
        raise ValueError(key+' 已倾斜，竖挂会覆盖手改，请先处理朝向')
    tip=ag.extract_hanging_tip(mesh.reshape(-1,3))
    yaw=part.rotation_euler[2]
    axis=np.asarray(Euler((0,0,yaw)).to_matrix())
    if not explicit:
        # 偏心挂点随手改后的实际绳头走，避免每次重贴都挪半个挂件。
        anchor=anchor+axis@np.asarray(tip['local_xyz'])
    bvh=host.index().tree
    base=(float(anchor[0]),float(anchor[1]),float(host.lo[2]-.1))
    point,n,face,_=bvh.ray_cast(base,(0,0,1))
    if point is None or n.z>=-TOL:raise ValueError(key+' 绳头上方找不到梁底')
    if explicit and abs(point.z-anchor[2])>.0005:raise ValueError(key+' 指定挂点不在梁底')
    # 梁厚沿法线量。命中相反面才可计算顶盖余量。
    upper,up,_,depth=bvh.ray_cast(point-n*TOL,-n)
    if upper is None or up.dot(n)>=0:raise ValueError(key+' 无法确认梁的实物厚度')
    result=ag.compute_sloped_beam_embed(tuple(n),top_spread_xy_m=tuple(tip['top_spread_xy_m']),
        yaw_rad=yaw,beam_thickness_m=depth+TOL)
    if result['pierces_beam_top'] or result['clamped_for_beam_top'] or result['beam_top_clearance_m']<.005-TOL:
        raise ValueError(key+' 梁太薄，挂件会穿出梁顶')
    center=ag.pin_hanging_origin(tuple(tip['local_xyz']),tuple(point),yaw_rad=yaw,sink_m=result['effective_sink_m'])
    placed=mesh@axis.T+center
    # 实测顶点也不能从梁边漏出，不能只看椭圆近似的中心。
    ceiling=np.unique(placed.reshape(-1,3),axis=0)
    ceiling=ceiling[ceiling[:,2]>=ceiling[:,2].max()-.002]
    for x,y,z in ceiling:
        start=(float(x),float(y),base[2])
        bottom,normal,_,_=bvh.ray_cast(start,(0,0,1))
        if bottom is None or normal.z>=-TOL or bottom.z-z>.003:
            raise ValueError(key+' 顶部有点未接触指定梁底')
        end,outer,_,_=bvh.ray_cast(bottom-normal*TOL,-normal)
        if end is None or outer.dot(normal)>=0 or (np.asarray(end)-[x,y,z])@-np.asarray(normal)<.005-TOL:
            raise ValueError(key+' 顶部有点超出梁厚')
    return placed,list(center),list(part.rotation_euler),dict(route='hanging_tip',tip=tip,anchor=list(point),
             normal=list(n),face=face,beam=result,top_vertices=len(ceiling))


def _feet(part,mesh,host,anchor,slope,explicit,margin):
    key=part.uid
    angles=part.rotation_euler
    if not slope:
        # feet 模式保持手动朝向。垂直落位以当前世界最低点为准。
        mesh=mesh@np.asarray(Euler(angles,'XYZ').to_matrix()).T
    contacts=ag.extract_foot_contacts(mesh.reshape(-1,3))
    bvh=host.index().tree
    if explicit:
        hit,normal,_,_=bvh.find_nearest(tuple(anchor),.0005)
        if hit is None or normal.z<=TOL:raise ValueError(key+' 指定落点不在承托顶面')
    base=np.array([anchor[0],anchor[1],host.hi[2]-contacts['lowest_z_local_m']])
    span=float(np.linalg.norm(np.ptp(mesh.reshape(-1,3),axis=0))+host.hi[2]-host.lo[2]+1)
    result=ag.seat_furniture_on_bvh_bpy(dict(mount_points=dict(floor_contacts=contacts)),tuple(base),bvh,
         [(host.uid,host.uid)]*len(host.mesh),yaw_rad=angles[2] if slope else 0.,
         slope_mode='align_slope' if slope else 'upright',ray_height=span,max_dist=3*span)
    if not result['all_feet_hit']:raise ValueError(key+' 有脚没有落在指定承托面上')
    if result['one_foot_floating'] or result['embedded_foot_count']:
        raise ValueError(f"{key} 脚底高差 {result['max_gap_m']:.5f} 米，试用随坡贴合或换位置")
    if any(f['surface_normal'][2]<=TOL for f in result['foot_contacts']):raise ValueError(key+' 命中背面')
    center=result['origin']
    rotation=result['rotation_xyz_rad'] if slope else list(angles)
    if slope:mesh=mesh@np.asarray(Euler(rotation,'XYZ').to_matrix()).T
    placed=mesh+center
    center_xy,_,_=settle._mass(placed)
    # 取实物最低面与石板的接触边求稳定余量，单底座也可核算，不把整个底面当一个脚心。
    points=np.unique(placed.reshape(-1,3),axis=0)
    touch=[]
    for p in points:
        nearby,n,_,dist=bvh.find_nearest(tuple(p),.0005)
        if nearby is not None and n.z>TOL:touch.append((dist,p,host.uid))
    if not touch:raise ValueError(key+' 实物支点没有贴住')
    result['margin'],result['footprint'],_=settle._balance(key,touch,center_xy[:2],margin)
    result['rotation_xyz_rad']=rotation
    return placed,center,rotation,result


def plan(work,obs,ids,moving,stable,opts):
    items=opts['mounts']
    if opts.get('masses') or opts.get('container') or 'support_graph' in opts:
        raise ValueError('逐件贴合请与载荷、容器和支撑链分开试摆')
    if (not isinstance(items,list) or len(items)!=len(ids) or
        any(not isinstance(r,dict) or set(r)-{'id','mode','anchor','support'} or
            r.get('mode') not in ('feet','slope','hang') for r in items) or {r.get('id') for r in items}!=set(ids)):
        raise ValueError('每件选中实物都需要一条独立的挂点或支脚说明')
    result=[]
    checks=dict(stable)
    for item in items:
        k=item['id']
        host=stable.get(item.get('support'))
        if not host:raise ValueError(k+' 请指定不在本次移动范围内的可见承托物')
        part=work.parts[k]
        mesh=_pose(part,obs[k],moving[k])
        anchor=np.array(tx.vec3(item.get('anchor',part.location),'挂点或落点'))
        explicit='anchor' in item
        if item['mode']=='hang':
            place,center,angles,detail=_hang(part,mesh,host,anchor,explicit)
        else:
            place,center,angles,detail=_feet(part,mesh,host,anchor,item['mode']=='slope',explicit,
                                              opts.get('stability_margin',.001))
        if abs(center[2]-part.location[2])>opts.get('max_drop',100.)+TOL:
            raise ValueError(k+' 超过最大下落距离')
        turn=not np.allclose(angles,part.rotation_euler,rtol=0,atol=1e-7)
        if turn and part.is_locked('rotation'):raise ValueError(k+' 已锁定转角')
        body=settle.Body(k,place)
        for other in checks.values():
            if other is host and item['mode']=='hang':continue
            _check_collision(body,other)
        checks[k]=body
        result.append(dict(id=k,position=center,rotation=np.degrees(angles).tolist(),supports=[host.uid],
                           mode=item['mode'],change_rotation=turn,contact=detail,drop=part.location[2]-center[2]))
    for row in result:
        edits=dict(position=row['position'])
        if row['change_rotation']:edits['rotation']=row['rotation']
        tx.edit(work.parts[row['id']],edits)
    return dict(layout=result,skipped=[],placement=dict(method='实物逐脚与绳头',order=[x['id'] for x in result],
                game_physics_verified=False))
