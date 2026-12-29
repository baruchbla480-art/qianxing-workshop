"""编号拼图与视觉复选。参考图和候选图各自独立返回，便于实际看图比较。
三视图直接光线求交本机 GLB，不往当前稿或渲染场景加入任何物体。
"""
from functools import lru_cache
import uuid
import bpy
import numpy as np
from mathutils.bvhtree import BVHTree
from . import native,measurement,collections,photos
from .. import workshape
from ..config import WORK,checked_path


@lru_cache(64)
def _render(path,digest,azimuth,elevation,size=180,texture=False):
    points,faces=native._read(path,digest)
    # 每个角度都按投影边界居中，保留宽高比例、透空和遮挡。
    a,b=np.deg2rad((azimuth,elevation))
    right=np.array([np.cos(a),np.sin(a),0.])
    eye=np.array([np.sin(a)*np.cos(b),-np.cos(a)*np.cos(b),np.sin(b)])
    up=np.cross(eye,right)
    v=points@np.stack([right,up,eye],axis=1)
    v-=(v.min(0)+v.max(0))*.5
    v*=(size-8)/max(np.ptp(v[:,:2],axis=0).max(),1.e-8)
    tree=BVHTree.FromPolygons(v.tolist(),faces.tolist(),all_triangles=True)
    image=np.zeros((size,size,4),np.float32)
    ids=np.full((size,size),-1,np.int32) if texture else None
    h=float(v[:,2].max()+2.)
    center=(size-1)/2.
    base=np.array([.81,.87,.95])
    for y in range(size):
        for x in range(size):
            _,n,i,d=tree.ray_cast((x-center,y-center,h),(0,0,-1))
            if n is None:continue
            if texture:ids[y,x]=i
            if n.z<0:n=-n
            light=.35+.62*max(0.,-.4*n.x+.55*n.y+.73*n.z)
            image[y,x,:3]=base*light
            image[y,x,3]=1
    if not image[:,:,3].any():raise ValueError('此角度没有可见面')
    if texture:
        try:return _textured(path,v,faces,ids,center)
        except (KeyError,IndexError,TypeError,RuntimeError,ValueError,ArithmeticError):
            # 不把灰模当成真实颜色。调用者据第二项将主色明确标为未知。
            return image,False
    return image


def _textured(path,verts,faces,ids,center):
    """按实际命中的三角面与正交投影重心坐标采样 GLB 内嵌底色贴图。"""
    from . import raw_glb,surface
    doc,buf=raw_glb.load(path)
    cache,owned={},[]
    out=np.zeros((*ids.shape,4),np.float32)
    start=offset=0
    try:
        for node in doc['scenes'][doc.get('scene',0)]['nodes']:
            for primitive in surface.primitives(doc,node):
                attrs=primitive['attributes']
                count=doc['accessors'][attrs['POSITION']]['count']
                end=start+doc['accessors'][primitive.get('indices',attrs['POSITION'])]['count']//3
                y,x=np.where((ids>=start)&(ids<end))
                vertex_offset=offset
                start=end
                offset+=count
                if not len(y):continue
                mat=doc['materials'][primitive['material']]
                values=mat.get('pbrMetallicRoughness',{})
                factor=np.asarray(values.get('baseColorFactor',[1.,1.,1.,1.]))
                tint=np.where(factor[:3]<=.0031308,factor[:3]*12.92,1.055*factor[:3]**(1/2.4)-.055)
                tex=values.get('baseColorTexture')
                if not tex:
                    if 'baseColorFactor' not in values:raise ValueError('无底色信息')
                    out[y,x]=np.r_[tint,factor[3]]
                    continue
                extensions=tex.get('extensions',{})
                if set(extensions)-{'KHR_texture_transform'}:raise ValueError('不支持的贴图变换')
                transform=extensions.get('KHR_texture_transform',{})
                texcoord=attrs['TEXCOORD_'+str(transform.get('texCoord',tex.get('texCoord',0)))]
                uv=raw_glb.acc(doc,buf,texcoord)
                if uv.dtype.kind=='u':uv=uv/np.iinfo(uv.dtype).max
                hit=faces[ids[y,x]]
                a,b,c=verts[hit,:2].transpose(1,0,2)
                def cross(u,v):return u[:,0]*v[:,1]-u[:,1]*v[:,0]
                q=np.stack((x,y),axis=1)-center-a
                area=cross(b-a,c-a)
                if np.any(np.abs(area)<1.e-14):raise ValueError('三角面投影不稳定')
                v=cross(q,c-a)/area
                w=cross(b-a,q)/area
                st=np.einsum('ij,ijk->ik',np.stack((1-v-w,v,w),axis=1),uv[hit-vertex_offset])
                if transform:
                    angle=float(transform.get('rotation',0))
                    c0,s0=np.cos(angle),np.sin(angle)
                    st=(st*transform.get('scale',[1,1]))@np.array([[c0,s0],[-s0,c0]])+transform.get('offset',[0,0])
                im=surface.picture(doc,buf,tex['index'],cache,owned)
                width,height=im.size
                img=surface._pixels(im).reshape(height,width,4)
                u,v=st.T
                sampler=doc['textures'][tex['index']].get('sampler')
                wrap=doc['samplers'][sampler] if sampler is not None else {}
                def coord(t,n,axis):
                    mode=wrap.get(axis,10497)
                    if mode==33648:t=1-abs(t%2-1)
                    elif mode==10497:t=t%1
                    return np.clip(np.floor(t*n).astype(int),0,n-1)
                sample=img[height-1-coord(v,height,'wrapT'),coord(u,width,'wrapS')]
                out[y,x,:3]=sample[:,:3]*tint
                out[y,x,3]=1 if mat.get('alphaMode','OPAQUE')=='OPAQUE' else sample[:,3]*factor[3]
        if start!=len(faces) or not (out[:,:,3]>.25).any():raise ValueError('没有可辨色的表面')
        return out,True
    finally:
        for image in owned:bpy.data.images.remove(image)


