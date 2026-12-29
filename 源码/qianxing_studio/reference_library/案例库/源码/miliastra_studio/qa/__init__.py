"""Quality assurance layer: real-triangle clearance, camera corridor, trigger/sweep zones, scene audit, and 4 reimport guards."""
from .clearance import (
    TriMesh,
    audit_camera_corridor,
    audit_interactive_trigger_and_sweep,
    audit_route_clearance,
    box_tri_mesh,
    ray_triangles_hit,
)
from .scene_audit import (
    ANTI_FALSE_POSITIVE_WHITELIST,
    audit_scene_geometry,
    check_static_export_mount_loss,
    check_visibility_rays,
)
from .reimport_guard import (
    audit_package_all_variants_links,
    compute_asset_dependency_fingerprint,
    reimport_match_same_name_parts,
    reimport_preserve_material_rename,
)

__all__ = [
    "TriMesh",
    "audit_camera_corridor",
    "audit_interactive_trigger_and_sweep",
    "audit_route_clearance",
    "box_tri_mesh",
    "ray_triangles_hit",
    "ANTI_FALSE_POSITIVE_WHITELIST",
    "audit_scene_geometry",
    "check_static_export_mount_loss",
    "check_visibility_rays",
    "audit_package_all_variants_links",
    "compute_asset_dependency_fingerprint",
    "reimport_match_same_name_parts",
    "reimport_preserve_material_rename",
]
