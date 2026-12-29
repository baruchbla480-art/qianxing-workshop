"""本机工坊 MCP。纳西妲 59216889c06b backend/mcp_server.py（GPL-3.0）。
沿用其工具参数、提示词、JSON-RPC 帧、协议协商与自检，传输改为工坊本机认证连接。
"""
import argparse
import codecs
import json
import math
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import threading
import time
if __package__:
    from . import client,parameters
    from .guide import FIELDS,STAGES,instructions
else:
    from pathlib import Path
    sys.path.insert(0,str(Path(__file__).resolve().parent))
    import client,parameters
    from guide import FIELDS,STAGES,instructions

TOOL="QianxingWorkshop"
VERSION="2.6.0"
ROOT=Path(__file__).resolve().parent
VERSIONS=('2024-11-05','2025-03-26','2025-06-18','2025-11-25')
WORKFLOW_INSTRUCTIONS=instructions()

TOOLS=[
 dict(name='level_design_guide',description='新建关卡或重新规划时首先调用：传入已知需求，取得下一轮关键问题，九阶段产出与AI协作规范。先需求分析/概念拆解，再二维平面，用户确认平面后才写入场景。局部修改沿用已有上下文。这是只读指导，不会改工程或自动确认阶段。',inputSchema=dict(type='object',properties=dict(brief=dict(type='object',properties={key:dict(type='string',maxLength=3000,description=label) for key,label,_,_ in FIELDS}),stage=dict(type='string',enum=[s['id'] for s in STAGES],default='brief')))),
 dict(name='catalog_search',description='搜索本机千星模型（多词优先 AND 精确匹配，支持按名称，描述 desc，地区风格，尺寸区间与分类筛选，返回 totalMatched 支持分页），ready=true 仅返回已绑定模板编号的资产。优先选择 primitive 为空的现成完整原生模型，保留原材质。',inputSchema=dict(type='object',properties=dict(
     query=dict(type='string',description='关键词，多词空格分隔优先全匹配'),
     category=dict(type='string',description='官方分类或标签'),
     style=dict(type='string',description='地区或主题风格，如蒙德，璃月，稻妻，须弥，枫丹，纳塔'),
     ready=dict(type='boolean',default=True),
     excludePrimitives=dict(type='boolean',default=False,description='为 true 时排除基础几何体基元'),
     minSize=dict(type='number',minimum=0,maximum=10000,description='模型最大边长下限（米）'),
     maxSize=dict(type='number',minimum=0,maximum=10000,description='模型最大边长上限（米）'),
     sort=dict(type='string',enum=['relevance','size_desc','size_asc','name'],default='relevance'),
     limit=dict(type='integer',minimum=1,maximum=100,default=30),
     offset=dict(type='integer',minimum=0,maximum=10000,default=0),
 ))),
 dict(name='scene_get',description='读取工程和 revision。大场景建议传 includeNodes=false 仅取元信息，再用 scene_query 按区域/图层分页检索节点。Blender 世界坐标 Z-UP，角度制，Rz*Ry*Rx。',inputSchema=dict(type='object',properties=dict(
     sceneId=dict(type='string',description='指定场景标签 ID，省略则读当前活动标签'),
     includeNodes=dict(type='boolean',default=True,description='为 false 时省略 nodes 列表以节省上下文'),
     includeDefinitions=dict(type='boolean',default=True,description='为 false 时省略 definitions 以节省上下文'),
 ))),
 dict(name='scene_replace',description='把完整 qianxing/1 工程写入 Blender，旧 nahidagia/1 的 Y 向上坐标会自动转换，必须带上 scene_get 的 revision 防止覆盖其他端修改。只放置目录中的资产，默认使用现成完整原生模型，没有匹配资源时记录缺项，不得自动白模兜底。definitions 是工程编辑分组，GIA 导出时展开为独立静态单位，不创建动态父实体。',inputSchema=dict(type='object',properties=dict(project=dict(type='object',required=['schema','nodes'],properties=dict(schema=dict(type='string',enum=['qianxing/1','nahidagia/1']),nodes=dict(type='array'))),revision=dict(type='integer'),sceneId=dict(type='string')),required=['project','revision'])),
 dict(name='scene_export',description='严格检查并导出当前固定布景 GIA，默认每个原生模型为独立静态单位，无动态父实体和父级缩放补偿。返回本机 GIA 路径与回读检查结果。未绑定模板编号的物件将报错，游戏实际导入和负载需在千星编辑器确认。',inputSchema=dict(type='object',properties=dict(antiZFight=dict(type='boolean',default=False,description='仅调整输出副本，返回冲突面、坐标及修正前后结果。')))),
 dict(name='asset_recipes',description='先查找现成完整原生模型，返回 asset.nativeModel=true 时直接引用 asset.id。仅无匹配资源且用户明确允许基元补充时，才传 allowPrimitives=true 返回组合定义。组件数不是游戏官方负载值。',inputSchema=dict(type='object',properties=dict(idea=dict(type='string'),allowPrimitives=dict(type='boolean',default=False)),required=['idea'])),
]
def tool(name, description, properties, required=()):
    return dict(name=name, description=description, inputSchema=dict(type='object', properties=properties, required=list(required)))

