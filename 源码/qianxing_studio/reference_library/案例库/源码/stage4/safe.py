"""Fourth-stage path, identity and process boundaries. No legacy recovery operations."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
DRAFT = ROOT / '草稿' / '第四阶段' / 'Codex'
WORK = ROOT / '样板' / '第四阶段'
OUT = ROOT / '成品' / '第四阶段'
VENDOR = ROOT / '源码' / 'stage4_vendor'
BLENDER = Path(r'E:\AI\其他软件\Blender\blender-5.3.0-windows-x64\blender.exe')
ROOTS = (DRAFT, WORK, OUT)


def check_path(path, *, new=False, roots=ROOTS, file=False):
    """Reject links at any level even when the target lies within an allowed root."""
    raw = Path(path)
    if '..' in raw.parts or any(':' in p for p in raw.parts[1 if raw.anchor else 0:]):
        raise ValueError('路径含上级跳转或附加数据流')
    p = raw.absolute()
    if not any(r in p.parents for r in roots):
        raise ValueError(f'路径必须在本项目第四阶段的新目录内。{p}')
    if set(t.casefold() for t in p.parts) & {'.git', 'revisions', '.miliastra_history', '.codex', '.agents'}:
        raise ValueError('不接手历史目录')
    t = ROOT
    for part in p.relative_to(ROOT).parts:
        if part != part.rstrip(' .') or part in ('', '.', '..'):
            raise ValueError('路径段不规范')
        t = t / part
        if t.is_symlink() or (hasattr(t, 'is_junction') and t.is_junction()):
            raise ValueError(f'不接受链接或联接点。{t}')
    if p.resolve() != p or (file and (not p.is_file() or p.stat().st_nlink != 1)):
        raise ValueError(f'缺少独立的本地文件，或路径已被转向。{p}')
    if new and os.path.lexists(p):
        raise FileExistsError(f'保留原有成果，请用新目录或文件。{p}')
    return p


def digest(data):
    return hashlib.sha256(data).hexdigest()


def serialize(obj):
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(',', ':')).encode('utf-8')


def write_new(path, data):
    path = check_path(path, new=True)
    path.parent.mkdir(exist_ok=True, parents=True)
    with path.open('xb') as f:
        f.write(serialize(data) if not isinstance(data, bytes) else data)
        f.flush()
        os.fsync(f.fileno())


def verify_vendor(prefix):
    versions = json.loads((VENDOR/'versions.json').read_text(encoding='utf8'))
    files = {k: v for k, v in versions['files'].items() if k.startswith(prefix + '/')}
    if not files:
        raise ValueError('离线依赖没有登记')
    for f, h in files.items():
        p = check_path(VENDOR/f, roots=(VENDOR,), file=True)
        if digest(p.read_bytes()) != h:
            raise ValueError(f'离线依赖变化，请按来源还原。{f}')
    return versions['commit']


def temp_dir(label):
    p = check_path(DRAFT/label/uuid4().hex[:12], new=True)
    p.mkdir(parents=True)
    return p


def environment(tmp):
    tmp = check_path(tmp, roots=(DRAFT,))
    env = os.environ.copy()
    for k,v in {'TMP':'temp', 'TEMP':'temp', 'USERPROFILE':'home', 'HOME':'home',
                'LOCALAPPDATA':'home/Local', 'APPDATA':'home/Roaming',
                'BLENDER_USER_RESOURCES':'blender', 'BLENDER_USER_CONFIG':'blender/config',
                'BLENDER_USER_SCRIPTS':'blender/scripts', 'BLENDER_USER_EXTENSIONS':'blender/extensions',
                'CUDA_CACHE_PATH':'cuda', 'OPTIX_CACHE_PATH':'optix', 'XDG_CACHE_HOME':'cache',
                'PYTHONPYCACHEPREFIX':'pycache'}.items():
        p = tmp/v
        p.mkdir(parents=True, exist_ok=True)
        env[k] = str(p)
    env.update(PYTHONDONTWRITEBYTECODE='1', PYTHONUTF8='1', STAGE4_PYTHON=sys.executable,
               STAGE4_SESSION=str(tmp),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1')
    return env


def memory():
    if sys.platform!='win32':return 0
    import ctypes
    status=(ctypes.c_ulong*16)()
    status[0]=64
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise RuntimeError('无法读取内存占用率')
    return int(status[1])


def room():
    load=memory()
    if load>=90:raise RuntimeError(f'当前内存已占用 {load}%，稍后可在本项目内重试。已保存的稿件可继续查看。')
    return load


def blender_args(script, *args, blend=None, background=True):
    exe = BLENDER if BLENDER.is_file() else shutil.which('blender')
    if not exe:
        raise FileNotFoundError('需要 Blender 5.3，可打开既有离线网页和对照。')
    cmd = [str(exe), '--factory-startup', '--offline-mode', '--disable-autoexec',
           '-noaudio', '--gpu-backend', 'opengl', '--threads', '2']
    if background:
        cmd.append('--background')
    cmd += ['--python-exit-code','1','--python-expr',
            'import sys,bpy; sys.dont_write_bytecode=True; bpy.context.preferences.view.show_splash=False; bpy.context.preferences.filepaths.file_preview_type="NONE"']
    if blend:
        p = check_path(blend, roots=(WORK, DRAFT), file=True)
        if p.suffix.lower() != '.blend':
            raise ValueError('须为独立的第四阶段 .blend 工程')
        cmd += [str(p)]
    return cmd + ['--python', str(script), '--', *(str(x) for x in args)]


def run_blender(script, *args, blend=None, folder=None, timeout=360):
    tmp = folder or temp_dir('后台')
    cmd = blender_args(script, *args, blend=blend)
    r = subprocess.run(cmd, cwd=ROOT, env=environment(tmp), stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=timeout)
    log = tmp/'运行.log'
    write_new(log, r.stdout)
    if r.returncode:
        raise RuntimeError(f'Blender 未完成。{log}\n{r.stdout.decode("utf-8","replace")[-2200:]}')
    return r.stdout.decode('utf-8','replace')
