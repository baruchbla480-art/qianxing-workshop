"""Blender 5.3 native 4-time lighting presets, stylized cel/outline nodes (zero deprecated MixRGB), and shared-light protection.

Provenance & License:
- Time-of-day atmosphere parameters adapted from Nahida-GIAStudio genshinSky.ts (GPL-3.0, commit 59216889c).
- Strictly adheres to Blender 5.3 API (`ShaderNodeMix` with `data_type='RGBA'`, never `ShaderNodeMixRGB`).
- Clearly distinguishes Blender preview lighting from static GIA export (which carries no sky/lights).
"""
from __future__ import annotations

import math
from typing import Any

from ..project.schema import ProjectDocument

LIGHTING_PRESETS: dict[str, dict[str, Any]] = {
    "day_noon": {
        "label": "正午晴日",
        "sun_elevation_deg": 58.0,
        "sun_azimuth_deg": 35.0,
        "sun_energy": 3.4,
        "sun_color": (1.0, 0.97, 0.92),
        "sky_color": (0.48, 0.72, 0.96),
        "ambient_strength": 0.45,
        "exposure": 0.0,
        "static_gia_note": "仅 Blender 预览与工程保存；静态 GIA 不含天空与灯光",
    },
    "golden_hour": {
        "label": "黄昏暖阳",
        "sun_elevation_deg": 18.0,
        "sun_azimuth_deg": 72.0,
        "sun_energy": 2.8,
        "sun_color": (1.0, 0.68, 0.42),
        "sky_color": (0.76, 0.55, 0.45),
        "ambient_strength": 0.35,
        "exposure": -0.1,
        "static_gia_note": "仅 Blender 预览与工程保存；静态 GIA 不含天空与灯光",
    },
    "dusk_blue": {
        "label": "暮色蓝调",
        "sun_elevation_deg": 7.0,
        "sun_azimuth_deg": -115.0,
        "sun_energy": 1.2,
        "sun_color": (0.62, 0.70, 0.95),
        "sky_color": (0.20, 0.27, 0.46),
        "ambient_strength": 0.25,
        "exposure": 0.15,
        "static_gia_note": "仅 Blender 预览与工程保存；静态 GIA 不含天空与灯光",
    },
    "night_lantern": {
        "label": "夜景灯火",
        "sun_elevation_deg": 28.0,
        "sun_azimuth_deg": -40.0,
        "sun_energy": 0.45,
        "sun_color": (0.45, 0.58, 0.88),
        "sky_color": (0.05, 0.08, 0.16),
        "ambient_strength": 0.14,
        "exposure": 0.25,
        "static_gia_note": "仅 Blender 预览与工程保存；静态 GIA 不含天空与灯光",
    },
}


def apply_blender53_lighting_preset(bpy_mod: Any, preset_key: str) -> dict[str, Any]:
    """Configure Blender 5.3 scene sun & world background using 100% Blender 5.3-native API."""
    if preset_key not in LIGHTING_PRESETS:
        raise KeyError(f"Unknown lighting preset {preset_key!r}; expected {sorted(LIGHTING_PRESETS)}")
    p = LIGHTING_PRESETS[preset_key]
    scene = bpy_mod.context.scene

    # World background
    if scene.world is None:
        scene.world = bpy_mod.data.worlds.new("MiliastraWorld")
    world = scene.world
    world.use_nodes = True
    nt = world.node_tree
    bg = next((n for n in nt.nodes if n.type == "BACKGROUND"), None)
    if bg is None:
        bg = nt.nodes.new("ShaderNodeBackground")
    bg.inputs["Color"].default_value = (*p["sky_color"], 1.0)
    bg.inputs["Strength"].default_value = float(p["ambient_strength"])

    # Main key sun (reuses existing Miliastra_KeySun without deleting user lights!)
    sun_obj = bpy_mod.data.objects.get("Miliastra_KeySun")
    if sun_obj is None:
        sun_data = bpy_mod.data.lights.new("Miliastra_KeySun", type="SUN")
        sun_obj = bpy_mod.data.objects.new("Miliastra_KeySun", sun_data)
        scene.collection.objects.link(sun_obj)
    sun_obj.data.energy = float(p["sun_energy"])
    sun_obj.data.color = p["sun_color"]
    elev = math.radians(90.0 - float(p["sun_elevation_deg"]))
    azim = math.radians(float(p["sun_azimuth_deg"]))
    sun_obj.rotation_euler = (elev, 0.0, azim)

    scene.view_settings.exposure = float(p["exposure"])
    return {"preset": preset_key, "label": p["label"], "preview_only": True, "static_gia_note": p["static_gia_note"]}


