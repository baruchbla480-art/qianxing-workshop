"""预演、重放和三方合并。只缓存将改动的属性，提交时以当前现场为准。
参考自家 miliastra_scene.engine.plan_edit、harbor.respond、Pascal batch 与 achieved。
一个操作号对应一份原始请求。重发不重新解析选区，不产生第二批对象。
"""
from __future__ import annotations
import copy
from dataclasses import dataclass
from collections import Counter
import bpy
from . import live,transaction,fields
from .schema import PartRecord,new_uid
from .fingerprint import _digest
from .undo import get_attr_path,set_attr_path

class Translated(dict):
    """保留原始请求的摘要，JSON 提交者不能指定内部校验值。"""
    source_digest: str


def digest(request):
    return request.source_digest if isinstance(request,Translated) else _digest(request)


def wrap(original_request,batch):
    key=original_request.get('op_id')
    if not key:return batch
    result=Translated(batch,op_id=key)
    result.source_digest=digest(original_request)
    return result


def result(doc,op_id,changes,*,repeated=False):
    ids=list(dict.fromkeys(c['uid'] for c in changes))
    made=[c['uid'] for c in changes if c['change_kind']=='add_part']
    return dict(op_id=op_id,id=(made or ids or [None])[0],ids=ids,count=len(ids),created=made,
                revision=doc.revision,project=doc.project_uid,idempotent=repeated,changes=copy.deepcopy(changes))


def replay(doc,r):
    if 'op_id' not in r:return None
    op_id=r['op_id']
    if not isinstance(op_id,str) or not op_id.strip() or len(op_id)>256:
        raise ValueError('操作编号须为 1 到 256 个字符')
    if r.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError('操作编号属于另一份稿件')
    op=next((o for o in reversed(doc.history) if o.op_id==op_id or op_id in o.receipts),None)
    if not op:return None
    if digest(r)!=(op.payload_hash if op_id==op.op_id else op.receipts[op_id]):
        raise ValueError('同一个操作编号已有不同内容，请换一个编号')
    return dict(result(doc,op.op_id,op.changes,repeated=True),undone=op.undone,
                written_revision=op.revision_after,achieved=copy.deepcopy(op.achieved))


def counts(changes):
    added,removed,modified=Counter(),Counter(),set()
    for c in changes:
        if c['change_kind']=='add_part':
            p=c['after_part']
            added[p.get('shape') or p['kind']]+=1
        elif c['change_kind']=='delete_part':
            p=c['before_part']
            removed[p.get('shape') or p['kind']]+=1
        else:
            modified.add(c['uid'])
    return dict(created=dict(added),deleted=dict(removed),updated=len(modified),unchanged=not changes)


def actual(before,after,expected):
    """看实际求值的记录。计数、要求与结果的差异都不取按钮文案。"""
    touched=set(c['uid'] for c in expected)
    def parts(doc):
        return {k:doc.parts[k] for k in touched if k in doc.parts and doc.parts[k].state!='deleted_by_user'}
    changes=live.compare(parts(before),parts(after))
    changes.extend(c for c in expected if c['change_kind']=='project_attr' and
                   getattr(before,c['path'])!=getattr(after,c['path']))
    mismatch=[]
    for change in expected:
        k=change['uid']
        part=after.parts.get(k)
        kind=change['change_kind']
        if kind=='project_attr':
            if change['after']!=getattr(after,change['path']):
                mismatch.append(dict(uid=k,path=change['path'],expected=change['after'],actual=getattr(after,change['path'])))
            continue
        if kind=='delete_part':
            if part and part.state!='deleted_by_user':
                mismatch.append(dict(uid=k,path='state',expected='deleted_by_user',actual=part.state))
            continue
        if not part or part.state=='deleted_by_user':
            mismatch.append(dict(uid=k,path='state',expected='normal',actual='missing'))
            continue
        if kind=='add_part':
            tests=[(p,change['after_part'][p]) for p in ('name','location','rotation_euler','scale','size','parent_uid','state')]
        elif kind=='attr':
            tests=[(change['path'],change['after'])]
        else:continue
        for path,value in tests:
            current=get_attr_path(part,path)
            if not live.same(current,value):
                mismatch.append(dict(uid=k,path=path,expected=value,actual=current))
    return dict(counts(changes),differences=mismatch)


