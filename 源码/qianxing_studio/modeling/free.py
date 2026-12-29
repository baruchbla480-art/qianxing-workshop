"""受控自由网格。外部只认本稿登记名和当前物体的槽号，不接收任意文件或节点指令。"""
from copy import deepcopy
import math,re,json
from pathlib import Path
import bpy
import numpy as np
from ..project import transaction as tx,colors,batches,live
from ..project.schema import PartRecord,new_uid
from ..protocol import normalize_appearance
from ..config import checked_path

IMAGE_EXT={'.jpg','.jpeg','.png','.webp'}

def _name(name):
    if not isinstance(name,str) or not name.strip() or len(name.encode())>63 or '\x00' in name:
        raise ValueError('材质或 UV 层名需 1 到 63 字节')
    return name

def _color(c):
    if not isinstance(c,str) or not re.fullmatch('#[0-9a-fA-F]{6}',c):
        raise ValueError('面色请使用 #RRGGBB 色号')
    return c.upper()

def _layers(spec,faces):
    if 'uv_layers' in spec and 'uv' in spec:raise ValueError('uv 和 uv_layers 只选一种')
    maps=spec.get('uv_layers',{'UVMap':spec['uv']} if 'uv' in spec else {})
    if not isinstance(maps,dict) or len(maps)>8:raise ValueError('请使用 Blender 支持的 0 到 8 个 UV 层')
    for name,rows in maps.items():
        _name(name)
        if not isinstance(rows,list) or len(rows)!=len(faces):raise ValueError(name+' 缺少逐面 UV')
        for i,(face,coords) in enumerate(zip(faces,rows),1):
            if not isinstance(coords,(tuple,list)) or len(coords)!=len(face) or any(not isinstance(a,(list,tuple)) or
                    len(a)!=2 or any(type(x) not in (int,float) or not math.isfinite(x) or abs(x)>128 for x in a) for a in coords):
                raise ValueError(f'{name} 第 {i} 面需要逐角 UV')
    active=spec.get('active_uv',next(iter(maps),None))
    if (active is not None or maps) and active not in maps:raise ValueError('指定的活动 UV 层不存在')
    return maps,active

def _palette(spec,n,maps,active):
    if 'materials' in spec or 'indices' in spec:
        mats=spec.get('materials')
        ix=spec.get('indices')
        if ('colors' in spec or not isinstance(mats,list) or not 0<len(mats)<=256 or not isinstance(ix,list)
                or len(ix)!=n or any(type(i)!=int or not 0<=i<len(mats) for i in ix)):
            raise ValueError('请按每个面指定一个有效的材质下标')
    else:
        c=spec.get('colors',['#E0D3B7']*n)
        if not isinstance(c,list) or len(c)!=n:raise ValueError('每面需要一个 #RRGGBB 色号')
        table={}
        ix=[table.setdefault(_color(x),len(table)) for x in c]
        mats=list(table)
        if len(mats)>256:raise ValueError('逐面颜色最多 256 色')
    out=[]
    for i,m in enumerate(mats):
        if isinstance(m,str):m=dict(color=m)
        if not isinstance(m,dict) or set(m)-{'slot','name','color','texture','uv_layer','metallic','roughness','extension'}:
            raise ValueError(f'材质槽 {i} 不支持这些字段')
        if 'slot' in m:
            if len(m)!=1 or type(m['slot'])!=int or m['slot']<0 or 'texture' in spec:
                raise ValueError('保留现有槽时请单独使用 slot 序号')
            out.append(m)
            continue
        m=dict(m,color=_color(m.get('color','#E0D3B7')))
        if 'name' in m:_name(m['name'])
        for prop in ('metallic','roughness'):
            if prop in m and (type(m[prop]) not in (int,float) or not 0<=m[prop]<=1):
                raise ValueError(f'{prop} 必须在 0 到 1 之间')
        if 'texture' in spec:m.setdefault('texture',spec['texture'])
        if 'texture' in m:
            batches.uid(m['texture'])
            if m.setdefault('uv_layer',active) not in maps:raise ValueError(f'材质槽 {i} 缺少对应的 UV 层')
            if m.get('extension','REPEAT') not in ('REPEAT','EXTEND','MIRROR','CLIP'):
                raise ValueError('贴图延展使用 REPEAT、MIRROR、EXTEND 或 CLIP')
        elif 'uv_layer' in m or 'extension' in m:
            raise ValueError('指定贴图映射时需提供登记名')
        out.append(m)
    return out,ix

