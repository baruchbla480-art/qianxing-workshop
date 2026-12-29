"""同一部件的接缝核对。坐标为 Blender 世界轴米制，输出变换已计入。

原稿在化简、合并、直角切片之前取边，贴图只取透明裁空后应留下的区域。
两套有向边相减，内部对边及 T 接点可消去，原有洞口和设计留缝亦消去。
另以面积相交、穿插和面朝向排除仅靠边界看不出的错误。回读用解码的实际
变换逐片核对，按组分文件时只核该文件，不能将别的文件的片判丢失。
"""
from collections import defaultdict
import numpy as np

from .receipts import owners, flatten

# 文件沿用 exchange.check_geometry 的米制单点上限，内存对边更严格。
EDGE = 1.e-6
FILE = 2.e-5
PLANE, TRI = 10009003, 20001925
_SHEET = {
    PLANE: np.array([[-.5,-.5,0],[.5,-.5,0],[.5,.5,0],[-.5,.5,0]]),
    TRI: np.array([[0,0,0],[0,-2.7,0],[0,0,1.3]])
}

def patch(tid,mat):
    """取平面的中线、20001925 的工作面。厚度另由实物网格检查。"""
    mat=np.asarray(mat,float)
    return _SHEET[tid] @ mat[:3,:3].T + mat[:3,3]

def track(rows,source=()):
    if not rows:return
    # 所有片共享同一份只读的裁切前边表。首片被错删时仍可核销。
    plan=dict(source=source,expected={})
    for x in rows:
        tid=x['row']['template_id']
        face=list(dict.fromkeys(flatten(x.get('face'))))
        piece=dict(part=owners(x)[0],template=tid,faces=face,output=x['uid'],
                   matrix=np.asarray(x['matrix']).tolist())
        plan['expected'][x['uid']]=piece
        x['seam_plan']=plan
        x['seam_piece']=piece
    return rows

def _normal(points):
    n=np.cross(points[1]-points[0],points[-1]-points[0])
    return n/max(1.e-30,float(np.linalg.norm(n)))

def _pairs(points,eps):
    """沿最长跨度轴扫描。只留下包围盒确实相交的候选。"""
    if len(points)<2:return
    low=np.array([p.min(0) for p in points])
    high=np.array([p.max(0) for p in points])
    axis=int(np.argmax(np.ptp(low+high,axis=0)))
    order=np.argsort(low[:,axis],kind='stable')
    low,high=low[order],high[order]
    ends=np.searchsorted(low[:,axis],high[:,axis]+eps,side='right')
    for i,j in enumerate(ends):
        if j<=i+1:continue
        ok=((high[i+1:j]>=low[i]-eps)&(low[i+1:j]<=high[i]+eps)).all(1)
        for k in np.flatnonzero(ok)+i+1:
            yield int(order[i]),int(order[k])

def _common_plane_interval(p,d,axis):
    q=np.roll(p,-1,axis=0)
    e=np.roll(d,-1)
    hit=(d*e<0)
    cut=p[hit]+(q[hit]-p[hit])*(d[hit]/(d[hit]-e[hit]))[:,None]
    points=np.vstack([cut,p[abs(d)<=1.e-10]])
    t=points@axis
    return t.min(),t.max(),points[0]

