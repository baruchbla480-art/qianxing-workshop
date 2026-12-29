"""把自由件捕获到当前 .blend 的独立数据块。不存在的快照一律拒用。"""
from copy import deepcopy
import re
import bpy
import numpy as np
from ..project import transaction as tx
from ..project.schema import new_uid,PartRecord
from ..project.fingerprint import _digest
from . import surgery

def required(p,ob):
    if p.source_meta.get('uncertain'):raise ValueError(p.name+' 的来源需要先核对')
    if p.kind=='group':return False
    if ob.type not in ('MESH','CURVE','SURFACE','FONT'):
        raise ValueError(p.name+' 不是可重复搭建的实物')
    return (p.kind not in ('native','primitive') or bool(ob.modifiers)
            or p.mesh_digest!=p.source_meta.get('canonical_mesh') or 'materials' in p.manual_override_fields)

def reference(part,ob):
    source=part.source_meta
    token='qxmesh:'+new_uid('piece')
    # 只缓存稳定的来源编号，网格、UV、材质与修改器由原生数据块完整保留。
    info=dict(uid=part.uid,mesh=part.mesh_digest,materials=source.get('observed',{}).get('materials'),
              modifiers=source.get('observed',{}).get('modifiers'),
              size=(np.asarray(part.size)/np.abs(part.scale)).tolist())
    if ob.type=='MESH':
        info['origins']=surgery.origins(part,ob.data)
    if source.get('form'):info['form']=deepcopy(source['form'])
    return token,info

def check_inputs(ob,selected):
    for mod in ob.modifiers:
        for prop in mod.bl_rna.properties:
            if prop.type!='POINTER' or prop.is_readonly:continue
            target=getattr(mod,prop.identifier,None)
            if isinstance(target,bpy.types.Object) and target.get('qx_id') not in selected:
                raise ValueError(f'{ob.name} 的修改器依赖 {target.name}，请将它一起存入组合')

def _key(token):
    if not isinstance(token,str) or not re.fullmatch(r'qxmesh:piece_[0-9a-f]{12}',token):raise ValueError('组合快照编号错误')
    return 'qx_swap_'+token[7:]+'_sample'

def data(token):
    ob=bpy.context.scene.get(_key(token))
    if not isinstance(ob,bpy.types.Object) or ob.get('qx_sample')!=token or ob.users_scene:
        raise ValueError('组合快照缺失或被改动，请从原工程恢复 '+str(token))
    return ob

def _clone(ob):
    copy=ob.copy()
    copy.data=ob.data.copy()
    copy.parent=None
    # 材质槽和节点独立，保留原图与外部登记关系。
    palette={}
    for s in copy.material_slots:
        mat=s.material
        if mat is None:continue
        if mat not in palette:palette[mat]=mat.copy()
        s.link='DATA'
        s.material=palette[mat]
    return copy

def capture_assets(scene,old,work,obs):
    for key,d in work.definitions.items():
        if d==old.definitions.get(key):continue
        for token,entry in d.get('captured',{}).items():
            prop=_key(token)
            if prop in scene:
                data(token)
                continue
            src=tx.by_id(old,entry['uid'])
            actual=reference(src,obs[src.uid])[1]
            if _digest(actual)!=_digest(entry):raise ValueError('存组合前原件已改动，请重新选择')
            sample=_clone(obs[src.uid])
            sample['qx_sample']=token
            import json
            sample['qx_record']=json.dumps(actual,ensure_ascii=False,separators=(',',':'))
            if 'qx_id' in sample:del sample['qx_id']
            sample.name='组合底稿 · '+sample.name
            if sample.type=='MESH':surgery.stamp(sample.data)
            scene[prop]=sample
            if sample.type!='MESH' or sample.modifiers:
                graph=bpy.context.evaluated_depsgraph_get()
                ev=obs[src.uid].evaluated_get(graph)
                scene[prop[:-6]+'mesh']=bpy.data.meshes.new_from_object(ev,depsgraph=graph)

def points(token):
    ob=data(token)
    mesh=(ob.data if ob.type=='MESH' and not ob.modifiers
          else bpy.context.scene.get(_key(token)[:-6]+'mesh'))
    if not isinstance(mesh,bpy.types.Mesh):raise ValueError('组合的求值网格丢失，请从原件重新存入')
    return np.asarray([list(v.co) for v in mesh.vertices])

def instantiate(part):
    sample=data(part.source_meta['collection_sample'])
    ob=_clone(sample)
    del ob['qx_sample']
    ob.name=part.name
    return ob

def remap_modifiers(work,obs,added):
    # 父子与同一组合的布尔刀具、镜像中心等引用指向新实例。
    groups={}
    for uid,ob in added.items():
        p=work.parts[uid]
        if not p.params.get('component_ref'):continue
        root=p
        while root.parent_uid in work.parts and root.params.get('component_ref'):
            root=work.parts[root.parent_uid]
            if root.params.get('definition'):break
        groups.setdefault(root.uid,[]).append(ob)
    for group in groups.values():
        # 第一次展开时修改器指向存组合的原件。再复制整组时它指向上一个实例内的刀具。
        # 历史恢复可能已经指向本实例，不能拿另一个实例中同名的成员替换它。
        captured={work.parts[o['qx_id']].params['component_ref']:o for o in group}
        cloned={work.parts[o['qx_id']].cloned_from_uid:o for o in group if work.parts[o['qx_id']].cloned_from_uid}
        for ob in group:
            p=work.parts[ob['qx_id']]
            if not p.source_meta.get('collection_sample'):continue
            targets=cloned if p.cloned_from_uid else captured
            for mod in ob.modifiers:
                for prop in mod.bl_rna.properties:
                    if prop.type!='POINTER' or prop.is_readonly:continue
                    target=getattr(mod,prop.identifier,None)
                    if not isinstance(target,bpy.types.Object) or target in group:continue
                    key=target.get('qx_id')
                    if key not in targets:raise ValueError(f'{ob.name} 的修改器引用了组合外的 {target.name}，请一起存入')
                    setattr(mod,prop.identifier,targets[key])

def member(token,request):
    ob=data(token)
    import json
    item=json.loads(ob['qx_record'])
    meta=dict(collection_sample=token,face_owner=item['uid'])
    if item.get('origins'):meta['face_origins']=item['origins']
    if item.get('form'):meta['form']=item['form']
    p=PartRecord(request.get('id') or new_uid(),request.get('name') or ob.name,'manual',
                 shape=None,prefab_id=None,size=item['size'],source_meta=meta)
    tx.edit(p,request)
    return p
