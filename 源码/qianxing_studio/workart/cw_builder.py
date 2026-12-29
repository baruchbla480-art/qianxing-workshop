"""疯狂世界 scripts/scene_builder.py、voxel_art.py 058267536b99，GPL-3.0。
下列原建模函数按名移入，保留原话和算法。删除插件发现、路径、参数解析和写文件。
工坊只取内存队列，BoundsDB 改读底座与当前库实物。提交、锁、版本和导出统一走工坊。
"""
from __future__ import annotations
import math
import random
from pathlib import Path
from typing import Any
from .library.疯狂世界.scripts.offline_gia.prefab_id import parse_prefab_id


class BoundsDB:
    def __init__(self, measured_path=None):
        self.tables={}

    def info(self,pid):
        from ..protocol import get_primitive_spec
        from ..assets import native
        if pid not in self.tables:
            try:
                spec=get_primitive_spec(pid,include_extra=True)
                lo,hi=spec['bounds_min_blender'],spec['bounds_max_blender']
            except KeyError:
                pts,_=native.actual(pid)
                lo,hi=pts.min(axis=0).tolist(),pts.max(axis=0).tolist()
            self.tables[pid]=dict(lo=lo,hi=hi,source='workshop')
        return self.tables[pid]

# Verified official primitive prefab IDs (all centered at [-0.5, +0.5] in local space)
P_BOX = 10009001      # 长方体 1x1x1
P_SPHERE = 10009002   # 球体 1x1x1
P_PLANE = 10009003    # 平面 1x1x0
P_PRISM = 10009004    # 三棱柱 0.87x0.75x1.0
P_CYL = 10009008      # 圆柱 1x1x1
P_CONE = 10009009     # 圆锥 1x1x1


def rgba_to_ints(rgba) -> tuple[int, int]:
    r = max(0, min(255, int(round(float(rgba[0]) * 255))))
    g = max(0, min(255, int(round(float(rgba[1]) * 255))))
    b = max(0, min(255, int(round(float(rgba[2]) * 255))))
    a = max(0, min(255, int(round(float(rgba[3] if len(rgba) > 3 else 1.0) * 255))))
    rgb = (r << 16) | (g << 8) | b
    argb = (a << 24) | rgb
    return rgb, argb


# ---------------------------------------------------------------------------
# Yaw helpers. GIL yaw (rotation.y) is CLOCKWISE seen from above, Blender headings are CCW from +X.
# For a local axis whose Blender heading at yaw=0 is `local_axis_deg`, pointing it at `heading_deg`
# needs   yaw = local_axis_deg - heading_deg   (never `heading + k`).
#   LOCAL_X  : long axis of boxes / wall panels / roofs                     -> 0
#   RX90_DISC: normal of a disc (cylinder/gear/porthole) placed with rx=90  -> 90
# ---------------------------------------------------------------------------
LOCAL_X = 0.0
RX90_DISC = 90.0


def heading_to_yaw(heading_deg: float, local_axis_deg: float = LOCAL_X) -> float:
    """GIL yaw (deg, -180..180) that turns a local axis toward a Blender heading (CCW from +X)."""
    return (local_axis_deg - heading_deg + 180.0) % 360.0 - 180.0


def tangent_yaw(phi_deg: float, local_axis_deg: float = LOCAL_X) -> float:
    """Yaw laying the local axis along the circle tangent at polar angle phi (CCW from +X)."""
    return heading_to_yaw(phi_deg + 90.0, local_axis_deg)


def radial_yaw(phi_deg: float, local_axis_deg: float = LOCAL_X, outward: bool = True) -> float:
    """Yaw pointing the local axis radially outward (or inward) at polar angle phi."""
    return heading_to_yaw(phi_deg if outward else phi_deg + 180.0, local_axis_deg)


