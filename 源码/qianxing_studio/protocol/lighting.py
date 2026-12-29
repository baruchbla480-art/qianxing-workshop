"""GIA light (48) and sky (49) records. Pure in-memory operations.

Shape of the inner configuration, key interpolation, and tools for attaching
lights translated from miliastra-mcp 70470757d6fc src/scene-save.mjs, MIT.
The GIA shell, spot parameters, RGB and light-list references follow the two
read-only 盲听泳池 .gia fixtures. No save file or editor API is used.
Import-and-preserve is based on CrazyWorld 058267536b99 grouped_export.py.
Existing and new records use the same field editor. GPL-3.0-or-later.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import math
import struct
from pathlib import Path

from . import wire as w
from .appearance import parse_hex_rgb, strict_bool
from .math3d import vec3

LIGHT_FIRST_ID = 1182793729
ENVIRONMENT_FIRST_ID = 1186988033
_ZERO = (0., 0., 0.)


def _id(value):
    if type(value) is not int or not 0 < value <= 0xffffffff:
        raise ValueError("灯与天色编号必须是非零 32 位正整数")
    return value


def _name(value):
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError("灯与天色的名字不能为空或带空字符")
    return value


def _finite(value, label, *, lower=0., upper=None, positive=False):
    if (isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value)
            or value < lower or (positive and value == lower) or (upper is not None and value > upper)):
        raise ValueError(f"{label} 超出有效范围")
    return float(value)


def _vector(value):
    return tuple(float(x) for x in vec3(value))


def make_light(guid, name, position, *, kind="point", rotation=_ZERO, radius=10., intensity=3.,
               draw_distance=100., angle=60., color=0xffffff, enabled=True):
    """Position and Euler degrees use native axes. The spot angle is the full cone opening in degrees."""
    kind = str(kind).lower()
    if kind not in ("point", "spot"):
        raise ValueError("千星灯只支持点光和聚光")
    if kind == "spot":
        angle = _finite(angle, "聚光角度", upper=180., positive=True)
    return dict(guid=_id(guid), name=_name(name), category=48, kind=kind,
                position=_vector(position), rotation=_vector(rotation),
                radius=_finite(radius, "照射半径", positive=True), intensity=_finite(intensity, "亮度"),
                draw_distance=_finite(draw_distance, "绘制距离", positive=True),
                angle=angle if kind == "spot" else None,
                color=parse_hex_rgb(color), enabled=strict_bool(enabled, "灯光开关"))


def make_environment(guid, name, *, hour=10, light_ids=(), stars=False, star_density=100., star_intensity=.5,
                     milky_way=False, milky_intensity=.5, clouds=True, cloud_intensity=1.,
                     follows_clock=False, applies_at_start=True):
    if type(hour) is not int or not 0 <= hour < 24:
        raise ValueError("天色小时须为 0 到 23 的整数")
    refs = [_id(i) for i in light_ids]
    if len(set(refs)) != len(refs):
        raise ValueError("同一套天色不能重复挂同一盏灯")
    return dict(guid=_id(guid), name=_name(name), category=49, hour=hour, light_ids=refs,
                follows_clock=strict_bool(follows_clock, "跟随时钟"),
                applies_at_start=strict_bool(applies_at_start, "开场生效"),
                stars=strict_bool(stars, "星空"), star_density=_finite(star_density, "星空密度"),
                star_intensity=_finite(star_intensity, "星空亮度"),
                milky_way=strict_bool(milky_way, "银河"), milky_intensity=_finite(milky_intensity, "银河亮度"),
                clouds=strict_bool(clouds, "云层"), cloud_intensity=_finite(cloud_intensity, "云层亮度"))


def _number(fields, key, default=0.):
    v = w.unpack_fixed32(w.first_field(fields, key, 5))
    if v is None:
        return default
    if not math.isfinite(v):
        raise ValueError(f"灯光或天色的数值字段 {key} 无效")
    return v


def _xyz(fields, key):
    xyz = w.message(fields, key)
    return tuple(_number(xyz, axis) for axis in (1, 2, 3))


def _write_xyz(fields, key, value, old):
    axes = w.message(fields, key)
    for index, v in enumerate(value, 1):
        if old is None or v != old[index - 1]:
            if not v:
                w.remove_fields(axes, {index})
            else:
                w.set_fixed32(axes, index, v)
    w.set_bytes(fields, key, w.rebuild_message(axes))


def _ref(guid):
    return w.rebuild_message([w.varint_field(2, 1), w.varint_field(3, 3), w.varint_field(4, guid)])


def _float32(v):
    return struct.unpack("<f", struct.pack("<f", v))[0]


def curve_at(curve, minute):
    """Evaluate a cyclic sky key track with the editor's per-operation float32 rounding."""
    fields = w.parse_fields(curve)
    old = w.first_field(fields, 2)
    keys = []
    for point in fields:
        if point.wire_type != 2 or point.number != 3:
            continue
        key = w.parse_fields(point.value)
        val = w.first_field(key, 1)
        when = w.message(key, 2)
        time = 60 * w.first_varint(when, 1, 0) + w.first_varint(when, 2, 0)
        raw = 0 if not val else _number(key, 1) if val.wire_type == 5 else int(val.value)
        keys.append((time, raw, bool(val and val.wire_type == 0)))
    if not keys:
        return old
    keys.sort(key=lambda x: x[0])
    colour = any(k[2] for k in keys) or (old and old.wire_type == 0)
    before = next((k for k in reversed(keys) if k[0] <= minute), (keys[-1][0] - 1440, *keys[-1][1:]))
    after = next((k for k in keys if k[0] > minute), (keys[0][0] + 1440, *keys[0][1:]))
    t = 0. if after[0] == before[0] else (minute - before[0]) / (after[0] - before[0])
    if colour:
        mixed = 0
        for i in (3, 2, 1, 0):
            a = (int(before[1]) >> (i * 8)) & 255
            b = (int(after[1]) >> (i * 8)) & 255
            mixed = mixed * 256 + math.floor(a + (b - a) * t)
        return w.varint_field(2, mixed) if mixed else None
    r = _float32
    ts = r(t)
    step = r(r(ts * ts) * r(3 - r(2 * ts)))
    value = r(before[1] + r(r(after[1] - before[1]) * step))
    return w.fixed32_float_field(2, value) if value else None


