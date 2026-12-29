"""千星工坊的历史和恢复。只有主线程能改 Blender。磁盘仅有不可变的备份，
记录、撤销、计量和导出仍由主稿中的 ProjectDocument 持有。
"""
import base64
import json
import os
import time
import zlib
import bpy
from bpy.app.handlers import persistent

from .. import live
from . import archive, assets, restore, sources, copies
from .sources import check_sources

_ENABLED=os.environ.get('QIANXING_AUTOSAVE','0' if bpy.app.background else '1')=='1'
_RUNNING=False
_CHANGED={}
_NOTE={}
_RECENT={}
_READ={'inspect_project','list_recoveries','recovery_status','list_checkpoints','list_revisions',
       'scene_history','inspect_revision'}
_ACTIONS={'restore_part','save','recovery_copy','checkpoint','drop_checkpoint','recovery_start','recovery_stop',
          'restore_revision','restore_checkpoint','scene_rollback','restore_property','restore_attribute',
          'check_sources','save_snapshot'}

def is_read_only(cmd):return cmd in _READ
def handles(cmd):return cmd in _ACTIONS or cmd in _READ
def replaying(doc,r):return restore.replay_target(doc,r) is not None

def _save(scene,doc,obs):
    global _RUNNING
    if _RUNNING:raise ValueError('工坊正在保存，稍后再试')
    _RUNNING=True
    try:
        raw=zlib.decompress(base64.b64decode(scene[live.KEY],validate=True))
        data=assets.capture(scene,doc,obs)
        order=assets.edge_order(scene,doc,obs,data)
        key,meta=archive.write(scene,doc,raw,data,edges=order)
        _NOTE.pop(scene.as_pointer(),None)
        return key,meta
    finally:_RUNNING=False

def on_write(scene,doc,obs):
    if scene.get('qx_trial_copy') or not _ENABLED or _RUNNING:return
    try:
        _save(scene,doc,obs)
        _CHANGED.pop(scene.as_pointer(),None)
    except Exception as exc:
        _NOTE[scene.as_pointer()]=str(exc)
        raise

def _remember(scene,rows):
    _RECENT[scene.as_pointer()]=rows[:20]

def read_only(r):
    cmd=r['cmd']
    scene=bpy.context.scene
    if cmd=='inspect_project':return copies.inspect_project(r)
    if cmd=='list_recoveries':
        reply=archive.scan(r.get('project'),r.get('limit',20))
        _remember(scene,reply['versions'])
        return dict(reply,message=f"找到 {len(reply['versions'])} 份留底 · {len(reply['errors'])} 项需检查")
    names=archive.named(scene)
    if cmd=='list_checkpoints':
        return dict(checkpoints=names,limit=archive.CAP,message=f'命名点 {len(names)} / {archive.CAP}')
    if cmd=='recovery_status':
        return dict(enabled=_ENABLED,snapshot=scene.get(archive.HEAD),checkpoints=names,
                    warning=_NOTE.get(scene.as_pointer()),pending=scene.as_pointer() in _CHANGED,
                    message='自动留底已开' if _ENABLED else '自动留底已关')
    if live.KEY not in scene:
        if cmd=='inspect_revision':raise ValueError('当前没有可查看的工坊版本')
        return dict(versions=[],checkpoints={},message='当前稿件还没有留底')
    doc=live.read(scene)
    if cmd=='inspect_revision':return restore.preview(doc,r)
    items=archive.versions(scene,doc.project_uid,r.get('limit',20))
    _remember(scene,items)
    return dict(versions=items,checkpoints=names,project=doc.project_uid,revision=doc.revision,
                message=f'显示最近 {len(items)} 个版本')