VEC3 = dict(type='array',items=dict(type='number'),minItems=3,maxItems=3)
APPEARANCE_FIELDS = dict(
    color=dict(type=['string','null'],pattern='^#[0-9a-fA-F]{6}$',description='基元自定义颜色 #RRGGBB（传 null 清除）'),
    tint=dict(type=['string','null'],pattern='^#[0-9a-fA-F]{6}$',description='原生模型自定义着色 #RRGGBB（传 null 清除）'),
    opacity=dict(type='number',minimum=0,maximum=100,description='显色强度百分比 0-100'),
    colorOverrideDecorations=dict(type='boolean',description='覆盖装饰物颜色 (f2)'),
    colorMode=dict(type='string',enum=['override','multiply'],description='颜色叠加模式 (f6)：override=覆盖(6700), multiply=正片叠底(6701)'),
    customMaterialEnabled=dict(type='boolean',description='启用自定义填充材质 (f7)'),
    materialOverrideDecorations=dict(type='boolean',description='覆盖装饰物材质 (f8)'),
    fillMaterial=dict(type=['integer','null'],minimum=1,maximum=4294967295,description='填充材质枚举 (f9)：6710=冰材质, 6711=石化材质'),
    customFinishEnabled=dict(type='boolean',description='启用自定义材质质感 (f12)'),
    finishOverrideDecorations=dict(type='boolean',description='覆盖装饰物材质质感 (f13)'),
    finishMode=dict(type='string',enum=['override','add'],description='材质质感生效类型 (f14)：override=覆盖(6720), add=叠加(6721)'),
    metallic=dict(type='number',minimum=0,maximum=100,description='金属度百分比 0-100 (f10，对应游戏 UI 0.00-1.00)'),
    smoothness=dict(type='number',minimum=0,maximum=100,description='平滑度百分比 0-100 (f11，对应游戏 UI 0.00-1.00)'),
)
DECORATION_FIELDS = dict(
    id=dict(type='string'),assetId=dict(type='string'),name=dict(type='string'),
    position=VEC3,rotation=VEC3,scale=VEC3,visible=dict(type='boolean'),
    collision=dict(type='boolean'),climb=dict(type='boolean'),
    **APPEARANCE_FIELDS,
)
NODE_FIELDS = dict(
    id=dict(type='string'),assetId=dict(type='string'),name=dict(type='string'),
    position=VEC3,rotation=VEC3,scale=VEC3,visible=dict(type='boolean'),
    locked=dict(type='boolean'),layer=dict(type='string'),
    collision=dict(type='boolean'),climb=dict(type='boolean'),
    modelVisible=dict(type=['boolean','null'],description='游戏内模型是否可见（false=隐形但保留实体与碰撞，如空气墙）'),
    alignToGround=dict(type='boolean',description='为 true 时根据模型包围盒脚底偏移自动将底部对齐到地面高度（不持久化）'),
    groundY=dict(type='number',minimum=-1000000,maximum=1000000,description='配合 alignToGround 使用的目标地面高度，省略则取工程 groundHeight'),
    **APPEARANCE_FIELDS,
    decorations=dict(
        type=['array','null'],maxItems=999,
        description='挂接在该实体下的原生装饰物列表（局部 TRS + 独立外观，传 [] 或 null 清除）',
        items=dict(type='object',properties=DECORATION_FIELDS,required=['id','assetId'],additionalProperties=False),
    ),
)
PATCH_DECORATION_ITEM = dict(
    type='object',
    required=['nodeId'],
    additionalProperties=False,
    properties=dict(
        nodeId=dict(type='string',description='宿主节点 ID'),
        add=dict(type='array',items=dict(type='object',properties=DECORATION_FIELDS,required=['assetId'],additionalProperties=False)),
        update=dict(type='array',items=dict(type='object',properties=DECORATION_FIELDS,required=['id'],additionalProperties=False)),
        remove=dict(type='array',items=dict(type='string')),
    ),
)
PATCH_FIELDS = dict(
    name=dict(type='string'), design=dict(type=['object','null']),
    settings=dict(type='object',properties=dict(
        snap=dict(type='number',minimum=0,maximum=100),rotateSnap=dict(type='number',minimum=1,maximum=180),
        groundHeight=dict(type='number',minimum=-1000000,maximum=1000000),
        atmosphere=dict(type='string',enum=['studio','daylight','sunset','night']),
        lampGlow=dict(type='boolean'),grid=dict(type='boolean')),additionalProperties=False),
    upsertDefinitions=dict(type='object',additionalProperties=dict(type='object',required=['components'],
        properties=dict(components=dict(type='array',minItems=1,maxItems=999,items=dict(type='object',required=['id','assetId'],properties=NODE_FIELDS))))),
    removeDefinitions=dict(type='array',items=dict(type='string')),removeNodes=dict(type='array',items=dict(type='string')),
    addNodes=dict(type='array',items=dict(type='object',properties=NODE_FIELDS,required=['assetId'])),
    updateNodes=dict(type='array',items=dict(type='object',properties=NODE_FIELDS,required=['id'],additionalProperties=False)),
    patchDecorations=dict(type='array',items=PATCH_DECORATION_ITEM,description='对指定节点的装饰物进行增量增删改，无需重写整个 decorations 数组'))
VIEW_TARGET = dict(sceneId=dict(type='string'),revision=dict(type='integer'))
VIEW_FRAMING = dict(
    mode=dict(type='string',enum=['wireframe','solid','material','rendered','toon']),
    shadows=dict(type='boolean'),outline=dict(type='boolean'),
    selectIds=dict(type='array',maxItems=100,items=dict(type='string')),
    frame=dict(type='string',enum=['all','selection']),
    view=dict(type='string',enum=['top','bottom','front','back','left','right','iso']),
    position=VEC3,target=VEC3,
)
SCREEN_POINT = dict(x=dict(type='number',minimum=0,maximum=1,description='从左向右，0-1'),
                    y=dict(type='number',minimum=0,maximum=1,description='从上向下，0-1'))
