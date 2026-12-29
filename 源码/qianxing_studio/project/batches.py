"""组合命令共用一个工作副本。Pascal agent-operations/batch.ts 的逐条报告、显式跳过和依赖。
词法错误可以在预演筛掉。锁冲突、循环、最终校验和写入异常仍须整批退回。
"""
from __future__ import annotations
import copy
import re
from .schema import new_uid
from . import live,scene_lights
from ..protocol.appearance import strict_bool

_ID=re.compile(r'[\w.\-]{1,60}')
_ALIAS=re.compile(r'[A-Za-z][A-Za-z0-9_]{0,63}')


def uid(key):
    if not isinstance(key,str) or not _ID.fullmatch(key) or len(key.encode('utf8'))>62:
        raise ValueError('零件编号请用 60 个字符以内的字母、数字或短横线，总长不超过 62 字节')
    return key


def resolve(item,refs):
    def one(v):
        if not isinstance(v,str) or not v.startswith('$'):return v
        if v[1:] not in refs:raise ValueError('依赖的操作未成功或尚未执行 '+v)
        return refs[v[1:]]
    item=dict(item)
    for name in ('id','parent','template','source_uid'):
        if name in item:item[name]=one(item[name])
    if 'ids' in item and isinstance(item['ids'],list):item['ids']=[one(x) for x in item['ids']]
    if 'light_ids' in item and isinstance(item['light_ids'],list):
        item['light_ids']=[one(v) for v in item['light_ids']]
    return item


def _set_owners(p,base,actor):
    if not base:
        p.lock_owners={k:actor for k,b in p.locks.items() if b}
        return
    for k in p.locks.keys() | base.locks.keys():
        if p.locks.get(k) and not base.locks.get(k):p.lock_owners[k]=actor
        if not p.locks.get(k):p.lock_owners.pop(k,None)


def apply_one(work,item,actor):
    from . import transaction as tx
    action=item.get('cmd')
    original=None
    if action in ('mesh','shape','vertex_edit','split_faces','join_parts','asset_place','asset_layout'):
        import bpy
        from .. import workshop, workshape
        from ..modeling import free,surgery
        obs=dict(bpy.context.scene.get(live.LINKS,{}))
        if action in ('mesh','shape'):
            spec=item['mesh'] if action=='mesh' else workshape.mesh(item['kind'],**item.get('options',{}))
            part=free.plan(work,dict(item,mesh=spec),obs)
            if action=='shape':part.source_meta['form']=dict(kind=item['kind'],options=item.get('options',{}))
            return part.uid
        if action=='vertex_edit':
            free.vertices_plan(work,obs,item)
            return item['id']
        old=set(work.parts)
        if action in ('split_faces','join_parts'):
            touched=[item['id']] if action=='split_faces' else item['ids']
            if any(k not in obs or work.parts[k].source_meta.get('free_token')!=live.read(bpy.context.scene).parts[k].source_meta.get('free_token') for k in touched):
                raise ValueError('拆合依赖尚未求值的网格，请先提交上一批形状')
            surgery.plan(work,obs,item)
        elif action=='asset_place':workshop.place(work,item)
        else:
            from ..assets.layout import plan
            plan(work,obs,item)
            return item['ids'][0]
        return next((k for k in work.parts if k not in old),item.get('id'))
    if action=='create':
        part=tx.new_part(item)
    elif action in ('light','environment'):
        part=scene_lights.resource(item)
        for key in ('parent','locks','export_enabled','role','group','state'):
            if key in item:tx.edit(part,{key:item[key]})
    elif action=='native':
        from .patch import native_part
        part=native_part(item)
    elif action=='settings':
        from .patch import update_project
        update_project(work,item)
        return '@project'
    elif action in ('edit','lock','hide','delete','copy'):
        original=tx.by_id(work,item.get('id'))
        part=copy.deepcopy(original)
        if action=='delete':
            part.state='deleted_by_user'
        elif action=='copy':
            part.cloned_from_uid=original.uid
            part.uid=item.get('new_id') or new_uid()
            part.name=item.get('name') or part.name+' · 副本'
            part.locks={}
            part.lock_owners={}
            part.link={}
            part.generated_baseline=None
            part.source_meta.pop('source_guid',None)
            tx.edit(part,item)
            if 'link_skies' in item:strict_bool(item['link_skies'],'link_skies')
        elif action=='hide':
            part.state='temp_hidden' if strict_bool(item.get('hidden',True),'hidden') else 'normal'
        else:
            if action=='lock' and not isinstance(item.get('locks'),dict):raise ValueError('请选择要保护的属性')
            tx.edit(part,item)
    else:raise ValueError(f'不支持的改动 {action}')
    uid(part.uid)
    adding=action in ('create','light','environment','copy','native')
    _set_owners(part,None if adding else original,actor)
    if item.get('alignToGround',item.get('align_to_ground',False)):
        from .patch import place_on_floor
        place_on_floor(work,part,item)
    if adding:
        work.add_part(part)
        if action=='copy' and item.get('link_skies',True):
            scene_lights.after_copy(work,original.uid,part.uid)
    else:
        if action=='delete':scene_lights.unlink_light(work,part.uid)
        work.parts[part.uid]=part
    return part.uid