@dataclass
class Proposal:
    token:str
    project:str
    revision:int
    request_hash:str
    op_id:str
    summary:str
    actor:str
    changes:list
    dependencies:dict
    before:int
    after:int
    reports:list
    scene_id:int

    def report(self):
        change=counts(self.changes)
        labels=list(dict.fromkeys(c['uid'] for c in self.changes))
        return dict(proposal=self.token,project=self.project,revision=self.revision,digest=self.request_hash,
                    changes=copy.deepcopy(self.changes),op_id=self.op_id,ids=labels,count_before=self.before,
                    count_after=self.after,planned=change,calls=copy.deepcopy(self.reports),
                    indirect=copy.deepcopy(getattr(self,'indirect',{})),
                    message=f"预演 · 涉及 {len(labels)} 件 · {self.before} 件变为 {self.after} 件，等待采用")


_pending={}
_chosen={}


def clear():
    _pending.clear()
    _chosen.clear()


def all_for(scene):
    items=[p for p in reversed(list(_pending.values())) if p.scene_id==scene.as_pointer()]
    current=scene.get('qx_trial_token') or _chosen.get(scene.as_pointer())
    return sorted(items,key=lambda p:p.token!=current)

def choose(scene,token):
    if not any(p.token==token for p in all_for(scene)):raise ValueError('提案已结束，请重新选择')
    _chosen[scene.as_pointer()]=token
    return dict(message='当前提案 · '+token[-6:])


def dependencies(doc,changes):
    found={}
    for c in changes:
        part=doc.parts.get(c['uid'])
        if part:found[part.uid]=_digest(part.to_dict())
        if c['change_kind']=='add_part':
            data=c['after_part']
            for uid in (data['cloned_from_uid'],data['parent_uid']):
                if uid in doc.parts:found[uid]=_digest(doc.parts[uid].to_dict())
    return found


def preview(doc,obs,request,actor):
    if not isinstance(request,dict) or not request.get('cmd') or request.get('cmd') in ('undo','redo'):
        raise ValueError('请先指定要预演的操作')
    from . import linked,rebuild,assembly,variants
    from ..modeling import recipes
    if recipes.handles(request['cmd']):return recipes.dispatch(doc,obs,request,actor,preview_only=True)
    if request['cmd'] in variants.TITLES:
        if request['cmd'] in ('variant_resources','list_variants'):raise ValueError('预演需要会改动稿件的操作')
        return variants.dispatch(doc,obs,request,actor,preview_only=True)
    if request['cmd'] in assembly.TITLES:
        if request['cmd']=='list_assemblies':raise ValueError('预演需要会改动稿件的操作')
        return assembly.dispatch(doc,obs,request,actor,preview_only=True)
    if request['cmd'] in rebuild.TITLES:
        if request['cmd']=='inspect_sockets':raise ValueError('预演需要会改动稿件的操作')
        return rebuild.dispatch(doc,obs,request,actor,preview_only=True)
    if request['cmd'] in linked.TITLES:
        if request['cmd']=='link_report':raise ValueError('只能预演会改变稿件的命令')
        return linked.dispatch(doc,obs,request,actor,preview_only=True)
    if request.get('cmd')=='scene_patch':
        from . import patch
        return patch.run(doc,obs,request,actor,preview_only=True)
    request_hash=digest(request)
    for p in all_for(bpy.context.scene):
        if p.project!=doc.project_uid:continue
        if request.get('op_id')==p.op_id and p.request_hash!=request_hash:
            raise ValueError('这条操作编号已经有一份不同的提案')
        if request.get('op_id')==p.op_id:
            return p.report()
    from ..protocol import blender_groups
    if blender_groups.handles(request['cmd']):
        from ..protocol.blender_groups.actions import ALIASES,TITLES
        if request['cmd'] not in ALIASES and request['cmd'] not in TITLES:
            raise ValueError('仅改稿命令可以作为提案')
        return blender_groups.dispatch(doc,obs,dict(request,preview_only=True),actor)
    replayed=replay(doc,request)
    if replayed:return replayed
    work,changes,op_id=transaction.prepare(doc,request,actor)
    op=work.history[-1] if changes else None
    return offer(doc,work,changes,request,actor,op.summary if op else '无改动',op_id)


