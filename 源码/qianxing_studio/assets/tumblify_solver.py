# SPDX-FileCopyrightText: 2026 CG Corner addons
# SPDX-License-Identifier: GPL-3.0-only
"""Tumblify 1.0 · 从逐件发射记录得到最终姿态。

原桥和 Box3D 库源码分别见 reference_library/Tumblify/src/Tumblify/bridge.py
和 reference_library/Tumblify/native/src/box3d_bridge.cpp，原许可在同目录树。
原生库缺失时可明确选择 Blender Bullet，在单独的场景中建立每件自己的
三轴弹簧。两者的接触、转动惯量和阻尼离散方式有差别，不混报为同一后端。
"""
import math

import bpy
import numpy as np
from mathutils import Matrix, Quaternion, Vector

from .tumblify_collision import piece_geometry
from .physics import SHAPES
from .tumblify_stream import tu


def _vertices(tri):
    verts, indices = np.unique(tri.reshape(-1, 3), axis=0, return_inverse=True)
    return verts.tolist(), indices.reshape(-1, 3).tolist()


class Box3D:
    name = 'Box3D'

    def __init__(self, stream):
        self.stream = stream
        self.cfg = stream.cfg
        self.world = None
        self.handles, self.targets = [], []
        self.notes = []
        self.frame = 0

    def start(self):
        st = self.stream
        cfg = self.cfg
        self.world = world = tu.World(threads=2)
        if not world.set_gravity((0., 0., -cfg['gravity'])) and cfg['gravity'] != 9.81:
            raise RuntimeError('本机 Box3D 原生桥不支持指定重力')
        if cfg['floor']:
            world.add_floor(cfg['floor_z'], cfg['friction'])
        for body in st.statics:
            if hasattr(body, 'legacy_tri'):
                verts, faces = _vertices(body.legacy_tri)
                world.add_mesh_static((0., 0., 0.), (0., 0., 0., 1.), verts,
                                      [i for f in faces for i in f], cfg['friction'], 0.)
                continue
            st.native_add(world, tu.World.STATIC, body, st.depsgraph,
                          simplify=cfg['convex_simplify'], prepared=body.pdata,
                          friction=cfg['friction'], restitution=0., density=0.)
        for source in st.sources:
            tu._cache_native_collision_assets(world, source.pdata)

    def advance(self, until):
        st, cfg, world = self.stream, self.cfg, self.world
        while self.frame < until:
            while len(self.handles) < len(st.drops):
                drop = st.drops[len(self.handles)]
                if drop.release > self.frame:
                    break
                q = drop.rotation
                handle = st.native_add(world, tu.World.DYNAMIC, drop.source, st.depsgraph,
                                       drop.start, (q.x, q.y, q.z, q.w), cfg['convex_simplify'],
                                       prepared=drop.source.pdata, instance_scale=drop.factor,
                                       friction=drop.friction, restitution=drop.restitution, density=drop.density)
                if handle < 0:
                    raise RuntimeError('Box3D 创建活动件失败 ' + drop.source.uid)
                self.handles.append(handle)
                if drop.target is not None:
                    self.targets.append(tuple(drop.target))
            if self.targets:
                world.point_springs(self.handles, self.targets, cfg['strength'], cfg['damping'], 1.)
            if not world.step(st.dt, cfg['substeps']):
                raise RuntimeError('Box3D 求解失败')
            self.frame += 1
        if self.handles:
            poses, _ = world.get_bulk(self.handles)
            st.dynamic_cache[:len(poses)] = poses

    def close(self):
        if self.world:
            self.world.close()
            self.world = None


def _floor(stream):
    """水平地板只铺在本次投放可达的范围，避免大坐标下的浮点损失。"""
    points = [stream.cursor, *stream.cfg.get('stroke', ()), *stream.cfg.get('targets', ())]
    for ob in stream.static_objs + stream.emitters:
        points.extend(ob.matrix_world @ Vector(c) for c in ob.bound_box)
    points.extend(d.start for d in stream.drops)
    xy = np.asarray(points, dtype=float)[:, :2]
    margin = max(128., stream.cfg['spread'] * 2., stream.cfg['radius'] * 2.)
    x, y = xy.min(0) - margin
    X, Y = xy.max(0) + margin
    z = stream.cfg['floor_z']
    return np.array([[[x, y, z], [X, y, z], [X, Y, z]], [[X, Y, z], [x, Y, z], [x, y, z]]])


