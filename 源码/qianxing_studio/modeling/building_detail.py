"""Building Tools 的原生选面操作和曲线工具。只在临时场景编辑。
Ian Karanja, MIT, ../workshape/BuildingTools-MIT.txt. 原函数见 vendor/btools。
"""
from contextlib import ExitStack, contextmanager
import math
import sys

import bpy
import bmesh
from mathutils import Euler, Vector

from ..vendor.btools import utils
from ..vendor.btools.building import materialgroup as mg
from ..vendor.btools.building import arch, array, sizeoffset, railing, fill, customobj
from ..vendor.btools.building.door import door_ops
from ..vendor.btools.building.window import window_ops
from ..vendor.btools.building.balcony import balcony_ops
from ..vendor.btools.building.stairs import stairs_ops, stairs_types
from ..vendor.btools.building.multigroup import multigroup_ops, multigroup_types
from ..vendor.btools.building.fill import fill_ops
from ..vendor.btools.road.road import Road, RoadProperty
from ..vendor.btools.road.array import Array
from .building_tools import _property_group, _scratch, _base, _extrude, _mesh, _parameters
from .free import validate

# 参数类型、原选面校验、原材质组和构造器。直接用函数，避免原操作器吞异常并弹窗。
_FEATURES = {
    'door': (door_ops.DoorProperty, door_ops.validate_door_faces,
             door_ops.add_door_matgroups, door_ops.create_door),
    'window': (window_ops.WindowProperty, window_ops.validate_window_faces,
               window_ops.add_window_matgroups, window_ops.create_window),
    'multigroup': (multigroup_ops.MultigroupProperty, multigroup_ops.validate_multigroup_faces,
                   multigroup_ops.add_multigroup_matgroups, multigroup_ops.create_multigroup),
    'balcony': (balcony_ops.BalconyProperty, balcony_ops.validate_balcony_faces,
                balcony_ops.add_balcony_matgroups, balcony_ops.create_balcony),
    'stairs': (stairs_ops.StairsProperty, stairs_ops.validate_stair_faces,
               stairs_ops.add_stairs_matgroup, stairs_ops.create_stairs),
    'fill': (fill_ops.FillProperty, fill_ops.validate_fill_faces, None, fill_ops.add_fill),
    'custom': (customobj.CustomObjectProperty, None, None, None),
}
_LAYER = '.bt_material_group_index'


def _raise(message, *args, **kwargs):
    cause = sys.exception()
    raise ValueError('Building Tools · ' + str(cause or message)) from cause


def _guard(stack):
    for module in (utils.util_common, customobj, stairs_types, multigroup_types):
        stack.callback(setattr, module, 'popup_message', module.popup_message)
        module.popup_message = _raise


def _existing(uid, obs, *, custom=False):
    obj = obs.get(uid)
    if not obj or obj.type != 'MESH':
        raise ValueError('本稿没有可用的网格 ' + uid)
    if obj.mode == 'EDIT':
        obj.update_from_editmode()
    from ..project.colors import material_color
    from .surgery import render_uv, uv_maps
    loc, rot, _ = obj.matrix_world.decompose()
    # 原版自定义件先应用变换，再以中心贴墙。普通源件单独返回位置和转角。
    transform = obj.matrix_world.to_3x3()
    if not custom:
        transform = rot.inverted().to_matrix() @ transform
    data = obj.data
    source = dict(vertices=[list(transform @ v.co) for v in data.vertices],
                  faces=[list(f.vertices) for f in data.polygons])
    if not custom and obj.material_slots:
        source.update(materials=[dict(name=slot.name or f'source_{i}',
                                      color=material_color(slot.material) or '#D9D3C5')
                                 for i, slot in enumerate(obj.material_slots)],
                      indices=[f.material_index for f in data.polygons])
    if not custom and data.uv_layers:
        source.update(uv_layers=uv_maps(data, data.polygons), active_uv=render_uv(data))
    return source, list(loc), [math.degrees(x) for x in rot.to_euler('XYZ')]


