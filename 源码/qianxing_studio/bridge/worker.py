"""独立 Blender 子进程。仅有固定的离线检查、镜头和渲染操作，没有外来脚本入口。"""
import json
import os
from pathlib import Path
import sys
import bpy

sys.dont_write_bytecode=True
# 后台副本始终从发起任务的插件目录载入，不查询旧版插件或用户脚本。
import importlib.util
_package=Path(__file__).resolve().parents[1]
_spec=importlib.util.spec_from_file_location('qianxing_studio',_package/'__init__.py',submodule_search_locations=[str(_package)])
_module=importlib.util.module_from_spec(_spec)
sys.modules['qianxing_studio']=_module
_spec.loader.exec_module(_module)
DIR=Path(sys.argv[sys.argv.index('--')+1]).resolve()
from qianxing_studio.bridge.validation import (fit_reference_camera,compare_reference,diagnose_topology,
                                                inspect_asset,render_evidence,render_scene as authored,extract_scene_ir)

OUT=DIR/'输出'


def record(name,info):
    target=DIR/name
    tmp=target.with_suffix('.tmp')
    import time
    try:
        tmp.write_text(json.dumps(info,allow_nan=False,ensure_ascii=False,default=str),encoding='utf8')
        # Windows 上主进程可能正读取上一份进度。保留完整旧记录，等读句柄释放后原子换入。
        deadline=time.monotonic()+1.
        delay=.005
        while True:
            try:
                os.replace(tmp,target)
                return
            except PermissionError as exc:
                left=deadline-time.monotonic()
                if getattr(exc,'winerror',None) not in (5,32,33) or left<=0:
                    raise
                time.sleep(min(delay,left))
                delay=min(.05,2*delay)
    finally:
        tmp.unlink(missing_ok=True)


def step(progress,title):
    record('进度.json',dict(progress=progress,message=f'{progress:.0%} · {title}'))


def evidence(r):
    cmd=r['cmd']
    module={
        'blender_fit_reference_camera':fit_reference_camera,
        'blender_compare_reference':compare_reference,
        'blender_diagnose_topology':diagnose_topology,
        'blender_inspect_asset':inspect_asset,
        'blender_render_evidence':render_evidence,
    }[cmd]
    argv=['--input',r['input']]
    if module in (diagnose_topology,inspect_asset):
        target=DIR/'检查.json'
        argv+=['--output',str(target)]
        if module==diagnose_topology:
            if r.get('object'):argv+=['--object',r['object']]
            argv+=['--limit',str(r.get('limit',20))]
    else:
        target=OUT/{fit_reference_camera:'camera-fit.json',compare_reference:'comparison.json',
                    render_evidence:'evidence.json'}[module]
        argv+=['--output-dir',str(OUT)]
        for field,opt in [('camera','camera'),('width','width'),('height','height'),('mode','mode'),
                          ('maxRotationDeg','max-rotation-deg'),('maxTranslationRatio','max-translation-ratio'),
                          ('reference','reference'),('mask','mask'),('maxEdge','max-edge'),('resolution','resolution'),
                          ('materialMode','material-mode'),('presentation','presentation'),('headTexture','head-texture')]:
            if field in r:argv+=['--'+opt,str(r[field])]
        for field,opt in [('landmarks','landmarks-json'),('heldout','heldout-json'),('focusObjects','focus-objects'),
                          ('hideObjects','hide-objects-json')]:
            if field in r:argv+=['--'+opt,json.dumps(r[field],ensure_ascii=False,allow_nan=False)]
        for field,opt in [('frames','frames'),('views','views'),('animationViews','animation-views')]:
            if field in r:argv+=['--'+opt,','.join(str(v) for v in r[field])]
    sys.argv=[str(module.__file__),'--',*argv]
    step(.2,'正在检查工作副本')
    # 预览脚本也不允许合成器把文件写到输入工程中记录的旧路径。
    from bpy.app.handlers import persistent
    @persistent
    def limit_outputs(*_):
        authored.mute_file_outputs()
    bpy.app.handlers.load_post.append(limit_outputs)
    try:module.main()
    finally:
        if limit_outputs in bpy.app.handlers.load_post:bpy.app.handlers.load_post.remove(limit_outputs)
    result=json.loads(target.read_text(encoding='utf8'))
    files=sorted(OUT.glob('*.png')) if OUT.exists() else []
    preview=next((p for p in files if p.stem in ('contact_sheet','comparison')),files[0] if files else None)
    return dict(report=result,reportFile=str(target),images=list(map(str,files)),picture=str(preview) if preview else None,
                message={'blender_fit_reference_camera':'已生成独立的配相机稿','blender_compare_reference':'已对照参考图',
                         'blender_diagnose_topology':'已检查拓扑','blender_inspect_asset':'已检查资产',
                         'blender_render_evidence':'已拍摄多面图'}[cmd])


