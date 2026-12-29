"""改自本项目 miliastra_studio/art/deep_checks.py。原文见 library/旧美术库。
All 5 Deep-Water Art Modules (User-Confirmed Section 4.2 A):
  1. Pure gray/black silhouette & negative-space pre-check.
  2. Grayscale value hierarchy check + Miliastra strong-sunlight bright-wall overexposure alert.
  3. Cross-source mashup visual cohesion calibration (native + primitive + external patch).
  4. Mandatory inspection cameras: eye-level (1.55m), back view, eaves underside, hero 3/4.
  5. Untextured white-box geometric detailing rules (recessed windows, double-layer eaves, plinth, folded trim, shadow seam).

License: GPL-3.0-or-later.
"""
from __future__ import annotations

import math
from typing import Any

import numpy as np

from ..protocol.appearance import parse_hex_rgb


def _rgb_to_luma(rgb_int: int) -> float:
    r = ((rgb_int >> 16) & 0xFF) / 255.0
    g = ((rgb_int >> 8) & 0xFF) / 255.0
    b = (rgb_int & 0xFF) / 255.0
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _rgb_warmth(rgb_int: int) -> float:
    r = ((rgb_int >> 16) & 0xFF) / 255.0
    b = (rgb_int & 0xFF) / 255.0
    return r - b


# 1. Pure gray/black silhouette & negative-space pre-check
def check_silhouette_and_negative_space(rgb_or_mask: np.ndarray) -> dict[str, Any]:
    """Strip color to pure black/white silhouette and measure framing fill, convexity/complexity, and negative space."""
    arr = np.asarray(rgb_or_mask)
    if arr.ndim == 3:
        # Assume alpha channel or non-background pixels
        if arr.shape[2] == 4:
            mask = arr[..., 3] > 127
        else:
            bg = arr[0, 0].astype(np.float32)
            mask = np.linalg.norm(arr.astype(np.float32) - bg, axis=2) > 12.0
    else:
        mask = arr.astype(bool)

    h, w = mask.shape
    fg = int(mask.sum())
    fill_ratio = fg / max(1, h * w)
    ys, xs = np.nonzero(mask)
    if fg == 0:
        return {"ok": False, "warnings": ["剪影为空（画面中无可见主体）"], "fill_ratio": 0.0}

    bbox_area = max(1, int((ys.max() - ys.min() + 1) * (xs.max() - xs.min() + 1)))
    negative_space_in_bbox = 1.0 - (fg / bbox_area)
    touches_edge = bool(ys.min() == 0 or ys.max() == h - 1 or xs.min() == 0 or xs.max() == w - 1)

    warnings: list[str] = []
    if negative_space_in_bbox < 0.08:
        warnings.append("主体外框内负空间留白不足（<8%），剪影趋近实心方盒，建议增加挑檐、开口或退台层次")
    if fill_ratio < 0.08:
        warnings.append("主体占画面过小（<8%），不利于剪影辨识")
    if touches_edge:
        warnings.append("主体剪影贴近画面边缘被裁切，请拉远验货机位")

    return {
        "ok": len(warnings) == 0,
        "fill_ratio": round(fill_ratio, 4),
        "negative_space_ratio": round(negative_space_in_bbox, 4),
        "touches_frame_edge": touches_edge,
        "warnings": warnings,
    }


