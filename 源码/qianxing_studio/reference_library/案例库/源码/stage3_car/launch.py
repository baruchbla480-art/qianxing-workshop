"""以新 Blender 进程打开项目内的车稿。用户手改和试改副本互不替换。"""
from datetime import datetime
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

ROOT=Path(__file__).resolve().parents[2]
WORK=ROOT/'样板'/'第三阶段'/'汽车'
TEMP=ROOT/'草稿'/'第三阶段'/'Codex'/'启动'
BLENDER=Path(r'E:\AI\其他软件\Blender\blender-5.3.0-windows-x64\blender.exe')
PANEL=Path(__file__).with_name('panel.py')


def environment(tmp):
    tmp=tmp.resolve()
    if not tmp.is_relative_to(ROOT/'草稿'/'第三阶段'/'Codex'):
        raise ValueError('临时目录须在第三阶段的本项目工作区内。')
    tmp.mkdir(parents=True,exist_ok=False)
    env=os.environ.copy()
    for key,sub in {'TMP':'temp','TEMP':'temp','USERPROFILE':'profile','HOME':'profile',
                    'APPDATA':'profile/Roaming','LOCALAPPDATA':'profile/Local',
                    'BLENDER_USER_RESOURCES':'blender','BLENDER_USER_CONFIG':'blender/config',
                    'BLENDER_USER_SCRIPTS':'blender/scripts','BLENDER_USER_EXTENSIONS':'blender/extensions',
                    'OPTIX_CACHE_PATH':'optix','CUDA_CACHE_PATH':'cuda',
                    'PYTHONPYCACHEPREFIX':'pycache'}.items():
        dest=tmp/sub
        dest.mkdir(parents=True,exist_ok=True)
        env[key]=str(dest)
    env['PYTHONDONTWRITEBYTECODE']='1'
    env['STAGE3_PYTHON']=sys.executable
    env['PYTHONUTF8']='1'
    return env


def copy_for_try(src,dirpath):
    if not dirpath.resolve().is_relative_to(WORK) or not src.resolve().is_relative_to(WORK):
        raise ValueError('车稿和试改目录应保存在项目汽车目录。')
    dirpath.mkdir(parents=True,exist_ok=True)
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S')
    dest=dirpath/f'试改-{stamp}-{uuid.uuid4().hex[:4]}.blend'
    with src.open('rb') as inp,dest.open('xb') as out:shutil.copyfileobj(inp,out)
    return dest


def resolve(args):
    path=WORK/'溜背车.blend'
    if len(args)>1:raise ValueError('每次只打开一个车稿。')
    if args and args[0]!='--try':
        path=Path(args[0]).resolve()
    if not path.resolve().is_relative_to(WORK) or path.suffix.lower()!='.blend' or not path.is_file():
        raise ValueError('请选择本项目“样板/第三阶段/汽车”里的 .blend 车稿。')
    if args==['--try']:path=copy_for_try(path,WORK/'试改')
    return path


def command(path,*,background=False,probe=None):
    if not BLENDER.is_file():raise FileNotFoundError(f'本机 Blender 入口未找到 {BLENDER}')
    args=[str(BLENDER),'--factory-startup','--offline-mode','--disable-autoexec','-noaudio','--gpu-backend','opengl']
    if background:args+=['--background']
    if probe:
        args+=['--enable-event-simulate','--no-window-focus','--window-maximized']
    args+=['--python-exit-code','1','--python-expr','import bpy; bpy.context.preferences.view.show_splash=False',
           str(path),'--python',str(PANEL)]
    if probe:args+=['--python',str(probe)]
    return args


def main():
    data=resolve(sys.argv[1:])
    tmp=TEMP/uuid.uuid4().hex[:12]
    env=environment(tmp)
    # 新实例自己的控制台，不借用正在工作的 Blender 或端口。
    with (tmp/'启动.log').open('xb') as log:
        p=subprocess.Popen(command(data),cwd=ROOT,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        try:
            rc=p.wait(timeout=3.5)
            if rc:raise RuntimeError(f'Blender 未能启动。详见 {tmp / "启动.log"}')
        except subprocess.TimeoutExpired:pass
    print('已在独立 Blender 打开',data)

if __name__=='__main__':
    try:main()
    except Exception as exc:
        print(str(exc),file=sys.stderr)
        raise SystemExit(1)
