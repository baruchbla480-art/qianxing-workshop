"""渡口、茶铺活稿适配。原有配方和源 UID 只认登记表，不用名称推断。"""
from __future__ import annotations
from contextlib import contextmanager
from pathlib import Path
import json
import numpy as np
import bpy

from .parts import digest
from ..fingerprint import _mesh_digest,_material_digest
from .. import scene_lights,colors
from ..schema import new_uid
from ...config import checked_path

PREFAB={'box':10009001,'ball':10009002,'cyl':10009008,'cone':10009009}
LOCK_NAMES={'position':('position',),'shape':('geometry','size','rotation'),'color':('color',),
            'owner':('group',),'all':('all',)}

def locks(raw):
    if not isinstance(raw,(list,tuple)) or not set(raw)<=LOCK_NAMES.keys():
        raise ValueError('旧稿的保护范围不明，保留原文件')
    return {target:True for key in raw for target in LOCK_NAMES[key]}

def template(shape,asset):
    if shape=='native':
        if type(asset)!=int or asset<=0:raise ValueError('旧稿的原生件缺少有效编号')
        return asset
    if asset is not None:raise ValueError('旧稿的造型与原生件编号不一致')
    if shape=='mesh':return None
    if shape not in PREFAB:raise ValueError('这份旧稿的造型未识别 '+str(shape))
    return PREFAB[shape]

def surface(ob):
    if ob.type=='LIGHT':return dict(color=colors.hex_color(ob.data.color))
    mat=ob.active_material
    result=dict(color=colors.material_color(mat) or colors.hex_color(ob.color))
    shader=colors.surface(mat)
    if shader and not any(shader.inputs[k].is_linked for k in ('Metallic','Roughness')):
        result.update(metallic=float(shader.inputs['Metallic'].default_value)*100.,
                      smoothness=(1.-float(shader.inputs['Roughness'].default_value))*100.)
    return result

def manual(pack,key,ob,m,*,parent=None,hidden=False,tag=None):
    lamp=ob.type=='LIGHT' and ob.data.type in ('POINT','SPOT')
    render=ob.type in ('MESH','CURVE','SURFACE','FONT','META')
    role='灯光' if ob.type=='LIGHT' else '取景' if ob.type=='CAMERA' else '手工物件'
    p=pack.add(key,ob.name,m,parent=parent,group=role,role=role,kind='manual',export=lamp or render,
               metadata=dict(added_by='user',legacy_uid=tag),appearance=surface(ob),
               state='temp_hidden' if hidden else 'normal',raw=ob)
    if ob.type=='LIGHT':p.params,_=scene_lights.read_light(ob,p,{})
    return p

def _source(sc,pack):
    if abs(sc.unit_settings.scale_length-1.)>1.e-7:raise ValueError('旧稿不是一单位一米，先在副本中核对尺度')
    if 's4_state' in sc:
        st=json.loads(sc['s4_state'])
        if (st.get('format')!='stage4.inlet.v1' or sc.get('s4_lineage')!=st.get('lineage_id')
                or st.get('project_id')!='inlet-tea-'+st['p']['code'] or not st.get('registry') or not sc.get('s4_bindings')):
            raise ValueError('茶铺身份与源登记表不符，未按同名物件接管')
        pack.format=st['format']
        pack.meta=dict(state=st,parameters=st['p'])
        return 's4_id',st['registry'],st['stock'],st
    if all(k in sc for k in ('state','identity','basis','recipe')):
        st=json.loads(sc['state'])
        src=json.loads(sc['identity'])
        base=json.loads(sc['basis'])
        pack.format='harbor.blend'
        pack.meta=dict(parameters=st,identity=src,history=json.loads(sc.get('history','[]')),recipe=sc['recipe'])
        return 'harbor',base,base,src
    raise ValueError('仅接收旧渡口或茶铺活稿。普通模型请走模型导入')

