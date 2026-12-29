"""实际表面命中、挂点余量和邻件核对。使用修改器生效后的世界三角面，米，Z 向上。"""
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from ..spatial.clearance import blender_mesh
from ..workshape.forms import numeric
from ..workshape.spatial import place,_edges
from ..protocol.math3d import blender_euler_to_matrix

TOL=2e-5


def _tree(tris,epsilon=0.):
    return BVHTree.FromPolygons(tris.reshape(-1,3).tolist(),
                                np.arange(tris.size//3).reshape(-1,3).tolist(),
                                all_triangles=True,epsilon=epsilon)


def _unit(value):
    v=numeric(value,'射线方向',(3,))
    if np.linalg.norm(v)<1e-7:raise ValueError('方向不能为零')
    return v/np.linalg.norm(v)


def _meshes(work,exclude):
    from ..project import live
    refs=bpy.context.scene.get(live.LINKS,{})
    graph=bpy.context.evaluated_depsgraph_get()
    for part in work.active_parts():
        if part.uid==exclude or part.uid not in refs:continue
        ob=refs[part.uid]
        if (not part.model_visible or not part.export_enabled or part.state=='temp_hidden' or not ob
            or ob.type not in ('MESH','CURVE','SURFACE','META','FONT') or not ob.visible_get()
            or ob.get('qx_preview') or ob.get('qx_shell')):continue
        yield part.uid,ob,graph


def _raycast(work,exclude,options,target):
    support=options.pop('support',None)
    ray=options.pop('ray',None)
    if ray is None and not support:return target,None,None
    if ray is not None:
        if not isinstance(ray,dict) or set(ray)!={'origin','direction'}:
            raise ValueError('射线需要世界坐标 origin 和 direction')
        origin=numeric(ray['origin'],'射线起点',(3,))
        direction=_unit(ray['direction'])
    best=None
    for uid,ob,graph in _meshes(work,exclude):
        if support and support!=uid:continue
        mesh=blender_mesh(ob,graph)['triangles']
        if not len(mesh):continue
        tree=_tree(mesh)
        point,n,i,d=tree.ray_cast(origin,direction) if ray else tree.find_nearest(target)
        if point is None or not ray and d>.002:continue
        if best is None or d<best[0]:
            best=d,uid,np.array(point),np.array(n),tree,mesh
    if best is None:raise ValueError('未命中当前可见原稿的实物表面，请换位置')
    d,uid,point,n,tree,mesh=best
    if ray and n@direction>0:n=-n
    if 'normal' in options and _unit(options['normal'])@n<.999:
        raise ValueError('指定法线与当前命中面不符')
    options['normal']=n.tolist()
    return point.tolist(),uid,(tree,mesh)


def _outside(mesh,target,n):
    """只保留承托平面外侧的几何，裁掉允许嵌入的挂环带和承托件内部。"""
    d=(mesh-target)@n-3*TOL
    outside=(d>0)
    full=outside.all(1)
    pieces=[]
    for tri,dist in zip(mesh[outside.any(1)&~full],d[outside.any(1)&~full]):
        poly=[]
        for i in range(3):
            if (dist[i-1]>0)!=(dist[i]>0):
                poly.append(tri[i-1]+(tri[i]-tri[i-1])*dist[i-1]/(dist[i-1]-dist[i]))
            if dist[i]>0:poly.append(tri[i])
        for j in range(2,len(poly)):pieces.append([poly[0],poly[j-1],poly[j]])
    return np.vstack((mesh[full],np.array(pieces).reshape(-1,3,3)))


def _check_host(pose,world,faces,options,mode,target,host):
    tree,mesh=host
    n=np.asarray(pose['normal'])
    contacts=np.asarray(pose['contacts'])
    if mode=='free':return
    # 同一个网格还可能有第二截横梁、栏板、靠背等，不能只量挂点或跳过整件。
    raised=_outside(mesh,target,n)
    if len(raised):
        issue=_conflict(world[faces],raised,pose['clearance'])
        if issue:raise ValueError(f'与同一承托件上的其他结构{issue}，请挪动或旋转')
    gap=options.get('gap',0.)
    if mode in ('floor','stack','wall'):
        probes=[]
        vertical=mode!='wall'
        for i,v in enumerate(contacts):
            # 在每一只脚自己的位置找承托，防止把平面延伸到孔上。
            direction=np.array([0,0,1.]) if vertical else n
            projected=v-direction*((v-target)@n)/(n@direction)
            origin=projected+direction*.02
            q,_,_,length=tree.ray_cast(origin,-direction,.04)
            if q is None:raise ValueError(f'第 {i+1} 个接触点未落在真实表面上')
            delta=float((v-np.array(q))@n)
            probes.append(dict(index=i,point=v.tolist(),support=list(q),gap=delta))
            if abs(delta-gap)>.015 and options.get('slope_mode') not in ('upright','upright_embed_all'):
                raise ValueError(f'第 {i+1} 个接触点间隙异常，实测 {delta:.4f} 米')
        pose['surface_contacts']=probes
        if vertical:pose['per_foot']=probes
        return
    # 渡口 lamp_fit 的顶带深度和三角边切点；从投影沿真实梁网格探测背面和侧边。
    depth=(target-world)@n
    a,b=_edges(faces,len(world))
    cut=(depth[a]>0)!=(depth[b]>0)
    a,b=a[cut],b[cut]
    cuts=world[a]+(world[b]-world[a])*(depth[a]/(depth[a]-depth[b]))[:,None]
    check=np.unique(np.vstack([world[depth>=-TOL],cuts,contacts]),axis=0)
    top_z=world[:,2].max()
    if np.any(world[depth>TOL,2]<top_z-max(.015,np.ptp(world[:,2])*.05)):
        raise ValueError('灯身会切入斜梁，请移动挂点或旋转')
    tangent=_unit(np.cross(n,np.eye(3)[np.argmin(abs(n))]))
    bitangent=np.cross(n,tangent)
    spare=[]
    for p in check:
        embed=(target-p)@n
        q=p+embed*n
        for direction in (tangent,-tangent,bitangent,-bitangent):
            hit=tree.ray_cast(q+.001*direction+.001*n,-n,.002)
            if hit[0] is None or abs(hit[3]-.001)>.0001:
                raise ValueError('挂点靠近梁边，接触带或切边会露出')
        _,_,_,distance=tree.ray_cast(q-.0001*n,-n)
        if distance is None:raise ValueError('找不到梁的背面，无法确认余厚')
        spare.append(float(distance+.0001-max(embed,0.)))
    if not spare or min(spare)<.005:raise ValueError('灯会穿梁或背面余厚不足 5 毫米')
    pose['beam']=dict(sample_count=len(check),spare=min(spare),embed=float(max(depth)),
                      side_probe=.001)
    pose['warnings']=[w for w in pose['warnings'] if not w.startswith(('未给梁厚','未给梁底边界'))]


def _inside(tree,p,limit):
    if tree.find_nearest(p,TOL)[0] is not None:return False
    direction=_unit([.48,.17,.91])
    for sign in (-1,1):
        start=p
        count=0
        while count<=256:
            hit,_,_,dist=tree.ray_cast(start,sign*direction,limit)
            if hit is None:break
            if dist<TOL:return False
            count+=1
            start=np.array(hit)+sign*direction*(TOL*2)
        if not count%2:return False
    return True


def _segment_clearance(a,b,distance):
    # 顶点到面由 BVH 另算。两条边之间若最近点都在段内，则补测公垂线。
    u=np.roll(a,-1,axis=0)-a
    v=np.roll(b,-1,axis=0)-b
    w=a[:,None,:]-b[None,:,:]
    uu=np.einsum('ij,ij->i',u,u)[:,None]
    vv=np.einsum('ij,ij->i',v,v)[None,:]
    uv=u@v.T
    uw=np.einsum('ijk,ik->ij',w,u)
    vw=np.einsum('ijk,jk->ij',w,v)
    det=uu*vv-uv*uv
    safe=np.where(det>1e-20,det,1.)
    s,t=(uv*vw-vv*uw)/safe,(uu*vw-uv*uw)/safe
    mask=(det>1e-20)&(s>=0)&(s<=1)&(t>=0)&(t<=1)
    if not np.any(mask):return False
    points=(w+s[:,:,None]*u[:,None,:]-t[:,:,None]*v[None,:,:])[mask]
    return float(np.linalg.norm(points,axis=1).min())<distance-TOL


def _conflict(a,b,clearance):
    if (np.any(a.max((0,1))+clearance<=b.min((0,1))+TOL)
        or np.any(b.max((0,1))+clearance<=a.min((0,1))+TOL)):return None
    ta,tb=_tree(a),_tree(b)
    contact=ta.overlap(tb)
    for i,j in contact:
        x,y=a[i],b[j]
        # 地板常横跨立面的无限延伸面。两个实际三角形须互相切入，不能把共边贴合报为穿插。
        for tri,other in ((x,y),(y,x)):
            n=np.cross(tri[1]-tri[0],tri[2]-tri[0])
            d=(other-tri[0])@n
            eps=TOL*np.linalg.norm(n)
            if d.min()>=-eps or d.max()<=eps:break
        else:return '表面相交'
    if clearance>TOL and contact:return '表面间距不足'
    span=float(np.linalg.norm(np.ptp(np.vstack((a,b)).reshape(-1,3),axis=0)))+1.
    for t,tri,mesh in ((ta,b,a),(tb,a,b)):
        lo,hi=mesh.min((0,1)),mesh.max((0,1))
        pts=tri.reshape(-1,3)
        pts=pts[((pts>lo-clearance-TOL)&(pts<hi+clearance+TOL)).all(1)]
        for p in np.unique(pts,axis=0):
            if clearance>TOL and t.find_nearest(p,clearance-TOL)[0] is not None:return '表面间距不足'
            if (p>lo+TOL).all() and (p<hi-TOL).all() and _inside(t,p,span):return '网格内嵌'
    if clearance>TOL:
        # 精确检查临近三角形边，避免只比较物体中心或顶点。
        bmin,bmax=b.min(1),b.max(1)
        for tri in a:
            near=((bmin<=tri.max(0)+clearance)&(bmax>=tri.min(0)-clearance)).all(1)
            for other in b[near]:
                if _segment_clearance(tri,other,clearance):return '两边间距不足'
    # 完全重合的两个闭壳可能不产生 BVH 穿面记录。仍用两套实物独立查内点。
    common=(np.maximum(a.min((0,1)),b.min((0,1)))+np.minimum(a.max((0,1)),b.max((0,1))))/2
    if _inside(ta,common,span) and _inside(tb,common,span):return '重叠'
    if contact:
        for t,tri,mesh in ((ta,b,a),(tb,a,b)):
            p=tri.mean((0,1))
            if _inside(t,p,span) and _inside(_tree(tri),p,span):return '重叠'
    return None


def fit(work,exclude,pts,faces,mode,target,options):
    options=dict(options)
    clearance=float(numeric(options.pop('clearance',0.),'邻件间隙',()))
    if clearance<0:raise ValueError('邻件间隙不能为负')
    if mode=='stack' and not options.get('support') and not options.get('ray'):
        start=numeric(target,'目标位置',(3,))+[0.,0.,.002]
        options['ray']=dict(origin=start.tolist(),direction=[0.,0.,-1.])
    target,uid,host=_raycast(work,exclude,options,target)
    pose=place(pts,mode,target,faces=faces,**options)
    rot=blender_euler_to_matrix(np.radians(pose['rotation']))
    world=(pts*pose['scale'])@rot.T+pose['location']
    pose.update(target=target,support=uid,clearance=clearance,neighbors=[])
    if host:
        _check_host(pose,world,faces,options,mode,np.array(target),host)
    a=world[faces]
    if mode=='stack':
        from .settle import single
        pose['balance']=single(a,host[1],options.get('gap',0.))
        if not pose['balance']['stable']:pose['warnings'].append(pose['balance']['note'])
        if pose['normal'][2]<.999:pose['warnings'].append('倾斜承托面未模拟摩擦与滑动')
    for key,ob,graph in _meshes(work,exclude):
        if key==uid:continue
        ev=ob.evaluated_get(graph)
        m=np.asarray(ev.matrix_world)
        bounds=np.array(ev.bound_box)@m[:3,:3].T+m[:3,3]
        if np.any(bounds.min(0)>world.max(0)+clearance) or np.any(bounds.max(0)<world.min(0)-clearance):continue
        b=blender_mesh(ob,graph)['triangles']
        if not len(b):continue
        issue=_conflict(a,b,clearance)
        pose['neighbors'].append(key)
        if issue:raise ValueError(f'与相邻件 {ob.name} ({key}) {issue}，已取消摆放')
    pose['ok']=not pose['warnings']
    return pose
