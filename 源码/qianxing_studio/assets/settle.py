"""多件静态下落。保留实物姿态，按世界三角面求竖直扫掠的第一次接触，再校验载荷。
参考 Tumblify 的 SurfacePicker、静态 mesh collider、DropBakeJob 的分次落下流程。
这里不加载原生 DLL，不施加翻滚或弹跳，实体在接受提案前保持原样。
"""
import math
import numpy as np
import bpy
from ..project import transaction as tx
from ..spatial.clearance import blender_mesh
from .contact import _tree,_conflict,TOL


def _cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def _hull(points):
    # XY 凸包保留原始接触点索引，便于向对应的下层物体传递载荷。
    ids=sorted({tuple(p[:2]):i for i,p in enumerate(points)}.values(),key=lambda i:tuple(points[i,:2]))
    def chain(order):
        indices=[]
        for i in order:
            while len(indices)>=2 and _cross(points[indices[-1]]-points[indices[-2]],points[i]-points[indices[-1]])<=1.e-11:
                indices.pop()
            indices.append(i)
        return indices[:-1]
    return chain(ids)+chain(reversed(ids))


def _mass(tri):
    allpts=tri.reshape(-1,3)
    origin=(allpts.min(0)+allpts.max(0))/2
    shifted=tri-origin
    v=np.einsum('ij,ij->i',shifted[:,0],np.cross(shifted[:,1],shifted[:,2]))
    signed=v.sum()
    # UV 接缝会把一个顶点拆成多个索引。按世界位置核对闭合和朝向，再使用体积分。
    _,ids=np.unique(allpts.round(7),axis=0,return_inverse=True)
    idx=ids.reshape(-1,3)
    edges=np.c_[idx.ravel(),np.roll(idx,-1,axis=1).ravel()]
    edges=edges[edges[:,0]!=edges[:,1]]
    oriented=np.unique(edges,axis=0)
    closed=(len(oriented)==len(edges) and np.array_equal(oriented,np.unique(edges[:,::-1],axis=0)))
    if closed and abs(signed)>1.e-12:
        c=origin+np.sum(shifted.sum(1)*v[:,None],axis=0)/(4*signed)
        if np.all(c>=allpts.min(0)-TOL) and np.all(c<=allpts.max(0)+TOL):
            return c,float(abs(signed)/6),'均匀实体估算'
    area=np.linalg.norm(np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]),axis=1)
    if area.sum()<=1.e-12:raise ValueError('没有可承托的非退化表面')
    return np.average(tri.mean(1),axis=0,weights=area),float(area.sum()/2),'薄壳估算'


def _edges(tris):
    p=tris.reshape(-1,3)
    q=np.roll(tris,-1,axis=1).reshape(-1,3)
    i=(p[:,0]<q[:,0])|((p[:,0]==q[:,0])&(p[:,1]<q[:,1]))
    return np.unique(np.vstack((np.c_[p[i],q[i]],np.c_[q[~i],p[~i]])),axis=0)


class Body:
    def __init__(self,uid,mesh):
        if not len(mesh) or not np.isfinite(mesh).all():raise ValueError(uid+' 缺少有效三角面')
        self.uid=uid
        self.mesh=mesh
        self.lo=mesh.min((0,1))
        self.hi=mesh.max((0,1))
        self.tree=None
    def index(self):
        if self.tree is None:
            self.tree=_tree(self.mesh)
            self.points=np.unique(self.mesh.reshape(-1,3),axis=0)
            self.edges=_edges(self.mesh)
        return self


