"""按实色边界比较图案。局部色差、边缘和重要细节参考 图片转图元新版 的质量检查，
此处使用离散色界和像素邻域，不用缩图估计细线是否还在。像素行号从下方开始。
"""
import numpy as np

TONE, LOST, BREAK, WIDER, BLEED, EDGE, ALPHA, HDR = (1 << i for i in range(8))
TYPES = {TONE:'合色或渐变色阶变化',LOST:'细线或孤立色块消失',BREAK:'线中断开',
         WIDER:'线条变粗',BLEED:'色界串色',EDGE:'平铺接缝颜色变化',ALPHA:'透明度丢失',HDR:'超范围颜色截断'}

def _neighbors(shape,j,i):
    h,w=shape
    return (slice(max(0,-j), min(h,h-j)),slice(max(0,-i), min(w,w-i))), \
           (slice(max(0,j), min(h,h+j)),slice(max(0,i), min(w,w+i)))

def _ends(shape,j,i):
    h,w=shape
    r,c=abs(j),abs(i)
    return ((slice(r,h-r),slice(c,w-c)),(slice(r+j,h-r+j),slice(c+i,w-c+i)),
            (slice(r-j,h-r-j),slice(c-i,w-c-i)))

def _pairs(shape,j,i,repeat):
    m,n=_neighbors(shape,j,i)
    yield m,n
    if not repeat:return
    # 只补上跨接缝的行、列和四角。避免为 4096² 图像重复创建整幅副本。
    z,t=(0,-1) if j<0 else (-1,0)
    x,y=(0,-1) if i<0 else (-1,0)
    if j:yield (z,m[1]),(t,n[1])
    if i:yield (m[0],x),(n[0],y)
    if i and j:yield (slice(z,None) if z==-1 else slice(0,1),x),(slice(t,None) if t==-1 else slice(0,1),y)

def _ridge(c,a,b,continuous):
    """同底保留单点。异底要求颜色沿线延续，且偏离两侧色带比两侧色差还大。"""
    out=(c!=a)&(a==b)
    test=continuous&(c!=a)&(c!=b)&(a!=b)
    if not test.any():return out
    center,first,second=c[test],a[test],b[test]
    spread=np.zeros(len(center),np.int16)
    outside=np.zeros_like(spread)
    for shift in (0,8,16):
        x,y,z=(((v>>shift)&255).astype(np.int16) for v in (center,first,second))
        lo,hi=np.minimum(y,z),np.maximum(y,z)
        np.maximum(spread,hi-lo,out=spread)
        np.maximum(outside,np.maximum(lo-x,x-hi),out=outside)
    out[test]=outside>spread
    return out

def thin_strokes(source,repeat=False):
    strokes=np.zeros(source.shape,bool)
    continuous=np.zeros_like(strokes)
    for j,i in ((1,0),(0,1),(1,1),(1,-1)):
        for m,n in _pairs(source.shape,j,i,repeat):
            equal=source[m]==source[n]
            continuous[m]|=equal
            continuous[n]|=equal
    for j,i in ((1,0),(0,1),(1,1),(1,-1)):
        if source.shape[0]>2*abs(j) and source.shape[1]>2*abs(i):
            m,a,b=_ends(source.shape,j,i)
            for start in range(0,len(source[m]),128):
                s=slice(start,start+128)
                strokes[m][s]|=_ridge(source[m][s],source[a][s],source[b][s],continuous[m][s])
        if repeat:
            h,w=source.shape
            for rows,cols in ((0,np.arange(w)),(-1,np.arange(w)),(np.arange(h),0),(np.arange(h),-1)):
                a=source[(rows+j)%h,(cols+i)%w]
                b=source[(rows-j)%h,(cols-i)%w]
                strokes[rows,cols]|=_ridge(source[rows,cols],a,b,continuous[rows,cols])
    return strokes

def protect(source,output,error,repeat=False):
    """保护同底细节、近色背景上的连续窄线及会吞线的相邻像素。单向渐变不当作线。"""
    mask=thin_strokes(source,repeat)
    protected=mask.copy()
    for j,i in ((1,0),(0,1),(-1,0),(0,-1)):
        for m,n in _pairs(source.shape,j,i,repeat):
            protected[m]|=mask[n]&(source[m]!=source[n])&((output[m]==output[n])|(output[m]==source[n]))
    changed=protected & (error!=0)
    output[changed]=source[changed]
    error[changed]=0
    return int(changed.sum()),mask

def compare(source,output,mask=None,repeat=False):
    """传入同尺寸的原图与实际结果，RGB 以整数编码。返回可叠加的像素级问题掩码。"""
    if source.shape!=output.shape or source.ndim!=2 or not source.size:raise ValueError('图案比较需要相同的宽高')
    mask=thin_strokes(source,repeat) if mask is None else mask
    changed=source!=output
    result=changed.astype(np.uint8)
    gone=np.zeros_like(mask)
    next_to_line=np.zeros_like(mask)
    for j,i in ((1,0),(0,1),(-1,0),(0,-1),(1,1),(1,-1),(-1,-1),(-1,1)):
        for m,n in _pairs(source.shape,j,i,repeat):
            collapse=changed[m]&(source[m]!=source[n])&(output[m]==output[n])
            result[m][collapse]|=BLEED
            gone[m]|=collapse&mask[m]
            result[m][collapse&mask[n]]|=WIDER
            next_to_line[m]|=(source[m]==source[n])&(output[n]==source[n])
    result[gone&next_to_line]|=BREAK
    result[gone&~next_to_line]|=LOST
    if repeat:
        for edge in (0,-1):
            result[edge,changed[edge,:]]|=EDGE
            result[changed[:,edge],edge]|=EDGE
    return result

def metrics(error,flags,mask,used=None):
    """按 8×8 小块找变化最大的局部，返回误差与原图像素坐标，不把边角不足 8 像素的小块补黑。"""
    y,x=[np.arange(0,n,8) for n in error.shape]
    sums=np.add.reduceat(np.add.reduceat(error,y,axis=0,dtype=np.uint32),x,axis=1,dtype=np.uint32)
    sizes=np.minimum(8,len(error)-y)[:,None]*np.minimum(8,error.shape[1]-x)[None,:]
    if used is not None:
        sizes=np.add.reduceat(np.add.reduceat(used,y,axis=0,dtype=np.uint32),x,axis=1,dtype=np.uint32)
    total=max(1,int(sizes.sum()))
    means=sums/np.maximum(1,sizes)
    top,beg=np.unravel_index(int(means.argmax()),means.shape)
    weight=int(mask.sum())
    return dict(issue_pixels={TYPES[bit]:int(np.count_nonzero(flags&bit)) for bit in TYPES},
                mean_rgb_error=round(float(error.sum())/total,4),
                weighted_rgb_error=round((float(error.sum())+float(error[mask].sum())*3)/(total+3*weight),4),
                worst_block=[int(x[beg]),int(y[top]),min(int(x[beg])+8,error.shape[1]),min(int(y[top])+8,len(error))],
                worst_block_error=round(float(means.max()),4),thin_pixels=weight)