def _prepare(r, obs):
    if 'source_id' in r:
        if 'source' in r or 'floorplan' in r:
            raise ValueError('已有件号、点面和新平面只能选一种')
        source, pos, rot = _existing(r['source_id'], obs)
        r = dict(r, source=source)
        r.setdefault('origin', pos)
        r.setdefault('rotation', rot)
    return r


def _props(dst, values):
    fields = {p.identifier: p for p in dst.bl_rna.properties if p.identifier not in ('rna_type', 'name')}
    if not isinstance(values, dict) or values.keys() - fields.keys():
        raise ValueError(dst.bl_rna.identifier + ' 参数不符，请按 describe 传原版属性')
    for k, field in fields.items():
        if k in values:
            if field.type == 'POINTER':
                _props(getattr(dst, k), values[k])
            else:
                setattr(dst, k, values[k])


def _actual(dst):
    result = {}
    for f in dst.bl_rna.properties:
        if f.identifier in ('rna_type', 'name'):
            continue
        v = getattr(dst, f.identifier)
        if f.type == 'POINTER':
            v = _actual(v)
        elif getattr(f, 'is_array', False):
            v = list(v)
        result[f.identifier] = v
    return result


def _init(stack, scene, cls, values):
    for dep in (arch.ArchProperty, array.ArrayProperty, sizeoffset.SizeOffsetProperty,
                *railing.classes, fill.FillBars, fill.FillPanel, fill.FillLouver, fill.FillGlassPanes):
        _property_group(stack, dep)
    group = _property_group(stack, cls)
    key = 'qx_building_feature'
    if hasattr(bpy.types.Scene, key):
        raise ValueError('已有建筑任务运行中')
    setattr(bpy.types.Scene, key, bpy.props.PointerProperty(type=group))
    stack.callback(delattr, bpy.types.Scene, key)
    dst = getattr(scene, key)
    # 原操作器根据阵列数量和组合内容计算可用宽高，用户输入大小后再约束拱顶。
    _props(dst, {k: v for k, v in values.items() if k not in ('size_offset', 'arch')})
    if hasattr(dst, 'init'):
        dims = utils.get_selected_face_dimensions(bpy.context)
        dst.init(dims)
        if 'size_offset' in values:
            _props(dst.size_offset, values['size_offset'])
            dst.init(dims)
        if 'arch' in values:
            _props(dst.arch, values['arch'])
    return dst


def _custom(scene, stack, source, faces, prop):
    if any(f.normal.z for f in faces):
        raise ValueError('自定义物件要选竖直面')
    data = bpy.data.meshes.new('临时自定义构件')
    stack.callback(bpy.data.meshes.remove, data)
    ob = bpy.data.objects.new('临时自定义构件', data)
    stack.callback(bpy.data.objects.remove, ob, do_unlink=True)
    scene.collection.objects.link(ob)
    data.from_pydata(source['vertices'], [], source['faces'])
    data.update()
    bpy.context.view_layer.update()
    if not max(ob.dimensions.xy) or not ob.dimensions.z:
        raise ValueError('自定义网格必须有宽度和高度')
    mg.add_material_group(mg.MaterialGroup.CUSTOM)
    # 输入网格已经应用变换。原函数为每个副本复制一次 mesh，结束时只释放这些复制。
    before = {m.as_pointer() for m in bpy.data.meshes}
    try:
        customobj.place_custom_object(bpy.context, prop, ob)
        customobj.transfer_materials(ob, bpy.context.object)
    finally:
        for m in list(bpy.data.meshes):
            if m.as_pointer() not in before and m.users == 0 and m.name.startswith(data.name + '.'):
                bpy.data.meshes.remove(m)


def _carry_groups(obj, source, colors):
    # 续改上一次试摆的整件，保留逐面原组和 UV。已有实物的任意材质节点不在此复制。
    desc = validate(source)
    mesh = obj.data
    if 'materials' in source or 'colors' in source:
        mg.verify_matgroup_attribute_for_object(obj)
        attr = mesh.attributes[_LAYER]
        names = set()
        for i, material in enumerate(desc['materials']):
            group = obj.bt_materials.add()
            name = material.get('name', f'source_{i}')
            if name in names:
                name = f'source_{i}'
                while name in names:
                    name += '_'
            names.add(name)
            group.name, group.index = name, i
            if 'color' in material:
                colors.setdefault(name, material['color'])
        for f, index in zip(attr.data, desc['indices']):
            f.value = index
    for name, faces in desc['uv_layers'].items():
        uv = mesh.uv_layers.new(name=name, do_init=False)
        for f, row in zip(mesh.polygons, faces):
            for index, coord in zip(f.loop_indices, row):
                uv.data[index].uv = coord
    if desc['active_uv']:
        mesh.uv_layers.active = mesh.uv_layers[desc['active_uv']]


