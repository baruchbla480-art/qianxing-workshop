"""用户网格替换生成件。目标原点、名字、子件和装配编号保持原样。
自备网格借鉴 GameArchitect vehicles.use_own_vehicle_part 的局部数据变换。
原件直接更新模板。非标准网格使用局部副本，不能冒充可原样导出的白模。
"""
from copy import deepcopy
import numpy as np
import bpy
from mathutils import Matrix
from . import transaction as tx,patch
from .fingerprint import _digest
from .schema import new_uid


def replace(work,obs,r):
    if not r.get('id') or not r.get('source') or r.get('source')==r.get('id'):
        raise ValueError('先选自己的零件，最后选被换掉的目标')
    dst=tx.by_id(work,r['id'])
    src=tx.by_id(work,r['source'])
    if obs[src.uid].type!='MESH' or obs[dst.uid].type!='MESH':raise ValueError('要替换的两件都应是网格')
    if dst.kind not in ('primitive','native') or dst.mesh_digest!=dst.source_meta.get('canonical_mesh'):
        raise ValueError('目标已有手工造型。先保留它，再另选需要替换的生成件')
    if obs[dst.uid].modifiers or obs[dst.uid].data.shape_keys or obs[dst.uid].data.library:
        raise ValueError('目标有形态键、修改器或外链，不可直接替换')
    if dst.link:raise ValueError('先把要独立换件的部分解除联动，保留其他联动副本')
    fit=r.get('fit','bounds')
    if fit not in ('bounds','source','world'):raise ValueError('贴合方式请选择外框、原尺寸或保留世界位置')
    dims=dst.size.copy()
    standard=(fit!='world' and src.kind in ('native','primitive') and src.mesh_digest==src.source_meta.get('canonical_mesh')
              and not set(src.manual_override_fields)&{'materials','modifiers','mesh'})
    if standard:
        patch.change_template(dst,src.prefab_id)
        tx.edit(dst,dict(size=dims if fit=='bounds' else src.size,appearance=deepcopy(src.appearance)))
    else:
        obj=obs[src.uid]
        if obj.mode!='OBJECT' or obj.library:raise ValueError('先在物体模式选取本地网格')
        vertices=patch.points(src)
        if not len(vertices):raise ValueError('自己的零件没有有效顶点')
        minimum,maximum=vertices.min(axis=0),vertices.max(axis=0)
        extents=maximum-minimum
        transform=Matrix.Identity(4)
        if fit=='world':transform=tx.transform(dst).inverted() @ tx.transform(src)
        else:
            if np.any(extents<1.e-7):raise ValueError('平面不能塞进实物外框，可选保留世界位置')
            dim=dims if fit=='bounds' else src.size
            scale=np.asarray(dim)/(np.abs(dst.scale)*extents)
            transform=Matrix.Diagonal((*scale,1.)) @ Matrix.Translation(-(minimum+maximum)*.5)
        local=vertices @ np.asarray(transform)[:3,:3].T+np.asarray(transform)[:3,3]
        dst.size=(np.ptp(local,axis=0)*np.abs(dst.scale)).tolist()
        dst.source_meta['author_mesh']=dict(source=src.uid,signature=_digest(src.to_dict()),token=new_uid('own'),
                                          matrix=[list(r) for r in transform])
        dst.kind='manual'
        dst.shape=dst.prefab_id=None
        dst.appearance=deepcopy(src.appearance)
    dst.params['qx_authored_part']=dict(source=src.uid,fit=fit)
    for child in work.active_parts():
        if child.parent_uid==dst.uid:child.params['keep_world_stamp']=new_uid('hinge')
    return dict(target=dst.uid,source=src.uid,conversion_required=not standard)


def swap(scene,ob,old,new,work,obs):
    previous=old.source_meta.get('author_mesh')
    current=new.source_meta.get('author_mesh')
    info=current or previous
    key='qx_swap_'+info['token']
    before=key+'_old'
    after=key+'_new'
    if not current and before not in scene:raise ValueError('未找到替换前的网格，请从恢复稿取回')
    if current and after not in scene:
        src=work.parts.get(info['source'])
        if not src or _digest(src.to_dict())!=info['signature']:raise ValueError('预演后自备网格已改动，请重新选择')
        source=obs[src.uid]
        graph=bpy.context.evaluated_depsgraph_get()
        ev=source.evaluated_get(graph)
        mesh=bpy.data.meshes.new_from_object(ev,preserve_all_data_layers=True,depsgraph=graph)
        matrix=Matrix(info['matrix'])
        mesh.transform(matrix)
        if matrix.determinant()<0:mesh.flip_normals()
        for i,slot in enumerate(ev.material_slots):
            if i<len(mesh.materials):mesh.materials[i]=slot.material.original if slot.material else None
        scene[before]=ob.data
        scene[after]=mesh
        for i,slot in enumerate(ob.material_slots):
            if slot.link=='OBJECT':scene[key+'_slot_'+str(i)]=slot.material
    ob.data=scene[after if current else before]
    for i,slot in enumerate(ob.material_slots):
        entry=key+'_slot_'+str(i)
        if not current and entry in scene:
            slot.link='OBJECT'
            slot.material=scene[entry]
        elif slot.link=='OBJECT':
            slot.material=None
            slot.link='DATA'
