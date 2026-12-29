"""从每次实际求值的 Blender 车稿提取新请求。不会读入旧输出覆盖活稿。"""
from __future__ import annotations
import json, hashlib, os, uuid
from pathlib import Path
import bpy
from stage3_car import export,identity,edit
from .paths import *
from . import glazing


def extract(sc,lod,target,*,optimize=False,roof=False,budget=None):
    if lod not in CAT:raise ValueError('只接收均衡和省件两种基准。')
    if budget is not None:guard(type(budget) is int and budget>=0,'装饰预算应为非负整数。')
    dest=scoped(target,(WORK,DRAFT),new=True)
    before=identity.snapshot(sc)
    omitted=glazing.exclusions(sc)
    closed=glazing.state(sc)
    # 第三阶段车形计算仍在原处，输出路径由本入口严格限制到独占的第四阶段草稿。
    temp=scoped(DRAFT/'求值'/uuid.uuid4().hex,new=True)
    staging=temp/'staging'
    (staging/'mesh').mkdir(parents=True)
    path,raw=export._export(sc,'carB',temp/'base',staging,lod,budget,False)
    req=load(path)
    guard(req['live_digest']==before['digest'],'求值期间车稿有变化。')
    groups={p['part_id']:p for p in raw['parts']}
    included={key for key in groups if key not in omitted}
    guard(set(groups)==set(before['parts']) and set(groups)-included==omitted,'活稿和分件表不同。')
    prior=req['parts']
    req['parts']=[p for p in prior if p['source_part'] in included]
    req.update(in_game_verified=False,glb_basis='project_yup',static_glazing=closed,local_roof=roof,
               revised_shell=optimize,units='m',basis='miliastra-lh-yup-m')
    blobs={}
    for p in req['parts']:
        if p['kind']=='mesh':
            f=scoped(path.parent/p['glb'],(temp,))
            guard(sha(f)==p['glb_sha256'],'求值网格有变化。')
            blobs[p['glb']]=f.read_bytes()
    if optimize:
        from .refine import optimize_panels
        optimize_panels(sc,req,groups,blobs)
    if roof:
        from .refine import restore_roof
        restore_roof(sc,req,groups,blobs)
    skipped=[dict(groups[k],reason='关窗后仅在候选省去' if closed else '透窗状态',
                  requests=[],output_triangles=0) for k in sorted(omitted)]
    info={k:v for k,v in raw.items() if k not in ('parts','request_sha256')}
    info.update(schema='stage4.car.source.v1',static_glazing=closed,local_roof=roof,
                revised_shell=optimize,omitted=skipped,source_parts=len(groups),
                included_parts=len(included),parts=[groups[k] for k in sorted(included)],
                request_parts=len(req['parts']),origin=json.loads(sc['s4_original']),
                max_per_host=req['max_per_host'],project_id=req['project_id'],
                basis=req['basis'],mesh_triangles=sum(groups[k]['output_triangles'] for k in included))
    req['source_sha256']=hashlib.sha256(canon(info)).hexdigest()
    guard(set(blobs)=={p['glb'] for p in req['parts'] if p['kind']=='mesh'},'未列明的关联网格。')
    after=identity.snapshot(sc)
    guard(before==after,'活稿已变化，未发布本次候选。')
    tmp=scoped(dest.parent/('.request-'+uuid.uuid4().hex),new=True)
    tmp.mkdir(parents=True)
    for rel,blob in blobs.items():write(scoped(tmp/rel,(tmp,)),blob)
    record(tmp/'source.json',info);record(tmp/'request.json',req)
    scoped(dest,new=True)
    tmp.rename(dest)
    return dest/'request.json'
