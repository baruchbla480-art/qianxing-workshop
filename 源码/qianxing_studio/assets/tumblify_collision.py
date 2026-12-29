# SPDX-FileCopyrightText: 2026 CG Corner addons
# SPDX-License-Identifier: GPL-3.0-only
"""原版拟合与工坊的非破坏式手工复合。这里不注册 Tumblify，也不改原件。"""
import json
import math
from types import FunctionType, SimpleNamespace as NS

from mathutils import Quaternion, Vector

from ..reference_library.Tumblify.src.Tumblify import addon as tu
from .tumblify_schema import OBJECT_FIELDS


def _local_fn(fn, env):
    """给原函数本次会话自己的 globals。不同草稿和随机流之间不共用状态。"""
    f = FunctionType(fn.__code__, env, fn.__name__, fn.__defaults__, fn.__closure__)
    f.__kwdefaults__ = fn.__kwdefaults__
    return f


def _prepare(cfg):
    # 原函数只从场景取以下分块设置。网格计算、容器采样和地形仍用原版
    # 的 Blender 依赖图。原插件即使已加载，调这里的精度也不会改其参数。
    settings = NS(**{k: cfg[k] for k in ('compound_max_hulls', 'loose_max_parts',
                    'loose_auto_split_connected', 'loose_split_angle', 'auto_fit_tolerance')})
    proxy = NS(context=NS(scene=NS(tumblify=settings)))
    loose = tu._evaluated_loose_parts_geometry
    env = dict(vars(tu), bpy=proxy,
               _evaluated_loose_parts_geometry=_local_fn(loose, dict(loose.__globals__, bpy=proxy)))
    return _local_fn(tu._prepare_collision, env)


def _manual_part(part):
    """补齐原 Join Compound 记录的外壳，供非等比缩放时原函数使用。"""
    item = dict(part)
    kind = item['kind'] = str(item.get('kind', 'HULL')).upper()
    if kind == 'HULL':
        if len(item.get('points', [])) < 4:
            raise ValueError('手工凸包至少要 4 个局部点')
        return item
    if kind not in {'BOX', 'SPHERE', 'CAPSULE', 'CYLINDER'}:
        raise ValueError('手工复合子形体不支持 ' + kind)
    pos = Vector(item.get('pos', (0, 0, 0)))
    rot = item.get('rot', (0, 0, 0, 1))
    q = Quaternion((rot[3], *rot[:3]))
    if q.magnitude < 1e-9:
        raise ValueError('手工复合的旋转四元数不能全为零')
    q.normalize()
    item['rot'] = tu._quat_tuple_xyzw(q)
    x, y, z = item.get('params', (0, 0, 0))
    if x < 0 or (x == 0 and kind != 'CAPSULE') or (kind != 'SPHERE' and y <= 0) or (kind == 'BOX' and z <= 0):
        raise ValueError('手工复合半径和半长须大于零，胶囊直段可为零')
    if kind == 'CYLINDER' and (z != int(z) or not 3 <= z <= 120):
        raise ValueError('手工圆柱的第三个参数是 3 到 120 的整数边数')
    if not item.get('points'):
        if kind == 'BOX':
            pts, faces = tu._box_geometry(x, y, z)
        elif kind == 'SPHERE':
            pts, faces = tu._sphere_geometry(x, 12, 6)
        else:
            pts, faces = (tu._capsule_geometry(x, y, 12, 3) if kind == 'CAPSULE'
                          else tu._cylinder_geometry(x, y, (0, 0, 0), int(z)))
            pts = [tu._axis_map_point(v, 1) for v in pts]
        item.update(points=[tuple(pos + q @ Vector(v)) for v in pts], faces=faces)
    return item