def _intersection(a,b,na,nb,eps):
    """凸工作面只有相交面积或穿越双方内部的交线才算问题，纯接触放过。"""
    da=(a-b[0])@nb
    db=(b-a[0])@na
    if da.min()>eps or da.max()<-eps or db.min()>eps or db.max()<-eps:return
    if max(np.max(abs(da)),np.max(abs(db)))<=eps:
        # 凸多边形分离轴。投影区间恰好相接、点接触都不是叠片。
        edges=np.vstack([a-np.roll(a,1,axis=0),b-np.roll(b,1,axis=0)])
        axes=np.cross(edges,na)
        axes/=np.maximum(1.e-20,np.linalg.norm(axes,axis=1))[:,None]
        av,bv=a@axes.T,b@axes.T
        if np.any(np.minimum(av.max(0),bv.max(0))-np.maximum(av.min(0),bv.min(0))<=eps):return
        # 用实际交集内的点定位。逐边裁切，不能拿两片中心平均冒充相交处。
        points=a
        for x,y in zip(b,np.roll(b,-1,axis=0)):
            d=(points-x)@np.cross(nb,y-x)
            new=[]
            for i,v in enumerate(d):
                u=d[i-1]
                if (u<0)!=(v<0):
                    new.append(points[i-1]+(points[i]-points[i-1])*(u/(u-v)))
                if v>=0:new.append(points[i])
            if not new:return
            points=np.asarray(new)
        return 'overlap',points.mean(0)
    if da.min()>=-eps or da.max()<=eps or db.min()>=-eps or db.max()<=eps:return
    axis=np.cross(na,nb)
    axis/=np.linalg.norm(axis)
    lo,hi,q=_common_plane_interval(a,da,axis)
    start,end,_=_common_plane_interval(b,db,axis)
    left,right=max(lo,start),min(hi,end)
    if right-left>eps:return 'intersection',q+axis*((left+right)*.5-q@axis)

def _edge_delta(source,pieces):
    """原面有向边减输出有向边。先消整边，再逐条分割共线区间，保留未覆盖段。"""
    unmatched={}
    def insert(points,sign,meta,color):
        keys=[tuple(x) for x in np.round(points,8)]
        if sign<0:keys.reverse()
        for a,b in zip(keys,keys[1:]+keys[:1]):
            if a==b:continue
            opposite=(b,a,color)
            if opposite in unmatched:
                bucket=unmatched[opposite]
                bucket.pop()
                if not bucket:del unmatched[opposite]
            else:unmatched.setdefault((a,b,color),[]).append(meta)
    by_color=all('color' in row for row in source)
    for row in source:
        insert(row['points'],1,('source',int(row['face'])),row['color'].upper() if by_color else None)
    for x,points in pieces:
        insert(points,-1,('output',x['uid']),x['row']['appearance'].color_hex.upper() if by_color else None)
    if not unmatched:return
    # 残余边常为一个长边对多条短边。只在同色、相同直线内计数。
    # 投影采用距局部原点最近的轴，避免用世界坐标无谓放大斜率误差。
    buckets=defaultdict(list)
    center=np.mean([pair[0] for pair in unmatched],axis=0)
    for (a,b,color),refs in unmatched.items():
        start,end=np.asarray(a)-center,np.asarray(b)-center
        direction=end-start
        length=np.linalg.norm(direction)
        if length<=EDGE:continue
        direction/=length
        if direction[np.argmax(abs(direction))]<0:direction=-direction
        line=start-direction*(direction@start)
        key=(color,tuple(direction.round(4)),tuple(line.round(4)))
        buckets[key].extend((start,end,ref) for ref in refs)
    residual=[]
    for (color,_,_),segments in buckets.items():
        while segments:
            a,b,_=segments[0]
            u=b-a
            u/=np.linalg.norm(u)
            aligned=[]
            rest=[]
            for s,e,ref in segments:
                t0,t1=(s-a)@u,(e-a)@u
                if max(np.linalg.norm(s-a-t0*u),np.linalg.norm(e-a-t1*u))>EDGE:
                    rest.append((s,e,ref))
                else:aligned.extend([(t0,1,ref),(t1,-1,ref)])
            segments=rest
            balance=0
            last=None
            for t,amount,ref in sorted(aligned,key=lambda v:v[0]):
                if balance and t-last>EDGE:
                    ends=a+np.array([last,t])[:,None]*u
                    if balance<0:ends=ends[::-1]
                    residual.append((ends+center,color,prior,abs(balance)))
                balance+=amount
                prior=ref
                last=t
    if not residual:return
    # 斜率、截距或主轴落在分桶边缘时二次对消，不能因分桶误判裂缝。
    seg=np.array([x[0] for x in residual])
    pairs=defaultdict(list)
    for i,j in _pairs(seg,EDGE):
        if residual[i][1]==residual[j][1]:
            pairs[i].append(j)
            pairs[j].append(i)
    for i,((a,b),color,ref,count) in enumerate(residual):
        u=b-a
        span=np.linalg.norm(u)
        u/=span
        events=[(0,count),(span,-count)]
        for j in pairs[i]:
            diff=seg[j]-a
            t=diff@u
            if np.linalg.norm(diff-t[:,None]*u,axis=1).max()>EDGE:continue
            t0,t1=np.clip(t,0.,span)
            n=residual[j][3]
            events.extend([(t0,n),(t1,-n)])
        start=balance=0
        for t,n in sorted(events):
            if balance>0 and t-start>EDGE:yield ref,a+u*start,a+u*t,color
            start=t
            balance+=n

