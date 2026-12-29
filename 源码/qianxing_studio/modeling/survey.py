"""按本地清单读取测量证据，返回工坊可编辑结构组件，不修改输入或启动外部服务。"""
import hashlib
import itertools
import json
import math
import numpy as np
from ..config import checked_path
from . import survey_source as src,survey_model as sm,survey_author as author


def _color(values):
    return '#'+bytes(np.clip(np.rint(values),0,255).astype('uint8')).hex().upper()


def _array(a,n):
    value=np.asarray(a,dtype=float)
    if value.shape!=(n,) or not np.isfinite(value).all():raise ValueError(f'测量坐标需要 {n} 个有限数字')
    return value


def _model(doc,source,info):
    if 'model' in doc:model=sm.validate(doc['model'])
    else:
        builder=author.ModelBuilder('survey',source)
        for item in doc['authoring']:
            op=item['kind']
            if op not in ('material','wall','slab','opening','box','prism','staircase','furniture','assembly','surface'):
                raise ValueError('不支持的结构类型 '+op)
            getattr(builder,op)(**item['parameters'])
        model=builder.build()
    if 'patch' in doc:
        patch=doc['patch']
        if type(patch.get('expected_revision'))!=int:raise ValueError('缺少原结构版本号')
        model=sm.patched(model,**patch)
    table={v['id']:v for v in model['objects']}
    info.update(model_revision=model['revision'],object_revisions={k:v['revision'] for k,v in table.items()})
    for key,row in table.items():
        g=row['geometry']
        kind=g['type']
        if kind=='assembly':continue
        transform=np.array(row.get('T_parent_from_object',sm.IDENTITY))
        parent=row
        while parent.get('parent_id'):
            parent=table[parent['parent_id']]
            transform=np.array(parent.get('T_parent_from_object',sm.IDENTITY))@transform
        if kind=='prism':
            points,faces,_=src._triangulate([g['boundary_m'],*g.get('holes_m',[])],g['bottom_m'],g['top_m'])
        elif kind=='box':
            points,faces=_box(g['size_m'])
        elif kind in ('surface','opening'):
            if kind=='opening' and g.get('fill','none')=='none':continue
            basis,loops=sm.surface_loops(g,model['vertices'])
            origin,*axes=np.array(basis)
            if kind=='surface':
                t=g.get('thickness_m',0)
                if t<=0:raise ValueError('结构件必须有厚度 '+key)
                z=g.get('offset_m',-t/2)
                for item in table.values():
                    if item.get('host_id')==key:
                        points=[model['vertices'][v] for v in item['geometry']['boundary_ids']]
                        loops.append(((np.array(points)-origin)@np.array(axes[:2]).T).tolist())
            else:
                if g.get('angle_degrees'):raise ValueError('带开角门扇请在工坊另设铰链')
                t=g.get('panel_thickness_m',.03)
                z=-t/2
            flat,faces,_=src._triangulate(loops,z,z+t)
            points=np.array(flat)@np.array(axes)+origin
        else:raise ValueError('暂不读取的模型几何 '+kind)
        material=model['materials'].get(row.get('material_id'),{})
        rgb=255*np.array(material.get('base_color_srgb',[.85,.82,.74]))
        yield dict(name=key,role=row['category'],location=transform[:3,3],
            geometry=(np.asarray(points)@transform[:3,:3].T,faces),color=_color(rgb))


def _box(size):
    points=np.array([[x,y,z] for z in (-.5,.5) for y in (-.5,.5) for x in (-.5,.5)])*size
    return points,[[0,2,3,1],[4,5,7,6],[0,1,5,4],[2,6,7,3],[0,4,6,2],[1,3,7,5]]


def _observations(doc,info):
    candidates=doc['candidates']
    if not 1<=len(candidates)<=512:raise ValueError('一次复核 1 至 512 个候选')
    tolerance=float(doc.get('tolerance',.1))
    if not 0<=tolerance<=10:raise ValueError('合并公差无效')
    seen=set()
    for item in candidates:
        g=item['geometry']
        if item['id'] in seen or not item['sources'] or any(not s['reference']['path'] for s in item['sources']):
            raise ValueError('观测编号重复或缺来源')
        seen.add(item['id'])
        _array(g['center_m'],3)
        rotation=np.array(g['R_work_from_object'],dtype=float)
        if (rotation.shape!=(3,3) or not np.allclose(rotation.T@rotation,np.eye(3),atol=1.e-6)
                or np.linalg.det(rotation)<.999 or min(_array(g['size_m'],3))<=0):
            raise ValueError('候选旋转或尺寸错误')
    kept,merged=src.reconcile(candidates,tolerance)
    info.update(merged=merged,sources={item['id']:item['sources'] for item in kept})
    for item in kept:
        g=item['geometry']
        points,faces=_box(g['size_m'])
        yield dict(name=item['id'],role=item['category'],geometry=(points@np.asarray(g['R_work_from_object']).T,faces),
                   location=g['center_m'],color=item.get('color','#D8D0BD'))


