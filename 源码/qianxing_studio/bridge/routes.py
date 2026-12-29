"""同一份操作表用于展示、参数检查和本地分发。仅声明固定业务动作。"""
if __package__:from . import contracts
else:import contracts
CONTRACTS={}
GROUPS={
'scene':('读当前作品、选择或定位', 'editor_status scene_get scene_query scene_manage describe snapshot status sync info query_parts query_nodes select workshop_actions dependencies'),
'model':('基础体、自由网格和选面','blender_inspect_motion blender_inspect_attachments scene_plan primitives create add_object mesh mesh_read vertex_edit texture_register shape arrange face_candidates split_faces join_parts frame calibration atrium_plan architect_plan building_tools tumble'),
'edit':('改件、批次、预演与撤销提案','edit copy hide lock delete batch preview revise adopt discard rebase proposals scene_patch scene_transform scene_replace settings workshop_button'),
'assembly':('组装和排列','group combine ungroup split_group set_root root_cursor group_static reparent attach detach order_children rename_parts copy_appearance group_copy group_array group_mirror output_transform mesh_copy transform_nodes group_selection select_root select_group group_info groups output_preview root_preview anchor_mate'),
'linked':('联动、手调例外和接口','linked_copy linked_exception unlink_parts linked_split copy_parameters variant_copy link_report remember_parts regenerate connect_sockets disconnect_socket inspect_sockets'),
'recipe':('参数配方和组合','wall_kit capture_kit capture_assembly place_assembly adjust_assembly list_assemblies own_component make_recipe define_recipe adjust_recipe pose_recipe inspect_recipe list_recipes check_recipe recipe_limit recipe_schema preset_recipe place_on_surface mount_recipe write_recipe'),
'library':('按图文找素材、摆放、替换和收藏','catalog_search catalog_inspect asset_recipes asset_sheet asset_measure asset_place asset_layout favorite collection_list native place_object download_request download_status'),
'art':('美术知识、作品备忘、同角度拍图','kit_sheet texture_info texture_adjust art_query painting notes look align_reference preview_image render_views blender_fit_reference_camera blender_compare_reference blender_render_evidence blender_render_scene render_async'),
'camera':('视角、点选和圈选','viewport_get viewport_restore viewport_set viewport_capture viewport_pick viewport_navigate selection_set pick_capture pick_surface pick_box pick_select pick_visibility pick_scope pick_candidates pick_number'),
'mark':('标注与量尺','pick_dimension pick_annotate pick_notes pick_edit pick_remove pick_restore measure fit_space'),
'light':('灯和环境','light environment light_links light_report day_cycle'),
'check':('间隙、通路、支撑与几何检查','tile_profile kit_seams opening blender_describe_scene blender_quality_report blender_compare_scenes blender_inspect_asset blender_diagnose_topology check_collisions collision_report route sightline bearings support collision_policy collision_view distance_policy scene_validate route_point'),
'output':('拼装、定位、导出及独立回读','export_kit sprite piece_select reduce_plan editable_assembly part_precision estimate convert original source_select preflight export verify export_prefabs scene_export'),
'files':('导入与保留式回编','split_asset animation scene_style scene_glb terrain_brush terrain_plan import_gia gia_diff gia_mode gia_repack_source model_preview model_commit model_cancel migrate_preview migrate_project legacy_parameters legacy_camera inspect_project save recovery_copy check_sources'),
'history':('历史快照和恢复','undo redo history_select checkpoint save_snapshot restore_part restore_attribute restore_property restore_checkpoint restore_revision scene_rollback list_recoveries recovery_status list_checkpoints list_revisions scene_history inspect_revision'),
'variants':('可选设计指导与备选方案','level_design_guide generate_variants place_variant variant_resources list_variants store_variant make_fence'),
'task':('任务进度和取消','compute_async job_status job_cancel job_pause job_list blender_version blender_check_setup')}
ROUTES={'qx_'+k:v.split() for k,(_,v) in GROUPS.items()}
def public_tools(legacy):
    previous={x['name'] for x in legacy}
    missing=previous-set().union(*ROUTES.values())-{'workshop'}
    if missing:raise RuntimeError('未分配旧操作 '+str(missing))
    CONTRACTS.update(contracts.build(legacy,ROUTES))
    return [dict(name=name,description=GROUPS[name[3:]][0]+'。action 选动作，params 放该动作的数据。先读 snapshot。改稿须带 project、revision 和 op_id。用 qx_scene 的 describe，params.action 填操作名，查参数、返回值和错误。',
                 inputSchema=dict(type='object',additionalProperties=False,required=['action'],properties=dict(
                     action=dict(type='string',enum=actions),params=dict(type='object')))) for name,actions in ROUTES.items()]

def unpack(name,args):
    if name not in ROUTES or args.get('action') not in ROUTES[name]:raise ValueError('请从该工具列出的动作中选择')
    params=args.get('params',{})
    if not isinstance(params,dict) or 'cmd' in params:raise ValueError('只接受一组动作参数')
    return args['action'],dict(params)

