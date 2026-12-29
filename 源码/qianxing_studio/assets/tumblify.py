# SPDX-FileCopyrightText: 2026 CG Corner addons
# SPDX-License-Identifier: GPL-3.0-only
"""工坊投放面板和只读桥。原作者及许可见 reference_library/Tumblify/src/Tumblify/。

直接复用 Tumblify 的采样、朝向、随机权重、堆叠及沿面放置逻辑。
工坊只接收最终姿态组成的“复制”批次。来源、发射器和碰撞静物都留在原位。
"""
import bisect
import json
import math

import bpy
from bpy.props import (BoolProperty, BoolVectorProperty, CollectionProperty, EnumProperty,
                       FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty)
from bpy_extras import view3d_utils
from mathutils import Euler, Matrix, Quaternion, Vector

from ..project import live
from ..project.limits import MAX_PARTS, capacity
from .tumblify_schema import MATERIALS, DYNAMIC, STATIC
from .tumblify_solver import engine
from .tumblify_stream import Stream


def _positions(path, count):
    points = [Vector(p) for p in path]
    distance = [0.]
    for a, b in zip(points, points[1:]):
        distance.append(distance[-1] + (b - a).length)
    for i in range(count):
        t = distance[-1] * (i / max(1, count - 1))
        k = bisect.bisect_right(distance, t)
        if k >= len(points):
            yield points[-1]
        else:
            yield points[k - 1].lerp(points[k], (t - distance[k - 1]) / (distance[k] - distance[k - 1]))


def _finish(st, solver):
    st.finish()
    until = max(st.tick, st.drops[-1].release + 1) + math.ceil(st.cfg['settle'] * st.cfg['hz'])
    solver.advance(until)
    return st.result(solver.name, solver.notes)


def run(doc, obs, r, actor):
    """只读计算。结果的 operations 交给工坊 batch 预演，绝不自动采用。"""
    st = Stream(doc, obs, r['ids'], r['options'])
    cfg = st.cfg
    solver = engine(st)
    seconds = cfg['seconds']
    if not math.isfinite(seconds * cfg['hz']) or seconds * cfg['hz'] > 1048573:
        raise ValueError('投放时长超出单次模拟的帧范围')
    ticks = math.ceil(seconds * cfg['hz'])
    # 长按的第一下立即生效。其余批次由原实时循环的固定步累积器决定。
    schedule = [0] if st.fast_runtime else []
    for tick in range(ticks):
        schedule.extend([tick] * st.pulses(True))
        if len(schedule) + st.current_count > MAX_PARTS:
            capacity(len(schedule) + st.current_count, st.current_count, title='连续投放')
    if not cfg['snap']:
        capacity(len(schedule) * cfg['columns'] * cfg['stack'] + st.current_count,
                 st.current_count, title='连续投放')
    path = cfg.get('stroke', [list(st.cursor)])
    # 贴面画刷每次重新查询已经落下的实物，其余投放提前排好出生帧以省去逐帧建网。
    try:
        if cfg['snap']:
            solver.start()
        for tick, p in zip(schedule, _positions(path, len(schedule))):
            st.tick = tick
            if cfg['snap']:
                solver.advance(st.tick)
            st.point(p)
            st.emit()
        st.tick = ticks
        st.finish()
        if not cfg['snap']:
            solver.start()
        return _finish(st, solver)
    finally:
        solver.close()


_LABELS = ('自动识别', '长方体', '球', '胶囊', '圆柱', '凸包', '复合凸包', '散件复合', '容器', '手工复合', '地形', '网格表面')
_SHAPES = [(key, label, '') for key, label in zip(STATIC, _LABELS)]
_SOURCE = _SHAPES[:len(DYNAMIC)]
_DEFAULT = [('DEFAULT', '跟随默认', '')]


class QX_TumblePiece(bpy.types.PropertyGroup):
    kind: EnumProperty(name='子件', items=_SHAPES[1:6])
    pos: FloatVectorProperty(name='局部中心', size=3, subtype='XYZ', unit='LENGTH')
    angles: FloatVectorProperty(name='局部旋转', size=3, subtype='EULER')
    half: FloatVectorProperty(name='三轴半长', size=3, default=(.5, .5, .5), min=.00001, unit='LENGTH')
    radius: FloatProperty(name='半径', default=.25, min=.00001, unit='LENGTH')
    length: FloatProperty(name='半长', default=.5, min=0., unit='LENGTH')
    sides: IntProperty(name='边数', default=16, min=3, max=120)
    points: StringProperty(name='局部点列', description='JSON 格式，至少四个点，含子件自身位移和旋转')


