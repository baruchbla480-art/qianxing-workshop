"""恢复手改数据所需的 Blender 库。只在原件内容变化时追加，未变的共用一份。
来源为自家 stage3_car.identity 与 stage4.live 实物指纹，按当前 Blender 5.3 库读写实现。
"""
from __future__ import annotations
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path
from uuid import uuid4
import os
import bpy
from . import archive as store
from .sources import images_ready
from ..fingerprint import _digest
from .. import live
from ...config import history_file
from ...protocol.files import publish

def needs_blob(p,ob):
    if p.kind not in ('primitive','native','group','proxy','environment','light'):return True
    if len(ob.modifiers) or len(ob.constraints) or ob.animation_data or ob.library:return True
    if p.kind in ('native','primitive') and p.source_meta.get('canonical_mesh')!=p.mesh_digest:return True
    if set(p.manual_override_fields)&{'mesh','materials','modifiers','observed'}:return True
    if ob.type=='LIGHT' and (ob.data.type not in ('POINT','SPOT') or ob.data.node_tree):return True
    if any(ob.delta_location) or any(ob.delta_rotation_euler) or tuple(ob.delta_scale)!=(1.,1.,1.):return True
    if tuple(ob.delta_rotation_quaternion)!=(1.,0.,0.,0.):return True
    if ob.type=='MESH' and ob.data.shape_keys:return True
    return False

def signature(p,ob):
    info=p.source_meta.get('observed',{})
    return _digest([p.uid,p.mesh_digest,info.get('materials'),info.get('modifiers'),info.get('lamp'),
                    tuple(ob.delta_location),tuple(ob.delta_rotation_euler),tuple(ob.delta_rotation_quaternion),
                    tuple(ob.delta_scale),ob.type])

def capture(scene,doc,obs):
    old={}
    parent=scene.get(store.HEAD)
    if parent:
        try:old=store.frame(doc.project_uid,parent,scene)['assets']
        except ValueError:
            if store.disk(doc.project_uid,parent,'.json').exists():raise
    answer={}
    changed={}
    for k,ob in obs.items():
        part=doc.parts.get(k)
        if not part or part.state=='deleted_by_user' or not needs_blob(part,ob):continue
        sig=signature(part,ob)
        previous=old.get(k,{})
        if previous.get('signature')==sig and store.disk(doc.project_uid,previous['blob'],'.blend').is_file():
            answer[k]=previous
        else:
            changed[k]=(ob,sig)
    if not changed:return answer
    images_ready()
    if any(ob.mode!='OBJECT' for ob,sig in changed.values()):
        raise ValueError('请先结束编辑、雕刻或拖动，才能完整留存手改的原件')
    folder=store.root(doc.project_uid)/'原件'
    temp=history_file(folder/('待核对_'+uuid4().hex+'.blend'),{'.blend'})
    if temp.parent!=folder:raise ValueError('原件目录有重定向')
    folder.mkdir(parents=True,exist_ok=True)
    try:
        bpy.data.libraries.write(str(temp),{ob for ob,s in changed.values()},path_remap='ABSOLUTE',fake_user=True,compress=True)
        if not temp.is_file() or temp.stat().st_size<12:raise ValueError('原件数据未完整写出')
        with temp.open('rb+') as handle:os.fsync(handle.fileno())
        digest=store.file_sha(temp)
        dest=store.disk(doc.project_uid,digest,'.blend')
        if not dest.exists():
            try:publish(temp,dest,False,backup=False)
            except FileExistsError:
                if not dest.is_file():raise
        if store.file_sha(dest)!=digest:raise ValueError('写盘后原件数据不一致')
    finally:
        if temp.is_file():temp.unlink()
    for k,(ob,sig) in changed.items():
        answer[k]=dict(name=ob.name,blob=digest,signature=sig)
    return answer

def edge_order(scene,doc,obs,raw_objects):
    """记录每种规范网格的一份边序。Blender 并行分桶能改变边的序号。"""
    from array import array
    import zlib
    order={}
    old={}
    head=scene.get(store.HEAD)
    if head:
        try:old=store.frame(doc.project_uid,head,scene).get('edges',{})
        except ValueError:
            if store.disk(doc.project_uid,head,'.json').exists():raise
    for uid,ob in obs.items():
        if ob.type!='MESH' or uid in raw_objects:continue
        p=doc.parts[uid]
        key=p.mesh_digest
        if not key or key in order:continue
        if key in old and store.disk(doc.project_uid,old[key],'.z').is_file():
            order[key]=old[key]
            continue
        buf=array('i',[0])*(2*len(ob.data.edges))
        ob.data.edges.foreach_get('vertices',buf)
        order[key]=store.publish(doc.project_uid,zlib.compress(buf,3),'.z')
    return order

def with_edges(factory,project,meta,scene):
    import bmesh
    import zlib
    from array import array
    from ..fingerprint import _mesh_digest
    tables=meta.get('edges',{})
    def build(p):
        ob=factory(p)
        if ob.type!='MESH' or p.mesh_digest not in tables:return ob
        me=ob.data
        if _mesh_digest(me,me)==p.mesh_digest:return ob
        raw=zlib.decompress(store.fetch(project,tables[p.mesh_digest],'.z',scene))
        buf=array('i')
        buf.frombytes(raw)
        rank={e:i for i,e in enumerate(zip(buf[::2],buf[1::2]))}
        if len(rank)!=len(me.edges) or any(tuple(e.vertices) not in rank for e in me.edges):
            raise ValueError('恢复件的实际拓扑与记录不同，已停止 '+p.name)
        bm=bmesh.new()
        try:
            bm.from_mesh(me)
            bm.verts.index_update()
            bm.edges.sort(key=lambda e:rank[tuple(v.index for v in e.verts)])
            bm.edges.index_update()
            bm.to_mesh(me)
        finally:bm.free()
        if _mesh_digest(me,me)!=p.mesh_digest:raise ValueError('恢复后网格不符 '+p.name)
        return ob
    return build

