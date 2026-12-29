"""动画文件放在独立临时目录，无 UI、用户设置和作者会话。只返回骨骼位姿流。"""
from pathlib import Path
import os,subprocess,uuid,shutil
import bpy
from ..config import WORK
from ..bridge.jobs import _sandbox


def convert(data,ext):
    if ext not in {'.fbx','.dae'}:raise ValueError('未知的骨架格式')
    if ext=='.fbx' and not data.startswith(b'Kaydara FBX Binary'):raise ValueError('仅接受二进制 FBX')
    WORK.mkdir(exist_ok=True,parents=True)
    folder=WORK/('动作读取_'+uuid.uuid4().hex)
    folder.mkdir()
    home=str(folder)
    try:
        (folder/('input'+ext)).write_bytes(data)
        args=[bpy.app.binary_path,'--background','--factory-startup','--offline-mode','--disable-autoexec',
              '--threads','2','--python-exit-code','9','--python',str(Path(__file__).with_name('motion_reader.py'))]
        run=subprocess.run(args,cwd=home,env=_sandbox(folder),timeout=90,stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if run.returncode:
            err=run.stdout.decode('utf8','replace').splitlines()
            raise ValueError('骨架解码失败 '+next((s for s in reversed(err) if 'Error:' in s and 'script failed' not in s),'文件格式或内容不支持'))
        out=folder/'pose.glb'
        if out.stat().st_size>48*1024**2:raise ValueError('动作数据过长，请拆段')
        return out.read_bytes()
    finally:
        if folder.resolve()==folder and folder.parent==WORK and not folder.is_symlink():
            shutil.rmtree(folder)
