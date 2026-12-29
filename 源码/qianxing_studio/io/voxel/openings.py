"""Sample axis-aligned through-holes in the original and reconstructed silhouettes."""
from collections import deque
import numpy as np
from .grid import sample,flood

def _levels(x,size):
    left,right=x.min(),x.max()
    span=right-left
    if span<1e-9:return None
    n=int(np.clip(np.ceil(4*span/size),48,192))
    s=left+(np.arange(n)+.5)*span/n
    features=np.unique(x.ravel())
    if len(features)<=128:s=np.unique(np.r_[s,(features[1:]+features[:-1])/2])
    return s

def _region(levels,lo,hi):
    return tuple(slice(arr.searchsorted(a-1e-10),arr.searchsorted(b+1e-10,'right'))
                 for arr,a,b in zip(levels,lo,hi))

def _triangles(levels,polys,axes,source=None,cutoff=0):
    mask=np.zeros(tuple(map(len,levels)),bool)
    a,b,c=polys[:,:,axes].transpose(1,0,2)
    u,v=b-a,c-a
    det=u[:,0]*v[:,1]-u[:,1]*v[:,0]
    lo=np.minimum(np.minimum(a,b),c)
    hi=np.maximum(np.maximum(a,b),c)
    for i in np.flatnonzero(abs(det)>1e-15):
        region=_region(levels,lo[i],hi[i])
        sub=mask[region]
        if not sub.size or sub.all():continue
        x=levels[0][region[0]][:,None]-a[i,0]
        y=levels[1][region[1]][None,:]-a[i,1]
        s=(x*v[i,1]-y*v[i,0])/det[i]
        t=(u[i,0]*y-u[i,1]*x)/det[i]
        inside=(s>=-1e-10)&(t>=-1e-10)&(s+t<=1+1e-10)
        if source is not None and 'tex' in source[i] and inside.any():
            p,q,r=np.asarray(source[i]['uv'],float)
            st=p+(q-p)*s[inside,None]+(r-p)*t[inside,None]
            _,alpha,_=sample(source[i]['tex'],st)
            inside[inside]=(alpha>0)&(alpha>=cutoff)
        sub|=inside
    return mask

def _components(gaps):
    for p in zip(*np.where(gaps)):
        if not gaps[p]:continue
        queue=deque([p])
        gaps[p]=False
        region=[]
        while queue:
            i,j=queue.popleft()
            region.append((i,j))
            for x,y in [(i-1,j),(i+1,j),(i,j-1),(i,j+1)]:
                if 0<=x<gaps.shape[0] and 0<=y<gaps.shape[1] and gaps[x,y]:
                    gaps[x,y]=False
                    queue.append((x,y))
        yield np.asarray(region).T

def compare(raw,geometry,info):
    """Locate closed and narrowed channels. Oblique/unsampled gaps still need user probes."""
    result=[]
    pts=np.asarray([t['p'] for t in raw],float)
    levels=[_levels(pts[:,:,axis],info['size']) for axis in range(3)]
    for axis in range(3):
        axes=[i for i in range(3) if i!=axis]
        xy=[levels[i] for i in axes]
        if any(arr is None for arr in xy):continue
        original=_triangles(xy,pts,axes,raw,info['alpha_cutoff'])
        gaps=~(original|flood(np.pad(original,1))[1:-1,1:-1])
        if not gaps.any():continue
        if info['surface']=='boxes':
            made=np.zeros_like(gaps)
            for mat,_,_ in geometry:
                center=mat[axes,3]
                half=mat[axes,axes]*.5
                made[_region(xy,center-half,center+half)]=True
        else:
            made=_triangles(xy,np.asarray([q for q,_,_ in geometry]),axes)
        for ij in _components(gaps):
            hits=made[tuple(ij)]
            pv=np.column_stack([level[idx] for level,idx in zip(xy,ij)])
            center=(pv.min(0)+pv.max(0))*.5
            idx=int(np.argmin(np.linalg.norm(pv-center,axis=1)))
            point=(pts.min(axis=(0,1))+pts.max(axis=(0,1)))*.5
            point[axes]=pv[idx]
            result.append(dict(axis='XYZ'[axis],point=point.tolist(),samples=len(hits),
                               blocked_samples=int(hits.sum()),center_blocked=bool(hits[idx]),closed=bool(hits.all())))
    info.update(opening_probes=result,closed_openings=sum(row['closed'] for row in result),
                blocked_centers=sum(row['center_blocked'] for row in result))
