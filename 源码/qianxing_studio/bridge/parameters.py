"""兼容 Blender Agent Studio 的资产、镜头和关系参数。工坊运行时与已打开的 Blender 一致。"""
from __future__ import annotations

PRESETS={'bridge':'溪上木桥','arch':'山林迎客门','well':'林间水井','tower':'木质瞭望塔','stall':'林间集市摊位'}

SPATIAL=frozenset(('blender_describe_scene','blender_quality_report','blender_compare_scenes'))
SCENE_FIELDS=('objectId','includeDescendants','offset','limit','proximity','groundZ','groundObjects',
              'contactPairs','connectionPoints','tolerance','triangleBudget','requireClosedMesh')
DIFF_FIELDS=('requiredObjects','invariantObjects','forbidRemovedObjects','preserveParenting','preserveSemanticRoles',
             'maxTriangleIncrease','maxCenterShift','maxDimensionChange','forbidNewTopologyFindings','tolerance')
ALIASES={'assetPath':'input','referenceWidth':'width','referenceHeight':'height','referencePath':'reference',
         'maskPath':'mask','cameraName':'camera','heldoutLandmarks':'heldout','objectName':'object',
         'animationFrames':'frames'}


def number(lo,hi,t='number'):
    return dict(type=t,minimum=lo,maximum=hi)


def enrich(tools):
    schemas={entry['name']:entry['inputSchema'] for entry in tools}
    text=dict(type='string')
    flag=dict(type='boolean')
    integer=lambda lo,hi:number(lo,hi,'integer')
    listed=lambda item,n:dict(type='array',maxItems=n,items=item)
    choice=lambda *values:dict(type='string',enum=list(values))
    names=listed(text,2048)
    names['items']=dict(type='string',minLength=1)
    frame=integer(-1_048_574,1_048_574)
    vec3=dict(type='array',minItems=3,maxItems=3,items=number(-1e9,1e9))
    pair=dict(type='array',minItems=2,maxItems=2,items=text)
    connection=dict(type='object',additionalProperties=False,
            required=['name','objectA','pointA','objectB','pointB','maxDistance'],
            properties=dict(name=dict(type='string',minLength=1,maxLength=256),
                            objectA=text,objectB=text,pointA=vec3,pointB=vec3,maxDistance=number(0,1e9)))
    spatial=dict(objectId=text,includeDescendants=flag,offset=integer(0,2048),limit=integer(1,200),
                 proximity=number(0,1e9),groundZ=number(-1e12,1e12),groundObjects=listed(text,200),
                 contactPairs=listed(pair,200),connectionPoints=listed(connection,100),tolerance=number(0,1e9),
                 triangleBudget=integer(0,2**53-1),requireClosedMesh=flag)
    diff=dict(requiredObjects=names,invariantObjects=names,forbidRemovedObjects=flag,
              preserveParenting=flag,preserveSemanticRoles=flag,maxTriangleIncrease=integer(0,2**53-1),
              maxCenterShift=number(0,1e9),maxDimensionChange=number(0,1e9),
              forbidNewTopologyFindings=flag,tolerance=number(0,1e9))
    for name in SPATIAL:
        fields=schemas[name]['properties']
        fields.update(frame=frame,outputJson=text)
        if name=='blender_compare_scenes':
            fields.update(baselineAssetPath=text,candidateAssetPath=text,**diff)
            schemas[name]['required']=[]
            schemas[name]['anyOf']=[dict(required=[k]) for k in ('baseline','baselineAssetPath')]
        else:fields.update(input=text,**spatial)
    fit=schemas['blender_fit_reference_camera']
    fit['properties'].update(width=integer(1,8192),height=integer(1,8192),
        poseBounds=dict(type='object',additionalProperties=False,properties=dict(
            maxRotationDeg=number(.1,45),maxTranslationRatio=number(.001,1))))
    fit['required']=['landmarks']
    fit['allOf']=[dict(anyOf=[dict(required=[k]) for k in keys]) for keys in [('width','referenceWidth'),('height','referenceHeight')]]
    compare=schemas['blender_compare_reference']
    compare['required']=[]
    compare['anyOf']=[dict(required=[k]) for k in ('reference','referencePath')]
    schemas['blender_diagnose_topology']['properties']['limit']=integer(1,100)
    render=schemas['blender_render_scene']['properties']
    render.update(inspectOnly=flag,scene=text,cameras=listed(text,6),frames=listed(frame,12),
        maxEdge=integer(128,4096),resolution=integer(128,4096),samples=integer(1,4096),frame=frame,
        device=choice('auto','cpu','OPTIX','CUDA','HIP','METAL','ONEAPI'),
        denoise=choice('preserve','preview','final','off'),timeLimitSeconds=integer(1,1800))
    evidence=schemas['blender_render_evidence']['properties']
    evidence.update(resolution=integer(128,1024),frames=listed(integer(0,1_048_574),12),
        views=listed(choice('perspective','front','back','left','right','top','bottom'),7),focusObjects=listed(text,100),
        presentation=choice('auto','neutral','dark','light'))
    for name,schema in schemas.items():
        if not name.startswith('blender_') or name in ('blender_version','blender_check_setup'):continue
        fields=schema['properties']
        fields.update(blenderPath=text,timeoutMs=integer(1000,1_800_000),waitForResult=flag)
        if name not in SPATIAL:
            fields['outputJson' if name in ('blender_diagnose_topology','blender_inspect_asset') else 'outputDir']=text
        for alias,canonical in ALIASES.items():
            if alias=='animationFrames' and name!='blender_render_evidence':continue
            if canonical in fields:fields[alias]=fields[canonical]
    schemas['render_async']['properties'].update(timeoutMs=integer(1000,1_800_000),waitForResult=flag)
    pick=schemas['viewport_pick']
    pick['required']=['seq','sessionId']
    pick['properties'].update(objectId=text,plane=dict(type='object'),depth=integer(0,65535),fallbackToGround=flag)
    pick['oneOf']=[dict(required=['objectId']),dict(required=['x','y'])]


