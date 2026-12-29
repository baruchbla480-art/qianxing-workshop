"""选面、拆合与逐面来源。只读现有网格。写入交给 transaction。"""
from copy import deepcopy
import bpy,numpy as np
from ..project import transaction as tx,live,colors
from ..project.schema import PartRecord,new_uid
from ..io.exchange import vertices,tx as world

def data(ob):
    if ob.type!='MESH':raise ValueError('请先选择网格')
    mesh=ob.data
    return world(vertices(mesh),ob.matrix_world),[list(f.vertices) for f in mesh.polygons]

def render_uv(mesh):
    default=next((u for u in mesh.uv_layers if u.active_render),mesh.uv_layers.active)
    return default.name if default else None

def uv_maps(mesh,faces):
    return {u.name:[[list(u.data[i].uv) for i in f.loop_indices] for f in faces] for u in mesh.uv_layers}

def color_layers(mesh,verts,faces):
    return {attr.name:dict(domain=attr.domain,type=attr.data_type,
        active=attr.name==mesh.color_attributes.active_color_name,
        render=attr.name==mesh.color_attributes.default_color_name,
        values=[list(attr.data[j].color) for j in verts] if attr.domain=='POINT' else
               [[list(attr.data[j].color) for j in f.loop_indices] for f in faces])
        for attr in mesh.color_attributes}

def transfer_colors(mesh,sources,faces):
    # 每个新面保留原网格、原面和各角来源。同名顶点色与面角色混用时以浮点面角色展开。
    specs={}
    active=default=None
    for src in sources:
        layers=src.color_attributes
        active=active or layers.active_color_name
        default=default or layers.default_color_name
        for attr in layers:
            fmt=(attr.data_type,attr.domain)
            specs[attr.name]=fmt if specs.get(attr.name,fmt)==fmt else ('FLOAT_COLOR','CORNER')
    for name,(kind,domain) in specs.items():
        if mesh.attributes.get(name):raise ValueError('颜色层与其他属性重名，请先核对 '+name)
        layer=mesh.color_attributes.new(name=name,type=kind,domain=domain)
        if not layer or layer.name!=name:raise ValueError('无法保留颜色层 '+name)
        for f,(source,loops) in zip(mesh.polygons,faces):
            old=sources[source]
            attr=old.color_attributes.get(name)
            if not attr:continue
            for i,j in zip(f.loop_indices,loops):
                a=old.loops[j].vertex_index if attr.domain=='POINT' else j
                b=mesh.loops[i].vertex_index if domain=='POINT' else i
                layer.data[b].color=attr.data[a].color
    for name in specs:
        if name==active:mesh.color_attributes.active_color_index=mesh.color_attributes.find(name)
        if name==default:mesh.color_attributes.render_color_index=mesh.color_attributes.find(name)

def stamp(mesh):
    """从 1 开始，Blender 没有继承来源的新面通常为 0，不猜为第一面。"""
    attr=mesh.attributes.get('qx_lineage')
    if attr and (attr.domain!='FACE' or attr.data_type!='INT'):raise ValueError('已有同名属性 qx_lineage 无法保存面来源')
    if not attr:attr=mesh.attributes.new('qx_lineage','INT','FACE')
    attr.data.foreach_set('value',np.arange(1,len(mesh.polygons)+1,dtype=np.int32))

def origins(part,mesh):
    """取最终来源。修改器未保留面属性时，禁止按相同面数硬配。"""
    meta=part.source_meta
    n=len(mesh.polygons)
    if meta.get('uncertain'):raise ValueError(part.name+' 的面来源不明')
    if meta.get('confirmed_mesh') and not meta.get('face_origins'):
        # 作者只确认了合并范围。后续改点也不能把不同来源的同号标签误认成原件。
        current=meta['confirmed_mesh']==part.mesh_digest
        return [dict(part=part.uid,face=i,confirmed=current,whole_only=True) for i in range(n)]
    rows=meta.get('face_origins')
    attr=mesh.attributes.get('qx_lineage')
    if not rows and meta.get('segments'):
        # 兼容 2.0.0，排序写入 JSON 会改变字典顺序，利用源面上记录的号核对唯一性。
        src=mesh.attributes.get('qx_source')
        face=mesh.attributes.get('qx_face')
        if not src or not face:raise ValueError(part.name+' 的拆合面来源已失效')
        ids=meta.get('segment_order')
        if not ids:
            groups={}
            for a,b in zip(src.data,face.data):groups.setdefault(a.value,[]).append(b.value)
            ids={}
            for i,fs in groups.items():
                matches=[k for k,s in meta['segments'].items() if s['faces']==fs]
                if len(matches)!=1:raise ValueError('旧合并件有同号面，请先按原件核对归属')
                ids[i]=matches[0]
        return [dict(part=ids[a.value],face=b.value) for a,b in zip(src.data,face.data)]
    if not rows:
        uid=meta.get('face_owner') or part.cloned_from_uid or part.uid
        if attr:
            if any(x.value<=0 for x in attr.data):raise ValueError('新面缺少原面编号')
            return [dict(part=uid,face=x.value-1) for x in attr.data]
        return [dict(part=uid,face=i) for i in range(n)]
    if not attr or attr.data_type!='INT' or attr.domain!='FACE' or any(not 0<x.value<=len(rows) for x in attr.data):
        raise ValueError(part.name+' 有无法确认来源的面，请保留原稿并先核对')
    return [rows[x.value-1] for x in attr.data]

