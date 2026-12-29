"""GPL-3.0. 模型转千星 voxelize.js, marchingcubes.js → Blender/NumPy. See SOURCE.md."""
from collections import defaultdict
from itertools import product
import math
import numpy as np

def sample(tex,st):
    rgb,alpha,hdr,extend=tex
    h,w=alpha.shape
    if extend=='REPEAT':st=st%1.
    elif extend=='MIRROR':st=1.-abs(st%2.-1.)
    x,y=np.clip(np.floor(st*(w,h)),0,(w-1,h-1)).astype(int).T
    a=alpha[y,x]
    if extend=='CLIP':
        a[(st.min(axis=1)<0)|(st.max(axis=1)>1)]=0.
    return rgb[y,x],a,hdr[y,x]

def neighbours(ndim):
    for axis in range(ndim):
        a=(slice(None),)*axis
        yield a+(slice(1,None),),a+(slice(None,-1),)

def flood(occupied):
    """Flood outside along cardinal directions only. Border is padded and empty."""
    ext=np.zeros_like(occupied)
    shifts=list(neighbours(ext.ndim))
    for axis in range(ext.ndim):
        ext[(slice(None),)*axis+(0,)]=True
        ext[(slice(None),)*axis+(-1,)]=True
    allowed=~occupied
    while True:
        n=ext.sum()
        for a,b in shifts:
            ext[a]|=ext[b]&allowed[a]
            ext[b]|=ext[a]&allowed[b]
        if ext.sum()==n:return ext

def raster(tris,options,cutoff):
    """Preserve source triangle order, UV samples and evaluated face lineage."""
    mc=options.get('surface')=='mc'
    coords=np.asarray([t['p'] for t in tris],float)
    if not len(coords) or not np.isfinite(coords).all():raise ValueError('没有有效输入三角面')
    lower=coords.min(axis=(0,1))
    upper=coords.max(axis=(0,1))
    longest=float(max(upper-lower))
    if not longest:raise ValueError('体素输入的表面退化')
    resolution=options.get('resolution',48)
    if resolution>longest*1.e4+1 and 'size' not in options:raise ValueError('格长应至少为 0.0001 米，请减少格数')
    size=options['size'] if 'size' in options else longest/resolution
    if size<.0001-1e-12:raise ValueError('格长应至少为 0.0001 米，请减少格数')
    if size>50:raise ValueError('格长不能超过 50 米，请增加格数')
    if not mc and options.get('max_box_edge',50)<size:raise ValueError('方盒限长不能小于一格')
    origin=lower-2*size if mc else np.zeros(3)
    dims=np.ceil((upper-origin)/size)+3 if mc else np.floor(upper/size)-np.floor(lower/size)+3
    if np.prod(dims)>24_000_000:raise ValueError('体素网格超过 2400 万格，请增大格长或分开转换')
    if np.abs(coords).max()/size>1.e12:raise ValueError('离原点过远，请先靠近原点再体素转换')
    info=dict(surface='mc' if mc else 'boxes',size=size,source_triangles=len(tris),alpha_cutoff=cutoff,
              samples=0,transparent=0,partial=0,hdr=0,sampling_limited=0)
    acc={}
    for t,(a,b,c) in zip(tris,coords):
        ab,ac=b-a,c-a
        n=max(1,math.ceil(max(math.hypot(*ab),math.hypot(*ac))/(size*.5)))
        cap=600 if mc else 400
        if n>cap:info['sampling_limited']+=1
        n=min(n,cap)
        i,j=np.triu_indices(n+1)
        u,v=(i/n)[:,None],((j-i)/n)[:,None]
        points=a+ab*u+ac*v
        info['samples']+=len(i)
        if 'tex' in t:
            s0,s1,s2=np.asarray(t['uv'],float)
            st=s0*(1-u-v)+s1*u+s2*v
            if not np.isfinite(st).all():raise ValueError('体素输入 UV 无效')
            rgb,alpha,hdr=sample(t['tex'],st)
            keep=(alpha>0)&(alpha>=cutoff)
            info['partial']+=int(((alpha>0)&(alpha<1)).sum())
            info['hdr']+=int((hdr&keep).sum())
            info['transparent']+=int((~keep).sum())
            if not keep.any():continue
            points,rgb=points[keep],rgb[keep]
        else:
            rgb=np.broadcast_to(t['color'],(len(points),3))
        cells=np.floor((points-origin)/size).astype(np.int64)
        cells,first,inverse,counts=np.unique(cells,axis=0,return_index=True,return_inverse=True,return_counts=True)
        sums=np.array([np.bincount(inverse.ravel(),weights=x) for x in rgb.T]).T
        for idx in np.argsort(first):
            key=tuple(map(int,cells[idx]))
            if key in acc:
                row=acc[key]
                row[0]+=sums[idx]
                row[1]+=int(counts[idx])
                row[2].add(t['face'])
            else:acc[key]=[sums[idx].copy(),int(counts[idx]),{t['face']}]
        if len(acc)>1_000_000:raise ValueError('占用格超过一百万，请调大格长或拆分网格')
    if not acc:raise ValueError('体素采样没有得到可见表面，请核对镂空阈值或缩小格长')
    for row in acc.values():row[0]/=row[1]
    info.update(occupied=len(acc),voxels=len(acc))
    if mc:base=np.zeros(3,dtype=int)
    else:
        keys=np.asarray(list(acc))
        base=keys.min(0)-1
        dims=keys.max(0)-base+2
    grid=np.zeros(tuple(map(int,dims)),bool)
    indices=np.asarray(list(acc))-base
    grid[tuple(indices.T)]=True
    outside=flood(grid)
    if not mc:
        seen=np.zeros_like(grid)
        for a,b in neighbours(3):
            seen[a]|=outside[b]
            seen[b]|=outside[a]
        hidden=[k for k,show in zip(acc,seen[tuple(indices.T)]) if not show]
        remove=options.get('cull_interior',True)
        if remove:
            for k in hidden:del acc[k]
        info.update(hidden=len(hidden),culled=len(hidden) if remove else 0,cull_interior=remove,voxels=len(acc))
    kept=set().union(*(r[2] for r in acc.values()))
    info['unsampled_or_culled_faces']=sorted({t['face'] for t in tris}-kept)
    return acc,origin,outside,info

