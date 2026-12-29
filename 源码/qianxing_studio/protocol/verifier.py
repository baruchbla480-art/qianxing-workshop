"""Independent dual-path GIA binary verifier (Python + Node.js).

Deliberately does NOT import `wire.py` or `gia_codec.py` so encoder and verifier share zero parsing code.
Enforces Hard Nail #3:
  1. Verifies final composed WORLD coordinates (blocks 8m host offset & 10x parent scale drift false greens).
  2. Verifies decoded color RGB / color_strength / blend_mode / fill_material / f10-f14 metallic & smoothness
     and optional sampled pixel color accuracy (blocks UV clamp color-bleed false greens).
  3. Always tags in-game status as L4=False ("离线已验，游戏未验") unless explicit in-game evidence is attached.

License: GPL-3.0-or-later.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import struct
import subprocess
from pathlib import Path
from typing import Any

from .math3d import compose_native_trs


def discover_node_exe() -> Path | None:
    """Use the project launcher override or the user's existing PATH, never install Node."""
    configured = os.environ.get("QIANXING_NODE", "").strip()
    resolved = configured or shutil.which("node")
    return Path(resolved).resolve() if resolved and Path(resolved).is_file() else None

CROSSCHECK_MJS = Path(__file__).resolve().parent / "crosscheck.mjs"


# ---------- Independent Python protobuf wire parser (zero shared code with wire.py) ----------


