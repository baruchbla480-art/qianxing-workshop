"""复用 Mineshin tools/build_catalog.py 的材质查找与染色。MIT，见 Mineshin-MIT.txt。
只读取用户明确指定的项目内解包资源，不执行资源文件。"""
from __future__ import annotations
from typing import Any
from pathlib import Path
import hashlib,json,re
import numpy as np
from ..config import checked_path
from . import layers

FACE_PRIORITY = ("north", "south", "east", "west", "up", "down")
TEXTURE_PRIORITY = ("front", "layer0", "particle", "all", "side", "top", "end")


def namespaced(value: str, kind: str) -> str:
    if ":" in value:
        namespace, path = value.split(":", 1)
    else:
        namespace, path = "minecraft", value
    if not path.startswith(f"{kind}/"):
        path = f"{kind}/{path}"
    return f"{namespace}:{path}"


def resource_path(identifier: str, kind: str, suffix: str) -> str:
    normalized = namespaced(identifier, kind)
    namespace, path = normalized.split(":", 1)
    return f"assets/{namespace}/{path}{suffix}"


def resolved_texture(textures: dict[str, Any], reference: str) -> str | None:
    value: Any = reference
    seen: set[str] = set()
    while isinstance(value, str) and value.startswith("#"):
        key = value[1:]
        if key in seen:
            return None
        seen.add(key)
        value = textures.get(key)
    return namespaced(value, "textures") if isinstance(value, str) else None


def choose_front_texture(model: dict[str, Any]) -> tuple[str | None, int | None, str]:
    textures = model.get("textures", {})
    terminal = str(model.get("terminalParent", ""))
    if terminal.endswith("item/generated") or terminal.endswith("item/handheld"):
        reference = textures.get("layer0")
        chosen = resolved_texture(textures, reference) if isinstance(reference, str) else None
        return chosen, 0, "item-layer0"

    elements = model.get("elements")
    if isinstance(elements, list):
        for direction in FACE_PRIORITY:
            for element in elements:
                faces = element.get("faces") if isinstance(element, dict) else None
                face = faces.get(direction) if isinstance(faces, dict) else None
                if not isinstance(face, dict) or not isinstance(face.get("texture"), str):
                    continue
                chosen = resolved_texture(textures, face["texture"])
                tint_index = face.get("tintindex")
                tint = int(tint_index) if isinstance(tint_index, int) else None
                if chosen is not None:
                    return chosen, tint, f"model-{direction}"

    for key in TEXTURE_PRIORITY:
        reference = textures.get(key)
        if isinstance(reference, str):
            chosen = resolved_texture(textures, reference)
            if chosen is not None:
                return chosen, None, f"texture-{key}"
    return None, None, "missing-front-texture"


def manifest_tints(asset: dict[str, Any]) -> dict[int, tuple[int, int, int, int]]:
    result: dict[int, tuple[int, int, int, int]] = {}
    for key, value in asset.get("tints", {}).items():
        if isinstance(value, list) and len(value) == 4:
            result[int(key)] = tuple(int(channel) for channel in value)
    return result



# 屏幕向右、向上与朝外法线。Blender 的 -Y 是方块北面。
_FRAME={'north':((1,0,0),(0,0,1)),'south':((-1,0,0),(0,0,1)),
        'east':((0,1,0),(0,0,1)),'west':((0,-1,0),(0,0,1)),
        'up':((1,0,0),(0,1,0)),'down':((1,0,0),(0,-1,0))}

