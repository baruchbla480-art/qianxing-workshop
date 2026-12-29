"""从同原点静态 GLB 读出千星米制坐标，将曲面逐面铺成直角片。

只借用旧程序的纯计算函数，不调用会恢复旧项目记录的命令或读档函数。
直角片的标尺来自项目锁定的 Interverse 29932424 的 converter.js、
gia-writer.js 和 preview-mesh.js。原标尺 0.13、0.27 米对应 0.1 倍宿主，
在这里宿主为单位矩阵，局部模型的两条边因此是 1.3 和 2.7 米。
实际厚度、枢轴及游戏对小缩放的处理还需要实机校准。
"""
from __future__ import annotations

import base64
import io
import json
import math
import struct
from dataclasses import dataclass
from typing import Any

import numpy as np
from PIL import Image

from miliastra_scene.external_model import (
    _expand_primitive_indices, _node_local_matrix, _read_accessor,
)
from miliastra_scene.math3d import (
    compose_trs, decompose_trs, matrix_to_native_euler_deg, parse_hex_color, transform_points,
)
from miliastra_scene.schema import (
    HOST_PREFAB_ID, PREFAB_ID_TO_SHAPE, PRIMITIVE_SPECS, normalize_appearance,
)

TRIANGLE = 20001925
TRI_LOCAL = np.array([[0., 0., 0.], [0., 1.3, 0.], [0., 0., -2.7]])
THIN_SCALE = .001  # Interverse 薄轴 0.01 乘原宿主 0.1。是缩放，不是实测厚度。
BASES = {"project_yup": (-1., 1., 1.), "blender_yup": (1., 1., -1.)}


@dataclass(slots=True)
class Piece:
    prefab: int
    position: tuple
    rotation: tuple
    scale: tuple
    appearance: dict
    face: int | None = None
    vertices: list | None = None  # 只供与独立回读核对，预览另从文件重算


def integer(n, label: str, low: int = 0, high: int = 0xffffffff) -> int:
    if type(n) is not int or not low <= n <= high:
        raise ValueError(f"{label} 须为 {low} 到 {high} 的整数")
    return n


def color_settings(raw: dict, fallback: int | None = None) -> dict:
    """兼容导出用整数及项目内 #RRGGBB。opacity 是染色强度，与透明度无关。"""
    src = dict(raw)
    bool_fields = {"custom_color_enabled", "override_decor_color",
                   "custom_material_enabled", "override_decor_material"}
    extra = set(src) - bool_fields - {"color", "color_rgb", "color_argb", "opacity",
                                      "blend_mode", "fill_material"}
    if extra:
        raise ValueError(f"未支持的外观字段 {sorted(extra)}")
    for key in bool_fields & src.keys():
        if type(src[key]) is not bool:
            raise ValueError(f"appearance.{key} 须为布尔值")
    if "opacity" in src and type(src["opacity"]) not in (float, int):
        raise ValueError("appearance.opacity 须为 0 至 100 的数")
    if "color_argb" in src:
        argb = integer(src["color_argb"], "color_argb")
        if "color" not in src and "color_rgb" not in src:
            src["color_rgb"] = argb & 0xffffff
    if "color_rgb" in src:
        rgb = integer(src["color_rgb"], "color_rgb", high=0xffffff)
        if "color" in src and parse_hex_color(src["color"]) != rgb:
            raise ValueError("color 和 color_rgb 不一致")
        src["color"] = f"#{rgb:06X}"
    app = normalize_appearance(src, fallback_color=None if fallback is None else f"#{fallback:06X}")
    if "color_argb" in src and app["custom_color_enabled"]:
        app["color_argb"] = src["color_argb"]
    app.pop("color")
    return app