def remap_origins(part,mesh,spec):
    previous=origins(part,mesh)
    by_face={tuple(sorted(f.vertices)):row for f,row in zip(mesh.polygons,previous)}
    if len(by_face)!=len(previous):raise ValueError('重叠面不能自动对应原始面，请核对来源')
    try:return [by_face[tuple(sorted(face))] for face in spec['faces']]
    except (TypeError,KeyError) as exc:raise ValueError('新面与原面无法一一对应，请先拆出要更换的部位') from exc

def _node_tree(tree,default_uv,registry,textures,visited):
    from ..project.fingerprint import _plain,_rna,_NODE_UI
    if tree.as_pointer() in visited:return dict(ref=tree.name)
    visited.add(tree.as_pointer())
    def socket(s):
        return dict(key=s.identifier,name=s.name,value=_plain(getattr(s,'default_value',None)))
    nodes=[]
    for node in tree.nodes:
        d=dict(type=node.bl_idname,name=node.name,label=node.label,settings=_rna(node,_NODE_UI),
               inputs=[socket(s) for s in node.inputs],outputs=[socket(s) for s in node.outputs])
        if getattr(node,'image',None):
            img=node.image
            key=img.get('qx_texture')
            if not key:
                path=bpy.path.abspath(img.filepath,library=img.library)
                key=next((k for k,v in registry.items() if v==path),None)
            vec=node.inputs.get('Vector')
            uv=default_uv
            if vec and vec.is_linked:
                src=vec.links[0].from_node
                if src.type=='UVMAP':uv=src.uv_map or default_uv
                elif src.type!='TEX_COORD' or vec.links[0].from_socket.name!='UV':uv=None
            d['image']=dict(name=img.name,texture=key,size=list(img.size),packed=bool(img.packed_file),uv_layer=uv,
                            extension=getattr(node,'extension',None),interpolation=getattr(node,'interpolation',None))
            textures.append(d['image'])
        if getattr(node,'node_tree',None):d['group']=_node_tree(node.node_tree,default_uv,registry,textures,visited)
        if hasattr(node,'color_ramp'):d['ramp']=[dict(at=e.position,color=list(e.color)) for e in node.color_ramp.elements]
        nodes.append(d)
    return dict(name=tree.name,nodes=nodes,links=[[x.from_node.name,x.from_socket.identifier,
            x.to_node.name,x.to_socket.identifier,x.is_muted] for x in tree.links])

def _material(slot,i,mesh,registry):
    mat=slot.material
    out=dict(slot=i,link=slot.link,textures=[],name=mat.name if mat else None,color=colors.material_color(mat))
    if mat:
        out.update(metallic=mat.metallic,roughness=mat.roughness,rgba=list(mat.diffuse_color))
        if mat.node_tree:out['tree']=_node_tree(mat.node_tree,render_uv(mesh),registry,out['textures'],set())
    return out

