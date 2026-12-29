# 自家 441f40d · miliastra_scene/parametric.py，旧格式兼容。坐标与颜色读取共用正式协议。
"""Deterministic parametric compiler: semantic scene objects -> concrete CompiledPart list.

Supports:
  - box, primitive (11 official white-box shapes)
  - wall_opening (exact wall width preservation, centered/offset door, automatic side window shifting & feasibility validation)
  - stairs (derived from total_height, available_depth, target_riser; flush top landing)
  - repeat (array with stable per-item part IDs and per-item overrides)
  - native_asset (backed by measured asset catalog metadata; flags proxy vs measured honestly)
  - template_instance (shared template with per-instance overrides & locked fields)
  - group, terrain_surface
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ....protocol.math3d import compose_native_matrix as compose_trs, decompose_native_trs as decompose_trs, vec3
from .schema import (
    PREFAB_ID_TO_SHAPE,
    PRIMITIVE_SPECS,
    SchemaError,
    normalize_appearance,
    normalize_window_side,
    validate_scene_doc,
)


class ParametricConstraintError(ValueError):
    """Raised when requested parametric geometry is infeasible (never silently distorts neighbors)."""

    def __init__(self, message: str, *, object_id: str, feasible_range: dict[str, Any] | None = None):
        super().__init__(message)
        self.object_id = object_id
        self.feasible_range = feasible_range or {}


@dataclass
class CompiledPart:
    part_id: str
    owner_id: str
    root_object_id: str
    owner_name: str
    name: str
    prefab_id: int
    shape: str
    local_matrix: np.ndarray
    world_matrix: np.ndarray
    position: tuple[float, float, float]
    rotation: tuple[float, float, float]
    scale: tuple[float, float, float]
    unit_size: tuple[float, float, float]
    appearance: dict[str, Any]
    collision: dict[str, bool]
    collision_source: str  # "primitive_exact" | "measured_bbox" | "proxy_unverified" | "visual_only"
    semantic_role: str
    ground_mode: str  # "ground" | "surface" | "hanging" | "embedded" | "level_base"
    management: str
    is_static: bool = True
    template_id: str | None = None
    export_group: str | None = None
    is_proxy: bool = False
    asset_confidence: str = "primitive_exact"
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def world_size(self) -> tuple[float, float, float]:
        return (
            self.scale[0] * self.unit_size[0],
            self.scale[1] * self.unit_size[1],
            self.scale[2] * self.unit_size[2],
        )

    def to_export_entity(self, entity_id: int, *, parent_gia_id: int | None = None) -> dict[str, Any]:
        return {
            "entity_id": entity_id,
            "name": self.name,
            "prefab_id": self.prefab_id,
            "shell_id": 1402,
            "variant": 0,
            "gia_parent_id": parent_gia_id,
            "position": {"x": self.position[0], "y": self.position[1], "z": self.position[2]},
            "rotation": {"x": self.rotation[0], "y": self.rotation[1], "z": self.rotation[2]},
            "scale": {"x": self.scale[0], "y": self.scale[1], "z": self.scale[2]},
            "collision": {
                "is_active": bool(self.collision.get("is_active", True)),
                "penetrable": bool(self.collision.get("penetrable", False)),
            },
            "unit": {"is_static": bool(self.is_static)},
            "visibility": {"model_visible": True},
            "display": {"display_type": 0},
            "appearance": {
                "custom_color_enabled": bool(self.appearance["custom_color_enabled"]),
                "override_decor_color": bool(self.appearance["override_decor_color"]),
                "color_argb": int(self.appearance["color_argb"]),
                "opacity": float(self.appearance["opacity"]),
                "color_rgb": int(self.appearance["color_rgb"]),
                "blend_mode": int(self.appearance["blend_mode"]),
                "custom_material_enabled": bool(self.appearance["custom_material_enabled"]),
                "override_decor_material": bool(self.appearance["override_decor_material"]),
                "fill_material": self.appearance["fill_material"],
            },
            "source_part_id": self.part_id,
            "source_owner_id": self.owner_id,
        }


@dataclass
class TerrainSurface:
    object_id: str
    name: str
    world_matrix: np.ndarray
    inv_world_matrix: np.ndarray
    width: float
    depth: float
    slope_x: float  # dy / dx
    slope_z: float  # dy / dz
    base_y: float
    thickness: float

    def sample_height(self, wx: float, wz: float) -> float | None:
        """Return world Y of the surface at (wx, wz), or None if outside footprint."""
        local = self.inv_world_matrix @ np.array([wx, 0.0, wz, 1.0], dtype=np.float64)
        lx, lz = float(local[0]), float(local[2])
        if abs(lx) <= self.width * 0.5 + 1e-6 and abs(lz) <= self.depth * 0.5 + 1e-6:
            ly = self.base_y + self.slope_x * lx + self.slope_z * lz
            world_pt = self.world_matrix @ np.array([lx, ly, lz, 1.0], dtype=np.float64)
            return float(world_pt[1])
        return None


@dataclass
class CompiledScene:
    project_id: str
    name: str
    revision: int
    parts: list[CompiledPart]
    parts_by_id: dict[str, CompiledPart]
    parts_by_owner: dict[str, list[CompiledPart]]
    object_world_matrices: dict[str, np.ndarray]
    terrains: list[TerrainSurface]
    openings: list[dict[str, Any]]  # compiled door/window clearances for audit & verification
    warnings: list[str]
    object_parents: dict[str, str | None] = field(default_factory=dict)
    lineage_id: str = ""


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _make_part(
    *,
    part_id: str,
    owner_id: str,
    root_object_id: str,
    owner_name: str,
    name: str,
    prefab_id: int,
    shape: str,
    parent_world: np.ndarray,
    local_pos: tuple[float, float, float],
    local_rot: tuple[float, float, float],
    local_scale: tuple[float, float, float],
    unit_size: tuple[float, float, float],
    appearance: dict[str, Any],
    collision: dict[str, bool],
    collision_source: str,
    semantic_role: str,
    ground_mode: str,
    management: str,
    is_static: bool = True,
    template_id: str | None = None,
    export_group: str | None = None,
    is_proxy: bool = False,
    asset_confidence: str = "primitive_exact",
    metadata: dict[str, Any] | None = None,
) -> CompiledPart:
    local_mat = compose_trs(local_pos, local_rot, local_scale)
    world_mat = parent_world @ local_mat
    wpos, wrot, wscl = decompose_trs(world_mat)
    return CompiledPart(
        part_id=part_id,
        owner_id=owner_id,
        root_object_id=root_object_id,
        owner_name=owner_name,
        name=name,
        prefab_id=prefab_id,
        shape=shape,
        local_matrix=local_mat,
        world_matrix=world_mat,
        position=wpos,
        rotation=wrot,
        scale=wscl,
        unit_size=unit_size,
        appearance=appearance,
        collision=collision,
        collision_source=collision_source,
        semantic_role=semantic_role,
        ground_mode=ground_mode,
        management=management,
        is_static=is_static,
        template_id=template_id,
        export_group=export_group,
        is_proxy=is_proxy,
        asset_confidence=asset_confidence,
        metadata=dict(metadata or {}),
    )


def _collision_from_params(params: dict[str, Any], default_active: bool = True, default_climb: bool = False) -> dict[str, bool]:
    col = params.get("collision")
    if isinstance(col, bool):
        return {"is_active": col, "penetrable": bool(params.get("climbable", default_climb))}
    if isinstance(col, dict):
        return {
            "is_active": bool(col.get("is_active", default_active)),
            "penetrable": bool(col.get("penetrable", params.get("climbable", default_climb))),
        }
    return {"is_active": default_active, "penetrable": bool(params.get("climbable", default_climb))}


def _compile_box_or_primitive(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
) -> list[CompiledPart]:
    params = obj.get("params", {})
    kind = obj["kind"]
    shape = "box" if kind == "box" else params.get("shape", "box")
    spec = PRIMITIVE_SPECS[shape]
    unit_size = spec["unit_size"]
    size = params.get("size")
    if size is not None:
        sx, sy, sz = float(size[0]), float(size[1]), float(size[2])
        local_scale = (
            sx / unit_size[0] if unit_size[0] > 0 else sx,
            sy / unit_size[1] if unit_size[1] > 0 else 1.0,
            sz / unit_size[2] if unit_size[2] > 0 else sz,
        )
        eff_h = sy
    else:
        local_scale = (1.0, 1.0, 1.0)
        eff_h = unit_size[1]

    anchor = params.get("anchor", "bottom_center")
    local_y = eff_h * 0.5 if anchor == "bottom_center" else 0.0
    pid = f"{part_prefix}.body"
    ov = part_overrides.get("body", {})
    app_raw = _deep_merge(params.get("appearance") or {}, ov.get("appearance") or {})
    if "color" in ov:
        app_raw["color"] = ov["color"]
    elif "color" in params and "color" not in app_raw:
        app_raw["color"] = params["color"]
    app = normalize_appearance(app_raw, fallback_color="#C8C2B8")
    col = _collision_from_params(params, default_active=True)
    role = params.get("semantic_role", "structure")
    ground_mode = obj.get("relations", {}).get("ground_mode", "ground" if role == "ground" else "surface")
    return [
        _make_part(
            part_id=pid,
            owner_id=owner_id,
            root_object_id=root_id,
            owner_name=obj.get("name", owner_id),
            name=f"{obj.get('name', owner_id)}",
            prefab_id=spec["prefab_id"],
            shape=shape,
            parent_world=world_mat,
            local_pos=(0.0, local_y, 0.0),
            local_rot=(0.0, 0.0, 0.0),
            local_scale=local_scale,
            unit_size=unit_size,
            appearance=app,
            collision=col,
            collision_source="primitive_exact" if col["is_active"] else "visual_only",
            semantic_role=role,
            ground_mode=ground_mode,
            management=obj.get("management", "generated"),
            is_static=bool(params.get("is_static", True)),
            template_id=template_id,
            export_group=params.get("export_group"),
            asset_confidence="primitive_exact" if spec["pivot_calibrated"] else "primitive_uncalibrated_pivot",
            metadata={"anchor": anchor, "pivot_note": spec.get("pivot_note")},
        )
    ]


def _compile_wall_opening(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
    openings_out: list[dict[str, Any]],
) -> list[CompiledPart]:
    """Parametric wall with main door opening and optional auto-shifting side windows.

    Invariants:
      - Total wall width W, wall height H, wall top elevation, and door center X remain unchanged
        when opening_width changes.
      - Side windows stay within wall bays and automatically shift outward to keep min_gap from door.
      - Infeasible parameters raise ParametricConstraintError with exact feasible bounds.
    """
    params = obj.get("params", {})
    W = float(params["width"])
    H = float(params["height"])
    T = float(params["thickness"])
    ow = float(params.get("opening_width", 1.2))
    oh = float(params.get("opening_height", 2.2))
    ox = float(params.get("opening_offset_x", 0.0))
    osill = float(params.get("sill_height", 0.0))
    min_pier = float(params.get("min_pier_width", 0.20))
    add_frame = bool(params.get("add_frame", True))
    frame_w = float(params.get("frame_width", 0.08))
    frame_d = float(params.get("frame_depth", T + 0.06))

    if ow <= 0 or oh <= 0 or osill < 0:
        raise ParametricConstraintError(
            f"Wall {owner_id!r} opening dimensions must be positive (sill >= 0)",
            object_id=owner_id,
        )
    if osill + oh > H - 0.15:
        raise ParametricConstraintError(
            f"Wall {owner_id!r} opening top ({osill + oh:.3f}m) exceeds feasible height (max {H - 0.15:.3f}m for wall height {H:.3f}m)",
            object_id=owner_id,
            feasible_range={"max_opening_height": round(H - 0.15 - osill, 4)},
        )

    door_l = ox - ow * 0.5
    door_r = ox + ow * 0.5
    max_ow_for_center = 2.0 * min(W * 0.5 - min_pier + ox, W * 0.5 - min_pier - ox)
    if door_l < -W * 0.5 + min_pier - 1e-9 or door_r > W * 0.5 - min_pier + 1e-9:
        raise ParametricConstraintError(
            f"Wall {owner_id!r} door width {ow:.3f}m at center {ox:.3f}m exceeds wall width {W:.3f}m "
            f"(requires >= {min_pier:.2f}m piers; max door width at this center is {max(0.0, max_ow_for_center):.3f}m)",
            object_id=owner_id,
            feasible_range={"min_opening_width": 0.4, "max_opening_width": round(max(0.0, max_ow_for_center), 4)},
        )

    # Resolve optional side windows cleanly without overlap or moving external buildings.
    raw_windows = list(params.get("windows", []))
    openings: list[dict[str, Any]] = [
        {
            "id": "door",
            "kind": "door",
            "left": door_l,
            "right": door_r,
            "center_x": ox,
            "width": ow,
            "sill": osill,
            "top": osill + oh,
            "height": oh,
        }
    ]
    left_bay_limit = -W * 0.5
    right_bay_limit = W * 0.5

    left_windows: list[dict[str, Any]] = []
    right_windows: list[dict[str, Any]] = []
    for w in raw_windows:
        inferred_side = "right" if float(w.get("offset_x", 1.0)) >= ox else "left"
        eff_side = normalize_window_side(w.get("side"), default_side=inferred_side, object_id=owner_id)
        if eff_side == "left":
            left_windows.append(w)
        else:
            right_windows.append(w)

    # Place right-side windows from near-door outward
    cursor_r = door_r
    for idx, win in enumerate(sorted(right_windows, key=lambda x: float(x.get("offset_x", 999.0)))):
        wid = str(win.get("id", f"win_r{idx + 1}"))
        ww = float(win["width"])
        wh = float(win["height"])
        wsill = float(win.get("sill_height", 0.95))
        min_gap = float(win.get("min_gap", 0.30))
        edge_margin = float(win.get("min_edge_margin", min_pier))
        if ww <= 0 or wh <= 0 or wsill < 0.05 or wsill + wh > H - 0.15:
            raise ParametricConstraintError(
                f"Wall {owner_id!r} window {wid!r} vertical range [{wsill:.2f}, {wsill + wh:.2f}] invalid for wall height {H:.2f}m",
                object_id=owner_id,
            )
        preferred_cx = float(win.get("offset_x", cursor_r + min_gap + ww * 0.5))
        min_cx = cursor_r + min_gap + ww * 0.5
        max_cx = right_bay_limit - edge_margin - ww * 0.5
        if min_cx > max_cx + 1e-9:
            avail = max(0.0, (right_bay_limit - edge_margin) - (cursor_r + min_gap))
            max_door_with_win = 2.0 * ((right_bay_limit - edge_margin - ww - min_gap) - ox)
            raise ParametricConstraintError(
                f"Wall {owner_id!r} right window {wid!r} (width {ww:.2f}m) cannot fit in remaining right bay "
                f"({avail:.3f}m available after door width {ow:.2f}m + gap {min_gap:.2f}m + edge {edge_margin:.2f}m); "
                f"max door width preserving this window is {max(0.0, max_door_with_win):.3f}m",
                object_id=owner_id,
                feasible_range={
                    "available_right_bay": round(avail, 4),
                    "max_opening_width_with_windows": round(max(0.0, max_door_with_win), 4),
                },
            )
        actual_cx = min(max(preferred_cx, min_cx), max_cx)
        wl, wr = actual_cx - ww * 0.5, actual_cx + ww * 0.5
        shifted = abs(actual_cx - preferred_cx) > 1e-5
        openings.append({
            "id": wid,
            "kind": "window",
            "left": wl,
            "right": wr,
            "center_x": actual_cx,
            "preferred_center_x": preferred_cx,
            "shifted": shifted,
            "shift_dx": actual_cx - preferred_cx,
            "width": ww,
            "sill": wsill,
            "top": wsill + wh,
            "height": wh,
        })
        cursor_r = wr

    # Place left-side windows from near-door outward
    cursor_l = door_l
    for idx, win in enumerate(sorted(left_windows, key=lambda x: -float(x.get("offset_x", -999.0)))):
        wid = str(win.get("id", f"win_l{idx + 1}"))
        ww = float(win["width"])
        wh = float(win["height"])
        wsill = float(win.get("sill_height", 0.95))
        min_gap = float(win.get("min_gap", 0.30))
        edge_margin = float(win.get("min_edge_margin", min_pier))
        if ww <= 0 or wh <= 0 or wsill < 0.05 or wsill + wh > H - 0.15:
            raise ParametricConstraintError(
                f"Wall {owner_id!r} window {wid!r} vertical range [{wsill:.2f}, {wsill + wh:.2f}] invalid for wall height {H:.2f}m",
                object_id=owner_id,
            )
        preferred_cx = float(win.get("offset_x", cursor_l - min_gap - ww * 0.5))
        max_cx = cursor_l - min_gap - ww * 0.5
        min_cx = left_bay_limit + edge_margin + ww * 0.5
        if min_cx > max_cx + 1e-9:
            avail = max(0.0, (cursor_l - min_gap) - (left_bay_limit + edge_margin))
            max_door_with_win = 2.0 * (ox - (left_bay_limit + edge_margin + ww + min_gap))
            raise ParametricConstraintError(
                f"Wall {owner_id!r} left window {wid!r} (width {ww:.2f}m) cannot fit in remaining left bay "
                f"({avail:.3f}m available after door width {ow:.2f}m + gap {min_gap:.2f}m + edge {edge_margin:.2f}m); "
                f"max door width preserving this window is {max(0.0, max_door_with_win):.3f}m",
                object_id=owner_id,
                feasible_range={
                    "available_left_bay": round(avail, 4),
                    "max_opening_width_with_windows": round(max(0.0, max_door_with_win), 4),
                },
            )
        actual_cx = min(max(preferred_cx, min_cx), max_cx)
        wl, wr = actual_cx - ww * 0.5, actual_cx + ww * 0.5
        shifted = abs(actual_cx - preferred_cx) > 1e-5
        openings.append({
            "id": wid,
            "kind": "window",
            "left": wl,
            "right": wr,
            "center_x": actual_cx,
            "preferred_center_x": preferred_cx,
            "shifted": shifted,
            "shift_dx": actual_cx - preferred_cx,
            "width": ww,
            "sill": wsill,
            "top": wsill + wh,
            "height": wh,
        })
        cursor_l = wl

    openings.sort(key=lambda o: o["left"])

    wall_app = normalize_appearance(params.get("appearance"), fallback_color=params.get("color", "#D9D2C5"))
    frame_app = normalize_appearance(
        params.get("frame_appearance"),
        fallback_color=params.get("frame_color", "#6E5440"),
    )
    col = _collision_from_params(params, default_active=True)
    mgmt = obj.get("management", "generated")
    owner_name = obj.get("name", owner_id)
    is_static = bool(params.get("is_static", True))
    export_group = params.get("export_group")
    ground_mode = obj.get("relations", {}).get("ground_mode", "surface")

    parts: list[CompiledPart] = []

    def add_wall_box(sub_id: str, label: str, x0: float, x1: float, y0: float, y1: float, thickness: float, app: dict[str, Any], role: str = "wall", gmode: str | None = None, z_offset: float = 0.0, col_override: dict[str, bool] | None = None):
        w_seg = x1 - x0
        h_seg = y1 - y0
        if w_seg <= 1e-5 or h_seg <= 1e-5:
            return
        ov = part_overrides.get(sub_id, {})
        eff_app = normalize_appearance(_deep_merge(app, ov.get("appearance", {})), fallback_color=ov.get("color", app["color"])) if ov else app
        eff_col = col_override if col_override is not None else col
        parts.append(
            _make_part(
                part_id=f"{part_prefix}.{sub_id}",
                owner_id=owner_id,
                root_object_id=root_id,
                owner_name=owner_name,
                name=f"{owner_name}_{label}",
                prefab_id=10009001,
                shape="box",
                parent_world=world_mat,
                local_pos=((x0 + x1) * 0.5, (y0 + y1) * 0.5, z_offset),
                local_rot=(0.0, 0.0, 0.0),
                local_scale=(w_seg, h_seg, thickness),
                unit_size=(1.0, 1.0, 1.0),
                appearance=eff_app,
                collision=eff_col,
                collision_source="primitive_exact" if eff_col["is_active"] else "visual_only",
                semantic_role=role,
                ground_mode=gmode if gmode is not None else ("embedded" if y0 > 1e-4 else ground_mode),
                management=mgmt,
                is_static=is_static,
                template_id=template_id,
                export_group=export_group,
                metadata={"sub_id": sub_id, "x_span": [round(x0, 6), round(x1, 6)], "y_span": [round(y0, 6), round(y1, 6)]},
            )
        )

    # Exact non-overlapping horizontal partitioning: solid piers + sills + lintels
    x_cursor = -W * 0.5
    pier_idx = 0
    for op in openings:
        if op["left"] > x_cursor + 1e-5:
            pier_name = "left_wall" if pier_idx == 0 else (f"pier_{pier_idx}")
            add_wall_box(pier_name, pier_name, x_cursor, op["left"], 0.0, H, T, wall_app, role="wall", gmode=ground_mode)
            pier_idx += 1
        # Sill below opening (if sill > 0)
        if op["sill"] > 1e-5:
            add_wall_box(f"{op['id']}_sill", f"{op['id']}_sill", op["left"], op["right"], 0.0, op["sill"], T, wall_app, role="wall", gmode=ground_mode)
        # Lintel above opening
        if H - op["top"] > 1e-5:
            add_wall_box(f"{op['id']}_lintel", f"{op['id']}_lintel", op["left"], op["right"], op["top"], H, T, wall_app, role="wall", gmode="embedded")

        # Structural recess trim frame (slightly proud of wall face to avoid Z-fighting!)
        if add_frame:
            fw = min(frame_w, op["width"] * 0.15)
            # Frame jambs sit INSIDE opening width by fw, proud in Z (frame_d > T) -> zero coplanar overlap with piers!
            frame_col = {"is_active": False, "penetrable": False}
            add_wall_box(f"{op['id']}_frame_l", f"{op['id']}_frame_l", op["left"], op["left"] + fw, op["sill"], op["top"], frame_d, frame_app, role="opening_frame", gmode="embedded", col_override=frame_col)
            add_wall_box(f"{op['id']}_frame_r", f"{op['id']}_frame_r", op["right"] - fw, op["right"], op["sill"], op["top"], frame_d, frame_app, role="opening_frame", gmode="embedded", col_override=frame_col)
            add_wall_box(f"{op['id']}_frame_top", f"{op['id']}_frame_top", op["left"] + fw, op["right"] - fw, op["top"] - fw, op["top"], frame_d, frame_app, role="opening_frame", gmode="embedded", col_override=frame_col)
            if op["kind"] == "window":
                add_wall_box(f"{op['id']}_frame_bot", f"{op['id']}_frame_bot", op["left"] + fw, op["right"] - fw, op["sill"], op["sill"] + fw, frame_d + 0.04, frame_app, role="opening_frame", gmode="embedded", col_override=frame_col)

        # Record compiled opening clearance in BOTH local & world-scaled dimensions for walkability audit!
        local_clear_w = op["width"] - (2.0 * min(frame_w, op["width"] * 0.15) if add_frame else 0.0)
        local_clear_h = op["height"] - (min(frame_w, op["width"] * 0.15) if add_frame else 0.0)
        wsx = float(np.linalg.norm(world_mat[:3, 0]))
        wsy = float(np.linalg.norm(world_mat[:3, 1]))
        wsz = float(np.linalg.norm(world_mat[:3, 2]))
        openings_out.append({
            "owner_id": owner_id,
            "wall_part_prefix": part_prefix,
            "opening_id": op["id"],
            "kind": op["kind"],
            "local_center": [op["center_x"], op["sill"] + op["height"] * 0.5, 0.0],
            "nominal_width": op["width"] * wsx,
            "nominal_height": op["height"] * wsy,
            "clear_width": local_clear_w * wsx,
            "clear_height": local_clear_h * wsy,
            "sill": op["sill"] * wsy,
            "local_clear_width": local_clear_w,
            "local_clear_height": local_clear_h,
            "local_sill": op["sill"],
            "world_scale": [round(wsx, 6), round(wsy, 6), round(wsz, 6)],
            "shifted": op.get("shifted", False),
            "shift_dx": op.get("shift_dx", 0.0),
            "wall_thickness": T,
            "world_matrix": world_mat,
        })
        x_cursor = op["right"]

    if x_cursor < W * 0.5 - 1e-5:
        right_name = "right_wall"
        add_wall_box(right_name, right_name, x_cursor, W * 0.5, 0.0, H, T, wall_app, role="wall", gmode=ground_mode)

    return parts


def _compile_stairs(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
) -> list[CompiledPart]:
    """Parametric stairs derived from total_height, available_depth, and target_riser.

    Top step surface is guaranteed flush with total_height!
    Steps ascend along +Z from z=0 to z=available_depth (bottom at y=0, top landing at y=total_height).
    """
    params = obj.get("params", {})
    width = float(params["width"])
    total_h = float(params["total_height"])
    avail_d = float(params["available_depth"])
    target_riser = float(params.get("target_riser", 0.18))
    min_tread = float(params.get("min_tread", 0.24))
    solid_under = bool(params.get("solid_under", True))

    if target_riser <= 0.04 or target_riser > 0.35:
        raise ParametricConstraintError(
            f"Stairs {owner_id!r} target_riser {target_riser}m out of reasonable range [0.05, 0.35]",
            object_id=owner_id,
        )
    step_count = max(1, int(round(total_h / target_riser)))
    tread = avail_d / step_count
    if tread < min_tread - 1e-6:
        max_steps = max(1, int(math.floor(avail_d / min_tread)))
        step_count = max_steps
        tread = avail_d / step_count
    riser = total_h / step_count
    if riser > 0.35:
        raise ParametricConstraintError(
            f"Stairs {owner_id!r} cannot climb {total_h:.2f}m in depth {avail_d:.2f}m with tread >= {min_tread:.2f}m (computed riser {riser:.3f}m > 0.35m)",
            object_id=owner_id,
            feasible_range={"min_available_depth": round(math.ceil(total_h / 0.22) * min_tread, 3)},
        )

    app = normalize_appearance(params.get("appearance"), fallback_color=params.get("color", "#B8B0A2"))
    col = _collision_from_params(params, default_active=True)
    mgmt = obj.get("management", "generated")
    owner_name = obj.get("name", owner_id)
    is_static = bool(params.get("is_static", True))
    export_group = params.get("export_group")
    ground_mode = obj.get("relations", {}).get("ground_mode", "surface")

    parts: list[CompiledPart] = []
    wsy = float(np.linalg.norm(world_mat[:3, 1]))
    wsz = float(np.linalg.norm(world_mat[:3, 2]))
    world_riser = riser * wsy
    world_tread = tread * wsz
    for i in range(step_count):
        step_top = (i + 1) * riser
        step_h = step_top if solid_under else riser
        step_cy = step_h * 0.5 if solid_under else (step_top - riser * 0.5)
        step_cz = (i + 0.5) * tread
        sub_id = f"step_{i + 1:02d}"
        ov = part_overrides.get(sub_id, {})
        eff_app = normalize_appearance(_deep_merge(app, ov.get("appearance", {})), fallback_color=ov.get("color", app["color"])) if ov else app
        parts.append(
            _make_part(
                part_id=f"{part_prefix}.{sub_id}",
                owner_id=owner_id,
                root_object_id=root_id,
                owner_name=owner_name,
                name=f"{owner_name}_{sub_id}",
                prefab_id=10009001,
                shape="box",
                parent_world=world_mat,
                local_pos=(0.0, step_cy, step_cz),
                local_rot=(0.0, 0.0, 0.0),
                local_scale=(width, step_h, tread),
                unit_size=(1.0, 1.0, 1.0),
                appearance=eff_app,
                collision=col,
                collision_source="primitive_exact" if col["is_active"] else "visual_only",
                semantic_role="stairs",
                ground_mode=ground_mode if (solid_under or i == 0) else "embedded",
                management=mgmt,
                is_static=is_static,
                template_id=template_id,
                export_group=export_group,
                metadata={
                    "step_index": i + 1,
                    "step_count": step_count,
                    "riser": round(riser, 6),
                    "tread": round(tread, 6),
                    "world_riser": round(world_riser, 6),
                    "world_tread": round(world_tread, 6),
                    "step_top": round(step_top, 6),
                    "flush_top": abs(step_top - total_h) < 1e-6 if i == step_count - 1 else False,
                },
            )
        )
    return parts


def _compile_repeat(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
    catalog: dict[str, Any],
    openings_out: list[dict[str, Any]],
) -> list[CompiledPart]:
    """Repeat a child item spec N times while retaining stable per-item identity & individual overrides."""
    params = obj.get("params", {})
    count = int(params.get("count", 1))
    if count < 1 or count > 500:
        raise ParametricConstraintError(f"Repeat {owner_id!r} count must be 1..500, got {count}", object_id=owner_id)
    step = vec3(params.get("step", [1.0, 0.0, 0.0]))
    step_rot = vec3(params.get("step_rotation", [0.0, 0.0, 0.0]))
    item_spec = params.get("item")
    if not isinstance(item_spec, dict):
        raise SchemaError(f"Repeat {owner_id!r} missing params.item dict", object_id=owner_id)
    skip_indices = set(int(i) for i in params.get("skip_indices", []))
    item_overrides = dict(params.get("item_overrides", {}))

    parts: list[CompiledPart] = []
    for i in range(count):
        if i in skip_indices:
            continue
        item_key = f"item_{i + 1:02d}"
        local_pos = step * i
        local_rot = step_rot * i
        ov = _deep_merge(item_overrides.get(str(i), {}), item_overrides.get(item_key, {}))
        ov = _deep_merge(ov, part_overrides.get(item_key, {}))
        if ov.get("deleted"):
            continue
        eff_item = _deep_merge(item_spec, ov)
        item_tf = eff_item.get("transform", {})
        pos = vec3(item_tf.get("position", [0.0, 0.0, 0.0])) + local_pos
        rot = vec3(item_tf.get("rotation", [0.0, 0.0, 0.0])) + local_rot
        scl = vec3(item_tf.get("scale", [1.0, 1.0, 1.0]), (1.0, 1.0, 1.0))
        item_mat = world_mat @ compose_trs(pos, rot, scl)
        pseudo_obj = {
            "id": f"{owner_id}.{item_key}",
            "name": f"{obj.get('name', owner_id)}_{item_key}",
            "kind": eff_item.get("kind", "box"),
            "management": obj.get("management", "generated"),
            "params": eff_item.get("params", {}),
            "relations": eff_item.get("relations", obj.get("relations", {})),
            "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]},
        }
        parts.extend(
            _compile_single_object(
                pseudo_obj,
                owner_id=owner_id,
                root_id=root_id,
                world_mat=item_mat,
                part_prefix=f"{part_prefix}.{item_key}",
                template_id=template_id,
                part_overrides={},
                templates={},
                catalog=catalog,
                openings_out=openings_out,
            )
        )
    return parts


def _compile_native_asset(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
    catalog: dict[str, Any],
) -> list[CompiledPart]:
    params = obj.get("params", {})
    asset_id_str = str(params["asset_id"]).strip()
    asset_id = int(asset_id_str)
    entry = catalog.get(asset_id_str)
    if entry:
        bbox_size = tuple(float(x) for x in entry.get("local_bbox_size", [1.0, 1.0, 1.0]))
        pivot_y_offset = float(entry.get("ground_contact_offset_y", 0.0))
        confidence = str(entry.get("confidence", "catalog_unverified"))
        has_mesh = bool(entry.get("mesh_verified", False))
        collision_evidence = str(entry.get("collision_evidence", "proxy_unverified"))
        fallback_col = str(entry.get("primary_color", "#8D9E82"))
        role = params.get("semantic_role", entry.get("semantic_role", "prop"))
    else:
        bbox_size = tuple(float(x) for x in params.get("proxy_size", [1.0, 1.0, 1.0]))
        pivot_y_offset = 0.0
        confidence = "unknown_unmeasured_asset"
        has_mesh = False
        collision_evidence = "proxy_unverified"
        fallback_col = "#E0B030"
        role = params.get("semantic_role", "prop")

    # Apply explicit ground seating offset if requested
    seat_on_ground = bool(params.get("seat_on_ground", True))
    local_y = (-pivot_y_offset) if seat_on_ground else 0.0
    # Note: for proxy box visualization we store bbox_center offset in metadata while keeping
    # the GIA export transform at the asset's TRUE native pivot!
    app_raw = params.get("appearance")
    if app_raw is not None:
        app = normalize_appearance(app_raw, fallback_color=fallback_col)
    else:
        # Native asset default: custom color OFF in GIA unless user requests tinting!
        app = normalize_appearance({"custom_color_enabled": False}, fallback_color=fallback_col)
        app["preview_color"] = fallback_col

    default_col = False if role == "vegetation" else True
    col = _collision_from_params(params, default_active=default_col)
    col_source = collision_evidence if col["is_active"] else "visual_only"

    return [
        _make_part(
            part_id=f"{part_prefix}.native",
            owner_id=owner_id,
            root_object_id=root_id,
            owner_name=obj.get("name", owner_id),
            name=obj.get("name", f"native_{asset_id_str}"),
            prefab_id=asset_id,
            shape="native_mesh" if has_mesh else "native_proxy",
            parent_world=world_mat,
            local_pos=(0.0, local_y, 0.0),
            local_rot=(0.0, 0.0, 0.0),
            local_scale=(1.0, 1.0, 1.0),
            unit_size=bbox_size,
            appearance=app,
            collision=col,
            collision_source=col_source,
            semantic_role=role,
            ground_mode=obj.get("relations", {}).get("ground_mode", "surface"),
            management=obj.get("management", "generated"),
            is_static=bool(params.get("is_static", True)),
            template_id=template_id,
            export_group=params.get("export_group"),
            is_proxy=not has_mesh,
            asset_confidence=confidence,
            metadata={
                "asset_id": asset_id_str,
                "catalog_name": entry.get("name") if entry else None,
                "catalog_source": entry.get("source") if entry else "missing",
                "bbox_min": entry.get("local_bbox_min") if entry else [-bbox_size[0] * 0.5, 0.0, -bbox_size[2] * 0.5],
                "bbox_max": entry.get("local_bbox_max") if entry else [bbox_size[0] * 0.5, bbox_size[1], bbox_size[2] * 0.5],
                "ground_contact_offset_y": pivot_y_offset,
                "preview_color": fallback_col,
                "visual_silhouette": entry.get("visual_silhouette") if entry else None,
            },
        )
    ]


def _compile_terrain_surface(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    terrains_out: list[TerrainSurface],
) -> list[CompiledPart]:
    params = obj.get("params", {})
    width = float(params["width"])
    depth = float(params["depth"])
    thickness = float(params.get("thickness", 0.30))
    slope_x = float(params.get("slope_x", 0.0))
    slope_z = float(params.get("slope_z", 0.0))
    base_y = float(params.get("base_y", 0.0))

    inv_w = np.linalg.inv(world_mat)
    terrains_out.append(
        TerrainSurface(
            object_id=owner_id,
            name=obj.get("name", owner_id),
            world_matrix=world_mat,
            inv_world_matrix=inv_w,
            width=width,
            depth=depth,
            slope_x=slope_x,
            slope_z=slope_z,
            base_y=base_y,
            thickness=thickness,
        )
    )

    # Represent sloped or flat ground surface as a tilted box slab (exact plane top surface!)
    # Compute pitch/roll from slope_x, slope_z (valid for single-axis or gentle dual-axis slopes)
    rot_x = -math.degrees(math.atan(slope_z))
    rot_z = math.degrees(math.atan(slope_x))
    eff_w = width * math.hypot(1.0, slope_x)
    eff_d = depth * math.hypot(1.0, slope_z)
    app = normalize_appearance(params.get("appearance"), fallback_color=params.get("color", "#8E967E"))
    col = _collision_from_params(params, default_active=True)

    # Shift down along local normal so top surface passes through (0, base_y, 0)
    slab_mat = world_mat @ compose_trs((0.0, base_y, 0.0), (rot_x, 0.0, rot_z), (1.0, 1.0, 1.0))
    return [
        _make_part(
            part_id=f"{part_prefix}.surface",
            owner_id=owner_id,
            root_object_id=root_id,
            owner_name=obj.get("name", owner_id),
            name=obj.get("name", owner_id),
            prefab_id=10009001,
            shape="box",
            parent_world=slab_mat,
            local_pos=(0.0, -thickness * 0.5, 0.0),
            local_rot=(0.0, 0.0, 0.0),
            local_scale=(eff_w, thickness, eff_d),
            unit_size=(1.0, 1.0, 1.0),
            appearance=app,
            collision=col,
            collision_source="primitive_exact" if col["is_active"] else "visual_only",
            semantic_role="ground",
            ground_mode="ground",
            management=obj.get("management", "generated"),
            is_static=True,
            export_group=params.get("export_group"),
            metadata={"slope_x": slope_x, "slope_z": slope_z, "base_y": base_y},
        )
    ]


def _compile_template_instance(
    obj: dict[str, Any],
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    *,
    part_prefix: str,
    templates: dict[str, Any],
    catalog: dict[str, Any],
    openings_out: list[dict[str, Any]],
) -> list[CompiledPart]:
    tid = obj["template_id"]
    tmpl = templates[tid]
    overrides = obj.get("overrides") or {}
    locked_fields = set(obj.get("locked_fields") or [])
    part_overrides = overrides.get("parts") or {}

    # Template can be either a single parametric definition or a multi-child assembly
    if tmpl.get("children"):
        parts: list[CompiledPart] = []
        child_overrides = overrides.get("children") or {}
        for child in tmpl["children"]:
            cid = child["id"]
            eff_child = copy.deepcopy(child)
            cov = child_overrides.get(cid)
            if cov:
                if cov.get("deleted"):
                    continue
                eff_child = _deep_merge(eff_child, cov)
            # Apply top-level parameter overrides (e.g. wall_height) if template defines params
            tmpl_params = _deep_merge(tmpl.get("params") or {}, overrides.get("params") or {})
            locked_values = overrides.get("locked_values") or {}
            for lf in locked_fields:
                if lf in locked_values:
                    tmpl_params[lf] = copy.deepcopy(locked_values[lf])
            if tmpl_params and "param_bindings" in eff_child:
                for target_key, source_key in eff_child["param_bindings"].items():
                    if source_key in tmpl_params:
                        val = tmpl_params[source_key]
                        if target_key == "size_y" and isinstance(eff_child.get("params", {}).get("size"), list):
                            eff_child["params"]["size"][1] = float(val)
                        elif target_key == "size_x" and isinstance(eff_child.get("params", {}).get("size"), list):
                            eff_child["params"]["size"][0] = float(val)
                        elif target_key == "size_z" and isinstance(eff_child.get("params", {}).get("size"), list):
                            eff_child["params"]["size"][2] = float(val)
                        else:
                            eff_child.setdefault("params", {})[target_key] = val
            tf = copy.deepcopy(eff_child.get("transform", {}))
            if tmpl_params and "transform_bindings" in eff_child:
                pos_l = list(tf.get("position", [0.0, 0.0, 0.0]))
                for axis_key, source_spec in eff_child["transform_bindings"].items():
                    if isinstance(source_spec, dict):
                        src_k = source_spec["key"]
                        offset = float(source_spec.get("offset", 0.0))
                    else:
                        src_k, offset = str(source_spec), 0.0
                    if src_k in tmpl_params:
                        val = float(tmpl_params[src_k]) + offset
                        if axis_key == "position_x":
                            pos_l[0] = val
                        elif axis_key == "position_y":
                            pos_l[1] = val
                        elif axis_key == "position_z":
                            pos_l[2] = val
                tf["position"] = pos_l
            c_mat = world_mat @ compose_trs(
                tf.get("position", [0, 0, 0]),
                tf.get("rotation", [0, 0, 0]),
                tf.get("scale", [1, 1, 1]),
            )
            eff_child["management"] = obj.get("management", eff_child.get("management", "generated"))
            parts.extend(
                _compile_single_object(
                    eff_child,
                    owner_id=owner_id,
                    root_id=root_id,
                    world_mat=c_mat,
                    part_prefix=f"{part_prefix}.{cid}",
                    template_id=tid,
                    part_overrides=part_overrides.get(cid, {}),
                    templates=templates,
                    catalog=catalog,
                    openings_out=openings_out,
                )
            )
        return parts

    # Single-kind template
    merged_params = _deep_merge(tmpl.get("params") or {}, obj.get("params") or {})
    merged_params = _deep_merge(merged_params, overrides.get("params") or {})
    # Re-apply locked fields explicitly saved in overrides.locked_values so template edits never clobber them
    locked_values = overrides.get("locked_values") or {}
    for lf in locked_fields:
        if lf in locked_values:
            merged_params[lf] = copy.deepcopy(locked_values[lf])

    pseudo = {
        "id": owner_id,
        "name": obj.get("name", tmpl.get("name", owner_id)),
        "kind": tmpl["kind"],
        "management": obj.get("management", "generated"),
        "params": merged_params,
        "relations": _deep_merge(tmpl.get("relations") or {}, obj.get("relations") or {}),
        "transform": {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]},
    }
    return _compile_single_object(
        pseudo,
        owner_id=owner_id,
        root_id=root_id,
        world_mat=world_mat,
        part_prefix=part_prefix,
        template_id=tid,
        part_overrides=part_overrides,
        templates=templates,
        catalog=catalog,
        openings_out=openings_out,
    )


def _compile_single_object(
    obj: dict[str, Any],
    *,
    owner_id: str,
    root_id: str,
    world_mat: np.ndarray,
    part_prefix: str,
    template_id: str | None,
    part_overrides: dict[str, Any],
    templates: dict[str, Any],
    catalog: dict[str, Any],
    openings_out: list[dict[str, Any]],
    terrains_out: list[TerrainSurface] | None = None,
) -> list[CompiledPart]:
    kind = obj["kind"]
    if kind in ("box", "primitive"):
        return _compile_box_or_primitive(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, template_id=template_id, part_overrides=part_overrides)
    if kind == "wall_opening":
        return _compile_wall_opening(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, template_id=template_id, part_overrides=part_overrides, openings_out=openings_out)
    if kind == "stairs":
        return _compile_stairs(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, template_id=template_id, part_overrides=part_overrides)
    if kind == "repeat":
        return _compile_repeat(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, template_id=template_id, part_overrides=part_overrides, catalog=catalog, openings_out=openings_out)
    if kind == "native_asset":
        return _compile_native_asset(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, template_id=template_id, part_overrides=part_overrides, catalog=catalog)
    if kind == "template_instance":
        return _compile_template_instance(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, templates=templates, catalog=catalog, openings_out=openings_out)
    if kind == "terrain_surface":
        return _compile_terrain_surface(obj, owner_id, root_id, world_mat, part_prefix=part_prefix, terrains_out=terrains_out if terrains_out is not None else [])
    if kind == "group":
        return []
    raise SchemaError(f"Unhandled object kind {kind!r}", object_id=owner_id)


def compile_scene(doc: dict[str, Any], *, catalog: dict[str, Any] | None = None) -> CompiledScene:
    """Validate and compile a scene JSON document into deterministic world-space parts."""
    validate_scene_doc(doc)
    cat = catalog or {}
    templates = doc.get("templates") or {}
    objects = doc.get("objects") or []
    by_id = {o["id"]: o for o in objects}

    world_mats: dict[str, np.ndarray] = {}
    root_ids: dict[str, str] = {}

    def resolve_world(oid: str) -> tuple[np.ndarray, str]:
        if oid in world_mats:
            return world_mats[oid], root_ids[oid]
        o = by_id[oid]
        tf = o["transform"]
        local_m = compose_trs(
            tf.get("position", [0.0, 0.0, 0.0]),
            tf.get("rotation", [0.0, 0.0, 0.0]),
            tf.get("scale", [1.0, 1.0, 1.0]),
        )
        pid = o.get("parent_id")
        if pid is None:
            world_mats[oid] = local_m
            root_ids[oid] = oid
        else:
            pm, rid = resolve_world(pid)
            world_mats[oid] = pm @ local_m
            root_ids[oid] = rid
        return world_mats[oid], root_ids[oid]

    for o in objects:
        resolve_world(o["id"])

    parts: list[CompiledPart] = []
    parts_by_id: dict[str, CompiledPart] = {}
    parts_by_owner: dict[str, list[CompiledPart]] = {o["id"]: [] for o in objects}
    terrains: list[TerrainSurface] = []
    openings: list[dict[str, Any]] = []
    warnings: list[str] = []

    for o in objects:
        oid = o["id"]
        wmat, rid = world_mats[oid], root_ids[oid]
        ov_parts = (o.get("overrides") or {}).get("parts") or {}
        compiled = _compile_single_object(
            o,
            owner_id=oid,
            root_id=rid,
            world_mat=wmat,
            part_prefix=oid,
            template_id=o.get("template_id"),
            part_overrides=ov_parts,
            templates=templates,
            catalog=cat,
            openings_out=openings,
            terrains_out=terrains,
        )
        for p in compiled:
            if p.part_id in parts_by_id:
                raise SchemaError(f"Duplicate compiled part_id {p.part_id!r}", object_id=oid)
            parts.append(p)
            parts_by_id[p.part_id] = p
            parts_by_owner[oid].append(p)
            if p.is_proxy:
                warnings.append(f"Part {p.part_id} (asset {p.prefab_id}) uses proxy bbox ({p.asset_confidence})")

    return CompiledScene(
        project_id=doc["project_id"],
        name=doc["name"],
        revision=doc["revision"],
        parts=parts,
        parts_by_id=parts_by_id,
        parts_by_owner=parts_by_owner,
        object_world_matrices=world_mats,
        terrains=terrains,
        openings=openings,
        warnings=warnings,
        object_parents={o["id"]: o.get("parent_id") for o in objects},
        lineage_id=str(doc.get("lineage_id") or ""),
    )
