"""把通过核对的本地 Blender 素材转成网页可直接取用的三角网格和 PNG。

仅供本机候选图。取底色、UV、透明遮罩及角点法线。网页不承诺材质
的金属、法线贴图或自发光一致；灌木按显示库叶色混合，省略顶点调光。
"""
from __future__ import annotations

import base64
import hashlib
import struct
import zlib
import numpy as np

from . import NativeError, REVISION


def _png(data):
    """不依赖 Blender 以外的包。输入为自上而下的 8 位颜色。"""
    def chunk(code, payload):
        return struct.pack('>I', len(payload)) + code + payload + struct.pack('>I', zlib.crc32(code + payload))
    h, w, c = data.shape
    header = struct.pack('>2I5B', w, h, 8, 6 if c == 4 else 2, 0, 0, 0)
    # PNG 横向差分滤镜对重复木纹和单色区更紧凑。
    filtered = data.copy()
    filtered[:, 1:, :] -= data[:, :-1, :]
    rows = np.empty((h, w*c + 1), dtype='u1')
    rows[:, 0] = 1
    rows[:, 1:] = filtered.reshape(h, -1)
    return b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header) + chunk(b'IDAT', zlib.compress(rows, 8)) + chunk(b'IEND', b'')


def _linear_rgb_to_bytes(rgb):
    rgb = np.clip(rgb, 0, 1)
    rgb = np.where(rgb < 0.0031308, 12.92 * rgb, 1.055 * np.power(rgb, 1 / 2.4) - .055)
    return (rgb * 255).round().astype('u1')


def _base_color(mat, code):
    nodes = mat.node_tree.nodes
    shader, = (n for n in nodes if n.type == 'BSDF_PRINCIPLED')
    source = shader.inputs['Base Color'].links[0].from_node
    shrub = code == 20002359
    maple = code == 20001199
    if source.type == 'TEX_IMAGE':
        node = source
    elif shrub and source.name == 'MIX_RGB_18':
        node = nodes['TEX_IMAGE_2']
    elif maple and source.name == 'MIX_RGB_20':
        node = nodes['TEX_IMAGE_5']
    elif (source.type == 'MIX_RGB' and source.blend_type == 'MULTIPLY'
          and tuple(source.inputs[2].default_value) == (1., 1., 1., 1.)):
        node = source.inputs[1].links[0].from_node
    else:
        raise NativeError(f'{code} 网页不支持这组基础色通道')
    if node.type != 'TEX_IMAGE' or node.extension != 'REPEAT':
        raise NativeError(f'{code} 缺少支持的平铺贴图')
    mapping = node.inputs['Vector']
    flip = not mapping.is_linked
    if mapping.is_linked:
        transform = mapping.links[0].from_node
        if (transform.type != 'MAPPING' or tuple(transform.inputs['Location'].default_value) != (0., 1., 0.)
                or tuple(transform.inputs['Rotation'].default_value) != (0., 0., 0.)
                or tuple(transform.inputs['Scale'].default_value) != (1., -1., 1.)
                or transform.inputs['Vector'].links[0].from_socket.name != 'UV'):
            raise NativeError(f'{code} 非预期的 UV 映射')
    image = node.image
    if not image.packed_file:
        raise NativeError(f'{code} 缺少内嵌贴图内容')
    w, h = image.size
    data = np.empty((h, w, 4), dtype=np.float32)
    image.pixels.foreach_get(data.reshape(-1))
    data = data[::-1]
    out = np.empty((h, w, 4), dtype='u1')
    out[:, :, 3] = 255
    if shrub or maple:
        # 此件是颜色遮罩图：R 混合两种叶色，A 区分枝干和叶片，B 决定透明度。
        mix = nodes['MIX_RGB_8' if maple else 'MIX_RGB_7']
        low, high = (np.array(i.default_value[:3], dtype=np.float32) for i in mix.inputs[1:3])
        wood = np.array(nodes['MIX_RGB_9' if maple else 'MIX_RGB_8'].inputs[1].default_value[:3], dtype=np.float32)
        leaf = low + data[:, :, :1] * (high - low)
        rgb = wood + data[:, :, 3:] * (leaf - wood)
        if maple:
            tex = nodes['TEX_IMAGE_2'].image
            if tuple(tex.size) != (w, h) or tex.colorspace_settings.name != 'sRGB':
                raise NativeError('枫叶底色和遮罩尺寸或采样不同')
            base = np.empty_like(data)
            tex.pixels.foreach_get(base.reshape(-1))
            base = base[::-1, :, :3]
            rgb *= np.where(base <= .04045, base / 12.92, ((base + .055)/1.055)**2.4)
        out[:, :, 3] = (data[:, :, 2] * 255).round().astype('u1')
        out[:, :, :3] = _linear_rgb_to_bytes(rgb)
    else:
        if image.colorspace_settings.name != 'sRGB':
            raise NativeError(f'{code} 的底色不是 sRGB 贴图')
        # 显示库 PNG 的浮点访问器返回文件通道值。sRGB 字节直接还原。
        # 再做一次线性转 sRGB 会使木桶、木箱和灯笼明显泛白。
        out[:, :, :3] = (data[:, :, :3] * 255).round().astype('u1')
        if shader.inputs['Alpha'].is_linked:
            test = shader.inputs['Alpha'].links[0].from_node
            if test.type != 'MATH' or test.operation != 'GREATER_THAN':
                raise NativeError(f'{code} 未知的透明遮罩规则')
            out[:, :, 3] = (data[:, :, 3] > test.inputs[1].default_value) * 255
    return out, flip


