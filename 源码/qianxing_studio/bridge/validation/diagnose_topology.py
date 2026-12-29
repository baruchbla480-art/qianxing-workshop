# Bars · Blender Agent Studio 3f4fc0a26825 · MIT。工坊扩展按求值边的使用次数、绕向和实际材质槽分别定位问题与提示。
"""Localize definite evaluated-mesh degeneracies without changing the asset.

Run through Blender:
blender --background --factory-startup --python diagnose_topology.py -- \
  --input asset.glb --output topology.json [--object ExactName] [--limit 20]
"""

from __future__ import annotations

import argparse
from array import array
import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy

from .inspect_asset import load_asset, script_args


DEGENERATE_FACE_AREA = 1e-12
ZERO_LENGTH_EDGE = 1e-9
MAX_SCENE_OBJECTS = 2_048
MAX_EVALUATED_GEOMETRY = 2_000_000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--object", dest="object_name")
    parser.add_argument("--limit", type=int, default=20)
    args = parser.parse_args(script_args())
    if not 1 <= args.limit <= 100:
        parser.error("--limit must be from 1 through 100")
    return args


def finite(values: Any) -> bool:
    return all(math.isfinite(float(value)) for value in values)


def rounded(values: Any, places: int = 9) -> list[float]:
    return [round(float(value), places) for value in values]


def finding(
    object_name: str,
    element_index: int,
    kind: str,
    world_center: Any,
    measurement: str,
    value: float,
) -> dict[str, Any]:
    return {
        "objectName": object_name,
        "evaluatedElementIndex": int(element_index),
        "kind": kind,
        "worldCenter": rounded(world_center),
        measurement: float(value),
    }


DEFECTS = ("degenerate_faces", "zero_length_edges", "multi_face_edges",
           "inconsistent_winding_edges", "missing_material_faces")
NOTES = ("wire_edges", "boundary_edges", "unassigned_material_faces")


def issue_counts() -> dict[str, int]:
    return dict.fromkeys((*DEFECTS, *NOTES, "non_manifold_edges"), 0)


def inspect_mesh(
    obj: bpy.types.Object,
    depsgraph: bpy.types.Depsgraph,
    findings: list[dict[str, Any]],
    limit: int,
    observations: list[dict[str, Any]] | None = None,
) -> dict[str, int]:
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        if len(mesh.vertices) > MAX_EVALUATED_GEOMETRY or len(mesh.edges) > MAX_EVALUATED_GEOMETRY or len(mesh.polygons) > MAX_EVALUATED_GEOMETRY:
            raise ValueError("Topology diagnostic geometry limit exceeded; isolate an assembly first")
        world_vertices = [evaluated.matrix_world @ vertex.co for vertex in mesh.vertices]
        if any(not finite(vertex) for vertex in world_vertices):
            raise ValueError(f"Non-finite world vertex: {obj.name_full}")

        mesh.calc_loop_triangles()
        polygon_areas = [0.0] * len(mesh.polygons)
        for triangle in mesh.loop_triangles:
            first, second, third = (world_vertices[index] for index in triangle.vertices)
            polygon_areas[triangle.polygon_index] += (second - first).cross(third - first).length / 2.0

        counts = dict(issue_counts(), vertices=len(mesh.vertices), edges=len(mesh.edges), polygons=len(mesh.polygons))
        notes = [] if observations is None else observations
        # Blender 的对象槽可以覆盖网格材质。修改器求值也可能新增材质槽。
        slots = list(mesh.materials)
        for i, slot in enumerate(evaluated.material_slots):
            if i >= len(slots):
                slots.append(slot.material)
            elif slot.link == 'OBJECT':
                slots[i] = slot.material
        # 使用循环里的求值边索引，避免 BMesh 再建网格时合并退化边。
        # 按边保存两个方向的使用数，不为每条边持有 Python 列表。
        uses = array("I", [0]) * len(mesh.edges)
        forward = array("I", [0]) * len(mesh.edges)
        part = obj.get("qx_id")
        if not isinstance(part, str):
            part = None

        def face_record(target, face, kind, area, **detail):
            if len(target) >= limit:
                return
            indices = list(face.vertices)
            center = (sum((world_vertices[i] for i in indices), start=world_vertices[indices[0]].copy() * 0.0)
                      / len(indices) if indices else evaluated.matrix_world.translation)
            row = finding(obj.name_full, face.index, kind, center, "area", area)
            row.update(part=part, vertexIndices=indices, **detail)
            target.append(row)

        for polygon in mesh.polygons:
            area = polygon_areas[polygon.index]
            if area <= DEGENERATE_FACE_AREA:
                counts["degenerate_faces"] += 1
                face_record(findings, polygon, "degenerate_face", area)
            material = polygon.material_index
            if not slots and material == 0:
                counts["unassigned_material_faces"] += 1
                face_record(notes, polygon, "unassigned_material_face", area, reason="no_slots", materialSlot=material)
            elif material >= len(slots) or slots[material] is None:
                counts["missing_material_faces"] += 1
                face_record(findings, polygon, "missing_material_face", area, materialSlot=material,
                            reason="slot_out_of_range" if material >= len(slots) else "empty_slot")
            for index in polygon.loop_indices:
                loop = mesh.loops[index]
                key = loop.edge_index
                uses[key] += 1
                forward[key] += int(mesh.edges[key].vertices[0] == loop.vertex_index)

        links = {}
        for edge in mesh.edges:
            first, second = (world_vertices[index] for index in edge.vertices)
            length = (second - first).length
            categories = []
            if length <= ZERO_LENGTH_EDGE:
                categories.append(("zero_length_edge", "zero_length_edges", findings))
            usage = uses[edge.index]
            if usage != 2:
                # 与 Blender 的 is_manifold 和 inspect_asset.py 共用统计口径。
                counts["non_manifold_edges"] += 1
                if usage == 0:
                    categories.append(("wire_edge", "wire_edges", notes))
                elif usage == 1:
                    categories.append(("boundary_edge", "boundary_edges", notes))
                else:
                    categories.append(("non_manifold_edge", "multi_face_edges", findings))
            elif forward[edge.index] != 1:
                categories.append(("inconsistent_winding_edge", "inconsistent_winding_edges", findings))
            for kind, category, target in categories:
                counts[category] += 1
                if len(target) >= limit:
                    continue
                row = finding(obj.name_full, edge.index, kind, (first + second) / 2.0, "length", length)
                adjacent = links.setdefault(edge.index, [])
                row.update(part=part, vertexIndices=sorted(edge.vertices), linkedFaces=usage, faceIndices=adjacent,
                           endpoints=[rounded(first), rounded(second)])
                target.append(row)
        if links:
            for polygon in mesh.polygons:
                for index in polygon.loop_indices:
                    key = mesh.loops[index].edge_index
                    if key in links:
                        links[key].append(polygon.index)
        return counts
    finally:
        evaluated.to_mesh_clear()


