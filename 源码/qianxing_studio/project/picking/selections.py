"""模型转千星 editor.js 41、450–473 的集合运算和 RGB8 色差。
TrenchBroom Map_Selection.cpp、Map_Groups.cpp 的层级、联动、体块和穿透选择。
拆件 viewer3d.js 186、229–243 的隔离、显隐。均按 GPL-3.0 适配真实 Blender 对象。
"""
import math
import bpy
from .. import proposals
from ...protocol.appearance import parse_hex_rgb
from ...protocol.blender_groups import selection
from ...protocol.blender_groups.ownership import Hierarchy
from .geometry import pieces, along


def current(obs):
    layer=bpy.context.view_layer
    ids=sorted(k for k,o in obs.items() if o.name in layer.objects and o.select_get(view_layer=layer))
    active=next((k for k in ids if obs[k]==layer.objects.active),None)
    return dict(ids=ids,active=active)


def active(obs,r):
    key=r.get('id') or current(obs)['active']
    if not key or key not in obs:
        raise ValueError('请先选中要对照的零件')
    return key


def available(obs):
    layer=bpy.context.view_layer
    area=bpy.context.area
    space=bpy.context.space_data if area and area.type=='VIEW_3D' else None
    return {k for k,o in obs.items() if selection.selectable(o,layer)
            and o.visible_get(view_layer=layer,viewport=space)}


def apply(obs,state):
    if bpy.context.mode!='OBJECT':
        raise ValueError('请退出编辑模式后再改选区')
    chosen=set(state['ids'])
    layer=bpy.context.view_layer
    diff=chosen.symmetric_difference(current(obs)['ids'])
    if not diff <= available(obs) or not chosen <= obs.keys():
        raise ValueError('选区里有已删、隐藏或禁止选择的零件')
    for k in diff:
        obs[k].select_set(k in chosen,view_layer=layer)
    layer.objects.active=obs.get(state['active'])
    selection.explicit(bpy.context)
    from . import overlay
    overlay.set_outline(any(obs[k].type=='MESH' for k in chosen))


def select(doc,obs,ids,r):
    before=current(obs)
    visible=available(obs)
    target=[k for k in ids if k in visible]
    keys=set(target)
    orig=set(before['ids'])
    mode=r.get('mode','replace')
    operations={'replace':(orig-visible)|keys, 'add':orig|keys, 'subtract':orig-keys,
                'toggle':orig^keys, 'intersect':(orig-visible)|(orig&keys)}
    if mode not in operations:
        raise ValueError('选择方式需要替换、加选、减选、切换或取交集')
    final=operations[mode]
    prior=before['active']
    last=next((k for k in reversed(target) if k in final),None)
    chosen=last or (prior if prior in final else next(iter(sorted(final)),None))
    after=dict(ids=sorted(final),active=chosen)
    if before!=after:
        apply(obs,after)
        if current(obs)!=after:
            apply(obs,before)
            raise ValueError('有零件未能选上，已恢复原来的选区')
    return dict(change_kind='selection',uid='@selection',before=before,after=after)


def _ids(obs,r):
    keys=r.get('ids',[r['id']] if r.get('id') else current(obs)['ids'])
    if not isinstance(keys,list) or any(type(k)!=str or k not in obs for k in keys):
        raise ValueError('选区有未知零件')
    return list(dict.fromkeys(keys))


def _linked(doc,obs,h,keys):
    def links(k):
        part=doc.parts[k]
        ob=obs[k]
        tags={('link',part.params.get('link_id') or part.params.get('linked_group_id')),
              ('family',part.link.get('family')),
              ('template',part.template_uid),('instance',ob.instance_collection),
              ('data',ob.data if ob.type=='MESH' and ob.data and ob.data.users>1 else None)}
        return {(a,b) for a,b in tags if b}
    roots={h.owner(k) for k in keys}
    tags=set().union(*(links(k) for k in roots|set(keys)))
    linked={h.owner(k) for k in obs if tags.intersection(links(k))}
    return {j for k in roots|linked for j in h.descendants(k,include_self=True)}


