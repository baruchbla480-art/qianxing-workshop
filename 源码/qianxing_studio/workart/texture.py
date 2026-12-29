"""把图案色界映射回真实表面。输入颜色为 Blender 线性 RGB(A)，第零行在下。

参考 模型转千星 engine/convert/color-regions.js (GPL-3.0) 的整图调色板、跨面共享色区思路。
沿用自家 stage4_glb/regions.py 的同色行段合并方法。这里直接裁剪带 XYZ、UV 的凸面，
不靠重心采样决定整面颜色，也不从 UV 反解 XYZ，故能处理镜像、窄条和退化贴图坐标。
"""
import math
import numpy as np
from . import pattern


_QUALITY = {'high': 96, 'balanced': 32, 'light': 8}
_ALIAS = {'高精度': 'high', '均衡': 'balanced', '轻量': 'light'}


def _image(pixels):
    p = np.asarray(pixels)
    if (p.ndim != 3 or p.shape[2] not in (3, 4) or not min(p.shape)
            or p.shape[0] * p.shape[1] > 4096 ** 2 or p.dtype.kind not in 'fiu'):
        raise ValueError('贴图需要有效的线性 RGB 或 RGBA 像素，最多 16777216 像素')
    rgb = np.empty((*p.shape[:2], 3), np.uint8)
    alpha = np.ones(p.shape[:2], np.float32)
    clipped = np.zeros_like(alpha,dtype=bool)
    for y in range(0, len(p), 128):
        s = slice(y, y + 128)
        block = p[s]
        if not np.isfinite(block).all():
            raise ValueError(f'贴图从第 {y + 1} 行起的像素块含无效数值')
        if p.shape[2] == 4:
            alpha[s] = np.clip(block[...,3],0,1)
        light = block[..., :3]
        clipped[s] = np.any((light < 0) | (light > 1), axis=-1)
        x = np.clip(light, 0., 1.)
        rgb[s] = np.rint(255 * np.where(x <= .0031308, x * 12.92, 1.055 * x ** (1 / 2.4) - .055))
    return rgb, alpha, clipped


def _pack(c):
    return (c[..., 0].astype(np.int32) << 16) | (c[..., 1].astype(np.int32) << 8) | c[..., 2]


def _palette(rgb, limit):
    """少色图精确保色。复杂图按色域跨度分箱，避免把极少量远色压进大底色。"""
    packed = _pack(rgb)
    if len(np.unique(packed[:min(128, len(rgb))])) <= limit:
        unique = np.unique(packed)
        if len(unique) <= limit:
            return packed, np.zeros(packed.shape, np.uint8), len(unique)
    codes = ((packed >> 9) & 0x7c00) | ((packed >> 6) & 0x3e0) | ((packed >> 3) & 31)
    del packed
    bins = np.bincount(codes.ravel(), minlength=32768)
    present = np.flatnonzero(bins)
    count = bins[present]
    means = np.array([np.bincount(codes.ravel(), weights=x.ravel(), minlength=32768)[present] / count
                      for x in rgb.transpose(2, 0, 1)]).T
    boxes = []

    def push(indices):
        spans = np.ptp(means[indices], axis=0) * [1., 1.15, .9]
        dim = int(np.argmax(spans))
        boxes.append((float(spans[dim] * math.log2(2 + count[indices].sum())), dim, indices))

    push(np.arange(len(present)))
    while len(boxes) < min(limit, len(present)):
        i = max(range(len(boxes)), key=lambda k: boxes[k][0])
        score, dim, indices = boxes.pop(i)
        if score <= 0:
            push(indices)
            break
        channel = means[indices, dim]
        left = channel < (channel.min() + channel.max()) * .5
        push(indices[left])
        push(indices[~left])
    lut = np.zeros((32768, 3), np.uint8)
    for _, _, indices in boxes:
        lut[present[indices]] = np.rint(np.average(means[indices], weights=count[indices], axis=0))
    error = np.empty(codes.shape, np.uint8)
    for y in range(0, len(rgb), 128):
        s = slice(y, y + 128)
        selected = lut[codes[s]]
        error[s] = np.abs(rgb[s].astype(np.int16) - selected).max(axis=-1)
        codes[s] = _pack(selected)
    return codes, error, len(boxes)


