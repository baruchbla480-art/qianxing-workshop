"""工具发现与写入语义。客户端和 Blender 使用相同的参数表。无 bpy 依赖。"""
from copy import deepcopy
READ=set("""day_cycle blender_inspect_motion blender_inspect_attachments reduce_plan scene_plan terrain_plan terrain_brush texture_info describe editor_status scene_get scene_query snapshot status sync info query_parts query_nodes workshop_actions dependencies primitives mesh_read face_candidates proposals group_info groups output_preview root_preview link_report inspect_sockets list_assemblies inspect_recipe list_recipes check_recipe recipe_limit recipe_schema catalog_search catalog_inspect catalog_details asset_recipes asset_sheet asset_measure collection_list download_status art_query look align_reference preview_image render_views viewport_get viewport_capture pick_capture pick_scope pick_candidates pick_notes measure fit_space light_report opening check_collisions collision_report route sightline bearings scene_validate estimate convert original preflight verify gia_diff migrate_preview inspect_project check_sources list_recoveries recovery_status list_checkpoints list_revisions scene_history inspect_revision level_design_guide variant_resources list_variants job_status job_list blender_version blender_check_setup""".split())
JOBS=set("""blender_describe_scene blender_quality_report blender_compare_scenes blender_fit_reference_camera blender_diagnose_topology blender_compare_reference blender_inspect_asset blender_render_evidence blender_render_scene render_async compute_async""".split())
TRIAL=set("""texture_adjust painting support collision_policy distance_policy generate_variants store_variant place_variant make_fence frame calibration mesh shape vertex_edit asset_place asset_layout split_faces join_parts texture_register arrange favorite create native light environment edit lock hide copy delete batch settings scene_patch scene_replace add_object place_object scene_transform part_precision notes linked_copy linked_exception unlink_parts linked_split copy_parameters variant_copy remember_parts regenerate connect_sockets disconnect_socket capture_assembly place_assembly adjust_assembly own_component make_recipe define_recipe adjust_recipe pose_recipe place_on_surface mount_recipe group combine ungroup split_group set_root root_cursor group_static reparent attach detach order_children rename_parts copy_appearance group_copy group_array group_mirror output_transform mesh_copy transform_nodes""".split())
READ.update(('tumble','anchor_mate','building_tools','architect_plan','atrium_plan','wall_kit','tile_profile','kit_seams','kit_sheet'))
TRIAL.add('capture_kit')
def writing(cmd,r):
    if cmd=='architect_plan':return bool(r.get('blend'))
    if cmd=='split_asset':return r.get('preview_only',True) is False and r.get('options',{}).get('mode','list')!='list'
    if cmd=='animation':return True
    if cmd in ('scene_manage','workshop_button','notes','gia_mode','viewport_pick','pick_surface','pick_number','pick_box','pick_scope'):
        return {'scene_manage':r.get('action','list')!='list','workshop_button':r.get('dryRun',True) is False,
              'notes':'changes' in r,'gia_mode':bool(r.get('target'))}.get(cmd,r.get('select',cmd in ('pick_number','pick_box')))
    return cmd not in READ|JOBS

T={'type':'string'}
N={'type':'number'}
I={'type':'integer'}
B={'type':'boolean'}
O={'type':'object'}
A={'type':'array'}
ID={'type':['integer','string']}
V=dict(type='array',items=N,minItems=3,maxItems=3,description='XYZ 三元组，米制，Z 朝上。角度用度')
IDS=dict(type='array',items=T,minItems=1)
QUALITY=dict(type='string',enum=['high','balanced','light'])
META=dict(project=dict(type='string',description='snapshot.project 或 scene_get.sceneId，不能用作品名'),
          revision=dict(type='integer',minimum=0,description='刚读到的当前版号'),
          op_id=dict(type='string',minLength=1,maxLength=256,description='本请求唯一编号。undo、redo 这里填被撤回的操作号，另用 request_id 区分请求'),
          request_id=T)
DRY=dict(preview_only=dict(type='boolean',description='true 仅生成候选，正式稿不改。试改用 look 的 source=proposal 和提案号查看'),
         selected_only=B,scope=dict(type='object',properties=dict(ids=IDS,faces=O),required=['ids'],description='限定对象和每个对象的面号，不得越界'))
POSE=dict(id=T,name=T,position=V,rotation=V,scale=V,group=T,parent={'type':['string','null']},collision=B,climbable=B)
INDEX=dict(type='integer',minimum=0)
FACES=dict(type='array',items=INDEX,uniqueItems=True,minItems=1,description='整件中的原面号，从 0 起。局部读取后使用 face_ids 反查')
RGB=dict(type='string',pattern='^#[0-9a-fA-F]{6}$')
RATIO=dict(type='number',minimum=0,maximum=1)
PAIR=dict(type='array',minItems=2,maxItems=2,items=N)
BOX=dict(type='array',minItems=2,maxItems=2,items=V,description='世界坐标的最小、最大点')
UVS=dict(type='array',items=dict(type='array',minItems=3,maxItems=512,items=dict(type='array',minItems=2,maxItems=2,
    items=dict(type='number',minimum=-128,maximum=128))),description='按面、面内顶点顺序排列 [u,v]')
SLOT=dict(oneOf=[RGB,dict(type='object',properties=dict(slot=INDEX),required=['slot'],additionalProperties=False,
    description='更新时保留原物体的这个材质槽及完整节点'),
    dict(type='object',additionalProperties=False,properties=dict(name=T,color=RGB,metallic=RATIO,roughness=RATIO,
        texture=dict(type='string',description='texture_register 登记名'),uv_layer=T,
        extension=dict(type='string',enum=['REPEAT','MIRROR','CLIP','EXTEND'])))])
COORD=dict(type='array',items=dict(type='number',minimum=-10000,maximum=10000),minItems=3,maxItems=3,description='局部米制 XYZ')
MESH=dict(type='object',description='最多 7 MiB。逐面 colors 和 materials 加 indices 二选一。更新相同拓扑时不传外观即可原样保留。',
    required=['vertices','faces'],additionalProperties=False,properties=dict(
    vertices=dict(type='array',items=COORD,minItems=3,maxItems=50000),faces=dict(type='array',minItems=1,maxItems=50000,
    items=dict(type='array',items=INDEX,minItems=3,maxItems=512,uniqueItems=True)),colors=dict(type='array',items=RGB),
    materials=dict(type='array',minItems=1,maxItems=256,items=SLOT),
    indices=dict(type='array',items=dict(type='integer',minimum=0,maximum=255),description='每面一个零起材质号'),
    uv_layers=dict(type='object',maxProperties=8,additionalProperties=UVS),active_uv=T,uv=UVS,texture=T))
