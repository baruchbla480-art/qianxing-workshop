"""Blender 活稿中的零件身份、现状快照和局部修改保护。

仅 initialize 和 duplicate_instance 写入工程。其余入口只读当前上下文。
名称、所在集合、选择高亮和临时隐藏都不参与内容摘要。场景内的对象指针
用于区分真正登记的零件和 Blender 复制时一并带过去的自定义属性。
"""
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


_TABLE = "_s3_identity_table"
_BINDINGS = "_s3_identity_links"
_META = frozenset(("s3_uid", "s3_project", "s3_lineage", "s3_part",
                   "s3_instance", "s3_owner", "s3_protected", "s3_label"))
_FIELDS = ("matrix", "geometry", "material", "parameters")
_SNAPSHOT = "stage3.live.v1"
_REF = "stage3.selection.v1"


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _digest(value):
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def _identifier(value, name):
    if not isinstance(value, str) or not value.strip() or value != value.strip():
        raise IdentityError(f"缺少有效的{name}，已保留原物。")
    return value


def _instance(value):
    value = _identifier(value, "实例编号")
    if ":" in value:
        raise IdentityError("实例编号不能含冒号。")
    return value


def key(obj):
    """返回完整编号。实际修改前还需用 index 或 resolve 核实登记关系。"""
    return _instance(obj.get("s3_instance")) + ":" + _identifier(obj.get("s3_part"), "零件编号")


def _header(scene):
    project = _identifier(scene.get("s3_project"), "工程编号")
    lineage = _identifier(scene.get("s3_lineage"), "工程代次")
    revision = scene.get("s3_revision")
    if type(revision) is not int or revision < 0:
        raise IdentityError("活稿缺少有效的整数版本。")
    return dict(project_id=project, lineage_id=lineage, revision=revision)


def _registry(scene):
    try:
        table = json.loads(scene[_TABLE])
        links = scene[_BINDINGS]
        rows = table["objects"]
        if (not isinstance(rows, dict) or
                any(not isinstance(row, list) or len(row) != 2 or
                    not all(isinstance(s, str) for s in row) for row in rows.values()) or
                table["project_id"] != scene["s3_project"] or
                table["lineage_id"] != scene["s3_lineage"] or
                set(rows) != set(links.keys())):
            raise IdentityError("工程和零件登记表不相符，已保留原物。")
        return rows, links
    except (AttributeError, KeyError, TypeError, json.JSONDecodeError) as exc:
        raise IdentityError("活稿内的零件登记表缺失或损坏，不能凭名称改物体。") from exc


def _write_registry(scene, rows, links):
    scene[_TABLE] = _json(dict(project_id=scene["s3_project"],
                              lineage_id=scene["s3_lineage"], objects=rows))
    scene[_BINDINGS] = links


def _managed(scene):
    result = {}
    for obj in scene.objects:
        if "s3_part" not in obj and "s3_uid" not in obj:
            continue
        k = key(obj)
        _identifier(obj.get("s3_owner"), f"{k} 的部位编号")
        if k in result:
            raise IdentityError(f"{k} 存在重号副本。请用整车复制或先移出未登记的副本。")
        if type(obj.get("s3_protected", False)) is not bool:
            raise IdentityError(f"{k} 的保护开关无效。")
        result[k] = obj
    return result


def initialize(scene):
    """首次建模完成时调用。已有登记表只核对，绝不把旧身份重新盖到副本。"""
    if _TABLE in scene or _BINDINGS in scene:
        return index(scene)
    items = _managed(scene)
    if not items:
        raise IdentityError("没有可登记的零件。")
    for k, obj in items.items():
        if obj.get("s3_uid") or obj.library or len(obj.users_scene) != 1:
            raise IdentityError(f"{k} 已有其他来源或在多个场景共用，不能重新登记。")
        for name in ("s3_project", "s3_lineage"):
            if name in obj and obj[name] != scene.get(name):
                raise IdentityError(f"{k} 的来源不属于当前工程。")
    for name in ("s3_project", "s3_lineage"):
        if name not in scene:
            scene[name] = uuid.uuid4().hex
    if "s3_revision" not in scene:
        scene["s3_revision"] = 1
    _header(scene)
    rows, links = {}, {}
    for k, obj in items.items():
        uid = uuid.uuid4().hex
        obj["s3_uid"] = uid
        obj["s3_project"] = scene["s3_project"]
        obj["s3_lineage"] = scene["s3_lineage"]
        if "s3_protected" not in obj:
            obj["s3_protected"] = False
        rows[uid] = [k, obj["s3_owner"]]
        links[uid] = obj
    _write_registry(scene, rows, links)
    return items


