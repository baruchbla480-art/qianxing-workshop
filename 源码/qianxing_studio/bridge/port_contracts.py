"""移植入口的参数表。服务端可单独读取，不导入 Blender 或上游程序。"""
T=dict(type='string')
B=dict(type='boolean')
I=dict(type='integer')
N=dict(type='number')
V=dict(type='array',items=N,minItems=3,maxItems=3)
COLOR=dict(T,pattern='^#[0-9A-Fa-f]{6}$')
PREFIX=dict(T,pattern='^[A-Za-z][A-Za-z0-9_-]{0,23}$')


def record(fields,required=(),**kw):
    return dict(type='object',additionalProperties=False,properties=fields,required=list(required),**kw)


def options(names,kind):
    return {name:kind for name in names.split()}


def variant(names):
    return dict(oneOf=[dict(T,enum=names.split()),dict(I,minimum=0,maximum=len(names.split())-1)])


def atrium():
    silhouette=variant('RECTANGLE CROSS L_SHAPE T_SHAPE')
    node=record(dict(name=T,type=T,path=T,properties=dict(type='object',
        description='静态节点属性。transform 用 origin、basis 三列；shape 用 type=BoxShape3D 和 size。禁止脚本。')),('name','type'))
    nodes=dict(type='array',items=node,description='Godot 已展开的静态节点表，按场景次序，从根节点开始')
    common=dict(stable_id=T,weight=dict(I,minimum=1,maximum=100))
    visual=record(dict(common,shape=silhouette,visual_scene=nodes),('visual_scene',))
    prefab=record(dict(common,authored_size=V,doorway_width=N,doorway_height=N,packed_room=nodes),('packed_room',))
    materials=dict(wall_material=COLOR,floor_material=COLOR,ceiling_material=COLOR)
    shell=dict(room_size=dict(V,description='原生三轴，宽、高、深，米'),wall_thickness=N,
               floor_thickness=N,ceiling_thickness=N,include_ceiling=B,collision_layer=I,collision_mask=I,**materials)
    opening=record(dict(stable_id=T,wall=variant('FRONT BACK LEFT RIGHT'),kind=variant('DOOR WINDOW ARCH'),
                        offset=N,width=N,height=N,sill_height=N,enabled=B))
    single=record(dict(shell,stable_id=T,shape=silhouette,shape_rotation=I,agent_radius=N,
                     agent_height=N,openings=dict(type='array',items=opening)))
    config=dict(shell,algorithm=variant('CRITICAL_PATH DEPTH_FIRST_TREE RANDOM_FRONTIER_TREE HALLWAY_HOUSE'),
        seed=I,grid_size=dict(type='array',items=I,minItems=2,maxItems=2),room_modules=dict(type='array',items=visual),
        structural_prefabs=dict(type='array',items=prefab))
    config.update(options('floor_count critical_path_min critical_path_max branch_count loop_count max_attempts '
        'search_budget_per_attempt rectangle_weight cross_weight l_shape_weight t_shape_weight placement_attempts '
        'free_yaw_candidates free_yaw_search_budget',I))
    config.update(options('require_room_modules vary_room_sizes use_variable_grid_spacing enable_independent_room_offsets '
        'enable_dogleg_corridors enable_free_yaw_dungeons enable_offgrid_socket_packing generate_exterior_doors',B))
    config.update(options('floor_height stair_width module_chance structural_prefab_chance min_room_scale max_room_scale '
        'min_corridor_gap max_corridor_gap room_position_jitter dogleg_frequency free_yaw_max_degrees free_yaw_shift '
        'socket_pack_min_gap socket_pack_max_gap door_width door_height player_radius player_height',N))
    edit=record(dict(op=dict(T,enum=['lock','unlock','reroll','override','stamp','paint']),
        floor=dict(I,minimum=0,maximum=7,default=0),room_id=dict(T,default='room_0000'),
        variation_seed=dict(I,default=20001),translation=dict(V,description='相对位移 [X,0,Z]，每轴累计至多 3 米'),
        size=dict(type='array',items=dict(N,minimum=0),minItems=2,maxItems=2,description='宽、深，0 保留'),
        shape=dict(oneOf=[*silhouette['oneOf'],dict(I,enum=[-1])]),turns=dict(I,minimum=-1,maximum=3),
        wall=variant('FRONT BACK LEFT RIGHT'),module=dict(oneOf=[T,visual,dict(type='null')],
        description='模块编号或静态表。paint 传 null 移除模块')),('op',))
    return dict(plan=dict(type='object',description='上次返回的完整 plan，接回已有楼层，不重建拓扑'),
        edits=dict(type='array',items=edit,description='按序执行，任一步失败退回原规划'),
        config=record(config,description='原版 DungeonConfig。新建时与 room 二选一，续改时覆盖重抽配置'),
        room=single,geometry=dict(B,default=True,description='false 只出规划'),with_collisions=dict(B,default=True),
        prefix=PREFIX,origin=V)


