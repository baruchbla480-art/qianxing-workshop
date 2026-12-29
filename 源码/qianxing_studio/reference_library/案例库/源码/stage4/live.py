"""活稿身份、实物快照和只增存盘。只在新启动的 Blender 及其副本调用。"""
from __future__ import annotations

import json
import os
from pathlib import Path
from uuid import uuid4

import bpy
import numpy as np
from mathutils import Matrix
from stage3_car.identity import _mesh_digest, _material_digest, _check_link
from . import studio
from .kit import world, tx
from .safe import DRAFT, WORK, serialize, digest, check_path
from .scene import model, parameters

FOLDERS=(WORK/'小店',DRAFT)
FORMAT='stage4.inlet.v1'
IDENTITY=('project_id','lineage_id','revision','instance_id')
FIELDS=('uid','owner','shape','asset','solid','anchor','lock','m','mesh','mat','parent','basis')
TRACK=(*FIELDS,'hidden','hide_render','collections','name')
RELATIVE=('m','mesh','mat','solid','parent','asset','anchor','basis')
SIDE=('灯','门框','茶招')


def checksum(items):
    return digest(serialize(items))


def state(sc):
    value=json.loads(sc.get('s4_state','{}'))
    if (sc!=bpy.context.scene or value.get('format')!=FORMAT or
        sc.get('s4_lineage')!=value.get('lineage_id') or
        value.get('project_id')!='inlet-tea-'+value['p']['code']):
        raise ValueError('需要正在查看的第四阶段临水小店活稿，未绑定旧工程')
    if type(value['revision'])!=int or value['revision']<1:
        raise ValueError('活稿修订号无效')
    if sc.unit_settings.system!='METRIC' or abs(sc.unit_settings.scale_length-1.)>1e-7:
        raise ValueError('当前场景已不再是一单位一米。保留原稿，先在副本核对比例')
    if not value.get('registry') or not sc.get('s4_bindings'):
        raise ValueError('找不到原部位记录，不按名称重建归属')
    return value


def identity(st):
    return {key:st[key] for key in IDENTITY}


def store(sc,st):
    sc['s4_state']=serialize(st).decode('utf8')


def objects(sc,st=None):
    st=st or state(sc)
    bindings=sc['s4_bindings']
    registry=st['registry']
    result={}
    for o in sc.objects:
        key=o.get('s4_id')
        if key is None:
            if (o.type in {'LIGHT','CAMERA'} or
                (o.type=='EMPTY' and o.instance_type=='NONE' and 's4_uid' not in o)):continue
            if o.instance_type!='NONE':
                raise ValueError(f'{o.name} 是未展开的实例，保留原件，先在副本内实体化并登记')
            raise ValueError(f'{o.name} 为未登记的手工物件，请在副本中明确它的归属')
        if key in result:raise ValueError('同号副本，不能判断应写哪一个。'+key)
        if key not in registry:raise ValueError('出现未登记的部位。'+key)
        rec=registry[key];uid=rec['uid']
        if o.get('s4_uid')!=uid or bindings.get(uid)!=o:
            raise ValueError('副本或绑定已换，不能按同名物体代替原件。'+key)
        if (o.type!='MESH' or o.instance_type!='NONE' or o.get('s4_owner')!=rec['owner'] or
            o.get('s4_group')!=rec['group'] or o.get('s4_shape')!=rec['shape'] or
            o.get('s4_asset')!=rec.get('asset') or o.get('s4_anchor')!=rec.get('anchor') or
            o.get('s4_instance')!=st['instance_id']):
            raise ValueError('部位、归属、原生编号或挂点有冲突。'+key)
        if rec.get('asset') and (o.get('official_prefab_id')!=str(rec['asset']) or
                o.get('miliastra_asset_revision')!=rec['asset_revision']):
            raise ValueError('原生编号与活稿的显示实物不对应。'+key)
        result[key]=o
    missing=registry.keys()-result.keys()
    if missing or len(bindings)!=len(result):
        raise ValueError('活稿缺件或保留了未知绑定。'+'、'.join(sorted(missing)[:8]))
    return result


