"""Game Architect 0.74.4 · Ivica Sršan，GPL-3.0-or-later。
原程序在 vendor/game_level_architect，许可证在 licenses/GameArchitect.txt。
原建造器会按名称移除旧工程。始终在单独的出厂场景内完成这一步。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
from uuid import uuid4

from ..config import WORK, checked_path
from ..protocol.files import available

_IMAGES={'.png','.jpg','.jpeg','.webp','.bmp','.tga','.tif','.tiff','.exr'}


def _input(name, extensions):
    if isinstance(name,str) and name.startswith(('资料原文/','疯狂世界/')):
        from ..workart.archive import source_path
        source=source_path(name)
        if source is None or source.suffix.lower() not in extensions:raise ValueError('原件格式不符')
        return str(source)
    return str(checked_path(name,extensions))


def _paths(source):
    """原作者的贴图和高度图输入也必须通过工坊的路径检查。"""
    if isinstance(source,list):return [_paths(v) for v in source]
    if not isinstance(source,dict):return source
    item={k:_paths(v) for k,v in source.items()}
    if isinstance(item.get('heightmap'),dict) and item['heightmap'].get('file'):
        item['heightmap']['file']=_input(item['heightmap']['file'],_IMAGES)
    if isinstance(item.get('image'),str) and Path(item['image']).suffix.lower() in _IMAGES:
        item['image']=_input(item['image'],_IMAGES)
    if 'tileset' in item:
        spec=item.get('tileset')
        if isinstance(spec,dict):
            for key in ('file','path','json'):
                if spec.get(key):spec[key]=_input(spec[key],{'.json'} if key=='json' else _IMAGES)
    return item


def _prepare(r):
    if sum(k in r for k in ('plan','path','pictures'))!=1:
        raise ValueError('请在 plan 原规划、path 规划文件、pictures 各层平面图中选择一种')
    job={key:r[key] for key in ('mode','prefix','width','mpp','heights','cell','margin','params','style',
                                'seed','plan_id','operations') if key in r}
    if 'pictures' in r:
        job['pictures']=[_input(p,_IMAGES) for p in r['pictures']]
    else:
        data=r['plan'] if 'plan' in r else json.loads(Path(_input(r['path'],{'.json','.gla'})).read_bytes())
        if not isinstance(data,dict):raise ValueError('规划根节点必须为对象')
        job['plan']=data
    job['native']=bool(r.get('blend'))
    if job['native'] and job.get('mode','check')!='build':
        raise ValueError('检查规划不输出工程，建楼时才可传 blend')
    job=_paths(job)
    if 'plan' in job:
        tree=job['plan']
        if 'params' in job:
            tree.setdefault('params',{}).update(job.pop('params'))
        stack=[tree]
        while stack:
            node=stack.pop()
            if not isinstance(node,dict):raise ValueError('规划子节点需要对象')
            if node.get('kind')=='tilemap':
                p=node.get('params') or {}
                if p.get('image') and Path(p['image']).suffix.lower() not in _IMAGES:
                    raise ValueError('tilemap 需要本地图片文件')
            stack.extend(node.get('children',[]))
    return job


def _run(job,folder,blender):
    if blender is None:
        import bpy
        blender=bpy.app.binary_path
    env=dict(os.environ,PYTHONDONTWRITEBYTECODE='1',PYTHONNOUSERSITE='1')
    for key in ('CONFIG','SCRIPTS','DATAFILES','EXTENSIONS'):
        p=folder/key
        p.mkdir()
        env['BLENDER_USER_'+key]=str(p)
    env.update(TEMP=str(folder),TMP=str(folder),BLENDER_USER_RESOURCES=str(folder))
    script=Path(__file__).with_name('architect_worker.py')
    args=[str(blender),'--background','--factory-startup','--offline-mode','--disable-autoexec',
          '--threads','2','--python-exit-code','9','--python',str(script),'--',str(folder)]
    proc=subprocess.run(args,cwd=str(folder),env=env,input=json.dumps(job,ensure_ascii=False,allow_nan=False).encode('utf8'),
        stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    file=folder/'result.json'
    if proc.returncode!=0 or not file.is_file():
        raise RuntimeError('Game Architect 后台未完成。'+proc.stdout.decode('utf8',errors='replace')[-1300:])
    result=json.loads(file.read_bytes())
    if result.get('error'):raise ValueError(result['error'])
    return result


def generate(request,*,blender=None):
    """无窗口时，本地 Python 也可指定 Blender 程序，免开第二个实例。连接不接受可执行路径。"""
    job=_prepare(request)
    target=available(checked_path(request['blend'],{'.blend'},write=True)) if job['native'] else None
    WORK.mkdir(parents=True,exist_ok=True)
    # Windows 的 0700 会覆盖工作区的继承权限，导致同一沙箱里的 Blender 无法进入。
    folder=WORK/('architect_'+uuid4().hex)
    folder.mkdir(mode=0o750 if os.name=='nt' else 0o700)
    try:
        result=_run(job,folder,blender)
        if target and (folder/'building.blend').is_file():
            target.parent.mkdir(parents=True,exist_ok=True)
            with (folder/'building.blend').open('rb') as src, target.open('xb') as dest:
                try:shutil.copyfileobj(src,dest,1024*1024)
                except BaseException:
                    dest.close()
                    target.unlink(missing_ok=True)
                    raise
            result['blend']=str(target)
    finally:
        shutil.rmtree(folder)
    return result
