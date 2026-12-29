"""镜像、布尔拆合保留控制网格。事务提交前同时核对控制面及实际求值面。"""
from collections import Counter
from copy import deepcopy
import bpy
import numpy as np
from ..project import live
from ..project.fingerprint import _digest,_rna
from ..project.schema import new_uid
from . import surgery

def _check(ok,reason):
    if not ok:raise ValueError(reason+'，已保留原稿')

def _stack(ob,obs):
    _check(ob.modifiers and not (ob.constraints or ob.animation_data or ob.data.animation_data
        or ob.data.library or ob.vertex_groups or ob.data.has_custom_normals or ob.instance_type!='NONE'
        or ob.override_library or ob.rigid_body),'需要无驱动、无约束和无自定义法线的本地修改器网格')
    supported={'position','.edge_verts','.corner_vert','.corner_edge','material_index','sharp_edge',
               'sharp_face','uv_seam','qx_source','qx_face','qx_lineage'}
    supported.update(ob.data.uv_layers.keys())
    supported.update(ob.data.color_attributes.keys())
    unknown=[a.name for a in ob.data.attributes if a.name not in supported
             and not a.name.startswith(('.select_', '.uv_select_', '.vs.', '.es.', '.pn.'))]
    _check(not unknown,'无法无损保留网格属性 '+ '、'.join(unknown[:3]))
    rows=[]
    for m in ob.modifiers:
        _check(m.type in ('MIRROR','BOOLEAN') and m.show_render==m.show_viewport,
               '只支持视图与渲染状态相同的镜像和布尔')
        if m.type=='BOOLEAN':
            _check(m.operand_type=='OBJECT' and m.object and m.object.type=='MESH','布尔需要明确的单个网格刀具')
            target=m.object
            _check(not target.data.attributes.get('qx_lineage'),
                   '布尔刀具与主体同时带有面号，无法可靠区分切口归属')
        else:target=m.mirror_object
        key=target.get('qx_id') if target else None
        _check(target is None or (key and obs.get(key)==target and target!=ob),'镜像中心或布尔刀具未绑定当前工程')
        rows.append((m.type,key,_rna(m,{'show_expanded','is_active'})))
    return _digest(rows)

def _topology(mesh):
    return _digest([len(mesh.vertices),[list(f.vertices) for f in mesh.polygons],
                    [list(e.vertices) for e in mesh.edges]])

def _faces(part):
    seg=part.source_meta['segments']
    return next(iter(seg.values()))['faces']

def plan(parts,obs,split):
    p=parts[0]
    first=obs[p.uid]
    sig=_stack(first,obs)
    if split:
        return dict(split=True,token=new_uid(),parent=p.uid,mesh=live._mesh_digest(first.data),stack=sig)
    stamps=[x.source_meta.get('stack_cut',{}) for x in parts]
    _check(len(parts)==2 and all(s.get('split') and s['token']==stamps[0]['token'] for s in stamps),
           '带修改器的合并需要同次拆出的选面和余面')
    stamp=stamps[0]
    template=obs.get(stamp['parent'])
    _check(template and live._mesh_digest(template.data)==stamp['mesh'],'原始焊接网格已变化')
    indices=[]
    for x,s in zip(parts,stamps):
        ob=obs[x.uid]
        _check(_stack(ob,obs)==sig and ob.matrix_world==first.matrix_world,'两件的修改器、刀具或坐标系不同')
        _check(s.get('layout')==_topology(ob.data),'拆出后网格拓扑已改变，不能确认共同边')
        indices.extend(_faces(x))
    _check(sorted(indices)==list(range(len(template.data.polygons))),'两件未完整覆盖原有面')
    return dict(split=False,token=new_uid(),parent=stamp['parent'],mesh=stamp['mesh'],stack=sig)

