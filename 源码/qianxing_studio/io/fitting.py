"""单色封闭网格拟合。沿用旧工作台拟合的主轴、最小二乘圆球和双向残差，
提灯的封闭性和八角盒检查。以本机原件实际网格核验，不调用旧 mesh_ops。
"""
from itertools import combinations,product
import numpy as np
from mathutils.bvhtree import BVHTree
from ..assets import native
from ..protocol import get_primitive_spec

# 世界米。限制最差采样距离，同时限制距离相对最小外形尺寸的比例。
_LIMITS={'high':(.00035,.00075),'balanced':(.005,.009),'light':(.012,.02)}

def _closed(v,f):
    """每道边恰好双向一次，Euler 为 2，单壳无反面、凹槽和孤立点。"""
    n=len(v)
    if len(f)!=2*n-4 or len(np.unique(f))!=n:return False
    # 将每道边编码为起点、终点，检查正反向配对。
    edges=np.concatenate((f[:,[0,1,2]],f[:,[1,2,0]],f[:,[2,0,1]]))
    ids=edges[:,0]*n+edges[:,1]
    rev=edges[:,1]*n+edges[:,0]
    a,b=np.argsort(ids),np.argsort(rev)
    if not np.array_equal(ids[a],rev[b]) or np.any(np.diff(ids[a])==0):return False
    verts=v-v.mean(0)
    p,q,r=verts[f].transpose(1,0,2)
    normals=np.cross(q-p,r-p)
    lens=np.linalg.norm(normals,axis=1)
    if np.any(lens<1e-12):return False
    normals/=lens[:,None]
    if (np.einsum('ij,ij->i',normals,p)<=0).any():return False
    # 所有二面角都必须凸或共面。不能把带凹槽的表面换成实心件。
    d=verts[edges[b,2]]-verts[edges[a,0]]
    if (np.einsum('ij,ij->i',normals[a%len(f)],d)>2.e-6*max(1.,np.ptp(verts,axis=0).max())).any():return False
    connected={0}
    adj=[[] for _ in range(n)]
    for u,w,_ in edges.tolist():adj[u].append(w)
    stack=[0]
    while stack:
        for j in adj[stack.pop()]:
            if j not in connected:connected.add(j);stack.append(j)
    return len(connected)==n

def _frame(center,axes):
    m=np.eye(4)
    m[:3,:3]=axes
    m[:3,3]=center
    return m

def _boxes(v):
    if len(v)!=8:return
    for vectors in combinations(v[1:]-v[0],3):
        a=np.asarray(vectors).T
        normal=a/np.linalg.norm(a,axis=0)
        if np.max(abs(normal.T@normal-np.eye(3)))>3e-6:continue
        corners=v[0]+np.asarray(list(product((0,1),repeat=3)))@a.T
        distances=np.linalg.norm(corners[:,None]-v[None,:],axis=2)
        if max(distances.min(0).max(),distances.min(1).max())>3e-6:continue
        if np.linalg.det(a)<0:a[:,0]*=-1
        yield 'box',_frame(v.mean(0),a)
        return

def _frames(v):
    yield np.eye(3)
    _,axes=np.linalg.eigh(np.cov(v.T))
    if np.linalg.det(axes)<0:axes[:,0]*=-1
    for k in range(3):
        yield np.roll(np.eye(3),k,axis=1)
        yield np.roll(axes,k,axis=1)

def _polygon_candidates(v,faces):
    """三轴不等比写入顶点后，外接圆和半径筛选会丢失棱。按实际底面环求两个独立尺度。"""
    if len(v) not in (4,6,10):return
    tolerance=max(1.e-7,np.ptp(v,axis=0).max()*2.e-6)
    seen=set()
    for a,b,c in v[faces]:
        n=np.cross(b-a,c-a)
        n/=np.linalg.norm(n)
        z=(v-a)@n
        base=abs(z)<tolerance
        count=int(base.sum())
        if count not in (3,5) or len(v)-count not in (1,count):continue
        if np.ptp(z[~base])>tolerance:continue
        key=base.tobytes()
        if key in seen:continue
        seen.add(key)
        kind=('tri' if count==3 else 'pent')+('_pyramid' if len(v)-count==1 else '_prism')
        try:original=native.indexed(get_primitive_spec(kind)['prefab_id'])[0]
        except FileNotFoundError:continue
        low=original[original[:,2]<0]
        if len(low)!=count:continue
        low=low[np.argsort(np.arctan2(low[:,1],low[:,0]))]
        center=v[base].mean(0)
        top=v[~base].mean(0)
        ring=v[base]-center
        x=ring[0]/np.linalg.norm(ring[0])
        y=np.cross(-n,x)
        ring=ring[np.argsort(np.arctan2(ring@y,ring@x))]
        fit_ring=np.linalg.pinv(low[:,:2]-low[:,:2].mean(0))
        height=(top-center)/np.ptp(original[:,2])
        for i in range(count):
            u,w=fit_ring@np.roll(ring,i,axis=0)
            axes=np.column_stack((u,w,height))
            yield kind,_frame(center-axes@low.mean(0),axes)

