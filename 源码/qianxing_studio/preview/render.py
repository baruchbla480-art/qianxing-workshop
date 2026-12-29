"""临时摄影棚。只在独立场景中使用求值快照，渲染前后主稿灯、相机和视图不动。"""
import bpy
import math
import json
from pathlib import Path
from contextlib import contextmanager
import numpy as np
from mathutils import Vector,Matrix
from .studio import add_area_light,create_camera,look_at,create_contact_sheet
from .evidence_settings import studio_settings
from .scene import configure_camera_depth,setup_lighting
from ..assets import native,surface
from ..io.exchange import matrix,reconstruct,tx,vertices
from ..protocol import import_gia_file,PREFAB_ID_TO_PRIMITIVE,TRIANGLE_PATCH_PREFAB_ID
from ..project.colors import new_swatch

VIEWS={'正面':(0,-1,0),'侧面':(1,0,0),'背面':(0,1,0),'底面':(0,0,-1),
       '人眼':(.48,-1,0),'斜前':(.76,-1,.62),'俯视':(0,0,1)}
INSPECTION={'人眼正面':'eye_level_front','背面透视':'back_view','檐底仰视':'eaves_underside','斜上透视':'hero_34'}
VIEWS.update({name:(0,-1,0) for name in INSPECTION})
DEFAULT=('正面','侧面','背面','底面','人眼','斜前')

@contextmanager
def studio():
    # All IDs belonging to this temporary scene are recorded explicitly, never purge unrelated orphans.
    sc=bpy.data.scenes.new("千星工坊 · 临时摄影棚")
    sc.world=bpy.data.worlds.new("千星工坊 · 棚景")
    sc.world.color=(.16,.19,.24)
    owned=[sc,sc.world]
    try:
        with bpy.context.temp_override(scene=sc,view_layer=sc.view_layers[0]):
            yield sc,owned
    finally:
        for ob in list(sc.objects):
            if ob.data:
                owned.append(ob.data)
            owned.append(ob)
        bpy.data.batch_remove(ids=tuple(set(owned)))

def snapshot(obs,transforms=None):
    graph=bpy.context.evaluated_depsgraph_get()
    for ob in obs:
        if ob.type not in ('MESH','CURVE','FONT','SURFACE') or ob.get('qx_helper') or ob.get('qx_invisible'):
            continue
        ev=ob.evaluated_get(graph)
        me=bpy.data.meshes.new_from_object(ev,preserve_all_data_layers=True,depsgraph=graph)
        me['qx_art_id']=str(ob.get('qx_id') or ob.get('qx_shell') or ob.name)
        for i,slot in enumerate(ev.material_slots):
            if i<len(me.materials):me.materials[i]=slot.material.original if slot.material else None
        mat=ev.matrix_world.copy()
        if transforms and me['qx_art_id'] in transforms:
            from mathutils import Matrix
            mat=Matrix(transforms[me['qx_art_id']]) @ mat
        yield me,mat,ev.name,ob.get('qx_prefab','')

def originals(g,guids=None,origins=None):
    for item,owner,world in reconstruct(g):
        if guids is not None and item.guid not in guids:continue
        if not item.model_visible:
            continue
        # 白模没有纹理槽，按原坐标连回 UV 缝，避免同一点的两个片面法线在高光处断开。
        # 原生素材仍保留 GLB 的每个 UV 顶点，读回核验另用未合并的 actual 数组。
        key=item.template_id
        v,f=native.indexed(key) if key in (10009002,10009008,10009009) else native.actual(key)
        me=bpy.data.meshes.new(item.name+" · 原模型")
        me.from_pydata(v.tolist(),[],f.tolist())
        me.update()
        for poly in me.polygons:
            poly.use_smooth=item.template_id==10009002 or (item.template_id in (10009008,10009009) and abs(poly.normal.z)<.99)
        me['qx_art_id']=(origins or {}).get(str(item.guid),{}).get('part') or str(item.guid)
        yield me,Matrix(matrix(world)),item.name,str(item.template_id),item.appearance