def _index(sc,field,registry,src):
    tea=field=='s4_id'
    binding=sc.get('s4_bindings',{})
    rig=sc.get('s4_rig',{})
    reverse={}
    seen=set()
    for ob in sc.objects:
        if ob.library or ob.data and ob.data.library or ob.instance_type!='NONE':
            raise ValueError('先在副本里本地化并展开实例 '+ob.name)
        key=ob.get(field)
        if key is None:
            tag=ob.get('s4_cam' if ob.type=='CAMERA' else 's4_light')
            if tea and tag and rig.get(('机位.' if ob.type=='CAMERA' else '光源.')+tag)!=ob:
                raise ValueError('旧机位或灯光的登记已变 '+ob.name)
            if ob.get('s4_uid'):raise ValueError('有源编号却没有源部位 '+ob.name)
            reverse[ob]=[ob.type,tag or ob.get('lamp') or new_uid('loose')]
            continue
        if key not in registry or key in seen:raise ValueError('旧稿部位重复或缺少登记 '+str(key))
        rec=registry[key]
        uid=rec['uid']
        if (ob.type!='MESH' or ob.get('s4_uid')!=uid or ob.get('s4_owner')!=rec['owner']
                or ob.get('s4_group')!=rec['group'] or ob.get('s4_shape')!=rec['shape']
                or ob.get('s4_asset')!=rec.get('asset')):
            raise ValueError('原件编号、归属或模型与登记不符 '+key)
        if tea:
            if binding.get(uid)!=ob or ob.get('s4_instance')!=src['instance_id'] or ob.get('s4_anchor')!=rec.get('anchor'):
                raise ValueError('副本或挂点的绑定不符，未按同名物体接管 '+key)
            if rec.get('asset') and (ob.get('official_prefab_id')!=str(rec['asset']) or
                    ob.get('miliastra_asset_revision')!=rec['asset_revision']):
                raise ValueError('旧实物的素材编号和版本不符 '+key)
        reverse[ob]=key
        seen.add(key)
    missing=registry.keys()-seen
    if missing or (tea and len(binding)!=len(registry)):
        raise ValueError('登记表与实物不符，未擅自补回删除项 '+'、'.join(sorted(missing)[:4]))
    if len({r['uid'] for r in registry.values()})!=len(registry):raise ValueError('源部件编号重复')
    return reverse

def _verified_images(items,path):
    for item in items:
        if not isinstance(item,bpy.types.Image) or item.packed_file or item.source!='FILE':continue
        local=bpy.path.abspath(item.filepath,start=str(path.parent),library=item.library)
        checked=checked_path(local,{'.png','.tga','.jpg','.jpeg','.webp','.bmp','.exr','.tif','.tiff','.hdr'})
        item.filepath=str(checked)
        item.pack()
        if not item.packed_file:raise ValueError('无法嵌入旧稿贴图 '+item.name)

def _matrix(ob,cache):
    if ob in cache:return cache[ob]
    if ob.constraints or ob.animation_data or ob.parent_type!='OBJECT':
        raise ValueError('旧稿有约束、动画或骨骼父级，请在副本中烘焙要迁入的时刻 '+ob.name)
    m=ob.matrix_basis.copy()
    if ob.parent:m=_matrix(ob.parent,cache)@ob.matrix_parent_inverse@m
    cache[ob]=m
    return m

def _registered(pack,key,ob,stock,rec,m,parent,hidden,cache):
    oldshape=rec['shape']
    tid=template(oldshape,rec.get('asset'))
    mesh=_mesh_digest(ob.data,ob.data)
    mats=digest([[_material_digest(slot.material,cache) for slot in ob.material_slots],list(ob.color)])
    changed=[]
    if mesh!=stock.get('mesh') or ob.modifiers or ob.data.shape_keys:changed.append('mesh')
    if mats!=stock.get('mat'):changed.append('materials')
    world=np.asarray(m,dtype=float).ravel().tolist()
    if 'm' in stock and not np.allclose(world,stock['m'],atol=3.e-6,rtol=1.e-6):changed.append('matrix')
    lock=locks(list(filter(None,ob.get('s4_lock','').split(','))))
    # 渡口 model.py 的原配方将固定手摆座椅和任意手摆件标记为 manual。
    # 活稿只有原配方键、原生编号、归属和 UID，另有转换清单时两种入口须给出同样保护。
    if pack.format=='harbor.blend':
        placed=pack.meta['parameters'].get('placed',{})
        if key in placed or (key,rec['owner'],rec.get('asset'))==('seat','waiting',20001699):
            if not lock:lock['all']=True
    # 旧 20 边圆柱、球的显示网格与游戏实物分段不同。只替换可证明未动过的标准形。
    # 手雕、改拓扑、修改器、换原生贴图始终保留原物，导出时明确要求先转换。
    if ('mesh' in changed or oldshape=='native' and 'materials' in changed or
            oldshape!='native' and (len(ob.material_slots)!=1 or not ob.active_material)):
        tid=None
    data=dict(legacy_uid=rec['uid'],owner_id=rec['owner'],legacy_shape=oldshape,legacy_asset=rec.get('asset'),
              legacy_mesh=mesh,legacy_material=mats,legacy_changes=changed,legacy_world=world,
              legacy_support=ob.get('s4_anchor') or ob.get('support'),legacy_collections=[c.name for c in ob.users_collection])
    p=pack.add(key,ob.name,m,tid=tid,kind='manual',group=rec['group'],role=rec['owner'],parent=parent,
               params=dict(part_id=key),metadata=data,collision=ob.get('s4_solid'),locks=lock,raw=ob,
               state='temp_hidden' if hidden else 'normal',appearance={} if tid and oldshape=='native' else surface(ob))
    p.manual_override_fields=sorted(set(changed)|{'materials'})
    if tid is not None:
        from ...commands import factory
        fresh=factory(p)
        try:
            old=ob.data
            if oldshape=='native':
                ob['qx_legacy_geometry']=old
            else:
                fresh.data.materials.append(ob.material_slots[0].material)
                if oldshape!='box':ob['qx_legacy_geometry']=old
            ob.data=fresh.data
        finally:bpy.data.objects.remove(fresh)
    return p

