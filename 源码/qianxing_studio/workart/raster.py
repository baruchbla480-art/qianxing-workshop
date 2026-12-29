"""MiliastraTools 44db6abd 的原始栅格流程。仅在隔离 Python 中导入随包 raster。
Blender 只传已核对过的图片字节及数值。保留原图和原算法，保护框在采样后应用。
"""
import json
from pathlib import Path
import sys


def plan(raw, options, budget):
    from .strokes import _opencv
    request = {k: options[k] for k in ('raster', 'crop', 'protect') if k in options}
    request['budget'] = budget
    import hashlib
    from ..config import checked_path,WORK,atomic_write
    if options.get('cache_plan'):
        # 每种算法改动均换桶。预算和三维输出选项不改变原始栅格计划。
        root=Path(__file__).resolve().parents[1]/'reference_library/MiliastraTools/miliastra_core/raster'
        sha=hashlib.sha256(raw)
        sha.update(json.dumps({k:request[k] for k in ('crop','raster') if k in request},sort_keys=True).encode())
        for f in [Path(__file__),*sorted(root.glob('*.py'))]:sha.update(f.read_bytes())
        key=sha.hexdigest()
        path=checked_path(WORK/'看图'/'栅格计划'/(key+'.json'),{'.json'},write=True)
        request['cache_plan']=True
        if path.exists():
            if path.stat().st_size>64*1024**2:raise ValueError('栅格计划异常过大')
            old=json.loads(path.read_bytes())
            if not isinstance(old,dict) or not isinstance(old.get('plan'),dict):raise ValueError('栅格缓存不完整')
            body=json.dumps(old['plan'],sort_keys=True,separators=(',',':')).encode()
            if old.get('key')!=key or old.get('sha256')!=hashlib.sha256(body).hexdigest():raise ValueError('栅格缓存被改动，请关闭复用后重算')
            request['cached']=old['plan']
    data = json.loads(_opencv('raster.py', request, raw))
    if 'error' in data:
        raise ValueError(data['error'])
    if options.get('cache_plan'):
        plan=data.pop('plan')
        if 'cached' not in request:
            body=json.dumps(plan,sort_keys=True,separators=(',',':')).encode()
            if not path.exists():
                atomic_write(path,json.dumps(dict(key=key,sha256=hashlib.sha256(body).hexdigest(),plan=plan),separators=(',',':')).encode())
        data.update(plan_path=str(path),cache_hit='cached' in request)
    return data


