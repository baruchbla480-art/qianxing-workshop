"""单部件的锁边精简。仅依赖 NumPy。输入为同一材质、厚度语义、碰撞及归属的米制三角面。

不焊接重合点。开放边、非流形边、绕序异常的接边、显式锁点全部锁住。
贴图接缝应在调用前按 UV 和色界拆点；保护件或不能表达的颜色分布直接保留原件。
仅在局部同向、投影无折叠时移除完整的内部三角扇中心。对同一平面投影，
新旧两组分片线性高度差的极值只可能出现在顶点或两套边的交点。
一遍内不处理共享三角面的第二个中心，避免连锁累积。
可将剩余预算的一部分用于近直角微调，令转换器能把一个面用一件代替两件。
"""
from __future__ import annotations
from collections import defaultdict
from itertools import product
import math
import numpy as np


def _normal(t):
    return np.cross(t[...,1,:]-t[...,0,:],t[...,2,:]-t[...,0,:])


def _unit(a):
    return a/np.maximum(1e-30,np.linalg.norm(a,axis=-1,keepdims=True))


def _corners(t):
    a,b=np.roll(t,1,axis=-2)-t,np.roll(t,-1,axis=-2)-t
    return np.abs(np.sum(_unit(a)*_unit(b),axis=-1))


def _right(t):
    return _corners(t).min(axis=-1)<2.e-7


def _topology(n,faces):
    near=[set() for _ in range(n)]
    fan=[[] for _ in range(n)]
    edges=defaultdict(list)
    for j,(a,b,c) in enumerate(faces.tolist()):
        for x,y,z in ((a,b,c),(b,c,a),(c,a,b)):
            near[x].update((y,z));fan[x].append(j)
            edges[(min(x,y),max(x,y))].append((x,y,z))
    lock=set()
    for edge,ab in edges.items():
        if len(ab)!=2 or ab[0][0]!=ab[1][1]:lock.update(edge)
    return near,fan,edges,lock


def _cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def _error(v,center,axis,bound,new_center,faces):
    # 所有辐条与新对角线，在同一局部平面上求交。水平误差为零，竖向误差逐点计算。
    n=axis
    u=_unit(v[bound[0]]-v[center])
    y=_unit(np.cross(n,u));x=np.cross(y,n)
    loc=(v[np.r_[center,bound]]-v[center])@np.stack([x,y,n],axis=1)
    q=loc[1:]
    b=q[new_center]
    err=0.
    # 旧中心在新面中的投影，及原中心处两张面的高度差。
    hit=False
    for a,c,d in faces:
        A,C,D=(q[i] for i in (a,c,d))
        det=_cross(C-A,D-A)
        if det<=1.e-14:return math.inf
        s=_cross(-A,D-A)/det;t=_cross(C-A,-A)/det
        if min(s,t,1-s-t)>=-1.e-9:
            hit=True
            err=max(err,abs(A[2]+s*(C[2]-A[2])+t*(D[2]-A[2])))
    if not hit:return math.inf
    directions=q-b
    den=_cross(q[:,None,:],directions[None,:,:])
    safe=np.where(abs(den)>1.e-14,den,1.)
    s=_cross(b,directions)[None,:]/safe
    t=_cross(b,q)[:,None]/safe
    hits=(abs(den)>1.e-14)&(s>=0)&(t>=0)&(s<=1)&(t<=1)
    dif=s*q[:,2,None]-b[2]-t*directions[None,:,2]
    return max(err,float(np.max(abs(dif[hits]),initial=0.)))


