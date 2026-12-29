"""通过第四阶段入口产生、复核、重建本次车稿。失败的中间结果只留在车的草稿。"""
from __future__ import annotations
from datetime import datetime
import subprocess
import bpy
from stage3_car import identity,edit
from .paths import *
from . import draft,glazing,sight,web

def worker(request,package,*,verify=False,reuse=None):
    session_guard(False)
    check_memory()
    py=Path(os.environ['STAGE4_CAR_PYTHON'])
    guard(py.is_file() and py.name.lower() in ('python.exe','python3.exe'),'找不到本次启动使用的本机 Python。')
    req=scoped(request,(DRAFT,WORK))
    out=scoped(package,(DRAFT,OUTPUT),new=not verify)
    cmd=[str(py),'-B','-X','utf8',str(ROOT/'源码'/'stage4_convert.py'),'--request',str(req),'--out-dir',str(out)]
    if verify:cmd.append('--verify')
    elif reuse:cmd.extend(['--reuse',str(scoped(reuse,(DRAFT,OUTPUT)))])
    result=subprocess.run(cmd,env=os.environ.copy(),cwd=ROOT,stdin=subprocess.DEVNULL,
             stdout=subprocess.PIPE,stderr=subprocess.PIPE,encoding='utf8',errors='replace',
             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:reply=json.loads(result.stdout if result.stdout else result.stderr)
    except ValueError as exc:raise ValueError('离线生成没有返回可验证的结果。'+result.stderr[-220:]) from exc
    if result.returncode or not reply.get('ok'):
        raise ValueError('生成中止。'+'，'.join(reply.get('errors',[])))
    guard(all(reply['verification'].get(k) for k in ('source_checked','node','python')) and
          reply.get('in_game_verified') is False,'缺少离线回读验证。')
    return reply


def get_delivery(sc,*,strict=True):
    if not sc.get('s4_delivery'):return None
    rec=json.loads(sc['s4_delivery'])
    guard(rec.get('schema')=='stage4.car.link.v1','输出登记损坏。')
    guard(rec['project_id']==sc['s3_project'] and rec['lineage_id']==sc['s3_lineage'],'候选来自别的车稿。')
    base=scoped(ROOT/rec['directory'],(OUTPUT,DRAFT))
    r=scoped(base/'转换请求'/'request.json',(base,))
    guard(sha(r)==rec['request_sha256'],'原转换请求已被替换，请保留原包。')
    if strict:
        now=identity.snapshot(sc)
        guard(now['digest']==rec['digest'] and now['revision']==rec['revision'] and glazing.state(sc)==rec['closed'],
              '活稿已有变化。旧包仍在，先为这次改稿生成并核对候选。')
    for key,f in rec['files'].items():
        guard(sha(scoped(base/key,(base,)))==f,'本地输出已变化，未把旧件当作新结果。')
    return base,rec


def create(sc,lod,*,optimize=True,roof=False,budget=0,output=OUTPUT):
    """按活稿新建可追溯目录。每次生成都先核验，再登记。"""
    session_guard(False)
    guard(not isinstance(budget,bool) and isinstance(budget,int) and budget>=0,'预算必须是非负整数。')
    where=scoped(output,(DRAFT,OUTPUT))
    if where!=OUTPUT:guard(DRAFT in where.parents,'试验输出必须在自己的草稿中。')
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:7]
    stage=scoped(DRAFT/'正在核对'/stamp,new=True)
    base=scoped(where/stamp,new=True)
    before=identity.snapshot(sc)
    closed=glazing.state(sc)
    try:
        previous=get_delivery(sc,strict=False)
        no_cache=None
    except (ValueError,OSError,KeyError,TypeError) as exc:
        previous=None
        no_cache=str(exc)[:240]
    request=draft.extract(sc,lod,stage/'转换请求',optimize=optimize,roof=roof,budget=budget or None)
    package=stage/'千星候选'
    info=worker(request,package,reuse=previous[0]/'千星候选' if previous else None)
    verify=worker(request,package,verify=True)
    guard(info['verification']==verify['verification'] and info['counts']['pieces']==verify['pieces']
          and all(info[k]==verify[k] for k in ('project_id','lineage_id','revision'))
          and info['request_sha256']==sha(request)
          and all(sha(scoped(package/k,(package,)))==s for k,s in info['sha256'].items()),
          '生成和复核对应不同文件。')
    if closed:
        drop=edit.height(glazing.car(sc)['roof.skin'])
        live,labels=sight.live_tree(sc)
        first=sight.measure(live,labels,drop,spacing=.032,rings=47,count=331)
        del live,labels
        data=sight.candidate(package,drop)
        data['source_rays']=first
        record(stage/'遮挡复核.json',data)
        guard(data['hash']==info['sha256']['candidate.gia'] and first['open']==data['open']==data['edges']['open']==0,
              '当前改动可能露出座舱。本次未发出，原成果仍在。')
    web.current(sc,request,package,stage/'同角度对照.html')
    guard(before==identity.snapshot(sc) and closed==glazing.state(sc),'当前车稿已改变，请按新稿再生成。')
    rec={k:before[k] for k in ('digest','revision','project_id','lineage_id')}
    cells={f'千星候选/{k}':v for k,v in info['sha256'].items()}
    cells.update({'千星候选/result.json':sha(package/'result.json'),'同角度对照.html':sha(stage/'同角度对照.html'),
                  '转换请求/source.json':sha(stage/'转换请求'/'source.json')})
    if closed:cells['遮挡复核.json']=sha(stage/'遮挡复核.json')
    cells.update({'转换请求/'+p['glb']:p['glb_sha256'] for p in load(request)['parts'] if p['kind']=='mesh'})
    rec.update(schema='stage4.car.link.v1',directory=base.relative_to(ROOT).as_posix(),files=cells,
               request_sha256=info['request_sha256'],counts=info['counts'],lod=lod,revised_shell=optimize,
               local_roof=roof,closed=closed,in_game_verified=False,previous_not_reused=no_cache)
    record(stage/'本次核对.json',rec)
    base.parent.mkdir(parents=True,exist_ok=True)
    scoped(base,new=True)
    stage.rename(base)
    sc['s4_delivery']=edit.encode(rec)
    return base,rec