def bosl_options():
    vec=dict(type='array',items=N,minItems=2,maxItems=3)
    scalar_vec=dict(oneOf=[N,vec])
    point=dict(oneOf=[T,vec])
    matrix=dict(type='array',items=dict(type='array',items=N,minItems=4,maxItems=4),minItems=4,maxItems=4)
    sequence=dict(oneOf=[T,vec,dict(type='array',items=point,minItems=1)])
    shape=record(dict(size=vec,size2=scalar_vec,shift=scalar_vec,scale=scalar_vec,twist=N,
        **options('r d r1 r2 d1 d2',scalar_vec),h=N,l=N,axis=point,cp=point,offset=vec,two_d=B,
        extent=B,region=dict(type='array'),path=dict(type='array'),vnf=dict(type='array',minItems=2,maxItems=2),
        anchors=dict(type='array',items=dict(oneOf=[dict(type='array'),record(dict(name=T,pos=vec,orient=point,
            spin=N,rot=matrix,flip=B,info=dict(type='object')),('name',))])),
        override=dict(oneOf=[dict(type='object'),dict(type='array')]),
        change_anchors=record(dict(named=dict(type='array'),alias=dict(oneOf=[dict(type='object'),dict(type='array')]),
                                   remove=dict(type='array',items=T)))))
    sub=record(dict(name=T,geom=dict(oneOf=[shape,dict(type='array',items=shape)]),T=dict(oneOf=[matrix,
        dict(type='array',items=matrix)]),inside=dict(oneOf=[B,dict(type='array',items=B)])),('name','geom'))
    part=record(dict(id=T,geom=shape,T=matrix,shape=dict(T,enum=['auto','bounds','mesh','intersect','point']),
        parts=dict(type='array',items=sub),part=T,index=I,anchor=point,spin=N,orient=point),
        description='id 读实物，geom 提供尺寸、网格、截面或具名点。T 为相对物件的部位变换。子件可指定自身 anchor、spin、orient')
    return dict(mode=dict(T,enum=['inspect','attach','align','position','orient'],default='attach'),
        parent=part,child=part,parent_anchor=sequence,child_anchor=dict(oneOf=[T,vec,dict(type='null')]),
        align=sequence,spin=dict(oneOf=[N,dict(T,enum=['align'])]),norot=B,inside=B,inset=N,shiftout=N,overlap=N,
        all_anchors=B,edge=vec,copy=B)