def annotate(item,p,stamp,parts):
    item.rotation_euler=p.rotation_euler.copy()
    item.scale=p.scale.copy()
    item.appearance=deepcopy(p.appearance)
    meta=item.source_meta
    meta['stack_cut']=dict(stamp)
    if 'origin' in p.source_meta:meta['origin']=deepcopy(p.source_meta['origin'])
    if not stamp['split']:
        # 合并件按原控制网格的顺序排面，不能用对象选中顺序替代。
        order=[i for x in parts for i in _faces(x)]
        meta['face_origins']=[v for _,v in sorted(zip(order,meta['face_origins'],strict=True))]

def _attr(mesh,key,values):
    attr=mesh.attributes.get(key)
    if not attr:attr=mesh.attributes.new(key,'INT','FACE')
    _check(attr.name==key and attr.data_type=='INT' and attr.domain=='FACE','已有同名属性冲突 '+key)
    attr.data.foreach_set('value',np.asarray(values,dtype=np.int32))

def _separate(ob,faces):
    import bmesh
    mesh=ob.data
    keep=set(faces)
    _attr(mesh,'qx_face',range(len(mesh.polygons)))
    bm=bmesh.new()
    try:
        bm.from_mesh(mesh)
        bmesh.ops.delete(bm,geom=[f for f in bm.faces if f.index not in keep],context='FACES')
        bm.to_mesh(mesh)
    finally:bm.free()
    _check([r.value for r in mesh.attributes['qx_face'].data]==faces,'拆出面顺序不明')
    _attr(mesh,'qx_source',[0]*len(faces))

def _join(ob,parts,obs):
    # 使用拆前副本的拓扑为焊接依据。绝不按空间距离焊在一起。
    mesh=ob.data
    assigned={}
    source=[-1]*len(mesh.polygons)
    numbers=[-1]*len(mesh.polygons)
    for side,part in enumerate(parts):
        obj=obs[part.uid]
        other=obj.data
        for i,j in enumerate(_faces(part)):
            f,g=mesh.polygons[j],other.polygons[i]
            source[j],numbers[j]=side,i
            f.use_smooth=g.use_smooth
            if len(obj.material_slots):
                slot=obj.material_slots[g.material_index]
                idx=next((s.slot_index for s in ob.material_slots if s.material==slot.material and s.link==slot.link),None)
                if idx is None:
                    idx=len(ob.material_slots)
                    mesh.materials.append(other.materials[g.material_index])
                    ob.material_slots[idx].link=slot.link
                    ob.material_slots[idx].material=slot.material
                f.material_index=idx
            for u,v in zip(f.loop_indices,g.loop_indices,strict=True):
                a,b=mesh.loops[u].vertex_index,other.loops[v].vertex_index
                pos=tuple(other.vertices[b].co)
                _check(assigned.setdefault(a,pos)==pos,'共享边两侧坐标不同，不能无损焊接')
                mesh.vertices[a].co=pos
                for uv in mesh.uv_layers:
                    _check(uv.name in other.uv_layers,'两件 UV 层不同')
                    uv.data[u].uv=other.uv_layers[uv.name].data[v].uv
                for layer in mesh.color_attributes:
                    old=other.color_attributes.get(layer.name)
                    _check(old and old.domain==layer.domain and old.data_type==layer.data_type,'两件颜色层不同')
                    dst,src=(a,b) if layer.domain=='POINT' else (u,v)
                    layer.data[dst].color=old.data[src].color
    _check(min(source)>=0 and len(assigned)==len(mesh.vertices),'原始网格含未能还原的面或孤点')
    _attr(mesh,'qx_source',source)
    _attr(mesh,'qx_face',numbers)

def build(p,doc,obs):
    meta=p.source_meta
    stamp=meta['stack_cut']
    keys=meta['segment_order']
    parts=[doc.parts[k] for k in keys]
    first=obs[keys[0]]
    ob=first.copy()
    ob.name=p.name
    template=obs[stamp['parent']]
    ob.data=template.data.copy()
    if stamp['split']:_separate(ob,_faces(p))
    else:_join(ob,parts,obs)
    surgery.stamp(ob.data)
    ob.data.update()
    stamp['layout']=_topology(ob.data)
    return ob