def offer(doc,work,changes,request,actor,label,op_id=None):
    request_hash=digest(request)
    for existing in all_for(bpy.context.scene):
        if not request.get('op_id') or existing.project!=doc.project_uid or request['op_id']!=existing.op_id:continue
        if existing.request_hash!=request_hash:raise ValueError('这条操作编号已经有一份不同的提案')
        return existing.report()
    p=Proposal(new_uid('proposal'),doc.project_uid,doc.revision,request_hash,op_id or request.get('op_id') or new_uid('op'),
               label,actor,copy.deepcopy(changes),dependencies(doc,changes),
               len(doc.active_parts()),len(work.active_parts()),getattr(work,'_reports',[]),bpy.context.scene.as_pointer())
    if changes:
        from . import trials
        from . import impact
        p.indirect=impact.preview(doc,work,changes)
        p.dependencies.update({k:_digest(doc.parts[k].to_dict()) for k in p.indirect})
        p.bounds=copy.deepcopy(trials.current())
        p.action=request.get('cmd')
        _pending[p.token]=p
    report=p.report()
    if not changes:
        report.update(proposal=None,message='预演未改变任何属性')
    return report


def commit_plan(doc,work,obs,request,actor,label,*,preview_only=False,factory=None):
    """提交几何推导得到的候选。和普通按钮共用预演、属性锁、验证、历史、实物写入及失败恢复。"""
    prior=replay(doc,request)
    if prior:return prior
    revision=request.get('revision',doc.revision)
    if type(revision)!=int or revision!=doc.revision or request.get('project',doc.project_uid)!=doc.project_uid:
        raise ValueError(f'稿件或版本有变，当前版本 {doc.revision}，请重新读入')
    if any(p.link or live.is_linked_wall(doc,p) for p in doc.parts.values()):
        from . import linked
        linked.propagate(doc,work)
    changes=live.diff(doc,work)
    transaction.validate(doc,work,changes,actor=actor)
    if preview_only or request.get('preview_only'):
        return offer(doc,work,changes,request,actor,label)
    if not changes:return dict(result(doc,None,[]),message='没有改动',achieved=counts([]))
    if factory is None:
        from ..commands import factory
    op=live.record(work,changes,actor,label,digest(request),request.get('op_id'))
    transaction.apply(doc,work,obs,changes,factory)
    return dict(result(work,op.op_id,changes),achieved=op.achieved,message=label)


def different(a,b):
    return not live.same(a,b)


def merge(doc,proposal,decisions):
    """用预演之前、用户现在、预演之后三个值合并。父级和结构另经完整校验。"""
    work=copy.deepcopy(doc)
    conflicts=[]

    changed_ids=set()
    for c in proposal.changes:
        k=c['uid']
        kind=c['change_kind']
        p=work.parts.get(k)
        if kind=='project_attr':
            path=c['path']
            current=getattr(work,path)
            choice=decisions.get(k,{}).get(path)
            if current!=c['before'] and current!=c['after'] and choice not in ('proposal','current'):
                conflicts.append(dict(uid=k,name=work.name,path=path,base=c['before'],current=current,proposed=c['after']))
            elif choice!='current':
                setattr(work,path,copy.deepcopy(c['after']))
            continue
        if kind=='add_part':
            data=c['after_part']
            if p is not None:
                conflicts.append(dict(uid=k,path='state',reason='编号已占用'))
                continue
            src=data['cloned_from_uid']
            if src and src in proposal.dependencies and (src not in doc.parts or _digest(doc.parts[src].to_dict())!=proposal.dependencies[src]):
                conflicts.append(dict(uid=k,path='cloned_from_uid',reason='要复制的原件变了，请重新预演'))
                continue
            work.add_part(PartRecord.from_dict(copy.deepcopy(data)))
            continue
        if not p or p.state=='deleted_by_user':
            if kind!='delete_part':
                conflicts.append(dict(uid=k,path='state',reason='原件已删除'))
            continue
        if kind=='delete_part':
            if _digest(p.to_dict())!=proposal.dependencies[k]:
                conflicts.append(dict(uid=k,path='state',reason='准备移除的零件仍有新改动'))
                continue
            if 'after_part' in c and c['after_part'] is None:
                work.parts.pop(k)
            else:p.state='deleted_by_user'
            continue
        path=c['path']
        value=fields.property_value(p,path)
        previous=None if value is fields.ABSENT else value
        if fields.matches(p,c,'after',live.same):continue
        if not fields.matches(p,c,'before',live.same):
            choice=decisions.get(k,{}).get(path)
            if choice=='current':continue
            if choice!='proposal':
                conflicts.append(dict(uid=k,name=p.name,path=path,base=c['before'],current=previous,proposed=c['after']))
                continue
        fields.write(p,c,'after',check_lock=False)
        changed_ids.add(k)
    if conflicts:
        return None,[],conflicts
    for k in changed_ids:work.parts[k].__post_init__()
    changes=live.diff(doc,work)
    transaction.validate(doc,work,changes,actor=proposal.actor)
    return work,changes,[]