def _feature(r, kind, scene, obj, stack, applied, obs):
    cls, check, groups, build = _FEATURES[kind]
    values = dict(r[kind])
    if kind == 'custom':
        raw = values.pop('object')
        source = validate(_existing(raw, obs, custom=True)[0] if isinstance(raw, str) else raw)
    mesh = obj.data
    if not mesh.attributes.get(_LAYER):
        mg.verify_matgroup_attribute_for_object(obj)
        mg.add_material_group(mg.MaterialGroup.WALLS)
    bpy.ops.object.mode_set(mode='EDIT')
    with bpy.context.temp_override(edit_object=obj, objects_in_mode=[obj], objects_in_mode_unique_data=[obj],
                                   mode='EDIT_MESH'):
        bm = bmesh.from_edit_mesh(mesh)
        bm.normal_update()
        bm.faces.ensure_lookup_table()
        selected = r.get('selected_faces')
        if selected is None:
            raise ValueError('给 selected_faces 指定要加工的面，面号从 0 开始')
        if not selected or min(selected) < 0 or max(selected) >= len(bm.faces) or len(set(selected)) != len(selected):
            raise ValueError('selected_faces 需要不重复的有效面序号')
        utils.select(bm.faces, False)
        faces = [bm.faces[i] for i in sorted(selected)]
        utils.select(faces, True)
        prop = _init(stack, scene, cls, values)
        valid = check(faces) if check else True
        if not valid:
            raise ValueError(f'{kind} 无法使用这些面，请按原版选择合适的墙面')
        if isinstance(valid, list):
            if len(valid) != len(faces):
                applied['skipped_faces'] = [f.index for f in faces if f not in valid]
            faces = valid
        if groups:
            groups()
        if kind == 'custom':
            _custom(scene, stack, source, faces, prop)
        else:
            if kind == 'multigroup' and prop.add_arch:
                # 上游 fill_arch 只认单件属性。拱顶沿用相应门或纯窗的原玻璃填充。
                from types import SimpleNamespace
                def multi_arch(bm, face, p):
                    side = 'door' if 'd' in p.components else 'window'
                    arch.fill_arch(bm, face, SimpleNamespace(fill_type=getattr(p, 'fill_type_'+side),
                                                           glass_fill=getattr(p, 'glass_fill_'+side)))
                stack.callback(setattr, multigroup_types, 'fill_arch', multigroup_types.fill_arch)
                multigroup_types.fill_arch = multi_arch
            if build(bm, faces, prop) is False:
                raise ValueError(f'{kind} 生成失败')
        # 百叶的楔尖有重合边，玻璃格的边缘可能留下共线三角。仅处理没有面积的部分。
        zero = [e for e in bm.edges if e.calc_length() < 1e-8]
        if zero:
            bmesh.ops.dissolve_degenerate(bm, edges=zero, dist=1e-8)
        flat = [f for f in bm.faces if f.calc_area() == 0]
        if flat:
            bmesh.ops.delete(bm, geom=flat, context='FACES_ONLY')
        if zero or flat:
            applied['degenerate'] = dict(edges=len(zero), faces=len(flat))
        applied[kind] = _actual(prop)
        bmesh.update_edit_mesh(mesh, loop_triangles=True)
        bpy.ops.object.mode_set(mode='OBJECT')