def validate(spec):
    if not isinstance(spec,dict) or set(spec)-{'vertices','faces','colors','uv','texture','materials','indices','uv_layers','active_uv'}:
        raise ValueError('网格只接受点、面、面色、材质序号、已登记贴图与 UV')
    if len(json.dumps(spec,allow_nan=False,ensure_ascii=False).encode())>7*1024**2:raise ValueError('网格数据超过 7 MiB')
    v,f=spec.get('vertices'),spec.get('faces')
    if not isinstance(v,list) or not 3<=len(v)<=50000 or not isinstance(f,list) or not 1<=len(f)<=50000:
        raise ValueError('需要 3 至 50000 个点和 1 至 50000 个面')
    xyz=np.array([tx.vec3(x,'顶点') for x in v])
    if np.max(np.abs(xyz))>10000 or np.ptp(xyz,axis=0).max()<1e-5:raise ValueError('局部尺寸无效或超过一万米')
    seen=set()
    for i,face in enumerate(f,1):
        if not isinstance(face,(list,tuple)) or not 3<=len(face)<=512 or any(type(j)!=int or not 0<=j<len(v) for j in face) or len(set(face))!=len(face):
            raise ValueError(f'第 {i} 面序号越界或重复')
        key=tuple(sorted(face))
        q=xyz[list(face)]
        if key in seen or min(np.linalg.norm(q-np.roll(q,1,axis=0),axis=1))<1e-8 or np.linalg.norm(np.cross(q,np.roll(q,1,axis=0)).sum(0))<1e-11:
            raise ValueError(f'第 {i} 面重复、坏边或没有面积')
        seen.add(key)
    maps,active=_layers(spec,f)
    mats,ix=_palette(spec,len(f),maps,active)
    return dict(vertices=v,faces=f,materials=mats,indices=ix,uv_layers=maps,active_uv=active)

def _has_alpha(image):
    if image.size[0]*image.size[1]>16777216:
        # 原稿允许高分辨率纹理，避免为检查通道再复制整张超过 256 MiB 的缓冲。
        return image.channels==4 and image.alpha_mode!='NONE'
    values=np.empty(len(image.pixels),np.float32)
    image.pixels.foreach_get(values)
    return bool(np.any(values[3::4]<1.))


def _new_mat(desc,paths,images):
    mat=colors.new_swatch(normalize_appearance(dict(color=desc['color'])))
    if desc.get('name'):mat.name=desc['name']
    bsdf=colors.surface(mat)
    for param in ('metallic','roughness'):
        if param in desc:
            setattr(mat,param,desc[param])
            bsdf.inputs[param.capitalize()].default_value=desc[param]
    if 'texture' in desc:
        key=desc['texture']
        if key not in images:
            path=checked_path(paths[key],IMAGE_EXT)
            img=bpy.data.images.load(str(path),check_existing=False)
            if not img.size[0]:raise ValueError('无法载入参考贴图')
            img.pack()
            img['qx_texture']=key
            images[key]=img
        tree=mat.node_tree
        node=tree.nodes.new('ShaderNodeTexImage')
        node.image=images[key]
        node.interpolation='Closest'
        node.extension=desc.get('extension','REPEAT')
        uv=tree.nodes.new('ShaderNodeUVMap')
        uv.uv_map=desc['uv_layer']
        tree.links.new(uv.outputs['UV'],node.inputs['Vector'])
        tree.links.new(node.outputs['Color'],bsdf.inputs['Base Color'])
        # 只在新建材质时接入真实的贴图透明通道。已有手调材质不改连线。
        # 原本全不透明的底图维持旧稿的颜色路径，包括 CLIP 超界黑底。
        if (node.image.alpha_mode!='NONE' and node.image.channels==4
                and _has_alpha(images[key])):
            tree.links.new(node.outputs['Alpha'],bsdf.inputs['Alpha'])
    return mat

