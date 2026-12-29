"""只在选定的输出副本，逐个核对拆组前的承载组。原始策略见 Mineshin 的底面降采样说明。"""
import random
from ..protocol import prefabs
from ..project.limits import check_budget
from . import reedit, receipts


def _loads(rows, request):
    """分组与实物根沿用写文件的分组函数。计数发生在自动拆组之前。"""
    plans={x['group']:x['group_plan'] for x in rows if x.get('group_plan',{}).get('configured')}
    mode=request.get('mode','grouped_hosts' if plans else 'static_entities')
    if mode=='static_entities' and not (request.get('roots') or request.get('parent_groups')):
        return {}
    configured=bool(plans and mode!='static_entities' and request.get('parent_groups') is None)
    by_owner=configured and mode!='dynamic_auto_assemble'
    settings=dict(request)
    if configured and mode=='dynamic_auto_assemble':
        settings.setdefault('roots',{label:v['root_uid'] for label,v in plans.items() if v.get('root_uid')})
    groups={}
    def plan(subset, options, owner=''):
        pieces=[prefabs._piece(row,i) for i,row in enumerate(subset)]
        maximum=options.get('max_per_parent',999)
        if type(maximum)!=int or not 1<=maximum<=999:
            raise ValueError('每组装饰数量须为 1 至 999')
        by=prefabs._group_plan(pieces,options,mode,maximum)
        rng=random.Random(options.get('random_seed',0))
        for label,(items,_) in by.items():
            kind='OBJECT' if label in options.get('roots',{}) else str(options.get('root_kind','EMPTY')).upper()
            root=prefabs._root_member(items,label,kind,options,rng)
            members=[subset[r['_source']] for r in items if r is not root]
            parts={part for row in members if row.get('converted') for part in receipts.owners(row)}
            key=(owner,label)
            groups[key]=(len(members),parts)
    if by_owner:
        grouped={}
        for x in rows:grouped.setdefault(x['group'],[]).append(x)
        if mode=='prefab' and len(grouped)>1:raise ValueError('单元件只能包含一个组，请选择一组')
        from ..protocol.blender_groups.prefabs import _options
        for name,subset in grouped.items():
            opt=dict(settings)
            if name in plans:
                opt.update(_options(plans[name]))
                opt.update(mode=mode,group_by='group',group_name=name)
                opt.pop('roots',None)
            plan(subset,opt,name)
    else:plan(rows,settings)
    return groups


def collect(doc,obs,request,make,*,split_files=False):
    if reedit.use_source(doc,request):raise ValueError('保留回编不简化底面，请另选分组导出')
    def evaluate(factors):
        r=dict(request,_empty_surfaces=[],_empty_losses={},_bottom_factor_by_uid=factors)
        r.pop('budget',None)
        rows=make(doc,obs,r)
        if not split_files:return rows,_loads(rows,r),r
        from ..protocol.blender_groups.direct_export import file_batches
        counts={}
        for subset,options in file_batches(rows,r):
            owner=subset[0]['group']
            for (_,label),load in _loads(subset,options).items():
                key=(owner,label)
                if key in counts:raise ValueError(f'同名文件 {owner} 对应多个集合，请先改名')
                counts[key]=load
        return rows,counts,r
    rows,counts,opts=evaluate({})
    before=len(rows)
    trials={k:[dict(factor=1,count=n)] for k,(n,parts) in counts.items() if n>999}
    pending=set(trials)
    factors={}
    for scale in (2,4,8,16):
        if not pending:break
        target=set().union(*(counts[k][1] for k in pending))
        if not target:break
        if any(target & parts for k,(n,parts) in counts.items() if k not in pending):
            raise ValueError('同一底面属于多个不同负载组，不能独立降档。请先按部位分组')
        factors.update(dict.fromkeys(target,scale))
        rows,now,opts=evaluate(factors)
        if set(counts)!=set(now) or any(counts[k]!=now[k] for k in counts if k not in pending):
            raise ValueError('底面分色改变了其他组归属，已停止。请改用按部件或集合分组')
        for key in sorted(pending):
            trials[key].append(dict(factor=scale,count=now[key][0]))
            if now[key][0]<=999:pending.remove(key)
        counts=now
    details=[]
    for key,attempts in trials.items():
        details.append(dict(group=key[0] or key[1],label=key[1],before=attempts[0]['count'],
                            after=attempts[-1]['count'],factor=attempts[-1]['factor'],
                            parts=sorted(counts[key][1]),attempts=attempts))
    if pending:
        key=sorted(pending)[0]
        hist='、'.join(str(t['factor'])+' 倍 '+str(t['count'])+' 件' for t in trials[key])
        raise ValueError(f'{key[0] or key[1]} 仍超过 999 件。{hist}。没有可继续简化的朝下贴图，请单独调整分组或精度')
    check_budget(len(rows),request.get('budget'))
    for name in ('_empty_surfaces','_empty_losses'):request[name]=opts[name]
    request['_bottom_report']=dict(before=before,after=len(rows),groups=details)
    return rows

