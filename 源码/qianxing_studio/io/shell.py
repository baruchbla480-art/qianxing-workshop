"""千星拼装。基于自家 stage3_fallback 的最长边垂足和 stage4 的同色合并。
只使用 Blender 世界轴，最后由底座统一换基。缓存只留几何，不复用归属或编号。
"""
import math
from collections import OrderedDict, defaultdict
from types import SimpleNamespace
import bpy
import numpy as np
from .. import protocol as P
from ..assets import native
from ..project import colors
from ..project.fingerprint import _digest
from . import appearance_guard as guard

_cache=OrderedDict()
def clear(*args):
    _cache.clear()

def pixels(image):
    w,h=image.size
    if min(w,h)<1 or w*h>16777216 or len(image.pixels)!=4*w*h:
        raise ValueError('贴图没有像素或超过 1600 万像素，请检查外部文件或另存小图')
    buf=np.empty(w*h*4,np.float32)
    image.pixels.foreach_get(buf)
    return buf.reshape(h,w,4)

def required(p,ob,graph,transform=None):
    if p.kind=='proxy':
        raise ValueError(f'{p.name} 缺原模型，请补齐本机库或明确换件')
    if p.source_meta.get('uncertain'):
        raise ValueError(f'{p.name} 的面来源不明，请先核对拆合范围')
    if ob.type not in {'MESH','FONT','SURFACE','CURVE','META'}:
        raise ValueError(f'{ob.name} 无法提取表面')
    if p.kind not in ('native','primitive'):return True
    if any(mod.show_viewport and mod.type!='MIRROR' for mod in ob.modifiers):return True
    if not p.prefab_id:raise ValueError(f'{p.name} 缺少编号')
    if p.kind=='native':
        native.confirm_part(p)
    ev=ob.evaluated_get(graph)
    mat=np.asarray(ev.matrix_world)
    if transform is not None:mat=np.asarray(transform)@mat
    linear=mat[:3,:3]
    axes=linear/np.maximum(1e-15,np.linalg.norm(linear,axis=0))
    if (p.mesh_digest!=p.source_meta.get('canonical_mesh') or np.linalg.det(axes)<.999999
        or not np.allclose(axes.T@axes,np.eye(3),atol=1e-6)):return True
    if p.kind=='primitive':
        app=P.normalize_appearance(p.appearance)
        for i in {f.material_index for f in ev.data.polygons}:
            if i>=len(ev.material_slots) or guard._plain(ev.material_slots[i].material,app):return True
    if p.kind=='native' and 'materials' in p.manual_override_fields:
        try:guard.check(SimpleNamespace(parts={p.uid:p}),{p.uid:ob},[dict(uid=p.uid)])
        except ValueError:return True
    return False

def _finish(mat):
    if not mat:return {}
    node=colors.surface(mat)
    if mat.node_tree and not node:return {}
    values={}
    for field,prop,default in [('Metallic','metallic',0.),('Roughness','roughness',.53)]:
        if node and node.inputs[field].is_linked:continue
        v=float(node.inputs[field].default_value if node else getattr(mat,prop))
        values[field]=min(1.,max(0.,v))
    if abs(values.get('Metallic',0.))<1.e-5 and abs(values.get('Roughness',.53)-.53)<1.e-5:return {}
    return dict(metallic=round(values.get('Metallic',0.)*100,3),smoothness=round((1-values.get('Roughness',.53))*100,3))

