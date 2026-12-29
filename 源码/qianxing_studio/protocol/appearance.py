"""Miliastra 7.3.0 slot-22 (f32) appearance specification and strict validation.

Verified field mapping (7.3.0):
  f1  (varint)  : custom_color_enabled (0/absent=off, 1=on)
  f2  (varint)  : override_decor_color (0/absent=off, 1=on)
  f3  (varint)  : color_argb (0xAARRGGBB where AA = round(color_strength/100 * 255))
  f4  (fixed32) : color_strength (0.0..100.0) — TINT COVERAGE INTENSITY, NOT object transparency!
  f5  (varint)  : color_rgb (0xRRGGBB)
  f6  (varint)  : blend_mode (6700=cover/override, 6701=multiply)
  f7  (varint)  : custom_material_enabled (0/absent=off, 1=on)
  f8  (varint)  : override_decor_material (0/absent=off, 1=on)
  f9  (varint)  : fill_material (6710=ice, 6711=petrify/stone)
  f10 (fixed32) : metallic (0.0..100.0)
  f11 (fixed32) : smoothness (0.0..100.0)
  f12 (varint)  : custom_finish_enabled (0/absent=off, 1=on)
  f13 (varint)  : override_decor_finish (0/absent=off, 1=on)
  f14 (varint)  : finish_mode (6720=override, 6721=add)

Provenance & License:
- Adapted from Nahida-GIAStudio backend/core/appearance.py (GPL-3.0, commit 59216889c) and
  miliastra_scene/schema.py.
- Fixed semantic bug: f4 is canonically named `color_strength` (染色强度), strictly separated from
  external GLB `alphaMode` object transparency.
"""
from __future__ import annotations

import math
import re
import struct
from . import appearance_fields as fields
from dataclasses import dataclass
from typing import Any

COLOR_MODES = {**fields.COLOR_MODES, "cover": fields.COLOR_MODES["override"],
               "覆盖": fields.COLOR_MODES["override"], "正片叠底": fields.COLOR_MODES["multiply"]}
COLOR_MODE_NAMES = fields.COLOR_MODE_NAMES

_MATERIAL_IDS = {label: ident for ident, label in fields.FILL_MATERIALS.items()}
FILL_MATERIALS = {**_MATERIAL_IDS,
                  **{key: _MATERIAL_IDS["冰材质"] for key in ("ice", "冰")},
                  **{key: _MATERIAL_IDS["石化材质"] for key in ("petrify", "stone", "石化")}}
FILL_MATERIAL_NAMES = fields.FILL_MATERIALS

FINISH_MODES = {**fields.FINISH_MODES, "覆盖": fields.FINISH_MODES["override"], "叠加": fields.FINISH_MODES["add"]}
FINISH_MODE_NAMES = fields.FINISH_MODE_NAMES

_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def strict_bool(value: Any, label: str) -> bool:
    """Strict boolean check rejecting string 'false' truthiness bugs (fixes miliastra_scene/engine.py:2199)."""
    if type(value) is bool:
        return value
    raise ValueError(f"{label} must be a strict boolean (True/False), got {value!r} ({type(value).__name__})")


def parse_hex_rgb(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool):
        if 0 <= value <= 0xFFFFFF:
            return value
        raise ValueError(f"RGB integer out of range: {value}")
    if isinstance(value, (list, tuple)) and len(value) == 3:
        vals = []
        for c in value:
            if isinstance(c, bool) or not isinstance(c, (int, float)):
                raise ValueError(f"Invalid RGB channel: {c!r}")
            iv = int(round(c * 255.0)) if isinstance(c, float) and 0.0 <= c <= 1.0 else int(c)
            if not (0 <= iv <= 255):
                raise ValueError(f"RGB channel out of 0..255: {iv}")
            vals.append(iv)
        return (vals[0] << 16) | (vals[1] << 8) | vals[2]
    if isinstance(value, str):
        m = _HEX_RE.match(value.strip())
        if m:
            return int(m.group(1), 16)
    raise ValueError(f"Invalid hex/RGB color: {value!r}")


