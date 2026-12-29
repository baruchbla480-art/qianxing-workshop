"""所有可下载资产共用的一次性授权。这里不实现网络传输，不接收脚本或选择远端服务。
请求只在工坊进程的内存中保存。只有用户确定后，受信任的素材导入器才可在相同清单上调用 consume。
"""
from collections import OrderedDict
from dataclasses import dataclass
from functools import cached_property
import hashlib
import json
import re
import secrets
import threading
import time
from urllib.parse import urlsplit,unquote

KINDS={'model_pack':'素材包更新','model':'模型','texture':'贴图'}
TERMINAL={'denied','expired','consumed','failed','complete'}
LABELS={'pending':'等你确认','approved':'已允许一次','denied':'你已拒绝','expired':'已失效',
        'consumed':'正在交给素材工具','failed':'操作失败','complete':'已交给素材工具'}
TTL=15*60
MAX_OPEN=32
MAX_FILES=4096
_book=OrderedDict()
_lock=threading.RLock()


# 原版纳西妲 backend/core/model_pack.py:190，GPL-3.0。
def _normalize_digest(raw):
    val = str(raw or '').strip().lower().removeprefix('sha256:').strip()
    return val if len(val) == 64 and all(c in '0123456789abcdef' for c in val) else ''


@dataclass(frozen=True)
class Artifact:
    name:str
    url:str
    size:int
    sha256:str

    @classmethod
    def parse(cls,row):
        if not isinstance(row,dict) or set(row)-{'name','url','size','sha256'}:
            raise ValueError('每份下载清单只需要名称、网址、字节数和 SHA-256')
        url=row.get('url')
        if (not isinstance(url,str) or not url.isascii() or len(url)>2048 or
                any(c.isspace() or ord(c)<32 for c in url) or '\\' in url):
            raise ValueError('请用标准的 HTTPS 文件地址')
        address=urlsplit(url)
        if (address.scheme!='https' or not address.hostname or address.username is not None or
                address.password is not None or address.query or address.fragment or address.port not in (None,443)
                or not re.fullmatch(r'[A-Za-z0-9.-]+',address.hostname) or '..' in address.hostname
                or not address.path or address.path.endswith('/') or '..' in unquote(address.path).split('/')):
            raise ValueError('需要无账号、无凭据、无查询参数的 HTTPS 文件地址')
        name=row.get('name')
        if not isinstance(name,str) or not 1<=len(name.strip())<=120 or not name.isprintable():
            raise ValueError('每份下载都要有清楚的名称')
        size=row.get('size')
        if type(size)!=int or not 1<=size<=2**63-1:
            raise ValueError('每份下载都要给出准确的字节数')
        sha=_normalize_digest(row.get('sha256'))
        if not sha:raise ValueError('每份下载都要提供有效的 SHA-256')
        return cls(name.strip(),url,size,sha)

    def verify(self,stream):
        """在素材工具发布文件前，对已取得的二进制流同时核大小和摘要。"""
        h=hashlib.sha256()
        count=0
        while chunk:=stream.read(1024*1024):
            count+=len(chunk)
            if count>self.size:raise ValueError(f'{self.name} 超过已批准的大小')
            h.update(chunk)
        if count!=self.size or h.hexdigest()!=self.sha256:
            raise ValueError(f'{self.name} 大小或内容与批准的清单不符')
        return count


@dataclass(frozen=True)
class Plan:
    project:str
    kind:str
    files:tuple[Artifact,...]
    revision:int
    actor:str

    @cached_property
    def fingerprint(self):
        data=[self.project,self.kind,self.revision,self.actor,[(x.name,x.url,x.size,x.sha256) for x in self.files]]
        return hashlib.sha256(json.dumps(data,ensure_ascii=False,separators=(',',':')).encode('utf8')).hexdigest()

    @classmethod
    def parse(cls,project,revision,kind,files,actor):
        if kind not in KINDS:raise ValueError('请选择素材包、模型或贴图')
        if not isinstance(files,(list,tuple)) or not 1<=len(files)<=MAX_FILES:
            raise ValueError(f'请提供 1 到 {MAX_FILES} 个需要更新的文件')
        parts=tuple(Artifact.parse(i) for i in files)
        if len({i.url for i in parts})!=len(parts):
            raise ValueError('下载清单里有重复的网址')
        return cls(project,kind,parts,revision,actor)


