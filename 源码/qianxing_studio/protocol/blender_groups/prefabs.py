"""GuillermoAM Miliastra-Blender-Toolkit prefabs.py, GPL-3.0, 97402a1e49f1.

Expand whole mirrored pieces and keep every source UID. Native conversion,
local transforms and placement limits go through the shared protocol modules.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
import math

import bpy
from mathutils import Matrix, Vector, Euler
import numpy as np

from .ownership import Hierarchy, export_groups, LEAVES
from .. import math3d as m
from .. import prefabs as authoring
from ..appearance import normalize_appearance
from ..gia_codec import GiaDocument, _preflight
from ..specs import MAX_SCALE_AXIS
from ...project import live
from ...project.fingerprint import _mesh_digest
from ...project.transaction import vec3


def output_settings(spec=None):
    raw = dict(spec or {})
    unit = raw.get('unit_scale', 1.)
    scale = vec3(raw.get('scale', (1.,)*3), "三轴倍率")
    pivot = vec3(raw.get('pivot', (0.,)*3), "输出支点")
    rotation = vec3(raw.get('rotation', (0.,)*3), "输出旋转角度")
    if type(unit) not in (float, int) or not math.isfinite(unit) or unit < .000001 or min(scale) < .000001:
        raise ValueError("每单位米数和三轴倍率都必须至少为 0.000001")
    return dict(unit_scale=unit, scale=scale, pivot=pivot, rotation=rotation)


def output_matrix(settings=None):
    """Blender XYZ, public angles in degrees. Transform = R @ S @ T(-pivot)."""
    if hasattr(settings, 'safe_output'):
        legacy = settings.safe_output
        settings = dict(unit_scale=legacy.unit_scale, scale=list(legacy.scale), pivot=list(legacy.pivot),
                        rotation=list(map(math.degrees, legacy.rotation)))
    spec = output_settings(settings)
    factors = [spec['unit_scale']*v for v in spec['scale']]
    linear = Euler(tuple(map(math.radians, spec['rotation'])), 'XYZ').to_matrix().to_4x4() @ Matrix.Diagonal((*factors, 1))
    transform = linear @ Matrix.Translation(-Vector(spec['pivot']))
    if not np.isfinite(np.asarray(transform)).all():
        raise ValueError("输出变换超出 Blender 可用的数值范围")
    return transform


def world_matrices(obj, graph=None):
    """Expand one ordinary Mirror into complete primitive instances, in Blender axis-mask order."""
    modifiers = [mod for mod in obj.modifiers if mod.show_viewport]
    if any(mod.type != 'MIRROR' for mod in modifiers):
        raise ValueError(f"{obj.name} 有其他生效的修改器。请先保留原件，转一个网格副本。")
    if len(modifiers) > 1:
        raise ValueError(f"{obj.name} 请在一个镜像修改器里勾选需要的轴，或先转网格副本。")
    evaluated = obj.evaluated_get(graph) if graph is not None else obj
    world = evaluated.matrix_world.copy()
    result = [world]
    if not modifiers:
        return result
    mod = modifiers[0]
    if any(mod.use_bisect_axis):
        raise ValueError(f"{obj.name} 的切割式镜像会裁掉一部分网格。请关闭切割或点“转网格副本”。")
    ref = mod.mirror_object
    reference = (ref.evaluated_get(graph) if graph is not None else ref).matrix_world.copy() if ref else world
    if abs(reference.determinant()) < 1e-10:
        raise ValueError(f"{obj.name} 的镜像参考物缩放为零或过小")
    axes = [i for i, enabled in enumerate(mod.use_axis) if enabled]
    inverse = reference.inverted()
    for mask in range(1, 1 << len(axes)):
        signs = [1., 1., 1., 1.]
        for bit, axis in enumerate(axes):
            if mask & (1 << bit):
                signs[axis] = -1.
        result.append(reference @ Matrix.Diagonal(signs) @ inverse @ world)
    return result


def instance_ids(obj, uid):
    """The native axis mask remains stable when a different mirror axis is toggled."""
    yield uid
    mods = [mod for mod in obj.modifiers if mod.show_viewport and mod.type == 'MIRROR']
    if mods:
        axes = [i for i, enabled in enumerate(mods[0].use_axis) if enabled]
        for mask in range(1, 1 << len(axes)):
            suffix = ''.join('XYZ'[axis] for bit, axis in enumerate(axes) if mask & (1 << bit))
            yield f'{uid}~mirror{suffix}'


def _placement(obj, matrix=None, *, symmetric=False):
    if obj.mode != 'OBJECT':
        raise ValueError(f"{obj.name} 请切换到物体模式")
    matrix = matrix if matrix is not None else obj.matrix_world
    columns = [matrix.to_3x3().col[i] for i in range(3)]
    if any(c.length < 1e-7 for c in columns):
        raise ValueError(f"{obj.name} 缩放为零或过小")
    if any(abs(columns[i].normalized().dot(columns[j].normalized())) > 1e-5 for i, j in ((0, 1), (0, 2), (1, 2))):
        raise ValueError(f"{obj.name} 旋转后再做非等比缩放会产生斜切。请改用等比缩放，或先转网格副本。")
    try:
        placement = m.blender_matrix_to_native_trs(matrix, mirror_symmetric_x=symmetric)
    except ValueError as exc:
        if matrix.determinant() < 0 and not symmetric:
            raise ValueError(f"{obj.name} 不是左右对称的原件，镜像后需先转网格副本") from exc
        raise ValueError(f"{obj.name} 变换无法还原，请检查斜切和缩放。{exc}") from exc
    if not all(math.isfinite(v) for values in placement.values() for v in values):
        raise ValueError(f"{obj.name} 变换中有无效数值")
    return placement


def empty_base(settings, objects, graph=None):
    if settings.anchor == 'CUSTOM':
        return Vector(settings.position)
    if settings.anchor != 'BASE':
        raise ValueError("请选择底部正中或自定义位置")
    low, high = None, None
    from ...io.exchange import tx, vertices
    for obj in objects:
        if obj.type == 'EMPTY':
            pts = np.asarray([tuple(obj.matrix_world.translation)])
            matrices = [Matrix.Identity(4)]
        else:
            ev=obj.evaluated_get(graph)
            matrices=[ev.matrix_world]
            mesh=ev.to_mesh()
            try:pts=vertices(mesh)
            finally:ev.to_mesh_clear()
        if not len(pts):
            raise ValueError(f"{obj.name} 没有可用于计算支点的顶点")
        for matrix in matrices:
            world = tx(pts, matrix)
            lo, hi = world.min(axis=0), world.max(axis=0)
            low, high = (lo, hi) if low is None else (np.minimum(lo, low), np.maximum(hi, high))
    if low is None:
        raise ValueError("空组没有可用的底部位置，请指定支点")
    return Vector(((low[0]+high[0])/2, (low[1]+high[1])/2, low[2])) + Vector(settings.position)


def uniform_scale(scale, label):
    values = vec3(tuple(scale), f"{label} 的根件倍率")
    if min(values) <= 0. or max(values) > MAX_SCALE_AXIS or max(values) - min(values) > 1e-6:
        raise ValueError(f"{label} 作为宿主需要三轴一致的正倍率，最大为 {MAX_SCALE_AXIS:g}，请选等比原件或空根")
    return float(values[0])


def checked_vertices(obj, part, graph, matrices):
    from ...io.exchange import distance, tx, vertices
    if part.kind == 'proxy':
        return np.zeros((1, 3), dtype=float)
    if not part.prefab_id or part.kind not in LEAVES or obj.type != 'MESH':
        raise ValueError(f"{obj.name} 还不是可导出的千星原件")
    reference = part.source_meta.get('canonical_mesh')
    modified = any(mod.show_viewport for mod in obj.modifiers)
    digest = _mesh_digest(obj.data, obj.data) if modified else part.mesh_digest
    if digest != reference or not digest:
        raise ValueError(f"{obj.name} 原始网格已经手改，请按新形状转换")
    ev = obj.evaluated_get(graph)
    pts = vertices(obj.data if modified else ev.data)
    if not len(pts):
        raise ValueError(f"{obj.name} 没有顶点")
    if modified:
        # A large merge threshold can pull vertices towards the mirror plane even without Bisect.
        evaluated = tx(vertices(ev.data), ev.matrix_world)
        projected = np.concatenate([tx(pts, matrix) for matrix in matrices])
        if (len(ev.data.polygons) != len(obj.data.polygons) * len(matrices)
                or not len(evaluated) or distance(evaluated, projected) > 1e-5):
            raise ValueError(f"{obj.name} 的镜像合并改变了轮廓，请关闭合并或转网格副本")
    return pts


def needs_group_export(doc, obs, request):
    if request.get('mode') == 'preserve':
        return False
    if request.get('group_scope') or request.get('output_transform'):
        return True
    for p in doc.active_parts():
        if p.kind in ('light', 'environment'):
            continue
        if p.params.get('qx_output') or p.params.get('qx_tree') or p.parent_uid:
            return True
        obj = obs.get(p.uid)
        if obj and any(mod.show_viewport and mod.type == 'MIRROR' for mod in obj.modifiers):
            return True
    return False


def _root_record(owner, config, shapes, root, label, dynamic, transform, graph, hierarchy, request):
    record = dict(name=label, dynamic=dynamic, owner=config.owner_uid,
                  configured=config.configured, root_uid=root.get('qx_id') if root else None)
    if root:
        if root.get('qx_id') not in hierarchy.parts:
            raise ValueError(f"{label} 根件不在活稿里")
        matrix = transform @ root.evaluated_get(graph).matrix_world
        if config.configured:
            if matrix.determinant() < 0:
                raise ValueError(f"{label} 的实物根为负缩放，请改为空根")
            _placement(root, matrix)
            if len(shapes) > 1 or len(world_matrices(root, graph)) > 1:
                uniform_scale(matrix.to_scale(), root.name)
        return record
    p = hierarchy.parts.get(config.owner_uid)
    if p and p.kind == 'group':
        matrix = owner.evaluated_get(graph).matrix_world
        center = transform @ matrix.translation
        # A root is a hinge, not a volume to be stretched. Child positions and dimensions take the full transform.
        orient = transform.to_quaternion() @ matrix.to_quaternion()
        size = uniform_scale(p.scale, label) * max(transform.to_scale())
        props = dict(collision=p.collision, climbable=p.climbable, model_visible=p.model_visible,
                     appearance=p.appearance, out_of_range_display_mode=p.out_of_range_display_mode,
                     enable_out_of_range_run=p.enable_out_of_range_run, source_id=config.owner_uid,
                     source_ids=(config.owner_uid,), is_static=not dynamic)
    else:
        center = transform @ empty_base(config, shapes, graph)
        orient = transform.to_quaternion()
        size = uniform_scale(config.size, label) * max(transform.to_scale())
        props = dict(model_visible=False, is_static=not dynamic, **(config.host_properties or {}))
    overrides=request.get('host_scales',{})
    if not isinstance(overrides,dict):raise ValueError('请按组名指定宿主倍率')
    size=overrides.get(label,request.get('host_scale',size))
    record.update(pivot=list(center), host_rotation=list(orient.to_euler('XYZ')),
                  host_scale=uniform_scale((size,)*3, label), host_properties=props)
    return record


def collect(doc, obs, request):
    """Capture evaluated vertices and the exact export plan for source verification after saving."""
    from ...io.exchange import split_large, tx
    hierarchy = Hierarchy(doc, obs)
    graph = bpy.context.evaluated_depsgraph_get()
    groups = export_groups(bpy.context, hierarchy, request)
    sources, errors, seen = [], [], set()
    mode = request.get('mode', 'grouped_hosts' if any(g[1].configured for g in groups) else 'static_entities')
    for owner, config, objects, root, label, dynamic in groups:
        transform = Matrix.Scale(bpy.context.scene.unit_settings.scale_length,4) @ output_matrix(request.get('output_transform', config.output))
        from ...io import shell
        if root and shell.required(hierarchy.part(root.get('qx_id')),root,graph,transform):
            if config.configured and mode!='static_entities' and config.root_kind=='OBJECT':
                raise ValueError(f"{label} 根件需要拆片，请改用空根")
            root=None
        if mode == 'static_entities':
            descriptor = dict(configured=False)
        else:
            descriptor = _root_record(owner, config, objects, root, label, dynamic, transform, graph, hierarchy, request)
        descriptor['output_matrix']=[list(v) for v in transform]
        for obj in objects:
            try:
                p = hierarchy.part(obj.get('qx_id'))
                if not p.should_export():
                    continue
                if shell.required(p,obj,graph,transform):
                    if p.uid in seen:raise ValueError('重复的来源编号')
                    seen.add(p.uid)
                    limits=dict(request,mode=mode)
                    if descriptor.get('configured'):
                        if 'host_scale' in descriptor:limits['host_scale']=descriptor['host_scale']
                        elif root:limits['host_scale']=float((transform @ root.evaluated_get(graph).matrix_world).to_scale()[0])
                    group=label if config.configured else (owner.name if p.export_group in ('default','') else p.export_group)
                    sources.extend(shell.convert(p,obj,graph,limits,transform=transform,group=group,descriptor=descriptor))
                    continue
                matrices = world_matrices(obj, graph)
                points = checked_vertices(obj, p, graph, matrices)
                for index, (uid, world) in enumerate(zip(instance_ids(obj, p.uid), matrices, strict=True)):
                    if uid in seen:
                        raise ValueError(f"{obj.name} 身份重复，请重新同步复制件")
                    seen.add(uid)
                    matrix = transform @ world
                    tr = _placement(obj, matrix, symmetric=p.kind == 'primitive')
                    name = p.name + (f" · 镜像 {index}" if index else '')
                    if obj==root and index==0 and request.get('group_scope')=='COLLECTION':
                        name=label
                    row = dict(name=name, template_id=p.prefab_id, source_id=uid,
                               appearance=normalize_appearance(p.appearance), collision=p.collision,
                               climbable=p.climbable, **tr)
                    extra = dict(model_visible=p.model_visible, out_of_range_display_mode=p.out_of_range_display_mode,
                                 enable_out_of_range_run=p.enable_out_of_range_run)
                    group = label if config.configured else p.export_group
                    if not config.configured and group in ('default', ''):
                        group = owner.name
                    data = dict(uid=uid, group=group, row=row, extra=extra, world=tx(points, matrix),
                                matrix=np.asarray(matrix, dtype=float), static=p.is_static, proxy=p.kind == 'proxy',
                                source_ids=(p.uid,), part_id=p.params.get('part_id', p.uid), group_plan=descriptor,
                                collection=obj.users_collection[0].name if obj.users_collection else group)
                    limits = dict(request, mode=mode)
                    if descriptor.get('configured') and 'host_scale' in descriptor:
                        limits['host_scale'] = descriptor['host_scale']
                    elif descriptor.get('configured') and root and not (root == obj and index == 0):
                        limits['host_scale'] = float((transform @ root.evaluated_get(graph).matrix_world).to_scale()[0])
                    pieces = split_large(data, p, limits)
                    if descriptor.get('root_uid') == uid and descriptor.get('configured') and len(pieces) != 1:
                        raise ValueError(f"{p.name} 实物根超出倍率上限，请换成空根再拆分")
                    sources.extend(pieces)
            except (TypeError, ValueError) as exc:
                errors.append(f"{obj.name} · {exc}")
    if errors:
        raise ValueError("；".join(errors[:10]) + (f" 等 {len(errors)} 处" if len(errors) > 10 else ""))
    if not sources and not request.get('_empty_surfaces') and not any(p.kind in ('light', 'environment') for p in doc.exportable_parts()):
        raise ValueError("没有可导出的物体，请先造件或调整导出范围")
    from ...project.limits import check_budget
    check_budget(len(sources),request.get('budget'))
    return sources


def _options(plan):
    out = dict(mode='grouped_hosts')
    if plan.get('root_uid'):
        out.update(root_kind='OBJECT', root_uid=plan['root_uid'])
    else:
        out.update(root_kind='EMPTY')
        for key in ('pivot', 'host_scale', 'host_rotation', 'host_properties'):
            if key in plan:
                out[key] = plan[key]
    return out


def build_models(name, sources, request):
    """One native authoring engine. Each configured prefab may own its own orientation, hinge and zoom."""
    plans = {s['group']: s['group_plan'] for s in sources if s.get('group_plan', {}).get('configured')}
    if not plans or request.get('mode') == 'static_entities' or request.get('parent_groups') is not None:
        return authoring.build_document(name, sources, request)
    mode = request.get('mode', 'grouped_hosts')
    if mode not in ('grouped_hosts', 'prefab', 'dynamic_auto_assemble'):
        raise ValueError("未知的导出模式")
    if mode == 'dynamic_auto_assemble':
        common = dict(request)
        roots = {label: plan['root_uid'] for label, plan in plans.items() if plan.get('root_uid')}
        common.setdefault('roots', roots)
        common.setdefault('group_properties', {label: p.get('host_properties', {}) for label, p in plans.items()})
        if common.get('group_by', 'group') == 'group':
            sizes = common.get('host_scales', {})
            if not isinstance(sizes, dict):
                raise ValueError("请按组名指定各宿主的倍率")
            common['host_scales'] = {**{label: p['host_scale'] for label, p in plans.items() if 'host_scale' in p},
                                     **sizes}
        first = next(iter(plans.values()))
        for key in ('pivot', 'host_rotation'):
            if key in first:
                common.setdefault(key, first[key])
        # The native auto-assembly format requires one common hinge. Distinct physical root axes are rejected.
        return authoring.build_document(name, sources, common)
    grouped = defaultdict(list)
    for src in sources:
        grouped[src['group']].append(src)
    if mode == 'prefab' and len(grouped) > 1:
        raise ValueError("单元件只能包含一个组，请选一组或切换为多组")
    result = None
    for label, rows in grouped.items():
        if label in plans and len({row.get('group_plan', {}).get('owner') for row in rows}) > 1:
            raise ValueError(f"同一导出名称 {label} 指向多个组，请先改名")
        options = {k: v for k, v in request.items() if k not in ('lights', 'environments')}
        plan = plans.get(label)
        if plan:
            options.update(_options(plan))
            options.update(mode=mode, group_by='group', group_name=label)
            options.pop('roots', None)
        elif mode == 'grouped_hosts' and len(rows) == 1 and rows[0]['group'] == rows[0]['row']['name']:
            options = dict(options, mode='static_entities')
            options.pop('roots', None)
        for k in ('host_scales','pivots','anchors','group_properties'):
            if k in options:options[k]={label:options[k][label]} if label in options[k] else {}
        group_doc = authoring.build_document(name, rows, options)
        if plan and plan.get('root_uid'):
            for entity in group_doc.entities:
                entity.is_static = not plan['dynamic']
                entity.dynamic = plan['dynamic']
        if result is None:
            result = replace(group_doc, entities=[], mode=mode, lights=list(request.get('lights', [])),
                             environments=list(request.get('environments', [])))
        result.entities.extend(group_doc.entities)
    _preflight(result)
    return result