def _check_percent(val: Any, label: str) -> float:
    """Validate once in the common schema, then round to the stored IEEE 754 value."""
    return struct.unpack("<f", struct.pack("<f", fields._check_percent(val, label)))[0]


@dataclass(frozen=True)
class AppearanceSpec:
    custom_color_enabled: bool = False
    override_decor_color: bool = False
    color_rgb: int = 0xFFFFFF
    color_strength: float = 100.0  # f4: tint coverage strength (0..100), NOT object alpha!
    blend_mode: int = fields.COLOR_MODES["override"]
    custom_material_enabled: bool = False
    override_decor_material: bool = False
    fill_material: int | None = None
    custom_finish_enabled: bool = False
    override_decor_finish: bool = False
    metallic: float = 0.0
    smoothness: float = 0.0
    finish_mode: int = fields.FINISH_MODES["override"]

    @property
    def color_hex(self) -> str:
        return f"#{self.color_rgb:06X}"

    @property
    def color_argb(self) -> int:
        strength = _check_percent(self.color_strength, "染色强度")
        aa = int(round((strength / 100.0) * 255.0)) & 0xFF
        return (aa << 24) | (self.color_rgb & 0xFFFFFF)

    def to_dict(self) -> dict[str, Any]:
        return {
            "custom_color_enabled": self.custom_color_enabled,
            "override_decor_color": self.override_decor_color,
            "color": self.color_hex,
            "color_rgb": self.color_rgb,
            "color_argb": self.color_argb,
            "color_strength": self.color_strength,
            "blend_mode": self.blend_mode,
            "custom_material_enabled": self.custom_material_enabled,
            "override_decor_material": self.override_decor_material,
            "fill_material": self.fill_material,
            "custom_finish_enabled": self.custom_finish_enabled,
            "override_decor_finish": self.override_decor_finish,
            "metallic": self.metallic,
            "smoothness": self.smoothness,
            "finish_mode": self.finish_mode,
        }

    def fingerprint_tuple(self) -> tuple[Any, ...]:
        """Full appearance signature including ALL 6 booleans + numeric values (fixes S/engine.py:1967 omission)."""
        return (
            self.custom_color_enabled,
            self.override_decor_color,
            self.color_rgb if self.custom_color_enabled else None,
            round(self.color_strength, 3) if self.custom_color_enabled else None,
            self.blend_mode if self.custom_color_enabled else None,
            self.custom_material_enabled,
            self.override_decor_material,
            self.fill_material if self.custom_material_enabled else None,
            self.custom_finish_enabled,
            self.override_decor_finish,
            round(self.metallic, 3) if self.custom_finish_enabled else None,
            round(self.smoothness, 3) if self.custom_finish_enabled else None,
            self.finish_mode if self.custom_finish_enabled else None,
        )


def _norm_enum(val: Any, table: dict[str, int], valid_codes: set[int], default: int, label: str) -> int:
    if val is None:
        return default
    if type(val) is int and val in valid_codes:
        return val
    if isinstance(val, str):
        k = val.strip().lower()
        if k in table:
            return table[k]
        if k.isdigit() and int(k) in valid_codes:
            return int(k)
    raise ValueError(f"Invalid {label}: {val!r}")