VIEWPORT_TOOLS = [
    tool('viewport_get','读取可见编辑器的镜头，选中 ID，着色和光照状态。视口工具可传 sceneId 和 revision 锁定活动场景。',VIEW_TARGET),
    tool('viewport_set','调整视口和选择。selectIds 传空数组清除选择。可先 frame 再切 view，或单独给 position 和 target 精确取景。toon 为工作室卡通着色预览。',dict(**VIEW_TARGET,**VIEW_FRAMING)),
    tool('viewport_capture','获取当前三维画面 PNG 和镜头信息。支持直接传入 view、frame、position、target、mode、selectIds 一次完成取景与截图。rendered 或 toon 可传 atmosphere 临时试光，仅该张图生效。',dict(
        **VIEW_TARGET,**VIEW_FRAMING,atmosphere=PATCH_FIELDS['settings']['properties']['atmosphere'],
        maxEdge=dict(type='integer',minimum=256,maximum=1600,default=1280))),
    tool('viewport_pick','按截图的 seq、sessionId 和归一化坐标拾取可见物件，返回节点，世界坐标，表面法线和能否站立。未命中时可指定 fallbackToGround 使用地面。',dict(**VIEW_TARGET,**SCREEN_POINT),['x','y']),
]
VIEWPORT_NAMES = {entry['name'] for entry in VIEWPORT_TOOLS}
TOOLS.extend([
    tool('editor_status','检查服务，素材库，最近历史版本和工程摘要，服务离线时返回启动提示。',{}),
    tool('catalog_inspect','按资产或模板编号核对原生模型的尺寸，boundsCenter，footOffsetY，材质类型，三角面与预览修正。传 includeThumbnails=true 可附带官方缩略图（最多 6 张）。',
         dict(assetIds=dict(type='array', minItems=1, maxItems=50, items=dict(type=['integer','string'])),
              assetId=dict(type=['string','integer']),
              includeThumbnails=dict(type='boolean',default=False,description='为 true 时附带官方 WebP 缩略图供多模态 AI 直接查看'))),
    tool('scene_query','按图层，名称，assetId 或空间包围盒分页查询场景节点，适合大场景低上下文开销检索。',dict(
        sceneId=dict(type='string'),
        query=dict(type='string',description='按节点 ID，名称，assetId 或图层模糊筛选'),
        layer=dict(type='string'),
        assetId=dict(type='string'),
        visibleOnly=dict(type='boolean',default=False),
        bounds=dict(type='object',required=['min','max'],additionalProperties=False,
                    properties=dict(min=VEC3,max=VEC3),description='空间范围筛选（节点坐标落在 min 到 max 内）'),
        fields=dict(type='string',enum=['summary','full'],default='summary'),
        limit=dict(type='integer',minimum=1,maximum=200,default=50),
        offset=dict(type='integer',minimum=0,maximum=100000,default=0),
    )),
    tool('scene_manage','管理多标签场景工作区：列出标签，新建草稿标签，切换活动标签或关闭标签。',dict(
        action=dict(type='string',enum=['list','open','activate','close']),
        sceneId=dict(type='string',description='activate 或 close 时的目标场景 ID'),
        name=dict(type='string',description='open 时的新场景名称'),
        activate=dict(type='boolean',default=True,description='open 时是否立即激活该标签'),
    ),['action']),
    tool('scene_patch','使用 scene_get 的 revision，原子地增删改节点，装饰物，组合，设置和工程需求。addNodes/updateNodes 支持 alignToGround=true 自动对齐地面。修改字段全部放在 ops 内，或全部放在顶层。',
         dict(revision=dict(type='integer'), sceneId=dict(type='string'), ops=dict(type='object',properties=PATCH_FIELDS,minProperties=1,additionalProperties=False), **PATCH_FIELDS), ['revision']),
    tool('scene_transform','对一组节点执行原子批量变换或阵列复制：平移，绕枢轴整体旋转，缩放，贴地对齐，以及等距/旋转阵列克隆。',dict(
        revision=dict(type='integer'),
        sceneId=dict(type='string'),
        nodeIds=dict(type='array',minItems=1,maxItems=500,items=dict(type='string')),
        translate=VEC3,
        rotate=VEC3,
        scale=dict(type=['number','array'],description='统一缩放系数或 [sx, sy, sz]'),
        pivot=VEC3,
        alignToGround=dict(type='boolean',default=False),
        groundY=dict(type='number',minimum=-1000000,maximum=1000000),
        array=dict(type='object',additionalProperties=False,properties=dict(
            count=dict(type='integer',minimum=1,maximum=100,default=1),
            stepPosition=VEC3,
            stepRotation=VEC3,
        )),
    ),['revision','nodeIds']),
    tool('scene_rollback','将场景回退到最近的历史快照版本（作为新 revision 提交，确保界面同步且不丢失后续编辑能力）。',dict(
        sceneId=dict(type='string'),
        targetRevision=dict(type='integer',description='目标历史 revision（优先于 steps）'),
        steps=dict(type='integer',minimum=1,maximum=20,default=1,description='向前回退步数，默认 1'),
    )),
    tool('scene_validate','对当前工程或传入工程展开组合，检查静态单位，剪切，预算，未绑定编号以及 AABB 悬空，沉地与重度穿插诊断。',dict(project=dict(type='object')))
])
TOOLS.extend(VIEWPORT_TOOLS)
for entry in TOOLS:
    schema = entry['inputSchema']
    schema['additionalProperties'] = False
    if entry['name']=='catalog_inspect':
        schema['minProperties'] = 1
    elif entry['name']=='scene_patch':
        schema['minProperties'] = 2


TEXT=dict(type='string')
FLAG=dict(type='boolean')
NUM=dict(type='number')
INT=dict(type='integer')
OBJ=dict(type='object')
STRINGS=dict(type='array',items=TEXT)
SIZE=dict(type='integer',minimum=256,maximum=4096)
VECTORS=dict(type='array',items=VEC3)
TARGET=dict(**VIEW_TARGET,op_id=TEXT)
T={t['name']:t['inputSchema'] for t in TOOLS}
NODE_FIELDS.update(size=VEC3,role=TEXT,parent=dict(type=['string','null']),locks=OBJ,params=OBJ,kind=TEXT,
                   appearance=OBJ,color_strength=NUM,export_enabled=FLAG,ground_z=NUM,is_static=FLAG)
NODE_FIELDS['assetId']=dict(type=['string','integer'])
DECORATION_FIELDS['assetId']=NODE_FIELDS['assetId']
for key in ('scene_patch','scene_replace','scene_transform','scene_rollback'):
    T[key]['properties'].update(op_id=TEXT)