def _collapse(v,f,locked,eps,maxangle):
    near,fan,edges,border=_topology(len(v),f)
    locked=locked|border
    alive=np.ones(len(f),dtype=bool)
    ids=np.arange(len(f))
    ns=_normal(v[f]);unit=_unit(ns)
    frozen=set()
    limit=math.cos(math.radians(maxangle)*.5)
    candidates=[]
    for i,adj in enumerate(near):
        if i in locked or len(adj)!=len(fan[i]) or not 3<=len(adj)<=16:continue
        axis=_unit(ns[fan[i]].sum(axis=0))
        if min(unit[fan[i]]@axis)<limit:continue
        start=min(adj)
        nxt={}
        for fid in fan[i]:
            a,b,c=f[fid]
            u,w=(b,c) if a==i else (c,a) if b==i else (a,b)
            nxt[u]=w
        ring=[start]
        while len(ring)<len(adj) and ring[-1] in nxt and nxt[ring[-1]] not in ring:
            ring.append(nxt[ring[-1]])
        if len(ring)!=len(adj) or nxt.get(ring[-1])!=start:continue
        # 投影必须只绕中心恰好一圈。重复折返的扇面不允许简化。
        r=_unit((v[ring]-v[i])-((v[ring]-v[i])@axis)[:,None]*axis)
        turns=np.arccos(np.clip((r*np.roll(r,-1,axis=0)).sum(axis=1),-1,1))
        if abs(turns.sum()-2*math.pi)>1.e-6:continue
        prior_right=int(_right(v[f[fan[i]]]).sum())
        best=None
        for j,a in enumerate(ring):
            links=near[i]&near[a]
            if len(links)!=2 or links!={ring[j-1],ring[(j+1)%len(ring)]}:continue
            parts=[(j,k,(k+1)%len(ring)) for k in range(len(ring)) if k!=j and (k+1)%len(ring)!=j]
            model=np.array(ring)[parts]
            tri=v[model]
            nr=_normal(tri)
            n=_unit(nr)
            if np.min(n@axis)<limit:continue
            # 极薄的错误碎片比保留原面代价更大。
            if (np.linalg.norm(nr,axis=1)<1.e-12).any():continue
            err=_error(v,i,axis,ring,j,parts)
            if err>eps+1.e-12:continue
            gain=4+int(_right(tri).sum())-prior_right
            if gain<=0:continue
            rank=(-gain,err,1-float(min(n@axis)),float(np.linalg.norm(v[a]-v[i])),a)
            if best is None or rank<best[0]:best=(rank,model)
        if best:candidates.append((best[0],i,best[1]))
    out=f.copy()
    changed=[]
    added_edges=set()
    for rank,i,model in sorted(candidates,key=lambda row:(row[0],row[1])):
        if i in frozen:continue
        diag={tuple(sorted((int(a),int(b)))) for t in model for a,b in zip(t,np.roll(t,1))
              if b not in near[a]}
        if diag&added_edges:continue
        added_edges.update(diag)
        batch=fan[i]
        out[batch[:-2]]=model;alive[batch[-2:]]=False
        frozen.update(near[i]);frozen.add(i)
        changed.append({'vertex':i,'anchor':int(rank[-1]),'error_mm':float(rank[1])*1000,
                        'from_faces':batch,'to_slots':batch[:-2]})
    return out[alive],ids[alive],changed,border


def _quantized_foot(point,at,b):
    d=point.astype(np.float32)
    if abs(_unit(d-at)@_unit(b-at))<1.95e-7:return d.astype(float)
    # 浮点输出也必须位于可识别的直角内。搜相邻 1 ULP，达不到就放弃。
    opts=np.array([np.nextafter(d,np.float32(-np.inf)),d,
                   np.nextafter(d,np.float32(np.inf))],dtype=float)
    variants=opts[np.array(list(product(range(3),repeat=3))),np.arange(3)]
    cos=np.abs(_unit(variants-at)@_unit(b-at))
    k=np.argmin(cos)
    if cos[k]>=1.95e-7:return None
    return variants[k]


def _quantized_apex(point,b,c):
    # 直角的顶点落在以 BC 为直径的球面上。不平移两个已有边点。
    mid=(b+c)*.5
    t=(mid+_unit(point-mid)*(.5*np.linalg.norm(c-b))).astype(np.float32)
    opts=np.array([np.nextafter(t,np.float32(-np.inf)),t,np.nextafter(t,np.float32(np.inf))],dtype=float)
    q=opts[np.array(list(product(range(3),repeat=3))),np.arange(3)]
    e=np.abs(np.sum(_unit(q-b)*_unit(q-c),axis=1))
    k=e.argmin()
    return None if e[k]>=1.95e-7 else q[k]


