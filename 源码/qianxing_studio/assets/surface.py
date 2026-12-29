"""本地资料的 GLB 表面。与几何读取共用同一顺序，不把游戏素材打进插件。"""
import base64
import hashlib
from pathlib import Path
import numpy as np
import bpy
from . import raw_glb,native
from ..project.colors import surface,rgba
from ..protocol import normalize_appearance

def primitives(data,index):
    node=data['nodes'][index]
    if 'mesh' in node:
        yield from data['meshes'][node['mesh']]['primitives']
    for child in node.get('children',[]):
        yield from primitives(data,child)

def picture(doc,buf,t,cache,owned):
    image=doc['images'][doc['textures'][t]['source']]
    if 'bufferView' in image:
        view=doc['bufferViews'][image['bufferView']]
        start=view.get('byteOffset',0)
        binary=buf[start:start+view['byteLength']]
    elif str(image.get('uri','')).startswith('data:image/'):
        binary=base64.b64decode(image['uri'].split(',',1)[1],validate=True)
    else:
        raise ValueError("本地原件缺少内嵌纹理")
    key=hashlib.sha256(binary).hexdigest()
    if key in cache:
        return cache[key]
    suffix='.png' if binary[:4]==b'\x89PNG' else '.jpg'
    name='千星 · '+key[:16]+suffix
    im=bpy.data.images.new(name,width=1,height=1,alpha=True)
    owned.append(im)
    # 与 Blender 5.3 glTF 导入器的内嵌图像顺序相同。先打包，再让 Blender 解码。
    im.pack(data=binary,data_len=len(binary))
    im.source='FILE'
    if len(im.pixels)<4 or not im.has_data:
        raise ValueError("贴图没有可用像素 "+name)
    cache[key]=im
    return im

def _mix(tree,source,factor,mode,fraction,x):
    n=tree.nodes.new('ShaderNodeMixRGB')
    n.location=(x,250)
    n.blend_type=mode
    n.inputs[0].default_value=fraction
    tree.links.new(source,n.inputs[1])
    n.inputs[2].default_value=factor
    return n.outputs[0]

def _pixels(im):
    buf=np.empty(len(im.pixels),dtype=np.float32)
    im.pixels.foreach_get(buf)
    return buf.reshape(-1,4)


def estimate_mask(key,meta,values,im):
    """仅在原贴图的可见部分大半为纯白、缩略图大半有色时，给白色遮罩补预览色。"""
    if meta.get('alphaMode')!='MASK' or 'baseColorFactor' in values:return None
    pixels=_pixels(im)
    visible=pixels[pixels[:,3]>=meta.get('alphaCutoff',.5),:3]
    if not len(visible) or np.mean(visible.min(axis=1)>.955)<.5:return None
    try:
        path=native.catalog().thumb_path(native.entry(key)['id'])
        # 实拍可能带草地和阴影，只给检索，不用于重染原生模型。
        from .photos import PHOTOS
        if path.stem in PHOTOS:return None
        thumb=bpy.data.images.load(str(path),check_existing=False)
    except (KeyError,ValueError,OSError,RuntimeError):return None
    try:
        pix=_pixels(thumb)
        pix=pix[pix[:,3]>.5,:3]
        if not len(pix):return None
        # Blender 对普通 PNG 的 pixels 给出字节除以 255 的值。着色节点要线性颜色。
        rgb=np.where(pix<=.0031308,pix*12.92,1.055*np.maximum(0.,pix)**(1/2.4)-.055) if thumb.is_float else pix
        if np.mean(np.ptp(rgb,axis=1)>35./255.)<.60:return None
        color=np.percentile(rgb,75,axis=0)
        tone=np.where(color<=.04045,color/12.92,((color+.055)/1.055)**2.4).tolist()
        return (*tone,1.),hashlib.sha256(path.read_bytes()).hexdigest()
    finally:bpy.data.images.remove(thumb)


def mask_preview(tree,source,estimate):
    split=tree.nodes.new('ShaderNodeSeparateColor')
    split.location=(-910,-290)
    tree.links.new(source,split.inputs['Color'])
    minimum=split.outputs[0]
    for i in (1,2):
        op=tree.nodes.new('ShaderNodeMath')
        op.operation='MINIMUM'
        op.location=(-700+150*(i-1),-320)
        tree.links.new(minimum,op.inputs[0])
        tree.links.new(split.outputs[i],op.inputs[1])
        minimum=op.outputs[0]
    cut=tree.nodes.new('ShaderNodeMath')
    cut.operation='GREATER_THAN'
    cut.location=(-390,-340)
    cut.inputs[1].default_value=.955
    tree.links.new(minimum,cut.inputs[0])
    mix=tree.nodes.new('ShaderNodeMixRGB')
    mix.name='QX_PaletteMask'
    mix.label='缩略图估色 · 仅白色遮罩'
    mix.location=(-190,-120)
    tree.links.new(cut.outputs[0],mix.inputs[0])
    tree.links.new(source,mix.inputs[1])
    mix.inputs[2].default_value=estimate
    return mix.outputs[0]


def spec_key(app):
    import json
    return json.dumps(app.fingerprint_tuple(),separators=(',',':'))

