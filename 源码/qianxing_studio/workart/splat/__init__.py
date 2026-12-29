"""原版二维软边拟合。保留完整原参数和回放图，实片仍以原图、遮罩和实物预算评分。"""
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import zlib
import numpy as np
from ...config import WORK, atomic_write, checked_path

CORE = 'f0b0a019e90d27c57268ad7ada9ea1326d4a1790affbc44eb50875b9a6a302d2'
DIRECTORY = Path(__file__).resolve().parent


def _settings(settings, budget):
    cfg = dict(iterations=3000, resolution=512, count=budget, redistribute_every=50,
               anneal_to=.1, fixed_scale=False, lr={})
    cfg.update(settings)
    cfg.setdefault('refine_steps', cfg['iterations']//2)
    for key, low in [('count', 1), ('iterations', 1), ('refine_steps', 0),
                     ('resolution', 32), ('redistribute_every', 0)]:
        if type(cfg[key]) is not int or not low <= cfg[key] < 2**53:
            raise ValueError(f'软边 {key} 需要不小于 {low} 的安全整数')
    if cfg['refine_steps'] >= cfg['iterations']:
        raise ValueError('软边精修步数须少于总步数，主阶段至少一步')
    if cfg['fixed_scale'] and cfg['lr'].get('scale', 0):
        raise ValueError('固定缩放时不能启用缩放学习率')
    if not 0 <= cfg['anneal_to'] <= 1 or any(not math.isfinite(v) or v < 0 for v in cfg['lr'].values()):
        raise ValueError('软边学习率须为有限非负数，退火比例须在 0 到 1 之间')
    # 只限制 CPU 进程的内存风险，不按实物件数截短二维候选。
    if cfg['count'] > 1000000:
        raise ValueError('软边候选超过一百万，请分区或减少候选数')
    return cfg


def _png(width, height, rgba):
    def chunk(tag, data):
        return struct.pack('>I',len(data)) + tag + data + struct.pack('>I',zlib.crc32(tag+data))
    stride = width*4
    rows = b''.join(b'\0'+rgba[i:i+stride] for i in range(0,len(rgba),stride))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR',struct.pack('>IIBBBBB',width,height,8,6,0,0,0)) +
            chunk(b'IDAT',zlib.compress(rows)) + chunk(b'IEND',b''))


def _read_ir(path,aspect=None):
    """只接受原版 Ir 或本工具输出的同格式数据，禁止执行和嵌套文件引用。"""
    path = checked_path(path, {'.json','.cbor'})
    if path.stat().st_size > 256 * 1024**2:
        raise ValueError('软边旧稿超过 256 MiB，请按区域处理')
    raw = path.read_bytes()
    from . import project
    strokes=[]
    saved={}
    if path.suffix.lower()=='.cbor':
        ir,strokes=project.read(path,raw,aspect)
    else:
        ir=json.loads(raw.decode('utf-8-sig'))
        if isinstance(ir,dict) and ir.get('format')=='qx-soft/1':
            saved=ir
            if not isinstance(saved.get('settings'),dict) or 'ir' not in saved:raise ValueError('软边工程缺参数或图元')
            strokes=saved.get('strokes',[])
            if not isinstance(strokes,list):raise ValueError('模糊笔刷无效')
            ir=saved['ir']
    def real(x):
        return type(x) in (int, float) and abs(x) <= 3.4e38
    def vector(x, n):
        return isinstance(x,list) and len(x)==n and all(real(v) for v in x)
    def color(x):
        return vector(x,4) and 0 <= x[3] <= 1 and all(0 <= v <= x[3]+1e-6 for v in x[:3])
    if (not isinstance(ir,dict) or set(ir)!={'aspect_ratio','background','splats'}
        or not real(ir['aspect_ratio']) or ir['aspect_ratio'] <= 0 or not color(ir['background'])
        or not isinstance(ir['splats'],list) or not 1<=len(ir['splats'])<=1000000):
        raise ValueError('软边旧稿需要画幅比例、预乘背景色及非空图元数组')
    for index,item in enumerate(ir['splats']):
        if (not isinstance(item,dict) or set(item)!={'pos','size','rot','color','scale'}
            or not all(vector(item[k],2) for k in ('pos','size','scale'))
            or not real(item['rot']) or not color(item['color'])
            or min(*item['size'],*item['scale']) <= 0):
            raise ValueError(f'软边旧稿第 {index+1} 件参数不完整、尺寸无效或颜色未按透明度预乘')
    result=ir,hashlib.sha256(raw).hexdigest()
    return (*result,strokes,saved) if aspect is not None else result


