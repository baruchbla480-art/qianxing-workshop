# 自家 441f40d · stage3_car/identity.py 与 stage4/live.py。仅变更登记字段前缀，差异字段由调用者提供。
from __future__ import annotations

from array import array
import hashlib
import json
import math
from pathlib import Path
import uuid

import bpy
from mathutils import Vector
import numpy as np


class IdentityError(ValueError):
    """当前活稿无法安全识别或超出了允许修改的范围。"""


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _plain(value):
    """将常用 Blender 数值、数组和 IDProperties 转成无进程地址的数据。"""
    if value is None or isinstance(value, (int, float, bool, str)):
        return value
    if isinstance(value, bpy.types.ID):
        if isinstance(value, bpy.types.Object) and value.get("qx_id"):
            return {"uid": value["qx_id"]}
        raise IdentityError("参数中有未登记的外部数据引用。")
    if hasattr(value, "items"):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, set):
        return sorted(value)
    try:
        return [_plain(v) for v in value]
    except TypeError as exc:
        raise IdentityError(f"无法核对 {type(value).__name__} 参数。") from exc


def _properties(data):
    return {k: _plain(v) for k, v in data.items() if k.startswith("qx_attr_")}


def _buffer(hasher, data, field, size, kind, *, derived_uv=False, order=None):
    length = len(data)
    hasher.update(_json([field, length, size, kind]).encode())
    if length:
        values = array(kind, [0]) * (length * size)
        data.foreach_get(field, values)
        if kind == "f" and not np.isfinite(np.frombuffer(values, dtype=np.float32)).all():
            raise IdentityError(f"{field} 含无效数值。")
        if order is not None:
            rows = np.frombuffer(values, dtype=np.dtype(values.typecode)).reshape(length, size)
            hasher.update(rows[order].tobytes())
        elif derived_uv:
            # Blender 倒角以不同顺序插值，重开时同一 UV 可差一个 float32 尾位。
            # 用百万分之一 UV 核对派生结果，原始控制网格的 UV 仍逐位比较。
            scaled = np.frombuffer(values, dtype=np.float32).astype(np.float64) * 1_000_000
            hasher.update(np.rint(scaled).astype(np.int64))
        else:
            hasher.update(values)


def _mesh_digest(mesh, source=None, *, generated_curve_uv=False, float_boolean=False):
    h = hashlib.sha256()
    order = None
    if float_boolean and source is not None:
        # FLOAT 布尔重算会改变派生边的枚举顺序。只按有向端点排序，
        # 锐边也跟着同一条边检查。原控制网格的边序、点、面与属性仍逐项核对。
        h.update(_mesh_digest(source).encode())
        if len(mesh.edges):
            endpoints = np.empty(2 * len(mesh.edges), dtype=np.int32)
            mesh.edges.foreach_get("vertices", endpoints)
            order = np.lexsort((endpoints[1::2], endpoints[::2]))
    elif generated_curve_uv and len(mesh.edges) > 2048:
        # 同一条长装饰线在不同线程数下，Blender 会按首顶点分组写出派生边。
        # 对齐既有车稿的 8 组顺序，组内顺序、端点、锐边和所有面仍逐一比较。
        # 原始网格或带修改器的曲线不做重排。
        endpoints = np.empty(2 * len(mesh.edges), dtype=np.int32)
        mesh.edges.foreach_get("vertices", endpoints)
        order = np.argsort(endpoints[::2] % 8, kind="stable")
    for rows, field, width, kind in (
        (mesh.vertices, "co", 3, "f"), (mesh.edges, "vertices", 2, "i"),
        (mesh.loops, "vertex_index", 1, "i"), (mesh.polygons, "loop_start", 1, "i"),
        (mesh.polygons, "material_index", 1, "i"), (mesh.polygons, "use_smooth", 1, "b"),
    ):
        _buffer(h, rows, field, width, kind, order=order if field=="vertices" else None)
    if mesh.has_custom_normals:
        _buffer(h, mesh.corner_normals, "vector", 3, "f")
    # 工厂配置用 UVMap。打开中文面板后，曲线下一次求值会把同一自动层
    # 叫作 UV贴图。仅规范无修改器曲线的单个派生层名，保留旧车稿摘要。
    # 真实网格的层名、全部 UV 坐标和手改点都继续参与原有校验。
    auto_uv = generated_curve_uv and len(mesh.uv_layers) == 1
    def layer_name(layer):
        name = getattr(layer, "name", None)
        return "UVMap" if auto_uv and name == "UV贴图" else name

    h.update(_json([layer_name(mesh.uv_layers.active),
                    getattr(mesh.color_attributes, "default_color_name", None)]).encode())
    for uv in mesh.uv_layers:
        h.update(_json([layer_name(uv), uv.active_render]).encode())
        _buffer(h, uv.uv, "vector", 2, "f", derived_uv=source is not None)
    if source is not None:
        for uv in source.uv_layers:
            h.update(_json([uv.name, uv.active_render]).encode())
            _buffer(h, uv.uv, "vector", 2, "f")
    for attr in mesh.color_attributes:
        h.update(_json([attr.name, attr.domain, attr.data_type]).encode())
        _buffer(h, attr.data, "color", 4, "f")
    # 只改原面对应关系也会改变回读定位。旧版拆合件另有两层来源编号。
    for name in ("qx_lineage", "qx_source", "qx_face"):
        attr = mesh.attributes.get(name)
        if attr is not None:
            h.update(_json([name, attr.domain, attr.data_type]).encode())
            if attr.data_type == "INT":
                _buffer(h, attr.data, "value", 1, "i")
    if mesh.attributes.get("sharp_edge"):
        _buffer(h, mesh.edges, "use_edge_sharp", 1, "b", order=order)
    return h.hexdigest()


