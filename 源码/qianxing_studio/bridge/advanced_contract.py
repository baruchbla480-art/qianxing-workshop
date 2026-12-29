"""独立的 MCP 客户端和 Blender 共用这份造型参数，不依赖 bpy 或 numpy。"""


def extend(form):
    form['description'] = form['description'].replace('每环等点数的三维 sections', '可不同点数的三维 sections')
    form['description'] += (
        ' loft 按 method 对应轮廓，保留原角点。slices 是每段插入截面数。closed 首尾接合，不加端盖。'
        ' sweep、tube 沿弧长扭转 twist 度，end_scale 缩放末端，up_hint 指定截面上方。'
        ' 也可用 slices 指定各段插入的截面数。省略时，单段扭转超过 90 度会自动加层，填 0 保留原路径点。'
        ' gear 的 helical_deg、profile_shift1 直接控制本轮斜齿和变位，profile_shift2、internal_ring 和 backlash 参与配对轴距。'
        ' joint 的 slot_axis 选穿孔方向，slot_offset 按横向和高度偏移，tilt 沿截面逆时针为正。')
    n = dict(type='number')
    pair = dict(type='array', items=n, minItems=2, maxItems=2)
    index = dict(type='integer', minimum=0, maximum=1024)
    factor = dict(type='integer', minimum=1, maximum=256)
    method = dict(type='string', enum=['direct','reindex','distance','fast_distance','tangent'])
    form['properties'].update(
        method=dict(oneOf=[method, dict(type='array',items=method)],description='逐段选择。direct 保留起点，reindex 消除错位，distance 全周最短连线，fast_distance 固定起点，tangent 用密环切边对齐'),
        sampling=dict(type='string',enum=['length','segment'],description='按边长或按边数补点。相切、距离和手定对应默认按原边等分，其余默认按边长'),
        refine=dict(oneOf=[factor,dict(type='array',items=factor,minItems=2)],description='各圈共用一个采样倍数，或按圈列出。相切、距离和手定对应的每段两端倍数须相同'),
        slices=dict(oneOf=[index,dict(type='array',items=index)],description='每段插入的截面数，可逐段指定'),
        closed=dict(type='boolean'),twist=n,up_hint=dict(type='array',items=n,minItems=3,maxItems=3),
        end_scale=dict(oneOf=[n,pair]),herringbone=dict(type='boolean',description='反向双斜齿，helical_deg 不能为零'),
        helical_steps=dict(type='integer',minimum=1,maximum=256,description='沿齿宽的分段数，人字齿为每半段'),
        piece=dict(type='string',enum=['both','mortise','tenon']),slot_axis=dict(type='string',enum=['X','Y','Z']),
        tilt=n,slot_offset=pair,slot_width=n,slot_height=n,pullout=dict(type='number',minimum=0,description='沿穿孔轴抽出榫头的米数'))
    _profiles(form)