class Bullet:
    name = 'Bullet'

    def __init__(self, stream):
        self.stream, self.cfg = stream, stream.cfg
        self.scene = None
        self.objects, self.meshes, self.moving = [], [], []
        self.source_mesh, self.anchor_mesh = {}, None
        self.frame = 0
        self.notes = ['实际使用 Blender Bullet。碰撞、惯量和阻尼离散方式与 Box3D 有差异。']
        differences = {
            'COMPOUND': '复合使用原版拆出的凸包，在 Bullet 里组成一个带子件的刚体。',
            'LOOSE': '散件保留分岛和自动分片，子块随同一刚体运动，接触间隙取决于 Bullet。',
            'CONTAINER': '容器使用原版内壁、底和可选盖，Bullet 快速投放时仍可能穿过薄壁。',
            'MANUAL': '手工复合按原版局部姿态建子件，非等比缩放按原版回退为各子件凸包。',
            'TERRAIN': '地形用原版采样的有孔上表面三角网，Bullet 没有使用 Box3D 高度场。',
        }
        used = {b.shape for b in stream.sources + stream.statics}
        self.notes.extend(v for k, v in differences.items() if k in used)
        if any(s.legacy for s in stream.sources):
            self.notes.append('显式指定旧版全局小写形体时，沿用工坊原来的 Bullet 网格和轴向。')
        if self.cfg['magnetized']:
            self.notes.append('每件一个独立运动锚和三轴弹簧，保持刚体碰撞和自由转动。')

    def _context(self):
        return bpy.context.temp_override(scene=self.scene, view_layer=self.view)

    def _mesh(self, verts, faces):
        mesh = bpy.data.meshes.new('工坊 · 投放碰撞网')
        self.meshes.append(mesh)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        return mesh

    def _object(self, mesh, p, q=None, factor=1.):
        ob = bpy.data.objects.new('工坊 · 投放临时件', mesh)
        self.objects.append(ob)
        self.scene.collection.objects.link(ob)
        ob.location = p
        ob.rotation_mode = 'QUATERNION'
        if q is not None:
            ob.rotation_quaternion = q
        ob.scale = (factor,) * 3
        return ob

    def _add(self, ob, role):
        with bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                                       selected_editable_objects=[ob]):
            if role == 'SPRING':
                if bpy.ops.rigidbody.constraint_add() != {'FINISHED'}:
                    raise RuntimeError('不能在试摆场景加入逐件弹簧')
                return ob.rigid_body_constraint
            if bpy.ops.rigidbody.object_add(type=role) != {'FINISHED'}:
                raise RuntimeError('不能在试摆场景加入刚体')
        rb = ob.rigid_body
        rb.use_margin = True
        rb.collision_margin = 0.
        rb.friction = self.cfg['friction']
        rb.restitution = 0.
        rb.collision_shape = 'MESH'
        return rb

    def _template(self, body):
        """一份来源只建一组网格。局部坐标已含原缩放，每次投放只乘随机倍率。"""
        identity = Quaternion((1, 0, 0, 0))
        if hasattr(body, 'legacy_tri'):
            center = (body.legacy_tri.min((0, 1)) + body.legacy_tri.max((0, 1))) * .5
            return self._mesh(*_vertices(body.legacy_tri - center)), 'MESH', Vector(), identity, []
        data = body.pdata
        if getattr(body, 'legacy', False):
            return (self._mesh(*_vertices(body.local)), SHAPES[body.shape.lower()],
                    Vector(body.center), Matrix(body.axis).to_quaternion(), [])
        if body.shape in {'MESH', 'TERRAIN'}:
            idx = data['indices']
            mesh = self._mesh(list(data['verts']), [idx[i:i+3] for i in range(0, len(idx), 3)])
            return mesh, 'MESH', Vector(), identity, []
        pieces = []
        for part in body.pieces:
            kind, p, q, verts, faces = piece_geometry(part)
            pieces.append((self._mesh(verts, faces), kind, p, q))
        if body.shape not in {'COMPOUND', 'LOOSE', 'CONTAINER', 'MANUAL'}:
            return (*pieces[0], [])
        # COMPOUND 只碰子形体，父件的包围盒为惯量和局部坐标提供参照。
        center = Vector(body.center if hasattr(body, 'center') else data['center'])
        mesh = self._mesh(*tu._box_geometry(*data['half']))
        return mesh, 'COMPOUND', center, identity, pieces

    def _place(self, body, start, rotation, factor=1.):
        mesh, kind, origin, axis, pieces = self.source_mesh[body.uid]
        center = start + rotation @ (origin * factor)
        ob = self._object(mesh, center, rotation @ axis, factor)
        children = []
        for child_mesh, child_kind, p, q in pieces:
            child = self._object(child_mesh, p - origin, q)
            child.parent = ob
            children.append((child, child_kind))
        return ob, kind, origin, axis, children

    def _bind(self, placed, role):
        ob, kind, _, _, children = placed
        rb = self._add(ob, role)
        rb.collision_shape = kind
        for child, child_kind in children:
            sub = self._add(child, role)
            sub.collision_shape = child_kind
        return rb

    def start(self):
        st, cfg = self.stream, self.cfg
        floor = _floor(st) if cfg['floor'] else None
        self.scene = scene = bpy.data.scenes.new('工坊 · Tumblify 临时世界')
        self.view = scene.view_layers[0]
        scene.render.fps = cfg['hz']
        scene.render.fps_base = 1.
        scene.frame_start, scene.frame_end = 1, 1048574
        # 原生 bp_apply_point_springs 的补偿固定为 +9.81 m/s²，并非任意重力清零。
        scene.gravity = (0., 0., (9.81 if cfg['magnetized'] else 0.) - cfg['gravity'])
        with self._context():
            if bpy.ops.rigidbody.world_add() != {'FINISHED'}:
                raise RuntimeError('此 Blender 不能建立刚体世界')
            world = scene.rigidbody_world
            world.substeps_per_frame = cfg['substeps']
            world.solver_iterations = 20
            world.point_cache.frame_start = 1
            world.point_cache.frame_end = scene.frame_end
            for body in st.sources + st.statics:
                self.source_mesh[body.uid] = self._template(body)
            if cfg['magnetized']:
                # 锚只定义力的作用点，自身不参与实物接触。
                self.anchor_mesh = self._mesh([(0, 0, 0), (.001, 0, 0), (0, .001, 0), (0, 0, .001)],
                                              [(0, 2, 1), (0, 1, 3), (0, 3, 2), (1, 2, 3)])
            bases = [self._place(b, b.base_p, b.base_q) for b in st.statics]
            if floor is not None:
                center = (floor.min((0, 1)) + floor.max((0, 1))) * .5
                ground = self._object(self._mesh(*_vertices(floor - center)), center)
            self.view.update()
            for placed in bases:
                self._bind(placed, 'PASSIVE')
            if floor is not None:
                self._add(ground, 'PASSIVE')
            self._append()
            scene.frame_set(1)

    def _spring(self, body, anchor, joint, target, release, mass):
        # 一开始两端重合，为零自然长度。锚在投放时才平移到各自目标点。
        # 弹簧只约束质心的位置，三个转角均不锁。锚从不与实物或别的锚碰撞。
        rb = self._add(anchor, 'PASSIVE')
        rb.collision_shape = 'BOX'
        rb.collision_collections = (False,) * 18 + (True, False)
        rb.kinematic = True
        slot = self._add(joint, 'SPRING')
        slot.type = 'GENERIC_SPRING'
        slot.spring_type = 'SPRING2'
        slot.object1, slot.object2 = anchor, body
        slot.disable_collisions = True
        for axis in 'xyz':
            setattr(slot, 'use_limit_lin_' + axis, False)
            setattr(slot, 'use_limit_ang_' + axis, False)
            setattr(slot, 'use_spring_' + axis, True)
            setattr(slot, 'spring_stiffness_' + axis, mass * self.cfg['strength'])
            # 高阻尼的尾段交由弹簧承担，避免单精度刚体阻尼被舍入为 1。
            extra = max(0., self.cfg['damping'] - 16.)
            setattr(slot, 'spring_damping_' + axis, mass * extra)
        anchor.keyframe_insert(data_path='location', frame=release - 1)
        anchor.location = target
        anchor.keyframe_insert(data_path='location', frame=release)
        anchor.location = joint.location

    def _append(self):
        pending = []
        for drop in self.stream.drops[len(self.moving):]:
            src = drop.source
            placed = self._place(src, drop.start, drop.rotation, drop.factor)
            center = placed[0].location.copy()
            if drop.target is not None:
                anchor, joint = self._object(self.anchor_mesh, center), self._object(None, center)
            else:
                anchor = joint = None
            pending.append((drop, placed, anchor, joint))
        if not pending:
            return
        self.view.update()
        for drop, placed, anchor, joint in pending:
            src = drop.source
            ob, _, origin, axis, _ = placed
            rb = self._bind(placed, 'ACTIVE')
            rb.collision_margin = min(.0001, min(src.pdata['half']) * drop.factor * .01)
            rb.mass = max(.001, drop.density * src.volume * drop.factor ** 3)
            rb.use_deactivation = False
            rb.friction, rb.restitution = drop.friction, drop.restitution
            # Bullet 每秒衰减为 (1-linear_damping)。按原生每步 v -= damping*v*dt
            # 的连续极限换算。加速衰减时避免浮点舍入到完全冻结的 1。
            rb.linear_damping = -math.expm1(-min(self.cfg['damping'], 16.)) if anchor else 0.
            rb.angular_damping = 0.
            release = drop.release + 2
            if release > 2 and self.frame == 0:
                # 未出生件不参与碰撞。直到释放前一帧一直保持运动学状态。
                rb.collision_collections = (False,) * 19 + (True,)
                rb.kinematic = True
                for prop in ('rigid_body.collision_collections', 'rigid_body.kinematic'):
                    ob.keyframe_insert(data_path=prop, frame=1)
                rb.collision_collections = (True,) + (False,) * 19
                rb.kinematic = False
                for prop in ('rigid_body.collision_collections', 'rigid_body.kinematic'):
                    ob.keyframe_insert(data_path=prop, frame=release)
            if anchor:
                self._spring(ob, anchor, joint, drop.target, release, rb.mass)
            self.moving.append((ob, drop, axis.inverted(), origin))

    def advance(self, until):
        if until + 1 > self.scene.frame_end:
            raise ValueError('投放加停留超过 Blender 的帧范围，请减少时长或频率')
        with self._context():
            self._append()
            while self.frame < until:
                self.frame += 1
                self.scene.frame_set(self.frame + 1)
            graph = bpy.context.evaluated_depsgraph_get()
            for i, (ob, drop, correction, origin) in enumerate(self.moving):
                matrix = ob.evaluated_get(graph).matrix_world
                q = (matrix.to_quaternion() @ correction).normalized()
                p = matrix.translation - q @ (origin * drop.factor)
                self.stream.dynamic_cache[i] = [*p, q.x, q.y, q.z, q.w]

    def close(self):
        if self.scene is None:
            return
        world = self.scene.rigidbody_world
        groups = [world.constraints, world.collection] if world else []
        actions = {ob.animation_data.action for ob in self.objects
                   if ob.animation_data and ob.animation_data.action}
        bpy.data.scenes.remove(self.scene)
        self.scene = None
        for ob in reversed(self.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        for group in groups:
            if group and not group.users:
                bpy.data.collections.remove(group)
        for mesh in self.meshes:
            if not mesh.users:
                bpy.data.meshes.remove(mesh)
        for action in actions:
            if not action.users:
                bpy.data.actions.remove(action)


def engine(stream):
    backend = stream.cfg['backend']
    if backend != 'bullet':
        try:
            api = tu.get_lib()
            if stream.cfg['magnetized'] and not api.has_point_springs:
                raise RuntimeError('当前原生桥缺少逐件磁吸入口')
        except (OSError, RuntimeError, AttributeError) as exc:
            if backend == 'box3d':
                raise RuntimeError('指定的 Box3D 原生桥不可用，未改用其他后端') from exc
            solver = Bullet(stream)
            solver.notes.insert(0, 'Box3D 原生桥缺失或不兼容，自动改用 Bullet。')
            return solver
        return Box3D(stream)
    return Bullet(stream)
