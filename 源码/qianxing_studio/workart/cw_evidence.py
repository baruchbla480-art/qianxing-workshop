"""地标、同机位比较和读图批次。仅操作本机已校验图像与独立产物。"""
from copy import deepcopy
import base64
import hashlib
import json
import os
from pathlib import Path
import subprocess
import uuid
from ..config import ROOT,WORK,checked_path,atomic_write
from .audit import prior_shot

IMAGES={'.png','.jpg','.jpeg','.webp'}


def _image(path):
    file=checked_path(path,IMAGES)
    if not file.is_relative_to(WORK):raise ValueError('原图和待审图片请先放在当前工作区')
    return file


def _worker(payload):
    raw=Path(os.environ.get('QIANXING_OPENCV_PYTHON') or r'E:\AI\开发环境\Python\python.exe')
    if not raw.is_absolute() or raw.anchor.startswith('\\\\'):raise ValueError('图片助手需要本机 Python 绝对路径')
    exe=raw.resolve()
    if (exe.name.lower()!='python.exe' or not exe.is_file() or exe.anchor.startswith('\\\\')
        or any(exe.is_relative_to(x) for x in (ROOT,WORK,Path(__file__).resolve().parents[1]))):
        raise ValueError('未找到本机隔离 Python，请在工坊之外配置 QIANXING_OPENCV_PYTHON，须已安装 Pillow')
    runner=Path(__file__).with_name('cw_images.py').resolve()
    env={k:v for k,v in os.environ.items() if k.upper() in ('SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','APPDATA','LOCALAPPDATA','HOME')}
    try:
        result=subprocess.run([str(exe),'-I','-B','-S','-X','utf8',str(runner)],cwd=runner.parent,env=env,
              input=json.dumps(payload,allow_nan=False).encode('ascii'),capture_output=True,timeout=120,
              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as e:raise ValueError('地标图片校验超时，请分组核图') from e
    if result.returncode:
        errors=result.stderr.decode('utf8','replace').strip().splitlines()
        detail=errors[-1][:380] if errors else f'本机图片助手退出码 {result.returncode}'
        raise ValueError('图片校验失败。'+detail)
    return json.loads(result.stdout)


def _prepare(doc,p,out):
    spec=deepcopy(p)
    stages=['blockout','final'] if p.get('stage','final')=='final' else ['blockout']
    if not all(k in p for k in ('target','scope','views')) or 'ref_match' not in p['views']:
        raise ValueError('请填写 target、scope 和 views.ref_match')
    if len(stages)==1 and set(p)&{'crop','lighting_study'}:raise ValueError('局部对照需要同时提供粗模和终稿')
    spec.setdefault('pending',[])
    refs=spec['views']
    for view in refs.values():
        view['image']=str(_image(view['image']))
    for stage in stages:
        spec[stage]=stage
        for name,view in refs.items():
            if stage not in view:raise ValueError(name+' 缺 '+stage)
            shot=view[stage]
            path=_image(shot['path'])
            shot['path']=str(path)
            meta=prior_shot(path,doc.project_uid,full=True)
            if meta['sha256']!=shot['sha256']:raise ValueError(name+' '+stage+' 图像已改变')
            if not all(k in meta['camera'] for k in ('location','rotation','lens','width','height')):
                raise ValueError('缺少工坊相机记录')
            shot.update(camera=meta['camera'],revision=meta['revision'],proposal=meta.get('proposal'),receipt=meta.get('receipt'))
            if stage=='final' and shot['camera']!=view['blockout']['camera']:
                raise ValueError(name+' 粗模与终稿机位、画幅或裁切不一致')
    return dict(out=str(out),spec=spec,stages=stages)


def evidence(doc,p,actor):
    key=hashlib.sha256(doc.project_uid.encode('utf8')).hexdigest()[:20]
    root=WORK/'看图'/'地标核对'/key
    out=checked_path(root/uuid.uuid4().hex/'report.json',{'.json'},write=True).parent
    if not out.is_relative_to(root):raise ValueError('地标输出路径发生重定向')
    if p['mode']=='review':
        if not p.get('images') or ('record' in p)!=('note' in p):raise ValueError('请传 images。留评语时同时传 record 和 note')
        files=[str(_image(x)) for x in p['images']]
        batch=hashlib.sha256(json.dumps(files).encode()).hexdigest()
        out=checked_path(root/batch/'review_notes.json',{'.json'},write=True).parent
        if out!=root/batch:raise ValueError('读图输出路径发生重定向')
        out.mkdir(parents=True,exist_ok=True)
        for f in out.iterdir():
            if f.is_symlink() or f.resolve()!=f or f.stat().st_nlink>1:raise ValueError('读图目录中存在链接')
        payload=dict(out=str(out),files=files,note=p.get('note'),record=p.get('record'))
        result=_worker(payload)
        message=f"原图 {result['images']} 张，去重后 {result['unique']} 张，待审 {result['pending']} 张。"
    else:
        payload=_prepare(doc,p,out)
        out.mkdir(parents=True,exist_ok=False)
        result=_worker(payload)
        message='地标控制点与资料核对完成，请检查实际画面。' if result['evidence_complete'] else '仍有地标控制点或待处理事项未达标。'
        atomic_write(out/'report.json',json.dumps(result,ensure_ascii=False,indent=2).encode('utf8'))
        result['report']=str(out/'report.json')
    result['message']=message
    sheets=[result['sheet']] if 'sheet' in result else [item['sheet'] for item in result.get('comparisons',[])]
    result['results']=[dict(title='地标与画面',**result)]
    result['sources']=[]
    result['references']=[dict(part='对照',purpose='查阅拼图，细节须另看原图',path=f) for f in sheets]
    if actor!='user':
        result['media']=[]
        for f in sheets:
            path=_image(f)
            result['media'].append(dict(type='image',mimeType='image/jpeg' if path.suffix=='.jpg' else 'image/png',
                                      data=base64.b64encode(path.read_bytes()).decode('ascii')))
    return result

def cutout(doc,p,actor):
    if 'image' not in p or ('mask' in p)==('polygons' in p):
        raise ValueError('需要工作区 image，并只选 mask 或 polygons 其中一种')
    if 'band' in p and not p.get('refine'):raise ValueError('band 需要 refine=cypress')
    if 'margin' in p and not p.get('fill'):raise ValueError('margin 需要补景方式 fill')
    if ('patch_radius' in p or 'seams' in p) and p.get('fill')!='patches':
        raise ValueError('patch_radius、seams 需要 fill=patches')
    spec=dict(p,image=str(_image(p['image'])))
    if 'mask' in spec:spec['mask']=str(_image(p['mask']))
    folder=WORK/'看图'/'分层抠图'/uuid.uuid4().hex
    out=checked_path(folder/'report.json',{'.json'},write=True).parent
    if out!=folder:raise ValueError('抠图目录发生重定向')
    out.mkdir(parents=True,exist_ok=False)
    result=_worker(dict(cutout=spec,out=str(out)))
    atomic_write(out/'report.json',json.dumps(dict(parameters=spec,result=result),ensure_ascii=False,indent=2).encode('utf8'))
    media=[]; keys=[]; refs=[]; used=0
    labels={'foreground':'透明前景','mask':'前景遮罩','background':'推测补景'}
    for key,path in result['files'].items():
        f=_image(path)
        refs.append(dict(part=labels[key],purpose='原尺寸，补景为推测内容',path=str(f)))
        if actor!='user' and used+f.stat().st_size<=3800000:
            media.append(dict(type='image',mimeType='image/png',data=base64.b64encode(f.read_bytes()).decode('ascii')))
            keys.append(key);used+=f.stat().st_size
    text=f"前景 {result['foreground']} 像素、{result['connected']} 片。补景 {result['filled']} 像素，为推测内容。"
    if actor!='user' and len(media)<len(refs):text+='较大图片请从 files 打开原件。'
    return dict(message=text,results=[dict(title='抠图和补景',**result)],references=refs,sources=[],
                media=media,media_keys=keys,revision=doc.revision,**result)

