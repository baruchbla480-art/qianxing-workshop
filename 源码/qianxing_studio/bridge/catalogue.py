"""把已经注册在工坊的命令和当前按钮参数交给 AI。执行仍调用原命令。"""
import bpy
from ..protocol.appearance import strict_bool

TOOL_NAMES={
    'workshop':'执行工坊命令','workshop_button':'读取或执行面板按钮','workshop_actions':'查看工坊命令',
    'catalog_search':'搜索素材','catalog_inspect':'查看素材详情','level_design_guide':'整理场景需求',
    'asset_recipes':'找成品或组合配方','editor_status':'连接与稿件状态',
    'scene_get':'读取当前稿','scene_replace':'整份替换','scene_patch':'批量改稿','scene_transform':'移动与阵列',
    'scene_manage':'管理多份稿','scene_query':'按范围找零件','scene_rollback':'回到早先版本',
    'scene_validate':'检查场景','scene_export':'导出千星文件',
    'viewport_get':'查看镜头','viewport_set':'设置镜头','selection_set':'设置选区',
    'viewport_capture':'拍一张','viewport_pick':'按画面点选','viewport_navigate':'转动镜头',
    'blender_version':'Blender 版本','blender_check_setup':'检查运行环境',
    'blender_describe_scene':'接缝和空间关系','blender_quality_report':'几何检查',
    'blender_compare_scenes':'对比两次修改','blender_fit_reference_camera':'用参考点配相机',
    'blender_compare_reference':'对照参考图','blender_inspect_asset':'检查模型',
    'blender_diagnose_topology':'定位破面','blender_render_evidence':'多面摄影','blender_render_scene':'相机正式出图',
    'render_async':'工坊后台拍摄','job_status':'看任务进度','job_cancel':'取消后台任务','job_pause':'暂停或继续下落',
    'job_list':'查看任务列表','preview_image':'读取预览图','add_object':'添加白模','place_object':'摆放原生模型',
    'checkpoint':'设置存点','measure':'量尺寸','check_collisions':'检查碰撞','undo':'撤销一步','redo':'重做一步',
    'download_request':'列出待下载清单','download_status':'查看下载确认'
}
from .routes import GROUPS
TOOL_NAMES.update({'qx_'+k:v[0] for k,v in GROUPS.items()})
BUTTONS={
    'create':'在光标处添加','frame':'在光标处压框','calibration':'方向与材质校准','edit':'改尺寸',
    'color':'上色','collision':'应用碰撞和攀爬','distance':'应用显示与远处运行','set_group':'更改分组',
    'finish':'应用颜色与材质','light':'光标处加灯','light_update':'改选中的灯','environment':'设置天色',
    'sky_update':'改选中的天色','import_gia':'读入 GIA 或 ZIP','catalog_search':'找本地素材',
    'export':'导出千星文件','preflight':'检查件数和原模型','verify':'读回来核对','query_page':'按范围找零件',
    'preview_custom':'预演手填命令','custom':'手填命令'
}
CORE={
    'primitives':'白模规格','create':'添加白模','edit':'修改零件','native':'放原生件','batch':'整批改稿',
    'settings':'工程设置','lock':'保护属性','hide':'隐藏或恢复','delete':'移除零件','copy':'复制零件',
    'info':'零件详情','select':'设置选择','snapshot':'读取未保存活稿','status':'活稿摘要','sync':'识别手改',
    'preview':'预演修改','discard':'放弃提案','rebase':'合并提案','proposals':'列出提案',
    'history_select':'定位历史改动','query_parts':'查找物件','query_nodes':'查询节点','calibration':'校准场',
    'frame':'外框','light':'灯光','environment':'天色','light_links':'关联灯具','light_report':'灯光体检',
    'render_views':'工坊看图','import_gia':'导入 GIA','preflight':'预检','export':'导出','verify':'回读核对',
    'route_point':'标记路径','gia_diff':'比较文件','gia_mode':'查看导出模式','gia_repack_source':'重包原稿',
    'painting':'图案分层、线稿和折画','model_preview':'预览模型','model_commit':'确定模型位置','model_cancel':'取消模型预览'
}
_ADDITIONS={}


