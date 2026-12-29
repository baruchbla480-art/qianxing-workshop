"""带真实场景光的临时摄影棚。纳西妲 59216889c06b genshinSky.ts，GPL-3.0。
原文件生成颜色和云噪声，天空片元逐项移到 Blender 的线性 HDR 环境。
环境曲线和灯具的实际明暗尚未在游戏里校准。银河与两个预设之间的时间插值为工坊预览。
"""
import math
import json
import hashlib
from pathlib import Path
from functools import lru_cache
import numpy as np
from mathutils import Euler,Vector
import bpy

from ..project import scene_lights,live
from ..project.colors import rgba
from ..protocol import native_to_blender_pos

FOLDER=Path(__file__).parent/'sky'


@lru_cache(maxsize=1)
def tables():
    meta=json.loads((FOLDER/'looks.json').read_text(encoding='utf8'))
    data=(FOLDER/'cloud.rgba').read_bytes()
    if hashlib.sha256(data).hexdigest()!=meta['cloud'] or hashlib.sha256((FOLDER/'genshinSky.ts').read_bytes()).hexdigest()!=meta['source']:
        raise ValueError('天空数据和光照预设版本不一致，请重新生成')
    noise=np.frombuffer(data,dtype=np.uint8).reshape(meta['height'],meta['width'],4)
    return meta['linear'],(noise[:,:,0].astype(float)*.82+noise[:,:,1].astype(float)*.18)/255.


def time_look(hour,preset=None):
    looks,_=tables()
    if preset:
        result={k:(np.array(v) if isinstance(v,list) else v) for k,v in looks[preset].items()}
    else:
        clock=((0,'night'),(5,'night'),(6,'sunset'),(9,'daylight'),(15,'daylight'),(18,'sunset'),(20,'night'),(24,'night'))
        h=float(hour)%24
        pair=next(((a,p),(b,q)) for (a,p),(b,q) in zip(clock,clock[1:]) if a<=h<=b)
        (a,p),(b,q)=pair
        f=(h-a)/(b-a)
        f=f*f*(3-2*f)
        result={k:np.asarray(v)*(1-f)+np.asarray(looks[q][k])*f for k,v in looks[p].items()}
        if h<9:
            result['direction'][0]=abs(result['direction'][0])
    x,y,z=result['direction']
    d=np.asarray([x,-z,y],float)
    result['direction']=d/np.linalg.norm(d)
    return result


def custom_look(hour,preset,env):
    look=time_look(hour,preset)
    curve=env.get('_curve') if not preset else None
    if curve:
        tint=np.array([curve['tint'][0],1.,curve['tint'][1]])
        for key in ('zenith','horizon','skyFill','cloudShade','cloudLit'):look[key]=look[key]*tint
        for key in ('sun','sunGlow'):look[key]=look[key]*curve['direct']
        look['cloudCover']=.78-.52*curve['cloud']
        dusk=env.get('_street_dusk',0.)
        if dusk:
            # 屋顶和远山接冷色天光，太阳保留傍晚的暖色，不把两种光一起染成紫灰。
            look['sun']=mix(look['sun'],np.array([1.,.685,.37])*curve['direct'],dusk)
            look['skyFill']=mix(look['skyFill'],np.array([.38,.51,.78]),dusk)
            look['sunGlow']=mix(look['sunGlow'],np.array([1.,.36,.12])*curve['direct'],dusk)
    return look


def smooth(a,b,x):
    t=np.clip((x-a)/(b-a),0.,1.)
    return t*t*(3.-2.*t)


def mix(a,b,t):
    return a+(b-a)*np.asarray(t)[...,None]


def cloud(uv):
    _,noise=tables()
    # 周期边缘和贴图像素中心遵循原来的 RepeatWrapping 与双线性采样。
    p=uv*np.asarray(noise.shape[::-1])-.5
    k=np.floor(p).astype(np.int32)
    t=p-k
    i,j=k[...,0],k[...,1]
    a,b=t[...,0],t[...,1]
    H,W=noise.shape
    return ((1-a)*noise[j%H,i%W]+a*noise[j%H,(i+1)%W])*(1-b)+(
           (1-a)*noise[(j+1)%H,i%W]+a*noise[(j+1)%H,(i+1)%W])*b


def _street_sky(hy,forward,look,env,time):
    """璃月街景的山脊上留一带橙霞。越过薄云往上看时，天色逐渐转蓝。"""
    haze=np.exp(-np.maximum(hy-.155,0.)*5.)
    sky=mix(np.array([.022,.055,.16]),np.array([.25,.198,.47]),haze)
    afterglow=np.exp(-((hy-.052)/.082)**2)
    sky+=afterglow[...,None]*np.array([1.44,.19,-.33])
    if env.get('clouds',True):
        # 复用原云图。远处的云受透视压缩，叠两层细节让横向云带在山口处错开。
        uv=forward/(hy[...,None]+.18)*np.array([.22,.69])+time*np.array([.0014,.0005])
        n=cloud(uv)*.58+cloud(uv*2.19+.37)*.28+cloud(uv*4.43-.14)*.14
        density=smooth(look['cloudCover']-.046,look['cloudCover']+.092,n)
        amount=density*smooth(.52,.165,hy)*env.get('cloud_intensity',1.)
        lit=mix(np.array([2.08,.48,.19]),np.array([.87,.29,.34]),smooth(.09,.32,hy))
        sky=mix(sky,lit,amount)
    return sky


