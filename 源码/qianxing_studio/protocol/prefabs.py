"""Authoring groups shared by Blender, automation and importing a source draft.

The Blender collection/root/selection rules and mirror expansion come from
Miliastra-Blender-Toolkit 97402a1e49f1 (GPL-3.0). The native grouping layer
integrates MiliastraTools parents.py with measured world-space bounds, split-by-part,
shared pivots and per-piece metadata. It does not depend on an active Blender process.
"""
from __future__ import annotations

import copy
import math
import random
from collections import defaultdict
from dataclasses import replace

import numpy as np

from . import math3d as m
from .appearance import AppearanceSpec, normalize_appearance, strict_bool
from .gia_codec import GiaDocument, GiaEntity, GiaDecoration, _preflight, reserve_ids
from .parents import _vector, geometry_bounds, prepare_parent_groups, split_by_part, reduce_wrapper_scale
from .specs import HOST_PREFAB_ID, MAX_DECORATIONS_PER_HOST, MAX_SCALE_AXIS, TARGET_GAME_VERSION, get_primitive_spec


def _measured_bounds(source, row):
    """Use evaluated Blender vertices where available, including off-centre native meshes."""
    if source.get("world") is not None:
        vertices = np.asarray(source["world"], dtype=float)
        if vertices.ndim != 2 or vertices.shape[1] != 3 or len(vertices) == 0 or not np.isfinite(vertices).all():
            raise ValueError(f"{row['name']} 没有可用的世界顶点")
        return m.blender_to_native_pos(vertices.min(axis=0)), m.blender_to_native_pos(vertices.max(axis=0))
    if source.get("native_bounds") is not None:
        return source["native_bounds"]
    try:
        spec = get_primitive_spec(row["template_id"], include_extra=True)
    except KeyError:
        return None
    if "bounds_min_blender" not in spec:
        return None
    lo = np.array(m.blender_to_native_pos(spec["bounds_min_blender"]))
    hi = np.array(m.blender_to_native_pos(spec["bounds_max_blender"]))
    rotation = m.native_rotation_matrix(row["rotation"])
    scale = m.vec3(row["scale"])
    center = m.vec3(row["position"]) + rotation @ ((lo + hi) * .5 * scale)
    extents = np.abs(rotation) @ ((hi - lo) * .5 * scale)
    return tuple(center - extents), tuple(center + extents)


def _piece(source, index):
    row = dict(source.get("row", source))
    row.update(source.get("extra", {}))
    ident = source.get("uid") or row.get("source_id")
    row.setdefault("name", str(ident or f"件 {index + 1}"))
    if type(row.get("template_id")) is not int or not 0 < row["template_id"] <= 0xffffffff:
        raise ValueError(f"{row['name']} 缺少有效的千星编号，请换成有编号的模型或用白模重搭")
    item = dict(
        name=row["name"], template_id=row["template_id"],
        position=tuple(map(float, m.vec3(row.get("position")))),
        rotation=tuple(map(float, m.vec3(row.get("rotation")))),
        scale=tuple(map(float, m.vec3(row.get("scale"), (1., 1., 1.)))),
        source_id=ident, source_ids=tuple(row.get("source_ids", source.get("source_ids", ()))),
        appearance=normalize_appearance(row.get("appearance"), fallback_color=row.get("color")),
        collision=strict_bool(row.get("collision", False), "碰撞"),
        climbable=strict_bool(row.get("climbable", row.get("penetrable", False)), "攀爬"),
        model_visible=strict_bool(row.get("model_visible", True), "模型可见"),
        enable_out_of_range_run=strict_bool(row.get("enable_out_of_range_run", False), "远处运行"),
        out_of_range_display_mode=row.get("out_of_range_display_mode", 0),
    )
    if min(item["scale"]) <= 0 or max(item["scale"]) > MAX_SCALE_AXIS:
        raise ValueError(f"{item['name']} 倍率应大于零且不超过 {MAX_SCALE_AXIS:g}，请先拆件")
    static = strict_bool(source.get("static", row.get("is_static", True)), "静态")
    group = str(source.get("group") or row.get("group") or "主体")
    part_id = source.get("part_id") or source.get("part") or row.get("part_id") or row.get("part")
    record = dict(item, _source=index, _group=group, _static=static,
                  part_id=part_id, collection=source.get("collection") or row.get("collection"))
    bounds = _measured_bounds(source, item)
    if bounds is not None:
        record["_native_bounds"] = bounds
    return record