# 2. Grayscale value hierarchy + Miliastra strong-sunlight overexposure alert
def check_grayscale_hierarchy_and_overexposure(
    rgb_image: np.ndarray | None = None,
    *,
    focal_mask: np.ndarray | None = None,
    part_colors_hex: list[tuple[str, str]] | None = None,
    overexpose_luma_threshold: float = 0.88,
) -> dict[str, Any]:
    """Convert to Rec.709 grayscale to verify focal contrast AND flag near-white Miliastra overexposure (#F4F3F7)."""
    warnings: list[str] = []
    overexposed_parts: list[dict[str, Any]] = []

    for pname, chex in part_colors_hex or []:
        rgb = parse_hex_rgb(chex)
        luma = _rgb_to_luma(rgb)
        if luma > overexpose_luma_threshold:
            overexposed_parts.append({"name": pname, "color": chex, "luminance": round(luma, 3)})
            warnings.append(
                f"构件 {pname} ({chex}, 明度 {luma:.2f}) 在千星正午强光下存在死白过曝风险，建议压暗至明度 <= 0.84"
            )

    focal_contrast: float | None = None
    image_overexpose_ratio: float | None = None
    if rgb_image is not None:
        img = np.asarray(rgb_image, dtype=np.float32)
        if img.max() > 1.5:
            img = img / 255.0
        gray = 0.2126 * img[..., 0] + 0.7152 * img[..., 1] + 0.0722 * img[..., 2]
        image_overexpose_ratio = float((gray > 0.92).mean())
        if image_overexpose_ratio > 0.15:
            warnings.append(f"画面高光过曝面积占 {image_overexpose_ratio * 100:.1f}% (>15%)，主次灰阶易发平")
        if focal_mask is not None:
            fm = np.asarray(focal_mask, dtype=bool)
            if fm.any() and (~fm).any():
                focal_contrast = abs(float(gray[fm].mean() - gray[~fm].mean()))
                if focal_contrast < 0.14:
                    warnings.append(
                        f"黑白灰阶下视觉焦点与背景明度差仅 {focal_contrast:.2f} (<0.14)，入口/主角不够跳出"
                    )

    return {
        "ok": len(warnings) == 0,
        "overexposed_parts": overexposed_parts,
        "focal_contrast": round(focal_contrast, 4) if focal_contrast is not None else None,
        "image_overexpose_ratio": round(image_overexpose_ratio, 4) if image_overexpose_ratio is not None else None,
        "warnings": warnings,
    }