for key in ('scene_patch','scene_replace'):
    T[key]['properties'].update(preview_only=FLAG)
T['scene_export']['properties'].update(path=TEXT,mode=TEXT,selected=FLAG,budget=INT,**VIEW_TARGET)
T['scene_validate']['properties'].update(mode=TEXT,selected=FLAG,budget=INT,**VIEW_TARGET)
T['scene_query']['properties'].update(revision=INT)
T['asset_recipes']['properties'].update(
    preset=dict(type='string',enum=list(parameters.PRESETS),description='用户明确选择的已有配方编号。不可从描述猜测。'),
    components=dict(type='array',minItems=1,maxItems=160,items=dict(type='object',required=['assetId'],properties=NODE_FIELDS),
                    description='AI 编写的组合配方。Z 向上，单位米，旋转使用 XYZ 角度。'))
T['viewport_pick']['properties'].update(seq=INT,sessionId=TEXT,skip_transparent=FLAG,through=FLAG,select=FLAG)
T['viewport_pick']['required']+=['seq','sessionId']
T['viewport_capture']['properties'].update(since=INT,force=FLAG)
LANDMARK=dict(type='object',required=['name','objectName','referenceUv'],properties=dict(
    name=TEXT,objectName=TEXT,localPoint=VEC3,referenceUv=dict(type='array',items=dict(type='number',minimum=0,maximum=1),minItems=2,maxItems=2)))
MARKS=dict(type='array',items=LANDMARK,maxItems=32)
TOOLS.extend([
    tool('workshop_actions','列出工坊的按钮和命令，可按名称或分类查找。',dict(query=TEXT)),
    tool('workshop_button','读取或执行 Blender 面板当前填写的参数。默认只读。dryRun=false 才执行。',dict(action=TEXT,dryRun=FLAG,**TARGET),['action']),
    tool('download_request','仅在本地列出缺少的资源和待下载量。用户须在面板上确认。本工具不启动网络传输。',dict(kind=dict(type='string',enum=['model_pack','model','texture']),
        files=dict(type='array',minItems=1,maxItems=4096,items=dict(type='object',additionalProperties=False,
                   properties=dict(name=TEXT,url=TEXT,size=INT,sha256=TEXT),required=['name','url','size','sha256']))),['kind','files']),
    tool('download_status','查看本稿下载确认状态。AI 不能代替用户批准。',dict(requestId=TEXT)),
    tool('selection_set','设选区。空数组清空。',dict(ids=STRINGS,**TARGET),['ids']),
    tool('viewport_navigate','从当前截图旋转、缩放、平移或切到指定方向。',dict(seq=INT,sessionId=TEXT,action=TEXT,dx=NUM,dy=NUM,amount=NUM),['seq','sessionId','action']),
    tool('blender_version','查询当前工坊和 Blender 版本。',{}),
    tool('blender_check_setup','自检本机连接、素材库、关系检查器及目前打开的稿件。',{}),
    tool('blender_describe_scene','检查活稿或 SceneIR 文件。options 支持 objectId、limit、offset、proximity、groundZ、groundObjects、contactPairs、connectionPoints、triangleBudget、requireClosedMesh。save=true 保存对比底稿。',dict(scene=TEXT,options=OBJ,save=FLAG,path=TEXT,**VIEW_TARGET)),
    tool('blender_quality_report','与场景关系检查共用实际几何、接触和预算参数。',dict(scene=TEXT,options=OBJ,save=FLAG,path=TEXT,**VIEW_TARGET)),
    tool('blender_compare_scenes','用 baseline 留底与当前活稿或 candidate SceneIR 对比。options 可指定 requiredObjects、invariantObjects、maxCenterShift、maxDimensionChange、preserveParenting、forbidRemovedObjects 等。',dict(baseline=TEXT,candidate=TEXT,options=OBJ,**VIEW_TARGET),['baseline']),
    tool('blender_fit_reference_camera','按参考图对照点配相机，写新副本。输入留空使用当前稿。referenceUv 从左上开始归一化。返回后台任务。',dict(input=TEXT,camera=TEXT,landmarks=MARKS,heldout=MARKS,mode=dict(type='string',enum=['framing','pose']),width=INT,height=INT,maxRotationDeg=NUM,maxTranslationRatio=NUM),['landmarks','width','height']),
    tool('blender_compare_reference','比较参考图的轮廓与对照点，可加遮罩。返回任务。',dict(input=TEXT,camera=TEXT,reference=TEXT,mask=TEXT,landmarks=MARKS,maxEdge=dict(type='integer',minimum=128,maximum=1024)),['reference']),
    tool('blender_inspect_asset','在副本检查几何、动作、材质和尺寸。输入留空检查未保存活稿。',dict(input=TEXT)),
    tool('blender_diagnose_topology','定位非流形边、退化面和缺材质的面。',dict(input=TEXT,object=TEXT,limit=INT)),
    tool('blender_render_evidence','多角度棚拍。可指定聚焦对象、隐藏对象、视角和帧。',dict(input=TEXT,resolution=SIZE,views=STRINGS,frames=dict(type='array',items=INT),animationViews=STRINGS,focusObjects=STRINGS,hideObjects=STRINGS,headTexture=TEXT,materialMode=TEXT,presentation=TEXT)),
    tool('blender_render_scene','按工程灯光和相机正式渲染。所有长任务用 job_status 检查进度或取图。',dict(input=TEXT,camera=TEXT,resolution=SIZE,samples=INT,frame=INT,engine=TEXT)),
    tool('render_async','后台拍工坊多面图。可指定 source 为 gia 并传入 path。',dict(source=TEXT,path=TEXT,views=STRINGS,mode=TEXT,width=SIZE,samples=INT,selected=FLAG)),
    tool('job_status','读任务进度和结果。完成后可连同图片一起查看。',dict(job=TEXT,includeImage=FLAG),['job']),
    tool('job_cancel','只停止本次工坊启动的后台任务。',dict(job=TEXT),['job']),
    tool('job_list','列出这次打开工坊期间的任务。',{}),
    tool('preview_image','在对话中直接查看工坊项目内 PNG、JPEG 或 WebP 图片。',dict(path=TEXT)),
    tool('add_object','创建可编辑白模。先用 workshop 的 primitives 查看所有种类。',dict(**TARGET,kind=TEXT,id=TEXT,name=TEXT,size=VEC3,position=VEC3,rotation=VEC3,scale=VEC3,color=TEXT,collision=FLAG,climbable=FLAG),['kind']),
    tool('place_object','按已核实的素材编号摆放一件，保留原材质。',dict(**TARGET,assetId=NODE_FIELDS['assetId'],id=TEXT,name=TEXT,position=VEC3,rotation=VEC3,scale=VEC3,collision=FLAG,climbable=FLAG),['assetId']),
    tool('checkpoint','为当前稿件存一个命名点。',dict(name=TEXT),['name']),
    tool('measure','量所选零件的尺寸、空间范围、间距。',dict(id=TEXT,ids=STRINGS)),
    tool('check_collisions','检查当前稿件中的碰撞、穿插、漏铺、墙高。',{}),
    tool('undo','按 op_id 单独撤销一次操作。',dict(**TARGET)),
    tool('redo','按 op_id 重做。',dict(**TARGET)),
    tool('workshop','传入一条工坊面板结构化命令，例如 {"request":{"cmd":"status"}}。无法执行任意脚本、管理连接或代替用户采纳提案。',dict(request=dict(type='object',properties=dict(cmd=TEXT),required=['cmd'])),['request']),
])
for entry in TOOLS:
    entry['inputSchema']['additionalProperties']=False
