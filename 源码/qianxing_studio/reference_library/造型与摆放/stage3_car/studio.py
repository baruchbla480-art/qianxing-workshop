"""相同摄影棚、相同机位。所有灯光只用于本地看样。"""
from math import radians
import bpy
from mathutils import Vector
from .geom import finish

VIEWS={
    'front':((-6.71,-9.04,3.78),(0,0,.725),78.),
    'rear':((6.71,-9.04,3.78),(0,0,.725),78.),
    'side':((0.,-11.5,.83),(0,0,.83),78.),
    'nose':((-10.2,-.00,2.28),(0,0,.745),92.),
    'wheel':((-2.15,-3.18,1.17),(-1.24,-.78,.557),59.),
    'roof':((3.6,-5.,2.25),(.525,0,1.128),64.),
    'tail':((5.96,-3.62,1.99),(1.23,0,.806),68.),
    'window':((.2,-5.,1.19),(.35,0,1.15),57.),
}


def setup(sc):
    sc.unit_settings.system='METRIC'
    sc.unit_settings.length_unit='METERS'
    sc.render.engine='CYCLES'
    sc.render.image_settings.file_format='PNG'
    sc.render.image_settings.color_mode='RGB'
    sc.render.resolution_percentage=100
    sc.render.resolution_x=1600
    sc.render.resolution_y=900
    sc.cycles.samples=24
    sc.cycles.max_bounces=6
    sc.cycles.transparent_max_bounces=8
    sc.cycles.use_denoising=True
    sc.cycles.use_adaptive_sampling=True
    sc.cycles.adaptive_threshold=.033
    sc.render.film_transparent=False
    sc.view_settings.view_transform='AgX'
    sc.view_settings.look='AgX - Medium High Contrast'
    sc.view_settings.exposure=-.34
    world=bpy.data.worlds.new('棚拍 · 柔光')
    world.use_nodes=True
    bg=next(n for n in world.node_tree.nodes if n.type=='BACKGROUND')
    bg.inputs[0].default_value=(.65,.737,.82,1)
    bg.inputs[1].default_value=.51
    sc.world=world
    c=bpy.data.collections.new('08   摄影棚 · 不进千星')
    sc.collection.children.link(c)
    c.hide_select=True
    ground=bpy.data.meshes.new('棚拍地面')
    ground.from_pydata([(-160,-160,-.003),(160,-160,-.003),(160,160,-.003),(-160,160,-.003)],[],[(0,1,2,3)])
    floor=bpy.data.objects.new('地台',ground)
    ground.materials.append(finish('地面 · 暖灰','B4B7B6',0,.59))
    c.objects.link(floor)
    floor.hide_set(True)
    for name,p,t,power,w,h,col in [
        ('顶面柔光',(.45,1.49,5.62),(.1,0,.4),645,5.3,2.5,(.93,.964,1.)),
        ('主灯',(-3.45,-4.81,5.37),(-.5,0,.8),595,4.69,3.4,(1.,.904,.79)),
        ('后侧轮廓灯',(3.52,2.65,3.39),(1,0,.9),555,4.,1.27,(1.,.869,.671)),
        ('前舱挑光',(-3.78,2.84,2.58),(-1.,0,.74),432,3.49,1.37,(.83,.919,1.)),
        ('腰线反光卡',(.44,-4.51,2.83),(.24,0,1.),150,5.4,.52,(.847,.956,1.))]:
        light=bpy.data.lights.new(name,'AREA')
        light.energy=power
        light.shape='RECTANGLE'
        light.size,light.size_y=w,h
        light.color=col
        o=bpy.data.objects.new(name,light)
        c.objects.link(o)
        o.location=p
        o.rotation_euler=(Vector(t)-Vector(p)).to_track_quat('-Z','Y').to_euler()
        o.hide_set(True)
    for key,(pos,target,lens) in VIEWS.items():
        cam=bpy.data.cameras.new('固定 · '+key)
        o=bpy.data.objects.new('机位 · '+key,cam)
        c.objects.link(o)
        o.location=pos
        o.rotation_euler=(Vector(target)-Vector(pos)).to_track_quat('-Z','Y').to_euler()
        o['s3_view']=key
        cam.lens=lens
        cam.clip_start=.02
        cam.clip_end=300.
        if key=='side':
            cam.type='ORTHO'
            cam.ortho_scale=5.31
        if key=='front': sc.camera=o
        o.hide_set(True)
    bpy.context.view_layer.update()


def viewport(sc,active=None,view='front'):
    pos,target,lens=VIEWS[view]
    if active is not None:
        for o in bpy.context.selected_objects: o.select_set(False)
        active.select_set(True)
        bpy.context.view_layer.objects.active=active
    for a in bpy.context.screen.areas:
        if a.type!='VIEW_3D': continue
        s=a.spaces.active
        s.show_region_ui=True
        s.show_region_toolbar=False
        s.overlay.show_overlays=False
        s.shading.type='SOLID'
        s.shading.light='STUDIO'
        s.shading.studio_light='paint.sl'
        s.shading.color_type='MATERIAL'
        s.shading.show_cavity=True
        s.shading.cavity_type='BOTH'
        s.shading.curvature_ridge_factor=.64
        s.shading.curvature_valley_factor=.72
        s.shading.show_specular_highlight=True
        s.shading.background_type='VIEWPORT'
        s.shading.background_color=(.084,.101,.119)
        s.lens=58.
        rv=s.region_3d
        rv.view_distance=5.82 if view in ('front','rear','side') else 3.58
        rv.view_rotation=(Vector(target)-Vector(pos)).to_track_quat('-Z','Y')
        rv.view_location=target
        rv.view_perspective='ORTHO' if view=='side' else 'PERSP'


def render(sc,path,view='front',size=1600,samples=20,clay=False):
    sc.camera=next(o for o in sc.objects if o.get('s3_view')==view)
    sc.render.resolution_x=size
    sc.render.resolution_y=round(size*9/16)
    sc.cycles.samples=samples
    try:
        pr=bpy.context.preferences.addons['cycles'].preferences
        pr.compute_device_type='OPTIX'
        devices=pr.get_devices_for_type('OPTIX')
        for dev in devices: dev.use=dev.type=='OPTIX'
        if any(d.use for d in devices): sc.cycles.device='GPU'
    except Exception as exc:
        print('改用 CPU 渲染',str(exc))
    changed=[]
    if clay:
        mat=finish('灰模 · 石膏','BBBBB8',.03,.43)
        for o in sc.objects:
            if o.get('s3_part') and o.get('s3_finish')!='glass' and o.material_slots:
                changed.append((o,o.material_slots[0].material))
                o.material_slots[0].material=mat
    try:
        sc.render.filepath=str(path)
        bpy.ops.render.render(write_still=True)
    finally:
        for o,m in changed: o.material_slots[0].material=m
