"""将旧稿作为一次普通操作并入当前稿。读源文件不运行脚本，不切换工作场景。"""
from __future__ import annotations
import copy
import json
from contextlib import contextmanager,ExitStack
from ...config import checked_path
from .parts import Package,detect_legacy_format,source_digest

_COMMANDS={'migrate_preview','migrate_project','legacy_parameters','legacy_camera'}
_REVIEWS={}

def handles(cmd):return cmd in _COMMANDS

def check_sources(doc,changes=None):
    """一个稿件可并入多个同名文件，只查当前动作触及的来源。"""
    keys={c['uid'] for c in changes} if changes is not None else doc.parts
    instances={doc.parts[k].source_meta.get('legacy_instance') for k in keys if k in doc.parts}
    seen={}
    rows=[]
    for instance in instances-{None}:
        entry=doc.settings.get('legacy_sources',{}).get(instance)
        if not entry:raise ValueError('找不到零件原来的工程，保留现稿')
        path=checked_path(entry['source'],{'.json','.blend'})
        if path not in seen:seen[path]=source_digest(path)
        if seen[path]!=entry.get('sha256'):
            raise ValueError('迁入后原文件被换过，保留当前稿 '+path.name)
        rows.append(dict(id=instance,path=str(path),external=True,sha256=seen[path]))
    return rows

def _decode(raw):
    def once(pairs):
        row={}
        for k,v in pairs:
            if k in row:raise ValueError('旧稿出现重复键 '+str(k))
            row[k]=v
        return row
    def finite(token):raise ValueError('工程参数不能含有 '+token)
    return json.loads(raw,object_pairs_hook=once,parse_constant=finite)

@contextmanager
def read_package(r):
    import bpy
    from .. import rollback
    path=checked_path(r.get('path',''),{'.json','.blend'})
    checksum=source_digest(path)
    if r.get('expected_sha256',checksum)!=checksum:raise ValueError('预览之后原文件有改动，请重新核对')
    if path.suffix.lower()=='.blend' and bpy.data.filepath and checked_path(bpy.data.filepath,{'.blend'})==path:
        raise ValueError('请选择另一个旧文件，不能把打开的稿件重复拼入自己')
    pack=Package(path,checksum,existing=[o.name for o in bpy.data.objects])
    before=rollback.ids()
    stack=ExitStack()
    try:
        if path.suffix.lower()=='.blend':
            from . import blender
            stack.enter_context(blender.library(pack,path))
        else:
            doc=_decode(path.read_bytes())
            kind=detect_legacy_format(doc)
            if kind=='miliastra-scene.v1':
                from . import scene
                scene.compile_old(pack,doc)
            elif kind in ('starscene/1','maplemw/1','nahidagia/1'):
                from . import web
                web.compile_old(pack,doc)
            else:
                from . import blender
                blender.compile_capture(pack,doc)
        if not pack.parts:raise ValueError('这份旧稿没有可迁入的件')
        if source_digest(path)!=checksum:raise ValueError('读取中原文件已被修改，请重新核对')
        yield pack
    finally:
        stack.close()
        rollback.remove_new_owned(before)

def _apply(doc,work,obs,r,actor,label,raw=None):
    from .. import transaction as tx,live,proposals
    from ...commands import factory
    changes=live.diff(doc,work)
    tx.validate(doc,work,changes,actor=actor)
    if not changes:return dict(proposals.result(doc,None,[]),message='没有变动')
    op=live.record(work,changes,actor,label,proposals.digest(r),r.get('op_id'))
    tx.apply(doc,work,obs,changes,factory,restored=raw)
    reply=proposals.result(work,op.op_id,changes)
    if not r.get('full'):reply.pop('changes',None)
    return dict(reply,achieved=op.achieved,message=label)

def dispatch(doc,obs,r,actor='user'):
    import bpy
    from .. import proposals,live,transaction
    prior=proposals.replay(doc,r)
    if prior:
        if not r.get('full'):prior.pop('changes',None)
        return prior
    version=r.get('revision',doc.revision)
    if type(version)!=int or version!=doc.revision or r.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError(f'稿件或版本不一致，当前版本 {doc.revision}，请重新核对')
    if r['cmd']=='legacy_camera':
        from . import rig
        return rig.capture(doc,obs,r)
    work=copy.deepcopy(doc)
    if r['cmd']=='legacy_parameters':
        from .scene import recompile
        touched=recompile(work,r.get('id'),r.get('params'))
        return _apply(doc,work,obs,r,actor,f'改旧模板 · {len(touched)} 件')
    if r['cmd'] not in ('migrate_project','migrate_preview'):raise ValueError('没有该迁入动作')
    with read_package(r) as pack:
        pack.install(work)
        report=pack.summary()
        brief=f"{pack.name} · {report['count']} 件"
        warning=' · '+report['warnings'][0] if report['warnings'] else ''
        if r['cmd']=='migrate_preview':
            transaction.validate(doc,work,live.diff(doc,work),actor=actor)
            _REVIEWS[bpy.context.scene.as_pointer()]=report
            return dict(report=report,revision=doc.revision,project=doc.project_uid,message='待迁入 · '+brief+warning)
        result=_apply(doc,work,obs,r,actor,'迁入 · '+brief+warning,pack.raw)
        _REVIEWS.pop(bpy.context.scene.as_pointer(),None)
        return dict(result,report=report,mapping=pack.index)

def register():
    import bpy
    from . import panel
    if not hasattr(bpy.types.Scene,'qx_migrate_path'):
        bpy.types.Scene.qx_migrate_path=bpy.props.StringProperty(name='旧工程',subtype='FILE_PATH')
        bpy.types.Scene.qx_legacy_key=bpy.props.StringProperty(name='原参数',description='原稿参数名',update=panel.pick)
        bpy.types.Scene.qx_legacy_value=bpy.props.StringProperty(name='调整为',description='填数字、true、false 或引号括起的文字')

def unregister():
    import bpy
    from . import panel
    _REVIEWS.clear()
    panel._templates.clear()
    for name in ('qx_migrate_path','qx_legacy_key','qx_legacy_value'):
        if hasattr(bpy.types.Scene,name):delattr(bpy.types.Scene,name)

def draw(layout,context):
    import bpy
    from ..recovery import _button
    scene=context.scene
    head,body=layout.panel('QX_OLD_SCENE',default_closed=True)
    head.label(text='接着做旧工程',icon='FILE_FOLDER')
    if body is None:return
    body.prop(scene,'qx_migrate_path',text='')
    path=bpy.path.abspath(scene.qx_migrate_path)
    review=_REVIEWS.get(scene.as_pointer())
    args=dict(path=path)
    if review and review['source']==path:
        body.label(text=f"{review['name']} · {review['count']} 件")
        body.label(text=f"锁定 {review['locked']} · 暂藏 {review['hidden']}")
        for s in review['warnings']:body.label(text=s,icon='INFO')
        args['expected_sha256']=review['sha256']
    row=body.row(align=True)
    _button(row,'先核对','migrate_preview',path=path)
    _button(row,'并入当前稿','migrate_project',**args)
    from . import panel
    panel.controls(body,context)
