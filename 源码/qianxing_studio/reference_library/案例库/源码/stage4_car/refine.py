"""保留源车和当前保护状态，只改本次离线请求内明确选中的表面。"""
from __future__ import annotations
import hashlib,json
import bpy
import numpy as np
from mathutils import Matrix
from stage3_car import edit,export,identity
from . import panels
from .paths import *


def replace(row,blobs,info,v,f,rgb):
    blob=export.make_glb(v,f,rgb)
    blobs[row['glb']]=blob
    row['glb_sha256']=hashlib.sha256(blob).hexdigest()
    info['output_triangles']=len(f)


def optimize_panels(sc,req,groups,blobs):
    items=edit.read(sc,'carB')
    keys=json.loads(sc['_s3_build_keys'])
    orig=json.loads(sc['_s3_origin'])['parts']
    expanded=[]
    for row in req['parts']:
        expanded.append(row)
        code=row['source_part']
        k=code.split(':',1)[1]
        info=groups[code]
        owner=row['owner_id'].split(':',1)[1]
        if owner not in OUTER or row['kind']!='mesh':continue
        # 轮井、圆饰、细线和色界仍按原转换，不拿它们补算成本。
        eligible=((owner=='arch' and k.endswith(('.lip','.liner'))) or
                  (owner=='shell' and k in ('shell.l','shell.r')) or
                  (owner=='bonnet' and k in ('bonnet.skin','bonnet.ridge.l','bonnet.ridge.r')))
        if not eligible:continue
        o=items[k]
        if (info['method']!='grid' or row['protected'] or export.stock_key(o)!=keys.get(k)
                or orig[code]['digest']!=row['source_digest'] or row['part_id']!=code):
            info['notes'].append('保护、手改或形体有变化，保留本次求值，不做额外精简。')
            continue
        blob=blobs[row['glb']]
        v,f,rgb=panels.read_mesh(blob)
        guard(export.rgbhex(rgb)==info['color'] and row['appearance']=={} and row['collision']=={
            'is_active':False,'penetrable':False},'色界或碰撞条件不再相同。')
        a,b,changes=panels.reduce(v,f,req['lod'],k.endswith('.lip'))
        info['reduction']=changes
        if changes['prior_pieces']<=changes['total_model_estimate']:
            info['notes'].append('锁住孔口、饰边与外缘后，未找到有收益的内部改动。')
            continue
        replace(row,blobs,info,a,b,rgb)
        info['method']='locked-surface'
        info['notes'].append('只压减内部近共面三角扇，在记录的位移余量内调整近直角面。')
        if changes['patches']:
            info['method']='locked-surface+rim'
            info['notes'].append('保留外轮口、颜色和原分段。接近矩形的内折改用窄板，实体厚 1 毫米向内。')
        for i,p in enumerate(changes['patches']):
            pid=code+'~rim'+str(i).zfill(3)
            info['requests'].append(pid)
            p['request']=pid
            mat=export.to_kind(Matrix(p.pop('matrix')))
            hint={key:row[key] for key in ('owner_id','source_digest','source_uid','source_part','protected','collision')}
            expanded.append(dict(hint,part_id=pid,kind='primitive',prefab_id=export.ROLES['box'],
                                 world_matrix=mat,appearance={'color':info['color']}))
    req['parts']=expanded


def restore_roof(sc,req,groups,blobs):
    code='carB:roof.skin'
    info=groups[code]
    root=edit.read(sc,'carB')['roof.skin']
    guard(info['method']=='grid' and not info['protected'] and
          export.stock_key(root)==json.loads(sc['_s3_build_keys'])['roof.skin'],
          '车顶已手改或保护。为保留当前形状，不在其上覆盖精细替代。')
    rows=[row for row in req['parts'] if row['source_part']==code]
    guard(len(rows)==1 and rows[0]['kind']=='mesh' and rows[0]['part_id']==code,'车顶来源不是唯一网格。')
    row=rows[0]
    g=json.loads(root['s3_guide'])
    verts,tris=export.grid_shape(root,g,'roof')
    obj=root.evaluated_get(bpy.context.evaluated_depsgraph_get())
    rgb,sub=export.source_color(obj)
    guard(not sub and export.rgbhex(rgb)==info['color'],'车顶的基础色或透光性已变。')
    coarse=info['output_triangles']
    replace(row,blobs,info,[obj.matrix_world@v for v in verts],tris,rgb)
    info['method']='local-roof'
    info['notes'].append(f'只换回车顶面，重采样并补内面。{coarse} 面变为 {len(tris)} 面。')
