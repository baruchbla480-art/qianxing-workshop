"""从活稿发出离线请求。核对源稿、请求、实际文件后才把对应关系登记在活稿里。"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import bpy

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage3_car import edit, identity, export

ROOT=export.ROOT
WORK=ROOT/'样板'/'第三阶段'/'汽车'
DRAFT=ROOT/'草稿'/'第三阶段'/'Codex'
FINISHED=ROOT/'成品'/'第三阶段'


def local(path):
    p=Path(path).resolve()
    if not any(base in p.parents for base in (WORK, DRAFT, FINISHED)):
        raise ValueError('只核对本项目内的第三阶段汽车文件。')
    return p


def load(path):
    return json.loads(local(path).read_text(encoding='utf-8-sig'))


def sha(file):
    return hashlib.sha256(local(file).read_bytes()).hexdigest()


def payloads(request,req):
    """锁定登记时实际读取的全部 GLB，不接受改名后的其他目录或同名替换。"""
    for row in req['parts']:
        if row['kind']!='mesh':continue
        p=(request.parent/row['glb']).resolve()
        if not p.is_relative_to(request.parent) or sha(p)!=row.get('glb_sha256'):
            raise ValueError(row['part_id']+' 同名网格发生变化，本次未登记。')


def worker(request,package,*args):
    python=os.environ.get('STAGE3_PYTHON') or shutil.which('python')
    if not python:raise ValueError('找不到本机 Python，车稿未改动。')
    command=[python,'-B','-X','utf8',str(ROOT/'源码'/'stage3_convert.py'),
             '--request',str(local(request)),'--out-dir',str(local(package)),*args]
    r=subprocess.run(command,cwd=ROOT,capture_output=True,encoding='utf8',errors='replace',
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1'},
        creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if r.returncode:
        reason=(r.stderr or r.stdout).strip()
        try:reason='、'.join(json.loads(reason)['errors'])
        except (KeyError,ValueError,TypeError):pass
        raise ValueError('未通过离线核对，车稿与上次结果均已保留。'+reason[-420:])
    report=json.loads(r.stdout.strip().splitlines()[-1])
    if report.get('ok') is not True or report.get('in_game_verified') is not False:
        raise ValueError('离线核对未给出明确结果。')
    return report


def bind(sc,inst,request,package):
    """只登记轻量映射。模型本身和用户手改不从派生文件恢复。"""
    request=local(request);package=local(package)
    snap=identity.snapshot(sc)
    req=load(request)
    def same_scene():
        return (req.get('instance')==inst and req['live_digest']==snap['digest']
                and all(req[k]==snap[k] for k in ('project_id','lineage_id','revision')))
    if not same_scene():raise ValueError('请求与当前车稿不符。已保留车稿，上次对照仅供参考。')
    status=load(package/'result.json')
    signature=hashlib.sha256(export.canonical(req)).hexdigest()
    pending=json.loads(sc.get('_s3_request_'+inst,'{}'))
    if pending and pending.get('request_sha256')!=signature:
        raise ValueError('已存在更新的请求，不接收旧结果。')
    if (status.get('request_sha256')!=signature or status.get('ok') is not True
          or any(req[k]!=status[k] for k in ('project_id','lineage_id','revision'))):
        raise ValueError('文件属于另一次请求，未登记。')
    # 重新从活稿取形、取色，在内存重建预期请求，不能信任外部请求自填的来源。
    proposed,info=export.expected(sc,inst,req['lod'],req.get('budget'))
    if export.canonical(proposed)!=export.canonical(req):
        raise ValueError('活稿实际导出内容与请求不同，未登记。')
    src=request.parent/'source.json'
    if info!=load(src):raise ValueError('源部位对应表与当前活稿不符。')
    payloads(request,req)
    receipt=sha(package/'result.json')
    source_hash=sha(src)
    wanted={k:v for k,v in snap['parts'].items() if v['instance']==inst}
    links=defaultdict(list)
    source={}
    for row in req['parts']:
        key=row['source_part']
        original=wanted[key]
        if (original['digest']!=row['source_digest'] or original['uid']!=row['source_uid']
                or inst+':'+original['owner_id']!=row['owner_id'] or original['protected']!=row['protected']):
            raise ValueError(key+' 与车稿登记零件不一致。')
        source[row['part_id']]=key
    for row in status['mapping']:
        key=source[row['part_id']]
        if inst+':'+wanted[key]['owner_id']!=row['owner_id']:raise ValueError('归属不同。')
        links[key].append([row['host_id'],row['gia_id']])
    if set(links)!=set(wanted) or set(source)!={r['part_id'] for r in status['mapping']}:
        raise ValueError('有部件未被实际文件覆盖。')
    report=worker(request,package,'--verify')
    if (report['pieces']!=len(status['mapping']) or not report['verification']['source_checked']
            or req!=load(request) or receipt!=sha(package/'result.json') or source_hash!=sha(src)
            or status!=load(package/'result.json')
            or any(sha(package/name)!=value for name,value in status['sha256'].items())):
        raise ValueError('复核期间文件改变，已保留上次登记。')
    payloads(request,req)
    snap=identity.snapshot(sc)
    if not same_scene():raise ValueError('活稿已变，不能登记过期结果。')
    item={'schema':'stage3.bound.v1','package':package.relative_to(ROOT).as_posix(),
          'request':request.relative_to(ROOT).as_posix(),'request_sha256':signature,
          'sha256':{**status['sha256'],'result.json':receipt},'source_sha256':source_hash,
          'revision':req['revision'],'live_digest':req['live_digest'],
          'mapping':dict(links),'format':['host_id','gia_id'],'in_game_verified':False}
    sc['_s3_map_'+inst]=edit.encode(item)
    sc['_s3_export_'+inst]=edit.encode(snap)
    return status['counts']


def current(sc,inst):
    if '_s3_map_'+inst not in sc:return None
    bound=json.loads(sc['_s3_map_'+inst])
    snap=identity.snapshot(sc)
    if snap['digest']!=bound['live_digest'] or snap['revision']!=bound['revision']:
        raise ValueError('活稿有更新，旧对照不再对应当前画面。')
    dest=local(ROOT/bound['package'])
    if 'result.json' not in bound['sha256'] or 'source_sha256' not in bound:
        raise ValueError('早期试改稿缺少完整回读记录，请点「生成并核对千星候选」。')
    if not all(sha(dest/k)==v for k,v in bound['sha256'].items()):
        raise ValueError('已有离线文件发生变化，请重新核对。')
    request=local(ROOT/bound['request'])
    req=load(request)
    if (bound['request_sha256']!=hashlib.sha256(export.canonical(req)).hexdigest()
            or bound['source_sha256']!=sha(request.parent/'source.json')):
        raise ValueError('请求或源部位表已变化，请从当前车稿重新生成。')
    payloads(request,req)
    source={p['part_id']:p['source_part'] for p in req['parts']}
    links=defaultdict(list)
    for row in load(dest/'result.json')['mapping']:
        links[source[row['part_id']]].append([row['host_id'],row['gia_id']])
    if dict(links)!=bound['mapping']:raise ValueError('活稿中的映射与回读不同。')
    return bound


def convert_live(sc,inst,lod='balanced',budget=None):
    """始终从当前画面生成新包。保留所有上次的请求、包和手改。"""
    request,info=export.export_new(sc,inst,lod,budget)
    package=request.parent/'离线候选'
    prev=json.loads(sc.get('_s3_map_'+inst,'{}'))
    args=[]
    if 'package' in prev:
        last=local(ROOT/prev['package'])
        if last.is_dir():args=['--reuse',str(last)]
    worker(request,package,*args)
    counts=bind(sc,inst,request,package)
    return package,counts


def prepare():
    p=argparse.ArgumentParser()
    p.add_argument('--request',type=Path,required=True)
    p.add_argument('--package',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    opt=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or '--factory-startup' not in sys.argv or '--disable-autoexec' not in sys.argv:
        raise RuntimeError('仅用于后台隔离发布。')
    src=local(bpy.data.filepath)
    target=local(opt.out)
    if DRAFT not in src.parents or (WORK not in target.parents and DRAFT not in target.parents) or target.suffix!='.blend':
        raise ValueError('只从本轮试作生成新的工程，绝不覆盖活稿。')
    if target.exists():raise FileExistsError('该车稿已经存在，已原样保留。')
    sc=bpy.context.scene
    if sc.get('s3_variant')!='B' or sc.get('s3_look')!='bay':raise ValueError('车身和用材不符。')
    sc['_s3_sources']=edit.encode({'reference':'原创双门车','silhouette':'B 长车头溜背',
        'finish':'青瓷白顶，保留亮银边','chosen':['silhouette','finish'],'personally_tested':False,
        'scale':'m','front':'-X','up':'+Z'})
    counts=bind(sc,'carB',opt.request,opt.package)
    bpy.context.preferences.filepaths.file_preview_type='NONE'
    target.parent.mkdir(exist_ok=True,parents=True)
    from uuid import uuid4
    tmp=target.with_name('.publish-'+uuid4().hex+'.blend')
    if bpy.ops.wm.save_as_mainfile(filepath=str(tmp),compress=True,copy=True)!= {'FINISHED'}:
        raise RuntimeError('新工程另存失败。')
    bpy.ops.wm.open_mainfile(filepath=str(tmp),use_scripts=False)
    restored=current(bpy.context.scene,'carB')
    if not restored or len(restored['mapping'])!=len(edit.read(bpy.context.scene,'carB')):
        raise ValueError('重开后对应表不完整。')
    if target.exists():raise FileExistsError('已有车稿刚刚存入，保留原样。')
    tmp.rename(target)
    print('BOUND',target,counts)


if __name__=='__main__':prepare()
