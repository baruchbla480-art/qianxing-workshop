"""把实际踏面铺成接触盒。只以世界几何选面。三角形的内洞不补成实墙。
支点分带取自 harbor/layout.py @441f40d。去掉旧样板的素材编号依赖，允许任意网格。
"""
from __future__ import annotations
import math
import numpy as np
from .clearance import sightline

UP=np.asarray((0.,0.,1.))
EPS=2e-6
MIN_WALL=2.4


def support_patches(vertices):
    """按底带实测顶点分组。连续底座的离散采样不能推断为脚数。"""
    verts=np.array(vertices).reshape(-1,3)
    points=np.unique(verts[verts[:,2]<=verts[:,2].min()+.025].round(6),axis=0)
    pending=set(range(len(points)));out=[]
    while pending:
        group={min(pending)};pending-=group
        stack=list(group)
        while stack:
            center=points[stack.pop(),:2]
            near={j for j in pending if np.linalg.norm(points[j,:2]-center)<=.14}
            pending-=near;group.update(near);stack.extend(near)
        band=points[sorted(group)]
        low=band[band[:,2]<=band[:,2].min()+.002]
        out.append([*low[:,:2].mean(0),low[:,2].min()])
    return out


def bearing_points(vertices,deck):
    rows=[]
    for point in np.asarray(support_patches(vertices)):
        hit=sightline(deck,point+[0,0,.055],point-[0,0,.6])['first']
        gap=None if hit is None else round(float(point[2]-hit['point'][2])*1000,3)
        rows.append(dict(point=point.tolist(),support=hit['id'] if hit else None,gap_mm=gap,
                         ok=gap is not None and abs(gap)<=8))
    return rows


def _unit(a):
    n=np.linalg.norm(a)
    if n<EPS:raise ValueError('无法确定支撑面的朝向')
    return a/n


def _basis(n):
    tangent=_unit(np.cross(UP if abs(n[2])<.98 else (0.,-1.,0.),n))
    return np.column_stack([tangent,np.cross(n,tangent),n])


def _hull(pts):
    seq=sorted(set(map(tuple,pts)))
    def stack(rows):
        h=[]
        for p in rows:
            while len(h)>=2:
                x,y=h[-2];u,v=h[-1]
                if (u-x)*(p[1]-y)>(v-y)*(p[0]-x)+1e-11:break
                h.pop()
            h.append(p)
        return h[:-1]
    if len(seq)<2:
        return np.array(seq)
    return np.asarray(stack(seq)+stack(reversed(seq)))


def _rectangle(t,n):
    b=_basis(n)
    hull=_hull(t.reshape(-1,3)@b[:,:2])
    if len(hull)<3:
        return None
    edges=np.roll(hull,-1,axis=0)-hull
    slopes=np.arctan2(edges[:,1],edges[:,0])
    folds=np.unique(((slopes+math.pi/4)%(math.pi/2)-math.pi/4).round(7))
    best=math.inf
    result=None
    for a in folds:
        cs,sn=math.cos(a),math.sin(a)
        rot=np.array([[cs,-sn],[sn,cs]])
        box=hull@rot
        area=np.prod(np.ptp(box,axis=0))
        if area<best:
            result=b.copy()
            result[:,:2]=b[:,:2]@rot
            best=area
    return result


def _cuts(vals,tol):
    out=[]
    for val in sorted(vals):
        if not out or val-out[-1][-1]>tol:
            out.append([])
        out[-1].append(val)
    return np.array([np.mean(group) for group in out])


def _cover(mask,xx,yy):
    """分解占用格。每次取水平带，沿相同跨度只合并确实铺满的格。"""
    active={}
    for y,row in enumerate(mask):
        edges=np.flatnonzero(np.diff(np.r_[False,row,False].astype(np.int8)))
        spans=set(zip(edges[::2],edges[1::2]))
        for span in sorted(active.keys()-spans):
            i,j=span
            yield xx[i],xx[j],yy[active.pop(span)],yy[y]
        for span in spans:
            active.setdefault(span,y)
    for (i,j),start in sorted(active.items()):
        yield xx[i],xx[j],yy[start],yy[-1]


def _occupied(tris,xx,yy):
    mask=np.zeros((len(yy)-1,len(xx)-1),bool)
    cx=(xx[1:]+xx[:-1])/2
    cy=(yy[1:]+yy[:-1])/2
    for t in tris:
        x0,y0=t.min(axis=0)-EPS
        x1,y1=t.max(axis=0)+EPS
        ia,ib=cx.searchsorted((x0,x1))
        ja,jb=cy.searchsorted((y0,y1))
        if ib==ia or jb==ja:continue
        x=cx[None,ia:ib];y=cy[ja:jb,None]
        inside=True
        for a,b in zip(t,np.roll(t,-1,axis=0)):
            inside=inside&((b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0])>=-1e-9)
        mask[ja:jb,ia:ib]|=inside
    return mask


