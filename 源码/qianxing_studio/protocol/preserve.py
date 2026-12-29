"""Edit individual scalar fields in source GIA entries, preserving the rest.

The scalar, vector and required-slot operations are from CrazyWorld
058267536b99, scripts/offline_gia/preserving_export.py (GPL-3.0).
The patcher also supports optional slots, prefabs, fresh names, owner changes
and appearance fields through f14. New and old assets share the payload writer.
"""
from __future__ import annotations

import struct

from . import wire as w


def nested(fields, num):
    raw=w.first_bytes(fields,num)
    if raw is None: raise ValueError(f'Missing message field {num}')
    return w.parse_fields(raw)

def typed(fields, num, kind, payload):
    matches=[(i,w.parse_fields(f.value)) for i,f in enumerate(fields)
             if f.number==num and f.wire_type==2 and w.first_varint(w.parse_fields(f.value),1)==kind]
    if len(matches)!=1: raise ValueError(f'Missing or duplicate component {num}/{kind}')
    i,slot=matches[0]
    return i,slot,nested(slot,payload)

def scalar_float(fields, key, default):
    value=w.first_field(fields,key,5)
    return struct.unpack('<f',value.value)[0] if value else default

def update_int(fields,key,value,default=0):
    old=w.first_varint(fields,key)
    if (default if old is None else old)!=int(value):
        w.set_varint(fields,key,int(value));return True
    return False

def update_float(fields,key,value,default=0):
    val=struct.unpack('<f',struct.pack('<f',float(value)))[0]
    if scalar_float(fields,key,default) != val:
        w.set_fixed32(fields,key,val);return True
    return False

def update_vec(transform,num,values,original):
    vec=w.parse_fields(w.first_bytes(transform,num) or b'')
    default = 1 if num == 3 else 0
    changed=False
    for i,axis in enumerate('xyz',1):
        if values[axis] != original[axis]:
            changed |= update_float(vec,i,values[axis],default)
    if changed:w.set_bytes(transform,num,w.rebuild_message(vec))
    return changed

def update_slot(core,container,kind,payload,callback):
    idx,slot,value=typed(core,container,kind,payload)
    changed=callback(value)
    if changed:
        w.set_bytes(slot,payload,w.rebuild_message(value));core[idx]=core[idx].with_value(w.rebuild_message(slot))
    return changed


def state(item):
    """Snapshot authored fields. A caller can edit the public dataclass directly without setting dirty."""
    data = {k: getattr(item, k) for k in (
        "guid", "name", "template_id", "collision", "climbable", "model_visible",
        "out_of_range_display_mode", "enable_out_of_range_run", "appearance")}
    data.update({key: tuple(getattr(item, key)) for key in ("position", "rotation", "scale")})
    if hasattr(item, "decorations"):
        data.update(kind=item.kind, is_static=item.is_static, dynamic=item.dynamic,
                    follow=item.follow, graph_guid=item.graph_guid, shell_id=item.shell_id, variant=item.variant,
                    children=tuple(child.guid for child in item.decorations))
    else:
        data.update(owner_id=item.owner_id)
    return data


def _patch_appearance(slot, old, current, payload):
    recent = w.parse_fields(payload(current))
    previous = w.parse_fields(payload(old)) if old is not None else []
    changed_keys = set()
    for n in range(1, 15):
        if old is None or w.first_field(previous, n) != w.first_field(recent, n):
            changed_keys.add(n)
    # An imported file can use inactive defaults. On enabling/disabling a channel,
    # reconcile the complete channel but keep the other channels and unknown tags.
    for switch, keys in ((1, range(1, 7)), (7, range(7, 10)), (12, range(10, 15))):
        if switch in changed_keys:
            changed_keys.update(keys)
    for number in sorted(changed_keys):
        value = w.first_field(recent, number)
        if value is not None:
            w.set_or_replace(slot, value)
        else:
            w.remove_fields(slot, {number})


def _patch_dependencies(asset, ids):
    retained = {}
    remainder = []
    insert_at = None
    for f in asset:
        if f.number == 2 and f.wire_type == 2:
            data = w.parse_fields(f.value)
            if w.first_varint(data, 3) == 14:
                retained[w.first_varint(data, 4)] = f
                if insert_at is None:
                    insert_at = len(remainder)
                continue
        remainder.append(f)
    if insert_at is None:
        insert_at = next((i + 1 for i, f in enumerate(remainder) if f.number == 1), 0)
    entries = []
    for did in ids:
        field = retained.get(did)
        if field is None:
            field = w.bytes_field(2, w.rebuild_message([w.varint_field(2, 1), w.varint_field(3, 14),
                                                      w.varint_field(4, did)]))
        entries.append(field)
    remainder[insert_at:insert_at] = entries
    asset[:] = remainder