def _deformed_tube_digest(obj, mesh):
    """核对两键折线圆管。管端由 Blender 临时封口，重开可产生不同的派生面。

    同一条曲线的身份由原始点、形态键、截面和实测圈心决定。每个求值后的圈
    都必须落在实际插值位置，不能用参数代替求值结果。普通网格、有修改器、
    非圆截面等仍走完整网格校验。零位沿用建模时的初始摘要。
    """
    base_obj = obj.original
    curve = base_obj.data
    controls = curve.shape_keys
    if (obj.type != "CURVE" or base_obj.modifiers or not controls or not controls.use_relative
            or len(controls.key_blocks) != 2 or len(curve.splines) != 1 or curve.dimensions != "3D"
            or curve.bevel_mode != "ROUND" or curve.fill_mode != "FULL" or not curve.use_fill_caps
            or curve.taper_object or curve.bevel_object or curve.extrude or curve.offset
            or curve.bevel_factor_start != 0. or curve.bevel_factor_end != 1.
            or curve.bevel_depth <= 0. or base_obj.show_only_shape_key):
        return None
    basis, key_block = controls.key_blocks
    spline = curve.splines[0]
    if (spline.type != "POLY" or spline.use_cyclic_u or key_block.mute or not key_block.value
            or key_block.vertex_group or key_block.relative_key != basis):
        return None
    count = len(spline.points)
    sides = 4 + 2 * curve.bevel_resolution
    if (count < 2 or len(basis.data) != count or len(key_block.data) != count
            or len(mesh.vertices) != (count + 2) * sides):
        return None

    # 控制点和形态键按原始精度比对。容差只用于核对 Blender 生成的表面。
    raw = []
    for points in (spline.points, basis.data, key_block.data):
        if any(p.radius != 1. or p.tilt != 0. for p in points):
            return None
        raw.append([tuple(p.co) for p in points])
    a, b = np.asarray(raw[1]), np.asarray(raw[2])
    line = a + key_block.value * (b - a)
    expected = np.vstack((line[-1], line[0], line))
    coords = np.empty(len(mesh.vertices) * 3, dtype=np.float32)
    mesh.vertices.foreach_get("co", coords)
    rings = coords.reshape(count + 2, sides, 3).astype(np.float64)
    centers = rings.mean(axis=1)
    radii = np.linalg.norm(rings - centers[:, None, :], axis=2)
    if (not np.allclose(centers, expected, rtol=0., atol=2.e-6)
            or not np.allclose(radii, curve.bevel_depth, rtol=0., atol=2.e-6)):
        return None
    profile = (curve.bevel_depth, curve.bevel_resolution, curve.twist_mode, curve.twist_smooth,
               curve.use_radius, spline.material_index, spline.use_smooth, key_block.value)
    return _digest(["poly-tube-v1", raw, profile, len(mesh.polygons), len(mesh.loops)])


