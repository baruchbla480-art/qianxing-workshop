"""BOSL2 attachments.scad, affine.scad, vectors.scad, transforms.scad.
Copyright (c) 2017-2019, Revar Desmera. BSD-2-Clause, see ../../workshape/BOSL2-BSD.txt.
2026-12-29 工坊适配。矩阵乘列向量，角度用度，向量保留 BOSL2 的前后约定。
"""
import math
from numbers import Real
import numpy as np

CTR=np.zeros(3)
RIGHT,BACK,UP=np.eye(3)
FRONT,LEFT,DOWN=-BACK,-RIGHT,-UP
VECTORS=dict(RIGHT=RIGHT,LEFT=LEFT,BACK=BACK,FRONT=FRONT,FWD=FRONT,UP=UP,TOP=UP,
             DOWN=DOWN,BOTTOM=DOWN,BOT=DOWN,CENTER=CTR,CTR=CTR,FORWARD=FRONT)
TWO={'trapezoid','ellipse','rgn_isect','rgn_extent','point2d'}
SURF={'vnf_isect','vnf_extent','rgn_isect','rgn_extent','extrusion_isect','extrusion_extent'}
EPS=1e-9


def number(x):
    if isinstance(x,bool) or not isinstance(x,Real) or not math.isfinite(x):raise ValueError('锚点参数需要有限数')
    return float(x)


def vector(v,*dims):
    if isinstance(v,str) and all(i in VECTORS for i in v.split('+')):
        v=sum((VECTORS[i] for i in v.split('+')),CTR)
    if not isinstance(v,(list,tuple,np.ndarray)) or len(v) not in dims:
        raise ValueError('需要分量数为 '+str(dims)+' 的向量')
    return np.array([number(n) for n in v])


def v3(p):
    a=vector(p,2,3)
    return a if len(a)==3 else np.r_[a,0.]


def unit(x,default=None):
    length=np.linalg.norm(x)
    if length<=EPS:
        if default is not None:return default
        raise ValueError('锚点方向不能为零')
    return x/length


def axis_rot(axis,angle):
    v=unit(v3(axis))
    a=math.radians(number(angle))
    x,y,z=v
    c=math.cos(a)
    return np.eye(3)*c + (1-c)*np.outer(v,v) + math.sin(a)*np.array([[0,-z,y],[z,0,-x],[-y,x,0]])


def zrot(a):return axis_rot(UP,a)
def yrot(a):return axis_rot(BACK,a)


def from_to(src,target,spin=0):
    a,b=unit(v3(src)),unit(v3(target))
    if np.linalg.norm(a-b)<=EPS:
        rot=np.eye(3)
    elif a[2]==0 and b[2]==0:
        rot=zrot(math.degrees(math.atan2(b[1],b[0])-math.atan2(a[1],a[0])))
    else:
        fallback=UP if np.linalg.norm(np.abs(b)-UP)>1e-6 else RIGHT
        w3=b if min(np.linalg.norm(a-b),np.linalg.norm(a+b))>1e-6 else fallback
        angle=math.degrees(math.acos(float(np.clip(a@b,-1,1))))
        rot=axis_rot(np.cross(a,w3),angle)
    return rot if not spin else rot@axis_rot(a,spin)


def signed_spin(normal,src,target):
    n=unit(v3(normal))
    a=unit(src-(src@n)*n)
    b=unit(target-(target@n)*n)
    return math.degrees(math.acos(float(np.clip(a@b,-1,1))))*(-1 if np.cross(a,b)@n<0 else 1)


def transform(rot=None,pos=None):
    m=np.eye(4)
    if rot is not None:m[:3,:3]=rot
    if pos is not None:m[:3,3]=v3(pos)
    return m


def matrix(raw):
    a=np.asarray(raw,dtype=float)
    if a.shape!=(4,4) or not np.isfinite(a).all() or not np.allclose(a[3],[0,0,0,1],atol=EPS,rtol=0):
        raise ValueError('需要 4×4 齐次变换矩阵')
    return a