parameters.enrich(TOOLS)
if __package__:from .routes import public_tools,ROUTES,unpack,CONTRACTS,contracts
else:from routes import public_tools,ROUTES,unpack,CONTRACTS,contracts
LEGACY=TOOLS
TOOLS=public_tools(LEGACY)
DOCS={'ai-rules':'给AI.md'}
RESOURCES=[dict(uri='qianxing://docs/ai-rules',name='给 AI 的说明',mimeType='text/markdown')]
RESOURCES += [dict(uri='qianxing://project/'+key,name=name,mimeType='application/json') for key,name in [('summary','工程摘要'),('current','当前工程')]]
PROMPTS = [
    dict(name='start_level_design',description='从需求卡与二维平面开始',
         arguments=[dict(name=k,required=k=='idea') for k in ('idea','gameType','camera')]),
    dict(name='build_from_floorplan',description='按确认的平面增量搭建',
         arguments=[dict(name='floorplan',required=True),dict(name='focusZone',required=False)]),
    dict(name='validate_and_export',description='静态预检并导出 GIA',arguments=[])
]
PROMPT_TEXT = {
    'start_level_design':'调用 editor_status 和 level_design_guide，复述需求并补齐缺项。给出带尺寸和动线的二维平面，等待用户确认。',
    'build_from_floorplan':'先用 scene_get 读取 revision，再用 catalog_search 和 catalog_inspect 核对完整原生模型和占地。按平面分区以 scene_patch 提交小批修改，用 scene_validate 检查。',
    'validate_and_export':'用 scene_validate 检查未绑定对象，剪切，重叠与组件预算。修复前读取 scene_get 的 revision。exportReady 为真时调用 scene_export，说明原生编辑器的导入验收步骤。'
}


def pretty(value):
    return json.dumps(value,ensure_ascii=False,indent=2)
def config(args,command=None):
    command = command or sys.executable
    # 自定义工作目录也应能被独立启动的客户端找到。这里只传目录，不传连接文件和口令。
    args=list(args)
    if '--work-dir' not in args:args+=['--work-dir',str(client.WORK)]
    entry = dict(command=command,args=args)
    # The Windows snippets are pasted in PowerShell. Quote each literal path.
    shell = (' '.join("'"+s.replace("'","''")+"'" for s in [command,*args])
             if os.name=='nt' else shlex.join([command,*args]))
    return dict(codexCli='codex mcp add QianxingWorkshop -- '+shell,
                codexToml='[mcp_servers.QianxingWorkshop]\ncommand = '+json.dumps(command,ensure_ascii=False)+'\nargs = '+json.dumps(args,ensure_ascii=False),
                claudeCodeCli='claude mcp add --transport stdio QianxingWorkshop -- '+shell,
                mcpServersJson=pretty({'mcpServers':{TOOL:entry}}),
                vscodeMcpJson=pretty({'servers':{TOOL:{'type':'stdio',**entry}}}))

_active_scene=None


def invoke(name,args):
    global _active_scene
    try:
        key,values=unpack(name,args) if name in ROUTES else (name,dict(args))
        if key=='workshop':
            values=dict(values['request'])
            key=values['cmd']
        if _active_scene and contracts.writing(key,values):
            if key=='scene_replace':values.setdefault('sceneId',_active_scene)
            elif key=='scene_manage' or 'sceneId' not in values:values.setdefault('project',_active_scene)
        # 保持同步客户端返回形状，模拟本身与面板共用可取消任务。
        # 原请求编号、稿件、版本及预演权限传入内层，后台重验后才产生提案。
        drop=(key=='asset_layout' and values.get('kind')=='physics'
              and values.get('preview_only') is True and values.get('op_id')
              and 'project' in values and 'revision' in values)
        if drop:
            name,key='qx_task','compute_async'
            values=dict(request=dict(values,cmd='asset_layout'),waitForResult=True)
        if name in ROUTES:args=dict(action=key,params=values)
        elif name=='workshop':args=dict(request=values)
        else:args=values
        result=client.invoke('tool',dict(tool=name,arguments=args))
        if key in ('editor_status','scene_manage'):
            _active_scene=result['activeSceneId']
        elif key in ('status','snapshot') or key=='scene_get' and result.get('active'):
            _active_scene=result.get('sceneId') or result.get('project')
        if values.get('waitForResult') and result.get('job'):
            until=time.monotonic()+values.get('timeoutMs',600000)/1000+5
            while (result['state']=='running' or (drop and result['state']=='completed' and 'result' not in result)) and time.monotonic()<until:
                time.sleep(.18)
                result=client.invoke('tool',dict(tool='qx_task',arguments=dict(action='job_status',params={'job':result['job']})))
            if result['state']!='completed':
                raise ValueError(result['job']+' · '+result['message'])
            if drop:return dict(result['result'],job=result['job'])
        return result
    except (ValueError,OSError) as exc:
        if name=='editor_status':
            return dict(connected=False,hint=str(exc))
        raise