def normalize_appearance(raw: dict[str, Any] | AppearanceSpec | None, *, fallback_color: Any = None, is_primitive: bool | None = None) -> AppearanceSpec:
    if isinstance(raw, AppearanceSpec):
        return raw
    src = dict(raw or {})

    if is_primitive is True and src.get("tint") is not None:
        raise ValueError("白模使用颜色，原生模型使用着色")
    if is_primitive is False and src.get("color") is not None:
        raise ValueError("原生模型请用着色，不支持白模颜色")
    if src.get("tint") is not None:
        if src.get("color") is not None:
            raise ValueError("不允许同时指定颜色和着色")
        src["color"] = src.pop("tint")
    if src.get("color") is not None and src.get("color_rgb") is not None:
        if parse_hex_rgb(src["color"]) != parse_hex_rgb(src["color_rgb"]):
            raise ValueError("颜色与颜色码不一致，请一次只传一种")
    # Color / tint strength
    color_in = src.get("color") if src.get("color") is not None else src.get("color_rgb", fallback_color)
    if "custom_color_enabled" in src and src["custom_color_enabled"] is not None:
        cc_en = strict_bool(src["custom_color_enabled"], "custom_color_enabled")
    else:
        cc_en = color_in is not None or src.get("color_strength", src.get("opacity")) not in (None, 100)

    occ = strict_bool(src["override_decor_color"], "override_decor_color") if "override_decor_color" in src and src["override_decor_color"] is not None else False
    if "colorOverrideDecorations" in src and src["colorOverrideDecorations"] is not None:
        occ = strict_bool(src["colorOverrideDecorations"], "colorOverrideDecorations")

    # Accept color_strength canonically; read-only accept legacy 'opacity' key
    strength_raw = src.get("color_strength")
    if strength_raw is None:
        strength_raw = src.get("opacity") if src.get("opacity") is not None else 100.0
    color_strength = _check_percent(strength_raw, "color_strength")

    blend_raw = src.get("blend_mode", src.get("colorMode", 6700))
    blend_mode = _norm_enum(blend_raw, COLOR_MODES, set(COLOR_MODE_NAMES), 6700, "blend_mode")

    if cc_en:
        color_rgb = parse_hex_rgb(color_in if color_in is not None else "#FFFFFF")
    else:
        color_rgb = 0xFFFFFF
        color_strength = 100.0
        blend_mode = 6700

    # Fill material (ice 6710 / petrify 6711)
    fm_raw = src.get("fill_material", src.get("fillMaterial"))
    fill_material: int | None = None
    if isinstance(fm_raw, bool):
        raise ValueError("填充材质编号不能是开关值")
    if fm_raw not in (None, "", "NONE", "none"):
        if type(fm_raw) is int:
            fields.validate_appearance({"fillMaterial": fm_raw})
            fill_material = fm_raw
        else:
            fill_material = _norm_enum(fm_raw, FILL_MATERIALS, set(FILL_MATERIAL_NAMES), 6710, "fill_material")

    if "custom_material_enabled" in src and src["custom_material_enabled"] is not None:
        cm_en = strict_bool(src["custom_material_enabled"], "custom_material_enabled")
    elif "customMaterialEnabled" in src and src["customMaterialEnabled"] is not None:
        cm_en = strict_bool(src["customMaterialEnabled"], "customMaterialEnabled")
    else:
        cm_en = fill_material is not None

    if cm_en and fill_material is None:
        raise ValueError("custom_material_enabled=True requires fill_material (6710 ice or 6711 petrify)")
    if not cm_en:
        fill_material = None

    ocm = strict_bool(src["override_decor_material"], "override_decor_material") if "override_decor_material" in src and src["override_decor_material"] is not None else False
    if "materialOverrideDecorations" in src and src["materialOverrideDecorations"] is not None:
        ocm = strict_bool(src["materialOverrideDecorations"], "materialOverrideDecorations")

    # 7.3.0 Surface finish (f10-f14: metallic / smoothness / finish_mode)
    has_finish_values = any(src.get(k) is not None for k in ("metallic", "smoothness"))
    if "custom_finish_enabled" in src and src["custom_finish_enabled"] is not None:
        cf_en = strict_bool(src["custom_finish_enabled"], "custom_finish_enabled")
    elif "customFinishEnabled" in src and src["customFinishEnabled"] is not None:
        cf_en = strict_bool(src["customFinishEnabled"], "customFinishEnabled")
    else:
        cf_en = has_finish_values

    ocf = strict_bool(src["override_decor_finish"], "override_decor_finish") if "override_decor_finish" in src and src["override_decor_finish"] is not None else False
    if "finishOverrideDecorations" in src and src["finishOverrideDecorations"] is not None:
        ocf = strict_bool(src["finishOverrideDecorations"], "finishOverrideDecorations")

    metallic = _check_percent(src.get("metallic", 0.0) if src.get("metallic") is not None else 0.0, "metallic")
    smoothness = _check_percent(src.get("smoothness", 0.0) if src.get("smoothness") is not None else 0.0, "smoothness")
    fmode_raw = src.get("finish_mode", src.get("finishMode", 6720))
    finish_mode = _norm_enum(fmode_raw, FINISH_MODES, set(FINISH_MODE_NAMES), 6720, "finish_mode")
    if not cf_en:
        metallic = 0.0
        smoothness = 0.0
        finish_mode = 6720

    # Aliases are accepted only here. The same 13-field schema normalizes all
    # authoring, import and batch-edit entry points.
    primitive = is_primitive if is_primitive is not None else raw is None or "tint" not in raw
    data = {
        "opacity": color_strength, "colorMode": COLOR_MODE_NAMES[blend_mode],
        "colorOverrideDecorations": occ if cc_en else False,
        "customMaterialEnabled": cm_en, "materialOverrideDecorations": ocm if cm_en else False,
        "fillMaterial": fill_material, "customFinishEnabled": cf_en,
        "finishOverrideDecorations": ocf if cf_en else False, "metallic": metallic, "smoothness": smoothness,
        "finishMode": FINISH_MODE_NAMES[finish_mode],
    }
    if cc_en:
        data["color" if primitive else "tint"] = f"#{color_rgb:06X}"
    return appearance_from_node(data, is_primitive=primitive)


