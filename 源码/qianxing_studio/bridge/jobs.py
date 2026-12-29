"""可取消的本机长任务。主线程只封存用户正在看的稿件，耗时的操作在专用进程里运行。
任务始终只写自己的新目录。取消先终止记录中的子进程并等待退出，再清理它的半成品。
"""
import atexit
from collections import OrderedDict
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
import uuid
import bpy
from ..config import WORK,checked_path,atomic_write

_JOBS=OrderedDict()
SUPPORTED={'.blend','.glb','.gltf','.fbx','.obj'}
IMAGES={'.png','.jpeg','.jpg','.webp','.tga','.tiff','.tif','.bmp','.exr'}


def _bytes(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf8')


def _redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type=='VIEW_3D':area.tag_redraw()


def _sandbox(folder):
    env=dict(os.environ,QIANXING_WORK=str(folder),QIANXING_AUTOSAVE='0',
             PYTHONNOUSERSITE='1',PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1')
    for key in ('BAS_VIEWPORT_CONNECTION','QIANXING_PID','PYTHONPATH','PYTHONHOME'):
        env.pop(key,None)
    for key in ('TEMP','TMP','HOME','APPDATA','LOCALAPPDATA','USERPROFILE',
                'BLENDER_USER_RESOURCES','BLENDER_USER_CONFIG','BLENDER_USER_DATAFILES',
                'BLENDER_USER_EXTENSIONS','BLENDER_USER_SCRIPTS'):
        user_dir=folder/'运行'/key
        user_dir.mkdir(parents=True,exist_ok=True)
        env[key]=str(user_dir)
    return env


def _family():
    return WORK/'后台任务'/str(os.getpid())


def _discard(tmp,key):
    root=_family().resolve()
    target=tmp.resolve()
    if (not target.is_relative_to(root) or target!=root/key or not key.isalnum() or tmp.is_symlink()):
        raise ValueError("任务目录已改变，停止清理")
    if target.exists():shutil.rmtree(target)


def _destination(request):
    if request.get('outputDir') and request.get('outputJson'):
        raise ValueError('请指定一个输出位置')
    if request.get('outputDir'):
        target=checked_path(Path(request['outputDir'])/'清单.json',{'.json'},write=True).parent
        if target.exists():raise ValueError('请选用新目录，已有文件夹不会被覆盖')
        return 'folder',target
    if request.get('outputJson'):
        target=checked_path(request['outputJson'],{'.json'},write=True)
        if target.exists():raise ValueError('已有报告不会被覆盖')
        return 'file',target
    return None,None


def _rebase(value,old,new):
    if isinstance(value,list):return [_rebase(v,old,new) for v in value]
    if isinstance(value,dict):return {k:_rebase(v,old,new) for k,v in value.items()}
    if isinstance(value,str):
        for base,dest,sep in [(str(old),str(new),os.sep),(old.as_posix(),new.as_posix(),'/')]:
            if value==base or value.startswith(base+sep):return dest+value[len(base):]
    return value


def _publish(job,result):
    kind,path=job['_output']
    if not kind:return result
    folder=job['_folder']
    if kind=='file':
        source=Path(result['reportFile']).resolve()
        if not source.is_relative_to(folder) or source.suffix!='.json':raise ValueError('未生成报告')
        if checked_path(path,{'.json'},write=True)!=path:raise ValueError('输出目录发生变化')
        atomic_write(path,source.read_bytes())
        result['reportFile']=str(path)
    else:
        source=folder/'输出'
        if not source.is_dir():raise ValueError('未生成图片或报告')
        if checked_path(path/'清单.json',{'.json'},write=True).parent!=path:raise ValueError('输出目录发生变化')
        path.parent.mkdir(parents=True,exist_ok=True)
        # 在本任务的副本中改写输出路径，再把整个新目录一次性移到交付位置。
        stage=folder/'发布'
        stage.mkdir()
        for item in source.rglob('*'):
            if not item.resolve().is_relative_to(source) or item.is_symlink():
                raise ValueError('本任务不发布外部链接')
            target=stage/item.relative_to(source)
            if item.is_dir():target.mkdir(exist_ok=True)
            elif item.suffix.lower()=='.json':
                target.write_bytes(_bytes(_rebase(json.loads(item.read_bytes()),source,path)))
            else:shutil.copyfile(item,target)
        if path.exists():raise ValueError('输出目录已存在')
        stage.rename(path)
        result=_rebase(result,source,path)
    return result


def start(doc,request,*,actor='user'):
    r={k:v for k,v in request.items() if not k.startswith('_')}
    drop=r['cmd']=='compute_async' and r['request']['cmd']=='asset_layout'
    if drop:
        from ..assets import physics
        from ..project import proposals
        from copy import deepcopy
        inner=r['request']=deepcopy(r['request'])
        stamp=physics.snapshot(doc,inner,actor)
        r['_layer']=bpy.context.view_layer.name
        if inner.get('op_id'):
            for item in reversed(_JOBS.values()):
                if (item.get('_physics',{}).get('op_id')==inner['op_id'] and
                        item['project']==doc.project_uid and item.get('_scene')==bpy.context.scene.as_pointer()):
                    if item['_physics']!=inner or item['_actor']!=actor:
                        raise ValueError('同一个操作编号已有不同的试排任务')
                    return _public(item)
            if proposals.replay(doc,inner) or any(p.op_id==inner['op_id'] for p in proposals.all_for(bpy.context.scene)):
                raise ValueError('试排编号已在使用，请核对原提案或历史')
    for item in _JOBS.values():
        if item['state']=='running' and (item.get('kind')=='physics')==drop:
            raise ValueError('上个任务还在运行。请等待完成，或先取消它')
    output=_destination(r)
    timeout=r.get('timeoutMs',600_000)
    if type(timeout)!=int or not 1000<=timeout<=1_800_000:raise ValueError('任务时限应在一秒至半小时之间')
    if r.get('source')=='gia' and r['cmd']!='render_async':raise ValueError('仅工坊还原图接受千星文件')
    for alias,field in [('candidate','candidateAssetPath'),('baseline','baselineAssetPath')]:
        if r.get(alias):r[field]=str(checked_path(r.pop(alias),{'.json'}))
        if r.get(field):r[field]=str(checked_path(r[field],SUPPORTED|{'.json'}))
    if r['cmd'] in ('blender_describe_scene','blender_quality_report') and r.get('scene'):
        r['input']=str(checked_path(r.pop('scene'),{'.json'}))
    key=uuid.uuid4().hex
    folder=checked_path(_family()/key/'任务.json',{'.json'},write=True).parent
    if bpy.context.mode!='OBJECT' and not r.get('input'):
        raise ValueError('请先退出编辑模式再拍摄或检查')
    if r.get('input'):
        formats=SUPPORTED|{'.json'} if r['cmd'] in ('blender_describe_scene','blender_quality_report') else SUPPORTED
        r['input']=str(checked_path(r['input'],formats))
    for field in ('reference','mask','headTexture'):
        if r.get(field):r[field]=str(checked_path(r[field],IMAGES))
    if r.get('source')=='gia':
        from ..io.receipts import current
        m=current(doc,r)
        from ..preview.render import file_frame
        guids,scope=file_frame(m,r.get('selected'))
        r.update(path=m['path'],_sha=m['sha256'],_scope=scope,_origins=m.get('origins',{}),
                 _guids=guids,_receipt=m.get('receipt'),_file_scope=m.get('scope',[]))
    folder.mkdir(parents=True,exist_ok=False)
    try:
        if r['cmd']=='compute_async' and r['request']['cmd']=='asset_sheet':
            # 子进程只读发起时的目录、编号与跨作品收藏，绝不反写用户偏好。
            for rel in ('素材目录.json','跨作品素材.json','projects/bindings.json'):
                path=WORK/rel
                if path.is_file():
                    source=checked_path(path,{'.json'})
                    if source!=path:raise ValueError('素材配置不能重定向')
                    atomic_write(folder/rel,source.read_bytes())
        if not r.get('input') and r.get('source')!='gia' and not (r['cmd']=='blender_compare_scenes' and r.get('candidateAssetPath')):
            source=folder/'活稿.blend'
            # libraries.write 会带入所有实际依赖，含未存盘材质和原生几何。
            bpy.data.libraries.write(str(source),{bpy.context.scene},path_remap='ABSOLUTE',fake_user=True,compress=False)
            r['input']=str(source)
            r['_scene']=bpy.context.scene.name
            r['_hidden']=[ob.name for ob in bpy.context.view_layer.objects if ob.hide_get() or not ob.visible_get()]
            if r['cmd']=='compute_async' and r['request']['cmd']=='look':
                from ..project.trial_scene import viewport
                space=viewport()
                if space:r['_hidden']=[ob.name for ob in bpy.context.view_layer.objects if not ob.visible_get(viewport=space)]
            r['_snapshot']=[doc.project_uid,doc.revision]
            r['_selected']=[ob.name for ob in bpy.context.selected_objects]
            if r['cmd']=='render_async':
                source=r.get('source','scene')
                if source not in ('scene','visible','export'):raise ValueError('请选择原稿、当前画面、导出内容或文件还原')
                from ..preview.render import subjects
                from ..project import live
                objects=subjects(doc,dict(bpy.context.scene.get(live.LINKS,{})),r,source)
                r['_included']=[ob.name for ob in objects if ob.type in ('MESH','CURVE','FONT','SURFACE')]
                if not r['_included']:raise ValueError('这个范围没有可拍摄的实物')
        (folder/'任务.json').write_bytes(_bytes(r))
        argv=[bpy.app.binary_path,'--background','--factory-startup','--offline-mode','--disable-autoexec',
              '--threads','2','--python-exit-code','7','--python',str(Path(__file__).with_name('worker.py')),
              '--',str(folder)]
        if r['cmd']=='compute_async' and r['request']['cmd'] in ('estimate','convert'):
            from ..desk import register_job
            register_job(bpy.context,key,r['request'])
        with (folder/'运行.log').open('xb') as log:
            proc=subprocess.Popen(argv,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                                  env=_sandbox(folder),cwd=folder,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except Exception:
        _discard(folder,key)
        raise
    job=dict(state='running',job=key,tool=r['cmd'],progress=0.,message='正在打开工作副本',
             project=doc.project_uid,revision=doc.revision,started=time.time(),_proc=proc,_folder=folder,
             _deadline=time.monotonic()+timeout/1000,_output=output)
    if drop:
        job.update(kind='physics',_physics=inner,_snapshot=stamp,_actor=actor,
                   _scene=bpy.context.scene.as_pointer(),message='准备物理下落')
    if r['cmd']=='compute_async' and r['request'].get('source')=='visible' and r['request']['cmd']=='look':
        from ..preview.recent import visible_view
        job['visible_view']=visible_view(bpy.context.scene)
    _JOBS[key]=job
    while len(_JOBS)>120:
        del _JOBS[next(k for k,v in _JOBS.items() if v['state']!='running')]
    if not bpy.app.timers.is_registered(tick):
        bpy.app.timers.register(tick,first_interval=.1,persistent=True)
    return _public(job)


def _public(job,details=False):
    reply={k:v for k,v in job.items() if not k.startswith('_')}
    if details and job['state']=='completed':
        reply['result']=json.loads(job.get('_offer') or (job['_folder']/'结果.json').read_bytes())
    return reply


def recent(limit=10):
    return [_public(job) for job in reversed(list(_JOBS.values())[-limit:])]


def _poll(job):
    if job['state']!='running':return
    proc=job['_proc']
    folder=job['_folder']
    exit_code=proc.poll()
    if exit_code is None:
        if not job.get('paused') and time.monotonic()>=job['_deadline']:
            _terminate(job)
            job.update(state='failed',message='任务已超时并停止，原稿未改动')
            return
        progress=folder/'进度.json'
        if progress.exists():
            try:
                rec=json.loads(progress.read_bytes())
                job.update(progress=rec['progress'],message=rec['message'])
                if job.get('kind')=='physics':job['message']=job['message'].split(' · ',1)[-1]
            except (OSError,ValueError,KeyError):pass
        return
    job.pop('_proc')
    job.update(ended=time.time())
    try:
        if exit_code:
            failure=folder/'失败.txt'
            reason=failure.read_text(encoding='utf8') if failure.is_file() else f"后台 Blender 退出码 {exit_code}"
            raise ValueError(reason)
        result=json.loads((folder/'结果.json').read_bytes())
        for path in result.get('images',[]):
            p=Path(path).resolve()
            if not p.is_relative_to(folder) or not p.is_file() or p.stat().st_size<24:
                raise ValueError('输出图片没有写完整')
        result=_publish(job,result)
        if job.get('kind')=='physics':
            from ..assets import physics
            if bpy.context.scene.as_pointer()!=job['_scene']:
                raise ValueError('物理下落期间稿件已变化，请回到原稿重试')
            # 定时器没有活动区域。试摆和选区校验需要原稿窗口的实际上下文。
            window=bpy.context.window
            area=next((a for a in window.screen.areas if a.type=='VIEW_3D'),None)
            with bpy.context.temp_override(window=window,area=area):
                result=physics.complete(job,result)
            job['_offer']=_bytes(result)
        if job['_output'][0]:atomic_write(folder/'结果.json',_bytes(result),replace=True)
        picture=result.get('picture')
        if picture:
            if picture not in result['images']:raise ValueError('主预览图缺失')
            job.update(picture=picture)
        job.update(state='completed',progress=1.,message='完成 · '+result.get('message',job['tool']),folder=str(folder))
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,AttributeError,ReferenceError) as exc:
        job.update(state='failed',message=str(exc),folder=str(folder))


def tick():
    active=False
    for job in _JOBS.values():
        if job['state']=='running':
            _poll(job)
            active=active or job['state']=='running'
    _redraw()
    return .25 if active else None


def _cancel(job):
    if job.get('kind')=='physics' and job['state']=='running':
        # 结果未交回当前稿时仍可取消，退出工坊也不能触发迟到的试摆。
        _terminate(job)
        return
    _poll(job)
    if job['state']=='running':_terminate(job)


def _terminate(job):
    proc=job['_proc']
    if proc.poll() is None:proc.terminate()
    try:proc.wait(timeout=1.5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)
    job.pop('_proc')
    job.update(state='cancelled',ended=time.time(),message='已取消，原稿没有被后台任务改动')
    try:_discard(job['_folder'],job['job'])
    except (ValueError,OSError) as exc:job['cleanup_error']=str(exc)


def control(r,actor="user",doc=None):
    if r['cmd']=='job_list':
        return dict(items=recent(120),message=f"本次共有 {len(_JOBS)} 个任务")
    job=_JOBS.get(r.get('job'))
    if not job:raise ValueError('找不到本次工坊启动的任务')
    if r['cmd']=='job_pause':
        from ..assets.emitter import set_pause
        if (doc is None or doc.project_uid!=job['project'] or r.get('project',job['project'])!=job['project']
            or job.get('_scene')!=bpy.context.scene.as_pointer()):raise ValueError('请切回发起下落的稿件')
        if actor!='user' and actor!=job.get('_actor'):raise PermissionError('不能暂停他人的下落任务')
        if type(r.get('paused'))!=bool:raise ValueError('暂停必须为布尔值')
        _poll(job)
        if job['state']!='running' or job.get('kind')!='physics':raise ValueError('只能暂停正在运行的下落任务')
        if {'grab','target','release'}.intersection(r):
            from ..assets.grab import control as move
            if not r.get('grab') or type(r.get('release',False))!=bool:raise ValueError('核对抓拖对象和放手值')
            move(job,doc,r)
        if bool(job.get('paused'))!=r['paused']:
            now=time.monotonic()
            set_pause(job,r['paused'])
            if r['paused']:job['_pause_started']=now
            else:job['_deadline']+=now-job.pop('_pause_started')
            job['paused']=r['paused']
    elif r['cmd']=='job_cancel':
        if r.get('project',job['project'])!=job['project']:raise ValueError('任务属于另一份稿')
        _cancel(job)
    else:_poll(job)
    result=_public(job,True)
    if r.get('includeImage',True) and job.get('picture'):
        from .api import picture
        try:result['media']=[picture(job['picture'])]
        except (OSError,ValueError) as exc:result['pictureNotice']=str(exc)
    return result


def shutdown():
    for job in _JOBS.values():
        if job['state']=='running':_cancel(job)
    if bpy.app.timers.is_registered(tick):bpy.app.timers.unregister(tick)


def exit_children():
    for job in _JOBS.values():
        process=job.get('_proc')
        if process is not None and process.poll() is None:
            try:_cancel(job)
            except (OSError,ValueError,subprocess.SubprocessError):pass


atexit.register(exit_children)
