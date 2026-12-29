"""fSpy-Blender eec40b085, Per Gantelius, GPL-3.0-or-later, see licenses/fSpy-Blender.txt.
Adaptation of fspy.py and addon.py with the previous import_fspy_bytes JSON route.
Use equivalent horizontal sensor parameters without altering the author's unit system or camera.
"""
import math, json, struct, hashlib
import numpy as np
from ..config import WORK,checked_path,atomic_write

def decode(data):
    if data.lstrip().startswith(b'{'):
        state=json.loads(data.decode('utf8'))
        image=None
    else:
        if len(data)<16:raise ValueError('fSpy 文件头不完整')
        magic,version,size,length=struct.unpack_from('<4I',data)
        if magic!=2037412710 or version!=1:raise ValueError('不是支持的 fSpy 版本 1 工程')
        if size+length+16!=len(data) or not length:raise ValueError('fSpy 工程图像缺失或长度不一致')
        state=json.loads(data[16:16+size].decode('utf8'))
        image=data[16+size:]
    if not isinstance(state,dict):raise ValueError('缺少 fSpy 工程参数')
    cp=state.get('cameraParameters',state)
    if not isinstance(cp,dict):raise ValueError('fSpy 还没有解出机位')
    try:
        width,height=cp['imageWidth'],cp['imageHeight']
        focal=float(cp['horizontalFieldOfView'])
        pp=cp.get('principalPoint',{'x':0,'y':0})
        x,y=float(pp['x']),float(pp['y'])
        m=np.asarray(cp['cameraTransform']['rows'],float)
        unit=state.get('calibrationSettingsBase',{}).get('referenceDistanceUnit')
    except (KeyError,TypeError,ValueError,AttributeError) as e:raise ValueError('fSpy 缺少有效的相机参数') from e
    if (any(type(i)!=int or not 1<=i<=1000000 for i in (width,height)) or m.shape!=(4,4)
         or not np.isfinite(m).all() or not np.allclose(m[3],[0,0,0,1],atol=1e-7)
         or not all(math.isfinite(i) for i in (x,y,focal)) or not 0<focal<math.pi):
        raise ValueError('请核对 fSpy 变换矩阵、视场角、主点和原图尺寸')
    rot=m[:3,:3]
    if not np.allclose(rot.T@rot,np.eye(3),atol=1.e-5) or np.linalg.det(rot)<0:
        raise ValueError('fSpy 相机朝向必须为正交右手系')
    # AUTO sensor uses the larger resolution. The workshop uses a horizontal 36 mm sensor.
    factor=max(1.,height/width)
    lens=18/math.tan(focal/2)*factor
    if not 1<=lens<=5000:raise ValueError('fSpy 等效镜头超出 1 至 5000 毫米')
    scale={'Meters':1.,'Millimeters':.001,'Centimeters':.01,'Kilometers':1000.,
           'Inches':.0254,'Feet':.3048,'Miles':1609.344,'None':1.,None:1.}
    if unit not in scale:raise ValueError('无法识别 fSpy 参考距离单位')
    size=min(4096,round(4096*width/height),max(256,width))
    if size<256 or round(size*height/width)<4:raise ValueError('参考图长宽比超出拍摄范围')
    camera=dict(location=m[:3,3].tolist(),rotation_matrix=rot.tolist(),width=size,height=round(size*height/width),
                lens=lens,shift_x=-.5*x*factor,shift_y=-.5*y*factor)
    return camera,image,unit,scale[unit],[width,height]

def read(file):
    import bpy
    path=checked_path(file,{'.fspy','.json'})
    if path.stat().st_size>256*1024*1024:raise ValueError('fSpy 工程超过 256 MiB')
    camera,image,unit,scale,size=decode(path.read_bytes())
    camera['location']=[v*scale/bpy.context.scene.unit_settings.scale_length for v in camera['location']]
    result=dict(camera=camera,ok=True,file=str(path),image_size=size,unit=unit,project_type='fSpy',
                note='已载入 fSpy 机位和主点偏移，沿用当前稿件单位。请按图核对。')
    if image:
        ext=next((k for head,k in ((b'\x89PNG\r\n\x1a\n','.png'),(b'\xff\xd8\xff','.jpg')) if image.startswith(head)),None)
        if not ext:raise ValueError('需要内嵌 PNG 或 JPEG 参考图的 fSpy 文件')
        p=checked_path(WORK/'看图'/'fSpy'/(hashlib.sha256(image).hexdigest()+ext),{ext},write=True)
        if not p.exists():atomic_write(p,image)
        if p.read_bytes()!=image:raise ValueError('工作区的 fSpy 参考图已被替换')
        im=bpy.data.images.load(str(p),check_existing=False)
        try:
            if list(im.size)!=size:raise ValueError('fSpy 内嵌图无法解码或与原尺寸不符')
        finally:bpy.data.images.remove(im)
        result['reference']=str(p)
    return result