def index(scene):
    """校验场景内的完整零件表。丢失、重复、换绑都拒绝写入。"""
    _header(scene)
    rows, links = _registry(scene)
    result = _managed(scene)
    for k, obj in result.items():
        uid = obj.get("s3_uid")
        if (not isinstance(uid, str) or "s3_protected" not in obj or
                rows.get(uid) != [k, obj.get("s3_owner")] or
                links.get(uid) != obj or obj.get("s3_project") != scene["s3_project"] or
                obj.get("s3_lineage") != scene["s3_lineage"]):
            raise IdentityError(f"{k} 未登记或已换绑。不能用副本代替原件。")
    if not rows or len(rows) != len(result):
        absent = sorted(row[0] for row in rows.values() if row[0] not in result)
        raise IdentityError("登记的零件已断开或缺失，已停止操作。" + "、".join(absent[:5]))
    return result


def _plain(value):
    """将常用 Blender 数值、数组和 IDProperties 转成无进程地址的数据。"""
    if value is None or isinstance(value, (int, float, bool, str)):
        return value
    if isinstance(value, bpy.types.ID):
        if isinstance(value, bpy.types.Object) and value.get("s3_uid"):
            return {"uid": value["s3_uid"]}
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
    return {k: _plain(v) for k, v in data.items() if k.startswith("s3_") and k not in _META}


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


def _mesh_digest(mesh, source=None, *, generated_curve_uv=False):
    h = hashlib.sha256()
    order = None
    if generated_curve_uv and len(mesh.edges) > 2048:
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
        return _mesh_digest(obj.data, obj.original.data)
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
                h.update(hashlib.file_digest(src, "sha256").digest())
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


def snapshot(scene):
    """实时读取活稿。临时隐藏的对象仍在表内。禁用求值时不拿原网格冒充成品。"""
    if scene != bpy.context.scene:
        raise IdentityError("请在活稿所在场景中核对零件。")
    objects = index(scene)
    layer = bpy.context.view_layer
    layer.update()
    graph = bpy.context.evaluated_depsgraph_get()
    cache, parts = {}, {}
    for k, obj in sorted(objects.items()):
        if obj.mode != "OBJECT":
            raise IdentityError(f"{k} 还在编辑。请先回到物体模式以保留正在改的内容。")
        try:
            _check_link(obj)
            _check_link(obj.data)
            evaluated = obj.evaluated_get(graph)
            if (evaluated == obj or obj.hide_viewport or obj.name not in layer.objects or
                    (not obj.visible_get(view_layer=layer) and not obj.hide_get(view_layer=layer))):
                raise IdentityError("视口已禁用或集合已排除。请恢复求值后再试，隐藏可用 H。")
            row = dict(uid=obj["s3_uid"], part_id=k, instance=obj["s3_instance"],
                       owner_id=obj["s3_owner"], protected=obj["s3_protected"],
                       hidden=not obj.visible_get(view_layer=layer), hide_render=obj.hide_render,
                       matrix=_digest(_plain(evaluated.matrix_world)), geometry=_geometry(evaluated, graph),
                       material=_digest([list(evaluated.color),
                                         [_material_digest(s.material, cache) for s in evaluated.material_slots]]),
                       parameters=_parameters(obj))
        except (IdentityError, AttributeError, RuntimeError, ValueError, TypeError) as exc:
            raise IdentityError(f"{k} 无法安全读取。{exc}") from exc
        row["digest"] = _digest({f: row[f] for f in _FIELDS})
        parts[k] = row
    result = dict(schema=_SNAPSHOT, **_header(scene), parts=parts)
    result["digest"] = _digest([[k, r["uid"], r["owner_id"], r["digest"], r["protected"]]
                                for k, r in parts.items()])
    return result


def diff(before, after):
    """比较两次读取。版本号、是否锁定和临时隐藏均不计入内容变化。"""
    if any(before.get(f) != after.get(f) for f in ("project_id", "lineage_id", "schema")):
        raise IdentityError("不能比较不同工程、代次或格式的活稿。")
    a, b = before["parts"], after["parts"]
    same = sorted(a.keys() & b.keys())
    fields = {}
    for k in same:
        if a[k]["uid"] != b[k]["uid"] or a[k]["owner_id"] != b[k]["owner_id"]:
            raise IdentityError(f"{k} 已换成另一个对象。")
        changes = [f for f in _FIELDS if a[k][f] != b[k][f]]
        if changes:
            fields[k] = changes
    removed = sorted(a.keys() - b.keys())
    added = sorted(b.keys() - a.keys())
    return dict(added=added, removed=removed, fields=fields, changed=sorted(fields),
                unchanged=[k for k in same if k not in fields],
                visibility=[k for k in same if any(a[k][f] != b[k][f] for f in ("hidden", "hide_render"))],
                protection=[k for k in same if a[k]["protected"] != b[k]["protected"]],
                protected_changed=sorted(k for k in list(fields) + removed
                                         if a[k]["protected"] or b.get(k, {}).get("protected")))