def _snap(v,f,locks,epsilon,maxangle):
    if epsilon<=0:return v,[]
    near,fan,edges,border=_topology(len(v),f)
    locked=locks|border
    orig=v[f]
    out=v.copy()
    cosines=_corners(orig)
    normals=_unit(_normal(orig))
    mincos=math.cos(math.radians(maxangle))
    # 圆角的轮廓点与折线上的点也可能位于封闭网格内部。不能只看移动前后法线的差，
    # 还要核对原来相邻面的夹角。只允许整圈都处在同一角度容限内的顶点参与微调。
    slope=math.cos(math.radians(maxangle)*.5)
    for i,ids in enumerate(fan):
        if i in locked or not ids:continue
        normals_at_vertex=normals[ids]
        axis=_unit(normals_at_vertex.sum(0))
        if np.min(normals_at_vertex@axis)<slope:locked.add(i)
    options=[]
    for j,c in enumerate(cosines):
        if c.min()<2.e-7:
            locked.update(f[j].tolist())
            continue
        i=int(c.argmin());a=f[j,i]
        for b,m in ((f[j,i-1],f[j,(i+1)%3]),(f[j,(i+1)%3],f[j,i-1])):
            if m in locked:continue
            axis=_unit(v[b]-v[a])
            delta=(v[m]-v[a])@axis
            if abs(delta)<=epsilon:options.append((abs(delta),j,int(a),int(b),int(m),False))
        b,m=f[j,i-1],f[j,(i+1)%3]
        if a not in locked:
            dist=abs(np.linalg.norm(v[a]-(v[b]+v[m])*.5)-np.linalg.norm(v[b]-v[m])*.5)
            if dist<=epsilon:options.append((dist,j,int(m),int(b),int(a),True))
    changed=[]
    for _,j,a,b,m,apex in sorted(options,key=lambda row:row[:5]):
        if m in locked or _right(out[f[j]]):continue
        # 先前的调整可能已移动三角面的另一角。重新计算垂足。
        ax=_unit(out[b]-out[a])
        foot=v[m]-ax*((v[m]-out[a])@ax)
        point=_quantized_apex(v[m],out[a],out[b]) if apex else _quantized_foot(foot,out[a],out[b])
        if point is None:continue
        size=np.linalg.norm(point-v[m])
        if size>epsilon:continue
        out[m]=point
        ids=fan[m]
        proposed=_unit(_normal(out[f[ids]]))
        if np.min((proposed*normals[ids]).sum(axis=1))<mincos or not _right(out[f[j]]):
            out[m]=v[m]
            continue
        locked.update((a,b,m))
        # 已经恰好为直角的邻面同样锁住，后续不能抵消刚取得的收益。
        for index in np.asarray(ids)[_right(out[f[ids]])]:locked.update(f[index].tolist())
        changed.append({'face':j,'vertex':m,'step_mm':float(size*1000)})
    return out,changed


def simplify_mesh(vertices,triangles,tolerance_mm=.35,max_angle=6,locked=(),*,snap=True):
    """返回 v, f, stats。保留顶点编号。面编号与输入的对应关系见 stats。
    整段位移预算分配给折叠和微调。不接受跨材质或带颜色渐变的整片盲合并。
    """
    v=np.asarray(vertices,dtype=np.float64);f=np.asarray(triangles)
    if v.ndim!=2 or v.shape[1]!=3 or not np.isfinite(v).all() or not len(v):
        raise ValueError('顶点必须是有限的米制 N×3 数组。')
    if (f.ndim!=2 or f.shape[1]!=3 or not len(f) or f.dtype.kind not in 'iu'
            or min(f.flat)<0 or max(f.flat)>=len(v)):
        raise ValueError('三角面索引无效。')
    if not 0<=tolerance_mm<1000 or not 0<max_angle<90:
        raise ValueError('位移或角度容差无效。')
    if np.min(np.linalg.norm(_normal(v[f]),axis=1))<=1.e-14:raise ValueError('存在退化面。')
    locks=set(locked)
    if any(type(x) is bool or int(x)!=x or x<0 or x>=len(v) for x in locks):raise ValueError('锁点越界。')
    orig_right=int(_right(v[f]).sum())
    out,ids,collapse,border=_collapse(v,f.astype(np.int64),locks,tolerance_mm*.001,max_angle*.75 if snap else max_angle)
    peak=max([c['error_mm'] for c in collapse],default=0.)
    rem=(tolerance_mm-peak)*.001 if snap else 0.
    v2,moved=_snap(v,out,locks,rem,max_angle*.25 if collapse else max_angle)
    maxmove=max([c['step_mm'] for c in moved],default=0.)
    final_right=int(_right(v2[out]).sum())
    pin=sorted(locks|border)
    if len(pin) and not np.array_equal(v[pin],v2[pin]):raise AssertionError('受保护点发生位移。')
    slots={int(row):n for n,row in enumerate(ids)}
    for c in collapse:c['to_faces']=[slots[k] for k in c.pop('to_slots')]
    stats={'input_triangles':len(f),'output_triangles':len(out),'original_right':orig_right,
           'final_right':final_right,'pieces_before':2*len(f)-orig_right,'pieces_after':2*len(out)-final_right,
           'locked_boundary_vertices':len(border),'locked_extra_vertices':len(locks-border),
           'max_change_mm_bound':peak+maxmove,'budget_mm':tolerance_mm,'max_angle_deg':max_angle,
           'collapsed':collapse,'adjusted':moved,'retained_slots':ids.tolist()}
    return v2,out,stats
