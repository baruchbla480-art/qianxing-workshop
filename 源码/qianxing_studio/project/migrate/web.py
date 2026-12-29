"""星构 starscene/1 与纳西妲 nahidagia/1、maplemw/1 的只读工程。
原稿采用 Three.js 右手系。先求完整父子矩阵，再换成 Blender 世界变换。
"""
from __future__ import annotations
from copy import deepcopy
from types import SimpleNamespace
import numpy as np
from . import nahida
from ...assets import native
from ...protocol import math3d as M
from ...protocol.appearance import appearance_from_node
from ...protocol.specs import HOST_PREFAB_ID,PREFAB_ID_TO_PRIMITIVE

BASIS=np.eye(4)
BASIS[:3,:3]=native.GLB_TO_BLENDER
# 纳西妲网页 CylinderGeometry 的奇数边截面朝向与提取的原模型相反。
# 仅替换这个来源的本地网格轴，挂接点始终沿未经改动的父件坐标系。
HALF_TURN=np.diag([-1.,-1.,1.,1.])

def local(n):
    m=np.eye(4)
    m[:3,:3]=M.blender_euler_to_matrix(np.radians(n['rotation']))*n['scale']
    m[:3,3]=n['position']
    return BASIS@m@BASIS.T

def template(key,*,star=False):
    tid=nahida.native_template(key)
    if tid is None:
        row=native.entry(key)
        tid=int(key) if not star and key.isdecimal() and key!=row['id'] else row.get('templateId')
    if not tid:raise ValueError('旧工程的素材还没有千星编号 '+key)
    if tid!=HOST_PREFAB_ID:native.entry(tid)
    return tid

def normalize(pack,doc):
    # 星构与纳西妲共用节点、组合和设置。保留老文件原值，校验副本上只转换旧版字段名。
    data=deepcopy(doc)
    data['schema']=nahida.SCHEMA
    cat=native.catalog()
    aliases=dict(cat.by_id)
    for tid,row in cat.by_template.items():aliases['template:'+str(tid)]=row
    if pack.format=='starscene/1':
        data.setdefault('settings',{})
        for node in data.get('nodes',[]):
            if isinstance(node,dict) and node.get('collision') is None:node.pop('collision',None)
    for key in (data.get('definitions') or {}):
        if not isinstance(key,str) or not key:raise ValueError('旧稿的组合编号为空')
    # 原网页 bool("false") 会把字符串保存成开启。迁入不能擅自解锁或放开隐藏。
    def flags(nodes):
        if not isinstance(nodes,list):raise ValueError('旧稿物件清单无效')
        for n in nodes:
            if not isinstance(n,dict):raise ValueError('旧稿物件记录无效')
            for field in ('visible','locked'):
                if field in n and type(n[field])!=bool:raise ValueError('旧稿开关必须是布尔值 '+field)
            if n.get('decorations'):flags(n['decorations'])
    flags(data.get('nodes'))
    for definition in (data.get('definitions') or {}).values():
        if not isinstance(definition,dict):raise ValueError('旧组合定义无效')
        flags(definition.get('components'))
    verified=nahida.validate(data,SimpleNamespace(by_id=aliases))
    for key,d in verified['definitions'].items():
        ids=[n['id'] for n in d['components']]
        if len(set(ids))!=len(ids):raise ValueError('同一组合内的部件重号 '+key)
    return verified

def compile_old(pack,doc):
    pack.format=doc['schema']
    s=normalize(pack,doc)
    pack.name=s['name']
    pack.settings=deepcopy(s['settings'])
    pack.meta=dict(document=deepcopy(doc),design=s.get('design'))
    defs=s['definitions']
    def definition_key(key):return pack.key(['definition',key])
    def convert(n):
        key=n['assetId']
        tid=HOST_PREFAB_ID if key in defs else template(key,star=pack.format=='starscene/1')
        m=local(n)
        if pack.format!='starscene/1' and 10009004<=tid<=10009007:m=m@HALF_TURN
        return tid,m
    def translate(n,parent_correction=None):
        key=n['assetId']
        tid,m=convert(n)
        if parent_correction is not None:m=parent_correction@m
        pos,rot,scale=M.decompose_native_trs(M.blender_to_native_matrix(m))
        appearance=appearance_from_node(n,is_primitive=tid in PREFAB_ID_TO_PRIMITIVE)
        converted=dict(id=pack.key(['component',n['id']]),assetId=definition_key(key) if key in defs else str(tid),
                       name=n['name'],position=list(M.native_to_blender_pos(pos)),
                       rotation=np.degrees(M.native_to_blender_rot_rad(rot)).tolist(),
                       scale=list(M.native_to_blender_scale(scale)),
                       visible=n['visible'],collision=n.get('collision',True),climb=n.get('climb',False),
                       locked=n.get('locked',False),modelVisible=n.get('modelVisible',True),
                       layer=n.get('layer','场景'),appearance=appearance.to_dict(),params=dict(old_id=n['id']))
        if n.get('decorations'):
            correction=HALF_TURN if pack.format!='starscene/1' and 10009004<=tid<=10009007 else None
            converted['decorations']=[translate(d,correction) for d in n['decorations']]
        return converted
    for key,d in defs.items():
        pack.definitions[definition_key(key)]=dict(d,id=definition_key(key),components=[translate(n) for n in d['components']])
    def visit(node,ids,world,*,hidden=False,protected=False,layer=None,path=(),decor_order=None):
        ident=ids+[node['id']]
        key=node['assetId']
        tid,local_mesh=convert(node)
        frame=world@local(node)
        mesh_frame=world@local_mesh
        hidden=hidden or not node['visible']
        protected=protected or node.get('locked',False)
        layer=node.get('layer',layer or '场景')
        meta=dict(legacy_uid=node['id'],legacy_path=ident,owner_id=ident[0],legacy_asset=key)
        params=dict(source_asset=definition_key(key) if key in defs else str(tid),part_id='/'.join(ident))
        if path:params.update(component_ref=pack.key(['component',node['id']]),
                              definition_path='/'+'/'.join(definition_key(k) for k in path))
        if decor_order is not None:params['child_order']=decor_order
        group=tid==HOST_PREFAB_ID
        if group:
            params.update(qx_tree='ASSEMBLY',qx_root_kind='EMPTY',qx_root_size=[.1]*3)
        if key in defs:params.update(definition=definition_key(key))
        appearance=appearance_from_node(node,is_primitive=tid in PREFAB_ID_TO_PRIMITIVE)
        pack.add(ident,node['name'],mesh_frame,tid=tid,parent=ids or None,role='decoration' if decor_order is not None else 'part',
                 group=layer,appearance=appearance.to_dict(),params=params,
                 locks={'all':True} if protected else {},metadata=meta,state='temp_hidden' if hidden else 'normal',
                 collision=node.get('collision',not group),climb=node.get('climb',False),visible=node.get('modelVisible',not group))
        if key in defs:
            for child in defs[key]['components']:
                visit(child,ident,frame,hidden=hidden,protected=protected,layer=layer,path=(*path,key))
        for i,child in enumerate(node.get('decorations') or ()):
            visit(child,ident,frame,hidden=hidden,protected=protected,layer=layer,path=path,decor_order=i)
    for n in s['nodes']:visit(n,[],np.eye(4))
    if s.get('terrain'):
        pack.meta['terrain']=s['terrain']
        pack.notes.append('保留旧地形格与水位，静态千星文件不含原生地形')
    return pack