def direct_part(part: dict) -> tuple[list[Piece], dict]:
    prefab = integer(part.get("prefab_id"), "prefab_id", 1)
    if prefab == HOST_PREFAB_ID:
        raise ValueError("空宿主不能当作零件")
    if part["kind"] == "primitive" and prefab not in PREFAB_ID_TO_SHAPE:
        raise ValueError("白模编号不在已知 11 种图元内，原生模型请使用 native")
    mat = np.asarray(part["world_matrix"])
    if (mat.shape != (4, 4) or mat.dtype.kind not in "iuf" or not np.isfinite(mat).all()
            or not np.array_equal(mat[3], [0, 0, 0, 1])):
        raise ValueError("world_matrix 须为有限 4×4 仿射矩阵，末行 [0,0,0,1]")
    if any(isinstance(x, bool) for row in part["world_matrix"] for x in row):
        raise ValueError("矩阵不能包含布尔值")
    try:
        p, _, s = decompose_trs(mat, shear_tol=2e-6)
        # Blender 用单精度。旋至正负 90 度时，两个轴上极小且不一致的
        # 残量会把一根灯条转成另一个方向。先在通过剪切检查的前提下
        # 取最近的正交基，再解角，最后对原始矩阵逐项验算。
        basis = mat[:3, :3] / s
        u, _, vt = np.linalg.svd(basis)
        ortho = u @ vt
        if math.hypot(ortho[0, 2], ortho[2, 2]) < 2e-7:
            r = (math.copysign(90., -ortho[1, 2]),
                 math.degrees(math.atan2(-ortho[2, 0], ortho[0, 0])), 0.)
        else:
            r = matrix_to_native_euler_deg(ortho)
        rebuilt = compose_trs(p, r, s)
        if (not np.allclose(basis, rebuilt[:3,:3] / s, atol=2e-6, rtol=0.)
                or not np.allclose(mat, rebuilt, atol=2e-6, rtol=2e-6)):
            raise ValueError("分解后不能还原原始矩阵")
    except ValueError as e:
        raise ValueError(f"直接模型需正缩放和无剪切矩阵，请在工作副本烘焙成网格后单独重送。{e}") from e
    spec = PRIMITIVE_SPECS.get(PREFAB_ID_TO_SHAPE.get(prefab), {})
    warnings = []
    if not spec:
        warnings.append("保留原生编号和变换，实物网格、色效和碰撞仍需千星校准")
    elif not spec.get("pivot_calibrated"):
        warnings.append("该图元枢轴尚未实机校准")
    return [Piece(prefab, p, r, s, color_settings(part["appearance"]))], {
        "input_triangles": 0, "warnings": warnings, "losses": [],
    }


def unpack_glb(blob: bytes) -> tuple[dict, bytes]:
    if len(blob) < 28 or struct.unpack_from("<4sII", blob) != (b"glTF", 2, len(blob)):
        raise ValueError("只接受长度正确的 GLB 2.0")
    n, kind = struct.unpack_from("<I4s", blob, 12)
    if kind != b"JSON" or n % 4 or 28 + n > len(blob):
        raise ValueError("GLB JSON 段缺失或越界")
    doc = json.loads(blob[20:20+n].decode("utf-8"))
    size, kind = struct.unpack_from("<I4s", blob, 20+n)
    if kind != b"BIN\0" or size != len(blob)-28-n or size % 4:
        raise ValueError("GLB 二进制段缺失或长度错误")
    if doc.get("asset", {}).get("version") != "2.0" or len(doc.get("buffers", [])) != 1:
        raise ValueError("仅支持 glTF 2.0 单个内嵌缓冲区")
    buf = doc["buffers"][0]
    if "uri" in buf or not 0 <= size - buf.get("byteLength", -1) <= 3:
        raise ValueError("不读取外部缓冲区，须将数据完整打入 GLB")
    for view in doc.get("bufferViews", []):
        length = integer(view["byteLength"], "bufferView.byteLength", 1)
        offset = integer(view.get("byteOffset", 0), "bufferView.byteOffset")
        if view.get("buffer") != 0 or offset + length > buf["byteLength"] or view.get("extensions"):
            raise ValueError("GLB 缓冲视图越界或含未解码扩展")
    if doc.get("animations") or doc.get("skins") or doc.get("extensionsRequired"):
        raise ValueError("须先在副本上应用形变、动画和压缩，提供静态三角 GLB")
    return doc, blob[28+n:]


def _index(doc, name, i):
    items = doc.get(name, [])
    return items[integer(i, name, high=len(items) - 1)]