FORM=dict(type='object',description='arch 净宽高、拱高 rise、边厚 rim。gear 齿数、模数、孔径 bore。brace 指定两端。stairs 逐级高度和进深。panel 用二维 points。tube 用三维 path。sweep 用二维 profile 和三维 path。loft 用每环等点数的三维 sections。lathe 用半径和高度对 profile。',
    properties=dict(width=N,height=N,rise=N,rim=N,depth=N,segments=dict(type='integer',minimum=2,maximum=256),
    style=dict(type='string',enum=['sphere','sine']),teeth=dict(type='integer',minimum=17,maximum=32),module=N,bore=N,
    pressure=dict(type='number',minimum=18,maximum=23),quality=dict(type='string',enum=['standard','fine']),
    start=V,end=V,count=dict(type='integer',minimum=1,maximum=128),run=N,points=dict(type='array',items=PAIR,minItems=3),
    path=dict(type='array',items=V,minItems=2),profile=dict(type='array',items=PAIR,minItems=2),
    sections=dict(type='array',items=dict(type='array',items=V,minItems=3),minItems=2),angle=N,radius=N,cap=B,color=RGB))
RECT=dict(type='array',items=N,minItems=4,maxItems=4,description='矩形的最小 X、最小 Z、最大 X、最大 Z')
SUBDIV=dict(type='integer',minimum=1,maximum=128)
FORM['description']+=' round_panel 用 width、height、radius、depth、bevel 和 bevel_steps 形成圆角。ring 用 radius、radius_y、wire、axis、sides 定管环。surface_grid 给等点数三维 rows，wrap 首尾接合，thickness 加厚。'
FORM['description']+=' facade 按 width、height、depth 和 openings 开门窗，可用 reflow 保留锁定开口并重排。flight 以 total_height、width 校验进深和净空。truss 需 span、depth、bays。roof 需 roof_type、width、depth、base_z。joint 配榫孔。shell 给二维 points 和 thickness。cut_panel 用 outer_rect 减 cutout_rects。floorplan 需黑白图 image 和已知外宽 known_width_m。gear 加 mate_teeth 算轴距，返回 construction 中的结果、洞口、警告及构件面段。'
FORM['properties'].update(
    rows=dict(type='array',items=dict(type='array',items=V,minItems=2),minItems=2),wrap=B,bevel=N,
    bevel_steps=dict(type='integer',minimum=1,maximum=32),radius_y=N,wire=N,axis=V,sides=dict(type='integer',minimum=3,maximum=256),
    mate_teeth=dict(type='integer',minimum=1,maximum=100000),internal_ring=B,helical_deg=N,profile_shift1=N,profile_shift2=N,backlash=N,
    openings=dict(type='array',maxItems=64,items=dict(type='object',required=['id','kind','offset','width','height'],
        properties=dict(id=T,kind=dict(type='string',enum=['door','window','circle']),segments=dict(I,minimum=8,maximum=256),recess=N,offset=N,width=N,height=N,sill_height=N,
            locked=B,mullions_x=SUBDIV,mullions_z=SUBDIV))),
    pattern=dict(T,pattern='^[dwo]{1,64}$',description='门窗从左向右，d 门 w 方窗 o 圆窗，不能同时给 openings 或 reflow'),
    layout=dict(type='object',additionalProperties=False,properties=dict(gap=N,margin=N,sill=N,head=N,recess=N,segments=I)),
    reflow=dict(type='object',properties=dict(bay_width=N,corner_width=N,window_width=N,window_height=N,sill_height=N,mullions_x=SUBDIV,mullions_z=SUBDIV)),
    agent_radius=N,agent_height=N,add_frames=B,frame_width=N,frame_depth_extra=N,total_height=N,available_depth=N,
    max_riser=N,min_tread=N,headroom_z=N,min_headroom=N,handrails=B,span=N,bays=dict(type='integer',minimum=1,maximum=256),
    chord_thickness=N,roof_type=dict(type='string',enum=['flat','gable','hip','hip_cut']),base_z=N,roof_height=N,eave_outset=N,
    slab_thickness=N,parapet_height=N,double_layer_eaves=B,beam_width=N,beam_height=N,tenon_length=N,clearance=N,
    thickness=N,z0=N,outer_rect=RECT,cutout_rects=dict(type='array',items=RECT,maxItems=128),
    image=T,known_width_m=N,wall_ink_threshold=I,thin_ink_threshold=I)
if __package__:from .advanced_contract import extend as _advanced_form
else:from advanced_contract import extend as _advanced_form
_advanced_form(FORM)
FORM['description']+=' rooms 按房间面积权重 weights 和 corridor 走廊净宽分房。vehicle 选 model 车型和 piece 分件，roof_height 为顶盖高出腰线的米数。'
FORM['properties'].update(survey=dict(T,description='多视图重建用的工作区测量清单 JSON 路径'),weights=dict(A,items=N,minItems=2,maxItems=48),corridor=N,door_width=N,door_height=N,
    min_room=N,glass_depth=N,model=dict(T,enum=['basic','classic','van']))
FORM['properties']['piece']['enum'].extend(['roof','windscreen','rear','cabin','body'])
ARRANGE=dict(type='object',description='直排用 count、step，格阵用 nx、ny、dx、dy，弧段和球面用半径及数量，沿路用 points 加 count 或 spacing。弧段、球面旋转轴和镜像面法线 axis 可用 X/Y/Z 或非零三维向量，origin 指定原点。就实物朝向和尺寸检查避让。',
    properties=dict(origin=V,point=V,center=V,axis=dict(oneOf=[V,dict(type='string',enum=['X','Y','Z'])]),
    count=dict(type='integer',minimum=1,maximum=2048),nx=I,ny=I,nz=I,step=V,dx=N,dy=N,dz=N,centered=B,start_deg=N,end_deg=N,
    endpoint=B,radius=N,align_radial=B,points=dict(type='array',items=V,minItems=2),spacing=N,up_hint=V,
    skip=dict(type='array',items=INDEX),overrides=dict(type='object',additionalProperties=dict(type='object',properties=dict(location=V,rotation=V,scale=V))),
    gaps=dict(type='array',items=PAIR,description='沿路弧长米数区间'),avoid=dict(type='array',items=BOX),
    avoid_scene=B,avoid_ids=IDS,avoid_each=B,clearance=dict(type='number',minimum=0)))
