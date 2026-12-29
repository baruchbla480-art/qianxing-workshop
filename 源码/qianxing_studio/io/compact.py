"""按 harbor/pack.py 的接边与同截面条件处理同一部件内的实心块和无纹理平面。"""
from collections import defaultdict
from types import SimpleNamespace
import numpy as np

def blocks(vertices,polys,world,color,fit_box):
    if len(polys)<12 or len(polys)%6 or any(len(p.vertices)!=4 for p in polys):return
    # 先分连通分量，再逐个验证六面和八角。不以外框覆盖窗口、凹槽或内壁。
    at=defaultdict(list)
    for p in polys:
        for i in p.vertices:at[i].append(p)
    left={p.index:p for p in polys}
    items=[]
    while left:
        _,seed=left.popitem()
        cluster=[seed]
        for p in cluster:
            for j in p.vertices:
                for f in at[j]:
                    if f.index in left:cluster.append(left.pop(f.index))
            if len(cluster)>6:return
        ids=sorted({j for p in cluster for j in p.vertices})
        faces=[SimpleNamespace(vertices=[ids.index(j) for j in f.vertices]) for f in cluster]
        box=fit_box(vertices[ids],faces,world)
        if box is None:return
        items.append(('box',box,color,sorted(f.index for f in cluster)))
    return merge(items[::-1])

def merge(items):
    from .receipts import flatten
    data=dict(enumerate(items))
    for axis in (0,1,2):
        buckets=defaultdict(list)
        for i,(kind,m,color,faces) in data.items():
            if kind not in ('plane','box') or kind=='plane' and axis==2:continue
            scale=np.linalg.norm(m[:3,:3],axis=0)
            basis=m[:3,:3]/scale
            pos=basis.T@m[:3,3]
            other=[k for k in range(3) if k!=axis]
            signature=(kind,color,tuple(basis.round(8).flat),tuple(scale[other].round(8)),tuple(pos[other].round(8)))
            buckets[signature].append((pos[axis]-scale[axis]/2,pos[axis]+scale[axis]/2,i))
        for seq in buckets.values():
            start=None
            for a,b,i in sorted(seq):
                if start is None or abs(a-end)>5e-8:
                    start,end,first=a,b,i
                    continue
                kind,m,color,ids=data[first]
                direction=m[:3,axis]/np.linalg.norm(m[:3,axis])
                m=m.copy()
                m[:3,3]+=direction*(b-end)/2
                m[:3,axis]=direction*(b-start)
                data[first]=(kind,m,color,sorted(set(flatten([ids,data.pop(i)[3]]))))
                end=b
    return list(data.values())
