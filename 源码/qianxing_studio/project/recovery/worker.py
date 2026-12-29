"""仅供 --background --disable-autoexec 的独立进程使用，绝不打开主窗口中的稿件。"""
import sys
import json
import traceback
from pathlib import Path
import bpy
# 后台副本始终从发起任务的插件目录载入，不查询旧版插件或用户脚本。
import importlib.util
_package=Path(__file__).resolve().parents[2]
_spec=importlib.util.spec_from_file_location('qianxing_studio',_package/'__init__.py',submodule_search_locations=[str(_package)])
_module=importlib.util.module_from_spec(_spec)
sys.modules['qianxing_studio']=_module
_spec.loader.exec_module(_module)
from qianxing_studio.config import checked_path
from qianxing_studio.project import live, transaction
from qianxing_studio.project.schema import ProjectDocument
from qianxing_studio.project.recovery import archive as store, assets
from qianxing_studio.commands import factory

def open_copy(path):
    path=checked_path(path,{'.blend'})
    if bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)!={'FINISHED'}:
        raise ValueError('无法重开副本')
    bpy.context.preferences.filepaths.use_scripts_auto_execute=False
    bpy.context.preferences.filepaths.file_preview_type='NONE'
    return bpy.context.scene

def inspect(scene):
    if live.KEY not in scene:
        return dict(name=scene.name,count=len(scene.objects),registered=False,revision=None,project=None)
    doc=live.read(scene)
    return dict(name=doc.name,count=len(doc.active_parts()),registered=True,
                revision=doc.revision,project=doc.project_uid,checkpoints=store.named(scene))

def rebuild(args):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene=bpy.context.scene
    doc,meta=store.load(args['project'],args['snapshot'])
    active={p.uid:p for p in doc.active_parts()}
    changes=live.compare({},active)
    original=ProjectDocument(project_uid=doc.project_uid)
    transaction.validate(original,doc,changes)
    retained=set()
    with assets.loaded(scene,doc,meta['assets'],retained) as raw:
        missing={p.uid for p in active.values() if p.kind=='manual'}-set(raw)
        if missing:raise ValueError('历史遗漏了手工模型，停止恢复')
        make=assets.with_edges(factory,doc.project_uid,meta,scene)
        transaction.apply(original,doc,{},changes,make,restored=raw)
        retained.update(raw)
    scene[store.HEAD]=args['snapshot']
    scene['qx_recovery_project']=doc.project_uid
    expected,_=store.load(args['project'],args['snapshot'])
    for p in expected.active_parts():
        measured=doc.parts[p.uid]
        if p.mesh_digest!=measured.mesh_digest:
            raise ValueError('还原后的网格指纹不符 '+p.name)
        if p.source_meta['observed']['materials']!=measured.source_meta['observed']['materials']:
            raise ValueError('还原后的材质指纹不符 '+p.name)
        for field in ('location','rotation_euler','scale','size'):
            if not live.same(getattr(p,field),getattr(measured,field)):raise ValueError('还原的变换不符 '+p.name)
    return scene

def inventory():
    ids=sorted((ob.name,ob.type,ob.get('qx_id','')) for ob in bpy.context.scene.objects)
    return store.sha(store.packed(ids))

def verify_links():
    missing=[]
    for img in bpy.data.images:
        if img.source=='FILE' and img.users and img.filepath and not img.packed_file:missing.append(img.name)
    for lib in bpy.data.libraries:
        if lib.users_id and not lib.packed_file:missing.append(lib.name)
    if missing:raise ValueError('仍有未打包的引用 '+ '、'.join(missing[:6]))

def process(args):
    if not bpy.app.background or bpy.context.preferences.filepaths.use_scripts_auto_execute:
        raise ValueError('只能在关闭自动脚本的独立后台里核对恢复稿')
    if args['cmd']=='harbor':
        from qianxing_studio.project.recovery import harbor
        source=checked_path(args['source'],{'.blend'})
        if store.file_sha(source)!=args['sha256']:raise ValueError('旧稿实物已换，请重新选择')
        return harbor.probe(source,args.get('anchors',{}),args.get('views',[]))
    scene=rebuild(args) if args['cmd']=='rebuild' else open_copy(args['source'])
    before=inspect(scene)
    if args['cmd']=='inspect':return before
    if any(args[k]!=before[k] for k in ('project','revision','count') if k in args):
        raise ValueError('副本与请求的工程或版本不一致')
    digest=inventory()
    out=checked_path(args['output'],{'.blend'},write=True)
    if out.exists():raise ValueError('验证临时名已被占用')
    if bpy.ops.file.pack_all()!={'FINISHED'}:raise ValueError('依赖打包未完成')
    if any(lib.users_id for lib in bpy.data.libraries):
        # append 的弱引用不是链接库。真实链接打包只接受相对路径，在这份独立副本中转换。
        if bpy.ops.file.make_paths_relative()!={'FINISHED'}:raise ValueError('未能转换副本中的外链路径')
        if bpy.ops.file.pack_libraries()!={'FINISHED'}:raise ValueError('外链库打包未完成')
    verify_links()
    bpy.context.preferences.filepaths.file_preview_type='NONE'
    if bpy.ops.wm.save_as_mainfile(filepath=str(out),check_existing=False,copy=True,compress=True,
                                    relative_remap=True,show_save_modified_images_dialog=False)!={'FINISHED'}:
        raise ValueError('恢复稿未写出')
    scene=open_copy(out)
    if inspect(scene)!=before or inventory()!=digest:raise ValueError('重开后原件名单或版本有变化')
    verify_links()
    return dict(before,inventory=digest,sha256=store.file_sha(out),reopened=True)

if __name__=='__main__':
    try:
        data=process(json.loads(sys.argv[sys.argv.index('--')+1]))
        print('QX_RESULT '+json.dumps(data,ensure_ascii=True),flush=True)
    except Exception as error:
        print('QX_ERROR '+json.dumps(str(error),ensure_ascii=True),flush=True)
        raise
