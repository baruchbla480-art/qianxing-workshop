"""由 MCP 和 Blender 共用。无 bpy 依赖。"""
def extend(extra, required, returns):
    text = dict(type='string',minLength=1)
    vec = dict(type='array',items=dict(type='number'),minItems=3,maxItems=3)
    ids = dict(type='array',items=text,minItems=1,uniqueItems=True)
    item = dict(type='object',additionalProperties=False,required=['name','ids'],
                properties=dict(name=text,ids=ids,pivot=vec,role=text,description=dict(type='string')))
    items = dict(type='array',items=item,minItems=1,maxItems=128)
    joint = dict(type='object',additionalProperties=False,required=['first','second','axis'],
                 properties=dict(first=ids,second=ids,axis=dict(type='string',enum=list('XYZ')),label=text,
                                 inset=dict(type='number',minimum=0,maximum=.49,default=0)))
    def length(label,lo,hi,default):
        return dict(type='number',minimum=lo,maximum=hi,default=default,description=label)
    colors = {k:dict(type='string',pattern='^#[0-9a-fA-F]{6}$') for k in ('body','base','trim','edge','inset','dark')}
    extra['wall_kit'] = dict(name=text,prefix=dict(type='string',pattern='^[a-zA-Z][a-zA-Z0-9_-]{0,24}$'),
        style=dict(type='string',enum=['plain','ornate'],default='plain',description='素墙，或保留菱花装饰的旧式样'),
        frame=dict(type='string',enum=['tile','plain'],description='原生板默认 tile。门垛、过梁、收边按整墙的原图比例裁取，plain 为素面，不指定原生板时使用素面'),
        cap=dict(type='boolean',default=False,description='素墙加简单压顶，计入总高'),
        skirting=dict(type='boolean',default=False,description='素墙加踢脚，门洞下方留空'),
        width=length('直墙和门洞模块总宽，米',.3,20,2.4),
        height=length('总高度，米。菱花墙省略时沿用 1.65',.3,12,2.8),
        depth=length('接口厚，米。菱花墙省略时沿用 0.32',.05,3,.16),
        door_width=dict(type='number',minimum=.05,description='净开口宽度，默认总宽的 75%，两边各留至少 2 厘米'),
        door_height=dict(type='number',minimum=.05,description='净开口高度，默认取 0.8 倍墙高和 2.4 米中的较小值，须留出门楣'),
        origin=vec,assetId=dict(type=['string','integer'],description='原生实心墙板，局部 X 宽 Y 厚 Z 高。与 brick 二选一'),
        brick=dict(type='array',items=dict(type='number',minimum=.02,maximum=10),minItems=2,maxItems=2,
                   description='可选实体砖的横纵步长，米。按净饰面排整格，素墙扣除踢脚和压顶，菱花墙取中间 60%'),
        palette=dict(type='object',additionalProperties=False,properties=colors))
    extra['capture_kit'] = dict(name=text,items=items)
    extra['tile_profile'] = dict(id=text,side=dict(type='string',enum=['-X','+X','-Y','+Y','-Z','+Z'],default='-Y'),
                                 polarity=dict(type='string',enum=['dark','light'],default='dark'))
    extra['kit_seams'] = dict(joints=dict(type='array',items=joint,minItems=1,maxItems=128),
                              tolerance_mm=length('表面缝隙和重叠各自允许的毫米数',0,50,.5))
    extra['kit_sheet'] = dict(name=text,items=dict(items,maxItems=18),overview=ids,path=text,
                              samples=dict(type='integer',minimum=1,maximum=128,default=8),view=extra['look']['view'])
    extra['export_kit'] = {k:extra['export_prefabs'][k] for k in
                          ('directory','quality','part_quality','host_scale','accept_loss','loss_token')}
    extra['export_kit'].update(groups=dict(ids,maxItems=128),preview_only=dict(type='boolean',default=True))
    required.update(capture_kit=['name','items'],tile_profile=['id'],kit_seams=['joints'],kit_sheet=['items'],
                    export_kit=['groups'])
    returns.update(wall_kit='只出方案。直墙、外转角、内转角、门洞、收边共五件原型。operations 给 batch 预演，落稿后 items 登记或拍图，overview 看拼法，joints 量缝，groups 分件输出，panel 量原生砖距，interfaces 列实际底部接点和朝向，opening 给净空，notes 说明对纹限制',
        capture_kit='整组加入当前工程配方，definitions 为各项，preview_only 仅生成提案',
        tile_profile='两轴上明暗分缝的中心、宽度和间距，单位毫米。未认出周期时 pitch_mm 为空',
        kit_seams='沿接头正轴在两组实体间抽样，joints 列漏测、最大缝和最大重叠。inset 为横向两端各内缩的比例',
        kit_sheet='picture 为按顺序排版的实物图册，views 为各自机位和件数',
        export_kit='默认预览。指定 preview_only=false 新建文件，files、readback 逐文件对应，checked 不代表游戏通过')
