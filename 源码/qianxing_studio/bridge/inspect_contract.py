"""动作检查的 MCP 和界面共用约定。无 Blender 导入。"""
def _array(item,lo,hi):
    return dict(type='array',items=item,minItems=lo,maxItems=hi)
def _object(required,**props):
    return dict(type='object',properties=props,required=required.split(),additionalProperties=False)
_name=dict(type='string',minLength=1,maxLength=256)
_mesh=dict(_name,description='当前场景中精确的网格名或工坊部件编号')
_anchor=_object('id objectName',id=_name,objectName=_mesh,
    vertexIndices=_array(dict(type='integer',minimum=0,maximum=499999),1,4096),vertexGroup=_name)
_anchor['description']='原始顶点序号从 0 开始。顶点列表和顶点组必须二选一。'
_connection=_object('name anchorA anchorB maxDistance',name=_name,anchorA=_name,anchorB=_name,
    maxDistance=dict(type='number',minimum=0,maximum=1e9,description='按场景世界坐标计量的最大允许间距'))
_common=dict(frames=dict(_array(dict(type='integer',minimum=-1048574,maximum=1048574),2,12),
        description='严格递增的采样帧。检查后自动回到原帧。'),
    outputJson=dict(type='string',minLength=1,description='可省略。仅写新 JSON，默认在工作区保存。'))
PARAMS={
    'blender_inspect_motion':dict(_common,objectNames=_array(dict(_mesh,maxLength=1024),1,8)),
    'blender_inspect_attachments':dict(_common,anchors=_array(_anchor,2,32),connections=_array(_connection,1,32),
        baselineJson=dict(type='string',minLength=1,description='同一组选点、帧号和容差的旧证据文件，逐帧重算后比较。'))}
REQUIRED={'blender_inspect_motion':['frames','objectNames'],
          'blender_inspect_attachments':['frames','anchors','connections']}
RETURNS={'blender_inspect_motion':'report.samples 逐帧世界矩阵和求值后局部几何摘要，modifiers 原生缓存标记，outputJson 和 sha256',
         'blender_inspect_attachments':'report.connections 的最大间距、最差帧、超差帧，samples 和 anchorMotion，comparison 对照旧证据，outputJson 和 sha256。只查声明的采样点。'}