@dataclass
class Request:
    id:str
    plan:Plan
    expires:float
    state:str='pending'

    def public(self,details=False):
        if self.state in ('pending','approved') and time.monotonic()>=self.expires:
            self.state='expired'
        size=sum(x.size for x in self.plan.files)
        row=dict(requestId=self.id,project=self.plan.project,revision=self.plan.revision,
                 kind=self.plan.kind,fileCount=len(self.plan.files),downloadBytes=size,
                 hosts=sorted({urlsplit(x.url).hostname for x in self.plan.files}),
                 requestedBy=self.plan.actor,status=self.state,fingerprint=self.plan.fingerprint,
                 expiresIn=max(0,int(self.expires-time.monotonic())),
                 message=f'{KINDS[self.plan.kind]} · {len(self.plan.files)} 份 · {size:,} 字节 · {LABELS[self.state]}')
        if details:row['files']=[dict(name=x.name,url=x.url,size=x.size,sha256=x.sha256) for x in self.plan.files]
        return row


def clear(*_):
    with _lock:_book.clear()


def request(project,revision,kind,files,actor):
    plan=Plan.parse(project,revision,kind,files,actor)
    with _lock:
        active=0
        for record in _book.values():
            current=record.public()
            if current['status'] in TERMINAL:continue
            active+=1
            if record.plan==plan:return record.public(True)
        if active>=MAX_OPEN:raise ValueError('待确认清单太多，请先处理前面的请求')
        while len(_book)>=128:
            obsolete=next((k for k,v in _book.items() if v.state in TERMINAL),None)
            if obsolete is None:break
            del _book[obsolete]
        ident=secrets.token_hex(16)
        record=Request(ident,plan,time.monotonic()+TTL)
        _book[ident]=record
        return record.public(True)


def _record(project,request_id):
    item=_book.get(request_id)
    if not item or item.plan.project!=project:
        raise ValueError('本稿没有这份下载清单，可能已经断开或换稿')
    item.public()
    return item


def pending(project=None):
    with _lock:
        return [r.public(True) for r in _book.values() if (project is None or r.plan.project==project)
                and r.public()['status'] in ('pending','approved')]


def decide(project,revision,request_id,fingerprint,allow,actor):
    if actor!='user':
        raise PermissionError('只能由用户本人在 Blender 面板里确认或拒绝下载')
    if type(allow) is not bool:raise ValueError('请选择允许或拒绝')
    with _lock:
        item=_record(project,request_id)
        if item.state not in (('pending',) if allow else ('pending','approved')):
            raise ValueError('这份下载确认已结束，请重新核对清单')
        if item.plan.fingerprint!=fingerprint:
            raise ValueError('清单内容不一致，请重新核对')
        if allow and item.plan.revision!=revision:
            item.state='expired'
            raise ValueError('稿件已变，请重新核对缺哪些资源')
        item.state='approved' if allow else 'denied'
        return item.public(True)


def consume(project,revision,request_id,kind,files,submit):
    """可信本机导入器提交一次冻结清单。此函数不暴露给 MCP。提交异常也不能复用旧许可。"""
    if not callable(submit):raise TypeError('需要本机素材处理函数')
    with _lock:
        item=_record(project,request_id)
        if item.state!='approved':raise PermissionError('当前没有可用的下载许可')
        plan=Plan.parse(project,revision,kind,files,item.plan.actor)
        if item.plan!=plan:
            item.state='expired'
            raise PermissionError('稿件、资源或下载量已经变化，必须重新确认')
        item.state='consumed'
    try:
        reply=submit(plan.files)
    except BaseException:
        with _lock:item.state='failed'
        raise
    with _lock:item.state='complete'
    return reply


def dispatch(doc,r,actor):
    project=doc.project_uid
    command=r['cmd']
    if command=='download_request':
        return request(project,doc.revision,r.get('kind'),r.get('files'),actor)
    if command=='download_decide':
        return decide(project,doc.revision,r.get('requestId'),r.get('fingerprint'),r.get('allow'),actor)
    with _lock:
        if r.get('requestId'):return _record(project,r['requestId']).public(True)
        rows=[v.public() for v in _book.values() if v.plan.project==project]
        return dict(items=rows,message=f'本稿共有 {len(rows)} 份下载清单')
