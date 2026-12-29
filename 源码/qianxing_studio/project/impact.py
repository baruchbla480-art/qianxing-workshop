"""分别核实命令和 Blender 的实际求值。原始记录里没有的联动也必须经过同一次授权。"""
from copy import deepcopy

import bpy

from . import live, transaction
from .fingerprint import _digest
from .undo import _lock_aspect_for_path


def _outside(uid, *, indirect):
    from .trials import current
    scope = current()
    return scope and (uid not in scope['ids'] or (indirect and uid in scope.get('faces', {})))


def _allow(part, fields, *, indirect):
    for path in fields:
        transaction.allowed(part, path)
    if _outside(part.uid, indirect=indirect):
        raise ValueError(f'改动会影响作者指定范围外的 {part.name}（{part.uid} · {"、".join(fields)}），请先核对影响范围')


def _dependencies(obs, changed):
    """用 Blender 自身的反向引用找到删除后仍会被使用的对象，包括嵌套节点、集合和驱动。"""
    if not changed:
        return {}
    users = bpy.data.user_map()
    keys = {ob: uid for uid, ob in obs.items()}
    pending = [obs[k] for k in changed if k in obs]
    seen = set(pending)
    owners = {}
    while pending:
        source = pending.pop()
        for owner in users.get(source, ()):
            if owner in seen:
                continue
            seen.add(owner)
            if isinstance(owner, bpy.types.Object):
                if owner in keys:
                    owners[keys[owner]] = source
                elif owner.users_scene and not owner.get('qx_preview') and not owner.get('qx_helper'):
                    raise ValueError(f'改动会影响另一场景的 {owner.name}，请先把共用控制件独立复制')
            elif not isinstance(owner, (bpy.types.Collection, bpy.types.NodeTree, bpy.types.Material,
                                        bpy.types.Texture, bpy.types.Curve, bpy.types.Mesh,
                                        bpy.types.Key, bpy.types.Camera, bpy.types.Light, bpy.types.Armature)):
                continue
            pending.append(owner)
    return owners


def _targets(changes):
    return {c['uid'] for c in changes if c['uid'] != '@project'
            and c.get('path', '').split('.')[0] not in ('locks', 'lock_owners')}


def _dependent(o):
    return (o.parent or o.modifiers or o.constraints or o.animation_data or o.instance_type != 'NONE'
            or (o.data and (o.data.users > 1 or getattr(o.data, 'animation_data', None)))
            or o.type in ('CURVE', 'FONT', 'SURFACE'))


def _snapshot(doc, obs, keys):
    """原始绑定与沙箱各自前后比较，避免复制时重新命名、求值时序造成假差异。"""
    if not keys:
        return {}
    bpy.context.view_layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    cache = {}
    result = {}
    instances = {}
    if any(obs[k].instance_type != 'NONE' or any(m.type == 'NODES' for m in obs[k].modifiers) for k in keys):
        for inst in graph.object_instances:
            if not inst.is_instance or not inst.parent:
                continue
            owner = inst.parent.original.get('qx_id')
            if owner in keys:
                src = inst.object
                mesh = None
                if src.type == 'MESH':
                    ptr = ('inst', src.data.as_pointer())
                    if ptr not in cache:
                        cache[ptr] = live._mesh_digest(src.data)
                    mesh = cache[ptr]
                instances.setdefault(owner, []).append([src.original.get('qx_id'), mesh, list(map(list, inst.matrix_world)),
                                                       [live._material_digest(s.material, cache) for s in src.material_slots]])
    for k in keys:
        row, detail = live.observe(obs[k], graph, cache, doc.parts[k])
        result[k] = dict(location=row['location'], rotation_euler=row['rotation_euler'], scale=row['scale'],
                         size=row['size'], matrix=detail['matrix'], mesh_digest=detail['mesh'],
                         material_slot=detail['materials'], color=(detail['mat_color'], detail['object_color']),
                         instances=_digest(instances[k]) if k in instances else None)
    return result