def inspect_mesh(ob,r,doc=None):
    doc=doc or live.read(bpy.context.scene)
    part=tx.by_id(doc,r['id'])
    evaluated=r.get('evaluated',False)
    if type(evaluated)!=bool:raise ValueError('evaluated 应为布尔值')
    if ob.type!='MESH' and (not evaluated or ob.type not in {'CURVE','FONT','SURFACE'}):
        raise ValueError('请选择网格，曲线或文字请先指定 evaluated=true')
    src=ob.evaluated_get(bpy.context.evaluated_depsgraph_get()) if evaluated else ob
    mesh=src.to_mesh(preserve_all_data_layers=True,depsgraph=bpy.context.evaluated_depsgraph_get()) if evaluated else ob.data
    try:
        if 'faces' not in r and len(mesh.polygons)>50000:raise ValueError('请按 faces 分批读取，每次不超过 50000 面')
        ids=r.get('faces',list(range(len(mesh.polygons))))
        if (not isinstance(ids,list) or not ids or len(ids)>50000 or any(type(i)!=int or not 0<=i<len(mesh.polygons) for i in ids)
                or len(ids)!=len(set(ids))):raise ValueError('面范围无效')
        fs=[mesh.polygons[i] for i in ids]
        idx=sorted({j for f in fs for j in f.vertices}) if 'faces' in r else list(range(len(mesh.vertices)))
        table={n:i for i,n in enumerate(idx)}
        out=dict(vertices=[list(mesh.vertices[i].co) for i in idx],faces=[[table[j] for j in f.vertices] for f in fs])
        registry=doc.settings.get('qx_textures',{})
        detail=[_material(s,i,mesh,registry) for i,s in enumerate(src.material_slots)]
        if detail:
            out.update(indices=[f.material_index for f in fs],materials=[dict(slot=d['slot']) for d in detail])
        uv=uv_maps(mesh,fs)
        if uv:out.update(uv_layers=uv,active_uv=render_uv(mesh))
        reason=None
        try:rows=origins(part,mesh)
        except ValueError as exc:
            rows=[None]*len(mesh.polygons)
            reason=str(exc)
        return dict(mesh=out,color_layers=color_layers(mesh,idx,fs),vertex_ids=idx,face_ids=ids,matrix=[list(v) for v in src.matrix_world],
                    project=doc.project_uid,revision=doc.revision,part=part.uid,evaluated=evaluated,unit='m',
                    materials_detail=detail,colors=[detail[f.material_index]['color'] if f.material_index<len(detail) else None for f in fs],
                    uv=uv.get(render_uv(mesh)),origins=[rows[i] for i in ids],origin_issue=reason,
                    segments=part.source_meta.get('segments',{}),cloned_from=part.cloned_from_uid,
                    source=part.source_meta.get('origin'),form=part.source_meta.get('form'),locks=part.locks,
                    construction=part.source_meta.get('construction'),
                    selected=ob.select_get(),selected_faces=[f.index for f in ob.data.polygons if f.select] if ob.type=='MESH' else [],
                    selected_vertices=[v.index for v in ob.data.vertices if v.select] if ob.type=='MESH' else [],
                    modifiers=[dict(name=m.name,type=m.type,enabled=m.show_viewport) for m in ob.modifiers])
    finally:
        if evaluated:src.to_mesh_clear()

def candidates(ob,options):
    from ..workshape.spatial import candidates
    pts,faces=data(ob)
    options=dict(options)
    if options.pop('selection',False):options['selected']=[p.index for p in ob.data.polygons if p.select]
    materials=[p.material_index for p in ob.data.polygons]
    palette=[colors.material_color(s.material) for s in ob.material_slots]
    return candidates(pts.tolist(),faces,materials=materials,colors=[palette[i] if i<len(palette) else '#FFFFFF' for i in materials],**options)

_SHARED_FIELDS=('export_group','parent_uid','collision','climbable','model_visible',
                'is_static','enable_out_of_range_run','out_of_range_display_mode')

def plan(work,obs,r):
    from .free import _guard_scope
    split=r['cmd']=='split_faces'
    keys=[r['id']] if split else r['ids']
    if not isinstance(keys,list) or len(set(keys))!=len(keys) or (not split and len(keys)<2):raise ValueError('请指定不同的零件')
    parts=[tx.by_id(work,k) for k in keys]
    by_key={}
    for p in parts:
        ob=obs[p.uid]
        if (ob.type!='MESH' or ob.mode!='OBJECT' or ob.data.shape_keys or ob.children or p.link
                or ob.library or any(p.locks.values()) or not p.should_export()):
            raise ValueError(p.name+' 有锁、子件、联动、形态键或未退出编辑模式，请在独立网格副本上拆合')
        if not split and _guard_scope(ob,dict(r,id=p.uid)) is not None:raise ValueError('局部面不能自动合并整件')
        by_key[p.uid]=origins(p,ob.data)
    shared={field:getattr(parts[0],field) for field in _SHARED_FIELDS}
    conflicts=[field for field,value in shared.items() if any(getattr(p,field)!=value for p in parts[1:])]
    if conflicts:
        raise ValueError('分组、承载、碰撞或显示运行设置不一致，请先明确保留哪种设置（'+'、'.join(conflicts)+'）')
    groups=[{k:list(range(len(obs[k].data.polygons))) for k in keys}]
    if split:
        k=keys[0]
        allowed=_guard_scope(obs[k],r)
        actual={f.index for f in obs[k].data.polygons if f.select}
        selected=r.get('faces',sorted(actual))
        if (not isinstance(selected,list) or not all(type(i)==int for i in selected) or len(selected)!=len(set(selected))
                or not set()<set(selected)<set(groups[0][k])):
            raise ValueError('请选一部分面，不能空选、越界或选择整件')
        if (allowed is not None and not set(selected)<=allowed) or (r.get('selected_only') and not set(selected)<=actual):
            raise ValueError('目标面超出选区')
        groups=[{k:sorted(selected)},{k:sorted(set(groups[0][k])-set(selected))}]
    stack=None
    if any(obs[k].modifiers for k in keys):
        from . import surgery_stack
        stack=surgery_stack.plan(parts,obs,split)
    for p in parts:
        p.state='temp_hidden'
        p.export_enabled=False
    created=[]
    for index,group in enumerate(groups):
        p=parts[0]
        src={k:dict(faces=ids,digest=work.parts[k].mesh_digest,materials=work.parts[k].source_meta['observed']['materials']) for k,ids in group.items()}
        rows=[by_key[k][i] for k in group for i in group[k]]
        name=(('选面' if index==0 else '余面') if split else '合并')+' · '+p.name
        item=PartRecord(new_uid(),name,'manual',prefab_id=None,shape=None,location=p.location.copy(),**shared,
                        source_meta=dict(segments=src,segment_order=list(group),face_origins=rows))
        if stack:surgery_stack.annotate(item,p,stack,parts)
        work.add_part(item)
        created.append(item.uid)
    return created