def shade(d,look,env,time=0.):
    y=d[...,2];hy=np.maximum(y,0.)
    forward=np.stack([d[...,0],-d[...,1]],axis=-1)
    light=look['direction']
    s=d@light
    dot=np.maximum(s,0.)
    up=np.clip(y,0.,1.)**.42
    col=mix(look['horizon'],look['zenith'],smooth(0.,1.,up))
    col=mix(col,look['horizon']*1.08,np.exp(-abs(y)*22.)*.6)
    col=mix(col,look['ground'],smooth(0.,.35,-y))
    glow=(dot**5*.32+dot**42*.55)*(1.-.55*np.clip(y,0.,1.))
    col+=look['sunGlow']*glow[...,None]
    stars=look['stars'] if 'stars' not in env else (2.*env.get('star_intensity',.5) if env['stars'] else 0.)
    if stars>0:
        freq=160.*math.sqrt(max(0.,env.get('star_density',100.))/100.)
        cell=forward/(hy[...,None]+.35)*freq
        p=(np.floor(cell)*np.array([123.34,456.21]))%1.
        p+=np.sum(p*(p+45.32),axis=-1)[...,None]
        h=p[...,0]*p[...,1]%1.
        f=cell%1.-.5
        v=(h>=.985)*smooth(.32,0.,np.linalg.norm(f,axis=-1))*(.6+.4*np.sin(time*2.+h*40.))
        col+=np.array([.80,.86,1.])*(v*stars*smooth(.02,.25,y)*1.6)[...,None]
    if env.get('milky_way'):
        dust=cloud(forward*.75+np.array([.34,.17]))
        band=(d@np.array([.22,.89,-.39]))+.055*np.sin(d[...,0]*5.)
        stripe=np.exp(-band**2*64.)*smooth(.015,.42,y)*smooth(.16,.74,dust)
        col+=np.asarray([.17,.13,.3])*(stripe*env.get('milky_intensity',.5))[...,None]
    r=look['sunSize']
    disc=smooth(math.cos(r*1.15),math.cos(r*.85),s)
    col+=look['sun']*(disc*(2.5 if stars>0 else 18.))[...,None]
    if env.get('clouds',True) and y.max()>-.02:
        uv=forward/(hy[...,None]+.16)*.18+time*np.array([.0014,.0005])
        n=cloud(uv)
        cover=look['cloudCover']-.06+.18*smooth(.04,.6,hy)
        dens=smooth(cover,cover+.055,n)
        toSun=np.asarray([light[0],-light[1]])+1e-4
        occl=cloud(uv+toSun/np.linalg.norm(toSun)*.045)
        lit=smooth(-.05,.06,n-occl+.03)
        clouds=mix(look['cloudShade'],look['cloudLit'],lit)
        edge=smooth(cover+.055,cover,n)*dens
        clouds+=look['sunGlow']*(dot**10*(.6+2.2*edge))[...,None]
        clouds=mix(look['horizon'],clouds,smooth(0.,.22,hy)*.65+.35)
        factor=dens*smooth(-.02,.1,y)*look['cloudOpacity']*env.get('cloud_intensity',1.)
        col=mix(col,clouds,np.where(dens>.001,np.clip(factor,0.,1.),0.))
    dusk=env.get('_street_dusk',0.)
    if dusk and y.max()>-.08:
        sky=_street_sky(hy,forward,look,env,time)
        sky+=look['sunGlow']*glow[...,None]+look['sun']*(disc*18.)[...,None]
        col=mix(col,sky,dusk*smooth(-.08,.015,y))
    return col


