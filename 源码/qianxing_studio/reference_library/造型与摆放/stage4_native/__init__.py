"""按编号读渊星本机显示库，在 Blender 中取得带贴图的单个可选网格。

只读库。仅供本地预览。千星输出保留原生编号、原枢轴和实例变换，
不把显示网格重新拼成装饰件。未测游戏碰撞。
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

VERSION = '1.2.7'
REVISION = '50d208f2310b2cc4ab452ccc9435350f095e8aad06dd5dbab3d4523d2de1d6b6'
_BASE = Path(r'E:\AI\其他软件\Blender\渊星工具箱\YuanxingTools\blender\versions') / VERSION
_CATALOG = 'official_prefab_blender_library.json'
_CATALOG_SHA256 = 'da1b32ec4a9c39e5221e64a680a4b81ebfb82b65dd411874bcc451f9904ddd92'


class NativeError(ValueError):
    """显示库缺失、错版或数据不可安全使用时保留现场。"""


def verify_web_asset(data, code):
    """只核对已确认的本地显示依赖。无需安装 Blender 或读取渊星库。"""
    from .verified import WEB_SHA256
    if (not isinstance(data, dict) or type(data.get('id')) is not int
            or str(data['id']) != str(code) or data['id'] not in WEB_SHA256):
        raise NativeError(f'原生模型 {code} 缺少对应的已核对显示数据')
    body = json.dumps(data, ensure_ascii=False, sort_keys=True, allow_nan=False,
                      separators=(',', ':')).encode('utf8')
    digest = hashlib.sha256(body).hexdigest()
    if digest != WEB_SHA256[data['id']]:
        raise NativeError(f'原生模型 {code} 的显示网格、贴图或版本改变，请恢复同版依赖再出图')
    return digest


def library_dir():
    """可用当前进程 STAGE4_YUANXING_LIBRARY 指向同版只读 library 目录。"""
    override = os.environ.get('STAGE4_YUANXING_LIBRARY')
    choices = [Path(override)] if override else list(_BASE.glob('*/libraries/0/library'))
    choices = [p for p in choices if (p / _CATALOG).is_file()]
    if len(choices) != 1:
        raise NativeError('未找到唯一渊星 1.2.7 显示模型库。已内嵌贴图的活稿仍可打开，换件须恢复同版库。')
    return choices[0].resolve()


def _child(root, name):
    path = root / name
    if not path.is_file() or path.resolve() != path or not path.resolve().is_relative_to(root):
        raise NativeError(f'模型或贴图缺失、越界或引用被重定向 {name}')
    return path


def describe(prefab_id):
    code = str(prefab_id)
    if not re.fullmatch(r'[1-9][0-9]{7}', code):
        raise NativeError('需要八位十进制原生编号')
    raw = _child(library_dir(), _CATALOG).read_bytes()
    if hashlib.sha256(raw).hexdigest() != _CATALOG_SHA256:
        raise NativeError('本地渊星素材表内容变化，请核对同名编号与实际版本')
    data = json.loads(raw.decode('utf-8-sig'))
    if data['revision'] != REVISION:
        raise NativeError('渊星素材表版本变化，请先重新核对实际网格、枢轴和贴图')
    rows = [r for r in data['prefabs'] if r['prefab_id'] == code]
    if len(rows) != 1:
        raise NativeError(f'原生编号 {code} 不存在或重号')
    row = rows[0]
    d = row['display']
    if (not all(row['capabilities'].get(k) is True for k in ('display', 'exportable', 'transform'))
            or d['axis'] != 'Blender Z-up; game Y-up' or d['units'] != 'metres'
            or d['pivot'] != [0, 0, 0] or not re.fullmatch(r'geometry-[0-3]\.blend', d['file'])):
        raise NativeError(f'编号 {code} 缺少可核对的摆放、单位或枢轴依据')
    return row


def _instances(root):
    """未链接入场景时 matrix_world 可能仍是单位阵。显式合成父级和集合偏移。"""
    from mathutils import Matrix
    def local(ob):
        if ob.constraints or ob.modifiers or ob.animation_data or ob.parent_type != 'OBJECT':
            raise NativeError('原生显示件有未展开的约束、修改器或动画')
        if ob.parent:
            return local(ob.parent) @ ob.matrix_parent_inverse @ ob.matrix_basis
        return ob.matrix_basis.copy()

    def walk(ob, m):
        if ob.type == 'MESH':
            if ob.data.shape_keys or m.to_3x3().determinant() <= 0:
                raise NativeError('原生网格含未验证的形变或镜像')
            yield ob.data, m
        elif ob.type != 'EMPTY':
            raise NativeError(f'原生显示件有未支持的类型 {ob.type}')
        if ob.instance_collection:
            col = ob.instance_collection
            outer = m @ Matrix.Translation(-col.instance_offset)
            for child in col.all_objects:
                yield from walk(child, outer @ local(child))
    return list(walk(root, local(root)))


def _join(rows, name):
    """单件保留原始网格数据。树的叶与树干跨网格时保留分材质、角点 UV 和法线。"""
    import bpy
    if not rows or any(not me.vertices or not me.polygons or not me.uv_layers.active
                       or not me.materials for me, _ in rows):
        raise NativeError('原生显示网格、UV 或材质不完整')
    if len(rows) == 1:
        src, mat = rows[0]
        me = src.copy()
        me.name = name
        me.transform(mat)
        me.update()
        return me
    verts, faces, uv, normals, attrs, materials = [], [], [], [], [], []
    for src, mat in rows:
        if len(src.uv_layers) != 1 or src.color_attributes:
            raise NativeError('多网格素材含额外 UV 或顶点色，须单独处理')
        nv, nm = len(verts), len(materials)
        verts.extend(mat @ v.co for v in src.vertices)
        faces.extend(tuple(nv + j for j in f.vertices) for f in src.polygons)
        uv.extend(e.uv.copy() for e in src.uv_layers.active.data)
        nmat = mat.to_3x3().inverted().transposed()
        normals.extend((nmat @ n.vector).normalized() for n in src.corner_normals)
        attrs.extend((nm + f.material_index, f.use_smooth) for f in src.polygons)
        materials.extend(src.materials)
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    for m in materials:
        me.materials.append(m)
    layer = me.uv_layers.new(name='UVMap')
    for corner, value in zip(layer.data, uv, strict=True):
        corner.uv = value
    for face, (idx, smooth) in zip(me.polygons, attrs, strict=True):
        face.material_index = idx
        face.use_smooth = smooth
    me.normals_split_custom_set(normals)
    me.update()
    return me


def _pack(mesh, folder, display, old, quality):
    seen = set()
    for mat in mesh.materials:
        if mat is None or not mat.node_tree or mat in old['materials']:
            raise NativeError('原生材质缺失或与已有材质共用，停止修改')
        for node in mat.node_tree.nodes:
            if node.type != 'TEX_IMAGE':
                continue
            image = node.image
            if not image or image in old['images']:
                raise NativeError('原生贴图缺失或与已有贴图共用，停止替换')
            key = image.get('miliastra_image_id')
            rel = image.get('miliastra_clear_path', '')
            if (key not in display['dependencies']
                    or not re.fullmatch(r'textures-clear/[0-3]/[a-f0-9]{64}\.png', rel)):
                raise NativeError('原生贴图与指定编号或版本不一致')
            path = _child(folder, rel)
            raw = path.read_bytes()
            if hashlib.sha256(raw).hexdigest() != path.stem or path.stem != key:
                raise NativeError(f'同名贴图内容发生变化 {rel}')
            image.filepath = str(path)
            image.reload()
            if not all(image.size):
                raise NativeError(f'贴图未正常解码 {rel}')
            # 即使日后在 Blender 手动“解包到原位置”，也不能以外部库为写入目标。
            # 库自带 light 文件名不是文件内容摘要。轻量档从已核对的高清图
            # 在内存缩小一半，保留同一个 UV 和绑定，绝不回写原图。
            if quality == 'light':
                import numpy as np
                from .preview import _png
                image.scale(*(max(1, n//2) for n in image.size))
                width, height = image.size
                pixels = np.empty((height, width, 4), dtype=np.float32)
                image.pixels.foreach_get(pixels.reshape(-1))
                raw = _png((pixels[::-1] * 255).clip(0, 255).round().astype('u1'))
            content_id = hashlib.sha256(raw).hexdigest()
            image.filepath_raw = f'//原生显示贴图/{quality}/{content_id}.png'
            image.pack(data=raw, data_len=len(raw))
            if not image.packed_file or image.packed_file.data != raw:
                raise NativeError(f'贴图未完整嵌入活稿 {rel}')
            seen.add(key)
    if not seen or seen != set(display['dependencies']):
        raise NativeError('原生素材实际引用的贴图集合与编号记录不一致')


def load_asset(prefab_id, *, quality='clear'):
    """按编号返回一个未链接的本地 Mesh Object。Z 向上、米制、原始枢轴。

    默认嵌入高清贴图。light 在内存生成半尺寸贴图。同款重复件可用 ob.copy() 共享 mesh。
    """
    import bpy
    if quality not in ('clear', 'light'):
        raise NativeError('quality 应为 clear 或 light')
    row = describe(prefab_id)
    folder = library_dir()
    d = row['display']
    file = _child(folder, d['file'])
    name = d['root_name']
    groups = ('objects', 'collections', 'meshes', 'materials', 'images', 'libraries')
    old = {g: set(getattr(bpy.data, g)) for g in groups}
    output = None
    try:
        with bpy.data.libraries.load(str(file), link=False) as (src, dst):
            if name not in src.objects:
                raise NativeError(f'模型库缺少 {name} · {prefab_id}')
            dst.objects = [name]
        handle = dst.objects[0]
        if (not handle or handle in old['objects'] or handle.get('official_prefab_id') != str(prefab_id)
                or handle.get('miliastra_asset_revision') != d['revision']
                or not handle.get('miliastra_asset_has_visual')):
            raise NativeError(f'同名原生件的编号、版本或显示数据不符 {prefab_id}')
        rows = _instances(handle)
        mesh = _join(rows, f'{name} · {prefab_id}')
        _pack(mesh, folder, d, old, quality)
        for dim in range(3):
            vals = [v.co[dim] for v in mesh.vertices]
            if any(abs(ext(vals) - d['bounds'][ext.__name__][dim]) > 0.0001 for ext in (min, max)):
                raise NativeError(f'编号 {prefab_id} 的实测范围与登记的米制坐标不符')
        result = bpy.data.objects.new(f'{name} · {prefab_id}', mesh)
        result['official_prefab_id'] = str(prefab_id)
        result['miliastra_asset_revision'] = d['revision']
        result['native_quality'] = quality
        result['native_mesh_count'] = len(rows)
        result['native_catalog_revision'] = REVISION
        output = result
        return result
    finally:
        # 只回收本次导入产生的临时数据，绝不清空场景或全局清理孤立数据块。
        for group in groups:
            ids = getattr(bpy.data, group)
            for item in set(ids) - old[group]:
                detached = group == 'libraries' and not item.users_id
                if item != output and (group in ('objects', 'collections') or not item.users or detached):
                    ids.remove(item)
