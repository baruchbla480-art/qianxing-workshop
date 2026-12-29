"""组内复制与切割镜像。来自自家 441f40d stage3_car/identity.py。

对象、场景链接和撤销由 project.transaction 统一管理。这里只改刚创建并登记的新副本。
"""
from __future__ import annotations

from array import array
from collections import defaultdict
import bpy


from ...project.fingerprint import IdentityError


def _rebind(block, remap):
    """约束、修改器、自定义指针和驱动跟随副本，组外对象继续按明确的外部引用处理。"""
    for prop in block.bl_rna.properties:
        if prop.identifier == 'parent' and isinstance(block, bpy.types.Object):
            # The transaction sets the parent and its inverse together after all siblings exist.
            continue
        if prop.type == "POINTER" and not prop.is_readonly:
            value = getattr(block, prop.identifier, None)
            if isinstance(value, bpy.types.ID) and value in remap:
                setattr(block, prop.identifier, remap[value])
    if isinstance(block, bpy.types.ID):
        for name, value in list(block.items()):
            if isinstance(value, bpy.types.ID) and value in remap:
                block[name] = remap[value]
    animation = getattr(block, "animation_data", None)
    if animation:
        if animation.action or animation.nla_tracks:
            raise IdentityError("此复制入口支持静态作品和部件驱动。请先保留动作原稿。")
        for curve in animation.drivers:
            for var in curve.driver.variables:
                for target in var.targets:
                    if target.id in remap:
                        target.id = remap[target.id]
                    elif target.id and not isinstance(target.id, bpy.types.Scene):
                        raise IdentityError("驱动引用了组合以外的数据，已停止复制。")


def _local_image(img, copied):
    if img.source != "GENERATED" and not img.packed_file:
        raise IdentityError(f"{img.name} 仍指向外部文件，请先在副本中打包贴图。")
    duplicate = img.copy()
    copied.append((bpy.data.images, duplicate))
    if img.is_dirty or img.source == "GENERATED":
        buf = array("f", [0]) * len(img.pixels)
        img.pixels.foreach_get(buf)
        duplicate.pixels.foreach_set(buf)
        duplicate.update()
    return duplicate


def _clone_subtree(mapping):
    remap = dict(mapping)
    copied = []
    redundant = []
    try:
        for src, dst in mapping.items():
            if src.library or getattr(src.data, "library", None) or len(src.users_scene) != 1:
                raise IdentityError(f"{src.name} 为外链或跨场景共用。请在独立副本上操作。")
            if src.type not in {"EMPTY", "MESH", "CURVE", "SURFACE", "FONT"}:
                raise IdentityError(f"{src.name} 不是可独立复制的实体。")
            if any(m.type == "NODES" for m in src.modifiers):
                raise IdentityError(f"{src.name} 使用共用几何节点，请先保留原件并转出网格。")
            if src.data:
                if src.data == dst.data:
                    raise IdentityError(f"{src.name} 复制后仍共用几何，已停止。")
                if src.data in remap:
                    duplicate = dst.data
                    dst.data = remap[src.data]
                    redundant.append(duplicate)
                else:
                    remap[src.data] = dst.data
                if src.data.shape_keys:
                    if not dst.data.shape_keys or dst.data.shape_keys == src.data.shape_keys:
                        raise IdentityError("复制后形态键仍然共用，已停止。")
                    remap[src.data.shape_keys] = dst.data.shape_keys
        for src, dst in mapping.items():
            for i, slot in enumerate(src.material_slots):
                mat = slot.material
                if mat is None:
                    continue
                if mat not in remap:
                    new_mat = mat.copy()
                    copied.append((bpy.data.materials, new_mat))
                    remap[mat] = new_mat
                    if new_mat.node_tree:
                        for node in new_mat.node_tree.nodes:
                            if getattr(node, "node_tree", None):
                                raise IdentityError(f"{mat.name} 含共用节点组，不能安全独立复制。")
                            img = getattr(node, "image", None)
                            if img and img not in remap:
                                remap[img] = _local_image(img, copied)
                dst.material_slots[i].material = remap[mat]
        for dst in remap.values():
            _rebind(dst, remap)
            if isinstance(dst, bpy.types.Object):
                for item in (*dst.modifiers, *dst.constraints):
                    _rebind(item, remap)
            if isinstance(dst, bpy.types.Material) and dst.node_tree:
                _rebind(dst.node_tree, remap)
                for node in dst.node_tree.nodes:
                    _rebind(node, remap)
    except Exception:
        # 仅处理这次事务新建的数据。对象和其余数据由 transaction.apply 回退。
        for store, data in copied:
            store.remove(data, do_unlink=True)
        raise
    finally:
        for data in redundant:
            if not data.users:
                collection = bpy.data.meshes if isinstance(data, bpy.types.Mesh) else bpy.data.curves
                collection.remove(data)


def _bake(src, dst, graph):
    if src.type != 'MESH' or src.mode != 'OBJECT':
        raise ValueError(f"{src.name} 请切回物体模式后再转换。")
    old = dst.data
    if old is src.data:
        raise ValueError(f"{src.name} 网格副本与原件仍共用，已停止。")
    mesh = bpy.data.meshes.new_from_object(src.evaluated_get(graph), preserve_all_data_layers=True, depsgraph=graph)
    if not mesh or not mesh.vertices:
        if mesh is not None and not mesh.users:
            bpy.data.meshes.remove(mesh)
        raise ValueError(f"{src.name} 求值后没有顶点。")
    dst.data = mesh
    dst.modifiers.clear()
    if old and not old.users:
        bpy.data.meshes.remove(old)


def prepare_copies(work, result, added):
    """只接管显式的组复制和求值副本，普通 copy 与撤销恢复沿用工坊默认路径。"""
    batches = defaultdict(dict)
    scene = bpy.context.scene
    graph = None
    for uid, dst in added.items():
        p = work.parts[uid]
        if not p.cloned_from_uid or scene.get('qx_retired_' + uid) == dst:
            continue
        src = result.get(p.cloned_from_uid)
        if src is None:
            raise IdentityError(f"{p.name} 缺少复制来源。")
        token = p.params.get('qx_copy_set')
        if token and token != work.parts[p.cloned_from_uid].params.get('qx_copy_set'):
            if src in batches[token]:
                raise IdentityError(f"{p.name} 同一份组合内重复使用了相同的源身份。")
            batches[token][src] = dst
        if p.params.get('qx_evaluated_mesh') and p.kind == 'manual' and src.modifiers:
            graph = graph or bpy.context.evaluated_depsgraph_get()
            _bake(src, dst, graph)
    for mapping in batches.values():
        _clone_subtree(mapping)

