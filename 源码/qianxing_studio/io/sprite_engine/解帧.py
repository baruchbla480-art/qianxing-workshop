"""只从标准输入读取字节，返回原工坊可登记的无损帧表，不读工程或联网。"""
import base64,hashlib,io,json,math,os,sys,subprocess
from pathlib import Path
if __name__=='__main__' and sys.flags.isolated and sys.flags.no_site:
    sys.path.append(str(Path(sys.prefix)/'Lib/site-packages'))
from PIL import Image

def check(ok,msg):
    if not ok:raise ValueError(msg)

def convert(source,params):
    check(0<len(source)<=64*1024**2,'请将输入控制在 64 MiB 以内')
    im=Image.open(io.BytesIO(source),formats=('GIF','PNG','WEBP'))
    width,height=im.size
    check(width*height<=16777216,'画面超出 16777216 像素')
    frames=[]
    times=[]
    animated=im.format=='GIF' or getattr(im,'is_animated',False)
    loop=im.info.get('loop')
    options=params.get('sheet',{})
    fps=params.get('fps',10)
    check(type(fps) in (int,float) and 1<=fps<=1000,'帧率应在 1 至 1000 之间')
    default=round(1000/fps)
    if animated:
        check(not any(options.values()),'动图不能同时按帧表裁切')
        for i in range(513):
            try:im.seek(i)
            except EOFError:break
            check(im.size==(width,height) and max(im.size)<=2048 and i<512 and width*height*(i+1)<=16777216,'帧数、画幅或总像素超限，请分段')
            frames.append(im.convert('RGBA'))
            times.append(round(im.info.get('duration') or default))
    else:
        check(all(type(k)==int and k>=0 for k in options.values()),'帧表请填非负整数')
        cols,rows=options.get('cols',1),options.get('rows',1)
        x,y=options.get('x',0),options.get('y',0)
        dx,dy=options.get('dx',0),options.get('dy',0)
        n=options.get('count',0) or cols*rows
        check(cols and rows and 0<n<=min(cols*rows,512),'帧表行、列或总帧数错误')
        w=options.get('width') or (width-x-(cols-1)*dx)//cols
        h=options.get('height') or (height-y-(rows-1)*dy)//rows
        check(0<w<=2048 and 0<h<=2048 and n*w*h<=16777216,'裁图尺寸无效或过大')
        for i in range(n):
            a=x+(i%cols)*(w+dx)
            b=y+(i//cols)*(h+dy)
            check(a+w<=width and b+h<=height,'裁切超出原图')
            frames.append(im.crop((a,b,a+w,b+h)).convert('RGBA'))
        times=[default]*n
    check(frames and min(times)>0,'没有可用帧或时长无效')
    tick=math.gcd(*times)
    check(sum(times)//tick<=4096,'精确时序超过 4096 帧，请分段')
    sequence=[i for i,t in enumerate(times) for _ in range(t//tick)]
    w,h=frames[0].size
    grid=params.get('grid',0)
    tol=params.get('tolerance',0)
    pivot=params.get('pivot')
    check(isinstance(grid,int) and 0<=grid<=2048 and isinstance(tol,int) and 0<=tol<=441,'网格或色差超限')
    if pivot is not None:check(len(pivot)==2 and all(type(v) in (float,int) and -1e6<=v<=1e6 for v in pivot),'支点需要两个有效坐标')
    stats={}
    if tol or grid:
        data=dict(width=w,height=h,frames=[base64.b64encode(f.tobytes()).decode() for f in frames],grid=grid,tolerance=tol,pivot=pivot)
        node=Path(os.environ['QIANXING_NODE'])
        check(node.is_absolute() and node.name.lower()=='node.exe' and node.is_file(),'未找到本机 Node')
        r=subprocess.run([str(node),str(Path(__file__).with_name('像素.mjs'))],input=json.dumps(data).encode(),timeout=90,
                         capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        check(not r.returncode,'原图元优化失败 '+r.stderr.decode('utf8','replace')[:200])
        result=json.loads(r.stdout)
        before=[w,h]
        w,h=result['width'],result['height']
        stats=dict(grid=result['grid'],before=before,after=[w,h],tolerance=tol)
        if result['pivot']:pivot=[result['pivot']['x'],result['pivot']['y']]
        frames=[Image.frombytes('RGBA',(w,h),base64.b64decode(buf)) for buf in result['frames']]
    check(all(f.getchannel('A').getextrema()[1]>=128 for f in frames),'存在全透明帧，原控制图不支持空帧，未删帧')
    # 横竖都尽量短，避开单行极宽图。用同一个登记键和每帧裁切框。
    n=len(frames)
    cols=min(range(1,n+1),key=lambda k:max(w*k,h*math.ceil(n/k)))
    rows=math.ceil(n/cols)
    if w*h*cols*rows>16777216:
        cols=min((i for i in range(1,n+1) if n%i==0),key=lambda k:max(w*k,h*(n//k)))
        rows=n//cols
    sheet=Image.new('RGBA',(cols*w,rows*h))
    specs=[]
    for i,frame in enumerate(frames):
        pos=(i%cols*w,i//cols*h)
        sheet.paste(frame,pos)
        specs.append(dict(crop=[*pos,w,h],pivot=pivot or [w/2,h]))
    buffer=io.BytesIO()
    sheet.save(buffer,'PNG')
    blob=buffer.getvalue()
    key='frame-'+hashlib.sha256(blob).hexdigest()[:24]
    clips=[dict(name='Idle',frames=sequence,seconds=tick/1000 if animated else 1/fps,loop=(loop==0 if animated else True))]
    image=dict(size=sheet.size,rgba=base64.b64encode(sheet.tobytes()).decode()) if params.get('inline') else dict(png=base64.b64encode(blob).decode())
    return dict(key=key,**image,durations_ms=times,source_loop=loop,optimization=stats,
                params=dict(frames=[dict(key=key,**s) for s in specs],animations=clips),source_sha256=hashlib.sha256(source).hexdigest())

if __name__=='__main__':
    args=json.loads(sys.stdin.buffer.readline())
    try:data=convert(sys.stdin.buffer.read(67108865),args)
    except Exception as e:data=dict(error=str(e)[:340])
    print(json.dumps(data,allow_nan=False,separators=(',',':')))