def main() -> None:
    args = parse_args()
    source = Path(args.input).resolve()
    output = Path(args.output).resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    if source == output or output.exists():
        raise ValueError("Topology diagnostic output must be a new file distinct from the asset")

    load_asset(source)
    scene_objects = sorted(bpy.context.scene.objects, key=lambda obj: obj.name_full)
    if len(scene_objects) > MAX_SCENE_OBJECTS:
        raise ValueError("Topology diagnostic supports at most 2048 scene objects; isolate an assembly first")
    if args.object_name is not None:
        selected = [obj for obj in scene_objects if obj.name_full == args.object_name]
        if not selected:
            raise ValueError(f"Exact object not found: {args.object_name}")
    else:
        selected = scene_objects

    depsgraph = bpy.context.evaluated_depsgraph_get()
    findings: list[dict[str, Any]] = []
    observations: list[dict[str, Any]] = []
    counts = dict(issue_counts(), mesh_objects=0, evaluated_vertices=0, evaluated_edges=0, evaluated_polygons=0)
    for obj in selected:
        # Match inspect_asset.py: glTF importer editor helpers are not delivered geometry.
        if obj.type != "MESH" or any(collection.name == "glTF_not_exported" for collection in obj.users_collection):
            continue
        mesh_counts = inspect_mesh(obj, depsgraph, findings, args.limit, observations)
        counts["mesh_objects"] += 1
        counts["evaluated_vertices"] += mesh_counts["vertices"]
        counts["evaluated_edges"] += mesh_counts["edges"]
        counts["evaluated_polygons"] += mesh_counts["polygons"]
        for key in issue_counts():
            counts[key] += mesh_counts[key]
        if any(counts[key] > MAX_EVALUATED_GEOMETRY for key in ("evaluated_vertices", "evaluated_edges", "evaluated_polygons")):
            raise ValueError("Topology diagnostic geometry limit exceeded; isolate an assembly first")

    total_findings = sum(counts[key] for key in DEFECTS)
    total_observations = sum(counts[key] for key in NOTES)
    report = {
        "schema_version": "bas-topology-diagnostics/0.1",
        "input": str(source),
        "scope": {"objectName": args.object_name, "frame": int(bpy.context.scene.frame_current)},
        "counts": counts,
        "findings": findings,
        "observations": observations,
        "total_observations": total_observations,
        "observations_truncated": total_observations > len(observations),
        "total_findings": total_findings,
        "truncated": total_findings > len(findings),
        "thresholds": {"degenerate_face_area": DEGENERATE_FACE_AREA, "zero_length_edge": ZERO_LENGTH_EDGE},
        "limitations": [
            "Findings use evaluated mesh element indexes; they are not editable source-mesh indexes.",
            "non_manifold_edges 含开放边、线框边和三面以上共边。开放边和线框边单列在 observations，可能属于正常设计。",
            "没有材质槽的白模单列为 unassigned_material_face。缺材质指已分槽后面指向空槽或无效槽。检查不会补面或修改材质。",
            "findings 和 observations 分开按 limit 截取。计数覆盖全部选定网格，截断时可按 objectName 单独检查。",
            "Active scene and current frame use the evaluated viewport dependency graph, not render-only modifier settings.",
        ],
        "blender": {"version": bpy.app.version_string, "background": bool(bpy.app.background)},
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, allow_nan=False, indent=2, sort_keys=True)
    print(f"BAS_TOPOLOGY_DIAGNOSTICS={output}")


if __name__ == "__main__":
    main()