def build(p,refs=None,doc=None):
    if p.source_meta.get('stack_cut'):raise ValueError('含修改器的拆合件必须通过完整事务核验，不能只造网格')
    scene=bpy.context.scene
    doc=doc or live.read(scene)
    refs=refs if refs is not None else scene[live.LINKS]
    pts=[];faces=[];slots=[];palette=[];maps={};sources=[];smooth=[]
    corners=[]
    segments=p.source_meta['segments']
    order=p.source_meta.get('segment_order',list(segments))
    active={render_uv(refs[k].data) for k in order}
    active.discard(None)
    aliases=set().union(*(set(refs[k].data.uv_layers.keys()) for k in order))
    if len(active)>1:
        default='QX_RenderUV'
        while default in aliases:default+='_'
        aliases.add(default)
    else:default=next(iter(active),None)
    if len(aliases)>8:raise ValueError('合并需要超过 Blender 的 8 层 UV，已保留原件')
    for n,key in enumerate(order):
        src=segments[key]
        old=doc.parts[key]
        if src['digest']!=old.mesh_digest or src['materials']!=old.source_meta['observed']['materials']:
            raise ValueError('拆合前后来源变化，需重新选面')
        ob=refs[key]
        xyz,_=data(ob)
        remap={}
        flip=ob.matrix_world.to_3x3().determinant()<0
        for ix in src['faces']:
            f=ob.data.polygons[ix]
            face=[]
            for j in f.vertices:
                if j not in remap:
                    remap[j]=len(pts)
                    pts.append((xyz[j]-p.location).tolist())
                face.append(remap[j])
            faces.append(face[::-1] if flip else face)
            smooth.append(f.use_smooth)
            sources.append((n,ix))
            corners.append((n,list(f.loop_indices)[::-1] if flip else list(f.loop_indices)))
            mat=ob.material_slots[f.material_index].material if f.material_index<len(ob.material_slots) else None
            if mat not in palette:palette.append(mat)
            slots.append(palette.index(mat))
            for layer in ob.data.uv_layers:
                uv=[tuple(layer.data[i].uv) for i in f.loop_indices]
                if flip:uv.reverse()
                maps.setdefault(layer.name,{})[len(faces)-1]=uv
                if len(active)>1 and layer.active_render:maps.setdefault(default,{})[len(faces)-1]=uv
    mesh=bpy.data.meshes.new(p.name)
    mesh.from_pydata(pts,[],faces)
    if mesh.validate():raise ValueError('拆合产生坏面，已停止')
    for mat in palette:mesh.materials.append(mat)
    for f,i,flag in zip(mesh.polygons,slots,smooth):f.material_index=i;f.use_smooth=flag
    for name,rows in maps.items():
        layer=mesh.uv_layers.new(name=name,do_init=False)
        for ix,row in rows.items():
            for j,uv in zip(mesh.polygons[ix].loop_indices,row):layer.data[j].uv=uv
    if default:
        mesh.uv_layers.active=mesh.uv_layers[default]
        mesh.uv_layers.active.active_render=True
    transfer_colors(mesh,[refs[k].data for k in order],corners)
    for i,prop in enumerate(('qx_source','qx_face')):
        attr=mesh.attributes.new(prop,'INT','FACE')
        for x,v in zip(attr.data,sources):x.value=v[i]
    stamp(mesh)
    mesh.update()
    return mesh