def appearance_from_node(node, *, is_primitive):
    """Read the complete Nahida 13-field schema, including enabled/disabled groups."""
    data = dict(node)
    if "color_strength" in data:
        data["opacity"] = data.pop("color_strength")
    fields.validate_appearance(data, is_primitive=is_primitive)
    values = fields.export_appearance_fields(data)
    rgb = fields.normalize_color_spec(values)
    mat = fields.normalize_material_spec(values)
    finish = fields.normalize_finish_spec(values)
    return AppearanceSpec(
        custom_color_enabled=rgb is not None, color_rgb=rgb[0] if rgb else 0xFFFFFF,
        color_strength=rgb[1] if rgb else 100., blend_mode=rgb[3] if rgb else 6700,
        override_decor_color=rgb[4] if rgb else False,
        custom_material_enabled=mat is not None, fill_material=mat[0] if mat else None,
        override_decor_material=mat[1] if mat else False,
        custom_finish_enabled=finish is not None, metallic=finish[0] if finish else 0.,
        smoothness=finish[1] if finish else 0., finish_mode=finish[2] if finish else 6720,
        override_decor_finish=finish[3] if finish else False,
    )


def replace_color(current, color, *, is_primitive=True):
    """Explicit recolour enables a previously disabled swatch and invalidates stale packed RGB."""
    src = normalize_appearance(current).to_dict()
    for key in ("color", "color_rgb", "color_argb", "tint"):
        src.pop(key, None)
    src["color" if is_primitive else "tint"] = color
    src["custom_color_enabled"] = color is not None
    return normalize_appearance(src, is_primitive=is_primitive)


def validate_object_alpha_mode(alpha_mode: str | None, base_alpha: float = 1.0) -> dict[str, Any]:
    """Explicitly separate external GLB object transparency from Miliastra f4 color_strength."""
    mode = (alpha_mode or "OPAQUE").strip().upper()
    if mode == "BLEND" or (mode != "MASK" and float(base_alpha) < 0.99):
        return {
            "supported_in_static_gia": False,
            "alpha_mode": mode,
            "base_alpha": float(base_alpha),
            "warning": (
                "千星静态 GIA 槽位 22 的 f4 为染色覆盖强度（color_strength），不支持物体半透明；"
                "建议使用冰材质(6710)、改用实色边框/镂空实体或原生玻璃资产替代。"
            ),
            "alternatives": ["fill_material=6710(冰材质)", "镂空实体窗框", "原生玻璃类资产"],
        }
    return {
        "supported_in_static_gia": True,
        "alpha_mode": mode,
        "base_alpha": float(base_alpha),
        "warning": None,
        "alternatives": [],
    }