def register(ob,st,key,bindings,uid=None):
    uid=uid or uuid4().hex
    ob['s4_uid']=uid
    ob['s4_instance']=st['instance_id']
    st['registry'][key]=dict(uid=uid,owner=ob['s4_owner'],group=ob['s4_group'],shape=ob['s4_shape'],
                             asset=ob.get('s4_asset'),asset_revision=ob.get('miliastra_asset_revision'),
                             anchor=ob.get('s4_anchor'))
    bindings[uid]=ob


def matrix_list(m):
    x=np.array(m,dtype=float)
    if x.shape!=(4,4) or not np.isfinite(x).all() or abs(np.linalg.det(x[:3,:3]))<1e-13:
        raise ValueError('物体有零缩放或非法矩阵')
    return x.reshape(-1).tolist()


def mesh_arrays(me):
    v=np.empty(len(me.vertices)*3,dtype='f')
    me.vertices.foreach_get('co',v)
    me.calc_loop_triangles()
    f=np.empty(len(me.loop_triangles)*3,dtype='i')
    me.loop_triangles.foreach_get('vertices',f)
    if not len(f) or not np.isfinite(v).all():raise ValueError('实物空网格或含无效点')
    return v.reshape(-1,3),f.reshape(-1,3)


def _safe_dependencies(o,cache):
    for slot in o.material_slots:
        mat=slot.material
        if mat is None:raise ValueError('缺材质')
        _check_link(mat)
        if not mat.node_tree:continue
        trees=[mat.node_tree]
        while trees:
            tree=trees.pop()
            ptr=('dependency',tree.as_pointer())
            if ptr in cache:continue
            cache[ptr]=True
            for n in tree.nodes:
                if getattr(n,'node_tree',None):trees.append(n.node_tree)
                if n.type!='TEX_IMAGE':continue
                image=n.image
                if not image:raise ValueError('缺少图片依赖')
                if not image.packed_file and image.source=='FILE':
                    check_path(Path(bpy.path.abspath(image.filepath,library=image.library)),file=True,roots=FOLDERS)


def row_snapshot(ob,graph,layer,cache):
    if ob.mode!='OBJECT':raise ValueError('仍在编辑，先回到物体模式')
    _check_link(ob);_check_link(ob.data)
    for mod in ob.modifiers:
        if mod.show_viewport!=mod.show_render or (mod.show_render and
                mod.type in {'SUBSURF','MULTIRES'} and mod.render_levels!=mod.levels):
            raise ValueError('修改器的视口与渲染结果不一致。先在副本中对齐或应用 '+mod.name)
        # 一个节点树还可单独输出体积、曲线或隐藏的未实体化实例。
        # 仅从 evaluated_get(...).data 无法证明这些成分都落在了网格上。
        if mod.show_render and mod.type in {'NODES','PARTICLE_SYSTEM'}:
            raise ValueError('有未烘焙的节点或粒子。保留原稿，请在副本内展开实例并应用修改器 '+mod.name)
    o=ob.evaluated_get(graph)
    if (o==ob or ob.hide_viewport or ob.name not in layer.objects or
        (not ob.visible_get(view_layer=layer) and not ob.hide_get(view_layer=layer))):
        raise ValueError('集合排除或禁用时不能求值，恢复后再试。临时隐藏可用 H')
    _safe_dependencies(o,cache)
    ma=[_material_digest(s.material,cache) for s in o.material_slots]
    meshkey=('geo',o.data.as_pointer(),ob.data.as_pointer())
    if meshkey not in cache:
        cache[meshkey]=_mesh_digest(o.data,ob.data)
    co=sorted(c.name_full for c in ob.users_collection)
    p=ob.parent
    props=sorted(set(filter(None,ob.get('s4_lock','').split(','))))
    if set(props)-{'color','shape','position','owner','all'}:raise ValueError('无法识别保护范围')
    if (ob.library or ob.data.library or any(s.material.library for s in ob.material_slots)):
        raise ValueError('外链物体只读，先在副本本地化')
    if len(ob.users_scene)!=1:raise ValueError('一个物体关联多个场景，请先在副本中分开')
    if type(ob['s4_solid'])!=bool:raise ValueError('碰撞字段应为布尔值')
    return dict(name=ob.name_full,uid=ob['s4_uid'],owner=ob['s4_owner'],group=ob['s4_group'],
                anchor=ob.get('s4_anchor'),asset=ob.get('s4_asset'),solid=ob['s4_solid'],
                shape=ob['s4_shape'],lock=props,mat=checksum([ma,list(o.color)]),mesh=cache[meshkey],
                m=matrix_list(o.matrix_world),collections=co,hidden=bool(ob.hide_get(view_layer=layer)),
                hide_render=bool(ob.hide_render),parent=p.get('s4_uid',p.name_full) if p else None,
                basis=checksum([matrix_list(ob.matrix_basis),matrix_list(ob.matrix_parent_inverse),
                                [c.type for c in ob.constraints],[m.type for m in ob.modifiers]]))


