"""在新 Blender 工程里构建和查看。模型、控制参数和部位绑定保存在 .blend 中。"""
from __future__ import annotations

import json
from math import pi,radians,tan
from pathlib import Path
import bpy
from mathutils import Matrix,Vector
import numpy as np

from .kit import geometry,world
from .scene import cameras
from stage4_native import load_asset


GROUPS={'body':'01 · 房架和临水窗','front':'02 · 正门和临街窗','roof':'03 · 屋面与檐口',
        'porch':'04 · 雨棚','fitting':'05 · 悬挂灯具','sign':'06 · 立体茶招',
        'inside':'07 · 柜架、茶具和货物','floor':'08 · 楼板和拼缝',
        'light':'09 · 室内灯具','bank':'10 · 石岸与支撑','walk':'11 · 入店路线与木廊',
        'rail':'12 · 栏杆','tree':'13 · 手摆植物','life':'14 · 靠岸备货和花木',
        'pond':'15 · 装饰水面','manual':'16 · 手工追加'}
TITLES=dict(main='全貌',gate='正门',shore='临水侧',back='背面',inside='进店',look='窗边看水',
            out='室内回望',approach='栈道来路',plan='通道俯视',sign='茶招贴近')
LIT='取景和照明 · 本机'
MATS={};GEO={};NATIVE={}


def linear(code):
    def f(v):
        z=int(v,16)/255
        return z/12.92 if z<=.04045 else ((z+.055)/1.055)**2.4
    return tuple(f(code[j:j+2]) for j in (0,2,4))


def hexcolor(rgb):
    def f(v):
        if not -.00001<=v<=1.00001:raise ValueError('基础色超出标准色域')
        return round(255*(12.92*v if v<=.0031308 else 1.055*v**(1/2.4)-.055))
    return ''.join(f'{f(c):02X}' for c in rgb[:3])