def _curve_update(curve, hour, follows):
    fields = w.parse_fields(curve)
    if follows:
        w.set_varint(fields, 1, 1)
    else:
        current = curve_at(curve, hour * 60)
        w.remove_fields(fields, {1, 2})
        if current is not None:
            fields.insert(0, current)
    return w.rebuild_message(fields)


def _settings_values(cfg):
    curved = [f.number for f in cfg if f.wire_type == 2 and 24 <= f.number <= 57]
    return dict(hour=w.first_varint(cfg, 58, w.first_varint(cfg, 6, 0)),
                follows_clock=bool(w.first_varint(cfg, 3)),
                stars=bool(w.first_varint(cfg, 13)), star_density=_number(cfg, 14, 100.),
                star_intensity=_number(cfg, 15, .5), milky_way=bool(w.first_varint(cfg, 16)),
                milky_intensity=_number(cfg, 17, .5), clouds=bool(w.first_varint(cfg, 19)),
                cloud_intensity=_number(cfg, 20, 1.), curve_fields=curved)


def read_configuration(raw, index):
    af = w.parse_fields(raw)
    category = w.first_varint(af, 5)
    light = category == 48
    core = w.message(w.message(af, 15), 1)
    slot = w.component(core, 4, 69 if light else 70, 74 if light else 75)
    if slot is None:
        raise ValueError(f"无法识别第 {index} 项灯光环境记录，保留原字节")
    body = w.message(slot, 1)
    cfg = w.message(body, 1)
    rec = dict(guid=w.first_varint(w.message(af, 1), 4), name=w.first_bytes(af, 3, b"").decode("utf-8"),
               category=category)
    if light:
        spot = w.first_varint(cfg, 1) == 1
        params = w.message(cfg, 52 if spot else 51)
        rec.update(kind="spot" if spot else "point", position=_xyz(cfg, 3), rotation=_xyz(cfg, 4),
                   radius=_number(params, 2), draw_distance=_number(cfg, 2),
                   angle=_number(params, 3) if spot else None,
                   intensity=_number(params, 4 if spot else 3),
                   color=w.first_varint(params, 5 if spot else 4, 0xffffffff) & 0xffffff,
                   enabled=bool(w.first_varint(body, 2, 1)))
    else:
        rec.update(_settings_values(cfg))
        rec.update(applies_at_start=bool(w.first_varint(w.message(body, 3), 1)),
                   light_ids=[w.first_varint(w.parse_fields(item.value), 2)
                              for item in w.message(body, 2) if item.number == 1 and item.wire_type == 2])
    rec["_original"] = copy.deepcopy(rec)
    rec["_source_index"] = index
    rec["raw_b64"] = base64.b64encode(raw).decode("ascii")
    return rec


