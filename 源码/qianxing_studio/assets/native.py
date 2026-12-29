"""只读本机提供的素材。重建必须重新读实际文件，不能用画面对象替代原模型。"""
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import numpy as np

from . import raw_glb
from .catalog import Catalog
from ..config import LIBRARY
from ..protocol.math3d import native_to_blender_pos, gltf_to_native_pos

OFFSETS = frozenset(json.loads((Path(__file__).parent / "data/root_offsets.json").read_text(encoding="utf8")))
# 从协议的基向量导出变换矩阵，等价于 Blender 导入 GLB 再绕竖轴转 180 度。
GLB_TO_BLENDER = np.asarray([native_to_blender_pos(gltf_to_native_pos(ax)) for ax in np.eye(3)]).T

_CATALOG_ERRORS=(OSError,ValueError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RecursionError)


class CatalogError(ValueError):
    """保留能定位到主库、附加库或本机设置的错误。"""


def _settings():
    from ..config import WORK
    path=WORK/'素材目录.json'
    try:
        if path.is_file():
            settings=json.loads(path.read_text(encoding='utf-8-sig'))
            paths=settings['paths']
            overrides=settings['overrides']
            pins=settings.get('pins',{})
            if (not isinstance(paths,list) or not all(isinstance(p,str) and p.strip() for p in paths)
                or not isinstance(overrides,dict) or not isinstance(pins,dict)
                or not all(type(v) is int and 0<v<=0xffffffff for v in overrides.values())
                or not all(isinstance(v,str) for v in pins.values())):
                raise ValueError('目录列表、编号或身份标记格式有误')
            return settings
        # 早期覆盖表只有标识，无实物指纹。保留以供核对和手动重新指定，不能换库后直接套用。
        path=WORK/'projects'/'bindings.json'
        legacy=json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}
        if not isinstance(legacy,dict):raise ValueError('旧编号表格式有误')
        return dict(paths=[],overrides=legacy,pins={})
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
        raise CatalogError(f'工作区 {path.name} 无法读取或格式错误，请核对目录设置和编号。') from exc


def _signature(p):
    try:
        st=p.stat()
        return st.st_size,st.st_mtime_ns,st.st_ino
    except FileNotFoundError:return None


@lru_cache(maxsize=1)
def _snapshot(encoded, revisions):
    return _merged(json.loads(encoded))


def catalog():
    try:
        settings=_settings()
        revisions=[]
        for path in [LIBRARY,*settings['paths']]:
            root=Path(path)
            if root!=LIBRARY:
                try:root=_extra(root)
                except (ValueError,OSError):
                    revisions.append(None)
                    continue
            revisions.append(tuple(_signature(root/file) for file in ('catalog.json','inventory.json','master-verification.json','models','thumbs')))
        return _snapshot(json.dumps(settings,sort_keys=True),tuple(revisions))
    except (json.JSONDecodeError,UnicodeError,KeyError,TypeError,AttributeError,IndexError,ArithmeticError,RecursionError) as exc:
        raise ValueError('素材索引或目录配置已损坏。请核对 QIANXING_LIBRARY 下的索引及本机素材目录设置。') from exc


catalog.cache_clear=_snapshot.cache_clear


def _extra(path):
    from ..config import checked_path
    try:root=checked_path(path/'catalog.json',{'.json'}).parent
    except ValueError as first:
        try:root=checked_path(path/'inventory.json',{'.json'}).parent
        except ValueError:raise first
    for name in ('models','thumbs','catalog.json','inventory.json','master-verification.json'):
        if not (root/name).resolve().is_relative_to(root):raise ValueError('素材索引或文件夹指向了库外')
    return root