def _as_model(item):
    return {k: v for k, v in item.items() if not k.startswith("_") and k not in ("part_id", "collection")}


def _group_plan(rows, request, mode, maximum):
    """Resolve named assignments before assigning numeric IDs or touching any source row."""
    plan = {}
    if request.get("parent_groups") is not None:
        config = copy.deepcopy(request["parent_groups"])
        if not isinstance(config, dict):
            raise ValueError("父级配置必须是对象")
        for label, spec in config.items():
            if isinstance(spec, dict) and "anchor" in spec:
                spec["anchor"] = m.blender_to_native_pos(_vector(spec["anchor"], f"{label} 锚点"))
        prepared = prepare_parent_groups(rows, [r["name"] for r in rows], config,
                                         hidden_scale=1., max_per_parent=maximum)
        for group in prepared:
            plan.setdefault(group.parent_group, ([], group.parent_position))[0].extend(group.objects)
    else:
        by = request.get("group_by", "group")
        if by not in ("group", "name", "part", "collection"):
            raise ValueError("分组依据须为 group、name、part 或 collection")
        for row in rows:
            key = {"name": row["name"], "part": row["part_id"], "collection": row["collection"],
                   "group": row["_group"]}[by] or row["_group"]
            if mode == "prefab":
                key = request.get("group_name", "主体")
            plan.setdefault(str(key), ([], None))[0].append(row)
    if mode == "prefab" and len(plan) != 1:
        raise ValueError("单元件只允许一组，多个部位请使用多组导出")
    return plan


def _anchor(rows, request, group, planned, bounds):
    positions = request.get("pivots", {})
    if group in positions:
        return m.blender_to_native_pos(positions[group])
    if "pivot" in request:
        return m.blender_to_native_pos(request["pivot"])
    if planned is not None:
        return tuple(planned)
    default = (.5, .5, 0.)
    anchor = request.get("anchors", {}).get(group, request.get("anchor", default))
    factor = m.blender_to_native_pos(_vector(anchor, f"{group} 锚点"))
    return tuple(float(bounds.minimum[i] + factor[i] * bounds.size[i]) for i in range(3))


def _host_scale(rows, request, group, kind, bounds):
    sizes = request.get("host_scales", {})
    if not isinstance(sizes, dict):
        raise ValueError("请按组名指定各宿主的倍率")
    if group in sizes:
        size = sizes[group]
    elif "host_scale" in request:
        size = request["host_scale"]
    elif kind == "BOUNDING_BOX":
        # Use one uniform extent. Per-axis zoom gives a rotated decoration shear.
        size = min(MAX_SCALE_AXIS, reduce_wrapper_scale((max(bounds.size),) * 3)[0])
    elif kind == "SHRINK_HIDE":
        required = max(max(row["scale"]) for row in rows) / MAX_SCALE_AXIS
        size = max(.01, math.nextafter(required, math.inf)) if required < 1. else 1.
    else:
        size = 1.
    if (isinstance(size, bool) or not isinstance(size, (int, float)) or
            not math.isfinite(size) or not 0 < size <= MAX_SCALE_AXIS):
        raise ValueError(f"{group} 宿主倍率须大于零且不超过 {MAX_SCALE_AXIS:g}")
    if kind == "SHRINK_HIDE" and size > 1.:
        raise ValueError(f"{group} 缩小空根的倍率不能超过 1")
    return (float(size),) * 3


def _root_member(items, group, kind, request, rng):
    roots = request.get("roots", {})
    target = roots.get(group, request.get("root_uid"))
    if kind == "RANDOM_GROUP_OBJECT":
        available = [row for row in items if max(row["scale"]) - min(row["scale"]) <= 1e-6]
        if not available:
            raise ValueError(f"{group} 内没有等比缩放的可用根，请改用空根")
        return rng.choice(available)
    if kind != "OBJECT":
        return None
    matches = [r for r in items if target is not None and r["source_id"] == target]
    if len(matches) != 1:
        raise ValueError(f"{group} 必须选择组内唯一的物体作为根")
    root = matches[0]
    if len(items) > 1 and max(root["scale"]) - min(root["scale"]) > 1e-6:
        raise ValueError(f"{root['name']} 作为宿主需要等比缩放，避免旋转子件被压斜，请换件或选空根")
    return root