def _rects(labels):
    """水平相邻同色像素连成段，垂直方向只合并边界一致的段，决不盖住孔或细线。"""
    active = {}
    width = labels.shape[1]
    last = None
    for row, line in enumerate(labels):
        if last is not None and np.array_equal(line, last):
            continue
        last = line
        ends = np.flatnonzero(line[1:] != line[:-1]) + 1
        start = 0
        following = {}
        for end in (*ends.tolist(), width):
            key = start, end, int(line[start])
            following[key] = active.pop(key, row)
            start = end
        for (a, b, color), y in active.items():
            yield a, y, b, row, color
        active = following
    for (a, b, color), y in active.items():
        yield a, y, b, len(labels), color


class _Index:
    """每幅图建立一次分块索引，面只访问覆盖到的图块。"""
    def __init__(self, labels):
        self.h, self.w = labels.shape
        self.rects = []
        self.grid = {}
        # 在横纵两种无损覆盖中选择较少的。窄边、孤岛和透明区不被邻块覆盖。
        for rect in _rects(labels):
            self.rects.append(rect)
            if len(self.rects)>200000:break
        vertical=[]
        for a,b,c,d,color in _rects(labels.T):
            vertical.append((b,a,d,c,color))
            if len(vertical)>=len(self.rects):break
        if len(vertical)<len(self.rects):self.rects=vertical
        if len(self.rects)>200000:
            raise ValueError('贴图色块超过 20 万，请分区处理，或降低色阶、缩小贴图后重试')
        for i, rect in enumerate(self.rects):
            a, b, c, d = rect[:4]
            for j in range(b // 64, (d - 1) // 64 + 1):
                for k in range(a // 64, (c - 1) // 64 + 1):
                    self.grid.setdefault((k, j), []).append(i)

    def candidates(self, lower, upper, mirror):
        w, h = self.w, self.h
        x, y = np.floor(lower).astype(int)
        xe, ye = np.maximum(np.ceil(upper).astype(int), [x + 1, y + 1])
        if (((xe - 1) // w - x // w + 1) * ((ye - 1) // h - y // h + 1)) > 1024:
            raise ValueError('单面跨越超过 1024 张重复贴图，请拆开后转换')
        for ty in range(y // h, (ye - 1) // h + 1):
            for tx in range(x // w, (xe - 1) // w + 1):
                sx, sy = int(tx * w), int(ty * h)
                ax, bx = max(0, x - sx), min(w, xe - sx)
                ay, by = max(0, y - sy), min(h, ye - sy)
                flipx,flipy=mirror and tx%2,mirror and ty%2
                if flipx:ax,bx=w-bx,w-ax
                if flipy:ay,by=h-by,h-ay
                ids = set()
                for j in range(ay // 64, (by - 1) // 64 + 1):
                    for k in range(ax // 64, (bx - 1) // 64 + 1):
                        ids.update(self.grid[k, j])
                for idx in sorted(ids):
                    a, b, c, d, color = self.rects[idx]
                    if a < bx and c > ax and b < by and d > ay:
                        if flipx:a,c=w-c,w-a
                        if flipy:b,d=h-d,h-b
                        yield a + sx, b + sy, c + sx, d + sy, color, sx, sy, flipx, flipy


def _clip(poly, a, b, c, d):
    for axis, bound, sign in ((3, a, 1), (3, c, -1), (4, b, 1), (4, d, -1)):
        out = []
        u = poly[-1]
        du = sign * (u[axis] - bound)
        for v in poly:
            dv = sign * (v[axis] - bound)
            if (du < 0 < dv) or (dv < 0 < du):
                hit = u + (v - u) * (du / (du - dv))
                hit[axis] = bound
                out.append(hit)
            if dv >= 0:
                out.append(v)
            u, du = v, dv
        if len(out) < 3:
            return []
        poly = out
    return poly


def _normal(poly):
    return np.cross(poly[1:-1, :3] - poly[0, :3], poly[2:, :3] - poly[0, :3])


def _used_uv(uv, shape, extension):
    """凸面在每行像素内投影成一段。只触到边或角的像素不占表面积。
    对 UV 退化成线或点的面，采用与 candidates 一致的半开区间。
    """
    h, w = shape
    used = np.zeros(shape, bool)
    for i, tex in enumerate(uv):
        points = np.asarray(tex, float)
        if (points.ndim != 2 or points.shape[1] != 2 or not 3 <= len(points) <= 256
                or not np.isfinite(points).all() or np.any(np.abs(points)>1e5)):
            raise ValueError(f'第 {i + 1} 面的 UV 缺失或越界')
        if extension in ('EXTEND','CLIP'):
            if points.min()<0 or points.max()>1:
                raise ValueError('非平铺贴图超出 UV 范围，请先烘焙')
            points = np.minimum(points, np.nextafter(1.,0.))
        points = points * [w,h]
        x0,y0 = np.floor(points.min(0)).astype(int)
        x1,y1 = np.maximum(np.ceil(points.max(0)).astype(int), [x0+1,y0+1])
        if ((x1-1)//w - x0//w + 1)*((y1-1)//h - y0//h + 1)>1024:
            raise ValueError('单面跨越超过 1024 张重复贴图，请拆开后转换')
        if max(x1-x0,y1-y0)==1:
            x,y=x0%w,y0%h
            if extension=='MIRROR':
                if x0//w%2:x=w-1-x
                if y0//h%2:y=h-1-y
            used[y,x]=True
            continue
        # 一次只取一个纵向平铺区，避免大量重复 UV 占用不必要的内存。
        for ty in range(y0//h,(y1-1)//h+1):
            start,end=max(y0,ty*h),min(y1,(ty+1)*h)
            ys=np.arange(start,end)
            left=np.full(len(ys), np.inf)
            right=np.full(len(ys), -np.inf)
            for (a,b),(c,d) in zip(points,np.roll(points,-1,axis=0)):
                if b>d:a,b,c,d=c,d,a,b
                hit=(ys<=d)&(ys+1>=b)
                if b==d:
                    lo,hi=min(a,c),max(a,c)
                else:
                    t0=np.maximum(b,ys[hit])
                    t1=np.minimum(d,ys[hit]+1)
                    def project(t):
                        return np.where(t==d,c,a+(c-a)*((t-b)/(d-b)))
                    xa,xb=project(t0),project(t1)
                    lo,hi=np.minimum(xa,xb),np.maximum(xa,xb)
                left[hit]=np.minimum(left[hit],lo)
                right[hit]=np.maximum(right[hit],hi)
            yy=ys-ty*h
            if extension=='MIRROR' and ty%2:yy=h-1-yy
            for y,lo,hi in zip(yy,np.floor(left).astype(int),np.ceil(right).astype(int)):
                hi=max(lo+1,hi)
                for tx in range(lo//w,(hi-1)//w+1):
                    a,c=max(0,lo-tx*w),min(w,hi-tx*w)
                    if extension=='MIRROR' and tx%2:a,c=w-c,w-a
                    used[y,a:c]=True
        if i<4 and used.all():break
    return used


def _loss_points(poly, error, flags, shift, flipx, flipy, source, color, alpha, scale, area,baseline=None):
    """按实际交集保留全部变化。只合并相邻、原因相同且原色及透明度一致的区域。"""
    coords=poly[:,3:]-shift
    view=(slice(None,None,-1 if flipy else 1),slice(None,None,-1 if flipx else 1))
    h,w=flags.shape
    a,b=np.floor(coords.min(0)).astype(int)
    c,d=np.maximum([a+1,b+1],np.ceil(coords.max(0)).astype(int))
    a,b=max(a,0),max(b,0)
    c,d=min(c,w),min(d,h)
    if a>=c or b>=d:return
    reasons=flags[view][b:d,a:c]
    if not reasons.any():return
    # 用透明度的单精度位和原色、原因一起分段，避免把独立断点或半透渐变压成一个例子。
    code=(source[view][b:d,a:c].astype(np.int64)<<8) | reasons
    code|=alpha[view][b:d,a:c].astype(np.float32,copy=False).view(np.uint32).astype(np.int64)<<32
    if baseline is not None:
        # 原色相同但原档色不同时也拆开记录。分桶仅处理完全不透明的像素。
        full=alpha[view][b:d,a:c]==1.
        prior=baseline[view][b:d,a:c][full].astype(np.int64)
        code[full]=(code[full]&0xffffffff)|(prior<<32)|(1<<62)
    code[reasons==0]=0
    for x,y,hi,top,key in _rects(code):
        if not key:continue
        u,v=a+x+shift[0],b+y+shift[1]
        hit=_clip(poly,u,v,a+hi+shift[0],b+top+shift[1])
        if not hit:continue
        hit=np.asarray(hit)
        surface=float(np.linalg.norm(_normal(hit).sum(0)))
        if surface<=area*1.e-15:continue
        center=hit.mean(axis=0)
        x1,x2=(w-a-hi,w-a-x) if flipx else (a+x,a+hi)
        y1,y2=(h-b-top,h-b-y) if flipy else (b+y,b+top)
        col,yy=np.floor(center[3:]-shift).astype(int)
        if flipx:col=w-1-col
        if flipy:yy=h-1-yy
        col,yy=int(np.clip(col,x1,x2-1)),int(np.clip(yy,y1,y2-1))
        yield dict(point=center[:3].tolist(),pixel=[col,yy],uv=(center[3:]/scale).tolist(),
                   pixel_bounds=[int(x1),int(y1),int(x2),int(y2)],boundary=hit[:,:3].tolist(),
                   uv_boundary=(hit[:,3:]/scale).tolist(),surface_area=surface/2,
                   issues=[name for flag,name in pattern.TYPES.items() if flag&key],
                   before=f'#{source[yy,col]:06X}',after=f'#{color:06X}' if color>=0 else None,
                   before_alpha=float(alpha[yy,col]),after_alpha=float(color>=0),
                   rgb_error=int(error[yy,col]),alpha_or_hdr=bool(key&(pattern.ALPHA|pattern.HDR)))


def _surface_palette(rgb, visible, limit):
    """不让未使用的图集、透明底色或重复图块挤占色阶和输出件数。"""
    if visible.all():return _palette(rgb,limit)
    labels=np.full(visible.shape,-1,np.int32)
    error=np.zeros(visible.shape,np.uint8)
    if not visible.any():return labels,error,0
    packed,dist,n=_palette(rgb[visible].reshape(-1,1,3),limit)
    labels[visible]=packed.ravel()
    error[visible]=dist.ravel()
    return labels,error,n


def _bucket_colors(labels,active,factor):
    """Mineshin README 的底面分桶。每桶只对本面实际使用的可变实色做均值，余边按实际大小。"""
    out=labels.copy()
    h,w=labels.shape
    starts=np.arange(0,w,factor)
    cols=np.arange(w)//factor
    for y in range(0,h,256):
        rows=slice(y,y+256)
        good=active[rows]
        if not good.any():continue
        ticks=np.arange(0,len(good),factor)
        def reduce(block):
            sums=np.add.reduceat(block,starts,axis=1,dtype=np.int32)
            return np.add.reduceat(sums,ticks,axis=0)
        count=np.maximum(1,reduce(good))
        rgb=np.zeros_like(count)
        for shift in (16,8,0):
            total=reduce(((labels[rows]>>shift)&255)*good)
            rgb|=np.rint(total/count).astype(np.int32)<<shift
        out[rows][good]=rgb[(np.arange(len(good))//factor)[:,None],cols][good]
    return out


def _bottom_sheet(labels,source,used,visible,mask,flags,alpha,hdr,extension,factor):
    # 与侧面共用原调色板，另建底面的空间索引。绝不改动原索引或贴图尺寸。
    allowed=visible&used&~mask&~hdr&(alpha==1)
    out=_bucket_colors(labels,allowed,factor)
    repeat=extension=='REPEAT'
    # 邻块新色不能吞掉受保护的窄线。
    for j,i in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(1,-1),(-1,1),(-1,-1)):
        for a,b in pattern._pairs(labels.shape,j,i,repeat):
            swallow=allowed[a]&mask[b]&(out[a]==labels[b])&(labels[a]!=labels[b])
            np.copyto(out[a],labels[a],where=swallow)
    changed=out!=labels
    active=used&visible
    error=np.zeros_like(flags)
    for y in range(0,len(out),128):
        s=slice(y,y+128)
        for shift in (0,8,16):
            diff=np.abs(((out[s]>>shift)&255)-((source[s]>>shift)&255))
            np.maximum(error[s],diff.astype(np.uint8),out=error[s],where=active[s])
    issues=pattern.compare(source,out,mask,repeat=repeat)
    issues[~active]=0
    # 先前被统一色板近似的像素可能在分桶后恰好恢复原色。它影响档位差异，但不再是损失。
    restored=changed&(out==source)
    issues|=flags&(pattern.ALPHA|pattern.HDR)
    issues[~used]=0
    stats=dict(factor=factor,used_pixels=int(used.sum()),visible_pixels=int(active.sum()),
               protected_pixels=int((active&~allowed).sum()),changed_pixels=int(changed.sum()),
               palette_size_before=len(np.unique(labels[active])),palette_size_after=len(np.unique(out[active])),
               restored_pixels=int(restored.sum()),restored_area=0.,
               changed_area=0.,output_area=0.,cutout_area=0.)
    return out,error,issues,stats,restored


def split_texture(vertices, faces, uv, pixels, quality='balanced', *, max_triangles=100000,extension='REPEAT',alpha_cutoff=0.,bottom_faces=(),bottom_factor=1):
    """输入三角面，或共面且贴图仿射的凸多边形。输出面序号对应输入 faces，单位沿用输入。"""
    if type(bottom_factor) is not int or bottom_factor not in (1,2,4,8,16):
        raise ValueError('底面分色倍率只支持 1、2、4、8、16')
    quality = _ALIAS.get(quality, quality)
    if quality not in _QUALITY or type(max_triangles) is not int or not 1 <= max_triangles <= 1000000:
        raise ValueError('选择高精度、均衡或轻量，并给出合理的三角片上限')
    v = np.asarray(vertices, float)
    if v.ndim != 2 or v.shape[1] != 3 or not np.isfinite(v).all() or np.any(np.abs(v) > 1e8):
        raise ValueError('顶点坐标不正确')
    if len(faces) != len(uv) or not len(faces):
        raise ValueError('需要逐面逐角对应的 UV')
    if extension not in ('REPEAT','MIRROR','CLIP','EXTEND'):raise ValueError('贴图延展模式不支持，请先烘焙')
    if type(alpha_cutoff) not in (float,int) or not 0<=alpha_cutoff<=1:
        raise ValueError('透明阈值 alpha_cutoff 需在 0 和 1 之间')
    rgb, alpha, hdr = _image(pixels)
    used=_used_uv(uv,alpha.shape,extension)
    cut=used&((alpha<=0)|(alpha<alpha_cutoff))
    partial=used&(alpha>0)&(alpha<1.)
    visible=used&~cut
    labels,error,palette_size=_surface_palette(rgb,visible,_QUALITY[quality])
    source=_pack(rgb)
    removed_colors=source[partial&cut]
    source[~visible]=-1
    original=dict(width=rgb.shape[1],height=rgb.shape[0],pixels=int(alpha.size),
                  alpha_pixels=int((alpha<1.).sum()),clear_pixels=int((alpha<=0).sum()),
                  partial_alpha_pixels=int(((alpha>0)&(alpha<1.)).sum()),hdr_pixels=int(hdr.sum()),
                  colors=len(np.unique(_pack(rgb))))
    del rgb
    if error.any():
        protected,mask=pattern.protect(source,labels,error,repeat=extension=='REPEAT')
        if protected:palette_size=len(np.unique(labels[visible]))
        flags=pattern.compare(source,labels,mask,repeat=extension=='REPEAT')
    else:
        protected,mask=0,pattern.thin_strokes(source,repeat=extension=='REPEAT')
        flags=np.zeros_like(error)
    mask&=visible
    flags[~visible]=0
    flags[partial]|=pattern.ALPHA
    flags[hdr&visible]|=pattern.HDR
    # 非零但低于明确阈值的像素也必须能回看原来的颜色。
    if np.any(partial&cut):
        source[partial&cut]=removed_colors
    has_loss=bool(flags.any())
    # 不允许未用区域的边缘沿每行切出虚假的阶梯。填充只影响色块索引，
    # 真实切片仍先与每个三角面的原 UV 足迹相交，不会填住实际使用的透明像素。
    if not used.all() and visible.any():
        values,count=np.unique(labels[visible],return_counts=True)
        labels[~used]=values[count.argmax()]
    index = _Index(labels)
    extra={}
    selected=set(bottom_faces) if bottom_factor>1 else set()
    if selected:
        if not selected.issubset(range(len(faces))):raise ValueError('底面序号超出范围')
        chosen=_used_uv([uv[i] for i in sorted(selected)],alpha.shape,extension)
        coarse,rough_error,rough_flags,stats,restored=_bottom_sheet(
            labels,source,chosen,visible,mask,flags,alpha,hdr,extension,bottom_factor)
        stats['faces']=sorted(selected)
        extra['bottom']=stats
        rough_index=_Index(coarse) if stats['changed_pixels'] else index
        # 恢复原色的交集也要计算面积，单独计入档位变化。真实损失掩码保持原样。
        probe_flags=rough_flags
        if stats['restored_pixels']:
            probe_flags=rough_flags.copy()
            probe_flags[restored]=pattern.TONE
        del restored
        has_loss=has_loss or bool(probe_flags.any())
    scale = np.array([index.w, index.h])
    triangles, changed, locations, openings = [], [], [], []
    colors = set()
    area_in = area_out = area_cut = 0.
    for i, (face, tex) in enumerate(zip(faces, uv)):
        ids = np.asarray(face)
        t = np.asarray(tex, float)
        if (ids.ndim != 1 or not 3 <= len(ids) <= 256 or ids.dtype.kind not in 'iu'
                or ids.min() < 0 or ids.max() >= len(v) or len(set(ids.tolist())) != len(ids)):
            raise ValueError(f'第 {i + 1} 面的顶点序号错误')
        if t.shape != (len(ids), 2) or not np.isfinite(t).all() or np.any(np.abs(t) > 1e5):
            raise ValueError(f'第 {i + 1} 面的 UV 缺失或越界')
        if extension in ('CLIP','EXTEND') and (t.min()<0 or t.max()>1):
            raise ValueError('非平铺贴图超出 UV 范围，请先烘焙')
        if extension in ('CLIP','EXTEND'):t=np.minimum(t,np.nextafter(1.,0.))
        p = np.column_stack([v[ids], t * scale])
        n = _normal(p)
        normal = n.sum(0)
        area = float(np.linalg.norm(normal))
        if area <= 1e-16 or np.any(n @ normal <= 0):
            raise ValueError(f'第 {i + 1} 面退化或翻转，请先三角化')
        if len(ids) > 3:
            edges = np.roll(p[:, :3], -1, axis=0) - p[:, :3]
            affine = np.column_stack([v[ids] - v[ids[0]], np.ones(len(ids))])
            pred = affine @ np.linalg.lstsq(affine, t, rcond=None)[0]
            if (np.any(np.cross(edges, np.roll(edges, -1, axis=0)) @ normal <= 0)
                    or np.linalg.norm(np.cross(n, normal), axis=1).max() > area * area * 1e-7
                    or not np.allclose(pred, t, atol=1e-7, rtol=0)):
                raise ValueError(f'第 {i + 1} 面请按 Blender 的实际三角面及对应 UV 拆分')
        total = 0.
        removed=0.
        bottom=i in selected
        sheet=rough_index if bottom else index
        local_error,local_flags=(rough_error,probe_flags) if bottom else (error,flags)
        first_loss=len(locations)
        for a, b, c, d, color, sx, sy, fx, fy in sheet.candidates(p[:, 3:].min(0), p[:, 3:].max(0),extension=='MIRROR'):
            poly = _clip(p, a, b, c, d)
            if not poly:
                continue
            poly = np.asarray(poly)
            crosses = _normal(poly)
            measure=float(np.linalg.norm(crosses.sum(0)))
            if measure<=area*1.e-15:continue
            if has_loss:
                for loss in _loss_points(poly,local_error,local_flags,(sx,sy),fx,fy,source,color,
                                         alpha,scale,area,labels if bottom else None):
                    if bottom and color>=0:
                        x,y=loss['pixel']
                        prior=int(labels[y,x])
                        loss.update(bottom_factor=bottom_factor,before_sampling=f'#{prior:06X}',bottom_changed=prior!=color)
                        if not rough_flags[y,x]:
                            stats['restored_area']+=loss['surface_area']
                            extra.setdefault('restored_locations',[]).append(dict(loss,face=i,issues=[],restored=True))
                            continue
                    locations.append(dict(face=i,**loss))
            if color<0:
                if np.any(crosses@normal < -area*area*1e-15):
                    raise ValueError(f'第 {i+1} 面的镂空边界翻转，停止转换')
                total+=measure
                removed+=measure
                openings.append(dict(face=i,boundary=poly[:,:3].tolist(),uv_boundary=(poly[:,3:]/scale).tolist(),
                                     point=poly[:,:3].mean(0).tolist(),surface_area=measure/2))
                continue
            name = f'#{color:06X}'
            for j, cross in enumerate(crosses, 1):
                norm = float(np.linalg.norm(cross))
                if norm <= area * 1e-15:
                    continue
                if cross @ normal <= 0:
                    raise ValueError(f'第 {i + 1} 面色界切分后翻面，停止转换')
                if len(triangles) >= max_triangles:
                    raise ValueError(f'第 {i + 1} 面已超出 {max_triangles} 个三角片，请拆分部位或降低色阶')
                total += norm
                points = poly[[0, j, j + 1]]
                triangles.append(dict(points=points[:, :3].tolist(), face=i, color=name, region=[a, b, c, d],
                                      uv=(points[:, 3:] / scale).tolist()))
                colors.add(name)
        if not math.isclose(total, area, rel_tol=1e-7):
            raise ValueError(f'第 {i + 1} 面切分前后面积不符，停止转换')
        if bottom:
            stats['output_area']+=(total-removed)/2
            stats['cutout_area']+=removed/2
        area_in += area / 2
        area_cut += removed / 2
        area_out += (total-removed)/2
        if len(locations)>first_loss:changed.append(i)
    rectangles=len(index.rects)
    if selected:
        # 同一 UV 可能同时被侧面和底面引用。按原图像素去重，实际位置和面积按各面累计。
        stats['changed_area']=stats['restored_area']+sum(loc['surface_area'] for loc in locations if loc.get('bottom_changed'))
        other=_used_uv([t for j,t in enumerate(uv) if j not in selected],alpha.shape,extension)
        if not other.all():
            flags[~other]=0
            error[~other]=0
        flags|=rough_flags
        np.maximum(error,rough_error,out=error)
        if rough_index is not index:
            rectangles=len(rough_index.rects)+(len(index.rects) if other.any() else 0)
            palette_size=len(colors)
    notes = [f'按贴图像素边界分色，延展模式 {extension}。柔化、反光和灯光不随色片写入。',
             '按实际覆盖的像素统计，重复使用只计一次。面积和位置分面记录。像素从左下角起算。']
    if selected and stats['changed_pixels']:
        notes.append(f"仅朝下的底面按 {bottom_factor} 倍分色，{stats['changed_pixels']} 个贴图像素改变，影响面积 {stats['changed_area']:.8g}。")
    if protected:notes.append(f'为保护细线和色界，{protected} 个像素恢复了原色。')
    if error.any():notes.append('已合并相近颜色。可对标出的部件提高精度并局部重转。')
    if cut.any():notes.append(f'有 {int(cut.sum())} 个像素按轮廓留空，未输出遮孔的底片。')
    if partial.any():
        notes.append(f'半透明无法写入。当前阈值 {alpha_cutoff:g}，低于阈值留空，其余按不透明近似。需要确认后才可导出。')
    if (hdr&visible).any():notes.append('超出范围的颜色已截断。')
    return dict(triangles=triangles, loss=dict(
        quality=quality, palette_size=palette_size, colors=sorted(colors), triangles=len(triangles),
        protected_pixels=protected,rectangles=rectangles,extension=extension,**extra,**pattern.metrics(error,flags,mask,visible),
        original=original,used_pixels=int(used.sum()),converted_pixels=int(visible.sum()),
        changed_pixels=int(np.count_nonzero(error)), max_rgb_error=int(error.max()),loss_pixels=int(np.count_nonzero(flags)),
        alpha_pixels=int((used&(alpha<1.)).sum()),hdr_pixels=int((hdr&visible).sum()),changed_faces=changed,
        alpha_cutoff=alpha_cutoff,partial_alpha_pixels=int(partial.sum()),cutout_pixels=int(cut.sum()),
        source_area=area_in,output_area=area_out,cutout_area=area_cut,openings=openings,
        lost_surface_area=sum(row['surface_area'] for row in locations),locations=locations,notes=notes))


def _as_rectangle(rows):
    """消去反向重合的内部边。外边界须只剩一个闭环，且面积、法向、平面都保持。"""
    if len(rows) < 2:
        return
    corners, edges = {}, set()
    all_points = np.asarray([r['points'] for r in rows])
    ns = np.cross(all_points[:, 1] - all_points[:, 0], all_points[:, 2] - all_points[:, 0])
    n = ns.sum(0)
    area = float(np.linalg.norm(n))
    if not area or np.any(ns @ n <= 0):
        return
    n /= area
    if np.max(np.abs((all_points - all_points[0, 0]) @ n)) > 1.e-8:
        return
    for r in rows:
        keys = []
        for point, uv in zip(r['points'], r['uv']):
            key = tuple(round(x, 9) for x in point)
            keys.append(key)
            corners[key] = point, uv
        for a, b in zip(keys, keys[1:] + keys[:1]):
            if a == b or (a, b) in edges:
                return
            if (b, a) in edges:
                edges.remove((b, a))
            else:
                edges.add((a, b))
    if len(edges) < 4:
        return
    outgoing = dict(edges)
    if len(outgoing) != len(edges):
        return
    start = min(outgoing)
    cycle = [start]
    while cycle[-1] in outgoing:
        cycle.append(outgoing.pop(cycle[-1]))
    if cycle[-1] != start or outgoing:
        return
    cycle.pop()
    points = np.asarray([corners[key][0] for key in cycle])
    sides = np.roll(points, -1, axis=0) - points
    lengths = np.linalg.norm(sides, axis=1)
    if min(lengths) < 1.e-9:
        return
    sides /= lengths[:, None]
    dot = np.einsum('ij,ij->i', sides, np.roll(sides, 1, axis=0))
    turns = np.flatnonzero(dot < 1. - 1.e-12)
    if len(turns) != 4 or np.max(np.abs(dot[turns])) > 1.e-7:
        return
    a, b, c, d = points[turns]
    if np.linalg.norm(b + d - a - c) > 1.e-8:
        return
    if min(np.linalg.norm(b-a), np.linalg.norm(d-a)) <= 1.e-6:
        return
    if not math.isclose(float(np.cross(b - a, d - a) @ n) * 2, area, rel_tol=1.e-8):
        return
    return dict(rows[0], points=points[turns].tolist(), uv=[corners[cycle[i]][1] for i in turns],
                triangle_sources=sorted({r['face'] for r in rows}))


def merge_rectangles(triangles, owners):
    """只在同一原稿面、同一色块内合并。非矩形、带洞或边界不明时原样保留。"""
    groups = {}
    for row in triangles:
        key = owners[row['face']], row['color'], tuple(row.get('region', ()))
        groups.setdefault(key, []).append(row)
    result = []
    for rows in groups.values():
        merged = _as_rectangle(rows)
        if merged:
            result.append(merged)
        else:
            result.extend(rows)
    return result