def build(p,ob=None):
    from . import surgery
    raw=deepcopy(p.source_meta['free'])
    paths=p.source_meta.get('free_images',{})
    if 'texture' in raw and not paths:
        # 2.0.0 内部记录顶层为已核对路径，新输入在 plan 中只接受登记名。
        paths={'legacy':raw['texture']}
        raw['texture']='legacy'
    spec=validate(raw)
    preserve=ob is not None and same_topology(ob.data,spec)
    if preserve:
        mesh=ob.data.copy()
        for v,co in zip(mesh.vertices,spec['vertices']):v.co=co
    else:
        mesh=bpy.data.meshes.new(p.name)
        mesh.from_pydata(spec['vertices'],[],spec['faces'])
    if mesh.validate(verbose=False):raise ValueError('Blender 检出了无效面，请修正原数据')
    for name,rows in spec['uv_layers'].items():
        layer=mesh.uv_layers.get(name) or mesh.uv_layers.new(name=name,do_init=False)
        if not layer or layer.name!=name:raise ValueError('UV 层名和现有属性冲突 '+name)
        for f,uv in zip(mesh.polygons,rows):
            for k,a in zip(f.loop_indices,uv):layer.data[k].uv=a
    if spec['active_uv']:
        mesh.uv_layers.active=mesh.uv_layers[spec['active_uv']]
        mesh.uv_layers.active.active_render=True
    if not preserve and ob is not None:
        previous={tuple(sorted(f.vertices)):f for f in ob.data.polygons}
        corners=[]
        for f in mesh.polygons:
            orig=previous.get(tuple(sorted(f.vertices)))
            if orig is None:
                if ob.data.color_attributes:raise ValueError('新面没有对应的顶点色，请先拆出要替换的部位')
                continue
            f.use_smooth=orig.use_smooth
            source=dict(zip(orig.vertices,orig.loop_indices))
            corners.append((0,[source[j] for j in f.vertices]))
        if ob.data.color_attributes:surgery.transfer_colors(mesh,[ob.data],corners)
    images={}
    mesh.materials.clear()
    for entry in spec['materials']:
        if 'slot' in entry:
            if ob is None or entry['slot']>=len(ob.material_slots):raise ValueError('找不到要保留的原材质槽')
            mat=ob.material_slots[entry['slot']].material
        elif p.params.get('qx_wall_face') and entry.get('name')=='千星墙板·连续饰面':
            from ..project.wall_face import material
            mat=material(p.params['qx_wall_face'])
        else:
            mat=_new_mat(entry,paths,images)
            terrain=p.params.get('qx_terrain')
            if (not p.export_enabled and isinstance(terrain,dict)
                and entry.get('name')=='千星地形·'+str(terrain.get('kind'))
                and (terrain.get('model') or terrain.get('kind')=='Water')):
                from .terrain_plan import apply_material
                apply_material(mat,terrain['kind'],terrain.get('model'))
        mesh.materials.append(mat)
    for f,index in zip(mesh.polygons,spec['indices']):f.material_index=index
    surgery.stamp(mesh)
    mesh.update()
    return mesh

def same_topology(mesh,spec):
    return (len(mesh.vertices)==len(spec['vertices']) and len(mesh.polygons)==len(spec['faces'])
            and all(list(f.vertices)==list(ids) for f,ids in zip(mesh.polygons,spec['faces'])))

def _retain_layers(ob,raw,same):
    # 材质节点可能按层名引用副 UV。换面顺序和角顺序时用点编号重排每一面，
    # 新拓扑没有对应角点时只接受逐层明确的新坐标。
    from . import surgery
    mesh=ob.data
    if not mesh.uv_layers:return
    if 'uv' in raw and 'uv_layers' in raw:raise ValueError('uv 和 uv_layers 只选一种')
    if 'uv' in raw:raw['uv_layers']={'UVMap':raw.pop('uv')}
    maps=raw.setdefault('uv_layers',{})
    if not isinstance(maps,dict):raise ValueError('需要逐层 UV 数据')
    raw.setdefault('active_uv',surgery.render_uv(mesh))
    absent=[u for u in mesh.uv_layers if u.name not in maps]
    if not absent:return
    if same:
        for key,value in surgery.uv_maps(mesh,list(mesh.polygons)).items():maps.setdefault(key,value)
        return
    previous={tuple(sorted(f.vertices)):f for f in mesh.polygons}
    if len(previous)!=len(mesh.polygons):raise ValueError('重叠面无法自动确定原 UV')
    loops=[]
    try:
        for face in raw['faces']:
            f=previous[tuple(sorted(face))]
            corner=dict(zip(f.vertices,f.loop_indices))
            loops.append([corner[v] for v in face])
    except (KeyError,TypeError,IndexError) as err:
        raise ValueError('新拓扑缺少原 UV 层的逐角坐标：'+'、'.join(u.name for u in absent)) from err
    for u in absent:maps[u.name]=[[list(u.data[i].uv) for i in row] for row in loops]

