"""Only data. The standalone MCP process also loads these descriptors."""
FIELDS = {
    k:dict(type='integer',minimum=lo,maximum=hi,description=label)
    for k,lo,hi,label in [
        ('width',24,200,'宽度（米）'),('depth',24,200,'纵深（米）'),('buildings',0,30,'建筑数'),
        ('trees',0,160,'树木数'),('rocks',0,80,'岩石数'),('seed',0,2147483647,'固定随机种子')]}
FEATURES = dict(type='array',items=dict(type='string',enum=['bridge','arch','well','tower','stall']),
                description='桥、门、井、塔、摊。仅检索原生整件，空表表示都不要')
FIELDS.update(title=dict(type='string',maxLength=80),summary=dict(type='string',maxLength=1200),
              streetscape=dict(type='boolean',default=True,description='平地村落或集市有房有路时，安排地面、门前短路、路灯、绿化和远景。草台边和尾景可伸出主体区。设为 false 只出基础布局。'),
              theme=dict(type='string',enum=['village','market','camp','ruins']),
              water=dict(type='boolean',description='需要水体'),road=dict(type='boolean',description='铺原生石路'),
              region=dict(type='string',maxLength=20,description='优先选择描述含此地区的原生建筑'),
              nativeFeatures=FEATURES,customAssets=FEATURES,
              prompt=dict(type='string',maxLength=6000),assetPolicy=dict(type='string',enum=['native-only']),
              mode=dict(type='string',enum=['offline']),
              zones=dict(type='array',maxItems=8,items=dict(type='object',additionalProperties=False,
                    properties=dict(name=dict(type='string',maxLength=80),purpose=dict(type='string',maxLength=200)))))
PLAN = dict(idea=dict(type='string',maxLength=6000,description='场景描述，例如小型溪流村庄，3栋木屋，4棵树与石路'),
            options=dict(type='object',additionalProperties=False,description='仅生成草案和试改指令。默认追加，指定旧件才尝试替换。',
              properties=dict(plan=dict(type='object',additionalProperties=False,properties=FIELDS,description='覆盖草案部分字段，或回传完整 plan'),
                origin=dict(type='array',items=dict(type='number'),minItems=3,maxItems=3,description='布局中心，世界 XYZ 米，Z 为地面高'),
                replace_ids=dict(type='array',items=dict(type='string'),uniqueItems=True,description='仅替换列出的未改生成件。手改、锁定和挂接件保留'))))
TERRAIN = dict(path=dict(type='string',minLength=1,description='工坊内的 .gia、.zip 或纳西妲 .json 工程。只读地形，不导入同文件中的模型。'),
               options=dict(type='object',additionalProperties=False,description='可选分区读取，不改原地形文件。',
                            properties=dict(bounds=dict(type='array',minItems=4,maxItems=4,items=dict(type='number'),
                                description='按格心取工坊世界 XY 米，顺序 [最小X,最小Y,最大X,最大Y]。含下限，不含上限，便于拼接相邻区域。'))))
_VEC3=dict(type='array',minItems=3,maxItems=3,items=dict(type='number'))
_BRIEF=dict(type='object',additionalProperties=False,description='可选需求卡。填入后，先核对六个必答项，缺项则停止。',
    properties={k:dict(type='string',maxLength=3000) for k in
        ('idea','gameType','camera','theme','mechanics','scope','references','mustHave','mood','budget')})
_NODE=dict(type='object',additionalProperties=False,required=['id','assetId'],properties=dict(
    id=dict(type='string',minLength=1,maxLength=100),assetId=dict(type=['string','integer']),
    name=dict(type='string',maxLength=160),position=_VEC3,scale=_VEC3,rotation=_VEC3,
    visible=dict(type='boolean'),locked=dict(type='boolean'),collision=dict(type='boolean'),
    layer=dict(type='string',maxLength=80),color=dict(type=['string','null'])))
_DEFINITION=dict(type='object',required=['components'],additionalProperties=False,properties=dict(
    name=dict(type='string'),id=dict(type='string'),description=dict(type='string'),prompt=dict(type='string'),
    components=dict(type='array',minItems=1,maxItems=999,items=_NODE)))