def canonical(r):
    cmd=r['cmd']
    if not cmd.startswith('blender_'):return r
    r=r.copy()
    def move(key,value):
        if key in r:raise ValueError(f'{key} 只能指定一次')
        r[key]=value
    for alias,key in ALIASES.items():
        if alias in r:move(key,r.pop(alias))
    if 'poseBounds' in r:
        for key,val in r.pop('poseBounds').items():move(key,val)
    if cmd=='blender_fit_reference_camera' and not all(k in r for k in ('width','height','landmarks')):
        raise ValueError('请提供参考图宽高和对应点')
    if cmd=='blender_compare_reference' and not r.get('reference'):
        raise ValueError('请选择参考图')
    if cmd=='blender_render_scene':
        for many,one in [('frames','frame'),('cameras','camera')]:
            if many in r and (one in r or not r[many] or len(set(r[many]))!=len(r[many])):
                raise ValueError('请提供不重复的帧和相机列表')
        n=max(len(r.get('frames',[])),1)*max(len(r.get('cameras',[])),1)
        if n>12:raise ValueError('相机数和帧数组合最多 12 张')
    if cmd in SPATIAL:
        comparison=cmd=='blender_compare_scenes'
        if comparison and not (r.get('baseline') or r.get('baselineAssetPath')):
            raise ValueError('请指定修改前的模型或场景留底')
        options=dict(r.get('options',{}))
        for key in DIFF_FIELDS if comparison else SCENE_FIELDS:
            if key in r:
                if key in options:raise ValueError('关系检查参数重复 '+key)
                options[key]=r.pop(key)
        r['options']=options
        for a,b in (('baseline','baselineAssetPath'),('candidate','candidateAssetPath'),('input','scene')):
            if r.get(a) and r.get(b):raise ValueError(f'{a} 和 {b} 只能指定一个')
    return r
