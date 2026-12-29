"""整稿转向、等比缩放及提交前提示。GPL-3.0。

独立实现 G04-8、G04-9。功能对照 miliastra-animator 950a4d872dee 的转向、
缩放对话框。游戏方向计算由 protocol.math3d 负责，父子关系与预览共用
protocol.blender_groups，修改与撤销使用 project.transaction。
"""
from __future__ import annotations

from dataclasses import dataclass
import copy
import math
import re

import bpy
from mathutils import Matrix, Euler, Vector
import numpy as np

from ... import protocol as P
from ...project import live, transaction
from ...project.schema import new_uid
from ...protocol.blender_groups.ownership import Hierarchy


HEADINGS = {'+X': 90, '-X': -90, '+Z': 0, '-Z': 180}
_MODEL_TYPES = {'MESH', 'CURVE', 'FONT', 'SURFACE', 'META', 'ARMATURE', 'LIGHT'}
_PENDING = {}


@dataclass
class Preview:
    summary: dict
    request: dict
    owner: str


def _heading(vector):
    x, _, z = vector
    if math.hypot(x, z) < 1.e-8:
        return None
    bearing = math.degrees(math.atan2(x, z))
    return min(('+Z', '+X', '-X', '-Z'), key=lambda axis: abs(math.remainder(bearing - HEADINGS[axis], 360.)))


def _bone_label(label):
    """Identify only the four joint pairs that can supply a direction."""
    leaf = re.split(r'[:|/]', label)[-1].strip()
    leaf = re.sub(r'^[lr](?=[A-Z])', lambda hit: hit.group() + '_', leaf)
    words = re.sub(r'([a-z])([A-Z])', r'\1_\2', leaf).casefold()
    tokens = re.split(r'[\s_.\-]+', words)
    if any(word in ('end', 'tip', 'nub', 'roll', 'twist', 'ik', 'target') for word in tokens):
        return None
    left = '左' in words or 'left' in words or bool({'l', 'lft'}.intersection(tokens))
    right = '右' in words or 'right' in words or bool({'r', 'rgt'}.intersection(tokens))
    if left == right:
        return None
    side = 'L' if left else 'R'
    part = ''.join(tokens)
    if any(tag in part for tag in ('forearm', 'lowerarm', 'armlower', 'lowarm', '脚趾', 'toe', 'ball')):
        return None
    for order, tags in enumerate((('thigh', 'upleg', 'upperleg', 'legupper', '大腿'),
                                  ('upperarm', 'uparm', 'armupper', 'leftarm', 'rightarm', '上臂'),
                                  ('shoulder', 'clavicle', 'collar', '肩', '锁骨'),
                                  ('foot', 'ankle', 'feet', '脚', '踝', '足'))):
        if any(tag in part for tag in tags):
            return order, side
    if 'arm' in tokens:
        return 1, side
    return None


def _joint(candidates):
    """The shallower head is the joint when twist or helper bones share its label."""
    by_depth = sorted(candidates, key=lambda b: len(b.parent_recursive))
    if not by_depth or (len(by_depth) > 1 and len(by_depth[0].parent_recursive) == len(by_depth[1].parent_recursive)):
        return None
    return by_depth[0]


def detect_heading(objects):
    """Infer a forward axis only if the paired joint evidence is unambiguous."""
    estimates = []
    for ob in objects:
        if ob.type != 'ARMATURE':
            continue
        sides = {}
        for bone in ob.data.bones:
            key = _bone_label(bone.name)
            if key:
                sides.setdefault(key, []).append(bone)
        for role in range(4):
            left, right = [_joint(sides.get((role, side), [])) for side in 'LR']
            if left is None or right is None:
                continue
            lateral = ob.matrix_world.to_3x3() @ (left.head_local - right.head_local)
            front = lateral.cross(Vector((0., 0., 1.)))
            if front.length < 1.e-6:
                continue
            front.normalize()
            axis = _heading(P.blender_to_native_pos(front))
            estimates.append(dict(armature=ob.name, left=left.name, right=right.name, axis=axis))
            break
    axes = {entry['axis'] for entry in estimates}
    return dict(axis=next(iter(axes)) if len(axes) == 1 else None, evidence=estimates)


