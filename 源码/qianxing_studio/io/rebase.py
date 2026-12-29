"""三方比对旧回读、手修稿与新回读。粒度为来源部位（含跨件合并的连通组）。"""
from collections import defaultdict
from copy import deepcopy
import bpy
from ..project import live
from ..project.fingerprint import _digest
from ..project.schema import new_uid
from ..bridge import workspace


def signature(p):
    values=p.to_dict()
    return _digest([values.get(k) for k in live.FIELDS if k!='source_meta']+
                   [p.source_meta.get('observed'),p.manual_override_fields])


def stamp(doc,meta,original=None):
    origin=doc.settings['qx_branch']
    records={}
    for row in meta['pieces']:
        piece=meta['origins'][str(row['guid'])]
        owners=tuple(sorted(piece.get('parts') or [piece['part']]))
        value=_digest([owners,piece['group'],piece['lineage'],row['row'],row['matrix'],row['model']])
        records[str(row['guid'])]=dict(owners=owners,value=value)
    parts=doc.active_parts() if original is None else [doc.parts[k] for k in original]
    origin['base']={p.uid:dict(records[str(p.source_meta['source_guid'])],initial=signature(p))
                    for p in parts if 'assembly_origin' in p.source_meta}
    origin['extras']={p.uid:signature(p) for p in parts if p.uid not in origin['base']}


def legacy_base(doc,old,branch):
    # 2.4 将源文件保存在工程里。只认可同一原稿的签名回执以及原始导入历史。
    from .reedit import source_document
    receipt=doc.gia_mapping.get('exports',{}).get(branch.get('path'))
    if (not receipt or receipt['sha256']!=branch.get('sha256') or receipt.get('project')!=doc.project_uid
        or receipt['revision']!=branch.get('revision') or
        _digest({k:v for k,v in receipt.items() if k not in ('receipt','imports','exports')})!=receipt.get('receipt')):
        raise ValueError('旧拼装稿缺少同源回执，不能按顺序猜件')
    keys=[k for k,v in old.gia_mapping.get('imports',{}).items() if v['sha256']==receipt['sha256']]
    if len(keys)!=1:raise ValueError('旧稿缺少唯一的原始回读')
    source_document(old,keys[0])
    ops=[op for op in old.history if not op.undone]
    if not ops or not ops[0].summary.startswith('读回 · ') or any(b.revision_before!=a.revision_after for a,b in zip(ops,ops[1:])):
        raise ValueError('旧稿变更历史不完整，请保留副本手动核对')
    original={x['uid'] for x in ops[0].changes if x.get('change_kind')=='add_part'}
    touched={x.get('uid') for op in ops[1:] for x in op.changes}
    seen=set()
    for k in original:
        p=old.parts.get(k)
        if not p or p.source_meta.get('gia_doc')!=keys[0]:raise ValueError('旧稿缺少回读件')
        guid=str(p.source_meta['source_guid'])
        origin=p.source_meta.get('assembly_origin')
        if not origin:
            if k in touched:raise ValueError('旧稿根件、灯或环境已修改，请单独核对层级')
            continue
        if guid in seen or origin.get('piece')!=receipt['origins'].get(guid):raise ValueError('旧稿分件身份不符')
        seen.add(guid)
    if seen!=set(receipt['origins']):raise ValueError('旧稿初始分件不完整')
    stamp(old,receipt,original)
    for k,v in branch['base'].items():
        p=old.parts[k]
        if k in touched or p.manual_override_fields or any(p.locks.values()):v['initial']='manual'