OUTPUT=dict(mode=dict(type='string',enum=['static_entities','grouped_hosts','prefab','dynamic_auto_assemble','preserve']),
    antiZFight=dict(B,description='只在拼装和输出副本缓解共面闪烁。默认仅检测，详见 antiZFight 报告'),
    pack_blocks=dict(B,description='只对同部位同外观并紧贴的白模板归并，保留所有来源。默认关闭'),
    bottom_auto=dict(B,description='仅超出999件的承载组按2、4、8、16倍逐档简化严格朝下的贴图，达标即停。需要确认有损外观，默认关闭'),
    pack_keep=dict(IDS,description='强制保留的原部位角色或编号'),
    voxel=dict(type='object',required=['parts'],additionalProperties=False,description='仅转换所列自由网格，体素近似需预览后确认。size 米和 resolution 最长边格数二选一。',
        properties=dict(parts=dict(IDS,uniqueItems=True),surface=dict(T,enum=['boxes','mc'],default='boxes'),
            size=dict(N,minimum=.0001,maximum=50),resolution=dict(I,minimum=2,default=48),
            color_tolerance=dict(N,minimum=0,maximum=442,default=0),safe_merge_color_tolerance=dict(N,minimum=0,maximum=442,description='仅合盒。传 0 只合完全同色，不传则不二次合并'),max_box_edge=dict(N,minimum=.0001,maximum=50,default=50),
            preserve_openings=dict(B,default=False,description='三轴抽查发现堵孔时本件改用源表面'),cull_interior=dict(B,default=True),iso_offset=dict(N,minimum=-.9,maximum=.9,default=0),smooth=dict(I,minimum=0,maximum=4,default=1))),
    surface_options=dict(type='object',additionalProperties=False,description='缺省保持原拼法。smart 智能色界，pixel 共面分层。需 Node。',
        properties=dict(mode=dict(T,enum=['classic','smart','pixel']),
            direct=dict(T,enum=['triangles','both','squares'],description='对 parts 指定自由网格按原程序直接拼装，仅方片会多铺余三角'),parts=dict(IDS,uniqueItems=True),tolerance=dict(I,minimum=0,maximum=441),
            depth=dict(I,minimum=0,maximum=8),overdraw=B,max_texels=dict(I,minimum=1,maximum=16777216))),
    alpha_cutoff=dict(RATIO,description='默认 0 只镂空纯透明，调高阈值需核对半透明损失'),
    selected=B,groups=IDS,group_by=T,group_scope=T,quality=QUALITY,part_quality=dict(type='object',additionalProperties=QUALITY),
    root_kind=T,root_uid=T,roots=O,pivot=V,host_scale=dict(type='number',exclusiveMinimum=0,maximum=50),host_scales=O,
    max_per_parent=dict(type='integer',minimum=1,maximum=999),output_transform=O,refresh=IDS,openings=O,seam_margin=N,
    show=B,accept_loss=B,loss_token=T,budget=I,path=T,write_manifest=B,directory=T)