def build(request, raw):
    import io
    import numpy as np
    from PIL import Image, __version__
    from raster import RasterAlgorithmSettings, build_raster_plan, resize_image
    from raster.merge import merge_rectangles, pixels_as_rectangles
    from raster.models import ColorMergeMode, ScanStrategy

    with Image.open(io.BytesIO(raw), formats=['PNG','JPEG','WEBP','BMP']) as im:
        original = im.size
        crop = request.get('crop', [0, 0, *original])
        x, y, right, bottom = crop
        if not (0 <= x < right <= im.width and 0 <= y < bottom <= im.height):
            raise ValueError('裁切框超出原图')
        src = im.crop(crop).convert('RGBA')
    opt = dict(request.get('raster', {}))
    auto = opt.pop('auto_background', False)
    if auto and 'background_rgb' in opt:
        raise ValueError('自动选底色和指定底色只能选一种')
    if opt.get('background_tolerance') and not (auto or 'background_rgb' in opt):
        raise ValueError('去底容差需要同时指定底色或自动选底色')
    cfg = RasterAlgorithmSettings(**opt)
    sample = resize_image(src, max_pixels=cfg.max_pixels, max_width=cfg.max_width_px,
                          max_height=cfg.max_height_px, resample_mode=cfg.resample_mode)
    px = np.array(sample)
    w, h = sample.size
    if auto:
        from raster.palette import quantize_rgba_median_cut
        bg = np.asarray(quantize_rgba_median_cut(sample, cfg.palette_colors)) if cfg.palette_enabled else px
        border = np.ones((h,w), bool)
        border[1:-1,1:-1] = False
        values = bg[border & (bg[:,:,3] >= cfg.alpha_threshold),:3]
        if not len(values):
            raise ValueError('边缘没有可见颜色。透明背景请直接使用透明阈值')
        colors, counts = np.unique(values, axis=0, return_counts=True)
        opt['background_rgb'] = colors[counts.argmax()].tolist()
        cfg = RasterAlgorithmSettings(**opt)
    # 原版真实入口。原版合并、边界、扫描、重采样和调色均在此计算。
    if 'cached' in request:
        from raster.models import RasterPlan
        from raster.pipeline import image_sha256
        result=RasterPlan.from_dict(request['cached'])
        if (result.source_sha256!=image_sha256(src) or result.sampled_size_px!=sample.size or
            result.algorithm_settings.digest()!=cfg.digest() or result.cache_key!=request['cached']['cache_key']):
            raise ValueError('缓存的源图、尺寸或参数不相符')
        for r in result.rectangles:
            if not(0<=r.x<r.x+r.width<=w and 0<=r.y<r.y+r.height<=h and len(r.rgba)==4 and all(0<=c<=255 for c in r.rgba)):
                raise ValueError('缓存矩形或颜色越界')
    else:result = build_raster_plan(src, cfg)
    assert result.sampled_size_px == sample.size
    rects = result.rectangles
    painted = np.zeros_like(px)
    for r in rects:
        painted[r.y:r.y+r.height, r.x:r.x+r.width] = r.rgba
    protected = np.zeros((h,w), bool)
    for a,b,c,d in request.get('protect', []):
        if not (0 <= a < c <= w and 0 <= b < d <= h):
            raise ValueError('保护框超出采样图')
        protected[b:d,a:c] = True
    # 保护区保留缩图后、调色和去背景前的像素。保留透明阈值决定的开孔。
    if protected.any():
        painted[protected] = px[protected]
        clean = Image.fromarray(painted)
        params = (clean.load(), w, h, [bytearray(w) for _ in range(h)])
        if cfg.merge_rectangles:
            rects = merge_rectangles(*params, alpha_threshold=cfg.alpha_threshold, mode=ColorMergeMode.EXACT,
                                     tolerance=0, include_alpha=True, scan_strategy=cfg.scan_strategy)
        else:
            rects = pixels_as_rectangles(*params, alpha_threshold=cfg.alpha_threshold)
    if not rects:
        raise ValueError('去背景或透明阈值后没有可见像素')
    budget = request['budget']
    if len(rects)>budget:
        hint = ''
        if not cfg.merge_rectangles and not protected.any():
            from dataclasses import replace
            exact = replace(cfg,merge_rectangles=True,merge_color_mode=ColorMergeMode.EXACT,
                            include_alpha_in_color_distance=True)
            hint = f'。仅合并相邻同色同透明度像素需 {len(build_raster_plan(src,exact).rectangles)} 件'
        raise ValueError(f'像素栅格需要 {len(rects)} 件，超过预算 {budget} 件{hint}。未删减画面')
    shown = painted[:,:,3] >= cfg.alpha_threshold
    changed = np.any(px[:,:,:3]!=painted[:,:,:3],axis=2) & shown
    hidden = (px[:,:,3] >= cfg.alpha_threshold) & ~shown
    extra={'plan':result.to_dict()} if request.get('cache_plan') else {}
    return dict(**extra,engine='MiliastraTools raster 44db6abd',pillow=__version__,settings=cfg.canonical_dict(),
                original_size=list(original),crop=crop,size=[w,h],sampled=src.size!=sample.size,
                sampled_rgba_sha256=result.sampled_rgba_sha256,cache_key=result.cache_key,
                original_pieces=len(result.rectangles),visible_pixels=int(shown.sum()),
                partial_alpha=int(((px[:,:,3]>0)&(px[:,:,3]<255)).sum()),
                cleared_background=int(hidden.sum()),changed_pixels=int(changed.sum()),
                protected_pixels=int(protected.sum()),changed_protected=int(((changed|hidden)&protected).sum()),
                pieces=[[r.x,r.y,r.width,r.height,*r.rgba] for r in rects])


if __name__ == '__main__':
    if not (sys.flags.isolated and sys.flags.no_site):
        sys.exit('只允许隔离解释器调用')
    sys.path.append(str(Path(sys.prefix)/'Lib/site-packages'))
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'reference_library/MiliastraTools/miliastra_core'))
    try:
        msg = json.loads(sys.stdin.buffer.readline())
        raw=sys.stdin.buffer.read()
        if 'source_mode' in msg:
            import cv2,numpy as np,struct
            im=cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_UNCHANGED)
            if im is None or im.shape[0]*im.shape[1]>4194304:raise ValueError('图幅无效或超过四百万像素')
            if msg['source_mode']=='premultiplied':
                if im.ndim!=3 or im.shape[2]!=4:raise ValueError('工程参考图须有透明度')
                img=im[:,:,[2,1,0,3]].astype(float)
                if (img[:,:,:3]>img[:,:,3:]).any():raise ValueError('工程参考图不是预乘透明度')
                img[:,:,:3]*=255/np.maximum(img[:,:,3:],1.)
                img[:,:,3]*=255/np.iinfo(im.dtype).max
                data=np.rint(img).astype(np.uint8)
            elif msg['source_mode']=='blur':
                gray=im if im.ndim==2 else np.rint(im[:,:,:3]@np.array([.0722,.7152,.2126]))
                data=((gray.astype(np.uint32)*msg['blur_max']+127)//255 if im.dtype==np.uint8 else gray).astype('<u2')
            else:raise ValueError('未知的参考图方式')
            sys.stdout.buffer.write(struct.pack('<II',im.shape[1],im.shape[0])+data.tobytes())
            sys.exit(0)
        payload = build(msg,raw)
    except (OSError,ValueError,KeyError,TypeError,IndexError) as exc:
        if 'source_mode' in msg:raise
        payload = dict(error='栅格处理失败。'+str(exc)[:320])
    print(json.dumps(payload,allow_nan=False,separators=(',',':')))

