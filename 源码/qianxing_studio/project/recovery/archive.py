"""不可变恢复记录。GPL-3.0。出处、合并取舍和原测试见本目录说明。
自家 miliastra_scene.engine 的持久化顺序。共享内容块先落盘，最后原子公布版本清单。
不改旧文件，掉电后看得见的版本始终完整，不需打开旧稿时补写或删日志。
"""
from __future__ import annotations
from base64 import b64decode, b64encode
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import zlib

from ...config import HISTORY, history_file
from ...protocol.files import atomic_write
from ..schema import ProjectDocument

HEAD='qx_recovery_head'
BOOK='qx_recovery_names'
CACHE='qx_recovery_content'
SCHEMA='qx.snapshot/1'
CAP=8
BASE=HISTORY
HASH=re.compile('[0-9a-f]{64}')
# 有意在操作号和零件记录边界分块。加一件不应重写全部模型和导入包。
BOUNDARY=re.compile(rb'"(?:change_kind|op_id|uid|cloned_from_uid|source_guid|sha256|bytes)":')

def sha(data):
    return hashlib.sha256(data).hexdigest()

def file_sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def packed(value):
    return json.dumps(value,separators=(',',':'),ensure_ascii=False,allow_nan=False,sort_keys=True).encode('utf8')

def identifier(value):
    if not isinstance(value,str) or not HASH.fullmatch(value):
        raise ValueError('版本标记无效，请从列表选择版本')
    return value

def root(project):
    if not isinstance(project,str) or not project:
        raise ValueError('没有工程编号')
    return BASE/sha(project.encode('utf8'))

def disk(project,key,suffix):
    filename=identifier(key)+suffix
    path=root(project)/{'.json':'版本','.z':'记录','.blend':'原件'}[suffix]/filename
    resolved=history_file(path,{suffix})
    if resolved!=path or any(p.is_symlink() or getattr(p,'is_junction',lambda:False)() for p in (path,*path.parents) if p.is_relative_to(BASE)):
        raise ValueError('恢复目录含有重定向，已停止')
    return path

def check(key,data):
    if sha(data)!=identifier(key):
        raise ValueError('历史内容校验失败，保留原稿和已有记录')
    return data

def publish(project,data,suffix):
    key=sha(data)
    dest=disk(project,key,suffix)
    if not dest.exists():
        try:
            atomic_write(dest,data)
        except FileExistsError:
            # 同一份未变的材料可能刚被另一个独立窗口保存。
            if not dest.is_file():raise
    check(key,dest.read_bytes())
    return key

def fetch(project,key,suffix,scene=None):
    path=disk(project,key,suffix)
    if path.is_file():
        return check(key,path.read_bytes())
    # 带走 .blend 后也可使用八个命名点。磁盘上损坏的同名内容不被静默掩盖。
    if scene is not None:
        record=scene.get(CACHE,{}).get(key[:56])
        if record:
            return check(key,b64decode(record,validate=True))
    raise ValueError('缺少历史文件 '+key[:12]+'，不会把当前稿当成旧稿')

def pieces(raw):
    if len(raw)<131072:
        yield raw
        return
    start=0
    for m in BOUNDARY.finditer(raw):
        end=m.start()
        if end-start<65536:continue
        # 取后续字节定边界，前段长度变化不会传到整份稿子。
        if end-start<524288 and zlib.crc32(raw[end:end+96])%23:continue
        yield raw[start:end]
        start=end
    if start<len(raw):yield raw[start:]

def frame(project,key,scene=None):
    blob=fetch(project,key,'.json',scene)
    meta=json.loads(blob)
    if meta.get('schema')!=SCHEMA or meta.get('project')!=project or type(meta.get('revision'))!=int:
        raise ValueError('版本身份或工程记录不符')
    if meta.get('parent'):identifier(meta['parent'])
    if not isinstance(meta.get('chunks'),list) or not meta['chunks']:
        raise ValueError('版本内容清单不完整')
    return meta

def load(project,key,scene=None):
    meta=frame(project,key,scene)
    raw=b''.join(zlib.decompress(fetch(project,item,'.z',scene)) for item in meta['chunks'])
    check(meta['content'],raw)
    doc=ProjectDocument.from_dict(json.loads(raw))
    if doc.project_uid!=project or doc.revision!=meta['revision'] or len(doc.active_parts())!=meta['count']:
        raise ValueError('历史的工程、版本或件数不一致，停止恢复')
    for uid,piece in meta['assets'].items():
        if uid not in doc.parts:raise ValueError('原件清单指向缺失的零件')
        identifier(piece['blob'])
    return doc,meta

def describe(key,meta):
    return dict(snapshot=key,**{k:meta[k] for k in ('project','name','revision','count','timestamp','source','label','parent')})