def surface(mat,default,mesh):
    if not mat:return default,None,[]
    node=colors.surface(mat)
    warnings=[]
    if mat.node_tree and not node:raise ValueError('请先把程序着色器烘焙到底色贴图')
    finish=_finish(mat)
    # Blender 5.3 默认主着色器的粗糙度为 0.5，无节点时使用材质自身的 RNA 默认值。
    # 两者仍按实际值写入饰面，不能因默认值与工坊色板有别而要求接受损失。
    default_finish=(node.inputs['Metallic'].default_value==0 and node.inputs['Roughness'].default_value==.5
                    if node else mat.metallic==mat.bl_rna.properties['metallic'].default and
                    mat.roughness==mat.bl_rna.properties['roughness'].default)
    if finish and not default_finish:
        warnings.append('金属度和光滑度按千星饰面参数换算，实际反射需要对照')
    if not node:
        return colors.material_color(mat),None,warnings
    alpha=node.inputs['Alpha']
    if any(s.is_linked and s.name not in ('Base Color','Alpha') for s in node.inputs) or any(
        node.inputs[k].default_value>0 for k in ('Transmission Weight','Emission Strength','Metallic')):
        warnings.append('分色件只近似底色，反光、法线和自发光等效果仅留在原稿')
    for name in ('Coat Weight','Sheen Weight','Anisotropic','Anisotropic IOR Level','Subsurface Weight','Thin Film Thickness'):
        if name in node.inputs and (node.inputs[name].is_linked or abs(node.inputs[name].default_value)>1.e-5):
            warnings.append(name+' 仅保留在原稿')
    out=next((n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if out and any(s.is_linked for s in out.inputs if s.name!='Surface'):warnings.append('体积或位移连接仅保留在原稿')
    base=node.inputs['Base Color']
    if not base.is_linked and not alpha.is_linked:
        return colors.hex_color(base.default_value),None,warnings
    # 独立遮罩、常量底色和图像自身 Alpha 都必须遵守实际的节点连线。
    constant=tuple(base.default_value[:3]) if not base.is_linked else None
    link=base.links[0] if base.is_linked else alpha.links[0]
    blends=[]
    while link.from_node.type=='MIX_RGB':
        node=link.from_node
        if (len(blends)>=8 or node.blend_type not in ('MIX','MULTIPLY') or node.inputs[2].is_linked
                or not node.inputs[1].is_linked or (node.inputs[0].is_linked and node.name!='QX_PaletteMask')):
            raise ValueError('混合方式超出底色分解范围，请先烘焙')
        mask=node.inputs[0].is_linked
        if mask:warnings.append('白色遮罩按本机缩略图估色')
        blends.append((node.blend_type,None if mask else node.inputs[0].default_value,tuple(node.inputs[2].default_value[:3])))
        link=node.inputs[1].links[0]
    tex=link.from_node
    if (tex.type!='TEX_IMAGE' or not tex.image or tex.projection!='FLAT'
            or (constant is None and link.from_socket.name!='Color')):
        raise ValueError('请先将混合节点或程序纹理烘焙到一张 UV 底色图，再重转')
    opacity=alpha.default_value
    if alpha.is_linked:
        chan=alpha.links[0]
        if chan.from_node!=tex or chan.from_socket.name!='Alpha':
            raise ValueError('底色与透明度使用独立节点，需在副本烘焙两个通道')
        opacity=None
    vector=tex.inputs['Vector']
    uv=next((x for x in mesh.uv_layers if x.active_render),mesh.uv_layers.active)
    if vector.is_linked:
        conn=vector.links[0]
        if conn.from_node.type=='UVMAP':
            if conn.from_node.uv_map:uv=mesh.uv_layers.get(conn.from_node.uv_map)
        elif conn.from_node.type!='TEX_COORD' or conn.from_socket.name!='UV':
            raise ValueError('请先把贴图位置烘焙到 UV')
    if not uv:raise ValueError('使用了贴图但没有对应的 UV')
    if tex.interpolation!='Closest':warnings.append('贴图按像素边界拼装，滤波过渡仅留在原稿')
    return None,(tex,uv,blends,constant,opacity),warnings

def norm(v):
    d=np.linalg.norm(v)
    if d<1e-10:raise ValueError('有零长度边，无法拼装')
    return v/d

def frame(origin,x,y,z):
    a=np.eye(4)
    a[:3,:3]=np.stack([x,y,z],axis=1)
    a[:3,3]=origin
    return a

def rectangle(q):
    a,b,c,d=q
    u,v=b-a,d-a
    if (np.linalg.norm(b+d-a-c)<1e-6 and np.linalg.norm(u)>1e-6 and np.linalg.norm(v)>1e-6
            and abs(norm(u)@norm(v))<1e-6):
        return frame((a+c)/2,u,v,norm(np.cross(u,v)))

def right(q,cap):
    # -Y × +Z = -X。按输入绕序赋腿，负 X 面朝原面法线。
    a,b,c=q
    n=norm(np.cross(b-a,c-a))
    for j in range(3):
        corner,b,c=np.roll(q,-j,axis=0)
        u,v=b-corner,c-corner
        if abs(norm(u)@norm(v))<1e-7 and max(np.linalg.norm(u)/2.7,np.linalg.norm(v)/1.3)<=cap:
            yield frame(corner,-n*.01,-u/2.7,v/1.3)
            return
    i=int(np.argmax(np.linalg.norm(q-np.roll(q,-1,axis=0),axis=1)))
    a,b,c=np.roll(q,-i,axis=0)
    e=norm(b-a)
    pivot=a+e*((c-a)@e)
    for u,v in ((c-pivot,a-pivot),(b-pivot,c-pivot)):
        if min(np.linalg.norm(u),np.linalg.norm(v))<1e-9:continue
        if max(np.linalg.norm(u)/2.7,np.linalg.norm(v)/1.3)>cap:
            m=(a+b)/2
            yield from right(np.array([a,m,c]),cap)
            yield from right(np.array([m,b,c]),cap)
            return
    for u,v in ((c-pivot,a-pivot),(b-pivot,c-pivot)):
        if min(np.linalg.norm(u),np.linalg.norm(v))<1e-9:continue
        if np.cross(u,v)@n<0:u,v=v,u
        yield frame(pivot,-n*.01,-u/2.7,v/1.3)

def fit_box(v,polys,world):
    # 只认六个完整矩形面，八个角、封闭且无内面。不可用外框补孔。
    if len(v)!=8 or len(polys)!=6 or any(len(p.vertices)!=4 for p in polys):return
    size=np.ptp(v,axis=0)
    if min(size)<1e-6:return
    corners=(v-v.min(0))/size
    if not np.allclose(corners,np.round(corners),atol=1e-7) or len(np.unique(corners.round(),axis=0))!=8:return
    corners=corners.round()
    sides={tuple(sorted(np.where(corners[:,i]==k)[0])) for i in range(3) for k in range(2)}
    if {tuple(sorted(p.vertices)) for p in polys}!=sides:return
    if any(rectangle(v[list(p.vertices)]) is None for p in polys):return
    mat=world@frame((v.min(0)+v.max(0))/2,*np.diag(size))
    if np.linalg.det(mat[:3,:3])<0:mat[:3,0]*=-1
    axes=mat[:3,:3]/np.linalg.norm(mat[:3,:3],axis=0)
    if np.allclose(axes.T@axes,np.eye(3),atol=1e-6):return mat

def reduce_faces(pts,polys,quality,p):
    # 只在同材质、同归属三角网格内处理。相邻异色面和开边按边界锁定。
    from .simplify import simplify_mesh
    f=np.array([list(x.vertices) for x in polys],dtype=int)
    ids=[x.index for x in polys]
    notes=[]
    if quality!='high' and not any(p.locks.values()) and not p.source_meta.get('segments'):
        v,t,stats=simplify_mesh(pts,f,tolerance_mm=.35 if quality=='balanced' else 1.2,snap=True)
        if len(t)<len(f) or stats['adjusted']:
            refs=[ids[j] for j in stats['retained_slots']]
            for edit in stats['collapsed']:
                src=[ids[j] for j in edit['from_faces']]
                for j in edit['to_faces']:refs[j]=src
            notes=[dict(adjusted=stats['adjusted'],faces=[ids[j] for e in stats['collapsed'] for j in e['from_faces']][:64],
                        notes=[f"锁边精简 {len(f)} → {len(t)} 面，偏差上限 {stats['max_change_mm_bound']:.4g} 毫米"])]
            ids,pts,f=refs,v,t
    # 仅共享反向边且四角在同一平面并成直角时合并，保留两个原面号。
    edges={}
    merged={}
    for i,tri in enumerate(f):
        for a,b,c in (tri,np.roll(tri,1),np.roll(tri,2)):
            existing=edges.get((b,a))
            if existing is not None and not p.source_meta.get('segments'):
                j,d=existing
                if j in merged:continue
                quad=pts[[a,d,b,c]]
                if rectangle(quad) is not None:
                    merged[i]=(quad,[ids[j],ids[i]])
                    merged[j]=None
                    break
            edges[(a,b)]=(i,c)
    return [merged.get(i,(pts[tri],ids[i])) for i,tri in enumerate(f) if merged.get(i,True) is not None],notes

def _texture_owners(ts,owners,pts,uv,mesh):
    """Treat two contiguous, affine UV triangles forming a true planar rectangle as one region."""
    candidates={}
    labels=owners.copy()
    used=set()
    for i,t in enumerate(ts):
        if len(mesh.polygons[owners[i]].vertices)!=3:continue
        tri=list(t.vertices)
        for k in range(3):
            a,b,c=tri[k],tri[(k+1)%3],tri[(k+2)%3]
            prev=candidates.get((b,a))
            if prev is not None:
                j,d,m=prev
                if j in used:continue
                q=pts[[a,d,b,c]]
                if rectangle(q) is None or np.linalg.norm(q[0]+q[2]-q[1]-q[3])>1.e-9:continue
                left=np.roll(np.asarray(uv[i],float),-k,axis=0)
                right=np.roll(np.asarray(uv[j],float),-m,axis=0)
                if not np.allclose(left[:2],right[[1,0]],rtol=0,atol=1.e-10):continue
                if np.linalg.norm(left[0]+left[1]-left[2]-right[2])>1.e-10:continue
                labels[i]=owners[j]
                used.update((i,j))
                break
            candidates[a,b]=(i,c,k)
    return labels

def bottom_factor(p,request):
    """外层按组试档。局部精度、锁定及作者指定保留的部位一律用原档。"""
    values=request.get('_bottom_factor_by_uid',{})
    if not isinstance(values,dict):raise ValueError('底面试档需要部件编号与倍率')
    factor=values.get(p.uid,1)
    if type(factor) is not int or factor not in (1,2,4,8,16):
        raise ValueError('底面分色倍率只支持 1、2、4、8、16')
    if factor==1:return 1
    meta=p.source_meta
    if (p.uid in request.get('part_quality',{}) or 'qx_quality' in p.params
            or any(p.locks.values()) or p.uid in (request.get('voxel') or {}).get('parts',())):
        return 1
    keep=request.get('pack_keep',())
    if any(k in keep for k in (p.uid,p.semantic_role,meta.get('owner_id'),p.parent_uid,str(p.params.get('part_id','')))):
        return 1
    if (p.link.get('exceptions') or p.manual_override_fields or meta.get('manual_origins')
            or any(m.get(k) for m in (p.params,meta,meta.get('painting') or {})
                   for k in ('manual','protect','protect_detail','keep_detail','protected_pixels',
                             'protect_paths','protect_curves'))):
        return 1
    return factor


def _downward(vertices,triangles,world):
    # 叉积分量在镜像下会整体翻转。补偿行列式符号后等价于法线的逆转置。
    # 先算局部边再做变换，大平移不会掩盖细小的倾斜。
    linear=np.asarray(world,float)[:3,:3]
    sign=np.linalg.slogdet(linear)[0]
    if not sign or not len(triangles):return []
    points=vertices[np.asarray(triangles)]
    a,b=((points[:,i]-points[:,0])@linear.T for i in (1,2))
    normal=np.cross(a,b)*sign
    z=normal[:,2]
    return np.flatnonzero((z<0)&(np.hypot(normal[:,0],normal[:,1])<=-z*1.e-6)).tolist()


def compile_mesh(p,ev,mesh,world,quality,cap,bake_size=None,*,capture=lambda rows:None,alpha_cutoff=0.,voxel=None,bottom_factor=1,surface_options=None):
    from .exchange import vertices,tx
    from ..workart.texture import split_texture,merge_rectangles
    v=vertices(mesh)
    pts=tx(v,world)
    if not len(mesh.polygons) or not np.isfinite(pts).all():raise ValueError('没有有效表面，请先给线条加厚或补面')
    if len(mesh.polygons)>100000:raise ValueError('超过十万面，请在原稿加减面修改器或分部位处理')
    data=[]
    notes=[]
    raster=[]
    direct=(surface_options or {}).get('direct') if p.uid in (surface_options or {}).get('parts',()) else None
    if direct:
        selected=[]
        original_capture=capture
        capture=selected.extend
        surface_options={k:v for k,v in surface_options.items() if k not in ('parts','direct')}
    buckets=defaultdict(list)
    for poly in mesh.polygons:buckets[poly.material_index].append(poly)
    mesh.calc_loop_triangles()
    tris=defaultdict(list)
    for t in mesh.loop_triangles:tris[t.polygon_index].append(t)
    def add(q,color,face):
        q=np.asarray(q,float)
        if len(q)==4:
            box=rectangle(q)
            if box is not None:
                data.append(('plane',box,color,face));return
            raise ValueError('非矩形四边面需先三角化')
        if np.linalg.norm(np.cross(q[1]-q[0],q[2]-q[0]))<1e-12:raise ValueError(f'第 {face+1} 面有零面积三角形')
        for mat in right(q,cap):data.append(('triangle_patch',mat,color,face))
    def emit_texture(ts,uv,bitmap,extension,slot,**meta):
        if voxel:
            from ..workart.texture import _image
            tex=(*_image(bitmap),extension)
            raster.extend(dict(p=pts[list(t.vertices)],face=t.polygon_index,uv=coords,tex=tex)
                          for t,coords in zip(ts,uv))
            notes.append(dict(slot=slot,**meta))
            return
        faces=[list(t.vertices) for t in ts]
        owners=[t.polygon_index for t in ts]
        labels=_texture_owners(ts,owners,pts,uv,mesh)
        bottom=_downward(v,faces,world) if bottom_factor>1 and 'uv_layer' in meta else []
        if surface_options and surface_options['mode']!='classic' and ('uv_layer' in meta or 'bake' in meta):
            from .surface_engine import split
            cut=split(pts,faces,uv,bitmap,quality,extension,alpha_cutoff,surface_options,bottom,bottom_factor,
                      owners=labels,cap=cap)
            if cut.get('warning'):meta.setdefault('notes',[]).append(cut['warning'])
        else:
            cut=split_texture(pts,faces,uv,bitmap,quality,extension=extension,alpha_cutoff=alpha_cutoff,
                              bottom_faces=bottom,bottom_factor=bottom_factor)
        loss=cut['loss']
        if 'bottom' in loss:
            stats=loss['bottom']
            stats['polygons']=sorted({owners[j] for j in stats['faces']})
        for loc in loss['locations']+loss['openings']+loss.get('restored_locations',[]):
            loc.update(part=p.uid,polygon=owners[loc['face']],material_slot=slot)
        if surface_options and surface_options['mode']=='pixel' and cut['triangles']:
            from .surface_engine import layer_unpaired
            layer_unpaired(cut,pts[np.asarray(faces)],uv,owners,labels,cap)
            if loss.get('surface_engine',{}).get('triangle_layers'):
                meta.setdefault('notes',[]).insert(0,cut['warning'])
        notes.append(dict(slot=slot,loss=loss,faces=sorted({owners[j] for j in loss['changed_faces']}),**meta))
        capture([dict(points=row['points'],face=owners[row['face']],color=row['color'],
                      **({'reconstructed':True} if 'layer' in row else {})) for row in cut['triangles']])
        # Preserve the layer geometry before native size splitting. UV coverage and
        # the topmost colour have already been checked against the original grid.
        for row in cut.get('planes',()):
            ids=sorted({owners[j] for j in row['faces']})
            q=row['points']
            capture([dict(points=[q[0],q[k],q[k+1]],face=ids[0],color=row['color'],reconstructed=True)
                     for k in (1,2)])
            add(q,row['color'],ids[0] if len(ids)==1 else ids)
        for item in loss.get('surface_engine',{}).get('layer_changes',()):
            item.update(part=p.uid,polygons=sorted({owners[j] for j in item['faces']}),material_slot=slot)
        if loss.get('surface_engine',{}).get('actual')=='smart':
            from .surface_engine import island_rectangles
            aligned=island_rectangles(cut['triangles'],labels)
        else:
            aligned=merge_rectangles(cut['triangles'],labels)
        for row in aligned:
            ids=sorted({owners[j] for j in row.get('triangle_sources',[row['face']])})
            add(row['points'],row['color'],ids[0] if len(ids)==1 else ids)

    for i,polys in buckets.items():
        mat=ev.material_slots[i].material if i<len(ev.material_slots) else None
        try:
            color,image,warn=surface(mat,p.appearance.get('color') or '#FFFFFF',mesh)
            if image and image[0].extension not in ('REPEAT','MIRROR'):
                layer=image[1]
                if any(not 0<=v<=1 for f in polys for j in f.loop_indices for v in layer.data[j].uv):
                    raise ValueError('裁切或延展超出贴图边界，需在副本上烘焙')
        except ValueError as why:
            from .bake import albedo
            try:bitmap,coords,how=albedo(ev,mesh,i,quality,bake_size)
            except (RuntimeError,ValueError,TypeError) as exc:
                raise ValueError(f'{mat.name} 自动烘焙失败，原节点已保留。{exc} · {why}') from exc
            ts=[t for f in polys for t in tris[f.index]]
            uv=[[coords[k] for k in t.loops] for t in ts]
            emit_texture(ts,uv,bitmap,'EXTEND',i,bake=how,
                         notes=[f"按 {how['resolution']} 像素临时烘焙。请对照透明边界、细线、接缝与原稿中的反射。"])
            continue
        if warn:notes.append(dict(slot=i,faces=[x.index for x in polys],notes=warn))
        if not image:
            shader=colors.surface(mat) if mat else None
            opacity=(shader.inputs['Alpha'].default_value if shader else mat.diffuse_color[3] if mat else 1.)
            if opacity<1.:
                ts=[t for f in polys for t in tris[f.index]]
                bitmap=np.asarray([[(*colors.rgba(color)[:3],opacity)]])
                emit_texture(ts,[[[0.,0.]]*3 for _ in ts],bitmap,'EXTEND',i,texture='材质透明度')
                continue
            if voxel:
                rgb=tuple(bytes.fromhex(color.lstrip('#')))
                raster.extend(dict(p=pts[list(t.vertices)],face=f.index,color=rgb)
                              for f in polys for t in tris[f.index])
                continue
            if direct:
                capture([dict(points=pts[list(t.vertices)],face=f.index,color=color)
                         for f in polys for t in tris[f.index]])
                continue
            from .compact import blocks,merge
            offset=len(data)
            allow=not p.source_meta.get('segments') and not any(p.locks.values()) and not p.params.get('sockets')
            if len(buckets)==1:
                box=fit_box(v,polys,world)
                if box is not None:return [('box',box,color,None)],notes
                if not p.source_meta.get('segments') and not any(p.locks.values()):
                    boxes=blocks(v,polys,world,color,fit_box)
                    if boxes:return boxes,notes
                    from .fitting import fit
                    match=fit(v,mesh,world,quality)
                    if match is not None:
                        kind,matrix,error=match
                        if max(np.linalg.norm(matrix[:3,:3],axis=0))<=cap:
                            notes.append(dict(slot=i,fitted=kind,error_mm=error))
                            return [(kind,matrix,color,None)],notes
            capture([dict(points=pts[list(t.vertices)],face=f.index,color=color)
                     for f in polys for t in tris[f.index]])
            if len(polys)>1 and all(len(f.vertices)==3 for f in polys):
                pieces,changes=reduce_faces(pts,polys,quality,p)
                for q,owner in pieces:add(q,color,owner)
                if allow:
                    from .reduction import choose,_cost
                    data[offset:]=merge(data[offset:])
                    # 先比较实际拆成几件。有时减了面，切出的直角片反而更多。
                    if changes:
                        original=data[offset:]
                        del data[offset:]
                        for q,owner in reduce_faces(pts,polys,'high',p)[0]:add(q,color,owner)
                        unchanged=merge(data[offset:])
                        if _cost(unchanged,cap)<=_cost(original,cap):
                            data[offset:]=unchanged
                            changes=[]
                        else:data[offset:]=original
                    data[offset:],changes=choose(pts,polys,color,quality,cap,data[offset:],changes)
                for item in changes:item['slot']=i
                notes.extend(changes)
                continue
            for f in polys:
                q=pts[list(f.vertices)]
                if len(q)==4 and rectangle(q) is not None:add(q,color,f.index)
                else:
                    if not tris[f.index]:raise ValueError(f'第 {f.index+1} 面无法三角化')
                    for tri in tris[f.index]:add(pts[list(tri.vertices)],color,f.index)
            if allow:data[offset:]=merge(data[offset:])
            continue
        tex,layer,blends,constant,opacity=image
        bitmap=pixels(tex.image)
        if not tex.image.is_float and tex.image.colorspace_settings.name=='sRGB':
            rgb=bitmap[:,:,:3]
            rgb[:]=np.where(rgb<=.04045,rgb/12.92,((rgb+.055)/1.055)**2.4)
        if constant is not None:bitmap[:,:,:3]=constant
        if opacity is not None or tex.image.alpha_mode=='NONE':
            bitmap[:,:,3]=1. if opacity is None else opacity
        for mode,t,swatch in reversed(blends):
            current=bitmap[:,:,:3]
            factor=(current.min(axis=2,keepdims=True)>.955).astype(float) if t is None else t
            target=current*swatch if mode=='MULTIPLY' else np.array(swatch)
            current[:]=current+(target-current)*factor
        if (p.params.get('qx_wall_face') and not voxel and not direct and len(buckets)==1
                and tex.extension=='REPEAT' and not ev.modifiers and not p.manual_override_fields):
            from ..project.wall_face import grid
            tiled=grid(mesh,layer,bitmap,fit_box(v,polys,world))
            if tiled:
                pieces,detail=tiled
                return pieces,notes+[detail]
        ts=[t for f in polys for t in tris[f.index]]
        uv=[[list(layer.data[k].uv) for k in t.loops] for t in ts]
        emit_texture(ts,uv,bitmap,tex.extension,i,texture=tex.image.name,uv_layer=layer.name)
    if direct:
        from .reduction.original import build
        data.clear()
        original_capture(selected)
        build(p,mesh,selected,direct,add,notes,original_capture)
    if voxel:
        from .voxel.build import emit
        raster.sort(key=lambda t:t['face'])
        # The marching-cubes source triangles are provisional until the
        # channel probes pass. Never mix rejected geometry into the seam audit.
        pending=[]
        attempt=emit(raster,voxel,alpha_cutoff,cap,data,pending.extend,add)
        stats=attempt['voxel']
        if voxel.get('preserve_openings') and stats['blocked_centers']:
            original,details=compile_mesh(p,ev,mesh,world,'high',cap,bake_size,capture=capture,
                alpha_cutoff=alpha_cutoff,surface_options={'mode':'classic'})
            stats.update(actual='source',attempt_pieces=len(data),source_pieces=len(original))
            attempt['notes'].insert(0,f"体素试拼挡住 {stats['blocked_centers']} 处孔中心，本件已改用原表面。"
                                      f"切分前 {len(data)} → {len(original)} 件。请在拼装稿核对通行和预算。")
            return original,[attempt,*details]
        capture(pending)
        notes.append(attempt)
    if not data:
        holes=[x['loss'] for x in notes if 'loss' in x]
        if not holes or any(not x['cutout_area'] or x['output_area']>0 for x in holes):
            raise ValueError('空转换，已阻止漏件')
    return data,notes

def convert(p,ob,graph,request,*,transform=None,group=None,descriptor=None):
    from .exchange import tx,split_large
    ev=ob.evaluated_get(graph)
    world=np.asarray(ev.matrix_world,float)
    if transform is not None:world=np.asarray(transform)@world
    quality=request.get('part_quality',{}).get(p.uid,p.params.get('qx_quality',request.get('quality','balanced')))
    if quality not in ('high','balanced','light'):raise ValueError('精度请选择 high / balanced / light')
    from .exchange import scale_limit
    parent_request=request
    alpha_cutoff=request.get('alpha_cutoff',0.)
    if type(alpha_cutoff) not in (float,int) or not 0<=alpha_cutoff<=1:
        raise ValueError('透明阈值 alpha_cutoff 需在 0 和 1 之间')
    request=scale_limit(request,dict(group=group or p.export_group,part_id=p.uid,row=dict(name=p.name),collection=ob.users_collection[0].name if ob.users_collection else p.export_group))
    cap=50*min(1.,float(request.get('host_scale',1.))) if request.get('mode')!='static_entities' else 50.
    if not .005<=cap<=50:raise ValueError('宿主倍率过小或非有限数')
    from .reduction import engine
    voxel=request.get('voxel')
    if voxel and p.uid not in voxel['parts']:voxel=None
    if voxel and ob.type!='MESH':raise ValueError('请明确选择自由网格进行体素转换')
    from .surface_engine import options
    surface_options=options(request.get('surface_options',{}),quality)
    factor=bottom_factor(p,request)
    key=(p.uid,_digest([engine(),p.params.get('sockets'),p.mesh_digest,p.source_meta.get('observed',{}).get('materials'),world.tolist(),
                         p.appearance,p.locks,p.source_meta.get('face_origins'),p.source_meta.get('segments'),quality,cap,request.get('bake_size'),alpha_cutoff,voxel,surface_options]),factor)
    cached=key in _cache and p.uid not in request.get('refresh',[])
    if not cached:
        mesh=ev.to_mesh(preserve_all_data_layers=True,depsgraph=graph)
        try:
            from ..modeling.surgery import origins
            table=origins(p,mesh)
            finishes={i:_finish(s.material) for i,s in enumerate(ev.material_slots)}
            slots=[poly.material_index for poly in mesh.polygons]
            source=[]
            result=(*compile_mesh(p,ev,mesh,world,quality,cap,request.get('bake_size'),
                                  alpha_cutoff=alpha_cutoff,capture=source.extend,voxel=voxel,bottom_factor=factor,surface_options=surface_options),table,finishes,slots,source)
        finally:ev.to_mesh_clear()
        for k in list(_cache):
            if k[0]==p.uid and (k[1]!=key[1] or p.uid in request.get('refresh',[])):del _cache[k]
        _cache[key]=result
        while len(_cache)>256:_cache.popitem(last=False)
    data,notes,table,finishes,slots,source=_cache[key]
    if len(data)>60000:raise ValueError(f'该部位需 {len(data)} 件，请降低精度或拆分部位')
    if not data:
        parent_request.setdefault('_empty_surfaces',[]).append(p.uid)
        parent_request.setdefault('_empty_losses',{})[p.uid]=notes
        return []
    issues=[x for x in notes if x.get('notes') or x.get('loss',{}).get('loss_pixels')]
    grout=any('wall_grout' in x for x in notes)
    sources=[]
    for idx,(kind,mat,color,face) in enumerate(data):
        spec=P.get_primitive_spec(kind,include_extra=True)
        tid=spec['prefab_id']
        pts=native.actual(tid)[0]
        if kind=='plane':
            pts=pts.copy();pts[:,2]=0
        uid=f'{p.uid}~{idx+1}'
        from .receipts import flatten
        slot=slots[next(flatten(face),0)]
        app=P.normalize_appearance(dict(color=color,**finishes.get(slot,{})))
        row=dict(name=f'{p.name} · {idx+1}',template_id=tid,source_id=uid,appearance=app,
                 collision=p.collision and not (grout and idx),climbable=p.climbable and not (grout and idx),
                 **P.math3d.blender_matrix_to_native_trs(mat))
        extra=dict(model_visible=p.model_visible,out_of_range_display_mode=p.out_of_range_display_mode,
                   enable_out_of_range_run=p.enable_out_of_range_run)
        src=dict(uid=uid,group=group or p.export_group,row=row,extra=extra,world=tx(pts,mat),matrix=mat,
                 static=p.is_static,proxy=False,part_id=p.uid,source_ids=(p.uid,),face=face,converted=True,
                 quality=quality,issues=bool(issues),cached=cached,loss=notes if idx==0 else [],collection=ob.users_collection[0].name if ob.users_collection else p.export_group)
        src['lineage']=[table[i] for i in flatten(face)] if face is not None else table
        if descriptor:src['group_plan']=descriptor
        sources.extend(split_large(src,SimpleNamespace(uid=p.uid,shape=kind),request))
    if any(x.get('loss') for x in notes):
        from ..workart.surface_audit import bind_outputs
        from copy import deepcopy
        detail=deepcopy(notes)
        bind_outputs(detail,sources)
        sources[0]['loss']=detail
        for row in sources[1:]:row['loss']=[]
    from .seams import track
    return track(sources,source)