def _bit(fields, n, enabled):
    if enabled:
        w.set_varint(fields, n, 1)
    else:
        w.remove_fields(fields, {n})


def update_asset(item, appearance_payload, *, owner_id=None):
    original = item._original
    current = state(item)
    if "owner_id" in current:
        current["owner_id"] = owner_id
    if original and current == original:
        return item.raw_entry_bytes
    def changed(key):
        return key not in original or original[key] != current[key]

    asset = w.parse_fields(item.raw_entry_bytes)
    category = w.first_varint(asset, 5)
    wrapper_key, container = {3: (12, 6), 1: (11, 7), 28: (21, 5)}[category]
    wrapper = nested(asset, wrapper_key)
    core = nested(wrapper, 1)

    if changed("guid"):
        w.update_message(asset, 1, lambda fields: w.set_varint(fields, 4, item.guid))
        w.set_varint(core, 1, item.guid)
    if changed("name"):
        name = item.name.encode("utf-8")
        w.set_bytes(asset, 3, name)
        w.change_component(core, container - 1, 1, 11, lambda fields: w.set_bytes(fields, 1, name))
    if changed("template_id"):
        if category == 3:
            def reference(data):
                w.set_varint(data, 1, item.template_id)
                w.set_varint(data, 2, 1)
            w.update_message(core, 2, reference)
            w.set_varint(core, 8, item.template_id)
            w.set_varint(wrapper, 4, item.template_id)
        else:
            w.set_varint(core, 2, item.template_id)
    if category == 3:
        for key, field in (("shell_id", 2), ("variant", 3)):
            if changed(key):
                w.set_varint(wrapper, field, current[key])
    if category == 28:
        if changed("owner_id"):
            def link(fields):
                if owner_id is None:
                    w.remove_fields(fields, {502})
                else:
                    w.set_varint(fields, 502, owner_id)
            w.change_component(core, 4, 40, 50, link)
    else:
        if original and (changed("follow") or changed("graph_guid") or
                         category == 1 and (changed("dynamic") or changed("is_static"))):
            raise ValueError(f"{item.name} 的节点图或设备需要单独重建，保留原文件时不能静默替换")
        if original and changed("kind") and (item.kind == "prefab") != (category == 1):
            raise ValueError(f"{item.name} 不能直接切换文件类别，请先另存外观")
        if changed("is_static"):
            w.change_component(core, container - 1, 1, 11, lambda data: _bit(data, 2, item.is_static))
        if changed("children"):
            ids = current["children"]
            _patch_dependencies(asset, ids)
            def set_children(data):
                w.remove_fields(data, {501})
                if ids:
                    w.set_bytes(data, 501, w.encode_packed_varints(ids))
            w.change_component(core, container - 1, 40, 50, set_children)
    transforms = ("position", "rotation", "scale")
    if any(changed(key) for key in transforms):
        def transform(fields):
            edits = []
            for n, key in enumerate(transforms, 1):
                if changed(key):
                    edits.append(update_vec(fields, n, dict(zip("xyz", current[key])),
                                            dict(zip("xyz", original.get(key, (None,) * 3)))))
            return any(edits)
        if w.component(core, container, 1, 11) is None:
            w.change_component(core, container, 1, 11, transform)
        else:
            update_slot(core, container, 1, 11, transform)
    if changed("collision") or changed("climbable"):
        def collider(fields):
            for n, key in ((1, "collision"), (2, "climbable")):
                if changed(key) or w.component(core, container, 5, 15) is None:
                    _bit(fields, n, current[key])
        w.change_component(core, container, 5, 15, collider)
    if changed("model_visible"):
        def visible(fields):
            _bit(fields, 1, item.model_visible)
            w.set_varint(fields, 501, 1)
        w.change_component(core, container, 8, 18, visible)
    if changed("enable_out_of_range_run"):
        def run(fields):
            _bit(fields, 1, item.enable_out_of_range_run)
            _bit(fields, 501, not item.enable_out_of_range_run)
        w.change_component(core, container, 12, 22, run)
    if changed("out_of_range_display_mode"):
        def display(fields):
            if item.out_of_range_display_mode:
                w.set_varint(fields, 2, item.out_of_range_display_mode)
            else:
                w.remove_fields(fields, {2})
        w.change_component(core, container, 20, 30, display)
    if changed("appearance"):
        old = original.get("appearance") if w.component(core, container, 22, 32) is not None else None
        w.change_component(core, container, 22, 32,
                           lambda fields: _patch_appearance(fields, old, item.appearance, appearance_payload))

    w.set_bytes(wrapper, 1, w.rebuild_message(core))
    w.set_bytes(asset, wrapper_key, w.rebuild_message(wrapper))
    return w.rebuild_message(asset)