def write(scene,doc,raw,assets,*,label=None,edges=None):
    project=doc.project_uid
    digest=sha(raw)
    previous=scene.get(HEAD)
    if previous:
        try:old=frame(project,previous,scene)
        except ValueError:
            if disk(project,previous,'.json').exists():raise
            # 移机后工作稿可能没有带全部临时备份。这份 .blend 成为新的可用起点。
            previous=None
        else:
            if old['content']==digest and old['assets']==assets and old.get('edges',{})==(edges or {}):
                return previous,old
    chunks=[publish(project,zlib.compress(chunk,3),'.z') for chunk in pieces(raw)]
    last=next((op for op in reversed(doc.history) if op.revision_after==doc.revision),None)
    meta=dict(schema=SCHEMA,project=project,name=doc.name,revision=doc.revision,
              parent=previous,content=digest,chunks=chunks,assets=assets,edges=edges or {},count=len(doc.active_parts()),
              timestamp=datetime.now(timezone.utc).isoformat(timespec='microseconds'),
              source=last.actor if last else 'blender',label=label or (last.summary if last else '保存现场'))
    key=publish(project,packed(meta),'.json')
    scene[HEAD]=key
    scene['qx_recovery_project']=project
    return key,meta

def named(scene):
    raw=scene.get(BOOK,'{}')
    book=json.loads(raw)
    if not isinstance(book,dict) or len(book)>CAP:raise ValueError('命名点清单损坏')
    for row in book.values():identifier(row['snapshot'])
    return book

def resources(node):
    yield from ((c,'.z') for c in node['chunks'])
    yield from ((row['blob'],'.blend') for row in node['assets'].values())
    yield from ((key,'.z') for key in node.get('edges',{}).values())

def materialize(scene,project,key):
    """搬机后把随稿带走的命名点给独立 Blender 使用。先核对，最后公布清单。"""
    _,node=load(project,key,scene)
    for item,suffix in resources(node):
        if not disk(project,item,suffix).is_file():
            publish(project,fetch(project,item,suffix,scene),suffix)
    if not disk(project,key,'.json').is_file():
        publish(project,fetch(project,key,'.json',scene),'.json')

def name_point(scene,project,name,key):
    if not isinstance(name,str) or not name.strip() or len(name.strip())>80:
        raise ValueError('请给存点起一个 1 到 80 字的名字')
    name=name.strip()
    book=named(scene)
    if name not in book and len(book)>=CAP:
        raise ValueError('已有 8 个命名点。可以用原名更新，或先移除一个名字')
    meta=frame(project,key,scene)
    book[name]=describe(key,meta)
    cache={}
    for row in book.values():
        ref=row['snapshot']
        node=frame(project,ref,scene)
        for item,suffix in [(ref,'.json'),*resources(node)]:
            if item[:56] not in cache:
                cache[item[:56]]=b64encode(fetch(project,item,suffix,scene)).decode('ascii')
    scene[CACHE]=cache
    scene[BOOK]=packed(book).decode('utf8')
    return dict(book[name],checkpoint=name)

def versions(scene,project,limit=20):
    if type(limit)!=int or not 1<=limit<=1000:raise ValueError('版本数须在 1 到 1000 之间')
    key=scene.get(HEAD)
    rows=[]
    seen=set()
    while key and len(rows)<limit:
        if key in seen:raise ValueError('历史出现循环关联')
        seen.add(key)
        if not disk(project,key,'.json').exists() and not scene.get(CACHE,{}).get(key[:56]):
            # 只带走了 .blend 时可能没有更早的临时记录。保留已找到的版本。
            break
        meta=frame(project,key,scene)
        # 导出收据更新也会写出记录，但没有产生新的编辑版本。
        if not rows or rows[-1]['revision']!=meta['revision']:
            rows.append(describe(key,meta))
        key=meta.get('parent')
    return rows

def scan(project=None,limit=20):
    """列出停电后没写回主稿的完整版本。只读，任何临时文件都不当成版本。"""
    if type(limit)!=int or not 1<=limit<=1000:raise ValueError('请指定 1 到 1000 条')
    rows=[]
    errors=[]
    if not BASE.is_dir():return dict(versions=[],errors=[])
    dirs=[root(project)] if project else [d for d in BASE.iterdir() if HASH.fullmatch(d.name)]
    for d in dirs:
        folder=d/'版本'
        if folder.resolve()!=folder or not folder.is_dir():continue
        for file in folder.glob('*.json'):
            try:
                if file.resolve()!=file:raise ValueError('文件重定向')
                meta=json.loads(check(file.stem,file.read_bytes()))
                if root(meta['project'])!=d or meta['schema']!=SCHEMA:raise ValueError('工程不符')
                rows.append(describe(file.stem,meta))
            except (KeyError,TypeError,ValueError,OSError) as exc:
                errors.append(dict(file=file.name,error=str(exc)))
    rows.sort(key=lambda x:x['timestamp'],reverse=True)
    return dict(versions=rows[:limit],errors=errors)

def choose(scene,project,request):
    if request.get('project',project)!=project:
        raise ValueError('不能跨工程覆盖当前稿件')
    if request.get('checkpoint'):
        name=request['checkpoint']
        book=named(scene)
        if name not in book:raise ValueError('没有这个命名点')
        return identifier(book[name]['snapshot'])
    if 'snapshot' in request:return identifier(request['snapshot'])
    target=request.get('targetRevision',request.get('target_revision'))
    previous=versions(scene,project,1000)
    if target is not None:
        if type(target)!=int:raise ValueError('目标版本必须是整数')
        for row in previous:
            if row['revision']==target:return row['snapshot']
        raise ValueError('当前历史中没有这一版，请用快照标识选择其他分支')
    steps=request.get('steps',1)
    if type(steps)!=int or steps<1 or steps>=len(previous):
        raise ValueError(f'当前可回退 {max(0,len(previous)-1)} 步')
    return previous[steps]['snapshot']