def _path(curve, points):
    spline = curve.data.splines[0]
    if points:
        if len(points) < 2:
            raise ValueError('曲线至少要有两个点')
        spline.bezier_points.add(len(points) - 2)
        for p, item in zip(spline.bezier_points, points):
            values = item if isinstance(item, dict) else dict(co=item)
            p.co = values['co']
            for side in ('handle_left', 'handle_right'):
                setattr(p, side + '_type', values.get(side + '_type', 'FREE' if side in values else 'AUTO'))
                if side in values:
                    setattr(p, side, values[side])
            for k in ('tilt', 'radius'):
                if k in values:
                    setattr(p, k, values[k])
    bpy.context.view_layer.update()
    return spline.calc_length()


def _active(ob):
    return bpy.context.temp_override(object=ob, active_object=ob, selected_objects=[ob],
                                     selected_editable_objects=[ob], edit_object=None)


class _Road(Road):
    @classmethod
    def create_curve(cls, context):
        with _active(context.view_layer.objects.active):
            return super().create_curve(context)

    @classmethod
    def extrude_road(cls, context, prop, bm):
        with _active(context.view_layer.objects.active):
            return super().extrude_road(context, prop, bm)

    @classmethod
    def create_vertex_outline(cls, bm, prop):
        # 4.x 旧 face map 已取消。与原版 building 部分共用同名 INT 面属性。
        bm.faces.layers.int.new(_LAYER)
        return super().create_vertex_outline(bm, prop)


@contextmanager
def _path_scene():
    from ..vendor.btools.building.material import BTMaterial
    with ExitStack() as stack:
        _guard(stack)
        if not hasattr(bpy.types.Object, 'bt_materials'):
            group = _property_group(stack, BTMaterial)
            bpy.types.Object.bt_materials = bpy.props.CollectionProperty(type=group)
            stack.callback(delattr, bpy.types.Object, 'bt_materials')
        scene = bpy.data.scenes.new('工坊 · 道路与阵列临时')
        layer = scene.view_layers[0]
        before = {d.as_pointer() for ds in (bpy.data.meshes, bpy.data.curves) for d in ds}
        try:
            with bpy.context.temp_override(scene=scene, view_layer=layer, collection=scene.collection,
                                           active_object=None, object=None, selected_objects=[], selected_editable_objects=[]):
                if bpy.context.mode != 'OBJECT':
                    raise ValueError('需要在物体模式下生成道路或阵列')
                yield scene, stack
        finally:
            for ob in list(scene.objects):
                bpy.data.objects.remove(ob, do_unlink=True)
            bpy.data.scenes.remove(scene)
            for ds in (bpy.data.meshes, bpy.data.curves):
                for d in list(ds):
                    if d.as_pointer() not in before and d.users == 0:
                        ds.remove(d)


def _paths(r, kind, applied):
    ctx = bpy.context
    colors = r.get('colors', {})
    with _path_scene() as (scene, stack):
        if kind == 'road':
            # 原版创建修改器时横截面还未写回，Blender 可能短暂报告偏移为零。
            prop, applied[kind] = _parameters(stack, scene, kind, RoadProperty, r[kind])
            if prop.extrusion_type == 'STRAIGHT' and prop.length / prop.interval > 50000:
                raise ValueError('道路过长，请分段生成')
            if prop.extrusion_type == 'STRAIGHT' and 'curve' in r:
                raise ValueError('沿曲线建路时请填 extrusion_type=CURVE')
            obj = _Road.build(ctx, prop)
            if obj != ctx.view_layer.objects.active or not obj or not obj.modifiers:
                raise ValueError('原版道路未生成')
            arc = _path(obj.children[0], r.get('curve'))
            length = arc if prop.extrusion_type == 'CURVE' else prop.length
            if max(1, int(length / prop.interval)) * obj['VertexCount'] > 50000:
                raise ValueError('道路超过单网格容量，请分段生成')
            with _active(obj):
                if _Road.finalize_road(ctx) != {'FINISHED'} or obj.modifiers:
                    raise ValueError('原版道路未完成修改器应用')
            return [(_mesh(obj, colors), obj.matrix_world.copy())]
        if 'source' not in r:
            raise ValueError('阵列需要 source 或 source_id 指定要复制的网格')
        source = validate(r['source'])
        data = bpy.data.meshes.new('临时阵列原型')
        data.from_pydata(source['vertices'], [], source['faces'])
        obj = bpy.data.objects.new('临时阵列原型', data)
        utils.link_obj(obj)
        ctx.view_layer.update()
        if min(obj.dimensions.xy) <= 0:
            raise ValueError('沿曲线排布的原型需要水平宽度和进深')
        # 后台不会自动把活动对象从原型切到实例面，按原程序 link_obj 的顺序同步。
        with ExitStack() as active:
            class CurvedArray(Array):
                @classmethod
                def create_plane(cls, context, curve):
                    plane = super().create_plane(context, curve)
                    active.enter_context(_active(plane))
                    return plane
            active.enter_context(_active(obj))
            CurvedArray.build(ctx)
            plane = ctx.object
        if not plane or plane == obj or obj.parent != plane or not plane.parent or plane.parent.type != 'CURVE':
            raise ValueError('原版阵列未形成曲线、承载面和原型的层级')
        arc = _path(plane.parent, r.get('curve'))
        if arc / (2 * obj.dimensions.y) > 50000:
            raise ValueError('阵列过密，请分段生成')
        if list(plane.children) != [obj]:
            raise ValueError('阵列临时场景有异常层级')
        with _active(plane):
            if Array.finalize_curved_array(ctx) != {'FINISHED'}:
                raise ValueError('原版曲线阵列不能转为独立物件')
        ctx.view_layer.update()
        result = [(r['source'], ob.matrix_world.copy()) for ob in scene.objects if ob.type == 'MESH']
        if not result:
            raise ValueError('原版曲线阵列没有生成实物')
        applied[kind] = dict(instances=len(result))
        return result


