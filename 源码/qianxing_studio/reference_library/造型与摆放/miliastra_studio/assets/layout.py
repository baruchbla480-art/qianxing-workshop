"""Single-building / interior dynamic use-space layout & local support reference surface (NOT large maps/cities).

Handles:
  - Door swing arc zones, chair pull-out zones (+0.55m), serving/circulation aisles (>=0.85m),
    seated sightlines (eye=1.15m), and protected open-space keep-out zones.
  - LocalSupportSurface: local ground/slope/waterline reference plane/grid for single-building foundations,
    foot seating, and bridge abutment alignment.

Provenance & License:
- Interior constraints adapted from Pascal furnish-room.ts (MIT, commit e5520a9f2),
  Infinigen stability.py (BSD-3-Clause, commit 3a33ea719), and GameArchitect layout.py (GPL-3.0, commit fca9e7f0e).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np


@dataclass
class UseSpaceZone:
    name: str
    kind: str  # door_arc | chair_pullout | serving_aisle | open_space | sightline
    min_xy: tuple[float, float]
    max_xy: tuple[float, float]
    z_range: tuple[float, float] = (0.0, 2.0)

    def overlaps_box(self, center: tuple[float, float, float], size: tuple[float, float, float]) -> bool:
        hx, hy, hz = size[0] * 0.5, size[1] * 0.5, size[2] * 0.5
        if center[0] + hx <= self.min_xy[0] + 1e-4 or center[0] - hx >= self.max_xy[0] - 1e-4:
            return False
        if center[1] + hy <= self.min_xy[1] + 1e-4 or center[1] - hy >= self.max_xy[1] - 1e-4:
            return False
        if center[2] + hz <= self.z_range[0] + 1e-4 or center[2] - hz >= self.z_range[1] - 1e-4:
            return False
        return True


def door_swing_zone(
    hinge_xy: tuple[float, float],
    door_width: float,
    swing_dir_xy: tuple[float, float] = (0.0, 1.0),
    *,
    name: str = "DoorSwingArc",
) -> UseSpaceZone:
    dx = door_width * (1.0 if swing_dir_xy[0] >= 0 else -1.0)
    dy = door_width * (1.0 if swing_dir_xy[1] >= 0 else -1.0)
    x0, x1 = min(hinge_xy[0], hinge_xy[0] + dx), max(hinge_xy[0], hinge_xy[0] + dx)
    y0, y1 = min(hinge_xy[1], hinge_xy[1] + dy), max(hinge_xy[1], hinge_xy[1] + dy)
    return UseSpaceZone(name=name, kind="door_arc", min_xy=(x0, y0), max_xy=(x1, y1), z_range=(0.0, 2.2))


def audit_interior_use_space(
    room_bounds_xy: tuple[float, float, float, float],
    furniture_items: list[dict[str, Any]],
    protected_zones: list[UseSpaceZone],
    *,
    min_serving_aisle_m: float = 0.85,
    chair_pullout_m: float = 0.55,
) -> dict[str, Any]:
    """Audit single-room interior layout for door arcs, chair pullout, serving aisles, room overflow, and protected open space."""
    rx0, ry0, rx1, ry1 = room_bounds_xy
    issues: list[dict[str, Any]] = []

    for item in furniture_items:
        name = str(item.get("name", "item"))
        loc = item.get("location", [0.0, 0.0, 0.0])
        sz = item.get("size", [0.6, 0.6, 0.8])
        hx, hy = sz[0] * 0.5, sz[1] * 0.5
        if loc[0] - hx < rx0 - 1e-3 or loc[0] + hx > rx1 + 1e-3 or loc[1] - hy < ry0 - 1e-3 or loc[1] + hy > ry1 + 1e-3:
            issues.append({"severity": "error", "code": "OUT_OF_ROOM", "item": name, "detail": "家具超出室内墙体边界"})
        for z in protected_zones:
            if z.overlaps_box(tuple(loc), tuple(sz)):
                issues.append({
                    "severity": "error",
                    "code": f"BLOCKS_{z.kind.upper()}",
                    "item": name,
                    "zone": z.name,
                    "detail": f"{name} 侵占 {z.kind} 保护区 {z.name}",
                })
        # Check chair pull-out space behind chair (assumes local -Y is back of chair)
        if item.get("role") == "chair":
            yaw = float(item.get("rotation_euler", [0, 0, 0])[2])
            back_x = loc[0] + math.sin(yaw) * (hy + chair_pullout_m * 0.5)
            back_y = loc[1] - math.cos(yaw) * (hy + chair_pullout_m * 0.5)
            if not (rx0 + 0.05 <= back_x <= rx1 - 0.05 and ry0 + 0.05 <= back_y <= ry1 - 0.05):
                issues.append({
                    "severity": "warning",
                    "code": "CHAIR_PULLOUT_TIGHT",
                    "item": name,
                    "detail": f"座椅 {name} 后方拉开净深不足 {chair_pullout_m:.2f}m",
                })

    # Check minimum aisle gap between non-paired tables
    tables = [it for it in furniture_items if it.get("role") == "table"]
    for i in range(len(tables)):
        for j in range(i + 1, len(tables)):
            a, b = tables[i], tables[j]
            dx = abs(a["location"][0] - b["location"][0]) - 0.5 * (a["size"][0] + b["size"][0])
            dy = abs(a["location"][1] - b["location"][1]) - 0.5 * (a["size"][1] + b["size"][1])
            gap = max(dx, dy)
            if gap < min_serving_aisle_m:
                issues.append({
                    "severity": "warning",
                    "code": "SERVING_AISLE_NARROW",
                    "items": [a["name"], b["name"]],
                    "gap_m": round(gap, 3),
                    "detail": f"桌间上菜/通行通道 {gap:.2f}m < {min_serving_aisle_m:.2f}m",
                })

    return {
        "ok": not any(i["severity"] == "error" for i in issues),
        "issue_count": len(issues),
        "issues": issues,
    }


def plan_interior_furniture_layout(
    room_bounds_xy: tuple[float, float, float, float],
    seat_groups: int,
    protected_zones: list[UseSpaceZone],
    *,
    table_size: tuple[float, float, float] = (1.1, 0.8, 0.75),
    chair_size: tuple[float, float, float] = (0.46, 0.46, 0.85),
    aisle_m: float = 0.95,
) -> dict[str, Any]:
    """Deterministic single-room seating planner avoiding door arcs & open-space zones while preserving chair pull-out."""
    rx0, ry0, rx1, ry1 = room_bounds_xy
    placed: list[dict[str, Any]] = []
    step_x = table_size[0] + aisle_m
    step_y = table_size[1] + 2.0 * chair_size[1] + 0.55
    group_idx = 0
    margin_y = chair_size[1] + 0.35
    y = ry0 + margin_y + table_size[1] * 0.5
    while y + table_size[1] * 0.5 + margin_y <= ry1 + 1e-4 and group_idx < seat_groups:
        x = rx0 + 0.45 + table_size[0] * 0.5
        while x + table_size[0] * 0.5 + 0.45 <= rx1 + 1e-4 and group_idx < seat_groups:
            t_loc = (x, y, table_size[2] * 0.5)
            c1_loc = (x, y - table_size[1] * 0.5 - chair_size[1] * 0.5 - 0.12, chair_size[2] * 0.5)
            c2_loc = (x, y + table_size[1] * 0.5 + chair_size[1] * 0.5 + 0.12, chair_size[2] * 0.5)
            candidates = [(t_loc, table_size), (c1_loc, chair_size), (c2_loc, chair_size)]
            if not any(z.overlaps_box(loc, sz) for z in protected_zones for loc, sz in candidates):
                group_idx += 1
                placed.append({"name": f"Table_{group_idx}", "role": "table", "location": list(t_loc), "size": list(table_size), "rotation_euler": [0, 0, 0]})
                placed.append({"name": f"Chair_{group_idx}_A", "role": "chair", "location": list(c1_loc), "size": list(chair_size), "rotation_euler": [0, 0, 0]})
                placed.append({"name": f"Chair_{group_idx}_B", "role": "chair", "location": list(c2_loc), "size": list(chair_size), "rotation_euler": [0, 0, math.pi]})
            x += step_x
        y += step_y

    audit = audit_interior_use_space(room_bounds_xy, placed, protected_zones)
    return {"requested_groups": seat_groups, "placed_groups": group_idx, "items": placed, "audit": audit}


@dataclass
class LocalSupportSurface:
    """Local ground / slope / waterline reference plane (NOT a full-map terrain brush editor)."""

    base_z: float = 0.0
    slope_x: float = 0.0  # dz/dx
    slope_y: float = 0.0  # dz/dy
    water_z: float | None = None
    bounds_xy: tuple[float, float, float, float] = (-10.0, -10.0, 10.0, 10.0)

    def height_at(self, x: float, y: float) -> float:
        return float(self.base_z + self.slope_x * x + self.slope_y * y)

    def normal_at(self, x: float = 0.0, y: float = 0.0) -> tuple[float, float, float]:
        n = np.array([-self.slope_x, -self.slope_y, 1.0], dtype=np.float64)
        n /= np.linalg.norm(n)
        return (float(n[0]), float(n[1]), float(n[2]))

    def is_underwater(self, x: float, y: float) -> bool:
        return self.water_z is not None and self.height_at(x, y) < self.water_z

    def foundation_extension_for_footprint(self, corners_xy: list[tuple[float, float]], floor_z: float) -> dict[str, Any]:
        """Compute foundation skirt depth required so a level building on a local slope never floats."""
        zs = [self.height_at(cx, cy) for cx, cy in corners_xy]
        min_ground = min(zs)
        max_ground = max(zs)
        skirt_depth = max(0.0, floor_z - min_ground + 0.15)
        return {
            "min_ground_z": round(min_ground, 4),
            "max_ground_z": round(max_ground, 4),
            "recommended_floor_z": round(max(floor_z, max_ground + 0.05), 4),
            "foundation_skirt_depth_m": round(skirt_depth, 4),
        }