class Collider:
    """一件物体的本次赋形。原件的自定义属性和选择状态只读。"""
    def __init__(self, uid, ob, cfg, graph, shape, *, resolved=False):
        self.uid, self.ob, self.request = uid, ob, shape.upper()
        values = {k: v['default'] for k, v in OBJECT_FIELDS.items() if 'default' in v}
        override = cfg['collision_settings'].get(uid, {})
        values.update({k: v.upper() if isinstance(v, str) else v for k, v in override.items()})
        self.tumblify = NS(**values, shape=self.request, spawn_weight=cfg['weights'].get(uid, 100.),
                           material_preset=cfg['materials'].get(uid, 'CONCRETE'),
                           mass_multiplier=cfg['mass_multiplier'].get(uid, 1.))
        self.manual = None
        self.note = ''
        if 'manual_parts' in override and self.request != 'MANUAL':
            raise ValueError(uid + ' 给了手工子件，请选 MANUAL')
        if self.request == 'MANUAL':
            parts = override.get('manual_parts')
            if parts is None:
                raw = ob.get(tu.MANUAL_COMPOUND_PROP, '')
                if raw:
                    payload = json.loads(raw) if isinstance(raw, str) else raw
                    parts = payload.get('parts', [])
                    if not parts:
                        raise ValueError(uid + ' 原手工复合记录没有子件')
            if parts:
                self.manual = dict(version=2, parts=[_manual_part(p) for p in parts])
            else:
                self.note = uid + ' 没有手工复合记录，沿用原版散件回退。'
        self.base_p, self.base_q, self.scale = ob.matrix_world.decompose()
        try:
            # 原工坊传入的是已定形的字典。传字符串会额外检测胶囊和圆柱的轴。
            fit = {'shape': self.request} if resolved else self.request
            data = self.pdata = _prepare(cfg)(self, graph, cfg['convex_simplify'], fit)
        except Exception as exc:
            raise ValueError(f'{uid} 的 {self.request} 碰撞形体未生成，{exc}') from exc
        self.shape = data['shape']
        self.pieces = tu._native_parts_from_data(data)
        if self.shape not in {'MESH', 'TERRAIN'} and not self.pieces:
            raise ValueError(uid + ' 没有生成有效碰撞块')
        if self.manual and len(self.pieces) != len(self.manual['parts']):
            raise ValueError(uid + ' 手工子件有缺失，请检查缩放和凸包点')
        self.summary = dict(requested=self.request, shape=self.shape, parts=len(self.pieces) or 1)
        if self.note:
            self.summary.update(shape='LOOSE', fallback='LOOSE')
        if self.shape in {'CAPSULE', 'CYLINDER'}:
            self.summary.update(axis='XYZ'[data['axis']])
        if self.shape == 'TERRAIN':
            self.summary.update(grid=[data['nx'], data['nz']])
        if 'indices' in data:
            self.summary.update(triangles=len(data['indices']) // 3)
        if self.shape == 'CONTAINER':
            self.summary.update(form=data['container_profile']['shape'], open_top=data['container_profile']['open_top'])

    def get(self, key, default=None):
        if key == tu.MANUAL_COMPOUND_PROP and self.manual:
            return self.manual
        return self.ob.get(key, default)

    def __getattr__(self, key):
        return getattr(self.ob, key)


def piece_geometry(item):
    """将原版 mixed_parts 的子件转成 Bullet 所需的局部网格、位置和轴向。"""
    kind = item['kind']
    p = Vector(item.get('pos', (0, 0, 0)))
    rot = item.get('rot', (0, 0, 0, 1))
    q = Quaternion((rot[3], *rot[:3])).normalized()
    if kind == 'HULL':
        verts, faces = tu._convex_hull_from_points(item['points'])
        if not faces:
            raise ValueError('凸包没有有效的封闭表面，请检查子形体的点。平面静物请使用 MESH')
        origin = sum(map(Vector, verts), Vector()) / len(verts)
        return 'CONVEX_HULL', p + q @ origin, q, [tuple(Vector(v) - origin) for v in verts], faces
    x, y, z = item['params']
    if kind == 'SPHERE':
        y = z = x
    elif kind in {'CAPSULE', 'CYLINDER'}:
        # Box3D 的混合子件以 Y 为纵轴，Blender 的胶囊和圆柱以 Z 为纵轴。
        q = q @ Quaternion((1, 0, 0), -math.pi / 2)
        x, y, z = y, y, x + (y if kind == 'CAPSULE' else 0.)
    return kind, p, q, *tu._box_geometry(x, y, z)