def rig(sc):
    """机位、光源、集合与单位均参与版本。只允许本稿登记的灯光在原锚点跟随。"""
    marks=sc.get('s4_rig',{})
    if not marks:raise ValueError('缺少机位与光源的实物绑定，先在副本复核')
    data={}
    for o in sc.objects:
        if o.type not in {'CAMERA','LIGHT'}:continue
        tag=o.get('s4_cam' if o.type=='CAMERA' else 's4_light')
        key='机位.'+tag if o.type=='CAMERA' and tag else '光源.'+tag if tag else '自添.'+o.name_full
        if key in data or tag and marks.get(key)!=o:
            raise ValueError('机位或灯有同号副本，未按显示名自动接管。'+key)
        dr=o.data
        row=dict(type=o.type,name=o.name_full,m=matrix_list(o.matrix_world),parent=o.parent.name_full if o.parent else None,
                 hide_render=o.hide_render,hidden=o.hide_get(),collections=sorted(c.name_full for c in o.users_collection),
                 constraints=[v.type for v in o.constraints],locked=list(o.lock_location),
                 animated=bool(o.animation_data or dr.animation_data))
        if o.type=='LIGHT':
            row.update(kind=dr.type,energy=dr.energy,color=list(dr.color),watts=o.get('s4_watts'),
                softness=getattr(dr,'shadow_soft_size',None),angle=getattr(dr,'angle',None),
                size=getattr(dr,'size',None),shared=dr.users)
        else:
            row.update(kind=dr.type,lens=dr.lens,sensor=[dr.sensor_width,dr.sensor_height,dr.sensor_fit],
                shift=[dr.shift_x,dr.shift_y],scale=dr.ortho_scale,clip=[dr.clip_start,dr.clip_end])
        data[key]=row
    if set(marks.keys())-data.keys():raise ValueError('额外机位或灯的登记已缺失')
    return data


def render_off(sc):
    hidden=set()
    def visit(c,blocked):
        blocked=blocked or c.hide_render
        if blocked:hidden.update(o.get('s4_id') for o in c.objects if o.get('s4_id'))
        for child in c.children:visit(child,blocked)
    visit(sc.collection,False)
    return sorted(hidden)


def snapshot(sc,st=None,obs=None):
    st=st or state(sc)
    obs=obs or objects(sc,st)
    layer=bpy.context.view_layer
    layer.update()
    graph=bpy.context.evaluated_depsgraph_get()
    for member in graph.object_instances:
        if member.is_instance:
            owner=member.parent or member.object
            raise ValueError(owner.name+' 求值后有未展开的实例，保留原件，先在副本内实体化并登记')
    cache={};parts={}
    for key,ob in sorted(obs.items()):
        try:parts[key]=row_snapshot(ob,graph,layer,cache)
        except (ValueError,RuntimeError,AttributeError,KeyError,TypeError) as e:
            raise ValueError(f'{key} 无法核对。{e}') from e
    res=identity(st)
    aux=rig(sc)
    scene=dict(scale=sc.unit_settings.scale_length,exposure=sc.view_settings.exposure,
               hidden_collections=render_off(sc),night=sc.get('s4_night'),rig=aux)
    res.update(parts=parts,scene=scene,version=checksum([identity(st),st['p'],parts,scene]),
               geometry_digest=checksum([[k,*[r[f] for f in FIELDS]] for k,r in parts.items()]))
    return res


