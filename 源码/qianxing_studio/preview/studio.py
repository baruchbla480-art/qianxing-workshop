# Blender助手 3f4fc0a26825 · MIT · render_evidence.py。只在副本建立摄影棚，不清理原灯。
from __future__ import annotations
from pathlib import Path
import math
import bpy
from mathutils import Vector
import numpy as np
from .evidence_settings import studio_settings

def renderable_objects():
    """Find directly linked render-visible objects, including collection instancers."""
    seen = set()

    def visit(layer):
        if layer.exclude or layer.collection.hide_render:
            return
        for obj in layer.collection.objects:
            if not obj.hide_render and obj.name not in seen:
                seen.add(obj.name)
                yield obj
        for child in layer.children:
            yield from visit(child)

    yield from visit(bpy.context.view_layer.layer_collection)


def renderable_mesh_instances():
    """Include evaluated meshes under visible instancers even if their source layer is excluded."""
    visible = {obj.name for obj in renderable_objects()}
    graph = bpy.context.evaluated_depsgraph_get()
    for instance in graph.object_instances:
        obj = instance.object
        owner = instance.parent if instance.is_instance else obj
        if (obj.type == "MESH" and not obj.hide_render and instance.show_self
                and owner is not None and owner.original.name in visible):
            yield obj, instance.matrix_world.copy()


def renderable_mesh_objects():
    """Yield unique original mesh sources for material and focus checks."""
    seen = set()
    for obj, _ in renderable_mesh_instances():
        if obj.name not in seen:
            seen.add(obj.name)
            yield obj.original


def scene_bounds(names: set[str] | None = None) -> tuple[Vector, Vector]:
    points: list[Vector] = []
    for obj, matrix in renderable_mesh_instances():
        if names and obj.name not in names:
            continue
        points.extend(matrix @ Vector(corner) for corner in obj.bound_box)
    if not points:
        raise RuntimeError("No renderable mesh bounds found")
    mins = Vector(tuple(min(point[axis] for point in points) for axis in range(3)))
    maxs = Vector(tuple(max(point[axis] for point in points) for axis in range(3)))
    return mins, maxs


def look_at(obj: bpy.types.Object, target: Vector) -> None:
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()


def create_camera() -> bpy.types.Object:
    camera_data = bpy.data.cameras.new("BAS_EvidenceCamera")
    camera = bpy.data.objects.new("BAS_EvidenceCamera", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    bpy.context.scene.camera = camera
    return camera


def add_area_light(
    name: str,
    location: Vector,
    target: Vector,
    energy: float,
    size: float,
) -> bpy.types.Object:
    data = bpy.data.lights.new(name=name, type="AREA")
    data.energy = energy
    data.shape = "DISK"
    data.size = size
    obj = bpy.data.objects.new(name, data)
    bpy.context.scene.collection.objects.link(obj)
    obj.location = location
    look_at(obj, target)
    return obj


def diagnostic_material(name: str, color: tuple[float, float, float, float]) -> bpy.types.Material:
    material = bpy.data.materials.new(name)
    material.diffuse_color = color
    material.use_nodes = True
    shader = material.node_tree.nodes.get("Principled BSDF")
    shader.inputs["Base Color"].default_value = color
    shader.inputs["Roughness"].default_value = 0.68
    shader.inputs["Metallic"].default_value = 0.0
    return material


def subject_luminance() -> float | None:
    """Area-weighted constant base-color hint; final images still need review.

    Texture-driven colors cannot be inferred reliably from shader defaults.
    Skip them so auto does not pretend to evaluate an arbitrary shader graph.
    """
    total = weight = 0.0
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in renderable_mesh_objects():
        evaluated = obj.evaluated_get(depsgraph)
        mesh = evaluated.to_mesh()
        try:
            transform = evaluated.matrix_world.to_3x3()
            determinant = abs(transform.determinant())
            normal_transform = transform.inverted_safe().transposed()
            for polygon in mesh.polygons:
                index = polygon.material_index
                mat = evaluated.material_slots[index].material if index < len(evaluated.material_slots) else None
                if mat is None:
                    continue
                color = mat.diffuse_color
                if mat.use_nodes:
                    shader = next((node for node in mat.node_tree.nodes if node.type == 'BSDF_PRINCIPLED'), None)
                    if shader is None or shader.inputs['Base Color'].is_linked:
                        continue
                    color = shader.inputs['Base Color'].default_value
                # Transform the polygon area vector, including nonuniform scale.
                area = polygon.area * determinant * (normal_transform @ polygon.normal).length
                total += area * (0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2])
                weight += area
        finally:
            evaluated.to_mesh_clear()
    return total / weight if weight else None


def create_contact_sheet(paths: list[Path], output_path: Path, resolution: int,*,height=None) -> None:
    columns = 2 if len(paths) in (2,4) else 3
    rows = math.ceil(len(paths) / columns)
    height=height or resolution
    sheet = np.zeros((rows * height, columns * resolution, 4), dtype=np.float32)
    for index, path in enumerate(paths):
        image = bpy.data.images.load(str(path), check_existing=False)
        try:
            pixels = np.empty(len(image.pixels), dtype=np.float32)
            image.pixels.foreach_get(pixels)
            pixels = pixels.reshape((height, resolution, 4))
            row = rows - 1 - index // columns
            column = index % columns
            sheet[
                row * height : (row + 1) * height,
                column * resolution : (column + 1) * resolution,
                :,
            ] = pixels
        finally:
            bpy.data.images.remove(image)

    output = bpy.data.images.new(
        "BAS_ContactSheet",
        width=columns * resolution,
        height=rows * height,
        alpha=True,
    )
    output.pixels.foreach_set(sheet.ravel())
    output.filepath_raw = str(output_path)
    output.file_format = "PNG"
    output.save()
    bpy.data.images.remove(output)