def _write_light(body, item, old):
    cfg = w.message(body, 1)
    changed_type = old.get("kind") != item["kind"]
    spot = item["kind"] == "spot"
    if changed_type:
        w.set_varint(cfg, 1, int(spot))
        w.remove_fields(cfg, {51 if spot else 52})
    if old.get("draw_distance") != item["draw_distance"]:
        w.set_fixed32(cfg, 2, item["draw_distance"])
    for n, k in ((3, "position"), (4, "rotation")):
        if old.get(k) != item[k]:
            _write_xyz(cfg, n, item[k], old.get(k))
    if not old:
        w.set_varint(cfg, 5, 1)
    param_key = 52 if spot else 51
    params = w.message(cfg, param_key)
    if changed_type or old.get("radius") != item["radius"]:
        w.set_fixed32(params, 2, item["radius"])
    if spot and (changed_type or old.get("angle") != item["angle"]):
        w.set_fixed32(params, 3, item["angle"])
    if changed_type or old.get("intensity") != item["intensity"]:
        w.set_fixed32(params, 4 if spot else 3, item["intensity"])
    if changed_type or old.get("color") != item["color"]:
        w.set_varint(params, 5 if spot else 4, item["color"] | 0xff000000)
    w.set_bytes(cfg, param_key, w.rebuild_message(params))
    w.set_bytes(body, 1, w.rebuild_message(cfg))
    if old.get("enabled") != item["enabled"]:
        w.set_varint(body, 2, int(item["enabled"]))


def _replace_light_refs(body, af, refs, previous):
    # Keep unrelated dependencies and preserve surviving links, including unknown metadata.
    values = w.message(body, 2)
    original = {w.first_varint(w.parse_fields(f.value), 2): f for f in values if f.number == 1 and f.wire_type == 2}
    links = [f for f in values if f.number != 1 or f.wire_type != 2]
    deps = {}
    for field in af[:]:
        if field.number != 2 or field.wire_type != 2:
            continue
        meta = w.parse_fields(field.value)
        ident = w.first_varint(meta, 4)
        if ident in previous and w.first_varint(meta, 3) == 3:
            af.remove(field)
            deps[ident] = field
    for ident in refs:
        data = w.rebuild_message([w.varint_field(1, 1), w.varint_field(2, ident)])
        links.append(original.get(ident, w.bytes_field(1, data)))
        af.append(deps.get(ident, w.bytes_field(2, _ref(ident))))
    w.set_bytes(body, 2, w.rebuild_message(links))


def _write_environment(body, af, item, old):
    cfg = w.message(body, 1)
    def changed(field):
        return old.get(field) != item[field]
    if not old:
        # A curve-free configuration uses the documented early fixed-sky scalar fields.
        cfg.extend([w.varint_field(2, 1), w.bytes_field(8, b""),
                    w.fixed32_float_field(9, 1.8), w.fixed32_float_field(10, .3)])
    if changed("hour") or changed("follows_clock"):
        curved = False
        for i, entry in enumerate(cfg):
            if 24 <= entry.number <= 57 and entry.wire_type == 2:
                curved = True
                cfg[i] = entry.with_value(_curve_update(entry.value, item["hour"], item["follows_clock"]))
        if not curved and not item["follows_clock"]:
            w.set_bytes(cfg, 8, b"")
        w.set_varint(cfg, 3, int(item["follows_clock"]))
        w.set_varint(cfg, 58 if curved else 6, item["hour"])
    for key, n in (("stars", 13), ("milky_way", 16), ("clouds", 19)):
        if changed(key):
            w.set_varint(cfg, n, int(item[key]))
    for key, n in (("star_density", 14), ("star_intensity", 15), ("milky_intensity", 17), ("cloud_intensity", 20)):
        if changed(key):
            w.set_fixed32(cfg, n, item[key])
    if changed("applies_at_start"):
        if item["applies_at_start"] and not any(f.number == 1 for f in cfg):
            slots = [w.bytes_field(1, w.rebuild_message([w.varint_field(2, n)]) if n else b"") for n in range(8)]
            cfg[:0] = slots
        elif not item["applies_at_start"]:
            w.remove_fields(cfg, {1})
        start = w.message(body, 3)
        w.set_varint(start, 1, int(item["applies_at_start"]))
        w.set_bytes(body, 3, w.rebuild_message(start))
    if not old:
        cfg.sort(key=lambda x: x.number)
        w.set_varint(body, 4, 1)
    w.set_bytes(body, 1, w.rebuild_message(cfg))
    if changed("light_ids"):
        _replace_light_refs(body, af, item["light_ids"], old.get("light_ids", []))
    if not old:
        body.sort(key=lambda x: x.number)


