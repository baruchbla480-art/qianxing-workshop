"""读取 mw_splat src/app/project.rs 定义的原工程。只解其有限 CBOR 子集，无对象反序列化。"""
from pathlib import Path
import struct,json,re,hashlib
import numpy as np
from ...config import checked_path

def _cbor(data):
    pos=0
    def take(n):
        nonlocal pos
        pos+=n
        if pos>len(data):raise ValueError('软边检查点截断')
        return data[pos-n:pos]
    def item(level=0):
        if level>12:raise ValueError('检查点嵌套过深')
        major,info=divmod(take(1)[0],32)
        if major==7 and info in (25,26,27):return struct.unpack('>'+{25:'e',26:'f',27:'d'}[info],take(1<<(info-24)))[0]
        if info>27:raise ValueError('检查点含不支持的不定长类型')
        n=info if info<24 else int.from_bytes(take(1<<(info-24)),'big')
        if major==0:return n
        if major==1:return -1-n
        if major==3 and n<256:return take(n).decode('utf8')
        if major==4 and n<=1000000:return [item(level+1) for _ in range(n)]
        if major==5 and n<=100:
            obj={}
            for i in range(n):
                k=item(level+1)
                if type(k)!=str or k in obj:raise ValueError('检查点字段不合法或重复')
                obj[k]=item(level+1)
            return obj
        raise ValueError('检查点含不支持的字段')
    value=item()
    if pos!=len(data):raise ValueError('旧稿末尾有多余内容')
    return value

def source(path):
    from ..strokes import _opencv
    path=checked_path(path,{'.cbor'})
    if path.name.lower()!='current.cbor':raise ValueError('请选择 mw_splat 工程目录中的 current.cbor')
    ref=checked_path(path.with_name('reference.png'),{'.png'})
    meta=checked_path(path.with_name('meta.ron'),{'.ron'})
    if meta.stat().st_size>65536:raise ValueError('旧稿名称超长')
    content=meta.read_text('utf-8-sig')
    uid=re.search(r'\bid\s*:\s*"([A-Za-z0-9]{26})"',content)
    name=re.search(r'\bname\s*:\s*("(?:[^"\\]|\\.)*")',content)
    if not uid or not name:raise ValueError('meta.ron 缺少工程编号或名称')
    data=ref.read_bytes()
    decoded=_opencv('raster.py',{'source_mode':'premultiplied'},data)
    w,h=struct.unpack('<II',decoded[:8])
    pixels=np.frombuffer(decoded[8:],np.uint8).reshape(h,w,4)
    return pixels,dict(name=json.loads(name[1]),id=uid[1],reference_sha256=hashlib.sha256(data).hexdigest())

def read(path,raw,aspect):
    obj=_cbor(raw)
    if not isinstance(obj,dict) or set(obj)!={'background','splats','blur_map'}:raise ValueError('不是 mw_splat 检查点')
    strokes=obj.pop('blur_map')
    if not isinstance(strokes,list):raise ValueError('检查点笔刷无效')
    obj['aspect_ratio']=aspect
    return obj,strokes

def blur_image(file,w,h,max_kernel):
    from ..strokes import _opencv
    file=checked_path(file,{'.png'})
    data=file.read_bytes()
    blob=_opencv('raster.py',dict(source_mode='blur',blur_max=max_kernel),data)
    if (w,h)!=struct.unpack('<II',blob[:8]):raise ValueError('模糊图必须与拟合输入像素尺寸一致')
    if len(blob)!=8+2*w*h:raise ValueError('模糊图截断')
    return np.frombuffer(blob[8:],'<u2').reshape(h,w),hashlib.sha256(data).hexdigest()

def strokes_map(strokes,w,h):
    out=np.zeros((h,w),np.float32)
    for stroke in strokes:
        r=stroke['radius']*h
        feather=stroke['feather']
        if not(0<=r<=h and 0<=feather<=1 and 0<=stroke['value']<=65535):raise ValueError('检查点模糊笔刷范围不合法')
        if not r:continue
        for sample in stroke['samples']:
            u,v=sample['pos']
            if not(0<=u<=1 and 0<=v<=1 and 0<=sample['alpha']<=1):raise ValueError('检查点模糊笔刷位置不合法')
            x,y=u*w,(1-v)*h
            l,t=max(0,int(x-r)),max(0,int(y-r))
            b,d=min(h,int(y+r)+1),min(w,int(x+r)+1)
            yy,xx=np.ogrid[t:b,l:d]
            alpha=(np.clip((1-np.hypot(xx+.5-x,yy+.5-y)/r)/max(feather,1.e-8),0,1)*sample['alpha'])
            out[t:b,l:d]+=alpha*(stroke['value']-out[t:b,l:d])
    return np.rint(out).astype('<u2')
