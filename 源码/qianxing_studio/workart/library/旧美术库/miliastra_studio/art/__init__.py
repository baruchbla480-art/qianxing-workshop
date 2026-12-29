"""Art knowledge cross-query, reference camera & silhouette matching, Blender 5.3 lighting, and 5 deep-water art checks."""
from .knowledge import (
    MCP_REALWORLD_REMINDERS,
    NATIVE_SHAPE_COUNTEREXAMPLES,
    SIX_CATEGORY_KNOWLEDGE,
    evaluate_applicability,
    query_art_knowledge,
)
from .reference import (
    SingleImageReconstructorInterface,
    check_scan_mesh_residuals,
    compare_silhouette_iou,
    fit_reference_camera_pnp,
    import_fspy_bytes,
    reconstruct_single_image_draft,
)
from .lighting import (
    LIGHTING_PRESETS,
    apply_blender53_lighting_preset,
    build_blender53_stylized_material,
    remove_environment_safely,
)
from .deep_checks import (
    WHITEBOX_DETAILING_RULES,
    audit_whitebox_geometric_detail,
    build_mandatory_inspection_cameras,
    check_cross_source_mashup_cohesion,
    check_grayscale_hierarchy_and_overexposure,
    check_silhouette_and_negative_space,
)

__all__ = [
    "MCP_REALWORLD_REMINDERS",
    "NATIVE_SHAPE_COUNTEREXAMPLES",
    "SIX_CATEGORY_KNOWLEDGE",
    "evaluate_applicability",
    "query_art_knowledge",
    "SingleImageReconstructorInterface",
    "check_scan_mesh_residuals",
    "compare_silhouette_iou",
    "fit_reference_camera_pnp",
    "import_fspy_bytes",
    "reconstruct_single_image_draft",
    "LIGHTING_PRESETS",
    "apply_blender53_lighting_preset",
    "build_blender53_stylized_material",
    "remove_environment_safely",
    "WHITEBOX_DETAILING_RULES",
    "audit_whitebox_geometric_detail",
    "build_mandatory_inspection_cameras",
    "check_cross_source_mashup_cohesion",
    "check_grayscale_hierarchy_and_overexposure",
    "check_silhouette_and_negative_space",
]