def _guard_scope(ob,r):
    if r.get('selected_only') and not ob.select_get():raise ValueError('目标物体未选中')
    scope=r.get('scope',{})
    k=r['id']
    if 'ids' in scope and k not in scope['ids']:raise ValueError('超出指定物体')
    if 'faces' not in scope:return None
    ids=scope['faces'].get(k,[])
    if not ids or not all(type(i)==int and 0<=i<len(ob.data.polygons) for i in ids):
        raise ValueError('指定的面选区无效')
    return set(ids)

def plan(work,r,obs=None):
    from . import surgery
    raw=deepcopy(r['mesh'])
    construction=raw.pop('construction',None) if r.get('cmd')=='shape' else None
    key=batches.uid(r.get('id') or new_uid())
    ob=None
    if r.get('update'):
        p=tx.by_id(work,key)
        ob=(obs if obs is not None else bpy.context.scene.get(live.LINKS,{})).get(key)
        if not ob or ob.type!='MESH':raise ValueError('只能更新已登记的本地网格')
        if _guard_scope(ob,r) is not None:raise ValueError('限定选面时请使用局部改点或拆选面，不能覆盖整件')
        if p.source_meta.get('uncertain'):raise ValueError('来源尚未确认')
        if p.kind=='recipe_mesh' or p.params.get('recipe_instance'):raise ValueError('请先分离配方或按配方改尺寸')
        for aspect in ('geometry','size','topology'):
            if p.is_locked(aspect):raise ValueError(f'{p.name} 有 {aspect} 锁，不能整网格替换')
        p.source_meta['free_previous']=p.mesh_digest
    else:
        p=PartRecord(key,r.get('name','自由造型'),'manual',prefab_id=None,shape=None,collision=False)
        work.add_part(p)
    same=ob is not None and isinstance(raw,dict) and 'faces' in raw and 'vertices' in raw and same_topology(ob.data,raw)
    if ob:
        regenerate=(r.get('cmd')=='shape' and p.source_meta.get('form',{}).get('kind')==r.get('kind')
                    and not p.source_meta.get('segments'))
        if r.get('cmd')=='shape' and 'color' not in r.get('options',{}):
            # 生成器给出的默认色只用于新件。已有造型上色后调参数，沿用实际有效槽。
            raw.pop('colors',None)
        if regenerate and not same:
            if ob.data.uv_layers or len(ob.material_slots)>1:
                raise ValueError('改变细分会打乱已有 UV 或逐面材质，请保留原件，用新面映射更新网格')
            if len(ob.material_slots) and 'colors' not in raw:
                raw.update(materials=[dict(slot=0)],indices=[0]*len(raw['faces']))
            p.source_meta['previous_form']=dict(form=deepcopy(p.source_meta['form']),mesh=p.mesh_digest)
            p.source_meta.pop('face_origins',None)
            p.source_meta['face_owner']=p.uid
        if same:
            p.source_meta['face_origins']=surgery.origins(p,ob.data)
        elif not regenerate:
            original_faces={tuple(sorted(f.vertices)) for f in ob.data.polygons}
            reordered=all(tuple(sorted(f)) in original_faces for f in raw['faces'])
            if reordered or p.source_meta.get('segments') or p.source_meta.get('face_origins') or ob.data.uv_layers or ob.data.color_attributes:
                p.source_meta['face_origins']=surgery.remap_origins(p,ob.data,raw)
        _retain_layers(ob,raw,same)
        if not set(raw)&{'materials','colors','texture','indices'} and len(ob.material_slots):
            if same:indices=[f.material_index for f in ob.data.polygons]
            else:
                slots={tuple(sorted(f.vertices)):f.material_index for f in ob.data.polygons}
                if len(slots)!=len(ob.data.polygons):raise ValueError('重叠面无法自动对应材质')
                try:indices=[slots[tuple(sorted(face))] for face in raw['faces']]
                except (KeyError,TypeError) as exc:raise ValueError('拓扑已变，请指定新面的材质序号和 UV') from exc
            raw.update(materials=[dict(slot=i) for i in range(len(ob.material_slots))],indices=indices)
    spec=validate(raw)
    paths={}
    for desc in spec['materials']:
        if 'slot' in desc:
            if ob is None or desc['slot']>=len(ob.material_slots):raise ValueError('原稿没有指定的槽')
        if 'texture' in desc:
            name=desc['texture']
            path=work.settings.get('qx_textures',{}).get(name)
            if not path:raise ValueError('请先在本稿登记贴图，使用登记名')
            paths[name]=str(checked_path(path,IMAGE_EXT))
    if ob:
        unchanged=(same and spec['materials']==[dict(slot=i) for i in range(len(ob.material_slots))]
                   and spec['indices']==[f.material_index for f in ob.data.polygons]
                   and live.same(spec['uv_layers'],surgery.uv_maps(ob.data,list(ob.data.polygons)))
                   and spec['active_uv']==surgery.render_uv(ob.data))
        if not unchanged and (p.is_locked('color') or p.is_locked('material')):raise ValueError('颜色或材质已锁定')
    p.kind='manual'
    p.prefab_id=p.shape=None
    p.source_meta.pop('vertex_edits',None)
    p.source_meta.update(free=spec,free_token=new_uid('geo'),free_images=paths)
    if construction:p.source_meta['construction']=construction
    else:p.source_meta.pop('construction',None)
    p.source_meta.setdefault('face_owner',p.cloned_from_uid or p.uid)
    if not hasattr(work,'_qx_staged_free'):work._qx_staged_free=set()
    work._qx_staged_free.add(key)
    if r.get('source'):p.source_meta['origin']=batches.uid(r['source'])
    if r.get('unit','m')!='m':raise ValueError('网格使用米和 Blender Z 向上坐标')
    tx.edit(p,{k:r[k] for k in ('name','group','position','rotation','scale','parent','collision','climbable') if k in r})
    p.size=(np.ptp(spec['vertices'],axis=0)*np.abs(p.scale)).tolist()
    first=spec['materials'][spec['indices'][0]]
    if 'slot' not in first:p.appearance=normalize_appearance(dict(color=first['color'])).to_dict()
    return p

