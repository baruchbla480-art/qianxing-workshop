"""把 Pascal 求值结果转换成工坊装配。全部部件共用手搭装配的身份映射、保护和撤销。"""
from copy import deepcopy
from mathutils import Matrix, Vector
import numpy as np

from ...project import assembly, live, patch, rebuild, scene_lights, transaction as tx
from ...project.fingerprint import _digest
from ...project.schema import PartRecord, new_uid
from . import controls, mesh


def member_uid(root, ref):
    return 'member_' + _digest([root, ref])[:24]


def _instance(shape):
    return shape['id'].rsplit(':', 1)[0]


def _size(xyz):
    return [xyz[0], xyz[2], xyz[1]]


def _transform(matrix, scale):
    return patch.decompose(matrix, scale)


def _surface_metadata(recipe, ev, pose, mount):
    ref = recipe.get('mounting', {}).get('reference')
    support = {}
    offset = Vector((0., 0., 0.))
    if ref and mount:
        base = next(s for s in ev['surfaces'] if s['id'] == ref)
        offset = Vector(mesh.point(base['position']))
    for s, transform in zip(ev['surfaces'], pose['surfaces']):
        mat = mesh.pose_matrix(transform)
        pos = mat.translation - offset
        u = mat.col[0].xyz
        v = mat.col[1].xyz
        support['support:' + s['id']] = dict(recipe_surface=True, label=s['label'], position=list(pos),
                normal=mesh.point(s['normal']), size=s['size'], u=list(u), v=list(v), mounting=s['id'] == ref)
    if not ref:
        support['mount:floor'] = dict(recipe_surface=True, mounting=True, label='落地面',
                                      position=[0., 0., 0.], normal=[0., 0., -1.], u=[1., 0., 0.], v=[0., 1., 0.])
    return support, offset


def update_root(root, upcoming):
    """刷新配方派生的台面。已有拼接关系交给 check_edges 复核，用户接口原封保留。"""
    merged = {k: deepcopy(v) for k, v in root.anchors.items() if not v.get('recipe_surface')}
    for key, old in root.anchors.items():
        if old.get('recipe_surface') and key not in upcoming.anchors and old.get('mate'):
            raise ValueError(f'{root.name} 的 {key} 仍有连接，请先拆开再移除台面')
    for key, fresh in upcoming.anchors.items():
        if key in merged:
            raise ValueError(f'已有同名手搭接口 {key}，请先改名')
        merged[key] = deepcopy(fresh)
        mate = root.anchors.get(key, {}).get('mate')
        if mate:
            merged[key]['mate'] = deepcopy(mate)
    root.anchors = merged
    for key in ('assembly_values', 'assembly_size', 'qx_recipe_info'):
        root.params[key] = deepcopy(upcoming.params[key])


def _emissive(ep, shape):
    sources = [x for x in ep['lights'] if x.get('emissiveSlot') == shape['slot']]
    if not sources:
        return None
    direct = next((x for x in sources if x['id'] == _instance(shape)), sources[0])
    return dict(color=direct['color'], intensity=direct['intensity'], light=direct['id'], slot=shape['slot'])