def assert_scope(before, after, allowed):
    """局部改稿的提交前检查。调用方应在失败时撤回本次操作。"""
    delta = diff(before, after)
    if isinstance(allowed, str):
        allowed = [allowed]
    bad = (set(delta["changed"]) - set(allowed)) | set(delta["protected_changed"])
    for field in ("added", "removed", "protection", "visibility"):
        bad.update(delta[field])
    if bad:
        raise IdentityError("本次操作波及受保护或范围外的零件。" + "、".join(sorted(bad)[:6]))
    return delta


def reference(scene, obj):
    """生成可作为 JSON 附在修改请求中的选择，包含现场内容和工程代次。"""
    k = key(obj)
    if index(scene).get(k) != obj:
        raise IdentityError("所选对象没有在当前工程登记。")
    current = snapshot(scene)
    return dict(schema=_REF, **_header(scene), part_id=k, uid=obj["s3_uid"],
                owner_id=obj["s3_owner"], digest=current["digest"])


def resolve(scene, ref, for_write=True):
    """在操作发生前重新读取。即使用户未点同步，旧版本或旧形体也不能回写。"""
    if not isinstance(ref, dict) or ref.get("schema") != _REF:
        raise IdentityError("选择格式不完整。请在活稿中重新选择。")
    if type(ref.get("revision")) is not int or any(ref.get(f) != v for f, v in _header(scene).items()):
        raise IdentityError("选择属于其他工程、代次或旧版本。请重新选择。")
    obj = index(scene).get(_identifier(ref.get("part_id"), "选择编号"))
    if obj is None or obj["s3_uid"] != ref.get("uid") or obj["s3_owner"] != ref.get("owner_id"):
        raise IdentityError("选择已换绑或不属于当前部位。")
    if for_write:
        if obj["s3_protected"]:
            raise IdentityError(f"{key(obj)} 已保护，未改动。")
        if obj.library or len(obj.users_scene) != 1 or getattr(obj.data, "library", None):
            raise IdentityError("所选对象跨场景共享或来自链接库。请在独立副本上改。")
        if obj.data and obj.data.users > 1 and any(
                other != obj and other.data == obj.data for other in bpy.data.objects):
            raise IdentityError("所选对象和别的物体共用几何，不能直接做单件修改。")
    if snapshot(scene)["digest"] != ref.get("digest"):
        raise IdentityError("活稿已发生变化。旧预览仅供对照，请从当前活稿重新选择。")
    return obj


def _rebind(block, remap):
    """仅改副本。局部约束、曲线参照和形态键驱动跟随副本。"""
    for prop in block.bl_rna.properties:
        if prop.type == "POINTER" and not prop.is_readonly:
            value = getattr(block, prop.identifier, None)
            if isinstance(value, bpy.types.ID) and value in remap:
                setattr(block, prop.identifier, remap[value])
    if isinstance(block, bpy.types.ID):
        for name, value in block.items():
            if isinstance(value, bpy.types.ID) and value in remap:
                block[name] = remap[value]
    animation = getattr(block, "animation_data", None)
    if animation:
        if animation.action or animation.nla_tracks:
            raise IdentityError("本地整车复制只支持静态作品和部件驱动。请先保留动作原稿。")
        for curve in animation.drivers:
            for var in curve.driver.variables:
                for target in var.targets:
                    if target.id in remap:
                        target.id = remap[target.id]
                    elif target.id and not isinstance(target.id, bpy.types.Scene):
                        raise IdentityError("驱动引用了车外的数据，已停止复制。")