def build_blender53_stylized_material(
    bpy_mod: Any,
    name: str,
    *,
    base_rgb: tuple[float, float, float] = (0.72, 0.68, 0.62),
    tint_rgb: tuple[float, float, float] = (1.0, 1.0, 1.0),
    color_strength: float = 100.0,
    blend_mode: str = "cover",
    metallic: float = 0.0,
    smoothness: float = 0.35,
    outline_rim: bool = True,
) -> Any:
    """Create a Blender 5.3-native stylized material using `ShaderNodeMix` (data_type='RGBA'), never `MixRGB`.

    Correctly models `color_strength` (f4) as tint blend factor, NEVER object Alpha transparency!
    """
    mat = bpy_mod.data.materials.new(name=name)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()

    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    mix = nt.nodes.new("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.blend_type = "MULTIPLY" if blend_mode == "multiply" else "MIX"
    mix.inputs["Factor"].default_value = max(0.0, min(1.0, float(color_strength) / 100.0))
    mix.inputs["A"].default_value = (*base_rgb, 1.0)
    mix.inputs["B"].default_value = (*tint_rgb, 1.0)

    bsdf.inputs["Metallic"].default_value = max(0.0, min(1.0, float(metallic) / 100.0 if metallic > 1.0 else float(metallic)))
    smooth_01 = float(smoothness) / 100.0 if smoothness > 1.0 else float(smoothness)
    bsdf.inputs["Roughness"].default_value = max(0.05, min(1.0, 1.0 - smooth_01))
    # Explicitly keep Alpha = 1.0 (f4 color_strength is NOT transparency!)
    if "Alpha" in bsdf.inputs:
        bsdf.inputs["Alpha"].default_value = 1.0

    if outline_rim:
        # Subtle Fresnel stylized rim/contour darkening for crisp anime readability
        lw = nt.nodes.new("ShaderNodeLayerWeight")
        lw.inputs["Blend"].default_value = 0.18
        rim_mix = nt.nodes.new("ShaderNodeMix")
        rim_mix.data_type = "RGBA"
        rim_mix.blend_type = "MULTIPLY"
        rim_mix.inputs["B"].default_value = (0.78, 0.78, 0.82, 1.0)
        nt.links.new(lw.outputs["Facing"], rim_mix.inputs["Factor"])
        nt.links.new(mix.outputs["Result"], rim_mix.inputs["A"])
        nt.links.new(rim_mix.outputs["Result"], bsdf.inputs["Base Color"])
    else:
        nt.links.new(mix.outputs["Result"], bsdf.inputs["Base Color"])

    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def remove_environment_safely(doc: ProjectDocument, env_name: str) -> dict[str, Any]:
    """Delete an environment preset while PROTECTING any lights still shared with other environments."""
    if env_name not in doc.environments:
        raise KeyError(f"Environment {env_name!r} not found")
    if len(doc.environments) <= 1:
        raise ValueError("Cannot delete the last remaining environment")
    del doc.environments[env_name]
    if doc.active_environment == env_name:
        doc.active_environment = next(iter(doc.environments))

    preserved_shared: list[str] = []
    orphaned_removed: list[str] = []
    for luid, lgt in list(doc.lights.items()):
        if env_name in lgt.shared_environments:
            lgt.shared_environments = [e for e in lgt.shared_environments if e != env_name]
            if lgt.shared_environments:
                preserved_shared.append(luid)
            else:
                orphaned_removed.append(luid)
                del doc.lights[luid]
    return {
        "removed_environment": env_name,
        "preserved_shared_lights": preserved_shared,
        "removed_exclusive_lights": orphaned_removed,
    }
