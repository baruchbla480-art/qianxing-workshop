"""沿 UV 实测材料分缝，在两组真实网格之间逐点量端面。所有距离由米换算。"""
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from mathutils import Vector
from ..assets.surface import _pixels
from ..project.patch import number


def _eval(obs, uid, graph):
    obj = obs.get(uid)
    if not obj or obj.type != 'MESH':
        raise ValueError(f'{uid} 缺少实物网格，请传具体部件号')
    return obj.evaluated_get(graph)


def _strip(pixels, uv, lo, hi, span, sign):
    # 同一方向多排取样，减少花纹、垂直交叉线对分缝的影响。
    height, width = pixels.shape
    length = float((hi[0]-lo[0])*span)
    texels = np.linalg.norm(uv[0]*[width,height])*(hi[0]-lo[0])
    n = int(np.clip(np.ceil(texels*3), 384, 12000))
    t = (np.arange(n)+.5)/n
    rows = []
    for cross in np.linspace(lo[1],hi[1],23)[1:-1]:
        coords = (np.outer(lo[0]+(hi[0]-lo[0])*t, uv[0])+cross*uv[1]+uv[2])*[width,height]-.5
        base = np.floor(coords).astype(np.int64)
        u, v = (coords-base).T
        x, y = base.T
        vals = (pixels[y%height,x%width]*(1-u)*(1-v)+pixels[y%height,(x+1)%width]*u*(1-v)+
                pixels[(y+1)%height,x%width]*(1-u)*v+pixels[(y+1)%height,(x+1)%width]*u*v)
        rows.append(vals)
    sig = np.median(rows, axis=0)
    diff = sign*(sig-np.median(sig))
    # 缝为少数窄带，局部污渍不能单独认作砖格。
    peak = float(np.percentile(diff,99.7))
    mask = diff > max(0.002, .46*peak, float(np.median(np.abs(diff)))*3.)
    edges = np.flatnonzero(np.diff(np.r_[False,mask,False].astype(np.int8))).reshape(-1,2)
    bands = [(float((i+j)*.5/n),float((j-i)/n)) for i,j in edges if j-i >= 2 and (j-i) < n*.2]
    valid = [a for a,b in bands if a>b*.51 and 1-a>b*.51]
    pitch = None
    if len(valid) >= 3:
        steps = np.diff(valid)
        step = float(np.median(steps))
        if (np.abs(steps-step) <= max(.05*step, 2/n)).mean() >= .8:
            pitch = round(step*length*1000.,3)
    return dict(length_mm=round(length*1000.,3), pitch_mm=pitch,
                bands_mm=[[round(a*length*1000.,3),round(b*length*1000.,3)] for a,b in bands],
                samples=n, contrast=round(float(np.ptp(sig)),6),
                note='中心、宽度从该面局部轴下端算起' if pitch else '未检出可靠的等距缝，不能由外框猜砖距')


def tile_profile(obs, r):
    side = r.get('side','-Y')
    if side not in ('+X','-X','+Y','-Y','+Z','-Z'):
        raise ValueError('请选局部正负轴向')
    obj = _eval(obs,r['id'],bpy.context.evaluated_depsgraph_get())
    me = obj.data
    uv = me.uv_layers.active
    if not uv:
        raise ValueError('这个实物没有活动 UV 层')
    k = 'XYZ'.index(side[1])
    sign = 1 if side[0]=='+' else -1
    axes = [i for i in range(3) if i!=k]
    faces = [p for p in me.polygons if sign*p.normal[k]>.9999]
    if not faces:
        raise ValueError('这个方向无平直饰面')
    edge = max(sign*p.center[k] for p in faces)
    faces = [p for p in faces if abs(sign*p.center[k]-edge)<.00001]
    if len({p.material_index for p in faces}) != 1:
        raise ValueError('测量面有多套材质，请指定独立墙板')
    mat = me.materials[faces[0].material_index] if me.materials else None
    images = [a for a in mat.node_tree.nodes if a.type=='TEX_IMAGE' and a.image] if mat and mat.node_tree else []
    if len(images)!=1 or images[0].extension!='REPEAT':
        raise ValueError('须为使用一张平铺原图的饰面，多贴图或非重复边界不作推断')
    tex = images[0].image
    ids = [i for p in faces for i in p.loop_indices]
    pts = np.asarray([me.vertices[me.loops[i].vertex_index].co[:] for i in ids])[:,axes]
    uvs = np.asarray([uv.data[i].uv[:] for i in ids])
    lo,hi = pts.min(0),pts.max(0)
    area = float(np.prod(hi-lo))
    if area<1.e-10 or abs(sum(p.area for p in faces)-area)>max(1.e-8,area*.0001):
        raise ValueError('有孔、重叠或非矩形的饰面不能整片量距')
    coords = np.c_[pts,np.ones(len(pts))]
    matrix = np.linalg.lstsq(coords,uvs,rcond=None)[0]
    if np.abs(coords@matrix-uvs).max()>.0001:
        raise ValueError('贴图跨岛或变形，须按连续 UV 板块量测')
    if not tex.has_data:
        # 读尺寸会触发 Blender 正常载入打包像素。
        _ = tex.size[0]
    w,h = tex.size
    if not w or not h or w*h>16777216:
        raise ValueError('贴图未载入或太大，请先核对原图')
    pixels = _pixels(tex).reshape(h,w,4)[:,:,:3] @ np.array([.2126,.7152,.0722],np.float32)
    unit = bpy.context.scene.unit_settings.scale_length
    sense = 1 if r.get('polarity','dark')=='light' else -1
    data = {}
    for i,axis in enumerate(axes):
        pair = [i,1-i]
        length = obj.matrix_world.to_3x3().col[axis].length*unit
        data['XYZ'[axis]] = _strip(pixels,matrix[pair+[2]],lo[pair],hi[pair],length,sense)
    return dict(id=r['id'],side=side,texture=tex.name,axes=data,
                message='原图明暗带抽样，未计材质着色、灯光和游戏滤波')