def file_of(project,entry,scene):
    key=entry['blob']
    path=store.disk(project,key,'.blend')
    if not path.exists():
        store.publish(project,store.fetch(project,key,'.blend',scene),'.blend')
    if store.file_sha(path)!=key:raise ValueError('手改原件校验失败，保留当前稿件')
    return path

@contextmanager
def loaded(scene,doc,entries,keep):
    """加载经过验证的独立对象，不按模糊名称绑定。仅清理本次加载且没有被主稿采用的 ID。"""
    groups=defaultdict(dict)
    for k,entry in entries.items():
        groups[file_of(doc.project_uid,entry,scene)][k]=entry['name']
    objects={}
    if not groups:
        yield objects
        return
    old={x.as_pointer() for x in bpy.data.all_ids}
    transient=[]
    try:
        for path,lookup in groups.items():
            with bpy.data.libraries.load(str(path),link=False,relative=False) as (src,dst):
                if any(name not in src.objects for name in lookup.values()):
                    raise ValueError('手改库缺少原件，拒绝用方块代替')
                dst.objects=list(lookup.values())
            for k,ob in zip(lookup,dst.objects):
                if not ob or ob.get('qx_id')!=k:raise ValueError('手改原件身份不一致')
                objects[k]=ob
            transient.extend(x for x in bpy.data.all_ids if x.as_pointer() not in old)
            old.update(x.as_pointer() for x in transient)
        # append 独立本地 ID 后，去掉自动留底库的复用线索。原始用户外链不在此表。
        for item in transient:
            ref=getattr(item,'library_weak_reference',None)
            if item.library is None and ref and ref.filepath and Path(ref.filepath) in groups:
                ref.filepath=''
        yield objects
    finally:
        # 只操作 data.libraries.load 期间生成的 ID。禁止全局 orphan purge。
        retained={ob.as_pointer() for k,ob in objects.items() if k in keep}
        for item in transient:
            try:
                if item.as_pointer() not in retained and item.use_fake_user:
                    item.use_fake_user=False
            except (ReferenceError,RuntimeError):pass
        pool=list(transient)
        while pool:
            orphans=[]
            pending=[]
            for item in pool:
                try:
                    if item.as_pointer() in retained:continue
                    empty_append_lib=(isinstance(item,bpy.types.Library) and not item.users_id and Path(item.filepath) in groups)
                    if item.users==0 or empty_append_lib:orphans.append(item)
                    else:pending.append(item)
                except ReferenceError:pass
            if not orphans:break
            bpy.data.batch_remove(ids=orphans)
            pool=pending

def _save(ob):
    slots=[(sl.link,sl.material) for sl in ob.material_slots]
    return (ob.data,slots,tuple(ob.color),ob.active_material_index,
            tuple(ob.delta_location),tuple(ob.delta_rotation_euler),tuple(ob.delta_rotation_quaternion),tuple(ob.delta_scale),
            tuple(ob.location),tuple(ob.rotation_euler),tuple(ob.rotation_quaternion),tuple(ob.scale),tuple(ob.rotation_axis_angle))

def _set(ob,values,*,basis):
    data,slots,color,index,dl,de,dq,ds,loc,rot,quat,scale,aa=values
    if data is not None:ob.data=data
    for sl,(kind,material) in zip(ob.material_slots,slots):
        sl.link=kind
        sl.material=material
    ob.color=color
    if slots:ob.active_material_index=index
    ob.delta_location,ob.delta_rotation_euler,ob.delta_rotation_quaternion,ob.delta_scale=dl,de,dq,ds
    if basis:ob.location,ob.rotation_euler,ob.rotation_quaternion,ob.scale,ob.rotation_axis_angle=loc,rot,quat,scale,aa

@contextmanager
def swap(scene,work,obs,loaded):
    backups={}
    try:
        for k,source in loaded.items():
            if k not in obs:continue
            current=obs[k]
            if current.library or current.mode!='OBJECT' or current.type!=source.type or len(current.users_scene)>1:
                raise ValueError(f'原件 {current.name} 处于编辑、跨场景或类型变更状态，请另存恢复稿')

            backups[k]=_save(current)
            _set(current,_save(source),basis=False)
        if backups:
            bpy.context.view_layer.update()
            graph=bpy.context.evaluated_depsgraph_get()
            cache={}
            for k in backups:
                expected=work.parts[k].source_meta.get('observed',{})
                _,info=live.observe(obs[k],graph,cache,work.parts[k])
                for field in ('mesh','materials','modifiers'):
                    if info.get(field)!=expected.get(field):
                        raise ValueError(f'{obs[k].name} 的 {field} 与历史不符，已保留手改，请从整份快照另存')
        yield
    except BaseException:
        for k,values in backups.items():_set(obs[k],values,basis=True)
        bpy.context.view_layer.update()
        raise