class QX_TumbleMember(bpy.types.PropertyGroup):
    source_shape: EnumProperty(name='这件的碰撞', items=_DEFAULT + _SOURCE)
    static_shape: EnumProperty(name='静物碰撞', items=_DEFAULT + _SHAPES)
    pieces: CollectionProperty(type=QX_TumblePiece)
    container_form: EnumProperty(name='容器形状', items=[('AUTO', '自动', ''), ('BOX', '方筐', ''), ('ROUND', '圆筒', '')])
    container_wall_depth_override: FloatProperty(name='壁厚，零为自动', min=0., unit='LENGTH')
    container_open_top: BoolProperty(name='敞口', default=True)
    container_top_offset: FloatProperty(name='口沿升降', min=-100000., max=100000., unit='LENGTH')
    container_bottom_offset: FloatProperty(name='内底升降', min=-100000., max=100000., unit='LENGTH')
    terrain_resolution: IntProperty(name='最长边采样数', default=129, min=3, max=1025)
    mesh_quality: EnumProperty(name='表面细节', items=[('AUTO', '自动', ''), ('CUSTOM', '自定', ''), ('ORIGINAL', '原网格', '')])
    mesh_detail_percent: FloatProperty(name='保留比例', default=50., min=.1, max=100., subtype='PERCENTAGE')
    mesh_thickness_mode: EnumProperty(name='薄面加厚', items=[('AUTO', '两侧自动', ''), ('NONE', '不加厚', ''), ('INWARD', '向内', '')])
    mesh_thickness: FloatProperty(name='厚度', default=.01, min=0., unit='LENGTH')
    obj: PointerProperty(type=bpy.types.Object)
    weight: FloatProperty(name='权重', default=100., min=0., max=100.)
    density: FloatProperty(name='密度倍数', default=1., min=.01, max=100.)
    material: EnumProperty(name='碰撞材质', items=[
        (key, name, '') for key, name in zip(MATERIALS, ('混凝土', '橡胶', '塑料', '木材', '金属', '石材'))])


class QX_TumbleTarget(bpy.types.PropertyGroup):
    point: FloatVectorProperty(name='吸附点', size=3, subtype='XYZ', unit='LENGTH')


class QX_TumbleSettings(bpy.types.PropertyGroup):
    expanded: BoolProperty(name='连续投放与逐件磁吸')
    mode: EnumProperty(name='投放', items=[('brush', '画刷', '点击或按住左键连续画'),
                                        ('volume', '体积', '从球或指定物体的局部包围盒内投放'),
                                        ('surface', '表面', '在网格各面按面积和顶点组权重投放')])
    sources: CollectionProperty(type=QX_TumbleMember)
    emitters: CollectionProperty(type=QX_TumbleMember)
    statics: CollectionProperty(type=QX_TumbleMember)
    targets: CollectionProperty(type=QX_TumbleTarget)
    selected_statics: BoolProperty(name='仅用指定静物')
    height: FloatProperty(name='光标高度', default=2., unit='LENGTH')
    spread: FloatProperty(name='散布半径', default=0., min=0., unit='LENGTH')
    columns: IntProperty(name='列数', default=1, min=1, max=10)
    stack: IntProperty(name='每列件数', default=1, min=1, max=10)
    rotation: FloatVectorProperty(name='画刷朝向', size=3, subtype='EULER', unit='ROTATION')
    snap: BoolProperty(name='贴面并对齐法线')
    scale_min: FloatProperty(name='最小倍率', default=1., min=.05, max=10.)
    scale_max: FloatProperty(name='最大倍率', default=1., min=.05, max=10.)
    brush_axes: BoolVectorProperty(name='画刷随机转向', size=3, default=(False, False, False))
    axes: BoolVectorProperty(name='随机转向', size=3, default=(True, True, True))
    radius: FloatProperty(name='球半径', default=1.25, min=.05, max=50., unit='LENGTH')
    vertex_group: StringProperty(name='顶点组')
    rate: FloatProperty(name='件/秒', default=20., min=1., max=2000.)
    seconds: FloatProperty(name='投放秒数', default=1., min=0.)
    settle: FloatProperty(name='停投后模拟秒数', default=3., min=0., max=60.)
    magnetized: BoolProperty(name='逐件磁吸')
    surface_magnet: BoolProperty(name='回吸各自的表面采样点', default=True)
    strength: FloatProperty(name='吸力', default=55., min=1., max=300.)
    damping: FloatProperty(name='阻尼', default=10., min=0., max=50.)
    floor: BoolProperty(name='附加水平地面', default=True)
    floor_z: FloatProperty(name='地面高度', unit='LENGTH')
    friction: FloatProperty(name='静物摩擦', default=.7, min=0., max=2.)
    gravity: FloatProperty(name='重力', default=9.81, min=0., max=1000.)
    precision: EnumProperty(name='画刷精度', items=[
        ('LOW', '低 · 30 Hz × 1', ''), ('MEDIUM', '中 · 60 Hz × 2', ''),
        ('HIGH', '高 · 120 Hz × 4', ''), ('CUSTOM', '自定', '')], default='MEDIUM')
    hz: IntProperty(name='每秒步数', default=30, min=10, max=240)
    substeps: IntProperty(name='子步', default=1, min=1, max=64)
    collider: EnumProperty(name='来源默认碰撞', items=_SOURCE, default='DETECT')
    convex_simplify: FloatProperty(name='凸包简化', default=.65, min=0., max=1.)
    compound_max_hulls: IntProperty(name='复合最多块数', default=8, min=2, max=32)
    loose_max_parts: IntProperty(name='散件最多块数', default=32, min=1, max=128)
    loose_auto_split_connected: BoolProperty(name='自动切分相连的面', default=True)
    loose_split_angle: FloatProperty(name='分片角度', subtype='ANGLE', default=math.radians(28),
                                    min=math.radians(3), max=math.radians(90))
    auto_fit_tolerance: FloatProperty(name='拟合容差', default=.035, min=.005, max=.15, precision=3)
    backend: EnumProperty(name='物理引擎', items=[('auto', '自动优先 Box3D', ''),
                           ('box3d', '只用 Box3D', ''), ('bullet', 'Blender Bullet', '')])
    seed: IntProperty(name='随机种子')
    details: BoolProperty(name='碰撞与物理参数')


