"""从隔离后台进程拍固定机位。视图和显隐不回写工程。"""
from pathlib import Path
import math
import bpy
from . import live,studio
from .safe import check_path,write_new,digest,DRAFT,OUT


def render(sc,conf):
    if not bpy.app.background:raise ValueError('只用新建的后台进程取景')
    dest=check_path(conf['directory'],new=True,roots=(DRAFT,OUT/'小店'))
    w=conf['width'];samples=conf['samples'];night=conf.get('night',False)
    keys=conf['views']
    if not (type(w)==type(samples)==int and 480<=w<=4096 and 1<=samples<=1024):
        raise ValueError('画幅应为 480 到 4096 像素，采样 1 到 1024 次')
    if not keys or set(keys)-studio.TITLES.keys() or len(keys)!=len(set(keys)):
        raise ValueError('请从十个机位中选择不重复的画面')
    guard=conf['guard'];live.check_source(guard)
    snap=live.snapshot(sc)
    cams={o['s4_cam']:o for o in sc.objects if 's4_cam' in o and o.type=='CAMERA'}
    if not set(keys)<=cams.keys():raise ValueError('活稿中缺少所选的取景机位')
    dest.mkdir(parents=True)
    sc.render.engine='CYCLES'
    sc.render.threads_mode='FIXED'
    sc.render.threads=2
    sc.render.use_compositing=False
    sc.render.use_sequencer=False
    sc.render.use_persistent_data=False
    sc.render.image_settings.file_format='PNG'
    sc.render.image_settings.color_mode='RGB'
    sc.cycles.device='CPU'
    sc.cycles.samples=samples
    sc.cycles.adaptive_threshold=.045
    sc.cycles.use_denoising=True
    sc.cycles.seed=34
    sc.render.resolution_x=w;sc.render.resolution_y=h=round(w*9/16)
    sc.render.resolution_percentage=100
    studio.lighting(sc,night)
    prev={o:o.hide_render for o in sc.objects if o.get('s4_group')=='roof'}
    result=[]
    try:
        for key in keys:
            sc.camera=c=cams[key]
            for ob,hidden in prev.items():ob.hide_render=hidden or key=='plan'
            target=check_path(dest/(studio.TITLES[key]+'.png'),new=True)
            sc.render.filepath=str(target)
            live.check_source(guard)
            bpy.context.view_layer.update()
            if bpy.ops.render.render(write_still=True)!={'FINISHED'}:raise RuntimeError('取景中止')
            data=check_path(target,file=True).read_bytes()
            if data[:8]!=b'\x89PNG\r\n\x1a\n':raise ValueError('渲染图不完整')
            result.append(dict(view=key,sha256=digest(data),path=str(target),camera=live.matrix_list(c.matrix_world),
                     lens=c.data.lens,sensor_height=c.data.sensor_height,projection=c.data.type,
                     vertical=math.degrees(2*math.atan(c.data.sensor_height/(2*c.data.lens))),
                     exposure=sc.view_settings.exposure,size=[w,h],night=night,hide_roof=key=='plan',
                     samples=samples,version=snap['version'],blend_sha256=guard[1],in_game_verified=False))
        live.check_source(guard)
        write_new(dest/'机位.json',result)
        return result
    finally:
        for o,v in prev.items():o.hide_render=v