def _patches(t,n,spacing):
    mat=_rectangle(t,n)
    if mat is None:return
    local=t@mat
    area=float(np.linalg.norm(np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0]),axis=1).sum()*.5)
    mid=local.mean(axis=(0,1))
    local-=mid
    xy=local[:,:,:2]
    lo=xy.min(axis=(0,1));hi=xy.max(axis=(0,1))
    if min(hi-lo)<=EPS:return
    if abs(np.prod(hi-lo)-area)<max(2e-7,area*2e-6):
        yield mat,mat@mid,hi-lo,0.
        return
    edges=np.roll(xy,-1,axis=1)-xy
    # 只检查外边，内部三角剖分中的对角线不能令直角台阶碎成小格。
    q=np.round(xy/1e-5).astype(np.int64)
    outline={}
    for face,delta in zip(q,edges):
        for a,b,d in zip(face,np.roll(face,-1,axis=0),delta):
            key=tuple(sorted((tuple(a),tuple(b))))
            if key in outline:del outline[key]
            else:outline[key]=d
    square=all(min(abs(d))<1e-5 for d in outline.values())
    axes=[]
    for i in (0,1):
        values=_cuts(xy[:,:,i].ravel(),1e-5)
        if not square:
            regular=np.linspace(lo[i],hi[i],max(2,math.ceil((hi[i]-lo[i])/spacing)+1))
            values=_cuts(np.r_[regular,values] if len(values)<=128 else regular,1e-5)
        axes.append(values)
    xx,yy=axes
    if len(xx)*len(yy)>1_000_000:
        raise ValueError('承托面过大，请先分区或加大弧面采样间隔')
    for x0,x1,y0,y1 in _cover(_occupied(xy,xx,yy),xx,yy):
        center=mid+np.array(((x0+x1)/2,(y0+y1)/2,0.))
        yield mat,mat@center,np.array((x1-x0,y1-y0)),0. if square else spacing


def _components(triangles):
    verts=np.rint(triangles/1e-5).astype(np.int64)
    parent=list(range(len(triangles)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    touching={}
    for i,t in enumerate(verts):
        for v in t:
            key=tuple(v)
            if key in touching:parent[find(i)]=find(touching[key])
            touching[key]=i
    groups={}
    for i in range(len(parent)):
        groups.setdefault(find(i),[]).append(i)
    for k in sorted(groups):
        yield triangles[groups[k]]


def fit(triangles,mode='auto',*,thickness=.16,wall_height=MIN_WALL,spacing=.10):
    """从实测向上的三角面取踏面。墙和栏杆沿实际基脚建立直立挡板。"""
    if mode not in ('auto','floor','step','ramp','wall','rail'):
        raise ValueError('未知碰撞外形')
    for v in (spacing,thickness,wall_height):
        if type(v) not in (int,float) or not math.isfinite(v) or v<=0:
            raise ValueError('承托参数需要有限正数')
    if wall_height<MIN_WALL and mode in ('wall','rail'):
        raise ValueError('挡人的墙至少 2.4 米，请加高')
    t=np.asarray(triangles,dtype=float)
    if t.ndim!=3 or t.shape[1:]!=(3,3) or not len(t) or not np.isfinite(t).all():
        raise ValueError('没有可测量的表面')
    low=t.min(axis=(0,1));high=t.max(axis=(0,1))
    if mode=='auto':
        rect=_rectangle(t,UP)
        ext=np.ptp(t.reshape(-1,3)@rect,axis=0) if rect is not None else high-low
        mode='wall' if min(ext[:2])<min(.55,ext[2]*.36) else 'floor'
    if mode in ('wall','rail'):
        mat=_rectangle(t,UP)
        if mat is None:
            xy=t.reshape(-1,3)[:,:2]
            _,_,vt=np.linalg.svd(xy-xy.mean(axis=0),full_matrices=False)
            direction=np.r_[vt[0],0.]
            mat=np.column_stack([direction,np.cross(UP,direction),UP])
        local=t.reshape(-1,3)@mat
        span=np.ptp(local,axis=0)
        if max(span[:2])<EPS:raise ValueError('墙没有长度')
        span[2]=max(span[2],wall_height,MIN_WALL)
        span[:2]=np.maximum(span[:2],thickness)
        c=(local.min(axis=0)+local.max(axis=0))*.5
        c[2]=low[2]+span[2]*.5
        return [dict(center=mat@c,size=span,axes=mat,walk=False,approx=0.,mode=mode)]
    normal=np.cross(t[:,1]-t[:,0],t[:,2]-t[:,0])
    length=np.linalg.norm(normal,axis=1)
    valid=length>1e-12
    normal[valid]/=length[valid,None]
    heights=(normal*t[:,0]).sum(axis=1)
    planes={}
    for i in np.flatnonzero(valid&(normal[:,2]>.25)):
        n=normal[i]
        if mode=='ramp' and n[2]>.99999:continue
        key=(*np.round(n,5),round(float(heights[i]),5))
        planes.setdefault(key,[]).append(i)
    if not planes:
        raise ValueError('没有向上的斜面' if mode=='ramp' else '没有向上的踏面，请检查法线或改用挡墙')
    pieces=[]
    for indices in sorted(planes.values(),key=lambda idx:heights[idx[0]]):
        n=normal[indices[0]]
        for connected in _components(t[indices]):
            for axes,top,span,error in _patches(connected,n,spacing):
                if min(span)<1e-4:continue
                pieces.append(dict(center=top-n*thickness/2,size=np.r_[span,thickness],
                                   axes=axes,walk=True,approx=error,
                                   mode='ramp' if n[2]<.99999 else mode))
    if not pieces:raise ValueError('踏面太窄，不能生成有效承托')
    return pieces


def obb_overlap(a,b,eps=EPS):
    """十五轴分离测试。返回最小穿入量，贴合或相离返回 0。"""
    A,B=a['axes'],b['axes']
    candidates=np.vstack((A.T,B.T,np.cross(A.T[:,None,:],B.T[None,:,:]).reshape(-1,3)))
    length=np.linalg.norm(candidates,axis=1)
    keep=length>1e-7
    axes=candidates[keep]/length[keep,None]
    depth=abs(axes@A)@(a['size']/2)+abs(axes@B)@(b['size']/2)-abs(axes@(a['center']-b['center']))
    dist=float(depth.min())
    return dist if dist>eps else 0.