def walking_level(pts,low):
    """单件取外框底面。大场景优先找靠近下层的连续平台，排除深埋山脚。"""
    if len(pts)<6:return low
    bottoms=np.array([v.min(axis=0) for v in pts])
    tops=np.array([v.max(axis=0) for v in pts])
    sizes=tops-bottoms
    max_level=float(np.percentile(bottoms[:,2],35))
    mask=(sizes[:,2]<=np.minimum(sizes[:,0],sizes[:,1])*.35)&(tops[:,2]<=max_level+1.e-5)
    if not mask.any():return low
    # 有大批零件实际接地时保留最低层，避免把家具上的横板认作地面。
    tolerance=max(1.e-4,min(.02,float(np.ptp(tops[:,2]))*.002))
    if np.sum(bottoms[:,2]<=low+tolerance)>=max(2,len(pts)*.08):return low
    # 平台上往往站着柱、墙、家具。仅按占地挑选会优先选中水面，数薄板会选到底下的梁。
    heights=tops[mask,2]
    weights=sizes[mask,0]*sizes[mask,1]
    standing=bottoms[sizes[:,2]>=.20,2]
    standing.sort()
    count=np.searchsorted(standing,heights+tolerance,'right')-np.searchsorted(standing,heights-tolerance)
    if len(standing) and count.max()>=2:
        # 同层合计占地，候选高度按公差分桶，实际高度仍取真实件顶面。
        _,inverse=np.unique(np.rint(heights/tolerance),return_inverse=True)
        area=np.bincount(inverse,weights=weights)[inverse]
        index=int(np.lexsort((weights,area,count))[-1])
    else:index=int(np.argmax(weights))
    if weights[index]<=0:return low
    h=float(heights[index])
    if h-low<=.25:return low
    return h


def raw_surface(mesh,owned,estimates,raw):
    for i,material in enumerate(mesh.materials):
        if not material or 'qx_mask_estimate' not in material:continue
        key=material.get('qx_asset','')
        estimates[key]=dict(tone=list(material['qx_mask_estimate']),source='本地缩略图',
                            sha256=material.get('qx_thumb_sha256',''),used=not raw)
        if not raw:continue
        m=material.copy()
        owned.append(m)
        mesh.materials[i]=m
        tree=m.node_tree
        mix=tree.nodes.get('QX_PaletteMask')
        if mix and mix.inputs[1].is_linked:
            source=mix.inputs[1].links[0].from_socket
            for link in list(mix.outputs[0].links):tree.links.new(source,link.to_socket)