def run(work,request,actor):
    multi=request.get('cmd')=='batch'
    ops=request.get('operations') if multi else [request]
    if multi and 'calls' in request:
        if ops is not None:raise ValueError('批次只选 operations 或 calls 一种入口')
        if not isinstance(request['calls'],list):raise ValueError('calls 必须是列表')
        ops=[]
        for row in request['calls']:
            if not isinstance(row,dict) or not isinstance(row.get('input',{}),dict):raise ValueError('每个调用需要 tool 和参数字典')
            ops.append(dict(row.get('input',{}),cmd=row.get('tool')))
    if not isinstance(ops,list) or not ops:raise ValueError('没有可执行的操作')
    on_error=request.get('onRefusal',request.get('on_error','stop'))
    if on_error not in ('skip','stop'):raise ValueError('遇错方式只能是 stop 或 skip')
    refs={}
    reports=[]
    for idx,raw in enumerate(ops):
        try:
            if not isinstance(raw,dict):raise ValueError('清单中有非命令项')
            if multi and any(k in raw for k in ('revision','project','op_id')):
                raise ValueError('整批只用一个工程、版本和操作号')
            name=raw.get('ref')
            if 'ref' in raw and (not isinstance(name,str) or not _ALIAS.fullmatch(name) or name in refs):
                raise ValueError('批内引用应唯一，先写一个字母，后面可接字母、数字或下划线')
            item=resolve(raw,refs)
            if on_error=='skip':
                candidate=copy.deepcopy(work)
                key=apply_one(candidate,item,actor)
                work.__dict__.update(candidate.__dict__)
            else:key=apply_one(work,item,actor)
            if name:refs[name]=key
            reports.append(dict(index=idx,tool=item['cmd'],status='ok',id=key))
        except (KeyError,ValueError,TypeError,IndexError) as exc:
            if on_error=='stop':
                if not multi:raise
                raise ValueError(f'第 {idx+1} 项无法执行，整批已撤回。{exc}') from exc
            reports.append(dict(index=idx,tool=raw.get('cmd') if isinstance(raw,dict) else None,status='refused',
                                code='invalid_operation',error=str(exc),dependencies=[v for v in raw.values()
                                if isinstance(v,str) and v.startswith('$')] if isinstance(raw,dict) else []))
    if multi:work._reports=reports
    copies={}
    for row in reports:
        if row['status']!='ok' or row['tool']!='copy':continue
        p=work.parts[row['id']]
        token=ops[row['index']].get('params',{}).get('qx_copy_set',p.uid)
        copies.setdefault(token,{})[p.cloned_from_uid]=p.uid
    if copies:
        from .rebuild import remap_ports
        for table in copies.values():
            for k in table.values():remap_ports(work.parts[k],table,detach=True)
    # A transient added and then removed in the same bundle has no final scene identity.
    made={r['id'] for r in reports if r.get('status')=='ok' and r['tool'] in ('create','light','native','environment','copy')}
    for k in made:
        if work.parts[k].state=='deleted_by_user':del work.parts[k]


def combine(work,op,gesture):
    """同一次拖动可经过多帧，每个指令号都保留，历史只放一次有效改动。"""
    if not gesture:return op
    if not isinstance(gesture,str) or len(gesture)>128:raise ValueError('手势编号无效')
    op.gesture=gesture
    if len(work.history)<2:return op
    old=work.history[-2]
    if (old.undone or old.proposal or op.proposal or old.actor!=op.actor or old.gesture!=gesture or
        old.revision_after!=op.revision_before):return op
    def eligible(c):
        return c['change_kind']=='attr' and c['path'].split('.')[0] in (
            'location','rotation_euler','scale','size','appearance','params')
    if not all(eligible(c) for group in (old.changes,op.changes) for c in group):return op
    def keys(op):return {(c['uid'],c['path'].split('.')[0]) for c in op.changes}
    if keys(old)!=keys(op):return op
    changes={(c['uid'],c['path']):copy.deepcopy(c) for c in old.changes}
    for c in op.changes:
        prior=changes.setdefault((c['uid'],c['path']),copy.deepcopy(c))
        prior['after']=copy.deepcopy(c['after'])
        if 'after_present' in c or 'after_present' in prior:
            prior['after_present']=c.get('after_present',True)
    old.changes=[c for c in changes.values() if c.get('before_present',True)!=c.get('after_present',True)
                 or not live.same(c['before'],c['after'])]
    old.revision_after=op.revision_after
    old.receipts[op.op_id]=op.payload_hash
    work.history.pop()
    if not old.changes:
        work.history.pop()
        return op
    return old