def _deep(value,schema,key):
    for variant in ('oneOf','anyOf'):
        if variant in schema:
            ok=0
            for branch in schema[variant]:
                try:_deep(value,branch,key)
                except ValueError:continue
                ok+=1
            if not ok or variant=='oneOf' and ok!=1:raise ValueError(key+' 不符合允许的参数组合')
    expected=schema.get('type')
    if expected:
        kinds={'object':dict,'integer':int,'string':str,'boolean':bool,'array':list,'null':type(None),'number':float}
        kinds_allowed=expected if isinstance(expected,list) else [expected]
        if type(value) not in [kinds[k] for k in kinds_allowed] and not ('number' in kinds_allowed and type(value)==int):
            raise ValueError(key+' 类型不对')
    if value is None:return
    if 'enum' in schema and value not in schema['enum']:raise ValueError(key+' 取值不对')
    if isinstance(value,dict):
        if len(value)<schema.get('minProperties',0) or any(n not in value for n in schema.get('required',())):
            raise ValueError(key+' 缺少参数')
        for k,v in value.items():
            child=schema.get('properties',{}).get(k,schema.get('additionalProperties',{}))
            if child is False:raise ValueError(key+' 不认识参数 '+k)
            _deep(v,child if isinstance(child,dict) else {},key+'.'+k)
    elif isinstance(value,list):
        if not schema.get('minItems',0)<=len(value)<=schema.get('maxItems',2**30):raise ValueError(key+' 长度不对')
        if schema.get('uniqueItems') and len({json.dumps(x,sort_keys=True) for x in value})!=len(value):raise ValueError(key+' 有重复项')
        for i,x in enumerate(value):_deep(x,schema.get('items',{}),f'{key}[{i}]')
    elif isinstance(value,str):
        if not schema.get('minLength',0)<=len(value)<=schema.get('maxLength',2**30) or 'pattern' in schema and not re.fullmatch(schema['pattern'],value):
            raise ValueError(key+' 文本格式不对')
    elif type(value) in (float,int):
        if not math.isfinite(value) or value<=schema.get('exclusiveMinimum',-math.inf) or value<schema.get('minimum',-math.inf) or value>schema.get('maximum',math.inf) or value>=schema.get('exclusiveMaximum',math.inf):
            raise ValueError(key+' 数值超出范围')

def validate_tool(name,args):
    entry = next((t for t in TOOLS+LEGACY if t['name']==name),None)
    if not entry or not isinstance(args,dict):
        raise ValueError('未知工具或参数无效')
    schema = entry['inputSchema']
    _deep(args,schema,name)
    if name=='workshop':
        request=args['request']
        command=request['cmd']
        if command not in CONTRACTS:raise ValueError('该命令没有开放给本机助手')
        validate_tool(CONTRACTS[command]['tool'],dict(action=command,params={k:v for k,v in request.items() if k!='cmd'}))
    if name in ROUTES:
        action,values=unpack(name,args)
        _deep(values,CONTRACTS[action]['params'],name+'.'+action)
        if action=='preview':
            item=values['request']
            cmd=item.get('cmd')
            if not isinstance(cmd,str) or cmd not in CONTRACTS or cmd in ('preview','revise','workshop_button'):
                raise ValueError('请用可预演的具体动作')
            validate_tool(CONTRACTS[cmd]['tool'],dict(action=cmd,params={k:v for k,v in item.items() if k!='cmd'}))
        if action in ('revise','batch'):
            items=values.get('operations',[])
            if 'calls' in values:
                items=[]
                for call in values['calls']:
                    if not isinstance(call,dict) or set(call)-{'tool','input'} or not isinstance(call.get('input',{}),dict):
                        raise ValueError('批内调用应含 tool 和 input')
                    items.append(dict(call.get('input',{}),cmd=call.get('tool')))
            for item in items:
                cmd=item.get('cmd')
                if cmd not in CONTRACTS['batch']['params']['properties']['operations']['items']['properties']['cmd']['enum']:
                    raise ValueError('不支持的批内动作')
                fields=CONTRACTS[cmd]['params']['properties']
                bad=set(item)-set(fields)-{'ref','cmd'}
                if bad:raise ValueError('批内不认识参数 '+str(sorted(bad)))
                if 'scope' in item:
                    scoped=item['scope']
                    if (cmd!='vertex_edit' or action!='batch' or not isinstance(scoped,dict)
                        or set(scoped)!={'ids','faces'} or scoped['ids']!=[item.get('id')]
                        or not isinstance(scoped['faces'],dict) or set(scoped['faces'])!={item.get('id')}):
                        raise ValueError('请在整批外层指定修改范围。单项只允许进一步限定本件的选面')
                if set(item)&{'preview_only','selected_only','revision','project','request_id','op_id'}:
                    raise ValueError('请在整批外层指定修改范围、预演、版本和操作编号')
    if name.startswith('blender_'):parameters.canonical(dict(args,cmd=name))
    if name=='viewport_pick' and (('objectId' in args)==('x' in args and 'y' in args)
            or ('x' in args)!=('y' in args)):raise ValueError('请按 objectId 或完整的 x、y 点选')
    if any(k not in args for k in schema.get('required',[])):
        raise ValueError('缺少必需的工具参数')
    kinds = {'object':dict,'integer':int,'string':str,'boolean':bool,'array':list,'null':type(None),'number':float}
    for k,v in args.items():
        prop = schema['properties'].get(k)
        if not prop:
            raise ValueError('未知工具参数：'+k)
        expected = prop['type'] if isinstance(prop['type'],list) else [prop['type']]
        if type(v) not in [kinds[kind] for kind in expected] and not ('number' in expected and type(v) is int):
            raise ValueError('工具参数类型错误：'+k)
        if 'enum' in prop and v not in prop['enum']:
            raise ValueError('工具参数取值无效：'+k)
        if v is not None and ('minimum' in prop and v<prop['minimum'] or 'maximum' in prop and v>prop['maximum']):
            raise ValueError('工具参数超出范围：'+k)
    if name=='catalog_inspect':
        if 'assetIds' not in args and 'assetId' not in args:
            raise ValueError('请提供 assetId 或 assetIds')
        ids=args.get('assetIds',[args.get('assetId')])
        if not 1<=len(ids)<=50 or any(type(i) not in (int,str) for i in ids):
            raise ValueError('请提供 1-50 个资产或模板编号')
    if name=='scene_manage':
        if args['action'] in ('activate','close') and not args.get('sceneId'):
            raise ValueError(f"{args['action']} 需要提供 sceneId")
    if name in ('viewport_set','viewport_capture'):
        if name=='viewport_set' and not args.keys()-VIEW_TARGET.keys():
            raise ValueError('请指定视口设置')
        ids = args.get('selectIds',[])
        if len(ids)>100 or any(not isinstance(i,str) or not i for i in ids):
            raise ValueError('selectIds 最多接受 100 个节点 ID')
        if 'position' in args or 'target' in args:
            if 'view' in args or 'frame' in args:
                raise ValueError('精确镜头不能与 view 或 frame 同时使用')
            for key in ('position','target'):
                vec = args.get(key,[])
                if len(vec)!=3 or any(type(n) not in (int,float) or not -1e6<=n<=1e6 for n in vec):
                    raise ValueError('position 和 target 必须同时提供三维坐标')
            if args['position']==args['target']:
                raise ValueError('相机位置与目标不能相同')
