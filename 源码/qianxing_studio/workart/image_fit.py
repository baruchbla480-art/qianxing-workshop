"""把原图拟合为可编辑的实物。GPL-3.0。
移植自疯狂世界 058267536b99 scripts/fit_painting_ellipses.{py,cpp}：
结构张量、逐像素评分、遮挡优化、回放和可见色重算。许可及原件见 library/疯狂世界。
图元拟合的前景分割、椭圆、矩形和等腰三角形参考 fill_shaper.py、shaper_core.py，
许可见 图元拟合许可.txt。默认用 NumPy 计算。可选的软边拟合另用本地 Node。
"""
import math
import hashlib
import struct
import numpy as np
from ..config import checked_path

IMAGE_EXT={'.png','.jpg','.jpeg','.webp'}


def _orient(raw,rgba):
    # JPEG 的 APP1、PNG 的 eXIf 和 WebP 的 EXIF。忽略未知或残缺的 EXIF，图像仍可读取。
    def tag(tiff):
        if tiff.startswith(b'Exif\0\0'):tiff=tiff[6:]
        if tiff[:4] not in (b'II*\0',b'MM\0*'):return 1
        endian='<' if tiff[:2]==b'II' else '>'
        addr=struct.unpack_from(endian+'I',tiff,4)[0]
        count=struct.unpack_from(endian+'H',tiff,addr)[0]
        for index in range(count):
            key,typ,n,value=struct.unpack_from(endian+'HHIH',tiff,addr+2+12*index)
            if (key,typ,n)==(274,3,1):return value
        return 1
    def find():
        if raw[:2]==b'\xff\xd8':
            pos=2
            while pos+4<=len(raw) and raw[pos]==255 and raw[pos+1]!=218:
                step=int.from_bytes(raw[pos+2:pos+4],'big')
                if step<2:break
                if raw[pos+1]==225 and raw[pos+4:pos+10]==b'Exif\0\0':return tag(raw[pos+4:pos+2+step])
                pos+=step+2
        elif raw[:4]==b'\x89PNG':
            pos=8
            while pos+12<=len(raw):
                size=int.from_bytes(raw[pos:pos+4],'big')
                if raw[pos+4:pos+8]==b'eXIf':return tag(raw[pos+8:pos+8+size])
                pos+=size+12
        elif raw[8:12]==b'WEBP':
            pos=12
            while pos+8<=len(raw):
                size=int.from_bytes(raw[pos+4:pos+8],'little')
                if raw[pos:pos+4]==b'EXIF':return tag(raw[pos+8:pos+8+size])
                pos+=size+8+(size%2)
        return 1
    try:code=find()
    except struct.error:code=1
    if code in (5,6,7,8):rgba=rgba.swapaxes(0,1)
    if code in (2,3,6,7):rgba=rgba[:,::-1]
    if code in (3,4,7,8):rgba=rgba[::-1]
    return rgba,code


def _otsu(pixels):
    counts=np.bincount(pixels.ravel(),minlength=256).astype(float)
    total=counts.sum()
    low=counts.cumsum()
    high=total-low
    values=(counts*np.arange(256)).cumsum()
    return int(np.argmax((values[-1]*low-values*total)**2/np.maximum(low*high,1.)))


