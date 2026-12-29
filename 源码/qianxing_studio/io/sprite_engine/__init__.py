import base64,hashlib,json,os,subprocess,sys
from pathlib import Path
import bpy
from bpy.props import StringProperty,IntProperty,FloatProperty,BoolProperty
from bpy_extras.io_utils import ImportHelper
HERE=Path(__file__).resolve().parent

def workshop():
    return sys.modules[__package__.rsplit('.',2)[0]]

def prepare(q,path,params,*,inline=False):
    from importlib import import_module
    cfg=import_module(q.__name__+'.config')
    source=cfg.checked_path(path,{'.gif','.png','.webp'})
    if source.stat().st_size>67108864:raise ValueError('原图超过 64 MiB')
    raw=source.read_bytes()
    configured=os.environ.get('QIANXING_RASTER_PYTHON') or os.environ.get('QIANXING_OPENCV_PYTHON')
    exe=Path(configured or r'E:\AI\开发环境\Python\python.exe')
    if not exe.is_absolute() or exe.anchor.startswith('\\') or exe.name.lower()!='python.exe' or not exe.is_file() or exe.resolve().is_relative_to(cfg.ROOT):
        raise ValueError('需要独立本机 Python，请检查 QIANXING_RASTER_PYTHON')
    node=import_module(q.__name__+'.protocol.verifier').discover_node_exe()
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','LOCALAPPDATA','APPDATA','HOME'}}
    env['QIANXING_NODE']=str(node or '')
    params=dict(params,inline=inline)
    result=subprocess.run([str(exe),'-B','-I','-S','-X','utf8',str(HERE/'解帧.py')],cwd=HERE,env=env,
        input=json.dumps(params,allow_nan=False).encode()+b'\n'+raw,capture_output=True,timeout=120,
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:raise ValueError('本机 Pillow 解帧未完成 '+result.stderr.decode('utf8','replace')[-220:])
    data=json.loads(result.stdout)
    if 'error' in data:raise ValueError(data['error'])
    if hashlib.sha256(source.read_bytes()).hexdigest()!=data['source_sha256']:raise ValueError('处理时原图被改动')
    if inline:return data
    folder=cfg.WORK/'看图/图案帧'
    def save(name,blob):
        target=cfg.checked_path(folder/name,{'.png','.json','.html'},write=True)
        if target.is_file() and target.read_bytes()==blob:return target
        target=cfg.available(target)
        cfg.atomic_write(target,blob,replace=False)
        return target
    key=data['key']
    png=data.pop('png')
    data['path']=str(save(key+'.png',base64.b64decode(png,validate=True)))
    page=(HERE/'播放.html').read_text('utf8').replace('@@PNG@@',png).replace('@@PLAN@@',json.dumps(data['params'],ensure_ascii=True))
    data['preview']=str(save(key+'.html',page.encode('utf8')))
    data['receipt']=str(save(key+'.json',json.dumps(data,ensure_ascii=False,indent=2).encode('utf8')))
    return data

class QX_OT_frame_import(bpy.types.Operator,ImportHelper):
    bl_idname='qx.import_sprite_sheet'
    bl_label='千星工坊 · 导入 GIF 或帧图'
    bl_options={'REGISTER','UNDO'}
    filename_ext=''
    filter_glob:StringProperty(default='*.gif;*.png;*.webp',options={'HIDDEN'})
    cols:IntProperty(name='列数',default=1,min=1,max=512)
    rows:IntProperty(name='行数',default=1,min=1,max=512)
    count:IntProperty(name='总帧数（0 全部）',min=0,max=512)
    x:IntProperty(name='左起点',min=0)
    y:IntProperty(name='上起点',min=0)
    width:IntProperty(name='帧宽（0 均分）',min=0)
    height:IntProperty(name='帧高（0 均分）',min=0)
    dx:IntProperty(name='列间距',min=0)
    dy:IntProperty(name='行间距',min=0)
    fps:FloatProperty(name='静图帧率',default=10,min=1,max=1000)
    tolerance:IntProperty(name='合色容差（0 关闭）',min=0,max=441)
    grid:IntProperty(name='还原像素（0 关、1 自动）',min=0,max=2048)
    manual:BoolProperty(name='同步支点')
    px:FloatProperty(name='支点 X')
    py:FloatProperty(name='支点 Y')
    def draw(self,context):
        if not self.filepath.lower().endswith('.gif'):
            for k in ('cols','rows','count','x','y','width','height','dx','dy','fps'):self.layout.prop(self,k)
        for k in ('grid','tolerance','manual'):self.layout.prop(self,k)
        if self.manual:
            for k in ('px','py'):self.layout.prop(self,k)
    def execute(self,context):
        try:
            q=workshop()
            p=context.scene.qx
            sheet={k:getattr(self,k) for k in ('cols','rows','count','x','y','width','height','dx','dy')}
            if self.filepath.lower().endswith('.gif') or sheet==dict(cols=1,rows=1,count=0,x=0,y=0,width=0,height=0,dx=0,dy=0):sheet={}
            opts=dict(fps=self.fps,grid=self.grid,tolerance=self.tolerance,sheet=sheet)
            if self.manual:opts['pivot']=[self.px,self.py]
            data=prepare(q,bpy.path.abspath(self.filepath),opts)
            if p.sprite_data:
                context.scene['qx_previous_sprite_data']=p.sprite_data
            q.command(dict(cmd='texture_register',key=data['key'],path=data['path']))
            p.sprite_data=json.dumps(data['params'],ensure_ascii=False,separators=(',',':'))
            context.scene['qx_sprite_receipt']=data['receipt']
            p.page='EXPORT'
            note='已登记 %d 帧。动画与文件工具中可试算。'%len(data['params']['frames'])
            if data['source_loop'] not in (None,0):note+='有限重复次数请按动作表调整。'
            self.report({'INFO'},note)
            return {'FINISHED'}
        except Exception as e:
            self.report({'ERROR'},str(e))
            return {'CANCELLED'}