def resolve(doc,obs,r,actor,factory):
    token=r.get('proposal')
    if r['cmd']=='accept':
        for op in reversed(doc.history):
            if op.proposal==token and token:
                return dict(result(doc,op.op_id,op.changes,repeated=True),undone=op.undone,achieved=op.achieved)
    p=_pending.get(token)
    if not p or p.scene_id!=bpy.context.scene.as_pointer() or p.project!=doc.project_uid:
        raise ValueError('当前稿件没有这份提案，请重新预演')
    if actor!='user' and p.actor!=actor:raise ValueError('只能操作自己提交的提案')
    if r['cmd']=='discard':
        del _pending[token]
        return dict(discarded=token,message='已放弃提案，稿件不变')
    if r.get('digest',p.request_hash)!=p.request_hash:
        raise ValueError('提案内容不一致')
    if r['cmd']=='rebase':
        work,changes,conflicts=merge(doc,p,r.get('decisions',{}))
        if conflicts:
            return dict(proposal=token,conflicts=conflicts,revision=doc.revision,message=f"有 {len(conflicts)} 处冲突，尚未写入")
        from . import impact
        p.indirect=impact.preview(doc,work,changes)
        p.revision=doc.revision
        p.dependencies=dependencies(doc,changes)
        p.dependencies.update({k:_digest(doc.parts[k].to_dict()) for k in p.indirect})
        p.before=len(doc.active_parts())
        p.after=len(work.active_parts())
        p.changes=changes
        del _pending[token]
        p.token=new_uid('proposal')
        _pending[p.token]=p
        return dict(p.report(),conflicts=[])
    if actor!='user':
        raise ValueError('采用提案需要在工坊里确认')
    if p.revision!=doc.revision or any(k not in doc.parts or _digest(doc.parts[k].to_dict())!=v for k,v in p.dependencies.items()):
        raise ValueError(f'预演后稿件已变，当前版本 {doc.revision}，请先合并差异')
    existing=next((o for o in doc.history if o.op_id==p.op_id),None)
    if existing:
        raise ValueError('这条操作已经执行或被占用，请核对历史')
    work,changes,conflicts=merge(doc,p,{})
    if conflicts:raise ValueError('预演中引用的零件有变化，请合并差异')
    if changes:
        op=live.record(work,changes,p.actor,p.summary,p.request_hash,p.op_id)
        op.proposal=p.token
        transaction.apply(doc,work,obs,changes,factory)
    del _pending[token]
    return dict(result(work,p.op_id,changes),achieved=op.achieved if changes else counts([]),calls=p.reports,
                message=f'已采用 · {p.summary}' if changes else '当前稿件与提案一致')


def history_targets(doc,obs,r):
    from ..commands import select
    op=next((o for o in doc.history if o.op_id==r.get('op_id')),None)
    if not op:raise ValueError('未找到对应的历史')
    ids=list(dict.fromkeys(c['uid'] for c in op.changes))
    active=[k for k in ids if k in obs and not obs[k].hide_get()]
    if not active:raise ValueError('涉及的零件均已隐藏或移除')
    select(obs,active)
    if not bpy.app.background:
        area=next((a for a in bpy.context.screen.areas if a.type=='VIEW_3D'),None)
        if area:
            region=next(z for z in area.regions if z.type=='WINDOW')
            with bpy.context.temp_override(area=area,region=region):
                bpy.ops.view3d.view_selected(use_all_regions=False)
    return dict(ids=active,unavailable=[k for k in ids if k not in active],message=f'已定位 {len(active)} 件')
