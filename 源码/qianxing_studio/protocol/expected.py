"""Independent source expectations and comparisons for the dual wire decoders.

Derived from the source-name/part matching in miliastra_scene/verifier_gia.py and
miliastra_studio/protocol/verifier.py. Stable native IDs disambiguate repeated names.
No encoder or wire parser is imported here. GPL-3.0-or-later.
"""
from __future__ import annotations

import base64
import hashlib
from collections import Counter, defaultdict
from typing import Any
import math
import struct

from .math3d import compose_native_trs, rotations_equivalent, vec3


def _world(item, host=None):
    # Derive from the planned local TRS, not a readback cache left from a prior edit.
    def trs(x):
        return {k: getattr(x, k) for k in ("position", "rotation", "scale")}
    return compose_native_trs(trs(host) if host is not None else None, trs(item))


def _appearance(a):
    rec = a.to_dict()
    rec.pop("color", None)
    if not a.custom_color_enabled:
        rec.update(color_rgb=None, color_argb=None, blend_mode=None, color_strength=100.)
    if not a.custom_material_enabled:
        rec.update(fill_material=None)
    if not a.custom_finish_enabled:
        rec.update(finish_mode=None, metallic=0., smoothness=0.)
    return rec


def _description(item, host=None, *, dynamic=False, main=False, prefab=False):
    wt = _world(item, host)
    result = {
        "id": item.guid, "name": item.name, "template_id": item.template_id,
        "category": 28 if host else (1 if prefab or item.kind == "prefab" else 3),
        "owner_id": host.guid if host else None,
        "world_position": wt["position"], "world_rotation": wt["rotation"], "world_scale": wt["scale"],
        "position": item.position, "rotation": item.rotation, "scale": item.scale,
        "collision": item.collision, "climbable": item.climbable,
        "model_visible": getattr(item, "model_visible", True),
        "out_of_range_display_mode": getattr(item, "out_of_range_display_mode", 0),
        "enable_out_of_range_run": dynamic or getattr(item, "enable_out_of_range_run", False),
        "appearance": _appearance(item.appearance),
        "source_id": getattr(item, "source_id", None),
    }
    fresh = item.raw_entry_bytes is None
    if fresh:
        result["meta_type"] = {1: 1, 3: 2, 28: 14}[result["category"]]
        result["legacy_default_color"] = False
    elif item._original:
        unchanged = True
        for key, before in item._original.items():
            if key == "children":
                now = tuple(d.guid for d in item.decorations)
            elif key == "owner_id":
                now = host.guid if host else None
            elif key in ("position", "rotation", "scale"):
                now = tuple(getattr(item, key))
            else:
                now = getattr(item, key)
            if now != before:
                unchanged = False
                break
        if unchanged:
            result["sha256"] = hashlib.sha256(item.raw_entry_bytes).hexdigest()
    if result["category"] == 3:
        result["template_reference"] = (item.template_id if fresh or
                                        item._original.get("template_id") != item.template_id else item.template_reference)
        result.update(shell_id=item.shell_id, variant=item.variant)
    if host is None:
        result["top_field"] = item.top_field
        result["member_ids"] = [item["guid"] for item in item.members]
        result["is_static"] = not (dynamic or item.dynamic) if result["category"] == 1 else item.is_static
        ids = [d.guid for d in item.decorations]
        if fresh or tuple(ids) != item._original.get("children"):
            result.update(child_ids=ids, dep_decoration_ids=ids)
        elif item.dep_decoration_ids:
            result["dep_decoration_ids"] = item.dep_decoration_ids
        if not dynamic:
            result["graph_guid"] = item.graph_guid
            result["follow"] = item.follow
        if dynamic:
            result["follow"] = not main
            if main and not item.name.startswith("(Main) "):
                result["name"] = "(Main) " + item.name
    return result


def expected_from_document(doc) -> list[dict]:
    dynamic = doc.mode == "dynamic_auto_assemble" and not getattr(doc, "_source_fields", None)
    prefab = dynamic or (doc.mode == "prefab" and not getattr(doc, "_source_fields", None))
    out = []
    for i, root in enumerate(doc.entities):
        out.append(_description(root, dynamic=dynamic, main=(i == 0), prefab=prefab))
        out.extend(_description(child, root) for child in root.decorations)
    return out