def _need_conversion(pack):
    todo=[p for p in pack.parts.values() if p.kind=='manual' and p.should_export() and pack.raw[p.uid].type!='LIGHT']
    if todo:pack.notes.append(f'原样接入 {len(todo)} 件自由网格，导出前须按实际形状转换')
    studio=sum(ob.type=='LIGHT' and not pack.parts[k].should_export() for k,ob in pack.raw.items())
    if studio:pack.notes.append(f'{studio} 盏太阳灯或面灯只用于预览')

def _inspect(pack,sc):
    field,registry,basis,src=_source(sc,pack)
    if type(src.get('revision'))!=int or src['revision']<1:raise ValueError('旧稿版本号无效')
    index=_index(sc,field,registry,src)
    layer=sc.view_layers[0]
    material_cache={}
    world={}
    for ob,key in index.items():
        if ob.parent and ob.parent not in index:raise ValueError('父级在旧稿以外 '+ob.name)
        m=_matrix(ob,world)
        parent=index.get(ob.parent)
        hidden=bool(ob.hide_viewport or ob.hide_render or ob.hide_get(view_layer=layer))
        ob.hide_viewport=False
        ob.hide_render=False
        if isinstance(key,list):
            p=manual(pack,key,ob,m,parent=parent,hidden=hidden,tag=key[-1])
            if ob.type=='CAMERA':
                p.params.update(frame=[sc.render.resolution_x,sc.render.resolution_y],primary_camera=ob==sc.camera)
        else:
            _registered(pack,key,ob,basis.get(key,{}),registry[key],m,parent,hidden,material_cache)
    _need_conversion(pack)

@contextmanager
def library(pack,path):
    """不切换当前工作稿，删除本次临时载入的场景和未采用的库数据。"""
    old={item.as_pointer() for item in bpy.data.all_ids}
    items=None
    try:
        with bpy.data.libraries.load(str(path),link=False,relative=False) as (src,dst):
            if len(src.scenes)!=1:raise ValueError('旧文件包含多个场景，请单独另存要接续的场景')
            dst.scenes=list(src.scenes)
        sc=dst.scenes[0]
        if not sc:raise ValueError('旧活稿未读出场景')
        items=[item for item in bpy.data.all_ids if item.as_pointer() not in old]
        _verified_images(items,path)
        for item in items:
            weak=getattr(item,'library_weak_reference',None)
            if item.library is None and weak and weak.filepath and Path(weak.filepath)==path:weak.filepath=''
        _inspect(pack,sc)
        bpy.data.scenes.remove(sc)
        for ob in pack.raw.values():
            for col in list(ob.users_collection):
                if col.as_pointer() in old:raise ValueError('原件意外关联到了当前集合，未写入')
                col.objects.unlink(ob)
        yield
    finally:
        pool=items if items is not None else [item for item in bpy.data.all_ids if item.as_pointer() not in old]
        for item in pool:
            try:
                if isinstance(item,bpy.types.Scene) and item!=bpy.context.scene:bpy.data.scenes.remove(item)
            except ReferenceError:pass
        while pool:
            pending=[]
            remove=[]
            for item in pool:
                try:
                    if item.use_fake_user:item.use_fake_user=False
                    lib=isinstance(item,bpy.types.Library) and not item.users_id and Path(item.filepath)==path
                    if not item.users or lib:remove.append(item)
                    else:pending.append(item)
                except (ReferenceError,RuntimeError):pass
            if not remove:break
            bpy.data.batch_remove(ids=remove)
            pool=pending

def compile_capture(pack,doc):
    from .capture import compile_old
    return compile_old(pack,doc)