def _grid(doc):
    step=float(doc['step'])
    lo,hi=(_array(v,3) for v in doc['bounds'])
    if not .0001<=step<=1.e4 or np.any(hi<=lo):raise ValueError('请按米指定测量范围和体素边长')
    count=(hi-lo)/step
    if not np.allclose(count,np.rint(count),rtol=0,atol=1.e-6):raise ValueError('测量范围须为体素边长整数倍')
    size=tuple(round(x) for x in count)
    if min(size)<1 or math.prod(size)>262144:raise ValueError('请分区拟合，单区上限 262144 格')
    return lo,step,size


def _mesh(field,lo,step,mesh,info):
    from mathutils.bvhtree import BVHTree
    from collections import Counter
    verts=np.asarray(mesh['vertices'],float)
    faces=mesh['faces']
    if verts.ndim!=2 or verts.shape[1]!=3 or not np.isfinite(verts).all() or not 4<=len(faces)<=50000:
        raise ValueError('需要三维闭合网格')
    v=(verts-lo)/step
    if np.min(v)<-1.e-6 or np.any(v>np.array(field.shape)+1.e-6):raise ValueError('网格超出测量范围')
    edges=Counter()
    for face in faces:
        if len(set(face))!=len(face) or len(face)<3 or any(type(i)!=int or not 0<=i<len(v) for i in face):
            raise ValueError('无效的网格面')
        edges.update(zip(face,face[1:]+face[:1]))
    if any(k!=1 or edges[b,a]!=1 for (a,b),k in edges.items()):raise ValueError('网格未闭合或法向不连续')
    colors=mesh.get('colors',['#D8D0BD']*len(faces))
    if len(colors)!=len(faces):raise ValueError('需为每个面提供颜色')
    # 各独立闭合壳体分开射线。重叠面与端面对接时，全局奇偶计数会漏掉一次穿越。
    links={}
    for idx,face in enumerate(faces):
        for vertex in face:links.setdefault(vertex,[]).append(idx)
    left=set(range(len(faces)))
    work=0
    while left:
        component=[left.pop()]
        for idx in component:
            for vertex in faces[idx]:
                for nxt in links.pop(vertex,()):
                    if nxt in left:
                        left.remove(nxt)
                        component.append(nxt)
        verts=sorted({k for idx in component for k in faces[idx]})
        remap={j:i for i,j in enumerate(verts)}
        xyz=v[verts]
        tree=BVHTree.FromPolygons(xyz.tolist(),[[remap[j] for j in faces[i]] for i in component])
        l,t=np.maximum(0,np.floor(xyz.min(0)[:2]).astype(int))
        r,bottom=np.minimum(field.shape[:2],np.ceil(xyz.max(0)[:2]).astype(int))
        work+=(r-l)*(bottom-t)
        if work>2_000_000:raise ValueError('壳体过多，请分区拟合')
        for a,b in itertools.product(range(l,r),range(t,bottom)):
            pos=[a+.500012,b+.500023,-1.]
            hits=[]
            while True:
                point,_,_,_=tree.ray_cast(pos,(0,0,1))
                if point is None:break
                if len(hits)>len(faces):raise ValueError('重合面过多')
                hits.append(point.z)
                pos[2]=point.z+max(1.e-5,abs(point.z)*2.e-7)
            if len(hits)%2:raise ValueError('轮廓不闭合，请检查网格交叉和退化面')
            for start,end in zip(hits[::2],hits[1::2]):
                for c in range(max(0,math.ceil(start-.5)),min(field.shape[2],math.ceil(end-.5))):
                    _,_,idx,_=tree.find_nearest((a+.5,b+.5,c+.5))
                    color=colors[component[idx]]
                    if field[a,b,c] and field[a,b,c]!=color:raise ValueError('异色闭合壳体占用同一个实格')
                    field[a,b,c]=color
    info.update(mesh_faces=len(faces))