def _merged(settings, *, explicit=()):
    from ..workshape import merge_catalogs
    try:
        sources=[Catalog(LIBRARY,use_bindings=False)]
    except _CATALOG_ERRORS as exc:
        raise CatalogError('主库索引无法读取，请核对 QIANXING_LIBRARY 对应的素材库。') from exc
    offline={}
    for path in settings['paths']:
        try:root=_extra(Path(path))
        except (ValueError,OSError) as e:
            offline[path]=str(e)
            continue
        if all(root!=c.root for c in sources):
            try:
                extra=Catalog(root,use_bindings=False)
                if not extra.available or not any(item.get('glb') for item in extra.assets):
                    raise ValueError('索引没有模型记录')
                sources.append(extra)
            except _CATALOG_ERRORS as exc:
                raise CatalogError(f'附加库索引无法读取，请核对 {root}。') from exc
    pins=dict(settings.get('pins',{}))
    for key in settings['overrides']:
        if key not in explicit:pins.setdefault(key,'')
    try:
        merged=merge_catalogs(sources,settings['overrides'],pins)
    except _CATALOG_ERRORS as exc:
        # 只在失败时逐库重查，区分实物、合并冲突和配置错配。决不改写设置或退回主库。
        for i,source in enumerate(sources):
            try:merge_catalogs([sources[0],source] if i else [source])
            except _CATALOG_ERRORS:
                label=f'附加库 {source.root}' if i else '主库 QIANXING_LIBRARY'
                raise CatalogError(f'{label} 无法合并。{exc}') from exc
        raise CatalogError(f'素材目录.json 中的目录或编号无法合并。{exc}') from exc
    merged.offline=offline
    return merged


def configure(request):
    from ..config import checked_path,atomic_write,WORK
    settings=_settings()
    known=set(settings['paths'])
    if 'paths' in request:settings['paths']=request['paths']
    if 'overrides' in request:
        settings['overrides']=request['overrides']
        settings['pins']={}
    if (not isinstance(settings['paths'],list) or not all(isinstance(s,str) and s for s in settings['paths'])
        or not isinstance(settings['overrides'],dict)):
        raise ValueError('需提供目录列表和编号字典')
    settings['paths']=list(dict.fromkeys(s if s in known else str(_extra(Path(s))) for s in settings['paths']))
    explicit=set(settings['overrides']) if 'overrides' in request else set()
    change=request.get('change')
    if change is not None:
        if not isinstance(change,dict) or not isinstance(change.get('id'),str) or 'template' not in change:
            raise ValueError('按清单标识指定编号，传 null 撤销')
        ident=change['id']
        if change.get('identity'):
            previous=next((k for k,v in settings.get('pins',{}).items() if v==change['identity']),None)
            if previous is not None:
                settings['overrides'].pop(previous,None)
                settings['pins'].pop(previous)
            elif change['template'] is None and settings.get('pins',{}).get(ident):
                raise ValueError('该编号属于另一个版本的素材，请重新核对')
        explicit.add(ident)
        settings.setdefault('pins',{}).pop(ident,None)
        if change['template'] is None:settings['overrides'].pop(ident,None)
        else:settings['overrides'][ident]=change['template']
    merged=_merged(settings,explicit=explicit)
    if change and change.get('template') is not None:
        item=merged.by_id.get(ident)
        if not item or item['id']!=ident or change.get('identity',item['identity'])!=item['identity']:
            raise ValueError('素材已变化，请重新查询后修改编号')
    for k in explicit:
        if k not in settings['overrides']:continue
        if k not in merged.origins:raise ValueError('未找到要指定编号的模型 '+k)
        settings.setdefault('pins',{})[k]=merged.by_id[k]['identity']
    result=dict(settings,count=len(merged.assets),conflicts=merged.conflicts,stale=merged.stale,offline=merged.offline,
                message=f'目录 {len(merged.assets)} 件 · 离线库 {len(merged.offline)} 个 · 冲突 {len(merged.conflicts)} 个 · 失效指定 {len(merged.stale)} 个')
    if request.get('preview_only'):return dict(result,preview=True)
    if change is not None or set(request)&{'paths','overrides'}:
        path=checked_path(WORK/'素材目录.json',{'.json'},write=True)
        atomic_write(path,json.dumps(settings,ensure_ascii=False).encode(),replace=True)
    catalog.cache_clear()
    return result