def compare(doc,meta,r):
    previous=workspace.entries(doc).get(r['previous'])
    if not previous:raise ValueError('请选择同一文件中已保存的旧拼装稿')
    scene=previous[0]
    original=bpy.context.scene
    if scene==original or scene.get(workspace.ARCHIVED) or scene.get('qx_return') or scene.get('qx_trial_copy'):
        raise ValueError('请打开旧拼装稿并退出预览')
    try:
        workspace._active(scene)
        old,objects,changes=live.sync(persist=False)
        if changes:raise ValueError('旧拼装有未登记的手改，请在那一稿先同步，再回来检查')
    finally:workspace._active(original)
    branch=old.settings.get('qx_branch',{})
    if branch.get('project')!=doc.project_uid:raise ValueError('请选择同源拼装稿')
    if 'base' not in branch:legacy_base(doc,old,branch)
    if any(k not in old.parts or signature(old.parts[k])!=s for k,s in branch['extras'].items()):
        raise ValueError('旧稿根件、灯或环境已修改，请单独核对层级')
    base=branch['base']
    if not set(base)<=set(old.parts):raise ValueError('旧稿来源记录不全')
    new={}
    for row in meta['pieces']:
        guid=str(row['guid'])
        piece=meta['origins'][guid]
        owners=tuple(sorted(piece.get('parts') or [piece['part']]))
        new[guid]=dict(owners=owners,value=_digest([owners,piece['group'],piece['lineage'],row['row'],row['matrix'],row['model']]))
    carried=branch.get('carried',{})
    if not set(carried)<=set(old.parts):raise ValueError('缺少上轮保留的手改件')
    parent={}
    def root(x):
        while parent.setdefault(x,x)!=x:
            parent[x]=parent[parent[x]]
            x=parent[x]
        return x
    for row in [*base.values(),*new.values(),*carried.values()]:
        a,*rest=row['owners']
        root(a)
        for b in rest:parent[root(b)]=root(a)
    groups=defaultdict(lambda:dict(parts=[],old=[],new=[],manual=[],locked=[]))
    for k in sorted(parent):groups[root(k)]['parts'].append(k)
    for k,v in base.items():
        g=groups[root(v['owners'][0])]
        g['old'].append(k)
        p=old.parts[k]
        if signature(p)!=v['initial']:g['manual'].append(k)
        if any(p.locks.values()):g['locked'].append(k)
    for k,v in carried.items():
        g=groups[root(v['owners'][0])]
        g['old'].append(k)
        g['manual'].append(k)
        if any(old.parts[k].locks.values()):g['locked'].append(k)
    for k,v in new.items():groups[root(v['owners'][0])]['new'].append(k)
    extra=[p.uid for p in old.active_parts() if p.uid not in base and p.uid not in carried and p.uid not in branch['extras']]
    conflicts=[];keep=[];skip=[];automatic=[]
    decisions=r.get('choices',{})
    for g in groups.values():
        if not g['manual']:continue
        changed=sorted(base[k]['value'] for k in g['old'] if k in base)!=sorted(new[k]['value'] for k in g['new'])
        ident=g['parts'][0]
        if changed:
            conflicts.append(dict(id=ident,**g))
            if decisions.get(ident)=='new':
                if g['locked']:raise ValueError('不能用新转换替换锁定手改 '+ident)
                continue
            if decisions.get(ident)!='keep':continue
        else:automatic.append(ident)
        keep.extend(g['old'])
        skip.extend(g['new'])
    if set(decisions)-{c['id'] for c in conflicts}:raise ValueError('有不属于本次比对的选择')
    token=_digest([old.project_uid,old.revision,doc.project_uid,doc.revision,meta['receipt'],
                   {k:signature(p) for k,p in old.parts.items()}])
    plan=dict(token=token,conflicts=conflicts,automatic=automatic,added=extra,old_revision=old.revision,
              message=f'自动保留 {len(automatic)} 处手改，{len(extra)} 个加件，{len(conflicts)} 处冲突')
    if r.get('inspect'):return plan
    if r.get('merge_token')!=token:raise ValueError('检查结果已过期，请重新检查冲突')
    if any(decisions.get(c['id']) not in ('keep','new') for c in conflicts):raise ValueError('请逐处选择留手改或用新转换')
    return old,objects,keep+extra,skip,plan


def transfer(doc,obs,parts,merge):
    old,objects,keep,skip,plan=merge
    scene=bpy.context.scene
    source=old.settings['qx_branch']
    owners={**source['base'],**source.get('carried',{})}
    remove={parts[k] for k in skip}
    if any(p.parent_uid in remove for p in doc.active_parts() if p.uid not in remove):
        raise ValueError('被替换件仍有子件，请先核对根与分组')
    for k in remove:
        ob=obs.pop(k)
        scene.collection.objects.unlink(ob) if ob.name in scene.collection.objects else bpy.data.objects.remove(ob,do_unlink=True)
        doc.parts[k].state='deleted_by_user'
    # 保留基线中的删除标记。下次再合并时仍以这次的原始回读为准。
    mapping={k:new_uid() for k in keep if k in objects}
    doc.settings['qx_branch']['carried']={uid:dict(owners=owners[k]['owners']) for k,uid in mapping.items() if k in owners}
    pending=[]
    for k,uid in mapping.items():
        p=deepcopy(old.parts[k])
        ob=objects[k]
        if ob.modifiers or ob.constraints or ob.animation_data or p.link or p.anchors or p.source_meta.get('uncertain'):
            raise ValueError(p.name+' 有外部依赖或来源不清，已停止合并')
        if p.parent_uid and p.parent_uid not in mapping:
            host=old.parts[p.parent_uid]
            matches=[h.uid for h in doc.active_parts() if h.kind==host.kind=='group' and h.export_group==host.export_group]
            if len(matches)!=1:raise ValueError(p.name+' 的上级没有唯一对应')
            p.parent_uid=matches[0]
        else:p.parent_uid=mapping.get(p.parent_uid)
        p.uid=uid
        p.source_meta['previous_piece']=dict(project=old.project_uid,id=k)
        for field in ('source_guid','source_owner','gia_doc','gia_start'):p.source_meta.pop(field,None)
        copied=ob.copy()
        if ob.data:
            copied.data=ob.data.copy()
            for slot in copied.material_slots:
                if slot.material:slot.material=slot.material.copy()
        copied['qx_id']=uid
        copied.parent=None
        scene.collection.objects.link(copied)
        obs[uid]=copied
        doc.add_part(p)
        pending.append((copied,p,ob.matrix_world.copy()))
    for ob,p,matrix in pending:
        if p.parent_uid:ob.parent=obs[p.parent_uid]
        ob.matrix_world=matrix
    live.update_observed(doc,obs,list(mapping.values()))
    doc.settings['qx_branch']['merged']=dict(previous=old.project_uid,revision=old.revision,origin_map=mapping)
    live.record(doc,[],'user','另存合并稿',plan['token'])
    return dict(plan,carried=mapping,removed=sorted(remove))