_SCENE=dict(type='object',required=['schema','nodes'],additionalProperties=False,
    description='可选。外部设计的 starscene/1，Y 向上，米和角度。载入原生完整件，展开组合到世界坐标。上限 250 个顶层物件、800 个展开件。不会调用外部服务。',
    properties=dict(schema=dict(type='string',enum=['starscene/1']),name=dict(type='string',maxLength=120),
        design=dict(type=['object','null'],properties=dict(FIELDS,mode=dict(type='string',enum=['offline','ai']),
            workflowBrief=_BRIEF,notes=dict(type='array',items=dict(type='string'))),additionalProperties=False),
        nodes=dict(type='array',maxItems=250,items=_NODE),definitions=dict(type='object',maxProperties=300,additionalProperties=_DEFINITION),
        notes=dict(type='array',items=dict(type='string')),settings=dict(type='object',additionalProperties=False,
            properties={k:dict(type='number') for k in ('snap','rotateSnap','groundHeight')})))
PLAN['options']['properties'].update(brief=_BRIEF,scene=_SCENE,candidates=dict(type='boolean',default=False,
    description='返回按需求、设施和类别筛选的原生模型候选，dimensions 按星构顺序宽、高、深，单位米。'))
SCENE_RESULT = 'plan 是可改草案。notes 列缺项，counts 只计各层新件，protected 列受保护的替换对象，operations 给 batch 预演。平街另给 retained_counts 已占用的原有设计槽位数和 street_route，落稿后将其原样交给 route 测中线。先核对稿号与版号。传入 scene 时按原位置展开，复算须保留 options.scene。candidates 可选。'
TERRAIN_RESULT = 'summary 列格数和高度，notes 列近似与限制。operations 整批交给 batch 预演，保留关闭 GIA 导出的 edit，供 Blender 或 GLB 预览。'
GLB = dict(path=dict(type='string',minLength=1,description='新 .glb 文件名或工坊内允许的输出路径。已存在时自动另取文件名。'))
GLB_RESULT = 'path 为新 GLB，objects、meshes、materials、images 来自输出和对象计数，sha256 为文件指纹。仅导出当前可见几何与材质，包含地形，不写入游戏。'
STYLE = dict(path=dict(type='string',minLength=1,description='在工坊内另存离线 HTML，已有同名自动改名'),
             preset=dict(type='string',enum=['studio','daylight','sunset','night'],default='daylight',description='工作室、晴天、黄昏、夜晚'),
             mode=dict(type='string',enum=['wireframe','solid','material','rendered','toon'],default='toon',description='线框、实体、材质、渲染或纳西妲着色'),
             lookdev=dict(type='string',enum=['studio','bright','contrast'],default='studio',description='材质预览灯组，工作室、明亮或高对比'),
             color=dict(type='string',enum=['studio','object'],default='object',description='实体模式用单色或按物体着色'),
             xray=dict(type='boolean',default=False,description='线框透视'),
             cavity=dict(type='boolean',default=True,description='实体阴角增强'),
             view=dict(type='string',enum=['home','left','right','top','bottom','front','back','iso'],default='home',description='初始视角，使用星构与纳西妲网页坐标方向'),
             **{key:dict(type='boolean',default=True,description=name) for key,name in
                [('outline','轮廓线'),('bloom','泛光和光束'),('wind','植被风动'),('shadows','阴影')]})
STYLE_RESULT = '返回独立 HTML 的 path、sha256、对象和贴图数、初始光照与着色选项。notes 含缺失贴图说明。网页仅用于本机预览，不会自动打开或写入游戏。'
BRUSH = dict(mode=dict(type='string',enum=['raise','lower','flatten','slope','road','water','paint','erase'],default='raise',
                        description='抬高、挖低、平整、斜坡、道路、水面、涂色、擦除'),
             center=dict(type='array',items=dict(type='number'),minItems=2,maxItems=2,description='世界坐标 [X,Y] 米。圆心按地形格中心判定'),
             radius=dict(type='number',minimum=0,maximum=10000,default=5.,description='笔刷半径，米'),
             options=dict(type='object',additionalProperties=False,description='有多组地形时请指定 id。仅在现有地形的格子上刷。',
                         properties=dict(id=dict(type='string',minLength=1,description='一件可见地形的零件号'),
                                         step=dict(type='number',minimum=.01,maximum=1000,description='升降米数，斜坡为每 5 米的高差，默认 2.5 米'),
                                         height=dict(type='number',description='平整、斜坡中心或水面高度 Z，单位米'),
                                         color=dict(type='string',pattern='^#[0-9a-fA-F]{6}$',description='涂色用 #RRGGBB，默认 #83A557'),
                                         direction=dict(type='number',description='上坡方向，度。默认 0 朝 +X，90 朝 +Y'))))
BRUSH_RESULT='summary 列实际笔刷范围，operations 交给 batch 整批预演。采用后保留并暂藏旧组，新网格仅供预览，不写进 GIA。'
