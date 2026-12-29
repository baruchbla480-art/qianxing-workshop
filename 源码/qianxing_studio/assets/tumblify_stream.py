# SPDX-FileCopyrightText: 2026 CG Corner addons
# SPDX-License-Identifier: GPL-3.0-only
"""Tumblify 1.0 的工坊适配层。

原件及许可证在 reference_library/Tumblify/src/Tumblify/。直接运行 addon.py
中 Fast 预览与投放、两种 Advanced _spawn、emitter.py 蒙版采样和 snap.py
逐列找面。只替换依赖的交互上下文、随机数和加入刚体的出口，不注册原插件，
不改原模块全局变量，也不向作者当前的场景添加光标、代理或模拟物件。
"""
from dataclasses import dataclass
import math
from random import Random
from types import MethodType, SimpleNamespace as NS

import bpy
import numpy as np
from mathutils import Euler, Quaternion, Vector

from ..project.limits import MAX_PARTS, capacity
from ..project.schema import new_uid
from ..reference_library.Tumblify.src.Tumblify import addon as tu, snap
from ..spatial.clearance import blender_mesh
from .physics import _rotation
from .settle import _mass
from .tumblify_schema import OPTIONS_SCHEMA
from .tumblify_collision import Collider, _local_fn


def _validate(value, schema, name):
    kind = schema['type']
    if kind == 'object':
        if type(value) is not dict:
            raise ValueError(name + ' 需要字典')
        for k, v in value.items():
            entry = schema.get('properties', {}).get(k, schema.get('additionalProperties'))
            if not isinstance(k, str) or not entry:
                raise ValueError(f'{name} 不支持选项 {k}')
            _validate(v, entry, name + '.' + k)
    elif kind == 'array':
        if (type(value) is not list or not schema.get('minItems', 0) <= len(value)
                <= schema.get('maxItems', math.inf)):
            raise ValueError(name + ' 需要符合长度的列表')
        for i, item in enumerate(value):
            _validate(item, schema['items'], f'{name}[{i}]')
        if schema.get('uniqueItems') and len(set(value)) != len(value):
            raise ValueError(name + ' 不能重复')
    elif kind in ('number', 'integer'):
        if (type(value) not in (int, float) or kind == 'integer' and type(value) != int
                or not math.isfinite(value)
                or not schema.get('minimum', -math.inf) <= value <= schema.get('maximum', math.inf)):
            raise ValueError(name + ' 数值无效或超出范围')
    elif (kind == 'string' and (type(value) is not str or len(value) < schema.get('minLength', 0))
          or kind == 'boolean' and type(value) is not bool
          or 'enum' in schema and value not in schema['enum']):
        raise ValueError(name + ' 取值无效')


def options(ids, opts):
    _validate(ids, dict(type='array', minItems=1, uniqueItems=True,
                        items=dict(type='string', minLength=1)), 'ids')
    _validate(opts, OPTIONS_SCHEMA, 'options')
    cfg = {k: spec['default'] for k, spec in OPTIONS_SCHEMA['properties'].items() if 'default' in spec}
    cfg.update(opts)
    brush, surface = cfg['mode'] == 'brush', cfg['mode'] == 'surface'
    cfg.setdefault('hz', 60 if brush else 30)
    cfg.setdefault('substeps', 2 if brush else 1)
    cfg.setdefault('axis_random', [not brush] * 3)
    cfg.setdefault('rotation', [0., 0., 0.])
    cfg.setdefault('emitters', [])
    cfg.setdefault('magnetized', surface or 'targets' in cfg)
    if 'targets' in cfg and not cfg['magnetized']:
        raise ValueError('指定逐件吸附点时请开启 magnetized')
    if not cfg['magnetized'] and {'damping', 'strength'} & opts.keys():
        raise ValueError('调磁吸参数前请开启 magnetized')
    if surface and len(cfg['emitters']) != 1:
        raise ValueError('表面发射需在 emitters 中指定一个网格 ID')
    if not surface and cfg['vertex_group']:
        raise ValueError('顶点组仅用于表面发射')
    if brush and cfg['emitters']:
        raise ValueError('画刷从光标投放，请将轨迹放在 stroke 中')
    if cfg['emitters'] and 'stroke' in opts:
        raise ValueError('几何发射器的位置由稿件决定，不能同时指定 stroke')
    if not brush and (cfg['snap'] or cfg['spread'] or cfg['columns'] != 1 or cfg['stack'] != 1
                      or any(cfg['rotation'])):
        raise ValueError('吸附、散布、堆叠和光标旋转是画刷选项')
    if set(ids).intersection(cfg['emitters'] + cfg.get('statics', [])):
        raise ValueError('来源与发射器、静物请分别指定')
    for field in ('weights', 'materials', 'mass_multiplier', 'source_colliders'):
        if cfg.setdefault(field, {}).keys() - set(ids):
            raise ValueError(field + ' 只能为本次来源赋值')
    cfg.setdefault('static_colliders', {})
    cfg.setdefault('collision_settings', {})
    return cfg


