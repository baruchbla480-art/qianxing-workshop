"""新启动的改店窗口。保存、计时快照、交付子进程均限于本次工作区。"""
import json,os,sys,subprocess,time,traceback
from pathlib import Path
from uuid import uuid4
import bpy
from .safe import DRAFT,WORK,ROOT,write_new,digest,check_path,serialize,room
from .launch import EDITABLE,TRIAL,BASE,HERE,reference_source,receipt
from . import live

opened=None
disk_version=None
folder=None
last_copy=None
latest=None
running=None
busy=False
status=''


def own(*,disk=True):
    if (bpy.app.background or not all(s in sys.argv for s in ('--factory-startup','--offline-mode','--disable-autoexec')) or
        Path(os.environ.get('TEMP','.')).parent!=folder or not folder.is_dir()):
        raise ValueError('只在“试改茶铺”或“继续编辑茶铺”新开的独立窗口使用')
    scopes=(TRIAL,) if '--enable-event-simulate' in sys.argv else EDITABLE
    file=check_path(bpy.data.filepath,roots=scopes,file=True)
    if opened is None or opened[0]!=file or file.suffix.lower()!='.blend':
        raise ValueError('窗口已切换。请保留工作稿，从续改入口重新打开')
    if disk:live.check_source(opened)
    return file


def save(*,initial=False):
    global opened,last_copy,disk_version
    file=own()
    sc=bpy.context.scene
    before=live.snapshot(sc)
    live.check_images(file)
    if not initial:
        backup=folder/'保存前'/uuid4().hex/(file.stem+'.blend')
        write_new(backup,file.read_bytes())
        if digest(backup.read_bytes())!=opened[1]:raise ValueError('保存期间发现磁盘版本变化')
        receipt(backup,file,opened[1],disk_version)
    live.setup_preferences()
    live.check_source(opened)
    if bpy.ops.wm.save_mainfile(check_existing=False,compress=True)!={'FINISHED'}:raise ValueError('保存未完成，保留历史副本')
    opened=(file,digest(file.read_bytes()))
    if live.snapshot(sc)!=before:raise ValueError('保存后实物有变化，先核对保存前的副本')
    last_copy=disk_version=before['version']
    return file


def checkpoint(sc,path,*,snapshot=None):
    file=own(disk=False)
    snap=snapshot or live.snapshot(sc)
    res=live.save_as(sc,path)
    receipt(path,file,res['sha256'],snap['version'])
    return snap['version']


def keep_scene(sc):
    """主动留底时也能保住尚未登记的物件。不能追溯的现场只作人工核对。"""
    own(disk=False)
    name='现场-'+time.strftime('%H%M%S')+'-'+uuid4().hex[:8]+'.blend'
    try:snap=live.snapshot(sc)
    except ValueError as exc:
        p=folder/'待核对现场'/name
        live.save_as(sc,p)
        return p,str(exc)
    p=folder/'手动留底'/name
    checkpoint(sc,p,snapshot=snap)
    return p,None


def autosave():
    global last_copy,status
    if busy or not bpy.data.is_dirty or bpy.context.mode!='OBJECT':return 30.
    try:
        own(disk=False)
        sc=bpy.context.scene
        snap=live.snapshot(sc)
        if snap['version']!=last_copy:
            target=folder/'自动留底'/('手改-'+time.strftime('%H%M%S-')+uuid4().hex[:6]+'.blend')
            last_copy=checkpoint(sc,target,snapshot=snap)
            status='手改已留底 · '+time.strftime('%H:%M')
    except Exception as exc:
        status='有待核对的手改，请先另存副本'
        print('自动留底暂缓',exc,flush=True)
    return 90.


def initialize():
    global folder,opened,last_copy,disk_version
    folder=check_path(os.environ['STAGE4_SESSION'],roots=(DRAFT,))
    opened=(Path(os.environ['STAGE4_OPEN']),os.environ['STAGE4_OPEN_HASH'])
    own()
    sc=bpy.context.scene
    st=live.state(sc)
    live.setup_preferences()
    snap=live.snapshot(sc)
    if os.environ.get('STAGE4_FORK')=='1':
        parent=Path(os.environ.get('STAGE4_PARENT',str(BASE)))
        if '--enable-event-simulate' not in sys.argv and (not reference_source(parent) or
            digest(check_path(parent,roots=(WORK/'小店',),file=True).read_bytes())!=opened[1]):
            raise ValueError('只能为刚从基准稿复制的独立试改建立新代次')
        st['based_on']={**live.identity(st),'version':snap['version'],'blend_sha256':opened[1]}
        st['lineage_id']=uuid4().hex
        sc['s4_lineage']=st['lineage_id']
        live.store(sc,st)
        if live.snapshot(sc)['parts']!=snap['parts']:raise ValueError('建立副本后部位出现差异')
        save(initial=True)
    else:last_copy=disk_version=snap['version']
    bpy.app.timers.register(autosave,first_interval=95.)


def redraw():
    for a in bpy.context.screen.areas if bpy.context.screen else []:
        if a.type=='VIEW_3D':a.tag_redraw()


def monitor():
    global running,status,latest
    if running is None:return None
    pr,d,src=running
    if pr.poll() is None:
        try:status='本地导出 · '+check_path(d/'步骤.txt',file=True).read_text('utf8')[-26:]
        except (OSError,ValueError):pass
        redraw()
        return 1.
    running=None
    try:
        rec=json.loads(check_path(d/'结果.json',file=True).read_bytes())
        if pr.returncode or rec.get('ok') is not True:raise ValueError(rec.get('error','导出中断，原稿未动'))
        if digest(check_path(d/'实物对照.html',file=True).read_bytes())!=rec['html']:
            raise ValueError('对照页面已经变化，请重新核对')
        if digest(check_path(d/'工作快照.blend',file=True).read_bytes())!=rec['blend_sha256']:
            raise ValueError('导出快照已变，未使用')
        latest=d
        counts=rec['counts']
        status=f"快照 {counts['decorations']} 件 · {counts['hosts']} 组"
        if src!=live.snapshot(bpy.context.scene)['version']:status='已有新改动，结果为此前快照'
    except Exception as e:
        print('本次输出未登记',str(e),d,flush=True)
        status='未发包 · '+str(e)[:40]
    redraw()
    return None


def start_build(sc):
    global running,status
    own()
    if running:raise ValueError('上一次交付还未结束')
    room()
    p=live.snapshot(sc)
    d=folder/'本地候选'/uuid4().hex[:10]
    file=d/'工作快照.blend'
    saved=live.save_as(sc,file,opened)
    write_new(d/'任务.json',dict(input=saved,level=sc.s4_level,budget=sc.s4_budget,version=p['version']))
    with (d/'进程.log').open('xb') as fd:
        proc=subprocess.Popen([os.environ['STAGE4_PYTHON'],'-X','utf8','-B',str(HERE/'build_local.py'),str(d)],
             cwd=ROOT,stdin=subprocess.DEVNULL,stdout=fd,stderr=subprocess.STDOUT,
             creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    running=(proc,d,p['version'])
    status='正在重读副本'
    bpy.app.timers.register(monitor,first_interval=.7)


def cancel_build():
    global status
    if not running:raise ValueError('当前没有在制作的本地包')
    _,d,_=running
    if not (d/'取消').exists():write_new(d/'取消',b'cancel')
    status='等待当前步骤安全结束'