def _contacts(moving,static,limit):
    """两面投影的高度差分段线性。极值出现在顶点投影或两条投影边的交点。"""
    if (np.any(moving.hi[:2]<static.lo[:2]-TOL) or np.any(static.hi[:2]<moving.lo[:2]-TOL)
        or static.lo[2]>moving.hi[2]+TOL or moving.lo[2]-static.hi[2]>limit+TOL):return []
    a,b=moving.index(),static.index()
    if _conflict(a.mesh,b.mesh,0):raise ValueError(f'{a.uid} 下落前已与 {b.uid} 相交')
    result=[]
    for src,dst,sign in ((a,b,-1),(b,a,1)):
        mask=((src.points[:,:2]>=dst.lo[:2]-TOL)&(src.points[:,:2]<=dst.hi[:2]+TOL)).all(1)
        direction=(0.,0.,sign)
        for p in src.points[mask]:
            hit,_,_,dist=dst.tree.ray_cast((p[0],p[1],p[2]-sign*TOL),direction,limit+3*TOL)
            if hit is not None:result.append((max(0.,dist-TOL),p if sign>0 else np.asarray(hit),static.uid))
    # 细梁十字相交时，双方都可能没有顶点投在对方上方。
    e=b.edges
    low=np.minimum(e[:,:2],e[:,3:5])
    high=np.maximum(e[:,:2],e[:,3:5])
    for edge in a.edges:
        p,q=edge[:3],edge[3:]
        d=q-p
        candidates=e[((low<=np.maximum(p,q)[:2]+TOL)&(high>=np.minimum(p,q)[:2]-TOL)).all(1)]
        if not len(candidates):continue
        s=candidates[:,:3]
        u=candidates[:,3:]-s
        den=_cross(d,u)
        keep=np.abs(den)>1.e-13
        if not keep.any():continue
        s,u,den=s[keep],u[keep],den[keep]
        t=_cross(s-p,u)/den
        v=_cross(s-p,d)/den
        dz=p[2]+t*d[2]-s[:,2]-v*u[:,2]
        ok=(t>=-1.e-8)&(t<=1+1.e-8)&(v>=-1.e-8)&(v<=1+1.e-8)&(dz>=-TOL)&(dz<=limit+TOL)
        for h,w in zip(dz[ok],s[ok]+u[ok]*v[ok,None]):
            result.append((max(0.,float(h)),w,b.uid))
    return result


def _balance(uid,contacts,center,margin):
    points=np.array([row[1] for row in contacts])
    keys=_hull(points)
    poly=points[keys,:2]
    if len(keys)<3:raise ValueError(uid+' 只有点或线接触，不能确认放稳')
    sides=np.roll(poly,-1,axis=0)-poly
    depth=float((_cross(sides,center-poly)/np.linalg.norm(sides,axis=1)).min())
    if depth<margin-TOL or depth<=1.e-7:
        raise ValueError(f'{uid} 受力中心不在安全承托区内，可用余量 {depth:.5f} 米')
    # 以扇形三角剖分求一组非负支反力。没有假设载荷都落到物件中心。
    for i in range(1,len(keys)-1):
        uv=np.linalg.solve((poly[[i,i+1]]-poly[0]).T,center-poly[0])
        f=[1-uv.sum(),*uv]
        if min(f)>=-1.e-8:
            loads=[(contacts[keys[k]][2],poly[k],float(w)) for k,w in zip((0,i,i+1),f) if w>1.e-9]
            return depth,poly.tolist(),loads
    raise ValueError(uid+' 接触多边形有误，请核对支撑件')


def _positive(v,zero=False):
    return type(v) in (int,float) and math.isfinite(v) and (v>=0 if zero else v>0)


def _section(mesh,z):
    """实际网格与水平截面的相交线段。半开区间让共顶点只归入一侧。"""
    p=mesh
    q=np.roll(p,-1,axis=1)
    cut=(p[:,:,2]<z)!=(q[:,:,2]<z)
    a,b=p[cut],q[cut]
    xy=a[:,:2]+(b[:,:2]-a[:,:2])*((z-a[:,2])/(b[:,2]-a[:,2]))[:,None]
    return xy.reshape(-1,2,2)


