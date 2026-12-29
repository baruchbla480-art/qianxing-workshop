"""由 stage4_tool 或隔离进程调用，禁止在已经打开的 Blender 内执行。"""
from pathlib import Path
import sys
import json
sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import bpy
from stage4.safe import check_path,write_new,DRAFT
from stage4 import live,studio
from stage4.scene import parameters


def run(args):
    if not bpy.app.background:raise RuntimeError('后台任务不接手打开的窗口')
    file=check_path(args[0],file=True,roots=(DRAFT,))
    conf=json.loads(file.read_bytes())
    kind=conf['op']
    guard=conf.get('guard')
    live.check_source(guard)
    if kind=='new':
        sc=live.initialize(parameters(**conf.get('p',{})))
    else:
        if not guard or Path(bpy.data.filepath)!=Path(guard[0]):raise ValueError('未在指定的独立活稿中')
        live.setup_preferences()
        sc=bpy.context.scene
        live.state(sc)
    result={}
    if kind in {'edit','preview','undo'}:
        from stage4.edit import execute
        result['operation']=execute(sc,conf['command'],expected=conf.get('expected'),ref=conf.get('ref'),
                                     preview=(kind=='preview'),undo=(kind=='undo'),token=conf.get('token'),
                                     level=conf.get('level'),budget=conf.get('budget'))
    elif kind=='source':
        from stage4.delivery import capture
        result['capture']=capture(sc,conf['directory'],guard)
    elif kind=='render':
        from stage4.render import render
        result['images']=render(sc,conf)
    elif kind not in ('new','inspect','copy'):
        raise ValueError('未知的活稿请求')
    result['report']=live.view_report(sc)
    if conf.get('snapshot'):write_new(file.with_name('实物快照.json'),live.snapshot(sc))
    if kind in ('new','edit','undo','copy') and not result.get('operation',{}).get('replayed'):
        result['saved']=live.save_as(sc,conf['to'],guard)
    live.check_source(guard)
    write_new(file.with_name('核对.json'),result)
    print('STAGE4_OK',str(file.parent))


if __name__=='__main__':run(sys.argv[sys.argv.index('--')+1:])