def compute(rgba, settings, budget, seed):
    settings = dict(settings)
    reuse = settings.pop('reuse', None)
    from . import project
    h,w=rgba.shape[:2]
    strokes=[]
    saved={}
    ref_sha=hashlib.sha256(rgba.tobytes()).hexdigest()
    if reuse is not None:
        ir, old_hash,strokes,saved = _read_ir(reuse,w/h)
        if saved:
            if saved.get('rgba_sha256')!=ref_sha or saved.get('size')!=[w,h]:raise ValueError('软边工程与参考图不同，请用旧稿对应的原图与裁切参数')
            if seed is None:seed=saved.get('seed')
            old=saved['settings']
            from ...bridge.art_contracts import art
            from ...bridge.mcp_server import _deep
            _deep(old,art['painting']['options']['properties']['splat'],'软边工程参数')
            if 'reuse' in old or 'blur_map' in old:raise ValueError('工程不得引用其他文件')
            if 'iterations' in settings and 'refine_steps' not in settings:old.pop('refine_steps',None)
            if 'lr' in settings:settings['lr']={**old.get('lr',{}),**settings['lr']}
            settings={**old,**settings}
            if saved.get('blur_sha256') and not strokes and 'blur_map' not in settings:raise ValueError('该工程使用模糊图，请再次选择对应 blur_map')
        if strokes and 'blur_map' in settings:raise ValueError('原工程已有模糊笔刷，请勿同时指定灰度模糊图')
        if str(reuse).lower().endswith('.cbor'):settings.setdefault('resolution',max(32,w,h))
        if settings.setdefault('count',len(ir['splats'])) != len(ir['splats']):
            raise ValueError('软边旧稿图元数与指定 count 不一致，未截短或补件')
    if 'blur_max' in settings and 'blur_map' not in settings:raise ValueError('设置 blur_max 需要模糊图')
    if seed is None:seed=0
    if type(seed) is not int or not 0<=seed<2**32:raise ValueError('软边工程随机种子无效')
    blur=None
    if 'blur_map' in settings:
        blur_max=settings.get('blur_max',31)
        blur,blur_hash=project.blur_image(settings.pop('blur_map'),w,h,settings.pop('blur_max',31))
    elif strokes:
        try:blur=project.strokes_map(strokes,w,h)
        except (TypeError,KeyError,IndexError,OverflowError) as exc:raise ValueError('模糊笔刷参数不完整') from exc
        blur_hash=hashlib.sha256(blur.tobytes()).hexdigest()
    cfg = _settings(settings, budget)
    saved_settings=cfg.copy()
    if blur is not None and not strokes:saved_settings['blur_max']=blur_max
    if saved.get('blur_sha256') and blur_hash!=saved['blur_sha256']:raise ValueError('软边工程与模糊图不同')
    if blur is not None:cfg['blur_sha256']=blur_hash
    node = os.environ.get('QIANXING_NODE', '').strip() or shutil.which('node')
    if not node or not Path(node).is_file():
        raise ValueError('软边拟合需要本地 Node，请先检查依赖或关闭软边拟合')
    if hashlib.sha256((DIRECTORY/'splat-core.js').read_bytes()).hexdigest() != CORE:
        raise ValueError('软边算法文件与交付版本不符，请检查安装包')
    h,w = rgba.shape[:2]
    header = dict(width=w, height=h, seed=seed, options=cfg)
    if reuse is not None:
        factor = min(1, cfg['resolution']/max(w,h))
        fw,fh = (max(1,math.floor(d*factor+.5)) for d in (w,h))
        if not math.isclose(ir['aspect_ratio'],fw/fh,rel_tol=1e-6):
            raise ValueError('旧稿宽高比与训练画幅不符。请核对原图、裁切和拟合分辨率')
        header['initial'] = ir
        header['options']['reuse_sha256'] = old_hash
    data = json.dumps(header,allow_nan=False).encode()+b'\n'+rgba.tobytes()+(b'' if blur is None else blur.tobytes())
    env = {k:v for k,v in os.environ.items() if k.upper() not in
           ('NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS','NODE_V8_COVERAGE','NODE_REDIRECT_WARNINGS')}
    try:
        proc = subprocess.run([node,str(DIRECTORY/'fit.cjs')],cwd=DIRECTORY,input=data,capture_output=True,
            env=dict(env,NODE_DISABLE_COMPILE_CACHE='1'),timeout=900,
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError('软边 CPU 拟合超过十五分钟，未建件。请降低训练尺寸、步数或分区') from exc
    except OSError as exc:
        raise ValueError('无法启动本地 Node 软边拟合器') from exc
    if proc.returncode:
        raise ValueError(f'软边拟合器失败（退出码 {proc.returncode}），请检查 Node、学习率和内存')
    line,_,pixels = proc.stdout.partition(b'\n')
    try:
        out = json.loads(line)
        report = out['stats']
        fw,fh = report['training_size']
        if len(pixels) != fw*fh*4 or len(out['ir']['splats']) != cfg['count']:
            raise ValueError('缺图或缺件')
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError('软边拟合器没有返回完整的参数和图像') from exc
    png = _png(fw,fh,pixels)
    ir = json.dumps(out['ir'],separators=(',',':'),allow_nan=False).encode()
    report.update(core_sha256=CORE,ir_sha256=hashlib.sha256(ir).hexdigest(),
                  picture_sha256=hashlib.sha256(png).hexdigest(),rgba_sha256=hashlib.sha256(rgba.tobytes()).hexdigest(),
                  backend='CPU',tried=0,winners=0,
                  note='软边、透明度和背景只保存在二维回放中。实片按采样原图重新取色，逐件都是不透明硬边。')
    project_doc=dict(format='qx-soft/1',size=[w,h],rgba_sha256=ref_sha,settings=saved_settings,seed=seed,ir=out['ir'])
    if blur is not None:project_doc['blur_sha256']=blur_hash
    if strokes:project_doc['strokes']=strokes
    out.update(png=png,raw=ir,project=json.dumps(project_doc,allow_nan=False,separators=(',',':')).encode())
    return out


def preserve(out):
    report = out['stats']
    for name,data,ext in [('ir_path',out['raw'],'.json'),('picture',out['png'],'.png'),('project_path',out['project'],'.json')]:
        path = checked_path(WORK/'看图'/'软边拟合'/(hashlib.sha256(data).hexdigest()+ext),{ext},write=True)
        if path.exists():
            if path.read_bytes() != data:
                raise ValueError('同名软边回放已被更改，已停止写入并保留现有文件')
        else:
            atomic_write(path,data)
        report[name] = str(path)


def candidates(out, width, height, top, bottom):
    """从 y 向上的归一化参数映回原图，长边缩放取整造成的两轴倍率差也计入。"""
    fw,fh = out['stats']['training_size']
    sx,sy = width/fw,height/fh
    queue = []
    for index,s in enumerate(out['ir']['splats']):
        x,y = s['pos'][0]*width,(1-s['pos'][1])*height
        angle = -s['rot']
        c,t = math.cos(angle),math.sin(angle)
        a,b = [z*d*u/2 for z,d,u in zip(s['size'],(fw,fh),s['scale'])]
        if min(a,b,s['color'][3]) <= 0:
            continue
        dy = sy*(abs(t)*a + abs(c)*b)
        if y+dy <= top or y-dy >= bottom:
            continue
        if sx == sy:
            a,b = a*sx,b*sy
        else:
            axes,(a,b),_ = np.linalg.svd([[sx*c*a,-sx*t*b],[sy*t*a,sy*c*b]])
            angle = math.atan2(axes[1,0],axes[0,0])
        queue.append((a*b*s['color'][3],index,(x,y-top,float(a),float(b),math.degrees(angle))))
    queue.sort(reverse=True)
    return queue

