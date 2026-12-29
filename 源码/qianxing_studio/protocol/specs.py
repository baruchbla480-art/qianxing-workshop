"""Miliastra 7.3.0 protocol dictionary, 11 primitive specs, measured primitive pivots, purpose lookup and scale-50 split.

Provenance & License:
- 11 primitive IDs and nominal unit sizes adapted from genshin-miliastra-mcp (MIT, commit 70470757d,
  src/scene/shapes.mjs; originally referencing qianxing-format-docs CC BY 4.0) and local miliastra_scene/schema.py.
- Right-triangle patch 20001925 real legs (1.3m x 2.7m -> 100/13, 100/27 at 0.1 parent scale) from
  miliastra-3d-model-to-gia (GPL-3.0, commit 29932424a, engine/convert/right-triangles.js).
- The local 7.3.0 GLBs, after removing their root translations, supersede both historic guesses.
- PRIMITIVE_DESCS copied from NahidaGIAStudio 59216889c06b backend/core/catalog.py, GPL-3.0.
- Reuse data and frame recipes from MiliastraTools 44db6abd01ac GPT2GIA_skill_Y_up_v2.4.0,
  references/primitive-recipes.md, GPL-3.0. The full article is next to this file.
- Derived from miliastra_studio/protocol/specs.py. Changes © 2026 千星工坊, GPL-3.0-or-later.
"""
from __future__ import annotations

import math
import re
from typing import Any

TARGET_GAME_VERSION = "7.3.0"
HOST_PREFAB_ID = 10005018
TRIANGLE_PATCH_PREFAB_ID = 20001925
LEGACY_TRIANGLE_PATCH_ID = 20002125
TRIANGLE_PATCH_REAL_LEGS = (1.3, 2.7)  # meters at world scale 1.0 (at host scale 0.1 -> 100/13 and 100/27)

MAX_DECORATIONS_PER_HOST = 999
MAX_SCALE_AXIS = 50.0  # Official Miliastra per-axis scale limit
MIN_SCALE_AXIS = 1e-4

# Historical metadata for importing earlier drafts. No profile selector or fallback at export.
TRI_PRISM_PROFILES: dict[str, dict[str, Any]] = {
    "M": {
        "name": "MCP 居中口径 (+Z 尖端)",
        "source": "genshin-miliastra-mcp 70470757d src/scene/shape-render.mjs",
        "game_apex_axis": "+Z",
        "blender_apex_axis": "+Y",
        "game_z_bounds": (-0.375, 0.375),
        "center_offset_game_z": 0.0,
        "calibrated_in_game": False,
    },
    "W": {
        "name": "疯狂世界偏移口径 (-Z 尖端)",
        "source": "miliastra-crazyworld-3d-modeling 058267536 scripts/scene_builder.py:295,796",
        "game_apex_axis": "-Z",
        "blender_apex_axis": "-Y",
        "game_z_bounds": (-0.5, 0.25),
        "center_offset_game_z": -0.125,
        "calibrated_in_game": False,
    },
}

_SQRT3_HALF = math.sqrt(3.0) / 2.0  # 0.8660254037844386
_PENT_WIDTH = 2.0 * 0.5 * math.sin(math.radians(72.0))  # 0.9510565162951535
_PENT_DEPTH = 0.5 * (1.0 + math.cos(math.radians(36.0)))  # 0.9045084971874737

