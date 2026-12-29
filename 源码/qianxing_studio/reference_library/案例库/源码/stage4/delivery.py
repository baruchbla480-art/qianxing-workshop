"""从求值后的活稿提取一次冻结输入。后续不同拼法只能从同一份输入生成。"""
from __future__ import annotations

from collections import Counter,defaultdict
from datetime import datetime
import json
import math
from pathlib import Path
import struct
from uuid import uuid4
import numpy as np

from .safe import WORK,DRAFT,OUT,write_new,serialize,digest,check_path
from .scene import model,cameras
from .kit import tx,world,PREFAB,BASIS,geometry
from stage4_native import REVISION as NATIVE_REVISION

NAMES=('project_id','lineage_id','revision','instance_id')
FORMAT='stage4.tea-source.v1'
LEVELS=('raw','near','light','sign')
TITLES={'raw':'逐件直转','near':'近看','light':'轻量','sign':'轻量保细招'}
SOURCES=(DRAFT,WORK/'小店')
CANDIDATES=(DRAFT,OUT/'小店')


def _direct(m):
    axes=m[:3,:3]
    if np.linalg.det(axes)<=0:return False
    r=axes/np.linalg.norm(axes,axis=0)
    return np.allclose(r.T@r,np.eye(3),atol=1.6e-6,rtol=0.)


def _observation(o):
    slots=[]
    for s in o.material_slots:
        m=s.material
        textures=[]
        if m.node_tree:
            for n in m.node_tree.nodes:
                if n.type=='TEX_IMAGE':
                    a=n.image
                    textures.append(dict(id=a.get('miliastra_image_id'),size=list(a.size),packed=bool(a.packed_file)))
        slots.append(dict(name=m.name,display=list(m.diffuse_color),textures=textures))
    return slots