class QX_OT_tumble_list(bpy.types.Operator):
    bl_idname = 'qx.tumble_list'
    bl_label = '设置本次投放'
    section: EnumProperty(items=[('sources', '来源', ''), ('emitters', '发射器', ''),
                                 ('statics', '静物', ''), ('targets', '磁吸点', '')])
    index: IntProperty(default=-1)

    def execute(self, context):
        settings = context.window_manager.qx_tumble
        rows = getattr(settings, self.section)
        if self.index >= 0:
            if self.index < len(rows):
                rows.remove(self.index)
        elif self.index == -2:
            rows.clear()
        elif self.section == 'targets':
            rows.add().point = context.scene.cursor.location
        else:
            known = {row.obj for row in rows}
            for ob in context.selected_objects:
                if ob.type == 'MESH' and not ob.get('qx_preview') and ob not in known:
                    rows.add().obj = ob
            if not len(rows):
                self.report({'WARNING'}, '请先选中原稿网格')
                return {'CANCELLED'}
        return {'FINISHED'}


class QX_OT_tumble_piece(bpy.types.Operator):
    bl_idname = 'qx.tumble_piece'
    bl_label = '编辑手工碰撞子件'
    section: EnumProperty(items=[('sources', '来源', ''), ('statics', '静物', ''), ('emitters', '发射器', '')])
    member: IntProperty(min=0)
    index: IntProperty(default=-1)

    def execute(self, context):
        rows = getattr(context.window_manager.qx_tumble, self.section)
        if self.member >= len(rows):
            return {'CANCELLED'}
        pieces = rows[self.member].pieces
        if self.index < 0:
            pieces.add()
        elif self.index < len(pieces):
            pieces.remove(self.index)
        return {'FINISHED'}


def _piece_record(part):
    if part.kind == 'HULL':
        return dict(kind='HULL', points=json.loads(part.points))
    args = {'BOX': list(part.half), 'SPHERE': [part.radius, 0, 0],
            'CYLINDER': [part.length, part.radius, part.sides],
            'CAPSULE': [part.length, part.radius, 0]}
    q = Euler(part.angles, 'XYZ').to_quaternion()
    return dict(kind=part.kind, pos=list(part.pos), rot=[q.x, q.y, q.z, q.w], params=args[part.kind])


_FIELDS = {'CONTAINER': ('container_form', 'container_wall_depth_override', 'container_open_top',
                         'container_top_offset', 'container_bottom_offset'),
           'TERRAIN': ('terrain_resolution',),
           'MESH': ('mesh_quality', 'mesh_detail_percent', 'mesh_thickness_mode', 'mesh_thickness')}


def _shape_options(ui, by_obj, opts):
    sources, statics, fields = {}, {}, {}
    rows = list(ui.sources)
    if ui.selected_statics:
        rows.extend(ui.statics)
    if ui.mode == 'surface':
        rows.extend(ui.emitters)
    for i, row in enumerate(rows):
        uid = by_obj[row.obj]
        if i < len(ui.sources):
            shape = row.source_shape
            if shape != 'DEFAULT':
                sources[uid] = shape
            else:
                shape = ui.collider
        else:
            shape = row.static_shape
            if shape == 'DEFAULT':
                continue
            if uid in statics:
                raise ValueError('表面发射器和静物是同一件，请只在一处指定碰撞形体')
            statics[uid] = shape
        if shape == 'MANUAL' and row.pieces:
            fields[uid] = dict(manual_parts=[_piece_record(p) for p in row.pieces])
        elif shape in _FIELDS:
            fields[uid] = {key: getattr(row, key) for key in _FIELDS[shape]}
    opts.update(source_colliders=sources, static_colliders=statics, collision_settings=fields,
                convex_simplify=ui.convex_simplify, compound_max_hulls=ui.compound_max_hulls,
                loose_max_parts=ui.loose_max_parts, loose_auto_split_connected=ui.loose_auto_split_connected,
                loose_split_angle=max(math.radians(3), min(math.radians(90), ui.loose_split_angle)),
                auto_fit_tolerance=max(.005, min(.15, ui.auto_fit_tolerance)))