def render_set(folder,batches,*,width=800,height=None,views=DEFAULT,mode='studio',samples=6,engine='CYCLES',camera=None,stage=None,
               ground_z=None,eye_height=1.55,raw_colors=False,details=None,study=None,match=None,hour=None,audit=None):
    output=Path(folder)
    output.mkdir(parents=True,exist_ok=True)
    if not 256<=width<=4096:
        raise ValueError('验货图边长请用 256 至 4096 像素')
    pts=[]
    details={} if details is None else details
    estimates=details['color_estimates']={}
    details['cameras']={}
    height=height or width
    aspect=height/width
    with studio() as (sc,owned):
        palette={}
        texture_cache={}
        for raw in batches:
            mesh,mat,name,key=raw[:4]
            owned.append(mesh)
            if not len(mesh.vertices):
                continue
            ob=bpy.data.objects.new(name,mesh)
            ob['qx_art_id']=str(mesh.get('qx_art_id',name))
            sc.collection.objects.link(ob)
            ob.matrix_world=mat
            if len(raw)>4 and int(key) not in PREFAB_ID_TO_PRIMITIVE and int(key)!=TRIANGLE_PATCH_PREFAB_ID:
                surface.load_surface(mesh,int(key),raw[4],texture_cache,owned)
            elif len(raw)>4:
                app=raw[4]
                sig=app.fingerprint_tuple()
                if sig not in palette:
                    paint=new_swatch(app,"还原 · ")
                    owned.append(paint)
                    palette[sig]=paint
                mesh.materials.append(palette[sig])
            raw_surface(mesh,owned,estimates,raw_colors or study=='gray')
            if study=='gray':
                if 'gray' not in palette:
                    from ..protocol import normalize_appearance
                    palette['gray']=new_swatch(normalize_appearance(dict(color='#BABABA')))
                    owned.append(palette['gray'])
                if not mesh.materials:mesh.materials.append(palette['gray'])
                # 保留镂空叶片、格栅的透明轮廓；仅在摄影棚副本上换材质。
                from ..project.colors import surface as shader
                for i,material in enumerate(mesh.materials):
                    node=shader(material)
                    if node and (node.inputs['Alpha'].is_linked or node.inputs['Alpha'].default_value<.99999):
                        m=material.copy()
                        owned.append(m)
                        tree=m.node_tree
                        alpha=shader(m).inputs['Alpha']
                        gray=tree.nodes.new('ShaderNodeBsdfPrincipled')
                        gray.inputs['Base Color'].default_value=palette['gray'].diffuse_color
                        if alpha.is_linked:tree.links.new(alpha.links[0].from_socket,gray.inputs['Alpha'])
                        else:gray.inputs['Alpha'].default_value=alpha.default_value
                        out=next(x for x in tree.nodes if x.type=='OUTPUT_MATERIAL' and x.is_active_output)
                        tree.links.new(gray.outputs[0],out.inputs['Surface'])
                        mesh.materials[i]=m
                    else:mesh.materials[i]=palette['gray']
            elif study=='base':
                from ..project.colors import surface as shader
                for i,material in enumerate(mesh.materials):
                    if not material or not shader(material):continue
                    copy=material.copy()
                    owned.append(copy)
                    mesh.materials[i]=copy
                    tree=copy.node_tree
                    base=shader(copy).inputs['Base Color']
                    surface_out=next(x for x in tree.nodes if x.type=='OUTPUT_MATERIAL' and x.is_active_output)
                    emitter=tree.nodes.new('ShaderNodeEmission')
                    if base.is_linked:tree.links.new(base.links[0].from_socket,emitter.inputs[0])
                    else:emitter.inputs[0].default_value=base.default_value
                    alpha=shader(copy).inputs['Alpha']
                    if alpha.is_linked or alpha.default_value<.99999:
                        mix=tree.nodes.new('ShaderNodeMixShader')
                        clear=tree.nodes.new('ShaderNodeBsdfTransparent')
                        if alpha.is_linked:tree.links.new(alpha.links[0].from_socket,mix.inputs[0])
                        else:mix.inputs[0].default_value=alpha.default_value
                        tree.links.new(clear.outputs[0],mix.inputs[1])
                        tree.links.new(emitter.outputs[0],mix.inputs[2])
                        emitter=mix
                    tree.links.new(emitter.outputs[0],surface_out.inputs['Surface'])
            if key in ('10009010','10009011'):
                # Only the frame paths are known. The display radius below is relative to the preview, not exported.
                from ..modeling.primitives import canonical
                from ..protocol import get_primitive_spec
                v,e,_=canonical(get_primitive_spec(int(key)))
                curve=bpy.data.curves.new("外框示意",'CURVE')
                curve.dimensions='3D'
                curve.bevel_depth=.005
                curve.bevel_resolution=1
                for a,b in e:
                    sp=curve.splines.new('POLY')
                    sp.points.add(1)
                    sp.points[0].co=(*(mat@Vector(v[a])),1.)
                    sp.points[1].co=(*(mat@Vector(v[b])),1.)
                if len(mesh.materials):
                    curve.materials.append(mesh.materials[0])
                outline=bpy.data.objects.new("线框预览",curve)
                sc.collection.objects.link(outline)
                ob.hide_render=True
            pts.append(tx(vertices(mesh),mat))
        if not pts:
            raise ValueError("没有能拍摄的网格")
        p=np.concatenate(pts)
        lo,hi=Vector(p.min(0)),Vector(p.max(0))
        target=(hi+lo)*.5
        ground=walking_level(pts,lo.z) if ground_z is None else float(ground_z)
        details['ground_z']=float(ground)
        details['ground_basis']='指定' if ground_z is not None else ('平台顶面估计' if abs(ground-lo.z)>1.e-5 else '外框底面')
        extent=max((hi-lo).length*.66,max(hi-lo),.0001)
        settings=studio_settings(extent,diagnostic=study=='gray')
        sc.render.engine=engine
        if engine=='CYCLES':
            sc.cycles.device='CPU'
            sc.cycles.samples=samples
            sc.cycles.use_denoising=True
            sc.cycles.max_bounces=4
            sc.cycles.seed=431
            sc.cycles.use_adaptive_sampling=False
        if engine=='BLENDER_WORKBENCH':
            shade=sc.display.shading
            shade.light='STUDIO'
            shade.color_type='MATERIAL'
            shade.show_cavity=True
            shade.cavity_type='BOTH'
            shade.show_object_outline=False
            shade.background_type='WORLD'
        sc.render.image_settings.file_format='PNG'
        sc.render.image_settings.color_mode='RGB'
        sc.render.resolution_x=width
        sc.render.resolution_y=height
        sc.render.resolution_percentage=100
        sc.view_settings.view_transform='AgX'
        sc.view_settings.look='AgX - Medium High Contrast'
        if study=='base':
            sc.view_settings.look='None'
            sc.view_settings.view_transform='Standard'
        if mode in ('scene','daylight','sunset','night','softbox'):
            from . import atmosphere
            preset={'scene':None,'softbox':'studio'}.get(mode,mode)
            env,lamps=stage or ({},[])
            if study=='atmosphere':
                preset=None
                if hour is not None:env=dict(env,hour=hour)
            details['lighting']=dict(hour=env.get('hour',12),preset=preset,lamps=len(lamps),sky=env.get('name'))
            if not preset and env.get('day_curve'):
                from ..project.day_cycle import sample
                curve=sample(env['day_curve'],env.get('hour',12))
                env=dict(env,_curve=curve,clouds=curve['cloud']>0,cloud_intensity=curve['cloud'])
                if curve['star']>0:env.update(stars=True,star_intensity=max(curve['star'],env.get('star_intensity',0) if env.get('stars') else 0))
                lamps=[dict(l,energy=l['energy']*curve['lamps']) for l in lamps]
                details['lighting']['cycle']=curve
            atmosphere.illuminate(sc,owned,(env,lamps),preset=preset,sky_resolution=2048 if width>=1200 else 1024)
        elif mode=='studio':
            for n,direction,energy,size in zip(('主光','柔光','轮廓光'),
                    ((2.2,-2.4,2.8),(-2.5,-.6,1.4),(.4,2.5,2.)),
                    settings['light_powers'],(2.,2.4,1.7)):
                add_area_light(n,target+Vector(direction)*extent,target,energy,extent*size)
            add_area_light('底光',target+Vector((0,0,-2*extent)),target,extent*extent*80,extent)
        else:
            sc.world.use_nodes=True
            setup_lighting(sc,mode,[],target,extent)
        cam=create_camera()
        cam.data.sensor_fit='HORIZONTAL'
        cam.data.sensor_width=36
        files=[]
        for name in views:
            direction=Vector(VIEWS[name]).normalized()
            perspective=name in ('人眼','斜前')
            cam.data.type='PERSP' if perspective else 'ORTHO'
            lens=50
            cam.data.lens=lens
            cam.data.shift_x=cam.data.shift_y=0.
            cam.data.clip_start=max(.0001,extent*.0001)
            shot=(match or {}).get(name) or (camera or {}).get(name)
            if name in INSPECTION and not shot:
                from ..workart.deep_checks import build_mandatory_inspection_cameras
                rigs=build_mandatory_inspection_cameras((lo.x,lo.y,ground),tuple(hi),eye_height_m=eye_height)
                rig=next(row for row in rigs if row['id']==INSPECTION[name])
                shot=dict(location=rig['location'],target=rig['target'],lens=18/math.tan(math.radians(rig['fov_deg'])/2))
                if math.dist(shot['location'],shot['target'])<1.e-5:raise ValueError('检查机位和目标重合，请改用自定机位')
            if shot:
                pos=Vector(shot['location'])
                cam.location=pos
                if 'rotation' in shot:cam.rotation_euler=shot['rotation']
                elif 'rotation_matrix' in shot:cam.rotation_euler=Matrix(shot['rotation_matrix']).to_euler()
                else:look_at(cam,Vector(shot['target']))
                cam.data.lens=shot['lens']
                cam.data.shift_x=shot.get('shift_x',0.)
                cam.data.shift_y=shot.get('shift_y',0.)
                perspective=shot.get('ortho_scale') is None
                cam.data.type='PERSP' if perspective else 'ORTHO'
                if not perspective:cam.data.ortho_scale=shot['ortho_scale']
            elif perspective:
                dist=extent*1.8
                focus=target.copy()
                if name=='人眼':focus.z=(ground+hi.z)*.5
                for attempt in range(60):
                    pos=focus+direction*dist
                    if name=='人眼':
                        pos.z=ground+eye_height
                    cam.location=pos
                    look_at(cam,focus)
                    q=(p-np.asarray(pos)) @ np.asarray(cam.rotation_euler.to_matrix())
                    depth=-q[:,2]
                    if depth.min()>.001 and (abs(q[:,:2])/depth[:,None]/[1,aspect]).max()<=18/lens*.88:
                        break
                    dist*=1.045
            else:
                pos=target+direction*extent*2.3
                cam.location=pos
                look_at(cam,target)
                q=(p-np.asarray(target)) @ np.asarray(cam.rotation_euler.to_matrix())
                cam.data.ortho_scale=max(float(np.max(abs(q[:,:2])/[1,aspect]))*2.26,.001)
            configure_camera_depth(cam.data,pos,lo,hi)
            if shot:
                cam.data.clip_start=shot.get('clip_start',.0001)
                cam.data.clip_end=shot.get('clip_end',cam.data.clip_end)
            details['cameras'][name]=dict(location=list(pos),rotation=list(cam.rotation_euler),lens=cam.data.lens,
                                          width=width,height=height,clip_start=cam.data.clip_start,clip_end=cam.data.clip_end,
                                          ortho_scale=cam.data.ortho_scale if not perspective else None)
            if cam.data.shift_x or cam.data.shift_y:
                details['cameras'][name].update(shift_x=cam.data.shift_x,shift_y=cam.data.shift_y)
            sc.render.filepath=str(output/(name+'.png'))
            if 'FINISHED' not in bpy.ops.render.render(write_still=True,scene=sc.name):
                raise ValueError(f"未拍到 {name}")
            files.append(Path(sc.render.filepath))
            if audit is not None:
                from ..workart.audit import inspect
                details['audit']=inspect(sc,details['cameras'][name],files[-1],**audit)
        if len(files)>1:
            create_contact_sheet(files,output/'总览.png',width,height=height)
        return [str(f) for f in files]

