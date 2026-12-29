"""从渡口、茶铺对外转换用的原件清单接入，保留原始配方和来源映射。"""
from __future__ import annotations
import numpy as np
import bpy
from .. import colors
from .blender import manual,locks,template,_need_conversion
from .parts import detect_legacy_format

def matrix(values):
    m=np.asarray(values,float).reshape(4,4)
    if not np.isfinite(m).all():raise ValueError('实物变换非有限值')
    return m

def mesh_object(row,app):
    vertices=np.asarray(row['v'],dtype=float)
    faces=row['f']
    if (vertices.ndim!=2 or vertices.shape[1]!=3 or not np.isfinite(vertices).all() or not faces or
            any(len(face)<3 or any(type(j)!=int or not 0<=j<len(vertices) for j in face) for face in faces)):
        raise ValueError('原件网格的顶点或面无效 '+row['i'])
    me=bpy.data.meshes.new(row['i'])
    me.from_pydata(vertices.tolist(),[],faces)
    if me.validate():raise ValueError('原件网格包含无效面 '+row['i'])
    me.update()
    ob=bpy.data.objects.new(row['i'],me)
    colors.paint(ob,app)
    return ob

def rig(pack,doc):
    for key,item in doc.get('cameras',{}).items():
        data=bpy.data.cameras.new(key)
        data.type=item['projection']
        data.sensor_fit=item['fit']
        data.sensor_height=item['sensor_height']
        data.ortho_scale=item['ortho_scale']
        data.lens=item['lens']
        data.shift_x,data.shift_y=item['shift']
        ob=bpy.data.objects.new(key,data)
        manual(pack,['camera',key],ob,matrix(item['matrix']),tag=key)
    for key,item in doc.get('lights',{}).items():
        data=bpy.data.lights.new(key,item['kind'])
        data.energy=item['power']
        data.color=item['color']
        ob=bpy.data.objects.new(key,data)
        manual(pack,['light',key],ob,matrix(item['world']),tag=key)

def compile_old(pack,doc):
    pack.format=detect_legacy_format(doc)
    rows=doc.get('parts',doc.get('rows'))
    labels=doc.get('info',{})
    src=doc.get('ident',doc)
    if type(src.get('revision'))!=int or src['revision']<1:raise ValueError('旧稿版本号无效')
    if not rows or (labels and labels.keys()!=rows.keys()):raise ValueError('源部位和实物表不对应')
    pack.name=doc.get('viewport',{}).get('scene') or src.get('project_id') or pack.name
    pack.meta=dict(document=doc,parameters=doc.get('p',doc.get('state',{})))
    known=set()
    uid_keys={r.get('uid',labels.get(k,{}).get('uid')):k for k,r in rows.items()}
    for key,r in rows.items():
        info=labels.get(key,{})
        uid=r.get('uid',info.get('uid'))
        if not uid or uid in known or r['i']!=key or uid!=info.get('uid',uid):
            raise ValueError('源部件编号缺失或重复 '+key)
        if any(field in info and info[field]!=r.get(alias) for field,alias in (
                ('asset','a'),('owner','o'),('shape','k'),('group','g'))):
            raise ValueError('来源和当前实物不符 '+key)
        known.add(uid)
        if set(doc.get('manual',{}).get(key,[]))&{'mesh','mat'}:
            raise ValueError('转换清单没附手改网格或材质，请选择原 .blend '+key)
        parent=None
        if info.get('parent'):
            parent=uid_keys.get(info['parent'])
            if not parent:raise ValueError('未定位到源父件 '+key)
        tid=template(r['k'],r.get('a'))
        app={} if r['k']=='native' else dict(color='#'+r['c'].removeprefix('#'))
        if r.get('water'):app.update(smoothness=78.)
        raw=None if tid else mesh_object(r,app)
        p=pack.add(key,info.get('name',r.get('l',key)),matrix(r['m']),tid=tid,kind='manual',
                   group=r['g'],role=r['o'],parent=parent,collision=r['solid'],appearance=app,raw=raw,
                   state='temp_hidden' if info.get('hidden') or info.get('hide_render') else 'normal',
                   params=dict(part_id=key),locks=locks(r.get('lock',[])),
                   metadata=dict(legacy_uid=uid,owner_id=r['o'],legacy_shape=r['k'],legacy_asset=r.get('a'),
                                 legacy_support=r.get('anchor') or r.get('host'),legacy_world=r['m']))
        p.manual_override_fields=list(info.get('altered',[]))
    rig(pack,doc)
    _need_conversion(pack)
    return pack
