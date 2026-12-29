"""核对当前和备用方案用到的本地资源。相对工程根目录记录文件，拒绝错误来源。"""
from pathlib import Path
import hashlib
from ..config import ROOT,LIBRARY,checked_path

EXT={'.png','.jpg','.jpeg','.tga','.webp','.tif','.tiff','.bmp','.hdr','.exr','.glb','.gltf',
     '.blend','.obj','.mtl','.ply','.fbx','.stl','.dae','.usdz','.json','.ktx2','.bin','.dds','.svg'}
LINK={'path','file','filepath','uri','texture','image','texture_path','texturepath','model_path','source_file',
      'source_path','local_path','basecolortexture','diffuse','normalmap','map','albedomap','src','url'}
RESOURCE_ROWS={'resources','textures','images','dependencies','materials','files','maps'}


def references(data,trail=(),scope=False):
    if isinstance(data,dict):
        for key,value in data.items():
            name=key.lower()
            yield from references(value,(*trail,key),scope or name in RESOURCE_ROWS or name in LINK)
    elif isinstance(data,(tuple,list)):
        for i,value in enumerate(data):yield from references(value,(*trail,str(i)),scope)
    elif scope and isinstance(data,str) and data and not data.startswith('data:'):
        ext=Path(data).suffix.lower()
        if ext in EXT or '://' in data:
            yield '.'.join(trail),data


def path_of(raw):
    if raw.startswith('library:/'):raw=LIBRARY/raw[9:]
    if raw.startswith('project:/'):raw=ROOT/raw[9:]
    return checked_path(raw,EXT)


def source_ref(path):
    if path.is_relative_to(LIBRARY):return 'library:/'+path.relative_to(LIBRARY).as_posix()
    return 'project:/'+path.relative_to(ROOT).as_posix()


def scan(data,*,cache=None):
    cache={} if cache is None else cache
    rows=[]
    for field,original in references(data):
        try:
            path=path_of(original)
            if path not in cache:
                with path.open('rb') as stream:checksum=hashlib.file_digest(stream,'sha256').hexdigest()
                cache[path]=dict(path=source_ref(path),sha256=checksum,bytes=path.stat().st_size)
            rows.append(dict(field=field,**cache[path]))
        except (ValueError,OSError) as exc:
            rows.append(dict(field=field,path=original,error=str(exc)))
    return rows


def check(record,cache):
    pins={r['field']:r for r in record.get('resources',[])}
    actual=scan(record.get('graph',{}),cache=cache)
    rows=[]
    for row in actual:
        old=pins.pop(row['field'],None)
        if row.get('error'):status='missing'
        elif not old:status='unregistered'
        elif old.get('path')!=row['path'] or old.get('sha256')!=row['sha256']:status='changed'
        else:status='present'
        rows.append(dict(row,status=status))
    rows.extend(dict(r,status='reference_lost') for r in pins.values())
    return rows


def report(doc,selected=None):
    shared={}
    names=list(doc.variants) if selected is None else [selected]
    result={}
    for key in names:
        if key not in doc.variants:raise ValueError('未找到这份备用方案')
        result[key]=check(doc.variants[key],shared)
    issues=[dict(row,variant=key) for key,rows in result.items() for row in rows if row['status']!='present']
    message=f'查了 {len(result)} 份方案，{len(shared)} 个文件，{len(issues)} 处需要处理'
    if issues:message+=f" · {issues[0]['variant']} 的 {issues[0]['path']}"
    return dict(checked=not issues,issues=issues,resources=result,message=message)


def ensure(doc,variant):
    result=report(doc,variant)
    if result['issues']:raise ValueError(result['message'])
    return result
