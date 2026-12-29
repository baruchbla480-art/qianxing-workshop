"""固定本机来源，原版无独立分发许可，不把程序复制进安装包。"""
from pathlib import Path
from hashlib import sha256
import json,os,subprocess,base64,shutil
from ..config import checked_path,ROOT,WORK,LIBRARY,atomic_write,available


def _pinned(root,pins):
    for rel,pin in pins.items():
        path=(root/rel).resolve()
        if not path.is_relative_to(root) or not path.is_file() or sha256(path.read_bytes()).hexdigest()!=pin:
            raise ValueError('原版动画器未找到或与已核对版本不同 '+rel)


def _native(r,file):
    return bool(file.get('app')=='miliastra-animator' or r.get('project_format')=='animator'
                or 'timeline' in r or r.get('return_project') or r.get('list_commands') or r.get('project_name'))

def run(r):
    from ..bridge.animation_contract import PARAMS,EDITABLE
    from ..bridge.mcp_server import _deep
    if r.get('save_project') and (r.get('write') or r.get('playback') or r.get('preview_only')):
        raise ValueError('请单独另存动作工程')
    if r.get('playback') and (r.get('write') or r.get('times') or r.get('preview_only')):
        raise ValueError('另存播放稿请单独操作，不与另存运动器、试算或自选时间点混用')
    saved=None
    file={}
    if r.get('project_path'):
        saved=checked_path(r['project_path'],{'.json'})
        if saved.stat().st_size>162*1024**2:raise ValueError('动作工程过大')
        file=json.loads(saved.read_bytes())
        if not isinstance(file,dict) or not (file.get('format')=='qx-motion-1' or file.get('app')=='miliastra-animator'):
            raise ValueError('动作工程格式无效')
    native=_native(r,file)
    document=file.get('app')=='miliastra-animator'
    if native and r.get('project_format')=='qx-motion-1':
        raise ValueError('完整工程和时间轴编辑不能降级成参数文件')
    if saved and not native and (r.get('write') or r.get('playback') or r.get('save_project') or EDITABLE.intersection(r)):
        raise ValueError('请先打开工程再编辑或另存')
    src=checked_path(r['path'],{'.gia'}) if r.get('path') else None
    if src is None and not (file.get('gia') or document):raise ValueError('请选择动作源 GIA 或完整工程')
    base=LIBRARY.parent.parent.parent
    bundled=ROOT/'本机依赖/动画'
    if not bundled.is_dir():bundled=base/'千星工坊/本机依赖/动画'
    engine=Path(os.environ.get('QIANXING_ANIMATOR',bundled)).resolve()
    if not engine.is_dir():raise ValueError('需要本机 Miliastra Animator，设置 QIANXING_ANIMATOR 指向已核对原库')
    if src and src.stat().st_size>64*1024**2:raise ValueError('动画输入大于 64 MiB，请分组处理')
    data=src.read_bytes() if src else base64.b64decode(file.get('gia') or '',validate=True)
    if len(data)>64*1024**2:raise ValueError('工程内嵌 GIA 过大')
    if src and document and file.get('gia') and data!=base64.b64decode(file['gia'],validate=True):
        raise ValueError('GIA 与原动画工程内嵌的原件不一致')
    if not data and (r.get('playback') or r.get('write')):raise ValueError('需要有 GIA 的工程才能另存播放或运动器')
    identity=sha256(data).hexdigest()
    edits={k:r[k] for k in EDITABLE if k in r}
    if saved and not document:
        if file['sha256']!=identity:raise ValueError('动作工程与 GIA 不符')
        edits={**file['edits'],**edits}
    _deep(edits,dict(type='object',properties={k:PARAMS[k] for k in EDITABLE},additionalProperties=False),'动作工程')
    pins=json.loads(Path(__file__).with_name('animator_sources.json').read_bytes())
    if edits.get('retarget') or edits.get('paths') or edits.get('autorig'):
        pins.update(json.loads(Path(__file__).with_name('motion_sources.json').read_bytes()))
    _pinned(engine,pins)
    node=os.getenv('QIANXING_NODE') or shutil.which('node')
    if not node:raise ValueError('本机动画器需要 Node 24')
    script=Path(__file__).with_name('animation.mjs')
    payload={**edits,**{k:r[k] for k in ('times','write','playback') if k in r}}
    editor_dir=None
    if native:
        editor_dir=Path(os.environ.get('QIANXING_ANIMATOR_EDITOR',base/'草稿/参考仓库/上游最新/动画')).resolve()
        _pinned(editor_dir,json.loads(script.with_name('editor_sources.json').read_bytes()))
        payload.update(animator=True,filename_gia=src.name if src else saved.stem+'.gia')
        if document:payload['document']=file
        payload.update({k:r[k] for k in ('timeline','project_name','return_project','list_commands','save_project') if k in r})
    ref=None
    if edits.get('retarget'):
        types={'.anim','.bvh','.glb','.vrm','.vrma','.gltf','.fbx','.dae'}
        if saved and not document and file.get('take') and 'retarget' not in r:
            ext=Path(edits['retarget']['file']).suffix.lower()
            if ext not in types:raise ValueError('未知内嵌动作格式')
            raw=base64.b64decode(file['take'],validate=True)
            motion=Path('动作素材'+ext)
        else:
            motion=checked_path(edits['retarget']['file'],types)
            if motion.stat().st_size>32*1024**2:raise ValueError('动作素材过大')
            raw=motion.read_bytes()
        if len(raw)>32*1024**2:raise ValueError('动作素材过大')
        ref=sha256(raw).hexdigest()
        if saved and not document and 'retarget' not in r and ref!=file.get('motion'):raise ValueError('重定向来源已变化，请重新指定并核对')
        if motion.suffix.lower() in ('.fbx','.dae'):
            from .motion_import import convert
            stream=convert(raw,motion.suffix.lower())
            payload.update(motion=base64.b64encode(stream).decode(),filename='clip.glb')
        else:payload.update(motion=base64.b64encode(raw).decode(),filename=motion.name)
    modules=script.parent
    three=modules.parent/'vendor/pascal/deps/three/build'
    payload['data']='' if document and file.get('gia') else base64.b64encode(data).decode()
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('NODE_')}
    paths=[script,modules/'motion.mjs',modules/'bvh.mjs',three,engine]
    if native:paths.extend((editor_dir,modules/'animator_project.mjs',modules/'animator_view.mjs'))
    proc=subprocess.run([node,'--permission',*('--allow-fs-read='+str(p) for p in paths),
          '--max-old-space-size=768',str(script),str(engine),*([str(editor_dir)] if native else [])],
          input=json.dumps(payload,allow_nan=False,ensure_ascii=False).encode(),
          capture_output=True,timeout=120,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if proc.returncode:
        err=proc.stderr.decode('utf8','replace')
        raise ValueError('动画器拒绝 '+next((s for s in err.splitlines() if 'Error:' in s or 'Error [' in s),err[:400]))
    result=json.loads(proc.stdout)
    result['sha256']=identity
    if native and r.get('save_project'):
        from ..protocol.files import candidate
        name=(saved or src).stem.removesuffix('.animator')+'.animator.json'
        dst=candidate(checked_path(WORK/'动作'/name,{'.json'},write=True),'.animator.json',set(),False)
        content=json.dumps(result['document'],allow_nan=False,ensure_ascii=False,separators=(',',':')).encode()
        if len(content)>162*1024**2:raise ValueError('工程超过工坊本地读取上限，未写文件')
        atomic_write(dst,content)
        if not r.get('return_project'):result.pop('document')
        result.update(project_path=str(dst),message='已另存完整动画工程 '+str(dst))
    elif r.get('save_project'):
        dst=available(checked_path(WORK/'动作'/(src.stem+' · 动作工程.json'),{'.json'},write=True))
        content=json.dumps(dict(format='qx-motion-1',sha256=identity,edits=edits,motion=ref,gia=payload['data'],take=base64.b64encode(raw).decode() if ref else None),allow_nan=False,ensure_ascii=False).encode()
        if len(content)>162*1024**2:raise ValueError('请拆分动作后再保存')
        atomic_write(dst,content)
        if dst.read_bytes()!=content:raise ValueError('动作工程写入不完整')
        result.update(project_path=str(dst),message='已另存 '+str(dst))
    elif saved and not native:
        if not r.get('preview_only'):
            def extract(name,blob):
                dest=available(checked_path(WORK/'动作'/name,{Path(name).suffix},write=True))
                atomic_write(dest,blob)
                if dest.read_bytes()!=blob:raise ValueError('内嵌文件复核失败')
                return str(dest)
            if not src:result['source_path']=extract('工程原件.gia',data)
            if ref and file.get('take'):edits['retarget']['file']=extract(motion.name,raw)
        result.update(edits=edits,message='已核对原件并读取 '+str(saved))
    elif r.get('playback'):
        from .motion_preview import bake
        result.update(bake(src or saved,data,result))
    elif r.get('write'):
        blob=base64.b64decode(result.pop('data'),validate=True)
        dst=available(checked_path(WORK/'动作'/((src or saved).stem+' · 动作.gia'),{'.gia'},write=True))
        atomic_write(dst,blob)
        if dst.read_bytes()!=blob:raise ValueError('动画文件写入与原版输出不符')
        result.update(path=str(dst),message='已另存 '+str(dst))
    elif native:
        state=result['editing']
        result['message']=f"原版工程 · {len(result['active_clips'])} 段，当前第 {state['frame']} 帧，本次 {len(state['events'])} 步。未写文件。"
    else:
        result['message']='动作检查 · '+', '.join(str(x.get('guid'))+' '+x['name'] for x in result['nodes'] if x['type']=='object')
    return result
