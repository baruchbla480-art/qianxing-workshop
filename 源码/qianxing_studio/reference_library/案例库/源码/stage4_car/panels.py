"""关窗车的三角面和折边。无 Blender 依赖，单位米，所有变化只作用于导出的副本。"""
from __future__ import annotations
import json,struct
import numpy as np
from .paths import guard
from .simplify import simplify_mesh, _right

# 每一档与第三阶段同档比较。整体外沿仍走原始顶点，近共面微调只能动内部。
LIMITS={'balanced':(.80,12.),'light':(1.50,20.)}


def read_mesh(blob):
    """只接受本地单部位出口的定长数据布局。外部 GLB 不能假装有相同色界和坐标。"""
    magic,ver,size,n,t=struct.unpack_from('<4sIIII',blob)
    guard(magic==b'glTF' and ver==2 and size==len(blob) and t==0x4e4f534a,'GLB 头不符。')
    d=json.loads(blob[20:20+n])
    guard(d['nodes']==[{'mesh':0}] and d['meshes']==[{'primitives':[{'attributes':{'POSITION':0},
          'indices':1,'material':0}]}] and len(d['materials'])==1,'只处理已烘焙的单色、无变换部件。')
    rgb=d['materials'][0]['pbrMetallicRoughness']
    guard(set(rgb)=={'baseColorFactor','metallicFactor','roughnessFactor'} and
          rgb['baseColorFactor'][3]==1. and d['materials'][0]['doubleSided'] is True,'材质映射已变。')
    a,b=d['accessors']
    nv,nf=a['count'],b['count']
    guard(a['componentType']==5126 and a['type']=='VEC3' and b['componentType']==5125 and
          b['type']=='SCALAR' and nf%3==0 and d['bufferViews'][1]['byteOffset']==12*nv and
          len(blob)==28+n+12*nv+4*nf and struct.unpack_from('<II',blob,20+n)==(12*nv+4*nf,0x004e4942),
          '网格索引或数据布局不符。')
    v=np.frombuffer(blob,dtype='<f4',count=nv*3,offset=28+n).reshape(-1,3)
    f=np.frombuffer(blob,dtype='<u4',count=nf,offset=28+n+nv*12).reshape(-1,3)
    # 还原为右手的 Blender 世界坐标。原转换取反 X 并交换 Y/Z，行列式正。
    return v[:,[0,2,1]]*np.array([-1.,1.,1.]),f.astype(np.int64),tuple(rgb['baseColorFactor'][:3])


def returns(v,f,max_error):
    """一对邻面两次顶点内折接近矩形时，用一块向内的窄板。外沿仍是原来的整条线。

    邻接对只来自本车既有单件、同色双面的 6 毫米内折口。外侧两角完全相同，
    里面两角的位移由 max_error 限制。每个旧三角面都可按重心坐标映射到同一区间。
    """
    guard(len(v)%2==0,'车轮折边的两层点数不同。')
    n=len(v)//2
    rim=np.flatnonzero(f.max(axis=1)>=n)
    guard(len(rim)%2==0 and len(rim)>0,'没有成对的折边三角面。')
    front=f[f.max(axis=1)<n]
    alive=np.ones(len(f),dtype=bool)
    slabs=[]
    pins=set()
    length=np.linalg.norm
    for l,r in rim.reshape(-1,2):
        ix={int(j) for j in (*f[l],*f[r])}
        a,b=sorted(i for i in ix if i<n)
        guard(ix=={a,b,a+n,b+n} and len(set(f[l]) & set(f[r]))==2 and
              sum(i<n for i in set(f[l]) & set(f[r]))==1,'折边接缝已变化。')
        pins.update(ix)
        p,q=v[a],v[b]
        c,d=v[a+n]-p,v[b+n]-q
        w=length(q-p)
        if w<.012 or abs(length(c)-.006)>.000001 or abs(length(d)-.006)>.000001:continue
        x=(q-p)/w
        y=(c+d)*.5;y-=x*(x@y)
        h=length(y)
        err=max(length(y-c),length(y-d))
        if h<.0058 or err>max_error*.001:continue
        z=np.cross(x,y/h)
        # 检查同色外沿没有翻面，两个端点的法向偏离都在 0.12 毫米内。
        if max(abs(z@c),abs(z@d))>.00012:continue
        adj=front[(front==a).any(axis=1)&(front==b).any(axis=1)]
        if len(adj)!=1:continue
        neighbor=next(i for i in adj[0] if i not in (a,b))
        dp=z@(v[neighbor]-p)
        if abs(dp)<.002:continue
        thin=.001
        mat=np.eye(4)
        mat[:3,:3]=np.column_stack((q-p,y,z*thin))
        mat[:3,3]=(p+q+y+np.sign(dp)*thin*z)*.5
        # 板外表的两角必须与原轮口整条切边完全相接。窄板的 1 毫米实体向内。
        back=np.sign(dp)*mat[:3,2]*.5
        origin=mat[:3,3]-mat[:3,1]*.5-back
        guard(max(length(origin+(q-p)*.5-q),length(origin-(q-p)*.5-p))<1e-12,'折边外沿断开。')
        alive[[l,r]]=False
        slabs.append({'matrix':mat.tolist(),'faces':[int(l),int(r)],'edge':[a,b],
                      'depth_mm':float(h*1000),'inside_mm':thin*1000,'offset_mm':float(err*1000),
                      'normal_mm':float(max(abs(z@c),abs(z@d))*1000)})
    return alive,slabs,pins


def reduce(v,f,lod,rim=False):
    eps,angle=LIMITS[lod]
    if rim:
        keep,slabs,lock=returns(v,f,eps)
    else:
        keep,slabs,lock=np.ones(len(f),dtype=bool),[],set()
    v2,f2,stats=simplify_mesh(v,f[keep],eps,angle,locked=lock)
    prior=int(2*len(f)-np.sum(_right(v[f])))
    strip_count=int(2*np.sum(~keep)-np.sum(_right(v[f[~keep]])))
    stats.update(prior_triangles=len(f),prior_pieces=prior,prior_strip_pieces=strip_count,
                 patches=slabs,kept_faces=np.flatnonzero(keep).tolist(),
                 total_model_estimate=stats['pieces_after']+len(slabs),
                 strip_offset_mm=max((p['offset_mm'] for p in slabs),default=0.),
                 strip_normal_mm=max((p['normal_mm'] for p in slabs),default=0.))
    guard(prior==stats['pieces_before']+strip_count,'折边前后没有对齐到同一输入。')
    return v2,f2,stats