def _building_features(mesh):
    def choices(names):
        return dict(T,enum=names.split())
    pair=dict(type='array',items=N,minItems=2,maxItems=2)
    size=record(dict(size=pair,offset=pair,size_width=N,size_height=N,offset_horizontal=N,offset_vertical=N,
                     show_props=B))
    array=record(dict(count=I,spread=N))
    arch=record(dict(resolution=I,depth=N,height=N,function=choices('SINE SPHERE')))
    rail=record(dict(fill=choices('POSTS RAILS WALL'),corner_post_width=N,corner_post_height=N,offset=N,
        has_corner_post=B,show_extra_props=B,bottom_rail=B,bottom_rail_offset=N,
        post_fill=record(dict(size=N,density=N)),rail_fill=record(dict(size=N,density=N)),wall_fill=record(dict(width=N))))
    panel=record(dict(panel_count_x=I,panel_count_y=I,panel_border_size=N,panel_margin=N,panel_depth=N))
    bar=record(dict(bar_count_x=I,bar_count_y=I,bar_width=N,bar_depth=N))
    glass=record(dict(pane_count_x=I,pane_count_y=I,pane_margin=N,pane_depth=N))
    louver=record(dict(louver_count=I,louver_margin=N,louver_depth=N,louver_border=N))
    base=dict(array=array,size_offset=size)
    frame=dict(base,arch=arch,frame_depth=N,frame_thickness=N,add_arch=B)
    fills=dict(glass_fill=glass,louver_fill=louver)
    door=choices('NONE PANELS GLASS_PANES LOUVER')
    point=record(dict(co=V,handle_left=V,handle_right=V,handle_left_type=choices('FREE VECTOR ALIGNED AUTO'),
        handle_right_type=choices('FREE VECTOR ALIGNED AUTO'),tilt=N,radius=N),('co',))
    return dict(source_id=dict(T,description='已有件号，读原控制网格，按原位置另出一件'),
        door=record(dict(frame,**fills,door_depth=N,panel_fill=panel,double_door=B,fill_type=door)),
        window=record(dict(frame,**fills,window_depth=N,bar_fill=bar,type=choices('CIRCULAR RECTANGULAR'),
            resolution=I,fill_type=choices('NONE BAR LOUVER GLASS_PANES'))),
        fill=record(dict(fills,panel_fill=panel,bar_fill=bar,comp=choices('DOOR WINDOW'),
            fill_type=choices('PANELS GLASS_PANES LOUVER BAR'))),
        balcony=record(dict(base,rail=rail,depth=N,depth_offset=N,has_railing=B,group_selection=B)),
        stairs=record(dict(rail=rail,size_offset=size,depth_offset=N,step_count=I,step_width=N,step_height=N,
            landing_width=N,landing=B,bottom=choices('FILLED SLOPE BLOCKED'),has_railing=B)),
        multigroup=record(dict(frame,components=T,window_height=N,dw_depth=N,show_door_fill=B,show_window_fill=B,
            fill_type_door=door,fill_type_window=choices('NONE PANELS GLASS_PANES LOUVER BAR'),
            panel_fill_door=panel,louver_fill_door=louver,glass_fill_door=glass,bar_fill_window=bar,
            panel_fill_window=panel,louver_fill_window=louver,glass_fill_window=glass)),
        custom=record(dict(base,object=dict(oneOf=[T,mesh],description='要贴上去的工坊件号或点面网格')),('object',)),
        road=record(dict(width=N,generate_left_sidewalk=B,generate_right_sidewalk=B,sidewalk_width=N,sidewalk_height=N,
            generate_shoulders=B,shoulder_width=N,shoulder_angle=N,shoulder_height=N,interval=N,length=N,
            extrusion_type=choices('STRAIGHT CURVE'))),
        array=record({},description='原版沿曲线阵列，source 或 source_id 指定原型'),
        curve=dict(type='array',minItems=2,items=dict(oneOf=[V,point]),description='局部贝塞尔控制点，供道路或曲线阵列使用'))


