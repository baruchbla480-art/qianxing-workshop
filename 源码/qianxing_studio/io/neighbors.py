"""用实际拼装表面重查局部周围的交线与近距离接缝，量规走同一批输出。"""
import numpy as np
from mathutils.bvhtree import BVHTree
from ..assets import native
from ..project.fingerprint import _digest
from .receipts import owners
from .exchange import tx

def edge_distance(left,right,margin):
    # 参考素材摆放的线段公垂线。顶点到面的最近距离不包含两条错位长边中部。
    other=np.concatenate((right,np.roll(right,-1,axis=1)),axis=2).reshape(-1,6)
    other=np.unique(other,axis=0)
    low=np.minimum(other[:,:3],other[:,3:])-margin
    high=np.maximum(other[:,:3],other[:,3:])+margin
    nearest=float('inf')
    for side in np.unique(np.concatenate((left,np.roll(left,-1,axis=1)),axis=2).reshape(-1,6),axis=0):
        a,b=side[:3],side[3:]
        mask=((low<=np.maximum(a,b)) & (high>=np.minimum(a,b))).all(axis=1)
        if not mask.any():continue
        c=other[mask,:3]
        u,v,w=b-a,other[mask,3:]-c,a-c
        uu=u@u
        vv=np.sum(v*v,axis=1)
        uv,uw,vw=v@u,w@u,np.sum(v*w,axis=1)
        det=uu*vv-uv*uv
        safe=np.where(det>1e-20,det,1.)
        s,t=(uv*vw-vv*uw)/safe,(uu*vw-uv*uw)/safe
        sel=(det>1e-20)&(s>=0)&(s<=1)&(t>=0)&(t<=1)
        if sel.any():
            delta=w[sel]+s[sel,None]*u-t[sel,None]*v[sel]
            nearest=min(nearest,float(np.linalg.norm(delta,axis=1).min()))
    return nearest

def contained(tree,points,other):
    from ..assets.contact import _inside
    lo=points.min(0)
    hi=points.max(0)
    inside=other[((other>lo+1e-6)&(other<hi-1e-6)).all(1)]
    span=float(np.linalg.norm(hi-lo))+1.
    return any(_inside(tree,p,span) for p in np.unique(inside,axis=0))

def examine(rows,changed,doc,obs,r):
    from ..spatial import opening
    requested=sorted(changed)
    changed=set(changed)
    for row in rows:
        ids=owners(row)
        if changed.intersection(ids):changed.update(ids)
    out=[]
    for row in rows:
        points=row['world']
        out.append((owners(row)[0],row,points.min(0),points.max(0)))
    cache={}
    def tree(row):
        if row['uid'] not in cache:
            coords,faces=native.actual(row['row']['template_id'])
            pts=tx(coords,row['matrix'])
            cache[row['uid']]=(BVHTree.FromPolygons(pts.tolist(),faces.tolist(),all_triangles=True,epsilon=1e-6),pts,pts[faces])
        return cache[row['uid']]
    findings=[]
    others=set()
    warnings=[]
    # 只报告近邻实测，未知的贴合意图不能判断为通过。默认 1 厘米，用户可调整。
    margin=r.get('seam_margin',.01)
    if type(margin) not in (int,float) or not 0<=margin<=10:raise ValueError('接缝检查距离需为 0 至 10 米')
    for k,x,low,high in out:
        if k not in changed:continue
        for j,y,a,b in out:
            if j==k or (j in changed and j<k):continue
            if np.any(a>high+margin) or np.any(b<low-margin):continue
            one,v,t1=tree(x);two,w,t2=tree(y)
            overlaps=one.overlap(two)
            closest=edge=None
            inside=False
            if not overlaps:
                closest=min(min(two.find_nearest(t)[3] for t in v),min(one.find_nearest(t)[3] for t in w))
                inside=contained(one,v,w) or contained(two,w,v)
                if not inside:edge=edge_distance(t1,t2,margin)
                if not inside and min(closest,edge)>margin:continue
            others.update(owners(y))
            findings.append(dict(parts=[k,j],source_sets=[owners(x),owners(y)],outputs=[x['uid'],y['uid']],faces=[x.get('face'),y.get('face')],
                                 contained=inside,edge_mm=round(edge*1000,5) if edge is not None and np.isfinite(edge) else None,
                                 crossing_pairs=len(overlaps),vertex_to_surface_mm=None if overlaps else round(closest*1000,5)))
    # 跨件近邻用实际外表面。内部切片另外对照原稿边界，不能把共享边当作碰撞。
    from .seams import audit
    internal=audit(rows,changed)
    if internal['issues']:
        bad=sum(x['confirmed'] for x in internal['issues'])
        warnings.append(f"片缝 {bad} 处错误，{len(internal['issues'])-bad} 处原稿重叠或穿插需复看")
    if findings:warnings.append(f'{len(findings)} 处近邻或接缝需复看，接触不一定是穿插')
    gauges={p.uid:p.params['qx_gauge'] for p in doc.active_parts() if not p.export_enabled and p.params.get('qx_gauge')}
    gauges.update(r.get('openings',{}))
    holes={}
    for k,axis in gauges.items():
        holes[k]=opening.check(doc,obs,dict(r,id=k,axis=axis,source='scene'),rows=rows)
        if holes[k]['blocked'] or holes[k]['boundary_missing']:warnings.append(holes[k]['message'])
    if not holes:warnings.append('没有登记通孔量规，开口尚未核对')
    return dict(requested=requested,refreshed=sorted(changed),neighbors=sorted(others),internal=internal,contacts=findings,openings=holes,warnings=warnings,
                retained={x['uid']:_digest([owners(x) if len(owners(x))>1 else k,x.get('face'),x['row']['template_id'],x['row']['appearance'].to_dict(),
                           x['matrix'].tolist()]) for k,x,_,_ in out if k not in changed})