def _access(doc, binary, index, allowed, *, indices=False):
    acc = _index(doc, "accessors", index)
    if acc.get("type") not in allowed:
        raise ValueError(f"访问器 {index} 数据维度错误")
    if indices and (acc.get("componentType") not in (5121, 5123, 5125) or acc.get("normalized")):
        raise ValueError("三角面索引须为无符号整数")
    view = _index(doc, "bufferViews", acc.get("bufferView"))
    count = integer(acc["count"], "accessor.count", 1)
    offset = integer(acc.get("byteOffset", 0), "accessor.byteOffset")
    width = {5120: 1, 5121: 1, 5122: 2, 5123: 2, 5125: 4, 5126: 4}[acc["componentType"]]
    width *= {"VEC3": 3, "VEC2": 2, "VEC4": 4, "SCALAR": 1}[acc["type"]]
    stride = integer(view.get("byteStride", width), "byteStride", width, 252)
    if offset + (count - 1) * stride + width > view["byteLength"]:
        raise ValueError(f"访问器 {index} 超出缓冲视图")
    arr = _read_accessor(doc, binary, index)
    if not np.isfinite(arr).all():
        raise ValueError("GLB 顶点数据包含非有限值")
    return arr


def _nodes(doc: dict, basis: str):
    """沿场景树应用一次父级变换和手性换算，不给各零件另找中心。"""
    nodes = doc.get("nodes", [])
    if doc.get("scenes"):
        roots = _index(doc, "scenes", doc.get("scene", 0)).get("nodes", [])
    else:
        children = {c for node in nodes for c in node.get("children", [])}
        roots = [i for i in range(len(nodes)) if i not in children]
    seen = set()
    todo = [(i, np.diag((*BASES[basis], 1.))) for i in reversed(roots)]
    while todo:
        idx, parent = todo.pop()
        node = _index(doc, "nodes", idx)
        if idx in seen:
            raise ValueError(f"节点 {idx} 成环或重复挂接")
        seen.add(idx)
        if ("skin" in node or "weights" in node or
                "EXT_mesh_gpu_instancing" in node.get("extensions", {})):
            raise ValueError(f"节点 {idx} 需先展开实例或烘焙形变")
        if "matrix" in node and any(k in node for k in ("translation", "rotation", "scale")):
            raise ValueError(f"节点 {idx} 同时指定矩阵和分解变换")
        wm = parent @ _node_local_matrix(node)
        if not np.isfinite(wm).all() or not np.array_equal(wm[3], [0, 0, 0, 1]):
            raise ValueError(f"节点 {idx} 不是有效仿射矩阵")
        if "mesh" in node:
            yield _index(doc, "meshes", node["mesh"]), wm
        todo.extend((i, wm) for i in reversed(node.get("children", [])))


def _wrap_uv(t, mode):
    if mode == 33071:  # CLAMP_TO_EDGE
        return np.clip(t, 0., 1.)
    if mode == 33648:  # MIRRORED_REPEAT
        return 1. - np.abs(np.remainder(t, 2.) - 1.)
    if mode == 10497:  # REPEAT
        return np.remainder(t, 1.)
    raise ValueError(f"未知纹理环绕方式 {mode}")


