"""用已有的实物拍摄和本机图片助手做可转交的单页图册。"""
from pathlib import Path
import shutil
from uuid import uuid4

from ..config import WORK, checked_path, available, filename
from ..preview import render
from .cw_evidence import _worker
from .cw_images import album_layout


def shoot(doc, obs, r):
    from ..project.kits import _name
    title = _name(r)
    items = r.get('items')
    if not isinstance(items,list) or not 1<=len(items)<=18:
        raise ValueError('每页给 1 到 18 个构件')
    path = checked_path(r.get('path') or WORK/'看图'/('套件-'+filename(title)+'.png'),{'.png'},write=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    path = available(path)
    view = r.get('view','斜前')
    samples = r.get('samples',8)
    if type(samples)!=int or not 1<=samples<=128:
        raise ValueError('采样次数应在 1 至 128')
    overview = r.get('overview')
    _,w,h,wide,tall = album_layout(len(items))
    photos = []
    WORK.mkdir(parents=True, exist_ok=True)
    # 和工坊自身的拍摄目录一样继承工作区权限，避免 Windows 沙箱下的私有 ACL。
    folder = WORK/('套件拍摄_'+uuid4().hex)
    folder.mkdir(exist_ok=False)
    try:
        def take(row, cover=False):
            ids = row.get('ids')
            if not isinstance(ids,list) or not ids or len(set(ids))!=len(ids) or set(ids)-set(obs):
                raise ValueError('构件须有当前稿中不重复的实物编号')
            picked = {k:obs[k] for k in ids if doc.parts[k].kind!='group'}
            shot = render.inspect_views(doc,picked,dict(source='scene',mode='studio',samples=samples,
                views=[view],width=wide if cover else w,height=tall if cover else h,folder=str(folder)))
            missing = sorted(set(picked)-set(shot['included']))
            if missing:
                raise ValueError('有部件不可见，未出图册：'+'、'.join(missing[:5]))
            return dict(image=shot['images'][0],name=row['name'],count=len(picked),camera=shot['cameras'][view])
        poster = take(dict(ids=overview,name=title),True) if overview else None
        for item in items:
            photos.append(take(item))
        result = _worker(dict(out=str(folder),album=dict(title=title,cover=poster,photos=photos)))
        # 图片助手仅写临时目录。落盘时遵守与交付文件相同的防覆盖规则。
        from ..config import atomic_write
        atomic_write(path,(folder/'图册.png').read_bytes())
    finally:
        if folder.resolve().parent==WORK and not folder.is_symlink() and not folder.is_junction():
            shutil.rmtree(folder)
    return dict(picture=str(path),revision=doc.revision,count=len(items),size=result['size'],
                views=[{k:v for k,v in p.items() if k!='image'} for p in ([poster] if poster else [])+photos],
                message=f'实物图册 · {len(items)} 种 · {view}，未进游戏')