def views(folder,obs,**opts):
    from . import atmosphere
    bpy.context.view_layer.update()
    sky=opts.pop('sky',None)
    if opts.get('mode') in ('scene','daylight','sunset','night','softbox'):
        from ..project.trial_scene import eligible
        opts['stage']=atmosphere.current(eligible(),sky)
    return render_set(folder,list(snapshot(obs,opts.pop('transforms',None))),**opts)

def restored(folder,path,**opts):
    from . import atmosphere
    doc=import_gia_file(path)
    sky=opts.pop('sky',None)
    if opts.get('mode') in ('scene','daylight','sunset','night','softbox'):
        opts['stage']=atmosphere.decoded(doc,sky)
    return render_set(folder,originals(doc,opts.pop('guids',None),opts.pop('origins',None)),**opts)


def file_frame(mapping,selected):
    # 输出号与一个或多个原件对应。选中归并件的任一来源时，保留真实文件内的整件。
    if not selected:return None,list(mapping.get('scope',()))
    from ..ui import source_ids
    ids=set(source_ids(bpy.context))
    hits={int(k):v.get('parts') or [v['part']] for k,v in mapping.get('origins',{}).items()
          if not ids.isdisjoint(v.get('parts') or [v['part']])}
    if not hits:raise ValueError('所选部位不在当前核对文件内，请重新选择')
    return list(hits),list(dict.fromkeys(i for parts in hits.values() for i in parts))

