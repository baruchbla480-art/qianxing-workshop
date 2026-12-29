"""Supplement the convex solver with measured GLB triangles. Detection only.

One witness per pair is enough to locate it. A mesh can contain holes,
several shells, unlit or alpha-tested surfaces, so it is never a certified
opaque occluder and must not drive automatic translation.
"""
import numpy as np
from ..assets import native
from . import relief_core as core
from .seams import patch, _pairs


def _faces(row):
    tid=row['row']['template_id']
    m=np.asarray(row['matrix'],float)
    if tid in (10009003,20001925):
        points=patch(tid,m)
        tri=np.asarray([points[[0,i,i+1]] for i in range(1,len(points)-1)])
    else:
        v,f=native.actual(tid)
        if len(f)>120000:raise ValueError('实物三角面超过单件检查容量')
        tri=(v@m[:3,:3].T+m[:3,3])[f]
    n=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    length=np.linalg.norm(n,axis=1)
    valid=length>0
    if not valid.any():raise ValueError('实物没有可用三角面')
    tri=tri[valid]
    return tri,n[valid]/length[valid,None],np.flatnonzero(valid),tri.min(1),tri.max(1)


def _witness(left,right,error,budget):
    a,n,ids,low,high=left
    b,m,other,lo,hi=right
    # Broad phase on both object bounds, then plane distance and normal.
    eps=core.PLANE_EPS
    use=((high>=lo.min(0)-eps)&(low<=hi.max(0)+eps)).all(1)
    remaining=np.flatnonzero(((hi>=low.min(0)-eps)&(lo<=high.max(0)+eps)).all(1))
    if not len(remaining):return
    bounds_lo,bounds_hi=lo[remaining],hi[remaining]
    for i in np.flatnonzero(use):
        budget[0]-=len(remaining)
        if budget[0]<0:raise ValueError('实物面候选过密，请分部位核对')
        candidates=remaining[((bounds_hi>=low[i]-eps)&(bounds_lo<=high[i]+eps)).all(1)]
        if not len(candidates):continue
        candidates=candidates[abs(m[candidates]@n[i])>=.9999999]
        if not len(candidates):continue
        flat=np.max(abs((b[candidates]-a[i,0])@n[i]),axis=1)<=eps
        for j in candidates[flat]:
            witness=core.common_area(a[i].tolist(),b[j].tolist(),n[i],m[j],error)
            if witness:
                return [int(ids[i])+1,int(other[j])+1],list(witness)


def supplement(rows,objects,boxes,report):
    complex_ids={i for i,o in enumerate(objects) if o['active']
                 and o['template_id'] not in (core.BOX,10009003,20001925)
                 and o['template_id'] not in core.SIDES}
    if not complex_ids:return {}
    budget=[32000000]
    cache={}
    failures={}
    hits=[]
    pairs=0
    vertices=0
    for i,j in _pairs([np.asarray(b) for b in boxes],core.PLANE_EPS):
        affected=complex_ids.intersection((i,j))
        if not affected or not all(objects[k]['active'] for k in (i,j)):continue
        # A shared tint does not imply identical albedo for two native meshes.
        if (objects[i]['color']==objects[j]['color'] and
                all(10009001<=objects[k]['template_id']<=10009011 or
                    objects[k]['template_id']==20001925 for k in (i,j))):continue
        if budget[0]<0 or pairs>=100000:
            for k in complex_ids:failures[k]='实物面候选过密，请分部位核对'
            break
        try:
            for k in (i,j):
                if k not in cache:
                    if vertices>=450000:raise ValueError('实物三角面过多，请分部位核对')
                    cache[k]=_faces(rows[k])
                    vertices+=len(cache[k][0])
            error=core.add(core.projection_error(objects[i]),core.projection_error(objects[j]))
            pairs+=1
            result=_witness(cache[i],cache[j],error,budget)
        except (ValueError,KeyError,OSError,IndexError) as e:
            for k in affected:failures[k]=str(e)
            continue
        if result:
            faces,center=result
            hits.append(dict(indices=[i+1,j+1],faces=faces,center=center,covered=False,
                        mesh=True,reason='实物三角面共面重叠，每对只列一处。未判贴图透明度和遮挡，保留原位。'))
    report['mesh_checks']=dict(pairs=pairs,conflicts=len(hits),tested=[
        rows[i]['uid'] for i in sorted(complex_ids-failures.keys())],
        incomplete={rows[k]['uid']:v for k,v in failures.items()},
        scope='实物三角面与相邻件几何，含反向贴面。未模拟厘米取整、不透明度及内部自交')
    for field in ('before','after','exposedBefore','exposedAfter'):report[field]+=len(hits)
    report['regions'].extend(hits)
    # The convex all-one-colour fast path may share its empty list with grid.
    report['remaining']=[*report['remaining'],*hits]
    return failures