def block(path,options,budget,width,spacing):
    from ..workshop import image_data
    try:
        models=next(a for a in path.parents if a.name=='models' and a.parent.parent.name=='assets')
    except StopIteration as e:raise ValueError('模型必须在项目的 assets/命名空间/models 下') from e
    base=models.parents[2]
    ident=models.parent.name+':'+path.relative_to(models).with_suffix('').as_posix()
    sources={}
    def resource(ref,kind,suffix):
        if not isinstance(ref,str) or not re.fullmatch(r'(?:[\w.-]+:)?[\w./-]+',ref) or '..' in ref:
            raise ValueError('模型引用不合法')
        file=checked_path(base/resource_path(ref,kind,suffix),{suffix})
        if not file.is_relative_to(base/'assets'):raise ValueError('模型引用越过素材目录')
        sources[str(file)]=hashlib.sha256(file.read_bytes()).hexdigest()
        return file
    current=ident
    chain={}
    while current and current not in ('builtin/generated','minecraft:builtin/generated','builtin/entity','minecraft:builtin/entity'):
        if current in chain or len(chain)>64:raise ValueError('模型继承循环或过深')
        file=resource(current,'models','.json')
        row=json.loads(file.read_text('utf-8-sig'))
        if not isinstance(row,dict):raise ValueError('模型必须是 JSON 对象')
        chain[current]=row
        current=row.get('parent')
    merged=dict(textures={},terminalParent=next(reversed(chain)))
    for row in reversed(list(chain.values())):
        merged['textures'].update(row.get('textures',{}))
        if 'elements' in row:merged['elements']=row['elements']
    tints={}
    if options.get('block_manifest'):
        file=checked_path(options['block_manifest'],{'.json'})
        raw=file.read_bytes()
        sources[str(file)]=hashlib.sha256(raw).hexdigest()
        asset=json.loads(raw.decode('utf-8-sig'))
        if 'assets' in asset:
            name=ident.split(':')[0]+':'+ident.split(':')[1].split('/',1)[-1]
            matches=[a for a in asset['assets'] if a.get('name')==name]
            if len(matches)!=1:raise ValueError('清单内方块缺失或重名')
            asset=matches[0]
        tints=manifest_tints(asset)
        if any(min(c)<0 or max(c)>255 for c in tints.values()):raise ValueError('清单染色超界')
    cube=options['block']=='cube'
    if cube:
        elems=merged.get('elements',[])
        if len(elems)!=1 or elems[0].get('from')!=[0]*3 or elems[0].get('to')!=[16]*3 or 'rotation' in elems[0]:
            raise ValueError('六面模式需要完整的单个立方体，其他模型可选正面首帧')
        faces=elems[0]['faces']
        if set(faces)!=set(_FRAME):raise ValueError('缺少方块表面，不能替补贴图')
    else:
        ref,tint,reason=choose_front_texture(merged)
        faces={'north':dict(texture=ref,tintindex=tint)}
    result=[]
    notes=[]
    for face in FACE_PRIORITY:
        if face not in faces:continue
        f=faces[face]
        ref=resolved_texture(merged['textures'],f.get('texture'))
        if not ref:raise ValueError(face+' 纹理引用循环或缺失')
        file=resource(ref,'textures','.png')
        img=np.rint(image_data(file)[::-1].clip(0,1)*255).astype(np.uint16)
        ih,iw=img.shape[:2]
        if ih>iw and ih%iw==0:img=img[:iw]
        if 'uv' in f:
            u,v,r,b=f['uv']
            if not(0<=min(u,r)<max(u,r)<=16 and 0<=min(v,b)<max(v,b)<=16):raise ValueError('方块 UV 超界或无面积')
            h,w=img.shape[:2]
            img=img[round(min(v,b)*h/16):round(max(v,b)*h/16),round(min(u,r)*w/16):round(max(u,r)*w/16)]
            if r<u:img=img[:,::-1]
            if b<v:img=img[::-1]
        turn=f.get('rotation',0)
        if turn not in (0,90,180,270):raise ValueError('面纹理仅支持直角旋转')
        img=np.rot90(img,-turn//90)
        index=f.get('tintindex')
        if index is not None:
            if index not in tints:raise ValueError(face+' 缺少清单染色 '+str(index))
            img=(img*np.array(tints[index],np.uint16)+127)//255
        if not img.size or img.shape[0]*img.shape[1]>4194304:raise ValueError('方块贴图尺寸不适合')
        if not cube:
            idx=(np.arange(64)+.5)/64
            img=img[(idx*img.shape[0]).astype(int)[:,None],(idx*img.shape[1]).astype(int)]
        threshold=options.get('alpha_threshold',1)
        if np.any((img[:,:,3]!=255)&(img[:,:,3]>0)) and 'alpha_threshold' not in options:
            raise ValueError('半透明方块请显式指定 alpha_threshold')
        colors=layers.code(img[:,:,:3].astype(np.uint8))
        colors[img[:,:,3]<threshold]=-1
        h,w=colors.shape
        setting=options.get('bottom_step','1') if face=='down' else '1'
        for step in ([1,2,4,8,16] if setting=='auto' else [int(setting)]):
            if step>1 and (h%step or w%step):
                if setting=='auto':continue
                raise ValueError('底面长宽不能整除步长')
            sample=colors[step//2::step,step//2::step]
            pieces,detail=layers.plan(sample,16000,optimizer='nested')
            if len(result)+len(pieces)<=budget:break
        if len(result)+len(pieces)>budget:raise ValueError(face+' 超预算，未删除别的面')
        changed=int((np.repeat(np.repeat(sample,step,0),step,1)!=colors).sum())
        notes.append(dict(face=face,texture=ref,tint=index,turn=turn,step=step,changed=changed,
                          pieces=len(pieces),source_size=[iw,ih],frame_size=[w,h]))
        right,up=np.array(_FRAME[face],float)
        normal=np.cross(right,up)
        for code,z,x0,y0,x1,y1 in pieces:
            mid=width*(right*((x1+x0)*step/(2*w)-.5)+up*(.5-(y1+y0)*step/(2*h)))
            mid+=normal*(width/2*cube+spacing*z)
            result.append((mid,np.array([right,-normal,up]),[(x1-x0)*width*step/w,0.,(y1-y0)*width*step/h],
                    f'#{code:06X}',dict(plane=face,layer=z,rect=[x0*step,y0*step,x1*step,y1*step],
                       texture=ref,texture_sha256=sources[str(file)],tint=index,step=step)))
    if not result:raise ValueError('所有方块贴图像素透明')
    return result,dict(model=ident,chain=list(chain),sources=sources,faces=notes,
        mode='cube' if cube else reason)
