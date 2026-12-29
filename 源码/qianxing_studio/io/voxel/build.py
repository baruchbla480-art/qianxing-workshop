"""Produce native boxes or oriented patches on the explicitly selected conversion copy."""
import numpy as np
from . import grid,surface,openings

def paint(rgb):
    return '#%02X%02X%02X'%tuple(np.clip(np.floor(np.asarray(rgb)+.5),0,255).astype(int))

def patches(geometry,capture,add,info):
    """Keep the complete reconstructed boundary, pair exact coplanar rectangles only."""
    from ..shell import rectangle
    triangles=[]
    reference=[]
    for q,rgb,faces in geometry:
        area=np.linalg.norm(np.cross(q[1]-q[0],q[2]-q[0]))
        if area==0:continue
        if not faces:raise ValueError('曲面插值找不到来源面，请减小偏移或平滑')
        if area<1.e-12:raise ValueError('曲面出现极窄斜片，请改变格长或等值偏移')
        color=paint(rgb)
        triangles.append((q,color,faces))
        reference.append(dict(points=q,face=faces[0],faces=faces,color=color,reconstructed=True))
    capture(reference)
    edges={}
    pairs={}
    for i,(q,color,faces) in enumerate(triangles):
        for k in range(3):
            a,b,c=q[k],q[(k+1)%3],q[(k+2)%3]
            edge=(tuple(a),tuple(b),color)
            reverse=(edge[1],edge[0],color)
            if reverse in edges:
                j,d=edges[reverse]
                if j in pairs:continue
                quad=np.array([a,d,b,c])
                if rectangle(quad) is not None and np.linalg.norm(a+b-c-d)<1e-10:
                    pairs[i]=(quad,color,sorted(set(faces+triangles[j][2])))
                    pairs[j]=None
                    break
            edges[edge]=(i,c)
    for i,tri in enumerate(triangles):
        row=pairs.get(i,tri)
        if row is not None:add(*row)
    info['rectangle_pairs']=len(pairs)//2

def emit(raw,opts,cutoff,cap,data,capture,add):
    acc,origin,outside,info=grid.raster(raw,opts,cutoff)
    if info['surface']=='boxes':
        geometry=grid.cuboids(acc,opts,cap,info)
        for matrix,rgb,faces in geometry:data.append(('box',matrix,paint(rgb),faces))
    else:
        from ..compact import merge
        geometry=surface.surface(acc,origin,outside,opts,info)
        patches(geometry,capture,add,info)
        data[:]=merge(data)
    if not data:raise ValueError('转换没有生成有效零件，请减小格长或降低平滑')
    openings.compare(raw,geometry,info)
    notes=[f"格长 {info['size']:.6g} 米。体素会改变轮廓、细线、厚度和颜色，混合材质取首个来源面的饰面。请复核原稿和拼装稿。"]
    if info.get('culled'):notes.append(f"已去除 {info['culled']} 个封闭内格。需要保留内部时请关闭去内壳。")
    if info['surface']=='mc':notes.append('曲面按封闭内部填实体，表面颜色按相邻格插值。')
    if info['partial']:notes.append('半透明按阈值近似为留空或不透明。')
    if info['sampling_limited']:notes.append('部分长边达到采样上限，可能漏细节。请先拆分大面。')
    if info.get('uncolored_corners'):notes.append('局部找不到邻近颜色，以浅灰近似。')
    if info['blocked_centers'] or info['closed_openings']:
        notes.append(f"三轴抽查有 {info['blocked_centers']} 处孔中心被挡，{info['closed_openings']} 处全部采样被挡。请缩小格长或改回原表面。")
    if any(x['blocked_samples'] and not x['closed'] for x in info['opening_probes']):
        notes.append('部分孔道变窄。斜孔和细孔请另用通孔检查。')
    return dict(voxel=info,notes=notes)