def vertices_plan(work,obs,r):
    p=tx.by_id(work,r['id'])
    from ..project.trials import current
    outer=(current() or {}).get('faces',{}).get(p.uid)
    if outer is not None:
        nested=r.get('scope')
        if nested is not None:
            if p.uid not in obs:raise ValueError('批内新网格还没有可核对的选区')
            subset=_guard_scope(obs[p.uid],r)
            if subset is not None and not subset<=set(outer):raise ValueError('批内目标面超出作者指定范围')
        else:subset=None
        r=dict(r,scope={'ids':[p.uid],'faces':{p.uid:list(outer if subset is None else subset)}})
    if p.uid in getattr(work,'_qx_staged_free',()) or (p.uid not in obs and p.source_meta.get('free')):
        if r.get('selected_only') or r.get('scope',{}).get('faces'):
            raise ValueError('批内新网格还没有可核对的选区')
        if any(p.is_locked(k) for k in ('size','geometry','topology')):raise ValueError('几何或尺寸受保护')
        spec=deepcopy(p.source_meta['free'])
        moves=r.get('points')
        if not isinstance(moves,list) or not 1<=len(moves)<=50000:raise ValueError('请按序号指定目标顶点')
        touched=set()
        for m in moves:
            if (not isinstance(m,dict) or set(m)!={'index','co'} or type(m['index'])!=int
                    or not 0<=m['index']<len(spec['vertices']) or m['index'] in touched):
                raise ValueError('顶点号越界或重复')
            touched.add(m['index'])
            spec['vertices'][m['index']]=tx.vec3(m['co'])
        p.source_meta['free']=validate(spec)
        p.size=(np.ptp(spec['vertices'],axis=0)*np.abs(p.scale)).tolist()
        return
    obj=obs[p.uid]
    if p.source_meta.get('uncertain') or obj.type!='MESH' or obj.data.shape_keys or p.kind=='recipe_mesh':
        raise ValueError('请先核对来源、形态键，配方请调参数或转独立网格')
    if p.is_locked('size') or p.is_locked('geometry') or p.is_locked('topology'):raise ValueError('几何或尺寸受保护')
    moves=r['points']
    if not isinstance(moves,list) or not 1<=len(moves)<=50000:raise ValueError('请按序号指定目标顶点')
    indices=set()
    for m in moves:
        if not isinstance(m,dict) or set(m)!={'index','co'} or type(m['index'])!=int or not 0<=m['index']<len(obj.data.vertices) or m['index'] in indices:
            raise ValueError('顶点号越界或重复')
        if max(map(abs,tx.vec3(m['co'])))>10000:raise ValueError('顶点超出可用范围')
        indices.add(m['index'])
    allowed=_guard_scope(obj,r)
    if r.get('selected_only') and any(not obj.data.vertices[i].select for i in indices):raise ValueError('目标点超出当前选区')
    if allowed is not None:
        permitted=set()
        for face in obj.data.polygons:
            if face.index in allowed:permitted.update(face.vertices)
            elif indices.intersection(face.vertices):raise ValueError('这些点也属于选区外的面，请先拆选面')
        if not indices<=permitted:raise ValueError('目标点超出面选区')
    if not hasattr(work,'_qx_staged_points'):work._qx_staged_points={}
    table=work._qx_staged_points.setdefault(p.uid,{})
    if not table:p.source_meta.pop('vertex_scope',None)
    if allowed is not None:
        # 批量请求中的局部范围也必须跟随提案，正式采用时重新求值。
        p.source_meta['vertex_scope']=sorted(set(p.source_meta.get('vertex_scope',()))|allowed)
    table.update({x['index']:deepcopy(x) for x in moves})
    p.source_meta.update(free_token=new_uid('geo'),free_previous=p.mesh_digest,vertex_edits=list(table.values()))