@lru_cache(maxsize=2)
def panorama(preset,hour,env_json,width):
    env=json.loads(env_json)
    look=custom_look(hour,preset,env)
    img=np.ones((width//2,width,4),dtype=np.float32)
    angle=(.5-(np.arange(width)+.5)/width)*(2*math.pi)
    co,si=np.cos(angle)[None,:],np.sin(angle)[None,:]
    for j in range(0,len(img),32):
        tile=img[j:j+32]
        lat=((np.arange(j,j+len(tile))+.5)/len(img)-.5)[:,None]*math.pi
        radius=np.cos(lat)
        dirs=np.stack([radius*co,radius*si,np.broadcast_to(np.sin(lat),(len(lat),width))],axis=-1)
        tile[:,:,:3]=shade(dirs,look,env)
    img.flags.writeable=False
    return img


def _choose(entries,sky):
    if sky is not None:
        found=[x for x in entries if x.get('uid')==sky or x.get('guid')==sky or x['name']==sky]
        if len(found)!=1:raise ValueError('指定的天色不存在或重名')
        return found[0]
    return next((e for e in entries if e.get('applies_at_start')),entries[0] if entries else {})


def current(objects,sky=None):
    scene=bpy.context.scene
    doc=live.read(scene)
    skies=[dict(p.params,uid=p.uid,name=p.name) for p in doc.exportable_parts() if p.kind=='environment']
    env=_choose(skies,sky)
    graph=bpy.context.evaluated_depsgraph_get()
    lamps=[]
    for ob in objects:
        key=ob.get('qx_id')
        part=doc.parts.get(key)
        if ob.type!='LIGHT' or ob.get('qx_helper') or ob.hide_render or not ob.visible_get() or part and not part.should_export():continue
        if env and key not in env.get('light_ids',()):continue
        ev=ob.evaluated_get(graph)
        data=ev.data
        lamps.append(dict(kind=data.type,color=tuple(data.color),energy=data.energy,radius=data.cutoff_distance,
                          limit=data.use_custom_distance,angle=getattr(data,'spot_size',math.pi/3),
                          location=tuple(ev.matrix_world.translation),rotation=tuple(ev.matrix_world.to_euler())))
    return env,lamps


def decoded(doc,sky=None):
    env=_choose(doc.environments,sky)
    lamps=[]
    for r in doc.lights:
        if env and r['guid'] not in env.get('light_ids',()):continue
        lamps.append(dict(kind=r['kind'].upper(),color=rgba('#%06X'%r['color'])[:3],
                          energy=r['intensity']*scene_lights.WATTS if r['enabled'] else 0.,radius=r['radius'],limit=True,
                          angle=math.radians(r['angle'] or 60.),location=native_to_blender_pos(r['position']),
                          rotation=scene_lights.to_light_rotation(r['rotation'])))
    return env,lamps


def illuminate(sc,owned,stage,*,preset=None,sky_resolution=1024):
    env,lamps=stage
    hour=env.get('hour',12)
    fields={k:v for k,v in env.items() if k in scene_lights.ENV_FIELDS} if not preset else {}
    if not preset and '_curve' in env:fields['_curve']=env['_curve']
    # 只认工坊生成的两种街景天色槽。自定义天色、手改曲线和通用预设沿用原来的渲染。
    stamp=env.get('qx_scene')
    if (not preset and '_curve' in fields and isinstance(stamp,dict)
            and stamp.get('sky_style')=='warm_sunset' and not env.get('stars') and not env.get('milky_way')
            and stamp.get('slot') in ('sky/street','sky/court') and stamp.get('resource')=='environment'
            and stamp.get('settings',{}).get('day_curve')==env.get('day_curve')):
        dusk=float(smooth(17.65,19.,hour)*smooth(20.15,19.15,hour))
        if dusk:
            fields['_street_dusk']=dusk
    look=custom_look(hour,preset,fields)
    sky=panorama(preset,hour,json.dumps(fields,sort_keys=True),sky_resolution)
    tex=bpy.data.images.new('工坊临时天空',width=sky.shape[1],height=sky.shape[0],float_buffer=True)
    owned.append(tex)
    tex.pixels.foreach_set(sky.ravel())
    tex.update()
    world=sc.world
    if not world.node_tree:world.use_nodes=True
    tree=world.node_tree
    bg=next(n for n in tree.nodes if n.type=='BACKGROUND')
    image=tree.nodes.new('ShaderNodeTexEnvironment')
    image.image=tex
    tree.links.new(image.outputs[0],bg.inputs[0])
    bg.inputs[1].default_value=1.
    sc.view_settings.exposure=math.log2(look['exposure'])
    # 入射方向以天空贴图中太阳的方向为准。两个太阳分别作为主光和天空补光。
    d=Vector(look['direction'])
    for name,direction,key,power in (
            ('太阳',d,'sun',look['sunIntensity']),
            ('天空漫射',Vector((-d.x,-d.y,.9)),'skyFill',look['fill']*.34)):
        source=bpy.data.lights.new(name,'SUN')
        source.color=look[key]
        source.energy=power
        source.angle=look['sunSize']*2. if key=='sun' else 1.15
        source.use_shadow=key=='sun'
        lamp=bpy.data.objects.new(name,source)
        lamp.rotation_euler=(-direction).to_track_quat('-Z','Y').to_euler()
        sc.collection.objects.link(lamp)
    for params in lamps:
        source=bpy.data.lights.new('场景灯',params['kind'])
        source.color=params['color']
        source.energy=params['energy']
        source.use_custom_distance=params['limit']
        source.cutoff_distance=params['radius']
        if params['kind']=='SPOT':source.spot_size=params['angle']
        lamp=bpy.data.objects.new('场景灯',source)
        sc.collection.objects.link(lamp)
        lamp.location=params['location']
        lamp.rotation_euler=params['rotation']
    return look