def render_scene(r):
    argv=['--input',r['input'],'--output-dir',str(OUT)]
    if r.get('inspectOnly'):argv.append('--inspect-only')
    if r.get('scene') or r.get('_scene'):argv.append('--scene='+r.get('scene',r.get('_scene','')))
    for key,flag in [('resolution','render-edge'),('maxEdge','max-edge'),('samples','samples'),
                     ('device','device'),('denoise','denoise'),('timeLimitSeconds','time-limit')]:
        if key in r:argv+=['--'+flag,str(r[key])]
    if r.get('camera') and r.get('cameras'):raise ValueError('请使用一种相机列表')
    if 'frame' in r and r.get('frames'):raise ValueError('请使用一种帧列表')
    cameras=r.get('cameras') or ([r['camera']] if r.get('camera') else [])
    for camera in cameras:argv.append('--camera='+camera)
    frames=r.get('frames') or ([r['frame']] if 'frame' in r else [])
    if frames:argv.extend(['--frames',*map(str,frames)])
    sys.argv=[str(authored.__file__),'--',*argv]
    step(.1,'检查镜头、灯、材质和外部依赖')
    authored.main(engine=r.get('engine'),progress=step)
    path=OUT/'render-manifest.json'
    report=json.loads(path.read_bytes())
    expected='preflight' if r.get('inspectOnly') else 'complete'
    if report['status']!=expected:raise ValueError('正式相机拍摄未完成')
    files=[row['path'] for row in report['renders']]
    return dict(report=report,reportFile=str(path),images=files,picture=files[0] if files else None,
                message=f'已拍摄 {len(files)} 张' if files else '拍摄预检完成')


def relationship(r):
    from qianxing_studio.bridge import relations
    def extract(filename):
        source=Path(filename)
        if source.suffix.lower()=='.json':return relations.read(source)
        inspect_asset.load_asset(source)
        if 'frame' in r:bpy.context.scene.frame_set(r['frame'])
        snapshot=extract_scene_ir.extract_scene()
        snapshot['source']=str(source)
        # 工坊活稿始终用稳定编号。外部模型沿用原版名称。
        if str(source)==r.get('input') and r.get('_scene') or 'qx_revision' in bpy.context.scene:
            mapping={x.name_full:x.get('qx_id',x.name_full) for x in bpy.context.scene.objects}
            for row in snapshot['objects']:
                row['id']=mapping[row['id']]
                row['parent']=mapping.get(row['parent'],row['parent'])
        return snapshot
    step(.2,'提取求值后的几何')
    options=relations._snake(r.get('options',{}))
    if r['cmd']=='blender_compare_scenes':
        before=extract(r.get('baselineAssetPath') or r['baseline'])
        step(.5,'提取修改后的几何')
        after=extract(r.get('candidateAssetPath') or r['input'])
        request=dict(baseline=before,candidate=after,options=options)
    else:
        request=dict(scene=extract(r['input']),options=options)
    step(.75,'检查接缝、关系和指定不变量')
    result=relations.execute(request)
    if 'scene' in request:relations._corrections(request['scene'],result)
    record('检查.json',dict(**request,report=result))
    return dict(report=result,reportFile=str(DIR/'检查.json'),images=[],message='场景检查完成')