def capture(sc,directory,guard):
    import bpy
    from . import live,studio
    path=check_path(directory,new=True,roots=SOURCES)
    st=live.state(sc);p=st['p']
    obs=live.objects(sc,st);snap=live.snapshot(sc,st,obs)
    if snap['scene']['hidden_collections']:
        raise ValueError('集合禁渲染，需明确是否交付。'+str(snap['scene']['hidden_collections'][:4]))
    ref=model(p)
    if live.checksum(ref)!=st['base_recipe']:
        raise ValueError('部件规则已变，请在相符的程序中复核。没有以新模型代替旧稿')
    graph=bpy.context.evaluated_depsgraph_get()
    changes=live.difference(st['stock'],snap['parts'],live.RELATIVE)
    rows={};attrs={};layers={};view={};lights={}
    for k,item in snap['parts'].items():
        ob=obs[k];ev=ob.evaluated_get(graph)
        m=np.array(ev.matrix_world,dtype=float)
        changed=set(changes.get(k,[]))
        rec=ref.get(k) or st['manual'].get(k)
        if not rec:raise ValueError('不能证明手工部件的归属。'+k)
        row=dict(rec,m=item['m'],solid=item['solid'],l=ob['s4_label'],lock=item['lock'])
        if ob.hide_render:
            raise ValueError('部位禁渲染，需先明确是否交付。'+k)
        if row['k']=='native':
            if (changed&{'mat','mesh','asset'} or ob.get('native_catalog_revision')!=NATIVE_REVISION):
                raise ValueError(f'{k} 的原生网格或实际贴图已变，不能继续用旧原生编号顶替')
            if not _direct(m):raise ValueError(f'{k} 原生件有镜像或剪切。需保留原件，另作自制副本')
        else:
            if len(ev.material_slots)!=1 or ev.data.color_attributes:
                raise ValueError(k+' 有多组材质或顶点色，请先在副本按色界拆分')
            mat=ev.material_slots[0].material
            try:row['c']=studio.hexcolor(studio.base_color(mat))
            except ValueError as e:raise ValueError(f'{k} {e}') from e
            if row['k']=='mesh' or 'mesh' in changed or not _direct(m):
                v,f=live.mesh_arrays(ev.data)
                row.update(k='mesh',v=v.tolist(),f=f.tolist())
        rows[k]=row
        attrs[k]=dict(**item,local=live.matrix_list(ob.matrix_local),origin=rec['k'],
                      materials=_observation(ev),vertices=len(ev.data.vertices),triangles=len(ev.data.loop_triangles),
                      altered=sorted(changed),instance=st['instance_id'],recipe_lock=rec.get('lock',[]))
        for c in ob.users_collection:
            layers[c.name_full]=dict(hidden=c.hide_viewport,hide_render=c.hide_render,hide_select=c.hide_select)
    for obj in sc.objects:
        if obj.type=='CAMERA' and obj.get('s4_cam'):
            view[obj['s4_cam']]=dict(matrix=live.matrix_list(obj.matrix_world),lens=obj.data.lens,
                sensor_height=obj.data.sensor_height,fit=obj.data.sensor_fit,projection=obj.data.type,
                ortho_scale=obj.data.ortho_scale,shift=[obj.data.shift_x,obj.data.shift_y])
        elif obj.type=='LIGHT':
            lights[obj.name]=dict(world=live.matrix_list(obj.matrix_world),color=list(obj.data.color),
                                  power=obj.data.energy,kind=obj.data.type)
    if len(view)!=len(cameras(p['code'])):raise ValueError('固定机位缺失或重号')
    from .web import assets
    ids=sorted({r['a'] for r in rows.values() if r['k']=='native'})
    from stage4_native import verify_web_asset
    deps={k:verify_web_asset(data,k) for k,data in assets(ids).items()}
    source=dict(schema=FORMAT,**live.identity(st),blend_sha256=guard[1],version=snap['version'],
                geometry_digest=snap['geometry_digest'],blender=bpy.app.version_string,
                native_version=NATIVE_REVISION,display_dependencies=deps,
                coordinate_system='Blender +Z-up metres, front -Y, water +X',parts=rows,info=attrs,
                p=p,selection=live.reference(sc,st['selected'],snap),history=st['history'],
                cameras=view,lights=lights,collections=layers,night=sc['s4_night'],
                viewport=dict(scene=sc.name,active=sc['s4_view'],clip='roof' if st['roof_hidden'] else None,
                              **({'saved_roof':st['roof_hidden']} if st['roof_hidden'] else {}),
                              exposure=sc.view_settings.exposure,frame=[sc.render.resolution_x,sc.render.resolution_y]),
                in_game_verified=False)
    live.check_source(guard)
    write_new(path/'source.json',source)
    return dict(hash=digest(serialize(source)),path=str(path/'source.json'),version=snap['version'],count=len(rows),
                triangles=sum(r['triangles'] for r in attrs.values()),native_instances=sum(1 for r in rows.values() if 'a' in r),
                changed=changes)


def load(path):
    path=check_path(path,file=True,roots=SOURCES)
    obj=json.loads(path.read_bytes())
    if obj['schema']!=FORMAT or obj.get('in_game_verified') is not False or obj['parts'].keys()!=obj['info'].keys():
        raise ValueError('静态源表或离线标记不符')
    if obj['project_id']!='inlet-tea-'+obj['p']['code'] or obj['native_version']!=NATIVE_REVISION:
        raise ValueError('作品或原生库版本不符')
    seen=set()
    for k,r in obj['parts'].items():
        b=obj['info'][k]
        if b['uid'] in seen or r['i']!=k or b['owner']!=r['o'] or b['asset']!=r.get('a') or b['m']!=r['m']:
            raise ValueError('部件身份、矩阵或原生编号配对有误。'+k)
        seen.add(b['uid'])
    return obj


def read_source(path):
    from .bridge import job
    f=check_path(path,file=True,roots=SOURCES)
    from .safe import temp_dir
    d=temp_dir('提取')/'活稿'
    return load(job('source',f,directory=str(d))['capture']['path'])