def new_mat(r,*,shared=True):
    code=r['c']
    emission=r.get('emission',0)
    label=r['o'] if r['o'].startswith(('wall','front.wall','counter','roof.')) else r['g']
    key=(label,code,emission,r.get('water',False))
    if shared and key in MATS:
        try:
            m=MATS[key]
            if hexcolor(m.diffuse_color)==code and hexcolor(base_color(m))==code:return m
        except (ReferenceError,ValueError):pass
    m=bpy.data.materials.new(label+' · '+code)
    m.diffuse_color=(*linear(code),1.)
    m.use_nodes=True
    bs=next(n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    bs.inputs['Base Color'].default_value=m.diffuse_color
    bs.inputs['Roughness'].default_value=.608
    if code in ('E7AE57','ECB65F','E0A24E','E4B968','EFC47B'):
        bs.inputs['Metallic'].default_value=.46
        bs.inputs['Roughness'].default_value=.345
    if emission:
        bs.inputs['Emission Color'].default_value=m.diffuse_color
        bs.inputs['Emission Strength'].default_value=emission*2.35
    if r.get('water'):
        n=m.node_tree.nodes
        links=m.node_tree.links
        tex=n.new('ShaderNodeTexNoise')
        tex.location=(-760,-80)
        tex.inputs['Scale'].default_value=39.
        tex.inputs['Detail'].default_value=3.
        bump=n.new('ShaderNodeBump')
        bump.location=(-485,80)
        bump.inputs['Strength'].default_value=.36
        bump.inputs['Distance'].default_value=.066
        links.new(tex.outputs['Fac'],bump.inputs['Height'])
        links.new(bump.outputs[0],bs.inputs['Normal'])
        bs.inputs['Roughness'].default_value=.236
        bs.inputs['Metallic'].default_value=.135
    m['s4_swab']=code
    if shared:MATS[key]=m
    return m


def base_color(m):
    if not m or not m.node_tree:return m.diffuse_color if m else None
    nodes=[n for n in m.node_tree.nodes if n.type=='BSDF_PRINCIPLED']
    out=[n for n in m.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
    if (len(nodes)!=1 or nodes[0].inputs['Base Color'].is_linked or len(out)!=1
        or not out[0].inputs['Surface'].is_linked or out[0].inputs['Surface'].links[0].from_node!=nodes[0]
        or out[0].inputs['Displacement'].is_linked or out[0].inputs['Volume'].is_linked):
        raise ValueError('材质含贴图或复杂混色，须在副本按色界分面')
    if (m.diffuse_color[3]<.99999 or nodes[0].inputs['Alpha'].is_linked
            or nodes[0].inputs['Alpha'].default_value<.99999 or
            nodes[0].inputs['Transmission Weight'].is_linked or
            nodes[0].inputs['Transmission Weight'].default_value>.00001):
        raise ValueError('透射与透明度不能直接按实色近似，需先明确转换做法')
    node=nodes[0].inputs['Base Color'].default_value
    swab=m.get('s4_swab')
    a=hexcolor(node); b=hexcolor(m.diffuse_color)
    if swab and b!=a and b!=swab and a!=swab:raise ValueError('显示色与节点底色均被改动且不一致')
    return m.diffuse_color if swab and b!=swab and a==swab else node


def _native(code,*,fresh=False):
    if fresh:return load_asset(code)
    if code in NATIVE:
        try:
            if NATIVE[code].data:return NATIVE[code]
        except ReferenceError:pass
    for o in bpy.context.scene.objects:
        if o.get('s4_asset')==code and o.get('s4_master'):
            NATIVE[code]=o
            return o
    o=load_asset(code)
    NATIVE[code]=o
    return o


def make_obj(row,*,fresh=False):
    if row['k']=='native':
        src=_native(row['a'],fresh=fresh)
        ob=src if fresh else src.copy()
        ob.data=src.data
        for field in list(ob.keys()):
            if field.startswith('s4_'):del ob[field]
        ob['s4_asset']=row['a']
        ob.name=row['l']+' · '+row['i']
        # 实际贴图已在材质内。实体显示选取与实物接近的工作色。
        for mat in ob.data.materials:
            shade={20001199:'519367',20002359:'599C78',20002641:'E9AB55',20002525:'D5AA49',
                   20001699:'4B8185',20002001:'D4C198',20001093:'C38943'}.get(row['a'],'996E49')
            mat.diffuse_color=(*linear(shade),1.)
    else:
        verts,faces=geometry(row)
        # 生成时即为独立可改的网格。共享底色有独立引用，不让手改拓扑串到邻件。
        mesh=bpy.data.meshes.new(row['i'])
        mesh.from_pydata(verts,[],faces)
        mesh.update()
        if row['k']=='ball':
            for f in mesh.polygons:f.use_smooth=True
        if row['k']=='cyl':
            for f in mesh.polygons:f.use_smooth=abs(f.normal.z)<.3
        mesh.materials.append(new_mat(row))
        ob=bpy.data.objects.new(row['l']+' · '+row['i'],mesh)
    ob.matrix_world=Matrix(world(row).tolist())
    ob['s4_id']=row['i']
    ob['s4_owner']=row['o']
    ob['s4_lock']=','.join(row.get('lock',()))
    ob['s4_shape']=row['k']
    ob['s4_solid']=row['solid']
    ob['s4_label']=row['l']
    ob['s4_group']=row['g']
    if row.get('anchor'):ob['s4_anchor']=row['anchor']
    return ob


def collection(sc,key):
    name=GROUPS[key]
    c=sc.collection.children.get(name)
    if not c:
        c=bpy.data.collections.new(name)
        sc.collection.children.link(c)
    return c


def setup(sc,p):
    sc.unit_settings.system='METRIC'
    sc.unit_settings.length_unit='METERS'
    sc.render.engine='CYCLES'
    sc.render.resolution_x=1600
    sc.render.resolution_y=900
    sc.render.resolution_percentage=100
    sc.render.image_settings.file_format='PNG'
    sc.render.image_settings.color_mode='RGB'
    sc.render.filepath='//本地取景/'
    sc.cycles.samples=12
    sc.cycles.max_bounces=4
    sc.cycles.transparent_max_bounces=8
    sc.cycles.use_denoising=True
    sc.cycles.use_adaptive_sampling=True
    sc.cycles.adaptive_threshold=.06
    sc.view_settings.view_transform='AgX'
    sc.view_settings.look='AgX - Medium High Contrast'
    sc.view_settings.exposure=.12
    sc.world=bpy.data.worlds.new('临水天光')
    sc.world.use_nodes=True
    c=bpy.data.collections.new(LIT)
    sc.collection.children.link(c)
    c.hide_select=True
    for k,(eye,focus,angle) in cameras(p['code']).items():
        cam=bpy.data.cameras.new(TITLES[k])
        o=bpy.data.objects.new('镜头 · '+TITLES[k],cam)
        c.objects.link(o)
        o.location=eye
        o.rotation_euler=(Vector(focus)-Vector(eye)).to_track_quat('-Z','Y').to_euler()
        o['s4_cam']=k
        cam.sensor_fit='VERTICAL';cam.sensor_height=24
        cam.lens=12/tan(radians(angle)*.5)
        cam.clip_start=.024
        cam.clip_end=200.
        if k=='plan':
            cam.type='ORTHO';cam.ortho_scale=17.6
        if k=='main':sc.camera=o
        o.hide_set(True)
    def light(key,kind,xyz,power,color,size):
        lamp=bpy.data.lights.new(key,kind)
        o=bpy.data.objects.new('光源 · '+key,lamp);c.objects.link(o);o.location=xyz
        lamp.energy=power;lamp.color=color
        if kind=='SUN':
            o.rotation_euler=(Vector((0,0,0))-Vector(xyz)).to_track_quat('-Z','Y').to_euler()
            lamp.angle=.137
        elif kind=='AREA':
            lamp.shape='DISK';lamp.size=size
        else:lamp.shadow_soft_size=size
        o['s4_light']=key;o['s4_watts']=float(power);o.hide_set(True)
        return o
    light('岸上日照','SUN',(5,-6.9,9.4),3.32,(1.,.86,.657),.0)
    light('店内天光','AREA',(0,2.81,3.57),149,(1.,.838,.641),4.75)
    cx,cy=((-1.17,3.27) if p['code']=='A' else (-.75,4.4))
    for i,x in enumerate((cx-.744,cx+.744)):
        light('柜台'+str(i),'POINT',(x,cy,2.255),17,(1.,.528,.198),.21)
    lamp_x=2.77 if p['code']=='A' else 1.97
    for i,x in enumerate((-lamp_x,lamp_x)):
        light('檐灯'+str(i),'POINT',(x,-p['awning']-.124,2.11),7,(1.,.544,.196),.21)
    light('岸灯','POINT',(-5.483,-5.747+p['shore_shift'],1.999),18,(1.,.574,.218),.245)
    light('水上月色','AREA',(5.65,3.4,7.41),164,(.4,.733,1.),6.8)
    light('茶招侧光','SPOT',(-3.476,-3.21,3.72),24,(1.,.79,.415),.19).rotation_euler=(.458,0,.35)
    lighting(sc,False)


def lighting(sc,night):
    if 's4_state' in sc:
        from . import live
        st=live.state(sc);actual=live.rig(sc)
        if any(actual.get(k)!=v for k,v in st['rig_stock'].items() if k.startswith('光源.')):
            raise ValueError('原有灯光已被手调或共享，保留现场，未重置亮度')
    bg=next(n for n in sc.world.node_tree.nodes if n.type=='BACKGROUND')
    if 's4_state' in sc:
        rgb=(.20,.292,.59,1.) if sc['s4_night'] else (.73,.886,1.,1.)
        if (not np.allclose(tuple(bg.inputs[0].default_value),rgb,atol=1e-6) or
                abs(bg.inputs[1].default_value-(.35 if sc['s4_night'] else .83))>.000001 or
                bg.inputs[0].is_linked or bg.inputs[1].is_linked):
            raise ValueError('环境光已手改，未套用灯光预设')
    bg.inputs[0].default_value=(.20,.292,.59,1.) if night else (.73,.886,1.,1.)
    bg.inputs[1].default_value=.35 if night else .83
    for o in sc.objects:
        if 's4_light' not in o:continue
        if o['s4_light']=='水上月色':
            o.data.energy=o['s4_watts']*(2.76 if night else 0.)
        elif o['s4_light']=='岸灯':
            o.data.energy=o['s4_watts']*(11. if night else .15)
        else:o.data.energy=o['s4_watts']*({'SUN':.071,'AREA':.85,'SPOT':6.25,'POINT':6.5}[o.data.type] if night else 1.)
    sc['s4_night']=night
    if 's4_state' in sc:
        after=live.rig(sc)
        for k in st['rig_stock']:
            if k.startswith('光源.'):st['rig_stock'][k]=after[k]
        live.store(sc,st)


def focus(sc,key='main',active=None,*,setup=False):
    code=json.loads(sc['s4_state'])['p']['code']
    pos,tar,fov=cameras(code)[key]
    camera=sc['s4_rig']['机位.'+key]
    if camera.get('s4_cam')!=key or sum(o.get('s4_cam')==key for o in sc.objects)!=1:
        raise ValueError('机位绑定缺失或有同号副本。'+key)
    sc.camera=camera
    if active is not None:
        for ob in bpy.context.selected_objects:ob.select_set(False)
        active.select_set(True)
        bpy.context.view_layer.objects.active=active
    for area in bpy.context.screen.areas if bpy.context.screen else []:
        if area.type!='VIEW_3D':continue
        st=area.spaces.active
        if setup:
            st.show_region_ui=True
            st.show_region_toolbar=True
            st.overlay.show_floor=False
            st.overlay.show_axis_x=False
            st.overlay.show_axis_y=False
            st.overlay.show_cursor=False
            st.overlay.show_relationship_lines=False
            st.shading.type='SOLID'
            st.shading.light='STUDIO'
            st.shading.studio_light='paint.sl'
            st.shading.color_type='MATERIAL'
            st.shading.show_cavity=True
            st.shading.cavity_type='BOTH'
            st.shading.curvature_ridge_factor=.48
            st.shading.curvature_valley_factor=.69
            st.shading.show_specular_highlight=True
            st.shading.background_type='VIEWPORT'
            st.shading.background_color=(.15,.208,.234)
            st.clip_start=.019
        st.lens=43
        view=st.region_3d
        view.view_rotation=(Vector(tar)-Vector(pos)).to_track_quat('-Z','Y')
        view.view_location=tar
        view.view_perspective='ORTHO' if key=='plan' else 'PERSP'
        view.view_distance=(15.4 if key=='plan' else (Vector(pos)-Vector(tar)).length*43/(camera.data.lens*1.5)*.544)
        st.clip_start=.11 if key in ('main','shore','back','plan') else .019
        if key in ('main','back','shore'):
            region=next((r for r in area.regions if r.type=='WINDOW'),None)
            tall=max(1.,region.height/max(1,region.width)) if region else 1.
            view.view_distance*=1.39*tall
            if key=='main':view.view_location=(-.93,-.16,1.51)
        if key in ('inside','look','out','gate','sign','approach'):
            view.view_perspective='CAMERA'
            view.view_camera_zoom=6.
        area.tag_redraw()
    sc['s4_view']=key