def _views(field,lo,step,doc,read,info):
    from ..workshop import image_data,IMAGES
    cameras=src.read_cameras(read(doc['cameras'],{'.bin'}))
    images=src.read_images(read(doc['images'],{'.bin'}))
    frames=doc['frames']
    if not isinstance(frames,dict) or not 2<=len(frames)<=128:raise ValueError('至少需要两个已标定的机位')
    meters=float(doc['metres_per_unit'])
    if not 1.e-8<meters<1.e8:raise ValueError('请指定 COLMAP 单位比例')
    lookup={item['id']:item for item in images}
    centers=lo+(np.indices(field.shape).reshape(3,-1).T+.5)*step
    present=np.ones(len(centers),bool)
    rgb=np.zeros_like(centers)
    stations=[]
    info['views']=[]
    for key,name in frames.items():
        if key not in lookup:raise ValueError('未找到测量帧 '+key)
        frame=lookup[key]
        if frame['camera_id'] not in cameras:raise ValueError('机位缺少相机内参')
        camera=cameras[frame['camera_id']]
        K,d=src.camera_parameters(camera)
        if min(K[0,0],K[1,1])<=0 or not np.isfinite(K).all() or not np.isfinite(d).all():raise ValueError('相机内参不合法')
        pose=frame['pose']
        station=pose[:3,3]*meters
        if not np.isfinite(pose).all():raise ValueError('相机姿态不合法')
        stations.append(station)
        path=read(name,IMAGES,path_only=True)
        pixels=image_data(path)[::-1]
        w,h=camera['size']
        if pixels.shape[:2]!=(h,w):raise ValueError('照片大小与相机不符')
        if not (pixels[:,:,3]<.5).any():raise ValueError('请提供透明底的前景图，不能把整张照片当物体')
        # 与原 rectify 一致地从校正后的坐标反查原片，避免先处理整张照片再缩小。
        camera_xyz=(centers-station)@pose[:3,:3]
        front=camera_xyz[:,2]>1.e-8
        xy=camera_xyz[:,:2]/np.where(front,camera_xyz[:,2],1.)[:,None]
        uv=src.distort(xy,d)*np.diag(K)[:2]+K[:2,2]
        if not np.isfinite(uv).all():raise ValueError('投影过大，请核对内外参')
        uv=np.floor(uv+.5)
        selected=front&((uv>=0)&(uv<[w,h])).all(1)
        i,j=uv[selected].astype(int).T
        samples=pixels[j,i]
        visible=selected.copy()
        visible[selected]=samples[:,3]>=.5
        present&=visible
        rgb[selected]+=samples[:,:3]
        info['views'].append(dict(id=key,camera=frame['camera_id'],center=station.tolist(),
            projected=int(visible.sum()),K=K.tolist(),distortion=d.tolist()))
    if np.max(np.ptp(stations,axis=0))<1.e-8:raise ValueError('重复机位，无法交叉定位')
    for item,color in zip(np.argwhere(present.reshape(field.shape)),rgb[present]):
        field[tuple(item)]=_color(color*255/len(frames))
    info['warnings']=['只恢复多个轮廓共同支持的体积，遮挡凹面需另核。颜色为可见投影平均。']


def _residual(field,lo,step,doc,info):
    # 独立的 CPU 实色体素残差法。全部候选只覆盖同色实格；留一检查以未覆盖实格为代价。
    count=int(np.count_nonzero(field))
    if not count:raise ValueError('测量无共同体积，请检查机位、尺度、遮罩或网格精度')
    limit=doc.get('limit',2000)
    if type(limit)!=int or not 1<=limit<=6000:raise ValueError('预算须为 1 到 6000')
    cover=np.zeros(field.shape,np.int32)
    boxes=[]
    work=0
    for pos in np.argwhere(field!=''):
        key=tuple(pos)
        if cover[key]:continue
        color=field[key]
        best=None
        for order in itertools.permutations(range(3)):
            a=pos.copy()
            b=a+1
            for axis in order:
                # 按连续实格扩张到相同颜色的边界，避免稀疏点之间凭空补齐。
                sl=[slice(i,j) for i,j in zip(a,b)]
                sl[axis]=slice(None)
                region=field[tuple(sl)]
                work+=region.size
                if work>100_000_000:raise ValueError('残差过多，请分区拟合')
                diff=np.flatnonzero(np.moveaxis(region!=color,axis,0).reshape(field.shape[axis],-1).any(1))
                k=np.searchsorted(diff,pos[axis])
                a[axis]=diff[k-1]+1 if k else 0
                b[axis]=diff[k] if k<len(diff) else field.shape[axis]
            sl=tuple(slice(i,j) for i,j in zip(a,b))
            score=int(np.count_nonzero(cover[sl]==0))
            if best is None or score>best[0]:best=(score,sl,a,b)
        score,sl,a,b=best
        cover[sl]+=1
        boxes.append((sl,a,b,color,score))
        if len(boxes)>12000:raise ValueError('候选过多，请分区拟合')
    pruned=[]
    kept=[]
    for i,(sl,a,b,color,score) in sorted(enumerate(boxes),key=lambda it:it[1][-1]):
        if (cover[sl]>1).all():
            cover[sl]-=1
            pruned.append(i)
        else:kept.append((sl,a,b,color))
    if len(kept)>limit:raise ValueError(f'保住同色实格需 {len(kept)} 件，超出预算 {limit}')
    if int(np.count_nonzero(cover))!=count:raise ValueError('残差剪枝丢失了测量点')
    info.update(occupied=count,total_cells=field.size,box_candidates=len(boxes),pruned=pruned,
        uncovered_cells=0,overlap_cells=int(np.count_nonzero(cover>1)),boxes=[])
    if info['overlap_cells']:info.setdefault('warnings',[]).append('同色块在内部相交，未切成互斥件。')
    for i,(sl,a,b,color) in enumerate(kept):
        unique=int(np.count_nonzero(cover[sl]==1))
        info['boxes'].append(dict(start=a.tolist(),stop=b.tolist(),color=color,leave_one_out=unique))
        yield dict(name=f'拟合{i+1}',role='scan',location=lo+(a+b)*step*.5,size=(b-a)*step,color=color)