def _inputs(context):
    if context.mode != 'OBJECT' or context.scene.get('qx_return'):
        raise ValueError('请先回到原稿的物体模式')
    doc, obs, _ = live.sync()
    by_obj = {ob: k for k, ob in obs.items()}
    ui = context.window_manager.qx_tumble
    brush, surface = ui.mode == 'brush', ui.mode == 'surface'

    def keys(rows):
        if any(not row.obj or row.obj not in by_obj for row in rows):
            raise ValueError('有物件已不在本稿，请从投放列表中移除')
        return [by_obj[row.obj] for row in rows]

    emitters = [] if brush else keys(ui.emitters)
    ids = keys(ui.sources) or [by_obj[o] for o in context.selected_objects if o in by_obj
                               and o.type == 'MESH' and by_obj[o] not in emitters]
    if not ids:
        raise ValueError('请指定投放来源，或直接选中来源网格')
    mag = ui.surface_magnet if surface else ui.magnetized
    opts = dict(mode=ui.mode, seed=ui.seed, seconds=ui.seconds, settle=ui.settle, backend=ui.backend,
                scale_min=ui.scale_min, scale_max=ui.scale_max, emitters=emitters,
                collider=ui.collider, floor=ui.floor, floor_z=ui.floor_z,
                gravity=ui.gravity, friction=ui.friction, magnetized=mag,
                axis_random=list(ui.brush_axes if brush else ui.axes),
                weights={k: row.weight for k, row in zip(ids, ui.sources)},
                materials={k: row.material for k, row in zip(ids, ui.sources)},
                mass_multiplier={k: row.density for k, row in zip(ids, ui.sources)})
    if mag:
        opts.update(strength=ui.strength, damping=ui.damping)
        if ui.targets:
            opts['targets'] = [list(t.point) for t in ui.targets]
    if ui.selected_statics:
        opts['statics'] = keys(ui.statics)
    if brush:
        opts.update(columns=ui.columns, stack=ui.stack, rotation=list(map(math.degrees, ui.rotation)),
                    spread=ui.spread, snap=ui.snap)
    else:
        opts.update(rate=ui.rate, radius=ui.radius)
        if surface:
            opts['vertex_group'] = ui.vertex_group
    if brush and ui.precision != 'CUSTOM':
        opts['hz'], opts['substeps'] = {'LOW': (30, 1), 'MEDIUM': (60, 2), 'HIGH': (120, 4)}[ui.precision]
    else:
        opts.update(hz=ui.hz, substeps=ui.substeps)
    _shape_options(ui, by_obj, opts)
    return doc, obs, ids, opts


def _preview(result, operator):
    from ..bridge.api import run_request
    current, _, _ = live.sync()
    if result['project'] != current.project_uid or result['revision'] != current.revision:
        raise ValueError('投放期间原稿有变动，未应用旧的试摆结果')
    run_request(dict(cmd='batch', label='连续投放 · ' + result['backend'], preview_only=True,
                     operations=result['operations']), 'user')
    operator.report({'INFO'}, f"{result['backend']} · {result['count']} 件已试摆，请看图后决定是否采用")


class QX_OT_tumble_preview(bpy.types.Operator):
    bl_idname = 'qx.tumble_preview'
    bl_label = '定时投放并试摆'
    bl_description = '从发射器或三维游标依次投放，模拟到指定时间，只生成试摆'

    def execute(self, context):
        try:
            doc, obs, ids, opts = _inputs(context)
            _preview(run(doc, obs, dict(ids=ids, options=opts), 'user'), self)
            return {'FINISHED'}
        except Exception as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


_active = {}