def cuboids(acc,options,cap,info):
    """First matching RGB representative, then greedy +X, +Y and +Z full runs."""
    size=info['size']
    limit=min(options.get('max_box_edge',50),cap)
    run=max(1,math.floor(limit/size))
    tol=options.get('color_tolerance',0)
    bins=defaultdict(list)
    cache={}
    clusters=[]
    colors={}
    step=max(1.,tol)
    maximum=0.
    for key,(rgb,_,faces) in acc.items():
        raw=tuple(rgb)
        if raw not in cache:
            cell=tuple(math.floor(x/step) for x in raw)
            ci=len(clusters)
            if tol:
                for delta in product(range(-1,2),repeat=3):
                    near=tuple(c+d for c,d in zip(cell,delta))
                    for j in bins.get(near,()):
                        if j>=ci:break
                        if math.dist(raw,clusters[j])<=tol:
                            ci=j
                            break
            if ci==len(clusters):
                clusters.append(raw)
                bins[cell].append(ci)
            else:maximum=max(maximum,math.dist(raw,clusters[ci]))
            cache[raw]=ci
        colors[key]=cache[raw]
    boxes=[]
    for x,y,z in acc:
        ci=colors.get((x,y,z))
        if ci is None:continue
        i,j,k=x+1,y+1,z+1
        while i-x<run and colors.get((i,y,z))==ci:i+=1
        while j-y<run and all(colors.get((u,j,z))==ci for u in range(x,i)):j+=1
        while k-z<run and all(colors.get((u,v,k))==ci for v in range(y,j) for u in range(x,i)):k+=1
        faces=set()
        for key in product(range(x,i),range(y,j),range(z,k)):
            del colors[key]
            faces.update(acc[key][2])
        lo=np.asarray((x,y,z))*size
        hi=np.asarray((i,j,k))*size
        mat=np.diag([*(hi-lo),1.])
        mat[:3,3]=(lo+hi)*.5
        boxes.append((mat,clusters[ci],sorted(faces)))
    info.update(clusters=len(clusters),merged=len(boxes),color_tolerance=tol,max_cluster_error=maximum,max_box_edge=limit)
    if 'safe_merge_color_tolerance' in options:
        return safe_merge(boxes,options['safe_merge_color_tolerance'],info)
    return boxes
def safe_merge(boxes,tolerance,info):
    """Only join full X or Y faces with identical Z thickness and footprint on other axes."""
    size=info['size']
    cap=max(1,math.floor(info['max_box_edge']/size))
    rows={}
    for i,(mat,rgb,faces) in enumerate(boxes):
        width=np.rint(np.diag(mat)[:3]/size).astype(np.int64)
        low=np.rint(mat[:3,3]/size-.5*width).astype(np.int64)
        color=tuple(np.floor(np.asarray(rgb)+.5).astype(int).tolist())
        rows[i]=(low,low+width,color,{color},set(faces))
    original=len(rows)
    max_delta=0.
    while True:
        before=len(rows)
        for axis in (0,1):
            buckets=defaultdict(list)
            for i,(a,b,_,_,_) in rows.items():
                signature=tuple((a[d],b[d]) for d in range(3) if d!=axis)
                buckets[signature].append((a[axis],b[axis],i))
            for candidates in buckets.values():
                first=None
                for start,end,i in sorted(candidates):
                    a,b,color,source,faces=rows[i]
                    if first is not None and start==high[axis] and end-low[axis]<=cap:
                        # Hold the representative fixed and bound every input, including previous chains.
                        error=max(math.dist(c,chosen) for c in source)
                        if error<=tolerance:
                            max_delta=max(max_delta,error)
                            high[axis]=end
                            merged.update(source)
                            refs.update(faces)
                            del rows[i]
                            continue
                    first=i
                    low,high,chosen,merged,refs=rows[i]
        if len(rows)==before:break
    out=[]
    for a,b,color,_,refs in rows.values():
        mat=np.diag([*((b-a)*size),1.])
        mat[:3,3]=(a+b)*(.5*size)
        out.append((mat,color,sorted(refs)))
    info.update(safe_merge_color_tolerance=tolerance,safe_merged=original-len(out),
                before_safe_merge=original,merged=len(out),max_safe_merge_error=max_delta)
    return out