def _texture_color(doc, binary, attrs, texref, inds, linear, cache):
    # 没有纹理切分证据时只转换每个三角面采样坐标恒定的贴图。
    # 一张面跨多个像素时不按中心偷取一种颜色。
    tex = _index(doc, "textures", texref["index"])
    if texref.get("extensions") or tex.get("extensions"):
        raise ValueError("贴图扩展尚未烘焙，请改用平面色块或内嵌标准贴图")
    sampler = _index(doc, "samplers", tex["sampler"]) if "sampler" in tex else {}
    uv_key = f"TEXCOORD_{integer(texref.get('texCoord', 0), 'texCoord')}"
    if uv_key not in attrs:
        raise ValueError(f"缺少所需纹理坐标 {uv_key}")
    uv = _access(doc, binary, attrs[uv_key], {"VEC2"})[inds].astype(float)
    if np.any(np.ptp(uv, axis=1) != 0):
        raise ValueError("单个面内有变化的贴图尚未切分，请在副本先按颜色切面，不能以中心色冒充原图")
    idx = tex["source"]
    if idx not in cache:
        source = _index(doc, "images", idx)
        if "bufferView" in source:
            v = _index(doc, "bufferViews", source["bufferView"])
            offset = int(v.get("byteOffset", 0))
            data = binary[offset:offset + v["byteLength"]]
        elif source.get("uri", "").startswith("data:image/"):
            data = base64.b64decode(source["uri"].split(",", 1)[1], validate=True)
        else:
            raise ValueError("不跟随外部贴图路径，请先将贴图打包进 GLB")
        with Image.open(io.BytesIO(data)) as image:
            cache[idx] = np.asarray(image.convert("RGBA"))
    pixels = cache[idx]
    h, w = pixels.shape[:2]
    u = _wrap_uv(uv[:, 0, 0], sampler.get("wrapS", 10497))
    v = _wrap_uv(uv[:, 0, 1], sampler.get("wrapT", 10497))
    rgb = pixels[np.minimum((v*h).astype(int), h-1), np.minimum((u*w).astype(int), w-1), :3]/255.
    return linear * np.where(rgb <= .04045, rgb/12.92, ((rgb+.055)/1.055)**2.4)


def _face_colors(doc, binary, prim, inds, cache, stats):
    mat = _index(doc, "materials", prim["material"]) if "material" in prim else {}
    if mat.get("alphaMode", "OPAQUE") != "OPAQUE":
        raise ValueError("不将透明材质当成实心面。请在副本中保留空窗或明确指定不透明替代面")
    ext = set(mat.get("extensions", {})) - {"KHR_materials_unlit"}
    if ext:
        stats["losses"].add("材质扩展仅保留基础色 " + "、".join(sorted(ext)))
    pbr = mat.get("pbrMetallicRoughness", {})
    factor = np.array(pbr.get("baseColorFactor", [1., 1., 1., 1.]), dtype=float)
    if factor.shape != (4,) or not np.isfinite(factor).all() or np.any((factor < 0) | (factor > 1)):
        raise ValueError("异常的 baseColorFactor")
    colors = np.broadcast_to(factor[:3], (len(inds), 3))
    attrs = prim["attributes"]
    if "COLOR_0" in attrs:
        vcol = _access(doc, binary, attrs["COLOR_0"], {"VEC3", "VEC4"})[inds, :3]
        if np.any(np.ptp(vcol, axis=1) > 1e-7) or np.any((vcol < 0.) | (vcol > 1.)):
            raise ValueError("单面内的顶点色渐变需先按颜色切面")
        colors = colors * vcol[:, 0, :]
    if "baseColorTexture" in pbr:
        colors = _texture_color(doc, binary, attrs, pbr["baseColorTexture"], inds, colors, cache)
        stats["losses"].add("贴图按每面固定 UV 取最近像素，不模拟滤波和多级纹理")
    srgb = np.rint(np.where(colors <= .0031308, 12.92*colors,
                            1.055*colors**(1/2.4)-.055)*255).astype(np.uint32)
    return (srgb[:, 0] << 16) | (srgb[:, 1] << 8) | srgb[:, 2]