def named(row):
    if isinstance(row,(list,tuple)):
        if len(row) not in (4,5):raise ValueError('具名锚点需要名称、位置、方向和旋角')
        row=dict(zip(('name','pos','orient','spin','info'),row))
    name=row['name']
    if not isinstance(name,str) or not name:raise ValueError('锚点缺名称')
    if ('rot' in row or 'flip' in row) and ('orient' in row or 'spin' in row):
        raise ValueError('rot/flip 和 orient/spin 不能混用')
    if 'rot' in row:
        m=matrix(row['rot'])
        rot=m[:3,:3]
        if abs(np.linalg.det(rot)-1)>EPS:raise ValueError('具名锚点的 rot 不是旋转矩阵')
        pos=v3(row.get('pos',m[:3,3]))
        d=rot@(DOWN if row.get('flip') else UP)
        if row.get('flip'):rot=axis_rot(rot@BACK,180)@rot
        a=from_to(d,UP)@rot
        spin=math.degrees(math.atan2(a[1,0],a[0,0]))
    else:
        pos=v3(row['pos'])
        d=v3(row.get('orient',UP))
        spin=number(row.get('spin',0))
    return [name,pos,d,spin]+([row['info']] if row.get('info') else [])


def radius(spec,side):
    for key in ('r'+side,'d'+side,'r','d'):
        if spec.get(key) is None:continue
        r=spec[key]
        value=number(r) if isinstance(r,Real) else vector(r,2,3)
        result=value/(2 if key[0]=='d' else 1)
        return result.tolist() if isinstance(result,np.ndarray) else result
    return None


def _overrides(raw):
    # OpenSCAD 允许函数。本地 Python 可传回调，连接只接收可序列化的逐锚点表。
    if callable(raw):return raw
    if isinstance(raw,dict):raw=list(raw.items())
    pairs=[]
    for entry in raw or ():
        if isinstance(entry,dict):
            key=entry['anchor']
            val=[entry.get(k) for k in ('pos','orient','spin','info')]
        else:key,val=entry
        if isinstance(key,str):key=v3(key)
        key=v3(key)
        if not isinstance(val,(tuple,list)) or len(val)>4:raise ValueError('锚点覆盖需按位置、朝向、旋角、信息排列')
        pairs.append((key,list(val)+[None]*(4-len(val))))
    return pairs


