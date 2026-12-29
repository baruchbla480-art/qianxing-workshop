"""建模动作的参数和返回值。由服务进程和 Blender 同时读取，不启动插件。"""
if __package__:
    from .contracts import T,V,O,B,I,N,ID,IDS,A
else:
    from contracts import T,V,O,B,I,N,ID,IDS,A

def _enum(labels,**kw):
    return dict(T,enum=labels.split(),**kw)

def _obj(**fields):
    return dict(O,properties=fields)

def _array(value,**kw):
    return dict(A,items=value,**kw)

def _choice(*schemas,**kw):
    return dict(oneOf=list(schemas),**kw)

def extend(extra,required,returns=None):
    if returns is None:returns={}
    def add(actions,schema,answer,need=()):
        for action in actions.split():
            extra[action]=schema.copy()
            if need:required[action]=list(need)
            returns[action]=answer

    # 选择缺省时沿用当前 Blender 选中项。涉及多件时主动带 ids 避免选错。
    ids=dict(id=T,ids=dict(IDS,uniqueItems=True,description='一次明确指定多个零件，省略时取 id 或当前选择'))
    owner=dict(id=T,owner=T,direct=dict(B,description='有子件时就地操作这个父件。默认沿层级找组根'))
    name=dict(T,minLength=1,description='Blender 名称不超过 63 个 UTF-8 字节')
    static=dict(dynamic=B,is_static=dict(B,description='和 dynamic 二选一，同时指定时必须互为反值'))
    host=dict(N,exclusiveMinimum=0,maximum=50)
    size=_choice(host,dict(V,items=host),description='空根倍率，三轴相同且为正数，最大 50')
    root=dict(name=name,root_kind=_enum('EMPTY OBJECT'),root_uid=dict(type=['string','null'],description='用 OBJECT 时指定组内等比缩放的原件'),
              size=size,root_size=size,anchor=_enum('BASE CUSTOM CURSOR',description='底部中心、自定义或场景光标'),
              position=V,rotation=V,**static)
    new=dict(**ids,**root,new_id=T)
    add('group split_group',new,'id 为新组，root 是根件，members 为成员，created 为新件')
    add('combine',dict(new,ids=dict(IDS,minItems=2,description='至少两个顶层组或零件')),'id、root 和 members 标识嵌套后的组合')
    add('set_root root_cursor',dict(**owner,**root),'owner 和 root 标识控制件与实际根。root_cursor 强制采用光标处的空根')
    add('group_static',dict(**owner,**static),'返回 owner 与最终 is_static')
    add('ungroup',dict(**owner,member_ids=dict(IDS,description='仅拆出所列直接子件，省略则整组拆开')),'freed 列出独立件，removed 为移除的空根或空值')
    add('reparent',dict(**ids,parent=dict(type=['string','null'],description='目标父件或 null，别名 to'),to={'type':['string','null']}),'moved 列出已换父件的对象，owner 为新父件')
    add('attach',dict(ids=dict(IDS,minItems=2,description='首件是父件，其后为要挂上的子件')),'moved、owner 和变更记录')
    add('detach',ids,'moved 列出脱离父件的独立物件')
    add('order_children',dict(**ids,parent=T,indices=_array(dict(I,minimum=0),minItems=1,description='同一父件下的直接子件序号，与 ids 二选一'),
        target_index=dict(N,description='移出所选条目后插入的位置，向下取整，从 0 开始'),index=N),'order 是重排后的实际顺序，start 是插入序号')
    add('rename_parts',dict(**ids,name=dict(name,description='支持 {i} 编号与 {old} 原名'),start=I),'names 将各零件号对应到新名称',['name'])
    add('copy_appearance',dict(**ids,source=dict(T,description='取外观、碰撞及攀爬属性的原件，省略取活动件')),'source 与 targets 列出来源和接收件')
    repeat=dict(**ids,whole_group=dict(B,default=True),offset=V,rotation=V,pivot=V)
    count=dict(I,minimum=2,description='含原件的总份数，整稿复制后最多 16000 件')
    add('group_copy',repeat,'copies 每份按原件号列出新件，created 是新增列表')
    add('group_array',dict(**repeat,count=count),'copies 是每步的原件与新件映射，created 是全部新增件')
    axes=_choice(dict(T,pattern='^[XYZxyz]+$'),_array(B,minItems=3,maxItems=3),description='镜像轴串或按 XYZ 三个开关')
    add('group_mirror',dict(**repeat,axis=axes,axes=axes,mirror_object=dict(T,description='用指定物体的局部坐标镜像，省略以 pivot 为中心')),
        'copies 按原件号列出镜像的新件，created 是新增列表')
    adjusted=dict(N,minimum=.000001)
    output=_obj(unit_scale=adjusted,scale=dict(V,items=adjusted),pivot=V,rotation=V)
    add('output_transform',dict(**ids,selected=B,output=dict(output,description='只影响输出。先移除支点，再缩放、旋转。参数也可直接放在外层'),**output['properties']),
        'owners 列出受影响组，output 为实际存下的输出变换')
    add('mesh_copy',ids,'created 是应用修改器后的独立网格，原件保留，新件默认不导出')
    factor=dict(N,minimum=.001,maximum=10000)
    ground=dict(N,minimum=-1e6,maximum=1e6)
    add('transform_nodes',dict(id=T,ids=dict(IDS,maxItems=500),nodeIds=dict(IDS,maxItems=500),sceneId=T,
        translate=V,rotate=V,pivot=V,scale=_choice(factor,dict(V,items=factor)),groundZ=ground,groundY=ground,ground_y=ground,
        alignToGround=B,align_to_ground=B,array=dict(_obj(count=dict(I,minimum=1,description='要新增的份数，不含原件'),
        stepPosition=V,stepRotation=V),additionalProperties=False)),'targets 指明目标，pivot 为实际支点，updatedIds、addedIds 分别列出变更和新增件')
    add('group_selection',dict(enabled=dict(B,description='是否点选一件就选整组。省略时切换')),'enabled 为当前点选整组状态')
    add('select_root select_group',owner,'owner、active 和 skipped 分别表示组、当前件和因隐藏等原因跳过的零件')
    add('group_info',owner,'groups 列出该组的根、成员、直接子件、位置、倍率和输出变换')
    add('groups',{},'groups 列出全部顶层组，含 root、root_kind、members 和 children')
    add('output_preview',dict(hide=B,output=output),'显示时有 count、changed、reused、removed，hide 为真时关闭临时显示')
    add('root_preview',dict(hide=B),'显示或关闭当前组根辅助线并报告数量')

    fields=_array(_enum('all transform size appearance material delete topology params position rotation color structure style group geometry'))
    linked_copy=dict(**repeat,count=count,exceptions=fields)
    add('linked_copy',linked_copy,'family 标识联动关系，instances 和 copies 可逐件反查')
    add('variant_copy',dict(**linked_copy,variant=dict(T,minLength=1,maxLength=100)),'family、instances 和 copies 标识变体与来源')
    selection=dict(**ids,whole_group=B)
    add('linked_exception',dict(**selection,fields=dict(fields,minItems=1),enabled=dict(B,default=True,description='false 取消选定例外')),'返回受影响的 ids 和 changes，可用 link_report 核对',['fields'])
    add('unlink_parts linked_split',selection,'变更列表与 ids。另组至少需要同一联动组的两份实例')
    add('link_report',selection,'links 列出 family、member、instance、offset、variant 和 exceptions')
    add('copy_parameters',dict(**ids,source=T,source_uid=T,fields=_array(dict(T,pattern=r'^(geometry|params(?:\..+)?|appearance|color|material_slot|collision|climbable|is_static|size|model_visible)$'),
        minItems=1,description='source 为来源。geometry 只能单独传，要求同拓扑并强制预演，其余字段可组合')),
        '传形状时返回 proposal，保留接收件自身材质和修改器。其他设置返回 source 及变更')
    add('remember_parts',ids,'记录重算基准，返回 ids、revision 和变更列表')
    decisions=dict(O,additionalProperties=dict(O,additionalProperties=_enum('current proposal')),description='仅本人可按零件号和属性路径处理冲突')
    updates=_array(dict(_obj(cmd=_enum('edit delete'),**extra.get('edit',dict(id=T))),required=['id'],
        description='只允许改属性或删除，不能变更锁、关系和状态'),minItems=1)
    add('regenerate',dict(operations=updates,updates=updates,keep_locked=dict(B,default=True),decisions=decisions),
        'operations 为待重算列表，别名 updates。返回 requested、neighbors、preserved 和 interfaces，有冲突则返回 conflicts')
    add('connect_sockets',dict(id=T,port=T,other=T,other_port=T,auto_align=dict(B,description='两侧 anchors 均有局部 normal 时使法线相对，up 指局部上方向'),
        spin=dict(N,description='按接入件对齐后的法线旋转，度，非零时自动对齐'),gap=dict(N,description='沿第一件法线保留的间隙，米，负值为插入')),
        '将 other 对齐第一个接口，返回 interfaces、gap 和残差 error_mm',['id','port','other','other_port'])
    add('disconnect_socket',dict(id=T,port=T),'断开双向连接，返回剩余 interfaces',['id','port'])
    add('inspect_sockets',{},'ports 列出全部接口，interfaces 为成对关系及误差毫米')

    binding=dict(_obj(id=T,field=dict(T,pattern=r'^(position|rotation|scale)\.[012]$'),
        factor=dict(N,default=1),bias=dict(N,description='默认使当前值对应绑定前的手搭值')),required=['id','field'])
    parameter=dict(_obj(default=N,min=N,max=N,integer=B,bindings=_array(binding,minItems=1)),required=['default','bindings'])
    add('capture_assembly',dict(**ids,descendants=dict(B,default=True),name=dict(T,minLength=1,maxLength=100),definition=T,
        parameters=dict(O,additionalProperties=parameter,description='宽深高以外的自定义参数。目标值等于参数乘 factor 加 bias'),
        description=T,classification=O,pivot=V),'definition 是配方号，recipe 含尺寸、接口、参数和保护属性',['name'])
    pose=dict(id=T,name=T,position=V,rotation=V,scale=V,group=T)
    params=dict(O,description='参数名到数值或控件分量。按配方声明的单位、选项和范围传入')
    add('place_assembly',dict(**pose,definition=T,params=params,alignToGround=B,groundY=dict(N,description='兼容名称，Blender 世界地面 Z 高度')),
        'root 为实例号，members 将原件号对应到放置后的新件',['definition'])
    add('adjust_assembly',dict(id=T,params=params,reset=dict(B,default=False,description='按初始尺寸试复位所选实例，保留手改和锁'),decisions=decisions),'root、params、created、updated、locked 和 linked_instances，冲突时返回 conflicts',['id','params'])
    add('list_assemblies',{},'definitions 按配方号列出来源、尺寸、连接、参数、支点和保护属性')
    add('own_component',dict(id=T,source=T,fit=_enum('bounds source world',description='贴合目标外框、保持来源尺寸或保留世界位置')),
        'target、source 和 conversion_required 指明来源及是否需要转件',['id','source'])

    ratio=dict(N,minimum=0,maximum=1)
    vector=_array(ratio,minItems=3,maxItems=3)
    axis=_choice(vector,dict(_obj(shape=T,at=vector,includeChildren=B),required=['at'],additionalProperties=False))
    rgb=dict(T,pattern='^#[0-9a-fA-F]{6}$')
    controls=dict(params=params,pose=_choice(ratio,dict(O,additionalProperties=ratio),description='开合比例或按关节号指定，用 * 设置默认。与 time 二选一'),
        time=dict(N,minimum=0,description='动作时间，秒'),pivots=dict(O,additionalProperties=axis),
        labels=dict(O,additionalProperties=T),colors=dict(O,additionalProperties=rgb),space=dict(V,items=dict(N,exclusiveMinimum=0)),
        budget=dict(I,minimum=0),mount=B)
    for key in controls.keys()-{'params'}:
        controls[key]=_choice(controls[key],dict(type='null'),description='null 清除此项已有设置')
    path=dict(T,description='受允许目录内的 JSON 文件路径')
    define=dict(definition=dict(T,description='已有配方号，或登记新配方时使用的新名称'),
                recipe=dict(O,description='纯数据对象，先用 recipe_schema 获取格式。与 path 二选一'),path=path,
                controls=dict(O,description='向量控件名到控件定义，bind 指定参数名列表'))
    source=dict(id=dict(T,description='填实例或其中一个部件的编号'),**define)
    add('define_recipe',define,'definition 为登记号，validation 含配方诊断')
    add('make_recipe',dict(**define,**pose,**controls,preset=T),'root、members、params、shape_count、mesh_count、light_count 及实际尺寸 dimensions')
    add('adjust_recipe pose_recipe',dict(id=T,**controls,decisions=decisions),
        'pose_recipe 需 pose 或 time。返回 root、params、pivots、timeline、dimensions 和变更，冲突时返回 conflicts',['id'])
    add('inspect_recipe',dict(**source,full=B),'返回控件、材质槽、参数组和安装面。指定实例时附实际部件与尺寸，full 时带完整数据')
    add('list_recipes',{},'definitions 按配方号列出名称、参数控件、表面和安装方式')
    add('check_recipe',dict(**source,**controls),'valid 表示本次求值结论，diagnostics 和 needs 给出问题和需求')
    add('recipe_limit',dict(**source,**controls,parameter=T),'parameters 列出各项可行值与按步长检查的上限')
    add('recipe_schema',{},'返回配方源格式、字段及约束')
    add('preset_recipe',dict(id=T,definition=T,action=_enum('save load remove read write'),name=T,path=path,replace=B,decisions=decisions),
        'save、load、remove 使用实例 id 和 name，read 使用 id 和 path，write 返回 path，其他操作返回参数组或调整报告',['action'])
    add('place_on_surface',dict(id=T,surface=T,item=T,offset=_array(N,minItems=2,maxItems=2,description='台面局部 u、v 偏移')),
        'root、placed、surface 和 translation 为实际落位结果，摆件投影超出台面则拒绝',['id','surface','item'])
    add('mount_recipe',dict(id=T,position=V,normal=dict(V,description='安装面朝外的非零法线')),'root、reference 和安装后位置 position',['id'])
    add('write_recipe',dict(id=T,definition=T,path=path),'path 为保存的配方 JSON 路径',['path'])

    positive=dict(N,exclusiveMinimum=0)
    add('frame',dict(id=T,name=name,group=T,color=rgb,position=V,label=T,parent=T,role=T,
        width=positive,height=positive,depth=dict(positive,description='压扁后的两面间距，默认 0.01 米'),
        shape=_enum('窗框 牌框 地面框 矩形框 圆环 椭圆环 ring ellipse frame',description='圆环要求宽高相等，地面框固定为 XZ'),
        plane=_enum('XY XZ YZ',description='此参数使用游戏 Y 朝上的平面名称，位置仍为 Blender XYZ')),
        '返回线框零件 id、revision 和变更',['width','height'])
    add('calibration',dict(position=V),'返回 created 与 calibration_form，正式执行另建回填表。记录初始为未实测')