def render_views(r):
    from qianxing_studio.preview import render
    names=r.get('views',render.DEFAULT)
    if not isinstance(names,(list,tuple)) or not names or len(set(names))!=len(names) or any(v not in render.VIEWS for v in names):
        raise ValueError('视角列表无效')
    mode=r.get('mode','studio')
    if mode not in ('studio','softbox','scene','daylight','sunset','night','overcast','interior','day','dusk'):
        raise ValueError('未知照明模式')
    samples=r.get('samples',8)
    if type(samples)!=int or not 1<=samples<=4096:raise ValueError('采样数不在 1 到 4096 之间')
    width=r.get('width',800)
    if type(width)!=int or not 256<=width<=4096:raise ValueError('图宽不在 256 到 4096 之间')
    included=set(r.get('_included',[]))
    objects=[o for o in bpy.context.scene.objects if o.name in included]
    if {o.name for o in objects}!=included:raise ValueError('看图副本与发起时的物体范围不符')
    images=[]
    for i,name in enumerate(names):
        step(.15+.78*i/len(names),f'拍第 {i+1}/{len(names)} 张 · {name}')
        opts=dict(views=[name],mode=mode,width=width,samples=samples)
        if r.get('source')=='gia':
            import hashlib
            if hashlib.sha256(Path(r['path']).read_bytes()).hexdigest()!=r['_sha']:raise ValueError('后台拍摄的核对文件已被替换')
            images.extend(render.restored(OUT,r['path'],guids=r.get('_guids'),origins=r['_origins'],**opts))
        else:images.extend(render.views(OUT,objects,**opts))
    picture=images[0]
    if len(images)>1:
        picture=str(OUT/'总览.png')
        render.create_contact_sheet([Path(path) for path in images],Path(picture),width)
        images.append(picture)
    return dict(images=images,picture=picture,checked_file=r.get('path') if r.get('source')=='gia' else None,
                source=r.get('source','scene'),file_scope=r.get('_file_scope'),receipt=r.get('_receipt'),
                included=r.get('_scope',list(dict.fromkeys(k for o in objects for k in
                      (json.loads(o.get('qx_sources','[]')) or [o.get('qx_id') or o.get('qx_shell')])))),message='已拍 '+str(len(names))+' 张',mode=mode)


def main():
    step(.03,'读取任务')
    r=json.loads((DIR/'任务.json').read_bytes())
    if r['cmd']=='compute_async':
        step(.1,'加载活稿、未保存修改和选区')
        _module.register()
        inspect_asset.load_asset(Path(r['input']))
        if bpy.context.scene.name!=r['_scene']:bpy.context.window.scene=bpy.data.scenes[r['_scene']]
        if r.get('_layer'):bpy.context.window.view_layer=bpy.context.scene.view_layers[r['_layer']]
        for ob in bpy.context.view_layer.objects:
            ob.hide_set(ob.name in r['_hidden'])
            ob.select_set(ob.name in r['_selected'])
        bpy.context.view_layer.update()
        status=_module.command(dict(cmd='status'))
        if [status['project'],status['revision']]!=r['_snapshot']:raise ValueError('工作副本和发起操作的稿件不符')
        step(.24,'正在处理 '+r['request']['cmd'])
        if r['request']['cmd']=='asset_layout':
            from qianxing_studio.assets import physics
            from qianxing_studio.project import live
            doc,obs,_=live.sync()
            request=r['request']
            # 子进程计算姿态和可选的独立动画。提案和采用权限由发起任务的会话管理。
            result=physics.plan(doc,obs,request['ids'],request['options'],progress=step)
            if request['options'].get('bake'):
                from qianxing_studio.assets import motion
                motion.as_project(result['placement']['animation'],DIR)
        else:
            result=_module.command(r['request'])
        if result.get('picture'):
            if result.get('images'):result['single_image']=result['images'][0]
            result['images']=[result['picture']]
        result.update(computed=r['request']['cmd'],project=status['project'],revision=status['revision'])
    elif r['cmd']=='blender_render_scene':
        result=render_scene(r)
    elif r['cmd'] in ('blender_compare_scenes','blender_describe_scene','blender_quality_report'):
        result=relationship(r)
    elif r['cmd']=='render_async':
        if r.get('source')!='gia':
            inspect_asset.load_asset(Path(r['input']))
            if r.get('_scene') and bpy.context.scene.name!=r['_scene']:
                bpy.context.window.scene=bpy.data.scenes[r['_scene']]
        result=render_views(r)
    else:
        result=evidence(r)
    step(.98,'检查结果')
    record('结果.json',result)


if __name__=='__main__':
    try:main()
    except (Exception,SystemExit) as exc:
        (DIR/'失败.txt').write_text(str(exc)[:800] or type(exc).__name__,encoding='utf8')
        raise
