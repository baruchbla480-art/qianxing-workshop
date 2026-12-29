"""图片转图元原计算线程接入。保留原二维参数，三维候选与原图重新比较。"""
import hashlib,json,os,shutil,subprocess
import numpy as np
from pathlib import Path
from ...config import WORK,checked_path,atomic_write
from . import DIRECTORY,_png


def _run(pixels,key,seed,options):
    exe=os.environ.get('QIANXING_NODE','').strip() or shutil.which('node')
    if not exe or not Path(exe).is_file():raise ValueError('图片图元原线程需要本机 Node')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('NODE_')}
    h,w=pixels.shape[:2]
    args=dict(options,engine=key,seed=seed,width=w,height=h)
    raw=json.dumps(args,allow_nan=False).encode()+b'\n'+pixels.tobytes()
    try:
        out=subprocess.run([exe,str(DIRECTORY/'element.cjs')],input=raw,capture_output=True,cwd=DIRECTORY,
             timeout=900,env=env,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired) as e:raise ValueError('原图元线程未完成，请减小采样或件数') from e
    if out.returncode:raise ValueError('原图元线程失败，检查 Node、算法、输入和预算。'+out.stderr.decode('utf8','replace').splitlines()[0][:160])
    line,_,preview=out.stdout.partition(b'\n')
    return json.loads(line),preview


def compute(pixels,settings,budget,seed):
    from . import compute as soft
    h,w=pixels.shape[:2]
    opts=dict(settings)
    key=opts.pop('engine')
    decision=None
    if key=='auto':
        if 'primitive_size' in opts:raise ValueError('primitive_size 仅用于轮廓线程')
        stride=max(1,int(np.ceil(max(w,h)/256)))
        decision,_=_run(pixels[::stride,::stride],key,seed,{})
        key='splat' if decision['splat'] else 'classic'
    if key=='splat':
        result=soft(pixels,opts,budget,seed)
        result['stats']['auto']=decision
        return result
    if key=='outline' and set(opts)-{'primitive_size'}:raise ValueError('轮廓线程接受 primitive_size')
    if key=='classic' and decision is None and set(opts)-{'count'}:raise ValueError('旧单族线程接受 count')
    if key!='outline' and 'primitive_size' in opts:raise ValueError('primitive_size 仅用于轮廓线程')
    if key=='gaussian':
        opts.setdefault('iterations',600)
        opts.setdefault('resolution',512)
    if key!='outline':opts.setdefault('count',budget)
    result,preview=_run(pixels,key,seed,opts)
    if not result['elements']:raise ValueError('原图元线程没有得到候选，请核对前景与参数')
    if preview and len(preview)!=4*w*h:raise ValueError('原线程回放尺寸不符')
    raw=json.dumps(result,allow_nan=False,separators=(',',':')).encode()
    stats=dict(engine=key,backend='CPU',count=len(result['elements']),seed=seed,auto=decision,
               settings=result['config'],tried=0,winners=0,elements_sha256=hashlib.sha256(raw).hexdigest(),
               note='原二维图元仅提名形状，实片按原图重新取色，采用数看 winners。')
    return dict(elements=result['elements'],stats=stats,raw=raw,png=_png(w,h,preview) if preview else None)


def candidates(out,top,bottom):
    scale=out['stats']['settings'].get('primitive_size',1) if out['stats']['engine']=='outline' else 1
    queue=[]
    for i,r in enumerate(out['elements']):
        if r.get('type')!='ellipse':continue
        x,y=r['center']['x']*scale,-r['center']['y']*scale
        a,b=r['size']['rx']*scale,r['size']['ry']*scale
        if min(a,b)<=0 or y+max(a,b)<=top or y-max(a,b)>=bottom:continue
        queue.append((a*b*r.get('alpha',1),i,(x,y-top,a,b,-r['rotation']['z'])))
    return sorted(queue,reverse=True)


def preserve(out):
    for key,ext,data in [('elements_path','.json',out['raw']),('picture','.png',out['png'])]:
        if not data:continue
        path=checked_path(WORK/'看图'/'原图元'/(hashlib.sha256(data).hexdigest()+ext),{ext},write=True)
        if path.exists():
            if path.read_bytes()!=data:raise ValueError('已有图元回放被改动，保留原文件')
        else:atomic_write(path,data)
        out['stats'][key]=str(path)
