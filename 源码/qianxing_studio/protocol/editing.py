"""Editable offline GIA hierarchy. All public object IDs are native GUIDs.

The move/reorder/split/rename/select/ungroup operations are Python ports of
Interverse miliastra-decoration-splitter 11f13de640d1 js/gia-splitter.js
(GPL-3.0), integrated with the common dataclasses, wire layer and math3d.
Selection indices are zero-based within the current decoration list. File
definitions stay distinct from placed entities. No game saves are accessed.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import copy
from dataclasses import replace
import math

from . import math3d as m, wire as w
from .gia_codec import (GiaDocument, GiaEntity, GiaDecoration, _pack, _preflight, _unpack,
                        _trs, export_gia_bytes, import_gia_bytes, reserve_ids)
from .specs import HOST_PREFAB_ID, MAX_DECORATIONS_PER_HOST, MAX_SCALE_AXIS


def _root(doc, guid):
    found = [e for e in doc.entities if e.guid == guid]
    if len(found) != 1:
        raise ValueError(f"宿主 {guid} 不存在或重复")
    return found[0]


def _pick(items, indices):
    selected = set(indices)
    if any(type(i) is not int or not 0 <= i < len(items) for i in selected):
        raise ValueError("选中的装饰物不在本组中")
    return [x for i, x in enumerate(items) if i in selected], [x for i, x in enumerate(items) if i not in selected]


def _attach(host, items):
    host.decorations = items
    host.dep_decoration_ids = [d.guid for d in items]
    if host.kind in ("static_entity", "grouped_host"):
        host.kind = "grouped_host" if items else "static_entity"


def _same(a, b, tolerance=1e-9):
    return (math.dist(a["position"], b["position"]) <= tolerance and
            math.dist(a["scale"], b["scale"]) <= tolerance and
            m.rotations_equivalent(a["rotation"], b["rotation"], tolerance))


def _move_plan(dec, src, dest):
    before, after = _trs(src) if src is not None else None, _trs(dest)
    old = _trs(dec)
    world = m.compose_native_trs(before, old)
    local = old if before is not None and _same(before, after) else m.decompose_to_parent_native(world, after)
    if dec._original and _same(dec._original, local):
        local = {k: dec._original[k] for k in ("position", "rotation", "scale")}
    if not _same(m.compose_native_trs(after, local), world, 1e-7):
        raise ValueError(f"{dec.name} 换父后的世界位置无法还原")
    if m.shear_risk(after, local):
        raise ValueError(f"{dec.name} 新宿主非等比缩放，旋转后会有剪切风险")
    for axis, value in zip("XYZ", local["scale"]):
        if not 0 < value <= MAX_SCALE_AXIS:
            raise ValueError(f"{dec.name} 在新宿主下 {axis} 轴倍率为 {value:g}，不能安全换父")
    return local, world


def _apply_moves(patches, host):
    for item, (local, world) in patches:
        item.owner_id = host.guid
        item.position, item.rotation, item.scale = local["position"], local["rotation"], local["scale"]
        item.world_transform = world
        item.has_shear_risk = False


def move_decorations_to_model(doc: GiaDocument, from_guid, indices, to_guid):
    """Move a selection once. Limit, shear and inverse checks run before any mutation."""
    src = _root(doc, from_guid)
    dst = _root(doc, to_guid)
    if src is dst:
        return None
    moving, rest = _pick(src.decorations, indices)
    if not moving:
        return None
    total = len(dst.decorations) + len(moving)
    if total > MAX_DECORATIONS_PER_HOST:
        raise ValueError(f"{dst.name} 将有 {total} 件，单组最多 {MAX_DECORATIONS_PER_HOST} 件")
    plans = [(d, _move_plan(d, src, dst)) for d in moving]
    _apply_moves(plans, dst)
    _attach(src, rest)
    _attach(dst, dst.decorations + moving)
    return dict(count=len(moving), target_name=dst.name, moved_ids=[d.guid for d in moving])


def move_decorations(doc: GiaDocument, host_guid, indices, target_index):
    """Reorder within one list. target_index is measured after taking the selected entries out."""
    host = _root(doc, host_guid)
    block, rest = _pick(host.decorations, indices)
    if not block:
        return None
    at = max(0, min(math.floor(target_index), len(rest)))
    order = rest[:at] + block + rest[at:]
    changed = any(a is not b for a, b in zip(host.decorations, order))
    if changed:
        _attach(host, order)
    return dict(start=at, count=len(block), changed=changed)


def preview_split_name(doc, host_guid):
    base = _root(doc, host_guid).name
    names = {e.name for e in doc.entities}
    index = 2
    while f"{base}_{index}" in names:
        index += 1
    return f"{base}_{index}"


def _strip_clone_links(raw):
    """Copies may not inherit the original graph binding or references to entities outside this clone."""
    af = w.parse_fields(raw)
    category = w.first_varint(af, 5)
    tag, c = (11, 7) if category == 1 else (12, 6)
    out = [f for f in af if f.number != 2 or f.wire_type != 2
           or w.first_varint(w.parse_fields(f.value), 3) == 14]
    wrapper = w.message(out, tag)
    core = w.message(wrapper, 1)
    if w.component(core, c, 3, 13) is not None:
        w.change_component(core, c, 3, 13, lambda fields: fields.clear())
    w.set_bytes(wrapper, 1, w.rebuild_message(core))
    w.set_bytes(out, tag, w.rebuild_message(wrapper))
    return w.rebuild_message(out)


def split_model(doc: GiaDocument, host_guid, indices, *, name=None):
    """Create a sibling host immediately after this one. Never duplicate a visible root mesh."""
    host = _root(doc, host_guid)
    if host.top_field != 1 or host.members:
        raise ValueError("请先解开实体组，再拆装饰物")
    moving, remaining = _pick(host.decorations, indices)
    if not moving:
        raise ValueError("请至少选择一个要拆出的装饰物")
    if len(moving) > MAX_DECORATIONS_PER_HOST:
        raise ValueError("新组超过单组装饰物上限")
    label = preview_split_name(doc, host_guid) if name is None else str(name).strip()
    if not label:
        raise ValueError("新组名不能为空")
    ident = reserve_ids(1, kind="entity", avoid={e.guid for e in doc.entities} | set(doc.definitions))[0]
    anchor = host._source_index if host._insert_after is None else host._insert_after
    if host.template_id == HOST_PREFAB_ID:
        original = dict(host._original)
        if original:
            original["graph_guid"] = None
            # Force a fresh dependency list even when splitting all children.
            original["children"] = ()
        clone = replace(host, guid=ident, name=label, graph_guid=None, _source_index=None, _insert_after=anchor,
                        raw_entry_bytes=_strip_clone_links(host.raw_entry_bytes) if host.raw_entry_bytes else None,
                        _original=original, source_id=f"group:{ident}", source_ids=(), members=[])
    else:
        uniform = host.scale if max(host.scale) - min(host.scale) <= 1e-6 else (1., 1., 1.)
        clone = GiaEntity(ident, label, HOST_PREFAB_ID, kind="prefab" if host.kind == "prefab" else "grouped_host",
                          position=host.position, rotation=host.rotation, scale=uniform, model_visible=False,
                          collision=False, is_static=host.is_static, dynamic=host.dynamic, _insert_after=anchor,
                          out_of_range_display_mode=host.out_of_range_display_mode,
                          enable_out_of_range_run=host.enable_out_of_range_run, source_id=f"group:{ident}")
    plans = [(d, _move_plan(d, host, clone)) for d in moving]
    _apply_moves(plans, clone)
    _attach(host, remaining)
    _attach(clone, moving)
    doc.entities.insert(doc.entities.index(host) + 1, clone)
    return ident


def edit_host_transform(doc, host_guid, *, position=None, rotation=None, scale=None):
    """Move an empty hinge without displacing its children. Native position and rotation in degrees."""
    host = _root(doc, host_guid)
    if host.template_id != HOST_PREFAB_ID:
        raise ValueError("可见根的支点不能脱离模型，请先换成空根")
    changes = {k: tuple(map(float, m.vec3(v))) for k, v in (
        ("position", position), ("rotation", rotation), ("scale", scale)) if v is not None}
    destination = replace(host, **changes)
    if (max(destination.scale) - min(destination.scale) > 1e-6 or
            not 0 < min(destination.scale) <= max(destination.scale) <= MAX_SCALE_AXIS):
        raise ValueError("新空根需要 0 到 50 范围内的等比正缩放")
    patches = [(d, _move_plan(d, host, destination)) for d in host.decorations]
    for key, value in changes.items():
        setattr(host, key, value)
    _apply_moves(patches, host)
    return [d.guid for d, _ in patches]


def adopt_orphans(doc, indices, to_guid):
    """Resolve an explicit list of loose entries. Their recorded transforms are treated as world-space."""
    host = _root(doc, to_guid)
    moving, remaining = _pick(doc.loose_decorations, indices)
    if len(host.decorations) + len(moving) > MAX_DECORATIONS_PER_HOST:
        raise ValueError("挂接后将超过 999 件")
    plans = [(d, _move_plan(d, None, host)) for d in moving]
    _apply_moves(plans, host)
    doc.loose_decorations = remaining
    _attach(host, host.decorations + moving)
    return [d.guid for d in moving]


def rename_model(doc, guid, name):
    host = _root(doc, guid)
    label = str(name or "").strip()
    if not label or host.name == label:
        return False
    host.name = label
    return True


def rename_decorations(doc, host_guid, indices, name):
    host = _root(doc, host_guid)
    moving, _ = _pick(host.decorations, indices)
    label = str(name or "").strip()
    if not label or not moving:
        return None
    changes = [(item.guid, item.name) for item in moving if item.name != label]
    if not changes:
        return None
    for item in moving:
        item.name = label
    return dict(name=label, changes=changes)


def restore_decoration_names(doc, operation, *, redo=False):
    by_id = {item.guid: item for item in doc.all_decorations()}
    if any(ident not in by_id for ident, _ in operation["changes"]):
        raise ValueError("部分改名的装饰物已不存在")
    for ident, label in operation["changes"]:
        by_id[ident].name = operation["name"] if redo else label


def _trim_group(raw, *, gone_entities, gone_prefabs, twin):
    asset = w.parse_fields(raw)
    retained = []
    for field in asset:
        if field.number == 2 and field.wire_type == 2:
            ref = w.parse_fields(field.value)
            kind, ident = w.first_varint(ref, 3), w.first_varint(ref, 4)
            if w.first_varint(ref, 2) == 1 and ((kind == 1 and ident in gone_prefabs) or
                                                (kind == 2 and ident in gone_entities)):
                continue
        retained.append(field)
    def trim(rows):
        rows[:] = [item for item in rows if item.number != 1 or item.wire_type != 2 or
                   w.first_varint(w.parse_fields(item.value), 1 if twin else 7) not in (
                       gone_prefabs if twin else gone_entities)]
    def revise(body):
        w.change_component(body, 6 if twin else 5, 61, 65, trim)
    w.update_message(retained, 11 if twin else 12, lambda wrap: w.update_message(wrap, 1, revise))
    return w.rebuild_message(retained)


def _promote_member(raw):
    asset = w.parse_fields(raw)
    def revise(core):
        if w.component(core, 5, 62, 66) is not None:
            w.change_component(core, 5, 62, 66, lambda fields: fields.clear())
    w.update_message(asset, 12, lambda wrap: w.update_message(wrap, 1, revise))
    return w.rebuild_message(asset)


def _carry_sources(old, new):
    metadata = {(isinstance(obj, GiaEntity), obj.guid): (obj.source_id, obj.source_ids)
                for obj in old.entities + old.all_decorations()}
    for obj in new.entities + new.all_decorations():
        key = isinstance(obj, GiaEntity), obj.guid
        if key in metadata:
            obj.source_id, obj.source_ids = metadata[key]


def ungroup(doc, group_guid, member_guids=None):
    """Promote chosen class-3 members in list order, retaining their world snapshots and attachments."""
    checked = import_gia_bytes(export_gia_bytes(doc), name=doc.export_name)
    group = _root(checked, group_guid)
    if group.top_field != 1 or not group.members:
        raise ValueError("请选择一个顶层实体组")
    wanted = set(member_guids) if member_guids is not None else {m["guid"] for m in group.members}
    picked = [m for m in group.members if m["guid"] in wanted]
    if not picked or len(picked) != len(wanted):
        raise ValueError("请至少选择一个属于此组的实体")
    kept = [m for m in group.members if m["guid"] not in wanted]
    if not kept and (group.decorations or group.graph_guid):
        raise ValueError("实体组本身带有装饰物或节点图，请先移动这些引用再解组")
    gone_prefabs = {m["prefab_id"] for m in picked} - {m["prefab_id"] for m in kept}
    twin = checked.definitions.get(group.guid)
    twin_index = twin["_source_index"] if twin else None
    members = [_root(checked, m["guid"]) for m in picked]
    member_indices = {ent._source_index for ent in members}
    result = []
    for i, field in enumerate(checked._source_fields):
        if i in (group._source_index, twin_index):
            if kept:
                result.append(field.with_value(_trim_group(field.value, gone_entities=wanted,
                                                            gone_prefabs=gone_prefabs, twin=i == twin_index)))
            if i == group._source_index:
                result.extend(w.bytes_field(1, _promote_member(ent.raw_entry_bytes)) for ent in members)
        elif i not in member_indices:
            result.append(field)
    replacement = import_gia_bytes(_pack(result), name=doc.export_name)
    _carry_sources(doc, replacement)
    doc.__dict__.update(replacement.__dict__)
    return dict(new_ids=[ent.guid for ent in members], count=len(members), removed_group=not kept)

