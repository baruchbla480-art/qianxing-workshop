"""临水小店的多点净空、视线、沿线布置和区域排布。坐标为米制世界 XYZ。"""
from .placement import footprint, line_fittings, plan_region, rail_spans, sample_line
from .clearance import MeshIndex, audit_route, blender_mesh, box_mesh, sightline

__all__ = ("footprint", "line_fittings", "plan_region", "rail_spans", "sample_line",
           "MeshIndex", "audit_route", "blender_mesh", "box_mesh", "sightline")