def replacement(row):
    path,digest=native._checked_row(native.catalog().by_id[row['id']])
    return _render(str(path),digest,37,22,96,True)


def angles(row):
    path,digest=native._checked_row(native.catalog().by_id[row['id']])
    for pair in ((0,0),(90,0),(37,22),(150,24)):
        try:yield pair,_render(str(path),digest,*pair,64)
        except ValueError:continue


def _all_angles(row):
    yield from angles(row)
    path,digest=native._checked_row(native.catalog().by_id[row['id']])
    for pair in ((180,0),(270,0),(0,90),(-43,28),(0,0),(90,0),(37,22),(150,24)):
        try:pixels,colored=_render(str(path),digest,*pair,64,True)
        except ValueError:continue
        if colored or pair in ((180,0),(270,0),(0,90),(-43,28)):
            yield pair,pixels,colored


def _view(row,angle):
    path,digest=native._checked_row(native.catalog().by_id[row['id']])
    return _render(str(path),digest,*angle)


def _details(result,load):
    assets=result['assets']
    panels=[]
    result['columns']=['本机小图，缺图补模型斜视','正面','侧面','斜后方']
    for row in assets:
        pics=[load(row,True)]
        errors=[]
        for angle in ((0,0),(90,0),(150,24)):
            try:pics.append(_view(row,angle))
            except (ValueError,OSError,KeyError,RuntimeError) as exc:
                errors.append(dict(angle=angle,reason=str(exc)))
                pics.append(None)
        row['meshViews']=3-len(errors)
        if errors:row['viewErrors']=errors
        panels.append(workshape.sheet([dict(row,column=i) for i in range(4)],
                       lambda item:pics[item['column']],columns=4,tile=240))
    return np.concatenate(panels[::-1],axis=0)


