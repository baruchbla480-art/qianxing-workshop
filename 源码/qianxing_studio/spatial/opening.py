"""把作者指定的局部长方体作为通孔量规。沿指定轴取内外两圈和内部射线。"""
import numpy as np
from mathutils.bvhtree import BVHTree
from ..io import exchange as ex

def check(doc,obs,r,*,rows=None):
    key=r.get('id')
    if key not in obs or doc.parts[key].should_export():
        raise ValueError('先选择一个不参与导出的长方体，作为孔的量规')
    ob=obs[key]
    axis=r.get('axis','Z')
    if axis not in ('X','Y','Z'):raise ValueError('请选择局部 X、Y 或 Z 轴')
    a='XYZ'.index(axis)
    i,j=(a+1)%3,(a+2)%3
    bb=np.asarray(ob.bound_box,float)
    import bpy
    from ..protocol.blender_groups.prefabs import output_matrix
    factor=bpy.context.scene.unit_settings.scale_length
    receipt=ex.require_current(doc,r) if r.get('source')=='gia' else None
    settings=receipt.get('options',{}) if receipt else r
    if receipt is None and rows is None:
        opts=dict(r,cmd='convert')
        if opts.get('source')=='scene':opts.pop('source')
        rows=ex.collect(doc,obs,opts)
    transforms=receipt.get('transforms',{}) if receipt else ex.receipts.transforms(rows)
    unique={np.asarray(m,dtype=float).tobytes():m for m in transforms.values()}
    if len(unique)>1 and not settings.get('output_transform'):
        raise ValueError('范围中有多种输出变换，请按组或集合核对量规')
    frame=next(iter(unique.values())) if len(unique)==1 else np.diag([factor,factor,factor,1.])@np.asarray(output_matrix(settings.get('output_transform')))
    mat=np.asarray(frame)@np.asarray(ob.matrix_world,float)
    half=np.ptp(bb,axis=0)*.5
    size=2*half*np.linalg.norm(mat[:3,:3],axis=0)
    if np.min(size)<1.e-5 or abs(np.linalg.det(mat[:3,:3]))<1.e-12:raise ValueError('量规需要有长、宽、厚')
    center=bb.mean(axis=0)
    unit=np.linspace(-.96,.96,9)
    probes=[(u,v) for u in unit for v in unit]
    ring=[(u,d) if t else (d,u) for d in (-1.04,1.04) for u in unit for t in (0,1)]
    starts=np.tile(center,(len(probes)+len(ring),1))
    starts[:,[i,j]]+=np.asarray(probes+ring)*half[[i,j]]
    starts[:,a]-=half[a]
    starts=ex.tx(starts,mat)
    delta=mat[:3,a]*(2*half[a])
    ray=delta/size[a]
    bounds=np.vstack((starts,starts+delta))
    lo,hi=bounds.min(0),bounds.max(0)
    hits={}
    def cast(ids,tid,world,lineage):
        vertices,faces=ex.native.actual(tid)
        pts=ex.tx(vertices,world)
        if np.any(pts.max(0)<lo) or np.any(pts.min(0)>hi):return
        bvh=BVHTree.FromPolygons(pts.tolist(),faces.tolist(),all_triangles=True)
        locate=ex.receipts.hit_sources(ids,lineage,world)
        for n,origin in enumerate(starts):
            point=bvh.ray_cast(origin,ray,float(size[a]))[0]
            if point is not None:
                hits.setdefault(n,set()).update(locate(np.asarray(point,float)))
    if r.get('source','scene')=='gia':
        back=ex.verify(doc,obs,r)
        if not back['checked']:raise ValueError('需先导出并通过回读')
        for item,owner,tr in ex.reconstruct(ex.P.import_gia_file(back['path'])):
            origin=back['origins'][str(item.guid)]
            cast(origin.get('parts') or [origin['part']],item.template_id,ex.matrix(tr),origin.get('lineage'))
    else:
        for x in rows:
            cast(ex.receipts.owners(x),x['row']['template_id'],x['matrix'],x.get('lineage'))
    blocked=[n for n in hits if n<len(probes)]
    missing=len(ring)-(len(hits)-len(blocked))
    return dict(checked_file=receipt['path'] if receipt else None,scope=sorted(transforms),blocked=len(blocked),boundary_missing=missing,ids=sorted({k for n in blocked for k in hits[n]}),
                samples=len(probes),size=size[[i,j]].tolist(),axis=axis,
                message=f'孔内 {len(blocked)}/81 处受挡，孔外 {missing}/36 处未碰到边。仅为表面抽样')