def _profiles(form):
    form['description'] += (
        ' panel、shell、sweep、loft 和 lathe 可以给 corners，路径给 path_corners。'
        ' loft 的 split 可以手定异点对应，interpolation 选择平滑，caps 控制首末端。'
        ' panel 填 width、height、depth 和 fill 可生成门窗填充，面朝 -Y，Z 向上。'
        ' joint 可选 joiner=dovetail 或 assembly 挂接组合。所有尺寸用米，所有角度用度。')
    n = dict(type='number')
    text = dict(type='string')
    choice = lambda *names:dict(type='string',enum=list(names))
    multiple = lambda item:dict(oneOf=[item,dict(type='array',items=item)])
    vec = dict(type='array',minItems=3,maxItems=3,items=dict(oneOf=[n,text]))
    axes = choice('X','Y','Z')
    flag = dict(type='boolean')
    color = dict(type='string',pattern='^#[0-9a-fA-F]{6}$')
    idx = dict(type='integer',minimum=0,maximum=49999)
    count = dict(type='integer',minimum=0,maximum=100)
    measure = multiple(dict(type='number',minimum=0))
    corners = dict(type='object',additionalProperties=False,
        description='radius 圆角半径，cut 到角的切深，joint 沿边退让，width 斜边长，四选一。可按点给值，0 保持角点不动。',
        properties=dict(method=choice('circle','chamfer','smooth'),radius=measure,cut=measure,joint=measure,
            width=measure,k=multiple(dict(type='number',minimum=0,maximum=1)),segments=dict(type='integer',minimum=2,maximum=256)))
    target = dict(type='object',required=['to'],additionalProperties=False,
                  properties=dict(to=text,at=vec),description='目标用 bbox 或前面已生成的构件名，at 为包围盒内 0 至 1 的相对坐标。')
    attach = dict(target,properties=dict(target['properties'],own=vec))
    repeat = dict(type='object',required=['count'],additionalProperties=False,
        description='平移 count 个新件。step 给每步位移，或用 axis、fraction 给相对整体尺寸的总跨度。',
        properties=dict(count=dict(type='integer',minimum=1,maximum=512),step=vec,axis=axes,fraction=n))
    sample = dict(type='object',required=['id'],additionalProperties=False,
                  properties=dict(id=text,size=vec,position=vec,rotation=vec))
    primitive = choice('box','arch','panel','brace','gear','loft','sweep','tube','ring','round_panel','lathe','shell','stairs','surface_grid')
    member = dict(sample,required=['id','size'],properties=dict(sample['properties'],
            color=color,kind=primitive,options=dict(type='object'),attach=attach,axis=axes,
            between=dict(type='array',items=target,minItems=2,maxItems=2),repeat=repeat,
            mirror=dict(type='array',items=axes,maxItems=3,uniqueItems=True)))
    params = dict(type='object',maxProperties=16,additionalProperties=n)
    example = dict(type='object',required=['parameters','members'],additionalProperties=False,
        properties=dict(parameters=params,members=dict(type='array',items=sample,minItems=1,maxItems=128)))
    template = dict(type='object',required=['bounds','members'],additionalProperties=False,
        properties=dict(bounds=vec,parameters=params,members=dict(type='array',items=member,minItems=1,maxItems=512),
            relations=dict(type='array',items=dict(type='object',required=['target','factors'],
                properties=dict(target=text,offset=n,factors=params,max_error=n,value=n)))))
    instance = dict(type='object',additionalProperties=False,required=['id','macro'],
        properties=dict(id=text,macro=text,position=vec,rotation=vec,
            parameters=dict(type='object',additionalProperties=dict(oneOf=[n,text])),
            overrides=dict(type='object',additionalProperties=dict(type='object'))))
    learn = dict(type='object',required=['programs'],additionalProperties=False,
        description='从 3 至 64 份样本找最长、连续且能独立重用的构件片段。可逐份给 starts 消歧。未指定标尺时自动提炼尺寸。',
        properties=dict(name=text,min_members=dict(type='integer',minimum=1,maximum=64),
            starts=dict(type='array',items=idx),
            programs=dict(type='array',minItems=3,maxItems=64,items=dict(type='object',required=['members'],
                properties=dict(parameters=params,members=dict(type='array',items=member,minItems=1,maxItems=64))))))
    assembly = dict(type='object',required=['bounds'],additionalProperties=False,anyOf=[dict(required=['members']),dict(required=['discovery'])],
        description='按具名接点定位，between 随两端改变长度。可用至少三组同名样本拟合每个分量和一两个标尺之间的线性关系。返回 components 的位置与面段，relations 的系数和最大误差。',
        properties=dict(bounds=vec,parameters=params,members=dict(type='array',items=dict(oneOf=[member,instance]),minItems=1,maxItems=512),
            discovery=learn,macros=dict(type='object',additionalProperties=template,
                description='复用 mesh_read 返回的 construction.macros。在 members 里用 macro 名、parameters 和 overrides 配置每个新实例。'),
            examples=dict(type='array',items=example,minItems=3,maxItems=128),tolerance=dict(type='number',minimum=0,maximum=.1)))
    fill = dict(type='object',required=['type'],additionalProperties=False,
        description='沿用 BuildingTools 的分割数，count_x 为横切，count_y 为竖切。两向都为零或百叶数为零时保留整块底板。单件最多 50000 点和 50000 面。glass 生成凹入分格，材质颜色可设，未模拟透光。',
        properties=dict(type=choice('bars','panels','glass','louver'),color=color,
            panel_count_x=count,panel_count_y=count,panel_margin=n,panel_depth=n,panel_border_size=n,
            pane_count_x=count,pane_count_y=count,pane_margin=n,pane_depth=n,
            bar_count_x=count,bar_count_y=count,bar_width=n,bar_depth=n,
            louver_count=dict(type='integer',minimum=0,maximum=512),louver_margin=n,louver_depth=n,louver_border=n))
    form['properties'].update(
        corners=corners,path_corners=corners,interpolation=choice('linear','cubic'),tension=dict(type='number',minimum=0,maximum=1),
        split=dict(type='array',items=multiple(idx),description='逐段指定点数较少那一圈的分叉顶点序号。重复一次多接一个点。'),
        caps=dict(oneOf=[flag,dict(type='array',items=flag,minItems=2,maxItems=2)],
                  description='首末两端共用开关或分别指定。首尾闭合放样时不加端盖'),fill=fill,assembly=assembly,
        joiner=dict(type='string',enum=['dovetail'],description='width 为燕尾槽底宽，height 为槽深，slide 为滑长。选 angle 或 slope 控制斜面，选 taper 或 back_width 控制收分。'),
        slide=n,slope=n,taper=n,back_width=n,chamfer=n,extra=n,entry_slot_length=n,round=flag)