def _enclosed(segments,sample):
    # 截面线段作为不可穿越的约束边。剖分会切开交叉线段，外界能绕弯进入的缺口同样能查出。
    from mathutils.geometry import delaunay_2d_cdt
    if not len(segments):return False
    xy=segments.reshape(-1,2)
    lo=np.minimum(xy.min(0),sample.min(0))-1
    hi=np.maximum(xy.max(0),sample.max(0))+1
    frame=[lo,[hi[0],lo[1]],hi,[lo[0],hi[1]]]
    coords=np.vstack((xy,sample,frame))
    cuts=[(i,i+1) for i in range(0,len(xy),2)]
    _,edges,faces,originals,edge_sources,_=delaunay_2d_cdt(coords.tolist(),cuts,[],0,TOL)
    exterior={i for i,keys in enumerate(originals) if any(v>=len(coords)-4 for v in keys)}
    probes={i for i,keys in enumerate(originals) if any(len(xy)<=v<len(coords)-4 for v in keys)}
    # 点图不能穿过墙顶点绕进内部，在三角面之间按无约束边扩展。
    blocked={tuple(sorted(e)) for e,keys in zip(edges,edge_sources) if keys}
    adjacency=[[] for _ in faces]
    previous={}
    todo=[]
    if not probes:return False
    for i,face in enumerate(faces):
        if exterior.intersection(face):todo.append(i)
        for u,v in zip(face,(*face[1:],face[0])):
            edge=tuple(sorted((u,v)))
            if edge in blocked:continue
            other=previous.get(edge)
            if other is None:previous[edge]=i
            else:
                adjacency[i].append(other)
                adjacency[other].append(i)
    seen=set(todo)
    while todo:
        i=todo.pop()
        if probes.intersection(faces[i]):return False
        for j in adjacency[i]:
            if j not in seen:
                seen.add(j)
                todo.append(j)
    return True


def _inside_rim(basket,body):
    # 两种网格共同划分高度，避免分离的上、下两块恰好在中间断开。
    low,high=body.lo[2],body.hi[2]
    heights=np.unique(np.r_[np.clip(basket.mesh[:,:,2],low,high).ravel(),body.mesh[:,:,2].ravel()])
    examined=False
    for a,b in zip(heights,heights[1:]):
        if b-a<=TOL:continue
        z=(a+b)/2
        points=_section(body.mesh,z).reshape(-1,2)
        if not len(points):continue
        examined=True
        if not _enclosed(_section(basket.mesh,z),points[_hull(points)]):
            raise ValueError(body.uid+' 在容器外或容器侧壁有开口，无法确认装入')

    if not examined:raise ValueError(body.uid+' 没有可核对的有效装筐截面')


def single(mesh,support,gap):
    if gap>0:return dict(stable=False,note='已指定离面间隙，未形成直接承托')
    hits=_contacts(Body('待堆叠件',mesh),Body('支撑件',support),.001)
    contacts=[h for h in hits if h[0]<3*TOL]
    if not contacts:raise ValueError('实物没有接触承托面，不能按给定脚点判作已落稳')
    c,_,method=_mass(mesh)
    margin,outline,_=_balance('待堆叠件',contacts,c[:2],0.)
    return dict(stable=True,margin=margin,footprint=outline,center=c.tolist(),method=method)