# ---------------------------------------------------------------------------
class Assembly:
    """Reusable local-space component group that flattens into independent static entities."""

    def __init__(self, name: str = "assembly"):
        self.name = name
        self.items: list[dict[str, Any]] = []

    def add(
        self,
        prefab_id: int | str,
        name: str,
        x: float,
        y: float,
        z: float,
        sx: float = 1.0,
        sy: float = 1.0,
        sz: float = 1.0,
        *,
        yaw: float = 0.0,
        rx: float = 0.0,
        rz: float = 0.0,
        color=None,
        opacity: float | None = None,
        blend_mode: int | str | None = None,
        float_ok: bool = False,
        fill_material: int | None = None,
        collision: bool = True,
        climbable: bool = True,
    ) -> "Assembly":
        self.items.append({
            "prefab_id": parse_prefab_id(prefab_id),
            "name": name,
            "x": float(x), "y": float(y), "z": float(z),
            "sx": float(sx), "sy": float(sy), "sz": float(sz),
            "yaw": float(yaw), "rx": float(rx), "rz": float(rz),
            "color": color, "opacity": opacity, "blend_mode": blend_mode,
            "float_ok": bool(float_ok), "fill_material": fill_material,
            "collision": bool(collision), "climbable": bool(climbable),
        })
        return self

    def box(self, name: str, x0: float, x1: float, y0: float, y1: float, z0: float, z1: float,
            color, *, yaw: float = 0.0, rx: float = 0.0, rz: float = 0.0, opacity: float | None = None,
            collision: bool = True, climbable: bool = True) -> "Assembly":
        return self.add(
            P_BOX, name, (x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5,
            abs(x1 - x0), abs(y1 - y0), abs(z1 - z0),
            yaw=yaw, rx=rx, rz=rz, color=color, opacity=opacity,
            collision=collision, climbable=climbable,
        )

    def cyl(self, name: str, cx: float, cy: float, z0: float, z1: float, dia: float,
            color, *, opacity: float | None = None, collision: bool = True, climbable: bool = True) -> "Assembly":
        return self.add(
            P_CYL, name, cx, cy, (z0 + z1) * 0.5, dia, dia, abs(z1 - z0),
            color=color, opacity=opacity, collision=collision, climbable=climbable,
        )

    def sphere(self, name: str, cx: float, cy: float, cz: float, dx: float, dy: float, dz: float,
               color, *, opacity: float | None = None, collision: bool = True, climbable: bool = True) -> "Assembly":
        return self.add(
            P_SPHERE, name, cx, cy, cz, dx, dy, dz,
            color=color, opacity=opacity, collision=collision, climbable=climbable,
        )


class MiliastraSceneBuilder:
    """Authoring helper converting Blender world (X, Y, Z_up) -> GIL (x=X, y=Z_up, z=Y).

    Rotation note:
      `yaw` (GIL rotation.y) rotates clockwise when viewed from +Z above (opposite of Blender +Z CCW).
      For example, on `20002143` (default quadrant -X,+Y): yaw=0 -> (-X,+Y), yaw=90 -> (+X,+Y),
      yaw=180 -> (+X,-Y), yaw=270 -> (-X,-Y).
    """

    def __init__(self, scene_name: str = "千星奇域场景", start_id: int = 10001, bounds_path: str | Path | None = None):
        self.scene_name = scene_name
        self.entities: list[dict[str, Any]] = []
        self.next_id = start_id
        self.categories: dict[str, int] = {}
        self.color_map: dict[int, list[float]] = {}
        self.appearance_map: dict[int, dict[str, Any]] = {}  # local_id -> {rgba, opacity, blend_mode}
        self.expected_float: set[int] = set()  # local_ids exempt from grounding warnings (hanging/floating by design)
        self.vistas: list[dict[str, Any]] = []  # Blender-space signature camera viewpoints written to <request>.vistas.json
        self.warnings: list[str] = []
        self.bounds_path = bounds_path
        self._bounds: BoundsDB | None = None

    @property
    def bounds(self) -> BoundsDB:
        if self._bounds is None:
            self._bounds = BoundsDB(self.bounds_path)
        return self._bounds

    def add_entity(
        self,
        cat: str,
        prefab_id: int | str,
        name: str,
        bx: float,
        by: float,
        bz: float,
        sx: float = 1.0,
        sy: float = 1.0,
        sz: float = 1.0,
        rx: float = 0.0,
        ry: float = 0.0,
        rz: float = 0.0,
        color: list[float] | tuple[float, ...] | None = None,
        opacity: float | None = None,
        blend_mode: int | str | None = None,
        float_ok: bool = False,
        fill_material: int | None = None,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        """Queue one prefab. `opacity` is percent 0-100 (needs `color`); `float_ok` marks designed floating/hanging parts."""
        if opacity is not None:
            if color is None:
                raise ValueError("opacity requires an explicit color (custom_color_enabled)")
            if not 0.0 <= float(opacity) <= 100.0:
                raise ValueError(f"opacity must be 0..100 percent, got {opacity}")
        pid = parse_prefab_id(prefab_id)
        if len(self.entities)>=10000:raise ValueError("单次最多规划一万件，请分区生成")
        eid = self.next_id
        self.next_id += 1
        self.categories[cat] = self.categories.get(cat, 0) + 1
        if float_ok:
            self.expected_float.add(eid)
        ent: dict[str, Any] = {
            "local_id": eid,
            "prefab_id": pid,
            "name": name,
            "position": {"x": round(float(bx), 4), "y": round(float(bz), 4), "z": round(float(by), 4)},
            "rotation": {"x": round(float(rx), 4), "y": round(float(ry), 4), "z": round(float(rz), 4)},
            "scale": {"x": round(float(sx), 4), "y": round(float(sz), 4), "z": round(float(sy), 4)},
            "collision": {"is_active": bool(collision), "penetrable": bool(climbable)},
        }
        if color is not None or fill_material is not None:
            rgba = [round(float(c), 4) for c in (list(color if color is not None else (1, 1, 1, 1)) + [1.0])[:4]]
            rgb, argb = rgba_to_ints(rgba)
            ent["appearance"] = {
                "custom_color_enabled": color is not None,
                "override_decor_color": False,
                "color_argb": argb,
                "color_rgb": rgb,
                "color": rgba,
                "opacity": float(100.0 if opacity is None else opacity),
                "blend_mode": int(6700 if blend_mode is None else blend_mode),
                "custom_material_enabled": fill_material is not None,
                "override_decor_material": False,
                "fill_material": int(fill_material) if fill_material is not None else 0,
            }
            if color is not None:
                self.color_map[eid] = rgba
                self.appearance_map[eid] = {
                    "rgba": rgba,
                    "opacity": ent["appearance"]["opacity"],
                    "blend_mode": ent["appearance"]["blend_mode"],
                }
        self.entities.append(ent)
        return eid

    def box(
        self,
        cat: str,
        name: str,
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        z0: float,
        z1: float,
        color: list[float] | tuple[float, ...],
        ry: float = 0.0,
        rx: float = 0.0,
        rz: float = 0.0,
        opacity: float | None = None,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        cx, cy, cz = (x0 + x1) * 0.5, (y0 + y1) * 0.5, (z0 + z1) * 0.5
        sx, sy, sz = abs(x1 - x0), abs(y1 - y0), abs(z1 - z0)
        return self.add_entity(cat, P_BOX, name, cx, cy, cz, sx, sy, sz, rx=rx, ry=ry, rz=rz,
                               color=color, opacity=opacity, collision=collision, climbable=climbable)

    def cyl(
        self,
        cat: str,
        name: str,
        cx: float,
        cy: float,
        z0: float,
        z1: float,
        dia: float,
        color: list[float] | tuple[float, ...],
        opacity: float | None = None,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        return self.add_entity(cat, P_CYL, name, cx, cy, (z0 + z1) * 0.5, dia, dia, abs(z1 - z0),
                               color=color, opacity=opacity, collision=collision, climbable=climbable)

    def sphere(
        self,
        cat: str,
        name: str,
        cx: float,
        cy: float,
        cz: float,
        dx: float,
        dy: float,
        dz: float,
        color: list[float] | tuple[float, ...],
        opacity: float | None = None,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        return self.add_entity(cat, P_SPHERE, name, cx, cy, cz, dx, dy, dz,
                               color=color, opacity=opacity, collision=collision, climbable=climbable)

    def prefab(
        self,
        cat: str,
        prefab_id: int | str,
        name: str,
        bx: float,
        by: float,
        bz: float,
        sx: float = 1.0,
        sy: float = 1.0,
        sz: float = 1.0,
        yaw: float = 0.0,
        rx: float = 0.0,
        rz: float = 0.0,
        color: list[float] | tuple[float, ...] | None = None,
        opacity: float | None = None,
        blend_mode: int | str | None = None,
        float_ok: bool = False,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        return self.add_entity(
            cat, prefab_id, name, bx, by, bz, sx, sy, sz, rx=rx, ry=yaw, rz=rz,
            color=color, opacity=opacity, blend_mode=blend_mode, float_ok=float_ok,
            collision=collision, climbable=climbable,
        )

    def add_vista(
        self,
        name: str,
        location: tuple[float, float, float] | list[float],
        target: tuple[float, float, float] | list[float],
        *,
        lens: float = 35.0,
    ) -> dict[str, Any]:
        """Register a named signature-vista camera (Blender world coords) saved to <request>.vistas.json."""
        v = {
            "name": str(name),
            "location": [round(float(x), 3) for x in location[:3]],
            "target": [round(float(x), 3) for x in target[:3]],
            "lens": round(float(lens), 2),
        }
        self.vistas.append(v)
        return v

    # -- blockout stage (never ships: build_and_save rejects category "blockout") ----------
    def mass(self, name: str, x: float, y: float, w: float, d: float, z0: float, h: float,
             color=(0.86, 0.86, 0.86, 1.0), yaw: float = 0.0) -> int:
        """White-model volume (native box) centered on (x, y) with base at z0."""
        return self.add_entity("blockout", P_BOX, name, x, y, z0 + h * 0.5, w, d, h, ry=yaw, color=list(color))

    # -- grounded placement from measured bounds -----------------------------------------
    def size(self, pid: int) -> tuple[float, float, float]:
        i = self.bounds.info(pid)
        return tuple(i["hi"][k] - i["lo"][k] for k in range(3))  # type: ignore[return-value]

    def fit(
        self,
        cat: str,
        name: str,
        pid: int,
        x: float,
        y: float,
        z_ref: float = 0.0,
        *,
        anchor: str = "bottom",
        w: float | None = None,
        d: float | None = None,
        h: float | None = None,
        uniform_w: float | None = None,
        yaw: float = 0.0,
        color=None,
        opacity: float | None = None,
        blend_mode: int | str | None = None,
        sink: float = 0.0,
        float_ok: bool = False,
        collision: bool = True,
        climbable: bool = True,
    ) -> int:
        """Place `pid` so its TRUE measured `anchor` face (bottom|center|top) sits at world Z `z_ref`.

        Fixes pivot differences (lantern origin at top, rail origin centered, ruin column root below 0).
        w/d/h rescale to a target X/Y/Z size; `uniform_w` scales all axes so X == uniform_w.
        `sink` embeds the part into the surface (down for bottom anchor, up for top anchor).
        Supports horizontal `yaw`; for tilted pitch/roll (`rx`/`rz` != 0), use `prefab()` with explicit position.
        """
        if anchor not in ("bottom", "center", "top"):
            raise ValueError(f"anchor must be bottom|center|top, got {anchor!r}")
        i = self.bounds.info(pid)
        if i.get("source") == "catalog":
            msg = f"prefab {pid} grounded from catalog bounds (search index only); run prefab_bounds.py"
            if msg not in self.warnings:
                self.warnings.append(msg)
        bw, bd, bh = (i["hi"][k] - i["lo"][k] for k in range(3))
        sx = sy = sz = 1.0
        if uniform_w:
            sx = sy = sz = float(uniform_w) / bw if bw else 1.0
        if w:
            sx = float(w) / bw if bw else 1.0
        if d:
            sy = float(d) / bd if bd else 1.0
        if h:
            sz = float(h) / bh if bh else 1.0
        ref_local = {"bottom": i["lo"][2], "top": i["hi"][2], "center": 0.5 * (i["lo"][2] + i["hi"][2])}[anchor]
        z = z_ref - ref_local * sz + (sink if anchor == "top" else -sink if anchor == "bottom" else 0.0)
        return self.prefab(cat, pid, name, x, y, z, sx=sx, sy=sy, sz=sz, yaw=yaw, color=color,
                           opacity=opacity, blend_mode=blend_mode, float_ok=float_ok, collision=collision, climbable=climbable)

    # -- repetition helpers (yaw handled with the clockwise convention) -------------------
    def run_line(self, cat, name, pid, p0, p1, z_floor=0.0, *, local_axis_deg=LOCAL_X, yaw=0.0,
                 spacing=None, overlap=0.04, color=None, sink=0.0, skip=(), lift=0.0,
                 collision=True, climbable=True):
        """Repeat `pid` from p0 to p1; its local axis is laid along the line. `yaw` is an extra offset."""
        (x0, y0), (x1, y1) = p0, p1
        length = math.hypot(x1 - x0, y1 - y0)
        sz3 = self.size(pid)
        w = sz3[1] if round(local_axis_deg) % 180 == 90 else sz3[0]
        step = spacing if spacing else max(0.2, w * (1.0 - overlap))
        heading = math.degrees(math.atan2(y1 - y0, x1 - x0)) if length > 1e-6 else 0.0
        out = []
        for k in range(max(1, int(length // step) + 1)):
            t = (k * step + step * 0.5) / length if length > 1e-6 else 0.0
            if t > 1.0:
                break
            if k in skip:
                continue
            out.append(self.fit(cat, f"{name}{k}", pid, x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, z_floor + lift,
                                yaw=heading_to_yaw(heading, local_axis_deg) + yaw, color=color, sink=sink,
                                collision=collision, climbable=climbable))
        return out

    def arc_line(self, cat, name, pid, cx, cy, radius, z_floor, a0_deg, a1_deg, count, *,
                 facing="tangent", local_axis_deg=LOCAL_X, color=None, sink=0.0,
                 collision=True, climbable=True):
        """Place `count` copies on an arc. facing: tangent | radial_out | radial_in."""
        if facing not in ("tangent", "radial_out", "radial_in"):
            raise ValueError(f"facing must be tangent|radial_out|radial_in, got {facing!r}")
        out = []
        full_circle = math.isclose(abs(a1_deg - a0_deg), 360.0, abs_tol=1e-8)
        intervals = max(1, count if full_circle else count - 1)
        for k in range(count):
            phi = a0_deg + (a1_deg - a0_deg) * (k / intervals)
            a = math.radians(phi)
            yaw = (tangent_yaw(phi, local_axis_deg) if facing == "tangent"
                   else radial_yaw(phi, local_axis_deg, outward=(facing == "radial_out")))
            out.append(self.fit(cat, f"{name}{k}", pid, cx + radius * math.cos(a), cy + radius * math.sin(a),
                                z_floor, yaw=yaw, color=color, sink=sink,
                                collision=collision, climbable=climbable))
        return out

    def scatter(self, cat, name, pid, x0, y0, x1, y1, count, z_floor=0.0, seed=7, smin=0.8, smax=1.2,
                color=None, sink=0.05, collision=True, climbable=True):
        rng = random.Random(seed)
        out = []
        for k in range(count):
            s = rng.uniform(smin, smax)
            out.append(self.fit(cat, f"{name}{k}", pid, rng.uniform(min(x0, x1), max(x0, x1)),
                                rng.uniform(min(y0, y1), max(y0, y1)), z_floor, uniform_w=self.size(pid)[0] * s,
                                yaw=rng.uniform(-180, 180), color=color, sink=sink,
                                collision=collision, climbable=climbable))
        return out

    def scatter_avoid(
        self,
        cat: str,
        name: str,
        pid: int,
        x0: float,
        y0: float,
        x1: float,
        y1: float,
        count: int,
        z_floor: float = 0.0,
        *,
        avoid: list[tuple[float, ...]] | tuple[tuple[float, ...], ...] = (),
        min_dist: float = 0.0,
        agent_radius: float = 0.0,
        seed: int = 7,
        smin: float = 0.8,
        smax: float = 1.2,
        color=None,
        sink: float = 0.05,
        collision: bool = True,
        climbable: bool = True,
        max_attempts: int | None = None,
    ) -> list[int]:
        """Scatter `pid` while avoiding rects `(ax0, ay0, ax1, ay1)`, circles `(cx, cy, r)`, and `min_dist`.

        `agent_radius` expands every avoid zone outward so large rocks/trees do not clip into walls or roads.
        """
        rng = random.Random(seed)
        lo_x, hi_x = min(x0, x1), max(x0, x1)
        lo_y, hi_y = min(y0, y1), max(y0, y1)
        limit = max_attempts or max(200, count * 40)
        placed_pts: list[tuple[float, float]] = []
        out: list[int] = []
        base_w = self.size(pid)[0]
        pad = max(0.0, float(agent_radius))

        def blocked(px: float, py: float) -> bool:
            for zone in avoid:
                if len(zone) == 3:
                    cx, cy, rad = zone
                    r_eff = rad + pad
                    if (px - cx) ** 2 + (py - cy) ** 2 <= r_eff * r_eff:
                        return True
                elif len(zone) == 4:
                    ax0, ay0, ax1, ay1 = zone
                    if min(ax0, ax1) - pad <= px <= max(ax0, ax1) + pad and min(ay0, ay1) - pad <= py <= max(ay0, ay1) + pad:
                        return True
            if min_dist > 0.0:
                md2 = min_dist * min_dist
                if any((px - ox) ** 2 + (py - oy) ** 2 < md2 for ox, oy in placed_pts):
                    return True
            return False

        for _ in range(limit):
            if len(out) >= count:
                break
            px, py = rng.uniform(lo_x, hi_x), rng.uniform(lo_y, hi_y)
            if blocked(px, py):
                continue
            s = rng.uniform(smin, smax)
            placed_pts.append((px, py))
            out.append(self.fit(
                cat, f"{name}{len(out)}", pid, px, py, z_floor,
                uniform_w=base_w * s, yaw=rng.uniform(-180, 180),
                color=color, sink=sink, collision=collision, climbable=climbable,
            ))
        return out

    def spline_line(
        self,
        cat: str,
        name: str,
        pid: int,
        points: list[tuple[float, ...]],
        z_floor: float = 0.0,
        *,
        local_axis_deg: float = LOCAL_X,
        yaw: float = 0.0,
        spacing: float | None = None,
        overlap: float = 0.04,
        color=None,
        sink: float = 0.0,
        collision: bool = True,
        climbable: bool = True,
        samples_per_seg: int = 24,
    ) -> list[int]:
        """Lay `pid` along a smooth Catmull-Rom curve through 2D/3D control points, oriented tangent to the path."""
        if len(points) < 2:
            raise ValueError("spline_line requires at least 2 control points")
        pts = [(float(p[0]), float(p[1]), float(p[2]) if len(p) >= 3 else float(z_floor)) for p in points]
        ext = [pts[0]] + pts + [pts[-1]]
        dense: list[tuple[float, float, float]] = []
        for i in range(len(pts) - 1):
            p0, p1, p2, p3 = ext[i], ext[i + 1], ext[i + 2], ext[i + 3]
            steps = samples_per_seg if i == len(pts) - 2 else samples_per_seg
            for s_idx in range(steps + (1 if i == len(pts) - 2 else 0)):
                t = s_idx / steps
                t2, t3 = t * t, t * t * t
                xyz = tuple(
                    0.5 * ((2 * p1[c]) + (-p0[c] + p2[c]) * t + (2 * p0[c] - 5 * p1[c] + 4 * p2[c] - p3[c]) * t2
                           + (-p0[c] + 3 * p1[c] - 3 * p2[c] + p3[c]) * t3)
                    for c in range(3)
                )
                dense.append(xyz)  # type: ignore[arg-type]

        cum = [0.0]
        for a, b in zip(dense, dense[1:]):
            cum.append(cum[-1] + math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]))
        total_len = cum[-1]
        if total_len <= 1e-6:
            return []

        sz3 = self.size(pid)
        w = sz3[1] if round(local_axis_deg) % 180 == 90 else sz3[0]
        step = spacing if spacing else max(0.2, w * (1.0 - overlap))
        n_items = max(1, int(total_len // step))
        out: list[int] = []
        seg_idx = 0
        for k in range(n_items):
            dist = (k + 0.5) * (total_len / n_items)
            while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < dist:
                seg_idx += 1
            seg_len = max(1e-9, cum[seg_idx + 1] - cum[seg_idx])
            frac = (dist - cum[seg_idx]) / seg_len
            a, b = dense[seg_idx], dense[seg_idx + 1]
            px = a[0] + (b[0] - a[0]) * frac
            py = a[1] + (b[1] - a[1]) * frac
            pz = a[2] + (b[2] - a[2]) * frac
            heading = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            out.append(self.fit(
                cat, f"{name}{k}", pid, px, py, pz,
                yaw=heading_to_yaw(heading, local_axis_deg) + yaw,
                color=color, sink=sink, collision=collision, climbable=climbable,
            ))
        return out

    def place_assembly(
        self,
        cat: str,
        prefix: str,
        assembly: Assembly,
        bx: float,
        by: float,
        bz: float = 0.0,
        *,
        yaw: float = 0.0,
        scale: float = 1.0,
        mirror_x: bool = False,
        collision: bool | None = None,
        climbable: bool | None = None,
    ) -> list[int]:
        """Instantiate an `Assembly` as flat independent static entities (no host or parenting)."""
        if scale <= 0:
            raise ValueError(f"Assembly scale must be positive, got {scale}")
        theta = math.radians(-yaw)  # GIL yaw is clockwise around +Z
        ct, st = math.cos(theta), math.sin(theta)
        out: list[int] = []
        for item in assembly.items:
            lx = (-item["x"] if mirror_x else item["x"]) * scale
            ly = item["y"] * scale
            lz = item["z"] * scale
            wx = bx + lx * ct - ly * st
            wy = by + lx * st + ly * ct
            wz = bz + lz
            local_yaw = -item["yaw"] if mirror_x else item["yaw"]
            final_yaw = ((local_yaw + yaw + 180.0) % 360.0) - 180.0
            final_rz = -item["rz"] if mirror_x else item["rz"]
            out.append(self.add_entity(
                cat, item["prefab_id"], f"{prefix}{item['name']}",
                wx, wy, wz,
                item["sx"] * scale, item["sy"] * scale, item["sz"] * scale,
                rx=item["rx"], ry=final_yaw, rz=final_rz,
                color=item["color"], opacity=item["opacity"], blend_mode=item["blend_mode"],
                float_ok=item["float_ok"], fill_material=item["fill_material"],
                collision=item["collision"] if collision is None else bool(collision),
                climbable=item["climbable"] if climbable is None else bool(climbable),
            ))
        return out


def parse_voxels(doc: dict) -> dict[tuple[int, int, int], tuple[int, int, int]]:
    """Parse arrays or objects in `voxels` with RGB or opaque RGBA colors."""
    raw = doc.get("voxels")
    if not isinstance(raw, list) or not raw:
        raise ValueError("Input JSON must contain a nonempty 'voxels' array")
    grid: dict[tuple[int, int, int], tuple[int, int, int]] = {}
    for idx, item in enumerate(raw):
        if isinstance(item, list) and len(item) == 4:
            x, y, z, col = item
        elif isinstance(item, dict):
            x, y, z, col = item.get("x"), item.get("y"), item.get("z"), item.get("color")
        else:
            raise ValueError(f"Voxel {idx}: expected [x, y, z, [r,g,b]] or {{x,y,z,color}}")
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (x, y, z)):
            raise ValueError(f"Voxel {idx}: coordinates must be integers")
        if not isinstance(col, list) or len(col) not in (3, 4) or not all(isinstance(c, int) and 0 <= c <= 255 for c in col):
            raise ValueError(f"Voxel {idx}: color must be RGB/RGBA ints in 0..255")
        if len(col) == 4 and col[3] != 255:
            raise ValueError(f"Voxel {idx}: omit empty cells and use only opaque voxel colors (alpha 255)")
        grid[(x, y, z)] = (col[0], col[1], col[2])
    return grid


def merge_voxels_3d(grid: dict[tuple[int, int, int], tuple[int, int, int]]) -> list[dict]:
    """Greedy 3D cuboid merging: collapses contiguous same-color voxels into axis-aligned boxes."""
    remaining = dict(grid)
    boxes: list[dict] = []
    for key in sorted(grid.keys(), key=lambda p: (p[2], p[1], p[0])):
        if key not in remaining:
            continue
        color = remaining[key]
        x0, y0, z0 = key
        x1 = x0 + 1
        while (x1, y0, z0) in remaining and remaining[(x1, y0, z0)] == color:
            x1 += 1
        y1 = y0 + 1
        while all((x, y1, z0) in remaining and remaining[(x, y1, z0)] == color for x in range(x0, x1)):
            y1 += 1
        z1 = z0 + 1
        while all(
            (x, y, z1) in remaining and remaining[(x, y, z1)] == color
            for y in range(y0, y1)
            for x in range(x0, x1)
        ):
            z1 += 1
        for z in range(z0, z1):
            for y in range(y0, y1):
                for x in range(x0, x1):
                    del remaining[(x, y, z)]
        boxes.append({"bounds": (x0, y0, z0, x1, y1, z1), "color": color})
    return boxes