def _part(key,rows,partial):
    eps=FILE if partial else EDGE
    issues=[]
    def note(kind,ids,faces,point,confirmed=True,**details):
        issues.append(dict(part=key,kind=kind,outputs=list(ids),faces=sorted(set(faces)),
            point=np.asarray(point).round(9).tolist(),confirmed=bool(confirmed),**details))
    expected={}
    source=[]
    visited=set()
    for x in rows:
        plan=x.get('seam_plan')
        if plan is not None and not partial and id(plan) not in visited:
            visited.add(id(plan))
            source.extend(plan['source'])
            expected.update(plan['expected'])
        elif not plan or partial:
            item=x.get('seam_piece')
            if item:expected[item['output']]=item
    actual={x['uid'] for x in rows}
    for uid in sorted(expected.keys()-actual):
        item=expected[uid]
        note('missing',[uid],item['faces'],np.asarray(item['matrix'])[:3,3])
    seen=set()
    patches=[]
    faces=defaultdict(list)
    offsets={}
    displaced=set()
    for x in rows:
        uid=x['uid']
        tids=x['row']['template_id']
        ref=expected.get(uid)
        mat=np.asarray(x['matrix'],float)
        ids=list(dict.fromkeys(flatten(x.get('face')))) or (ref or {}).get('faces',[])
        for i in ids:faces[i].append(uid)
        if uid in seen or (expected and not ref):
            note('duplicate' if uid in seen else 'unexpected',[uid],ids,mat[:3,3])
        seen.add(uid)
        if ref and ref['template']!=tids:
            note('wrong_template',[uid],ids,mat[:3,3])
            continue
        delta=np.asarray(x.get('seam_offset',[0.,0.,0.]),float)
        offsets[uid]=delta
        if tids in _SHEET:
            points=patch(tids,mat)
            patches.append((x,points))
            if not ref:continue
            target=patch(tids,ref['matrix'])+delta
            n=_normal(target)
            distances=np.linalg.norm(points-target,axis=1)
            normal_error=abs((points-target)@n)
            if _normal(points)@n<0:
                note('flipped',[uid],ids,points.mean(0))
                displaced.add(uid)
            if normal_error.max()>eps:
                note('off_surface',[uid],ids,points[normal_error.argmax()],
                     distance_mm=float(normal_error.max()*1000))
            if distances.max()>eps:
                displaced.add(uid)
                if normal_error.max()<=eps:
                    note('gap',[uid],ids,points[distances.argmax()],distance_mm=float(distances.max()*1000))
        elif ref:
            # 等截面长件的分段范围也属于接缝。用实物顶点检查原件的偏心和转角。
            from ..assets import native
            from .exchange import tx
            target=tx(native.actual(tids)[0],ref['matrix'])+delta
            points=tx(native.actual(tids)[0],mat)
            error=np.linalg.norm(points-target,axis=1)
            if error.max()>eps:
                note('gap',[uid],ids,points[error.argmax()],distance_mm=float(error.max()*1000))
                displaced.add(uid)
    normals=[_normal(p) for x,p in patches]
    if source:
        # 不依赖输出本身生成的逐件记录。比较合并或切片前各原面的真实平面与绕序。
        # 扭曲多边形经 Blender 三角化后可能本来就有多个朝向，不能当单一平面。
        by_face=defaultdict(list)
        for s in source:
            # 体素重建面和原面是多对多关系，原面不能约束重新插值后的平面。
            # 仍核对每件矩阵和方向、漏片、相交及拆片前后的同色边界。
            if not s.get('reconstructed'):by_face[s['face']].append(s['points'])
        planes={}
        for f,all_points in by_face.items():
            t=np.asarray(all_points,float)
            n=_normal(t[0])
            if np.max(abs((t-t[0,0])@n))<=EDGE:
                planes[f]=(t[0,0],n)
        simplified=any(any('adjusted' in event for event in x.get('loss',())) for x in rows)
        for (x,p),n in zip(patches,normals):
            uid=x['uid']
            if uid in displaced:continue
            ids=list(flatten(x.get('face')))
            for index in ids:
                if index not in planes:continue
                base,normal=planes[index]
                if n@normal<=0:
                    note('flipped',[uid],[index],p.mean(0))
                    break
                distance=abs((p-offsets[uid]-base)@normal)
                if not simplified and distance.max()>eps:
                    note('off_surface',[uid],[index],p[distance.argmax()],distance_mm=float(distance.max()*1000))
                    break
    for i,j in _pairs([p for x,p in patches],eps):
        x,p=patches[i]
        y,q=patches[j]
        hit=_intersection(p,q,normals[i],normals[j],eps)
        if hit:
            ids=[x['uid'],y['uid']]
            fs=list(flatten([x.get('face'),y.get('face')]))
            # 原稿中已有的两面相交，不能当成自动生成的错误。
            new=bool(displaced.intersection(ids)) or not expected
            if not new and source:
                if len(set(fs))==1 and hit[0]=='overlap':
                    new=True
            note(hit[0],ids,fs,hit[1],new)
    if source and patches:
        # 只在整件同移时消去防闪烁偏移。局部微移若破坏接边也必须报告。
        offset=next(iter(offsets.values()))
        common=all(np.array_equal(d,offset) for d in offsets.values())
        compare=[(x,p-offset) for x,p in patches] if common and np.any(offset) else patches
        face_index={x['uid']:list(flatten(x.get('face'))) for x,_ in patches}
        for (origin,k),a,b,color in _edge_delta(source,compare):
            ids=faces[k] if origin=='source' else [k]
            if not ids:ids=[uid for uid,ref in expected.items() if k in ref['faces']]
            fs=[k] if origin=='source' else face_index[k]
            note('gap',ids,fs,(a+b)*.5,edge=[a.tolist(),b.tolist()],color=color,
                 unmatched_mm=float(np.linalg.norm(b-a)*1000))
    return dict(checked=len(seen),expected=len(expected),working_faces=len(patches),
                reference_triangles=len(source),issues=issues)

def audit(rows,changed=None,*,partial=False):
    grouped=defaultdict(list)
    for row in rows:
        key=(row.get('seam_piece') or {}).get('part') or owners(row)[0]
        if changed is not None and key not in changed:continue
        if row.get('seam_piece') or row.get('converted') or len(row.get('source_ids',()))>1:
            grouped[key].append(row)
    parts={}
    issues=[]
    total=0
    for key,items in grouped.items():
        report=_part(key,items,partial)
        issues.extend(report.pop('issues'))
        total+=report['checked']
        parts[key]=report
    return dict(checked=total,parts=parts,issues=issues,scope='file' if partial else 'conversion',
                tolerance_mm=(FILE if partial else EDGE)*1000)