def targets(doc,obs,r):
    action=r.get('by','ids')
    selected=set(current(obs)['ids'])
    visible=available(obs)
    if action=='ids':
        return _ids(obs,r)
    if action in ('all','clear','invert'):
        return sorted({'all':visible,'clear':set(),'invert':visible-selected}[action])
    if action in ('group','linked'):
        keys=_ids(obs,r)
        if not keys:
            raise ValueError('先选择同组中的一件')
        h=Hierarchy(doc,obs)
        if action=='linked':
            return sorted(_linked(doc,obs,h,keys)&visible)
        return sorted({v for key in keys for v in h.descendants(h.owner(key),include_self=True)}&visible)
    if action in ('touching','inside','axis'):
        keys=set(_ids(obs,r))
        items=list(pieces(doc,obs,bpy.context.space_data if bpy.context.area and bpy.context.area.type=='VIEW_3D' else None))
        sources=[s for s in items if s.uid in keys]
        if not sources:
            raise ValueError('请选一个有真实表面的体块')
        axis=r.get('axis','Z')
        if axis not in ('X','Y','Z'):
            raise ValueError('方向需要 X、Y 或 Z')
        inside=action=='inside' or (action=='axis' and r.get('entire',False))
        def match(other):
            if action=='axis':
                return any(along(s,other,'XYZ'.index(axis),inside) for s in sources)
            return any(s.encloses(other,inside) for s in sources)
        results={}
        for item in items:
            if item.uid in visible-keys:
                results.setdefault(item.uid,[]).append(match(item))
        return sorted(k for k,flags in results.items() if (all if inside else any)(flags))
    if action=='name':
        query=r.get('name',r.get('value',''))
        if not isinstance(query,str) or not query.strip():
            raise ValueError('请输入要找的名称')
        query=query.strip().casefold()
        return sorted(k for k in visible if query in obs[k].name.casefold() or query in k.casefold())
    value=r.get('value')
    ref=active(obs,r) if value is None else None
    if action=='color':
        rgb=parse_hex_rgb(value) if value is not None else doc.parts[ref].appearance['color_rgb']
        tolerance=r.get('tolerance',40)
        if type(tolerance) not in (float,int) or not math.isfinite(tolerance) or tolerance<0:
            raise ValueError('色差请填非负数')
        def matches(k):
            other=doc.parts[k].appearance['color_rgb']
            return sum((((rgb>>bit)&255)-((other>>bit)&255))**2 for bit in (16,8,0))<=tolerance**2
    elif action=='type':
        def kind(k):
            p=doc.parts[k]
            return p.shape if p.kind=='primitive' else obs[k].type if p.kind=='manual' else p.kind
        value=value if value is not None else kind(ref)
        def matches(k):
            return value in (kind(k),doc.parts[k].kind,obs[k].type)
    elif action=='asset':
        value=value if value is not None else doc.parts[ref].prefab_id
        if value is None:
            raise ValueError('这件没有对应的素材编号')
        def matches(k):
            return str(doc.parts[k].prefab_id)==str(value)
    elif action=='layer':
        if value is None and doc.parts[ref].export_group!='default':
            value=doc.parts[ref].export_group
        groups={value} if value is not None else {c.name for c in obs[ref].users_collection}
        def matches(k):
            return doc.parts[k].export_group in groups or any(c.name in groups for c in obs[k].users_collection)
    else:
        raise ValueError('没有这种选取条件')
    return sorted(k for k in visible if matches(k))


def visibility(doc,obs,r,actor):
    from ... import command
    action=r.get('action')
    keys=set(_ids(obs,r))
    if action=='show_all':
        keys={k for k in obs if doc.parts[k].state=='temp_hidden'}
    elif action=='isolate':
        if not keys or not keys.intersection(available(obs)):
            raise ValueError('先选要单独看的零件')
        keys=available(obs)-keys
    elif action not in ('lock','unlock','hide','show'):
        raise ValueError('未指定显隐或锁定方式')
    elif not keys:
        raise ValueError('请先选择零件')
    if action in ('lock','unlock'):
        ops=[dict(cmd='lock',id=k,locks={'all':action=='lock'}) for k in sorted(keys)]
    else:
        ops=[dict(cmd='hide',id=k,hidden=action in ('isolate','hide')) for k in sorted(keys)]
    labels={'lock':'锁定','unlock':'解锁','hide':'隐藏','show':'显示','isolate':'隔离','show_all':'全部显示'}
    if not ops:
        return dict(count=0,message='已经全部显示')
    req=proposals.wrap(r,dict(cmd='batch',label=labels[action],operations=ops,revision=doc.revision,project=doc.project_uid))
    result=command(req,actor=actor)
    return dict(result,message=labels[action]+f" · {result['count']} 件")
