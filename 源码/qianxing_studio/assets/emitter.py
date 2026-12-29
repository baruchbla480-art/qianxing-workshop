"""只在物理提案工作副本中展开投放路径、生成副本及保留冻结件。"""
import math
import re
import time
from pathlib import Path
import bpy
from ..project import batches
from ..project.schema import new_uid
from ..spatial.placement import _at,_lengths

OPTIONS={'stroke','copies','frozen','magnet','strength','damping'}


def _xyz(point):
    if not isinstance(point,list) or len(point)!=3 or not all(
            type(k) in (float,int) and -1e6<=k<=1e6 for k in point):
        raise ValueError('投放点和磁吸点须为三个有效世界坐标')


def validate(ids,cfg):
    frozen=cfg.get('frozen',[])
    if (not isinstance(frozen,list) or any(type(k)!=str or k not in ids for k in frozen)
        or len(set(frozen))!=len(frozen) or len(frozen)>=len(ids)):
        raise ValueError('冻结件只能来自本次选择，不能重复，至少保留一件活动件')
    if set(frozen)&cfg['masses'].keys():raise ValueError('冻结件不参与质量分配')
    copies=cfg.get('copies',0)
    if type(copies)!=int or copies<0 or (len(ids)-len(frozen))*max(1,copies)>400:
        raise ValueError('发射总数最多 400 件，每个来源的份数为非负整数')
    if copies and not (cfg.get('stroke') or cfg['fill']):
        raise ValueError('发射副本请指定投放点、笔迹或自动装筐，原件会保留在原地')
    if 'stroke' in cfg:
        points=cfg['stroke']
        if not isinstance(points,list) or not 1<=len(points)<=4096:
            raise ValueError('投放路径需给 1 至 4096 个世界坐标')
        for p in points:_xyz(p)
        if any(math.dist(a,b)<1.e-6 for a,b in zip(points,points[1:])):
            raise ValueError('投放路径相邻点不能重合')
        if cfg['fill']:raise ValueError('笔迹投放和自动装筐不能同时启动')
    if 'magnet' in cfg:
        _xyz(cfg['magnet'])
        for key,default,low,high in [('strength',20.,.001,1000.),('damping',4.,0.,100.)]:
            value=cfg.setdefault(key,default)
            if type(value) not in (float,int) or not low<=value<=high:raise ValueError('磁吸参数超出范围 '+key)
    elif set(cfg)&{'strength','damping'}:raise ValueError('设置磁吸强度或阻尼前请指定吸附点')


def point(path,index,count):
    if len(path)==1:return path[0]
    distances=_lengths(path)
    return _at(path,distances,distances[-1]*index/max(count-1,1))[0]


def prepare(work,ids,cfg,rows=None):
    sources=[uid for uid in ids if uid not in cfg.get('frozen',())]
    copies=cfg.get('copies',0)
    if not copies:return sources,{}
    expanded=sources*copies
    if rows is not None and len(rows)!=len(expanded):raise ValueError('后台发射件数量不符')
    generated={}
    for i,k in enumerate(expanded):
        original=work.parts[k]
        if original.parent_uid or original.link or original.kind not in ('native','primitive','manual'):
            raise ValueError('请先独立选取无父级、无联动的单件发射')
        if rows is not None:
            uid=rows[i]['id']
            if (not re.fullmatch('emit_[0-9a-f]{12}',uid) or rows[i].get('emittedFrom')!=k
                    or uid in work.parts):raise ValueError('后台副本来源与本次发射不符')
        else:uid=new_uid('emit')
        batches.apply_one(work,dict(cmd='copy',id=k,new_id=uid,link_skies=False,
                                    name=original.name+' · 投放 '+str(i+1)),'physics')
        generated[uid]=k
    return list(generated),generated


def pause_frame(frame,last,progress):
    """子进程检查当前任务自己的暂停标志，不更改 Blender 前台播放状态。"""
    if not progress or not bpy.app.background:return
    from ..config import WORK
    flag=WORK/'暂停下落'
    if not flag.is_file():return
    if Path.cwd().resolve()!=WORK or not (WORK/'任务.json').is_file():return
    progress(.35+.55*frame/last,f'已暂停 · 下落帧 {frame}/{last}')
    while flag.is_file():time.sleep(.05)


def set_pause(job,paused):
    """由宿主核对任务所有者后调用。暂停保留子进程和刚体世界。"""
    import os
    from ..config import WORK
    if (type(paused)!=bool or job.get('kind')!='physics' or job['state']!='running'
        or job['_proc'].poll() is not None):
        raise ValueError('只能控制正在进行的物理下落')
    directory=job['_folder']
    if (directory.resolve()!=WORK/'后台任务'/str(os.getpid())/job['job']
            or not re.fullmatch('[0-9a-f]{32}',job['job'])):
        raise ValueError('当前任务的目录已改变')
    flag=directory/'暂停下落'
    if flag.resolve()!=flag:raise ValueError('暂停标志位置异常')
    if paused:
        if job.get('progress',0)>=.9:raise ValueError('已进入结果检查，不能再暂停')
        if not job.get('paused'):
            with flag.open('xb') as f:f.write(job['job'].encode('ascii'))
            job.update(paused=True,message='正在等当前帧结束')
    elif job.get('paused'):
        if flag.read_bytes()!=job['job'].encode('ascii'):raise ValueError('暂停标志已被替换')
        flag.unlink()
        job.update(paused=False,message='继续下落')