def _angles(request, detected):
    initial = request.get('current', detected['axis'] or '+Z')
    if initial == 'AUTO':
        initial = detected['axis']
        if not initial:
            raise ValueError('没有找到确定的左右骨骼，请指定模型现在朝向')
    target = request.get('target', initial)
    if initial not in HEADINGS or target not in HEADINGS:
        raise ValueError('游戏水平朝向可选 +X、−X、+Z、−Z')
    if 'rotation' in request:
        if 'target' in request:
            raise ValueError('请在目标朝向和自定转角中选一种')
        angles = transaction.vec3(request['rotation'], '游戏坐标角度')
    else:
        if 'target' in request and 'current' not in request and not detected['axis']:
            raise ValueError('无法自动判断模型正面，请指定现在的朝向')
        yaw = (HEADINGS[target] - HEADINGS[initial]) % 360
        angles = [0., float(yaw if yaw <= 180 else yaw - 360), 0.]
    game_rotation = P.native_rotation_matrix(angles)
    head = P.native_rotation_matrix((0., HEADINGS[initial], 0.))[:, 2]
    destination = _heading(game_rotation @ head)
    return P.native_to_blender_matrix(game_rotation), angles, initial, destination


def _factor(r):
    if 'percent' in r and 'factor' in r:
        raise ValueError('百分数和倍率请只给一个')
    value = r.get('percent', r.get('factor', 1.))
    if type(value) not in (float, int) or not math.isfinite(value) or value <= 0:
        raise ValueError('缩放必须是大于零的有限数值')
    value = float(value) / (100. if 'percent' in r else 1.)
    if value < float(np.float32(0.0001)):
        raise ValueError('整体缩放不能小于 0.0001 倍')
    return value


def source_key(doc, obs):
    active = bpy.context.active_object
    uid = active.get('qx_id') if active else None
    if uid in obs and uid in doc.parts:
        key = doc.parts[uid].source_meta.get('gia_doc')
        if key:
            return key
    keys = {p.source_meta.get('gia_doc') for p in doc.active_parts()} - {None}
    if len(keys) != 1:
        raise ValueError('请选择原文件中的一件，指明要改回的稿件')
    return next(iter(keys))


def _targets(h, r):
    scope = r.get('scope', 'SOURCE' if r.get('source') else 'SELECTED' if 'ids' in r else 'ALL')
    if scope not in ('SOURCE', 'SELECTED', 'ALL'):
        raise ValueError('请选择活动件所属文件、选中组合或整稿')
    if scope != 'SELECTED' and 'ids' in r or scope != 'SOURCE' and 'source' in r:
        raise ValueError('修改范围与选择不一致')
    if scope == 'SOURCE':
        key = r.get('source') or source_key(h.doc, h.obs)
        ids = [uid for uid, p in h.parts.items() if p.source_meta.get('gia_doc') == key]
        if not ids:
            raise ValueError('未找到这份原文件的零件')
    elif scope == 'SELECTED':
        ids = r.get('ids', [ob.get('qx_id') for ob in bpy.context.selected_objects if ob.get('qx_id')])
        if not isinstance(ids, (list, tuple)) or not ids or any(not isinstance(uid, str) for uid in ids):
            raise ValueError('请先选中要整体调整的组合')
        for uid in ids:
            h.part(uid)
    else:
        ids = h.parts
    mirror_refs = {mod.mirror_object.get('qx_id') for uid in ids for mod in h.obs[uid].modifiers
                   if mod.type == 'MIRROR' and mod.show_viewport and mod.mirror_object}
    roots = {h.owner(uid) for uid in ids if h.obs[uid].type in _MODEL_TYPES or
             h.parts[uid].kind in ('group', 'proxy') or
             (h.obs[uid].type == 'EMPTY' and (h.children[uid] or uid in mirror_refs))}
    result = []
    for root in sorted(roots, key=h.order_key):
        for uid in h.descendants(root, include_self=True):
            p, ob = h.parts[uid], h.obs[uid]
            if p.kind == 'environment' or ob.type == 'CAMERA':
                if p.parent_uid:
                    raise ValueError(f'{p.name} 挂在模型上，请先解除相机或天色的父子关系')
                continue
            if scope == 'SOURCE' and p.source_meta.get('gia_doc') not in (key, None):
                raise ValueError(f'组合内的 {p.name} 来自另一份原文件，请改用选中组合或整稿')
            if ob.library or ob.mode != 'OBJECT' or len(ob.users_scene) > 1:
                raise ValueError(f'{p.name} 在编辑中、外链中或被多个场景共用，不能安全更改')
            if ob.parent and ob.parent_type != 'OBJECT':
                raise ValueError(f'{p.name} 跟随骨骼或顶点，请先在副本中改成物体父级')
            if any(not c.mute and c.influence for c in ob.constraints):
                raise ValueError(f'{p.name} 受约束控制，请先在副本中应用约束')
            if ob.animation_data and (ob.animation_data.action or ob.animation_data.drivers):
                raise ValueError(f'{p.name} 受关键帧或驱动器控制，请先转换为当前姿势副本')
            result.append(uid)
    if not result:
        raise ValueError('当前范围没有可以转向或缩放的模型')
    included = set(result)
    for uid in result:
        ob = h.obs[uid]
        for mod in ob.modifiers:
            if (mod.type == 'MIRROR' and mod.show_viewport and mod.mirror_object is not None
                    and mod.mirror_object.get('qx_id') not in included):
                raise ValueError(f'{ob.name} 的镜像基准没有一起选中')
    return result