class QX_OT_tumble_paint(bpy.types.Operator):
    bl_idname = 'qx.tumble_paint'
    bl_label = '在视口连续投放'
    bl_description = '左键按住投放，E 暂停画刷或开关发射器。回车试摆，Esc 取消'
    bl_options = {'BLOCKING'}

    def invoke(self, context, event):
        if context.area.type != 'VIEW_3D' or _active:
            self.report({'WARNING'}, '请在三维视图操作，一次只开一个投放会话')
            return {'CANCELLED'}
        self.solver = self.timer = self.handle = None
        self.area, self.scene, self.wm = context.area, context.scene, context.window_manager
        self.region = next(r for r in self.area.regions if r.type == 'WINDOW')
        self.view = context.space_data.region_3d
        self.enabled, self.held, self.continuous = True, False, False
        self.adjust, self.inside, self.batches = None, False, {}
        try:
            doc, obs, ids, opts = _inputs(context)
            self.st = st = Stream(doc, obs, ids, opts)
            self.solver = engine(st)
            self.solver.start()
            self.height = self.wm.qx_tumble.height
            self.cursor = context.scene.cursor.location.copy()
            self.cursor.z = self.height
            self.ray = None
            self._move(event)
            self.handle = bpy.types.SpaceView3D.draw_handler_add(self._draw, (), 'WINDOW', 'POST_VIEW')
            self.timer = self.wm.event_timer_add(st.dt, window=context.window)
            self.wm.modal_handler_add(self)
            _active['paint'] = self
            self._header()
            return {'RUNNING_MODAL'}
        except Exception as exc:
            self._close()
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

    def _close(self):
        if self.timer is not None:
            self.wm.event_timer_remove(self.timer)
            self.timer = None
        if self.handle is not None:
            bpy.types.SpaceView3D.draw_handler_remove(self.handle, 'WINDOW')
            self.handle = None
        self.batches.clear()
        _active.pop('paint', None)
        if self.solver is not None:
            self.solver.close()
            self.solver = None
        try:
            self.area.header_text_set(None)
            self.area.tag_redraw()
        except ReferenceError:
            pass

    def cancel(self, context):
        self._close()

    def _header(self):
        st = self.st
        if self.adjust:
            controls = '左右拖动，Shift 微调，左键确认，右键撤回'
            if self.adjust[0] == 'R':
                controls = 'X/Y/Z 选旋转轴，' + controls
        elif st.fast_runtime:
            controls = ('左键连画 · V 贴面 · S 散布 · R 转向 · 右键换件 · ± 列数 · Shift ± 堆叠'
                        if self.enabled else '已暂停，E 继续')
        else:
            controls = ('投放中' if self.continuous or self.held else 'E 持续投放') + f" · ± 调速 {st.cfg['rate']:.1f} 件/秒"
        self.area.header_text_set(
            f'{self.solver.name} · 已投 {len(st.drops)} 件 · {controls} · 回车试摆 · Esc 取消')

    def _draw(self):
        if bpy.context.area != self.area or bpy.context.scene != self.scene:
            return
        import gpu
        from gpu_extras.batch import batch_for_shader
        st = self.st
        shader = gpu.shader.from_builtin('UNIFORM_COLOR')

        def mesh(source, p, q, scale, preview=False):
            if source.uid not in self.batches:
                pos = source.tri.reshape(-1, 3).astype('f')
                edges = source.tri[:, [0, 1, 1, 2, 2, 0], :].reshape(-1, 3).astype('f')
                self.batches[source.uid] = (batch_for_shader(shader, 'TRIS', {'pos': pos}),
                                            batch_for_shader(shader, 'LINES', {'pos': edges}))
            fill, wire = self.batches[source.uid]
            with gpu.matrix.push_pop():
                gpu.matrix.multiply_matrix(Matrix.LocRotScale(p, q, Vector((scale,) * 3)))
                shader.bind()
                shader.uniform_float('color', (.15, .95, .5, .24) if preview else (.04, .55, 1., .42))
                fill.draw(shader)
                shader.uniform_float('color', (.45, 1., .68, .92) if preview else (.30, .85, 1., .6))
                wire.draw(shader)

        prior_depth, prior_blend = gpu.state.depth_test_get(), gpu.state.blend_get()
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_test_set('LESS_EQUAL')
        try:
            lines = []
            for drop, pose in zip(st.drops, st.dynamic_cache):
                q = Quaternion((pose[6], *pose[3:6]))
                mesh(drop.source, Vector(pose[:3]), q, drop.factor)
                if drop.target is not None:
                    lines.extend((tuple(pose[:3]), tuple(drop.target)))
            if self.inside and (st.fast_runtime or not st.emitters):
                for spec in st.fast_stack_specs:
                    mesh(*spec, preview=True)
                radius = st.settings.fast_spread if st.fast_runtime else st.cfg['radius']
                center = st.fast_preview_target if st.fast_runtime else st.cursor
                normal = (st.fast_snap_normal if st.fast_snap_enabled and st.fast_snap_valid
                          else Euler(st.settings.fast_emitter_rotation, 'XYZ').to_matrix().col[2])
                a = normal.orthogonal().normalized()
                b = normal.cross(a).normalized()
                pairs = ((a, b),) if st.fast_runtime else ((a, b), (a, normal), (b, normal))
                for u, v in pairs:
                    for j in range(48):
                        for t in (j, j + 1):
                            angle = math.tau * t / 48.
                            lines.append(tuple(center + radius * (math.cos(angle) * u + math.sin(angle) * v)))
            if lines:
                shader.bind()
                shader.uniform_float('color', (1., .72, .14, .9))
                batch_for_shader(shader, 'LINES', {'pos': lines}).draw(shader)
        finally:
            gpu.state.depth_test_set(prior_depth)
            gpu.state.blend_set(prior_blend)

    def _move(self, event):
        region = self.region
        x, y = event.mouse_x - region.x, event.mouse_y - region.y
        self.inside = (0 <= x < region.width and 0 <= y < region.height
                       and not any(r.type in {'UI', 'TOOLS'} and r.width > 1
                                   and r.x <= event.mouse_x < r.x + r.width for r in self.area.regions))
        if not self.inside:
            self.held = False
            return
        o = view3d_utils.region_2d_to_origin_3d(region, self.view, (x, y),
                                               clamp=max(100., 10. * self.view.view_distance))
        direction = view3d_utils.region_2d_to_vector_3d(region, self.view, (x, y))
        self.ray = o, direction
        if abs(direction.z) > 1.e-6:
            self.cursor = o + direction * ((self.height - o.z) / direction.z)
        else:
            self.cursor = view3d_utils.region_2d_to_location_3d(region, self.view, (x, y), self.cursor)
        self.st.point(self.cursor, self.ray)

    def _rotate(self, rotation):
        st = self.st
        old = Euler(st.settings.fast_emitter_rotation, 'XYZ').to_quaternion()
        delta = rotation @ old.inverted()
        for members in getattr(st, 'fast_batch_members', []):
            for member in members:
                member[1] = (delta @ member[1]).normalized()
        st.fast_batch_samples = [delta @ v for v in getattr(st, 'fast_batch_samples', [])]
        st.settings.fast_emitter_rotation = tuple(rotation.to_euler('XYZ'))

    def _adjust(self, event):
        mode, start, initial, axis = self.adjust
        if mode == 'R' and event.type in {'X', 'Y', 'Z'} and event.value == 'PRESS':
            axis = event.type
            self.adjust = mode, start, initial, axis
        finish = event.value == 'PRESS' and event.type in {'ESC', 'RIGHTMOUSE', 'RET', 'NUMPAD_ENTER', 'LEFTMOUSE', mode}
        delta = (event.mouse_x - start) * (.001 if event.shift else .01)
        if finish:
            if event.type in {'ESC', 'RIGHTMOUSE'}:
                delta = 0.
            self.adjust = None
        if mode == 'S':
            self.st.settings.fast_spread = max(0., initial + delta)
        else:
            self._rotate(Quaternion(Vector((axis == 'X', axis == 'Y', axis == 'Z')), delta) @ initial)
        self.st.point(self.cursor, self.ray)

    def _event(self, context, event):
        st = self.st
        key, press = event.type, event.value == 'PRESS'
        if context.scene != self.scene or context.area != self.area:
            raise ValueError('已离开投放视图，取消临时模拟')
        if self.adjust and key != 'TIMER':
            self._adjust(event)
        elif key == 'ESC' and press:
            self._close()
            return {'CANCELLED'}
        elif key in {'RET', 'NUMPAD_ENTER'} and press:
            result = _finish(st, self.solver)
            self._close()
            _preview(result, self)
            return {'FINISHED'}
        elif key == 'MOUSEMOVE':
            self._move(event)
        elif key == 'TIMER':
            if event.timer != self.timer or not self.enabled:
                return {'PASS_THROUGH'}
            if st.fast_runtime and st.fast_snap_enabled and self.inside:
                st.point(self.cursor, self.ray)
            for _ in range(st.pulses(self.continuous or self.held)):
                if not st.emit() and st.fast_runtime:
                    self.held = False
                    st.acc = 0.
                    break
            if st.drops:
                st.tick += 1
                self.solver.advance(st.tick)
        elif key == 'LEFTMOUSE':
            if press and self.enabled:
                self._move(event)
                if self.inside:
                    self.held = not st.fast_runtime or st.emit()
                    if st.fast_runtime:
                        st.acc = 0.
            if event.value == 'RELEASE':
                self.held = False
                if st.fast_runtime:
                    st.acc = 0.
        elif key == 'E' and press:
            if st.fast_runtime:
                self.enabled = not self.enabled
                self.held, st.acc = False, 0.
            else:
                self.continuous = not self.continuous
        elif key == 'R' and event.shift and press:
            s = st.settings
            s.fast_random_rotation = not s.fast_random_rotation
            s.advanced_random_rotation = s.fast_random_rotation
            if not any((s.random_rot_x, s.random_rot_y, s.random_rot_z)):
                s.fast_random_rot_x = s.fast_random_rot_y = s.fast_random_rot_z = True
                s.random_rot_x = s.random_rot_y = s.random_rot_z = True
            st.point(self.cursor, self.ray, reset=True)
        elif key in {'MINUS', 'NUMPAD_MINUS', 'EQUAL', 'NUMPAD_PLUS'} and press:
            change = -1 if key in {'MINUS', 'NUMPAD_MINUS'} else 1
            if st.fast_runtime:
                attr = 'fast_stack_count' if event.shift else 'fast_objects_per_tick'
                setattr(st.settings, attr, max(1, min(10, getattr(st.settings, attr) + change)))
                st.point(self.cursor, self.ray)
            else:
                st.cfg['rate'] = max(1., min(2000., st.cfg['rate'] * 1.25 ** change))
        elif st.fast_runtime and press and key == 'V':
            self.held, st.acc = False, 0.
            st.fast_snap_enabled = not st.fast_snap_enabled
            st.point(self.cursor, self.ray)
        elif st.fast_runtime and press and key in {'S', 'R'}:
            self.held, st.acc = False, 0.
            value = st.settings.fast_spread if key == 'S' else Euler(st.settings.fast_emitter_rotation).to_quaternion()
            self.adjust = key, event.mouse_x, value, 'Z'
        elif st.fast_runtime and press and key == 'RIGHTMOUSE':
            st._fast_preview_create(st.context, st._fast_choose_preview_source(True))
        elif key in {'WHEELUPMOUSE', 'WHEELDOWNMOUSE'} and (event.ctrl or event.shift):
            factor = 1.12 if key == 'WHEELUPMOUSE' else 1. / 1.12
            if st.fast_runtime:
                st.fast_preview_scale = max(.05, min(20., st.fast_preview_scale * factor))
            else:
                st.cfg['radius'] = max(.05, min(50., st.cfg['radius'] * factor))
            st.point(self.cursor, self.ray)
        elif key in {'MIDDLEMOUSE', 'WHEELUPMOUSE', 'WHEELDOWNMOUSE', 'TRACKPADPAN', 'TRACKPADZOOM',
                     'NDOF_MOTION', 'NUMPAD_0', 'NUMPAD_1', 'NUMPAD_3', 'NUMPAD_5', 'NUMPAD_7'}:
            return {'PASS_THROUGH'}
        self._header()
        self.area.tag_redraw()
        return {'RUNNING_MODAL'}

    def modal(self, context, event):
        try:
            return self._event(context, event)
        except Exception as exc:
            self._close()
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