def generate(r, obs):
    r = _prepare(r, obs)
    modes = [k for k in (*_FEATURES, 'road', 'array') if k in r]
    if len(modes) > 1:
        raise ValueError('每次只选一种加工，继续改可传上次的 mesh')
    kind = modes[0] if modes else None
    if 'curve' in r and kind not in ('array', 'road'):
        raise ValueError('curve 只用于道路和阵列')
    applied = {}
    if kind in ('array', 'road'):
        if any(k in r for k in ('selected_faces', 'floorplan', 'floors', 'roof')) or (kind == 'road' and 'source' in r):
            raise ValueError('道路和曲线阵列单独生成，无需选面或起楼')
        instances = _paths(r, kind, applied)
    else:
        with _scratch() as (scene, obj, stack):
            _guard(stack)
            _base(r, stack, scene, obj.data, applied)
            colors = dict(r.get('colors', {}))
            if 'source' in r and 'roof' not in r and 'floors' not in r:
                _carry_groups(obj, r['source'], colors)
            if 'roof' in r or 'floors' in r:
                # selected_faces 此时选的是起楼/屋顶完成后的面。
                _extrude({k:v for k,v in r.items() if not kind or k != 'selected_faces'}, stack, scene, obj, applied)
            if kind:
                _feature(r, kind, scene, obj, stack, applied, obs)
            instances = [(_mesh(obj, colors), None)]
    ops = []
    pos = Vector(r.get('origin', [0,0,0]))
    rot = Euler(tuple(math.radians(x) for x in r.get('rotation', [0,0,0])), 'XYZ').to_matrix()
    groups = []
    for i, (mesh, matrix) in enumerate(instances):
        if i == 0:
            checked = validate(mesh)
            groups = [m.get('name', '源网格') for m in checked['materials']]
        name = (kind or 'house') + (f'_{i:04d}' if kind == 'array' else '')
        op = dict(cmd='mesh', id=r.get('prefix', 'bt')+'_'+name, name=r.get('name', name), mesh=mesh,
                  position=list(pos), rotation=r.get('rotation', [0,0,0]))
        if matrix is not None:
            loc, q, scale = matrix.decompose()
            op.update(position=list(pos + rot @ loc),
                      rotation=[math.degrees(x) for x in (rot @ q.to_matrix()).to_euler('XYZ')],
                      scale=list(scale))
        ops.append(op)
    count = sum(len(op['mesh']['faces']) for op in ops)
    return dict(message=f'Building Tools · {kind or "house"}，{len(ops)} 件，{count} 面', applied=applied,
                operations=ops, groups=groups)