def _normalized_record(item):
    trs = item["transform"] or {}
    wt = item.get("world_transform") or trs
    return {
        **item, **item["collision"], **trs, "owner_id": item.get("owner_id"),
        "world_position": wt.get("position"), "world_rotation": wt.get("rotation"),
        "world_scale": wt.get("scale"),
    }


def _round32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _dist(a, b):
    return math.dist(vec3(a), vec3(b))


def _validate_appearance(act, exp, label, errors, metrics):
    app = act.get("appearance") or {}
    if "expected_rgb" in exp and exp["expected_rgb"] is not None:
        target = int(exp["expected_rgb"])
        if not app.get("custom_color_enabled") or app.get("color_rgb") is None:
            errors.append(f"{label} 缺少自定义颜色 0x{target:06X}")
        else:
            delta = max(abs(((app["color_rgb"] >> s) & 255) - ((target >> s) & 255)) for s in (0, 8, 16))
            metrics["max_rgb_channel_err"] = max(metrics["max_rgb_channel_err"], delta)
            if delta:
                errors.append(f"{label} 颜色与源色不同，最大通道差 {delta}")
    for field in ("color_strength", "metallic", "smoothness", "blend_mode", "fill_material", "finish_mode"):
        key = "expected_" + field
        if key in exp and app.get(field) != _round32(exp[key]):
            errors.append(f"{label} {field} 与源稿不一致")
    if "appearance" in exp:
        wanted = exp["appearance"]
        for key, val in wanted.items():
            if key in ("color_strength", "metallic", "smoothness"):
                val = _round32(val)
            if app.get(key) != val:
                if key == "color_rgb" and app.get(key) is not None and val is not None:
                    delta = max(abs(((app[key] >> s) & 255) - ((val >> s) & 255)) for s in (0, 8, 16))
                    metrics["max_rgb_channel_err"] = max(metrics["max_rgb_channel_err"], delta)
                errors.append(f"{label} 外观 {key} 回读 {app.get(key)}，预期 {val}")


def compare_source(decoded, *, expected_document=None, expected_items=None):
    """Verify root and child transforms. Explicit caller-selected expected_items may omit empty hosts."""
    errors = []
    warnings = []
    metrics = dict(max_world_pos_err_m=0., max_world_scale_err=0., max_rgb_channel_err=0)
    if expected_document is not None and expected_items is not None:
        raise ValueError("请选择标准稿或逐件标准答案，不要同时指定")
    if expected_document is not None:
        expected_items = expected_from_document(expected_document)
    if not expected_items and expected_document is None:
        return False, [], ["没查世界变换和外观，缺少标准答案"], {}
    if expected_document is None and not any(set(x) - {"id", "source_id", "name"} for x in expected_items):
        return False, [], ["没查世界变换和外观，标准答案只有名称或编号"], {}
    roots = decoded["primary_assets"]
    children = decoded["decorations"]
    if expected_document is None and children and len(expected_items) != len(roots) + len(children):
        # Earlier callers supplied decoration-only expectations. Keep independent
        # placed entities in mixed files; never silently omit a visible root.
        roots = [x for x in roots if x["template_id"] != 10005018]
    actual = [_normalized_record(x) for x in roots + children]
    by_name, by_id = defaultdict(list), defaultdict(list)
    for idx, act in enumerate(actual):
        by_name[act["name"]].append(idx)
        by_id[act["id"]].append(idx)
    if len(actual) != len(expected_items):
        errors.append(f"件数不符，文件中 {len(actual)}，源稿中 {len(expected_items)}")
    matched = set()
    for i, exp in enumerate(expected_items):
        label = str(exp.get("source_id") or exp.get("name") or exp.get("id") or i)
        if "id" in exp:
            candidates = by_id.get(exp["id"], ())
            if "category" in exp:
                candidates = [j for j in candidates if actual[j]["category"] == exp["category"]]
        elif exp.get("name") is not None:
            candidates = by_name.get(exp["name"], ())
        else:
            candidates = [i] if i < len(actual) else []
        if len(candidates) != 1 or candidates[0] in matched:
            errors.append(f"{label} 缺件、来源不唯一或重复匹配")
            continue
        matched.add(candidates[0])
        act = actual[candidates[0]]
        for key in ("id", "name", "category", "template_id", "owner_id", "collision", "climbable",
                    "model_visible", "enable_out_of_range_run", "out_of_range_display_mode",
                    "is_static", "child_ids", "dep_decoration_ids", "follow", "graph_guid", "template_reference",
                    "meta_type", "shell_id", "variant", "legacy_default_color", "sha256", "top_field", "member_ids"):
            if key in exp and act.get(key) != exp[key]:
                errors.append(f"{label} {key} 回读值与源稿不符")
        for key in ("position", "rotation", "scale", "world_position", "world_rotation", "world_scale"):
            if key not in exp:
                continue
            if act.get(key) is None:
                errors.append(f"{label} 缺少 {key}")
                continue
            if key.endswith("rotation"):
                if not rotations_equivalent(act[key], exp[key], tol=2e-6):
                    errors.append(f"{label} {key} 朝向不符，回读 {act[key]}，预期 {exp[key]}")
            else:
                d = _dist(act[key], exp[key])
                if key.startswith("world"):
                    field = "max_world_pos_err_m" if key.endswith("position") else "max_world_scale_err"
                    metrics[field] = max(metrics[field], d)
                if d > 1e-4:
                    errors.append(f"{label} {key} 相差 {d:.8g}，回读 {act[key]}，预期 {exp[key]}")
        _validate_appearance(act, exp, label, errors, metrics)
    if expected_document is not None:
        _compare_other_assets(decoded, expected_document, errors)
    metrics["source_items_checked"] = len(matched)
    return not errors, errors, warnings, metrics