def _candidates(v,faces):
    yield from _boxes(v)
    yield from _polygon_candidates(v,faces)
    mean=v.mean(0)
    y=v-mean
    if len(v)>12:
        sol=np.linalg.lstsq(np.column_stack([2*y,np.ones(len(y))]),np.sum(y*y,axis=1),rcond=None)[0]
        rad=np.sqrt(max(0.,sol[3]+sol[:3]@sol[:3]))
        if rad>0 and np.max(abs(np.linalg.norm(y-sol[:3],axis=1)/rad-1))<.07:
            yield 'sphere',_frame(mean+sol[:3],np.eye(3)*(rad*2))
    for axes in _frames(y):
        q=y@axes
        z=q[:,2]
        dz=np.ptp(z)
        if dz<1e-7:continue
        lo=q.min(0)
        hi=q.max(0)
        center=(hi+lo)*.5
        ext=hi-lo
        if ext.min()<1e-7:continue
        unit=(q-center)*2/ext
        if len(v)>12 and np.max(abs(np.linalg.norm(unit,axis=1)-1))<.07:
            yield 'sphere',_frame(mean+axes@center,axes*ext)
        for sign in (1,-1):
            height=(z-z.min())/dz if sign==1 else (z.max()-z)/dz
            base=q[height<1e-5,:2]
            if len(base)<3:continue
            pivot=base.mean(0)
            rad=np.linalg.norm(base-pivot,axis=1)
            contour=base[rad>rad.max()*.85]
            n=len(contour)
            if n<3:continue
            origin=mean+axes@np.r_[pivot,center[2]]
            fr=axes*np.array([1,sign,sign])
            ring=(contour-pivot)*np.array([1,sign])
            tip=np.max(np.linalg.norm(q[height>1-1e-5,:2]-pivot,axis=1))<rad.max()*.05
            if n in (3,5):
                kind=('tri' if n==3 else 'pent')+('_pyramid' if tip else '_prism')
            elif n>=10:
                kind='cone' if tip else 'cylinder'
            else:continue
            diameter=float(2*rad.max())
            if n>=10:
                radius=np.linalg.norm(q[:,:2]-pivot,axis=1)
                eta=abs(radius/(diameter*.5)-(1-height if tip else 1))
                if np.mean(eta)>.25:continue
                yield kind,_frame(origin,fr*np.r_[diameter,diameter,dz])
                # 非均匀缩放时按真实两轴试椭圆截面。
                if np.linalg.norm(center[:2]-pivot)<1e-5:
                    yield kind,_frame(origin,fr*ext)
            if n in (3,5):
                yield kind,_frame(origin,fr*np.r_[diameter,diameter,dz])
            # 选择最接近 -Y 的轮廓边界点，保留原轴。避免等价的旋转在非等比缩放下变成剪切。
            pt=ring[np.argmin(ring[:,1])]
            angle=float(np.arctan2(pt[1],pt[0])+np.pi/2)
            cs,sn=np.cos(angle),np.sin(angle)
            spin=np.array([[cs,-sn,0],[sn,cs,0],[0,0,1]])
            yield kind,_frame(origin,(fr@spin)*np.r_[diameter,diameter,dz])

def _probes(v,f):
    p,q,r=v[f].transpose(1,0,2)
    # 保留所有尖角，双向检查边中点和面内。每道边只取一次。
    mids=[(v[i]+v[j])*.5 for k in range(3)
          for i,j in [(f[:,k],f[:,(k+1)%3])] if len(i)]
    return np.concatenate((v,(p+q+r)/3,*[m[f[:,k]<f[:,(k+1)%3]] for k,m in enumerate(mids)]))

def _distance(target,points,bound):
    d=0.
    for x in points:
        hit=target.find_nearest(x,bound)
        if hit[0] is None:return float('inf')
        d=max(d,hit[3])
    return d

def fit(v,mesh,world,quality):
    """返回 (种类, Blender 世界矩阵, 世界毫米采样最大偏差)，不适合则返回 None。"""
    if len(v)<4 or len(mesh.polygons)<4 or len({p.material_index for p in mesh.polygons})!=1:return
    if not np.isfinite(v).all() or not np.isfinite(world).all():return
    mesh.calc_loop_triangles()
    f=np.asarray([list(t.vertices) for t in mesh.loop_triangles],dtype=np.int64)
    # 导入 GLB 往往按硬边拆点。只合并完全相同的位置。
    v,ix=np.unique(np.asarray(v,dtype=float),axis=0,return_inverse=True)
    f=ix.reshape(-1)[f]
    if len(v)<4 or not _closed(v,f):return
    # 平移到原点附近，避免远离世界原点时 float32 BVH 丢失精度。
    raw=v@world[:3,:3].T
    origin=raw.mean(0)
    raw-=origin
    base=BVHTree.FromPolygons(raw.tolist(),f.tolist(),all_triangles=True)
    probes=_probes(raw,f)
    abs_limit,ratio=_LIMITS[quality]
    threshold=min(abs_limit,ratio*np.ptp(raw,axis=0).min())
    best=None
    unique=set()
    models={}
    for kind,mat in _candidates(v,f):
        key=(kind,mat.round(7).tobytes())
        if key in unique:continue
        unique.add(key)
        m=world@mat
        axes=m[:3,:3]
        sizes=np.linalg.norm(axes,axis=0)
        if sizes.min()<1e-6 or np.max(abs((axes/sizes).T@(axes/sizes)-np.eye(3)))>3e-6:continue
        bound=min(threshold,ratio*sizes.min())
        if kind not in models:
            try:models[kind]=native.indexed(get_primitive_spec(kind)['prefab_id'])
            except FileNotFoundError:continue
        pv,pf=models[kind]
        cand=pv@axes.T+(m[:3,3]-world[:3,3]-origin)
        if np.max(abs(np.stack((cand.min(0)-raw.min(0),cand.max(0)-raw.max(0)))))>bound:continue
        target=BVHTree.FromPolygons(cand.tolist(),pf.tolist(),all_triangles=True)
        d=_distance(target,probes,bound)
        if d>bound:continue
        d=max(d,_distance(base,_probes(cand,pf),bound))
        if d>bound:continue
        best=(kind,m,float(d*1000))
        threshold=d
        if d<1e-6:break
    return best
