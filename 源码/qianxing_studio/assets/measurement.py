"""原件实测和小图初筛。缓存与实物、目录版本、算法及图像内容一一对应。"""
from functools import lru_cache
import hashlib,json
import numpy as np
from . import native,profiles,photos
from ..config import WORK,checked_path,atomic_write
from ..workshape import measure
from ..workshape.library import _feature


def image_signature(row):
    path=native.catalog().thumb_path(row['id'])
    return str(path),hashlib.sha256(path.read_bytes()).hexdigest()


@lru_cache(maxsize=4096)
def _image(path,digest):
    from ..workshop import image_data
    p=image_data(path)
    return _feature(photos.foreground(p) if digest in photos.PHOTOS else p)


def feature(row):
    try:
        path,digest=image_signature(row)
        value=_image(path,digest)
        row['featureSource']=photos.SOURCE if digest in photos.PHOTOS else '本机小图'
        return value
    except (ValueError,OSError,RuntimeError,KeyError):
        path,digest=native._checked_row(native.catalog().by_id[row['id']])
        value,colored=_from_glb(str(path),digest)
        row['colorUnknown']=not colored
        row['featureSource']='GLB 表面贴图估色' if colored else '实物表面补图，仅看形状'
        return value


@lru_cache(1024)
def _from_glb(path,digest):
    from .gallery import _render
    pixels,colored=_render(path,digest,37,22,96,True)
    return _feature(pixels),colored


def _footprint(v,f):
    low,high=v.min(0),v.max(0)
    result=measure(v)
    shape,profiles6,axis,cross,env=profiles.analyse(v,low,high)
    return dict(result,vertex_count=len(v),triangle_count=len(f),shape_class=shape,profiles=profiles6,
                extrusion_axis=axis,cross_section=cross,roof_envelope=env,
                z_offset=float(-low[2]),pivot=[0,0,0],
                backPlane=dict(normal=[0,1,0],offset=float(high[1])))


def inspect(key,*,geometry_only=False):
    cat=native.catalog()
    row=native.entry(key)
    path,digest=native.checked_model(key)
    size=path.stat().st_size
    image=None
    if not geometry_only:
        try:image=image_signature(row)
        except (OSError,ValueError):pass
    sig=hashlib.sha256(repr(('qx-measure-4',row['identity'],digest,image,geometry_only,
                             path.stem in native.OFFSETS)).encode()).hexdigest()
    cache=checked_path(WORK/'素材测量'/(sig+'.json'),{'.json'},write=True)
    result=None
    if cache.is_file():
        try:
            old=json.loads(cache.read_bytes())
            if (old.get('signature')==sig and old.get('model_sha256')==digest and
                {'size','top','feet','profiles','shape_class','backPlane'}<=old.keys()):result=old
        except (OSError,ValueError,AttributeError):pass
    reused=result is not None
    if result is None:
        v,f=native._read(str(path),digest)
        result=_footprint(v,f)
        result.update(signature=sig,model_sha256=digest,bytes=size,dominant=None,colorSource='无可用缩略图')
        if not geometry_only:
            try:
                sample=dict(row)
                rgb=feature(sample)[3]
                if not sample.get('colorUnknown'):
                    result.update(dominant='#'+bytes(np.rint(rgb*255).astype('uint8')).hex().upper(),
                                  colorSource=sample['featureSource'])
                    if image:result['thumbnail_sha256']=image[1]
            except (ValueError,RuntimeError,OSError,KeyError,ImportError):pass
        atomic_write(cache,json.dumps(result,ensure_ascii=False,allow_nan=False).encode(),replace=True)
    tid=str(row.get('originalTemplate'))
    return dict(result,assetId=row['id'],sources=row['sources'],version=row['version'],reused=reused,
                templateId=row.get('templateId'),catalogReference=cat.references.get(tid),
                historicalBounds=cat.bounds.get(tid),message=row['name']+' · 尺寸 '+
                ' × '.join(f'{n:.3f}' for n in result['size'])+' 米 · '+(result['dominant'] or '主色未知'))