def subjects(doc,obs,r,source):
    """对齐同步照片与后台拍摄。当前画面包括试摆副本，导出范围和作品照不包括量规。"""
    from ..project.trial_scene import eligible,viewport
    visible=eligible(original=source=='scene') if source!='export' else set()
    selected=r.get('selected')
    prior=json.loads(bpy.context.scene.get('qx_return','{}')).get('objects',{}) if selected and source!='visible' else {}
    objects=[]
    for key,o in obs.items():
        part=doc.parts.get(key)
        if not part or not part.model_visible or o.get('qx_helper') or o.get('qx_preview'):continue
        if source=='visible':
            if not part.export_enabled and (part.params.get('qx_is_gauge') or part.params.get('qx_gauge')):continue
        elif not part.should_export():continue
        if source!='export' and (part.state!='normal' or o not in visible):continue
        if not selected or (prior[key][1] if key in prior else o.select_get()):objects.append(o)
    if source=='visible' and 'qx_return' in bpy.context.scene:
        space=viewport()
        ids=set(r.get('ids') or ())
        for ob in bpy.context.view_layer.objects:
            if not ob.get('qx_shell') or not ob.get('qx_preview') or ob.get('qx_helper') or ob.display_type=='WIRE':continue
            if ids and ids.isdisjoint(json.loads(ob.get('qx_sources','[]')) or [ob.get('qx_shell')]):continue
            if selected and not ob.select_get():continue
            if ob.visible_get(viewport=space) if space else ob.visible_get():objects.append(ob)
    return objects

