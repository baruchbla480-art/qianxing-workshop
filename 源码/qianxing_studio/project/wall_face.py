"""门口用整墙的坐标取原图局部。工程保存真实 UV，千星不支持原生模板裁图。"""
from functools import lru_cache
import numpy as np
from ..assets import native,raw_glb

SLOT='千星墙板·连续饰面'
CORNERS=((-1,-1,-1),(1,-1,-1),(1,1,-1),(-1,1,-1),
         (-1,-1,1),(1,-1,1),(1,1,1),(-1,1,1))
FACES=((0,1,5,4),(3,7,6,2),(0,4,7,3),(1,2,6,5),(4,5,6,7),(0,3,2,1))


def template(asset):
    path,digest=native.checked_model(asset)
    return _template(str(asset),str(path),digest)


@lru_cache(maxsize=12)
def _template(asset,path,digest):
    from ..assets.surface import primitives
    data,buf=raw_glb.load(path)
    items=[p for i in data['scenes'][data.get('scene',0)]['nodes'] for p in primitives(data,i)]
    if len(items)!=1 or 'TEXCOORD_0' not in items[0]['attributes'] or 'material' not in items[0]:
        return None
    item=items[0]
    mat=item['material']
    tex=data['materials'][mat].get('pbrMetallicRoughness',{}).get('baseColorTexture')
    if not tex or tex.get('texCoord',0) or tex.get('extensions',{}).get('KHR_texture_transform'):
        return None
    uv=raw_glb.acc(data,buf,item['attributes']['TEXCOORD_0'])
    if uv.dtype.kind in 'ui':uv=uv.astype(float)/np.iinfo(uv.dtype).max
    uv[:,1]=1-uv[:,1]
    pts,tris=native.actual(asset)
    if len(uv)!=len(pts):return None
    faces=[]
    for side in (-1,1):
        depth=side*pts[:,1]
        ids=np.unique(tris[np.all(depth[tris]>depth.max()-1.e-5,axis=1)])
        if len(ids)<3:return None
        xy=(pts[ids][:,[0,2]]-pts.min(axis=0)[[0,2]])/np.ptp(pts,axis=0)[[0,2]]
        basis=np.c_[xy,np.ones(len(ids))]
        xf,_,rank,_=np.linalg.lstsq(basis,uv[ids],rcond=None)
        if rank<3 or np.max(np.abs(basis@xf-uv[ids]))>1.e-4 or abs(np.linalg.det(xf[:2]))<1.e-8:
            return None
        faces.append(xf.round(7).tolist())
    return dict(asset=asset,digest=digest,material=mat,faces=faces)


def cut(template,rect,depth,width,height,tint=None):
    """窗内的横纵坐标仍从整板左下角量。洞侧按真实进深折回，不能用整图挤窄。"""
    u0,v0,u1,v1=rect
    maps=np.asarray(template['faces'])
    uv=[]
    for face,indexes in enumerate(FACES):
        coords=[]
        for i in indexes:
            x,y,z=CORNERS[i]
            a,b=(u0 if x<0 else u1),(v0 if z<0 else v1)
            if face in (2,3):a+=x*(y+1)*.5*depth/width
            if face in (4,5):b+=z*(y+1)*.5*depth/height
            coords.append((np.array([a,b,1.])@maps[1 if face==1 else 0]).tolist())
        uv.append(coords)
    mesh=dict(vertices=(.5*np.asarray(CORNERS)).tolist(),faces=[list(f) for f in FACES],
              uv=uv,materials=[dict(name=SLOT,color='#FFFFFF')],indices=[0]*6)
    return mesh,dict(asset=template['asset'],digest=template['digest'],material=template['material'],tint=tint)


def material(source):
    from ..assets.surface import native_material
    from ..protocol import normalize_appearance
    path,digest=native.checked_model(source['asset'])
    if digest!=source['digest']:raise ValueError('原墙板已改动，请重新取材')
    data,buf=raw_glb.load(path)
    app=dict(tint=source['tint'],blend_mode='multiply',color_strength=55) if source.get('tint') else {}
    return native_material(data,buf,source['asset'],source['material'],normalize_appearance(app),{},[])