def _points(ob, graph):
    """Use evaluated vertices, so a tilted wedge is not measured as a full box."""
    ev = ob.evaluated_get(graph)
    if ev.type not in ('MESH', 'FONT', 'CURVE', 'SURFACE', 'META'):
        return None
    temporary = ev.type != 'MESH'
    mesh = ev.to_mesh() if temporary else ev.data
    try:
        if mesh is None or len(mesh.vertices) == 0:
            raise ValueError(f'{ob.name} 没有可用于量尺寸的网格')
        from ..exchange import vertices, tx
        return tx(vertices(mesh), ev.matrix_world)
    finally:
        if temporary:
            ev.to_mesh_clear()


def _bounds(h, ids, rotation):
    graph = bpy.context.evaluated_depsgraph_get()
    limits = np.full((2, 3), np.inf)
    upper = -limits.copy()
    unknown = []
    for key in ids:
        ob = h.obs[key]
        points = _points(ob, graph)
        if points is None:
            if h.parts[key].kind == 'proxy':
                unknown.append(key)
            continue
        for i, cloud in enumerate((points, points @ rotation.T)):
            limits[i] = np.minimum(limits[i], cloud.min(axis=0))
            upper[i] = np.maximum(upper[i], cloud.max(axis=0))
    if not np.isfinite(limits).all() or not np.isfinite(upper).all():
        if not np.isinf(limits).all():
            raise ValueError('尺寸包含无效数字，已取消预览')
        return None, None, unknown
    return limits, upper, unknown


def _pivot(h, ids, r, low, high):
    pivot = r.get('pivot', 'BASE')
    if isinstance(pivot, (list, tuple)):
        return np.array(transaction.vec3(pivot, 'Blender 支点'))
    if pivot == 'ORIGIN':
        return np.zeros(3)
    if pivot == 'CURSOR':
        return np.array(bpy.context.scene.cursor.location, dtype=float)
    if pivot == 'ACTIVE':
        ob = bpy.context.active_object
        if not ob or ob.get('qx_id') not in ids:
            raise ValueError('活动件不在修改范围内')
        return np.array(ob.matrix_world.translation, dtype=float)
    if pivot not in ('CENTER', 'BASE'):
        raise ValueError('支点可选底部中心、整体中心、原点、游标、活动件或指定坐标')
    if low is None:
        raise ValueError('没有可量尺寸的模型，请指定旋转支点')
    center = (low + high) * .5
    if pivot == 'BASE':
        center[2] = low[2]
    return center