def difference(a,b,fields=TRACK):
    delta={}
    for key in sorted(a.keys() | b.keys()):
        if key not in a:delta[key]=['added']
        elif key not in b:delta[key]=['missing']
        else:
            changes=[f for f in fields if a[key].get(f)!=b[key].get(f)]
            if changes:delta[key]=changes
    return delta


def reference(sc,key,snap=None):
    st=state(sc)
    snap=snap or snapshot(sc,st)
    row=snap['parts'][key]
    return dict(**identity(st),part_id=key,owner_id=row['owner'],uid=row['uid'],
                version=snap['version'],label=objects(sc,st)[key]['s4_label'],scope='门店共用结构' if
                row['group']=='front' else '本栋',group=studio.GROUPS[row['group']])


def resolve(sc,ref,snap=None,*,write=True):
    st=state(sc)
    if not isinstance(ref,dict):raise ValueError('部位引用缺失')
    for k,v in identity(st).items():
        if ref.get(k)!=v:raise ValueError('所指画面所属工程、代次、实例或修订已变化。'+k)
    snap=snap or snapshot(sc,st)
    if ref.get('version')!=snap['version']:raise ValueError('画面之后活稿有变化，先重新核对部位')
    k=ref.get('part_id')
    rec=snap['parts'].get(k)
    if not rec or rec['uid']!=ref.get('uid') or rec['owner']!=ref.get('owner_id'):
        raise ValueError('部位归属改变，未猜测目标')
    if write and rec['hidden']:raise ValueError('所指物体当前已隐藏，先回到原来的显隐状态')
    return objects(sc,st)[k]


def locate_copy(sc,data):
    """只定位。在全新试改上接受其直接来源的选件，任何内容变更都要重新点选。"""
    if not isinstance(data,dict):raise ValueError('请复制一个部位')
    if data.get('schema') in ('stage4.selection.v1','stage4.note.v1'):
        if len(data.get('parts',[]))!=1:raise ValueError('请复制一个部位')
        data={**data,**{k:data['parts'][0][k] for k in ('part_id','owner_id','uid')}}
    st=state(sc)
    if data.get('lineage_id')==st['lineage_id']:return resolve(sc,data)
    parent=st.get('based_on',{})
    if (not parent or not parent.get('blend_sha256') or
        any(data.get(k)!=parent[k] for k in (*IDENTITY,'version','blend_sha256'))):
        raise ValueError('部位引用与试改来源不是同一版，保留现场')
    snap=snapshot(sc,st)
    version=checksum([identity(parent),st['p'],snap['parts'],snap['scene']])
    if version!=parent['version'] or st['revision']!=parent['revision']:
        raise ValueError('试改内容已变，请在当前稿重新点选')
    return resolve(sc,dict(data,**identity(st),version=snap['version']),snap)


def setup_preferences():
    prefs=bpy.context.preferences
    prefs.filepaths.file_preview_type='NONE'
    prefs.filepaths.save_version=0
    prefs.filepaths.use_auto_save_temporary_files=False
    prefs.use_preferences_save=False
    prefs.view.show_splash=False
    prefs.filepaths.temporary_directory=os.environ.get('TEMP','')