def _shape_row(layout, ui, key, index, member):
    prop = 'source_shape' if key == 'sources' else 'static_shape'
    layout.prop(member, prop)
    value = getattr(member, prop)
    if key == 'sources' and value == 'DEFAULT':
        value = ui.collider
    for name in _FIELDS.get(value, ()):
        if name == 'mesh_detail_percent' and member.mesh_quality != 'CUSTOM':
            continue
        if name == 'mesh_thickness' and member.mesh_thickness_mode != 'INWARD':
            continue
        layout.prop(member, name)
    if value == 'MANUAL':
        if not member.pieces:
            layout.label(text='留空先读原手工记录，没有则按散件算')
        for j, piece in enumerate(member.pieces):
            box = layout.box()
            row = box.row(align=True)
            row.prop(piece, 'kind', text=str(j + 1))
            op = row.operator('qx.tumble_piece', text='', icon='X')
            op.section, op.member, op.index = key, index, j
            if piece.kind == 'HULL':
                box.prop(piece, 'points')
                continue
            box.prop(piece, 'pos')
            if piece.kind != 'SPHERE':
                box.prop(piece, 'angles')
            box.prop(piece, 'half' if piece.kind == 'BOX' else 'radius')
            if piece.kind in {'CAPSULE', 'CYLINDER'}:
                box.prop(piece, 'length', text='直段半长 · Y 轴' if piece.kind == 'CAPSULE' else '半高 · Y 轴')
            if piece.kind == 'CYLINDER':
                box.prop(piece, 'sides')
        op = layout.operator('qx.tumble_piece', text='添加手工碰撞子件', icon='ADD')
        op.section, op.member, op.index = key, index, -1