def _geometry(obj, graph):
    if obj.type == "EMPTY":
        if obj.instance_type != "NONE":
            raise IdentityError("尚不能核对集合实例的完整几何。请保留原件，先在副本中实体化。")
        return _digest("EMPTY")
    if obj.type == "MESH":
        floating = any(m.type == "BOOLEAN" and m.show_viewport and m.solver == "FLOAT" for m in obj.original.modifiers)
        return _mesh_digest(obj.data, obj.original.data, float_boolean=floating)
    if obj.type not in {"CURVE", "SURFACE", "FONT"}:
        raise IdentityError(f"无法核对 {obj.type} 的几何。")
    mesh = obj.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
    if mesh is None:
        raise IdentityError("曲线暂时无法生成网格。")
    try:
        return _deformed_tube_digest(obj, mesh) or _mesh_digest(
            mesh, generated_curve_uv=(obj.type == "CURVE" and not obj.original.modifiers))
    finally:
        obj.to_mesh_clear()


def _check_link(data):
    if data is None:
        return
    if getattr(data, "is_missing", False):
        raise IdentityError(f"链接数据丢失，已保留原物。{data.name}")
    lib = getattr(data, "library", None)
    if lib and not lib.packed_file:
        if not Path(bpy.path.abspath(lib.filepath, library=lib.parent)).is_file():
            raise IdentityError(f"链接库丢失，已保留原物。{lib.name}")


def _image_digest(img, cache):
    """同名图片覆盖和 Blender 未保存的涂改均须触发重新检查。"""
    # 读取原始图像可包含尚未保存、尚未打包的像素。
    img = img.original
    ptr = ("image", img.as_pointer())
    if ptr in cache:
        return cache[ptr]
    _check_link(img)
    if img.source not in {"FILE", "GENERATED"}:
        raise IdentityError(f"暂时只能核对单张静态贴图。{img.name}")
    h = hashlib.sha256()
    if img.packed_file:
        h.update(img.packed_file.data)
    elif img.source == "FILE":
        path = Path(bpy.path.abspath(img.filepath, library=img.library))
        try:
            with path.open("rb") as src:
                while chunk := src.read(1 << 20):
                    h.update(chunk)
        except OSError as exc:
            raise IdentityError(f"贴图外链不可读。{img.name}，请先找回文件或改用打包副本。") from exc
    h.update(_json([img.source, img.alpha_mode, img.colorspace_settings.name, list(img.size)]).encode())
    count = len(img.pixels)
    if not count:
        raise IdentityError(f"不能读取贴图像素。{img.name}")
    pixels = array("f", [0]) * count
    img.pixels.foreach_get(pixels)
    h.update(pixels)
    cache[ptr] = h.hexdigest()
    return cache[ptr]


_NODE_UI = frozenset(("location", "location_absolute", "width", "height", "name", "label",
                      "parent", "warning_propagation", "use_custom_color", "color", "select",
                      "show_options", "show_preview", "hide", "show_texture"))


def _rna(data, ignored):
    return {p.identifier: _plain(getattr(data, p.identifier)) for p in data.bl_rna.properties
            if not p.is_readonly and p.type in {"FLOAT", "INT", "BOOLEAN", "STRING", "ENUM"}
            and p.identifier not in ignored and not p.identifier.startswith("bl_")}


