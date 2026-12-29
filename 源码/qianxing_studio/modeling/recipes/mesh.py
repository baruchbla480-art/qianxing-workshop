"""Pascal 的网格先回到局部坐标，分离姿态和拓扑。Blender 中可直接进编辑模式。"""
import base64
import zlib

import bpy
import numpy as np
from mathutils import Matrix
from ...project import colors
from ...protocol import math3d

# 统一遵循工坊的 glTF → 千星 → Blender 坐标路径。两个换基一起使用，保留右手性。
BASIS = np.asarray([math3d.native_to_blender_pos(math3d.gltf_to_native_pos(p))
                    for p in np.eye(3).tolist()]).T


def point(v):
    return (BASIS @ v).tolist()


def pose_matrix(pose):
    rot = BASIS @ np.asarray(pose['r']).reshape(3, 3) @ BASIS.T
    matrix = Matrix(rot.tolist()).to_4x4()
    matrix.translation = point(pose['t'])
    return matrix


def _read(blob, rows, cols):
    data = np.frombuffer(base64.b64decode(blob, validate=True), dtype='<f4')
    if data.size != cols * rows or not np.isfinite(data).all():
        raise ValueError('配方网格数据损坏或包含非数值')
    return data.reshape(rows, cols)


def encode(data, rest):
    """保留 UV 缝与每个角的法线，不用外框代替圆角、截面或回转面。"""
    n = 3 * data['count']
    rotation = np.asarray(rest['r']).reshape(3, 3) @ BASIS.T
    xyz = (_read(data['position'], n, 3) - rest['t']) @ rotation
    normals = _read(data['normal'], n, 3) @ rotation
    uv = _read(data['uv'], n, 2)
    combined = np.column_stack((xyz, normals, uv)).astype('<f4')
    payload = base64.b64encode(zlib.compress(combined.tobytes())).decode('ascii')
    return dict(count=data['count'], corners=payload)


def decode(spec):
    count = spec.get('count')
    if type(count) is not int or not 0 < count <= 100_000:
        raise ValueError('配方网格三角形数量无效')
    size = count * 3 * 8 * 4
    compressed = spec.get('corners')
    if not isinstance(compressed, str) or len(compressed) > size * 2 + 100:
        raise ValueError('配方网格长度不符')
    try:
        stream = zlib.decompressobj()
        raw = stream.decompress(base64.b64decode(compressed, validate=True), size + 1)
    except (ValueError, zlib.error) as e:
        raise ValueError('配方网格无法解压') from e
    data = np.frombuffer(raw, dtype='<f4')
    if len(raw) != size or not stream.eof or stream.unused_data or not np.isfinite(data).all():
        raise ValueError('配方网格已损坏')
    return data.reshape((-1, 8))


def arrays(spec):
    corners = decode(spec)
    xyz, normals, uv = np.split(corners, [3, 6], axis=1)
    # Three 的非索引三角形在硬边、UV 缝处拆点。只焊接位置相同的点，法线与 UV 仍按角存。
    vertices, inverse = np.unique(xyz, axis=0, return_inverse=True)
    faces = inverse.reshape(-1, 3)
    tri = vertices[faces].astype(float)
    cross = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    keep = np.flatnonzero(np.any(cross != 0., axis=1))
    # 开口圆柱和回转面在原渲染器含反向副本。Blender 双面显示，只留一张面。
    _, first = np.unique(np.sort(faces[keep], axis=1), axis=0, return_index=True)
    keep = keep[np.sort(first)]
    if not len(keep):
        raise ValueError('配方没有有效面')
    used, indices = np.unique(faces[keep], return_inverse=True)
    return (vertices[used], indices.reshape(-1, 3),
            normals.reshape(-1, 3, 3)[keep].reshape(-1, 3),
            uv.reshape(-1, 3, 2)[keep].reshape(-1, 2))


def _mesh(part):
    xyz, faces, normal, uv = arrays(part.params['recipe_mesh'])
    data = bpy.data.meshes.new(part.name)
    try:
        data.from_pydata(xyz.tolist(), [], faces.tolist(), shade_flat=False)
        if data.validate(verbose=False, clean_customdata=False):
            raise ValueError(f'{part.name} 网格有非法面，未覆盖原稿')
        data.uv_layers.new(name='配方 UV').data.foreach_set('uv', uv.ravel())
        data.normals_split_custom_set(normal.tolist())
        data.update()
        return data
    except Exception:
        bpy.data.meshes.remove(data)
        raise


def make_object(part):
    return bpy.data.objects.new(part.name, _mesh(part))


def replace_mesh(ob, prior, part):
    if part.params.get('recipe_mesh') == prior.params.get('recipe_mesh'):
        return None
    if (ob.type != 'MESH' or ob.data.shape_keys or ob.data.library or ob.vertex_groups or
            (prior.mesh_digest and prior.mesh_digest != prior.source_meta.get('canonical_mesh'))):
        raise ValueError(f'{prior.name} 已经改过网格或有绑定，不能用配方覆盖。请先保留手改或另建一份')
    data = _mesh(part)
    for material in ob.data.materials:
        data.materials.append(material)
    ob.data = data
    return ob


def apply_emission(ob, part):
    """灯槽只在本件上改。导出发光由独立 G08 灯承担，面自发光是 Blender 预览。"""
    target = part.params.get('recipe_emission')
    if not ob.material_slots:
        if target:
            raise ValueError(f'{part.name} 缺少灯槽材质')
        return
    material = ob.material_slots[0].material
    if not material:
        raise ValueError(f'{part.name} 的灯槽没有材质')
    if not target and not material.get('qx_recipe_lit'):
        return
    shader = colors.surface(material)
    if not shader or any(shader.inputs[k].is_linked for k in ('Emission Color', 'Emission Strength')):
        raise ValueError(f'{part.name} 的发光由节点连线控制，请先保留该手改')
    color = colors.rgba(target['color']) if target else (0., 0., 0., 1.)
    strength = float(target['intensity']) if target else 0.
    if (abs(shader.inputs['Emission Strength'].default_value - strength) < 1.e-6 and
            np.allclose(shader.inputs['Emission Color'].default_value, color, atol=1.e-6)):
        return
    copied = material.copy()
    if 'qx_palette' in copied:
        del copied['qx_palette']
    copied['qx_recipe_lit'] = bool(target)
    node = colors.surface(copied)
    node.inputs['Emission Color'].default_value = color
    node.inputs['Emission Strength'].default_value = strength
    ob.material_slots[0].material = copied