def web_asset(obj):
    """返回 JSON 可编码值。UV 原点是图片左上角，所有重复纹理已铺入小图集。"""
    if obj.type != 'MESH' or obj.get('native_catalog_revision') != REVISION:
        raise NativeError('需要由 load_asset 读取的网格')
    code = int(obj['official_prefab_id'])
    mesh = obj.data
    mesh.calc_loop_triangles()
    materials = [_base_color(m, code) for m in mesh.materials]
    verts, uv, normals, tri, matid, keys = [], [], [], [], [], {}
    layer = mesh.uv_layers.active.data
    for t in mesh.loop_triangles:
        idx = t.material_index
        raw = np.array([layer[i].uv[:] for i in t.loops])
        if materials[idx][1]:
            raw[:, 1] = 1 - raw[:, 1]
        # 整个三角一起移到第一个重复单元；不逐顶点取模，以免跨缝拉花。
        raw -= np.floor(raw.min(axis=0))
        for j, uv0 in zip(t.loops, raw, strict=True):
            vertex = mesh.loops[j].vertex_index
            normal = mesh.corner_normals[j].vector[:]
            key = (vertex, idx, *uv0, *normal)
            if key not in keys:
                keys[key] = len(verts)
                verts.append(mesh.vertices[vertex].co[:])
                uv.append(uv0)
                normals.append(normal)
                matid.append(idx)
            tri.append(keys[key])
    uv = np.array(uv)
    positions = np.array(verts)
    if not np.isfinite(uv).all() or not np.isfinite(positions).all():
        raise NativeError('网格含无效坐标')
    matid = np.asarray(matid)
    blocks, offset = [], 0
    for index, (img, flip) in enumerate(materials):
        mask = matid == index
        h, w = img.shape[:2]
        pixels = uv[mask] * (w, h)
        width, height = np.maximum(1, np.ceil(pixels.max(0)).astype(int))
        if width > 4096 or height > 4096:
            raise NativeError('平铺区超出网页图集预算')
        # 三像素环形留边，兼顾线性过滤和较低级 mipmap。
        block = img[np.arange(-3, height + 3)[:, None] % h, np.arange(-3, width + 3)[None, :] % w]
        uv[mask] = pixels + (3, offset + 3)
        blocks.append(block)
        offset += block.shape[0]
    atlas = np.zeros((offset, max(im.shape[1] for im in blocks), 4), dtype='u1')
    atlas[:, :, 3] = 255
    y = 0
    for im in blocks:
        atlas[y:y+im.shape[0], :im.shape[1]] = im
        y += im.shape[0]
    uv /= (atlas.shape[1], atlas.shape[0])
    cutout = bool((atlas[:, :, 3] < 255).any())
    png = _png(atlas if cutout else atlas[:, :, :3])
    return dict(id=code, name=obj.name.split(' · ')[0], bounds=np.stack((positions.min(0), positions.max(0))).round(7).tolist(),
                v=positions.round(7).reshape(-1).tolist(), uv=uv.round(7).reshape(-1).tolist(), tri=tri,
                n=np.array(normals).round(5).reshape(-1).tolist(), cutout=cutout,
                texture='data:image/png;base64,' + base64.b64encode(png).decode('ascii'),
                texture_sha256=hashlib.sha256(png).hexdigest(), revision=obj['miliastra_asset_revision'],
                game_collision_verified=False)