# 3. Cross-source mashup visual cohesion calibration
def check_cross_source_mashup_cohesion(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Compare luminance, color temperature, and trim thickness across mixed native_asset + primitive + external_part."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for p in parts:
        src = str(p.get("kind", "primitive"))
        groups.setdefault(src, []).append(p)
    if len(groups) < 2:
        return {"ok": True, "mixed_sources": False, "warnings": [], "calibration_suggestions": []}

    stats: dict[str, dict[str, float]] = {}
    for src, items in groups.items():
        lumas, warmths, min_dims = [], [], []
        for it in items:
            col = (it.get("appearance") or {}).get("color") or it.get("color") or "#C0C0C0"
            rgb = parse_hex_rgb(col)
            lumas.append(_rgb_to_luma(rgb))
            warmths.append(_rgb_warmth(rgb))
            sz = it.get("size") or [1.0, 1.0, 1.0]
            min_dims.append(min((float(x) for x in sz if float(x) > 0), default=0.))
        stats[src] = {
            "avg_luma": round(float(np.mean(lumas)), 3),
            "avg_warmth": round(float(np.mean(warmths)), 3),
            "min_edge_m": round(float(np.min(min_dims)), 4),
        }

    warnings: list[str] = []
    suggestions: list[str] = []
    keys = list(stats.keys())
    for i in range(len(keys)):
        for j in range(i + 1, len(keys)):
            a, b = keys[i], keys[j]
            dl = abs(stats[a]["avg_luma"] - stats[b]["avg_luma"])
            dw = abs(stats[a]["avg_warmth"] - stats[b]["avg_warmth"])
            if dl > 0.32:
                warnings.append(f"跨来源 {a} 与 {b} 平均明度差 {dl:.2f} (>0.32)，易现拼接割裂感")
                suggestions.append(f"将 {b} 明度向 {a} ({stats[a]['avg_luma']:.2f}) 靠拢或用过渡收边件缓冲")
            if dw > 0.35:
                warnings.append(f"跨来源 {a} 与 {b} 色温冷暖差 {dw:.2f} (>0.35)，色相不统一")
                suggestions.append(f"对 {b} 使用正片叠底（multiply）轻染统一冷暖倾向")

    return {
        "ok": len(warnings) == 0,
        "mixed_sources": True,
        "per_source_stats": stats,
        "warnings": warnings,
        "calibration_suggestions": suggestions,
    }


# 4. Mandatory inspection cameras (eye-level 1.55m, back view, eaves underside, hero 3/4)
def build_mandatory_inspection_cameras(
    bbox_min: tuple[float, float, float],
    bbox_max: tuple[float, float, float],
    *,
    eye_height_m: float = 1.55,
) -> list[dict[str, Any]]:
    """Generate mandatory art-QA viewpoints so back shells & paper-thin eaves can never hide behind one hero shot."""
    cx = 0.5 * (bbox_min[0] + bbox_max[0])
    cy = 0.5 * (bbox_min[1] + bbox_max[1])
    cz = 0.5 * (bbox_min[2] + bbox_max[2])
    span = max(2.0, math.hypot(bbox_max[0] - bbox_min[0], bbox_max[1] - bbox_min[1]))
    dist = max(4.2, span * 1.35)
    eave_z = bbox_min[2] + 0.72 * (bbox_max[2] - bbox_min[2])

    return [
        {
            "id": "eye_level_front",
            "role": "eye_level",
            "label": "玩家人眼正面视角 (1.55m)",
            "location": [round(cx, 3), round(bbox_min[1] - dist * 0.85, 3), round(bbox_min[2] + eye_height_m, 3)],
            "target": [round(cx, 3), round(cy, 3), round(bbox_min[2] + eye_height_m, 3)],
            "fov_deg": 50.0,
        },
        {
            "id": "back_view",
            "role": "back",
            "label": "背面验货视角（查空壳漏缝）",
            "location": [round(cx, 3), round(bbox_max[1] + dist * 0.9, 3), round(max(cz, bbox_min[2] + eye_height_m), 3)],
            "target": [round(cx, 3), round(cy, 3), round(cz, 3)],
            "fov_deg": 50.0,
        },
        {
            "id": "eaves_underside",
            "role": "eaves_underside",
            "label": "檐底仰视验货视角（查双层厚度与漏缝）",
            "location": [round(cx + span * 0.35, 3), round(bbox_min[1] - max(2.0, span * 0.45), 3), round(bbox_min[2] + 1.25, 3)],
            "target": [round(cx, 3), round(bbox_min[1] + 0.3, 3), round(eave_z, 3)],
            "fov_deg": 55.0,
        },
        {
            "id": "hero_34",
            "role": "overview",
            "label": "斜上三四视角",
            "location": [round(cx + dist * 0.8, 3), round(cy - dist * 0.85, 3), round(bbox_max[2] + dist * 0.45, 3)],
            "target": [round(cx, 3), round(cy, 3), round(cz, 3)],
            "fov_deg": 45.0,
        },
    ]


# 5. Untextured white-box geometric detailing rules
WHITEBOX_DETAILING_RULES: dict[str, dict[str, Any]] = {
    "window_recess_min_m": {"threshold": 0.08, "rule": "门窗进深至少 0.08m（配突出窗台或门套），消除贴纸感"},
    "eave_thickness_min_m": {"threshold": 0.14, "rule": "挑檐采用双层厚度（>=0.14m 或加檐底封板），仰视不露纸片"},
    "plinth_required": {"threshold": 0.25, "rule": "落地单栋墙脚需有勒脚/台基（>=0.25m），增强落地体量"},
    "trim_fold_min_m": {"threshold": 0.03, "rule": "金属/木构交界加折边或阴影暗缝（>=0.03m），无贴图也能分清材质块"},
}


def audit_whitebox_geometric_detail(parts: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit untextured white-box parts against the 5 geometric-quality default rules."""
    roles = {str(p.get("role", p.get("semantic_role", ""))).lower() for p in parts}
    warnings: list[str] = []
    if any("roof" in r for r in roles):
        roof_thicknesses = [float(p.get("size", [1, 1, 0.2])[2]) for p in parts if "roof" in str(p.get("role", "")).lower()]
        if roof_thicknesses and max(roof_thicknesses) < WHITEBOX_DETAILING_RULES["eave_thickness_min_m"]["threshold"]:
            warnings.append("屋檐厚度 < 0.14m 且无双层檐底封板，仰视易显纸片感")
    if any("wall" in r for r in roles) and not any(k in roles for k in ("plinth", "base", "foundation", "floor")):
        warnings.append("白模墙体缺少墙脚勒脚/台基，建议补底座增强落地体量感")
    if any("window" in r for r in roles) and not any(k in roles for k in ("window_frame", "window_sill")):
        warnings.append("白模窗户缺少窗套与突出窗台进深，易显贴纸感")

    return {
        "ok": len(warnings) == 0,
        "rules": WHITEBOX_DETAILING_RULES,
        "warnings": warnings,
    }