def _right_pieces(tris, colors, offset, part, palettes):
    # 最长边作底，垂足必在底边内。已是直角的面只用一片。
    lengths2 = np.sum((np.roll(tris, -1, axis=1) - np.roll(tris, 1, axis=1))**2, axis=2)
    apex = np.argmax(lengths2, axis=1)
    a, b, c = (tris[np.arange(len(tris)), (apex+i) % 3] for i in range(3))
    ab, ac, bc = b-a, c-a, c-b
    area2 = np.linalg.norm(np.cross(ab, ac), axis=1)
    if np.any(area2 <= 1.e-15):
        raise ValueError(f"第 {offset+1+int(np.argmin(area2))} 面面积为零或过小，须修复后再导出")
    cos = np.sum(ab * ac, axis=1) / np.linalg.norm(ab, axis=1) / np.linalg.norm(ac, axis=1)
    right = np.abs(cos) < 2.e-7
    d = b - bc * (np.sum(ab * bc, axis=1) / np.sum(bc * bc, axis=1))[:, None]
    count = np.where(right, 1, 2)
    first = np.cumsum(count)-count
    second = first[~right]+1
    pieces = np.empty((int(count.sum()), 3, 3))
    pieces[first[right]] = np.stack([a, b, c], axis=1)[right]
    pieces[first[~right]] = np.stack([d, a, b], axis=1)[~right]
    pieces[second] = np.stack([d, c, a], axis=1)[~right]
    indices = np.repeat(np.arange(len(tris)), count)
    y = pieces[:, 1] - pieces[:, 0]
    z = pieces[:, 0] - pieces[:, 2]
    ly, lz = np.linalg.norm(y, axis=1), np.linalg.norm(z, axis=1)
    if np.any(ly <= 1e-12) or np.any(lz <= 1e-12):
        raise ValueError("直角分片存在不可表达的零边长")
    y = y/ly[:, None]
    x = np.cross(y, z/lz[:, None])
    x = x/np.linalg.norm(x, axis=1)[:, None]
    rot = np.stack([x, y, np.cross(x, y)], axis=2)
    for i, j in enumerate(indices):
        rgb = int(colors[j])
        if rgb not in palettes:
            palettes[rgb] = color_settings(part["appearance"], rgb)
        yield Piece(TRIANGLE, tuple(pieces[i, 0].tolist()), matrix_to_native_euler_deg(rot[i]),
                    (THIN_SCALE, float(ly[i]/1.3), float(lz[i]/2.7)), palettes[rgb],
                    offset + int(j), pieces[i].tolist())


def mesh_faces(part: dict, blob: bytes, basis: str, stats: dict):
    """流式提供原始世界三角面。源几何核验不经过分片和欧拉角。"""
    doc, binary = unpack_glb(blob)
    images = {}
    for mesh, wm in _nodes(doc, basis):
        if mesh.get("weights"):
            raise ValueError("请先应用形态键")
        determinant = np.linalg.det(wm[:3, :3])
        if not math.isfinite(determinant) or abs(determinant) < 1e-18:
            raise ValueError("网格节点有退化变换")
        for prim in mesh["primitives"]:
            if prim.get("extensions") or prim.get("targets"):
                raise ValueError("不接受未展开的压缩或变形目标")
            attrs = prim["attributes"]
            p = _access(doc, binary, attrs["POSITION"], {"VEC3"})
            if "indices" in prim:
                idx = _access(doc, binary, prim["indices"], {"SCALAR"}, indices=True)
            else:
                idx = np.arange(len(p))
            mode = prim.get("mode", 4)
            if len(idx) < 3 or (mode == 4 and len(idx) % 3) or np.any(idx >= len(p)):
                raise ValueError("GLB 三角面索引缺失或越界")
            inds = _expand_primitive_indices(idx, mode, node_name=part["part_id"]).reshape(-1, 3)
            if not len(inds) or (mode in (5, 6) and len(inds) != len(idx)-2):
                raise ValueError("三角带或扇面含退化三角，请先转为有效三角面")
            if determinant < 0:
                inds = inds[:, [0, 2, 1]]
            tris = transform_points(wm, p)[inds]
            colors = _face_colors(doc, binary, prim, inds, images, stats)
            yield tris, colors


def mesh_part(part: dict, blob: bytes, basis: str) -> tuple[list[Piece], dict]:
    pieces, palettes = [], {}
    stats = {"input_triangles": 0, "warnings": set(), "losses": set()}
    for tris, colors in mesh_faces(part, blob, basis, stats):
        pieces.extend(_right_pieces(tris, colors, stats["input_triangles"], part, palettes))
        stats["input_triangles"] += len(tris)
    if not pieces:
        raise ValueError("GLB 有效场景中没有三角面")
    if any(not a["custom_color_enabled"] or a["color_rgb"] != rgb for rgb, a in palettes.items()):
        stats["warnings"].add("按请求中的显式外观覆盖 GLB 基础色")
    stats["warnings"] = sorted(stats["warnings"])
    stats["losses"] = sorted(stats["losses"])
    return pieces, stats