def make_glb(vertices,faces,color):
    """与原 make_glb 同坐标。世界变换已烘焙一次，标准材质为线性 RGB。"""
    xyz=np.asarray(vertices,dtype='<f4')[:,[0,2,1]].copy()
    xyz[:,0]*=-1.
    tri=np.asarray(faces,dtype='<u4')
    if tri.ndim!=2 or tri.shape[1]!=3 or not len(tri) or not np.isfinite(xyz).all():
        raise ValueError('无效三角网格')
    aa=xyz[tri].astype(float)
    if np.any(np.linalg.norm(np.cross(aa[:,1]-aa[:,0],aa[:,2]-aa[:,0]),axis=1)<1e-14):
        raise ValueError('零面积三角面，未自动删除')
    c=np.array([int(color[i:i+2],16)/255 for i in (0,2,4)])
    rgb=np.where(c<=.04045,c/12.92,((c+.055)/1.055)**2.4).tolist()
    buf=xyz.tobytes()+tri.tobytes()
    doc={'asset':{'version':'2.0','generator':'Inlet · world metres'},'scene':0,'scenes':[{'nodes':[0]}],
         'nodes':[{'mesh':0}],'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1,'material':0}]}],
         'materials':[{'pbrMetallicRoughness':{'baseColorFactor':[*rgb,1.],'metallicFactor':0.,'roughnessFactor':.59},
                       'doubleSided':True}],
         'accessors':[{'bufferView':0,'componentType':5126,'count':len(xyz),'type':'VEC3',
                       'min':xyz.min(0).tolist(),'max':xyz.max(0).tolist()},
                      {'bufferView':1,'componentType':5125,'count':tri.size,'type':'SCALAR'}],
         'bufferViews':[{'buffer':0,'byteLength':xyz.nbytes},{'buffer':0,'byteOffset':xyz.nbytes,'byteLength':tri.nbytes}],
         'buffers':[{'byteLength':len(buf)}]}
    js=serialize(doc)
    js+=b' '*(-len(js)%4)
    return (struct.pack('<4sIIII',b'glTF',2,28+len(js)+len(buf),len(js),0x4e4f534a)+js+
            struct.pack('<II',len(buf),0x004e4942)+buf)


def request_row(source,r,origins):
    k=r['i']
    native=r['k']=='native' or 'native_prism' in r
    kind='native' if native else ('mesh' if r['k']=='mesh' else 'primitive')
    ids=[source['info'][i]['uid'] for i in origins]
    owners={source['parts'][i]['o'] for i in origins}
    if owners!={r['o']}:raise ValueError('混合不同归属。'+k)
    if any(source['parts'][i]['solid']!=r['solid'] for i in origins):raise ValueError('碰撞意图不一致。'+k)
    row=dict(part_id=k,owner_id=r['o'],kind=kind,source_uid=ids[0],source_uids=ids,source_parts=origins,
             protected=any(bool(source['parts'][i].get('lock')) for i in origins),
             appearance={} if r['k'] in ('mesh','native') and 'native_prism' not in r else {'color':'#'+r['c']},
             collision=dict(is_active=bool(r['solid']),penetrable=not r['solid']))
    blob=None
    if kind=='mesh':
        v,f=geometry(r)
        m=world(r)
        if np.linalg.det(m[:3,:3])<0:f=np.asarray(f)[:,::-1]
        blob=make_glb(tx(v,m),f,r['c'])
        row.update(glb='mesh/'+digest(serialize(k))[:24]+'.glb',glb_sha256=digest(blob))
    else:
        if 'native_prism' in r:
            mm=np.array(r['native_prism']).reshape(4,4)
            prefab=20001925
        else:
            mm=world(r)
            prefab=r['a'] if native else PREFAB[r['k']]
        row.update(prefab_id=prefab,world_matrix=mm[BASIS,:][:,BASIS].tolist())
    return row,blob


def encode(source,level,*,budget=None,mode='grouped'):
    from .reduce import arrange
    rows,links,log=arrange(source,level)
    inputs=[];blobs={};reverse=defaultdict(list)
    for k,r in sorted(rows.items()):
        row,blob=request_row(source,r,links[k])
        if blob is not None:blobs[row['glb']]=blob
        for src in links[k]:reverse[src].append(k)
        inputs.append(row)
    if reverse.keys()!=source['parts'].keys():raise ValueError('来源集合有缺失')
    doc=dict(**source,variant=level,origins=links,requests_by_part=reverse,processing=log)
    req=dict(**{k:source[k] for k in NAMES},schema='stage3.request.v1',glb_basis='project_yup',mode=mode,
             parts=inputs,variant=level,source_sha256=digest(serialize(doc)),in_game_verified=False)
    if mode=='grouped':req.update(max_per_host=999)
    if budget is not None:req['budget']=budget
    return {'source.json':serialize(doc),**blobs,'request.json':serialize(req)}