def sheet(r,doc):
    from ..workshop import image_data,IMAGES
    cat=native.catalog()
    options=dict(r.get('options',{}))
    details=options.pop('views',False)
    shared=options.pop('shared',False)
    multi=options.pop('angles',False)
    if type(shared)!=bool or type(multi)!=bool:raise ValueError('跨作品与多角度筛选须为布尔值')
    if multi and not r.get('image'):raise ValueError('多角度比轮廓需要一张参考图')
    settings=collections.shared_settings() if shared else doc.settings
    include_reference=options.pop('include_reference',True)
    if type(details)!=bool or type(include_reference)!=bool:raise ValueError('复看和附参考图开关须为布尔值')
    options.setdefault('limit',min(len(options.get('shortlist') or ()),36) or 30)
    if options['limit']>36:raise ValueError('一页最多 36 项')
    pending=[]
    for k in ('favorites','recent'):
        if options.get(k) is True:
            options[k],lost=collections.resolve(cat,collections.records(settings,k))
            pending.extend(dict(e,collection=k) for e in lost)
        elif options.get(k) is False:options[k]=None
        elif options.get(k) is not None:raise ValueError('收藏和最近使用筛选需要布尔值')
    ref=None
    if r.get('image'):
        from hashlib import sha256
        path=checked_path(r['image'],IMAGES)
        ref=image_data(path)
        if path.stat().st_size<=2_000_000 and sha256(path.read_bytes()).hexdigest() in photos.PHOTOS:
            ref=photos.foreground(ref)
    def load(a,fill=False):
        try:
            thumb=cat.thumb_path(a['id'])
            pixels=image_data(thumb)
            if fill:a.update(pictureSource=photos.SOURCE if thumb.stem in photos.PHOTOS else '本机小图',originalImage=str(thumb))
            return pixels
        except (ValueError,OSError,RuntimeError,KeyError):
            if fill:
                try:
                    pixels,colored=replacement(a)
                    a['pictureSource']='GLB 表面贴图估色' if colored else '实物表面补图，仅看形状'
                    return pixels
                except (ValueError,OSError,KeyError,RuntimeError):
                    a['pictureSource']='缺图，按文字核对'
    if set(options)&{'measure','feature','progress','load','image','view_features'}:raise ValueError('不接受外部读取器')
    wm=bpy.context.window_manager
    wm.progress_begin(0,100)
    try:
        result=workshape.search(cat,r.get('query',''),image=ref,load=load,
            feature=measurement.feature,view_features=_all_angles if multi else None,
            measure=lambda row:measurement.inspect(row['id'],geometry_only=True),
            progress=lambda i,n:wm.progress_update(int(100*i/max(1,n))),**options)
    finally:wm.progress_end()
    result['shared']=shared
    if pending:result['pending']=pending
    if cat.offline:result['offline']=cat.offline
    if cat.stale:result['stale']=cat.stale
    if not result['assets']:
        if not result['totalMatched']:
            result['assemblies']=[dict(key=k,name=d.get('name',k)) for k,d in doc.definitions.items() if d.get('qx_assembly')]
            result['alternatives']=['list_assemblies','mesh','shape']
        return dict(result,message='没有匹配，试试 '+'、'.join(result['didYouMean']) if result['didYouMean'] else
                    ('本页没有更多候选' if result['totalMatched'] else '没有匹配，请放宽范围或保留自由造型'))
    result['selection']=[a['identity'] for a in result['assets']]
    result['nextStep']='对照参考图与编号，按优先顺序把候选 identity 放进 options.shortlist 并设置 views=true 复看。试摆请同时给 id 和 identity。'
    if details:
        data=_details(result,load)
        result['method']+=' · 从左到右为本机图、正面、侧面、斜后方'
    else:data=workshape.sheet(result['assets'],lambda a:load(a,True))
    path=checked_path(WORK/'素材拼图'/(uuid.uuid4().hex+'.png'),{'.png'},write=True)
    path.parent.mkdir(parents=True,exist_ok=True)
    # 缩略图读出的是 sRGB 字节值。用浮点图保存会再做一次线性转 sRGB，深棕色变灰。
    img=bpy.data.images.new('编号拼图',data.shape[1],data.shape[0],alpha=True,float_buffer=False)
    try:
        img.pixels.foreach_set(np.ascontiguousarray(data,dtype=np.float32).ravel())
        img.filepath_raw=str(path)
        img.file_format='PNG'
        img.save()
    finally:bpy.data.images.remove(img)
    bpy.context.scene.qx.last_picture=str(path)
    return dict(result,picture=str(path),reference=str(checked_path(r['image'],IMAGES)) if ref is not None and include_reference else '',
                message=f'拼图 {len(result["assets"])} 件 · {result["method"]}，请对照原图挑选')