def extend(extra,required,returns):
    extra['anchor_mate']=bosl_options()
    required['anchor_mate']=['parent']
    returns['anchor_mate']='inspect 读 anchors、size 和可选 edge_path。其他模式给 placements 的世界矩阵和 operations。只计算，交 batch 才试摆。'
    extra['building_tools']=dict(
        floorplan=record(dict(type=dict(T,enum=['RECTANGULAR','CIRCULAR','COMPOSITE','H-SHAPED','RANDOM']),
            width=dict(N,minimum=.01,maximum=100),length=dict(N,minimum=.01,maximum=100),
            seed=dict(I,minimum=0,maximum=10000),random_extension_amount=B,extension_amount=dict(I,minimum=1,maximum=4),
            radius=dict(N,minimum=.1,maximum=100),segments=dict(I,minimum=3,maximum=100),
            tail_angle=dict(N,minimum=-50,maximum=50,description='原程序绕 Z 轴的弧度'),
            **options('tw1 tw2 tw3 tw4 tl1 tl2 tl3 tl4',dict(N,minimum=0,maximum=100)))),
        source=record(dict(vertices=dict(type='array',items=V),faces=dict(type='array',items=dict(type='array',items=I))),
            ('vertices','faces'),description='也可直接传上游选面所需的点和面。不要同时传 floorplan'),
        selected_faces=dict(type='array',items=dict(I,minimum=0),minItems=1,uniqueItems=True),
        floors=record(dict(floor_count=dict(I,minimum=1,maximum=1000),floor_height=dict(N,minimum=.01,maximum=1000),
            add_slab=B,slab_thickness=dict(N,minimum=.01,maximum=1000),slab_outset=dict(N,minimum=0,maximum=10),
            add_columns=B,add_decoration=B,alternate_decoration=B,decoration_nb=dict(I,minimum=1,maximum=100),
            decoration_padding=dict(N,minimum=.01,maximum=1),decoration_ratio=dict(N,minimum=.5,maximum=3))),
        roof=record(dict(type=dict(T,enum=['FLAT','GABLE','HIP']),gable_type=dict(T,enum=['OPEN','BOX']),
            thickness=dict(N,minimum=.01,maximum=1),outset=dict(N,minimum=.01,maximum=1),
            height=dict(N,minimum=.01,maximum=10),add_border=B,border=dict(N,minimum=.01,maximum=1))),
        colors=record(options('floorplan walls slabs columns roof roof_hangs',COLOR)),origin=V,rotation=V,name=T,prefix=PREFIX)
    tools=extra['building_tools']
    tools.update(_building_features(extra['mesh']['mesh']))
    tools['source']=extra['mesh']['mesh']
    tools['colors']['properties'].update(options('door window frame door_panels door_panes door_louvers '
        'window_bars window_panes window_louvers stairs balcony railing_posts railing_walls railing_rails '
        'custom road shoulder sidewalk sidewalk_side shoulder_extension',COLOR))
    returns['building_tools']='applied 是原程序实际属性。选面加工每次一种，skipped_faces 是原版跳过的面。道路和阵列直接给应用修改器后的 operations，交 batch 试摆。'
    extra['architect_plan']=dict(mode=dict(T,enum=['check','build'],default='check'),
        plan=dict(type='object',description='gla-plan/1 整篇或根节点，原字段全留'),path=T,
        pictures=dict(type='array',items=T,minItems=1,description='按楼层由下往上，与 plan、path 三选一'),
        width=dict(N,exclusiveMinimum=0),mpp=dict(N,exclusiveMinimum=0),
        heights=dict(type='array',items=N,minItems=1),style=T,seed=I,plan_id=T,params=dict(type='object'),
        cell=dict(N,exclusiveMinimum=0,default=.1),margin=dict(N,minimum=0,default=.22),
        prefix=PREFIX,operations=dict(B,default=True),
        blend=dict(T,description='仅 build 可另存完整 .blend 工程。指定时必须带 project、revision、op_id，不覆盖旧稿'))
    returns['architect_plan']='Game Architect 原程序。plan 原规划、errors、warnings、walk 原始楼层通达率。built、skipped 分别列实际构建和未构建路径。operations 为工坊试摆，blend 是另存的上游工程。'
    extra['atrium_plan']=atrium()
    returns['atrium_plan']='Atrium 房间、走廊、回路与多层通达。plan 是原生坐标规划，operations 给 batch 试改，续改失败保留原 plan，并给 errors 和空操作。'