def _tree_digest(tree, cache):
    _check_link(tree)
    ptr = ("tree", tree.as_pointer())
    if ptr in cache:
        if cache[ptr] is None:
            raise IdentityError("材质节点组存在循环。")
        return cache[ptr]
    cache[ptr] = None
    nodes = list(tree.nodes)
    positions = {node: i for i, node in enumerate(nodes)}
    result = []
    for node in nodes:
        row = dict(type=node.bl_idname, settings=_rna(node, _NODE_UI))
        for name, sockets in (("inputs", node.inputs), ("outputs", node.outputs)):
            row[name] = [(s.identifier, _plain(getattr(s, "default_value", None))) for s in sockets]
        if getattr(node, "image", None):
            row["image"] = _image_digest(node.image, cache)
        if getattr(node, "node_tree", None):
            row["group"] = _tree_digest(node.node_tree, cache)
        if hasattr(node, "color_ramp"):
            ramp = node.color_ramp
            row["ramp"] = [_rna(ramp, ()), [(el.position, list(el.color)) for el in ramp.elements]]
        if isinstance(getattr(node, "mapping", None), bpy.types.CurveMapping):
            mapping = node.mapping
            row["mapping"] = [_rna(mapping, ()), [[(list(p.location), p.handle_type)
                               for p in c.points] for c in mapping.curves]]
        result.append(row)
    links = sorted((positions[e.from_node], e.from_socket.identifier, positions[e.to_node],
                    e.to_socket.identifier, e.is_muted) for e in tree.links)
    cache[ptr] = _digest([result, links])
    return cache[ptr]


def _material_digest(mat, cache):
    if mat is None:
        return None
    ptr = ("material", mat.as_pointer())
    if ptr not in cache:
        _check_link(mat)
        values = {k: _plain(getattr(mat, k)) for k in
                  ("diffuse_color", "specular_color", "specular_intensity", "metallic",
                   "roughness", "use_backface_culling", "surface_render_method",
                   "displacement_method", "alpha_threshold") if hasattr(mat, k)}
        values["params"] = _properties(mat)
        if mat.node_tree:
            values["nodes"] = _tree_digest(mat.node_tree, cache)
        cache[ptr] = _digest(values)
    return cache[ptr]


def _parameters(obj):
    data = obj.data
    controls = getattr(data, "shape_keys", None)
    settings = {"object": _properties(obj), "data": _properties(data) if data else {}}
    if controls:
        keys = []
        for block in controls.key_blocks:
            h = hashlib.sha256()
            _buffer(h, block.data, "co", 3, "f")
            # 贝塞尔形态键每个控制点还有两根手柄。
            if len(block.data) and hasattr(block.data[0], "handle_left"):
                _buffer(h, block.data, "handle_left", 3, "f")
                _buffer(h, block.data, "handle_right", 3, "f")
            keys.append([block.name, block.value, block.mute, block.vertex_group,
                         block.relative_key.name if block.relative_key else None, h.hexdigest()])
        settings["keys"] = [controls.use_relative, controls.eval_time, keys]
    return _digest(settings)




def matrix_list(m):
    x=np.array(m,dtype=float)
    if x.shape!=(4,4) or not np.isfinite(x).all() or abs(np.linalg.det(x[:3,:3]))<1e-13:
        raise ValueError('物体有零缩放或非法矩阵')
    return x.reshape(-1).tolist()


def mesh_arrays(me):
    v=np.empty(len(me.vertices)*3,dtype='f')
    me.vertices.foreach_get('co',v)
    me.calc_loop_triangles()
    f=np.empty(len(me.loop_triangles)*3,dtype='i')
    me.loop_triangles.foreach_get('vertices',f)
    if not len(f) or not np.isfinite(v).all():raise ValueError('实物空网格或含无效点')
    return v.reshape(-1,3),f.reshape(-1,3)


def difference(a,b,fields):
    delta={}
    for key in sorted(a.keys() | b.keys()):
        if key not in a:delta[key]=['added']
        elif key not in b:delta[key]=['missing']
        else:
            changes=[f for f in fields if a[key].get(f)!=b[key].get(f)]
            if changes:delta[key]=changes
    return delta