def initialize(p):
    if not bpy.app.background or bpy.data.filepath:
        raise ValueError('新建只允许在独立、未打开其他工程的后台进程')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    setup_preferences()
    sc=bpy.context.scene
    sc.name='听潮 · 临水茶铺' if p['code']=='A' else '风帆 · 深廊茶铺'
    st=dict(format=FORMAT,project_id='inlet-tea-'+p['code'],instance_id='waterside-'+p['code'],
            lineage_id=uuid4().hex,revision=1,p=p,registry={},stock={},history=[],commands={},
            selected='gate.jamb.L',last='从构思建起整店',manual={},roof_hidden={})
    sc['s4_lineage']=st['lineage_id']
    bindings={};obs={}
    rows=model(p)
    for key,r in rows.items():
        ob=studio.make_obj(r)
        studio.collection(sc,r['g']).objects.link(ob)
        register(ob,st,key,bindings)
        obs[key]=ob
    sc['s4_bindings']=bindings
    studio.setup(sc,p)
    sc['s4_rig']={('机位.'+o['s4_cam'] if 's4_cam' in o else '光源.'+o['s4_light']):o
                  for o in sc.objects if 's4_cam' in o or 's4_light' in o}
    store(sc,st)
    studio.focus(sc,'main',obs[st['selected']],setup=True)
    snap=snapshot(sc,st,obs)
    for k,r in snap['parts'].items():
        st['stock'][k]={f:r[f] for f in RELATIVE}
    st['base_recipe']=checksum(rows)
    st['rig_stock']=snap['scene']['rig']
    store(sc,st)
    return sc


def check_source(guard):
    if guard is None:return
    p,sha=guard
    f=check_path(p,roots=FOLDERS,file=True)
    if digest(f.read_bytes())!=sha:raise ValueError('磁盘上的来源刚被修改，已保留现场，未写出')


def save_as(sc,path,guard=None):
    """只发往从未存在的文件，原件和上一个可用版本不参与任何交换。"""
    state(sc)
    setup_preferences()
    target=check_path(path,new=True,roots=FOLDERS)
    if target.suffix.lower()!='.blend':raise ValueError('仅保存为 .blend')
    check_images(target)
    check_source(guard)
    target.parent.mkdir(parents=True,exist_ok=True)
    return _save_checked(target,guard)


def check_images(target):
    for image in bpy.data.images:
        if image.users and image.source in {'FILE','GENERATED'} and image.is_dirty:
            raise ValueError('存在尚未保存的手绘像素，请在工作副本内保存并打包。'+image.name)
        if image.source=='FILE' and image.users and not image.packed_file:
            if image.filepath.startswith('//') and target.parent!=Path(bpy.data.filepath).parent:
                raise ValueError('另存位置会改变相对贴图指向。请先在工作副本内打包图片。'+image.name)
            check_path(bpy.path.abspath(image.filepath,library=image.library),roots=FOLDERS,file=True)


def _save_checked(target,guard):
    tmp=check_path(target.with_name('待核对-'+uuid4().hex+'.blend'),new=True,roots=FOLDERS)
    try:
        code=bpy.ops.wm.save_as_mainfile(filepath=str(tmp),copy=True,compress=True,
                                         check_existing=True,relative_remap=False)
        if code!={'FINISHED'} or not tmp.is_file():raise RuntimeError('Blender 未完成另存')
        h=digest(tmp.read_bytes())
        check_source(guard)
        check_path(target,new=True,roots=FOLDERS)
        if os.name=='nt':tmp.rename(target)
        else:
            os.link(tmp,target)
            tmp.unlink()
        return dict(path=str(target),sha256=h,size=target.stat().st_size)
    finally:
        if tmp.is_file() and tmp.resolve()==tmp:tmp.unlink()


def view_report(sc):
    st=state(sc);obs=objects(sc,st);snap=snapshot(sc,st,obs)
    active=bpy.context.view_layer.objects.active
    active_id=active.get('s4_id') if active else None
    return dict(**identity(st),version=snap['version'],geometry_digest=snap['geometry_digest'],
        p=st['p'],count=len(obs),view=sc['s4_view'],last=st['last'],
        selected=reference(sc,st['selected'],snap),manual=difference(st['stock'],snap['parts'],RELATIVE),
        active=reference(sc,active_id,snap) if active_id in obs else None,
        selected_now=[o['s4_id'] for o in bpy.context.selected_objects if o.get('s4_id') in obs],
        adopted=list(st['manual']),locks={k:v['lock'] for k,v in snap['parts'].items() if v['lock']},
        history=st['history'],hidden=[k for k,r in snap['parts'].items() if r['hidden']],
        native={k:r['asset'] for k,r in snap['parts'].items() if r['asset']},in_game_verified=False)