def _measure_scale(h, uid, factor):
    part = h.parts[uid]
    before = np.abs(P.blender_to_native_scale(part.scale))
    after = before * factor
    local = None
    if part.source_meta.get('source_type') == 'decoration' and part.parent_uid:
        parent = np.abs(P.blender_to_native_scale(h.parts[part.parent_uid].scale))
        if min(parent) < 1.e-9:
            raise ValueError(f'{part.name} 的宿主有一轴为零')
        local = before / parent
    future = after if local is None else local
    if not np.isfinite(future).all() or max(after) > np.finfo(np.float32).max:
        raise ValueError(f'{part.name} 缩放后超出 Blender 的数值范围')
    axes = lambda v: [axis for axis, value in zip('XYZ', v) if value > P.MAX_SCALE_AXIS + 1.e-9]
    return dict(id=uid, name=part.name, guid=part.source_meta.get('source_guid'),
                before=before.tolist(), after=after.tolist(), axes=axes(after), world_max=float(max(after)),
                local=local.tolist() if local is not None else None, export_axes=axes(future))


def _operations(h, ids, affine, rotation, factor):
    for uid in ids:
        p, ob = h.parts[uid], h.obs[uid]
        item = dict(cmd='edit', id=uid)
        pos = affine[:3, :3] @ p.location + affine[:3, 3]
        if not live.same(p.location, pos.tolist()):
            transaction.allowed(p, 'location')
            item['position'] = pos.tolist()
        if not np.allclose(rotation, np.eye(3), atol=1.e-12, rtol=0):
            oriented = rotation @ P.blender_euler_to_matrix(p.rotation_euler)
            # Stay near the existing Euler branch. Sign is kept in scale, including mirrors.
            angles = list(Matrix(oriented.tolist()).to_euler('XYZ', Euler(p.rotation_euler, 'XYZ')))
            if not live.same(p.rotation_euler, angles):
                transaction.allowed(p, 'rotation_euler')
                item['rotation'] = [math.degrees(v) for v in angles]
        if abs(factor - 1.) > 1.e-12:
            if ob.type == 'LIGHT':
                for prop in ('radius', 'draw_distance'):
                    if prop in p.params:
                        transaction.allowed(p, 'params.' + prop)
                        item[prop] = p.params[prop] * factor
            else:
                transaction.allowed(p, 'scale')
                item['scale'] = [s * factor for s in p.scale]
        if len(item) > 2:
            yield item


def plan(doc, obs, r):
    if r.get('project', doc.project_uid) != doc.project_uid or r.get('revision', doc.revision) != doc.revision:
        raise ValueError('工程或版本已变化，请重新读取当前稿件')
    scale = _factor(r)
    h = Hierarchy(doc, obs)
    ids = _targets(h, r)
    detected = detect_heading(h.obs[uid] for uid in ids)
    rotation, degrees, initial, target = _angles(r, detected)
    low, high, unknown = _bounds(h, ids, rotation)
    origin = _pivot(h, ids, r, None if low is None else low[0], None if high is None else high[0])
    affine = np.eye(4, dtype=float)
    affine[:3, :3] = rotation * scale
    affine[:3, 3] = origin - affine[:3, :3] @ origin
    scales = [_measure_scale(h, uid, scale) for uid in ids
              if h.obs[uid].type not in ('ARMATURE', 'LIGHT') and not (
                  h.obs[uid].type == 'EMPTY' and h.parts[uid].kind == 'manual')]
    offenders = [row for row in scales if row['axes'] or row['export_axes']]
    ops = list(_operations(h, ids, affine, rotation, scale))
    result = dict(project=doc.project_uid, revision=doc.revision, ids=ids, count=len(ids),
                  detected=detected, current=initial, target=target, rotation=degrees, pivot=origin.tolist(),
                  factor=scale, percent=scale * 100., matrix=affine.tolist(), changes=len(ops),
                  largest=max(scales, key=lambda row: row['world_max'], default=None),
                  limit=P.MAX_SCALE_AXIS, offenders=offenders, unmeasured=unknown,
                  before_size=None if low is None else (high[0] - low[0]).tolist(),
                  after_size=None if low is None else ((high[1] - low[1]) * scale).tolist())
    imports = h.doc.gia_mapping.get('imports', {})
    sources = {h.parts[uid].source_meta.get('gia_doc') for uid in ids}
    result['preserved_graphs'] = sum(imports.get(source, {}).get('graphs', 0) for source in sources)
    if r.get('show_scales', False):
        result['scales'] = scales
    return result, ops


