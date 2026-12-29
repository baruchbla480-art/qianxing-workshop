"""E01。按钮、活稿代理和脚本共享同一个画面编号、命中、选择与标注历史。"""
import copy
import bpy
from .. import live, proposals
from ..undo import history_candidate, mark_replay
from ...protocol.appearance import strict_bool
from . import frames, selections
from .frames import bridge_pick, decorate_frame
from .scope import classify

COMMANDS = frozenset(('pick_capture','pick_surface','pick_box','pick_select','pick_visibility',
                      'pick_scope','pick_candidates','pick_number','pick_dimension','pick_annotate',
                      'pick_notes','pick_edit','pick_remove','pick_restore'))


def handles(cmd):
    return cmd in COMMANDS


def _target(doc,r):
    if r.get('cmd') not in ('undo','redo'):
        return None
    redo = r['cmd']=='redo'
    op = history_candidate(doc,redo,r.get('op_id'))
    if op and len(op.changes)==1 and op.changes[0]['change_kind'] in ('annotation','selection'):
        return op
    return None


def replaying(doc,r):
    return _target(doc,r) is not None


def _write(doc,obs,before=None):
    from . import overlay
    scene = bpy.context.scene
    previous = [scene.get(k) for k in (live.KEY,'qx_revision','qx_steps')]
    try:
        live.write(scene,doc,obs)
    except Exception:
        if before is not None:
            selections.apply(obs,before)
        for k,value in zip((live.KEY,'qx_revision','qx_steps'), previous):
            if value is not None:
                scene[k]=value
        raise
    overlay.refresh()


def _replay(doc,obs,r,op):
    from . import notes
    change = op.changes[0]
    redo = r['cmd']=='redo'
    old,new = (change[k] for k in (('before','after') if redo else ('after','before')))
    prior = None
    if change['change_kind']=='selection':
        prior = selections.current(obs)
        if prior!=old:
            raise ValueError('选区已有别的改动。请先撤回后来的选区变化')
        selections.apply(obs,new)
    else:
        notes.replace(doc,change['uid'],old,new,change.get('index'))
    mark_replay(doc,op,redo)
    _write(doc,obs,prior)
    return dict(proposals.result(doc,op.op_id,[change]),message=('已重做' if redo else '已撤回')+' · '+op.summary)


def commit(doc,obs,r,actor,title,change,prior=None):
    if change['before'] == change['after']:
        return proposals.result(doc,None,[])
    op=live.record(doc,[copy.deepcopy(change)],actor,title,proposals.digest(r),r.get('op_id'))
    _write(doc,obs,prior)
    return proposals.result(doc,op.op_id,[change])


def _receipt(result,change):
    if change['change_kind']=='selection':
        after=change['after']
        result.update(selected=after['ids'],ids=after['ids'],active=after['active'],
                      id=after['active'],count=len(after['ids']))
    elif change['change_kind']=='annotation':
        result.pop('changes',None)
        result['note']=change['uid']
    return result


def dispatch(doc,obs,r,actor='user'):
    from . import overlay, notes
    cmd=r['cmd']
    op=_target(doc,r)
    if not op:
        previous=proposals.replay(doc,r)
        if previous:
            if previous.get('changes'):
                return _receipt(previous,previous['changes'][0])
            return previous
    if r.get('project',doc.project_uid)!=doc.project_uid or r.get('revision',doc.revision)!=doc.revision:
        raise ValueError('当前稿件或版本已经变化，请重新读取')
    if op:
        return _replay(doc,obs,r,op)
    for key in ('skip_transparent','through','select','expand','entire'):
        if key in r:
            strict_bool(r[key],key)
    if cmd=='pick_capture':
        return frames.capture(r)
    if cmd.startswith('pick_') and cmd[5:] in {'dimension','annotate','notes','edit','remove','restore'}:
        return notes.dispatch(doc,obs,r,actor)
    if cmd=='pick_visibility':
        return selections.visibility(doc,obs,r,actor)
    if cmd=='pick_candidates':
        ids=selections.targets(doc,obs,r)
        result=frames.candidates(doc,obs,r,ids)
        overlay.mark_choices(result)
        return result
    if cmd=='pick_scope':
        key=selections.active(obs,r)
        scope=classify(doc,obs,key,r.get('face'),r.get('expand',False))
        result=dict(uid=key,scope=scope,message=scope['explanation'])
        ids=scope['minimum_editable_uids']
    elif cmd in ('pick_surface','pick_number'):
        result=frames.pick(frames.engine(),doc,obs,r) if cmd=='pick_surface' else frames.choose(doc,obs,r)
        ids=[result['uid']] if result.get('uid') else []
    elif cmd=='pick_box':
        ids=frames.box(doc,obs,r)
        result=dict(hits=ids)
    elif cmd=='pick_select':
        ids=selections.targets(doc,obs,r)
        result={}
    else:
        raise ValueError('未知的指认操作')
    if r.get('select',cmd in ('pick_select','pick_number','pick_box')):
        change=selections.select(doc,obs,ids,r)
        details=commit(doc,obs,r,actor,'选区 · '+str(len(change['after']['ids']))+' 件',change,change['before'])
        result.update(_receipt(details,change))
        result.setdefault('message',f"选中 {len(result['selected'])} 件")
    else:
        result.update(project=doc.project_uid,revision=doc.revision)
    overlay.mark_scope(result.get('scope') if 'selected' not in result or result.get('uid') in result['selected'] else None)
    return result


def register():
    from . import panel, overlay
    panel.register()
    overlay.register()
    if frames.invalidate not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(frames.invalidate)


def unregister():
    from . import panel, overlay, notes
    if frames.invalidate in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(frames.invalidate)
    frames.invalidate()
    overlay.unregister()
    notes.dispose()
    panel.unregister()


def draw(layout,context):
    from . import panel
    panel.draw(layout,context)