def _child(row, root, guid):
    parent = {k: getattr(root, k) for k in ("position", "rotation", "scale")}
    local = m.decompose_to_parent_native(row, parent)
    for axis, value in zip("XYZ", local["scale"]):
        if not 0 < value <= MAX_SCALE_AXIS:
            raise ValueError(f"{row['name']} 在 {root.name} 下 {axis} 轴倍率为 {value:g}，请增大宿主或先拆件")
    assembled = m.compose_native_trs(parent, local)
    if (math.dist(row["position"], assembled["position"]) > 1e-6 or
            math.dist(row["scale"], assembled["scale"]) > 1e-6 or
            not m.rotations_equivalent(row["rotation"], assembled["rotation"], 1e-7)):
        raise ValueError(f"{row['name']} 挂接后无法还原原始世界变换")
    model = _as_model(row)
    model.update(local)
    return GiaDecoration(guid=guid, owner_id=root.guid, world_transform=assembled, **model)


def _empty_root(ident, label, kind, position, rotation, scale, properties, source_group):
    options = dict(properties)
    allowed = {"collision", "climbable", "model_visible", "appearance", "enable_out_of_range_run",
               "out_of_range_display_mode", "is_static", "source_id", "source_ids"}
    if unexpected := set(options) - allowed:
        raise ValueError(f"{label} 的空根不支持这些设置 {sorted(unexpected)}")
    options["appearance"] = normalize_appearance(options.get("appearance"))
    options.setdefault("source_id", "group:" + source_group)
    options.setdefault("model_visible", False)
    options.setdefault("is_static", True)
    return GiaEntity(ident, label, HOST_PREFAB_ID, kind=kind, position=position, rotation=rotation,
                     scale=scale, dynamic=not options["is_static"], **options)