def plan(work,obs,ids,options):
    unknown=set(options)-{'max_drop','stability_margin','masses','container','support_graph','mounts'}
    if unknown:raise ValueError('不支持的下落选项 '+str(unknown))
    limit=options.get('max_drop',100.)
    margin=options.get('stability_margin',.001)
    masses=options.get('masses',{})
    container=options.get('container')
    if not _positive(limit) or not _positive(margin,True):raise ValueError('下落距离须为正，稳定余量不得为负')
    if not isinstance(masses,dict) or set(masses)-set(ids) or not all(_positive(m) for m in masses.values()):
        raise ValueError('逐件相对质量必须为正且属于本次所选实物')
    graph=bpy.context.evaluated_depsgraph_get()
    moving={}
    stable={}
    for part in work.active_parts():
        k=part.uid
        if part.parent_uid in ids:raise ValueError('下落会影响挂接子件，请先确认组合的拆合范围')
        ob=obs.get(k)
        if (ob is None or ob.type not in ('MESH','CURVE','FONT','SURFACE','META') or not ob.visible_get()
            or not part.model_visible or not part.export_enabled or ob.get('qx_shell') or ob.get('qx_preview')):
            if k in ids:raise ValueError(k+' 不是可见的原稿实物')
            continue
        if k in ids and (part.is_locked('position') or part.is_locked('transform')):
            raise ValueError(k+' 已锁定位置')
        tri=blender_mesh(ob,graph)['triangles']
        if not len(tri) and k not in ids:continue
        (moving if k in ids else stable)[k]=Body(k,tri)
    if set(moving)!=set(ids):raise ValueError('所选下落件已变化')
    if container is not None and (not isinstance(container,str) or container not in stable):
        raise ValueError('容器必须是当前可见、未选为下落件的实物')
    if 'mounts' in options:
        from . import mounts
        return mounts.plan(work,obs,ids,moving,stable,options)
    if 'support_graph' in options:
        from . import support_chain
        return support_chain.plan(work,ids,moving,stable,options)
    order=sorted(ids,key=lambda k:moving[k].lo[2])
    for i,k in enumerate(order):
        for other in order[i+1:]:
            if moving[other].lo[2]>moving[k].hi[2]+TOL:break
            if _conflict(moving[k].mesh,moving[other].mesh,0):
                raise ValueError(f'下落前 {k} 已与 {other} 相交，请先分开')
    details={}
    contacts={}
    weights={}
    notes=[]
    wm=bpy.context.window_manager
    wm.progress_begin(0,len(order))
    try:
        for index,k in enumerate(order):
            wm.progress_update(index)
            body=moving[k]
            hits=[h for other in stable.values() for h in _contacts(body,other,limit)]
            if not hits:raise ValueError(k+' 在给定下落范围内没有接触实物')
            drop=min(row[0] for row in hits)
            if drop>limit+TOL:raise ValueError(k+' 超过最大下落距离')
            contacts[k]=[h for h in hits if h[0]<=drop+3*TOL]
            supports=sorted({h[2] for h in contacts[k]})
            landed=Body(k,body.mesh-[0.,0.,drop])
            for other in stable.values():
                if _conflict(landed.mesh,other.mesh,0):raise ValueError(f'{k} 落座后与 {other.uid} 穿插')
            if container:
                basket=stable[container]
                if (any(s!=container and s not in details for s in supports) or
                    np.any(landed.lo<basket.lo-TOL) or np.any(landed.hi>basket.hi+TOL)):
                    raise ValueError(k+' 未落在指定容器内或高过容器口')
                _inside_rim(basket,landed)
            center,volume,method=_mass(landed.mesh)
            mass=float(masses.get(k,volume))
            weights[k]=[(center[:2],mass)]
            if method=='薄壳估算':notes.append(k+' 重心按薄壳面积估算'+('，建议指定相对质量' if k not in masses else ''))
            stable[k]=landed
            part=tx.by_id(work,k)
            loc=list(part.location)
            loc[2]-=drop
            details[k]=dict(id=k,position=loc,rotation=np.degrees(part.rotation_euler).tolist(),
                            drop=drop,supports=supports,center=center.tolist(),mass=mass,mass_method=method,
                            contacts=[list(v) for v in np.unique(np.asarray([p for _,p,_ in contacts[k]]).round(7),axis=0).tolist()])
    finally:wm.progress_end()
    # 由顶到底检查整摞，防止上层压上去后，底板原本安全的重心移出支承边缘。
    for k in reversed(order):
        w=sum(m for xy,m in weights[k])
        c=sum(xy*m for xy,m in weights[k])/w
        depth,outline,reactions=_balance(k,contacts[k],c,margin)
        details[k].update(loaded_center=c.tolist(),supported_weight=w,margin=depth,footprint=outline)
        for below,xy,ratio in reactions:
            if below in weights:weights[below].append((xy,ratio*w))
    if max(row['drop'] for row in details.values())<TOL:raise ValueError('选中件已经落稳，没有可下落的距离')
    for k in order:
        part=tx.by_id(work,k)
        tx.edit(part,dict(position=details[k]['position']))
    return dict(layout=list(details.values()),skipped=[],placement=dict(warnings=notes,
                method='按底面由低到高竖直下落，保持朝向，不模拟滚动和弹跳'))
