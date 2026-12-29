"""依据模型转千星 js/texture-tools.js 的 HSL、对比度、明暗和反色顺序。"""
from hashlib import sha256
from copy import deepcopy
import struct, zlib
import bpy
import numpy as np
from ..config import checked_path,WORK,atomic_write
from ..project.schema import new_uid
from ..modeling import free

DEFAULT=dict(hue=0,sat=100,bri=0,con=0,invert=False)

def pixels(rgba,s):
    out=rgba.copy()
    for start in range(0,len(out),65536):
        a=out[start:start+65536,:3]
        c=a.astype(float)/255
        if s['hue'] or s['sat']!=100:
            hi=c.max(1);lo=c.min(1);d=hi-lo
            l=(hi+lo)/2
            r,g,b=c.T
            h=np.select([hi==r,hi==g],[(g-b)/np.where(d,d,1),(b-r)/np.where(d,d,1)+2],default=(r-g)/np.where(d,d,1)+4)
            h=(h/6+s['hue']/360)%1
            amplitude=np.minimum(d*s['sat']/200,np.minimum(l,1-l))
            k=(h[:,None]*12+np.array([0,8,4]))%12
            c=l[:,None]-amplitude[:,None]*np.clip(np.minimum(k-3,9-k),-1,1)
        x=(c*255-128)*(1+s['con']/(50 if s['con']>=0 else 100))+128+s['bri']*1.275
        if s['invert']:x=255-x
        a[:]=np.rint(np.clip(x,0,255))
    return out

def make(path,settings):
    if settings==DEFAULT:return path
    image=bpy.data.images.load(str(path),check_existing=False)
    try:
        w,h=image.size
        if w*h>16777216 or not w*h:raise ValueError('调色图片须有像素且不超过 16777216 像素')
        a=np.empty(w*h*4,dtype=np.float32)
        image.pixels.foreach_get(a)
        a=a.reshape(-1,4)
        # 5.3 的字节图 pixels 已经是编码值。浮点线性图才需要转到 sRGB。
        if image.is_float and image.colorspace_settings.name.startswith('Linear'):
            a[:,:3]=np.where(a[:,:3]<=.0031308,a[:,:3]*12.92,1.055*np.maximum(0,a[:,:3])**(1/2.4)-.055)
        data=pixels(np.rint(a.clip(0,1)*255).astype(np.uint8),settings).reshape(h,w,4)
    finally:bpy.data.images.remove(image)
    def block(k,v):return struct.pack('>I',len(v))+k+v+struct.pack('>I',zlib.crc32(k+v))
    raw=b''.join(b'\0'+row.tobytes() for row in data[::-1])
    png=b'\x89PNG\r\n\x1a\n'+block(b'IHDR',struct.pack('>IIBBBBB',w,h,8,6,0,0,0))+block(b'IDAT',zlib.compress(raw))+block(b'IEND',b'')
    dst=checked_path(WORK/'贴图调色'/(sha256(png).hexdigest()+'.png'),{'.png'},write=True)
    if not dst.exists():atomic_write(dst,png,replace=False)
    if dst.read_bytes()!=png:raise ValueError('已有调色文件被替换，请核对工作区')
    return dst

def info(doc):
    items={}
    for key,path in doc.settings.get('qx_textures',{}).items():
        items[key]=dict(original=path,users=[],settings=DEFAULT)
    for p in doc.active_parts():
        for key,path in p.source_meta.get('free_images',{}).items():
            if key in items:
                entry=items[key]
                entry['users'].append(p.uid)
                entry['settings']=p.source_meta.get('grades',{}).get(key,DEFAULT)
                entry['image']=path
    return dict(textures=items)

def adjust(work,obs,r):
    items=info(work)['textures']
    key=r['key']
    if key not in items:raise ValueError('请先登记贴图')
    keys=[k for k in items if items[k]['users']] if r.get('sync_all') else [key]
    settings=dict(DEFAULT if r.get('reset') else dict(items[key]['settings'],**{k:r[k] for k in DEFAULT if k in r}))
    for k,a,b in [('hue',-180,180),('sat',0,200),('bri',-100,100),('con',-100,100)]:
        if type(settings[k]) not in (int,float) or not a<=settings[k]<=b:raise ValueError('调色参数越界 '+k)
    if type(settings['invert'])!=bool:raise ValueError('反色必须是开关')
    ids=sorted({uid for k in keys for uid in items[k]['users']})
    if not ids:raise ValueError('没有正在使用这张登记贴图的自由网格')
    for uid in ids:
        p=work.parts[uid]
        if any(k=='materials' or k.startswith('appearance') for k in p.manual_override_fields):
            raise ValueError(p.name+' 有手改材质或外观，停止整批调色以保护节点')
        if any(p.is_locked(s) for s in ('color','material','appearance','geometry')):raise ValueError(p.name+' 的外观或造型已锁定')
        if not p.source_meta.get('free') or p.source_meta.get('vertex_edits') or p.source_meta.get('free_observed')!=p.mesh_digest:
            raise ValueError(p.name+' 另有手改，已停止重新生成材质')
    paths={}
    for k in keys:
        src=checked_path(items[k]['original'],free.IMAGE_EXT)
        if work.settings.get('qx_texture_sha',{}).get(k,sha256(src.read_bytes()).hexdigest())!=sha256(src.read_bytes()).hexdigest():
            raise ValueError('登记后原图已变，请核对再登记 '+k)
        paths[k]=str(make(src,settings))
    for uid in ids:
        part=work.parts[uid]
        m=part.source_meta
        for k in keys:
            if k in m['free_images']:
                m['free_images'][k]=paths[k]
                m.setdefault('grades',{})[k]=deepcopy(settings)
        m.update(free_previous=part.mesh_digest,free_token=new_uid('geo'))
    return dict(adjusted=ids,settings=settings,images=paths)
