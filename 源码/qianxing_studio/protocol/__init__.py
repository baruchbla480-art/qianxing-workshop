"""Miliastra 7.3.0 protocol layer: specs, coordinates, appearance, lossless wire, GIA codec, dual verifier."""
from .specs import (
    CAPABILITY_TRUTH_TABLE,
    HOST_PREFAB_ID,
    MAX_DECORATIONS_PER_HOST,
    MAX_SCALE_AXIS,
    PREFAB_ID_TO_PRIMITIVE,
    PRIMITIVE_SPECS,
    TARGET_GAME_VERSION,
    TRIANGLE_PATCH_PREFAB_ID,
    TRIANGLE_PATCH_REAL_LEGS,
    TRI_PRISM_PROFILES,
    get_primitive_spec, primitive_id, wireframe_recipe, TRIANGLE_PATCH_SPEC, EMPTY_HOST_SPEC, primitive_local_scale_from_size_blender,
    plan_scale50_splits,
    render_truth_table_markdown,
)
from .math3d import (
    blender_matrix_to_native_trs, blender_to_native_matrix, native_to_blender_matrix, primitive_placement_from_object, compose_native_matrix, shear_risk,
    blender_euler_to_matrix,
    blender_matrix_to_euler,
    blender_to_native_pos,
    blender_to_native_rot_deg,
    blender_to_native_scale,
    compose_native_trs,
    decompose_native_trs,
    decompose_to_parent_native,
    eval_blender_matrix_with_delta,
    gltf_to_native_pos,
    matrix_to_native_euler_deg,
    native_rotation_matrix,
    native_to_blender_pos,
    native_to_blender_rot_rad,
    native_to_blender_scale,
    native_to_gltf_pos,
    native_to_gltf_quat_xyzw,
    reparent_native_local,
    rotations_equivalent,
    world_to_host_local_native,
)
from .appearance import (
    appearance_from_node, replace_color,
    COLOR_MODES,
    FILL_MATERIALS,
    FINISH_MODES,
    AppearanceSpec,
    normalize_appearance,
    validate_object_alpha_mode,
)
from .gia_codec import (
    make_host_with_world_decorations, reserve_ids, convert_asset_mode, detect_asset_mode, import_gia_archive,
    GiaDocument,
    GiaEntity,
    GiaDecoration,
    export_gia_bytes,
    export_gia_file,
    import_gia_bytes,
    import_gia_file,
)
from .verifier import (
    decode_gia_independent_python,
    verify_gia_dual,
)

from .lighting import (
    make_light, make_environment, attach_light, curve_at, LIGHT_FIRST_ID, ENVIRONMENT_FIRST_ID,
)

from .direct_export import (
    filename, fresh_document, document_manifest, check_gia_document, export_documents,
)

from .prefabs import (
    build_document,
)

from .parents import (
    prepare_parent_groups, split_by_part, geometry_bounds, group_objects_for_decoration,
)

from .assembly import (
    assemble_modules, AssemblySettings,
)

from .editing import (
    move_decorations_to_model, move_decorations, preview_split_name, split_model, edit_host_transform, adopt_orphans, rename_model, rename_decorations, restore_decoration_names, ungroup,
)

__all__ = [
    "move_decorations_to_model", "move_decorations", "preview_split_name", "split_model", "edit_host_transform", "adopt_orphans", "rename_model", "rename_decorations", "restore_decoration_names", "ungroup",
    "assemble_modules", "AssemblySettings",
    "prepare_parent_groups", "split_by_part", "geometry_bounds", "group_objects_for_decoration",
    "build_document",
    "filename", "fresh_document", "document_manifest", "check_gia_document", "export_documents",
    "make_light", "make_environment", "attach_light", "curve_at", "LIGHT_FIRST_ID", "ENVIRONMENT_FIRST_ID",
    "make_host_with_world_decorations", "reserve_ids", "convert_asset_mode", "detect_asset_mode", "import_gia_archive",
    "appearance_from_node", "replace_color",
    "blender_matrix_to_native_trs", "blender_to_native_matrix", "native_to_blender_matrix", "primitive_placement_from_object", "compose_native_matrix", "shear_risk",
    "TARGET_GAME_VERSION",
    "HOST_PREFAB_ID",
    "TRIANGLE_PATCH_PREFAB_ID",
    "TRIANGLE_PATCH_REAL_LEGS",
    "MAX_DECORATIONS_PER_HOST",
    "MAX_SCALE_AXIS",
    "PRIMITIVE_SPECS",
    "PREFAB_ID_TO_PRIMITIVE",
    "TRI_PRISM_PROFILES",
    "CAPABILITY_TRUTH_TABLE",
    "get_primitive_spec", "primitive_id", "wireframe_recipe", "TRIANGLE_PATCH_SPEC", "EMPTY_HOST_SPEC", "primitive_local_scale_from_size_blender",
    "plan_scale50_splits",
    "render_truth_table_markdown",
    "blender_euler_to_matrix",
    "blender_matrix_to_euler",
    "blender_to_native_pos",
    "blender_to_native_rot_deg",
    "blender_to_native_scale",
    "compose_native_trs",
    "decompose_native_trs",
    "decompose_to_parent_native",
    "eval_blender_matrix_with_delta",
    "gltf_to_native_pos",
    "matrix_to_native_euler_deg",
    "native_rotation_matrix",
    "native_to_blender_pos",
    "native_to_blender_rot_rad",
    "native_to_blender_scale",
    "native_to_gltf_pos",
    "native_to_gltf_quat_xyzw",
    "reparent_native_local",
    "rotations_equivalent",
    "world_to_host_local_native",
    "COLOR_MODES",
    "FILL_MATERIALS",
    "FINISH_MODES",
    "AppearanceSpec",
    "normalize_appearance",
    "validate_object_alpha_mode",
    "GiaDocument",
    "GiaEntity",
    "GiaDecoration",
    "export_gia_bytes",
    "export_gia_file",
    "import_gia_bytes",
    "import_gia_file",
    "decode_gia_independent_python",
    "verify_gia_dual",
]