def inspect_views(doc,obs,r,*,match=None):
    """从原稿或千星文件拍摄。使用独立目录，保留每一次输出。"""
    from ..config import WORK,checked_path,available,filename
    from uuid import uuid4
    from ..project.patch import number
    from ..project.transaction import vec3
    from ..protocol.appearance import strict_bool
    details={}
    source=r.get('source','scene')
    if source not in ('scene','gia','visible','export','assembly'):
        raise ValueError('请选择原稿、当前可见、导出范围或文件回读')
    opt=dict(match=match,study=r.get('study'),mode=r.get('mode','studio'),samples=r.get('samples',8),width=r.get('width',800),
             sky=r.get('sky'),views=r.get('views',DEFAULT),details=details,
             raw_colors=strict_bool(r.get('raw_colors',False),'原始颜色'),
             eye_height=number(r.get('eye_height',1.55),'眼高',.01,20.))
    if 'ground_z' in r:opt['ground_z']=number(r['ground_z'],'地面标高')
    if 'hour' in r:opt['hour']=number(r['hour'],'时刻',0.,24.)
    if 'height' in r:
        if type(r['height'])!=int or not 4<=r['height']<=4096:raise ValueError('图高应在 4 至 4096 像素之间')
        opt['height']=r['height']
    if r.get('study'):
        focus=r.get('focus')
        if focus and (not isinstance(focus,str) or focus not in obs):raise ValueError('焦点零件不在取景范围')
        if not isinstance(r.get('context',{}),dict):raise ValueError('context 必须是条件表')
        opt['audit']=dict(doc=doc,focus=focus,context=r.get('context',{}),study=r['study'])
    if 'camera' in r:
        if not isinstance(r['camera'],dict):raise ValueError('请按视角名指定机位')
        opt['camera']={}
        for key,item in r['camera'].items():
            if key not in VIEWS or not isinstance(item,dict):raise ValueError('请核对机位名和参数')
            pos=vec3(item.get('location'),'相机位置')
            shot=dict(location=pos,lens=number(item.get('lens',50.),'焦距',1.,5000.))
            for key2 in ('shift_x','shift_y'):
                if key2 in item:shot[key2]=number(item[key2],'主点偏移',-10.,10.)
            if 'rotation' in item:shot['rotation']=vec3(item['rotation'],'相机欧拉角')
            elif 'rotation_matrix' in item:
                rot=np.asarray(item['rotation_matrix'],dtype=float)
                if rot.shape!=(3,3) or not np.isfinite(rot).all() or not np.allclose(rot.T@rot,np.eye(3),atol=1e-5) or np.linalg.det(rot)<0:
                    raise ValueError('请用正交的右手相机旋转矩阵')
                shot['rotation_matrix']=rot.tolist()
            else:
                shot['target']=vec3(item.get('target'),'瞄准点')
                if math.dist(pos,shot['target'])<1.e-5:raise ValueError('相机不能与瞄准点重合')
            if item.get('ortho_scale') is not None:shot['ortho_scale']=number(item['ortho_scale'],'正交宽度',1e-6,1e8)
            for k in ('clip_start','clip_end'):
                if k in item:shot[k]=number(item[k],'相机裁切',1e-6,1.e10)
            if shot.get('clip_start',.0001)>=shot.get('clip_end',1.e10):raise ValueError('远裁切必须大于近裁切')
            opt['camera'][key]=shot
    if opt['mode'] not in ('studio','scene','softbox','daylight','sunset','night','overcast','interior','day','dusk'):
        raise ValueError('未识别的光照模式')
    if type(opt['samples'])!=int or not 1<=opt['samples']<=4096:
        raise ValueError('采样数应在 1 到 4096 之间')
    if type(opt['width'])!=int or not 256<=opt['width']<=4096:
        raise ValueError('图片边长应在 256 到 4096 之间')
    if not isinstance(opt['views'],(list,tuple)) or not opt['views'] or len(set(opt['views']))!=len(opt['views']) or any(k not in VIEWS for k in opt['views']):
        raise ValueError('请指定一组不重复的视角')
    folder=checked_path(Path(r.get('folder') or WORK/'看图')/(filename(doc.name)+'_'+uuid4().hex[:10])/'总览.png',{'.png'},write=True).parent
    if source=='assembly':
        from . import atmosphere
        sky=opt.pop('sky',None)
        if opt.get('mode') in ('scene','daylight','sunset','night','softbox'):opt['stage']=atmosphere.decoded(r['_assembly'],sky)
        files=render_set(folder,originals(r['_assembly'],r.get('guids'),r['_origins']),**opt)
    elif r.get('source','scene')=='gia':
        path=checked_path(r.get('path') or doc.gia_mapping.get('path',''),{'.gia'})
        guids,scope=file_frame(doc.gia_mapping,r.get('selected'))
        if r.get('guids') is not None:
            guids=r['guids']
            scope=list(dict.fromkeys(i for g in guids for item in [doc.gia_mapping['origins'][str(g)]]
                                     for i in (item.get('parts') or [item['part']])))
        details['included']=scope
        files=restored(folder,path,guids=guids,origins=doc.gia_mapping.get('origins',{}),**opt)
    else:
        objects=subjects(doc,obs,r,source)
        details['included']=list(dict.fromkeys(k for o in objects for k in
            (json.loads(o.get('qx_sources','[]')) or [o.get('qx_id') or o.get('qx_shell')])))
        files=views(folder,objects,transforms=r.get('_transforms') if source=='export' else None,**opt)
    picture=str(folder/'总览.png') if len(files)>1 else files[0]
    if hasattr(bpy.context.scene,'qx'):
        if not r.get('_pair_original'):
            from .recent import keep
            keep(doc,picture,source,r.get('path'))
    used=sum(1 for row in details['color_estimates'].values() if row['used'])
    note=f" · {used} 项遮罩按缩略图估色" if used else ''
    return dict(folder=str(folder),images=files,picture=picture,mode=opt['mode'],revision=doc.revision,source=source,raw_colors=opt['raw_colors'],
                message=f"已拍 {len(files)} 张"+note+' · '+picture,game='预览，没在游戏里看过',**details)