def register_group(label,commands):
    """供新面板注册命令名与中文名称，不注册新的执行通道。"""
    if not isinstance(label,str) or not label.strip() or not isinstance(commands,dict):
        raise ValueError('需要分组名和命令名称表')
    if any(not isinstance(x,str) or not x.strip() for pair in commands.items() for x in pair):
        raise ValueError('命令名和说明需要非空文字')
    _ADDITIONS[label]=dict(commands)


def unregister_group(label):
    _ADDITIONS.pop(label,None)


def groups():
    from ..project import picking,assembly,recovery,linked,migrate,rebuild,variants
    from ..modeling import recipes
    from .. import workshop
    from ..protocol.blender_groups import actions
    from ..spatial import collisions
    from . import api
    def table(keys):return {key:TOOL_NAMES.get(key,key) for key in sorted(keys)}
    return {
        '活稿与造型':CORE,
        '新工坊':workshop.ACTIONS,
        '参数配方':recipes.TITLES,
        '命令与看图':table(api.COMMANDS),
        '选取与标注':table(picking.COMMANDS),
        '版本与存点':table(recovery._ACTIONS|recovery._READ),
        '组合与阵列':{**actions.TITLES,**table(actions.READS),**table(actions.ALIASES)},
        '联动改稿':linked.TITLES,'部位与接口':rebuild.TITLES,'手搭配方':assembly.TITLES,
        '迁入旧稿':table(migrate._COMMANDS),'碰撞与通行':table(collisions.COMMANDS),'备选方案':variants.TITLES,
        **_ADDITIONS
    }


def inventory(doc,r,actor):
    from .api import DENIED
    from .mcp_server import TOOLS
    needle=r.get('query','').strip().casefold()
    def match(*parts):return needle in ' '.join(parts).casefold()
    tools=[dict(name=t['name'],label=TOOL_NAMES.get(t['name'],t['name']))
           for t in TOOLS if match(t['name'],t['description'],TOOL_NAMES.get(t['name'],''))]
    buttons=[dict(action=k,label=label) for k,label in BUTTONS.items() if match(k,label)]
    commands=[dict(cmd=key,label=value,category=group) for group,entries in groups().items()
              for key,value in entries.items() if key not in DENIED and match(key,value,group)]
    return dict(project=doc.project_uid,revision=doc.revision,commands=commands,buttons=buttons,tools=tools,
                userOnly=sorted(DENIED-{'bridge_tool'}),message=f'{len(tools)} 个入口 · {len(commands)} 条工坊命令')


def button(doc,r,actor):
    from .api import run_request
    from ..ui import invoke_button
    action=r.get('action')
    if action not in BUTTONS:raise ValueError('请从 workshop_actions 选择一个面板按钮')
    if r.get('sceneId',doc.project_uid)!=doc.project_uid:raise ValueError('请切换到目标稿件')
    if r.get('revision',doc.revision)!=doc.revision:raise ValueError('稿件已被改动，请重新读取')
    req=invoke_button(bpy.context,action)
    if action=='custom' and (not isinstance(req,dict) or req.get('cmd') in {'workshop_button','bridge_tool','bridge_config'}):
        raise ValueError('请直接指定本次要执行的工坊命令')
    if req.get('cmd')=='edit' and 'id' not in req:
        active=bpy.context.active_object
        if not active or not active.get('qx_id'):raise ValueError('请先在当前稿件选中要改的零件')
        req['id']=active['qx_id']
    if req['cmd'] in ('create','edit','frame','calibration','light','environment'):
        req.update(project=doc.project_uid,revision=doc.revision)
        if r.get('op_id'):req['op_id']=r['op_id']
    if strict_bool(r.get('dryRun',True),'dryRun'):
        return dict(request=req,sceneId=doc.project_uid,revision=doc.revision,label=BUTTONS[action],
                    message=BUTTONS[action]+' · 已读面板参数，未执行')
    from .contracts import writing
    if writing(req['cmd'],req):
        req.update(project=doc.project_uid,revision=doc.revision,op_id=r.get('op_id'))
        for field in ('request_id','scope','selected_only','preview_only'):
            if field in r:req[field]=r[field]
    return run_request(req,actor)
