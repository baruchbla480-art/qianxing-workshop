"""实算几种拼法，保留件数更少且通过原面覆盖检查的方案。
meshoptimizer 67a14bf4（MIT）与模型转千星 29932424（GPL-3.0）
随附原代码和许可。Node 仅返回几何候选，不决定用哪种，也不读写工程。
"""
import json
import math
import os
import subprocess
from pathlib import Path
import numpy as np

from ..seams import _normal, _edge_delta, _pairs, _intersection
from ...protocol.verifier import discover_node_exe

ROOT=Path(__file__).resolve().parent

def engine():
    node=discover_node_exe()
    return str(node) if node else ''

def _run(points,faces,locked,bound,color):
    node=engine()
    if not node:raise ValueError('未找到本机 Node，保留工坊原有拼法，未试共面重排和 meshoptimizer')
    env={k:v for k,v in os.environ.items() if k.upper() not in {'NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS'}}
    env.update(NODE_DISABLE_COMPILE_CACHE='1',NODE_ENV='production')
    rgb=bytes.fromhex(color.lstrip('#')[:6])
    body=json.dumps(dict(vertices=points.tolist(),faces=faces.tolist(),locked=locked,bound=bound,rgb=list(rgb)),
                    allow_nan=False,separators=(',',':')).encode('ascii')
    proc=subprocess.run([node,str(ROOT/'choose.mjs')],cwd=ROOT,env=env,timeout=30,input=body,
                        capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        lines=proc.stderr.decode('utf8','replace').splitlines()
        raise ValueError('本机精简模块未返回结果。'+next((s for s in lines if 'Error' in s),str(proc.returncode))[:220])
    return json.loads(proc.stdout)

def _clipped(p,slopes):
    # 保留投影前的高度。分片线性高度差的极值落在交多边形的顶点上。
    for distances in slopes:
        start=p[-1]
        out=[]
        for i,end in enumerate(p):
            u,v=distances(start),distances(end)
            if (u<0)!=(v<0):out.append(start+(end-start)*(u/(u-v)))
            if v>=0:out.append(end)
            start=end
        if len(out)<3:return
        p=out
    return np.array(p)

def _area(q,n):
    return float(sum(np.cross(q[k]-q[0],q[k+1]-q[0])@n for k in range(1,len(q)-1))*.5)

def _certify(raw,ids,proposed,bound):
    """双向面积、保护边、穿插、翻转及真正的最大位移。建立逐片到原面的覆盖关系。
    近似只用于能在一个平面上单值投影的曲面。其余形状只接受共面无损归并。
    """
    if not proposed:raise ValueError('没有候选面')
    normals=[_normal(q) for q in proposed]
    for i,j in _pairs(proposed,1.e-8):
        if _intersection(proposed[i],proposed[j],normals[i],normals[j],1.e-8):
            raise ValueError('候选出现重叠或穿插')
    refs=[dict(points=q,face=k) for k,q in enumerate(raw)]
    if next(_edge_delta(refs,[(dict(uid=k),q) for k,q in enumerate(proposed)]),None):
        raise ValueError('候选破坏边界或留孔')
    area_vec=np.cross(raw[:,1]-raw[:,0],raw[:,2]-raw[:,0])*.5
    areas=np.linalg.norm(area_vec,axis=1)
    if areas.min()<=1.e-14:raise ValueError('输入面退化')
    ns=area_vec/areas[:,None]
    projection=area_vec.sum(0)
    projection/=max(1.e-30,np.linalg.norm(projection))
    common=min((ns@projection).min(),(np.array(normals)@projection).min())>.5
    if not common:bound=0.
    covered=np.zeros(len(raw))
    lo=raw.min(1)
    hi=raw.max(1)
    peak=0.
    mapping=[]
    for n,q in zip(normals,proposed):
        footprint=_area(q,n)
        if footprint<=1.e-13:raise ValueError('候选面退化')
        axis=projection if common else n
        margin=bound+1.e-8
        candidates=np.flatnonzero(((hi>=q.min(0)-margin)&(lo<=q.max(0)+margin)).all(1)&(ns@n>.99452))
        # 把候选凸面各边沿投影方向延伸，截取每个原面落在这一片内的部分。
        inward=np.cross(axis,q-np.roll(q,1,axis=0))
        slopes=[lambda v,p=p,h=h:float((v-p)@h) for p,h in zip(q,inward)]
        projected=0.
        owners=[]
        for i in candidates:
            clip=_clipped(raw[i],slopes)
            if clip is None:continue
            weight=_area(clip,ns[i])
            if weight<1.e-16:continue
            error=float(np.max(abs((clip-q[0])@n))/(axis@n))
            if error>margin:continue
            peak=max(peak,error)
            covered[i]+=weight
            projected+=weight*(axis@ns[i])/(axis@n)
            owners.append(ids[i])
        if not owners or not math.isclose(projected,footprint,abs_tol=1.e-14,rel_tol=1.e-7):
            raise ValueError('存在新增面积、翻面或超过误差的部分')
        origins=sorted(set(owners))
        mapping.append((q,origins[0] if len(origins)==1 else origins))
    if not np.allclose(areas,covered,atol=1.e-14,rtol=1.e-7) or np.any(covered<=0):
        raise ValueError('没有完整覆盖全部原面')
    return mapping,peak

def _cost(data,cap):
    from ...protocol import plan_scale50_splits
    count=0
    for shape,mat,_,_ in data:
        if shape=='plane':
            axes=np.linalg.norm(mat[:3,:3],axis=0)
            count+=math.prod(plan_scale50_splits(tuple(axes),max_axis=cap)[:2])
        else:count+=1
    return count

def choose(points,polys,color,quality,cap,base,notes):
    """按一个材质槽处理。不能跨颜色、跨归属抹掉细节。"""
    from ..shell import rectangle,right
    from ..compact import merge
    from ..simplify import _topology
    raw_faces=np.asarray([tuple(f.vertices) for f in polys])
    ids=[p.index for p in polys]
    indices,inv=np.unique(raw_faces,return_inverse=True)
    faces=inv.reshape(raw_faces.shape)
    vertices=points[indices]
    center=vertices.mean(0)
    vertices=vertices-center
    raw=vertices[faces]
    current=_cost(base,cap)
    # 有界的实算粒度，供三档精度统一使用。高精度只做无损共面重组。
    bound={'high':0.,'balanced':.00035,'light':.0012}[quality]
    record=dict(winner='workshop',original_triangles=len(polys),initial=current,candidates={})
    accepted=base
    reasons=notes
    if current<=1:return base,notes
    # 拐角、反向缝和非流形边均锁定，不允许把只差一个色阶的饰条抹掉。
    locked=[]
    if bound:
        _,fan,_,border=_topology(len(vertices),faces)
        normals=np.cross(raw[:,1]-raw[:,0],raw[:,2]-raw[:,0])
        normals/=np.maximum(1.e-30,np.linalg.norm(normals,axis=1))[:,None]
        for k,neighborhood in enumerate(fan):
            avg=normals[neighborhood].sum(0)
            avg/=max(1.e-30,np.linalg.norm(avg))
            if k in border or (normals[neighborhood]@avg).min()<math.cos(math.radians(3)):
                locked.append(k)
    try:
        batch=_run(vertices,faces,locked,bound,color)
        if not isinstance(batch,dict) or 'mergeCoplanarTriangles' not in batch or (bound and 'meshoptimizer' not in batch):
            raise ValueError('本机精简结果缺少必要分支')
    except (OSError,subprocess.TimeoutExpired,ValueError) as exc:
        record['unavailable']='本机精简超时，保留原拼法' if isinstance(exc,subprocess.TimeoutExpired) else str(exc)
        return base,[*notes,dict(reduction=record)]
    for tag,result in batch.items():
        try:
            info=record['candidates'][tag]=dict(triangles=result['triangles'],paired=result['paired'])
            if tag=='meshoptimizer':info.update(locked=result['locked'],flags=result['flags'],error=result['error'])
            proposed=[np.asarray(poly,float) for poly in result['polygons']]
            if any(q.shape not in {(3,3),(4,3)} or not np.isfinite(q).all() for q in proposed):
                raise ValueError('候选变换或顶点无效')
            # 不放宽与既有代码相同的形状判据。JS 上游的近直角容差不能覆盖真实的孔。
            def pack(parts):
                data=[]
                for q,owner in parts:
                    q=q+center
                    if len(q)==4:
                        mat=rectangle(q)
                        if mat is None:raise ValueError('候选矩形不共面或不成直角')
                        data.append(('plane',mat,color,owner))
                    else:
                        for mat in right(q,cap):data.append(('triangle_patch',mat,color,owner))
                return merge(data)
            initial=pack((q,i) for i,q in enumerate(proposed))
            cost=info['pieces']=_cost(initial,cap)
            if cost>=current:
                info['reason']='没有更省件'
                continue
            mapped,peak=_certify(raw,ids,proposed,bound if tag=='meshoptimizer' else 0.)
            candidate=pack(mapped)
            if _cost(candidate,cap)!=cost:raise ValueError('映射后件数有变化')
            info['peak_mm']=peak*1000
            accepted=candidate
            current=cost
            record['winner']=tag
            reasons=[]
            if peak>1.e-8:
                reasons=[dict(adjusted=[],faces=ids,
                    notes=[f"锁边重排 {len(polys)} 面 → {cost} 件，原面与新片最大位移 {peak*1000:.5g} 毫米"])]
        except (ValueError,TypeError,KeyError,OverflowError,FloatingPointError) as exc:
            record['candidates'].setdefault(tag,{})['reason']=str(exc)
    return accepted,[*reasons,dict(reduction=record)]