class Source(Collider):
    def __init__(self, uid, ob, part, cfg, graph):
        shape = cfg['source_colliders'].get(uid, cfg['collider'])
        self.part = part
        # 旧调用显式给全局五种小写形体时，保留当时的 Bullet 包围方式。
        self.legacy = (uid not in cfg['source_colliders'] and
                       shape in {'hull', 'box', 'sphere', 'cylinder', 'capsule'} and
                       cfg['convex_simplify'] == .65)
        if self.legacy:
            self.modifiers = {}
        super().__init__(uid, ob, cfg, graph, shape, resolved=self.legacy)
        world = blender_mesh(ob, graph)['triangles']
        self.tri = (world - np.asarray(self.base_p)) @ np.asarray(self.base_q.to_matrix())
        if not len(self.tri) or min(self.pdata['half']) <= 1.e-7:
            raise ValueError(uid + ' 需要有厚度的活动碰撞体')
        self.center, self.volume, self.mass_method = _mass(self.tri)
        self.axis = np.eye(3)
        if self.shape in {'BOX', 'SPHERE', 'CAPSULE', 'CYLINDER'}:
            self.center = np.array(self.pdata['center'])
            half = Vector(self.pdata['half'])
            axis = self.pdata['axis']
            if self.shape in ('CYLINDER', 'CAPSULE'):
                self.axis = np.roll(self.axis, 2 - axis, axis=1)
                radius, height = tu._axis_radius_half(half, axis, True)
                self.volume = math.pi * radius**2 * (2 * height if self.shape == 'CYLINDER'
                               else 2 * max(0., height - radius) + 4 * radius / 3.)
            else:
                self.volume = 8 * math.prod(half) if self.shape == 'BOX' else 4 * math.pi * max(half)**3 / 3
        self.local = (self.tri - self.center) @ self.axis

@dataclass
class Drop:
    source: Source
    start: Vector
    rotation: Quaternion
    factor: float
    release: int
    friction: float
    restitution: float
    density: float
    target: object = None


