"""精灵导出请求。独立于 Blender，供外部工具读取。"""
def array(item,lo=1,hi=512,desc=''):
    return dict(type='array',items=item,minItems=lo,maxItems=hi,description=desc)
B=dict(type='boolean')
T=dict(type='string',minLength=1,maxLength=60)
N=dict(type='number')
I=dict(type='integer',minimum=0)
frame=dict(type='object',additionalProperties=False,required=['key'],properties=dict(
    key=dict(T,description='项目内已登记的原图键名'),
    crop=array(I,4,4,'从左上角起的 x、y、宽、高，单位像素'),
    pivot=array(N,2,2,'裁后帧左上角起的支点像素 x、y，省略为下边中点')))
clip=dict(type='object',additionalProperties=False,required=['name','frames'],properties=dict(
    name=T,frames=array(I,1,4096,'从0起算的帧索引，可重复使用'),
    fps=dict(N,minimum=1/3600,maximum=1000),seconds=dict(N,minimum=.001,maximum=3600),
    loop=dict(B,description='默认循环，关闭只播一次。fps 和 seconds 每帧秒数只给一种，省略按每秒10帧')))
PARAMS=dict(name=T,frames=array(frame),animations=array(clip,1,128),starting=T,
    pixel_size=dict(N,minimum=.01,maximum=5,description='每像素米数，默认 0.05'),
    thickness=dict(N,minimum=.05,maximum=5,description='基础厚度米数，默认 0.1'),
    alpha_cutoff=dict(N,minimum=0,maximum=1),overdraw=B,collision=B,
    auto_assemble=dict(B,description='只供单动作单帧使用'),
    write=dict(B,description='默认仅试算。显式 true 才另存不覆盖的 GIA'))
PARAMS['frame_source']=dict(type='object',additionalProperties=False,required=['path'],properties=dict(
    path=dict(type='string',description='工坊内 GIF、PNG 或 WebP 副本。不要同时给 frames'),
    sheet=dict(type='object',additionalProperties=False,properties={k:I for k in ('rows','cols','count','x','y','width','height','dx','dy')}),
    grid=dict(I,maximum=2048),tolerance=dict(I,maximum=441),fps=dict(N,minimum=1,maximum=1000),pivot=array(N,2,2)))
REQUIRED=[]
RESULT='传 frames 或 frame_source 其中一项。按登记原图或本机帧图裁切和挤出。单帧静态或跟随组装，多动作或多帧带控制图。返回 frames、animations、starting、count 和 readback，另存时返回 path。原库6.7格式，只核对文件。'