def foreground(rgb):
    """沿用 fill_shaper.extract_mask 的边缘中位色、距离大津分割与灰度回退。"""
    n=max(2,min(rgb.shape[:2])//50)
    edges=np.concatenate([q.reshape(-1,3) for q in (rgb[:n],rgb[-n:],rgb[n:-n,:n],rgb[n:-n,-n:])])
    distance=np.linalg.norm(rgb-np.median(edges,axis=0),axis=2)
    dist=(255*distance/max(float(distance.max()),1.)).astype(np.uint8)
    keep=dist>_otsu(dist)
    if .01<keep.mean()<.95:return keep
    gray=np.rint(rgb@[.299,.587,.114]).astype(np.uint8)
    keep=gray<=_otsu(gray)
    return keep if .01<keep.mean()<.95 else gray<=240


def _resize(rgb,mask,h,w):
    """按前景支持度归一化。缩图时背景不会被插值到遮罩内，遮罩本身按最近像素取。"""
    H,W=mask.shape
    def along(src,n):
        if src.shape[0]==n:return src
        scale=src.shape[0]/n
        out=np.empty((n,*src.shape[1:]),np.float32)
        for i in range(n):
            mid=(i+.5)*scale
            start=max(0,math.floor(mid-scale))
            end=min(len(src),math.ceil(mid+scale))
            weight=np.maximum(0.,1.-np.abs(np.arange(start,end)+.5-mid)/scale)
            out[i]=np.einsum('i,ijk->jk',weight/weight.sum(),src[start:end])
        return out
    sample=mask[((np.arange(h)+.5)*H/h).astype(int)[:,None],((np.arange(w)+.5)*W/w).astype(int)[None,:]]
    data=np.empty((H,W,4),np.float32)
    data[:,:,3]=mask
    data[:,:,:3]=rgb*mask[...,None]
    scaled=along(along(data,h).swapaxes(0,1),w).swapaxes(0,1)
    colors=scaled[:,:,:3]/np.maximum(scaled[:,:,3:],1.e-12)
    return np.rint(colors).clip(0,255).astype(np.uint8),sample


def read_source(path,raw,options):
    from ..workshop import image_data
    project_meta=None
    reuse=options.get('splat',{}).get('reuse','')
    if reuse.lower().endswith('.cbor'):
        from .splat.project import source
        if checked_path(reuse,{'.cbor'}).with_name('reference.png')!=path or any(k in options for k in ('crop','long_edge','detail_scale')):
            raise ValueError('恢复原工程时请选择同目录的 reference.png，不使用裁切或重采样')
        data,project_meta=source(reuse)
        rgba,code=data.astype(np.float32)/255.,1
    else:rgba,code=_orient(raw,image_data(path)[::-1])
    H,W=rgba.shape[:2]
    crop=options.get('crop',[0,0,W,H])
    left,top,right,bottom=crop
    if not (0<=left<right<=W and 0<=top<bottom<=H):
        raise ValueError('拟合裁切区域超出原图')
    pixels=rgba[top:bottom,left:right]
    h,w=pixels.shape[:2]
    rgb=np.rint(255*pixels[:,:,:3].clip(0,1)).astype(np.uint8)
    alpha=np.rint(255*pixels[:,:,3].clip(0,1)).astype(np.uint8)
    keep=np.ones((h,w),bool)
    stats=dict(original_size=[W,H],crop=crop,exif_orientation=code)
    if project_meta:stats['source_project']=project_meta
    if 'mask' in options:
        p=checked_path(options['mask'],IMAGE_EXT)
        blob=p.read_bytes()
        image,orientation_code=_orient(blob,image_data(p)[::-1])
        if image.shape[:2]!=(H,W):raise ValueError('前景遮罩尺寸必须与旋转后的整张原图一致')
        image=image[top:bottom,left:right]
        keep&=(image[:,:,3]>0)&(np.rint(255*(image[:,:,:3]@[.299,.587,.114]))>=128)
        stats.update(mask=str(p),mask_sha256=hashlib.sha256(blob).hexdigest(),mask_orientation=orientation_code)
    if options.get('auto_mask') and not np.any(alpha<255):
        keep&=foreground(rgb)
    if 'background' in options or 'background_tolerance' in options:
        from .strokes import cutout
        keep,notes=cutout(rgb,keep,options)
        stats.update(notes)
    partial=int(np.count_nonzero(keep&(alpha>0)&(alpha<255)))
    if partial and 'alpha_threshold' not in options:
        raise ValueError('原图有半透明像素。请明确指定 alpha_threshold（1 至 255），确定哪些位置拟合实片')
    if 'splat' in options or 'native_fit' in options:
        # 在实片阈值之前保留前景的原始透明度，上游会按预乘色计算。
        soft_alpha=np.where(keep,alpha,0).astype(np.uint8)
    keep&=alpha>=options.get('alpha_threshold',1)
    if not keep.any():raise ValueError('选定的前景没有可见像素')
    limit=min(options.get('long_edge',max(h,w)),max(1,round(max(h,w)*options.get('detail_scale',1.))))
    ratio=limit/max(h,w)
    dh,dw=max(1,round(h*ratio)),max(1,round(w*ratio))
    if dw*dh>4194304:raise ValueError('拟合画幅超过四百万像素，请设置 long_edge 或分区拟合')
    stats.update(partial_alpha=partial,sampled=(dw,dh)!=(w,h),source_mask_pixels=int(keep.sum()))
    if 'splat' in options or 'native_fit' in options:
        soft_rgb=rgb
        if stats['sampled']:
            # 对软边输入另做预乘色缩图，不能套实片的二值遮罩。
            soft_rgb,_=_resize(rgb,soft_alpha/np.float32(255),dh,dw)
            soft_alpha=_resize(soft_alpha[...,None],np.ones_like(keep),dh,dw)[0][...,0]
        stats['_soft_rgba']=np.dstack((soft_rgb,soft_alpha))
    if stats['sampled']:rgb,keep=_resize(rgb,keep,dh,dw)
    if not keep.any():raise ValueError('缩图后已没有前景，请提高 long_edge 或 detail_scale')
    return rgb,keep,stats


def component_stats(mask):
    padded = np.pad(mask, 1, mode="constant")
    stride = padded.shape[1]
    remaining = bytearray(padded.tobytes())
    offsets = (-stride-1, -stride, -stride+1, -1, 1, stride-1, stride, stride+1)
    components = largest = 0
    start = remaining.find(b"\x01")
    while start >= 0:
        components += 1
        size = 0
        remaining[start] = 0
        stack = [start]
        while stack:
            pixel = stack.pop()
            size += 1
            for offset in offsets:
                neighbor = pixel + offset
                if remaining[neighbor]:
                    remaining[neighbor] = 0
                    stack.append(neighbor)
        largest = max(largest, size)
        start = remaining.find(b"\x01", start + 1)
    return {"components": components, "largest_fraction": largest / int(mask.sum()) if largest else 0.0}


def orientation(target):
    # Principal eigenvector of the local structure tensor is the edge normal.
    gray = target @ np.array([.299, .587, .114], dtype=np.float32)
    pad = np.pad(gray, 1, mode="edge")
    gx = pad[1:-1, 2:] - pad[1:-1, :-2]
    gy = pad[2:, 1:-1] - pad[:-2, 1:-1]
    radius = max(1, round(max(gray.shape) / 128))
    size = 2 * radius + 1
    def local_sum(values):
        padded = np.pad(values, radius, mode="edge")
        integral = np.pad(padded.cumsum(0, dtype=np.float64).cumsum(1), ((1, 0), (1, 0)))
        return integral[size:, size:] - integral[:-size, size:] - integral[size:, :-size] + integral[:-size, :-size]
    return .5 * np.degrees(np.arctan2(local_sum(2 * gx * gy), local_sum(gx * gx - gy * gy))) + 90


def footprint(geometry, width, height):
    x, y, a, b, angle = geometry
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    dx, dy = math.hypot(a*c, b*s), math.hypot(a*s, b*c)
    left, right = max(0, math.floor(x-dx)), min(width, math.ceil(x+dx))
    top, bottom = max(0, math.floor(y-dy)), min(height, math.ceil(y+dy))
    yy, xx = np.ogrid[top:bottom, left:right]
    xx, yy = xx+.5-x, yy+.5-y
    inside = ((xx*c+yy*s)/a)**2 + ((yy*c-xx*s)/b)**2 <= 1
    return np.s_[top:bottom, left:right], inside


def _bounds(g):
    kind,x,y,a,b,angle=g
    c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
    if kind=='triangle':
        xs,ys=zip(*((t*c-u*s,t*s+u*c) for t,u in [(0,-4*b/3),(-a,2*b/3),(a,2*b/3)]))
        return min(xs),min(ys),max(xs),max(ys)
    combine=math.hypot if kind=='circle' else lambda u,v:abs(u)+abs(v)
    dx,dy=combine(a*c,b*s),combine(a*s,b*c)
    return -dx,-dy,dx,dy


def _bound(g,width,height,folded):
    kind,x,y,a,b,angle=g
    # 折画的两面要逆投影。椭圆可用 SVD，长方形、三角形需保持互相垂直的两轴。
    if folded and kind!='circle':angle=round(angle/90)*90
    angle=round(angle)%(360 if kind=='triangle' else 180)
    a,b=max(.4,round(a,2)),max(.35 if kind=='triangle' else .4,round(b,2))
    left,top,right,bottom=_bounds((kind,x,y,a,b,angle))
    x0,y0=math.ceil(-100*left-1.e-9)/100,math.ceil(-100*top-1.e-9)/100
    x1,y1=width-math.ceil(100*right-1.e-9)/100,height-math.ceil(100*bottom-1.e-9)/100
    if x0>x1 or y0>y1:return None
    return kind,max(x0,min(round(x,2),x1)),max(y0,min(round(y,2),y1)),a,b,angle


def _scan(g,width,height):
    kind,x,y,a,b,angle=g
    if kind=='circle':return footprint(g[1:],width,height)
    left,top,right,bottom=_bounds(g)
    x0,y0=max(0,math.floor(x+left)),max(0,math.floor(y+top))
    x1,y1=min(width,math.ceil(x+right)),min(height,math.ceil(y+bottom))
    yy,xx=np.ogrid[y0:y1,x0:x1]
    xx,yy=xx+.5-x,yy+.5-y
    c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
    u,v=xx*c+yy*s,yy*c-xx*s
    if kind=='rect':
        inside=(abs(u)<=a+1.e-10)&(abs(v)<=b+1.e-10)
    else:
        inside=(v<=2*b/3+1.e-10)&(abs(u)<=a*(v/(2*b)+2/3)+1.e-10)
    return np.s_[y0:y1,x0:x1],inside


def _small(kind,x,y):
    return kind,x+.5,y+.5,.45,.36 if kind=='triangle' else .45,0


def _paint_owner(rows,w,h):
    image=np.full((h,w),-1,np.int32)
    for i,g in enumerate(rows):
        patch,inside=_scan(g,w,h)
        image[patch][inside]=i
    return image


def _colors(image,target,n):
    selected=image>=0
    index=image[selected]
    counts=np.bincount(index,minlength=n)
    colors=np.zeros((n,3),np.uint8)
    for k in range(3):
        sums=np.bincount(index,weights=target[:,:,k][selected],minlength=n)
        colors[:,k]=np.rint(sums/np.maximum(counts,1)).astype(np.uint8)
    return colors,counts


def _mutate(g,rng):
    # 保留 fill_shaper 的单轴爬坡和不同尺度变异。向边缘移动时可以贴边，但不能被画框裁掉。
    kind,x,y,a,b,angle=g
    s=max(a,b)*rng.choice((.35,.7,1.))
    r=rng.random()
    z=rng.standard_normal()
    if r<.25:x+=s*z
    elif r<.5:y+=s*z
    elif r<.7:a+=.5*s*z
    elif r<.9:b+=.5*s*z
    else:angle+=z*14
    return kind,x,y,a,b,angle


def _edge_trials(g,w,h):
    # 改变一个轴时让椭圆恰好与画框相切。也试两个正交方向以适应横竖边。
    kind,x,y,a,b,ang=g
    if kind!='circle':return
    for angle in dict.fromkeys((ang,round(ang/90)*90)):
        c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
        for i,(C,S) in enumerate(((c,s),(s,c))):
            lengths=(a,b) if i==0 else (b,a)
            for center,size,R,Q in ((x,w,C,S),(y,h,S,C)):
                if abs(R)<1.e-6:continue
                for radius in (min(center,size-center),size/2):
                    rem=radius**2-(lengths[1]*Q)**2
                    if rem<=0:continue
                    u=math.floor(100*math.sqrt(rem)/abs(R)+1.e-8)/100
                    if u>2*lengths[0]:continue
                    yield kind,x,y,a if i else u,u if i else b,angle


def _tile_options(target,mask,budget,kinds):
    if 'rect' not in kinds and 'triangle' not in kinds:return
    for boxes in _partition(mask,budget):
        if 'rect' in kinds:
            def variation(a,b,m):
                # 只在前景内部求颜色梯度，透明区 RGB 不参与分块比例。
                return math.sqrt(float(np.mean(np.square(a[m]-b[m],dtype=np.float32)))) if m.any() else 0.
            dx=variation(target[:,1:],target[:,:-1],mask[:,1:]&mask[:,:-1])
            dy=variation(target[1:],target[:-1],mask[1:]&mask[:-1])
            for stretch in dict.fromkeys((1.,(dy+1)/(dx+1),.5,2.)):
                yield list(_grid(boxes,budget,stretch))
        else:
            if budget//4>len(boxes):
                boxes=[(x-a,y-b,x+a,y+b) for _,x,y,a,b,_ in _grid(boxes,budget//4,1.)]
            yield list(_triangle_tiles(boxes,budget))


def _partition(mask,budget):
    """两种扫描方向的前景分块。禁止在洞上平铺，碎块过多交给原逐像素搜索。"""
    from .texture import _rects
    for rev in (False,True):
        boxes=[]
        for x,y,r,b,value in _rects(mask.T if rev else mask):
            if not value:continue
            boxes.append((y,x,b,r) if rev else (x,y,r,b))
            if len(boxes)>budget:break
        if len(boxes)<=budget:yield boxes
        if len(boxes)==1:break


def _grid(boxes,budget,stretch):
    """把预算按面积分配。横纵两个方向的分割数由色差及像素间距决定。"""
    import heapq
    counts=[1]*len(boxes)
    sizes=[(r-x)*(b-y) for x,y,r,b in boxes]
    pool=[(-s,i) for i,s in enumerate(sizes) if s>1]
    heapq.heapify(pool)
    for _ in range(budget-len(boxes)):
        if not pool:break
        _,i=heapq.heappop(pool)
        counts[i]+=1
        if counts[i]<sizes[i]:heapq.heappush(pool,(-sizes[i]/counts[i],i))
    for (x,y,r,b),n in zip(boxes,counts):
        h,w=b-y,r-x
        nr=max(math.ceil(n/w),min(h,n,round(math.sqrt(n*h/w*stretch))))
        top=y
        for row in range(nr):
            nc=round(n*(row+1)/nr)-round(n*row/nr)
            bottom=y+round((b-y)*(row+1)/nr)
            left=x
            for column in range(nc):
                right=x+round(w*(column+1)/nc)
                yield 'rect',(left+right)/2,(top+bottom)/2,(right-left)/2,(bottom-top)/2,0
                left=right
            top=bottom


def _triangle_tiles(boxes,budget):
    """每个矩形的四个边各出一个三角形，保证底边贴边，按面积优先补足空缺。"""
    import heapq
    counts=[0]*len(boxes)
    sizes=[(r-x)*(b-y) for x,y,r,b in boxes]
    pool=[(-s,i) for i,s in enumerate(sizes)]
    heapq.heapify(pool)
    for _ in range(budget):
        if not pool:break
        _,i=heapq.heappop(pool)
        counts[i]+=1
        if counts[i]<4:heapq.heappush(pool,(-sizes[i]/(2**counts[i]),i))
    for (x,y,r,b),n in zip(boxes,counts):
        cx,cy=(x+r)/2,(y+b)/2
        w,h=r-x,b-y
        # 下、上、右、左。四片齐时共用中心，少于四片时尽可能互补。
        for i,(a,t,dx,dy,angle) in enumerate(((w,h,0,1,0),(w,h,0,-1,180),(h,w,1,0,270),(h,w,-1,0,90))):
            if i>=n:break
            height=t*(.5 if n==4 and t>=2 else 1.)
            distance=t/2-height/3
            yield 'triangle',cx+dx*distance,cy+dy*distance,a/2,height/2,angle



def _ellipse_raster(target,n):
    """候选排序在含四边的均匀采样点上完成。最终比较必须在全画幅上逐像素重放。"""
    h,w=target.shape[:2]
    capacity=max(512,min(2048,32768//n))
    if h*w<=capacity:
        yy,xx=np.mgrid[:h,:w]
        sample=target
    else:
        scale=math.sqrt(capacity/(h*w))
        nx=max(1,min(w,capacity,round(w*scale)))
        ny=max(1,min(h,capacity//nx))
        iy=np.linspace(0,h-1,ny).round().astype(int)
        ix=np.linspace(0,w-1,nx).round().astype(int)
        xx,yy=np.meshgrid(ix,iy)
        sample=target[yy,xx]
    xx=xx.ravel()+.5
    yy=yy.ravel()+.5
    def footprints(items):
        cx,cy,a,b,angle=np.asarray([t[1:] for t in items]).T
        cs=np.cos(np.deg2rad(angle))[:,None]
        sn=np.sin(np.deg2rad(angle))[:,None]
        dx=xx-cx[:,None]
        dy=yy-cy[:,None]
        return ((cs*dx+sn*dy)/a[:,None])**2+((cs*dy-sn*dx)/b[:,None])**2<=1
    return sample,footprints


def _ellipse_trials(base,target,rng,folded,passes):
    h,w=target.shape[:2]
    n=len(base)
    if n<2:return
    # 在画框内构造边缘候选及对角相切椭圆，按有效像素反向选择可见颜色。
    shapes=dict.fromkeys(base)
    def add(g):
        shape=_bound(g,w,h,folded)
        if shape:shapes[shape]=None
    for j in range(2):
        a,b=(h,w) if j else (w,h)
        for depth in (.52,1.,1.5,2.2,3.6,b*.24,b*.5):
            for length in (.25,.34,.42,.5):
                for x in (a*length,a*.5,a*(1-length)):
                    for y in (depth,b-depth):
                        add(('circle',y if j else x,x if j else y,a*length,depth,90*j))
    # 与角的相邻两侧相切。特征值给出真实半轴，不能在边界上裁图。
    for u in (.16,.24,.32,.40,.5):
        for v in (.16,.24,.32,.4,.5):
            a,b=w*u,h*v
            for r in (.32,.58,.74,.86,.95):
                t=math.hypot(a*a-b*b,2*r*a*b)
                m=math.sqrt((a*a+b*b+t)/2)
                d=math.sqrt((a*a+b*b-t)/2)
                ang=math.degrees(math.atan2(2*r*a*b,a*a-b*b))/2
                for s in (-1,1):
                    for q in (-1,1):
                        add(('circle',0 if s>0 else w,0 if q>0 else h,m,d,s*q*ang))
    for g in base:
        for _ in range(8):add(_mutate(g,rng))
    pool=list(shapes)
    sample,footprints=_ellipse_raster(target,n)
    masks=np.vstack([footprints(pool[i:i+64]) for i in range(0,len(pool),64)])
    rgb=sample.reshape((-1,3)).astype(float)
    intensity=(rgb**2).sum(1)
    blank=((255-rgb)**2).sum(1)

    # 第一轮从工坊原解出发，第二轮从空白开始。每次扫描交替从底层和表层开始。
    for variant in range(2):
        layers=base.copy()
        active=footprints(layers)
        if variant:active.fill(False)
        for step in range(2+passes):
            for i in (range(n) if step%2==0 else reversed(range(n))):
                top=~active[i+1:].any(0)
                under=np.where(active[:i],np.arange(1,i+1)[:,None],0).max(0,initial=0)
                colors,_=_colors(under.reshape(sample.shape[:2]),sample,i+1)
                uncovered=under==0
                cost=((rgb-colors[under])**2).sum(1)
                cost[uncovered]=blank[uncovered]
                variants=[_bound(_mutate(layers[i],rng),w,h,folded) for _ in range(24)]
                variants=[t for t in variants if t]
                local=footprints(variants+[layers[i]])
                avail=np.vstack((masks,local))
                avail[:,~top]=False
                stats=np.vstack([np.ones(len(rgb)),*rgb.T,intensity-cost,uncovered]).astype(np.float32)
                num,r,g,b,delta,hits=np.einsum('ij,kj->ki',avail,stats)
                gain=delta-(r*r+g*g+b*b)/np.maximum(1,num)
                if step:gain[hits<hits[-1]]=np.inf
                index=gain.argmin()
                layers[i]=(pool+variants+[layers[i]])[index]
                active[i]=masks[index] if index<len(pool) else local[index-len(pool)]
            yield layers.copy()


def _inscribed(x,y,dx,dy,r):
    """由外接框和归一化协方差求主轴，椭圆与框的四边相切。"""
    tr=dx*dx+dy*dy
    gap=math.hypot(dx*dx-dy*dy,2*r*dx*dy)
    angle=math.degrees(math.atan2(2*r*dx*dy,dx*dx-dy*dy))/2
    return ('circle',x,y,math.sqrt((tr+gap)/2),math.sqrt(max(0,(tr-gap)/2)),angle)


def _border_layout(w,h,n):
    # 四角靠两条相邻边，四条边各用一片，余下的图元放在中心区。
    # 角点中心落在椭圆内的条件由两个方向的投影夹角给出。
    if n>=8:
        # 起点略小于四分之一画幅，给侧边色带留空间。最终尺寸由像素误差优化。
        a,b=w*.22,h*.23
        rho=math.cos(math.acos(1-.5/a)+math.acos(1-.5/b))
        tilt=.98*rho+.02
        rows=[_inscribed(w/2,y,w/2,h*.24,0) for y in (.24*h,.76*h)]
        rows+=[_inscribed(x,h/2,w*.24,h/2,0) for x in (.24*w,.76*w)]
        rows.extend(_inscribed(a if i>0 else w-a,b if j>0 else h-b,a,b,i*j*tilt)
                    for i in (-1,1) for j in (-1,1))
        if n>8:
            nx=math.ceil(math.sqrt(n-8))
            ny=math.ceil((n-8)/nx)
            for i in range(n-8):
                x,y=divmod(i,ny)
                rows.append(_inscribed((x+1)*w/(nx+1),(y+1)*h/(ny+1),.44*w/nx,.44*h/ny,0))
    else:
        # 预算很少时先铺一片居中底色，横、竖边与角片交错。
        rows=[_inscribed(w/2,h/2,w/2,h/2,0),
              _inscribed(.875*w,h/2,w/8,h/2,0),
              _inscribed(w/2,h/8,w/2,h/8,0)]
        for i,j in ((1,1),(-1,-1),(1,-1),(-1,1)):
            rows.append(_inscribed((.5-.15*i)*w,(.5-.22*j)*h,.35*w,.28*h,.55*i*j))
    return rows[:n]


def _tangent_trials(g,w,h,rng,scale,trials):
    # 只优化同一片的外接框、相切边与倾斜量，任一方向均不得超出画框。
    _,x,y,a,b,angle=g
    c,s=math.cos(math.radians(angle)),math.sin(math.radians(angle))
    dx,dy=math.hypot(a*c,b*s),math.hypot(a*s,b*c)
    angle=math.asin(max(-1.,min(1.,(a*a-b*b)*c*s/(dx*dy))))
    for da,db,dr,u,v in rng.standard_normal((trials,5))*scale:
        A=min(w/2,dx*math.exp(da))
        B=min(h/2,dy*math.exp(db))
        if rng.random()<.4:A=dx
        if rng.random()<.4:B=dy
        if rng.random()<.1:A=w/2
        if rng.random()<.1:B=h/2
        X=(A if x<w/2 else w-A) if rng.random()<.75 else max(A,min(w-A,x+u*dx))
        Y=(B if y<h/2 else h-B) if rng.random()<.75 else max(B,min(h-B,y+v*dy))
        r=math.sin(min(1.54,max(-1.54,angle+dr)))
        candidate=_inscribed(X,Y,A,B,r)
        if candidate[4]>=.4:yield candidate


def _component_layout(rgb,mask,n):
    # 不改变输入遮罩。分割只为提名小色块，连同整张底色仍按实际可见像素复算。
    from .layers import islands
    h,w=mask.shape
    if not mask.all() or not 2<=n<=16 or min(w,h)<8 or mask.size>512**2:return
    border=np.concatenate((rgb[0],rgb[-1],rgb[:,0],rgb[:,-1]))
    if np.percentile(abs(border-np.median(border,axis=0)),90)>8:return
    focus=foreground(rgb)
    if not focus.any() or focus.mean()>.35:return
    shapes=[]
    for blob in islands(focus):
        if len(shapes)>=n-1:return
        yy,xx=np.nonzero(blob)
        if len(xx)==1:
            shapes.append(_small('circle',int(xx[0]),int(yy[0])))
            continue
        points=np.column_stack((xx,yy))+.5
        mid=points.mean(0)
        # 均匀椭圆内两个主方向的方差均为对应半轴平方的 1/4。
        data=points-mid
        values,axes=np.linalg.eigh(data.T@data/len(points))
        a,b=2*np.sqrt(np.maximum(values[::-1],.0625))
        angle=math.degrees(math.atan2(*axes[::-1,1]))
        best=None
        for scale in (1.,.92,1.08,.82):
            g=_bound(('circle',*mid,a*scale,b*scale,angle),w,h,False)
            if g is None:continue
            patch,inside=_scan(g,w,h)
            count=int((inside&blob[patch]).sum())
            overlap=count/(len(points)+int(inside.sum())-count)
            if not best or best[0]<overlap:best=overlap,g
        if not best or best[0]<.55:return
        shapes.append(best[1])
    # 把剩余件给底色。倾斜量从负到正均匀取角，分摊矩形画幅四角的缺口。
    count=n-len(shapes)
    back=[_inscribed(w/2,h/2,w/2,h/2,math.sin((i-(count-1)/2)*math.pi/(count+1.5))) for i in range(count)]
    return back+shapes


def _ellipse_polish(base,target,rng,folded,passes,limit=None,contacts=0,penalty=1.):
    # 同时比较改动图层和被遮挡图层重算颜色后的误差。逐层调节，保留原解。
    H,W=target.shape[:2]
    n=len(base)
    sample,footprints=_ellipse_raster(target,n)
    colors=sample.reshape((-1,3)).astype(float)
    pix=len(colors)
    def scores(owner):
        # 对每个可见色层，最小平方误差为 Σv² - (Σv)²/n。未绘点按白底计。
        # 总和 Σv² 与选谁无关，比较时省去。0 表示未绘，1 至 n 是层序号。
        L=owner.shape[0]
        flat=(owner+(n+1)*np.arange(L)[:,None]).ravel()
        sizes=np.bincount(flat,minlength=L*(n+1)).reshape(L,-1)
        div=np.maximum(sizes,1)
        result=sizes[:,0]*(3*255**2)
        for comp in colors.T:
            sums=np.bincount(flat,np.tile(comp,L),minlength=L*(n+1)).reshape(L,-1)
            result=result-510*sums[:,0]-(np.square(sums[:,1:])/div[:,1:]).sum(1)
        if contacts:
            # 优先提名能补齐角落的几何，末轮用全画幅原判据取舍。
            result+=(penalty-1)*np.where(owner,0,blank).sum(1)
        if limit is not None:
            missed=np.bincount(flat,np.tile(blank,L),minlength=L*(n+1)).reshape(L,-1)[:,0]
            error=square+result-missed
            result[(sizes[:,0]>sizes[0,0])|(error>(pix-sizes[:,0])*limit)]=np.inf
        return result
    blank=((255.-colors)**2).sum(1)
    square=(colors**2).sum()
    layers=base.copy()
    active=footprints(layers)
    steps=(min(28,contacts) if n>=8 else min(18,contacts)) if contacts else 8+passes*2
    for step in range(steps):
        scale=(.47 if step<2 else .23 if step<5 else .09)
        for i in rng.permutation(n):
            g=layers[i]
            _,x,y,a,b,angle=g
            def variants():
                yield from _edge_trials(g,W,H)
                for dx,dy,da,db,dang in rng.standard_normal((24,5))*scale:
                    u=a*math.exp(da)
                    v=b*math.exp(db)
                    yield 'circle',x+dx*a,y+dy*b,u,v,angle+dang*18
                for j in range(12):
                    yield _mutate(g,rng)
            if contacts:
                scale=max(.035,.26*(1-step/steps))
                pool=[g,*_tangent_trials(g,W,H,rng,scale,min(32,contacts))]
            else:
                pool=dict.fromkeys([g])
                for t in variants():
                    cand=_bound(t,W,H,folded)
                    if cand:pool[cand]=None
                pool=list(pool)
            active[i].fill(False)
            lower=np.where(active,np.arange(1,n+1)[:,None],0).max(0)
            masks=footprints(pool)
            owner=np.where((lower<i+1)&masks,i+1,lower)
            score=scores(owner)
            pick=score.argmin()
            layers[i]=pool[pick]
            active[i]=masks[pick]
        if not contacts or step==steps-1:yield layers.copy()


def _bands(target,mask,kinds,budget,folded):
    """沿主方向扫描相邻同色区间。细线不靠随机选点，缺口和异色点都不可被覆盖。"""
    import functools,operator
    from fractions import Fraction
    from .layers import code
    h,w=mask.shape
    labels=code(target)
    colors=np.unique(labels[mask])
    if len(colors)>8:return
    labels[~mask]=-1
    directions={(1,0),(0,1),(1,1),(1,-1)}
    for blob in [mask,*[(labels==col) for col in colors]]:
        y,x=np.nonzero(blob)
        if len(x)<3:continue
        axis=np.linalg.eigh(np.cov([x,y]))[1][:,-1]
        if abs(axis[0])<.01:continue
        slope=Fraction(float(axis[1]/axis[0])).limit_denominator(4)
        if abs(slope.numerator)<=4:directions.add((slope.denominator,slope.numerator))
    # 折画中的矩形和三角形须保持正交，不能让倾斜色带在逆投影时被拉斜。
    if folded and set(kinds)!={'circle'}:directions={(1,0),(0,1)}
    ys,xs=np.indices(mask.shape)
    ids=np.arange(w*h).reshape(mask.shape)
    # 投影到整格方向后按同色区间逐行求交。实际像素集合用位图去重。
    # 最长试探 24 行，达到候选上限时沿用已找到的色带，原解始终可用。
    good={}
    for dx,dy in sorted(directions):
        if len(good)>=8192:break
        u=dx*xs+dy*ys
        v=dx*ys-dy*xs
        dist=math.hypot(dx,dy)
        span=dx*dx+dy*dy
        theta=math.degrees(math.atan2(dy,dx))
        def candidate(L,R,T,B,col):
            cx=(L+R)/2;cy=(T+B)/2
            a=(R-L)/2/dist;b=(B-T)/2/dist
            x=(cx*dx-cy*dy)/span+.5;y=(cx*dy+cy*dx)/span+.5
            shape='rect' if 'rect' in kinds else kinds[0]
            def geometries():
                if shape=='triangle':
                    height=max(.35,b+.35)
                    for sign in (-1,1):
                        offset=sign*(height*2/3-b-.001)
                        for factor in ((1.,1.5) if b else (1.,)):
                            yield shape,x+dy*offset/dist,y-dx*offset/dist,(a+.17)*factor,height,theta+(180 if sign<0 else 0)
                elif shape=='circle':
                    for f in ((1.,1.16,1.35) if b else (1.,)):
                        yield shape,x,y,max(.4,(a+.25)*f),max(.4,(b+.25)*f),theta
                else:yield shape,x,y,max(.4,a+.12),max(.4,b+.12),theta
            for geom in geometries():
                l,t,r,d=_bounds(geom)
                if geom[1]+l<0 or geom[2]+t<0 or geom[1]+r>w or geom[2]+d>h:continue
                patch,inside=_scan(geom,w,h)
                if not inside.any() or (labels[patch][inside]!=col).any():continue
                bits=sum(1<<int(p)for p in ids[patch][inside])
                good[bits]=geom
        lines={}
        for level in np.unique(v[mask]):
            xx=u[v==level];values=labels[v==level]
            idx=xx.argsort()
            xx=xx[idx];values=values[idx]
            starts=np.r_[0,np.flatnonzero(np.diff(values))+1,len(xx)]
            lines[int(level)]=[(int(xx[a]),int(xx[b-1]),values[a])for a,b in zip(starts,starts[1:])if values[a]>=0]
        for start,blocks in lines.items():
            for L,R,col in blocks:
                if len(good)>=8192:break
                if R>L:candidate(L,R,start,start,col)
                if R-L<span:continue
                for end in range(start+1,start+1+min(24,R-L)):
                    matches=[(max(L,a),min(R,b))for a,b,c in lines.get(end,[])if c==col and a<=R and b>=L]
                    if not matches:break
                    L,R=max(matches,key=lambda q:q[1]-q[0])
                    if R-L<span:break
                    if end-start<=3 or end%2==0:candidate(L,R,start,end,col)
    # 先取新增覆盖最多的一条，再依次检查是否有更好的单条替换。
    selected=[]
    used=0
    for _ in range(budget):
        if not good:break
        bits=max(good,key=lambda bit:(bit&~used).bit_count())
        if not bits&~used:break
        used|=bits
        selected.append(bits)
    for i in range(len(selected)):
        missing=~functools.reduce(operator.or_,selected[:i]+selected[i+1:],0)
        other=max(good,key=lambda bit:(bit&missing).bit_count())
        if (other&missing).bit_count()>(selected[i]&missing).bit_count():selected[i]=other
    return [good[k]for k in selected]


def _color_tiles(target,mask,base):
    """按横向或纵向相同区间切块，再把剩余预算给降色差最多的分割。"""
    import heapq
    # 原来独立的一点装饰保留形状和中心，周围的连续色带才铺矩形。
    dots={}
    for g in base:
        _,x,y,a,b,_=g
        if max(a,b)<=.5 and x%1==.5 and y%1==.5:
            dots[int(x),int(y)]=g
    def split(box):
        x,y,r,b=box
        rgb=target[y:b,x:r]
        best=0.,None
        for axis in (0,1):
            if rgb.shape[axis]<2:continue
            means=rgb.mean(1-axis)
            count=np.arange(1,len(means))
            sums=means.cumsum(0)
            # 分割收益 = n1*n2/(n1+n2) * 两段平均色的距离平方。
            delta=sums[:-1]/count[:,None]-(sums[-1]-sums[:-1])/(len(means)-count[:,None])
            gains=(delta*delta).sum(1)*count*(len(means)-count)*rgb.shape[1-axis]/len(means)
            i=int(gains.argmax())
            if gains[i]<=best[0]:continue
            turn=i+1
            pair=((x,y,x+turn,b),(x+turn,y,r,b)) if axis else ((x,y,r,y+turn),(x,y+turn,r,b))
            best=float(gains[i]),pair
        return -best[0],box,best[1]
    for boxes in _partition(mask,len(base)):
        queue=[split(box) for box in boxes]
        heapq.heapify(queue)
        while len(queue)<len(base) and queue[0][0]<0:
            _,_,children=heapq.heappop(queue)
            for child in children:heapq.heappush(queue,split(child))
        rows=[]
        for _,(x,y,r,b),_ in queue:
            if r-x==b-y==1 and (x,y) in dots:rows.append(dots[x,y])
            else:rows.append(('rect',(x+r)/2,(y+b)/2,(r-x)/2,(b-y)/2,0))
        yield rows


def _triangle_polish(rows,target,mask,rng,passes):
    """少色线稿在同色区域内移动三角形顶点，优先补上原先没画到的像素。"""
    h,w=mask.shape
    yy,xx=np.mgrid[:h,:w]
    xx,yy=xx.ravel()+.5,yy.ravel()+.5
    rgb=target.reshape((-1,3))
    layers=rows.copy()
    for step in range(4*passes):
        for i in rng.permutation(len(rows)):
            geom=layers[i]
            if geom[0]!='triangle':continue
            other=_paint_owner(layers[:i]+layers[i+1:],w,h).ravel()>=0
            patch,inside=_scan(geom,w,h)
            c=target[patch][inside][0]
            legal=mask.ravel() & (rgb==c).all(axis=1)
            _,x,y,a,b,angle=geom
            # 平移、伸缩和旋转候选成批重放。以原解打头，同分留原图。
            jitter=rng.normal(size=(96,5))*(.27 if step%4<2 else .11)
            options=[geom]
            for dx,dy,du,dv,da in jitter:
                t=_bound(('triangle',x+dx*a,y+dy*b,a*math.exp(du),b*math.exp(dv),angle+da*43),w,h,False)
                if t:options.append(t)
            x,y,a,b,alpha=np.asarray([r[1:] for r in options]).T[:,:,None]
            sn,cs=np.sin(np.deg2rad(alpha)),np.cos(np.deg2rad(alpha))
            u=(xx-x)*cs+(yy-y)*sn
            v=(yy-y)*cs-(xx-x)*sn
            hit=(v<=2*b/3+1e-10)&(np.abs(u)<=a*(v/(2*b)+2/3)+1e-10)
            gain=(hit&~other).sum(axis=1)
            gain[(hit&~legal).any(axis=1)]=-1
            layers[i]=options[gain.argmax()]
        yield layers.copy()


def _triangle_accents(base,target,budget):
    """底图四边已覆盖时，用余量拆出角落色差。重算被遮部分，禁止超过原预算。"""
    h,w=target.shape[:2]
    rows=base.copy()
    owner=_paint_owner(rows,w,h)
    if (owner<0).any():return
    pool=[]
    for angle in (0,90,180,270):
        horizontal=angle%180==0
        for width in (.25,.36,.44,.5,.62):
            for depth in (.25,.4,.5,.65):
                for end in (0,1):
                    x=end*w if horizontal else (0 if angle==90 else w)
                    y=end*h if not horizontal else (0 if angle==180 else h)
                    g=_bound(('triangle',x,y,width*(w if horizontal else h)/2,
                              depth*(h if horizontal else w)/2,angle),w,h,True)
                    if g:pool.append((g,*_scan(g,w,h)))
    rgb=target.astype(np.int32)
    def error(layer,n):
        palette,_=_colors(layer,target,n)
        return int(np.square(rgb-palette[layer]).sum())
    score=error(owner,len(rows))
    for _ in range(min(3,budget-len(rows))):
        best=None
        for g,patch,inside in pool:
            image=owner.copy()
            image[patch][inside]=len(rows)
            cost=error(image,len(rows)+1)
            if cost<score:
                best=g,image
                score=cost
        if best is None:return
        rows.append(best[0])
        owner=best[1]
        yield rows.copy()


def _diagonal_tiles(w,h,budget):
    """两只直角等腰三角形合成一格。只尝试能覆盖整幅、无需裁切的近方形网格。"""
    if budget%2:return
    cells=budget//2
    for nx in range(1,cells+1):
        if cells%nx:continue
        ny=cells//nx
        side=max(w/nx,h/ny)
        if side>min(w,h) or max(nx*side/w,ny*side/h)>1.15:continue
        for reflected in (False,True):
            rows=[]
            for y in np.linspace(0,h-side,ny):
                for x in np.linspace(0,w-side,nx):
                    for u,angle in ((1/3,315),(2/3,135)):
                        cx,cy=float(x+side*u),float(y+side*u)
                        rows.append(('triangle',w-cx if reflected else cx,cy,side/math.sqrt(2),
                                     side/math.sqrt(8),-angle if reflected else angle))
            yield rows


def _corner_fit(target,options,folded):
    """中心、四条相切边及一个对角补片，交换长短边与压层方向来比较实际颜色。"""
    h,w=target.shape[:2]
    contacts=options.get('candidates',96)
    rng=np.random.default_rng(options.get('seed',1))
    for penalty in (1.,1.5):
        for reverse in (False,True):
            for k in (-1,1):
                for horizontal in (False,True):
                    a,b=(w,h) if horizontal else (h,w)
                    rows=[_inscribed(a/2,b/2,a/2,b/2,0)]
                    for i,j in ((1,0),(0,1),(-1,0),(0,-1)):
                        dx,dy=(.22 if i else .5)*a,(.22 if j else .5)*b
                        rows.append(_inscribed(a/2+i*(a/2-dx),b/2+j*(b/2-dy),dx,dy,0))
                    rows.append(_inscribed(a*.24,b*(.5+.26*k),a*.24,b*.24,-.55*k))
                    if not horizontal:rows=[(kind,y,x,ry,rx,-t) for kind,x,y,rx,ry,t in rows]
                    if reverse:rows[1:5]=rows[1:5][::-1]
                    yield from _ellipse_polish(rows,target,rng,folded,1,contacts=contacts,penalty=penalty)


def _ellipse_edges(rows,target,candidates):
    # 微调外接框和斜率，逐像素比对色差、覆盖和白底差。不要为小幅颜色收益挪掉一块边。
    h,w=target.shape[:2]
    y,x=np.mgrid[:h,:w]
    x,y=x.ravel()+.5,y.ravel()+.5
    n=len(rows)
    rgb=target.reshape(-1,3).astype(float)
    for eps in (.035,.012,.004):
        for i,g in enumerate(rows):
            prev=_paint_owner(rows[:i]+rows[i+1:],w,h).ravel()
            prev[prev>=i]+=1
            _,cx,cy,rx,ry,deg=g
            c,s=math.cos(math.radians(deg)),math.sin(math.radians(deg))
            dx,dy=math.hypot(c*rx,s*ry),math.hypot(c*ry,s*rx)
            rho=c*s*(rx*rx-ry*ry)/(dx*dy)
            pool=[g]
            for u in (0,1,-1):
                for v in (0,1,-1):
                    for z in (0,1,-1):
                        if not (u or v or z) or len(pool)>candidates:continue
                        a,b=min(w/2,dx*(1+u*eps)),min(h/2,dy*(1+v*eps))
                        X=max(a,min(w-a,cx+(a-dx if cx<w/2 else dx-a)))
                        Y=max(b,min(h-b,cy+(b-dy if cy<h/2 else dy-b)))
                        t=_inscribed(X,Y,a,b,max(-.999,min(.999,rho+z*eps)))
                        if t[4]>=.4:pool.append(t)
            X,Y,a,b,angle=np.array([t[1:] for t in pool]).T[:,:,None]
            sn,cs=np.sin(np.deg2rad(angle)),np.cos(np.deg2rad(angle))
            active=(((x-X)*cs+(y-Y)*sn)/a)**2+(((y-Y)*cs-(x-X)*sn)/b)**2<=1+1.e-10
            owners=np.where(active&(prev<i),i,prev)
            idx=(owners+1+np.arange(len(pool))[:,None]*(n+1)).ravel()
            cnt=np.bincount(idx,minlength=len(pool)*(n+1))
            colors=np.stack([np.bincount(idx,weights=np.tile(ch,len(pool)),minlength=cnt.size) for ch in rgb.T],1)
            palettes=np.rint(colors/np.maximum(1,cnt[:,None]))
            palettes[::n+1]=255
            errors=((rgb-palettes[idx].reshape(len(pool),-1,3))**2).sum(2)
            hits=(owners>=0).sum(1)
            white=errors.sum(1)
            hit=(errors*(owners>=0)).sum(1)/np.maximum(1,hits)
            white[(hits<hits[0])|(hit>hit[0])]=np.inf
            rows[i]=pool[white.argmin()]
        yield rows.copy()


def _triangle_refine(rows,target,rng,attempts):
    """从满幅底图出发，优化每张三角片。不允许露底、越框或靠减少已画面积降低误差。"""
    h,w=target.shape[:2]
    y,x=np.mgrid[:h,:w]
    x,y=x.ravel()+.5,y.ravel()+.5
    n=len(rows)
    rgb=target.reshape(-1,3).astype(float)
    for step in range(8):
        for i in rng.permutation(n):
            prev=_paint_owner(rows[:i]+rows[i+1:],w,h).ravel()
            prev[prev>=i]+=1
            base=rows[i]
            _,cx,cy,a,b,angle=base
            pool=[base]
            for u,v,du,dv,dt in rng.standard_normal((min(attempts,64),5))*(.2 if step<4 else .065):
                g=_bound(('triangle',cx+a*u,cy+b*v,a*math.exp(du),b*math.exp(dv),angle+dt*21),w,h,False)
                if g:pool.append(g)
            cx,cy,a,b,angle=np.array([t[1:] for t in pool]).T[:,:,None]
            sn,cs=np.sin(np.deg2rad(angle)),np.cos(np.deg2rad(angle))
            u=(x-cx)*cs+(y-cy)*sn
            v=(y-cy)*cs-(x-cx)*sn
            visible=(v<=2*b/3+1.e-10)&(np.abs(u)<=a*(v/(2*b)+2/3)+1.e-10)&(prev<i)
            legal=np.flatnonzero((visible|(prev>=0)).all(1))
            if len(legal)<2:continue
            idx=(np.where(visible[legal],i,prev)+np.arange(len(legal))[:,None]*n).ravel()
            denom=np.maximum(1,np.bincount(idx,minlength=len(legal)*n))
            gain=sum(np.bincount(idx,weights=np.tile(ch,len(legal)),minlength=len(denom))**2/denom for ch in rgb.T)
            rows[i]=pool[legal[gain.reshape(-1,n).sum(1).argmax()]]
        yield rows.copy()


def _detail_candidates(target,mask,picked,options,folded,guide,budget):
    base=[g for g,_,_ in picked]
    n=len(base)
    h,w=mask.shape
    kinds=options.get('allowed_shapes',['circle'])
    if (set(kinds)=={'triangle'} and mask.all() and mask.size<=16384 and not guide
            and not folded and options.get('refine_passes',1) and 4<=budget<=24):
        yield from _diagonal_tiles(w,h,budget)
    if (set(kinds)=={'triangle'} and n<budget and mask.all() and mask.size<=16384
            and options.get('refine_passes',1) and not guide):
        yield from _triangle_accents(base,target,budget)
    if 'rect' in kinds and mask.size<=65536 and not mask.all() and not guide:
        yield from _color_tiles(target,mask,base)
    if not mask.all() and not guide and mask.size<=4096 and mask.sum()<=1024:
        strokes=_bands(target,mask,kinds,n,folded)
        if strokes:yield strokes
        if options.get('refine_passes',1):
            if budget>n and budget<=64:
                extra=_bands(target,mask,kinds,budget,folded)
                if extra:yield extra
            if strokes and not folded and set(kinds)=={'triangle'} and len(strokes)<=24:
                yield from _triangle_polish(strokes,target,mask,np.random.default_rng(options.get('seed',1)),options.get('refine_passes',1))
    if not mask.all() or set(kinds)!={'circle'}:return
    feature=_component_layout(target,mask,n)
    if feature:yield feature
    passes=options.get('refine_passes',1)
    if guide or not passes or min(w,h)<8 or not 5<=n<=20 or mask.size>512**2:return
    # 小预算从已有可见层与边框布局出发。能覆盖四边四角时，对称起点分别优化。
    border=_border_layout(w,h,n)
    alternate=[(kind,x,h-y,a,b,-angle) for kind,x,y,a,b,angle in border] if n>=8 else base
    for layer in (border,alternate):
        rng=np.random.default_rng(options.get('seed',1))
        yield from _ellipse_polish(layer,target,rng,folded,passes,
                contacts=options.get('candidates',96),penalty=4. if n>=8 else 1.5)


def _preserve_details(target,mask,focus,picked,hidden,options,folded,guide,budget):
    """原解作为下限。所有候选在原图、原前景遮罩和原件数内逐像素重放。"""
    h,w=mask.shape
    def cost(image,colors):
        hit=image>=0
        errors=np.square(target[hit].astype(np.int32)-colors[image[hit]]).sum()
        blank=np.square(255-target[mask&~hit].astype(np.int32)).sum()
        return int(errors+blank),-int(hit.sum()),float(errors/hit.sum())
    best=None
    guarded=False
    def candidates():
        nonlocal guarded
        yield from _detail_candidates(target,mask,picked,options,folded,guide,budget)
        if (best is not None and 2<=len(picked)<8 and mask.all() and mask.size<=16384
                and options.get('refine_passes',1) and not guide and not focus.any()
                and set(options.get('allowed_shapes',['circle']))=={'circle'}):
            # 从已通过整图复核的相切布局继续收边，不以漏点换取较低的已画色差。
            rng=np.random.default_rng(options.get('seed',1))
            yield from _ellipse_polish([g for g,_,_ in picked],target,rng,folded,
                        options.get('refine_passes',1),limit=best[2],contacts=options.get('candidates',96))
        # 先保留此前同参成品。后续候选必须同时保住覆盖、已画区误差及白底误差。
        if not mask.all() or guide or focus.any() or not options.get('refine_passes',1):return
        guarded=True
        kinds=set(options.get('allowed_shapes',['circle']))
        if min(w,h)<8 or mask.size>4096:return
        if kinds=={'circle'} and len(picked)==budget==6:
            rng=np.random.default_rng(options.get('seed',1))
            for trial in _corner_fit(target,options,folded):
                yield trial
                owner=_paint_owner(trial,w,h)
                palette,_=_colors(owner,target,len(trial))
                metric=cost(owner,palette)
                if metric[1]>best[1] or metric[2]>best[2]*1.15:continue
                for _ in range(2):
                    trial=next(_ellipse_polish(trial,target,rng,folded,1,contacts=options.get('candidates',96),
                                                limit=metric[2],penalty=.25))
                    yield trial
            # 锁定当前覆盖下限，把剩余误差集中到边缘，在接触允许范围内微调可见色块。
            for penalty in (.5, .9, 1., .25, .75, 1.):
                yield from _ellipse_polish([g for g,_,_ in picked],target,rng,folded,1,
                      contacts=options.get('candidates',96),limit=best[2],penalty=penalty)
            if not folded:yield from _ellipse_edges([g for g,_,_ in picked],target,options.get('candidates',96))
        if kinds=={'triangle'} and len(picked)<=24 and not folded:
            rng=np.random.default_rng(options.get('seed',1))
            yield from _triangle_refine([g for g,_,_ in picked],target,rng,options.get('candidates',96))
            if budget==6:
                # 改变压层顺序后重算全部色块，给左右或上下较长的色带各一次先铺的机会。
                trial=[g for g,_,_ in picked]
                for trial_order in (trial[::-1],trial[2:]+trial[:2],trial[:4]+trial[4:][::-1]):
                    yield from _triangle_refine(trial_order,target,rng,options.get('candidates',96))
    for rows in candidates():
        if not rows or len(rows)>budget:continue
        if best is None:
            old=_paint_owner([g for g,_,_ in picked],w,h)
            old_colors=np.asarray([c for _,c,_ in picked])
            best=baseline=cost(old,old_colors)
            # 多画的区域不能掩盖双方都画到的位置发生的退色。
            old_hit=old>=0
        image=_paint_owner(rows,w,h)
        hit=image>=0
        if (hit&~mask).any() or int(hit.sum()) < -baseline[1]:continue
        palette,sizes=_colors(image,target,len(rows))
        if focus.any() and ((focus&~hit).any() or not np.array_equal(palette[image[focus]],target[focus])):continue
        key=cost(image,palette)
        if key[2]>baseline[2] or key>=best:continue
        if guarded and (key[1]>best[1] or key[2]>best[2]):continue
        common=hit&old_hit
        if not common.any():continue
        previous=target[common].astype(np.int32)
        if np.square(previous-palette[image[common]]).sum()>np.square(previous-old_colors[old[common]]).sum():continue
        picked=[(g,c.tolist(),None)for g,c,q in zip(rows,palette,sizes)if q]
        hidden=len(rows)-len(picked)
        best=key
    return picked,hidden


def _solve(target,mask,protected,budget,rng,options,folded,queue=(),guide=None):
    h,w=mask.shape
    valid=np.flatnonzero(mask)
    tangent=orientation(target).ravel()
    kinds=options.get('allowed_shapes',['circle'])
    # 少色标牌能完全切成不超预算的矩形时优先按边界保真。
    # 预算不足或图像连续变化，再做有界搜索，避免为直边引入锯齿。
    if 'rect' in kinds:
        from .texture import _rects
        from .layers import code
        labels=code(target)
        labels[~mask]=-1
        exact=None
        for reverse in (False,True):
            tiles=[]
            for x0,y0,x1,y1,swatch in _rects(labels.T if reverse else labels):
                if swatch<0:continue
                if reverse:x0,y0,x1,y1=y0,x0,y1,x1
                tiles.append((('rect',(x0+x1)/2,(y0+y1)/2,(x1-x0)/2,(y1-y0)/2,0),target[y0,x0].tolist()))
                if len(tiles)>budget:break
            if len(tiles)<=budget and (exact is None or len(tiles)<len(exact)):exact=tiles
        if exact is not None:return [(g,c,None) for g,c in exact],0
    tries=options.get('candidates',96)
    passes=options.get('refine_passes',1)
    focus=protected&mask
    cost=np.full((h,w),50000,np.int32)
    delta=target.astype(np.int32)
    painted=np.zeros_like(mask)
    rows=[]
    origins=[]
    batch=min(len(queue),max(8,math.ceil(len(queue)/budget)))
    remaining=int(len(valid))
    def score(g,top=None,layer=0):
        g=_bound(g,w,h,folded)
        if g is None:return None
        patch,inside=_scan(g,w,h)
        if (inside&~mask[patch]).any():return None
        if top is not None:inside&=top[patch]<=layer
        if not inside.any():return None
        samples=delta[patch][inside]
        color=np.rint(samples.mean(0)).astype(np.int32)
        residual=((samples-color)**2).sum(1)
        gain=int(cost[patch][inside].sum()-residual.sum())
        new=int((inside&~painted[patch]).sum()) if top is not None else 0
        return gain,new,g,color
    def put(result):
        _,_,g,color=result
        patch,inside=_scan(g,w,h)
        add=int((inside&~painted[patch]).sum())
        painted[patch][inside]=True
        cost[patch][inside]=((delta[patch][inside]-color)**2).sum(1)
        return add
    def local(g,factor,turn):
        kind,x,y,a,b,angle=g
        dx,dy,da,db,ang=rng.random(5)-.5
        return (kind,x+dx*factor*a,y+dy*factor*a,a*math.exp(da*turn),b*math.exp(db*turn),
                angle+ang*(32 if turn==.85 else math.degrees(turn)))
    # 像素误差锦标选择起点。局部结构张量给出切线，更容易拟合细长色块。
    for step in range(budget):
        if remaining==0 and not cost[mask].any():break
        ids=valid[rng.integers(len(valid),size=(tries,9))]
        trials=ids[:,0].copy()
        weights=.65+rng.random((tries,8))*.7
        for k in range(8):
            choose=cost.ravel()[ids[:,k+1]]*weights[:,k]>cost.ravel()[trials]
            trials[choose]=ids[choose,k+1]
        radius=max(2.,math.sqrt(len(valid)/(step+3)))
        best=origin=None
        def consider(g,source=None):
            nonlocal best,origin
            val=score(g)
            if val is not None and (best is None or val[0]>best[0]):best,origin=val,source
        # 多尺度得到的位置、方向、有效宽高直接作为实片候选。中心和邻域都按原像素重评。
        # 已学到的软边透明度只用于排序，不写入染色。遮罩外的任何像素都使候选无效。
        for k in range(batch):
            _,index,(x,y,a,b,angle)=queue[(step*batch+k)%len(queue)]
            for kind in kinds:
                for fraction in (1.,.72,1.32):
                    guide['tried']+=1
                    consider((kind,x,y,a*fraction,b*fraction,angle),index)
        parameters=rng.random((tries,4))
        # 整块纯色、直边招牌、矩形遮罩也可以一次完成。
        if not step and 'rect' in kinds:
            yy,xx=np.nonzero(mask)
            consider(('rect',(int(xx.min()+xx.max())+1)/2,(int(yy.min()+yy.max())+1)/2,
                      (int(np.ptp(xx))+1)/2,(int(np.ptp(yy))+1)/2,0))
        for j,(idx,(ra,rq,rt,rb)) in enumerate(zip(trials,parameters)):
            y,x=divmod(int(idx),w)
            a=.6+radius*(.12+1.4*ra)
            angle=tangent[idx]+(rt-.5)*24 if rq<.8 else rt*180
            b=a*((.25 if step<budget//6 else .1)+rb*.65)
            kind=kinds[(j+step)%len(kinds)]
            if kind=='triangle' and j%2:angle+=180
            consider((kind,x+.5,y+.5,a,b,angle))
            if j%8==0:consider(_small(kind,x,y))
        for _ in range(tries//3):
            if not best or best[0]<=0:break
            consider(local(best[2],.65,.85),origin)
        if not best or best[0]<=0:
            peak=int(valid[cost.ravel()[valid].argmax()])
            if cost.flat[peak]<=0:break
            origin=None
            best=score(_small(kinds[step%len(kinds)],peak%w,peak//w))
        remaining-=put(best)
        rows.append(best[2])
        origins.append(origin)
    # 遮挡感知细调，遮住的部分不参与评分，新增可见面积不能变少。
    for number in range(passes):
        top=_paint_owner(rows,w,h)
        cost.fill(50000)
        painted.fill(False)
        for i,g in enumerate(rows):
            best=score(g,top,i)
            if not best:continue
            minimum=best[1]
            for j in range(38):
                factor=.4/(1.+.45*number)*(1. if j<22 else .45)
                attempt=score(local(best[2],factor,factor),top,i)
                if attempt and attempt[1]>=minimum and attempt[0]>best[0]:best=attempt
            rows[i]=best[2]
            put(best)
    # 重放可见层。回收完全被挡住的图元，先保作者圈选，再补缺口及高误差位置。
    owner=_paint_owner(rows,w,h)
    colors,counts=_colors(owner,target,len(rows))
    visible=int(np.count_nonzero(counts))
    hidden=len(rows)-visible
    covered=owner>=0
    residual=np.full((h,w),3*255**2+1,np.int32)
    residual[covered]=((delta[covered]-colors[owner[covered]])**2).sum(1)
    residual[~mask]=-1
    residual[focus&(residual>0)]+=3*255**2+2
    if visible<budget or (focus&(residual>0)).any():
        for pixel in np.argsort(residual.ravel())[::-1]:
            if residual.flat[pixel]<=0:break
            if visible>=budget:break
            y,x=divmod(int(pixel),w)
            old=owner[y,x]
            if old>=0:
                if counts[old]==1:continue
                counts[old]-=1
            owner[y,x]=len(rows)
            rows.append(_small(kinds[visible%len(kinds)],x,y))
            origins.append(None)
            visible+=1
    colors,counts=_colors(owner,target,len(rows))
    # 颜色重算时，只有一种指定颜色的保护区优先使用指定色，避免被邻近颜色冲淡。
    if focus.any():
        for i in np.unique(owner[focus]):
            if i<0:continue
            pixels=target[focus&(owner==i)]
            if np.all(pixels==pixels[0]):colors[i]=pixels[0]
    picked=[(g,c.tolist(),source) for g,c,n,source in zip(rows,colors,counts,origins) if n]
    if guide is None and not focus.any() and picked and (passes or 'rect' in kinds or 'triangle' in kinds):
        # 原解也参评。白底只用来衡量漏画的代价，缺失像素仍报告为未覆盖。
        del residual,tangent,valid,covered
        white=np.square(255-delta).sum(2,dtype=np.int32)
        def squared_error(image,hit,palette):
            ids=image[hit]
            return sum(int(np.square(delta[:,:,k][hit]-palette[ids,k]).sum()) for k in range(3))
        hit=owner>=0
        total=int(hit.sum())
        err=squared_error(owner,hit,colors)
        best_cost=err+int(white[mask&~hit].sum())
        del owner,hit
        best_mse=err/total
        def assess(candidates):
            nonlocal picked,best_cost,total,best_mse,hidden
            image=_paint_owner(candidates,w,h)
            hit=image>=0
            if (hit&~mask).any():return
            pixels=int(hit.sum())
            if pixels<total:return
            palette,sizes=_colors(image,target,len(candidates))
            error=squared_error(image,hit,palette)
            loss=error+int(white[mask&~hit].sum())
            # 当前解满足的覆盖率、色差上限不能因换方案而失效。
            if error/pixels>max(best_mse,3*options.get('max_rmse',255)**2):return
            if (loss,-pixels,np.count_nonzero(sizes))>=(best_cost,-total,len(picked)):return
            best_cost,total,best_mse=loss,pixels,error/pixels
            picked=[(g,c.tolist(),None) for g,c,n in zip(candidates,palette,sizes) if n]
            hidden=len(candidates)-len(picked)
        for candidate in _tile_options(delta,mask,budget,kinds):
            assess(candidate)
        # 单轴爬坡和贴边微调。独立随机流，不改变折画另一面的种子。
        polish=np.random.default_rng(options.get('seed',1))
        layers=[g for g,_,_ in picked]
        # 每轮两次，从本轮最终可见的颜色反查下层，避免一次调整露出旧色。
        for _ in range(2*passes):
            if not best_cost:break
            top=_paint_owner(layers,w,h)
            np.copyto(cost,white)
            painted.fill(False)
            for i,g in enumerate(layers):
                best=score(g,top,i)
                if not best:continue
                def variants():
                    yield from _edge_trials(g,w,h)
                    for _ in range(38):yield _mutate(best[2],polish)
                for alt in variants():
                    if alt==best[2]:continue
                    val=score(alt,top,i)
                    if val and val[0]>best[0] and val[1]>=best[1]:best=val
                layers[i]=best[2]
                put(best)
            assess(layers)
        # 小件数、纯实色椭圆的整面拟合易在边角漏画。另试画框相切组合。
        # 其它图元、遮罩、软边及保护区域不改路径。大件数仍走上方逐片搜索。
        if passes and set(kinds)=={'circle'} and best_cost and 1<len(picked)<=64 and mask.all():
            start=picked,hidden,best_cost,total,best_mse
            for candidate in _ellipse_trials([k for k,_,_ in picked],target,polish,folded,passes):
                assess(candidate)
            for candidate in _ellipse_polish([k for k,_,_ in picked],target,polish,folded,passes):
                assess(candidate)
            # 若填角导致已画部分颜色变差，就从原解重试并约束已画区域的误差。
            if best_mse>start[-1] or best_cost==start[2]:
                picked,hidden,best_cost,total,best_mse=start
                for candidate in _ellipse_polish([k for k,_,_ in picked],target,polish,folded,passes,start[-1]):
                    assess(candidate)
                if best_mse>start[-1]:picked,hidden,best_cost,total,best_mse=start
    if 1<len(picked)<=64:
        return _preserve_details(target,mask,focus,picked,hidden,options,folded,guide,budget)
    return picked,hidden


def fit(rgb,mask,protected,budget,options,fold,soft_rgba=None,soft_out=None):
    h,w=mask.shape
    seed=options.get('seed',0 if 'splat' in options else 1)
    rng=np.random.default_rng(seed)
    areas=[(0,h,'backdrop')] if fold is None else [(0,fold,'backdrop'),(fold,h,'ground')]
    areas=[(a,b,key) for a,b,key in areas if mask[a:b].any()]
    if budget<len(areas):raise ValueError('折画两面都有前景，请至少留出两件预算')
    guide=None
    if 'native_fit' in options:
        from . import splat
        from .splat import element
        if soft_rgba is None:raise ValueError('原图元引导缺少原图透明度')
        guide=element.compute(soft_rgba,options['native_fit'],budget,seed)
    elif 'splat' in options:
        from . import splat
        if soft_rgba is None:
            raise ValueError('软边拟合缺少原图透明度')
        guide=splat.compute(soft_rgba,options['splat'],budget,options.get('seed'))
        if seed!=guide['stats']['seed']:
            seed=guide['stats']['seed']
            rng=np.random.default_rng(seed)
    remaining=budget
    left=int(mask.sum())
    all_rows=[]
    hidden=0
    planes=[]
    shapes=[]
    for j,(a,b,key) in enumerate(areas):
        pixels=int(mask[a:b].sum())
        count=max(1,min(round(remaining*pixels/left),remaining-(len(areas)-j-1)))
        queue=()
        if guide:queue=element.candidates(guide,a,b) if 'elements' in guide else splat.candidates(guide,w,h,a,b)
        fitted,discarded=_solve(rgb[a:b],mask[a:b],protected[a:b],count,rng,options,fold is not None,
                                queue,guide['stats'] if guide else None)
        hidden+=discarded
        remaining-=len(fitted)
        left-=pixels
        for (kind,x,y,rx,ry,angle),color,origin in fitted:
            all_rows.append((kind,x,y+a,rx,ry,angle))
            shapes.append(dict(type={'circle':16,'rect':2,'triangle':4}[kind],shape=kind,
                               data=[x,y+a,rx,ry,angle],color=[*color,255],plane=key))
            if origin is not None:
                shapes[-1]['source_element' if 'elements' in guide else 'source_splat']=origin
                guide['stats']['winners']+=1
        planes.append(dict(plane=key,pieces=len(fitted),budget=count,foreground_pixels=pixels))
    owner=_paint_owner(all_rows,w,h)
    covered=owner>=0
    if not covered.any():raise ValueError('未拟合出可见图元')
    if (covered&~mask).any():raise ValueError('拟合结果穿过前景遮罩，已停止写入')
    palette=np.asarray([row['color'][:3] for row in shapes],np.int32)
    counts=np.bincount(owner[covered],minlength=len(shapes))
    errors=np.zeros((h,w),np.int32)
    errors[covered]=((rgb[covered]-palette[owner[covered]])**2).sum(1)
    miss=int((mask&~covered).sum())
    coverage=float(covered.sum()/mask.sum())
    rmse=math.sqrt(float(errors[covered].mean())/3)
    broken=int(np.count_nonzero(protected&mask&((errors>0)|~covered)))
    if broken:raise ValueError(f'保护框内仍有 {broken} 个像素缺失或变色，请增加图元预算')
    if coverage<options.get('min_coverage',0):raise ValueError(f'前景覆盖率 {coverage:.3%}，尚缺 {miss} 个像素，未达到要求，请提高预算')
    if rmse>options.get('max_rmse',255):raise ValueError(f'可见部分颜色均方根误差 {rmse:.3f} 超过限制，请提高精度或件数')
    status=dict(canvas_size=[w,h],budget=budget,candidates=options.get('candidates',96),seed=seed,
                refine_passes=options.get('refine_passes',1),allowed_shapes=options.get('allowed_shapes',['circle']),
                shape_count=len(shapes),hidden_ellipses_removed=hidden,mask_pixels=int(mask.sum()),
                covered_mask_pixels=int(covered.sum()),mask_coverage=coverage,missing_pixels=miss,
                outside_mask_pixels=0,min_visible_pixels=int(counts.min()),covered_rgb_rmse=rmse,
                mask_topology_8=component_stats(mask),covered_mask_topology_8=component_stats(covered),
                protected_pixels=int((mask&protected).sum()),changed_protected=broken)
    if guide:
        status['native_fit' if 'native_fit' in options else 'splat']=guide['stats']
        if soft_out is not None:soft_out.update(guide)
    return shapes,status,planes