def _fingerprint(part,ob,graph):
    # 面角保留绕序。面序、起始角、拆缝的重合点可改变，其余数值逐项比较。
    def record(src,mesh):
        _check(mesh.polygons and not any(e.is_loose for e in mesh.edges),'含空网格或松散边，无法核对拆合')
        orig=surgery.origins(part,mesh)
        uv=tuple((u.name,u.active,u.active_render) for u in mesh.uv_layers)
        colors=tuple((c.name,c.domain,c.data_type,c.name==mesh.color_attributes.active_color_name,
                      c.name==mesh.color_attributes.default_color_name) for c in mesh.color_attributes)
        slots=[(s.link,s.material.original.as_pointer() if s.material else None) for s in src.material_slots]
        result=Counter()
        seen=set()
        for f,lineage in zip(mesh.polygons,orig,strict=True):
            corners=[]
            for j in f.loop_indices:
                loop=mesh.loops[j];k=loop.vertex_index
                seen.add(k)
                edge=mesh.edges[loop.edge_index]
                corners.append((tuple(mesh.vertices[k].co),tuple(mesh.corner_normals[j].vector),
                    edge.use_seam,edge.use_edge_sharp,
                    tuple((tuple(u.data[j].uv),u.data[j].pin_uv) for u in mesh.uv_layers),
                    tuple(tuple(c.data[k if c.domain=='POINT' else j].color) for c in mesh.color_attributes)))
            start=min(range(len(corners)),key=corners.__getitem__)
            material=slots[f.material_index] if slots else None
            result[_digest(lineage),uv,colors,material,f.use_smooth,tuple(corners[start:]+corners[:start])]+=1
        _check(len(seen)==len(mesh.vertices),'含孤立点，不能只拆面')
        return result
    base=record(ob,ob.data)
    src=ob.evaluated_get(graph)
    mesh=src.to_mesh(preserve_all_data_layers=True,depsgraph=graph)
    try:return base,record(src,mesh)
    finally:src.to_mesh_clear()

def _measure(doc,obs,keys,stamp):
    bpy.context.view_layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    raw=Counter();evaluated=Counter()
    frame=obs[keys[0]].matrix_world.copy()
    for key in keys:
        ob=obs[key]
        _check(_stack(ob,obs)==stamp['stack'] and ob.matrix_world==frame,'修改器、引用或坐标已变化')
        a,b=_fingerprint(doc.parts[key],ob,graph)
        raw.update(a);evaluated.update(b)
    return frame,raw,evaluated

def capture(doc,work,obs,groups):
    cuts={}
    for k in groups:
        p=work.parts.get(k)
        stamp=p and p.source_meta.get('stack_cut')
        if not stamp or k in obs or p.cloned_from_uid:continue
        keys=p.source_meta['segment_order']
        if not all(key in obs and key in groups and work.parts[key].state=='temp_hidden' for key in keys):continue
        for key in keys:
            old=doc.parts[key]
            source=p.source_meta['segments'][key]
            _check(not any(old.locks.values()) and old.mesh_digest==source['digest'] and
                   old.source_meta['observed']['materials']==source['materials'],'原件已变动或锁定')
        if stamp['token'] not in cuts:
            _check(live._mesh_digest(obs[stamp['parent']].data)==stamp['mesh'],'原始网格已变化')
            cuts[stamp['token']]=[_measure(doc,obs,keys,stamp),[],stamp]
        cuts[stamp['token']][1].append(k)
    return {k:data for data in cuts.values() for k in data[1]}

def verify(cuts,work,result):
    for k,(before,keys,stamp) in cuts.items():
        if k!=keys[0]:continue
        _check(len(keys)==(2 if stamp['split'] else 1),'缺少同次拆合结果')
        after=_measure(work,result,keys,stamp)
        _check(before[0]==after[0],'拆合将改变世界坐标')
        _check(before[1]==after[1],'拆合将改变控制面、法线、着色、UV 或来源')
        _check(before[2]==after[2],'该处切开或焊接会改变修改器求值面、开口、法线、UV 或来源')
