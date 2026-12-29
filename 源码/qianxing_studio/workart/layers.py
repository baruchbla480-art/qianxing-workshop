"""从本项目 stage4_glb/regions.py 移植。移除固定 PATCH 和提灯依赖，面向任意色块。"""
from collections import deque
import numpy as np

def require(ok,message):
    if not ok:raise ValueError(message)


def code(a):
    return a.astype('i8') @ np.array([65536, 256, 1],dtype='i8')


def rgb(n):
    return np.array([n >> 16, (n >> 8) & 255, n & 255], dtype='u1')


def runs(mask):
    """把相邻行完全相同的区间垂直合并。区间采用左闭右开。"""
    prev = {}
    for y,line in enumerate(np.vstack([mask,np.zeros((1,mask.shape[1]),bool)])):
        spans = np.flatnonzero(np.diff(np.r_[False,line,False])).reshape(-1,2)
        nxt = {}
        for a,b in spans:
            key = int(a), int(b)
            nxt[key] = prev.pop(key,y)
        for (a,b),start in prev.items():
            yield a,start,b,y
        prev = nxt


def flood(mask, start):
    q = deque([start])
    h,w = mask.shape
    connected = np.zeros_like(mask)
    connected[start] = True
    while q:
        y,x = q.popleft()
        for r,c in ((y-1,x),(y+1,x),(y,x-1),(y,x+1)):
            if 0 <= r < h and 0 <= c < w and mask[r,c] and not connected[r,c]:
                connected[r,c] = True
                q.append((r,c))
    return connected


def islands(mask):
    rest = mask.copy()
    while rest.any():
        blob = flood(rest,tuple(np.argwhere(rest)[0]))
        rest[blob] = False
        yield blob


def filled(mask):
    """只填被色块完全包围的岛，后面的层恢复这些洞，不向背景扩张。"""
    return ~flood(np.pad(~mask,1,constant_values=True),(0,0))[1:-1,1:-1]


def outline(mask):
    a = np.pad(mask,1)
    return mask & ~(a[:-2,1:-1] & a[2:,1:-1] & a[1:-1,:-2] & a[1:-1,2:])


def layers(pixels):
    def split(mask, depth):
        require(depth < 12, '色块嵌套过深，请改为平铺')
        # 小印中的开口、暗线、近色边和单像素宜并排，避免在小范围堆太多层。
        if depth >= 2 and mask.sum() <= 256 and len(np.unique(pixels[mask])) > 2:
            for color in np.unique(pixels[mask]):
                for rect in runs(mask & (pixels == color)):
                    yield (int(color),depth,*rect)
            return
        vals,counts = np.unique(pixels[outline(mask)],return_counts=True)
        val = int(vals[np.argmax(counts)])
        for rect in runs(mask):
            yield (val,depth,*rect)
        seen = np.zeros_like(mask)
        for blob in islands(mask & (pixels != val)):
            if (seen & blob).any():
                continue
            envelope = filled(blob) & mask
            require(not (envelope & seen).any() and envelope.sum() < mask.sum(),
                    '色界不能无歧义地逐层分解，请改为平铺')
            seen |= envelope
            yield from split(envelope,depth+1)
    yield from split(np.ones_like(pixels,bool),0)



def optimized(pixels,mode,config):
    """候选必须逐像素重画。按覆盖关系压紧图层，避免给相互独立的块增加厚度。"""
    from pathlib import Path
    import os,shutil,subprocess,json
    node=os.environ.get('QIANXING_NODE','').strip() or shutil.which('node')
    if not node or not Path(node).is_file():raise RuntimeError('找不到本地 Node')
    directory=Path(__file__).resolve().parent
    h,w=pixels.shape
    header=dict(width=w,height=h,mode=mode,config=config)
    buf=json.dumps(header,allow_nan=False).encode('ascii')+b'\n'+pixels.astype('<i4').tobytes()
    env={k:v for k,v in os.environ.items() if k.upper() not in ('NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS')}
    try:
        run=subprocess.run([node,str(directory/'rectangles.mjs')],env=dict(env,NODE_DISABLE_COMPILE_CACHE='1'),
             cwd=directory,input=buf,capture_output=True,timeout=15+config.get('safeTimeSeconds',10),
             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired) as exc:raise RuntimeError('矩形优化器不可用或超时') from exc
    if run.returncode:raise RuntimeError('矩形优化器未正常结束')
    depth=np.full((h,w),-1,dtype=np.int32)
    repaint=np.full_like(pixels,-1)
    result=[]
    for color,x,y,x2,y2 in json.loads(run.stdout):
        require(0<=x<x2<=w and 0<=y<y2<=h and 0<=color<=0xffffff,'矩形越界')
        local=depth[y:y2,x:x2]
        z=int(local.max())+1
        local[:]=z
        repaint[y:y2,x:x2]=color
        result.append((color,z,x,y,x2,y2))
    require(np.array_equal(repaint,pixels),'优化器改变了颜色或填死透明孔')
    return result


def plan(pixels,budget,stack=True,*,optimizer='safe-overdraw',config=None):
    from .texture import _rects
    h,w=pixels.shape
    flat=[]
    for y_axis in (False,True):
        current=[]
        for a,b,c,d,val in _rects(pixels.T if y_axis else pixels):
            if val<0:continue
            current.append((val,0,b,a,d,c) if y_axis else (val,0,a,b,c,d))
            if len(current)>max(200000,budget):raise ValueError('色块过多，请按区域处理')
        if not y_axis or len(current)<len(flat):flat=current
    groups=flat
    note='透明图只在不透明区平铺，保留开孔' if (pixels<0).any() else ''
    if stack and not note and len(flat)>1:
        try:
            # 复杂照片先按颜色数和现有可用件数排除不可能的层级搜索。
            if len(np.unique(pixels))>budget:raise ValueError('颜色数量超过预算')
            if len(flat)>budget*32:raise ValueError('需要按区域处理高密图案')
            candidate=list(layers(pixels))
            if len(candidate)<len(flat):groups=candidate
        except ValueError as exc:note='改用无损平铺。'+str(exc)
    method='分层' if groups is not flat else '平铺'
    if stack and len(flat)>1:
        if optimizer not in ('exact','safe-overdraw','fast-overdraw','nested'):raise ValueError('无法识别的矩形优化模式')
        if optimizer!='nested':
            try:
                alt=optimized(pixels,optimizer,config or {})
                if len(alt)<len(groups) or optimizer=='exact':
                    if optimizer!='exact' or len(alt)<len(flat):groups=alt
                    else:groups=flat
                    method=optimizer
                    note='原图逐像素重画通过，使用覆盖顺序分层' if optimizer!='exact' else '无叠层覆盖'
            except RuntimeError as exc:
                note=str(exc)+'，沿用原分层或平铺，未试高级覆盖'
                if config or optimizer!='safe-overdraw':raise ValueError(note) from exc
    if len(groups)>budget:raise ValueError(f'需要 {len(groups)} 片，本次预算 {budget} 片，未删细节')
    view=np.full((h,w),-1,dtype=np.int64)
    depth=np.full((h,w),-1,dtype=np.int32)
    for value,level,x,y,x2,y2 in groups:
        require(int(depth[y:y2,x:x2].max())==level-1,'层级不连续或同层重叠')
        depth[y:y2,x:x2]=level
        view[y:y2,x:x2]=value
    require(np.array_equal(view,pixels),'分层复核发现空缺、盖孔或串色')
    return groups,dict(flat=len(flat),pieces=len(groups),layers=int(depth.max())+1,checked_pixels=h*w,note=note,optimizer=method)