def entry(key):
    cat=catalog()
    ident=str(key)
    if ident.isdecimal() and int(ident) in cat.conflicts:
        raise ValueError(f'素材编号 {key} 正在冲突，请先核对各模型的来源和版本')
    row=cat.by_template.get(int(ident)) if ident.isdecimal() else None
    if not row:
        if ident in cat.ambiguous:raise ValueError('此标识对应多个模型，请用拼图列出的唯一标识')
        row=cat.by_id.get(ident)
    if not row:raise ValueError(f'素材库中没有 {key}，没有擅自替换')
    if type(key)==int and row.get('templateId')!=key:
        raise ValueError(f'素材原编号 {key} 已改绑或未对应当前实物')
    return row


def file_of(key):
    row=entry(key)
    return catalog().model_path(row['id'])


def checked_model(key):
    return _checked_row(entry(key))


def _checked_row(row):
    path=catalog().model_path(row['id'])
    with path.open('rb') as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
    if row.get('sha256') and digest!=row['sha256']:
        raise ValueError(f'原模型变了，不能沿用旧编号或旧核验。{path.name}')
    return path,digest


def part_entry(part):
    """同号同文件可以分属多个版本。以入稿时的身份核对，目录增减会改变临时显示标识。"""
    row=entry(part.prefab_id)
    identity=part.source_meta.get('asset_identity')
    if identity and row.get('identity')!=identity:
        cat=catalog()
        selected=cat.by_id.get(str(part.source_meta.get('asset_key')))
        if not selected or selected.get('identity')!=identity:
            selected=next((a for a in cat.assets if a['identity']==identity),None)
        if not selected:raise ValueError(part.name+' 的素材版本已变化，请重新搜索并试摆')
        row=selected
    if row.get('conflict') or not row.get('exportable') or int(row.get('templateId') or 0)!=part.prefab_id:
        raise ValueError(part.name+' 的目录或编号已失效，不能替换原实物')
    return row


def confirm_part(part):
    row=part_entry(part)
    _,digest=_checked_row(row)
    expected=part.source_meta.get('model_sha256')
    # 文件回读仍按编号取实物。选定版本与默认编号版本必须是相同文件。
    primary=entry(part.prefab_id)
    if (expected and expected!=digest or
            primary['identity']!=row['identity'] and _checked_row(primary)[1]!=digest):
        raise ValueError(part.name+' 的素材版本或模型已变化，请重新搜索并试摆')
    return digest,row['identity']

def actual(key):
    path,digest=checked_model(key)
    return _read(str(path),digest)


@lru_cache(maxsize=180)
def _read(path, checksum):
    # 按内容命中，不能只认文件大小和日期。
    doc, buf = raw_glb.load(path)
    batches = []
    for i in doc["scenes"][doc.get("scene",0)]["nodes"]:
        n = doc["nodes"][i]
        if Path(path).stem in OFFSETS:
            n.pop("translation",None)
            if "matrix" in n:
                n["matrix"][12:15]=[0.,0.,0.]
        raw_glb.walk(doc,buf,i,np.eye(4),batches)
    pts,triangles=[],[]
    offset=0
    for _,vertices,faces in batches:
        if faces is None:
            faces=np.arange(len(vertices)).reshape(-1,3)
        pts.append(vertices @ GLB_TO_BLENDER.T)
        triangles.append(faces.astype(np.int32)+offset)
        offset+=len(vertices)
    if not pts:
        raise ValueError("原模型没有可读的表面")
    vertices, faces=np.concatenate(pts),np.concatenate(triangles)
    if not np.isfinite(vertices).all() or faces.min()<0 or faces.max()>=len(vertices):
        raise ValueError("原模型数据异常")
    vertices.flags.writeable=False
    faces.flags.writeable=False
    return vertices,faces

def indexed(key):
    v,f=actual(key)
    _,inds,inverse=np.unique(v.round(6),axis=0,return_index=True,return_inverse=True)
    return v[inds].copy(),inverse.reshape(-1)[f]
