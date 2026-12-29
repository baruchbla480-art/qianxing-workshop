"""Locked-manifest rendering, visual diff sheets, alpha-cutout dual-BVH visibility
& occlusion attribution, spatial/exposure diagnostics, and closed-loop occlusion fixes.

Ported & Modified Portions (GPL-3.0 Attribution):
  - Manifest integrity checking and before/after comparison sheet architecture are
    adapted from `miliastra-crazyworld-3d-modeling/scripts/compare_vistas.py`
    (GPL-3.0, commit 98f0f770).
    Modified on 2026-12-26 by AntiGravity to support 5 lighting presets, clay-gray
    override, Windows Chinese TrueType fonts, 3-row color/grayscale/zoom layouts
    with pixel/luminance diff statistics, and multi-variant comparison strips.

Independently Implemented Portions:
  - Alpha-cutout UV-sampled dual-BVH raycast (`analyze_visibility_bpy`) supporting
    both Yuanxing foliage Blue-channel cutout masks (e.g. 20001199, 20002359) and
    standard PNG Alpha channels, with `MAPPING` node transforms and penetration tracing.
  - Legitimate support recognition (metadata `is_support_of` + geometric bottom contact).
  - Out-of-frame detection, frame-edge warning, and 2x auto-refinement for small targets.
  - Image exposure & Miliastra high-white (#F4F3F7) overexposure diagnostics.
  - Name-independent, rotation- and mirror-invariant 6x6x6 voxel repetition detector.
  - Canopy-eave BVH overlap & window vista unobstructedness check.
  - Walkway human-envelope & camera-corridor clearance check (Master Outline 06.5 / 06.8).
  - Foreground clutter analysis and closed-loop occlusion fix decider.
"""
from __future__ import annotations

from collections import defaultdict
import hashlib
import json
import math
from pathlib import Path
import struct
from typing import Any
import zlib

import numpy as np

from . import SCHEMA_VERSION

MANIFEST_VERSION = 2

# ---------------------------------------------------------------------------
# Lighting presets (local Blender preview; NEVER claimed as in-game verified)
# ---------------------------------------------------------------------------

LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "day": {
        "label": "晴朗日间",
        "bg_color": [0.74, 0.84, 0.94, 1.0],
        "bg_strength": 0.95,
        "sun_energy": 3.0,
        "sun_color": [1.0, 0.97, 0.91],
        "sun_rot_deg": [52.0, 14.0, 34.0],
        "sun_angle_deg": 2.0,
        "spawn_lamp_points": False,
        "note": "晴朗日间本地预览照明（非千星实机光照）",
    },
    "overcast": {
        "label": "阴天灰模/雪地对照",
        "bg_color": [0.60, 0.63, 0.66, 1.0],
        "bg_strength": 0.78,
        "sun_energy": 1.15,
        "sun_color": [0.96, 0.97, 1.0],
        "sun_rot_deg": [45.0, 12.0, 24.0],
        "sun_angle_deg": 28.0,
        "spawn_lamp_points": False,
        "note": "阴天均匀漫射本地预览，适合白模/雪地/剪影对照",
    },
    "dusk": {
        "label": "黄昏斜阳+暖灯",
        "bg_color": [0.28, 0.30, 0.48, 1.0],
        "bg_strength": 0.48,
        "sun_energy": 2.2,
        "sun_color": [1.0, 0.64, 0.34],
        "sun_rot_deg": [76.0, 8.0, 55.0],
        "sun_angle_deg": 4.0,
        "spawn_lamp_points": True,
        "lamp_energy": 38.0,
        "lamp_color": [1.0, 0.72, 0.38],
        "lamp_radius": 0.16,
        "note": "黄昏斜阳+局部暖灯预览（仅本地预览点光，千星实机未验）",
    },
    "night": {
        "label": "夜景冷天光+局部暖灯",
        "bg_color": [0.05, 0.08, 0.16, 1.0],
        "bg_strength": 0.28,
        "sun_energy": 0.35,
        "sun_color": [0.58, 0.72, 1.0],
        "sun_rot_deg": [55.0, -18.0, -40.0],
        "sun_angle_deg": 8.0,
        "spawn_lamp_points": True,
        "lamp_energy": 68.0,
        "lamp_color": [1.0, 0.70, 0.36],
        "lamp_radius": 0.18,
        "note": "夜景冷天光+ag_role==lamp 局部暖色点光（仅本地预览点光，千星实机未验）",
    },
    "interior": {
        "label": "室内柔和补光",
        "bg_color": [0.24, 0.27, 0.33, 1.0],
        "bg_strength": 0.38,
        "sun_energy": 1.25,
        "sun_color": [1.0, 0.95, 0.88],
        "sun_rot_deg": [62.0, 20.0, 25.0],
        "sun_angle_deg": 12.0,
        "spawn_lamp_points": True,
        "lamp_energy": 45.0,
        "lamp_color": [1.0, 0.82, 0.58],
        "lamp_radius": 0.20,
        "note": "室内窗光+局部暖灯预览（仅本地预览点光，千星实机未验）",
    },
}

CHINESE_FONT_CANDIDATES: tuple[str, ...] = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    "msyh.ttc",
    "simhei.ttf",
    "DejaVuSans.ttf",
)


# ---------------------------------------------------------------------------
# Generic helpers
# ---------------------------------------------------------------------------

def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _round_vec(vec, digits: int = 6) -> list[float]:
    return [round(float(v), digits) for v in vec]


