"""把原稿的参数名翻成工坊面板上的文字。"""
import json
from .. import live

LABEL={
    'size':'长宽高','anchor':'支点','shape':'造型','width':'宽度','wall_height':'墙高','height':'高度',
    'thickness':'厚度','opening_width':'门洞宽','opening_height':'门洞高','opening_offset_x':'门洞偏移',
    'sill_height':'窗台高','min_pier_width':'最窄墙垛','add_frame':'保留边框','frame_width':'边框宽',
    'frame_depth':'边框深','frame_color':'边框色','frame_appearance':'边框外观','windows':'侧窗',
    'total_height':'楼梯总高','available_depth':'楼梯总深','target_riser':'每级目标高度',
    'min_tread':'最小踏面','solid_under':'底下实心','count':'数量','step':'间隔','step_rotation':'转角',
    'item':'重复件','skip_indices':'跳过序号','item_overrides':'单件改动','asset_id':'原件编号',
    'seat_on_ground':'贴地','proxy_size':'旧尺寸','depth':'进深','slope_x':'横坡','slope_z':'纵坡',
    'base_y':'基准高度','color':'颜色','appearance':'外观','collision':'碰撞','climbable':'允许攀爬',
    'semantic_role':'用途','export_group':'导出组','is_static':'静态'
}

_templates={}

def parametric(context):
    ob=context.active_object
    scene=context.scene
    if not ob or not str(ob.get('qx_id','')).startswith('old_') or live.KEY not in scene:return None
    # 面板重画不能反复解压一千多件的稿子。只缓存这一版中确实有参数的模板。
    key=(scene.session_uid,scene.get('qx_revision'),scene.get('qx_steps'))
    if key not in _templates:
        _templates.clear()
        doc=live.read(scene)
        _templates[key]={p.uid:p if p.kind=='group' else doc.parts.get(p.parent_uid)
                         for p in doc.active_parts() if p.source_meta.get('legacy_format')=='miliastra-scene.v1'}
    return _templates[key].get(ob['qx_id'])

def pick(scene,context):
    p=parametric(context)
    if not p:return
    values=p.params.get('legacy_parameters',{})
    key=scene.qx_legacy_key
    if key in values:scene.qx_legacy_value=json.dumps(values[key],ensure_ascii=False)

def controls(body,context):
    from ..recovery import _button
    from . import _decode
    scene=context.scene
    ob=context.active_object
    if ob and ob.type=='CAMERA' and str(ob.get('qx_id','')).startswith('old_'):
        _button(body,'从这台旧相机看','legacy_camera',icon='CAMERA_DATA',id=ob['qx_id'])
        return
    p=parametric(context)
    if not p:return
    params=p.params.get('legacy_parameters',{})
    if not params:return
    body.label(text='点参数，再填新值')
    for k,v in params.items():
        if k not in LABEL:continue
        r=body.row(align=True)
        action=r.operator('wm.context_set_string',text=LABEL[k],depress=scene.qx_legacy_key==k)
        action.data_path='scene.qx_legacy_key'
        action.value=k
        value=json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else str(v)
        if type(v)==bool:value='开' if v else '关'
        r.label(text=value if len(value)<19 else value[:17]+'…')
    body.prop(scene,'qx_legacy_key')
    body.prop(scene,'qx_legacy_value')
    key=scene.qx_legacy_key
    if not key:return
    try:value=_decode(scene.qx_legacy_value)
    except ValueError:
        body.label(text='请填参数值，文字带双引号')
        return
    _button(body,'调整'+LABEL.get(key,key),'legacy_parameters',id=p.uid,params={key:value})