def dispatch(message):
    method = message['method']
    params = message.get('params',{})
    if not isinstance(params,dict):
        raise ValueError('params 必须是对象')
    if method=='initialize':
        version = params.get('protocolVersion')
        return dict(protocolVersion=version if version in VERSIONS else VERSIONS[0],
                    capabilities={'tools':{},'resources':{},'prompts':{}},serverInfo=dict(name=TOOL,version=VERSION),
                    instructions=WORKFLOW_INSTRUCTIONS+' 调用 editor_status，使用 catalog_search 和 catalog_inspect 核实原生资产。scene_get 读取 revision，优先 scene_patch 增量搭建，再 scene_validate 和 scene_export。Blender 工程 Z-UP，保留原生材质。需要看实景时用 viewport_capture，可用 viewport_pick 定位。')
    if method=='ping':
        return {}
    if method=='logging/setLevel':
        if params.get('level') not in ('debug','info','notice','warning','error','critical','alert','emergency'):
            raise ValueError('日志级别无效')
        return {}
    if method=='tools/list':
        return {'tools':TOOLS}
    if method=='resources/list':
        return {'resources':RESOURCES}
    if method=='resources/templates/list':
        return {'resourceTemplates':[]}
    if method=='prompts/list':
        return {'prompts':PROMPTS}
    if method=='resources/read':
        uri = params.get('uri')
        resource = next((r for r in RESOURCES if r['uri']==uri),None)
        if not resource:
            raise ValueError('未知资源 URI')
        key = uri.rsplit('/',1)[1]
        if key in DOCS:
            body = instructions()
        elif key=='summary':
            status = invoke('editor_status',{})
            body = pretty(status)
        else:
            body = pretty(invoke('scene_get',{}))
        return {'contents':[dict(uri=uri,mimeType=resource['mimeType'],text=body)]}
    name = params.get('name')
    args = params.get('arguments',{})
    if method=='prompts/get':
        prompt = next((p for p in PROMPTS if p['name']==name),None)
        if not prompt or not isinstance(args,dict) or any(not isinstance(v,str) for v in args.values()):
            raise ValueError('提示词或参数无效')
        if any(a['required'] and not args.get(a['name']) for a in prompt['arguments']):
            raise ValueError('缺少提示词参数')
        content = dict(type='text',text=PROMPT_TEXT[name]+('\n'+pretty(args) if args else ''))
        return dict(messages=[dict(role='user',content=content)])
    if method=='tools/call':
        validate_tool(name,args)
        if name in ROUTES:
            op,values=unpack(name,args)
            if op in {x['name'] for x in LEGACY}:validate_tool(op,values)
        try:
            result = invoke(name,args)
            image = result.pop('jpeg',None)
            png = result.pop('png',None)
            media = result.pop('media',[])
            thumbs = result.pop('thumbnails', None)
            content = [dict(type='text',text=json.dumps(result,ensure_ascii=False))]
            if png:content.append(dict(type='image',mimeType='image/png',data=png))
            content.extend(media)
            if image:
                content.append(dict(type='image',mimeType='image/jpeg',data=image))
            if thumbs:
                for t in thumbs:
                    content.append(dict(type='text',text=f"缩略图 {t['id']} ({t['name']})"))
                    data=t['webp']
                    mime='image/jpeg' if data.startswith('/9j/') else 'image/png' if data.startswith('iVBOR') else 'image/webp'
                    content.append(dict(type='image',mimeType=mime,data=data))
            return dict(content=content)
        except (ValueError,KeyError,OSError) as error:
            return dict(isError=True,content=[dict(type='text',text=str(error))])
    raise LookupError('Method not found')


def error_response(ident,code,message):
    return dict(jsonrpc='2.0',id=ident,error=dict(code=code,message=message))


