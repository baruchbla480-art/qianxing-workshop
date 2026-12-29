"""Grouping and pivot calculations ported from MiliastraTools 44db6abd01ac
miliastra_core/gpt2gia/parents.py and export/decoration.py. GPL-3.0.
All rotations use the common native Ry @ Rx @ Rz matrix. Source vertex bounds
override unit-box estimates. Logical parts stay together whenever they fit.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any, Sequence

import numpy as np

from .math3d import native_rotation_matrix
from .specs import MAX_DECORATIONS_PER_HOST as MAX_DECORATIONS_PER_PARENT, HOST_PREFAB_ID as DEFAULT_WRAPPER_TEMPLATE_ID

DEFAULT_DECORATION_ID_START = 0x40000001
WRAPPER_SCALE_REDUCTION = 0.004
MIN_WRAPPER_SCALE = 0.01


WRAPPER_MODE_BOUNDING_BOX = "BOUNDING_BOX"
WRAPPER_MODE_SHRINK_HIDE = "SHRINK_HIDE"
WRAPPER_MODE_RANDOM_GROUP_OBJECT = "RANDOM_GROUP_OBJECT"
WRAPPER_MODES = frozenset(
    {
        WRAPPER_MODE_BOUNDING_BOX,
        WRAPPER_MODE_SHRINK_HIDE,
        WRAPPER_MODE_RANDOM_GROUP_OBJECT,
    }
)


@dataclass(frozen=True)
class DecorationGroup:
    parent_position: tuple[float, float, float]
    parent_scale: tuple[float, float, float]
    objects: tuple[dict[str, Any], ...]
    parent_rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    parent_object_index: int | None = None
    parent_name: str | None = None
    parent_group: str | None = None
    parent_anchor: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class GeometryBounds:
    minimum: tuple[float, float, float]
    maximum: tuple[float, float, float]
    center: tuple[float, float, float]
    bottom_center: tuple[float, float, float]
    size: tuple[float, float, float]


def _vec3(item: dict[str, Any], key: str, default: Sequence[float]) -> tuple[float, float, float]:
    value = item.get(key, default)
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f"{key} must be [x,y,z]")
    result = tuple(float(component) for component in value)
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f"{key} 包含非有限数")
    return result


def reduce_wrapper_scale(scale: Sequence[float]) -> tuple[float, float, float]:
    """Lower every wrapper scale axis by 0.004 while keeping it valid."""
    source = _vec3({"value": scale}, "value", (1.0, 1.0, 1.0))
    if any(value <= 0 for value in source):
        raise ValueError("父空模型原始 scale 三轴必须 > 0")
    return tuple(max(MIN_WRAPPER_SCALE, value - WRAPPER_SCALE_REDUCTION) for value in source)


def _rotated_half_extents(scale, rotation_deg):
    half = np.abs(np.asarray(scale, dtype=float)) / 2.
    return tuple(float(v) for v in np.abs(native_rotation_matrix(rotation_deg)) @ half)


def geometry_bounds(objects: Sequence[dict[str, Any]]) -> GeometryBounds:
    """Merged rotation-aware AABB and the empty-model bottom-center anchor."""
    if not objects:
        raise ValueError("无法计算空对象组的几何边界")
    minimum = [math.inf, math.inf, math.inf]
    maximum = [-math.inf, -math.inf, -math.inf]
    for item in objects:
        position = _vec3(item, "position", (0.0, 0.0, 0.0))
        rotation = _vec3(item, "rotation", (0.0, 0.0, 0.0))
        scale = _vec3(item, "scale", (1.0, 1.0, 1.0))
        if any(value <= 0 for value in scale):
            raise ValueError("scale 三轴必须 > 0")
        if "_native_bounds" in item:
            low, high = item["_native_bounds"]
            if len(low) != 3 or len(high) != 3 or any(not math.isfinite(x) for x in (*low, *high)):
                raise ValueError("顶点外框需要有限的三维最小值和最大值")
            for axis in range(3):
                if low[axis] > high[axis]:
                    raise ValueError("顶点外框底边高于顶边")
                minimum[axis] = min(minimum[axis], low[axis])
                maximum[axis] = max(maximum[axis], high[axis])
            continue
        extents = _rotated_half_extents(scale, rotation)
        for axis in range(3):
            minimum[axis] = min(minimum[axis], position[axis] - extents[axis])
            maximum[axis] = max(maximum[axis], position[axis] + extents[axis])
    minimum_tuple = tuple(minimum)
    maximum_tuple = tuple(maximum)
    center = tuple((minimum[axis] + maximum[axis]) / 2.0 for axis in range(3))
    bottom_center = (center[0], minimum[1], center[2])
    size = tuple(maximum[axis] - minimum[axis] for axis in range(3))
    return GeometryBounds(minimum_tuple, maximum_tuple, center, bottom_center, size)


def geometry_center(objects: Sequence[dict[str, Any]]) -> tuple[float, float, float]:
    """Geometric center of the merged, rotation-aware AABB."""
    return geometry_bounds(objects).center


def place_objects_on_backing(
    objects: Sequence[dict[str, Any]],
    backing: dict[str, Any],
) -> list[dict[str, Any]]:
    """Place centered box objects directly on the backing's top surface."""
    backing_position = _vec3(backing, "position", (0.0, 0.0, 0.0))
    backing_scale = _vec3(backing, "scale", (1.0, 1.0, 1.0))
    if any(value <= 0 for value in backing_scale):
        raise ValueError("叠底 scale 三轴必须 > 0")
    backing_top_y = backing_position[1] + backing_scale[1] / 2.0

    placed: list[dict[str, Any]] = []
    for item in objects:
        position = list(_vec3(item, "position", (0.0, 0.0, 0.0)))
        scale = _vec3(item, "scale", (1.0, 1.0, 1.0))
        if any(value <= 0 for value in scale):
            raise ValueError("线稿对象 scale 三轴必须 > 0")
        # 方块原点位于几何中心。让每个线条方块的底面与叠底顶面严格相接。
        position[1] = backing_top_y + scale[1] / 2.0
        placed_item = dict(item)
        placed_item["position"] = position
        placed.append(placed_item)
    return placed


