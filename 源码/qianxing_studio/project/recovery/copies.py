"""独立恢复副本。自家 stage4.live.save_as 的原子另存，核对和打包在单独的无脚本进程。"""
from __future__ import annotations
import json
import os
from pathlib import Path
import subprocess
import uuid
import bpy
from . import archive as store, sources
from ...config import checked_path, available, WORK
from ...protocol.files import publish

def destination(path,project):
    out=available(checked_path(path or WORK/'恢复稿'/(project+'.blend'),{'.blend'},write=True))
    if out.is_relative_to(store.BASE):
        raise ValueError('不能往版本库里另存，请选自己的作品目录')
    out.parent.mkdir(exist_ok=True,parents=True)
    return out

def copy_blend(target,*,guard=True):
    sources.images_ready()
    if guard:sources.active_ok()
    if not bpy.ops.wm.save_as_mainfile.poll():raise ValueError('请先结束当前拖动或编辑')
    original=bpy.data.filepath
    status=bpy.ops.wm.save_as_mainfile(filepath=str(target),copy=True,compress=True,
                       check_existing=False,relative_remap=True,show_save_modified_images_dialog=False)
    if bpy.data.filepath!=original:raise ValueError('另存意外切换了原稿路径，请核对工程')
    if 'FINISHED' not in status or not target.is_file() or target.stat().st_size<12:
        raise ValueError('恢复副本没有写完整，原文件未改动')
    if guard:sources.active_ok()
    return target

def run_worker(payload):
    args=[bpy.app.binary_path,'--background','--factory-startup','--disable-autoexec','--threads','2',
          '--python-exit-code','7','--python',str(Path(__file__).with_name('worker.py')),'--',
          json.dumps(payload,ensure_ascii=True,separators=(',',':'))]
    env=dict(os.environ,QIANXING_AUTOSAVE='0',PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1')
    child=subprocess.run(args,env=env,capture_output=True,timeout=900,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    log=(child.stdout+child.stderr).decode('utf-8','replace')
    report=next((line[10:] for line in reversed(log.splitlines()) if line.startswith('QX_RESULT ')),None)
    if child.returncode or not report:
        msg=next((line[9:] for line in reversed(log.splitlines()) if line.startswith('QX_ERROR ')),None)
        raise ValueError(json.loads(msg) if msg else '独立 Blender 没有完成恢复核对，原稿未改动。'+log[-450:])
    return json.loads(report)

def save(doc,request,*,verify=False):
    path=destination(request.get('path'),doc.project_uid)
    # 同目录临时名保证相对贴图路径不随最后一步改名改变。
    token=uuid.uuid4().hex
    temp=path.parent/('准备恢复_'+token+'.blend')
    packed=path.parent/('打包恢复_'+token+'.blend')
    saved=temp
    info={}
    try:
        if verify and request.get('snapshot'):
            origin=request.get('project',doc.project_uid)
            if not isinstance(origin,str):raise ValueError('工程编号无效')
            key=store.identifier(request['snapshot'])
            store.materialize(bpy.context.scene if origin==doc.project_uid else None,origin,key)
            info=run_worker(dict(cmd='rebuild',project=origin,snapshot=key,output=str(packed)))
            saved=packed
        else:
            copy_blend(temp,guard=not verify)
            if verify:
                info=run_worker(dict(cmd='pack',source=str(temp),output=str(packed),
                                     project=doc.project_uid,revision=doc.revision,count=len(doc.active_parts())))
                saved=packed
        if not saved.exists() or saved.stat().st_size<12:raise ValueError('未能创建恢复稿')
        with saved.open('rb+') as f:os.fsync(f.fileno())
        digest=store.file_sha(saved)
        if info and digest!=info['sha256']:raise ValueError('复核以后副本被换过，停止发布')
        if not verify:sources.active_ok()
        publish(saved,path,False,backup=False)
        if store.file_sha(path)!=digest:raise ValueError('保存后副本校验未通过，原稿不变')
        return dict(path=str(path),size=path.stat().st_size,revision=info.get('revision',doc.revision),
                    project=info.get('project',doc.project_uid),sha256=digest,checked=bool(info),
                    proof=info,message=('已重开核对 · ' if verify else '已另存 · ')+path.name)
    finally:
        for p in (temp,packed):
            if p.is_file():p.unlink()

def inspect_project(request):
    path=checked_path(request.get('path') or bpy.data.filepath,{'.json','.blend'})
    before=store.file_sha(path)
    from . import harbor
    blend=path.suffix.lower()=='.blend'
    data=None if blend else harbor.parse(path.read_text(encoding='utf-8-sig'))
    if ((isinstance(data,dict) and ('实物.blend' in data or '摆放.json' in data or
            data.get('schema') in tuple('ag.studio.v1.'+k for k in harbor.TABLES.values()) or
            path.name=='核对.json' and 'identity' in data)) or
            blend and (path.name=='实物.blend' and (path.parent/'清单.json').is_file() or
            path.stem.startswith('waiting_hall_') and path.with_name('placements_'+path.stem.removeprefix('waiting_hall_')+'.json').is_file())):
        try:result=harbor.inspect(path,request,run_worker)
        except (KeyError,TypeError,IndexError,AttributeError) as exc:raise ValueError('旧稿配表缺字段或类型错误 '+str(exc)) from exc
    elif request.get('part_id'):
        raise ValueError('按部位核对需选择旧渡口配表或配套样件')
    elif blend:
        result=run_worker(dict(cmd='inspect',source=str(path)))
    else:
        if not isinstance(data,dict):raise ValueError('无法识别工程文件')
        items=next((data[k] for k in ('parts','objects','nodes','entities') if isinstance(data.get(k),(dict,list))),None)
        if items is None:raise ValueError('这份文件没有工程零件清单')
        result=dict(project=data.get('project_uid') or data.get('project_id') or data.get('id'),
                    name=data.get('name',path.stem),revision=data.get('revision'),count=len(items),
                    pending=path.with_suffix(path.suffix+'.pending.json').is_file())
        if request.get('full'):result['document']=data
    if store.file_sha(path)!=before:raise ValueError('读取期间原文件变化，请重新读取')
    message=f"只读查看 · {result['count']} 件"
    if 'audit' in result:message+=f" · 第 {result['revision']} 版 · {result['audit']['visual_refs']} 处画面引用"
    for uid,row in result.get('audit',{}).get('mounts',{}).items():
        if not row['verified']:message+=f" · {uid} 离承托面 {row['distance_m']:.3f} 米"
    return dict(result,read_only=True,sha256=before,path=str(path),message=message)
