"""从逐条解码的 GIA 世界矩阵重建视图和空间检查用三角网格。"""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from functools import lru_cache

import numpy as np

from .safe import digest,check_path,serialize
from .kit import BASIS, PREFAB
from .web import assets,measured_views
from .delivery import NAMES,audit,load,CANDIDATES
from .scene import cameras,model,THEMES

SHAPES={v:k for k,v in PREFAB.items()}


@lru_cache(None)
def prism():
    data=assets([20001925])['20001925']
    return np.asarray(data['v']).reshape(-1,3).tolist(),np.asarray(data['tri']).reshape(-1,3).tolist()


def reconstruct(source,readback):
    if (any(source.get(k)!=readback.get(k) for k in NAMES[:3]) or
        readback.get('in_game_verified') is not False or readback['verification']['source_checked'] is not True):
        raise ValueError('回读记录和来源代次不相符')
    hits=Counter(r['part_id'] for r in readback['records'])
    result={}
    for item in readback['records']:
        k=item['part_id'];original=source['origins'][k]
        name=k if hits[k]==1 else k+'@'+str(item['gia_id'])
        if name in result:raise ValueError('回读件重名')
        first=source['parts'][original[0]]
        app=item['appearance']
        obj=dict(i=name,g=first['g'],o=item['owner_id'],l=first['l'],src=original,part_id=k,
                 solid=item['collision']['is_active'] and not item['collision']['penetrable'],
                 c=f"{app['color_rgb']:06X}" if app['custom_color_enabled'] else 'FFFFFF',
                 m=np.array(item['world_matrix'])[BASIS,:][:,BASIS].ravel().tolist(),
                 host=item['host_id'],gid=item['gia_id'],lock=first.get('lock',[]))
        for field in ('water','walk','anchor','contact'):
            if field in first:obj[field]=first[field]
        if obj.get('water'):obj['flatWater']=True
        prefab=item['prefab_id']
        if prefab in SHAPES:obj['k']=SHAPES[prefab]
        elif prefab==20001925:
            v,f=prism()
            obj.update(k='mesh',v=v,f=f,prism=prefab,thin=item['geometry']['type']=='triangle')
            if not app['custom_color_enabled']:raise ValueError(k+' 三角板缺少自定义色')
        else:
            if app['custom_color_enabled']:raise ValueError(k+' 原生整件换色缺少可核实显示方式')
            obj.update(k='native',a=prefab)
        result[name]=obj
    return result


def readback(request,path,*,blend=None,live_source=None):
    report=audit(request,path,blend=blend,live_source=live_source)
    s=load(Path(request).with_name('source.json'))
    raw=check_path(Path(path)/'readback.json',file=True,roots=CANDIDATES)
    actual=json.loads(raw.read_bytes())
    if digest((raw.parent/'candidate.gia').read_bytes())!=actual['sha256'] or report['gia_sha256']!=actual['sha256']:
        raise ValueError('核验后候选文件发生变化')
    return s,reconstruct(s,actual),report


def web_input(s):
    """把部位号、所有者、版本和当前实物绑定带到试改页。"""
    rows={}
    for k,r in s['parts'].items():
        a=s['info'][k]
        roof=s['viewport'].get('saved_roof',{})
        rows[k]=dict(r,uid=a['uid'],hidden=roof.get(k,a['hidden']),altered=a['altered'])
    return rows,{k:s[k] for k in (*NAMES,'version','blend_sha256')}


def comparison(code,label,source,rows,stats=None,*,detail='',p=None,identity=None):
    return dict(code=code,name=label,parts=list(rows.values()),p=p or source['p'],tags=stats or {},
                digest=digest(serialize(rows)),camera=measured_views(source),detail=detail,
                identity=identity or {k:source[k] for k in (*NAMES,'version','blend_sha256')})
