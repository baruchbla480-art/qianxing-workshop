"""隔离物理提案的单件抓拖。仅在任务自己的工作目录交换目标与反馈。"""
import json,time,os
from pathlib import Path
import bpy
from mathutils import Vector
from ..config import WORK,atomic_write
from .emitter import _xyz


def control(job,doc,r):
    key=r['grab']
    opt=job['_physics']['options']
    if (doc.revision!=job['revision'] or r.get('revision',doc.revision)!=doc.revision or
        key!=opt.get('grab') or key not in job['_physics']['ids']):
        raise ValueError('抓拖对象不在本轮活动范围或稿件已变化')
    if job.get('released'):raise ValueError('本次已放手，请重新试排')
    dst=job['_folder']
    if dst.resolve()!=WORK/'后台任务'/str(os.getpid())/job['job']:raise ValueError('下落目录不符')
    target=r.get('target')
    if target is not None:_xyz(target)
    if target is None and not r.get('release'):raise ValueError('需要抓拖位置或放手')
    if target is None:target=job.get('target')
    packet=dict(target=target,release=r.get('release',False),id=key)
    atomic_write(dst/'抓拖.json',json.dumps(packet,allow_nan=False).encode(),replace=True)
    job.update(target=target,released=packet['release'])


class Handle:
    def __init__(self,cfg,objects,moving):
        self.key=key=cfg['grab']
        if Path.cwd().resolve()!=WORK or not (WORK/'任务.json').is_file():raise ValueError('抓拖只在独立下落任务中可用')
        self.obj=objects[key]
        self.obj.rigid_body.kinematic=True
        self.obj.location=moving[key].start
        self.events=[]
        self.active=True
        self.release_after=None

    def step(self,frame):
        if not self.active:return
        if self.release_after and frame>=self.release_after:
            self.obj.rigid_body.kinematic=False
            self.active=False
            self.events.append(dict(frame=frame,released=True))
            return
        time.sleep(1/30)
        file=WORK/'抓拖.json'
        if not file.exists():return
        data=json.loads(file.read_bytes())
        if data['id']!=self.key:raise ValueError('抓拖目标改变')
        if data['target'] is not None:
            _xyz(data['target'])
            self.obj.location=data['target']
            if not self.events or self.events[-1]['target']!=data['target']:
                self.events.append(dict(frame=frame,target=data['target']))
        if data['release'] and self.release_after is None:self.release_after=frame+3


class QX_OT_grab(bpy.types.Operator):
    bl_idname='qx.grab_drop'
    bl_label='抓拖活动件'
    bl_description='移动鼠标拖动临时刚体，滚轮升降，左键放手，右键或 Esc 取消整次下落'

    def invoke(self,context,event):
        from ..bridge import jobs
        ob=context.active_object
        if not ob or not ob.select_get() or not ob.get('qx_id'):
            self.report({'ERROR'},'先选中要抓起的活动件')
            return {'CANCELLED'}
        self.key=ob['qx_id']
        self.area=context.area
        self.region=next(r for r in context.area.regions if r.type=='WINDOW')
        self.rv=context.space_data.region_3d
        self.pos=ob.matrix_world.translation.copy()
        self.base=self.pos.copy()
        self.corners=[ob.matrix_world@Vector(x)-self.pos for x in ob.bound_box]
        if bpy.ops.qx.asset_layout(grab=self.key)!={'FINISHED'}:return {'CANCELLED'}
        job=next((j for j in jobs.recent() if j.get('kind')=='physics' and j['state']=='running'),None)
        if not job:return {'CANCELLED'}
        self.job=job['job']
        self.h=bpy.types.SpaceView3D.draw_handler_add(self.draw_ghost,(),'WINDOW','POST_VIEW')
        self.timer=context.window_manager.event_timer_add(.12,window=context.window)
        context.window_manager.modal_handler_add(self)
        self.last=0.
        return {'RUNNING_MODAL'}

    def draw_ghost(self):
        if bpy.context.region!=self.region:return
        import gpu
        from gpu_extras.batch import batch_for_shader
        shader=gpu.shader.from_builtin('UNIFORM_COLOR')
        edges=[(i,(i//4)*4+(i+1)%4) for i in range(8)]+[(i,i+4) for i in range(4)]
        batch=batch_for_shader(shader,'LINES',{'pos':[self.pos+x for x in self.corners]},indices=edges)
        shader.bind();shader.uniform_float('color',(1,.65,.12,1));batch.draw(shader)

    def modal(self,context,event):
        from .. import command
        from bpy_extras.view3d_utils import region_2d_to_location_3d
        try:
            if event.type in ('ESC','RIGHTMOUSE'):
                command(dict(cmd='job_cancel',job=self.job))
            elif event.type=='LEFTMOUSE' and event.value=='PRESS':
                command(dict(cmd='job_pause',paused=False,job=self.job,grab=self.key,target=list(self.pos),release=True))
                self.cancel(context)
                return {'FINISHED'}
            elif event.type=='TIMER':
                if command(dict(cmd='job_status',job=self.job))['state']=='running':return {'RUNNING_MODAL'}
            elif event.type in ('MOUSEMOVE','WHEELUPMOUSE','WHEELDOWNMOUSE'):
                if event.type=='MOUSEMOVE':
                    xy=(event.mouse_x-self.region.x,event.mouse_y-self.region.y)
                    if 0<=xy[0]<self.region.width and 0<=xy[1]<self.region.height:
                        self.pos=region_2d_to_location_3d(self.region,self.rv,xy,self.base)
                else:
                    dz=.1 if event.type=='WHEELUPMOUSE' else -.1
                    self.base.z+=dz;self.pos.z+=dz
                if time.monotonic()-self.last>.033:
                    command(dict(cmd='job_pause',paused=False,job=self.job,grab=self.key,target=list(self.pos)))
                    self.last=time.monotonic()
                self.area.tag_redraw()
                return {'RUNNING_MODAL'}
            else:return {'RUNNING_MODAL'}
        except Exception as exc:self.report({'ERROR'},str(exc))
        self.cancel(context)
        return {'CANCELLED'}

    def cancel(self,context):
        bpy.types.SpaceView3D.draw_handler_remove(self.h,'WINDOW')
        context.window_manager.event_timer_remove(self.timer)
        self.area.tag_redraw()
