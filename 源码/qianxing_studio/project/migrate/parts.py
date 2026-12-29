"""旧工程只读适配。千星世界坐标和 Blender 世界坐标的转换统一走 protocol.math3d。"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import numpy as np
from ..schema import PartRecord, new_uid
from ... import protocol as P
from ...protocol import math3d as M
from ...assets import native

def digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()

def source_digest(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def detect_legacy_format(data):
    if not isinstance(data,dict):raise ValueError('旧工程必须包含一份对象清单')
    if data.get('schema_version')=='miliastra-scene.v1':return data['schema_version']
    schema=data.get('schema')
    if schema in ('starscene/1','maplemw/1','nahidagia/1','harbor.source.1','stage4.tea-source.v1'):return schema
    if all(k in data for k in ('rows','state','ident')):return 'harbor.capture'
    raise ValueError('未识别这份工程。请选择原工程 JSON 或 .blend。千星文件请用“导入千星”')

def transform(p,m):
    """输入是 Blender 世界矩阵，先验证分解再使用，不能把斜切变成普通缩放。"""
    m=np.asarray(m,dtype=np.float64)
    native_m=M.blender_to_native_matrix(m)
    pos,rot,scale=M.decompose_native_trs(native_m,allow_negative_scale=True)
    p.location=list(M.native_to_blender_pos(pos))
    p.rotation_euler=list(M.native_to_blender_rot_rad(rot))
    p.scale=list(M.native_to_blender_scale(scale))
    if p.kind=='primitive':
        bounds=P.get_primitive_spec(p.shape,include_extra=True)['unit_size_blender']
    elif p.kind=='native':bounds=np.ptp(native.actual(p.prefab_id)[0],axis=0)
    else:return
    p.size=[abs(float(x)*s) for x,s in zip(bounds,p.scale)]

def unique(label,used):
    raw=label.strip() or '旧件'
    def take(tail):return raw.encode('utf8')[:63-len(tail.encode('utf8'))].decode('utf8','ignore')+tail
    i=0
    candidate=take('')
    while candidate in used:
        i+=1
        candidate=take(f'.{i:03d}')
    used.add(candidate)
    return candidate

class Package:
    def __init__(self,source,checksum,namespace=None,existing=()):
        self.source=str(source)
        self.checksum=checksum
        self.instance=namespace or new_uid('old')
        self.used=set(existing)
        self.index={}
        self.parts={}
        self.raw={}
        self.notes=[]
        self.meta={}
        self.settings={}
        self.definitions={}
        self.name=Path(source).stem
        self.format=None

    def key(self,ident):
        return 'old_'+digest([self.instance,ident])[:28]

    def add(self,ident,name,m,*,tid=None,group='',role='part',parent=None,kind=None,params=None,
            appearance=None,locks=None,metadata=None,state='normal',export=True,collision=False,climb=False,
            visible=True,static=True,template=None,raw=None):
        uid=self.key(ident)
        if uid in self.parts:raise ValueError('旧工程出现重复身份 '+str(ident))
        if len(self.parts)>=16000:raise ValueError('旧工程展开后超过 16,000 件，请按区域分批')
        shape=None
        stamp=dict(legacy_id=ident,legacy_format=self.format,legacy_file=self.checksum,legacy_instance=self.instance,
                   legacy_name=name,**(metadata or {}))
        if tid is not None:
            if tid==P.HOST_PREFAB_ID:kind,shape='group','empty_host'
            elif tid in P.PREFAB_ID_TO_PRIMITIVE:kind,shape='primitive',P.PREFAB_ID_TO_PRIMITIVE[tid]
            elif tid==P.TRIANGLE_PATCH_PREFAB_ID:kind,shape='primitive','triangle_patch'
            else:
                row=native.entry(tid)
                kind='native'
                stamp.update(asset_key=row['id'],model_sha256=row.get('sha256'))
        if not kind:raise ValueError('缺少原件编号，未猜测 '+str(ident))
        lock=dict(locks or {})
        p=PartRecord(uid,unique(name,self.used),kind,shape=shape,prefab_id=tid,semantic_role=role,
                parent_uid=self.key(parent) if parent is not None else None,export_group=group or '旧稿',
                source_meta=stamp,params=copy.deepcopy(params or {}),appearance=appearance or {},
                locks=lock,lock_owners={k:'user' for k,v in lock.items() if v},template_uid=template,
                state=state,collision=collision,climbable=climb,export_enabled=export,is_static=static,model_visible=visible)
        transform(p,m)
        self.parts[uid]=p
        self.index[str(ident)]=uid
        if raw is not None:self.raw[uid]=raw
        return p

    def summary(self):
        counts={}
        for p in self.parts.values():counts[p.kind]=counts.get(p.kind,0)+1
        return dict(name=self.name,source=self.source,sha256=self.checksum,format=self.format,
                    count=len(self.parts),kinds=counts,locked=sum(bool(p.locks) for p in self.parts.values()),
                    hidden=sum(p.state=='temp_hidden' for p in self.parts.values()),
                    export=sum(p.should_export() and p.kind!='group' for p in self.parts.values()),
                    warnings=self.notes,instance=self.instance)

    def install(self,work):
        # 工程设置只在第一次迁入空白工程时成为工作默认值。
        if not work.active_parts():
            work.name=self.name
            work.settings.update(copy.deepcopy(self.settings))
            if isinstance(self.meta.get('design'),dict):work.design=copy.deepcopy(self.meta['design'])
        entries=work.settings.setdefault('legacy_sources',{})
        if self.instance in entries:raise ValueError('这份旧稿已经迁入')
        entries[self.instance]=dict(self.summary(),data=self.meta)
        for k,v in self.definitions.items():
            if k in work.definitions:raise ValueError('组合定义重号，未覆盖原稿')
            work.definitions[k]=v
        for p in self.parts.values():work.add_part(p)