def _list(layout, ui, key, title):
    current = getattr(ui, key)
    row = layout.row(align=True)
    label = '把游标记为下一件的吸附点' if key == 'targets' else '添加所选' + title
    op = row.operator('qx.tumble_list', text=label, icon='ADD')
    op.section = key
    if current:
        op = row.operator('qx.tumble_list', text='', icon='TRASH')
        op.section, op.index = key, -2
    for i, member in enumerate(current):
        row = layout.row(align=True)
        if key == 'targets':
            row.prop(member, 'point', text=str(i + 1))
        else:
            row.label(text=member.obj.name if member.obj else '已移除', icon='MESH_DATA')
            if key == 'sources':
                row.prop(member, 'weight', text='权重')
        op = row.operator('qx.tumble_list', text='', icon='X')
        op.section, op.index = key, i
        if key == 'sources':
            line = layout.row(align=True)
            line.prop(member, 'material', text='')
            line.prop(member, 'density', text='密度倍数')
        if key in {'sources', 'statics'} or (key == 'emitters' and ui.mode == 'surface'):
            _shape_row(layout, ui, key, i, member)


def draw(layout, context):
    ui = context.window_manager.qx_tumble
    box = layout.box()
    box.prop(ui, 'expanded', icon='TRIA_DOWN' if ui.expanded else 'TRIA_RIGHT', emboss=False)
    if not ui.expanded:
        return
    box.row().prop(ui, 'mode', expand=True)
    _list(box, ui, 'sources', '来源')
    if not ui.sources:
        box.label(text='来源留空时用当前所选网格')
    brush, surface = ui.mode == 'brush', ui.mode == 'surface'
    if brush:
        box.prop(ui, 'snap')
        if not ui.snap:
            box.prop(ui, 'height')
        box.prop(ui, 'spread')
        row = box.row(align=True)
        row.prop(ui, 'columns')
        row.prop(ui, 'stack')
        box.prop(ui, 'rotation')
    else:
        _list(box, ui, 'emitters', '发射器')
        if surface:
            if len(ui.emitters) == 1 and ui.emitters[0].obj:
                box.prop_search(ui, 'vertex_group', ui.emitters[0].obj, 'vertex_groups')
            else:
                box.label(text='请指定一个网格表面', icon='INFO')
        elif not ui.emitters:
            box.prop(ui, 'radius')
            box.prop(ui, 'height')
        box.prop(ui, 'rate')
    row = box.row(align=True)
    row.prop(ui, 'scale_min')
    row.prop(ui, 'scale_max')
    row = box.row(align=True)
    row.label(text='随机旋转')
    for i, axis in enumerate('XYZ'):
        row.prop(ui, 'brush_axes' if brush else 'axes', text=axis, index=i, toggle=True)
    box.prop(ui, 'surface_magnet' if surface else 'magnetized')
    if ui.surface_magnet if surface else ui.magnetized:
        row = box.row(align=True)
        row.prop(ui, 'strength')
        row.prop(ui, 'damping')
        _list(box, ui, 'targets', '')
        if ui.targets:
            box.label(text='自定吸附点按投放顺序一件一个')
        elif not surface:
            box.label(text='未指定吸附点时各自回吸到出生位置')
    box.prop(ui, 'details', icon='TRIA_DOWN' if ui.details else 'TRIA_RIGHT', emboss=False)
    if ui.details:
        box.prop(ui, 'backend')
        box.prop(ui, 'collider')
        box.prop(ui, 'convex_simplify')
        box.prop(ui, 'compound_max_hulls')
        box.prop(ui, 'loose_max_parts')
        box.prop(ui, 'loose_auto_split_connected')
        if ui.loose_auto_split_connected:
            box.prop(ui, 'loose_split_angle')
        box.prop(ui, 'auto_fit_tolerance')
        box.prop(ui, 'selected_statics')
        if ui.selected_statics:
            _list(box, ui, 'statics', '静物')
        row = box.row(align=True)
        row.prop(ui, 'floor')
        if ui.floor:
            row.prop(ui, 'floor_z')
        box.prop(ui, 'friction')
        box.prop(ui, 'gravity')
        if brush:
            box.prop(ui, 'precision')
        if not brush or ui.precision == 'CUSTOM':
            row = box.row(align=True)
            row.prop(ui, 'hz')
            row.prop(ui, 'substeps')
        box.prop(ui, 'seed')
    box.prop(ui, 'settle')
    box.operator('qx.tumble_paint', icon='BRUSH_DATA')
    box.label(text='左键长按，E 开关，回车试摆，Esc 取消')
    if brush:
        box.label(text='V 贴面，S 散布，R 转向，Shift R 随机')
    row = box.row(align=True)
    row.prop(ui, 'seconds')
    row.operator('qx.tumble_preview', text='定时试摆', icon='TIME')


_CLASSES = (QX_TumblePiece, QX_TumbleMember, QX_TumbleTarget, QX_TumbleSettings, QX_OT_tumble_list, QX_OT_tumble_piece,
            QX_OT_tumble_preview, QX_OT_tumble_paint)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.WindowManager.qx_tumble = PointerProperty(type=QX_TumbleSettings, options={'SKIP_SAVE'})


def unregister():
    if 'paint' in _active:
        _active['paint']._close()
    if hasattr(bpy.types.WindowManager, 'qx_tumble'):
        del bpy.types.WindowManager.qx_tumble
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