def group_objects_for_decoration(
    objects: Sequence[dict[str, Any]],
    max_per_parent: int = MAX_DECORATIONS_PER_PARENT,
    *,
    parent_position: Sequence[float] | None = None,
    parent_scale: Sequence[float] | None = None,
    fixed_parent_scale: float | None = None,
) -> list[DecorationGroup]:
    maximum = int(max_per_parent)
    if not 1 <= maximum <= MAX_DECORATIONS_PER_PARENT:
        raise ValueError(f"每个空模型的装饰物数量必须位于 1..{MAX_DECORATIONS_PER_PARENT}")
    if fixed_parent_scale is not None and (
        parent_position is not None or parent_scale is not None
    ):
        raise ValueError(
            "fixed_parent_scale 不能与 parent_position 或 parent_scale 同时提供"
        )
    if (parent_position is None) != (parent_scale is None):
        raise ValueError("parent_position 与 parent_scale 必须同时省略或同时提供")
    resolved_fixed_scale: float | None = None
    if fixed_parent_scale is not None:
        try:
            resolved_fixed_scale = float(fixed_parent_scale)
        except (TypeError, ValueError) as exc:
            raise ValueError("fixed_parent_scale 必须是有限正数") from exc
        if not math.isfinite(resolved_fixed_scale) or resolved_fixed_scale <= 0:
            raise ValueError("fixed_parent_scale 必须是有限正数")
    if not objects:
        return []

    if resolved_fixed_scale is not None:
        fixed_scale = (resolved_fixed_scale,) * 3
        groups: list[DecorationGroup] = []
        shared_position = geometry_bounds(objects).center
        for chunk in split_by_part(objects, maximum):
            groups.append(DecorationGroup(shared_position, fixed_scale, chunk))
        return groups

    bounds = geometry_bounds(objects)
    # 自动模式使用整批包围盒底面中心；实体主体模式使用调用方成对提供的
    # 位置和目标缩放。分组只用于满足 999 上限，所有分组共享同一变换。
    shared_position = (
        bounds.bottom_center
        if parent_position is None
        else _vec3({"value": parent_position}, "value", bounds.bottom_center)
    )
    requested_scale = (
        bounds.size
        if parent_scale is None
        else _vec3({"value": parent_scale}, "value", bounds.size)
    )
    # 包装主体三轴均沿用既有“原目标值 - 0.004”补偿。子装饰物后续以这个
    # 最终父缩放做逆变换，因此显示几何不会随父缩放补偿而改变。
    shared_scale = reduce_wrapper_scale(requested_scale)
    groups: list[DecorationGroup] = []
    # A non-uniform empty parent would shear a rotated child.
    shared_scale = (max(shared_scale),) * 3
    for chunk in split_by_part(objects, maximum):
        groups.append(DecorationGroup(shared_position, shared_scale, chunk))
    return groups