class Stream:
    """同一个时钟供 3D 视图和无窗口投放调用。存储世界坐标和逐件发射帧。"""

    def __init__(self, doc, obs, ids, opts):
        cfg = self.cfg = options(ids, opts)
        self.project, self.revision = doc.project_uid, doc.revision
        self.current_count = sum(p.state != 'deleted_by_user' for p in doc.parts.values())
        self.depsgraph = bpy.context.evaluated_depsgraph_get()
        self.mode, self.dt = cfg['mode'], 1. / cfg['hz']
        visible = {k: ob for k, ob in obs.items() if k in doc.parts and ob and ob.type == 'MESH'
                   and ob.visible_get() and not ob.get('qx_shell') and not ob.get('qx_preview')
                   and doc.parts[k].state == 'normal' and doc.parts[k].model_visible}
        required = set(ids + cfg['emitters'] + cfg.get('statics', []))
        if required - visible.keys():
            raise ValueError('投放需要稿中可见的网格，未找到 ' + '、'.join(sorted(required - visible.keys())))
        self.sources = []
        for uid in ids:
            p, ob = doc.parts[uid], visible[uid]
            if (p.parent_uid or p.link or p.kind not in ('native', 'primitive', 'manual')
                    or ob.mode != 'OBJECT' or ob.animation_data or ob.constraints or ob.rigid_body
                    or any(p.delta_location) or any(p.delta_rotation_euler) or tuple(p.delta_scale) != (1., 1., 1.)):
                raise ValueError(uid + ' 需要独立、未联动、没有动画或附加变换的网格来源')
            self.sources.append(Source(uid, ob, p, cfg, self.depsgraph))
        self.source_collision = {s.name: s.pdata for s in self.sources}
        self.emitters = [visible[k] for k in cfg['emitters']]
        self.emitter_mode = 'CUSTOM' if self.emitters else 'FIXED'
        if self.mode == 'surface':
            self.emitter = self.emitters[0]
            self.sampler, self.sampler_total = tu._scatter_surface_sampler(self.emitter, cfg['vertex_group'])
        static_keys = cfg.get('statics', [k for k in visible if k not in ids and k not in cfg['emitters']])
        if self.mode == 'surface':
            static_keys = list(dict.fromkeys(static_keys + cfg['emitters']))
        self.static_objs = [visible[k] for k in static_keys]
        for field, allowed in (('static_colliders', set(static_keys)),
                               ('collision_settings', set(ids + static_keys))):
            missing = cfg[field].keys() - allowed
            if missing:
                raise ValueError(field + ' 含未参与本次碰撞的件号 ' + '、'.join(sorted(missing)))
        self.statics = []
        old_meshes = all(s.legacy for s in self.sources) and not (
            cfg['static_colliders'] or cfg['collision_settings'])
        for uid in static_keys:
            if old_meshes:
                # 旧参数的静物按原世界三角面求解，不自动加厚，也不把凹面改成自动凸包。
                tri = blender_mesh(visible[uid], self.depsgraph)['triangles']
                if len(tri):
                    self.statics.append(NS(uid=uid, shape='MESH', legacy_tri=tri, note='',
                        base_p=Vector((tri.min((0, 1)) + tri.max((0, 1))) * .5),
                        base_q=Quaternion((1, 0, 0, 0)),
                        summary=dict(requested='MESH', shape='MESH', parts=1, triangles=len(tri), legacy=True)))
                continue
            default = 'MESH' if self.mode == 'brush' or uid in cfg['emitters'] else 'DETECT'
            shape = cfg['static_colliders'].get(uid, default)
            # 原版表面发射器在自动模式下使用精确网格。
            if uid in cfg['emitters'] and shape.upper() == 'DETECT':
                shape = 'MESH'
            self.statics.append(Collider(uid, visible[uid], cfg, self.depsgraph, shape))
        self.surface_projection = None
        if self.mode == 'surface':
            body = next(b for b in self.statics if b.uid in cfg['emitters'])
            if body.shape in {'BOX', 'SPHERE', 'CAPSULE', 'CYLINDER', 'HULL'}:
                body.tumblify.container_safety_margin = .003
                self.surface_projection = tu._fill_build_emitter_data(body, self.depsgraph, body.pdata)
        self.fast_mode, self.fast_runtime = True, self.mode == 'brush'
        self.fast_groups = {s.name: {'indices': []} for s in self.sources}
        self.fast_snap_floor_config = (cfg['floor'], cfg['floor_z'])
        self.fast_snap_enabled = cfg['snap']
        self.fast_snap_valid = False
        self.fast_preview_scale = 1.
        self.fast_preview_target = bpy.context.scene.cursor.location.copy()
        self.fast_stack_specs = []
        self.session_indices = set()
        self.dynamic_objs, self.dynamic_cache, self.dynamic_handles = [], [], []
        self.dynamic_targets, self.dynamic_source_names, self.dynamic_scales = [], [], []
        self.drops, self.world = [], None
        self.tick, self.acc = 0, 0.
        self.cursor = self.fast_preview_target.copy()
        rx, ry, rz = cfg['axis_random']
        self.settings = NS(
            fast_floor=cfg['floor'], enable_floor=cfg['floor'], floor_z=cfg['floor_z'],
            fast_random_rotation=any(cfg['axis_random']), fast_random_rot_x=rx,
            fast_random_rot_y=ry, fast_random_rot_z=rz,
            fast_scale_min=cfg['scale_min'], fast_scale_max=cfg['scale_max'],
            fast_spread=cfg['spread'], fast_objects_per_tick=cfg['columns'], fast_stack_count=cfg['stack'],
            fast_emitter_rotation=tuple(map(math.radians, cfg['rotation'])),
            advanced_random_rotation=any(cfg['axis_random']), random_rot_x=rx, random_rot_y=ry, random_rot_z=rz,
            random_scale_min=cfg['scale_min'], random_scale_max=cfg['scale_max'],
            fill_emitter=False, convex_simplify=cfg['convex_simplify'], precision_auto_bullet=False,
            precision_bullet_thickness=.05, precision_disable_recycling=False)
        self.context = NS(scene=NS(tumblify=self.settings))
        env = dict(vars(tu), bpy=NS(context=self.context), random=Random(cfg['seed']))
        self.native_add = _local_fn(tu.add_body, env)
        env['add_body'] = self._capture
        for f in (tu._weighted_source_choice, tu._scatter_sample_world):
            env[f.__name__] = _local_fn(f, env)
        for key in ('_fast_preview_drop', '_fast_preview_create', '_fast_make_stack_preview',
                    '_fast_random_rotation_for_source', '_fast_choose_preview_source',
                    '_fast_stack_axis_interval', '_sample_emitter_point'):
            setattr(self, key, MethodType(_local_fn(getattr(tu.TU_OT_run, key), env), self))
        owner = tu.TU_OT_surface_run if self.mode == 'surface' else tu.TU_OT_run
        self._spawn = MethodType(_local_fn(owner._spawn, env), self)
        # SurfacePicker 的原构造器还会把当前场景的独立插件历史冻结件纳入。
        # 工坊以用户本次指定的静物范围为准，投过的活动件仍由原 cast 动态读取。
        picker = self.fast_snap_picker = snap.SurfacePicker.__new__(snap.SurfacePicker)
        picker.owner, picker.geometry = self, {}
        picker.static = [snap._record(tu, ob, ob.matrix_world) for ob in self.static_objs]
        picker.static_arrays = picker.arrays(picker.static)

    def _active_emitter_objects(self):
        return self.emitters

    def _emitter_location(self):
        return self.cursor

    def _emitter_radius(self):
        return self.cfg['radius']

    def _fast_preview_acquire_visual(self, context, src, p, q, scale):
        return src, p, q, scale

    def _fast_preview_finish_visuals(self):
        pass  # 画刷预览由模态绘制回调显示，未分配 Blender 对象。

    def _capture(self, world, typ, src, graph, p, q, simplify, *, prepared,
                 instance_scale, friction, restitution, density):
        self.drops.append(Drop(src, Vector(p), Quaternion((q[3], *q[:3])), instance_scale,
                               self.tick, friction, restitution, density))
        return len(self.drops) - 1

    def point(self, point, ray=None, reset=False):
        self.cursor = Vector(point)
        if not self.fast_runtime:
            return
        self.fast_preview_target = self.cursor.copy()
        if self.fast_snap_enabled:
            if ray is None:
                ray = self.cursor, tu._fast_emitter_rotation_quat(self.context.scene) @ Vector((0, 0, -1))
            hit = self.fast_snap_picker.cast(self.context, *ray)
            self.fast_snap_valid = hit is not None
            if not hit:
                self.fast_stack_specs = []
                return
            self.fast_snap_point, self.fast_snap_normal, self.fast_snap_object = hit
            raw = self.fast_snap_picker.last_raw_normal
            self.fast_snap_winding_sign = -1 if raw is not None and raw.dot(hit[1]) < 0 else 1
            self.fast_preview_target = self.fast_snap_point.copy()
        if reset or not getattr(self, 'fast_preview_source', None):
            self._fast_preview_create(self.context)
        else:
            self._fast_preview_create(self.context, self.fast_preview_source, preserve_rotation=True)

    def emit(self):
        before = len(self.drops)
        if self.fast_runtime:
            if not self.fast_stack_specs:
                return False
            size = len(self.fast_stack_specs)
            if not self._fast_preview_drop(self.context) or len(self.drops) - before != size:
                raise RuntimeError('画刷投放中断，请重新定位光标')
        elif self.mode == 'surface':
            self._spawn(self.context)
        else:
            self._spawn()
        if len(self.drops) + self.current_count > MAX_PARTS:
            capacity(self.current_count + len(self.drops), self.current_count, title='连续投放')
        for i in range(before, len(self.drops)):
            if self.cfg['magnetized']:
                if 'targets' in self.cfg:
                    if i >= len(self.cfg['targets']):
                        raise ValueError(f'磁吸点不足，至少应对应已投放的 {i + 1} 件')
                    target = self.cfg['targets'][i]
                else:
                    target = self.dynamic_targets[i] if self.mode == 'surface' else self.drops[i].start
                self.drops[i].target = Vector(target)
        return True

    def pulses(self, active):
        """沿用原实时循环的累积量、长按间隔和单步发射上限。"""
        if not active:
            return 0
        interval, limit = (.12, 4) if self.fast_runtime else (1. / self.cfg['rate'], 32)
        self.acc += self.dt
        count = 0
        while self.acc >= interval and count < limit:
            self.acc -= interval
            count += 1
        return count

    def finish(self):
        if not self.drops:
            raise ValueError('没有投放到物件。请确认光标命中，或延长按住时间')
        if 'targets' in self.cfg and len(self.cfg['targets']) != len(self.drops):
            raise ValueError(f'实际投放了 {len(self.drops)} 件，请每件给一个 targets 坐标')

    def result(self, backend, notes):
        self.finish()
        ops, layout = [], []
        for i, (drop, pose) in enumerate(zip(self.drops, self.dynamic_cache, strict=True)):
            source = drop.source
            q = Quaternion((pose[6], *pose[3:6])).normalized()
            euler = _rotation(q.to_matrix(), source.part.rotation_euler)
            pos, rot = list(pose[:3]), np.degrees(euler).tolist()
            scl = [a * drop.factor for a in source.part.scale]
            if not all(math.isfinite(v) for v in pos + rot + scl):
                raise ValueError('模拟出现非有限变换，请调整发射或碰撞参数')
            uid = new_uid('tumble')
            ops.append(dict(cmd='copy', id=source.uid, new_id=uid, link_skies=False,
                            name=f'{source.part.name} · 投放 {i + 1}',
                            position=pos, rotation=rot, scale=scl))
            layout.append(dict(id=uid, source=source.uid, release=drop.release, start=list(drop.start),
                               target=None if drop.target is None else list(drop.target),
                               position=pos, rotation=rot, scale=scl))
        bodies = self.sources + self.statics
        notes = list(notes) + [b.note for b in bodies if b.note]
        return dict(operations=ops, layout=layout, count=len(layout), backend=backend,
                    collisions={b.uid: b.summary for b in bodies},
                    hz=self.cfg['hz'], substeps=self.cfg['substeps'], mode=self.mode, notes=notes,
                    project=self.project, revision=self.revision)
