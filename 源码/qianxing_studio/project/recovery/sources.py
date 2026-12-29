"""来源保护。自家 stage4/live.py check_source、check_images 适配当前主稿。
包文件核整包，成员按单件核对。旧版仅有内嵌源时只核其实际可查的字节。
"""
import base64
from pathlib import Path
import bpy
from . import archive as store
from ...config import checked_path

_active=None

def mark_active():
    global _active
    _active=None
    if bpy.data.filepath:
        try:
            path=checked_path(bpy.data.filepath,{'.blend','.blend1','.blend2'})
        except ValueError:
            # 工坊仍可在外部打开的 Blender 中启动，工作区外没有读写权限。
            _active=(bpy.data.filepath,None)
        else:
            _active=(str(path),store.file_sha(path))

def active_ok():
    if not bpy.data.filepath:return
    if _active is None or _active[0]!=bpy.data.filepath:
        mark_active()
    path,digest=_active
    if digest is None:
        raise ValueError('当前稿件在工坊工作区外或无法核对，请先另存到项目内')
    p=checked_path(path,{'.blend','.blend1','.blend2'})
    if store.file_sha(p)!=digest:
        raise ValueError('磁盘上的 Blender 原稿已被换过，保留现场。请另存恢复稿并核对后再改')

def check_sources(doc,obs,changes):
    active_ok()
    imports=doc.gia_mapping.get('imports',{})
    keys={ch['uid'] for ch in changes} if changes is not None else set(doc.parts)
    referenced={doc.parts[k].source_meta.get('gia_doc') for k in keys if k in doc.parts}
    seen={}
    result=[]
    for key in referenced-{None}:
        info=imports.get(key)
        if not info:raise ValueError('零件关联的千星原件记录缺失')
        if store.sha(base64.b64decode(info['bytes'],validate=True))!=info['sha256']:
            raise ValueError('千星来源记录被换过，停止修改 '+str(info.get('name',key)))
        path=info.get('source_path')
        digest=info.get('source_sha256')
        row=dict(id=key,embedded=True,external=None)
        if path and digest:
            p=checked_path(path,{'.zip','.gia'})
            if p not in seen:seen[p]=store.file_sha(p)
            if seen[p]!=digest:
                raise ValueError('导入后源文件被更换，已保留现场，未改动 '+p.name)
            row.update(external=True,path=str(p))
        result.append(row)
    from .. import migrate
    result.extend(migrate.check_sources(doc,changes))
    return result

def images_ready():
    dirty=[]
    for img in bpy.data.images:
        if not img.users or img.type in {'RENDER_RESULT','COMPOSITING'}:continue
        if img.is_dirty:dirty.append(img.name)
        if img.source=='FILE' and not img.packed_file and img.filepath:
            path=Path(bpy.path.abspath(img.filepath,library=img.library))
            checked_path(path,{path.suffix.lower()})
    if dirty:
        raise ValueError('仍有未保存的手绘像素，请先保存或打包图像 '+ '、'.join(dirty[:8]))