def geometry(spec):
    if not isinstance(spec,dict):raise ValueError('geom 需要对象')
    two=spec.get('two_d',False)
    cp=spec.get('cp',[0,0,0])
    if not isinstance(cp,str):cp=v3(cp).tolist()
    common=[cp,v3(spec.get('offset',CTR)).tolist(),[named(a) for a in spec.get('anchors',[])]]
    axis=v3(spec.get('axis',UP)).tolist()
    ov=_overrides(spec.get('override'))
    l=spec.get('l',spec.get('h'))
    extent='extent' if spec.get('extent',True) else 'isect'
    if 'size' in spec:
        sz=vector(spec['size'],2 if two else 3).tolist()
        if two:g=['trapezoid',sz,number(spec.get('size2',sz[0])),number(spec.get('shift',0)),ov]
        else:g=['prismoid',sz,vector(spec.get('size2',sz[:2]),2).tolist(),
                vector(spec.get('shift',[0,0]),2).tolist(),axis,ov]
    elif 'vnf' in spec:
        if two:raise ValueError('VNF 为三维网格')
        g=['vnf_'+extent,spec['vnf'],ov]
    elif 'region' in spec or 'path' in spec:
        if ov:raise ValueError('区域和挤出体没有 override 参数')
        region=spec['region'] if 'region' in spec else [spec['path']]
        if not region or not all(len(p)>=3 for p in region):raise ValueError('区域需要闭合轮廓')
        if two:
            if l is not None:raise ValueError('二维区域不接受高度')
            g=['rgn_'+extent,region]
        else:
            sc=spec.get('scale',1)
            if isinstance(sc,Real):sc=[sc,sc]
            g=['extrusion_'+extent,region,number(l),number(spec.get('twist',0)),vector(sc,2).tolist(),
               vector(spec.get('shift',[0,0]),2).tolist()]
    else:
        r1=radius(spec,'1')
        if r1 is None:
            if ov:raise ValueError('点不接受 override')
            g=['point2d' if two else 'point']
        elif l is not None:
            r2=radius(spec,'2')
            if r2 is None:raise ValueError('给了 r1/d1 的锥柱也需要 r2/d2')
            for n in (r1,r2):
                if isinstance(n,list):vector(n,2)
            g=['conoid',r1,r2,number(l),vector(spec.get('shift',[0,0]),2).tolist(),axis,ov]
        elif two:
            if isinstance(r1,list):vector(r1,2)
            g=['ellipse',r1,ov]
        else:
            if isinstance(r1,list):vector(r1,3)
            if ov:raise ValueError('球体不接受 override')
            g=['spheroid',r1]
    g+=common
    changes=spec.get('change_anchors')
    if changes:
        new=[named(v) for v in changes.get('named',[])]
        remove=set(changes.get('remove',[]))|{a[0] for a in new}
        keep=[a for a in g[-1] if a[0] not in remove]
        aliases=changes.get('alias',[])
        if isinstance(aliases,dict):aliases=aliases.items()
        g[-1]=keep+[[name,*find(k,g)[1:]] for name,k in aliases]+new
    return g


def resolve(raw,g):
    if not isinstance(raw,str):return v3(raw)
    if raw=='origin' or any(v[0]==raw for v in g[-1]):return raw
    if all(k in VECTORS for k in raw.split('+')):return v3(raw)
    raise ValueError('未定义锚点 '+raw)


def two_d_anchor(a):
    if isinstance(a,str) or a is None:return a
    a=v3(a)
    if a[1]!=0 and a[2]!=0:raise ValueError('二维方向的 Y 和 Z 不能同时非零')
    return np.array([a[0],a[1] if a[1] else a[2],0.])


def legal(a,g):
    if isinstance(a,str):return a
    a=v3(a)
    def q(x):return np.where(np.abs(x)<=EPS,0,np.sign(x))
    if g[0] in ('trapezoid','prismoid'):return q(a)
    if g[0] in ('conoid','extrusion_extent'):a[2]=q(a[2])
    return a


def size(g):
    from . import surfaces,primitives
    return (surfaces if g[0] in SURF else primitives).size(g)


def find(a,g):
    from . import surfaces,primitives
    k=g[0]
    a=resolve(a,g)
    if isinstance(a,str):
        if a=='origin':return [a,CTR,UP,0]
        return next(x for x in g[-1] if x[0]==a)
    cp=g[-3]
    if isinstance(cp,str):
        if k not in SURF:raise ValueError('文字 cp 只适用于网格、区域或其挤出体')
        cp=surfaces.get_cp(g)
    offset=np.where(a==0,0.,g[-2])
    oang=0. if np.linalg.norm(a[:2])<=EPS else math.degrees(math.atan2(a[1],a[0]))+90
    ov=[None]*4
    if k in {'prismoid','trapezoid','conoid','ellipse','vnf_extent','vnf_isect'}:
        over=g[-4]
        query=a
        if k in ('trapezoid','ellipse'):
            query=two_d_anchor(a)[:2]
            if k=='ellipse':query=unit(query,np.zeros(2))
        if callable(over):
            row=over(query)
            if row is not None:ov=list(row)+[None]*(4-len(row))
        else:ov=next((val for key,val in over if np.array_equal(key,v3(query))),ov)
    handler=surfaces if k in SURF else primitives
    result=handler.find(a,g,v3(cp),offset,oang,ov)
    return [result[0],v3(result[1]),v3(result[2]),result[3],*result[4:]]