def encode_configuration(item):
    """Patch only edited parameters. Unknown settings and curves remain present on re-export."""
    raw = base64.b64decode(item["raw_b64"], validate=True) if item.get("raw_b64") else None
    old = item.get("_original", {})
    if raw is not None and old and all(item.get(k) == v for k, v in old.items()):
        return raw
    category = item["category"]
    if category not in (48, 49):
        raise ValueError("灯光环境资产类型无效")
    if old and old.get("category") != category:
        raise ValueError("不能把灯的原记录改写成天色，反之亦然")
    params = {k: v for k, v in item.items() if not k.startswith("_") and k not in
              ("category", "curve_fields", "source_id", "raw_b64")}
    normal = (make_light if category == 48 else make_environment)(**params)
    af = w.parse_fields(raw or b"")
    number = normal["guid"]
    if not old or old["guid"] != number:
        if not old:
            w.set_bytes(af, 1, _ref(number))
        else:
            w.update_message(af, 1, lambda fields: w.set_varint(fields, 4, number))
    if old.get("name") != normal["name"]:
        w.set_bytes(af, 3, normal["name"].encode("utf-8"))
    w.set_varint(af, 5, category)
    wrapper = w.message(af, 15)
    core = w.message(wrapper, 1)
    w.set_varint(core, 1, number)
    w.set_varint(core, 2, 27 if category == 48 else 26)
    if old.get("name") != normal["name"]:
        w.change_component(core, 4, 1, 11, lambda fs: w.set_bytes(fs, 1, normal["name"].encode("utf-8")))
    def edit(slot):
        body = w.message(slot, 1)
        if category == 48:
            _write_light(body, normal, old)
        else:
            _write_environment(body, af, normal, old)
        w.set_bytes(slot, 1, w.rebuild_message(body))
    w.change_component(core, 4, 69 if category == 48 else 70, 74 if category == 48 else 75, edit)
    w.set_bytes(wrapper, 1, w.rebuild_message(core))
    w.set_bytes(af, 15, w.rebuild_message(wrapper))
    if not old:
        af.sort(key=lambda f: {1: 1, 3: 2, 5: 3, 15: 4, 2: 5}.get(f.number, 6))
    return w.rebuild_message(af)


def attach_light(doc, light_id, environment_ids):
    """Set one light's membership in zero, one, or multiple skies. Never deletes the light."""
    new = set(environment_ids)
    if light_id not in {r["guid"] for r in doc.lights}:
        raise ValueError("找不到要挂接的灯")
    if new - {r["guid"] for r in doc.environments}:
        raise ValueError("要挂接的天色不存在")
    for sky in doc.environments:
        refs = sky["light_ids"]
        if sky["guid"] in new and light_id not in refs:
            refs.append(light_id)
        elif sky["guid"] not in new and light_id in refs:
            refs.remove(light_id)


def environment_assets(data):
    return [f for f in w.parse_fields(data[20:-4])
            if f.number == 1 and f.wire_type == 2 and w.first_varint(w.parse_fields(f.value), 5) == 49]


def load_environment_assets(environments, env_source, reference, baseline_report):
    if not env_source or not reference or not baseline_report:
        raise ValueError('Environment requires source GIA, matching reference request, and baseline report')
    expected = json.loads(Path(baseline_report).read_bytes())
    reference_bytes = Path(reference).read_bytes()
    if hashlib.sha256(reference_bytes).hexdigest() != expected['request_sha256']:
        raise ValueError('Reference request hash differs from baseline report')
    if environments != json.loads(reference_bytes).get('environments'):
        raise ValueError('Environment differs from reference request')
    data = Path(env_source).read_bytes()
    if hashlib.sha256(data).hexdigest() != expected['gia_sha256']:
        raise ValueError('Environment source GIA hash differs from baseline report')
    assets = environment_assets(data)
    if len(assets) != len(environments):
        raise ValueError('Environment count differs from source GIA')
    return assets

