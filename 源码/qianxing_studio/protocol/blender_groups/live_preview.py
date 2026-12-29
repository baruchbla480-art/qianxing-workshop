"""Non-destructive 3D output overlay and empty-root guides.

Ported from Miliastra-Blender-Toolkit live_preview.py and root_preview.py,
GPL-3.0, 97402a1e49f1. The 0.35 s refresh now keeps per-instance GPU batches
instead of copying meshes, assigning new materials or saving guide objects.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import bpy
from bpy.app.handlers import persistent
from mathutils import Matrix
import numpy as np

from .ownership import Hierarchy, LEAVES
from .prefabs import instance_ids, world_matrices, output_matrix, _placement
from ...project import live, colors
from ..appearance import normalize_appearance, strict_bool


ROOT_POINTS = np.array([(x*.5, y*.5, z) for x in (-1, 1) for y in (-1, 1) for z in (0, 1)], float)
ROOT_EDGES = np.array([(i, i ^ (1 << axis)) for i in range(8) for axis in range(3) if not (i & (1 << axis))],
                      np.int32)
ROOT_EDGES.setflags(write=False)
ROOT_POINTS.setflags(write=False)
TICK = .35
MANUAL_GEOMETRY = frozenset(('MESH', 'CURVE', 'SURFACE', 'FONT', 'META'))


@dataclass
class Overlay:
    uid: str
    label: str
    points: np.ndarray
    edges: np.ndarray
    triangles: np.ndarray | None
    color: tuple
    signature: tuple
    batches: tuple | None = None


@dataclass
class View:
    output: dict = field(default_factory=dict)
    guides: dict = field(default_factory=dict)
    pending: set = field(default_factory=set)
    geometry: set = field(default_factory=set)
    transforms: dict | None = None
    units: dict | None = None
    revision: int | None = None
    dirty: bool = False
    show_roots: bool = False
    show_output: bool = False
    busy: bool = False
    error: str = ''
    last: dict = field(default_factory=dict)


_views = {}
_handles = []
_scene_key = None


def _scene(context):
    return getattr(context, 'scene', context)


def _view(context):
    return _views.setdefault(_scene(context).as_pointer(), View())


def _redraw():
    wm = getattr(bpy.context, 'window_manager', None)
    if wm:
        for window in wm.windows:
            if window.screen:
                for area in window.screen.areas:
                    if area.type == 'VIEW_3D':
                        area.tag_redraw()


def _activate(context):
    global _scene_key
    key = _scene(context).as_pointer()
    if _scene_key is not None and _scene_key != key:
        _views.clear()
    _scene_key = key
    if not bpy.app.background and not _handles:
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw, (), 'WINDOW', 'POST_VIEW'))
        _handles.append(bpy.types.SpaceView3D.draw_handler_add(_labels, (), 'WINDOW', 'POST_PIXEL'))
    if not bpy.app.timers.is_registered(preview_tick):
        bpy.app.timers.register(preview_tick, first_interval=TICK, persistent=False)
    return _view(context)


def overlays(context, kind='output'):
    """Inspect the same vertex buffers sent to the GPU, including in background tests."""
    view = _views.get(_scene(context).as_pointer())
    if view is None:
        return {}
    return dict(view.output if kind == 'output' else view.guides)


def status(context):
    view = _views.get(_scene(context).as_pointer())
    if not view:
        return dict(output=False, roots=False, error='')
    return dict(output=view.show_output, roots=view.show_roots, error=view.error)


def clear_output_preview(context):
    view = _views.get(_scene(context).as_pointer())
    if view:
        view.output.clear()
        view.show_output = False
        view.transforms = view.units = None
        view.error = ''
        _redraw()


def clear_guides(context):
    view = _views.get(_scene(context).as_pointer())
    if view:
        view.guides.clear()
        view.show_roots = False
        view.error = ''
        _redraw()


def _material(part, parent, obj):
    current = normalize_appearance(part.appearance)
    source = normalize_appearance(parent.appearance) if parent is not None else None
    tint = source if source and source.override_decor_color and source.custom_color_enabled else current
    material = source if source and source.override_decor_material and source.custom_material_enabled else current
    finish = source if source and source.override_decor_finish and source.custom_finish_enabled else current
    base = np.array(obj.color[:3], float)
    if part.kind == 'primitive':
        base = np.ones(3)
    if material.custom_material_enabled:
        base = np.array((.56, .83, .94) if material.fill_material == 6710 else (.43, .42, .39))
    if tint.custom_color_enabled:
        col = np.array(colors.rgba(tint.color_rgb)[:3])
        strength = tint.color_strength / 100.
        base = base*(1-strength) + (base*col if tint.blend_mode == 6701 else col)*strength
    if finish.custom_finish_enabled:
        base = base*(1. - .15*finish.metallic/100.) + .12*finish.smoothness/100.
    return (*tuple(float(v) for v in np.clip(base, 0., 1.)), .42)


def _arrays(mesh):
    from ...io.exchange import vertices
    points = vertices(mesh)
    edges = np.empty(len(mesh.edges)*2, np.int32)
    mesh.edges.foreach_get('vertices', edges)
    triangles = np.empty(len(mesh.loop_triangles)*3, np.int32)
    mesh.loop_triangles.foreach_get('vertices', triangles)
    return points, edges.reshape(-1, 2), triangles.reshape(-1, 3)


def _manual_arrays(evaluated, graph):
    if evaluated.type == 'MESH':
        return _arrays(evaluated.data)
    try:
        mesh = evaluated.to_mesh(preserve_all_data_layers=False, depsgraph=graph)
        if mesh is None:
            return None
        return _arrays(mesh)
    finally:
        evaluated.to_mesh_clear()


def _apply(points, matrix):
    m = np.asarray(matrix, float)
    result = (np.asarray(points, float) @ m[:3, :3].T + m[:3, 3]).astype('f4')
    if not np.isfinite(result).all():
        raise ValueError("预览位置超出可表达范围")
    return np.ascontiguousarray(result)


def _signature(matrix, color, obj, p):
    return (np.asarray(matrix, 'f4').tobytes(), color, p.mesh_digest,
            obj.data.as_pointer() if obj.data is not None else None, p.name)


def _frame(out, count, changed, prior):
    return dict(count=count, changed=changed, reused=count-changed, removed=len(prior.keys() - out.keys()),
                seconds=TICK, viewport=not bpy.app.background)


def _read(context, doc, obs):
    if doc is None:
        doc = live.read(context.scene)
    if obs is None:
        obs = dict(context.scene.get(live.LINKS, {}))
    return doc, obs


def refresh_output_preview(context, doc=None, obs=None, transforms=None, *, output=None, _tick=False):
    """Show transformed geometry. Optional transforms maps each UID to its Blender left multiplier."""
    view = _activate(context)
    if view.busy:
        return dict(view.last)
    view.busy = True
    try:
        doc, obs = _read(context, doc, obs)
        graph = context.evaluated_depsgraph_get()
        hierarchy = Hierarchy(doc, obs)
        if not _tick:
            view.transforms = ({uid: Matrix(value) for uid, value in transforms.items()}
                               if transforms is not None else None)
            view.units = output
        transforms = view.transforms
        if transforms is not None and (lost := set(transforms) - set(hierarchy.parts)):
            raise ValueError(f"预览来源已经离开活稿 {sorted(lost)[:3]}")
        old = view.output
        rows = {}
        changed = 0
        factors = {}
        root_parts = {}
        for uid, p in hierarchy.parts.items():
            if transforms is not None and uid not in transforms:
                continue
            manual = uid in obs and obs[uid].type in MANUAL_GEOMETRY and (
                p.kind in ('manual','recipe_mesh') or any(m.show_viewport for m in obs[uid].modifiers))
            if not p.should_export() and transforms is None:continue
            if not manual and (p.kind not in LEAVES | {'group', 'light'} or not p.should_export()):
                continue
            owner = hierarchy.owner(uid)
            controller = hierarchy.parts[owner]
            if uid not in obs:
                raise ValueError(f"{p.name} 缺少预览来源")
            if owner not in factors:
                factors[owner] = output_matrix(view.units or controller.params.get('qx_output'))
                root_parts[owner] = hierarchy.parts[hierarchy.native_root(owner) or owner]
            left = transforms[uid] if transforms is not None else factors[owner]
            obj = obs[uid]
            if obj.hide_get() and transforms is None:
                continue
            guide = p.kind in ('group', 'proxy', 'light')
            if p.kind == 'group' and hierarchy.native_root(uid) is not None:
                continue
            if p.kind == 'group' and uid != owner and transforms is None:
                continue
            if not p.model_visible and not guide:
                continue
            parent = root_parts[owner] if root_parts[owner].uid != uid else None
            color = (.96, .68, .16, .88) if guide else _material(p, parent, obj)
            if transforms is not None and p.kind == 'light':
                color = (.98, .87, .52, .9)
            evaluated = obj.evaluated_get(graph)
            if not guide and not manual:
                v=np.asarray((left @ evaluated.matrix_world).to_3x3(),float)
                lengths=np.linalg.norm(v,axis=0)
                if min(lengths)<1e-10:raise ValueError(p.name+' 输出倍率过小')
                normal=v/lengths
                manual=np.linalg.det(normal)<0 or not np.allclose(normal.T@normal,np.eye(3),atol=1.e-6)
            matrices = [evaluated.matrix_world.copy()] if manual else world_matrices(obj, graph)
            keys = [uid] if manual else instance_ids(obj, uid)
            data = None
            for key, world in zip(keys, matrices, strict=True):
                matrix = left @ world
                if p.kind == 'light':
                    matrix = matrix @ Matrix.Scale(.15, 4)
                signature = _signature(matrix, color, obj, p)
                previous = old.get(key)
                if previous and signature == previous.signature and uid not in view.geometry:
                    rows[key] = previous
                    continue
                if not guide and not manual:
                    _placement(obj, matrix, symmetric=p.kind == 'primitive')
                if data is None:
                    if guide:
                        data = ROOT_POINTS, ROOT_EDGES, None
                    elif manual:
                        data = _manual_arrays(evaluated, graph)
                    else:
                        data = _arrays(obj.data)
                if data is None or not len(data[0]) or not (len(data[1]) or data[2] is not None and len(data[2])):
                    continue
                points, edges, triangles = data
                if triangles is not None and matrix.determinant() < 0:
                    triangles = np.ascontiguousarray(triangles[:, ::-1])
                rows[key] = Overlay(uid, p.name, _apply(points, matrix), edges, triangles, color, signature)
                changed += 1
        view.last = _frame(rows, len(rows), changed, old)
        if transforms is not None:
            view.last['source_ids'] = list(dict.fromkeys(row.uid for row in rows.values()))
        view.output = rows
        view.revision = doc.revision
        view.show_output = True
        view.error = ''
        view.pending.clear()
        view.geometry.clear()
        if changed or view.last['removed']:
            _redraw()
        return dict(view.last)
    except Exception as exc:
        view.output.clear()
        view.error = str(exc)
        _redraw()
        raise
    finally:
        view.busy = False


def refresh_guides(context, doc=None, obs=None):
    """Draw empty root outlines at their exact current centre and orientation."""
    view = _activate(context)
    doc, obs = _read(context, doc, obs)
    h = Hierarchy(doc, obs)
    graph = context.evaluated_depsgraph_get()
    old, rows = view.guides, {}
    changed = 0
    for uid in h.children[None]:
        p = h.parts[uid]
        if p.kind != 'group' or not p.should_export() or h.native_root(uid) is not None or obs[uid].hide_get():
            continue
        obj = obs[uid]
        matrix = obj.evaluated_get(graph).matrix_world
        color = (1., .63, .04, .95) if p.is_static else (.06, .92, .98, .95)
        signature = _signature(matrix, color, obj, p)
        if uid in old and signature == old[uid].signature:
            rows[uid] = old[uid]
        else:
            rows[uid] = Overlay(uid, p.name, _apply(ROOT_POINTS, matrix), ROOT_EDGES, None, color, signature)
            changed += 1
    view.guides = rows
    view.show_roots = True
    view.revision = doc.revision
    view.error = ''
    stats = _frame(rows, len(rows), changed, old)
    if changed or stats['removed']:
        _redraw()
    return stats


def show(context, doc, obs, which, request):
    hide = strict_bool(request.get('hide', False), "隐藏预览")
    if which == 'root_preview':
        if hide:
            clear_guides(context)
        else:
            return refresh_guides(context, doc, obs)
    elif hide:
        clear_output_preview(context)
    else:
        return refresh_output_preview(context, doc, obs, output=request.get('output'))
    return dict(visible=False, count=0)


@persistent
def depsgraph_update(scene, graph):
    if not scene:
        return
    view = _views.get(scene.as_pointer())
    if not view or view.busy or not (view.show_output or view.show_roots):
        return
    for update in graph.updates:
        obj = update.id.original
        if isinstance(obj, bpy.types.Object):
            uid = obj.get('qx_id')
            if uid:
                view.pending.add(uid)
                if update.is_updated_geometry:
                    view.geometry.add(uid)
        if isinstance(obj, (bpy.types.Object, bpy.types.Mesh, bpy.types.Scene, bpy.types.Material)):
            view.dirty = True


def preview_tick():
    """Refresh outside dependency graph handlers. Unchanged vertex and GPU buffers are retained."""
    context = bpy.context
    scene = getattr(context, 'scene', None)
    if not scene:
        return TICK
    if _scene_key is not None and scene.as_pointer() != _scene_key:
        _views.clear()
        return None
    view = _views.get(scene.as_pointer())
    if not view or not (view.show_roots or view.show_output):
        return None
    if view.busy or (not view.dirty and view.revision == scene.get('qx_revision')):
        return TICK
    view.dirty = False
    try:
        doc, obs = _read(context, None, None)
        if view.show_roots:
            refresh_guides(context, doc, obs)
        if view.show_output:
            refresh_output_preview(context, doc, obs, _tick=True)
    except (ValueError, RuntimeError, ReferenceError, AttributeError, KeyError, TypeError) as exc:
        view.error = str(exc)
        view.output.clear()
        view.guides.clear()
        _redraw()
    return TICK


def _draw():
    scene = bpy.context.scene
    view = _views.get(scene.as_pointer()) if scene else None
    if not view or not (view.output or view.guides):
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    shader = gpu.shader.from_builtin('UNIFORM_COLOR')
    old_depth, old_blend = gpu.state.depth_test_get(), gpu.state.blend_get()
    old_mask = gpu.state.depth_mask_get()
    try:
        gpu.state.blend_set('ALPHA')
        gpu.state.depth_mask_set(False)
        shader.bind()
        for layer in (view.output, view.guides):
            gpu.state.depth_test_set('NONE' if layer is view.guides else 'LESS_EQUAL')
            for row in layer.values():
                if row.batches is None:
                    data = {'pos': row.points}
                    surfaces = (batch_for_shader(shader, 'TRIS', data, indices=row.triangles)
                                if row.triangles is not None and len(row.triangles) else None)
                    edges = batch_for_shader(shader, 'LINES', data, indices=row.edges) if len(row.edges) else None
                    row.batches = (surfaces, edges)
                faces, lines = row.batches
                if faces:
                    shader.uniform_float('color', row.color)
                    faces.draw(shader)
                if lines:
                    color = row.color if row.triangles is None else (.04, .74, .95, .76)
                    shader.uniform_float('color', color)
                    lines.draw(shader)
    except Exception as exc:
        view.error = f"预览绘制失败 {exc}"
        view.output.clear()
        view.guides.clear()
    finally:
        gpu.state.depth_mask_set(old_mask)
        gpu.state.depth_test_set(old_depth)
        gpu.state.blend_set(old_blend)


def _labels():
    context = bpy.context
    view = _views.get(context.scene.as_pointer()) if context.scene else None
    if not view or not view.guides:
        return
    import blf
    from mathutils import Vector
    from bpy_extras.view3d_utils import location_3d_to_region_2d
    blf.size(0, 13)
    for row in view.guides.values():
        pos = location_3d_to_region_2d(context.region, context.region_data, Vector(row.points.mean(axis=0)))
        if pos is not None:
            blf.color(0, *row.color)
            blf.position(0, pos.x + 6, pos.y + 4, 0)
            blf.draw(0, row.label)


@persistent
def reset(_unused=None, *_args):
    global _scene_key
    _views.clear()
    _scene_key = None
    if bpy.app.timers.is_registered(preview_tick):
        bpy.app.timers.unregister(preview_tick)
    while _handles:
        bpy.types.SpaceView3D.draw_handler_remove(_handles.pop(), 'WINDOW')


def register():
    for events, handler in ((bpy.app.handlers.depsgraph_update_post, depsgraph_update),
                            (bpy.app.handlers.load_pre, reset), (bpy.app.handlers.save_pre, reset)):
        if handler not in events:
            events.append(handler)


def unregister():
    reset()
    for events, handler in ((bpy.app.handlers.depsgraph_update_post, depsgraph_update),
                            (bpy.app.handlers.load_pre, reset), (bpy.app.handlers.save_pre, reset)):
        if handler in events:
            events.remove(handler)