def _scene_key():
    return bpy.context.scene.as_pointer()


def discard(context=None):
    token = _PENDING.pop(_scene_key(), None)
    if token is not None and token.summary.get('drawn'):
        from ...protocol.blender_groups import live_preview
        live_preview.clear_output_preview(context or bpy.context)
    return token


def forget():
    _PENDING.clear()


def current():
    item = _PENDING.get(_scene_key())
    return item.summary if item else None


def preview(doc, obs, r, actor):
    if actor != 'user' and (current() or {}).get('owner') == 'user':
        raise ValueError('正在手动预览，请等用户采用或取消后再试')
    report, edits = plan(doc, obs, r)
    discard()
    token = new_uid('orient')
    report.update(token=token, drawn=False, owner=actor)
    request = dict(cmd='batch', operations=edits, op_id=token, revision=doc.revision,
                   label=r.get('label', '整体转向与缩放'), project=doc.project_uid)
    report['previewed'] = 0
    report['unshown'] = []
    if r.get('show', True) and edits:
        from ...protocol.blender_groups import live_preview
        matrix = Matrix(report['matrix'])
        try:
            frame = live_preview.refresh_output_preview(bpy.context, doc, obs,
                                                        transforms=dict.fromkeys(report['ids'], matrix))
            shown = set(frame['source_ids'])
        except Exception:
            live_preview.clear_output_preview(bpy.context)
            raise
        report['previewed'] = len(shown)
        report['unshown'] = [uid for uid in report['ids'] if uid not in shown
                             and obs[uid].type in _MODEL_TYPES - {'ARMATURE'} and doc.parts[uid].model_visible]
        report['drawn'] = bool(shown)
        if not shown:
            live_preview.clear_output_preview(bpy.context)
    _PENDING[_scene_key()] = Preview(report, request, actor)
    return copy.deepcopy(report)


def commit(doc, obs, r, actor):
    key = _scene_key()
    saved = _PENDING.get(key)
    token = r.get('token')
    if not token or not saved or token != saved.summary['token']:
        prior = next((op for op in doc.history if op.op_id == token and op.changes
                      and op.changes[0].get('model_transform')), None)
        if prior:
            return dict(op_id=token, revision=doc.revision, idempotent=True, undone=prior.undone, count=0)
        raise ValueError('没有对应的预览，请先预览整稿')
    if saved.owner == 'user' and actor != 'user':
        raise ValueError('这是手动预览，请等用户采用或取消')
    if (doc.project_uid != saved.request['project'] or doc.revision != saved.request['revision'] or
            r.get('revision', doc.revision) != doc.revision or r.get('project', doc.project_uid) != doc.project_uid):
        discard()
        raise ValueError('预览后稿件已变化，请重新预览')
    if saved.summary['offenders'] and r.get('allow_oversize') is not True:
        raise ValueError('有零件缩放后超过 50 倍，请调小倍率或明确保留超限草稿')
    if not saved.request['operations']:
        discard()
        return dict(count=0, revision=doc.revision, op_id=None, idempotent=False)
    work, changes, operation = transaction.prepare(doc, saved.request, actor)
    ids = list(dict.fromkeys(c['uid'] for c in changes))
    if changes:
        # A model adjustment may alter existing objects only.
        if any(c['change_kind'] != 'attr' or c['uid'] not in obs for c in changes):
            raise ValueError('转向与缩放不应增删物件，已停止')
        work.history[-1].changes[0]['model_transform'] = {k:saved.summary[k] for k in
                                                         ('pivot', 'factor', 'rotation', 'current', 'target')}
        transaction.apply(doc, work, obs, changes, None)
    else:
        operation = None
    discard()
    return dict(op_id=operation, revision=work.revision, project=work.project_uid, ids=ids,
                idempotent=work is doc, count=len(ids), offenders=saved.summary['offenders'])
