"""双击打开独立的第四阶段副本。只在本次进程启用“改店”侧栏。"""
from pathlib import Path
from datetime import datetime
from uuid import uuid4
import os,sys,subprocess,re,json
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4.safe import ROOT,DRAFT,WORK,check_path,write_new,temp_dir,digest,environment,blender_args,room

HERE=Path(__file__).resolve().parent
BASE=WORK/'小店'/'临水茶铺.blend'
EDITABLE=(BASE.parent/'试改',BASE.parent/'续改')
RESUME=EDITABLE[1]/BASE.name
TRIAL=DRAFT/'实窗'
SESSIONS=DRAFT/'改店进程'


def receipt(path,src,stamp,version):
    """把留底与当时的独立副本、保存位置和实物绑定，原工作文件后来可以不存在。"""
    p=check_path(path,roots=(SESSIONS,TRIAL),file=True)
    src=check_path(src,roots=(*EDITABLE,TRIAL),file=True)
    if digest(p.read_bytes())!=stamp:raise ValueError('留底已变化，保留上次可用稿')
    suffix=3 if p.parent.parent.name=='保存前' else 2
    write_new(p.with_suffix('.blend.json'),dict(schema='stage4.backup.v1',
              location='/'.join(p.parts[-suffix:]),source=src.relative_to(ROOT).as_posix(),
              sha256=stamp,version=version))


def recover(p):
    """只接受指定目录内已登记的留底。重读后开另一份工作稿，保留现场。"""
    p=check_path(p,roots=(SESSIONS,),file=True)
    run,*rel=p.relative_to(SESSIONS).parts
    if (not re.fullmatch('[0-9a-f]{12}',run) or p.suffix.lower()!='.blend' or not (
        len(rel)==2 and rel[0] in ('自动留底','手动留底') or
        len(rel)==3 and rel[0]=='保存前' and re.fullmatch('[0-9a-f]{32}',rel[1]))):
        raise ValueError('只接手改店窗口的已登记留底')
    r=json.loads(check_path(p.with_suffix('.blend.json'),roots=(p.parent,),file=True).read_bytes())
    if (r.get('schema')!='stage4.backup.v1' or r.get('location')!='/'.join(rel)
            or r.get('sha256')!=digest(p.read_bytes())):
        raise ValueError('留底的身份或内容不符。未改现场')
    from stage4.bridge import job
    fresh=job('inspect',p)['report']
    if r.get('version')!=fresh['version'] or digest(p.read_bytes())!=r['sha256']:
        raise ValueError('重开后部位有差异，保留现场')
    out=EDITABLE[1]/('找回-'+datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid4().hex[:8]+'.blend')
    buf=check_path(p,roots=(SESSIONS,),file=True).read_bytes()
    if digest(buf)!=r['sha256']:raise ValueError('留底在恢复时变化')
    write_new(check_path(out,roots=EDITABLE,new=True),buf)
    return out,False


def copy_to(src,dest,*,roots=EDITABLE):
    src=check_path(src,roots=(BASE.parent,DRAFT),file=True)
    dest=check_path(dest,new=True,roots=roots)
    if src.suffix.lower()!='.blend' or dest.suffix.lower()!='.blend':raise ValueError('仅处理 .blend')
    data=src.read_bytes()
    write_new(dest,data)
    if digest(dest.read_bytes())!=digest(src.read_bytes()):raise ValueError('复制期间来源有变化，保留两份内容')
    return dest


def resolve(args):
    if args==['--try']:
        name='听潮试改-'+datetime.now().strftime('%Y%m%d-%H%M%S-')+uuid4().hex[:5]+'.blend'
        return copy_to(BASE,EDITABLE[0]/name),True
    if len(args)>1:raise ValueError('一次只继续一份工作稿')
    if not args and not RESUME.exists():return copy_to(BASE,RESUME),True
    f=check_path(args[0] if args else RESUME,file=True,roots=(BASE.parent,SESSIONS))
    if SESSIONS in f.parents:return recover(f)
    if reference_source(f):
        return copy_to(f,EDITABLE[1]/(f.stem+'-'+uuid4().hex[:10]+'.blend')),True
    f=check_path(f,file=True,roots=EDITABLE)
    if f.suffix.lower()!='.blend':raise ValueError('请拖入试改或续改目录的第四阶段小店 .blend')
    same=BASE.is_file() and digest(f.read_bytes())==digest(check_path(BASE,file=True).read_bytes())
    return f,same


def reference_source(p):
    return p.suffix.lower()=='.blend' and (
        p in (BASE,BASE.with_name('红瓦深廊.blend')) or p.parent==BASE.parent/'改稿')


def command(path,tmp,fork,*,probe=None,env_extra=None):
    env=environment(tmp)
    path=check_path(path,roots=(TRIAL,) if probe else EDITABLE,file=True)
    if path.suffix.lower()!='.blend':raise ValueError('选择内容不是独立活稿')
    env.update(STAGE4_OPEN=str(path),STAGE4_OPEN_HASH=digest(path.read_bytes()),
               STAGE4_FORK='1' if fork else '0')
    if env_extra:env.update(env_extra)
    cmd=blender_args(HERE/'panel.py',blend=path,background=False)
    if probe:
        test=check_path(probe,roots=(ROOT/'测试'/'第四阶段',),file=True)
        if test.name!='test_window.py':raise ValueError('只允许隔离实窗复核')
        n=cmd.index('--python-exit-code')
        cmd[n:n]=['--enable-event-simulate','--no-window-focus','--window-geometry','100','90','1440','900']
        cmd[-1:-1]=['--python',str(test)]
    return cmd,env


def start(args):
    room()
    p,fork=resolve(args)
    tmp=temp_dir('改店进程')
    cmd,env=command(p,tmp,fork)
    if fork and args and args!=['--try']:
        src=check_path(args[0],roots=(BASE.parent,),file=True)
        if reference_source(src):env['STAGE4_PARENT']=str(src)
    log=tmp/'启动.log'
    with log.open('xb') as fd:
        proc=subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=fd,stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    try:code=proc.wait(4.)
    except subprocess.TimeoutExpired:
        print('已在独立 Blender 启动',p)
        return
    if code:raise RuntimeError(f'未能完成启动。记录保存在 {log}')


if __name__=='__main__':
    try:start(sys.argv[1:])
    except Exception as e:
        print('已保留原稿。'+str(e),file=sys.stderr)
        raise SystemExit(1)
