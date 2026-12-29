"""只读历史实拍。指纹表对应 7.3 GLB 和千星 MCP 70470757d6fc 的本机 JPG。
游戏图片不随扩展分发。仅在认证过模型与图片后，才向工作区发布预览副本。
"""
from pathlib import Path
import hashlib,json,os
import numpy as np
from ..config import ROOT,WORK,checked_path,atomic_write

PAIRS=json.loads((Path(__file__).parent/'data/photo_checks.json').read_bytes())
PHOTOS={pair[1] for pair in PAIRS.values()}
SOURCE='千星 MCP 本机实拍（历史图，版本以模型为准）'


def _photo_dir():
    supplied=os.environ.get('QIANXING_ASSET_PHOTOS')
    if supplied:
        if supplied.startswith(('\\\\','//')):raise ValueError('实拍图仅接受本地目录')
        scene=Path(supplied)
        if not scene.is_absolute():raise ValueError('请用本机实拍图绝对路径')
    else:
        scene=ROOT/'本机依赖/实拍'
    for path in (scene,scene/'thumbs'):
        if any(k.casefold() in {'.git','$recycle.bin','_清理工作','beyond_local_save_level','external_lua_file','beyond_local_import','导入目录','..'} for k in path.parts):
            raise ValueError('禁止使用该实拍目录')
        if path.resolve()!=path:raise ValueError('实拍目录不能指向其他路径')
    return scene/'thumbs'


def fallback(cat,row):
    key=str(row.get('originalTemplate') or '')
    pair=PAIRS.get(key)
    ref=cat.references.get(key,{})
    if (not pair or row.get('missing') or row.get('conflict') or row.get('sha256')!=pair[0]
            or str(row.get('templateId'))!=key or row.get('version') not in ('7.3','7.3.0')
            or ref.get('name')!=row.get('name') or ref.get('icon')!='UI_'+row['internalName']):
        raise FileNotFoundError('没有已核实的备用图')
    origin=_photo_dir()/(key+'.jpg')
    if origin.resolve()!=origin or not origin.is_file() or origin.stat().st_size>2_000_000:
        raise FileNotFoundError('找不到本机实拍')
    raw=origin.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=pair[1]:raise FileNotFoundError('实拍版本变化，未采用')
    with cat.model_path(row['id']).open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=pair[0]:raise FileNotFoundError('实物变化，未采用历史图')
    cached=checked_path(WORK/'实拍对照'/(pair[1]+'.jpg'),{'.jpg'},write=True)
    if not cached.exists():
        try:atomic_write(cached,raw)
        except FileExistsError:pass
    if cached.read_bytes()!=raw:raise FileNotFoundError('工作区预览副本已变化')
    return cached


def foreground(pixels):
    """原图保留。仅计算颜色/轮廓时去掉草地和其投影，避免把背景绿当成实物。"""
    p=np.asarray(pixels,dtype=np.float32)
    rgb=p[:,:,:3]
    edge=np.concatenate((rgb[0],rgb[-1],rgb[:,0],rgb[:,-1]))
    # 比较色度，不受草地明暗和阴影的亮度变化影响。
    chroma=rgb/np.maximum(.001,rgb.sum(axis=2,keepdims=True))
    bg=np.median(edge/np.maximum(.001,edge.sum(axis=1,keepdims=True)),axis=0)
    delta=np.max(abs(chroma-bg),axis=2)
    mask=(delta>.065)|(rgb.max(axis=2)<.085)
    if mask.sum()<12:raise ValueError('实拍前景无法可靠识别')
    return np.dstack([rgb,mask.astype(np.float32)])