def create_request(source,level,folder,*,budget=None,mode='grouped'):
    root=check_path(folder,new=True,roots=SOURCES)
    data=encode(source,level,budget=budget,mode=mode)
    for k,blob in data.items():write_new(root/k,blob)
    return root/'request.json'


def validate_input(request,*,blend=None,live_source=None):
    """按源表、同算法、同依赖重构所有请求。不接受改过反查表的错版清单。"""
    req=check_path(request,file=True,roots=SOURCES)
    data=json.loads(req.read_bytes())
    src=load(req.with_name('source.json'))
    if blend and digest(check_path(blend,file=True,roots=SOURCES).read_bytes())!=src['blend_sha256']:
        raise ValueError('该候选与指定活稿不是同一份内容')
    base={k:v for k,v in src.items() if k not in ('variant','origins','requests_by_part','processing')}
    if live_source and live_source!=base:raise ValueError('冻结输入与活稿重开实物有差异')
    for key,expected in encode(base,src['variant'],budget=data.get('budget'),mode=data['mode']).items():
        f=check_path(req.parent/key,file=True,roots=(req.parent,))
        if f.read_bytes()!=expected:raise ValueError('活稿推导与实际转换输入有差异。'+key)
    return src


def audit(request,target,*,blend=None,live_source=None):
    from stage4_convert import verify_package
    source=validate_input(request,blend=blend,live_source=live_source)
    dest=check_path(target,roots=CANDIDATES)
    result=verify_package(request,dest)
    if not result.get('ok'):raise RuntimeError('独立回读未通过')
    rb=json.loads((dest/'readback.json').read_bytes())
    summary=json.loads((dest/'result.json').read_bytes())
    origins=source['origins'];hits=defaultdict(list)
    uids=set()
    for rec in rb['records']:
        k=rec['part_id']
        if rec['gia_id'] in uids:raise ValueError('回读装饰编号重号')
        uids.add(rec['gia_id'])
        for s in origins[k]:
            r=source['parts'][s]
            if k not in source['requests_by_part'][s] or r['o']!=rec['owner_id']:
                raise ValueError('来源归属不可双向定位。'+k)
            hits[s].append(rec['gia_id'])
    if hits.keys()!=source['parts'].keys():raise ValueError('存在没有回读归属的源部位')
    counts=dict(summary['counts'],source_objects=len(source['parts']),request_rows=len(summary['parts']),
                custom_prefabs=int(summary['mode']=='prefab'),
                mesh_triangles_before=sum(a['triangles'] for a in source['info'].values()))
    return dict(level=source['variant'],**{k:source[k] for k in NAMES},
                source_version=source['version'],blend_sha256=source['blend_sha256'],gia_sha256=rb['sha256'],
                counts=counts,owners=dict(Counter(v['owner_id'] for v in rb['records'])),
                verification=rb['verification'],reverse_count=len(hits),in_game_verified=False)


def produce(source,level,request_dir,out,*,reuse=None,budget=None,blend=None):
    from stage4_convert import convert
    dest=check_path(out,new=True,roots=CANDIDATES)
    source_folder=check_path(request_dir,new=True,roots=SOURCES)
    if (dest==source_folder or dest in source_folder.parents or source_folder in dest.parents):
        raise ValueError('候选与输入必须分开')
    if blend:
        f=check_path(blend,file=True,roots=SOURCES)
        if digest(f.read_bytes())!=source['blend_sha256']:raise ValueError('活稿已变，请重新提取')
    request=create_request(source,level,source_folder,budget=budget)
    temp=check_path(dest.with_name('待核验-'+uuid4().hex),new=True,roots=CANDIDATES)
    result=convert(request,temp,reuse)
    if not result.get('ok'):raise ValueError('；'.join(result['errors']))
    verified=audit(request,temp,blend=blend,live_source=source)
    check_path(dest,new=True,roots=CANDIDATES)
    temp.rename(dest)
    return verified