def build_document(name, sources, request=None):
    """Create a GIA document from evaluated world pieces; commit ID mappings only after success.

    Blender source rows contain uid/group/row/extra/world/static. All row TRS coordinates
    are native. Only pivots, normalized anchors and evaluated world vertices are Blender XYZ.
    Also accepts native per-piece dictionaries in headless tools. One source row maps to
    one real model, whether it becomes a root or a decoration.
    """
    request = dict(request or {})
    mode = request.get("mode", "static_entities")
    if mode not in ("static_entities", "grouped_hosts", "prefab", "dynamic_auto_assemble"):
        raise ValueError("无法识别的导出模式")
    maximum = request.get("max_per_parent", MAX_DECORATIONS_PER_HOST)
    if type(maximum) is not int or not 1 <= maximum <= MAX_DECORATIONS_PER_HOST:
        raise ValueError("每组装饰数量须为 1 至 999")
    if not sources and not (request.get("lights") or request.get("environments")):
        raise ValueError("没有可导出的件")
    rows, errors = [], []
    for index, source in enumerate(sources):
        try:
            rows.append(_piece(source, index))
        except (TypeError, ValueError, KeyError) as exc:
            errors.append(f"第 {index + 1} 件 {exc}")
    if errors:
        raise ValueError("\n".join(errors))
    doc = GiaDocument(export_name=name, mode=mode, game_version=request.get("game_version", TARGET_GAME_VERSION),
                      asset_mode=request.get("asset_mode", "overlimit"),
                      lights=copy.deepcopy(request.get("lights", [])),
                      environments=copy.deepcopy(request.get("environments", [])))
    links = {}
    if mode == "static_entities" and not request.get("parent_groups") and not request.get("roots"):
        for row, ident in zip(rows, reserve_ids(len(rows))):
            obj = GiaEntity(ident, **_as_model(row), is_static=row["_static"], dynamic=not row["_static"])
            doc.entities.append(obj)
            links[row["_source"]] = (obj, None)
    else:
        definitions = _group_plan(rows, request, mode, maximum)
        if set(request.get("roots", {})) - set(definitions):
            raise ValueError("选择的根所属组不在当前导出范围")
        if "host_scales" in request:
            if not isinstance(request["host_scales"], dict):
                raise ValueError("请按组名指定各宿主的倍率")
            if set(request["host_scales"]) - set(definitions):
                raise ValueError("指定倍率的宿主不在当前导出范围")
        kind = str(request.get("root_kind", "EMPTY")).upper()
        if kind not in ("EMPTY", "SHRINK_HIDE", "BOUNDING_BOX", "OBJECT", "RANDOM_GROUP_OBJECT"):
            raise ValueError("根类型须为空根、缩小空根、外框空根或组内物体")
        rng = random.Random(request.get("random_seed", 0))
        make_prefab = mode in ("prefab", "dynamic_auto_assemble")
        root_type = "prefab" if make_prefab else "grouped_host"
        dynamic = mode == "dynamic_auto_assemble"
        shared_pivot = None
        shared_rotation = None
        used_labels = set()
        pending = []
        for group, (items, planned) in definitions.items():
            choice = "OBJECT" if group in request.get("roots", {}) else kind
            member = _root_member(items, group, choice, request, rng)
            bounds = geometry_bounds(items)
            if member is not None:
                position, rotation, scale = (member[k] for k in ("position", "rotation", "scale"))
                rest = [row for row in items if row is not member]
            else:
                position = _anchor(items, request, group, planned, bounds)
                rotation = m.blender_to_native_rot_deg(request.get("host_rotation", (0., 0., 0.)))
                scale = _host_scale(items, request, group, choice, bounds)
                rest = items
            if dynamic:
                if shared_pivot is None:
                    shared_pivot, shared_rotation = position, rotation
                if member and (math.dist(position, shared_pivot) > 1e-6 or
                               not m.rotations_equivalent(rotation, shared_rotation, 1e-7)):
                    raise ValueError("自动组装使用一个共同的轴，其他组请选择空根或同轴的根")
                position, rotation = shared_pivot, shared_rotation
            chunks = split_by_part(rest, maximum) or [()]
            if mode == "prefab" and len(chunks) != 1:
                raise ValueError(f"单元件最多 {maximum} 件装饰，超出 {len(rest) - maximum} 件，请选多组")
            for chunk_index, chunk in enumerate(chunks):
                label = group if len(chunks) == 1 else f"{group}_{chunk_index+1:03d}"
                if label in used_labels:
                    raise ValueError(f"拆分后宿主名重复 {label}")
                used_labels.add(label)
                pending.append((group, label, member if chunk_index == 0 else None,
                                position, rotation, scale, chunk))
        roots = reserve_ids(len(pending), kind="prefab" if make_prefab else "entity")
        ids = iter(reserve_ids(sum(len(x[-1]) for x in pending), kind="decoration"))
        for group, row in zip(roots, pending):
            source_group, label, member, position, rotation, scale, chunk = row
            if member is None:
                props = {**request.get("host_properties", {}),
                         **request.get("group_properties", {}).get(source_group, {})}
                ent = _empty_root(group, label, root_type, position, rotation, scale, props, source_group)
            else:
                ent = GiaEntity(group, **_as_model(member), kind=root_type, is_static=member["_static"],
                                dynamic=not member["_static"])
                links[member["_source"]] = (ent, None)
            if dynamic:
                ent.dynamic, ent.is_static, ent.enable_out_of_range_run = True, False, True
            for data in chunk:
                dec = _child(data, ent, next(ids))
                ent.decorations.append(dec)
                links[data["_source"]] = (dec, ent.guid)
            ent.dep_decoration_ids = [child.guid for child in ent.decorations]
            doc.entities.append(ent)
        if dynamic:
            doc.graph_guid = reserve_ids(1, kind="graph")[0]
    if set(links) != set(range(len(rows))):
        raise ValueError("存在未分配的源物体，已中止导出")
    _preflight(doc)
    for index, (item, owner) in links.items():
        sources[index].update(guid=item.guid, owner=owner)
    return doc