def _save_slots(sc,key,ob):
    sc[key+'_active']=ob.active_material_index
    for i,slot in enumerate(ob.material_slots):
        if slot.link=='OBJECT':sc[key+'_slot_'+str(i)]=slot.material or False

def _attach(sc,key,ob,data,restore):
    ob.data=data
    for i,slot in enumerate(ob.material_slots):
        prop=key+'_slot_'+str(i)
        if restore and prop in sc:
            slot.link='OBJECT'
            slot.material=sc[prop] or None
        elif slot.link=='OBJECT':
            slot.link='DATA'
    if restore and ob.material_slots:ob.active_material_index=sc.get(key+'_active',0)

def swap(sc,ob,old,p):
    if ob.type!='MESH' or ob.data.shape_keys or ob.data.library:
        raise ValueError('外链或形态键需要先另存网格副本')
    a=old.source_meta.get('free_token')
    b=p.source_meta.get('free_token')
    undo='qx_swap_'+str(a)
    key='qx_swap_'+str(b)
    if a and sc.get(undo+'_new')==ob.data and sc.get(undo+'_prior','')==(b or ''):
        if old.source_meta.get('free_observed')!=old.mesh_digest:
            raise ValueError('网格后来又改过，请从快照中选择恢复')
        if old.source_meta.get('vertex_edits'):ob.data=sc[undo+'_old']
        else:_attach(sc,undo,ob,sc[undo+'_old'],True)
    elif p.source_meta.get('free_previous')==old.mesh_digest and b:
        if key+'_old' in sc and sc[key+'_old']!=ob.data:
            raise ValueError('重做前网格已被替换，保留现有网格')
        sc[key+'_old']=ob.data
        sc[key+'_prior']=a or ''
        if p.source_meta.get('vertex_edits'):
            data=ob.data.copy()
            for m in p.source_meta['vertex_edits']:data.vertices[m['index']].co=m['co']
            data.update()
            if any(f.area<=1.e-12 for f in data.polygons):raise ValueError('移动产生退化面，未应用')
            ob.data=data
        else:
            data=build(p,ob)
            _save_slots(sc,key,ob)
            _attach(sc,key,ob,data,False)
        sc[key+'_new']=ob.data
    else:raise ValueError('缺少自由形状的来源或先前网格，已保留当前稿')
