"""回读二进制，按实物三棱柱的八面及项目白模标尺校验，不以请求矩阵代替实物。"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import numpy as np

from stage3_fallback.convert import decode_gia_independent, _tf
from stage3_car.reconstruct import TEMPLATES
from stage4.web import assets
from .source import OLD, OLD_REQUEST, ORIGINAL_HASH, PATCH, digest, require, check_path, serialize
from .parts import BOX, CYLINDER, PRISM, X,Y,Z,plate_frame,LENGTH,unit
from .regions import rgb,code

OLD_GIA = OLD/'05_同预算与超限对照/out_same_budget_uniform/提灯_同预算整件体素基线.gia'
OLD_HASH = 'e4c8ede522ce83380fe5a0e90dc089a58720f003f62d7e7caaecb8c5979968fe'


@dataclass
class Mesh:
    index: int
    v: np.ndarray
    f: np.ndarray
    rgb: np.ndarray
    uv: np.ndarray | None = None


@lru_cache
def templates():
    t = {}
    for key in (BOX,CYLINDER):
        points,faces = TEMPLATES[key]
        t[key] = points,np.array([(p[0],p[i],p[i+1]) for p in faces for i in range(1,len(p)-1)])
    a = assets([PRISM])[str(PRISM)]
    v = np.asarray(a['v']).reshape(-1,3)[:,[0,2,1]]
    f = np.asarray(a['tri']).reshape(-1,3)[:,::-1]
    require(len(f)==8 and np.allclose(np.ptp(v,axis=0),[.1,1.3,2.7],atol=1e-6),
            '原生三棱柱尺度变化')
    t[PRISM] = v,f
    return t


def decode(path,*,archive=False):
    data = decode_gia_independent(path)
    require(not data['environment_count'] and len(data['primary_assets']) == 1,
            '要求单组合静态 GIA')
    host = data['primary_assets'][0]
    root = _tf(host)
    require(np.allclose(root,np.eye(4),atol=1e-7) and host['kind']=='grouped_host','组合变换不符')
    if archive:
        old = json.loads(check_path(path.parent/'result.json',roots=(OLD,),file=True).read_bytes())
        req = json.loads(OLD_REQUEST.read_bytes())
        require(data['sha256']==old['gia_sha256']==OLD_HASH and old['counts']['budget']==req['budget']
                and old['project_id']==req['project_id'] and old['in_game_verified'] is False and
                old['part_fingerprints']['whole_lantern_01']['content_sha256']==ORIGINAL_HASH,
                '旧体素不对应同一请求与原件')
    else:
        rb = json.loads(check_path(path.parent/'readback.json',file=True).read_bytes())
        require(rb['sha256']==data['sha256'] and rb['in_game_verified'] is False,'回读摘要或验收标签异常')
        labels = {z['gia_id']:z for z in rb['records']}
    geo = []
    for row in data['decorations']:
        require(row['owner_id']==host['id'] and row['appearance']['custom_color_enabled'],
                '装饰件组合、颜色开关不匹配')
        world = root @ _tf(row)
        index = -1
        if not archive:
            rec = labels.pop(row['id'])
            index = int(rec['owner_id'].split('.primitive')[-1])
            require(np.allclose(rec['world_matrix'],world,atol=1e-8) and
                    rec['prefab_id']==row['prefab_id'] and rec['appearance']==row['appearance'],
                    'GIA 重新解出的矩阵、模板或外观不一致')
        v,f = templates()[row['prefab_id']]
        geo.append(Mesh(index,v@world[:3,:3].T+world[:3,3],f,rgb(row['appearance']['color_rgb'])))
    require(len(geo)==len(host['dep_decoration_ids']) and (archive or not labels),'组合遗漏装饰')
    return geo, {'source_gia_sha256':data['sha256'],'decorations':len(geo),'hosts':1,
                 'decoded_triangles':sum(len(a.f) for a in geo),
                 'triangle_template_sha256':digest(serialize([a.tolist() for a in templates()[PRISM]]))}


def old_voxels():
    return decode(check_path(OLD_GIA, roots=(OLD,),file=True), archive=True)


def camera(yaw=0, pitch=0):
    a,b = np.deg2rad([yaw,pitch])
    eye = np.array([np.sin(a)*np.cos(b),np.sin(b),-np.cos(a)*np.cos(b)])
    right = np.array([np.cos(a),0,np.sin(a)])
    return right,-np.cross(right,eye),eye


def project(scene, center, basis, span, dims, *, shade=False, select=None):
    """同正交相机。与输出装饰顺序无关的深度缓冲。颜色取实体染色标记或原件 UV。"""
    width,height = dims
    h,v,n = basis
    plane = np.column_stack([h*width/span[0],v*height/span[1],n])
    frame = np.full((height,width,3),0,'u1')
    depth = np.full((height,width),-np.inf)
    light = unit(n+.7*(-h-v))
    for item in scene:
        if select is not None and item.index not in select:
            continue
        pp = (item.v-center) @ plane + np.array([width/2,height/2,0])
        for tri,idx in zip(pp[item.f],item.f):
            (x,y,z),(x1,y1,z1),(x2,y2,z2) = tri
            bx,by,cx,cy = x1-x,y1-y,x2-x,y2-y
            det = bx*cy-by*cx
            if abs(det)<1.e-11:
                continue
            i0,j0 = max(0,int(np.floor(min(x,x1,x2)))),max(0,int(np.floor(min(y,y1,y2))))
            i1,j1 = min(width,int(np.ceil(max(x,x1,x2)))),min(height,int(np.ceil(max(y,y1,y2))))
            if i0>=i1 or j0>=j1:
                continue
            yy,xx = np.ogrid[j0:j1, i0:i1]
            yp,xp = yy+.5-y,xx+.5-x
            u = (xp*cy-yp*cx)/det
            w = (yp*bx-xp*by)/det
            zz = z + u*(z1-z) + w*(z2-z)
            target = depth[j0:j1,i0:i1]
            chosen = (u>=-1e-8) & (w>=-1e-8) & (u+w<=1+1e-8) & (zz>target)
            if not chosen.any():
                continue
            target[chosen] = zz[chosen]
            col = item.rgb
            if item.uv is not None:
                q,r,s = item.uv[idx]
                uv = q + u[chosen,None]*(r-q)+w[chosen,None]*(s-q)
                h0,w0 = col.shape[:2]
                qi = np.clip((uv*[w0,h0]).astype('i4'),[0,0],[w0-1,h0-1])
                col = col[qi[:,1],qi[:,0]]
            if shade:
                a,b,c = item.v[idx]
                normal = unit(np.cross(b-a,c-a))
                strength = .67+.37*max(0.,(1. if normal@n>0 else -1.)*(normal@light))
                col = np.rint(np.clip(col*strength,0,255)).astype('u1')
            frame[j0:j1,i0:i1][chosen] = col
    return frame,depth


def compare_pixels(source,scene):
    s = source[-1]
    o,a,b,n = plate_frame(s)
    h,w = s.rgb.shape[:2]
    comp = {}
    for factor in (1,5):
        # 用整灯全部面，看真正最靠前的染色面，避免只验孤立贴纸就算通过。
        frame,z = project(scene,o+(a+b)/2,(unit(a),unit(b),n),(LENGTH(a),LENGTH(b)),
                          (w*factor,h*factor))
        expected = s.rgb.repeat(factor,0).repeat(factor,1)
        same = (expected==frame).all(-1)
        if factor==1:
            x,y,x2,y2 = PATCH
            comp.update(total=w*h,matched=int(same.sum()),patch_matched=int(same[y:y2,x:x2].sum()),
                        source_colors=len(np.unique(code(expected))),
                        visible_colors=len(np.unique(code(frame))),cyan_stamp_pixel=frame[13,13].tolist(),
                        dark_line_matched=int(same[14,12:17].sum()),
                        near_edge_matched=int((same[y:y2,x:x2]&
                          (expected[y:y2,x:x2]==[199,43,42]).all(-1)).sum()),
                        open_notch_matched=bool(same[11,15]),
                        min_front_offset_mm=float(z.min()*1000) if np.isfinite(z).all() else None,
                        max_front_offset_mm=float(z.max()*1000) if np.isfinite(z).all() else None)
        else:
            comp.update(dense_samples=int(same.size),dense_mismatches=int((~same).sum()),
                        dense_missing=int((~np.isfinite(z)).sum()))
    return comp


def proximity(points,tri):
    """每个采样点到最近实际三角形的欧式距离。包括面内正投影和三条边。"""
    p0,p1,p2 = tri.transpose(1,0,2)
    n = np.cross(p1-p0,p2-p0)
    n = n/LENGTH(n,axis=1,keepdims=True)
    farthest = 0.
    for i in range(0,len(points),64):
        delta = points[i:i+64,None,:]-p0
        signed = (delta*n).sum(axis=-1)
        inside = np.ones_like(signed,dtype=bool)
        dist = np.full_like(signed,np.inf)
        for a,b in ((p0,p1),(p1,p2),(p2,p0)):
            diff = points[i:i+64,None,:]-a
            axis = b-a
            inside &= ((np.cross(n,axis)*diff).sum(axis=-1)>=-1.e-14)
            t = np.clip((diff*axis).sum(-1)/(axis*axis).sum(-1),0,1)
            dist = np.minimum(dist,LENGTH(diff-t[...,None]*axis,axis=2))
        nearest = np.where(inside,abs(signed),dist).min(axis=1)
        farthest = max(farthest,float(nearest.max()))
    return farthest*1000


def geometry(source,scene):
    rows = []
    for s in source:
        rebuilt = [m for m in scene if m.index==s.index]
        require(rebuilt, '整部件在输出消失')
        v = np.concatenate([m.v for m in rebuilt])
        a = s.v[s.f]
        b = np.concatenate([m.v[m.f] for m in rebuilt])
        samples = np.vstack((s.v,a.mean(1),((a+np.roll(a,1,axis=1))/2).reshape(-1,3)))
        rows.append({'primitive':s.index,'samples':len(samples),'rebuilt_vertices':len(v),
                     'source_to_actual_mm':proximity(samples,b),'actual_corner_to_source_mm':proximity(v,a)})
    return rows


def space(scene,*,archive=False):
    verts = np.vstack([s.v for s in scene])
    report = {'top_m':float(verts[:,1].max()),'bounds':[verts.min(0).tolist(),verts.max(0).tolist()]}
    _,z = project(scene,np.array([0,.675,0]),(X,Y,-Z),(.121,.09),(11,9))
    report['clear_handle_rays_of_99'] = int((~np.isfinite(z)).sum())
    if not archive:
        # 正面和背面各看一遍，取真实相邻外表面；两侧立柱、提手都参与挡光。
        def front(indices,eye):
            return project(scene,np.array([0,.315,0]),(X,Y,eye),(.105,.105),(15,15),select=indices)[1]
        to_body = -front(set(range(23)),-Z)-front({23},Z)
        to_print = -front({23},-Z)-front({24},Z)
        require(np.isfinite([to_body,to_print]).all(),'净距采样面缺片')
        report.update(gap_samples=to_body.size,
                      body_gap_mm=[float(x*1000) for x in (to_body.min(),to_body.max())],
                      texture_gap_mm=[float(x*1000) for x in (to_print.min(),to_print.max())])
    return report
