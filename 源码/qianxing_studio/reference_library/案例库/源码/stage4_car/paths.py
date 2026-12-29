"""车的隔离目录、安全写入和本机依赖。第三阶段只作为只读对照。"""
from __future__ import annotations
import os, sys, hashlib, json, subprocess, uuid, ctypes
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]
SRC=ROOT/'源码'/'stage4_car'
WORK=ROOT/'样板'/'第四阶段'/'汽车'
PUBLIC=ROOT/'成品'/'第四阶段'/'汽车'
DRAFT=ROOT/'草稿'/'第四阶段'/'Codex'/'汽车'
TESTS=ROOT/'测试'/'第四阶段'/'汽车'
BASE=ROOT/'样板'/'第三阶段'/'汽车'
OLD=ROOT/'成品'/'第三阶段'/'千星候选'
BLENDER=Path(r'E:\AI\其他软件\Blender\blender-5.3.0-windows-x64\blender.exe')
BASE_HASH='12197ee1ee349d183a80ec8961109995384b7c689f29d45e43b4e5f9310ec363'
BASE_DIGEST='59c369a03b41044fe7f98ea2b83b58779ac1f4df9f5eca84688b43b30e90aacb'
ART=WORK/'青瓷关窗车.blend'
TRY=WORK/'试改'/'关窗试改.blend'
EDIT=WORK/'续改'/'青瓷车.blend'
EDITABLE=(WORK/'试改',WORK/'续改')
OUTPUT=WORK/'本地输出'
PROJECT='tideline-car-static'
CAT={'balanced':'均衡','light':'省件'}
ORIG={'balanced':'原高','light':'原高省件'}
CABIN={'seat','steer','inside'}
OUTER={'arch','shell','bonnet'}
WINDS=('glass.front.pane','glass.rear.pane')
SIDE=('window.l','window.r')
BAFFLES=('screen.l','screen.r')


def guard(test,why):
    if not test:raise ValueError(why)


def check_memory():
    if sys.platform=='win32':
        buf=(ctypes.c_ulong*16)()
        buf[0]=64
        guard(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(buf)),'无法取得内存使用率')
        if buf[1]>=90:raise MemoryError(f'内存已占用 {buf[1]}%，停止本次后台工作。')
        return int(buf[1])


def scoped(path,roots=(WORK,DRAFT,PUBLIC),*,new=False):
    raw=Path(path)
    guard('..' not in raw.parts and not any(':' in p or p.endswith((' ','.')) for p in raw.parts[int(bool(raw.anchor)):]),
          '拒绝上级目录跳转、特殊路径或附加数据流。')
    path=raw.absolute()
    guard(any(b in path.parents or b==path for b in roots),'不在第四阶段车稿目录内。')
    guard(path.resolve()==path,'拒绝跨目录链接。')
    guard(not {p.casefold() for p in path.parts}&{'.git','.miliastra_history','revisions','.agents','.codex'},'拒绝访问历史。')
    for item in (path,*path.parents):
        if item==ROOT:break
        guard(not item.is_symlink() and not (hasattr(item,'is_junction') and item.is_junction()),'不接受目录联接或符号链接。')
    if path.is_file():guard(path.stat().st_nlink==1,'不接管硬链接。')
    if new:guard(not os.path.lexists(path),f'已有文件或目录，未覆盖 {path}')
    return path


def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()


def canon(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode('utf8')


def write(path,blob):
    p=scoped(path,new=True)
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open('xb') as f:f.write(blob)
    return p


def record(path,data):
    return write(path,canon(data))


def load(path):
    return json.loads(Path(path).read_text('utf-8-sig'))


def environment(temp):
    d=scoped(temp,(DRAFT,),new=True)
    d.mkdir(parents=True)
    env=os.environ.copy()
    for key,sub in {'TMP':'temp','TEMP':'temp','USERPROFILE':'profile','HOME':'profile',
                    'APPDATA':'profile/Roaming','LOCALAPPDATA':'profile/Local',
                    'BLENDER_USER_RESOURCES':'blender','BLENDER_USER_CONFIG':'blender/config',
                    'BLENDER_USER_SCRIPTS':'blender/scripts','BLENDER_USER_EXTENSIONS':'blender/extensions',
                    'OPTIX_CACHE_PATH':'optix','CUDA_CACHE_PATH':'cuda','MESA_SHADER_CACHE_DIR':'mesa',
                    'PYTHONPYCACHEPREFIX':'pycache'}.items():
        dest=d/sub
        dest.mkdir(parents=True,exist_ok=True)
        env[key]=str(dest)
    env.update(PYTHONDONTWRITEBYTECODE='1',STAGE4_CAR_PYTHON=sys.executable,PYTHONUTF8='1',
               STAGE4_CAR_SESSION=str(d),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
    return env


def isolated(script,argv=(),*,blend=None,gui=False):
    check_memory()
    guard(BLENDER.is_file(),'本机缺少 Blender 5.3.0。')
    d=DRAFT/'进程'/uuid.uuid4().hex[:12]
    env=environment(d)
    args=[str(BLENDER),'--factory-startup','--offline-mode','--disable-autoexec','-noaudio',
          '--gpu-backend','opengl','--threads','1','--python-exit-code','1']
    if not gui:args.append('--background')
    else:args.extend(['--python-expr','import bpy; bpy.context.preferences.view.show_splash=False'])
    if blend:
        p=scoped(blend,(DRAFT,WORK))
        guard(p.suffix.lower()=='.blend' and p.is_file(),'请指定本项目第四阶段的独立车稿。')
        args.append(str(p))
    args.extend(['--python',str(scoped(script,(SRC,TESTS))),'--',*map(str,argv)])
    with (d/'启动.log').open('xb') as fp:
        child=subprocess.Popen(args,cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=fp,stderr=subprocess.STDOUT,
                               creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if gui:
        try:rc=child.wait(timeout=3.5)
        except subprocess.TimeoutExpired:return
    else:rc=child.wait()
    log=(d/'启动.log').read_text('utf8',errors='replace')
    print(d/'启动.log',flush=True)
    if rc:
        print(log[-3200:])
        raise RuntimeError(f'隔离 Blender 退出码 {rc}')
    print(log[-820:])


def session_guard(background=True):
    import bpy
    guard((not background or bpy.app.background) and '--factory-startup' in sys.argv and
          '--disable-autoexec' in sys.argv and '--offline-mode' in sys.argv,
          '只在新建的隔离 Blender 中运行。')
    d=scoped(os.environ['STAGE4_CAR_SESSION'],(DRAFT,))
    guard(Path(os.environ['TEMP']).parent==d and d.is_dir(),'临时目录不属于当前隔离实例。')


def original_copy(where):
    src=BASE/'溜背车.blend'
    guard(src.resolve()==src and sha(src)==BASE_HASH,'原高车稿已变化，未改动原件。')
    p=write(scoped(where,(DRAFT,),new=True),src.read_bytes())
    guard(sha(p)==BASE_HASH,'新副本摘要不符。')
    return p