def parts(survey):
    import re
    path=checked_path(survey,{'.json'})
    if path.stat().st_size>16*1024**2:raise ValueError('测量清单超过 16 MiB，请分区')
    data=path.read_bytes()
    doc=json.loads(data.decode('utf-8-sig'))
    possible={'mesh','xyz','points3D','frames','authoring','model','candidates'}
    if not isinstance(doc,dict) or len(possible.intersection(doc))!=1:raise ValueError('每份清单需要一个测量或建模来源')
    mode=possible.intersection(doc).pop()
    allowed={'frames':{'cameras','images','metres_per_unit'},'model':{'patch'},'authoring':{'patch'},
             'points3D':{'metres_per_unit'},'candidates':{'tolerance'}}.get(mode,set())
    grid=mode in ('mesh','xyz','points3D','frames')
    unknown=set(doc)-{mode}-allowed-({'step','bounds','limit'} if grid else set())
    if unknown:raise ValueError('不支持的测量参数 '+str(sorted(unknown)))
    info=dict(survey_sha256=hashlib.sha256(data).hexdigest(),method=mode,files={})
    def read(name,extensions,path_only=False):
        if not isinstance(name,str):raise ValueError('测量文件名无效')
        file=checked_path(path.parent/name,extensions)
        if file.stat().st_size>128*1024**2:raise ValueError('测量文件过大，请分区')
        raw=file.read_bytes()
        info['files'][name]=hashlib.sha256(raw).hexdigest()
        return file if path_only else raw
    if grid:
        lo,step,size=_grid(doc)
        field=np.full(size,'',dtype=object)
        if mode=='frames':_views(field,lo,step,doc,read,info)
        elif mode=='mesh':_mesh(field,lo,step,doc[mode],info)
        else:
            if mode=='points3D':
                scale=float(doc['metres_per_unit'])
                if not 1.e-8<scale<1.e8:raise ValueError('请指定 COLMAP 单位比例')
                colors={}
                points=src.read_points(read(doc[mode],{'.bin'}),colors)
                rows=[(v*scale).tolist()+colors[k] for k,v in points.items()]
            else:rows=doc['xyz']
            for row in rows:
                if len(row) not in (3,6):raise ValueError('点云请提供 xyz 或 xyzrgb，颜色按 0 到 255')
                v=np.floor((_array(row[:3],3)-lo)/step)
                if not ((v>=0)&(v<size)).all():raise ValueError('扫描点超出测量范围')
                rgb=_array(row[3:] or [216,208,189],3)
                if np.any((rgb<0)|(rgb>255)):raise ValueError('点云颜色须在 0 到 255')
                key=tuple(v.astype(int))
                if field[key] and field[key]!=_color(rgb):raise ValueError('同格颜色冲突，请减小体素边长')
                field[key]=_color(rgb)
            info.update(sample_count=len(rows))
        rows=list(_residual(field,lo,step,doc,info))
    elif mode=='candidates':rows=list(_observations(doc,info))
    else:rows=list(_model(doc,author.source('measurement','job',path.name,info['survey_sha256']),info))
    colors=[]
    for row in rows:
        color=row.pop('color')
        if not re.fullmatch(r'#[0-9a-fA-F]{6}',color):raise ValueError('请指定十六进制 RGB 颜色')
        colors.extend([color]*(len(row['geometry'][1]) if 'geometry' in row else 6))
    info.update(survey_colors=colors,summary=f'测量重建 · {len(rows)} 段')
    return rows,info