# Official 11 Miliastra white-box primitives.
# unit_size_game = (X, Y_up, Z_fwd) in meters at local scale (1, 1, 1).
# unit_size_blender = (X, Y_fwd, Z_up) in meters at local scale (1, 1, 1).
PRIMITIVE_SPECS: dict[str, dict[str, Any]] = {
    "box": {
        "prefab_id": 10009001,
        "zh": "长方体",
        "category": "solid",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("cube", "square"),
    },
    "sphere": {
        "prefab_id": 10009002,
        "zh": "球体",
        "category": "solid",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("ball",),
    },
    "plane": {
        "prefab_id": 10009003,
        "zh": "平面",
        "category": "plane",
        "unit_size_game": (1.0, 0.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 0.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("quad",),
    },
    "tri_prism": {
        "prefab_id": 10009004,
        "zh": "三棱柱",
        "category": "solid",
        "unit_size_game": (_SQRT3_HALF, 1.0, 0.75),
        "unit_size_blender": (_SQRT3_HALF, 0.75, 1.0),
        "pivot": "section_centroid_mid_height",
        "calibrated_in_game": False,
        "aliases": ("prism", "triangular_prism", "wedge"),
    },
    "pent_prism": {
        "prefab_id": 10009005,
        "zh": "五棱柱",
        "category": "solid",
        "unit_size_game": (_PENT_WIDTH, 1.0, _PENT_DEPTH),
        "unit_size_blender": (_PENT_WIDTH, _PENT_DEPTH, 1.0),
        "pivot": "section_centroid_mid_height",
        "calibrated_in_game": False,
        "aliases": ("pentagonal_prism",),
    },
    "tri_pyramid": {
        "prefab_id": 10009006,
        "zh": "三棱锥",
        "category": "solid",
        "unit_size_game": (_SQRT3_HALF, 1.0, 0.75),
        "unit_size_blender": (_SQRT3_HALF, 0.75, 1.0),
        "pivot": "section_centroid_mid_height",
        "calibrated_in_game": False,
        "aliases": ("pyramid", "triangular_pyramid"),
    },
    "pent_pyramid": {
        "prefab_id": 10009007,
        "zh": "五棱锥",
        "category": "solid",
        "unit_size_game": (_PENT_WIDTH, 1.0, _PENT_DEPTH),
        "unit_size_blender": (_PENT_WIDTH, _PENT_DEPTH, 1.0),
        "pivot": "section_centroid_mid_height",
        "calibrated_in_game": False,
        "aliases": ("pentagonal_pyramid",),
    },
    "cylinder": {
        "prefab_id": 10009008,
        "zh": "圆柱",
        "category": "solid",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("cyl",),
    },
    "cone": {
        "prefab_id": 10009009,
        "zh": "圆锥",
        "category": "solid",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": (),
    },
    "wire_box": {
        "prefab_id": 10009010,
        "zh": "线框长方体",
        "category": "wireframe",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("wireframe_cube", "wireframe_box"),
    },
    "wire_cylinder": {
        "prefab_id": 10009011,
        "zh": "线框圆柱",
        "category": "wireframe",
        "unit_size_game": (1.0, 1.0, 1.0),
        "unit_size_blender": (1.0, 1.0, 1.0),
        "pivot": "bbox_center",
        "calibrated_in_game": False,
        "aliases": ("wireframe_cylinder",),
    },
}

PRIMITIVE_DESCS = {
    10009001: '可自由缩放调色的实心基础长方体，适合拼装建筑结构，平台或关闭模型可见作空气墙。',
    10009002: '可调色的基础实心球体，适合拼接圆顶，装饰球，灯球或抽象几何造型。',
    10009003: '可调色的基础单面薄片平面，适合铺设地面，水面示意面，海报牌或薄板隔断。',
    10009004: '可调色的三棱柱几何体，适合拼装斜屋顶，三角坡道，楔形装饰或折角结构。',
    10009005: '可调色的五棱柱几何体，适合搭建多边形立柱，塔基或装饰性棱柱构件。',
    10009006: '可调色的三棱锥几何体，适合拼装尖顶，尖刺障碍或装饰性角锥结构。',
    10009007: '可调色的五棱锥几何体，适合拼装多面尖顶塔帽，晶体尖端或装饰尖角。',
    10009008: '可调色的基础实心圆柱体，适合拼装立柱，圆台，管道或圆形基座。',
    10009009: '可调色的基础实心圆锥体，适合拼装圆锥屋顶，锥形路障，灯罩或尖塔顶。',
    10009010: '镂空线框长方体，仅显示边缘框架，适合作为范围示意框，辅助参考体或科幻线框装饰。',
    10009011: '镂空线框圆柱体，仅显示柱形边缘轮廓，适合作为触发范围参考或线框装饰结构。',
}
# Extra records are deliberately kept out of the eleven white-box choices.
TRIANGLE_PATCH_SPEC = {
    "name": "triangle_patch", "zh": "直角三角片", "prefab_id": TRIANGLE_PATCH_PREFAB_ID,
    "category": "patch", "unit_size_game": (0.1, 1.3, 2.7), "unit_size_blender": (0.1, 2.7, 1.3),
    "pivot": "right_angle", "bounds_min_blender": (-0.05, -2.7, 0.0),
    "bounds_max_blender": (0.05, 0.0, 1.3), "calibrated_in_game": False,
    "aliases": ("triangle", "三角片", "直角片", "right_triangle"),
    "description": "直角在支点，两腿沿游戏 +Y、−Z，用来补不规则面或拼斜楔。",
}
EMPTY_HOST_SPEC = {
    "name": "empty_host", "zh": "空宿主", "prefab_id": HOST_PREFAB_ID, "category": "host",
    "aliases": ("host", "empty_model", "空根", "空模型"), "calibrated_in_game": False,
    "description": "不可见的组合支点，挂装饰物用。",
}
EXTRA_SPECS = {item["name"]: item for item in (TRIANGLE_PATCH_SPEC, EMPTY_HOST_SPEC)}
PREFAB_ID_TO_PRIMITIVE = {spec["prefab_id"]: name for name, spec in PRIMITIVE_SPECS.items()}
_EXTRA_ALIASES = {
    "box": ("方块", "立方体", "盒", "盒子", "长方块", "cuboid"),
    "sphere": ("球", "圆球"), "plane": ("薄面",),
    "tri_prism": ("prism3", "三角柱"), "pent_prism": ("prism5", "五角柱"),
    "tri_pyramid": ("pyramid3", "三角锥"), "pent_pyramid": ("pyramid5", "五角锥"),
    "wire_box": ("wirebox", "线框盒", "线框立方体"), "wire_cylinder": ("wirecylinder", "线框圆柱体"),
    "cylinder": ("圆柱体",), "cone": ("圆锥体",),
}
_REUSE = {
    "box": ("薄板", "梁", "楼板", "地台", "空气墙", "隐形支撑"), "sphere": ("椭球", "圆顶", "装饰球", "灯球"),
    "plane": ("无厚度表面", "图案", "水面示意", "海报"), "tri_prism": ("楔形", "斜面", "屋面坡块", "折顶"),
    "pent_prism": ("多边柱", "塔身", "柱基"), "tri_pyramid": ("三角尖顶", "尖晶体", "三面帽"),
    "pent_pyramid": ("多面尖顶", "五角晶体", "尖塔"), "cylinder": ("柱", "轴", "滚筒", "圆盘", "椭圆盘"),
    "cone": ("圆锥顶", "灯罩", "尖端"), "wire_box": ("窗框", "牌框", "地面框", "护框", "展示笼"),
    "wire_cylinder": ("圆环", "椭圆环", "圆柱护罩"),
}
for _name, _spec in PRIMITIVE_SPECS.items():
    _spec["aliases"] += _EXTRA_ALIASES[_name]
    _spec["description"] = PRIMITIVE_DESCS[_spec["prefab_id"]]
    _spec["uses"] = _REUSE[_name]
    _sx, _sy, _sz = _spec["unit_size_blender"]
    _ymin = -_sy * .5
    if _spec["pivot"] == "section_centroid_mid_height":
        _spec["blender_apex_axis"] = "-Y"
        _spec["base_sides"] = 3 if _name.startswith("tri_") else 5
        _ymin = -.5
    _spec["bounds_min_blender"] = (-_sx * .5, _ymin, -_sz * .5)
    _spec["bounds_max_blender"] = (_sx * .5, _ymin + _sy, _sz * .5)
    if _name.endswith("pyramid") or _name == "cone":
        _spec["restriction"] = "尖端必须收束，不能当作可调上下半径的圆台。"
    if _spec["category"] == "wireframe":
        _spec["line_width"] = None
        _spec["restriction"] = "固有线粗未知，缩放只改外框。不能代替实心墙面、承重梁或碰撞体。"
    if _name == "plane":
        _spec["restriction"] = "只能改变平面大小，需要厚度请改用薄长方体。"


def _alias_key(value: str | int) -> str:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise KeyError(f"原件编号或名称无效 {value!r}")
    plain = re.sub(r"^白盒[·・]?", "", str(value).strip()).strip().casefold()
    return re.sub(r"[-_\s]+", "_", plain)


_ALIAS_TO_PRIMITIVE: dict[str, str] = {}
for _name, _spec in {**PRIMITIVE_SPECS, **EXTRA_SPECS}.items():
    for _al in (_name, _spec["zh"], _spec["prefab_id"], *_spec["aliases"]):
        _key = _alias_key(_al)
        if _key in _ALIAS_TO_PRIMITIVE and _ALIAS_TO_PRIMITIVE[_key] != _name:
            raise ValueError(f"原件别名冲突 {_al}")
        _ALIAS_TO_PRIMITIVE[_key] = _name


def get_primitive_spec(name_or_id: str | int, *, include_extra: bool = False) -> dict[str, Any]:
    """查询 11 种白模。include_extra 另允许空根和直角片。"""
    key = _ALIAS_TO_PRIMITIVE.get(_alias_key(name_or_id))
    if key in PRIMITIVE_SPECS:
        return {"name": key, **PRIMITIVE_SPECS[key]}
    if include_extra and key in EXTRA_SPECS:
        return dict(EXTRA_SPECS[key])
    raise KeyError(f"未知原件 {name_or_id!r}")


def primitive_id(name_or_id: str | int, *, include_extra: bool = False) -> int:
    return get_primitive_spec(name_or_id, include_extra=include_extra)["prefab_id"]


def wireframe_recipe(shape: str, width: float, height: float, depth: float, *, plane: str = "XY") -> dict[str, Any]:
    """One wireframe asset in native Y-up coordinates. Depth is separation, never line thickness."""
    if any(isinstance(v, bool) or not isinstance(v, (float, int)) or not math.isfinite(v) or v <= 0
           for v in (width, height, depth)):
        raise ValueError("外框尺寸与压扁间距必须是有限正数")
    plane = plane.upper()
    if plane not in ("XY", "XZ", "YZ"):
        raise ValueError("平面请选择游戏坐标 XY、XZ、YZ")
    rotation = (0, 0, 0)
    if shape in ("圆环", "椭圆环", "ring", "ellipse"):
        if shape in ("圆环", "ring") and width != height:
            raise ValueError("两径不同请使用椭圆环")
        pid = primitive_id("wire_cylinder")
        rotation = {"XY": (90, 0, 0), "XZ": (0, 0, 0), "YZ": (0, 0, 90)}[plane]
        scale = (height, depth, width) if plane == "YZ" else (width, depth, height)
    elif shape in ("窗框", "牌框", "地面框", "矩形框", "frame"):
        if shape == "地面框":
            plane = "XZ"
        pid = primitive_id("wire_box")
        scale = {"XY": (width, height, depth), "XZ": (width, depth, height), "YZ": (depth, height, width)}[plane]
    else:
        raise ValueError("未知单件线框用法")
    return {"template_id": pid, "rotation": rotation, "scale": scale}


def primitive_local_scale_from_size_blender(
    shape: str,
    target_size_blender: tuple[float, float, float],
    *,
    parent_scale_blender: tuple[float, float, float] = (1.0, 1.0, 1.0),
) -> tuple[float, float, float]:
    """Compute exact local scale in Blender axes without the broken /0.075 bug."""
    spec = get_primitive_spec(shape, include_extra=True)
    if spec["category"] == "host":
        raise ValueError("空宿主没有尺寸")
    unit = spec["unit_size_blender"]
    if (len(target_size_blender) != 3 or len(parent_scale_blender) != 3
            or not all(math.isfinite(v) and not isinstance(v, bool) for v in (*target_size_blender, *parent_scale_blender))):
        raise ValueError("尺寸和父级倍率须为三轴有限数值")
    for dimension, unit_value in zip(target_size_blender, unit):
        if unit_value == 0.0 and dimension != 0.0:
            raise ValueError("平面没有厚度，要厚度请改用薄长方体")
        if unit_value != 0.0 and dimension <= 0.0:
            raise ValueError("原件尺寸须为正数")
    out: list[float] = []
    for axis in range(3):
        u = float(unit[axis])
        ps = float(parent_scale_blender[axis])
        if abs(ps) < 1e-12:
            raise ValueError(f"Parent scale axis {axis} is zero")
        if u == 0.0:
            # Plane has zero thickness on Blender Z; keep scale 1.0
            out.append(1.0 / abs(ps))
        else:
            out.append(float(target_size_blender[axis]) / (u * abs(ps)))
    return (out[0], out[1], out[2])


def plan_scale50_splits(
    local_scale: tuple[float, float, float],
    *,
    max_axis: float = MAX_SCALE_AXIS,
) -> tuple[int, int, int]:
    """Return how many tiles (nx, ny, nz) are needed so each piece stays <= max_axis per axis."""
    if len(local_scale) != 3 or not all(math.isfinite(v) and v != 0 for v in local_scale) or not math.isfinite(max_axis) or max_axis <= 0:
        raise ValueError("切分倍数与上限无效")
    counts: list[int] = []
    for s in local_scale:
        mag = abs(float(s))
        if mag <= max_axis + 1e-6:
            counts.append(1)
        else:
            counts.append(max(1, int(math.ceil(mag / max_axis))))
    return (counts[0], counts[1], counts[2])


def split_box_for_scale50(
    center_blender: tuple[float, float, float],
    size_blender: tuple[float, float, float],
    *,
    parent_scale_blender: tuple[float, float, float] = (1.0, 1.0, 1.0),
    max_axis: float = MAX_SCALE_AXIS,
) -> list[tuple[tuple[float, float, float], tuple[float, float, float]]]:
    """Split an axis-aligned box into sub-boxes when its Miliastra local scale would exceed 50."""
    local_scale = primitive_local_scale_from_size_blender("box", size_blender, parent_scale_blender=parent_scale_blender)
    nx, ny, nz = plan_scale50_splits(local_scale, max_axis=max_axis)
    if (nx, ny, nz) == (1, 1, 1):
        return [(center_blender, size_blender)]
    sx, sy, sz = size_blender[0] / nx, size_blender[1] / ny, size_blender[2] / nz
    cx0 = center_blender[0] - size_blender[0] * 0.5 + sx * 0.5
    cy0 = center_blender[1] - size_blender[1] * 0.5 + sy * 0.5
    cz0 = center_blender[2] - size_blender[2] * 0.5 + sz * 0.5
    parts: list[tuple[tuple[float, float, float], tuple[float, float, float]]] = []
    for ix in range(nx):
        for iy in range(ny):
            for iz in range(nz):
                parts.append(((cx0 + ix * sx, cy0 + iy * sy, cz0 + iz * sz), (sx, sy, sz)))
    return parts


# These rows describe formats, not a test result or a blanket claim of support.
CAPABILITY_TRUTH_TABLE = [
    {"id": name, "capability": record["zh"], "template_id": record["prefab_id"],
     "unit_size_game": record.get("unit_size_game"), "in_game_status": "没在游戏里看过"}
    for name, record in {**PRIMITIVE_SPECS, **EXTRA_SPECS}.items()
]


def render_truth_table_markdown() -> str:
    lines = ["|原件|编号|游戏轴尺寸（米）|实机|", "|---|---|---|---|"]
    for row in CAPABILITY_TRUTH_TABLE:
        lines.append(f"|{row['capability']}|{row['template_id']}|{row['unit_size_game'] or '无'}|{row['in_game_status']}|")
    return "\n".join(lines)
