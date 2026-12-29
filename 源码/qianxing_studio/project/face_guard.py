"""限定选面时，核对修改器求值后的其余表面。原网格不添加追踪属性。"""
from collections import Counter
import hashlib
import struct
import bpy
import numpy as np


def limits(doc,work,changed):
    from .trials import current
    scope=current() or {}
    wanted={}
    for uid in changed & doc.parts.keys() & work.parts.keys():
        p=work.parts[uid].source_meta
        if p.get('free_token')==doc.parts[uid].source_meta.get('free_token') or not p.get('vertex_edits'):
            continue
        faces=scope.get('faces',{}).get(uid)
        item=p.get('vertex_scope')
        if item:
            faces=set(item) if faces is None else set(faces)&set(item)
        if faces is not None:
            wanted[uid]=frozenset(faces)
    return wanted


def _mesh_rows(obj,mesh,tag=None):
    """坐标、绕序、材质槽、各套 UV 和颜色逐角核对。相同面按出现次数计。"""
    attrs=mesh.color_attributes
    uvs=tuple(mesh.uv_layers)
    normals=mesh.corner_normals
    labels=repr(([(u.name,u.active_render) for u in uvs],attrs.active_color_name,attrs.default_color_name,
                 [(a.name,a.domain,a.data_type) for a in attrs])).encode()
    slots=[s.material.as_pointer() if s.material else 0 for s in obj.material_slots]
    matrix=obj.matrix_world
    rows=[]
    for poly in mesh.polygons:
        slot=poly.material_index
        h=hashlib.sha256(labels)
        h.update(struct.pack('<IQ?',slot,slots[slot] if slot<len(slots) else 0,poly.use_smooth))
        for j in poly.loop_indices:
            i=mesh.loops[j].vertex_index
            h.update(struct.pack('<3f',*(matrix@mesh.vertices[i].co)))
            # 未选面可能没有移动，但共边处的平滑法线会因相邻面弯曲而改变。
            h.update(struct.pack('<3f',*normals[j].vector))
            for layer in uvs:
                h.update(struct.pack('<2f',*layer.data[j].uv))
            for a in attrs:
                if a.domain in ('POINT','CORNER'):
                    h.update(struct.pack('<4f',*a.data[i if a.domain=='POINT' else j].color))
        rows.append((tag.data[poly.index].value if tag is not None else poly.index,h.digest()))
    return rows


def _tagged(ob,selected,actual,render):
    # 旧稿没有来源标记，布尔另一侧也可能同名。只给临时副本加独有的面号。
    probe=ob.copy()
    data=None
    try:
        data=ob.data.copy()
        probe.data=data
        if probe.get('qx_id'):del probe['qx_id']
        tag=data.attributes.new('_qx_probe_'+str(probe.as_pointer()),'INT','FACE')
        name=tag.name
        tag.data.foreach_set('value',np.arange(1,len(data.polygons)+1,dtype=np.int32))
        if render:
            for mod in probe.modifiers:
                mod.show_viewport=mod.show_render
                if mod.type=='SUBSURF' and mod.show_render:mod.levels=mod.render_levels
        bpy.context.scene.collection.objects.link(probe)
        bpy.context.view_layer.update()
        src=probe.evaluated_get(bpy.context.evaluated_depsgraph_get())
        if src==probe:raise ValueError('无法核对修改器的实际选面范围，请检查集合可见性')
        mesh=src.data
        tag=mesh.attributes.get(name)
        if tag and (tag.domain!='FACE' or tag.data_type!='INT'):tag=None
        rows=_mesh_rows(src,mesh,tag)
        if not render and [digest for _,digest in rows]!=actual:
            raise ValueError('副本和原件求值不一致，无法确认未选面保持原状')
        # 未继承来源的新增面也保护。整层丢失时不得猜测排列顺序。
        return Counter((i-1 if tag else -1,d) for i,d in rows if not tag or i-1 not in selected)
    finally:
        bpy.data.objects.remove(probe,do_unlink=True)
        if data and not data.users:bpy.data.meshes.remove(data)
        bpy.context.view_layer.update()


def observe(ob,selected):
    if ob.type!='MESH' or not selected or min(selected)<0 or max(selected)>=len(ob.data.polygons):
        raise ValueError('原始面号已变，无法确认选面范围')
    if len(selected)==len(ob.data.polygons):return None
    base=Counter((i,d) for i,d in _mesh_rows(ob,ob.data) if i not in selected)
    if not ob.modifiers:return base,None,None
    dg=bpy.context.evaluated_depsgraph_get()
    src=ob.evaluated_get(dg)
    if src==ob:raise ValueError('修改器未求值，无法确认未选面是否保持原状')
    actual=[d for _,d in _mesh_rows(src,src.data)]
    screen=_tagged(ob,selected,actual,False)
    render=None
    if any(m.show_viewport!=m.show_render or (m.type=='SUBSURF' and m.show_render and m.levels!=m.render_levels)
           for m in ob.modifiers):
        render=_tagged(ob,selected,None,True)
    return base,screen,render