EXTRA={
'describe':dict(action=T),'mesh':dict(**POSE,mesh=MESH,update=B,source=T,unit=dict(type='string',enum=['m'])),
'mesh_read':dict(id=T,faces=dict(FACES,maxItems=50000),evaluated=dict(type='boolean',description='读取含修改器的结果时为真。改点前应读原控制网格')),'texture_register':dict(key=T,path=T),
'vertex_edit':dict(id=T,points=dict(type='array',minItems=1,maxItems=50000,items=dict(type='object',additionalProperties=False,properties=dict(index=INDEX,co=COORD),required=['index','co']))),
'shape':dict(**POSE,kind=dict(type='string',enum=['arch','gear','brace','stairs','panel','sweep','tube','loft','lathe','facade','flight','truss','roof','joint','shell','cut_panel','floorplan','ring','round_panel','surface_grid','rooms','vehicle','survey']),options=FORM,update=B),'create':dict(**POSE,kind=T,size=V,color=T),
'edit':dict(**POSE,color=T,size=V,translate=V,appearance=O,params=O,replacement=ID,locks=O,export_enabled=B),
'batch':dict(operations=dict(type='array',description='逐项包含 cmd。ref 定义的标识可在后项用 $标识 引用'),calls=A,onRefusal=dict(type='string',enum=['stop','skip'])),
'lock':dict(id=T,locks=O),'hide':dict(id=T,hidden=B),'copy':dict(**POSE,new_id=T),'native':dict(**POSE,assetId=ID),
'split_faces':dict(id=T,faces=FACES),'join_parts':dict(ids=dict(IDS,minItems=2,uniqueItems=True)),
'face_candidates':dict(id=T,options=dict(type='object',properties=dict(bounds=BOX,normal=V,angle=dict(type='number',minimum=0,maximum=180),
    material=INDEX,color=RGB,selected=FACES,selection=B,by_material=B,by_color=B,seed=INDEX))),
'arrange':dict(id=T,kind=dict(type='string',enum=['line','grid','arc','sphere','path','mirror']),options=ARRANGE),
'art_query':dict(question=T,limit=I,document=T,start=I,lines=I,offset=I,image_offset=I,context=O),
'look':dict(mode=dict(type='string',enum=['gray','base','atmosphere']),view=T,ids=IDS,source=dict(type='string',enum=['scene','visible','export','proposal','gia']),
            proposal=T,camera=dict(type='object',description='传上次 cameras 内的完整机位，或 location、target 和 lens'),width=dict(type='integer',minimum=256,maximum=4096),
            height=I,reference=T,paired=dict(B,description='试改未传 before 时自动拍原稿同机位对比。拼装、GIA 时对照对应的导出范围。'),path=T,samples=I,hour=N,before=T,focus=T,eye_height=N,ground_z=N,sky=ID,context=O),
'align_reference':dict(options=O),'notes':dict(changes=O),
'asset_sheet':dict(query=dict(T,description='名称、描述或编号，留空浏览'),image=dict(T,description='工作区内 PNG、JPEG 或 WebP 参考图。初筛后请看编号拼图'),
    options=dict(type='object',additionalProperties=False,properties=dict(category=T,style=T,ready=dict(B,description='只看可直出的件'),min_size=dict(N,minimum=0,description='最长边下限，米'),max_size=dict(N,minimum=0,description='最长边上限，米'),color=dict(T,pattern='#[0-9a-fA-F]{6}',description='按缩略图主色排序，#RRGGBB'),
    limit=dict(I,minimum=1,maximum=36,default=30),offset=dict(I,minimum=0),scan=dict(I,minimum=1,maximum=50000,description='最多比较几张图，省略则比较全部候选'),
    exclude_primitives=B,favorites=B,recent=B,version=dict(T,description='目录游戏版本，如 7.3'),sort=dict(T,enum=['relevance','name','size_asc','size_desc']),status=dict(T,enum=['all','ready','missing','conflict','bound','file_missing'],description='全部、可直出、缺号、冲突、自定号、缺模型'),
    target_size=dict(V,items=dict(N,exclusiveMinimum=0),description='宽深高，米。自动比较转 90 度和原方向'),similar_to=dict(ID,description='用此素材的尺寸替代 target_size'),max_ratio_diff=dict(N,minimum=0,description='三对边长比例的平均对数偏差上限'),
    shape_class=dict(T,enum=['box','extruded_right_triangle','extruded_isoceles','extruded_curve','freeform'],description='按六向实测轮廓筛选，大范围查询建议走 compute_async')))),
'asset_place':dict(assetId=dict(ID,description='编号拼图 assets 中的 id'),id=dict(T,description='换件时填原件在稿内的 id'),mode=dict(T,enum=['free','wall','floor','stack','hang'],default='free'),target=dict(V,description='接触面世界坐标。换件省略时保留原接触点'),
    options=dict(type='object',additionalProperties=False,properties=dict(identity=dict(T,description='拼图返回的 identity，防止跨版本试摆'),rotation=V,scale=V,normal=dict(V,description='支撑面朝外法线'),gap=dict(N,minimum=0,description='与支撑面间隙，米'),anchor=dict(V,description='素材未旋转缩放前的局部挂点'),align=B,
    feet=dict(type='array',items=V,minItems=1,description='逐脚局部坐标，省略则实测'),beam_thickness=dict(N,exclusiveMinimum=0),beam_axes=dict(type='array',items=V,minItems=2,maxItems=2,description='梁面两根正交单位轴'),beam_limits=dict(type='array',items=dict(type='array',items=N,minItems=2,maxItems=2),minItems=2,maxItems=2,description='相对于接触点的两轴上下界'),
    ray=dict(type='object',additionalProperties=False,properties=dict(origin=V,direction=V),required=['origin','direction'],description='世界射线，命中最近可见原稿实物，替代 target'),support=dict(T,description='指定承托件 id，未命中则拒绝'),clearance=dict(N,minimum=0,description='邻件最小间距，米'),corner_normal=dict(V,description='墙角的另一侧法线'),slope_mode=dict(T,enum=['align_slope','upright','upright_embed_all'],description='顺坡、直立或直立且各脚都落地')))),
'asset_layout':dict(kind=dict(T,enum=['path','region','drop'],description='沿路、区域或多件竖直堆叠。drop 保留朝向，按实物底高依次落座'),ids=dict(IDS,description='依次移动的当前稿零件 id，不能重复'),
    options=dict(type='object',additionalProperties=False,properties=dict(points=dict(type='array',items=V,minItems=2,description='沿路必填的路径点'),spacing=dict(N,exclusiveMinimum=0,description='沿路必填的相邻候选距离，米'),gap=dict(N,minimum=0,default=.08,description='按真实占地避让的最小间距，米'),
    initial=dict(N,minimum=0,description='沿路起点里程'),offset=dict(N,description='沿路向左偏移，米'),yaw=dict(N,description='绕 Z 转角，度'),curve=dict(T,enum=['line','arc','smooth']),
    openings=dict(type='array',items=dict(type='array',items=N,minItems=2,maxItems=2),description='沿路留空的起止里程对，米'),polygon=dict(type='array',items=dict(type='array',items=N,minItems=2,maxItems=2),minItems=3,description='网格或连续散布的 XY 边界点'),
    distribution=dict(T,enum=['grid','scatter','circle'],description='区域排布，默认网格、连续散布或圆内散布'),center=dict(type='array',items=N,minItems=2,maxItems=2,description='圆心 XY，米'),radius=dict(N,exclusiveMinimum=0,description='圆半径，米'),
    max_drop=dict(N,exclusiveMinimum=0,default=100,description='drop 或 physics，最大下落距离，米。物理模式 0.0001 至 1000000'),stability_margin=dict(N,minimum=0,default=.001,description='仅 drop，受力中心到实际承托边缘的最小余量，米'),
    masses=dict(type='object',additionalProperties=dict(N,exclusiveMinimum=0),description='drop 或 physics，所选零件 id 到质量，物理模式 0.001 至 1000000。静态默认按均匀实体或薄壳估算'),
    container=dict(T,description='drop 或 physics，指定未选中的实物容器 id。检查容器承托和高度'),
    exclusions=dict(type='array',items=dict(type='array',items=dict(type='array',items=N,minItems=2,maxItems=2),minItems=3),description='不能占用的 XY 多边形列表'),seed=I,density=dict(N,exclusiveMinimum=0,maximum=1,description='区域内的摆放密度')))),
'asset_measure':dict(assetId=dict(ID,description='编号拼图 assets 中的 id，支持未绑编号的实物')),
'favorite':dict(assetId=dict(ID,description='编号拼图 assets 中的 id'),identity=dict(T,description='拼图 identity，跨版本取消时用 collection_list 中对应记录的值'),enabled=dict(B,default=True,description='false 取消收藏')),
'part_precision':dict(ids=IDS,quality=dict(type='string',enum=['inherit','high','balanced','light'])),
'compute_async':dict(request=dict(type='object',description='cmd 限 convert、estimate、look、asset_sheet、preflight 或 asset_layout。物理下落在 request 中带 kind=physics、ids、options、preview_only=true 及 project、revision、op_id，完成后 result 含可采用或放弃的提案。'),waitForResult=B,timeoutMs=I),
'preview':dict(request=O),'adopt':dict(proposal=T,digest=T),'discard':dict(proposal=T),'rebase':dict(proposal=T,decisions=O),
    'verify':dict(path=T),'source_select':dict(path=T,guid=ID,id=T,proposal=T,ids=IDS),'info':dict(id=T),'select':dict(ids=IDS),'restore_part':dict(id=T,checkpoint=T,snapshot=T,confirm_revision=I,preview_only=B),
'opening':dict(id=T,axis=T,source=T,path=T),'save':dict(path=T),'recovery_copy':dict(path=T),'import_gia':dict(path=T,preview_only=B)}
for key in ('export','estimate','convert','preflight','export_prefabs','scene_export'):EXTRA[key]=dict(OUTPUT,preview_only=B)
REQUIRED={'mesh':['mesh'],'vertex_edit':['id','points'],'mesh_read':['id'],'join_parts':['ids'],'split_faces':['id'],'edit':['id'],
'face_candidates':['id'],'arrange':['id','kind'],
'texture_register':['key','path'],'shape':['kind'],'compute_async':['request'],'asset_place':['assetId'],'asset_layout':['kind','ids','options'],'asset_measure':['assetId'],'favorite':['assetId'],'part_precision':['ids','quality'],'adopt':['proposal','digest']}
RETURNS={'mesh_read':'mesh、color_layers（线性 RGBA 顶点色或面角色）、materials_detail（节点和纹理）、selected_faces、selected_vertices、vertex_ids、face_ids、origins、origin_issue、matrix','look':'picture、cameras、audit 和图像','convert':'parts、hosts、loss_token、local 和各部位损失','estimate':'实际拼装数量及承载组',
'face_candidates':'items 每个候选的 faces、center、bounds、whole 和 materials','arrange':'arrangement.placed 和 skipped（序号及避让原因）、created 或 proposal',
'split_faces':'created 依次为选面和余面两件，预演返回 proposal','join_parts':'新件 id，预演返回 proposal',
'export':'path、mapping、origins、levels、geometry','verify':'checked、levels、geometry、origins','asset_sheet':'候选 assets 含 number、id、identity、来源和可用性。picture 为编号拼图，compared 是已比较图片数',
'asset_measure':'size、top、feet、sockets、六方向 profiles、dominant、来源及版本指纹','asset_place':'placement 含接触点、承托件、逐脚间隙或梁余厚、邻件及警告，预演返回 proposal',
'asset_layout':'layout 含每件的变换和占地，drop 另有下落距离、承托件 supports、真实 contacts、负载后中心和安全余量。skipped 列出跳过的位置及原因，预演返回 proposal','favorite':'变更编号或提案，随后用 collection_list 核对收藏',
'art_query':'sources、document、results、preferences','snapshot':'project、revision、objects、history、scope'}
EXTRA.update(revise=dict(proposal=T,operations=dict(A,minItems=1,description='在本次提案上继续试改，受原范围和锁约束。与 batch 一样逐项指定 cmd')),
             viewport_restore=dict(bookmark=T),snapshot=dict(full=B),sync=dict(full=B),status=dict(full=B),delete=dict(id=T),
    settings=dict(settings=O,name=T,design=O),history_select=dict(op_id=T),inspect_project=dict(path=T,full=B,part_id=dict(T,description='旧渡口清单中要查的部位，可省略')),
    list_recoveries=dict(project=T,limit=I),save_snapshot=dict(name=T),gia_diff=dict(before=T,after=T),
    gia_mode=dict(path=T,target=T,out=T),gia_repack_source=dict(source=T,path=T),
    model_preview=dict(source=T,current=T,target=T,ids=IDS,scope=dict(type='string',enum=['SELECTED','ALL','SOURCE']),
                       show=B,show_scales=B,percent=dict(N,minimum=.01),factor=dict(N,minimum=.0001),pivot=dict(oneOf=[dict(T,enum=['BASE','CENTER','ORIGIN','CURSOR','ACTIVE']),V]),rotation=dict(V,description='游戏坐标角度，不能同时指定 target'),label=T),
    model_commit=dict(token=T,allow_oversize=B),model_cancel=dict(token=T),legacy_parameters=dict(id=T,params=O,full=B),
    legacy_camera=dict(id=T,width=dict(I,minimum=256,maximum=4096),samples=dict(I,minimum=1,maximum=4096),folder=T),migrate_project=dict(path=T,expected_sha256=T,full=B),migrate_preview=dict(path=T,full=B))