def response(message):
    if isinstance(message,list):
        if not message:
            return error_response(None,-32600,'Invalid request')
        replies = [single(m) for m in message]
        return [r for r in replies if r is not None] or None
    return single(message)


def single(message):
    if (not isinstance(message,dict) or not isinstance(message.get('method'),str)
            or message.get('jsonrpc','2.0')!='2.0' or type(message.get('id')) not in (str,int,float,type(None))):
        return error_response(None,-32600,'Invalid request')
    if 'id' not in message:
        return None
    ident = message['id']
    try:
        return dict(jsonrpc='2.0',id=ident,result=dispatch(message))
    except ValueError as error:
        return error_response(ident,-32602,str(error))
    except KeyError as error:
        return error_response(ident,-32603,str(error))
    except LookupError as error:
        return error_response(ident,-32601,str(error))
    except Exception as error:
        return error_response(ident,-32603,str(error))


def serve(reader,writer):
    def invalid_constant(value):
        raise ValueError('Invalid JSON number: '+value)

    while line := reader.readline(client.LIMIT+1):
        if len(line)>client.LIMIT:
            while line and not line.endswith(b'\n'):line=reader.readline(65536)
            writer.write(json.dumps(error_response(None,-32700,'Request too large')).encode()+b'\n')
            writer.flush()
            continue
        line = line.strip().removeprefix(codecs.BOM_UTF8)
        if not line:
            continue
        framed = line.lower().startswith((b'content-length:',b'content-type:'))
        try:
            if framed:
                headers = {}
                while line:
                    key, sep, value = line.partition(b':')
                    if not sep or key.lower() in headers:
                        raise ValueError('Invalid header')
                    headers[key.lower()] = value.strip()
                    line = reader.readline().strip()
                size = int(headers.get(b'content-length',b''))
                if not 0 <= size <= client.LIMIT:
                    raise ValueError('Invalid content length')
                line = reader.read(size)
                if len(line)!=size:
                    raise ValueError('Incomplete frame')
            out = response(json.loads(line.decode('utf-8-sig'),parse_constant=invalid_constant))
        except (ValueError,RecursionError):
            out = error_response(None,-32700,'Parse error')
        if out is not None:
            body = json.dumps(out,ensure_ascii=True).encode()
            writer.write(f'Content-Length: {len(body)}\r\n\r\n'.encode()+body if framed else body+b'\n')
            writer.flush()
def selftest():
    start = time.perf_counter()
    checks = []
    report = dict(ok=False,checks=checks,protocolVersion=None,toolCount=0,resourceCount=0,promptCount=0)
    sequence = [('initialize',{'protocolVersion':VERSIONS[-1]}),('tools/list',{}),('resources/list',{}),('prompts/list',{}),
                ('tools/call',{'name':'editor_status'}),('tools/call',{'name':'scene_get','arguments':{'includeNodes':False}})]
    with subprocess.Popen([sys.executable,'-B','-X','utf8',str(ROOT/'mcp_server.py')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                          env=dict(os.environ),creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0)) as proc:
        timer = threading.Timer(20,proc.kill)
        timer.start()
        try:
            for ident,(method,params) in enumerate(sequence,1):
                tick = time.perf_counter()
                name = params.get('name',method)
                check = dict(name=name,ok=False)
                checks.append(check)
                try:
                    proc.stdin.write(json.dumps(dict(jsonrpc='2.0',id=ident,method=method,params=params)).encode()+b'\n')
                    proc.stdin.flush()
                    reply = json.loads(proc.stdout.readline())
                    if reply['id']!=ident or 'result' not in reply:
                        raise ValueError(str(reply.get('error','响应 ID 不匹配')))
                    result = reply['result']
                    if method=='initialize':
                        report['protocolVersion'] = result['protocolVersion']
                        check['ok'] = result['serverInfo']['name']==TOOL and result['protocolVersion']==VERSIONS[-1]
                    elif method.endswith('/list'):
                        key = method.split('/')[0]
                        count = len(result[key])
                        report[key[:-1]+'Count'] = count
                        check['ok'] = count==len({'tools':TOOLS,'resources':RESOURCES,'prompts':PROMPTS}[key])
                    else:
                        if result.get('isError'):
                            raise ValueError(result['content'][0]['text'])
                        value = json.loads(result['content'][0]['text'])
                        check['ok'] = value.get('connected') is True if name=='editor_status' else 'revision' in value and 'sceneId' in value
                except (ValueError,OSError,KeyError) as error:
                    check['error'] = str(error)
                check['durationMs'] = round((time.perf_counter()-tick)*1000,1)
                if not check['ok']:
                    break
            report['ok'] = all(c['ok'] for c in checks) and len(checks)==len(sequence)
        finally:
            proc.stdin.close()
            proc.wait()
            timer.cancel()
    return {**report,'durationMs':round((time.perf_counter()-start)*1000,1)}

def main():
    parser=argparse.ArgumentParser(description='千星工坊本机 MCP 服务。只通过标准输入输出通信。')
    parser.add_argument('--pid',type=int,help='目标工坊进程编号')
    parser.add_argument('--work-dir',type=Path,help='与目标工坊相同的本机工作目录')
    parser.add_argument('--selftest',action='store_true')
    parser.add_argument('--config',action='store_true')
    args=parser.parse_args()
    if args.pid is not None:os.environ['QIANXING_PID']=str(args.pid)
    if args.work_dir is not None:
        if not args.work_dir.is_absolute() or str(args.work_dir).startswith(('\\\\','//')):
            parser.error('工坊目录必须是本机绝对路径')
        client.WORK=args.work_dir.resolve()
        os.environ['QIANXING_WORK']=str(client.WORK)
    if args.selftest:
        result=selftest()
        print(pretty(result))
        return 0 if result['ok'] else 1
    if args.config:
        launch=['-B','-X','utf8',str(Path(__file__).resolve())]
        if args.pid:launch+=['--pid',str(args.pid)]
        print(pretty(config(launch)))
        return 0
    serve(sys.stdin.buffer,sys.stdout.buffer)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