def dispatch(doc,obs,r,actor='user'):
    global _ENABLED
    cmd=r['cmd']
    scene=bpy.context.scene
    if is_read_only(cmd):return read_only(r)
    if cmd=='check_sources':
        report=check_sources(doc,obs,None)
        return dict(items=report,message=f'核了 {len(report)} 份来源记录')
    if cmd=='recovery_stop':
        _ENABLED=False
        _CHANGED.clear()
        return read_only(dict(cmd='recovery_status'))
    if cmd in ('save','recovery_copy'):
        if cmd=='save':check_sources(doc,obs,None)
        return copies.save(doc,r,verify=cmd=='recovery_copy')
    if cmd=='drop_checkpoint':
        names=archive.named(scene)
        name=r.get('name') or r.get('checkpoint')
        if name not in names:raise ValueError('找不到这个名字')
        names.pop(name)
        scene[archive.BOOK]=archive.packed(names).decode('utf8')
        return dict(checkpoints=names,message='已移除名字，仍可从版本历史找回')
    if cmd in ('recovery_start','save_snapshot','checkpoint'):
        if cmd=='checkpoint':
            names=archive.named(scene)
            name=r.get('name','')
            if not isinstance(name,str) or not name.strip() or len(name.strip())>80:raise ValueError('给存点起个名字，1 到 80 字')
            if len(names)>=archive.CAP and name.strip() not in names:
                raise ValueError('已存满 8 个名字，请沿用一个旧名或先去掉一个')
        key,meta=_save(scene,doc,obs)
        if cmd=='checkpoint':
            row=archive.name_point(scene,doc.project_uid,name,key)
            _ENABLED=True
            return dict(row,message='存点 · '+name.strip())
        if cmd=='recovery_start':_ENABLED=True
        return dict(archive.describe(key,meta),enabled=_ENABLED,message=f'已留底 · 第 {doc.revision} 版')
    if replaying(doc,r):return restore.replay(doc,obs,r,actor,_save)
    if cmd not in _ACTIONS:raise ValueError('没有该恢复动作')
    return restore.restore(doc,obs,r,actor,_save)

@persistent
def _loaded(unused):
    _CHANGED.clear()
    _NOTE.clear()
    _RECENT.clear()
    sources.mark_active()

@persistent
def _saved(*args):
    if _RUNNING:return
    if bpy.data.filepath:
        written=bpy.context.blend_data.filepath
        if not args or not isinstance(args[0],str) or args[0]==written:sources.mark_active()

@persistent
def _save_pre(*args):
    if _RUNNING or not _ENABLED:return
    scene=bpy.context.scene
    if not scene or live.KEY not in scene:return
    try:
        doc,obs,changes=live.sync()
        if not changes and not scene.get(archive.HEAD):_save(scene,doc,obs)
    except Exception as exc:_NOTE[scene.as_pointer()]=str(exc)

@persistent
def _dirty(scene,graph):
    if not _ENABLED or _RUNNING or not scene or scene!=bpy.context.scene:return
    if live.KEY not in scene:return
    watched=(bpy.types.Object,bpy.types.Mesh,bpy.types.Curve,bpy.types.Camera,bpy.types.Light,
             bpy.types.Material,bpy.types.Image,bpy.types.NodeTree,bpy.types.Collection)
    if any(isinstance(u.id,watched) for u in graph.updates):
        _CHANGED[scene.as_pointer()]=time.monotonic()

@persistent
def _undone(*args):
    if _ENABLED and bpy.context.scene and live.KEY in bpy.context.scene:
        _CHANGED[bpy.context.scene.as_pointer()]=time.monotonic()

def _settle():
    """避开视口拖动、未提交的编辑网格与渲染过程，停下后对实际场景重新取指纹。"""
    if not _ENABLED or _RUNNING or not _CHANGED:return .4
    ctx=bpy.context
    if not ctx.scene or ctx.mode!='OBJECT' or bpy.app.is_job_running('RENDER'):return .4
    if ctx.window_manager and any(w.modal_operators for w in ctx.window_manager.windows):return .35
    key=ctx.scene.as_pointer()
    if key not in _CHANGED or time.monotonic()-_CHANGED[key]<.4:return .24
    _CHANGED.pop(key,None)
    try:
        doc,obs,changes=live.sync()
        if not changes and (key in _NOTE or not ctx.scene.get(archive.HEAD)):_save(ctx.scene,doc,obs)
    except Exception as exc:
        _NOTE[key]=str(exc)
        _CHANGED[key]=time.monotonic()+2.
    return .38

_HANDLERS=(('load_post',_loaded),('save_pre',_save_pre),('save_post',_saved),('depsgraph_update_post',_dirty),
           ('undo_post',_undone),('redo_post',_undone))