REQUIRED.update(revise=['proposal','operations'],viewport_restore=['bookmark'])
RETURNS.update(revise='独立的新 proposal 和 digest，可用 look 对照，原提案仍可单独放弃',
    viewport_get='机位矩阵、镜头、选区和临时 bookmark，供 viewport_restore 恢复',
    viewport_restore='恢复后的机位和选区',history_select='选中的 ids、unavailable。op_id 指历史操作，request_id 是本次请求号')
for key in ('query_parts','query_nodes'):
    EXTRA[key]=dict(project=T,revision=I,query=T,layer=T,asset_id=ID,visible_only=B,bounds=dict(type='object',properties=dict(min=V,max=V)),
                    fields=dict(type='string',enum=['summary','full']),offset=I,limit=dict(type='integer',minimum=1,maximum=200))
    RETURNS[key]='nodes、totalMatched、revision。full 含逐件记录'
for key in ('restore_part','restore_attribute','restore_property','restore_checkpoint','restore_revision','inspect_revision'):
    EXTRA[key]=dict(checkpoint=T,snapshot=T,target_revision=I,steps=I,id=T,attribute=T,path=T,expected_source_revision=I,confirm_revision=I,preview_only=B)
    RETURNS[key]='changes、revision、restoredFromRevision。单件在未传 confirm_revision 时返回邻件和差异'
for key in ('list_revisions','scene_history'):EXTRA[key]=dict(limit=I,offset=I)
PERCENT=dict(N,minimum=0,maximum=100)
COLLECTION_SETTINGS=dict(type='object',description='以所选集合名为键。实物根沿用该物件的尺寸、支点和外观。空根可独立设置。',additionalProperties=dict(
    type='object',additionalProperties=False,properties=dict(name=dict(T,minLength=1),root_uid=dict(T,minLength=1),
        root_kind=dict(T,enum=['EMPTY','OBJECT']),size=V,anchor=dict(T,enum=['BASE','CUSTOM']),position=V,dynamic=B,
        collision=B,climbable=B,appearance=dict(type='object',additionalProperties=False,properties=dict(
            color=dict(T,pattern='#?[0-9a-fA-F]{6}'),custom_color_enabled=B,color_strength=PERCENT,
            blend_mode=dict(I,enum=[6700,6701]),override_decor_color=B,custom_material_enabled=B,
            fill_material=dict(enum=['ice','stone',6710,6711]),override_decor_material=B,custom_finish_enabled=B,
            metallic=PERCENT,smoothness=PERCENT,finish_mode=dict(I,enum=[6720,6721]),override_decor_finish=B)))))
