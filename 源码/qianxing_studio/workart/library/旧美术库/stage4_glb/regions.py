"""按真实像素色界提取矩形。实体分层仅适用于可接受微小起伏的独立徽记。"""
from collections import deque
import numpy as np

from .source import require, PATCH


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


def raster_plan(pic, mode, protect):
    """轻量档合并 2×2 区域，明确保留选区。反例档忽略保护，用于检测小印丢色。"""
    h,w = pic.shape[:2]
    require(h*w <= 16384, '本试验只处理独立小徽记，最长总计 16384 个像素')
    image = pic.copy()
    x,y,x2,y2 = PATCH
    if mode in ('coarse','negative'):
        require(w%2 == h%2 == 0,'轻量档只处理偶数尺寸')
        image = pic[1::2,1::2].repeat(2,0).repeat(2,1)
        if mode == 'coarse' and protect:
            k = np.s_[y//2*2:(y2+1)//2*2,x//2*2:(x2+1)//2*2]
            image[k] = pic[k]
        elif mode == 'negative':
            # 全图近色归并的对照。仅采用出现次数更多且逐通道误差小于等于 4 的颜色。
            colors,counts = np.unique(pic.reshape(-1,3),axis=0,return_counts=True)
            for n in np.argsort(counts):
                delta = np.abs(colors.astype(int)-colors[n]).max(axis=1)
                good = (delta <= 4) & (counts > counts[n])
                if good.any():
                    image[(image == colors[n]).all(axis=-1)] = colors[np.argmax(good*counts)]
    else:
        require(mode in ('flat','exact'), '未知色界方案')
    pixels = code(image)
    flat = [(int(k),0,*rect) for k in np.unique(pixels) for rect in runs(pixels == k)]
    batches = flat if mode == 'flat' else list(layers(pixels))
    # 防止邻层串色、同层互相遮挡及漏片。这里不依赖渲染或导出器。
    view = np.full((h,w),-1,'i8')
    last = np.full((h,w),-1,int)
    for color,level,i,j,ex,ey in batches:
        require((last[j:ey,i:ex] == level-1).all(), '叠层有孔或重复覆盖')
        last[j:ey,i:ex] = level
        view[j:ey,i:ex] = color
    require(np.array_equal(view,pixels), '重排后像素丢色')
    changes = np.any(pic != image,axis=-1)
    stats = {'uv_triangles':2,'pixels':h*w,'source_colors':len(np.unique(code(pic))),
             'output_colors':len(np.unique(pixels)),
             'horizontal_runs':int(h+(pixels[:,1:]!=pixels[:,:-1]).sum()),
             'exact_equal_run_rectangles':len(flat),'submitted_boxes':len(batches),
             'layers':int(last.max())+1,'changed_pixel_centers':int(changes.sum()),
             'changed_in_selection':int(changes[y:y2,x:x2].sum()) if protect else None}
    return batches, stats