def _bands(luma,start,stop,axis):
    """借用量砖的真实灰缝边界。按 UV 截断首尾的半条缝，不从平均格宽倒推。"""
    from ..spatial.kit_fit import _strip
    xf=np.array([[1.,0.],[0.,1.],[0.,0.]])
    if axis:xf=xf[[1,0,2]]
    profile=_strip(luma,xf,np.zeros(2),np.ones(2),1.,-1)
    marks=np.asarray(profile['bands_mm'])/1000.
    if not 4<=len(marks)<=100:return None
    centers,widths=marks.T
    delta=np.diff(centers)
    median=np.median(delta)
    if np.max(np.abs(delta-median))>.4*median or np.max(widths)>.48*median:return None
    spans=[]
    for k in range(int(np.floor(min(start,stop))),int(np.ceil(max(start,stop)))):
        for mid,band in marks:
            ends=(mid+k+np.array([-.5,.5])*band-start)/(stop-start)
            left,right=max(0.,min(ends)),min(1.,max(ends))
            if right-left>1.e-6:spans.append((float(left),float(right)))
    merged=[]
    for left,right in sorted(spans):
        if merged and left<=merged[-1][1]+1.e-5:
            merged[-1]=(merged[-1][0],max(merged[-1][1],right))
        else:merged.append((left,right))
    return merged


def grid(mesh,uv,bitmap,box):
    """完整实心裁口用一块底和跨正反两面的缝条。改过拓扑、UV 或图案时走通常的表面转换。"""
    from .colors import hex_color
    if box is None or np.any(bitmap[:,:,3]<.9999) or len(mesh.polygons)!=6:
        return
    if any(tuple(f.vertices)!=ids for f,ids in zip(mesh.polygons,FACES)):return
    front,back=[np.array([uv.data[i].uv[:] for i in f.loop_indices]) for f in list(mesh.polygons)[:2]]
    u,v=front[0]
    a,b=front[2]
    if min(abs(a-u),abs(b-v))<1.e-6 or max(abs(a-u),abs(b-v))>4:return
    if not np.allclose(front,[[u,v],[a,v],[a,b],[u,b]],atol=1.e-6):return
    delta=front-back[[0,3,2,1]]
    if not np.allclose(delta,delta[0].round(),atol=1.e-5):return
    rgb=bitmap[:,:,:3]
    lum=rgb@np.array([.2126,.7152,.0722],np.float32)
    cut=np.percentile(lum,[10,70])
    if cut[1]-cut[0]<.025:return
    ink=lum<cut.mean()
    # 只接受真实的横竖砖网，花纹和大面积暗块绝不能被抹成双色。
    mask=(ink.mean(0)>.65)[None,:] | (ink.mean(1)>.65)[:,None]
    if (mask!=ink).mean()>.045 or not .04<mask.mean()<.58:return
    if any(np.std(rgb[mask==region],axis=0).max()>.105 for region in (True,False)):return
    lines=(_bands(lum,u,a,0),_bands(lum,v,b,1))
    if any(spans is None for spans in lines):return
    base=hex_color(np.median(rgb[~mask],axis=0))
    grout=hex_color(np.median(rgb[mask],axis=0))
    data=[('box',box,base,None)]
    depth=np.linalg.norm(box[:3,1])
    for axis,spans in zip((0,2),lines):
        for left,right in spans:
            if (right-left)*np.linalg.norm(box[:3,axis])<.0001:continue
            # 同一根线贯穿前后，两个方向错开很小的面高，避免交点闪烁。
            m=np.eye(4)
            m[axis,axis]=right-left
            m[axis,3]=(right+left-1)*.5
            m[1,1]+=min(.006,.0008/depth)*(1 if axis==0 else 2)
            for k in (0,2):
                inset=min(.0002/np.linalg.norm(box[:3,k]),m[k,k]*.05)
                m[k,k]-=inset
            data.append(('box',box@m,grout,[0,1]))
    note=dict(wall_grout=len(data)-1,notes=['原生模板不支持局部 UV。门口和收边按原图实测砖缝转为实心底和双色缝条，侧边折纹、细微斑纹及反光有损。'])
    return data,note
