# 自家 441f40d · miliastra_scene/schema.py，旧格式兼容。坐标与颜色读取共用正式协议。
"""Versioned scene schema, validation, and canonical data definitions for miliastra-scene."""
from __future__ import annotations

import copy
import math
import re
import uuid
from typing import Any

from ....protocol.appearance import parse_hex_rgb as parse_hex_color

SCHEMA_VERSION = "miliastra-scene.v1"
COORDINATE_SYSTEM = "miliastra-lh-yup-zxy-deg"
UNITS = "meters"

HOST_PREFAB_ID = 10005018

# Official 11 Miliastra white-box primitives (IDs, names, measured/documented unit sizes at scale 1).
# Note: prism/pyramid sizes are non-1x1 per qianxing-format-docs & local verification notes;
# triangle prism center offset caveat is tracked in pivot_note and never globally hardcoded.
PRIMITIVE_SPECS: dict[str, dict[str, Any]] = {
    "box": {
        "prefab_id": 10009001, "zh": "长方体", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "sphere": {
        "prefab_id": 10009002, "zh": "球体", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "plane": {
        "prefab_id": 10009003, "zh": "平面", "unit_size": (1.0, 0.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "prism": {
        "prefab_id": 10009004, "zh": "三棱柱", "unit_size": (0.866, 1.0, 0.75),
        "pivot": "bbox_center_unverified_offset", "pivot_calibrated": False,
        "pivot_note": "本地两种预览在水平轴范围分别为 [-0.375, 0.375] 与 [-0.5, 0.25]，相差 0.125m；实机未校准，不全局硬编码偏移",
    },
    "pentagonal_prism": {
        "prefab_id": 10009005, "zh": "五棱柱", "unit_size": (0.951, 1.0, 0.905),
        "pivot": "bbox_center_unverified", "pivot_calibrated": False,
    },
    "pyramid": {
        "prefab_id": 10009006, "zh": "三棱锥", "unit_size": (0.866, 1.0, 0.75),
        "pivot": "bbox_center_unverified", "pivot_calibrated": False,
    },
    "pentagonal_pyramid": {
        "prefab_id": 10009007, "zh": "五棱锥", "unit_size": (0.951, 1.0, 0.905),
        "pivot": "bbox_center_unverified", "pivot_calibrated": False,
    },
    "cylinder": {
        "prefab_id": 10009008, "zh": "圆柱", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "cone": {
        "prefab_id": 10009009, "zh": "圆锥", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "wire_box": {
        "prefab_id": 10009010, "zh": "线框长方体", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
    "wire_cylinder": {
        "prefab_id": 10009011, "zh": "线框圆柱", "unit_size": (1.0, 1.0, 1.0),
        "pivot": "bbox_center", "pivot_calibrated": True,
    },
}

PREFAB_ID_TO_SHAPE: dict[int, str] = {spec["prefab_id"]: name for name, spec in PRIMITIVE_SPECS.items()}

VALID_OBJECT_KINDS = frozenset({
    "box",
    "primitive",
    "wall_opening",
    "stairs",
    "repeat",
    "native_asset",
    "template_instance",
    "group",
    "terrain_surface",
})

VALID_MANAGEMENT = frozenset({"generated", "protected", "readonly_ref"})
VALID_BLEND_MODES = {6700: "cover", 6701: "multiply"}
BLEND_NAME_TO_CODE = {"cover": 6700, "multiply": 6701, "覆盖": 6700, "正片叠底": 6701}
VALID_FILL_MATERIALS = {6710: "ice", 6711: "petrify"}
MATERIAL_NAME_TO_CODE = {"ice": 6710, "petrify": 6711, "冰": 6710, "石化": 6711}
VALID_WINDOW_SIDES = frozenset({"left", "right", "auto"})
VALID_ANCHORS = frozenset({"bottom_center", "center"})
VALID_PROJECTIONS = frozenset({"perspective", "orthographic"})

_COMMON_PARAM_KEYS = frozenset({
    "appearance",
    "color",
    "collision",
    "climbable",
    "semantic_role",
    "is_static",
    "export_group",
})

ALLOWED_PARAM_KEYS_BY_KIND: dict[str, frozenset[str]] = {
    "box": _COMMON_PARAM_KEYS | {"size", "anchor"},
    "primitive": _COMMON_PARAM_KEYS | {"shape", "size", "anchor"},
    "wall_opening": _COMMON_PARAM_KEYS | {
        "width",
        "height",
        "thickness",
        "opening_width",
        "opening_height",
        "opening_offset_x",
        "sill_height",
        "min_pier_width",
        "add_frame",
        "frame_width",
        "frame_depth",
        "frame_appearance",
        "frame_color",
        "windows",
    },
    "stairs": _COMMON_PARAM_KEYS | {
        "width",
        "total_height",
        "available_depth",
        "target_riser",
        "min_tread",
        "solid_under",
    },
    "repeat": _COMMON_PARAM_KEYS | {
        "count",
        "step",
        "step_rotation",
        "item",
        "skip_indices",
        "item_overrides",
    },
    "native_asset": _COMMON_PARAM_KEYS | {
        "asset_id",
        "seat_on_ground",
        "proxy_size",
    },
    "terrain_surface": _COMMON_PARAM_KEYS | {
        "width",
        "depth",
        "thickness",
        "slope_x",
        "slope_z",
        "base_y",
    },
    "group": frozenset({"export_group", "semantic_role", "is_static"}),
}

ALLOWED_WINDOW_KEYS = frozenset({
    "id",
    "side",
    "width",
    "height",
    "offset_x",
    "sill_height",
    "min_gap",
    "min_edge_margin",
})


def normalize_window_side(raw_side: Any, *, default_side: str, object_id: str | None = None) -> str:
    """Safely normalize window side ('left'/'right'/'auto', case-insensitive); reject unknown values."""
    if raw_side is None or (isinstance(raw_side, str) and not raw_side.strip()):
        return default_side
    if not isinstance(raw_side, str):
        raise SchemaError(
            f"Window side must be 'left', 'right', or 'auto', got {raw_side!r}",
            object_id=object_id,
            code="INVALID_ENUM",
        )
    norm = raw_side.strip().lower()
    if norm == "auto":
        return default_side
    if norm in ("left", "right"):
        return norm
    raise SchemaError(
        f"Invalid window side {raw_side!r}; expected 'left', 'right', or 'auto'",
        object_id=object_id,
        code="INVALID_ENUM",
    )


def validate_camera_dict(cid: str, cam: Any) -> None:
    if not isinstance(cam, dict):
        raise SchemaError(f"Camera {cid!r} must be a dict", code="INVALID_CAMERA")
    inner_id = cam.get("id")
    if not isinstance(inner_id, str) or not inner_id.strip():
        raise SchemaError(f"Camera {cid!r} missing non-empty 'id'", code="INVALID_CAMERA")
    if inner_id != cid:
        raise SchemaError(f"Camera key {cid!r} mismatches inner id {inner_id!r}", code="INVALID_CAMERA")
    if "eye" not in cam or "target" not in cam:
        raise SchemaError(
            f"Camera {cid!r} must specify both 'eye' and 'target' 3D coordinates",
            code="INVALID_CAMERA",
        )
    eye = _check_vec3(cam["eye"], f"cameras.{cid}.eye")
    target = _check_vec3(cam["target"], f"cameras.{cid}.target")
    if math.dist(eye, target) < 1e-6:
        raise SchemaError(f"Camera {cid!r} eye and target cannot be identical ({eye})", code="INVALID_CAMERA")
    if "fov_deg" in cam and cam["fov_deg"] is not None:
        fov = cam["fov_deg"]
        if isinstance(fov, bool) or not isinstance(fov, (int, float)) or not math.isfinite(float(fov)) or not (1.0 <= float(fov) <= 175.0):
            raise SchemaError(f"Camera {cid!r} fov_deg must be in [1, 175], got {fov!r}", code="INVALID_CAMERA")
    for dim in ("width", "height"):
        if dim in cam and cam[dim] is not None:
            v = cam[dim]
            if isinstance(v, bool) or not isinstance(v, int) or v < 16 or v > 8192:
                raise SchemaError(f"Camera {cid!r} {dim} must be an integer in [16, 8192], got {v!r}", code="INVALID_CAMERA")
    proj = cam.get("projection", "perspective")
    if proj not in VALID_PROJECTIONS:
        raise SchemaError(f"Camera {cid!r} invalid projection {proj!r}; expected 'perspective' or 'orthographic'", code="INVALID_CAMERA")
    if "ortho_half_width" in cam and cam["ortho_half_width"] is not None:
        ohw = cam["ortho_half_width"]
        if isinstance(ohw, bool) or not isinstance(ohw, (int, float)) or not math.isfinite(float(ohw)) or float(ohw) <= 0.0:
            raise SchemaError(f"Camera {cid!r} ortho_half_width must be > 0, got {ohw!r}", code="INVALID_CAMERA")
    if "exposure" in cam and cam["exposure"] is not None:
        exp = cam["exposure"]
        if isinstance(exp, bool) or not isinstance(exp, (int, float)) or not math.isfinite(float(exp)) or not (0.05 <= float(exp) <= 20.0):
            raise SchemaError(f"Camera {cid!r} exposure must be a finite number in [0.05, 20.0], got {exp!r}", code="INVALID_CAMERA")

ID_PATTERN = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fff\.]{1,80}$")


class SchemaError(ValueError):
    """Raised when a scene document fails structural or semantic validation."""

    def __init__(self, message: str, *, object_id: str | None = None, code: str = "SCHEMA_ERROR"):
        super().__init__(message)
        self.object_id = object_id
        self.code = code


def normalize_blend_mode(value: Any) -> int:
    if value is None:
        return 6700
    if type(value) is int and value in VALID_BLEND_MODES:
        return value
    if isinstance(value, str):
        key = value.strip().lower()
        if key in BLEND_NAME_TO_CODE:
            return BLEND_NAME_TO_CODE[key]
        if key.isdigit() and int(key) in VALID_BLEND_MODES:
            return int(key)
    raise SchemaError(f"Unsupported blend_mode {value!r}; expected 6700 ('cover') or 6701 ('multiply')")


def normalize_fill_material(value: Any) -> int | None:
    if value is None or value == "" or value is False:
        return None
    if type(value) is int and value in VALID_FILL_MATERIALS:
        return value
    if isinstance(value, str):
        key = value.strip().lower()
        if key in MATERIAL_NAME_TO_CODE:
            return MATERIAL_NAME_TO_CODE[key]
        if key.isdigit() and int(key) in VALID_FILL_MATERIALS:
            return int(key)
    raise SchemaError(f"Unsupported fill_material {value!r}; expected 6710 ('ice') or 6711 ('petrify')")


def normalize_appearance(raw: dict[str, Any] | None, *, fallback_color: str | None = None) -> dict[str, Any]:
    """Normalize color/material settings into Miliastra kind 22 canonical fields.

    Important platform fact: opacity (0..100) is tint blend intensity, NOT object transparency!
    """
    src = dict(raw or {})
    color_hex = src.get("color") or fallback_color
    custom_color_enabled = bool(src.get("custom_color_enabled", color_hex is not None))
    if custom_color_enabled:
        if not color_hex:
            color_hex = "#CCCCCC"
        rgb = parse_hex_color(color_hex)
        opacity = float(src.get("opacity", 100.0))
        if not math.isfinite(opacity) or opacity < 0.0 or opacity > 100.0:
            raise SchemaError(f"Appearance opacity must be in [0, 100], got {opacity!r}")
        blend_mode = normalize_blend_mode(src.get("blend_mode", 6700))
        alpha_byte = int(round(opacity * 2.55))
        color_argb = (alpha_byte << 24) | rgb
        color_hex_norm = f"#{rgb:06X}"
    else:
        rgb = 0xFFFFFF
        opacity = 100.0
        blend_mode = 6700
        color_argb = 0xFFFFFFFF
        color_hex_norm = "#FFFFFF"

    fill_material = normalize_fill_material(src.get("fill_material"))
    custom_material_enabled = bool(src.get("custom_material_enabled", fill_material is not None))
    if custom_material_enabled and fill_material is None:
        raise SchemaError("custom_material_enabled=True requires fill_material (6710 ice or 6711 petrify)")

    return {
        "custom_color_enabled": custom_color_enabled,
        "override_decor_color": bool(src.get("override_decor_color", False)),
        "color": color_hex_norm,
        "color_rgb": rgb,
        "color_argb": color_argb,
        "opacity": opacity,
        "blend_mode": blend_mode,
        "custom_material_enabled": custom_material_enabled,
        "override_decor_material": bool(src.get("override_decor_material", False)),
        "fill_material": fill_material,
    }


def _check_vec3(v: Any, label: str, *, positive: bool = False, object_id: str | None = None) -> list[float]:
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise SchemaError(f"{label} must be a 3-element array, got {v!r}", object_id=object_id)
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(float(x)):
            raise SchemaError(f"{label} contains invalid numeric value {x!r}", object_id=object_id)
        fx = float(x)
        if positive and fx <= 0.0:
            raise SchemaError(f"{label} must be strictly positive, got {v!r}", object_id=object_id)
        out.append(fx)
    return out


def default_cameras() -> dict[str, dict[str, Any]]:
    return {
        "entrance_eye": {
            "id": "entrance_eye",
            "label": "入口人眼视角",
            "eye": [0.0, 1.55, -8.5],
            "target": [0.0, 1.6, 0.0],
            "fov_deg": 50.0,
            "width": 960,
            "height": 640,
            "exposure": 1.0,
            "projection": "perspective",
        },
        "overview": {
            "id": "overview",
            "label": "斜角总览",
            "eye": [9.0, 7.5, -10.5],
            "target": [0.0, 1.2, 1.5],
            "fov_deg": 45.0,
            "width": 960,
            "height": 640,
            "exposure": 1.0,
            "projection": "perspective",
        },
        "top_plan": {
            "id": "top_plan",
            "label": "俯视平面图",
            "eye": [0.0, 18.0, 1.5],
            "target": [0.0, 0.0, 1.5],
            "fov_deg": 45.0,
            "width": 960,
            "height": 640,
            "exposure": 1.0,
            "projection": "orthographic",
            "ortho_half_width": 9.0,
        },
        "detail_gate": {
            "id": "detail_gate",
            "label": "正门局部近景",
            "eye": [1.8, 1.65, -4.6],
            "target": [0.0, 1.5, 0.0],
            "fov_deg": 45.0,
            "width": 960,
            "height": 640,
            "exposure": 1.0,
            "projection": "perspective",
        },
    }


def default_environment() -> dict[str, Any]:
    return {
        "preset": "daylight_neutral",
        "sky_color": "#DCE8F5",
        "ground_horizon_color": "#C7D2C0",
        "sun_direction": [0.55, 0.78, -0.35],
        "sun_color": "#FFF6E5",
        "ambient_intensity": 0.42,
        "fog": {"enabled": False, "color": "#DCE8F5", "start": 25.0, "end": 120.0},
        "lights": [],
        "capability_status": {
            "format_saved": True,
            "png_fog_rendered": True,
            "png_point_lights_rendered": False,
            "html_fog_rendered": False,
            "html_point_lights_rendered": False,
            "gia_offline_exported": False,
            "game_verified": False,
            "note": "雾效与局部点光参数均保存在 scene.json；静态 PNG 渲染呈现深度雾与主方向光/半球光（不渲染局部点光）；离线交互网页 preview.html 使用主方向光/半球光（暂不渲染雾效与局部点光）；离线静态 GIA 不直出独立环境与灯光，游戏内未验。",
        },
    }


def make_empty_scene(project_id: str, name: str, *, description: str = "", style_status: str = "unconfirmed_technical_default", lineage_id: str | None = None) -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "project_id": project_id,
        "lineage_id": lineage_id or uuid.uuid4().hex[:16],
        "name": name,
        "description": description,
        "style_status": style_status,
        "revision": 1,
        "units": UNITS,
        "coordinate_system": COORDINATE_SYSTEM,
        "templates": {},
        "objects": [],
        "cameras": default_cameras(),
        "environment": default_environment(),
        "edit_log": [],
        "sync_state": {
            "mode": "one_way_from_source",
            "last_exports": [],
        },
    }


def _validate_kind_params(oid: str, kind: str, params: dict[str, Any]) -> None:
    """Validate parameter keys and values for a concrete object or template child."""
    if not isinstance(params, dict):
        raise SchemaError(f"Object {oid!r} params must be a dict", object_id=oid)
    if kind in ALLOWED_PARAM_KEYS_BY_KIND:
        unknown_keys = sorted(set(params.keys()) - ALLOWED_PARAM_KEYS_BY_KIND[kind])
        if unknown_keys:
            raise SchemaError(
                f"Object {oid!r} ({kind}) has unknown parameter key(s): {unknown_keys}",
                object_id=oid,
                code="UNKNOWN_PARAM_KEY",
            )
    if "anchor" in params and params["anchor"] is not None and params["anchor"] not in VALID_ANCHORS:
        raise SchemaError(
            f"Object {oid!r} invalid anchor {params['anchor']!r}; expected one of {sorted(VALID_ANCHORS)}",
            object_id=oid,
            code="INVALID_ENUM",
        )
    if kind == "box":
        _check_vec3(params.get("size"), f"{oid}.params.size", positive=True, object_id=oid)
    elif kind == "primitive":
        shape = params.get("shape", "box")
        if shape not in PRIMITIVE_SPECS:
            raise SchemaError(f"Object {oid!r} has unknown primitive shape {shape!r}", object_id=oid)
        if "size" in params and params["size"] is not None:
            _check_vec3(params["size"], f"{oid}.params.size", positive=(shape != "plane"), object_id=oid)
    elif kind == "wall_opening":
        for dim_key in ("width", "height", "thickness"):
            val = params.get(dim_key)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0:
                raise SchemaError(f"Object {oid!r} wall_opening.{dim_key} must be > 0, got {val!r}", object_id=oid, code="INVALID_DIMENSION")
        raw_wins = params.get("windows")
        if raw_wins is not None:
            if not isinstance(raw_wins, list):
                raise SchemaError(f"Object {oid!r} wall_opening.windows must be a list", object_id=oid)
            for widx, win in enumerate(raw_wins):
                if not isinstance(win, dict):
                    raise SchemaError(f"Object {oid!r} window[{widx}] must be a dict", object_id=oid)
                bad_w = sorted(set(win.keys()) - ALLOWED_WINDOW_KEYS)
                if bad_w:
                    raise SchemaError(
                        f"Object {oid!r} window[{widx}] has unknown key(s): {bad_w}",
                        object_id=oid,
                        code="UNKNOWN_PARAM_KEY",
                    )
                if "side" in win and win["side"] is not None:
                    normalize_window_side(win["side"], default_side="left", object_id=oid)
    elif kind == "stairs":
        for dim_key in ("width", "total_height", "available_depth"):
            val = params.get(dim_key)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0:
                raise SchemaError(f"Object {oid!r} stairs.{dim_key} must be > 0, got {val!r}", object_id=oid, code="INVALID_DIMENSION")
    elif kind == "native_asset":
        aid = params.get("asset_id")
        if isinstance(aid, int):
            aid = str(aid)
        if not isinstance(aid, str) or not aid.strip().isdigit() or not (1 <= int(aid) <= 0xFFFFFFFF):
            raise SchemaError(f"Object {oid!r} native_asset.asset_id must be decimal ID in 1..4294967295, got {aid!r}", object_id=oid)
    elif kind == "terrain_surface":
        for dim_key in ("width", "depth"):
            val = params.get(dim_key)
            if isinstance(val, bool) or not isinstance(val, (int, float)) or not math.isfinite(float(val)) or float(val) <= 0:
                raise SchemaError(f"Object {oid!r} terrain_surface.{dim_key} must be > 0, got {val!r}", object_id=oid, code="INVALID_DIMENSION")
    if "appearance" in params and params["appearance"] is not None:
        normalize_appearance(params["appearance"])


def _merge_dicts_simple(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge_dicts_simple(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


_ALLOWED_CHILD_OVERRIDE_KEYS = frozenset({
    "params",
    "transform",
    "deleted",
    "name",
    "relations",
    "management",
    "kind",
    "param_bindings",
    "transform_bindings",
})


def validate_scene_doc(doc: dict[str, Any]) -> None:
    """Validate structure, IDs, parent links, transforms, and semantic constraints."""
    if not isinstance(doc, dict):
        raise SchemaError("Scene document must be a JSON object")
    if doc.get("schema_version") != SCHEMA_VERSION:
        raise SchemaError(f"Unsupported schema_version {doc.get('schema_version')!r}; expected {SCHEMA_VERSION!r}")
    rev = doc.get("revision")
    if type(rev) is not int or rev < 1:
        raise SchemaError(f"Scene revision must be a positive integer, got {rev!r}")
    if doc.get("units") != UNITS:
        raise SchemaError(f"Scene units must be {UNITS!r}, got {doc.get('units')!r}")
    if doc.get("coordinate_system") != COORDINATE_SYSTEM:
        raise SchemaError(f"Unexpected coordinate_system {doc.get('coordinate_system')!r}")

    templates = doc.get("templates", {})
    if not isinstance(templates, dict):
        raise SchemaError("templates must be a dict")
    for tid, tmpl in templates.items():
        if not isinstance(tmpl, dict):
            raise SchemaError(f"Template {tid!r} must be a dict")
        if tmpl.get("id") and tmpl["id"] != tid:
            raise SchemaError(f"Template key {tid!r} mismatches inner id {tmpl['id']!r}")
        if tmpl.get("children"):
            if not isinstance(tmpl["children"], list):
                raise SchemaError(f"Template {tid!r} children must be a list")
            for ch in tmpl["children"]:
                if not isinstance(ch, dict) or not ch.get("id") or not ch.get("kind"):
                    raise SchemaError(f"Template {tid!r} child must be a dict with 'id' and 'kind'")
                _validate_kind_params(f"template:{tid}.{ch['id']}", ch["kind"], ch.get("params") or {})

    objects = doc.get("objects")
    if not isinstance(objects, list):
        raise SchemaError("objects must be a list")

    seen_ids: set[str] = set()
    by_id: dict[str, dict[str, Any]] = {}
    for idx, obj in enumerate(objects):
        if not isinstance(obj, dict):
            raise SchemaError(f"Object at index {idx} must be a dict")
        oid = obj.get("id")
        if not isinstance(oid, str) or not ID_PATTERN.match(oid):
            raise SchemaError(f"Invalid object id {oid!r} at index {idx}", code="INVALID_ID")
        if oid in seen_ids:
            raise SchemaError(f"Duplicate object id {oid!r}", object_id=oid, code="DUPLICATE_ID")
        seen_ids.add(oid)
        by_id[oid] = obj

        kind = obj.get("kind")
        if kind not in VALID_OBJECT_KINDS:
            raise SchemaError(f"Object {oid!r} has unsupported kind {kind!r}", object_id=oid, code="INVALID_KIND")

        mgmt = obj.get("management", "generated")
        if mgmt not in VALID_MANAGEMENT:
            raise SchemaError(f"Object {oid!r} has invalid management {mgmt!r}", object_id=oid)

        tf = obj.get("transform")
        if not isinstance(tf, dict):
            raise SchemaError(f"Object {oid!r} missing transform dict", object_id=oid)
        _check_vec3(tf.get("position", [0.0, 0.0, 0.0]), f"{oid}.transform.position", object_id=oid)
        _check_vec3(tf.get("rotation", [0.0, 0.0, 0.0]), f"{oid}.transform.rotation", object_id=oid)
        _check_vec3(tf.get("scale", [1.0, 1.0, 1.0]), f"{oid}.transform.scale", positive=True, object_id=oid)

        params = obj.get("params", {})
        if not isinstance(params, dict):
            raise SchemaError(f"Object {oid!r} params must be a dict", object_id=oid)

        if kind == "template_instance":
            tid = obj.get("template_id")
            if not tid or tid not in templates:
                raise SchemaError(f"Object {oid!r} references missing template_id {tid!r}", object_id=oid, code="MISSING_TEMPLATE")
            tmpl = templates[tid]
            allowed_t_keys = set(_COMMON_PARAM_KEYS) | set((tmpl.get("params") or {}).keys())
            if tmpl.get("kind") in ALLOWED_PARAM_KEYS_BY_KIND:
                allowed_t_keys |= set(ALLOWED_PARAM_KEYS_BY_KIND[tmpl["kind"]])
            ov = obj.get("overrides") or {}
            ov_params = ov.get("params") or {}
            if not isinstance(ov_params, dict):
                raise SchemaError(f"Object {oid!r} overrides.params must be a dict", object_id=oid)
            bad_inst_keys = sorted((set(params.keys()) | set(ov_params.keys())) - allowed_t_keys)
            if bad_inst_keys:
                raise SchemaError(
                    f"Template instance {oid!r} (template {tid!r}) has unknown parameter key(s): {bad_inst_keys}",
                    object_id=oid,
                    code="UNKNOWN_PARAM_KEY",
                )
            # Validate overrides.children exist in template AND their merged params are strictly valid!
            ov_children = ov.get("children") or {}
            if not isinstance(ov_children, dict):
                raise SchemaError(f"Object {oid!r} overrides.children must be a dict", object_id=oid)
            if ov_children:
                tmpl_children = {c["id"]: c for c in (tmpl.get("children") or []) if isinstance(c, dict) and c.get("id")}
                for cid, cov in ov_children.items():
                    if cid not in tmpl_children:
                        raise SchemaError(
                            f"Template instance {oid!r} (template {tid!r}) overrides unknown child_id {cid!r}; "
                            f"valid children: {sorted(tmpl_children.keys())}",
                            object_id=oid,
                            code="MISSING_CHILD",
                        )
                    if not isinstance(cov, dict):
                        raise SchemaError(f"Object {oid!r} overrides.children.{cid} must be a dict", object_id=oid)
                    bad_cov_keys = sorted(set(cov.keys()) - _ALLOWED_CHILD_OVERRIDE_KEYS)
                    if bad_cov_keys:
                        raise SchemaError(
                            f"Object {oid!r} overrides.children.{cid} has unknown key(s): {bad_cov_keys}",
                            object_id=oid,
                            code="UNKNOWN_PARAM_KEY",
                        )
                    if cov.get("deleted"):
                        continue
                    base_child = tmpl_children[cid]
                    eff_kind = cov.get("kind", base_child["kind"])
                    if eff_kind not in VALID_OBJECT_KINDS:
                        raise SchemaError(f"Object {oid!r}.{cid} has invalid kind {eff_kind!r}", object_id=oid, code="INVALID_KIND")
                    merged_child_params = _merge_dicts_simple(base_child.get("params") or {}, cov.get("params") or {})
                    _validate_kind_params(f"{oid}.{cid}", eff_kind, merged_child_params)
        else:
            _validate_kind_params(oid, kind, params)

    # Validate cameras completeness & sanity before saving!
    cameras = doc.get("cameras")
    if cameras is not None:
        if not isinstance(cameras, dict):
            raise SchemaError("cameras must be a dict", code="INVALID_CAMERA")
        for cid, cam in cameras.items():
            validate_camera_dict(str(cid), cam)

    # Validate environment basic fields if present
    env = doc.get("environment")
    if env is not None:
        if not isinstance(env, dict):
            raise SchemaError("environment must be a dict", code="INVALID_ENVIRONMENT")
        for color_k in ("sky_color", "ground_horizon_color", "sun_color"):
            if color_k in env and env[color_k] is not None:
                parse_hex_color(env[color_k])
        if "sun_direction" in env and env["sun_direction"] is not None:
            _check_vec3(env["sun_direction"], "environment.sun_direction")
        if "ambient_intensity" in env and env["ambient_intensity"] is not None:
            ai = env["ambient_intensity"]
            if isinstance(ai, bool) or not isinstance(ai, (int, float)) or not math.isfinite(float(ai)) or not (0.0 <= float(ai) <= 5.0):
                raise SchemaError(f"environment.ambient_intensity must be a finite number in [0, 5], got {ai!r}", code="INVALID_ENVIRONMENT")
        if "fog" in env and env["fog"] is not None:
            if not isinstance(env["fog"], dict):
                raise SchemaError("environment.fog must be a dict", code="INVALID_ENVIRONMENT")
            fog = env["fog"]
            if "enabled" in fog and not isinstance(fog["enabled"], bool):
                raise SchemaError(f"environment.fog.enabled must be boolean, got {fog['enabled']!r}", code="INVALID_ENVIRONMENT")
            if "color" in fog and fog["color"] is not None:
                parse_hex_color(fog["color"])
            for fk in ("start", "end"):
                if fk in fog and fog[fk] is not None:
                    fv = fog[fk]
                    if isinstance(fv, bool) or not isinstance(fv, (int, float)) or not math.isfinite(float(fv)) or float(fv) < 0.0:
                        raise SchemaError(f"environment.fog.{fk} must be a non-negative finite number, got {fv!r}", code="INVALID_ENVIRONMENT")
        if "lights" in env and env["lights"] is not None:
            if not isinstance(env["lights"], list):
                raise SchemaError("environment.lights must be a list", code="INVALID_ENVIRONMENT")
            for li, lt in enumerate(env["lights"]):
                if not isinstance(lt, dict):
                    raise SchemaError(f"environment.lights[{li}] must be a dict", code="INVALID_ENVIRONMENT")
                if "position" in lt and lt["position"] is not None:
                    _check_vec3(lt["position"], f"environment.lights[{li}].position")
                if "color" in lt and lt["color"] is not None:
                    parse_hex_color(lt["color"])
                for lk in ("intensity", "range"):
                    if lk in lt and lt[lk] is not None:
                        lv = lt[lk]
                        if isinstance(lv, bool) or not isinstance(lv, (int, float)) or not math.isfinite(float(lv)) or float(lv) <= 0.0:
                            raise SchemaError(f"environment.lights[{li}].{lk} must be a positive finite number, got {lv!r}", code="INVALID_ENVIRONMENT")

    # Validate parent references and cycle absence
    for oid, obj in by_id.items():
        pid = obj.get("parent_id")
        if pid is not None:
            if pid not in by_id:
                raise SchemaError(f"Object {oid!r} references missing parent_id {pid!r}", object_id=oid, code="INVALID_PARENT")
            visited = {oid}
            curr = pid
            while curr is not None:
                if curr in visited:
                    raise SchemaError(f"Cyclic parent_id chain involving {oid!r}", object_id=oid, code="CYCLIC_PARENT")
                visited.add(curr)
                curr = by_id[curr].get("parent_id")


def clone_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return copy.deepcopy(doc)