for key in ('export','convert','preflight','estimate','scene_export','export_prefabs'):
    EXTRA[key].update(bake_size=dict(I,minimum=8,maximum=2048),collections=dict(IDS,uniqueItems=True),collection_settings=COLLECTION_SETTINGS,group_name=T,dynamic=B,pivots=O,anchors=O,anchor=V,
        parent_groups=O,host_rotation=V,source=T,group_by=dict(type='string',enum=['group','name','part','collection']),
        group_scope=dict(type='string',enum=['AUTO','SELECTED','SCENE','ACTIVE','EMPTY','MULTI','COLLECTION']))
def build(legacy,groups):
    if __package__:from . import art_contracts, model_contracts, spatial_contracts
    else:import art_contracts, model_contracts, spatial_contracts
    for module in (art_contracts,model_contracts,spatial_contracts):module.extend(EXTRA,REQUIRED,RETURNS)
    if __package__:from . import kit_contract
    else:import kit_contract
    kit_contract.extend(EXTRA,REQUIRED,RETURNS)
    if __package__:from . import port_contracts
    else:import port_contracts
    port_contracts.extend(EXTRA,REQUIRED,RETURNS)
    EXTRA['architect_plan'].update(META)
    for action in ('estimate','convert','preflight'):
        EXTRA[action].update(proposal=dict(T,description='重演当前提案后计算，不采用，不写文件'))
    EXTRA['opening'].update({k:v for k,v in EXTRA['convert'].items() if k not in {'source','path','show'}})
    EXTRA['look']['conversion']['properties']={k:v for k,v in EXTRA['convert'].items() if k!='proposal'}
    EXTRA['look']['conversion']['additionalProperties']=False
    EXTRA['look']['proposal']['description']='source=proposal 看改稿，source=assembly 加此编号看未采用的提案拼装'
    EXTRA['asset_layout']['options']['properties']['trial_batches']=dict(I,minimum=1,maximum=16)
    EXTRA['asset_sheet']['options']['properties'].update(shared=B,angles=B,strict=dict(B,default=True))
    EXTRA['favorite']['shared']=dict(B,description='工作区跨稿星标，仅本机作者可更改')
    EXTRA.setdefault('collection_list',{})['shared']=B
    EXTRA['asset_layout']['kind'].update(enum=['path','region','drop','physics'],description='沿路、区域、静态竖落或刚体模拟')
    EXTRA['asset_layout']['options']['properties']['support_graph']=dict(type='object',
        description='仅限 drop。按承托顺序解算，floor 表示虚拟地面，世界坐标以米计。',required=['edges'],additionalProperties=False,
        properties=dict(confidence_threshold=dict(RATIO,default=.9),floor_z=dict(N,default=0),max_shift=dict(N,minimum=0),
            edges=dict(type='array',minItems=1,maxItems=400,items=dict(type='object',additionalProperties=False,
                required=['child','parent'],properties=dict(child=T,parent=T,relation=dict(T,enum=['rests_on']),
                    confidence=dict(RATIO,default=1),operational=dict(B,default=True)))),
            moves=dict(type='array',minItems=1,maxItems=400,items=dict(type='object',additionalProperties=False,required=['id'],
                properties=dict(id=T,translation=V,yaw=dict(N,description='绕 Z 轴转角，度'))))))
    EXTRA['asset_layout']['options']['properties'].update(bake=B,grab=T,
        mounts=dict(A,minItems=1,maxItems=400,items=dict(O,additionalProperties=False,required=['id','support','mode'],
            properties=dict(id=T,support=T,mode=dict(T,enum=['feet','slope','hang']),anchor=V)),
            description='drop 按脚底、坡面或挂点重贴承托。留空 anchor 用当前平面位置'),
        frozen=dict(A,items=T,uniqueItems=True),stroke=dict(A,items=V,minItems=1,maxItems=4096),
        copies=dict(I,minimum=0,maximum=400,default=0),magnet=V,strength=dict(N,minimum=.001,maximum=1000,default=20),
        damping=dict(N,minimum=0,maximum=100,default=4),collider=dict(T,enum=['hull','box','sphere','capsule','cylinder','mesh']),
        friction=dict(RATIO,default=.75),restitution=dict(RATIO,default=.08),linear_damping=dict(RATIO,default=.08),
        angular_damping=dict(RATIO,default=.18),gravity=dict(N,minimum=.1,maximum=100,default=9.81),
        margin=dict(N,minimum=0,maximum=.05,default=.0006),seconds=dict(N,minimum=.2,maximum=60,default=8),
        substeps=dict(I,minimum=1,maximum=64,default=8),iterations=dict(I,minimum=1,maximum=100,default=20),
        settle_frames=dict(I,minimum=3,maximum=120,default=15),seed=dict(I,minimum=0,maximum=2147483647,default=0),
        fill=dict(B,default=False),jitter=dict(N,minimum=0,maximum=180,default=0),interval=dict(N,minimum=0,maximum=10,default=0))
    EXTRA['asset_sheet']['options']['properties'].update(region=T,use=T,keyword=T,shortlist=IDS,include_reference=B,views=B)
    for key in ('edit','create','copy','native'):
        EXTRA[key].update(translate=V,appearance=O,color=T,size=V,params=O,role=T,material_slot=T,
            export_enabled=B,is_static=B,model_visible=B,enable_out_of_range_run=B,locks=O,
            anchors=O,link=O,alignToGround=B,groundY=N,out_of_range_display_mode=dict(I,minimum=0,maximum=2),
            metallic=N,smoothness=N,finish_mode=ID,fill_material=ID,color_strength=N,blend_mode=ID,
            custom_color_enabled=B,custom_material_enabled=B,custom_finish_enabled=B,override_decor_color=B,
            override_decor_material=B,override_decor_finish=B)
    EXTRA['copy'].update(link_skies=B)
    EXTRA['edit'].update(state=T,template=T,evaluated_mesh=B,light_ids=IDS,intensity=N,radius=N,angle=N,enabled=B,
        draw_distance=N,hour=N,stars=B,star_density=N,star_intensity=N,milky_way=B,milky_intensity=N,
        clouds=B,cloud_intensity=N,follows_clock=B,applies_at_start=B)
    EXTRA['recovery_copy'].update(snapshot=T,checkpoint=T)
    EXTRA['select'].update(id=T)
    EXTRA['batch']['operations'].update(minItems=1,items=dict(type='object',required=['cmd'],
        properties=dict(cmd=dict(T,enum='mesh shape vertex_edit split_faces join_parts asset_place asset_layout create light environment native settings edit lock hide delete copy'.split()),ref=T),
        description='其余字段见相应动作。整批使用同一工程、操作号、版本和预演状态'))
    EXTRA['revise']['operations']=EXTRA['batch']['operations']
    EXTRA['preview'].update(scope=DRY['scope'],selected_only=B)
    REQUIRED.update(preview=['request'],discard=['proposal'],rebase=['proposal'])
    RETURNS.update(preview='提案和摘要。导出只回传预检报告',adopt='须先经面板授权，返回对应操作和新版本',
        discard='只放弃自己提交的提案，稿件不变',batch='calls 为逐项状态，默认整体失败则不写入。明确选择 skip 时仅提交成功项',
        export_prefabs='files 为逐组文件，file_origins 与 receipts 逐文件对应，灯光与天色另成文件',
        compute_async='job 为任务号，job_status 可查 progress、message、state 和 result。可用 job_cancel 取消')
    RETURNS.update(model_preview='token、owner、ids、matrix、pivot、rotation、previewed、unshown 和超限清单 offenders',
        model_commit='op_id、revision、count 和 idempotent，提交时须提供自己的预览 token',
        model_cancel='cancelled 和 revision，不允许取消用户手动预览',describe='不传动作时返回 groups，指定动作后返回参数约束、说明和结果字段',
        status='当前 project、revision 和稿件摘要',sync='同步手改后的工程标识、版本及稿件状态',
        info='part 含指定零件的属性与来源',proposals='items 为待确认提案和各自的 proposal',
        dependencies='各依赖的可用性和受影响功能',primitives='本机可用的基础体及编号',
        preflight='待导出的实际分组、件数和拦截原因',gia_diff='两份文件的差异和核对数据',
        gia_mode='文件模式信息。指定 target 时另存',gia_repack_source='保留原文件结构重新导出的文件与核验记录',
        save='所保存作品的位置和版本',list_revisions='可查找的历史版本列表',list_checkpoints='可恢复的检查点列表',
        recovery_copy='恢复出的独立副本信息',job_list='可供查询或取消的任务列表')
    RETURNS.update(editor_status='connected 和当前稿件、版本、场景列表、连接状况，未连接时给出 hint',
        scene_get='sceneId、project、revision、nodeCount、active。读取其他场景不切换当前稿',
        scene_query='匹配的节点和分页总数',scene_manage='activeSceneId、scenes、archived，操作后另附 sceneId 和 revision',
        select='selected 是实际选中列表，skipped 是不可选列表',workshop_actions='匹配的面板动作与命令说明',
        rebase='按当前稿重新检查后的提案、差异和摘要',workshop_button='默认返回面板请求，明确执行后返回对应动作的结果',
        catalog_search='按条件初筛的候选、匹配总数和可用编号',catalog_inspect='所选素材的编号、属性和可用缩略图',
        asset_recipes='可用素材搭建方案',collection_list='当前作品的收藏、最近使用和失效记录',
        download_request='本机下载申请的状态，需用户在面板处理',download_status='下载请求和当前处理状态',
        preview_image='picture 和原图媒体内容',viewport_set='改动后的视口状态',viewport_capture='截图、seq、sessionId、可见物件和相机',
        viewport_pick='命中的物件、坐标、法线和可站立性',viewport_navigate='操作后的视口信息',selection_set='实际选择状态',
        measure='实测位置、距离或尺寸，统一使用米制',scene_validate='校验结果与超限、冲突提示',
        original='返回原稿后的消息',source_select='对应的原部件与选中结果',
        scene_export='实际导出路径和件数，预演只给出计划',import_gia='文件里的实体和分组信息，确认导入后给出变更',
        migrate_preview='旧稿可迁入的物件及缺项',migrate_project='迁入结果和需核查的旧稿数据',
        legacy_parameters='指定旧件的参数',legacy_camera='旧稿保存的机位',inspect_project='工程版本和摘要。旧渡口返回 audit 实物核对、matches 部位与素材和承托关系，full 含原表',
        check_sources='items 为各来源的检查结果',undo='撤回的操作、版本和实际差异',redo='重做的操作、版本和实际差异',
        checkpoint='命名留底记录',save_snapshot='留底记录和 enabled 状态',scene_rollback='基于旧版本写入的新版本与改动记录',
        list_recoveries='versions 和 errors，分别列出可恢复记录和读取异常',recovery_status='enabled、snapshot 和 checkpoints',
        scene_history='versions、checkpoints 和当前版本',level_design_guide='currentStage、需补充的信息和阶段产出',
        job_status='job、state、progress、message，完成后含 result',job_cancel='任务号和最新 state，取消时为 cancelled',
        blender_version='当前运行的 Blender 版本',blender_check_setup='依赖和运行条件的自检信息')
    REQUIRED.update(model_commit=['token'],model_cancel=['token'])
    # 固定随包的纯数据定义。独立客户端不加载 Blender 或工程内文件。
    import importlib.util
    from pathlib import Path
    def schema(name):
        spec=importlib.util.spec_from_file_location('qx_definition',Path(__file__).resolve().parents[1]/name)
        data=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(data)
        return data
    scene=schema('modeling/scene_contract.py')
    EXTRA['tumble']=dict(ids=dict(type='array',items=dict(type='string',minLength=1),minItems=1,uniqueItems=True,
                                   description='来源件号，保留源件，只计算新放的副本'),
                         options=schema('assets/tumblify_schema.py').OPTIONS_SCHEMA)
    REQUIRED['tumble']=['ids','options']
    RETURNS['tumble']='backend 为实际物理后端，collisions 按件号给指定形体、识别结果和碰撞块数。layout 逐件给来源、姿态、投放时刻和目标，notes 写差异。operations 交 batch 试摆。'
    context=deepcopy(EXTRA['art_query']['context'])
    context['properties']['crazyworld']=schema('workart/cw_schema.py').SCHEMA
    EXTRA['art_query']['context']=context
    if __package__:from .animation_contract import PARAMS
    else:from animation_contract import PARAMS
    sprite=schema('io/sprite_contract.py')
    EXTRA['sprite']=sprite.PARAMS
    REQUIRED['sprite']=sprite.REQUIRED
    RETURNS['sprite']=sprite.RESULT
    if __package__:from .split_contract import SPLIT,RESULT
    else:from split_contract import SPLIT,RESULT
    EXTRA['split_asset']=SPLIT
    REQUIRED['split_asset']=['path']
    RETURNS['split_asset']=RESULT
    EXTRA['animation']=PARAMS
    REQUIRED['animation']=[]
    RETURNS['animation']='path 读 GIA 或 project_path 打开完整 .animator.json 或旧参数工程。rigInfo 自动骨架，retarget 映射及采样，nodes 原始编号，source 输入轨迹，poses 求解姿态。timeline 逐步执行原编辑器命令，editing 为本次结果、帧和选择，return_project 返回完整 document，save_project 返回新工程 project_path，write 返回 report 和 readback'
    if __package__:from . import inspect_contract as motion
    else:import inspect_contract as motion
    EXTRA.update(motion.PARAMS)
    REQUIRED.update(motion.REQUIRED)
    RETURNS.update(motion.RETURNS)
    EXTRA['day_cycle']=dict(id=T,action=dict(T,enum=['inspect','set','drop']),hour=dict(N,minimum=0,maximum=24),
        weather=dict(T,enum=['clear','thin','overcast','haze','starry']),sun=dict(N,minimum=0,maximum=8),
        cloud=dict(N,minimum=0,maximum=1),lamps=dict(N,minimum=0,maximum=8))
    REQUIRED['day_cycle']=['id']
    RETURNS['day_cycle']='天色预览关键点、24 小时样本和操作。用 batch 试改后由作者确认。曲线只存工程。'
    EXTRA['piece_select']=dict(id=T,by=dict(T,enum=['color','shape','both','custom']),shape=T,color=T,
        rect=dict(A,minItems=4,maxItems=4,items=dict(N,minimum=0,maximum=1),description='左上原点 x0,y0,x1,y1 的视图比例'),
        operation=dict(T,enum=['replace','add','remove','invert']),tolerance=dict(N,minimum=0,maximum=442),through=B)
    RETURNS['piece_select']='拼装稿内相同形状或颜色的 selected 编号。through=false 按当前视图的三角面深度判断，true 选择未隐藏同类'
    EXTRA['job_pause']=dict(job=T,paused=B,grab=T,target=V,release=B)
    REQUIRED['job_pause']=['job','paused']
    RETURNS['job_pause']='暂停或继续下落。grab 指定同一活动件，target 为世界重心，release 放手'
    EXTRA['reduce_plan']=dict(options=dict(type='object',additionalProperties=False,properties=dict(
        mode=dict(T,enum=['hidden','duplicate','merge','target','layer']),ids=IDS,keep=IDS,
        tolerance=dict(N,minimum=0,maximum=442),target=dict(I,minimum=1),resolution=dict(I,minimum=128,maximum=2048))))
    RETURNS['reduce_plan']='仅对可编辑拼装副本给出删改 operations、影响区域、节省数和保护件。必须先走 batch 预演，不擅自提交'
    EXTRA.update(scene_style=scene.STYLE,editable_assembly=dict(name=T,path=T,previous=T,inspect=B,merge_token=T,choices=dict(type='object',additionalProperties=dict(T,enum=['keep','new']))),scene_glb=dict(path=T))
    RETURNS.update(scene_style=scene.STYLE_RESULT,editable_assembly='按当前已回读文件新建并切换独立可编辑稿。origin 来源，pieces 文件编号到新零件号。previous 给同源旧拼装工程号，inspect=true 仅检查自动保留、加件及冲突和 token，作者选择后用 merge_token 和 choices 另存，AI 不可代选',scene_glb='可见网格 GLB 路径、材质、图像与指纹')
    EXTRA.update(scene_plan=scene.PLAN,terrain_plan=scene.TERRAIN,terrain_brush=scene.BRUSH,texture_info={},
        texture_adjust=dict(key=T,sync_all=B,reset=B,hue=dict(N,minimum=-180,maximum=180),
           sat=dict(N,minimum=0,maximum=200),bri=dict(N,minimum=-100,maximum=100),con=dict(N,minimum=-100,maximum=100),invert=B))
    REQUIRED.update(terrain_plan=['path'],texture_adjust=['key'])
    RETURNS.update(scene_plan=scene.SCENE_RESULT,terrain_plan=scene.TERRAIN_RESULT,terrain_brush=scene.BRUSH_RESULT,
        texture_info='textures 的登记名、原图、使用部位和独立参数',
        texture_adjust='从登记原图重算，返回调整项与试改提案。用 look 看试改及拼装')
    RETURNS['art_query']+='。context.crazyworld 按任务联读创作规程或核对当前实物'
    old={t['name']:t for t in legacy}
    for key in ('scene_export','scene_validate'):
        old[key]['inputSchema']['properties'].update(EXTRA['scene_export'])
    old['workshop_button']['inputSchema']['properties'].update(DRY)
    for group,actions in groups.items():
        for key in actions:
            if key in old:
                schema=old[key]['inputSchema']
                if key in ('scene_replace','scene_validate'):schema['properties'].update(sceneId=T,op_id=T)
                elif key in ('scene_manage','scene_patch','scene_export','scene_transform','scene_rollback','checkpoint','workshop_button','add_object','place_object','undo','redo','viewport_set','selection_set','viewport_pick','viewport_navigate','download_request','job_cancel'):
                    schema['properties'].update(META)
                if key in TRIAL:schema['properties'].update(DRY)
                if key in ('scene_export','scene_validate'):schema['properties'].update(OUTPUT)
            schema=deepcopy(old[key]['inputSchema']) if key in old else dict(type='object',properties=dict(EXTRA.get(key,{})),required=REQUIRED.get(key,[]))
            schema['additionalProperties']=False
            fields=schema['properties']
            if key not in READ|JOBS or key in ('notes','pick_scope'):
                for k,v in META.items():fields.setdefault(k,v)
                if key in TRIAL:
                    for field,value in DRY.items():fields.setdefault(field,value)
            yield key,dict(tool=group,action=key,params=schema,
                behavior='可取消任务' if key in JOBS else '预演或提交' if key in TRIAL else '读取或计算' if key in READ else '需核对稿件的操作',
                returns=RETURNS.get(key,'job、progress、state，完成后读 result' if key in JOBS else 'proposal、changes 或 op_id、revision、ids' if key in TRIAL else '按动作返回记录或消息'),
                description=old.get(key,{}).get('description',''),errors='缺少必填项、类型错误、编号冲突、版本过期或越界时返回 isError 和原因')