def split_by_part(items, limit=MAX_DECORATIONS_PER_PARENT):
    """Pack complete semantic parts first. Spatially split only parts exceeding the cap."""
    if type(limit) is not int or not 1 <= limit <= MAX_DECORATIONS_PER_PARENT:
        raise ValueError(f"每组需要 1 到 {MAX_DECORATIONS_PER_PARENT} 件")
    if not items:
        return []
    if len(items) <= limit:
        return [tuple(items)]
    by_part = {}
    for i, item in enumerate(items):
        key = item.get("part_id") or item.get("part") or item.get("collection")
        if key is None:
            key = ("source", item.get("source_id") or i)
        by_part.setdefault(key, []).append(i)

    def cut(indexes):
        if len(indexes) <= limit:
            yield indexes
            return
        points = np.asarray([_vec3(items[i], "position", (0., 0., 0.)) for i in indexes], dtype=float)
        axis = int(np.argmax(np.ptp(points, axis=0)))
        order = np.argsort(points[:, axis], kind="stable")
        ordered = [indexes[j] for j in order]
        parts = (len(ordered) + limit - 1) // limit
        mid = (parts // 2) * limit
        yield from cut(ordered[:mid])
        yield from cut(ordered[mid:])

    fragments = [piece for indices in by_part.values() for piece in cut(indices)]
    bins = []
    for part in sorted(fragments, key=lambda x: (-len(x), x[0])):
        for dest in bins:
            if len(dest) + len(part) <= limit:
                dest.extend(part)
                break
        else:
            bins.append(list(part))
    return [tuple(items[i] for i in sorted(part)) for part in sorted(bins, key=min)]


def _vector(value: Any, field: str) -> tuple[float, float, float]:
    if not isinstance(value, (list, tuple)) or len(value) != 3:
        raise ValueError(f'{field} 必须为 [x,y,z]')
    if any(isinstance(component, bool) or not isinstance(component, (int, float)) for component in value):
        raise ValueError(f'{field} 三轴必须为数值')
    result = tuple(float(component) for component in value)
    if not all(math.isfinite(component) for component in result):
        raise ValueError(f'{field} 三轴必须为有限数')
    if any(not 0 <= component <= 1 for component in result):
        raise ValueError(f'{field} 三轴必须位于 0..1')
    return result


def prepare_parent_groups(
    objects: Sequence[dict[str, Any]],
    source_names: Sequence[Any],
    config: Any,
    *,
    hidden_scale: float,
    max_per_parent: int,
) -> list[DecorationGroup]:
    """Build named groups and one default group in the Y-UP coordinate system."""
    if len(objects) != len(source_names):
        raise ValueError('分组名称数与源物体数不符')
    if not isinstance(config, dict):
        raise ValueError('父级配置 JSON 必须为父级名称到配置对象的字典')
    if not 1 <= max_per_parent <= MAX_DECORATIONS_PER_PARENT:
        raise ValueError(f'每组装饰物数量必须位于 1..{MAX_DECORATIONS_PER_PARENT}')
    if not math.isfinite(hidden_scale) or not 0 < hidden_scale <= 1:
        raise ValueError('wrapper_hidden_scale 必须位于 (0, 1]')
    scale = (float(hidden_scale),) * 3

    by_name: dict[str, list[int]] = {}
    for index, name in enumerate(source_names):
        if isinstance(name, str):
            by_name.setdefault(name, []).append(index)
    assigned: set[int] = set()
    parent_names: set[str] = set()
    groups: list[DecorationGroup] = []

    def append_group(name: str, items: tuple[dict[str, Any], ...], anchor: tuple[float, float, float]) -> None:
        # Every split uses the full logical group's bounds, including the default group.
        bounds = geometry_bounds(items)
        position = tuple(bounds.minimum[axis] + anchor[axis] * bounds.size[axis] for axis in range(3))
        chunks = split_by_part(items, max_per_parent)
        count = len(chunks)
        for part, chunk in enumerate(chunks, 1):
            exported_name = name if count == 1 else f'{name}_{part:03d}'
            if exported_name in parent_names:
                raise ValueError(f'拆分后父实体名称冲突：{exported_name}，请修改父级名称')
            parent_names.add(exported_name)
            groups.append(DecorationGroup(
                parent_position=position, parent_scale=scale, parent_rotation=(0.0, 0.0, 0.0),
                objects=chunk, parent_name=exported_name,
                parent_group=name, parent_anchor=anchor,
            ))

    for name, entry in config.items():
        if not isinstance(name, str) or not name.strip():
            raise ValueError('父级名称必须为非空字符串')
        if not isinstance(entry, dict):
            raise ValueError(f'父级 {name} 的配置必须为对象')
        unknown = set(entry) - {'children', 'anchor'}
        if unknown:
            raise ValueError(f'父级 {name} 的配置包含不支持的字段：{", ".join(sorted(map(str, unknown)))}')
        children = entry.get('children')
        if not isinstance(children, list) or not children:
            raise ValueError(f'父级 {name}.children 必须为非空子元件名称列表')
        indices = []
        for child in children:
            if not isinstance(child, str) or not child.strip():
                raise ValueError(f'父级 {name}.children 中的名称必须为非空字符串')
            matches = by_name.get(child, [])
            if not matches:
                raise ValueError(f'父级 {name} 引用了不存在的子元件：{child}')
            if len(matches) != 1:
                raise ValueError(f'子元件名称不唯一：{child}，请为物体列表使用唯一 name')
            index = matches[0]
            if index in assigned:
                raise ValueError(f'子元件 {child} 被重复分配到父级 {name}')
            assigned.add(index)
            indices.append(index)
        items = tuple(objects[index] for index in indices)
        anchor = _vector(entry.get('anchor', (0.5, 0.5, 0.5)), f'父级 {name}.anchor')
        append_group(name, items, anchor)

    remaining = tuple(item for index, item in enumerate(objects) if index not in assigned)
    if remaining:
        count = len(split_by_part(remaining, max_per_parent))
        name = '默认父级'
        serial = 1
        while any((name if count == 1 else f'{name}_{part:03d}') in parent_names
                  for part in range(1, count + 1)):
            serial += 1
            name = f'默认父级_{serial}'
        append_group(name, remaining, (0.5, 0.5, 0.5))
    return groups
