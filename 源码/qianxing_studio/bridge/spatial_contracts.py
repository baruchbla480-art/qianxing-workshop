"""空间检查和 Pascal 变体。与 Blender 主进程、独立 MCP 服务共用同一份定义。"""
if __package__:from .contracts import T,V,O,B,I,N,ID,IDS,A
else:from contracts import T,V,O,B,I,N,ID,IDS,A


def choice(words,description=''):
    return dict(T,enum=words.split(),description=description)


def extend(extra,required,returns=None):
    positive=dict(N,exclusiveMinimum=0)
    span=dict(N,minimum=0)
    pair=dict(A,items=N,minItems=2,maxItems=2)
    ref=dict(id=dict(T,description='单件稿内 id'),ids=dict(IDS,description='多件优先于 id。两者都省略则取当前选区'))
    policy=dict(ref,all=dict(B,description='省略 ids 和 id 时对全部应用'),visible_only=B,
        minimum=dict(span,description='件的最长边下限，米'),maximum=dict(span,description='件的最长边上限，米'),
        preview=dict(B,description='旧预演参数，可用 preview_only'))
    extra.update(
        opening=dict(id=dict(T,description='作为量规且不参与导出的长方体 id'),axis=choice('X Y Z','量规局部穿孔轴，默认 Z'),
                     source=choice('scene gia','按当前千星转换结果或核验后的落盘件抽样'),path=T),
        fit_space=dict(axis=dict(type=['string','array'],items=N,minItems=3,maxItems=3,description='X、Y、Z 或非零三维方向向量'),
                       between=dict(IDS,minItems=2,maxItems=2,description='量两件外沿的间距，和 bounds 选填一项'),
                       bounds=dict(pair,description='沿该方向的起止投影坐标，米。优先于 between'),
                       occupied=dict(A,items=T,description='扣除这些零件的实际投影占位'),item=dict(T,description='候选件 id，其实际宽度优先于 width'),
                       width=dict(positive,description='单件宽度，省略时提供 item'),count=dict(I,minimum=1,maximum=1000000000),
                       gap=dict(span,description='相邻件最小间隙'),margin=dict(span,description='端部留白'),
                       unit=dict(I,minimum=1,description='每份耗件数'),budget=dict(I,minimum=0,description='可新增件数')),
        route=dict(points=dict(A,items=V,minItems=2,description='脚底世界坐标折线，每点 XYZ，米'),
                   walkable=dict(A,items=T,description='允许落脚的碰撞件 id，省略按稿件标记取值'),
                   display=dict(B,description='显示视口路径，默认开启'),samples=dict(B,description='保留逐站采样，默认开启'),
                   camera_visual=dict(B,description='计入无碰撞的可见网格对相机的遮挡'),
                   radius=dict(positive,default=.32,description='人体半宽'),height=dict(positive,default=1.85),
                   max_step=dict(positive,default=.22,description='单步落差上限'),spacing=dict(positive,default=.07,description='水平采样最大间隔'),
                   eye=dict(positive,default=1.6,description='眼高，须大于镜头半径'),camera_radius=dict(positive,default=.12),
                   max_slope=dict(positive,default=38,description='可走坡度角，须小于 90 度'),
                   probe=dict(positive,default=.8,description='脚底上下探测，至少等于 max_step'),
                   lateral_limit=dict(positive,default=10,description='测宽范围，至少覆盖人和镜头半径'),
                   overhead_limit=dict(positive,default=12,description='测高范围，至少覆盖身高和镜头上沿')),
        sightline=dict(points=dict(A,items=V,minItems=2,description='取前两点作为视线起点和终点'),
                       margin=dict(span,default=.001,description='忽略两端的距离，米'),all_hits=dict(B,default=True)),
        bearings=dict(ref,deck=dict(A,items=T,description='作为承托的实物 id，省略则按稿件碰撞件计算')),
        support=dict(ref,mode=choice('auto floor step wall rail ramp direct none','自动、地板、台阶、墙、栏杆、坡面、实体碰撞、取消'),
                     preview=dict(B,description='旧预演参数，可用 preview_only'),replace_manual=dict(B,description='明确允许替换手改的旧承托，默认禁止'),
                     walk=dict(B,description='direct 时允许落脚'),climbable=dict(B,description='direct 时允许攀爬，挡墙和护栏禁用'),
                     thickness=dict(positive,default=.16),wall_height=dict(positive,default=2.4,description='挡墙或护栏高度不得小于 2.4 米'),
                     spacing=dict(positive,default=.1,description='曲面分格近似的间隔，米')),
        collision_report={},
        collision_view=dict(scope=choice('AIR ALL SELECTED DYNAMIC STATIC OFF','隐形件、全部、选中、动态、静态、关闭')),
        collision_policy=dict(policy,climbable=dict(B,description='攀爬和碰撞可改一项或两项'),collision=B),
        distance_policy=dict(policy,out_of_range_display_mode=dict(I,enum=[0,1,2],description='默认、一直显示、最高精度'),
                             enable_out_of_range_run=dict(B,description='允许远处运行。至少指定一项远处设置')),
        route_point=dict(action=choice('append remove clear','追加游标落脚点、退一点、清空')))
    required.update(opening=['id'],route=['points'],sightline=['points'],route_point=['action'])

    node=dict(O,required=['id','type'],properties=dict(id=T,type=T,name=T,parentId=dict(type=['string','null']),children=dict(A,items=T),
        start=pair,end=pair,height=positive,thickness=positive,wallId=T,width=positive,wallT=N,position=V,baseElevation=N,
        frameColor=T,frameThickness=N,polygon=dict(A,items=pair)),description='保留 Pascal 节点原字段，id 要与节点表中的键一致。门指定所属墙')
    graph=dict(O,required=['nodes','rootNodeIds'],properties=dict(nodes=dict(O,minProperties=1,additionalProperties=node),
        rootNodeIds=dict(A,items=T)),description='Pascal 平面图。可保留原图，用墙、门、围栏节点搭建，平面坐标对应工坊 X、负 Y')
    place=dict(id=dict(T,description='新根的稿内 id'),name=T,position=dict(V,description='放入工坊的世界支点'))
    color=dict(T,pattern='#[0-9a-fA-F]{6}')
    fence=dict(O,required=['start','end'],additionalProperties=False,description='直线栏杆。长度不超过 5000 米，曲线及门洞请分段摆放',
        properties=dict(start=dict(pair,description='Pascal 平面 X、负 Y'),end=pair,style=choice('slat rail privacy horizontal guard picket'),
            height=positive,thickness=positive,postSpacing=positive,postSize=positive,baseHeight=N,baseElevation=N,topRailHeight=N,
            groundClearance=N,edgeInset=N,baseStyle=choice('floating grounded raised'),postCap=choice('none flat pyramid'),
            picketSpacing=positive,picketWidth=positive,picketTop=choice('flat pointed rounded dog-ear'),
            picketProfile=choice('level arched scalloped alternating'),picketTopClearance=span,picketVariation=span,
            picketRailProjection=positive,picketRailCount=dict(I,enum=[2,3]),slatGap=N,
            patternDistribution=choice('automatic fixed-spacing fixed-count maximum-spacing equal-fit'),
            patternAlignment=choice('start center end'),patternCount=dict(I,minimum=1,maximum=500),patternRemainder=choice('leave spread'),
            startPost=B,endPost=B,postThrough=B,showInfill=B,infillPlacement=choice('center front back'),guardInfill=choice('balusters cable boards'),
            color=color,colors=dict(O,additionalProperties=False,properties=dict(posts=color,infill=color,base=color,rail=color))))
    extra.update(
        generate_variants=dict(ref,graph=graph,fresh=dict(B,description='对直接提供的新图初始化墙线'),
           baseSceneId=dict(T,description='已存变体 id，省略 graph 和 baseSceneId 时使用稿件选中部件'),
           as_role=choice('wall fence door zone','按指定角色读取选中件，否则按零件现有角色'),
           seed=dict(I,minimum=12-2**53,maximum=2**53-12),count=dict(I,minimum=1,maximum=10,default=3),name=T,
           vary=dict(A,minItems=1,items=choice('wall-thickness wall-height room-proportions open-plan door-positions fence-style zone-labels')),
           save=dict(B,default=True,description='false 只计算变体，不写入稿件')),
        list_variants={},variant_resources=dict(variant=dict(T,description='变体 id，省略则核对全部已保存方案')),
        store_variant=dict(graph=graph,name=dict(T,minLength=1)),
        place_variant=dict(place,variant=dict(T,description='从 list_variants 读取已保存的 id')),
        make_fence=dict(place,fence=fence))
    required.update(store_variant=['graph','name'],place_variant=['variant'],make_fence=['fence'])
    if returns is not None:
        returns.update(
            opening='blocked 为孔内受挡点数，boundary_missing 为外圈未碰到边的点数，ids 可定位挡件',
            fit_space='fits、max_count、max_width、packing、alternatives，另给净空和件数分别计算的上限',
            route='ok、issues、coverage、minimum_width、minimum_height、max_rise 和按需的 samples。只测给定路线',
            sightline='ok、first 和 hits，按距离列出相交网格，不判断透明像素',
            bearings='items 按零件列出各处支撑，misses 是悬空或陷入计数',
            support='helpers 为承托件，source_ids 为实物，warnings 标出近似。预演返回 proposal',
            collision_report='overlaps、wall_warnings、missing_support、unknown。confirmed 区分实心长方体和待查重叠',
            collision_view='scope 与符合显示范围的 count',collision_policy='批次变更或预演 proposal',
            distance_policy='批次变更或预演 proposal',route_point='当前落脚点 points',
            list_variants='active 和 variants 含变体 id、名称、种子、说明',
            variant_resources='checked、issues 和按变体分列的 resources',
            generate_variants='variants 含 graph、seed、changed，保存后获得 sceneId',
            store_variant='variant 为已保存方案的 id',place_variant='root、parts 和 part_count，预演返回 proposal',
            make_fence='root、按栏杆节点归属的 parts 和实际 part_count，预演返回 proposal')
        returns['check_collisions']=returns['collision_report']