def _compare_other_assets(decoded, doc, errors):
    is_new_dynamic = doc.mode == "dynamic_auto_assemble" and not getattr(doc, "_source_fields", None)
    if len(doc.node_graphs) + int(is_new_dynamic) != len(decoded["node_graphs"]):
        errors.append("节点图数量不符")
    for group in ("lights", "environments", "node_graphs"):
        targets = getattr(doc, group, [])
        rows = decoded.get(group, [])
        if group != "node_graphs" and len(rows) != len(targets):
            errors.append(f"{group} 数量不符")
        lookup = {item["id"]: item for item in rows}
        for wanted in targets:
            ident = wanted["guid"]
            row = lookup.get(ident)
            if row is None:
                errors.append(f"{group} 缺失 {ident}")
                continue
            if wanted.get("raw_b64") and all(wanted.get(k) == v for k, v in wanted.get("_original", {}).items()):
                original = base64.b64decode(wanted["raw_b64"], validate=True)
                if hashlib.sha256(original).hexdigest() != row.get("sha256"):
                    errors.append(f"{group} {ident} 未改动的资产字节发生变化")
            for key, value in wanted.items():
                if key.startswith("_") or key in ("raw_b64", "guid", "source_id", "curve_fields", "raw_settings"):
                    continue
                if isinstance(value, float):
                    value = _round32(value)
                if key in ("position", "rotation"):
                    if row.get(key) is None or _dist(row[key], value) > 1e-4:
                        errors.append(f"{group} {ident} {key} 不一致")
                elif row.get(key) != value:
                    errors.append(f"{group} {ident} {key} 不一致")
    if is_new_dynamic:
        main, *others = doc.entities
        graphs = {g["id"]: g for g in decoded["node_graphs"]}
        root = next((e for e in decoded["primary_assets"] if e["id"] == main.guid), None)
        graph = graphs.get(root.get("graph_guid")) if root else None
        if (graph is None or graph.get("followers") != [e.guid for e in others] or
                graph.get("internal_id") != graph["id"] or
                ((doc.graph_guid or main.graph_guid) and graph["id"] != (doc.graph_guid or main.graph_guid))):
            errors.append("自动组装节点图绑定或生成元件引用与源稿不符")
    if doc.raw_source_name and decoded.get("raw_source_name") != doc.raw_source_name:
        errors.append("原文件内嵌名被改变")
    if decoded.get("game_version") != doc.game_version:
        errors.append("文件版本与源稿不符")
    if decoded.get("asset_mode") != getattr(doc, "asset_mode", "overlimit"):
        errors.append("经典或超限模式与源稿不符")