def _mesh(obs, ids, graph, cache):
    if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids):
        raise ValueError('接头每侧要指定不重复的实物编号')
    key = tuple(sorted(ids))
    if key not in cache:
        verts, polygons = [], []
        for uid in ids:
            obj = _eval(obs,uid,graph)
            mesh = obj.data
            offset = len(verts)
            verts.extend([tuple(obj.matrix_world@v.co) for v in mesh.vertices])
            polygons.extend([[offset+i for i in p.vertices] for p in mesh.polygons])
        if not polygons:
            raise ValueError('接头缺少可测表面')
        xyz = np.asarray(verts)
        cache[key] = (BVHTree.FromPolygons(verts,polygons),xyz.min(0),xyz.max(0))
    return cache[key]


def seams(obs, r):
    graph = bpy.context.evaluated_depsgraph_get()
    mm = 1000.*bpy.context.scene.unit_settings.scale_length
    tolerance = number(r.get('tolerance_mm',.5),'接缝允差（毫米）',0.,50.)
    joints = r.get('joints')
    if not isinstance(joints,list) or not 1<=len(joints)<=128:
        raise ValueError('请列出 1 至 128 道接缝')
    reports,cache = [],{}
    for index,row in enumerate(joints):
        if row.get('axis') not in ('X','Y','Z'):
            raise ValueError('从第一件指向第二件，必须沿世界 X、Y 或 Z 正向')
        if set(row['first']) & set(row['second']):
            raise ValueError('两侧不能包含同一件')
        a,lo1,hi1 = _mesh(obs,row['first'],graph,cache)
        b,lo2,hi2 = _mesh(obs,row['second'],graph,cache)
        k = 'XYZ'.index(row['axis'])
        u,v = [i for i in range(3) if i!=k]
        lo,hi = np.maximum(lo1,lo2),np.minimum(hi1,hi2)
        inset = number(row.get('inset',0.),'横向两端各内缩的比例',0.,.49)
        report = dict(label=row.get('label',str(index+1)),axis=row['axis'],inset=inset)
        reports.append(report)
        if hi[u]<=lo[u] or hi[v]<=lo[v]:
            report.update(ok=False,reason='端面无共同投影',samples=0)
            continue
        if lo1[k]+hi1[k] >= lo2[k]+hi2[k]:
            report.update(ok=False,reason='请按轴的正向排列两侧构件',samples=0)
            continue
        normal = Vector([int(i==k) for i in range(3)])
        # 只在共同投影内量，每条射线分别从缝的两侧射向真实三角面。
        x0 = hi1[k]+.01
        x1 = lo2[k]-.01
        dist, missing = [],[]
        for m in inset+(1-2*inset)*(np.arange(7)+.5)/7:
            for n in (np.arange(23)+.5)/23:
                p = Vector((0.,0.,0.))
                p[u],p[v] = lo[u]+m*(hi[u]-lo[u]),lo[v]+n*(hi[v]-lo[v])
                p[k] = x0
                left = a.ray_cast(p,-normal)[0]
                p[k] = x1
                right = b.ray_cast(p,normal)[0]
                if left is None or right is None:
                    missing.append([float(p[u]),float(p[v])])
                else:
                    dist.append(((right[k]-left[k])*mm,list(left)))
        gap = max(dist,key=lambda x:x[0],default=(0.,None))
        overlap = min(dist,key=lambda x:x[0],default=(0.,None))
        report.update(samples=len(dist),missing=len(missing),uncovered=missing[:4],
                      max_gap_mm=round(max(0.,gap[0]),4),max_overlap_mm=round(max(0.,-overlap[0]),4),
                      worst=gap[1] if abs(gap[0])>abs(overlap[0]) else overlap[1],
                      ok=bool(dist) and not missing and gap[0]<=tolerance and -overlap[0]<=tolerance)
    return dict(ok=all(q['ok'] for q in reports),joints=reports,tolerance_mm=tolerance,
                message='世界轴向的实物端面抽样。没有覆盖的边角、错纹与游戏碰撞须另看。')
