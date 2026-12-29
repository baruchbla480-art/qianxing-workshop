"""Architectural parametric modeling: Atrium non-boolean wall openings & locked reflow, BuildingTools roofs/window-fills/stairs, and GameArchitect black-and-white floorplan recognition.

Provenance & License:
- Non-boolean rectangular wall split around openings & validation ported from Atrium room_geometry_builder.gd
  (MIT, commit 33b4b5413).
- Flat / Gable / Hip roof skeletons, window fills, and stair flights adapted from BuildingTools
  roof_types.py / fill_types.py / stairs_types.py (MIT, commit 021653464) and Pascal stair-clearance.ts (MIT).
- Black-and-white floorplan wall, door swing-arc, and window recognizer ported from GameArchitect floor_plan.py
  (GPL-3.0, commit fca9e7f0e) using pure NumPy + Pillow (zero heavy CV dependencies).
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Any

import numpy as np

EPS = 1e-4


@dataclass
class WallOpening:
    id: str
    kind: str  # door | window | arch
    offset: float  # center offset along wall [-L/2, L/2]
    width: float
    height: float
    sill_height: float = 0.0
    locked: bool = False
    mullions_x: int = 1
    mullions_z: int = 1


def split_wall_with_openings(
    wall_length: float,
    wall_height: float,
    wall_thickness: float,
    openings: list[WallOpening],
    *,
    agent_radius: float = 0.32,
    agent_height: float = 1.85,
    add_frames: bool = True,
    frame_width: float = 0.08,
    frame_depth_extra: float = 0.04,
) -> dict[str, Any]:
    """Atrium-style non-boolean grid split producing watertight rectangular wall panels + recessed window/door frames.

    Guarantees true light-passing openings with zero CSG booleans and validates no opening overlap.
    """
    if wall_length <= 0.0 or wall_height <= 0.0 or wall_thickness <= 0.0:
        raise ValueError("Wall dimensions must be strictly positive")

    half_l = wall_length * 0.5
    warnings: list[str] = []

    # Validate openings (no overlap, inside wall, door passability)
    for i, op in enumerate(openings):
        if op.width <= EPS or op.height <= EPS:
            raise ValueError(f"Opening {op.id} has non-positive dimensions")
        x0, x1 = op.offset - op.width * 0.5, op.offset + op.width * 0.5
        z0, z1 = op.sill_height, op.sill_height + op.height
        if x0 < -half_l - EPS or x1 > half_l + EPS or z0 < -EPS or z1 > wall_height + EPS:
            raise ValueError(f"Opening {op.id} exceeds wall bounds ({wall_length} x {wall_height})")
        if op.kind == "door":
            if abs(op.sill_height) > 0.05:
                warnings.append(f"Door {op.id} sill_height={op.sill_height:.2f}m != 0")
            if op.width < 2.0 * agent_radius:
                warnings.append(f"Door {op.id} width {op.width:.2f}m < 2*agent_radius ({2*agent_radius:.2f}m)")
            if op.height < agent_height:
                warnings.append(f"Door {op.id} height {op.height:.2f}m < agent_height ({agent_height:.2f}m)")
        for other in openings[i + 1 :]:
            ox0, ox1 = other.offset - other.width * 0.5, other.offset + other.width * 0.5
            oz0, oz1 = other.sill_height, other.sill_height + other.height
            if min(x1, ox1) - max(x0, ox0) > EPS and min(z1, oz1) - max(z0, oz0) > EPS:
                raise ValueError(f"Openings {op.id} and {other.id} overlap on wall")

    horiz = [-half_l, half_l]
    vert = [0.0, wall_height]
    for op in openings:
        horiz.extend([op.offset - op.width * 0.5, op.offset + op.width * 0.5])
        vert.extend([op.sill_height, op.sill_height + op.height])

    horiz = sorted(horiz)
    vert = sorted(vert)

    def _dedup(vals: list[float]) -> list[float]:
        out = [vals[0]]
        for v in vals[1:]:
            if v - out[-1] > EPS:
                out.append(v)
        return out

    horiz = _dedup(horiz)
    vert = _dedup(vert)

    panels: list[dict[str, Any]] = []
    for ix in range(len(horiz) - 1):
        sx, ex = horiz[ix], horiz[ix + 1]
        if ex - sx <= EPS:
            continue
        mid_x = 0.5 * (sx + ex)
        for iz in range(len(vert) - 1):
            sz, ez = vert[iz], vert[iz + 1]
            if ez - sz <= EPS:
                continue
            mid_z = 0.5 * (sz + ez)
            inside_opening = any(
                abs(mid_x - op.offset) < op.width * 0.5 - EPS
                and op.sill_height + EPS < mid_z < op.sill_height + op.height - EPS
                for op in openings
            )
            if inside_opening:
                continue
            panels.append({
                "name": f"WallPanel_{ix}_{iz}",
                "role": "wall_panel",
                "shape": "box",
                "location": [mid_x, 0.0, mid_z],
                "size": [ex - sx, wall_thickness, ez - sz],
                "collision": True,
            })

    frames: list[dict[str, Any]] = []
    if add_frames:
        f_depth = wall_thickness + frame_depth_extra
        for op in openings:
            x0, x1 = op.offset - op.width * 0.5, op.offset + op.width * 0.5
            z0, z1 = op.sill_height, op.sill_height + op.height
            # Top lintel & side jambs (recessed reveal depth gives untextured white-box visual depth!)
            frames.append({
                "name": f"{op.id}_Lintel",
                "role": "window_frame" if op.kind == "window" else "door_frame",
                "shape": "box",
                "location": [op.offset, 0.0, z1 - frame_width * 0.5],
                "size": [op.width, f_depth, frame_width],
                "collision": False,
            })
            for side_name, x_pos in (("JambL", x0 + frame_width * 0.5), ("JambR", x1 - frame_width * 0.5)):
                frames.append({
                    "name": f"{op.id}_{side_name}",
                    "role": "window_frame" if op.kind == "window" else "door_frame",
                    "shape": "box",
                    "location": [x_pos, 0.0, 0.5 * (z0 + z1)],
                    "size": [frame_width, f_depth, op.height],
                    "collision": False,
                })
            if op.kind == "window":
                # Projecting sill + BuildingTools-style window fill mullions
                frames.append({
                    "name": f"{op.id}_Sill",
                    "role": "window_sill",
                    "shape": "box",
                    "location": [op.offset, -0.03, z0 + frame_width * 0.4],
                    "size": [op.width + 0.12, f_depth + 0.08, frame_width * 0.9],
                    "collision": False,
                })
                for mx in range(1, max(1, op.mullions_x)):
                    frac = mx / op.mullions_x
                    frames.append({
                        "name": f"{op.id}_MullionV_{mx}",
                        "role": "window_mullion",
                        "shape": "box",
                        "location": [x0 + op.width * frac, 0.0, 0.5 * (z0 + z1)],
                        "size": [frame_width * 0.55, wall_thickness * 0.45, max(0.05, op.height - frame_width)],
                        "collision": False,
                    })
                for mz in range(1, max(1, op.mullions_z)):
                    frac = mz / op.mullions_z
                    frames.append({
                        "name": f"{op.id}_MullionH_{mz}",
                        "role": "window_mullion",
                        "shape": "box",
                        "location": [op.offset, 0.0, z0 + op.height * frac],
                        "size": [max(0.05, op.width - frame_width), wall_thickness * 0.45, frame_width * 0.55],
                        "collision": False,
                    })

    return {
        "wall_size": [wall_length, wall_thickness, wall_height],
        "panels": panels,
        "frames": frames,
        "openings": [vars(o) for o in openings],
        "warnings": warnings,
    }


def reflow_facade_bays_preserving_locked(
    total_width: float,
    *,
    bay_width: float = 2.4,
    corner_width: float = 0.6,
    window_width: float = 1.2,
    window_height: float = 1.3,
    sill_height: float = 0.95,
    locked_openings: list[WallOpening] | None = None,
) -> list[WallOpening]:
    """Stretch/shrink facade width by adding/removing whole window bays without stretching window proportions, preserving locked openings."""
    locked = list(locked_openings or [])
    usable = total_width - 2.0 * corner_width
    if usable < window_width:
        return locked
    bay_count = max(1, int(math.floor(usable / max(bay_width, window_width + 0.3))))
    actual_bay = usable / bay_count
    result = list(locked)
    start_x = -total_width * 0.5 + corner_width
    for i in range(bay_count):
        cx = start_x + (i + 0.5) * actual_bay
        # Skip if overlaps any locked opening
        if any(abs(cx - lo.offset) < 0.5 * (window_width + lo.width) + 0.15 for lo in locked):
            continue
        result.append(
            WallOpening(
                id=f"bay_win_{i + 1}",
                kind="window",
                offset=cx,
                width=window_width,
                height=window_height,
                sill_height=sill_height,
                locked=False,
            )
        )
    return result


def build_roof_structure(
    roof_type: str,
    width: float,
    depth: float,
    base_z: float,
    *,
    roof_height: float = 1.6,
    eave_outset: float = 0.45,
    slab_thickness: float = 0.18,
    parapet_height: float = 0.45,
    double_layer_eaves: bool = True,
) -> list[dict[str, Any]]:
    """BuildingTools-inspired roof generator (flat / gable / hip) with double-layer eaves for white-box depth."""
    rtype = roof_type.strip().lower()
    parts: list[dict[str, Any]] = []
    ow = width + 2.0 * eave_outset
    od = depth + 2.0 * eave_outset

    if rtype == "flat":
        parts.append({
            "name": "Roof_FlatSlab",
            "role": "roof",
            "shape": "box",
            "location": [0.0, 0.0, base_z + slab_thickness * 0.5],
            "size": [ow, od, slab_thickness],
        })
        if parapet_height > 0.05:
            pt = 0.22
            pz = base_z + slab_thickness + parapet_height * 0.5
            parts.extend([
                {"name": "Parapet_Front", "role": "roof_trim", "shape": "box", "location": [0.0, -od * 0.5 + pt * 0.5, pz], "size": [ow, pt, parapet_height]},
                {"name": "Parapet_Back", "role": "roof_trim", "shape": "box", "location": [0.0, od * 0.5 - pt * 0.5, pz], "size": [ow, pt, parapet_height]},
                {"name": "Parapet_Left", "role": "roof_trim", "shape": "box", "location": [-ow * 0.5 + pt * 0.5, 0.0, pz], "size": [pt, max(0.1, od - 2 * pt), parapet_height]},
                {"name": "Parapet_Right", "role": "roof_trim", "shape": "box", "location": [ow * 0.5 - pt * 0.5, 0.0, pz], "size": [pt, max(0.1, od - 2 * pt), parapet_height]},
            ])
        return parts

    # Under-eave soffit layer (prevents paper-thin eaves from underside inspection!)
    if double_layer_eaves:
        parts.append({
            "name": "Roof_EaveSoffit",
            "role": "roof_soffit",
            "shape": "box",
            "location": [0.0, 0.0, base_z + slab_thickness * 0.4],
            "size": [ow * 0.96, od * 0.96, slab_thickness * 0.8],
        })

    slope_len = math.hypot(od * 0.5, roof_height)
    pitch = math.atan2(roof_height, od * 0.5)
    z_mid = base_z + slab_thickness + roof_height * 0.5
    if rtype == "gable":
        for side_name, sign in (("Slope_Front", -1.0), ("Slope_Back", 1.0)):
            parts.append({
                "name": f"Roof_{side_name}",
                "role": "roof",
                "shape": "box",
                "location": [0.0, sign * od * 0.25, z_mid],
                "rotation_euler": [-sign * pitch, 0.0, 0.0],
                "size": [ow, slope_len + 0.08, slab_thickness],
            })
        # Gable end triangular prisms
        for end_name, sx in (("Gable_Left", -width * 0.5 + 0.12), ("Gable_Right", width * 0.5 - 0.12)):
            parts.append({
                "name": f"Roof_{end_name}",
                "role": "roof_gable",
                "shape": "tri_prism",
                "location": [sx, 0.0, base_z + slab_thickness + roof_height * 0.5],
                "rotation_euler": [math.pi * 0.5, 0.0, math.pi * 0.5],
                "size": [depth, roof_height, 0.24],
            })
        parts.append({
            "name": "Roof_RidgeBeam",
            "role": "roof_ridge",
            "shape": "box",
            "location": [0.0, 0.0, base_z + slab_thickness + roof_height + 0.05],
            "size": [ow + 0.14, 0.22, 0.16],
        })
    elif rtype == "hip":
        ridge_len = max(0.4, ow - od * 0.85)
        for side_name, sign in (("Hip_Front", -1.0), ("Hip_Back", 1.0)):
            parts.append({
                "name": f"Roof_{side_name}",
                "role": "roof",
                "shape": "box",
                "location": [0.0, sign * od * 0.25, z_mid],
                "rotation_euler": [-sign * pitch, 0.0, 0.0],
                "size": [0.5 * (ow + ridge_len), slope_len + 0.06, slab_thickness],
            })
        hip_run = max(0.3, (ow - ridge_len) * 0.5)
        hip_pitch = math.atan2(roof_height, hip_run)
        hip_len = math.hypot(hip_run, roof_height)
        for end_name, sign in (("Hip_Left", -1.0), ("Hip_Right", 1.0)):
            parts.append({
                "name": f"Roof_{end_name}",
                "role": "roof",
                "shape": "box",
                "location": [sign * (ridge_len * 0.5 + hip_run * 0.5), 0.0, z_mid],
                "rotation_euler": [0.0, sign * hip_pitch, 0.0],
                "size": [hip_len + 0.06, od * 0.72, slab_thickness],
            })
        parts.append({
            "name": "Roof_RidgeCap",
            "role": "roof_ridge",
            "shape": "box",
            "location": [0.0, 0.0, base_z + slab_thickness + roof_height + 0.05],
            "size": [ridge_len + 0.2, 0.24, 0.16],
        })
    else:
        raise ValueError(f"Unsupported roof_type {roof_type!r}; expected flat | gable | hip")
    return parts


def build_stairs_with_clearance(
    total_height: float,
    width: float,
    *,
    available_depth: float | None = None,
    max_riser: float = 0.20,
    min_tread: float = 0.28,
    headroom_z: float | None = None,
    min_headroom: float = 2.05,
    handrails: bool = True,
) -> dict[str, Any]:
    """Parametric stair generator with riser/tread recompute, landing & headroom check (BuildingTools + Pascal)."""
    if total_height <= 0.0 or width <= 0.0:
        raise ValueError("Stair total_height and width must be positive")
    steps = max(2, int(math.ceil(total_height / max_riser)))
    riser = total_height / steps
    tread = max(min_tread, (available_depth / steps) if available_depth else 0.30)
    needs_landing = available_depth is not None and (steps * min_tread) > available_depth + 1e-4

    parts: list[dict[str, Any]] = []
    for i in range(steps):
        step_top = (i + 1) * riser
        y_pos = (i + 0.5) * tread
        parts.append({
            "name": f"StairStep_{i + 1}",
            "role": "stairs_step",
            "shape": "box",
            "location": [0.0, y_pos, step_top * 0.5],
            "size": [width, tread, step_top],
            "collision": True,
        })

    if handrails:
        run = steps * tread
        slope_len = math.hypot(run, total_height)
        pitch = math.atan2(total_height, run)
        for side_name, sx in (("Left", -width * 0.5 + 0.05), ("Right", width * 0.5 - 0.05)):
            parts.append({
                "name": f"Handrail_{side_name}",
                "role": "handrail",
                "shape": "box",
                "location": [sx, run * 0.5, total_height * 0.5 + 0.92],
                "rotation_euler": [pitch, 0.0, 0.0],
                "size": [0.08, slope_len, 0.08],
                "collision": True,
            })

    warnings: list[str] = []
    if needs_landing:
        warnings.append(f"直线深度 {available_depth:.2f}m 不足（需 {steps*min_tread:.2f}m），建议改为 L/U 型转折梯")
    if headroom_z is not None and (headroom_z - total_height) < min_headroom:
        warnings.append(f"末阶净高 {headroom_z - total_height:.2f}m < {min_headroom:.2f}m，存在碰头风险")

    return {
        "step_count": steps,
        "riser_m": round(riser, 4),
        "tread_m": round(tread, 4),
        "total_run_m": round(steps * tread, 4),
        "suggest_switchback": needs_landing,
        "warnings": warnings,
        "parts": parts,
    }


# ---------------- GameArchitect-style Black-and-White Floorplan Recognition ----------------


def _binary_erode(mask: np.ndarray, r: int) -> np.ndarray:
    h, w = mask.shape
    out = np.ones((h, w), dtype=bool)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            y0, y1 = max(0, -dy), min(h, h - dy)
            x0, x1 = max(0, -dx), min(w, w - dx)
            shifted = np.zeros((h, w), dtype=bool)
            shifted[y0 + dy : y1 + dy, x0 + dx : x1 + dx] = mask[y0:y1, x0:x1]
            out &= shifted
    return out


def _binary_dilate(mask: np.ndarray, r: int) -> np.ndarray:
    h, w = mask.shape
    out = np.zeros((h, w), dtype=bool)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            y0, y1 = max(0, -dy), min(h, h - dy)
            x0, x1 = max(0, -dx), min(w, w - dx)
            out[y0 + dy : y1 + dy, x0 + dx : x1 + dx] |= mask[y0:y1, x0:x1]
    return out


def recognize_floorplan_image(
    gray_image: np.ndarray,
    *,
    known_width_m: float | None = None,
    wall_ink_threshold: int = 110,
    thin_ink_threshold: int = 200,
) -> dict[str, Any]:
    """Recognize thick walls, wall gaps, quarter-circle door swing arcs, windows, and room connectivity.

    Ported in principle & exact thresholds from GPL-3.0 GameArchitect floor_plan.py:139-499.
    NEVER fabricates meters when `known_width_m` is omitted: marks `scale_calibrated=False` and returns pixel units + ambiguity note!
    """
    arr = np.asarray(gray_image, dtype=np.float32)
    if arr.ndim == 3:
        arr = arr[..., :3].mean(axis=2)
    ih, iw = arr.shape
    ink = arr < wall_ink_threshold
    k = max(1, min(4, int(round(iw * 0.0044)) // 2))
    walls_mask = _binary_dilate(_binary_erode(ink, k), k)

    ys, xs = np.nonzero(walls_mask)
    if len(xs) == 0:
        return {
            "ok": False,
            "error": "No thick walls detected in floorplan image",
            "walls": [],
            "openings": [],
        }

    x_lo, x_hi = int(xs.min()), int(xs.max())
    y_lo, y_hi = int(ys.min()), int(ys.max())
    span_px = max(1, x_hi - x_lo)
    scale_calibrated = known_width_m is not None and known_width_m > 0.0
    mpp = float(known_width_m) / span_px if scale_calibrated else 1.0

    # Extract horizontal & vertical wall runs -> merge into non-overlapping rectangles
    cell = max(1, int(round(span_px * 0.01)))
    wall_rects: list[dict[str, Any]] = []
    # Row run extraction
    visited = np.zeros_like(walls_mask)
    for y in range(y_lo, y_hi + 1, cell):
        x = x_lo
        while x <= x_hi:
            if walls_mask[y, x] and not visited[y, x]:
                x1 = x
                while x1 <= x_hi and walls_mask[y, x1]:
                    x1 += 1
                y1 = y
                while y1 <= y_hi and np.all(walls_mask[y1, x:x1]):
                    y1 += 1
                if (x1 - x) >= max(2, cell) and (y1 - y) >= max(2, cell):
                    visited[y:y1, x:x1] = True
                    wall_rects.append({
                        "px_bounds": [x, y, x1, y1],
                        "center": [round(((x + x1) * 0.5 - x_lo) * mpp, 4), round(((y + y1) * 0.5 - y_lo) * mpp, 4)],
                        "size": [round((x1 - x) * mpp, 4), round((y1 - y) * mpp, 4)],
                    })
                x = x1
            else:
                x += 1

    # Detect thin ink for door swing arcs
    thin_mask = (arr < thin_ink_threshold) & (~_binary_dilate(walls_mask, 2))

    # Scan wall gaps along perimeter rows/cols to classify door arcs vs windows
    openings: list[dict[str, Any]] = []
    min_gap = max(4, int(round(span_px * 0.05)))
    max_gap = max(min_gap + 2, int(round(span_px * 0.35)))
    # Horizontal gap scan on rows with significant wall ink
    row_counts = walls_mask.sum(axis=1)
    wall_rows = [int(r) for r in np.where(row_counts > span_px * 0.2)[0]]
    # Group contiguous wall bands
    bands: list[tuple[int, int]] = []
    for r in wall_rows:
        if not bands or r > bands[-1][1] + 2:
            bands.append((r, r))
        else:
            bands[-1] = (bands[-1][0], r)

    for r0, r1 in bands:
        rm = (r0 + r1) // 2
        row_sig = walls_mask[r0 : r1 + 1, :].any(axis=0)
        x = x_lo
        while x <= x_hi:
            if not row_sig[x]:
                g0 = x
                while x <= x_hi and not row_sig[x]:
                    x += 1
                g1 = x
                gw = g1 - g0
                if min_gap <= gw <= max_gap and g0 > x_lo and g1 <= x_hi:
                    # Check quarter-circle swing arc in thin_mask around both hinges (g0, rm) and (g1, rm)
                    has_arc = False
                    for hx in (g0, g1):
                        yy, xx = np.ogrid[max(0, rm - gw - 3) : min(ih, rm + gw + 4), max(0, hx - gw - 3) : min(iw, hx + gw + 4)]
                        sub = thin_mask[max(0, rm - gw - 3) : min(ih, rm + gw + 4), max(0, hx - gw - 3) : min(iw, hx + gw + 4)]
                        dist = np.hypot(xx - hx, yy - rm)
                        ring = sub & (np.abs(dist - gw) <= 3.0)
                        if int(ring.sum()) >= max(6, int(gw * 0.45)):
                            has_arc = True
                            break
                    openings.append({
                        "kind": "door" if has_arc else "window_or_gap",
                        "orientation": "horizontal",
                        "px_center": [0.5 * (g0 + g1), float(rm)],
                        "width": round(gw * mpp, 4),
                        "has_swing_arc": has_arc,
                        "ambiguous": not has_arc,
                    })
            else:
                x += 1

    # Room connectivity BFS on non-wall interior
    free = ~walls_mask
    visited_bfs = np.zeros_like(free)
    regions: list[int] = []
    for sy in range(y_lo, y_hi + 1, max(1, cell * 2)):
        for sx in range(x_lo, x_hi + 1, max(1, cell * 2)):
            if free[sy, sx] and not visited_bfs[sy, sx]:
                q = deque([(sy, sx)])
                visited_bfs[sy, sx] = True
                cnt = 0
                touches_border = False
                while q:
                    cy, cx = q.popleft()
                    cnt += 1
                    if cy <= y_lo or cy >= y_hi or cx <= x_lo or cx >= x_hi:
                        touches_border = True
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < ih and 0 <= nx < iw and free[ny, nx] and not visited_bfs[ny, nx]:
                            visited_bfs[ny, nx] = True
                            q.append((ny, nx))
                if not touches_border and cnt >= 16:
                    regions.append(cnt)

    return {
        "ok": True,
        "scale_calibrated": scale_calibrated,
        "meters_per_pixel": mpp,
        "unit": "meters" if scale_calibrated else "pixels_uncalibrated",
        "ambiguity_note": None if scale_calibrated else "未提供已知长度标尺，保留像素尺度，绝不编造米数",
        "wall_count": len(wall_rects),
        "walls": wall_rects,
        "openings": openings,
        "interior_room_regions": len(regions),
    }