def register():
    if not hasattr(bpy.types.Scene,'qx_checkpoint_name'):
        bpy.types.Scene.qx_checkpoint_name=bpy.props.StringProperty(name='存点名',maxlen=80,default='第一稿')
        bpy.types.Scene.qx_restore_choice=bpy.props.EnumProperty(name='只取回',items=[
            ('appearance.color','颜色','保留材质参数和手调尺寸'),('appearance','全部外观','包括颜色、材质和表面'),
            ('location','位置','世界坐标'),('rotation_euler','转角','世界转角'),('size','尺寸','局部三轴'),
            ('size.0','宽度','局部 X 轴'),('size.1','进深','局部 Y 轴'),('size.2','高度','局部 Z 轴'),
            ('material_slot','材质槽','登记的槽位'),('collision','碰撞','是否有碰撞'),('climbable','攀爬','是否能攀爬'),
            ('locks','锁定项','恢复记录中的锁定设置'),('params','全部参数','受当前锁保护'),
            ('custom','指定一项','输入登记过的属性路径')],default='appearance.color')
        bpy.types.Scene.qx_restore_field=bpy.props.StringProperty(name='指定属性',default='params.width',
             description='输入一个登记过的参数路径，例如 params.width')
        bpy.types.Scene.qx_old_project=bpy.props.StringProperty(name='旧稿',subtype='FILE_PATH')
    for tag,fn in _HANDLERS:
        hooks=getattr(bpy.app.handlers,tag)
        if fn not in hooks:hooks.append(fn)
    if hasattr(bpy.data,'filepath'):sources.mark_active()
    elif not bpy.app.timers.is_registered(sources.mark_active):bpy.app.timers.register(sources.mark_active,first_interval=0.)
    if not bpy.app.timers.is_registered(_settle):
        bpy.app.timers.register(_settle,first_interval=.6,persistent=True)

def unregister():
    if bpy.app.timers.is_registered(sources.mark_active):bpy.app.timers.unregister(sources.mark_active)
    if bpy.app.timers.is_registered(_settle):bpy.app.timers.unregister(_settle)
    for tag,fn in _HANDLERS:
        hooks=getattr(bpy.app.handlers,tag)
        if fn in hooks:hooks.remove(fn)
    for name in ('qx_checkpoint_name','qx_restore_choice','qx_restore_field','qx_old_project'):
        if hasattr(bpy.types.Scene,name):delattr(bpy.types.Scene,name)
    _CHANGED.clear()
    _RECENT.clear()
    _NOTE.clear()

def _button(layout,label,command,icon='NONE',**params):
    action=layout.operator('qx.execute',text=label,icon=icon)
    action.payload=json.dumps(dict(cmd=command,**params),ensure_ascii=False)

def _actions(layout,scene,context,row,label):
    line=layout.row(align=True)
    key=row['snapshot']
    args=dict(snapshot=key,project=row['project'])
    current=scene.get('qx_revision')
    line.label(text=label)
    if row['project']==scene.get('qx_recovery_project'):
        _button(line,'看差异','inspect_revision',**args)
        _button(line,'','recovery_copy','FILE_BACKUP',**args)
        edit=layout.row(align=True)
        _button(edit,'取回整版','restore_revision',revision=current,**args)
        ob=context.active_object
        if ob and ob.get('qx_id'):
            field=scene.qx_restore_field if scene.qx_restore_choice=='custom' else scene.qx_restore_choice
            _button(edit,'只取一项','restore_attribute',attribute=field,id=ob['qx_id'],revision=current,**args)
    else:_button(line,'另存恢复稿','recovery_copy','FILE_BACKUP',**args)

def draw(layout,context):
    scene=context.scene
    head,body=layout.panel('QX_RECOVERY_BOOK',default_closed=True)
    head.label(text='存点和找回旧稿',icon='RECOVER_LAST')
    if body is None:return
    issue=_NOTE.get(scene.as_pointer())
    if issue:
        box=body.box()
        box.alert=True
        box.label(text='自动留底未完成',icon='ERROR')
        for n in range(0,min(len(issue),144),22):box.label(text=issue[n:n+22])
    row=body.row(align=True)
    _button(row,'暂停自动留底' if _ENABLED else '开启自动留底','recovery_stop' if _ENABLED else 'recovery_start')
    _button(row,'另存并核对','recovery_copy','FILE_BACKUP')
    row=body.row(align=True)
    row.prop(scene,'qx_checkpoint_name',text='')
    _button(row,'存为命名点','checkpoint',name=scene.qx_checkpoint_name)
    body.prop(scene,'qx_restore_choice')
    if scene.qx_restore_choice=='custom':body.prop(scene,'qx_restore_field')
    try:
        for name,row in archive.named(scene).items():
            box=body.box()
            _actions(box,scene,context,row,name)
            _button(box,'去掉这个名字','drop_checkpoint',name=name)
    except ValueError as exc:body.label(text=str(exc),icon='ERROR')
    row=body.row(align=True)
    _button(row,'当前稿历史','list_revisions')
    _button(row,'找未存的稿子','list_recoveries')
    for row in _RECENT.get(scene.as_pointer(),()):
        _actions(body,scene,context,row,f"{row['name']} · {row['revision']} · {row['count']} 件")
    row=body.row(align=True)
    row.prop(scene,'qx_old_project',text='')
    _button(row,'只读查看','inspect_project',path=bpy.path.abspath(scene.qx_old_project) if scene.qx_old_project else bpy.data.filepath)