def generate(doc, row, values=None):
    key = patch.asset_id(row)
    definition = doc.definitions[key]
    recipe = definition['recipe']
    values = controls.normalize(definition, values or {})
    uid = row.get('id') or new_uid('recipe')
    group = row.get('group') or recipe['name']
    spec = dict(kind='empty_host', id=uid, name=row.get('name') or recipe['name'], group=group,
                position=row.get('position', [0., 0., 0.]), rotation=row.get('rotation', [0., 0., 0.]),
                scale=row.get('scale', [1., 1., 1.]), model_visible=False, collision=False,
                params=dict(qx_tree='ASSEMBLY', qx_root_kind='EMPTY', qx_recipe_root=True, definition=key))
    root = tx.new_part(spec)
    compiled = controls.evaluate(definition, values, scale=root.scale, build=True, uid=uid)
    ev, pose = compiled['evaluation'], compiled['pose']
    root.anchors, offset = _surface_metadata(recipe, ev, pose, values.get('@mount', False))
    world = tx.transform(root) @ Matrix.Translation(-offset)
    info = dict(evaluation=ev, pivots=pose['pivots'], timeline=pose['timeline'],
                mounting=recipe.get('mounting', dict(attachTo='floor', reference='mount:floor')),
                offset=list(offset), meshes=len(compiled['meshes']), lights=len(ev['lights']))
    root.params.update(assembly_values={**ev['parameters'], **values},
                       assembly_size=_size(ev['dimensions']), qx_recipe_info=info)
    parts = {uid: root}
    specs = {p['id']: p for p in recipe['parts']}
    slots = {s['id']: s for s in recipe['slots']}
    names = {p['id']: values.get('@labels', {}).get(p['id'], p['label']) for p in specs.values()}
    motion = {m['id']: m for m in ev['motions']}
    hosts = {}

    def host(instance):
        if instance in hosts:
            return hosts[instance]
        part_id, ordinal = instance.rsplit(':', 1)
        p = specs[part_id]
        parent = host(p['parent'] + ':' + ordinal) if p.get('parent') else root
        mid = ev['motionGroupByInstance'].get(instance)
        matrix = world.copy()
        if mid and mid in pose['transforms']:
            matrix = matrix @ mesh.pose_matrix(pose['transforms'][mid])
            pivot = pose['pivots'][mid]
            # 轴放在父关节已带动的位置，拖动空物体时仍能绕正确的支点转。
            matrix.translation = world @ Vector(mesh.point(pivot['position']))
        ref = 'part:' + instance
        fields = dict(component_ref=ref, recipe_instance=instance, recipe_part=part_id)
        if mid:
            fields['recipe_motion'] = motion[mid]
        ob = tx.new_part(dict(id=member_uid(uid, ref), kind='empty_host',
            name=f"{names[part_id]} · {int(ordinal) + 1}", model_visible=False, collision=False,
            parent=parent.uid, group=group, role=part_id, params=fields, **_transform(matrix, root.scale)))
        parts[ob.uid] = hosts[instance] = ob
        return ob

    for i, shape in enumerate(ev['shapes']):
        instance = _instance(shape)
        parent = host(instance)
        ref = shape['id']
        slot = slots[shape['slot']]
        kind = compiled['kinds'][i]
        matrix = world @ mesh.pose_matrix(pose['shapes'][i])
        transformed = _transform(matrix, root.scale)
        params = dict(component_ref=ref, recipe_part=shape['partId'], recipe_shape=ref,
                      recipe_primitive=shape['primitive'], recipe_finish=slot.get('finish', ''))
        emission = _emissive(ev, shape)
        if emission:
            params['recipe_emission'] = emission
        display = names[shape['partId']] + ' · ' + ref.rsplit(':', 1)[1]
        if instance.rsplit(':', 1)[1] != '0':
            display += ' · ' + str(int(instance.rsplit(':', 1)[1]) + 1)
        spec = dict(id=member_uid(uid, ref), name=display, parent=parent.uid, group=group, role=shape['partId'],
                    material_slot=shape['slot'], color=values.get('@colors', {}).get(shape['slot'], slot['color']),
                    collision=True, params=params, position=transformed['position'], rotation=transformed['rotation'])
        if slot.get('finish') == 'metal':
            spec.update(metallic=85, smoothness=65)
        size = _size(shape['size'])
        if kind:
            part = tx.new_part(dict(spec, kind=kind, size=size))
            tx.edit(part, dict(scale=[a * b for a, b in zip(part.scale, transformed['scale'])]))
        else:
            params['recipe_mesh'] = mesh.encode(compiled['meshes'][ref], pose['rest'][i])
            part = PartRecord(spec['id'], display, 'recipe_mesh', shape=shape['primitive'], prefab_id=None, size=size)
            tx.edit(part, dict(spec, scale=transformed['scale']))
        parts[part.uid] = part

    for src, position in zip(ev['lights'], pose['lights']):
        parent = host(src['id'])
        ref = 'light:' + src['id']
        world_pos = world @ Vector(mesh.point(position))
        light = scene_lights.resource(dict(cmd='light', id=member_uid(uid, ref), name=names[src['partId']] + ' · 灯',
            group=group, kind='point', position=list(world_pos), radius=src['distance'], intensity=src['intensity'],
            color=src['color']))
        light.parent_uid = parent.uid
        light.params.update(component_ref=ref, recipe_part=src['partId'], recipe_light=src['id'],
                            emissive_slot=src.get('emissiveSlot', ''))
        parts[light.uid] = light
    assembly.remap_components(parts, uid)
    for part in parts.values():
        if part.uid != uid:
            part.generated_baseline = rebuild.snapshot(part)
    return root, parts


