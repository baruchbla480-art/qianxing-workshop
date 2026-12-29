"""只启动新的隔离 Blender 进程。参数文件和用户草稿不共用路径。"""
from pathlib import Path
import subprocess,sys,os,json
from uuid import uuid4
from .model import safe,ROOT,WORK,TMP,digest
from .pack import write
from stage4.safe import room,blender_args
HERE=Path(__file__).parent

def job(action,src=None,dest=None,**kw):
    room()
    d=safe(TMP/'进程'/uuid4().hex[:12],new=True)
    d.mkdir(parents=True)
    env=os.environ.copy()
    for key,name in dict(TEMP='tmp',TMP='tmp',HOME='home',USERPROFILE='home',LOCALAPPDATA='local',APPDATA='roaming',
                         BLENDER_USER_RESOURCES='blender',BLENDER_USER_CONFIG='blender/config',BLENDER_USER_SCRIPTS='blender/scripts',
                         BLENDER_USER_EXTENSIONS='blender/extensions',CUDA_CACHE_PATH='cuda',OPTIX_CACHE_PATH='optix',XDG_CACHE_HOME='cache',
                         PYTHONPYCACHEPREFIX='pycache').items():
        (d/name).mkdir(exist_ok=True,parents=True);env[key]=str(d/name)
    env.update(PYTHONDONTWRITEBYTECODE='1',PYTHONUTF8='1',OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',HARBOR_PYTHON=sys.executable)
    ui=action in ('open','window')
    cmd=blender_args(HERE/'blender.py',d,background=not ui)
    if ui:cmd[1:1]=['--window-geometry','20','30','1200','820']
    if action=='window':cmd[1:1]=['--enable-event-simulate']
    if src:
        src=safe(src,file=True)
        if src.suffix.lower()!='.blend':raise ValueError('须为本轮 .blend 工作副本')
        if action=='open' and WORK/'续改' not in src.parents:raise ValueError('只能打开续改副本')
        kw['before']=digest(src.read_bytes())
        cmd[cmd.index('--python'):cmd.index('--python')]=[str(src)]
    if dest:
        dest=safe(dest,new=True)
        if dest.suffix!='.blend':raise ValueError('保存目标须为 .blend')
        dest.parent.mkdir(parents=True,exist_ok=True);kw['dest']=str(dest)
    write(d/'job.json',dict(action=action,**kw))
    with (d/'blender.log').open('xb') as log:
        child=subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if action=='open':return str(src)
        if child.wait(timeout=200) or not (d/'result.json').exists():
            raise RuntimeError(str(d)+'\n'+(d/'blender.log').read_text('utf8','replace')[-1500:])
    if src and digest(src.read_bytes())!=kw['before']:raise ValueError('处理期间源文件改变，副本未发布')
    return json.loads((d/'result.json').read_bytes())