def start(doc, work, obs, changes):
    changed = _targets(changes)
    if not changed:
        return {}
    gone = {c['uid'] for c in changes if c['change_kind'] == 'delete_part'}
    for k in changed & obs.keys():
        if len(obs[k].users_scene) > 1:
            raise ValueError(f'{obs[k].name} 跨场景共用，改动会影响另一份稿件，请先独立复制')
    # 建立权限校验的观察集。直接改动的属性外，锁定件和范围外的件全部核对。
    # 未加锁的依赖也计入结果，避免下一次读取把本次联动误记成作者手改。
    watched = {k for k, o in obs.items() if k in doc.parts and k not in gone and (
        any(doc.parts[k].locks.values()) or _outside(k, indirect=True) or _dependent(o))}
    if gone:
        for k, source in _dependencies(obs, gone).items():
            if k in work.parts and obs[k].parent == source and work.parts[k].parent_uid not in gone:
                continue  # 同批换父件，不留下旧引用。
            if k not in gone:
                raise ValueError(f'{doc.parts[k].name}（{k}）仍引用待删除的控制件，请先解除依赖或连同使用方一起处理')
    if changed & obs.keys():
        layer = bpy.context.view_layer
        for k, source in _dependencies(obs, changed).items():
            if k in gone:
                continue
            watched.add(k)
            ob = obs[k]
            if ob.name not in layer.objects or ob.hide_viewport or ob.evaluated_get(bpy.context.evaluated_depsgraph_get()) == ob:
                _allow(doc.parts[k], ['mesh_digest', 'location', 'rotation_euler', 'size', 'material_slot', 'appearance.color'], indirect=True)
            if isinstance(source, bpy.types.Material):
                _allow(doc.parts[k], ['material_slot', 'appearance.color'], indirect=True)
            if any(m.show_render and not m.show_viewport for m in ob.modifiers):
                _allow(doc.parts[k], ['mesh_digest', 'size'], indirect=True)
    from . import face_guard
    restricted=face_guard.limits(doc,work,changed)
    initial=_snapshot(doc,obs,watched | restricted.keys())
    for key,faces in restricted.items():
        initial[key]['protected_faces']=(faces,face_guard.observe(obs[key],faces))
    return initial


def finish(doc, work, result, groups, initial):
    after = _snapshot(work, result, initial.keys())
    indirect = {}
    for k, old in initial.items():
        new = after[k]
        if 'protected_faces' in old:
            from . import face_guard
            allowed,protected=old['protected_faces']
            if protected is not None and (old['instances']!=new['instances'] or
                    protected!=face_guard.observe(result[k],allowed)):
                raise ValueError(f'{doc.parts[k].name}（{k}）修改器求值后会影响选区外的面，请先核对选面和联动范围')
        fields = [path for path in ('location', 'rotation_euler', 'size', 'scale', 'mesh_digest')
                  if not live.same(old[path], new[path])]
        if old['instances'] != new['instances']:
            fields.append('mesh_digest')
        if old['matrix'] != new['matrix'] and not any(p in fields for p in ('location', 'rotation_euler', 'scale')):
            fields.append('mesh_digest')  # 斜切可能保持三个分解量不变。
        if old['color'] != new['color']:
            fields.append('appearance.color')
        if old['material_slot'] != new['material_slot']:
            # 颜色单独受锁。换颜色产生的同内容材质副本，不能误判为请求改金属度。
            if k not in groups or 'appearance' not in groups[k] or old['color'] == new['color']:
                fields.append('material_slot')
        if not fields:
            continue
        _allow(doc.parts[k], fields, indirect=k not in groups)
        if k not in groups:
            indirect[k] = sorted({_lock_aspect_for_path(p) for p in fields})
    return indirect


def preview(doc, work, changes):
    """预演只在有潜在跨件或锁影响时排练。正式写入仍会再次核实，不信任提案缓存。"""
    from . import trials
    from ..commands import factory
    if not _targets(changes):
        return {}
    obs = dict(bpy.context.scene.get(live.LINKS, {}))
    if not any(_dependent(o) or any(doc.parts[k].locks.values()) or _outside(k, indirect=True)
               for k, o in obs.items() if k in doc.parts):
        return {}
    # 跨场景写入不能在副本上显现，先检查原绑定。
    start(doc,work,obs,changes)
    planned = deepcopy(work)
    with trials.sandbox(doc, obs) as copies:
        transaction.apply(doc, planned, copies, changes, factory)
        return planned._achieved.get('indirect', {})