def find_root(doc, uid):
    root = tx.by_id(doc, uid)
    seen = set()
    while root.parent_uid and not root.params.get('qx_recipe_root'):
        if root.uid in seen:
            raise ValueError('父部件成环')
        seen.add(root.uid)
        root = tx.by_id(doc, root.parent_uid)
    if not root.params.get('qx_recipe_root'):
        raise ValueError('请选中参数配方或其中的一件')
    return root


def mount(work, root, r):
    reference = next(k for k, v in root.anchors.items() if v.get('mounting'))
    pos = Vector(tx.vec3(r.get('position', [0., 0., 0.]), '安装位置'))
    if 'normal' in r:
        target = Vector(tx.vec3(r['normal'], '安装面外法线'))
        if target.length < 1.e-7:
            raise ValueError('安装面方向不能是零')
        current = rebuild.direction(root, reference)
        rot = current.rotation_difference(-target.normalized())
        matrix = rot.to_matrix().to_4x4() @ tx.transform(root)
        tx.edit(root, _transform(matrix, root.scale))
    tx.edit(root, dict(translate=list(pos - rebuild.point(root, reference))))
    return dict(root=root.uid, reference=reference, position=list(rebuild.point(root, reference)))


def place_on_surface(before, work, obs, root, request):
    """按编辑后物体的实际顶点投影落在台面上，检查整个投影能否放下。"""
    import bpy
    name = request.get('surface')
    key = name if str(name).startswith('support:') else 'support:' + str(name)
    data = rebuild.socket_params(root, key)
    if not data.get('recipe_surface') or data.get('mounting'):
        raise ValueError('请选择可放物体的台面')
    target = tx.by_id(work, request.get('item'))
    if target.uid == root.uid or target.uid not in obs:
        raise ValueError('请选择另一件摆件')
    branch = set()
    queue = [target.uid]
    while queue:
        k = queue.pop()
        if k in branch:
            raise ValueError('父子关系有循环')
        branch.add(k)
        queue.extend(p.uid for p in work.active_parts() if p.parent_uid == k)
    if root.uid in branch:
        raise ValueError('台面不能托住自己的上级')
    graph = bpy.context.evaluated_depsgraph_get()
    xyz = []
    for k in branch:
        ob = obs.get(k)
        if not ob or ob.type not in {'MESH', 'CURVE', 'FONT', 'SURFACE'}:
            continue
        evaluated = ob.evaluated_get(graph)
        data_mesh = evaluated.to_mesh()
        try:
            if data_mesh is not None and data_mesh.vertices:
                pts = np.empty(3 * len(data_mesh.vertices), np.float32)
                data_mesh.vertices.foreach_get('co', pts)
                matrix = np.asarray(evaluated.matrix_world)
                xyz.append(pts.reshape((-1, 3)) @ matrix[:3, :3].T + matrix[:3, 3])
        finally:
            evaluated.to_mesh_clear()
    if not xyz:
        raise ValueError('摆件没有可测的网格')
    world = tx.transform(root).to_3x3()
    u, v = (world @ Vector(data[k]) for k in ('u', 'v'))
    normal = rebuild.direction(root, key)
    basis = np.column_stack((u, v, normal))
    pts = np.vstack(xyz) @ np.linalg.inv(basis).T
    low, high = pts.min(axis=0), pts.max(axis=0)
    offset = request.get('offset', [0., 0.])
    if not isinstance(offset, (tuple, list)) or len(offset) != 2:
        raise ValueError('台面偏移应为两个数')
    offset = np.array(tx.vec3([*offset, 0.], '台面偏移')[:2])
    excess = (high - low)[:2] + 2 * np.abs(offset) - data['size']
    if np.any(excess > 1.e-6):
        from ...project.limits import LimitError
        raise LimitError(f'{target.name} 的投影超出台面 {1000 * max(excess):.6g} 毫米',
                         dict(max_size=data['size'], requested=(high - low)[:2].tolist()),
                         ['请缩小摆件、旋转或减小偏移'], object_id=target.uid)
    origin = np.asarray(rebuild.point(root, key))
    center = (low + high) / 2
    delta = origin + basis @ [offset[0] - center[0], offset[1] - center[1], -low[2]]
    tx.edit(target, dict(translate=delta.tolist()))
    tx.move_descendants(before, work)
    return dict(root=root.uid, placed=target.uid, surface=name, translation=delta.tolist())
