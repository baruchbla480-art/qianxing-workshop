# 2026-12-26 主对话从雪松舟型线与卷边浴缸接入。改用本项目构件、身份与双读结果。
"""对项目双读记录按来源面重组。只接入形体验证计算。"""
from collections import Counter, defaultdict
import numpy as np
from stage4.kit import world, tx, geometry, BASIS, PREFAB
from .wedge import V, F

def reconstruct(rows, records):
    """实物只由双读矩阵生成。薄片另按来源重建各面角点，决不拿源坐标补丢面。"""
    byid=defaultdict(list)
    for t in records:byid[t['part_id']].append(t)
    if {r['i'] for r in rows}!=set(byid):raise ValueError('缺件或多件')
    back=[]; expanded=[]; maxerr=seam=areaerr=0.;obs=0
    for r in rows:
        k=r['i'];blocks=byid[k];a=world(r)
        vv,ff=map(np.asarray,geometry(r));src=tx(vv,a)
        mesh=r['k']=='mesh' and 'native_prism' not in r
        expected=20001925 if r['k']=='mesh' else PREFAB[r['k']]
        if not mesh and len(blocks)!=1:raise ValueError('单件映射错误 '+k)
        faces=defaultdict(list)
        for t in blocks:
            col='%06X'%t['appearance']['color_rgb']
            if (t['prefab_id']!=expected or col!=r['c'].upper() or t['owner_id']!=r['o']
                or t['collision']['is_active']!=bool(r['solid']) or t['protected']!=bool(r.get('lock'))
                or t['collision']['penetrable']==bool(r['solid'])):raise ValueError('颜色/类型/归属/保护/碰撞标志不符 '+k)
            m=np.array(t['world_matrix'])[BASIS,:][:,BASIS]
            live=dict(r,m=m.ravel().tolist(),c=col,gia=t['gia_id'],host=t['host_id'])
            if expected==20001925:live.update(k='mesh',v=V,f=F,native_prism=live['m'][:])
            if mesh:
                if not (0<=t['face']<len(ff)):raise ValueError('薄片对应面号异常')
                live['from_id']=k;live['i']=k+'@'+str(t['gia_id'])
                pts=tx([[0.,0.,0.],[0.,0.,1.3],[0.,-2.7,0.]],m)
                faces[t['face']].append(pts)
            else:
                maxerr=max(maxerr,float(np.linalg.norm(tx(vv,m)-src,axis=1).max()))
                back.append(live)
            expanded.append(live)
        if mesh:
            if set(faces)!=set(range(len(ff))):raise ValueError('缺面 '+k)
            near=defaultdict(list)
            for j,idx in enumerate(ff):
                expected_pts=src[idx];pc=np.array(faces[j])
                flat=pc.reshape(-1,3)
                dis=np.linalg.norm(expected_pts[:,None,:]-flat[None,:,:],axis=2)
                maxerr=max(maxerr,float(dis.min(axis=1).max()))
                for vi,pi in zip(idx,dis.argmin(axis=1)):near[int(vi)].append(flat[pi])
                # 同一输入面内的高足应重合，且切分面积相加等于原三角面的面积。
                a0,b0,c0=expected_pts
                expected_area=np.linalg.norm(np.cross(b0-a0,c0-a0))*.5
                calc_area=np.linalg.norm(np.cross(pc[:,1]-pc[:,0],pc[:,2]-pc[:,0]),axis=1).sum()*.5
                areaerr=max(areaerr,abs(float(calc_area-expected_area)))
                if len(pc)==2:
                    d=np.linalg.norm(pc[0,:,None]-pc[1,None,:],axis=2)
                    seam=max(seam,float(np.sort(d.min(axis=1))[1]))
                obs+=len(pc)
            pts=[]
            for i in range(len(vv)):
                cluster=np.asarray(near[i])
                if not len(cluster):raise ValueError('孤立顶点不能由实物还原 '+k)
                ctr=cluster.mean(axis=0)
                seam=max(seam,float(np.linalg.norm(cluster[:,None]-cluster[None,:],axis=2).max()))
                pts.append(ctr)
            back.append(dict(r,v=tx(np.array(pts),np.linalg.inv(a)).tolist(),c=col))
    if maxerr>2e-5 or seam>2e-5 or areaerr>5e-5:
        raise ValueError(f'形体回读超限 {maxerr=} {seam=} {areaerr=}')
    return back,expanded,dict(max_vertex_mm=maxerr*1000,shared_vertex_spread_mm=seam*1000,
                              max_face_area_error_m2=areaerr,thin_pieces=obs,colors_checked=len(records),
                              by_prefab=dict(Counter(str(t['prefab_id']) for t in records)))
