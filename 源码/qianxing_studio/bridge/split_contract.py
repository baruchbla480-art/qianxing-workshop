"""拆件文件操作，独立 stdio 客户端只加载字段声明。"""
_ID=dict(type='integer',minimum=0,maximum=4294967295)
_IDS=dict(type='array',items=_ID,minItems=1,maxItems=16000,uniqueItems=True)
# openGil 的 prefab-id 和 object-id 是 uint64。大整数也允许传十进制串，防止 JSON 丢精度。
_ROOT=dict(type=['integer','string'],minimum=0,maximum=2**64-1,pattern='^[0-9]{1,20}$')
_COORD=dict(type='number',minimum=-3.4028234663852886e38,maximum=3.4028234663852886e38,default=0)
_NAME=dict(type='string',minLength=1)
_SPEC=dict(type='object',additionalProperties=False,required=['name'],properties=dict(
    name=_NAME,display_name=dict(_NAME,description='批量写入时省略则用 name'),x=_COORD,y=_COORD,
    rot_x=_COORD,rot_y=_COORD))
SPLIT=dict(path=dict(type='string',minLength=1,description='工坊里的 .gia 或 .gil 副本，不读取真实存档'),
    out=dict(type='string',minLength=1,description='另存路径，绝不覆盖'),
    preview_only=dict(type='boolean',default=True,description='默认仅预演，明确 false 才写新文件'),
    options=dict(type='object',additionalProperties=False,properties=dict(
        mode=dict(type='string',enum=['list','split','move','order','ungroup','rename','select','extract','to_gia','attachments','attachment_add'],
                  description='列件、拆出、跨根移动、改序、解组、改名、另选 GIA 根、提取 GIL 装饰、转 GIA。attachments 从 Head 和 LElbow 生成挂点。attachment_add 自填挂点，传 root、name、display_name 或 root、specs。挂点仅用于 GIA 和工作区独立 GIL 副本'),
        root=dict(_ROOT,description='源根或组的实际 GUID，挂点用预制件编号。仅 attachment_add 允许用十进制字符串传 64 位编号'),
        target=dict(_ROOT,description='目标根 GUID，挂点可指定一个实例，省略则更新指向该预制件的实例。文件内的预制件也会同步。仅 attachment_add 可用十进制串传 64 位编号'),
        ids=dict(_IDS,description='装饰 GUID 列表，解组用成员，select 或 to_gia 用根，extract 跨根也可传装饰号'),
        index=dict(_ID,description='已抽走所选行后的插入位置，从 0 起'),
        name=dict(_NAME,description='新名称，或 attachment_add 单个挂点的内部名称'),
        display_name=dict(_NAME,description='单个挂点必填的显示名'),
        pos_x=dict(_COORD,description='挂点位置 X'),pos_y=dict(_COORD,description='挂点位置 Y'),
        rot_x=dict(_COORD,description='挂点 X 角度'),rot_y=dict(_COORD,description='挂点 Y 角度'),
        specs=dict(type='array',items=_SPEC,minItems=1,description='批量添加挂点，不能混用单点字段。用 name、display_name、x、y、rot_x、rot_y'),
        collision=dict(type='boolean',description='提取时强制开关碰撞，省略保留原值'),
        remove_parent=dict(type='boolean',description='提取后检查可安全删除的空父件，默认保留'),
        offset=dict(_ID,description='列表起点，从 0 起，每页至多 100 个根。指定 root 查看其成员或装饰'),
        sha256=dict(type='string',pattern='^[0-9a-f]{64}$',description='可传列件或预演返回的 source_sha256 防止文件已变化'))))
RESULT='返回格式、源文件指纹、roots 和指定根的 rows。挂点返回 rows 的 name、display、x、y、rx、ry，details 含实例数和警告。改动先预演，正式另存时核对源指纹。成功另存返回 path、sha256。不能用于真实存档。'