def _normalize_vistas(vistas: list[dict[str, Any]] | dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if isinstance(vistas, dict):
        for name, cfg in vistas.items():
            entry = dict(cfg)
            entry.setdefault("name", str(name))
            items.append(entry)
    else:
        for cfg in vistas:
            items.append(dict(cfg))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in items:
        name = str(entry.get("name") or "").strip()
        if not name:
            raise ValueError("Vista entry must define a non-empty 'name'")
        if name in seen:
            raise ValueError(f"Duplicate vista name: {name!r}")
        seen.add(name)
        loc = entry.get("camera_location", entry.get("location"))
        tgt = entry.get("camera_target", entry.get("target"))
        if loc is None or tgt is None or len(loc) != 3 or len(tgt) != 3:
            raise ValueError(f"Vista {name!r} requires 3D 'location'/'camera_location' and 'target'/'camera_target'")
        out.append({
            "name": name,
            "camera_location": _round_vec(loc, 6),
            "camera_target": _round_vec(tgt, 6),
            "lens": round(float(entry.get("lens", 35.0)), 4),
            "sensor_width": round(float(entry.get("sensor_width", 36.0)), 4),
            "clip_start": round(float(entry.get("clip_start", 0.05)), 4),
            "clip_end": round(float(entry.get("clip_end", 300.0)), 4),
            "hide_collections": sorted(str(c) for c in (entry.get("hide_collections") or [])),
            "cutaway": entry.get("cutaway", False),
            "hide_backdrop": bool(entry.get("hide_backdrop", False)),
            "scale_mannequin": bool(entry.get("scale_mannequin", False)),
        })
    return out


def _matches_id_or_prefix(obj, targets: set[str]) -> bool:
    pid = str(obj.get("ag_part_id") or "")
    name = obj.name
    if pid in targets or name in targets:
        return True
    for t in targets:
        if t and (pid.startswith(t) or name.startswith(t)):
            return True
    return False


def _is_obj_visible(obj) -> bool:
    if obj.hide_render:
        return False
    try:
        if not obj.visible_get():
            return False
    except Exception:
        if obj.hide_viewport:
            return False
    return True


def _load_font(size: int):
    from PIL import ImageFont

    for cand in CHINESE_FONT_CANDIDATES:
        p = Path(cand)
        if p.is_file():
            try:
                return ImageFont.truetype(str(p), size), str(p)
            except OSError:
                continue
        else:
            try:
                return ImageFont.truetype(cand, size), cand
            except OSError:
                continue
    return ImageFont.load_default(), "PIL.default"


def _camera_basis(
    cam_loc: tuple[float, float, float] | list[float],
    cam_target: tuple[float, float, float] | list[float],
    lens: float,
    resolution: tuple[int, int],
    sensor_width: float = 36.0,
) -> dict[str, Any]:
    origin = np.asarray(cam_loc, dtype=np.float64)
    target = np.asarray(cam_target, dtype=np.float64)
    fwd = target - origin
    f_len = float(np.linalg.norm(fwd))
    if f_len < 1e-9:
        raise ValueError("Camera location and target cannot coincide")
    fwd = fwd / f_len
    world_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    right = np.cross(fwd, world_up)
    if float(np.linalg.norm(right)) < 1e-6:
        right = np.cross(fwd, np.array([0.0, 1.0, 0.0], dtype=np.float64))
    right = right / float(np.linalg.norm(right))
    up = np.cross(right, fwd)
    up = up / float(np.linalg.norm(up))

    w, h = int(resolution[0]), int(resolution[1])
    if w >= h:
        tan_half_x = (float(sensor_width) * 0.5) / float(lens)
        tan_half_y = tan_half_x * (h / max(w, 1))
    else:
        tan_half_y = (float(sensor_width) * 0.5) / float(lens)
        tan_half_x = tan_half_y * (w / max(h, 1))

    return {
        "origin": origin,
        "forward": fwd,
        "right": right,
        "up": up,
        "tan_half_x": tan_half_x,
        "tan_half_y": tan_half_y,
        "width": w,
        "height": h,
    }


def _project_point_ndc(cam: dict[str, Any], pt: np.ndarray) -> tuple[float, float, float]:
    """Project 3D world point to NDC (x in [-1,1], y in [-1,1], depth along forward)."""
    rel = np.asarray(pt, dtype=np.float64) - cam["origin"]
    z = float(np.dot(rel, cam["forward"]))
    if z <= 1e-6:
        return (float("nan"), float("nan"), z)
    x = float(np.dot(rel, cam["right"])) / (z * cam["tan_half_x"])
    y = float(np.dot(rel, cam["up"])) / (z * cam["tan_half_y"])
    return (x, y, z)


# ---------------------------------------------------------------------------
# 1. Locked-Manifest Rendering & Comparison Sheets
# ---------------------------------------------------------------------------

def _get_or_create_node_tree(datablock):
    tree = getattr(datablock, "node_tree", None)
    if tree is None:
        datablock.use_nodes = True
        tree = datablock.node_tree
    return tree


def render_vistas_bpy(
    scene,
    vistas: list[dict[str, Any]] | dict[str, dict[str, Any]],
    out_dir: str | Path,
    *,
    lighting: str = "day",
    resolution: tuple[int, int] = (1280, 720),
    clay_gray: bool = False,
    hide_collections: list[str] | set[str] | None = None,
    engine: str = "BLENDER_EEVEE",
    exposure: float = 0.0,
    view_transform: str = "Standard",
) -> dict[str, Any]:
    """Render locked vista list with one of 5 lighting presets and tamper-evident render_manifest.json.

    Non-destructively restores original scene world, lights, camera, materials (when clay_gray=True),
    and collection render visibility in a finally block.
    """
    import bpy
    from mathutils import Vector

    if lighting not in LIGHTING_PRESETS:
        raise ValueError(f"Unsupported lighting preset {lighting!r}; expected one of {sorted(LIGHTING_PRESETS)}")

    preset = LIGHTING_PRESETS[lighting]
    norm_vistas = _normalize_vistas(vistas)
    out_path = Path(out_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)
    global_hide = sorted(str(c) for c in (hide_collections or []))
    res = [int(resolution[0]), int(resolution[1])]

    # Backup scene state
    prev_cam = scene.camera
    prev_world = scene.world
    prev_engine = scene.render.engine
    prev_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    prev_fmt = scene.render.image_settings.file_format
    prev_cmode = scene.render.image_settings.color_mode
    prev_vt = scene.view_settings.view_transform
    prev_exp = scene.view_settings.exposure
    prev_filepath = scene.render.filepath

    # Hide existing scene lights during controlled lighting preset render, then restore
    prev_light_hide = {ob: ob.hide_render for ob in scene.objects if ob.type == "LIGHT"}
    prev_col_hide = {col.name: col.hide_render for col in bpy.data.collections}
    prev_mats: dict[Any, list[Any]] = {}
    temp_objects: list[Any] = []
    temp_data_lights: list[Any] = []
    temp_cam_data = None
    temp_world = None
    clay_mat = None

    lights_manifest: list[dict[str, Any]] = []
    warnings_list: list[str] = []

    try:
        for ob in prev_light_hide:
            ob.hide_render = True

        # Configure world
        temp_world = bpy.data.worlds.new(f"AG_QA_World_{lighting}")
        wtree = _get_or_create_node_tree(temp_world)
        bg = next((n for n in wtree.nodes if n.type == "BACKGROUND"), None)
        if bg is None:
            wtree.nodes.clear()
            bg = wtree.nodes.new("ShaderNodeBackground")
            out_n = wtree.nodes.new("ShaderNodeOutputWorld")
            wtree.links.new(bg.outputs[0], out_n.inputs[0])
        bg.inputs[0].default_value = tuple(preset["bg_color"])
        bg.inputs[1].default_value = float(preset["bg_strength"])
        scene.world = temp_world

        # Main directional sun
        sun_d = bpy.data.lights.new(f"AG_QA_Sun_{lighting}", type="SUN")
        sun_d.energy = float(preset["sun_energy"])
        sun_d.color = tuple(preset["sun_color"])
        sun_d.angle = math.radians(float(preset["sun_angle_deg"]))
        sun_o = bpy.data.objects.new(f"AG_QA_Sun_{lighting}", sun_d)
        sun_o.rotation_euler = tuple(math.radians(a) for a in preset["sun_rot_deg"])
        scene.collection.objects.link(sun_o)
        temp_objects.append(sun_o)
        temp_data_lights.append(sun_d)
        lights_manifest.append({
            "name": sun_o.name,
            "type": "SUN",
            "energy": round(float(sun_d.energy), 4),
            "color": _round_vec(sun_d.color, 4),
            "rotation_deg": list(preset["sun_rot_deg"]),
            "angle_deg": float(preset["sun_angle_deg"]),
            "preview_only": True,
        })

        # Automatic local warm point lights for ag_role=="lamp" in dusk/night/interior
        spawned_lamp_points = 0
        if preset.get("spawn_lamp_points"):
            bpy.context.view_layer.update()
            deps = bpy.context.evaluated_depsgraph_get()
            for ob in sorted(scene.objects, key=lambda o: o.name):
                if ob.type != "MESH" or not _is_obj_visible(ob):
                    continue
                role_str = str(ob.get("ag_role", "")).lower()
                if "lamp" not in role_str:
                    continue
                ev = ob.evaluated_get(deps)
                if ev.data and len(ev.data.vertices) > 0:
                    wvs = np.array([(ev.matrix_world @ v.co)[:] for v in ev.data.vertices], dtype=np.float64)
                    lo = wvs.min(axis=0)
                    hi = wvs.max(axis=0)
                    # Place point light just below hanging lantern shade so EEVEE shadows don't trap the light
                    z_bulb = float(lo[2] - 0.08) if "hanging" in role_str else float(lo[2] + (hi[2] - lo[2]) * 0.35)
                    lamp_pos = [
                        float((lo[0] + hi[0]) * 0.5),
                        float((lo[1] + hi[1]) * 0.5),
                        z_bulb,
                    ]
                else:
                    lamp_pos = [float(v) for v in ob.matrix_world.translation]
                pt_d = bpy.data.lights.new(f"AG_QA_LampPt_{ob.name}", type="POINT")
                pt_d.energy = float(preset.get("lamp_energy", 50.0))
                pt_d.color = tuple(preset.get("lamp_color", [1.0, 0.72, 0.38]))
                pt_d.shadow_soft_size = float(preset.get("lamp_radius", 0.16))
                pt_o = bpy.data.objects.new(f"AG_QA_LampPt_{ob.name}", pt_d)
                pt_o.location = tuple(lamp_pos)
                scene.collection.objects.link(pt_o)
                temp_objects.append(pt_o)
                temp_data_lights.append(pt_d)
                spawned_lamp_points += 1
                lights_manifest.append({
                    "name": pt_o.name,
                    "type": "POINT",
                    "host_part_id": str(ob.get("ag_part_id") or ob.name),
                    "host_object": ob.name,
                    "location": _round_vec(lamp_pos, 5),
                    "energy": round(float(pt_d.energy), 4),
                    "color": _round_vec(pt_d.color, 4),
                    "radius_m": round(float(pt_d.shadow_soft_size), 4),
                    "preview_only": True,
                    "note": "仅本地预览点光，千星实机未验",
                })
            if spawned_lamp_points > 0:
                warnings_list.append(
                    f"已为 {spawned_lamp_points} 个 ag_role=='lamp' 对象挂载局部暖色点光（仅本地预览点光，千星实机未验）"
                )
            elif lighting in ("night", "interior"):
                warnings_list.append(
                    f"光照预设 {lighting} 未检测到 ag_role=='lamp' 对象，仅使用环境天光/主光（仅本地预览，千星实机未验）"
                )

        # Clay-gray material override (safe per-object slot swap, works in EEVEE & Cycles)
        if clay_gray:
            clay_mat = bpy.data.materials.new("AG_QA_ClayGray")
            ctree = _get_or_create_node_tree(clay_mat)
            bsdf = next((n for n in ctree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if bsdf is None:
                ctree.nodes.clear()
                bsdf = ctree.nodes.new("ShaderNodeBsdfPrincipled")
                out_m = ctree.nodes.new("ShaderNodeOutputMaterial")
                ctree.links.new(bsdf.outputs[0], out_m.inputs[0])
            bsdf.inputs["Base Color"].default_value = (0.34, 0.34, 0.34, 1.0)
            bsdf.inputs["Roughness"].default_value = 0.82
            if "Metallic" in bsdf.inputs:
                bsdf.inputs["Metallic"].default_value = 0.0
            clay_mat.diffuse_color = (0.34, 0.34, 0.34, 1.0)

            for ob in scene.objects:
                if ob.type != "MESH" or not ob.data:
                    continue
                prev_mats[ob] = [slot.material for slot in ob.material_slots]
                if len(ob.material_slots) == 0:
                    ob.data.materials.append(clay_mat)
                else:
                    for slot in ob.material_slots:
                        slot.material = clay_mat

        # Configure render settings
        scene.render.engine = engine
        scene.render.resolution_x = res[0]
        scene.render.resolution_y = res[1]
        scene.render.resolution_percentage = 100
        scene.render.image_settings.file_format = "PNG"
        scene.render.image_settings.color_mode = "RGB"
        scene.view_settings.view_transform = view_transform
        scene.view_settings.exposure = float(exposure)

        temp_cam_data = bpy.data.cameras.new("AG_QA_Camera")
        cam_obj = bpy.data.objects.new("AG_QA_Camera", temp_cam_data)
        scene.collection.objects.link(cam_obj)
        temp_objects.append(cam_obj)
        scene.camera = cam_obj

        rendered_views: list[dict[str, Any]] = []
        for v in norm_vistas:
            eff_hide = sorted(set(global_hide) | set(v["hide_collections"]))
            for col in bpy.data.collections:
                col.hide_render = prev_col_hide[col.name] or (col.name in eff_hide)

            temp_cam_data.lens = float(v["lens"])
            temp_cam_data.sensor_width = float(v["sensor_width"])
            temp_cam_data.clip_start = float(v["clip_start"])
            temp_cam_data.clip_end = float(v["clip_end"])

            cam_loc = Vector(v["camera_location"])
            cam_tgt = Vector(v["camera_target"])
            cam_obj.location = cam_loc
            direction = cam_tgt - cam_loc
            if direction.length < 1e-6:
                raise ValueError(f"Vista {v['name']!r}: camera_location == camera_target")
            cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
            bpy.context.view_layer.update()

            fname = f"vista_{v['name']}.png"
            out_png = out_path / fname
            scene.render.filepath = str(out_png)
            bpy.ops.render.render(write_still=True)

            rendered_views.append({
                "kind": "vista",
                "name": v["name"],
                "file": fname,
                "sha256": _sha256_file(out_png),
                "camera_location": v["camera_location"],
                "camera_target": v["camera_target"],
                "lens": v["lens"],
                "sensor_width": v["sensor_width"],
                "hide_collections": eff_hide,
                "cutaway": v["cutaway"],
                "hide_backdrop": v["hide_backdrop"],
                "scale_mannequin": v["scale_mannequin"],
            })

        bg_info = {
            "color": _round_vec(preset["bg_color"], 4),
            "strength": round(float(preset["bg_strength"]), 4),
        }
        settings = {
            "lighting": lighting,
            "lights": lights_manifest,
            "background": bg_info,
            "resolution": res,
            "exposure": round(float(exposure), 4),
            "view_transform": view_transform,
            "engine": engine,
            "clay_gray": bool(clay_gray),
            "hide_collections": global_hide,
        }
        manifest = {
            "version": MANIFEST_VERSION,
            "schema": f"{SCHEMA_VERSION}.render_manifest",
            "in_game_verified": False,
            "lighting": lighting,
            "lighting_label": preset["label"],
            "lighting_note": preset["note"],
            "preview_only_lights_note": "仅本地预览点光，千星实机未验" if preset.get("spawn_lamp_points") else "",
            "lights": lights_manifest,
            "background": bg_info,
            "resolution": res,
            "exposure": round(float(exposure), 4),
            "view_transform": view_transform,
            "engine": engine,
            "clay_gray": bool(clay_gray),
            "hide_collections": global_hide,
            "warnings": warnings_list,
            "settings": settings,
            "views": rendered_views,
        }
        manifest_path = out_path / "render_manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return manifest
    finally:
        # Restore clay_gray materials
        for ob, orig_list in prev_mats.items():
            if not orig_list:
                ob.data.materials.clear()
            else:
                for slot, mat in zip(ob.material_slots, orig_list):
                    slot.material = mat
        if clay_mat is not None:
            try:
                bpy.data.materials.remove(clay_mat)
            except Exception:
                pass
        # Remove temporary objects & data blocks
        for ob in temp_objects:
            try:
                bpy.data.objects.remove(ob, do_unlink=True)
            except Exception:
                pass
        for ld in temp_data_lights:
            try:
                bpy.data.lights.remove(ld)
            except Exception:
                pass
        if temp_cam_data is not None:
            try:
                bpy.data.cameras.remove(temp_cam_data)
            except Exception:
                pass
        scene.camera = prev_cam
        scene.world = prev_world
        if temp_world is not None:
            try:
                bpy.data.worlds.remove(temp_world)
            except Exception:
                pass
        for ob, was_hidden in prev_light_hide.items():
            try:
                ob.hide_render = was_hidden
            except Exception:
                pass
        for col in bpy.data.collections:
            if col.name in prev_col_hide:
                col.hide_render = prev_col_hide[col.name]
        scene.render.engine = prev_engine
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = prev_res
        scene.render.image_settings.file_format = prev_fmt
        scene.render.image_settings.color_mode = prev_cmode
        scene.view_settings.view_transform = prev_vt
        scene.view_settings.exposure = prev_exp
        scene.render.filepath = prev_filepath
        bpy.context.view_layer.update()


def _read_locked_vista(directory: Path, vista_name: str, out_path: Path | None = None):
    """Read and cryptographically verify a locked vista from render_manifest.json.

    Adapted from miliastra-crazyworld-3d-modeling/scripts/compare_vistas.py (GPL-3.0).
    """
    from PIL import Image

    manifest_path = directory / "render_manifest.json"
    if not manifest_path.is_file():
        raise ValueError(f"缺少渲染清单: {manifest_path}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if manifest.get("version") not in (1, 2):
        raise ValueError(f"{directory}: 不支持的 render_manifest 版本 {manifest.get('version')!r}")

    if out_path is not None:
        resolved_out = out_path.resolve()
        protected = {manifest_path.resolve()}
        for v in manifest.get("views", []):
            protected.add((directory / v["file"]).resolve())
        if resolved_out in protected:
            raise ValueError(f"对比图输出路径不得覆盖源渲染或清单: {resolved_out}")

    matches = [v for v in manifest.get("views", []) if v.get("kind") == "vista" and v.get("name") == vista_name]
    if len(matches) != 1:
        raise ValueError(f"{directory}: 期望恰好 1 个名为 {vista_name!r} 的机位，实际找到 {len(matches)} 个")
    view = matches[0]
    img_path = directory / view["file"]
    if not img_path.is_file():
        raise ValueError(f"{img_path}: 清单引用的渲染图不存在")
    actual_sha = _sha256_file(img_path)
    if actual_sha != view.get("sha256"):
        raise ValueError(f"{img_path}: 文件 SHA-256 与清单不一致，疑似篡改或被覆盖")

    settings = dict(manifest.get("settings") or {})
    # Backfill top-level keys if v1 manifest
    for k in ("lighting", "lights", "background", "resolution", "exposure", "view_transform", "engine", "clay_gray", "hide_collections"):
        if k not in settings and k in manifest:
            settings[k] = manifest[k]

    with Image.open(img_path) as im:
        if list(im.size) != list(settings["resolution"]):
            raise ValueError(f"{img_path}: 图像尺寸 {list(im.size)} 与清单 {settings['resolution']} 不一致")
        rgb = im.convert("RGB")
    return manifest, settings, view, rgb


def make_comparison_sheet(
    before_dir: str | Path,
    after_dir: str | Path,
    vista_name: str,
    out_path: str | Path,
    *,
    crop: tuple[int, int, int, int] | None = None,
    lighting_study: bool = False,
    label_a: str = "改前 / Before",
    label_b: str = "改后 / After",
) -> dict[str, Any]:
    """Verify two locked render directories and compose a 3-row color/gray/zoom diff sheet.

    Adapted & extended from miliastra-crazyworld-3d-modeling/scripts/compare_vistas.py (GPL-3.0).
    Raises ValueError immediately if hashes, camera location/target/lens, resolution,
    hide_collections, exposure, view_transform, clay_gray, or (unless lighting_study=True)
    lighting/lights/background differ.
    """
    from PIL import Image, ImageDraw

    dir_a = Path(before_dir).resolve()
    dir_b = Path(after_dir).resolve()
    out = Path(out_path).resolve()

    man_a, set_a, view_a, img_a = _read_locked_vista(dir_a, vista_name, out)
    man_b, set_b, view_b, img_b = _read_locked_vista(dir_b, vista_name, out)

    # Strict camera & per-view check (accept both camera_location and v1 location keys)
    def _vget(v: dict[str, Any], key: str):
        if key == "camera_location":
            return v.get("camera_location", v.get("location"))
        if key == "camera_target":
            return v.get("camera_target", v.get("target"))
        return v.get(key)

    mismatches: list[str] = []
    view_keys = (
        "camera_location",
        "camera_target",
        "lens",
        "sensor_width",
        "hide_collections",
        "cutaway",
        "hide_backdrop",
        "scale_mannequin",
    )
    for k in view_keys:
        if _vget(view_a, k) != _vget(view_b, k):
            mismatches.append(f"view.{k} ({_vget(view_a, k)!r} != {_vget(view_b, k)!r})")

    light_allowed = {"lighting", "lights", "background"} if lighting_study else set()
    for k in sorted((set(set_a.keys()) | set(set_b.keys())) - light_allowed):
        if set_a.get(k) != set_b.get(k):
            mismatches.append(f"settings.{k} ({set_a.get(k)!r} != {set_b.get(k)!r})")

    if mismatches:
        raise ValueError("渲染条件不一致，拒绝拼接对比图: " + "; ".join(mismatches))

    width, height = img_a.size
    if crop is not None:
        cx, cy, cw, ch = [int(v) for v in crop]
        if not (0 <= cx < cx + cw <= width and 0 <= cy < cy + ch <= height):
            raise ValueError(f"局部裁切框 crop={crop} 超出图像范围 {width}x{height}")
    else:
        # Default center 40% crop for row-3 detail inspection
        cw = max(16, int(round(width * 0.40)))
        ch = max(16, int(round(height * 0.40)))
        cx = (width - cw) // 2
        cy = (height - ch) // 2

    # Compute pixel & luminance diff stats
    arr_a = np.asarray(img_a, dtype=np.float32) / 255.0
    arr_b = np.asarray(img_b, dtype=np.float32) / 255.0
    abs_diff = np.abs(arr_a - arr_b)
    mean_rgb_diff = float(abs_diff.mean())
    rms_rgb_diff = float(np.sqrt(np.mean((arr_a - arr_b) ** 2)))
    changed_px_frac = float((abs_diff.max(axis=2) > (5.0 / 255.0)).mean())

    lum_a = 0.2126 * arr_a[:, :, 0] + 0.7152 * arr_a[:, :, 1] + 0.0722 * arr_a[:, :, 2]
    lum_b = 0.2126 * arr_b[:, :, 0] + 0.7152 * arr_b[:, :, 1] + 0.0722 * arr_b[:, :, 2]
    mean_lum_a = float(lum_a.mean())
    mean_lum_b = float(lum_b.mean())
    mean_lum_diff = float(np.abs(lum_a - lum_b).mean())

    # ROI diff stats
    roi_diff = abs_diff[cy : cy + ch, cx : cx + cw]
    roi_changed_frac = float((roi_diff.max(axis=2) > (5.0 / 255.0)).mean())

    # Layout 3-row HD comparison sheet
    tile_w = min(640, width)
    tile_h = max(1, round(tile_w * height / width))
    detail_h = min(320, max(160, round(tile_w * ch / max(cw, 1))))
    gap = 14
    header_h = 54
    row_lbl_h = 26
    footer_h = 64

    page_w = 2 * tile_w + 3 * gap
    page_h = (
        header_h
        + row_lbl_h + tile_h + gap
        + row_lbl_h + tile_h + gap
        + row_lbl_h + detail_h + gap
        + footer_h
    )
    page = Image.new("RGB", (page_w, page_h), "#f4f3ee")
    draw = ImageDraw.Draw(page)
    font_title, font_used = _load_font(20)
    font_sub, _ = _load_font(15)
    font_small, _ = _load_font(13)

    # Top header banner
    draw.rectangle([0, 0, page_w, header_h - 6], fill="#1f312b")
    lens_val = _vget(view_a, "lens")
    mode_tag = "光照对照模式" if lighting_study else "同光同机位严格对照"
    header_txt = f"机位：{vista_name}  |  {mode_tag}  |  焦距 {lens_val}mm  |  分辨率 {width}×{height}"
    draw.text((gap, 12), header_txt, fill="#f7f6f0", font=font_title)

    y_cur = header_h
    # Column titles + Row 1 (Color)
    draw.text((gap, y_cur + 2), f"{label_a}  （彩图 · 光照:{set_a.get('lighting')}）", fill="#20362f", font=font_sub)
    draw.text((2 * gap + tile_w, y_cur + 2), f"{label_b}  （彩图 · 光照:{set_b.get('lighting')}）", fill="#20362f", font=font_sub)
    y_cur += row_lbl_h

    sx = tile_w / width
    sy = tile_h / height
    for idx, im in enumerate((img_a, img_b)):
        u = gap + idx * (tile_w + gap)
        color = im.resize((tile_w, tile_h), Image.Resampling.LANCZOS)
        page.paste(color, (u, y_cur))
        # Subtle crop locator box on Row 1
        bx0 = u + int(round(cx * sx))
        by0 = y_cur + int(round(cy * sy))
        bx1 = u + int(round((cx + cw) * sx))
        by1 = y_cur + int(round((cy + ch) * sy))
        draw.rectangle([bx0, by0, bx1, by1], outline="#f0a830", width=2)
    y_cur += tile_h + gap

    # Row 2 (Grayscale Luminance)
    draw.text((gap, y_cur + 2), f"灰度明度对照  （平均明度 A={mean_lum_a:.3f}）", fill="#20362f", font=font_sub)
    draw.text((2 * gap + tile_w, y_cur + 2), f"灰度明度对照  （平均明度 B={mean_lum_b:.3f}，差值 {mean_lum_b - mean_lum_a:+.3f}）", fill="#20362f", font=font_sub)
    y_cur += row_lbl_h
    for idx, im in enumerate((img_a, img_b)):
        u = gap + idx * (tile_w + gap)
        gray = im.resize((tile_w, tile_h), Image.Resampling.LANCZOS).convert("L").convert("RGB")
        page.paste(gray, (u, y_cur))
    y_cur += tile_h + gap

    # Row 3 (Cropped Zoom)
    crop_tag = f"局部放大 [{cx},{cy},{cw}×{ch}]" if crop is not None else f"中心放大 [{cx},{cy},{cw}×{ch}]"
    draw.text((gap, y_cur + 2), f"改前 · {crop_tag}", fill="#20362f", font=font_sub)
    draw.text((2 * gap + tile_w, y_cur + 2), f"改后 · {crop_tag}  （局部变化像素 {roi_changed_frac*100:.1f}%）", fill="#20362f", font=font_sub)
    y_cur += row_lbl_h
    for idx, im in enumerate((img_a, img_b)):
        u = gap + idx * (tile_w + gap)
        draw.rectangle([u, y_cur, u + tile_w, y_cur + detail_h], fill="#dcdad2")
        patch = im.crop((cx, cy, cx + cw, cy + ch))
        scale = min(tile_w / max(patch.width, 1), detail_h / max(patch.height, 1))
        nw = max(1, int(round(patch.width * scale)))
        nh = max(1, int(round(patch.height * scale)))
        patch_rz = patch.resize((nw, nh), Image.Resampling.LANCZOS)
        page.paste(patch_rz, (u + (tile_w - nw) // 2, y_cur + (detail_h - nh) // 2))
    y_cur += detail_h + gap

    # Footer pixel & luminance diff stats strip
    draw.rectangle([gap, y_cur, page_w - gap, page_h - 10], fill="#e7e4da", outline="#c2beb0", width=1)
    identical = view_a.get("sha256") == view_b.get("sha256")
    line1 = (
        f"像素差异统计：全图变化像素占比 {changed_px_frac*100:.2f}%  |  "
        f"RGB平均差 {mean_rgb_diff:.4f}  |  RMS差 {rms_rgb_diff:.4f}  |  "
        f"局部框变化 {roi_changed_frac*100:.2f}%"
    )
    line2 = (
        f"明度统计：改前均值 {mean_lum_a:.3f} → 改后均值 {mean_lum_b:.3f}（平均绝对明度差 {mean_lum_diff:.4f}）  |  "
        f"文件哈希：{'完全一致' if identical else '已发生变化'}  |  注：本地预览对照，非千星实机渲染"
    )
    draw.text((gap + 12, y_cur + 8), line1, fill="#1c2a24", font=font_small)
    draw.text((gap + 12, y_cur + 30), line2, fill="#3b4942", font=font_small)

    out.parent.mkdir(parents=True, exist_ok=True)
    page.save(out)

    return {
        "vista": vista_name,
        "sheet": str(out),
        "lighting_study": lighting_study,
        "identical_files": identical,
        "crop": [cx, cy, cw, ch],
        "font_used": font_used,
        "diff_stats": {
            "changed_pixel_fraction": round(changed_px_frac, 6),
            "roi_changed_pixel_fraction": round(roi_changed_frac, 6),
            "mean_rgb_diff": round(mean_rgb_diff, 6),
            "rms_rgb_diff": round(rms_rgb_diff, 6),
            "mean_luminance_a": round(mean_lum_a, 6),
            "mean_luminance_b": round(mean_lum_b, 6),
            "mean_luminance_delta": round(mean_lum_b - mean_lum_a, 6),
            "mean_abs_luminance_diff": round(mean_lum_diff, 6),
        },
        "before_sha256": view_a.get("sha256"),
        "after_sha256": view_b.get("sha256"),
    }


def make_multi_strip(
    image_items: list[tuple[str, str | Path] | dict[str, Any]],
    out_path: str | Path,
    *,
    include_grayscale: bool = True,
    title: str = "多方案对照长图",
    tile_width: int = 480,
) -> dict[str, Any]:
    """Arrange multiple renders (variants A/B/C or day/dusk/night) into a color + grayscale strip."""
    from PIL import Image, ImageDraw

    if not image_items:
        raise ValueError("image_items 不能为空")

    loaded: list[dict[str, Any]] = []
    for item in image_items:
        if isinstance(item, dict):
            label = str(item["label"])
            path = Path(item["path"]).resolve()
            subtitle = str(item.get("subtitle", ""))
        else:
            label = str(item[0])
            path = Path(item[1]).resolve()
            subtitle = ""
        if not path.is_file():
            raise FileNotFoundError(f"对照长图源文件不存在: {path}")
        with Image.open(path) as im:
            rgb = im.convert("RGB")
        arr = np.asarray(rgb, dtype=np.float32) / 255.0
        lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
        loaded.append({
            "label": label,
            "subtitle": subtitle,
            "path": str(path),
            "image": rgb,
            "mean_lum": float(lum.mean()),
            "dark_frac": float((lum < 0.06).mean()),
            "bright_frac": float((lum > 0.94).mean()),
        })

    w0, h0 = loaded[0]["image"].size
    tw = min(int(tile_width), w0)
    th = max(1, round(tw * h0 / max(w0, 1)))
    gap = 12
    banner_h = 46
    lbl_h = 44
    gray_lbl_h = 26 if include_grayscale else 0

    n = len(loaded)
    page_w = n * tw + (n + 1) * gap
    page_h = banner_h + lbl_h + th + gap + ((gray_lbl_h + th + gap) if include_grayscale else 0)

    page = Image.new("RGB", (page_w, page_h), "#f4f3ee")
    draw = ImageDraw.Draw(page)
    font_title, font_used = _load_font(19)
    font_lbl, _ = _load_font(15)
    font_small, _ = _load_font(12)

    draw.rectangle([0, 0, page_w, banner_h - 4], fill="#1f312b")
    draw.text((gap, 10), f"{title}（共 {n} 项）", fill="#f7f6f0", font=font_title)

    y_color = banner_h + lbl_h
    y_gray_lbl = y_color + th + gap
    y_gray = y_gray_lbl + gray_lbl_h

    for idx, entry in enumerate(loaded):
        u = gap + idx * (tw + gap)
        draw.text((u, banner_h + 4), entry["label"], fill="#20362f", font=font_lbl)
        if entry["subtitle"]:
            draw.text((u, banner_h + 24), entry["subtitle"], fill="#55645e", font=font_small)
        color = entry["image"].resize((tw, th), Image.Resampling.LANCZOS)
        page.paste(color, (u, y_color))
        if include_grayscale:
            stat_txt = (
                f"灰度 · 明度均值 {entry['mean_lum']:.2f} | "
                f"暗部 {entry['dark_frac']*100:.1f}% | 亮斑 {entry['bright_frac']*100:.1f}%"
            )
            draw.text((u, y_gray_lbl + 3), stat_txt, fill="#384740", font=font_small)
            page.paste(color.convert("L").convert("RGB"), (u, y_gray))

    out = Path(out_path).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    page.save(out)
    return {
        "out_path": str(out),
        "count": n,
        "size": [page_w, page_h],
        "include_grayscale": include_grayscale,
        "font_used": font_used,
        "items": [
            {
                "label": e["label"],
                "path": e["path"],
                "mean_luminance": round(e["mean_lum"], 4),
                "dark_crush_fraction": round(e["dark_frac"], 4),
                "bright_clip_fraction": round(e["bright_frac"], 4),
            }
            for e in loaded
        ],
    }


# ---------------------------------------------------------------------------
# 2. Alpha-Cutout UV-Sampled Dual-BVH Visibility & Occlusion Attribution
# ---------------------------------------------------------------------------

def _extract_material_alpha_sampler(mat, img_cache: dict[int, np.ndarray]) -> dict[str, Any] | None:
    """Inspect a Blender material node tree and build a fast UV->alpha sampler.

    Supports:
      - Yuanxing foliage style: TEX_COORD -> MAPPING -> TEX_IMAGE.Color -> SEPARATE_COLOR.Blue -> BSDF.Alpha
      - Standard PNG cutout style: TEX_IMAGE.Alpha -> BSDF.Alpha
      - Optional invert / subtract-from-1 math nodes along the path.
    """
    if mat is None:
        return None
    tree = getattr(mat, "node_tree", None)
    if tree is None:
        return None
    bsdf = next((n for n in tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        return None
    alpha_in = bsdf.inputs.get("Alpha")
    if alpha_in is None or not alpha_in.is_linked:
        return None

    # Trace backwards from BSDF.Alpha to TEX_IMAGE
    channel: int | None = None
    invert = False
    cur_link = alpha_in.links[0]
    tex_node = None
    for _ in range(12):
        fn = cur_link.from_node
        fs = cur_link.from_socket
        if fn.type == "TEX_IMAGE":
            tex_node = fn
            if channel is None:
                channel = 3 if fs.name == "Alpha" else 0
            break
        elif fn.type in ("SEPARATE_COLOR", "SEPRGB"):
            sname = fs.name.lower()
            if sname.startswith("r"):
                channel = 0
            elif sname.startswith("g"):
                channel = 1
            elif sname.startswith("b"):
                channel = 2
            else:
                channel = 3
            inp = fn.inputs[0]
            if not inp.is_linked:
                break
            cur_link = inp.links[0]
        elif fn.type == "INVERT":
            invert = not invert
            inp = fn.inputs.get("Color") or fn.inputs[-1]
            if not inp.is_linked:
                break
            cur_link = inp.links[0]
        elif fn.type in ("MATH", "MAP_RANGE", "VALTORGB", "CLAMP"):
            if fn.type == "MATH" and getattr(fn, "operation", "") == "SUBTRACT":
                # Check if 1.0 - x
                if not fn.inputs[0].is_linked and float(fn.inputs[0].default_value) >= 0.99 and fn.inputs[1].is_linked:
                    invert = not invert
                    cur_link = fn.inputs[1].links[0]
                    continue
            linked_in = next((i for i in fn.inputs if i.is_linked), None)
            if linked_in is None:
                break
            cur_link = linked_in.links[0]
        else:
            linked_in = next((i for i in fn.inputs if i.is_linked), None)
            if linked_in is None:
                break
            cur_link = linked_in.links[0]

    if tex_node is None or tex_node.image is None:
        return None

    img = tex_node.image
    w, h = img.size[0], img.size[1]
    if w <= 0 or h <= 0:
        return None

    ptr = img.as_pointer()
    if ptr not in img_cache:
        buf = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(buf)
        img_cache[ptr] = buf.reshape((h, w, 4))

    # Extract optional MAPPING node connected to TEX_IMAGE.Vector
    mapping = {
        "vector_type": "POINT",
        "loc": (0.0, 0.0),
        "rot_z": 0.0,
        "scale": (1.0, 1.0),
    }
    vec_in = tex_node.inputs.get("Vector")
    if vec_in is not None and vec_in.is_linked:
        vn = vec_in.links[0].from_node
        if vn.type == "MAPPING":
            loc = vn.inputs["Location"].default_value
            rot = vn.inputs["Rotation"].default_value
            scl = vn.inputs["Scale"].default_value
            mapping = {
                "vector_type": getattr(vn, "vector_type", "POINT"),
                "loc": (float(loc[0]), float(loc[1])),
                "rot_z": float(rot[2]),
                "scale": (float(scl[0]), float(scl[1])),
            }

    return {
        "image_name": img.name,
        "pixels": img_cache[ptr],
        "width": w,
        "height": h,
        "channel": int(channel if channel is not None else 3),
        "invert": invert,
        "extension": getattr(tex_node, "extension", "REPEAT"),
        "mapping": mapping,
    }


def _sample_alpha_uv(sampler: dict[str, Any], u: float, v: float) -> float:
    """Evaluate real texture alpha value at triangle UV with Blender MAPPING node support."""
    m = sampler["mapping"]
    sx, sy = m["scale"]
    lx, ly = m["loc"]
    rz = m["rot_z"]

    if m["vector_type"] == "TEXTURE":
        # Inverse transform
        du, dv = u - lx, v - ly
        if abs(rz) > 1e-8:
            c, s = math.cos(-rz), math.sin(-rz)
            du, dv = c * du - s * dv, s * du + c * dv
        u_m = du / sx if abs(sx) > 1e-9 else du
        v_m = dv / sy if abs(sy) > 1e-9 else dv
    else:
        # POINT / VECTOR: scale -> rotate -> translate
        u_m, v_m = u * sx, v * sy
        if abs(rz) > 1e-8:
            c, s = math.cos(rz), math.sin(rz)
            u_m, v_m = c * u_m - s * v_m, s * u_m + c * v_m
        if m["vector_type"] == "POINT":
            u_m += lx
            v_m += ly

    ext = sampler["extension"]
    if ext == "CLIP":
        if u_m < 0.0 or u_m > 1.0 or v_m < 0.0 or v_m > 1.0:
            val = 0.0
            return (1.0 - val) if sampler["invert"] else val
    elif ext == "EXTEND":
        u_m = max(0.0, min(1.0, u_m))
        v_m = max(0.0, min(1.0, v_m))
    else:
        u_m = u_m % 1.0
        v_m = v_m % 1.0

    w = sampler["width"]
    h = sampler["height"]
    ch = sampler["channel"]
    px = sampler["pixels"]

    # Bilinear sample (Blender img.pixels row 0 is v=0 bottom)
    fx = u_m * (w - 1)
    fy = v_m * (h - 1)
    x0 = int(math.floor(fx))
    y0 = int(math.floor(fy))
    dx = fx - x0
    dy = fy - y0
    if ext == "REPEAT":
        x1 = (x0 + 1) % w
        y1 = (y0 + 1) % h
    else:
        x1 = min(x0 + 1, w - 1)
        y1 = min(y0 + 1, h - 1)
    x0 = max(0, min(w - 1, x0))
    y0 = max(0, min(h - 1, y0))

    c00 = float(px[y0, x0, ch])
    c10 = float(px[y0, x1, ch])
    c01 = float(px[y1, x0, ch])
    c11 = float(px[y1, x1, ch])
    val = (c00 * (1.0 - dx) + c10 * dx) * (1.0 - dy) + (c01 * (1.0 - dx) + c11 * dx) * dy
    if sampler["invert"]:
        val = 1.0 - val
    return val


def _barycentric_weights(p, a, b, c) -> tuple[float, float, float]:
    v0 = b - a
    v1 = c - a
    v2 = p - a
    d00 = v0.dot(v0)
    d01 = v0.dot(v1)
    d11 = v1.dot(v1)
    d20 = v2.dot(v0)
    d21 = v2.dot(v1)
    denom = d00 * d11 - d01 * d01
    if abs(denom) < 1e-18:
        return (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
    inv = 1.0 / denom
    v_w = (d11 * d20 - d01 * d21) * inv
    w_w = (d00 * d21 - d01 * d20) * inv
    u_w = 1.0 - v_w - w_w
    u_w = max(0.0, min(1.0, u_w))
    v_w = max(0.0, min(1.0, v_w))
    w_w = max(0.0, min(1.0, w_w))
    s = u_w + v_w + w_w
    if s <= 1e-12:
        return (1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0)
    return (u_w / s, v_w / s, w_w / s)


def _normalize_placements_meta(placements_meta) -> dict[str, dict[str, Any]]:
    if placements_meta is None:
        return {}
    if hasattr(placements_meta, "placements") and isinstance(placements_meta.placements, dict):
        return placements_meta.placements
    if isinstance(placements_meta, dict):
        if "placements" in placements_meta and isinstance(placements_meta["placements"], dict):
            return placements_meta["placements"]
        return placements_meta
    if isinstance(placements_meta, list):
        return {str(r["part_id"]): r for r in placements_meta if isinstance(r, dict) and "part_id" in r}
    return {}


def _build_rich_bvh_bpy(objects, depsgraph, img_cache: dict[int, np.ndarray]):
    """Build world-space BVH with per-triangle UV, world vertices, owner, and alpha sampler."""
    from mathutils.bvhtree import BVHTree

    verts: list = []
    tris: list[tuple[int, int, int]] = []
    tri_meta: list[dict[str, Any]] = []
    part_bounds: dict[str, dict[str, Any]] = {}

    for obj in objects:
        ev = obj.evaluated_get(depsgraph)
        me = ev.to_mesh()
        try:
            if not me.polygons:
                continue
            me.calc_loop_triangles()
            uv_layer = me.uv_layers.active
            uv_data = uv_layer.data if uv_layer is not None else None
            mat_samplers = [_extract_material_alpha_sampler(m, img_cache) for m in me.materials]

            base = len(verts)
            mw = ev.matrix_world
            wverts = [mw @ v.co for v in me.vertices]
            verts.extend(wverts)

            pid = str(obj.get("ag_part_id") or obj.name)
            suid = str(obj.get("ag_source_uid") or "")
            role = str(obj.get("ag_role") or "")
            locked_prop = bool(obj.get("ag_locked", False))
            sup_prop = obj.get("ag_is_support_of")
            sup_list = list(sup_prop) if isinstance(sup_prop, (list, tuple)) else ([str(sup_prop)] if sup_prop else [])

            # Update per-part world bounds
            xs = [v.x for v in wverts]
            ys = [v.y for v in wverts]
            zs = [v.z for v in wverts]
            bmin = [min(xs), min(ys), min(zs)]
            bmax = [max(xs), max(ys), max(zs)]
            if pid not in part_bounds:
                part_bounds[pid] = {
                    "min": bmin,
                    "max": bmax,
                    "obj_name": obj.name,
                    "source_uid": suid,
                    "role": role,
                    "locked_prop": locked_prop,
                    "is_support_of_prop": sup_list,
                }
            else:
                pb = part_bounds[pid]
                pb["min"] = [min(pb["min"][i], bmin[i]) for i in range(3)]
                pb["max"] = [max(pb["max"][i], bmax[i]) for i in range(3)]

            for t in me.loop_triangles:
                vi0, vi1, vi2 = t.vertices[0], t.vertices[1], t.vertices[2]
                tris.append((base + vi0, base + vi1, base + vi2))
                if uv_data is not None:
                    l0, l1, l2 = t.loops[0], t.loops[1], t.loops[2]
                    uv0 = (float(uv_data[l0].uv[0]), float(uv_data[l0].uv[1]))
                    uv1 = (float(uv_data[l1].uv[0]), float(uv_data[l1].uv[1]))
                    uv2 = (float(uv_data[l2].uv[0]), float(uv_data[l2].uv[1]))
                else:
                    uv0 = uv1 = uv2 = (0.0, 0.0)
                mi = int(t.material_index)
                sampler = mat_samplers[mi] if 0 <= mi < len(mat_samplers) else None
                tri_meta.append({
                    "v0": wverts[vi0],
                    "v1": wverts[vi1],
                    "v2": wverts[vi2],
                    "uv0": uv0,
                    "uv1": uv1,
                    "uv2": uv2,
                    "part_id": pid,
                    "source_uid": suid,
                    "obj_name": obj.name,
                    "role": role,
                    "has_alpha_cutout": sampler is not None,
                    "alpha_sampler": sampler,
                })
        finally:
            ev.to_mesh_clear()

    if not tris:
        return None, [], part_bounds
    return BVHTree.FromPolygons(verts, tris, all_triangles=True), tri_meta, part_bounds


def _classify_legitimate_supports(
    subject_part_ids_actual: set[str],
    subject_bounds: tuple[list[float], list[float]] | None,
    world_part_bounds: dict[str, dict[str, Any]],
    placements_map: dict[str, dict[str, Any]],
    support_z_tol_m: float = 0.03,
) -> dict[str, str]:
    """Return mapping {part_id: reason} for all legitimate support objects underneath the subject."""
    supports: dict[str, str] = {}

    # 1. Explicit metadata declarations (placements_meta.is_support_of, subject.hit_part_id, Blender custom prop)
    for pid, meta in placements_map.items():
        if pid in subject_part_ids_actual:
            continue
        sup_of = set(str(x) for x in (meta.get("is_support_of") or []))
        if sup_of & subject_part_ids_actual:
            supports[pid] = f"placements_meta.is_support_of 声明承托 {sorted(sup_of & subject_part_ids_actual)}"

    for spid in subject_part_ids_actual:
        smeta = placements_map.get(spid) or {}
        hpid = smeta.get("hit_part_id")
        if hpid and hpid not in subject_part_ids_actual and hpid in world_part_bounds:
            supports.setdefault(str(hpid), f"主体 {spid} 落座于 hit_part_id={hpid}")

    for pid, pb in world_part_bounds.items():
        sup_prop = set(str(x) for x in pb.get("is_support_of_prop") or [])
        if sup_prop & subject_part_ids_actual:
            supports.setdefault(pid, f"对象属性 ag_is_support_of 声明承托 {sorted(sup_prop & subject_part_ids_actual)}")

    # 2. Geometric bottom-contact check: occluder top surface meets subject bottom within support_z_tol_m
    #    AND horizontal XY footprints overlap AND occluder sits underneath (not towering above)
    if subject_bounds is not None:
        smin, smax = subject_bounds
        for pid, pb in world_part_bounds.items():
            if pid in supports:
                continue
            omin, omax = pb["min"], pb["max"]
            z_gap = abs(omax[2] - smin[2])
            xy_overlap = (
                min(omax[0], smax[0]) - max(omin[0], smin[0]) > 1e-4
                and min(omax[1], smax[1]) - max(omin[1], smin[1]) > 1e-4
            )
            is_underneath = omin[2] <= smin[2] + 0.005 and omax[2] <= smin[2] + support_z_tol_m
            if xy_overlap and is_underneath and z_gap <= support_z_tol_m:
                supports[pid] = (
                    f"几何底面承托匹配（顶面 Z={omax[2]:.4f}m 与主体底面 Z={smin[2]:.4f}m 间距 {z_gap*1000:.1f}mm <= {support_z_tol_m*1000:.0f}mm 且水平投影重叠）"
                )

    return supports


def analyze_visibility_bpy(
    scene,
    vista: dict[str, Any],
    subject_part_ids: list[str] | set[str] | tuple[str, ...] | str,
    *,
    placements_meta: Any = None,
    resolution: tuple[int, int] = (1280, 720),
    samples: int = 160,
    auto_refine_threshold: int = 25,
    alpha_threshold: float = 0.5,
    max_alpha_penetrations: int = 16,
    support_z_tol_m: float = 0.03,
) -> dict[str, Any]:
    """Dual-BVH visibility & occlusion attribution with real UV alpha-cutout sampling,
    legitimate support classification, out-of-frame detection, and 2x auto-refinement.
    """
    import bpy
    from mathutils import Vector

    if isinstance(subject_part_ids, str):
        subj_queries = {subject_part_ids}
    else:
        subj_queries = {str(s) for s in subject_part_ids if str(s)}
    if not subj_queries:
        raise ValueError("subject_part_ids 不能为空")

    v_norm = _normalize_vistas([dict(vista, name=vista.get("name", "unnamed"))])[0]
    cam = _camera_basis(
        v_norm["camera_location"],
        v_norm["camera_target"],
        v_norm["lens"],
        resolution,
        sensor_width=v_norm["sensor_width"],
    )
    placements_map = _normalize_placements_meta(placements_meta)

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()

    subj_objs = []
    world_objs = []
    for ob in scene.objects:
        if ob.type != "MESH" or not _is_obj_visible(ob):
            continue
        if _matches_id_or_prefix(ob, subj_queries):
            subj_objs.append(ob)
        else:
            world_objs.append(ob)

    img_cache: dict[int, np.ndarray] = {}
    subj_bvh, _, subj_part_bounds = _build_rich_bvh_bpy(subj_objs, deps, img_cache)
    world_bvh, world_tri_meta, world_part_bounds = _build_rich_bvh_bpy(world_objs, deps, img_cache)

    subj_actual_ids = set(subj_part_bounds.keys())
    subject_bounds = None
    if subj_part_bounds:
        smin = [min(b["min"][i] for b in subj_part_bounds.values()) for i in range(3)]
        smax = [max(b["max"][i] for b in subj_part_bounds.values()) for i in range(3)]
        subject_bounds = (smin, smax)

    support_map = _classify_legitimate_supports(
        subj_actual_ids,
        subject_bounds,
        world_part_bounds,
        placements_map,
        support_z_tol_m=support_z_tol_m,
    )

    cam_orig_v = Vector(cam["origin"].tolist())
    cam_fwd = cam["forward"]
    cam_right = cam["right"]
    cam_up = cam["up"]
    tx = cam["tan_half_x"]
    ty = cam["tan_half_y"]
    res_w, res_h = cam["width"], cam["height"]

    def _run_pass(sample_cols: int) -> dict[str, Any]:
        nx = max(4, int(sample_cols))
        ny = max(4, int(round(nx * res_h / max(res_w, 1))))

        isolated_hits = 0
        opaque_vis_hits = 0
        alpha_vis_hits = 0
        touches_edge = False
        alpha_pass_events = 0
        alpha_leaf_rays = 0
        solid_occ_rays = 0
        support_occ_rays = 0

        occ_stats: dict[str, dict[str, Any]] = {}
        pass_stats: dict[str, dict[str, Any]] = {}

        if subj_bvh is None:
            return {
                "samples_cols": nx,
                "grid_dims": [nx, ny],
                "isolated_hits": 0,
                "opaque_visible_hits": 0,
                "alpha_aware_visible_hits": 0,
                "opaque_bvh_visible_fraction": 0.0,
                "alpha_aware_visible_fraction": 0.0,
                "touches_frame_edge": False,
                "alpha_transparent_pass_events": 0,
                "alpha_leaf_occluded_rays": 0,
                "solid_occluded_rays": 0,
                "support_occluded_rays": 0,
                "occ_stats": occ_stats,
                "pass_stats": pass_stats,
            }

        def _ensure_entry(store: dict[str, dict[str, Any]], meta: dict[str, Any]) -> dict[str, Any]:
            pid = meta["part_id"]
            if pid not in store:
                pmeta = placements_map.get(pid) or {}
                pb = world_part_bounds.get(pid) or {}
                locked = bool(pmeta.get("locked", pb.get("locked_prop", False)))
                suid = str(meta["source_uid"] or pmeta.get("source_uid") or "")
                store[pid] = {
                    "part_id": pid,
                    "source_uid": suid,
                    "obj_name": meta["obj_name"],
                    "lost_rays": 0,
                    "solid_rays": 0,
                    "alpha_leaf_rays": 0,
                    "support_rays": 0,
                    "transparent_pass_rays": 0,
                    "locked": locked,
                    "support_reason": support_map.get(pid, ""),
                }
            return store[pid]

        max_ray_dist = float(v_norm["clip_end"])
        eps = 1e-4

        for iy in range(ny):
            ndc_y = 1.0 - 2.0 * ((iy + 0.5) / ny)
            for ix in range(nx):
                ndc_x = 2.0 * ((ix + 0.5) / nx) - 1.0
                d_np = cam_fwd + cam_right * (ndc_x * tx) + cam_up * (ndc_y * ty)
                d_np = d_np / float(np.linalg.norm(d_np))
                d_vec = Vector(d_np.tolist())

                sloc, _, sidx, sdist = subj_bvh.ray_cast(cam_orig_v, d_vec, max_ray_dist)
                if sloc is None or sidx is None:
                    continue

                isolated_hits += 1
                if ix == 0 or ix == nx - 1 or iy == 0 or iy == ny - 1:
                    touches_edge = True

                if world_bvh is None:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                target_dist = float(sdist) - eps
                if target_dist <= eps:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                # 1) Legacy opaque-BVH check (single first-hit)
                wloc0, _, widx0, wdist0 = world_bvh.ray_cast(cam_orig_v, d_vec, target_dist)
                if wloc0 is None or widx0 is None:
                    opaque_vis_hits += 1
                    alpha_vis_hits += 1
                    continue

                # 2) Alpha-cutout UV-sampled marching check
                t_cur = 0.0
                blocked = False
                steps = 0
                cur_loc, cur_idx, cur_dist = wloc0, widx0, float(wdist0)

                while steps <= max_alpha_penetrations:
                    t_hit = t_cur + cur_dist
                    meta = world_tri_meta[cur_idx]
                    pid = meta["part_id"]

                    if not meta["has_alpha_cutout"]:
                        # Solid hit (either legitimate_support or solid_occluder)
                        ent = _ensure_entry(occ_stats, meta)
                        ent["lost_rays"] += 1
                        if pid in support_map:
                            ent["support_rays"] += 1
                            support_occ_rays += 1
                        else:
                            ent["solid_rays"] += 1
                            solid_occ_rays += 1
                        blocked = True
                        break

                    # Real UV barycentric interpolation + texture alpha lookup
                    w0, w1, w2 = _barycentric_weights(cur_loc, meta["v0"], meta["v1"], meta["v2"])
                    u = w0 * meta["uv0"][0] + w1 * meta["uv1"][0] + w2 * meta["uv2"][0]
                    v = w0 * meta["uv0"][1] + w1 * meta["uv1"][1] + w2 * meta["uv2"][1]
                    alpha_val = _sample_alpha_uv(meta["alpha_sampler"], u, v)

                    if alpha_val < alpha_threshold:
                        # Transparent texel! Pass straight through and keep marching.
                        alpha_pass_events += 1
                        pent = _ensure_entry(pass_stats, meta)
                        pent["transparent_pass_rays"] += 1
                        t_next = t_hit + 5e-4
                        rem = target_dist - t_next
                        if rem <= eps:
                            break
                        t_cur = t_next
                        next_orig = cam_orig_v + d_vec * t_cur
                        nloc, _, nidx, ndist = world_bvh.ray_cast(next_orig, d_vec, rem)
                        if nloc is None or nidx is None:
                            break
                        cur_loc, cur_idx, cur_dist = nloc, nidx, float(ndist)
                        steps += 1
                    else:
                        # Opaque leaf texel!
                        ent = _ensure_entry(occ_stats, meta)
                        ent["lost_rays"] += 1
                        if pid in support_map:
                            ent["support_rays"] += 1
                            support_occ_rays += 1
                        else:
                            ent["alpha_leaf_rays"] += 1
                            alpha_leaf_rays += 1
                        blocked = True
                        break

                if not blocked:
                    alpha_vis_hits += 1

        op_frac = (opaque_vis_hits / isolated_hits) if isolated_hits > 0 else 0.0
        al_frac = (alpha_vis_hits / isolated_hits) if isolated_hits > 0 else 0.0
        return {
            "samples_cols": nx,
            "grid_dims": [nx, ny],
            "isolated_hits": isolated_hits,
            "opaque_visible_hits": opaque_vis_hits,
            "alpha_aware_visible_hits": alpha_vis_hits,
            "opaque_bvh_visible_fraction": round(op_frac, 6),
            "alpha_aware_visible_fraction": round(al_frac, 6),
            "touches_frame_edge": touches_edge,
            "alpha_transparent_pass_events": alpha_pass_events,
            "alpha_leaf_occluded_rays": alpha_leaf_rays,
            "solid_occluded_rays": solid_occ_rays,
            "support_occluded_rays": support_occ_rays,
            "occ_stats": occ_stats,
            "pass_stats": pass_stats,
        }

    coarse = _run_pass(samples)
    final_pass = coarse
    insufficient = False
    coarse_summary = None
    refined_summary = None
    warnings: list[str] = []

    if coarse["isolated_hits"] == 0:
        status = "out_of_frame"
        warnings.append("no_subject_samples")
    else:
        if 0 < coarse["isolated_hits"] < auto_refine_threshold:
            insufficient = True
            warnings.append(
                f"insufficient_samples_coarse({coarse['isolated_hits']}<{auto_refine_threshold})_auto_refined_2x"
            )
            refined = _run_pass(samples * 2)
            coarse_summary = {
                "samples_cols": coarse["samples_cols"],
                "grid_dims": coarse["grid_dims"],
                "isolated_hits": coarse["isolated_hits"],
                "opaque_bvh_visible_fraction": coarse["opaque_bvh_visible_fraction"],
                "alpha_aware_visible_fraction": coarse["alpha_aware_visible_fraction"],
            }
            refined_summary = {
                "samples_cols": refined["samples_cols"],
                "grid_dims": refined["grid_dims"],
                "isolated_hits": refined["isolated_hits"],
                "opaque_bvh_visible_fraction": refined["opaque_bvh_visible_fraction"],
                "alpha_aware_visible_fraction": refined["alpha_aware_visible_fraction"],
            }
            final_pass = refined

        if final_pass["touches_frame_edge"]:
            warnings.append("touches_frame_edge")

        vis = final_pass["alpha_aware_visible_fraction"]
        if vis >= 0.85:
            status = "visible"
        elif vis >= 0.45:
            status = "partially_occluded"
        else:
            status = "heavily_occluded"

    iso = max(final_pass["isolated_hits"], 1)
    occluders_detail: list[dict[str, Any]] = []
    for pid, st in sorted(final_pass["occ_stats"].items(), key=lambda kv: -kv[1]["lost_rays"]):
        if st["support_rays"] > 0 or pid in support_map:
            cls = "legitimate_support"
        elif st["alpha_leaf_rays"] >= st["solid_rays"] and st["alpha_leaf_rays"] > 0:
            cls = "alpha_leaf_occluder"
        else:
            cls = "solid_occluder"
        pass_cnt = final_pass["pass_stats"].get(pid, {}).get("transparent_pass_rays", 0)
        can_auto_fix = (cls != "legitimate_support") and (not st["locked"])
        occluders_detail.append({
            "part_id": pid,
            "source_uid": st["source_uid"],
            "obj_name": st["obj_name"],
            "lost_rays": st["lost_rays"],
            "lost_fraction": round(st["lost_rays"] / iso, 6) if final_pass["isolated_hits"] > 0 else 0.0,
            "classification": cls,
            "locked": st["locked"],
            "can_auto_fix": can_auto_fix,
            "transparent_pass_rays": pass_cnt,
            "support_reason": st["support_reason"],
        })

    transparent_pass_detail = [
        {
            "part_id": pid,
            "source_uid": st["source_uid"],
            "obj_name": st["obj_name"],
            "classification": "alpha_transparent_pass",
            "transparent_pass_rays": st["transparent_pass_rays"],
        }
        for pid, st in sorted(final_pass["pass_stats"].items(), key=lambda kv: -kv[1]["transparent_pass_rays"])
    ]

    report: dict[str, Any] = {
        "vista_name": v_norm["name"],
        "subject_part_ids": sorted(subj_actual_ids) if subj_actual_ids else sorted(subj_queries),
        "status": status,
        "isolated_hits": final_pass["isolated_hits"],
        "opaque_visible_hits": final_pass["opaque_visible_hits"],
        "alpha_aware_visible_hits": final_pass["alpha_aware_visible_hits"],
        "opaque_bvh_visible_fraction": final_pass["opaque_bvh_visible_fraction"],
        "alpha_aware_visible_fraction": final_pass["alpha_aware_visible_fraction"],
        "alpha_recovery_gain": round(
            final_pass["alpha_aware_visible_fraction"] - final_pass["opaque_bvh_visible_fraction"], 6
        ),
        "alpha_transparent_pass_events": final_pass["alpha_transparent_pass_events"],
        "alpha_leaf_occluded_rays": final_pass["alpha_leaf_occluded_rays"],
        "solid_occluded_rays": final_pass["solid_occluded_rays"],
        "support_occluded_rays": final_pass["support_occluded_rays"],
        "samples_used": final_pass["samples_cols"],
        "grid_dims": final_pass["grid_dims"],
        "insufficient_samples": insufficient,
        "warnings": warnings,
        "occluders_detail": occluders_detail,
        "transparent_pass_detail": transparent_pass_detail,
        "camera": {
            "location": v_norm["camera_location"],
            "target": v_norm["camera_target"],
            "lens": v_norm["lens"],
            "resolution": [res_w, res_h],
        },
    }
    if coarse_summary is not None:
        report["coarse_pass"] = coarse_summary
        report["refined_pass"] = refined_summary
    return report


# ---------------------------------------------------------------------------
# 3. Multi-Dimensional Visual & Spatial Quality Diagnostics Suite
# ---------------------------------------------------------------------------

def _read_png_rgb_float(png_path: Path) -> np.ndarray:
    """Load PNG as float32 RGB array in [0, 1]. Uses Pillow if available, else Blender bpy or pure PNG."""
    try:
        from PIL import Image

        with Image.open(png_path) as im:
            return np.asarray(im.convert("RGB"), dtype=np.float32) / 255.0
    except ImportError:
        pass

    try:
        import bpy

        img = bpy.data.images.load(str(png_path), check_existing=False)
        try:
            w, h = img.size[0], img.size[1]
            buf = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(buf)
            arr = buf.reshape((h, w, 4))[:, :, :3]
            # Flip vertically so row 0 is top-left matching standard image coordinates
            return arr[::-1, :, :].copy()
        finally:
            bpy.data.images.remove(img)
    except Exception:
        pass

    # Pure-Python minimal 8-bit RGB/RGBA PNG fallback
    raw = png_path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Not a valid PNG: {png_path}")
    pos = 8
    idat = bytearray()
    w = h = color_type = bit_depth = 0
    while pos < len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        cdata = raw[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bit_depth, color_type = struct.unpack(">IIBB", cdata[:10])
        elif ctype == b"IDAT":
            idat.extend(cdata)
        elif ctype == b"IEND":
            break
    if bit_depth != 8 or color_type not in (2, 6):
        raise RuntimeError(f"Fallback PNG reader requires Pillow for bit_depth={bit_depth}, color_type={color_type}")
    bpp = 3 if color_type == 2 else 4
    stride = w * bpp
    decomp = zlib.decompress(bytes(idat))
    out = np.zeros((h, stride), dtype=np.uint8)
    idx = 0
    for y in range(h):
        ftype = decomp[idx]
        idx += 1
        row = np.frombuffer(decomp[idx : idx + stride], dtype=np.uint8).astype(np.int32)
        idx += stride
        prev = out[y - 1].astype(np.int32) if y > 0 else np.zeros(stride, dtype=np.int32)
        if ftype == 0:
            rec = row
        elif ftype == 1:
            rec = row.copy()
            for i in range(bpp, stride):
                rec[i] = (rec[i] + rec[i - bpp]) & 255
        elif ftype == 2:
            rec = (row + prev) & 255
        elif ftype == 3:
            rec = row.copy()
            for i in range(stride):
                left = rec[i - bpp] if i >= bpp else 0
                rec[i] = (rec[i] + ((left + prev[i]) >> 1)) & 255
        elif ftype == 4:
            rec = row.copy()
            for i in range(stride):
                a = rec[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                pr = a if (pa <= pb and pa <= pc) else (b if pb <= pc else c)
                rec[i] = (rec[i] + pr) & 255
        else:
            raise RuntimeError(f"Unknown PNG filter {ftype}")
        out[y] = rec.astype(np.uint8)
    arr = out.reshape((h, w, bpp))[:, :, :3].astype(np.float32) / 255.0
    return arr


def analyze_image_exposure(
    png_path: str | Path,
    roi: tuple[int, int, int, int] | None = None,
    *,
    dark_threshold: float = 0.06,
    bright_threshold: float = 0.94,
    high_white_rgb: tuple[int, int, int] = (244, 243, 247),
    high_white_tol: int = 14,
) -> dict[str, Any]:
    """Analyze luminance histogram, dead-black crush, highlight clipping, and Miliastra #F4F3F7 high-white alert."""
    p = Path(png_path).resolve()
    arr = _read_png_rgb_float(p)
    h, w, _ = arr.shape
    if roi is not None:
        rx, ry, rw, rh = [int(v) for v in roi]
        if not (0 <= rx < rx + rw <= w and 0 <= ry < ry + rh <= h):
            raise ValueError(f"ROI {roi} 超出图像范围 {w}x{h}")
        arr = arr[ry : ry + rh, rx : rx + rw, :]

    lum = 0.2126 * arr[:, :, 0] + 0.7152 * arr[:, :, 1] + 0.0722 * arr[:, :, 2]
    dark_frac = float((lum < dark_threshold).mean())
    bright_frac = float((lum > bright_threshold).mean())

    # Miliastra high-white overexposure alert (near #F4F3F7 or very bright low-chroma white)
    rgb255 = arr * 255.0
    target_hw = np.asarray(high_white_rgb, dtype=np.float32).reshape((1, 1, 3))
    near_hw = np.max(np.abs(rgb255 - target_hw), axis=2) <= float(high_white_tol)
    chroma = rgb255.max(axis=2) - rgb255.min(axis=2)
    bright_neutral = (rgb255.min(axis=2) >= 232.0) & (chroma <= 18.0)
    high_white_frac = float((near_hw | bright_neutral).mean())

    p05, p50, p95 = [float(v) for v in np.percentile(lum, [5, 50, 95])]
    dyn_range = p95 - p05
    hist_counts, _ = np.histogram(lum, bins=16, range=(0.0, 1.0))
    hist_norm = [round(float(c) / max(int(lum.size), 1), 5) for c in hist_counts]

    warnings: list[str] = []
    if dark_frac >= 0.15:
        warnings.append(f"暗部死黑偏高（luminance<{dark_threshold} 占比 {dark_frac*100:.1f}%）")
    if bright_frac >= 0.08:
        warnings.append(f"亮斑过曝偏高（luminance>{bright_threshold} 占比 {bright_frac*100:.1f}%）")
    if high_white_frac >= 0.08:
        warnings.append(f"千星高白过曝警示（近似 #F4F3F7 面积占比 {high_white_frac*100:.1f}%）")
    if dyn_range < 0.18:
        warnings.append(f"画面灰平缺乏明暗对比（P95-P05={dyn_range:.3f}）")

    return {
        "image_path": str(p),
        "analyzed_size": [int(arr.shape[1]), int(arr.shape[0])],
        "roi": list(roi) if roi is not None else None,
        "dark_crush_fraction": round(dark_frac, 6),
        "bright_clip_fraction": round(bright_frac, 6),
        "miliastra_high_white_fraction": round(high_white_frac, 6),
        "luminance_mean": round(float(lum.mean()), 6),
        "luminance_std": round(float(lum.std()), 6),
        "luminance_p05": round(p05, 6),
        "luminance_p50": round(p50, 6),
        "luminance_p95": round(p95, 6),
        "dynamic_range_p95_p05": round(dyn_range, 6),
        "histogram_16bins": hist_norm,
        "warnings": warnings,
    }


def _voxel_signature_z_up(pts: np.ndarray, grid_n: int = 6) -> dict[str, Any]:
    """Compute name-independent, Z-rotation-invariant, and mirror-invariant 6x6x6 voxel signature."""
    centroid_xy = pts[:, :2].mean(axis=0)
    xy = pts[:, :2] - centroid_xy
    cov = (xy.T @ xy) / max(len(pts), 1)
    evals, evecs = np.linalg.eigh(cov)
    # Sort descending so e1 is major XY axis, e2 is minor XY axis
    order = np.argsort(evals)[::-1]
    evals = evals[order]
    evecs = evecs[:, order]
    e1 = evecs[:, 0]
    e2 = evecs[:, 1]

    z_vals = pts[:, 2]
    z_min, z_max = float(z_vals.min()), float(z_vals.max())
    dz = max(z_max - z_min, 1e-6)

    # Candidate orthogonal XY frames covering ALL 4 sign/mirror symmetries (+/-e1, +/-e2)
    # Plus 90-deg swap (+/-e2, +/-e1) if nearly square in XY
    frames = [
        (e1, e2),
        (-e1, e2),
        (e1, -e2),
        (-e1, -e2),
    ]
    u_raw = xy @ e1
    v_raw = xy @ e2
    du_raw = max(float(u_raw.max() - u_raw.min()), 1e-6)
    dv_raw = max(float(v_raw.max() - v_raw.min()), 1e-6)
    if max(du_raw, dv_raw) / min(du_raw, dv_raw) < 1.12 or (evals[0] / max(evals[1], 1e-12) < 1.15):
        frames.extend([
            (e2, e1),
            (-e2, e1),
            (e2, -e1),
            (-e2, -e1),
        ])

    grids: list[np.ndarray] = []
    bitstrings: list[str] = []
    for ax_u, ax_v in frames:
        u = xy @ ax_u
        v = xy @ ax_v
        u_min, u_max = float(u.min()), float(u.max())
        v_min, v_max = float(v.min()), float(v.max())
        du = max(u_max - u_min, 1e-6)
        dv = max(v_max - v_min, 1e-6)
        nu = np.clip(np.floor(((u - u_min) / du) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        nv = np.clip(np.floor(((v - v_min) / dv) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        nz = np.clip(np.floor(((z_vals - z_min) / dz) * (grid_n - 1e-6)).astype(int), 0, grid_n - 1)
        occ = np.zeros((grid_n, grid_n, grid_n), dtype=bool)
        occ[nu, nv, nz] = True
        flat = occ.reshape(-1)
        grids.append(flat)
        bitstrings.append("".join("1" if b else "0" for b in flat.tolist()))

    best_bits = min(bitstrings)
    canon_hash = hashlib.sha256(best_bits.encode("ascii")).hexdigest()[:16]
    d_major = max(du_raw, dv_raw)
    d_minor = min(du_raw, dv_raw)
    return {
        "canonical_size_xyz": [round(d_major, 4), round(d_minor, 4), round(dz, 4)],
        "aspect_ratios": [
            round(d_major / dz, 4),
            round(d_minor / dz, 4),
            round(d_major / max(d_minor, 1e-6), 4),
        ],
        "canonical_voxel_hash": canon_hash,
        "symmetry_grids": grids,
    }


def _max_symmetry_iou(grids_a: list[np.ndarray], grids_b: list[np.ndarray]) -> float:
    best = 0.0
    ga0 = grids_a[0]
    for gb in grids_b:
        inter = int(np.logical_and(ga0, gb).sum())
        union = int(np.logical_or(ga0, gb).sum())
        iou = (inter / union) if union > 0 else 1.0
        if iou > best:
            best = iou
    return best


def detect_geometric_repetition_bpy(
    scene,
    *,
    ignore_roles: set[str] | tuple[str, ...] | list[str] = ("floor", "ground", "water", "wall_shell"),
    grid_n: int = 6,
    size_tol: float = 0.06,
    voxel_iou_threshold: float = 0.80,
    near_distance_m: float = 4.5,
    vista: dict[str, Any] | None = None,
    resolution: tuple[int, int] = (1280, 720),
) -> dict[str, Any]:
    """Detect geometrically identical/mirrored/rotated repeated objects WITHOUT using object names."""
    import bpy

    ignore_set = {str(r).lower() for r in ignore_roles}
    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()

    cam = None
    if vista is not None:
        v_norm = _normalize_vistas([dict(vista, name=vista.get("name", "rep_check"))])[0]
        cam = _camera_basis(
            v_norm["camera_location"],
            v_norm["camera_target"],
            v_norm["lens"],
            resolution,
            sensor_width=v_norm["sensor_width"],
        )

    items: list[dict[str, Any]] = []
    for ob in sorted(scene.objects, key=lambda o: o.name):
        if ob.type != "MESH" or not _is_obj_visible(ob):
            continue
        role = str(ob.get("ag_role") or "").lower()
        if role in ignore_set:
            continue
        ev = ob.evaluated_get(deps)
        me = ev.to_mesh()
        try:
            if not me.vertices:
                continue
            me.calc_loop_triangles()
            mw = ev.matrix_world
            wverts = np.array([(mw @ v.co)[:] for v in me.vertices], dtype=np.float64)
            # Sample vertices + triangle centroids + edge midpoints for rigid-transform-invariant voxelization
            extra_pts = [wverts]
            if me.loop_triangles:
                tidx = np.array([[t.vertices[0], t.vertices[1], t.vertices[2]] for t in me.loop_triangles], dtype=np.int64)
                p0, p1, p2 = wverts[tidx[:, 0]], wverts[tidx[:, 1]], wverts[tidx[:, 2]]
                extra_pts.append((p0 + p1 + p2) / 3.0)
                extra_pts.append((p0 + p1) * 0.5)
                extra_pts.append((p1 + p2) * 0.5)
                extra_pts.append((p2 + p0) * 0.5)
            pts = np.vstack(extra_pts)
            sig = _voxel_signature_z_up(pts, grid_n=grid_n)
            center = wverts.mean(axis=0)
            in_frame = False
            if cam is not None:
                nx, ny, nz = _project_point_ndc(cam, center)
                in_frame = (nz > 0.05) and (-1.05 <= nx <= 1.05) and (-1.05 <= ny <= 1.05)
            items.append({
                "obj_name": ob.name,
                "part_id": str(ob.get("ag_part_id") or ob.name),
                "source_uid": str(ob.get("ag_source_uid") or ""),
                "role": role,
                "center_world": _round_vec(center, 4),
                "in_frame": in_frame,
                **sig,
            })
        finally:
            ev.to_mesh_clear()

    # Connected-component grouping purely by geometric dimensions + mirror/rotation-invariant voxel IoU
    n = len(items)
    parent = list(range(n))

    def _find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def _union(a: int, b: int) -> None:
        ra, rb = _find(a), _find(b)
        if ra != rb:
            parent[rb] = ra

    pair_ious: dict[tuple[int, int], float] = {}
    for i in range(n):
        si = items[i]["canonical_size_xyz"]
        for j in range(i + 1, n):
            sj = items[j]["canonical_size_xyz"]
            rel_diff = max(abs(si[k] - sj[k]) / max(si[k], sj[k], 1e-4) for k in range(3))
            if rel_diff > size_tol:
                continue
            iou = _max_symmetry_iou(items[i]["symmetry_grids"], items[j]["symmetry_grids"])
            if items[i]["canonical_voxel_hash"] == items[j]["canonical_voxel_hash"] or iou >= voxel_iou_threshold:
                _union(i, j)
                pair_ious[(i, j)] = iou

    clusters: dict[int, list[int]] = defaultdict(list)
    for i in range(n):
        clusters[_find(i)].append(i)

    repeated_groups: list[dict[str, Any]] = []
    for idxs in clusters.values():
        if len(idxs) < 2:
            continue
        # Compute pairwise distances & min IoU
        min_dist = float("inf")
        min_iou = 1.0
        for a_pos in range(len(idxs)):
            for b_pos in range(a_pos + 1, len(idxs)):
                ia, ib = idxs[a_pos], idxs[b_pos]
                ca = np.asarray(items[ia]["center_world"], dtype=np.float64)
                cb = np.asarray(items[ib]["center_world"], dtype=np.float64)
                d = float(np.linalg.norm(ca - cb))
                if d < min_dist:
                    min_dist = d
                iou = pair_ious.get((min(ia, ib), max(ia, ib)))
                if iou is None:
                    iou = _max_symmetry_iou(items[ia]["symmetry_grids"], items[ib]["symmetry_grids"])
                if iou < min_iou:
                    min_iou = iou
        in_frame_count = sum(1 for idx in idxs if items[idx]["in_frame"])
        crowded = min_dist < near_distance_m
        co_visible = in_frame_count >= 2
        members = [
            {
                "obj_name": items[idx]["obj_name"],
                "part_id": items[idx]["part_id"],
                "source_uid": items[idx]["source_uid"],
                "center_world": items[idx]["center_world"],
                "canonical_size_xyz": items[idx]["canonical_size_xyz"],
                "aspect_ratios": items[idx]["aspect_ratios"],
                "canonical_voxel_hash": items[idx]["canonical_voxel_hash"],
                "in_frame": items[idx]["in_frame"],
            }
            for idx in idxs
        ]
        repeated_groups.append({
            "group_size": len(members),
            "canonical_size_xyz": members[0]["canonical_size_xyz"],
            "aspect_ratios": members[0]["aspect_ratios"],
            "canonical_voxel_hash": members[0]["canonical_voxel_hash"],
            "group_min_voxel_iou": round(min_iou, 4),
            "min_pair_distance_m": round(min_dist, 4),
            "crowded_adjacent": crowded,
            "co_visible_in_frame": co_visible,
            "in_frame_count": in_frame_count,
            "members": members,
        })

    repeated_groups.sort(key=lambda g: (-g["group_size"], g["min_pair_distance_m"]))
    return {
        "name_independent": True,
        "voxel_grid": [grid_n, grid_n, grid_n],
        "analyzed_object_count": n,
        "repeated_group_count": len(repeated_groups),
        "repeated_groups": repeated_groups,
    }


def check_canopy_eave_and_vista_bpy(
    scene,
    *,
    eave_part_ids: list[str] | set[str],
    canopy_part_ids: list[str] | set[str],
    window_center: tuple[float, float, float] | list[float],
    window_normal: tuple[float, float, float] | list[float],
    vista_target_ids: list[str] | set[str],
    vista_ray_grid: tuple[int, int] = (12, 8),
    window_size: tuple[float, float] = (1.4, 1.4),
    eye_back_dist_m: float = 1.35,
    near_block_dist_m: float = 3.5,
    max_dist: float = 60.0,
    alpha_threshold: float = 0.5,
) -> dict[str, Any]:
    """Check BVH triangle overlap for canopy-eave clipping AND window vista unobstructedness."""
    import bpy
    from mathutils import Vector

    eave_q = {str(s) for s in eave_part_ids if str(s)}
    canopy_q = {str(s) for s in canopy_part_ids if str(s)}
    target_q = {str(s) for s in vista_target_ids if str(s)}

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    img_cache: dict[int, np.ndarray] = {}

    eave_objs = []
    canopy_objs = []
    all_visible_objs = []
    for ob in scene.objects:
        if ob.type != "MESH" or not _is_obj_visible(ob):
            continue
        all_visible_objs.append(ob)
        if _matches_id_or_prefix(ob, eave_q):
            eave_objs.append(ob)
        if _matches_id_or_prefix(ob, canopy_q):
            canopy_objs.append(ob)

    eave_bvh, eave_meta, _ = _build_rich_bvh_bpy(eave_objs, deps, img_cache)
    canopy_bvh, canopy_meta, _ = _build_rich_bvh_bpy(canopy_objs, deps, img_cache)

    # Part A: Canopy-eave BVH triangle overlap
    overlap_pairs: list[tuple[int, int]] = []
    if eave_bvh is not None and canopy_bvh is not None:
        overlap_pairs = list(eave_bvh.overlap(canopy_bvh))

    clip_pts = []
    conflict_pairs: dict[tuple[str, str], int] = defaultdict(int)
    for ei, ci in overlap_pairs:
        em = eave_meta[ei]
        cm = canopy_meta[ci]
        conflict_pairs[(em["part_id"], cm["part_id"])] += 1
        # Record overlapping triangle centroids
        c_e = (em["v0"] + em["v1"] + em["v2"]) / 3.0
        c_c = (cm["v0"] + cm["v1"] + cm["v2"]) / 3.0
        clip_pts.append(((c_e + c_c) * 0.5)[:])

    if clip_pts:
        c_arr = np.asarray(clip_pts, dtype=np.float64)
        clip_min = _round_vec(c_arr.min(axis=0), 4)
        clip_max = _round_vec(c_arr.max(axis=0), 4)
        clip_center = _round_vec(c_arr.mean(axis=0), 4)
    else:
        clip_min = clip_max = clip_center = None

    canopy_eave_clipping = {
        "has_clipping": len(overlap_pairs) > 0,
        "overlap_triangle_pairs": len(overlap_pairs),
        "clipping_bbox_min": clip_min,
        "clipping_bbox_max": clip_max,
        "clipping_center": clip_center,
        "conflicting_pairs": [
            {"eave_part_id": ep, "canopy_part_id": cp, "triangle_pairs": cnt}
            for (ep, cp), cnt in sorted(conflict_pairs.items(), key=lambda kv: -kv[1])
        ],
    }

    # Part B: Window vista unobstructedness (alpha-aware raycast from interior eye through window opening)
    world_bvh, world_meta, _ = _build_rich_bvh_bpy(all_visible_objs, deps, img_cache)
    w_center = np.asarray(window_center, dtype=np.float64)
    w_norm = np.asarray(window_normal, dtype=np.float64)
    w_norm = w_norm / max(float(np.linalg.norm(w_norm)), 1e-9)
    up_ref = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    u_axis = np.cross(up_ref, w_norm)
    if float(np.linalg.norm(u_axis)) < 1e-6:
        u_axis = np.array([1.0, 0.0, 0.0], dtype=np.float64)
    u_axis = u_axis / float(np.linalg.norm(u_axis))
    v_axis = np.cross(w_norm, u_axis)
    v_axis = v_axis / float(np.linalg.norm(v_axis))

    eye = w_center - w_norm * max(0.3, float(eye_back_dist_m))
    nx, ny = max(2, int(vista_ray_grid[0])), max(2, int(vista_ray_grid[1]))
    win_w, win_h = float(window_size[0]), float(window_size[1])

    total_rays = nx * ny
    target_hits = 0
    sky_hits = 0
    blocked_near = 0
    blocked_far = 0
    near_blockers: dict[str, int] = defaultdict(int)

    for iy in range(ny):
        fv = ((iy + 0.5) / ny) - 0.5
        for ix in range(nx):
            fu = ((ix + 0.5) / nx) - 0.5
            p_win = w_center + u_axis * (fu * win_w) + v_axis * (fv * win_h)
            d_np = p_win - eye
            d_np = d_np / max(float(np.linalg.norm(d_np)), 1e-9)
            # Start ray slightly outside the window opening plane to skip the wall itself
            start_np = p_win + w_norm * 0.08
            start_v = Vector(start_np.tolist())
            d_vec = Vector(d_np.tolist())

            if world_bvh is None:
                sky_hits += 1
                continue

            # Alpha-aware march
            t_cur = 0.0
            hit_meta = None
            hit_total_dist = None
            for _ in range(16):
                rem = max_dist - t_cur
                if rem <= 1e-3:
                    break
                loc, _, idx, dist = world_bvh.ray_cast(start_v + d_vec * t_cur, d_vec, rem)
                if loc is None or idx is None:
                    break
                meta = world_meta[idx]
                t_hit = t_cur + float(dist)
                if meta["has_alpha_cutout"]:
                    w0, w1, w2 = _barycentric_weights(loc, meta["v0"], meta["v1"], meta["v2"])
                    u = w0 * meta["uv0"][0] + w1 * meta["uv1"][0] + w2 * meta["uv2"][0]
                    v = w0 * meta["uv0"][1] + w1 * meta["uv1"][1] + w2 * meta["uv2"][1]
                    if _sample_alpha_uv(meta["alpha_sampler"], u, v) < alpha_threshold:
                        t_cur = t_hit + 5e-4
                        continue
                hit_meta = meta
                hit_total_dist = t_hit
                break

            if hit_meta is None:
                sky_hits += 1
            else:
                pid = hit_meta["part_id"]
                oname = hit_meta["obj_name"]
                is_target = any(
                    pid == tq or oname == tq or pid.startswith(tq) or oname.startswith(tq)
                    for tq in target_q
                )
                if is_target:
                    target_hits += 1
                elif hit_total_dist is not None and hit_total_dist <= near_block_dist_m:
                    blocked_near += 1
                    near_blockers[pid] += 1
                else:
                    blocked_far += 1

    vista_target_frac = target_hits / total_rays
    sky_frac = sky_hits / total_rays
    near_block_frac = blocked_near / total_rays

    return {
        "canopy_eave_clipping": canopy_eave_clipping,
        "window_vista": {
            "window_center": _round_vec(w_center, 4),
            "window_normal": _round_vec(w_norm, 4),
            "total_rays": total_rays,
            "vista_target_fraction": round(vista_target_frac, 4),
            "open_sky_fraction": round(sky_frac, 4),
            "unobstructed_fraction": round(vista_target_frac + sky_frac, 4),
            "blocked_near_fraction": round(near_block_frac, 4),
            "blocked_far_fraction": round(blocked_far / total_rays, 4),
            "is_window_blocked": near_block_frac > 0.35,
            "near_blockers": [
                {"part_id": pid, "rays": cnt, "fraction": round(cnt / total_rays, 4)}
                for pid, cnt in sorted(near_blockers.items(), key=lambda kv: -kv[1])
            ],
        },
    }


def check_walkway_and_camera_corridor_bpy(
    scene,
    waypoints: list[tuple[float, float, float] | list[float]],
    *,
    human_radius: float = 0.38,
    human_height: float = 1.80,
    camera_radius: float = 0.30,
    camera_height: float = 1.65,
    step_m: float = 0.25,
    floor_clearance_m: float = 0.14,
    ignore_part_ids: list[str] | set[str] | None = None,
    ignore_roles: set[str] | tuple[str, ...] | list[str] = ("floor", "ground"),
) -> dict[str, Any]:
    """Check Master Outline 06.5 walkway clearance & 06.8 camera corridor along path waypoints."""
    import bpy
    from mathutils import Vector

    if len(waypoints) < 2:
        raise ValueError("waypoints 至少需要 2 个路径点")

    ignore_q = {str(s) for s in (ignore_part_ids or []) if str(s)}
    ignore_r = {str(r).lower() for r in ignore_roles}

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    img_cache: dict[int, np.ndarray] = {}

    obs_objs = []
    for ob in scene.objects:
        if ob.type != "MESH" or not _is_obj_visible(ob):
            continue
        if str(ob.get("ag_role") or "").lower() in ignore_r:
            continue
        if ignore_q and _matches_id_or_prefix(ob, ignore_q):
            continue
        obs_objs.append(ob)

    obs_bvh, obs_meta, _ = _build_rich_bvh_bpy(obs_objs, deps, img_cache)

    # Sample densely along waypoint polyline
    sample_pts: list[np.ndarray] = []
    for i in range(len(waypoints) - 1):
        p0 = np.asarray(waypoints[i], dtype=np.float64)
        p1 = np.asarray(waypoints[i + 1], dtype=np.float64)
        seg_len = float(np.linalg.norm(p1 - p0))
        n_steps = max(1, int(math.ceil(seg_len / max(step_m, 0.05))))
        for s in range(n_steps):
            t = s / n_steps
            sample_pts.append(p0 * (1.0 - t) + p1 * t)
    sample_pts.append(np.asarray(waypoints[-1], dtype=np.float64))

    human_zs = np.linspace(floor_clearance_m, human_height, 5).tolist()
    cam_zs = [camera_height - 0.12, camera_height, camera_height + 0.12]

    human_collisions: list[dict[str, Any]] = []
    camera_collisions: list[dict[str, Any]] = []
    conflict_parts: set[str] = set()

    if obs_bvh is not None:
        for idx_pt, pt in enumerate(sample_pts):
            # Human envelope check
            best_h = None
            for dz in human_zs:
                probe = Vector((float(pt[0]), float(pt[1]), float(pt[2] + dz)))
                loc, _, tidx, dist = obs_bvh.find_nearest(probe, human_radius)
                if loc is not None and tidx is not None:
                    if best_h is None or float(dist) < best_h["clearance_m"]:
                        meta = obs_meta[tidx]
                        best_h = {
                            "sample_index": idx_pt,
                            "waypoint_xyz": _round_vec(pt, 4),
                            "probe_z_offset_m": round(float(dz), 3),
                            "hit_xyz": _round_vec(loc, 4),
                            "clearance_m": round(float(dist), 4),
                            "part_id": meta["part_id"],
                            "obj_name": meta["obj_name"],
                        }
            if best_h is not None:
                human_collisions.append(best_h)
                conflict_parts.add(best_h["part_id"])

            # Camera corridor check
            best_c = None
            for dz in cam_zs:
                probe = Vector((float(pt[0]), float(pt[1]), float(pt[2] + dz)))
                loc, _, tidx, dist = obs_bvh.find_nearest(probe, camera_radius)
                if loc is not None and tidx is not None:
                    if best_c is None or float(dist) < best_c["clearance_m"]:
                        meta = obs_meta[tidx]
                        best_c = {
                            "sample_index": idx_pt,
                            "waypoint_xyz": _round_vec(pt, 4),
                            "probe_z_offset_m": round(float(dz), 3),
                            "hit_xyz": _round_vec(loc, 4),
                            "clearance_m": round(float(dist), 4),
                            "part_id": meta["part_id"],
                            "obj_name": meta["obj_name"],
                        }
            if best_c is not None:
                camera_collisions.append(best_c)
                conflict_parts.add(best_c["part_id"])

    return {
        "walkway_clear": len(human_collisions) == 0,
        "camera_corridor_clear": len(camera_collisions) == 0,
        "human_envelope": {"radius_m": human_radius, "height_m": human_height},
        "camera_envelope": {"radius_m": camera_radius, "height_m": camera_height},
        "total_samples": len(sample_pts),
        "human_collision_count": len(human_collisions),
        "camera_collision_count": len(camera_collisions),
        "conflicting_part_ids": sorted(conflict_parts),
        "human_collisions": human_collisions[:30],
        "camera_collisions": camera_collisions[:30],
        "game_physics_verified": False,
    }


def analyze_foreground_clutter_bpy(
    scene,
    vista: dict[str, Any],
    *,
    near_dist_m: float = 3.5,
    floor_roles: set[str] | tuple[str, ...] | list[str] = ("floor", "ground"),
    resolution: tuple[int, int] = (1280, 720),
    samples: int = 96,
    bottom_band_fraction: float = 0.45,
) -> dict[str, Any]:
    """Measure near-field foreground props cluttering the lower screen band."""
    import bpy
    from mathutils import Vector

    v_norm = _normalize_vistas([dict(vista, name=vista.get("name", "clutter"))])[0]
    cam = _camera_basis(
        v_norm["camera_location"],
        v_norm["camera_target"],
        v_norm["lens"],
        resolution,
        sensor_width=v_norm["sensor_width"],
    )
    floor_r = {str(r).lower() for r in floor_roles}

    bpy.context.view_layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    img_cache: dict[int, np.ndarray] = {}

    objs = [ob for ob in scene.objects if ob.type == "MESH" and _is_obj_visible(ob)]
    bvh, tri_meta, _ = _build_rich_bvh_bpy(objs, deps, img_cache)

    nx = max(8, int(samples))
    ny = max(8, int(round(nx * cam["height"] / max(cam["width"], 1))))
    total_rays = nx * ny
    bottom_start_y = int(round(ny * (1.0 - bottom_band_fraction)))
    bottom_total = nx * max(1, ny - bottom_start_y)

    cam_orig_v = Vector(cam["origin"].tolist())
    fg_hits = 0
    bottom_fg_hits = 0
    fg_props: dict[str, int] = defaultdict(int)
    bottom_props: dict[str, int] = defaultdict(int)

    if bvh is not None:
        for iy in range(ny):
            ndc_y = 1.0 - 2.0 * ((iy + 0.5) / ny)
            in_bottom = iy >= bottom_start_y
            for ix in range(nx):
                ndc_x = 2.0 * ((ix + 0.5) / nx) - 1.0
                d_np = cam["forward"] + cam["right"] * (ndc_x * cam["tan_half_x"]) + cam["up"] * (ndc_y * cam["tan_half_y"])
                d_np = d_np / float(np.linalg.norm(d_np))
                d_vec = Vector(d_np.tolist())
                loc, _, idx, dist = bvh.ray_cast(cam_orig_v, d_vec, near_dist_m)
                if loc is None or idx is None:
                    continue
                meta = tri_meta[idx]
                if meta["role"].lower() in floor_r:
                    continue
                fg_hits += 1
                fg_props[meta["part_id"]] += 1
                if in_bottom:
                    bottom_fg_hits += 1
                    bottom_props[meta["part_id"]] += 1

    fg_frac = fg_hits / total_rays
    bottom_fg_frac = bottom_fg_hits / max(bottom_total, 1)
    clutter_detected = (len(bottom_props) >= 5) or (len(bottom_props) >= 3 and bottom_fg_frac > 0.35)
    warnings: list[str] = []
    if clutter_detected:
        warnings.append(
            f"近景({near_dist_m:.1f}m内)画面底部散落 {len(bottom_props)} 件道具，占比 {bottom_fg_frac*100:.1f}%，存在杂乱挡视线风险"
        )

    return {
        "vista_name": v_norm["name"],
        "near_dist_m": near_dist_m,
        "bottom_band_fraction": bottom_band_fraction,
        "foreground_screen_fraction": round(fg_frac, 4),
        "bottom_foreground_fraction": round(bottom_fg_frac, 4),
        "foreground_prop_count": len(fg_props),
        "bottom_prop_count": len(bottom_props),
        "clutter_detected": clutter_detected,
        "warnings": warnings,
        "bottom_props_detail": [
            {"part_id": pid, "rays": cnt, "bottom_fraction": round(cnt / max(bottom_total, 1), 4)}
            for pid, cnt in sorted(bottom_props.items(), key=lambda kv: -kv[1])
        ],
    }


# ---------------------------------------------------------------------------
# 4. Closed-Loop Occlusion Fix Decider
# ---------------------------------------------------------------------------

def propose_and_apply_occlusion_fix(
    visibility_report: dict[str, Any],
    doc,
    catalog,
    *,
    strategy: str = "relocate",
    safe_anchor_world: tuple[float, float, float] | list[float] | None = None,
    new_yaw_deg: float | None = None,
    max_replacement_height: float = 1.15,
    replacement_role: str = "",
    replacement_query: str = "",
    preferred_replacement_id: int | None = None,
    min_lost_fraction: float = 0.05,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Decide and optionally execute a closed-loop occlusion fix on PlacementDocument.

    Rules:
      1. Never remove/move/replace `legitimate_support` items (explicitly skipped & reported).
      2. Ignore `alpha_transparent_pass` non-blocking rays.
      3. Enforce lock protection: if all actionable blockers are locked, refuse mutation and
         return explicit lock conflict + alternative suggestions.
      4. Supports `strategy="relocate"` (move to safe_anchor_world or lateral clearance) and
         `strategy="replace_low"` (query AssetCatalog.search for a low substitute such as
         20001082 and invoke `doc.replace_asset`).
    """
    if strategy not in ("relocate", "replace_low"):
        raise ValueError(f"不支持的修复策略: {strategy!r}（仅支持 'relocate' 或 'replace_low'）")

    occluders = list(visibility_report.get("occluders_detail") or [])
    skipped_supports: list[dict[str, Any]] = []
    actionable: list[dict[str, Any]] = []

    for occ in occluders:
        if occ.get("classification") == "legitimate_support":
            skipped_supports.append({
                "part_id": occ["part_id"],
                "lost_fraction": occ.get("lost_fraction", 0.0),
                "reason": occ.get("support_reason") or "合法承托件，禁止删除或挪走",
            })
            continue
        if float(occ.get("lost_fraction", 0.0)) < min_lost_fraction:
            continue
        actionable.append(occ)

    if not actionable:
        return {
            "status": "no_fix_needed",
            "applied": False,
            "strategy": strategy,
            "skipped_supports": skipped_supports,
            "message": "无可动主要遮挡件（合法承托件已保护，透明穿透叶面已放行）",
        }

    # Check lock / support state in PlacementDocument
    locked_blockers: list[dict[str, Any]] = []
    movable_blockers: list[dict[str, Any]] = []
    unmanaged_blockers: list[dict[str, Any]] = []

    for occ in actionable:
        pid = occ["part_id"]
        rec = doc.placements.get(pid) if hasattr(doc, "placements") else None
        if rec is None:
            unmanaged_blockers.append(occ)
            continue
        if rec.get("is_support_of"):
            skipped_supports.append({
                "part_id": pid,
                "lost_fraction": occ.get("lost_fraction", 0.0),
                "reason": f"PlacementDocument 声明其承托 {rec['is_support_of']}，拒绝移动或替换",
            })
            continue
        if rec.get("locked") or occ.get("locked"):
            locked_blockers.append({
                "part_id": pid,
                "asset_id": rec.get("asset_id"),
                "asset_name": rec.get("asset_name"),
                "lost_fraction": occ.get("lost_fraction", 0.0),
                "classification": occ.get("classification"),
            })
        else:
            movable_blockers.append((occ, rec))

    # Prefer solid_occluder before alpha_leaf_occluder, sorted by lost_fraction desc
    movable_blockers.sort(
        key=lambda pair: (0 if pair[0].get("classification") == "solid_occluder" else 1, -float(pair[0].get("lost_fraction", 0.0)))
    )

    if not movable_blockers:
        if locked_blockers:
            return {
                "status": "blocked_by_lock",
                "applied": False,
                "strategy": strategy,
                "locked_blockers": locked_blockers,
                "skipped_supports": skipped_supports,
                "unmanaged_blockers": unmanaged_blockers,
                "alternative_suggestions": [
                    f"主要遮挡件 {[b['part_id'] for b in locked_blockers]} 已锁定，拒绝强行挪动",
                    "替代方案 1：调整导视主体位置或抬高挂牌高度以越过锁定遮挡件",
                    "替代方案 2：微调参观机位视角或焦距",
                    "替代方案 3：由作者显式解锁该对象后再执行闭环修复",
                ],
            }
        return {
            "status": "unmanaged_blocker_only",
            "applied": False,
            "strategy": strategy,
            "skipped_supports": skipped_supports,
            "unmanaged_blockers": unmanaged_blockers,
            "message": "主要遮挡件不在 PlacementDocument 管理列表中（如建筑固定结构），请人工评估",
        }

    chosen_occ, chosen_rec = movable_blockers[0]
    target_pid = chosen_occ["part_id"]

    if strategy == "relocate":
        old_anchor = list(chosen_rec["anchor_world"])
        if safe_anchor_world is not None:
            new_anchor = tuple(float(v) for v in safe_anchor_world)
        else:
            # Compute lateral offset perpendicular to camera-to-target sightline
            cam_info = visibility_report.get("camera") or {}
            cloc = np.asarray(cam_info.get("location", [0.0, -5.0, 1.6]), dtype=np.float64)
            ctgt = np.asarray(cam_info.get("target", [0.0, 0.0, 1.2]), dtype=np.float64)
            fwd = ctgt - cloc
            fwd[2] = 0.0
            fn = float(np.linalg.norm(fwd))
            fwd = (fwd / fn) if fn > 1e-6 else np.array([0.0, 1.0, 0.0])
            lateral = np.array([fwd[1], -fwd[0], 0.0], dtype=np.float64)
            asset_rec = catalog.get(chosen_rec["asset_id"]) if catalog else None
            span = max(asset_rec["size_xyz"][:2]) if (asset_rec and asset_rec.get("size_xyz")) else 1.5
            shift = lateral * (span + 1.1)
            new_anchor = (
                round(old_anchor[0] + float(shift[0]), 5),
                round(old_anchor[1] + float(shift[1]), 5),
                round(old_anchor[2], 5),
            )

        updated = None
        if not dry_run:
            updated = doc.move_part(
                target_pid,
                new_anchor,
                new_yaw_deg=new_yaw_deg,
                reason="visual_qa_occlusion_relocate",
            )
        return {
            "status": "applied" if not dry_run else "proposed",
            "applied": not dry_run,
            "strategy": "relocate",
            "target_part_id": target_pid,
            "target_classification": chosen_occ.get("classification"),
            "lost_fraction_before": chosen_occ.get("lost_fraction"),
            "old_anchor_world": old_anchor,
            "new_anchor_world": list(new_anchor),
            "skipped_supports": skipped_supports,
            "locked_blockers": locked_blockers,
            "updated_record": updated,
        }

    # strategy == "replace_low"
    cur_asset_id = int(chosen_rec["asset_id"])
    chosen_candidate = None
    candidates_considered: list[dict[str, Any]] = []

    if preferred_replacement_id is not None:
        pref = catalog.get(int(preferred_replacement_id))
        if pref and pref.get("has_real_mesh") and pref["template_binding"]["exportable"]:
            sz = pref.get("size_xyz") or [0, 0, 999]
            if sz[2] <= max_replacement_height:
                chosen_candidate = pref
                candidates_considered.append({
                    "asset_id": pref["asset_id"],
                    "name": pref["name"],
                    "height_m": sz[2],
                })

    if chosen_candidate is None:
        search_res = catalog.search(
            query=replacement_query,
            role=replacement_role,
            max_height=max_replacement_height,
            exportable_only=True,
            real_mesh_only=True,
            limit=30,
        )
        filtered = []
        for cand in search_res.get("results", []):
            cid = int(cand["asset_id"])
            if cid == cur_asset_id:
                continue
            # Exclude bare geometric primitives when real native props exist
            if cand.get("category") == "白模基元":
                continue
            sz = cand.get("size_xyz") or [0, 0, 0]
            if sz[2] < 0.25 or sz[2] > max_replacement_height:
                continue
            filtered.append(cand)
        # Prefer evaluated_mesh / ready_measured, and compact height around 0.5-1.0m (e.g., 20001082)
        filtered.sort(
            key=lambda c: (
                0 if c.get("availability") == "ready_measured" else 1,
                0 if "矮柜" in c.get("name", "") or "矮柜" in c.get("purpose_tags", []) else 1,
                abs((c.get("size_xyz") or [0, 0, 0.85])[2] - 0.85),
                int(c["asset_id"]),
            )
        )
        candidates_considered = [
            {"asset_id": c["asset_id"], "name": c["name"], "height_m": (c.get("size_xyz") or [0, 0, 0])[2]}
            for c in filtered[:8]
        ]
        if filtered:
            chosen_candidate = filtered[0]

    if chosen_candidate is None:
        return {
            "status": "no_low_replacement_found",
            "applied": False,
            "strategy": "replace_low",
            "target_part_id": target_pid,
            "skipped_supports": skipped_supports,
            "message": f"未在素材库中找到高度 <= {max_replacement_height}m 的可用低矮替代件",
        }

    new_aid = int(chosen_candidate["asset_id"])
    updated = None
    if not dry_run:
        updated = doc.replace_asset(
            target_pid,
            new_aid,
            preserve_color=True,
            require_real_mesh=True,
        )
    return {
        "status": "applied" if not dry_run else "proposed",
        "applied": not dry_run,
        "strategy": "replace_low",
        "target_part_id": target_pid,
        "target_classification": chosen_occ.get("classification"),
        "lost_fraction_before": chosen_occ.get("lost_fraction"),
        "old_asset_id": cur_asset_id,
        "old_asset_name": chosen_rec.get("asset_name"),
        "new_asset_id": new_aid,
        "new_asset_name": chosen_candidate["name"],
        "new_height_m": (chosen_candidate.get("size_xyz") or [0, 0, 0])[2],
        "candidates_considered": candidates_considered,
        "skipped_supports": skipped_supports,
        "locked_blockers": locked_blockers,
        "updated_record": updated,
    }