def _dec_varint(buf: bytes, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(buf)
    for i in range(10):
        if pos >= n:
            raise ValueError(f"Truncated varint at {pos}")
        b = buf[pos]
        pos += 1
        if i == 9 and b > 1:
            raise ValueError(f"Varint overflow at {pos - 1}")
        val |= (b & 0x7F) << shift
        if b < 0x80:
            return val, pos
        shift += 7
    raise ValueError("Invalid varint")


def _parse_raw(buf: bytes) -> list[tuple[int, int, Any]]:
    out: list[tuple[int, int, Any]] = []
    pos = 0
    n = len(buf)
    while pos < n:
        key, pos = _dec_varint(buf, pos)
        num, wt = key >> 3, key & 7
        if not (0 < num < (1 << 29)):
            raise ValueError(f"Invalid field number {num}")
        if wt == 0:
            v, pos = _dec_varint(buf, pos)
        elif wt == 2:
            sz, pos = _dec_varint(buf, pos)
            if pos + sz > n:
                raise ValueError(f"Truncated field {num}")
            v = buf[pos : pos + sz]
            pos += sz
        elif wt in (1, 5):
            sz = 8 if wt == 1 else 4
            if pos + sz > n:
                raise ValueError(f"Truncated fixed field {num}")
            v = buf[pos : pos + sz]
            pos += sz
        else:
            raise ValueError(f"Unsupported wire type {wt}")
        out.append((num, wt, v))
    return out


def _first(fs: list[tuple[int, int, Any]], num: int, wt: int, default: Any = None) -> Any:
    matches = [v for n, w, v in fs if n == num and w == wt]
    if len(matches) > 1:
        raise ValueError(f"GIA 标量字段 {num} 重复")
    return matches[0] if matches else default


def _all(fs: list[tuple[int, int, Any]], num: int, wt: int) -> list[Any]:
    return [v for n, w, v in fs if n == num and w == wt]


def _pvec3(raw: bytes | None, default: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> dict[str, float]:
    if not raw:
        return {"x": default[0], "y": default[1], "z": default[2]}
    fs = _parse_raw(raw)
    res: dict[str, float] = {}
    for idx, (ax, d) in enumerate(zip("xyz", default), 1):
        b = _first(fs, idx, 5)
        res[ax] = float(struct.unpack("<f", b)[0]) if b else float(d)
    return res


def _pcomp(core: list[tuple[int, int, Any]], cnum: int, kind: int, pnum: int) -> list[tuple[int, int, Any]] | None:
    matches = []
    for raw in _all(core, cnum, 2):
        cf = _parse_raw(raw)
        if _first(cf, 1, 0) == kind:
            p = _first(cf, pnum, 2)
            matches.append(_parse_raw(p) if p is not None else [])
    if len(matches) > 1:
        raise ValueError(f"GIA 组件 {cnum}/{kind} 重复")
    return matches[0] if matches else None


def _ptrs(tf: list[tuple[int, int, Any]] | None) -> dict[str, dict[str, float]] | None:
    if tf is None:
        return None
    return {
        "position": _pvec3(_first(tf, 1, 2), (0.0, 0.0, 0.0)),
        "rotation": _pvec3(_first(tf, 2, 2), (0.0, 0.0, 0.0)),
        "scale": _pvec3(_first(tf, 3, 2), (1.0, 1.0, 1.0)),
    }


def _papp(af: list[tuple[int, int, Any]] | None) -> dict[str, Any] | None:
    if af is None:
        return None
    f4 = _first(af, 4, 5)
    f10 = _first(af, 10, 5)
    f11 = _first(af, 11, 5)
    return {
        "custom_color_enabled": bool(_first(af, 1, 0, 0)),
        "override_decor_color": bool(_first(af, 2, 0, 0)),
        "color_argb": _first(af, 3, 0),
        "color_strength": float(struct.unpack("<f", f4)[0]) if f4 else 100.0,
        "color_rgb": _first(af, 5, 0),
        "blend_mode": _first(af, 6, 0),
        "custom_material_enabled": bool(_first(af, 7, 0, 0)),
        "override_decor_material": bool(_first(af, 8, 0, 0)),
        "fill_material": _first(af, 9, 0),
        "metallic": float(struct.unpack("<f", f10)[0]) if f10 else 0.0,
        "smoothness": float(struct.unpack("<f", f11)[0]) if f11 else 0.0,
        "custom_finish_enabled": bool(_first(af, 12, 0, 0)),
        "override_decor_finish": bool(_first(af, 13, 0, 0)),
        "finish_mode": _first(af, 14, 0),
    }


def _pcol(cf: list[tuple[int, int, Any]] | None) -> dict[str, bool]:
    if cf is None:
        return {"collision": False, "climbable": False}
    return {
        "collision": bool(_first(cf, 1, 0, 0)),
        "climbable": bool(_first(cf, 2, 0, 0)),
    }


def _sub(fields, n):
    return _parse_raw(_first(fields, n, 2, b""))


def _int(fields, n, default=0):
    return _first(fields, n, 0, default)


def _float(fields, n, default=0.0):
    value = _first(fields, n, 5)
    result = struct.unpack("<f", value)[0] if value is not None else default
    if not math.isfinite(result):
        raise ValueError(f"字段 {n} 包含非有限数值")
    return result


def _text(fields, n):
    return _first(fields, n, 2, b"").decode("utf-8", errors="strict")


def _packed(fields, n):
    result = []
    for number, wt, raw in fields:
        if number != n:
            continue
        if wt == 0:
            result.append(raw)
        elif wt == 2:
            pos = 0
            while pos < len(raw):
                value, pos = _dec_varint(raw, pos)
                result.append(value)
        else:
            raise ValueError("子件编号列表类型不符")
    return result


def _inspect_configuration(af, record):
    cat = record["category"]
    core = _sub(_sub(af, 15), 1)
    name = _pcomp(core, 4, 1, 11) or []
    if (_int(core, 1) != record["id"] or _int(core, 2) != (27 if cat == 48 else 26)
            or _text(name, 1) != record["name"]):
        raise ValueError(f"{record['name']} 灯或环境的内部编号、类型或名称不一致")
    comp = _pcomp(core, 4, 69 if cat == 48 else 70, 74 if cat == 48 else 75)
    if comp is None:
        raise ValueError("灯或环境缺少设置")
    body = _sub(comp, 1)
    cfg = _sub(body, 1)
    if cat == 48:
        spot = _int(cfg, 1) == 1
        params = _sub(cfg, 52 if spot else 51)
        if not params or _first(cfg, 51 if spot else 52, 2) is not None:
            raise ValueError("灯类型和参数块不一致")
        record.update(
            kind="spot" if spot else "point",
            position=_pvec3(_first(cfg, 3, 2)), rotation=_pvec3(_first(cfg, 4, 2)),
            radius=_float(params, 2), draw_distance=_float(cfg, 2),
            angle=_float(params, 3) if spot else None,
            intensity=_float(params, 4 if spot else 3),
            color=_int(params, 5 if spot else 4, 0xFFFFFFFF) & 0xFFFFFF,
            enabled=bool(_int(body, 2, 1)),
        )
    else:
        refs = [_parse_raw(x) for x in _all(_sub(body, 2), 1, 2)]
        record.update(
            hour=_int(cfg, 58, _int(cfg, 6)), follows_clock=bool(_int(cfg, 3)),
            stars=bool(_int(cfg, 13)), star_density=_float(cfg, 14, 100.), star_intensity=_float(cfg, 15, .5),
            milky_way=bool(_int(cfg, 16)), milky_intensity=_float(cfg, 17, .5),
            clouds=bool(_int(cfg, 19)), cloud_intensity=_float(cfg, 20, 1.),
            applies_at_start=bool(_int(_sub(body, 3), 1)),
            light_ids=[_int(ref, 2) for ref in refs],
            dependencies=[_int(_parse_raw(x), 4) for x in _all(af, 2, 2)],
            curve_fields=[n for n, wt, _ in cfg if 24 <= n <= 57 and wt == 2],
        )
        # In the GIA samples all 36 entries have field 1 = 1. The unique
        # light identifier lives in field 2. The outer dependencies repeat it.
        if len({_int(ref, 2) for ref in refs}) != len(refs) or any(not _int(ref, 2) for ref in refs):
            raise ValueError(f"{record['name']} 灯编号缺失或重复")


def _graph_details(af):
    data = _sub(_sub(_sub(af, 13), 1), 1)
    followers = []
    for raw in _all(data, 3, 2):
        node = _parse_raw(raw)
        if _int(_sub(node, 2), 5) == 252:
            for pin in _all(node, 4, 2):
                target = _int(_sub(_sub(_parse_raw(pin), 3), 101), 1, None)
                if target is not None:
                    followers.append(target)
    return {"followers": followers, "internal_id": _int(_sub(data, 1), 5, None)}


def _read_model_record(af, rec, meta, errors, definitions):
    from .appearance_fields import _check_model_display
    cat = rec["category"]
    wrap = _sub(af, {1: 11, 3: 12, 28: 21}[cat])
    core = _sub(wrap, 1)
    container = {1: 7, 3: 6, 28: 5}[cat]
    label = f"{rec['name']} ({rec['id']})"
    if rec["id"] != _int(core, 1) or not 0 < rec["id"] <= 0xFFFFFFFF:
        errors.append(f"{label} 资产与核心编号不一致")
    prop = _pcomp(core, container - 1, 1, 11)
    fallback = None
    if prop is not None and _text(prop, 1) and _text(prop, 1) != rec["name"]:
        errors.append(f"{label} 名称与内部引用不一致")
    slot = _pcomp(core, container - 1, 40, 50) or []
    if cat == 3:
        tref = _sub(core, 2)
        fallback = definitions.get(_int(tref, 1))
        template = _int(wrap, 4) or _int(core, 8) or (_int(fallback[0], 2) if fallback else _int(tref, 1))
        if _int(core, 8) and _int(wrap, 4) and _int(wrap, 4) != _int(core, 8):
            errors.append(f"{label} 模板编号引用不一致")
        rec.update(template_reference=_int(tref, 1, None), shell_id=_int(wrap, 2, 1402), variant=_int(wrap, 3))
    else:
        template = _int(core, 2)
    if not rec["name"]:
        rec["name"] = _text(prop or [], 1) or (fallback[1] if fallback else "")
    if not 0 < template <= 0xFFFFFFFF:
        errors.append(f"{label} 缺少有效模板编号")
    if cat == 28:
        rec.update(owner_id=_int(slot, 502, None))
    else:
        deps = [_parse_raw(x) for x in _all(af, 2, 2)]
        children = _packed(slot, 501)
        dec_deps = [_int(x, 4) for x in deps if _int(x, 3) == 14]
        graph_deps = [_int(x, 4) for x in deps if _int(x, 2) == 5]
        binding = _pcomp(core, container, 3, 13) or []
        graph_guid = _int(_sub(_sub(binding, 1), 1), 2, None)
        group = _pcomp(core, container - 1, 61, 65) or []
        rec["member_ids"] = [_int(_parse_raw(x), 7) for x in _all(group, 1, 2) if _int(_parse_raw(x), 7)]
        rec["group_owner_id"] = _int(_pcomp(core, container - 1, 62, 66) or [], 1, None)
        rec.update(
            kind="prefab" if cat == 1 else ("grouped_host" if children or dec_deps else "static_entity"),
            dep_decoration_ids=dec_deps, child_ids=children, is_static=bool(_int(prop or [], 2)),
            graph_guid=graph_guid, graph_dependencies=graph_deps,
            follow=cat == 1 and _pcomp(core, 8, 9, 19) is not None,
        )
    def property_slot(kind, field):
        value = _pcomp(core, container, kind, field)
        if value is None and fallback:
            value = _pcomp(fallback[0], 7, kind, field)
        return value
    tf = _ptrs(_pcomp(core, container, 1, 11))
    app_fields = property_slot(22, 32)
    app = _papp(app_fields or [])
    if app_fields is not None:
        # Canonical disabled sentinel in the editor samples. Flag it separately so a
        # fresh export cannot pass with stale f3–f6. Reject all other residues.
        sentinel = (not app["custom_color_enabled"] and
                    [(n, v) for n, wt, v in app_fields if 1 <= n <= 6] ==
                    [(3, 0xFFFFFFFF), (4, struct.pack("<f", 100.)), (5, 0xFFFFFF), (6, 6700)])
        rec["legacy_default_color"] = sentinel
        try:
            _check_model_display([entry for entry in app_fields if not sentinel or entry[0] > 6])
        except ValueError as exc:
            errors.append(f"{label} {exc}")
        if sentinel:
            app.update(color_argb=None, color_rgb=None, blend_mode=None)
    coll = property_slot(5, 15)
    vis = property_slot(8, 18)
    run = property_slot(12, 22) or []
    display = property_slot(20, 30) or []
    rec.update(
        template_id=template, transform=tf, appearance=app, collision=_pcol(coll),
        model_visible=vis is None or bool(_int(vis, 1)), enable_out_of_range_run=bool(_int(run, 1)),
        out_of_range_display_mode=_int(display, 2), meta_type=_int(meta, 3, None),
    )
    if tf is None:
        errors.append(f"{label} 缺少变换")
    elif not all(math.isfinite(axis) for vec in tf.values() for axis in vec.values()):
        errors.append(f"{label} 变换含非有限数值")
    if any(_int(fields or [], key) not in (0, 1) for fields, key in ((coll, 1), (coll, 2), (vis, 1), (run, 1))):
        errors.append(f"{label} 碰撞、可见性或远处运行的开关无效")
    if rec["out_of_range_display_mode"] not in (0, 1, 2):
        errors.append(f"{label} 远处显示模式无效")


def _check_links(primaries, decorations, graphs, lights, environments, errors):
    from collections import Counter, defaultdict
    primary_map = {r["id"]: r for r in primaries}
    for name, group in (("根", primaries), ("装饰", decorations), ("灯", lights), ("环境", environments), ("节点图", graphs)):
        if len(group) != len({item["id"] for item in group}):
            errors.append(f"{name}编号重复")
    graph_ids = {g["id"] for g in graphs}
    light_ids = {l["id"] for l in lights}
    by_owner = defaultdict(list)
    claimed = defaultdict(list)
    group_claims = {}
    for item in primaries:
        for member in item["member_ids"]:
            if member in group_claims or member not in primary_map or primary_map[member]["top_field"] != 2:
                errors.append(f"实体组 {item['id']} 有缺失或重复的成员 {member}")
                continue
            if primary_map[member]["group_owner_id"] not in (None, item["id"]):
                errors.append(f"实体组 {item['id']} 的成员 {member} 归属不符")
            group_claims[member] = item["id"]
        for child in item["child_ids"] or item["dep_decoration_ids"]:
            claimed[child].append(item["id"])
    for item in primaries:
        if item["top_field"] == 2 and item["id"] not in group_claims:
            errors.append(f"组成员 {item['id']} 缺少所属实体组")
    for child in decorations:
        refs = claimed.get(child["id"], [])
        if child["owner_id"] is None and len(refs) == 1:
            child["owner_id"] = refs[0]
        if child["owner_id"] not in primary_map:
            errors.append(f"装饰 {child['id']} 找不到宿主 {child['owner_id']}")
        by_owner[child["owner_id"]].append(child["id"])
        par = primary_map.get(child["owner_id"])
        child["world_transform"] = (compose_native_trs(par["transform"] if par else None, child["transform"])
                                    if child["transform"] else None)
    for ent in primaries:
        ident = ent["id"]
        linked, listed, deps = by_owner[ident], ent["child_ids"], ent["dep_decoration_ids"]
        if len(linked) > 999:
            errors.append(f"{ident} 装饰超过 999 件")
        if (listed and Counter(linked) != Counter(listed)) or (deps and Counter(linked) != Counter(deps)):
            errors.append(f"{ident} 装饰归属、依赖或子件编号列表不一致")
        if ent["graph_guid"] is not None and (ent["graph_guid"] not in graph_ids or
                                              ent["graph_guid"] not in ent["graph_dependencies"]):
            errors.append(f"{ident} 绑定的节点图引用断开")
        if set(ent["graph_dependencies"]) - graph_ids:
            errors.append(f"{ident} 引用了缺少的节点图")
    for sky in environments:
        links = sky["light_ids"]
        if len(set(links)) != len(links) or set(links) - light_ids or Counter(sky["dependencies"]) != Counter(links):
            errors.append(f"{sky['name']} 灯光归属或外层引用不一致")


def decode_gia_independent_python(gia_path: str | Path | bytes) -> dict[str, Any]:
    blob = bytes(gia_path) if isinstance(gia_path, (bytes, bytearray)) else Path(gia_path).read_bytes()
    if len(blob) < 24:
        raise ValueError(f"GIA 文件过短，只有 {len(blob)} 字节")
    total_m4, schema_ver, head_magic, file_type, payload_len = struct.unpack(">5I", blob[:20])
    if (total_m4, schema_ver, head_magic, file_type, payload_len, blob[-4:]) != (
            len(blob) - 4, 1, 0x326, 3, len(blob) - 24, bytes.fromhex("00000679")):
        raise ValueError("GIA 文件头尾或长度与实际内容不符")
    root = _parse_raw(blob[20:-4])
    primaries, decorations, lights, environments, node_graphs, other = [], [], [], [], [], []
    errors = []
    definitions = {}
    template_children = set()
    for raw in _all(root, 2, 2):
        entry = _parse_raw(raw)
        if _int(entry, 5) == 1:
            key = _int(_sub(entry, 1), 4)
            body = _sub(_sub(entry, 11), 1)
            if key in definitions:
                errors.append(f"重复的预制体定义 {key}")
            definitions[key] = (body, _text(entry, 3))
            template_children.update(_packed(_pcomp(body, 6, 40, 50) or [], 501))
            for link in _all(entry, 2, 2):
                ref = _parse_raw(link)
                if _int(ref, 3) == 14:
                    template_children.add(_int(ref, 4))
    asset_types = {(1, 1): primaries, (1, 3): primaries, (2, 3): primaries, (2, 28): decorations,
                   (1, 48): lights, (1, 49): environments, (2, 9): node_graphs}
    for n, wt, raw in root:
        if n not in (1, 2):
            continue
        if wt != 2:
            raise ValueError("资产记录类型错误")
        af = _parse_raw(raw)
        meta = _sub(af, 1)
        cat = _int(af, 5)
        record = {"id": _int(meta, 4), "name": _text(af, 3), "category": cat,
                  "sha256": hashlib.sha256(raw).hexdigest()}
        group = asset_types.get((n, cat), other)
        if group is primaries or group is decorations:
            record["top_field"] = n
            _read_model_record(af, record, meta, errors, definitions)
        elif group is lights or group is environments:
            _inspect_configuration(af, record)
        elif group is node_graphs:
            record.update(_graph_details(af))
        group.append(record)
    if definitions:
        placed = {x["id"] for x in primaries}
        requested = {i for r in primaries for i in (r["child_ids"] or r["dep_decoration_ids"])}
        buried = [d for d in decorations if d["id"] not in requested and (d["id"] in template_children or
                   d["owner_id"] not in placed and d["owner_id"] in definitions)]
        missing = template_children - {d["id"] for d in decorations}
        if missing:
            errors.append(f"预制体定义缺少装饰物 {sorted(missing)}")
        other.extend(buried)
        hidden = {id(x) for x in buried}
        decorations[:] = [d for d in decorations if id(d) not in hidden]
    _check_links(primaries, decorations, node_graphs, lights, environments, errors)
    mode_fields = [(wt, value) for n, wt, value in root if n == 4]
    mode = "classic" if mode_fields == [(0, 1)] else "overlimit" if mode_fields in ([], [(0, 0)]) else "unknown"
    if not any((primaries, decorations, lights, environments, node_graphs, other)):
        errors.append("文件中没有资产")
    return {
        "ok": not errors, "errors": errors, "decoder": "independent-python",
        "file_size": len(blob), "sha256": hashlib.sha256(blob).hexdigest(),
        "header": {"schemaVer": schema_ver, "headMagic": head_magic, "fileType": file_type, "payloadLen": payload_len},
        "game_version": _text(root, 5), "asset_mode": mode, "raw_source_name": _text(root, 3),
        "primary_count": len(primaries), "decoration_count": len(decorations), "node_graph_count": len(node_graphs),
        "environment_count": len(environments), "light_count": len(lights),
        "primary_assets": primaries, "decorations": decorations, "node_graphs": node_graphs,
        "environments": environments, "lights": lights, "other_assets": other,
    }


def _crosscheck(py, node):
    from .math3d import native_rotation_matrix, vec3
    errors = []
    for key in ("sha256", "header", "game_version", "asset_mode", "raw_source_name", "file_size",
                "primary_count", "decoration_count", "node_graph_count", "environment_count", "light_count"):
        if py[key] != node.get(key):
            errors.append(f"Python 与 Node 的 {key} 不一致")
    for group in ("primary_assets", "decorations", "node_graphs", "lights", "environments", "other_assets"):
        if len(py[group]) != len(node.get(group, ())):
            errors.append(f"Python 与 Node 的 {group} 数量不符")
            continue
        for rec, other in zip(py[group], node[group]):
            for key in rec:
                if key == "world_transform":
                    if rec[key] is None:
                        continue
                    for k in ("position", "scale"):
                        if other.get("world_" + k) is None or math.dist(vec3(rec[key][k]), vec3(other["world_" + k])) > 1e-6:
                            errors.append(f"{rec['name']} 两路世界 {k} 不一致")
                    matrix = native_rotation_matrix(rec[key]["rotation"])
                    if ("world_rotation_matrix" not in other or
                            any(abs(a - b) > 1e-7 for line, row in zip(matrix, other["world_rotation_matrix"])
                                for a, b in zip(line, row))):
                        errors.append(f"{rec['name']} 两路世界旋转不一致")
                elif (key not in other or rec[key] != other[key]):
                    errors.append(f"{rec['name']} ({rec['id']}) 两路 {key} 不一致")
            if len(errors) > 40:
                return errors
    return errors


def verify_gia_dual(gia_path: str | Path | bytes, *, expected_items=None, expected_document=None,
                    require_node: bool | None = None, node_exe=None, include_decodes: bool = True) -> dict[str, Any]:
    """Read the exact byte stream twice. Missing expectations or Node are distinct from passing checks."""
    from .expected import compare_source
    blob = bytes(gia_path) if isinstance(gia_path, (bytes, bytearray)) else Path(gia_path).read_bytes()
    py = decode_gia_independent_python(blob)
    warnings = []
    errors = list(py["errors"])
    l1 = not errors
    l2, failures, notes, metrics = compare_source(py, expected_items=expected_items, expected_document=expected_document)
    errors.extend(failures)
    warnings.extend(notes)
    node = None
    l3 = False
    executable = Path(node_exe) if node_exe else discover_node_exe()
    if require_node is None:require_node=bool(executable)
    if executable and executable.is_file() and CROSSCHECK_MJS.is_file():
        try:
            proc = subprocess.run([str(executable), str(CROSSCHECK_MJS), "-"], input=blob, capture_output=True,
                                  timeout=60, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            if proc.returncode:
                errors.append("Node 回读失败 " + proc.stderr.decode("utf-8", "replace")[:600])
            else:
                node = json.loads(proc.stdout)
                diffs = _crosscheck(py, node)
                l3 = not diffs and bool(node.get("ok"))
                errors.extend(diffs)
        except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, TypeError) as exc:
            errors.append(f"Node 回读没有得到有效结果 {exc}")
    else:
        (errors if require_node else warnings).append("没查，未找到 Node 或独立回读脚本")
    checked = expected_document is not None or bool(expected_items)
    passed = checked and l1 and l2 and (l3 or (not require_node and executable is None)) and not errors
    status = ("Python 和 Node 离线已验，没在游戏里看过" if l3 else "仅 Python 离线已验，未执行 Node，没在游戏里看过") if passed else ("离线校验未通过" if errors else "没查，缺少标准答案或解码器")
    report = {
        "ok": passed, "status_label": status,
        "levels": {"L1_python_decode": l1, "L2_world_and_color_semantic": l2 if checked else None,
                   "L3_node_crosscheck": l3 if node is not None else None, "L4_in_game_verified": False},
        "delivery": {"file": passed, "in_import_folder": False, "editor_received": False, "seen_in_game": False},
        "metrics": {**{k: py[k] for k in ("primary_count", "decoration_count", "node_graph_count", "environment_count",
                                             "light_count", "file_size", "sha256")}, **metrics},
        "errors": errors, "warnings": warnings,
    }
    if include_decodes:
        report.update(python_decode=py, node_decode=node)
    return report