def native_material(doc,buf,key,index,app,cache,owned):
    sig=(str(key),index,app.fingerprint_tuple())
    if sig in cache:
        return cache[sig]
    meta=doc.get('materials',[])[index] if index is not None else {}
    values=meta.get('pbrMetallicRoughness',{})
    factor=tuple(values.get('baseColorFactor',[1.,1.,1.,1.]))
    col=rgba(app.color_rgb)
    strength=app.color_strength/100. if app.custom_color_enabled else 0.
    multi=app.blend_mode==6701
    base=tuple(a*(1.-strength)+b*strength*(a if multi else 1.) for a,b in zip(factor,col))
    m=bpy.data.materials.new(meta.get('name') or '本地原件')
    owned.append(m)
    if not m.node_tree:
        m.use_nodes=True
    m['qx_asset']=str(key)
    m['qx_material_index']=index if index is not None else -1
    m.diffuse_color=base
    m.metallic=app.metallic/100 if app.custom_finish_enabled else values.get('metallicFactor',0.)
    m.roughness=1-app.smoothness/100 if app.custom_finish_enabled else values.get('roughnessFactor',.7)
    node=surface(m)
    tree=m.node_tree
    node.inputs['Base Color'].default_value=base
    node.inputs['Metallic'].default_value=m.metallic
    node.inputs['Roughness'].default_value=m.roughness
    if 'Specular IOR Level' in node.inputs:
        node.inputs['Specular IOR Level'].default_value=meta.get('extensions',{}).get('KHR_materials_specular',{}).get('specularFactor',.5)
    if 'baseColorTexture' in values:
        texture=tree.nodes.new('ShaderNodeTexImage')
        texture.location=(-1110,260)
        im=texture.image=picture(doc,buf,values['baseColorTexture']['index'],cache,owned)
        source=texture.outputs['Color']
        estimated=estimate_mask(key,meta,values,im)
        if estimated and (not strength or multi or strength<1.):
            tone,thumb_hash=estimated
            source=mask_preview(tree,source,tone)
            m['qx_mask_estimate']=tone
            m['qx_thumb_sha256']=thumb_hash
            m.diffuse_color=tuple(a*(1-strength)+b*strength*(a if multi else 1.) for a,b in zip(tone,col))
        if factor[:3]!=(1.,1.,1.):
            source=_mix(tree,source,factor,'MULTIPLY',1.,-790)
        if strength:
            source=_mix(tree,source,col,'MULTIPLY' if multi else 'MIX',strength,-555)
        tree.links.new(source,node.inputs['Base Color'])
        if meta.get('alphaMode') in ('MASK','BLEND'):
            alpha=texture.outputs['Alpha']
            if meta.get('alphaMode')=='MASK':
                cutoff=tree.nodes.new('ShaderNodeMath')
                cutoff.operation='GREATER_THAN'
                cutoff.inputs[1].default_value=meta.get('alphaCutoff',.5)
                cutoff.location=(-595,-120)
                tree.links.new(alpha,cutoff.inputs[0])
                alpha=cutoff.outputs[0]
            tree.links.new(alpha,node.inputs['Alpha'])
    emission=meta.get('emissiveFactor',[0.,0.,0.])
    if max(emission)>0 and 'Emission Color' in node.inputs:
        node.inputs['Emission Color'].default_value=(*emission,1.)
        node.inputs['Emission Strength'].default_value=meta.get('extensions',{}).get('KHR_materials_emissive_strength',{}).get('emissiveStrength',1.)
    from ..project.fingerprint import _material_digest
    m['qx_surface_spec']=spec_key(app)
    m['qx_surface_fingerprint']=_material_digest(m,cache)
    cache[sig]=m
    return m

def load_surface(mesh,key,app,cache,owned):
    doc,buf=raw_glb.load(native.checked_model(key)[0])
    spec=normalize_appearance(app)
    coords=[]
    face_index=[]
    slots={}
    for i in doc['scenes'][doc.get('scene',0)]['nodes']:
        for pr in primitives(doc,i):
            idx=pr.get('material')
            if idx not in slots:
                slots[idx]=len(slots)
                mesh.materials.append(native_material(doc,buf,key,idx,spec,cache,owned))
            attrs=pr['attributes']
            if 'indices' in pr:
                ids=raw_glb.acc(doc,buf,pr['indices']).ravel()
            else:
                ids=np.arange(doc['accessors'][attrs['POSITION']]['count'])
            face_index.extend([slots[idx]]*(len(ids)//3))
            if 'TEXCOORD_0' in attrs:
                uv=raw_glb.acc(doc,buf,attrs['TEXCOORD_0'])[ids]
                if uv.dtype.kind in 'ui':
                    uv=uv.astype(float)/np.iinfo(uv.dtype).max
                uv[:,1]=1-uv[:,1]
            else:
                uv=np.zeros((len(ids),2))
            coords.append(uv)
    if len(face_index)!=len(mesh.polygons):
        raise ValueError(f"{key} 表面和顶点结构不一致，不能错贴")
    mesh.polygons.foreach_set('material_index',np.asarray(face_index,dtype=np.int32))
    uv=mesh.uv_layers.new(name="UVMap")
    uv.data.foreach_set('uv',np.asarray(np.concatenate(coords),np.float32).ravel())
    mesh.update()

def raw_mesh(key,name):
    v,f=native.actual(key)
    mesh=bpy.data.meshes.new(name)
    mesh.from_pydata(v.tolist(),[],f.tolist())
    mesh.update()
    return mesh

def apply_tint(ob,key,app,cache=None,owned=None):
    cache=cache if cache is not None else {}
    owned=owned if owned is not None else []
    doc,buf=raw_glb.load(native.checked_model(key)[0])
    spec=normalize_appearance(app)
    for sl in ob.material_slots:
        if not sl.material or 'qx_material_index' not in sl.material:
            raise ValueError(f'{ob.name} 贴图已手改，不能直接替换原件材质')
        idx=sl.material['qx_material_index']
        material=native_material(doc,buf,key,None if idx<0 else idx,spec,cache,owned)
        sl.link='OBJECT'
        sl.material=material
    ob.color=rgba(spec.color_rgb)
