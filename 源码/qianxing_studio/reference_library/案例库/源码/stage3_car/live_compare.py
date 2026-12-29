"""为这次手改制作一个无回写能力的网页。两边同机位，选件可追到活稿。"""
from __future__ import annotations

import base64
from collections import defaultdict
from datetime import datetime
import gzip
import json
from pathlib import Path
import uuid

import bpy
import numpy as np

from . import delivery, edit, export, identity, preview, reconstruct
from .geom import linear


def triangulate(faces):
    return np.asarray([(f[0],f[j],f[j+1]) for f in faces for j in range(1,len(f)-1)],dtype=np.int32)


INDICES={k:triangulate(faces) for k,(_,faces) in reconstruct.TEMPLATES.items()}


def compact(pos,norm,center):
    """同一个车心用于两侧的全部部件，仅在屏幕绘制时量化至 0.1 毫米。"""
    pos=(pos-center)*10000
    if pos.size==0 or not np.isfinite(pos).all() or not np.isfinite(norm).all() or np.max(abs(pos))>32766:
        raise ValueError('该部位超出转车页的显示范围，请在 Blender 核对。')
    lengths=np.linalg.norm(norm,axis=1,keepdims=True)
    norm=norm/np.maximum(lengths,1.e-18)
    return np.rint(np.column_stack((pos,norm*30000))).astype('<i2').tobytes()


def mesh_source(obj,graph,center):
    v,n,iv,loop=preview.surface(obj,graph)
    bs=next(n for n in obj.evaluated_get(graph).active_material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
    rgba=bs.inputs['Base Color'].default_value
    specs=[bs.inputs[k].default_value for k in ('Metallic','Roughness','Emission Strength','Coat Weight')]
    return list(rgba)[:3],specs,compact(v[iv[loop]],n[loop],center)


def mesh_readback(pieces,center):
    """逐个从实际解码的世界矩阵还原，按真实染色分批，不拿源形体顶替。"""
    groups=defaultdict(list)
    for _,_,kind,world,look,_ in pieces:
        rgb=look['color_rgb'] if look['custom_color_enabled'] else 0xffffff
        groups[kind,rgb].append(world)
    for (kind,rgb),worlds in groups.items():
        local,_=reconstruct.TEMPLATES[kind]
        world=np.asarray(worlds)
        xyz=(local@world[:,:3,:3].transpose(0,2,1)+world[:,None,:3,3])[:,:,reconstruct.SWAP]
        faces=xyz[:,INDICES[kind]].reshape(-1,3,3)
        normals=np.cross(faces[:,1]-faces[:,0],faces[:,2]-faces[:,0])
        if np.any(np.linalg.norm(normals,axis=1)<1.e-18):raise ValueError('实际文件存在零面积片。')
        yield linear(f'{rgb:06X}'),[0.,.52,0.,0.],compact(faces.reshape(-1,3),normals.repeat(3,axis=0),center)


def collect(sc,inst):
    verified=delivery.current(sc,inst)
    if not verified:raise ValueError('请先点「生成并核对千星候选」。')
    package=delivery.local(delivery.ROOT/verified['package'])
    request=delivery.local(delivery.ROOT/verified['request'])
    req=delivery.load(request)
    # 当前活稿和现有请求必须逐行相同，不能只看名字或版本号。
    expected,_=export.expected(sc,inst,req['lod'],req.get('budget'))
    if export.canonical(expected)!=export.canonical(req):
        raise ValueError('当前车稿与已登记请求不符，请重新生成候选。')
    report=delivery.worker(request,package,'--verify')
    decoded,meta,proof=reconstruct.read_package(package)
    if proof['sha256']!=verified['sha256'] or not report['verification']['source_checked']:
        raise ValueError('回读与已登记版本不符。')
    group=defaultdict(list)
    for row in req['parts']:
        group[row['source_part']].extend(decoded.pop(row['part_id']))
    items=edit.read(sc,inst)
    objects={identity.key(obj):obj for obj in items.values()}
    if decoded or set(group)!=set(objects):raise ValueError('回读与车稿部位未逐一对应。')
    source=delivery.load(request.parent/'source.json')
    graph=bpy.context.evaluated_depsgraph_get()
    # 复制整车会整体平移。以四个轮心的共同横向位置取景，保留手改的部件相对位移。
    center=np.array([0.,np.mean([items['wheel.'+k+'.tire'].matrix_world.translation.y for k in ('fl','fr','rl','rr')]),0.])
    parts=[];views=[[],[]];raw=bytearray()
    def add(view,idx,glass,color,specs,blob):
        views[view].append([idx,len(raw)//12,len(blob)//12,color,specs,glass])
        raw.extend(blob)
    saved=identity.reference(sc,items['roof.skin'])
    header={k:saved[k] for k in ('schema','project_id','lineage_id','revision','digest')}
    for idx,(code,obj) in enumerate(sorted(objects.items())):
        actual=group[code]
        if sorted((r[1],r[0]) for r in actual)!=sorted(tuple(r) for r in verified['mapping'][code]):
            raise ValueError(code+' 的归属表已变化。')
        parts.append(dict(part_id=code,uid=obj['s3_uid'],owner_id=obj['s3_owner'],
                          label=obj.get('s3_label',obj.name),protected=obj['s3_protected'],count=len(actual)))
        try:
            add(0,idx,obj.get('s3_finish')=='glass',*mesh_source(obj,graph,center))
            for batch in mesh_readback(actual,center):add(1,idx,False,*batch)
        except ValueError as exc:
            raise ValueError(code+' · '+str(exc)) from exc
    if sum(p['count'] for p in parts)!=proof['counts']['pieces']:
        raise ValueError('回读数量不符。')
    spec=json.loads(sc['s3_spec'])
    views[0].sort(key=lambda v:v[-1])
    if delivery.current(sc,inst)!=verified:raise ValueError('制作期间车稿已改变，本次未发布。')
    return dict(schema='stage3.live_comparison.v1',selection=header,parts=parts,views=views,
                count=proof['counts']['pieces'],hosts=proof['counts']['hosts'],
                hash=proof['sha256']['candidate.gia'],in_game_verified=False,
                drop=source['drop_cm'],level=req['lod'],axles=spec['axles'],
                track=spec['track']+sc.get('_s3_track_'+inst,0.)/100,
                blob=base64.b64encode(gzip.compress(raw,compresslevel=3,mtime=0)).decode('ascii'))


def publish(sc,inst,directory=None):
    directory=delivery.local(directory or delivery.WORK/'本地对照')
    if directory!=delivery.WORK/'本地对照' and delivery.DRAFT not in directory.parents:
        raise ValueError('只写车稿对照目录或本阶段自己的草稿。')
    data=collect(sc,inst)
    content=preview.page('live.html',data).encode('utf8')
    directory.mkdir(exist_ok=True,parents=True)
    name=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:7]
    dest=directory/('改稿对照-'+name+'.html')
    tmp=directory/('.生成中-'+name+'.tmp')
    with tmp.open('xb') as fp:fp.write(content)
    if dest.exists() or tmp.read_bytes()!=content:raise ValueError('网页没有完整写出或目标已经存在。')
    tmp.rename(dest)
    return dest