def duplicate_instance(scene, source_instance, new_instance, offset=(0.0, 2.5, 0.0)):
    """显式复制一辆车，保留车内材质共用关系，复制后两车各自可改。

    返回 {局部零件编号: 对象}。与其他编辑操作一样，调用方递增场景版本。
    仅支持静态车稿。未知父级、来自外部库的对象、共享节点组不冒险复制。
    """
    _instance(source_instance)
    _instance(new_instance)
    delta = Vector(offset)
    if len(delta) != 3 or not all(math.isfinite(v) for v in delta):
        raise IdentityError("整车位移需要三个有限数值。")
    objects = index(scene)
    managed = {o for o in objects.values() if o["s3_instance"] == source_instance}
    if not managed or any(o["s3_instance"] == new_instance for o in objects.values()):
        raise IdentityError("原实例不存在或副本编号已使用。")
    sources = set(managed)
    for obj in managed:
        parent = obj.parent
        while parent and parent not in sources:
            if parent.type != "EMPTY" or "s3_uid" in parent or parent.instance_type != "NONE":
                raise IdentityError("整车有未登记的外部父级，已保留原物。")
            sources.add(parent)
            parent = parent.parent
    for obj in sources:
        if (obj.library or getattr(obj.data, "library", None) or len(obj.users_scene) != 1
                or obj.type not in {"EMPTY", "MESH", "CURVE", "SURFACE", "FONT"}):
            raise IdentityError("整车包含外链或跨场景共享对象，请先在独立工程中处理。")
        if any(m.type == "NODES" for m in obj.modifiers):
            raise IdentityError("此静态复制入口尚未处理几何节点组的共用关系。")
    before = snapshot(scene)
    old_rows, old_links = _registry(scene)
    old_links = dict(old_links.items())
    rows, links = old_rows.copy(), old_links.copy()
    remap, result, created = {}, {}, []
    collection = bpy.data.collections.new(f"试改 · {new_instance}")
    try:
        for src in sorted(sources, key=lambda o: o.get("s3_part", "")):
            dst = src.copy()
            created.append((bpy.data.objects, dst))
            remap[src] = dst
            if src.data:
                if src.data not in remap:
                    copied = src.data.copy()
                    store = bpy.data.meshes if src.type == "MESH" else bpy.data.curves
                    created.append((store, copied))
                    remap[src.data] = copied
                    if src.data.shape_keys:
                        if not copied.shape_keys or copied.shape_keys == src.data.shape_keys:
                            raise IdentityError("复制后形态键仍然共用，已停止。")
                        remap[src.data.shape_keys] = copied.shape_keys
                dst.data = remap[src.data]
            if "s3_instance" in dst:
                dst["s3_instance"] = new_instance
            if src in managed:
                uid = uuid.uuid4().hex
                dst["s3_uid"] = uid
                rows[uid] = [key(dst), dst["s3_owner"]]
                links[uid] = dst
                result[dst["s3_part"]] = dst
            collection.objects.link(dst)
        for src in sources:
            dst = remap[src]
            for i, slot in enumerate(src.material_slots):
                mat = slot.material
                if mat is None:
                    continue
                if mat not in remap:
                    new_mat = mat.copy()
                    created.append((bpy.data.materials, new_mat))
                    remap[mat] = new_mat
                    if new_mat.node_tree:
                        for node in new_mat.node_tree.nodes:
                            if getattr(node, "node_tree", None):
                                raise IdentityError("材质含共用节点组，尚不能独立复制。")
                            img = getattr(node, "image", None)
                            if img and img not in remap:
                                if img.source != "GENERATED" and not img.packed_file:
                                    raise IdentityError("整车贴图仍指向外部文件。请先在副本中打包贴图。")
                                copy = img.copy()
                                created.append((bpy.data.images, copy))
                                remap[img] = copy
                                if img.is_dirty or img.source == "GENERATED":
                                    buf = array("f", [0]) * len(img.pixels)
                                    img.pixels.foreach_get(buf)
                                    copy.pixels.foreach_set(buf)
                                    copy.update()
                dst.material_slots[i].material = remap[mat]
        for dst in remap.values():
            _rebind(dst, remap)
            if isinstance(dst, bpy.types.Object):
                for item in (*dst.modifiers, *dst.constraints):
                    _rebind(item, remap)
                if not dst.parent:
                    dst.location += delta
            if isinstance(dst, bpy.types.Material) and dst.node_tree:
                _rebind(dst.node_tree, remap)
                for node in dst.node_tree.nodes:
                    _rebind(node, remap)
        scene.collection.children.link(collection)
        _write_registry(scene, rows, links)
        after = snapshot(scene)
        change = diff(before, after)
        if (change["changed"] or change["removed"] or change["protection"] or
                change["visibility"] or len(change["added"]) != len(managed)):
            raise IdentityError("复制会影响原车，已中止。")
        for src in managed:
            dst = remap[src]
            a, b = before["parts"][key(src)], after["parts"][key(dst)]
            if a["geometry"] != b["geometry"] or a["material"] != b["material"]:
                raise IdentityError(f"{key(src)} 的副本与原件形体或颜色不一致。")
            expected = src.matrix_world.copy()
            expected.translation += delta
            if any(abs(x - y) > 1e-5 for r0, r1 in zip(expected, dst.matrix_world)
                   for x, y in zip(r0, r1)):
                raise IdentityError(f"{key(src)} 复制后的安装位置不符。")
        return result
    except Exception:
        _write_registry(scene, old_rows, old_links)
        # 仅处理本次事务刚创建的数据，绝不扫描或清理旧文件和无关孤立对象。
        bpy.data.collections.remove(collection, do_unlink=True)
        # 删除带用户的网格会连带移除引用它的对象，须按对象、网格、材质、贴图处理。
        for is_object in (True, False):
            for store, item in created:
                if isinstance(item, bpy.types.Object) == is_object:
                    store.remove(item, do_unlink=True)
        raise
