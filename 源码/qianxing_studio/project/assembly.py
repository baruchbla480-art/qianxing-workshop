"""现场选择 → 可重用的手搭配方 → 组合实例。保留部位身份、接口、保护项和可调参数。"""
from collections import defaultdict
from copy import deepcopy
import math
import numpy as np
from mathutils import Matrix, Vector
from . import linked,live,patch,proposals,rebuild,transaction as tx
from .schema import new_uid,ProjectDocument
from .fingerprint import _digest
from ..protocol.appearance import strict_bool

TITLES={'capture_assembly':'存成手搭配方','place_assembly':'按配方搭建','adjust_assembly':'调配方',
        'list_assemblies':'查看手搭配方','own_component':'换成自己的件'}
DIMS=('width','depth','height')


def _record(p,frame,ids,token=None):
    transform=patch.decompose(frame.inverted() @ tx.transform(p),p.scale)
    anchors=deepcopy(p.anchors)
    for a in anchors.values():
        if isinstance(a,dict) and a.get('mate',{}).get('id') not in ids:a.pop('mate',None)
    return dict(id=p.uid,name=p.name,assetId=token or (str(p.prefab_id) if p.kind=='native' else p.shape),
                visible=p.state!='temp_hidden',
                params={k:deepcopy(v) for k,v in p.params.items() if not linked.local_param(k)},
                locks={k:v for k,v in p.locks.items() if v},role=p.semantic_role,
                appearance=deepcopy(p.appearance),collision=p.collision,climbable=p.climbable,
                model_visible=p.model_visible,export_enabled=p.export_enabled,is_static=p.is_static,
                out_of_range_display_mode=p.out_of_range_display_mode,
                enable_out_of_range_run=p.enable_out_of_range_run,material_slot=p.material_slot,
                anchors=anchors,**transform)


def describe(d):
    return {k:deepcopy(d[k]) for k in ('name','description','parameters','count','connections','forbidden','size',
                 'classification','pivot','source_project','source_revision','source_ids') if k in d}


def capture(doc,obs,r):
    ids=linked.selected(doc,obs,r)
    if strict_bool(r.get('descendants',True),'包含下属部件'):
        children=defaultdict(list)
        for p in doc.active_parts():children[p.parent_uid].append(p.uid)
        seen=set(ids)
        for k in ids:
            for child in children[k]:
                if child not in seen:ids.append(child);seen.add(child)
    selected=set(ids)
    positions=[]
    for key in ids:
        p=doc.parts[key]
        if p.kind=='group':continue
        m=np.asarray(tx.transform(p))
        pts=patch.points(p) @ m[:3,:3].T + m[:3,3]
        if len(pts):positions.extend((pts.min(axis=0),pts.max(axis=0)))
    if not positions:raise ValueError('没有可以搭建的实物')
    lo,hi=np.min(positions,axis=0),np.max(positions,axis=0)
    pivot=tx.vec3(r.get('pivot',[(lo[0]+hi[0]).item()/2,(lo[1]+hi[1]).item()/2,lo[2].item()]),'配方支点')
    frame=Matrix.Translation(Vector(pivot))
    dims=(hi-lo).tolist()
    name=r.get('name','')
    if not isinstance(name,str) or not name.strip() or len(name)>100:raise ValueError('请填写 1 到 100 字的配方名称')
    key=r.get('definition') or name.strip()
    if not isinstance(key,str) or not key.strip():raise ValueError('请给配方指定名称')
    if key in doc.definitions:raise ValueError('已有同名配方，请换一个名字')
    parameters={k:dict(default=v,axis=i,unit='m') for i,(k,v) in enumerate(zip(DIMS,dims)) if v>1.e-7}
    extra=r.get('parameters',{})
    if not isinstance(extra,dict) or set(extra)&set(DIMS):raise ValueError('宽、深、高之外的参数请另外命名')
    parameters.update(deepcopy(extra))
    from ..modeling import collection
    nodes={}
    captured={}
    for k in ids:
        p=doc.parts[k]
        parent=doc.parts.get(p.parent_uid) if p.parent_uid in selected else None
        token=None
        if collection.required(p,obs[k]):
            collection.check_inputs(obs[k],selected)
            token,detail=collection.reference(p,obs[k])
            captured[token]=detail
        nodes[k]=_record(p,tx.transform(parent) if parent else frame,selected,token)
    roots=[]
    for k,node in nodes.items():
        parent=doc.parts[k].parent_uid
        if parent in nodes:nodes[parent].setdefault('decorations',[]).append(node)
        else:roots.append(node)
    ports=[dict(id=k,port=key,**{'interface':a}) for k,p in nodes.items() for key,a in p['anchors'].items()]
    forbidden={k:list(p['locks']) for k,p in nodes.items() if p['locks']}
    result=dict(name=name,description=str(r.get('description','')),classification=r.get('classification',{}),
          qx_assembly=True,version=2,captured=captured,components=roots,parameters=parameters,count=len(positions)//2,
          connections=ports,forbidden=forbidden,size=dims,pivot=pivot,source_ids=ids,
          source_project=doc.project_uid,source_revision=doc.revision)
    evaluate(result,{})
    return key,result


def _components(rows):
    for n in rows:
        yield n
        yield from _components(n.get('decorations',[]))


def _clamp(spec,name,value):
    if not isinstance(spec,dict) or 'default' not in spec:raise ValueError(f'参数 {name} 要指定默认值')
    low,high=spec.get('min',1.e-7 if 'axis' in spec else -1.e6),spec.get('max',1.e6)
    for number in (low,high,spec['default'],value):
        if type(number) not in (int,float) or not math.isfinite(number):raise ValueError(f'{name} 请填有限数字')
    if not low<=spec['default']<=high:raise ValueError(f'{name} 的默认值超出范围')
    if not low<=value<=high:
        from .limits import LimitError
        raise LimitError(f'{name} 允许 {low:g} 至 {high:g}',dict(minimum=low,maximum=high,requested=value),
                         [f'可改为 {max(low,min(value,high)):g}','也可以拆为多段'],object_id=name)
    if spec.get('integer') and int(value)!=value:raise ValueError(f'{name} 请填整数')
    return value


def _pose(row,affine,size):
    """没有剪切时完全沿用相对变换。斜杆两端随比例移动，截面保持正交。"""
    matrix=patch.local_matrix(row)
    stretched=affine @ matrix
    try:return patch.decompose(stretched,row.get('scale',[1.]*3))
    except ValueError:
        if row.get('locks',{}).get('rotation'):raise ValueError(f"{row['name']} 的旋转锁住了，调整此比例会使斜杆偏离接头")
        lengths=[matrix.col[i].xyz.length for i in range(3)]
        axis=int(np.argmax(lengths))
        v=matrix.col[axis].xyz
        u=stretched.col[axis].xyz
        if min(u.length,v.length)<1.e-8:raise ValueError('斜杆无法缩到零')
        rotation=v.rotation_difference(u).to_matrix()
        for i in range(3):
            w=(rotation @ matrix.col[i].xyz).normalized()*stretched.col[i].xyz.length
            for j in range(3):stretched[j][i]=w[j]
        return patch.decompose(stretched,row.get('scale',[1.]*3))


def evaluate(d,overrides):
    out=deepcopy(d)
    if not out.get('qx_assembly'):
        if overrides:raise ValueError('普通组合没有声明这些可调参数')
        return out,{}
    spec=out['parameters']
    if not isinstance(overrides,dict) or overrides.keys()-spec.keys():raise ValueError('配方没有这些参数，请核对参数名')
    values={k:_clamp(s,k,overrides.get(k,s.get('default'))) for k,s in spec.items() if isinstance(s,dict)}
    if len(values)!=len(spec):raise ValueError('参数需要字典')
    ratios=[1.,1.,1.]
    for k,v in values.items():
        if k in DIMS:ratios[DIMS.index(k)]=v/spec[k]['default']
    affine=Matrix.Diagonal(Vector((*ratios,1.)))
    index={}
    def visit(row,before,after):
        if row['id'] in index:raise ValueError('重复的部位身份')
        index[row['id']]=row
        old=before @ patch.local_matrix(row)
        if not live.same(ratios,[1.,1.,1.]):
            props=_pose(row,after.inverted() @ affine @ before,d['size'])
            locks=row['locks']
            for field,lock in (('position','position'),('rotation','rotation'),('scale','size')):
                if not any(locks.get(key) for key in (lock,'all','transform')):row[field]=props[field]
        new=after @ patch.local_matrix(row)
        for child in row.get('decorations',[]):visit(child,old,new)
    for row in out['components']:visit(row,Matrix.Identity(4),Matrix.Identity(4))
    for k,v in values.items():
        s=spec[k]
        if k in DIMS:continue
        if not isinstance(s.get('bindings'),list) or not s['bindings']:raise ValueError(k+' 尚未绑定部位')
        for b in s['bindings']:
            if not isinstance(b,dict) or b.get('id') not in index:raise ValueError(k+' 绑定的部位不存在')
            target=index[b['id']]
            root,_,axis=b.get('field','').partition('.')
            if root not in ('scale','position','rotation') or axis not in ('0','1','2'):raise ValueError(k+' 需要明确三轴之一')
            if any(target['locks'].get(name) for name in ('size' if root=='scale' else root,'transform','all')):
                raise ValueError(f"{target['name']} 的 {root} 已锁住，不能绑定参数 {k}")
            factor=patch.number(b.get('factor',1),'系数')
            # 默认以当前手搭的数据为零点，用户也能直接指定截距。
            original=target[root][int(axis)]
            bias=patch.number(b.get('bias',original-factor*s['default']),'截距')
            result=factor*v+bias
            if root=='scale' and abs(result)<1.e-7:raise ValueError(f'{k} 让零件倍率变成了零')
            target[root][int(axis)]=result
    return out,values


def _root_row(root):
    return dict(id=root.uid,name=root.name,assetId=root.params['definition'],group=root.export_group,
                **patch.decompose(tx.transform(root),root.scale))


def generate(doc,row,values=None):
    """只在记录里展开，不在 Blender 创建临时目标。"""
    key=patch.asset_id(row)
    if key not in doc.definitions:raise ValueError('配方不存在 '+key)
    if doc.definitions[key].get('qx_recipe'):
        from ..modeling import recipes
        return recipes.generate(doc,row,values)
    definitions=dict(doc.definitions)
    definitions[key],params=evaluate(definitions[key],values or {})
    scratch=ProjectDocument(name=doc.name,definitions=definitions,settings=doc.settings)
    plan=patch.ScenePatch(scratch,'user')
    uid=plan.add(row)
    root=plan.work.parts[uid]
    if definitions[key].get('qx_assembly'):
        root.params['assembly_values']=params
        root.params['assembly_size']=doc.definitions[key]['size']
    parts=plan.work.parts
    remap_components(parts,uid)
    for p in parts.values():
        if p.uid!=uid:p.generated_baseline=rebuild.snapshot(p)
    return root,parts


def remap_components(parts,root):
    """每个同名子装配优先连回本实例，跨层引用找共同父路径最长且唯一的件。"""
    paths=_path_index(parts,root)
    by_ref=defaultdict(list)
    for path in paths:by_ref[path[-1]].append(path)
    def shared(a,b):
        i=0
        while i<min(len(a),len(b)) and a[i]==b[i]:i+=1
        return i
    for path,k in paths.items():
        p=parts[k]
        refs={}
        for socket in p.anchors.values():
            if not isinstance(socket,dict):continue
            ref=socket.get('mate',{}).get('id')
            if not ref:continue
            candidates=by_ref.get(ref,[])
            if not candidates:continue
            score=max(shared(path,c) for c in candidates)
            nearest=[c for c in candidates if shared(path,c)==score]
            if len(nearest)!=1:raise ValueError(f'{p.name} 的接口目标 {ref} 对应多个实例，请分开设定')
            refs[ref]=paths[nearest[0]]
        rebuild.remap_ports(p,refs)
    return paths


def _path_index(parts,root):
    table={}
    retired={r['uid']:tuple(r['path']) for r in parts[root].params.get('slot_history',{}).values()}
    def lookup(p):
        if p.uid==root:return ()
        if p.uid in table:return table[p.uid]
        if not p.params.get('component_ref'):return None
        branch=lookup(parts[p.parent_uid]) if p.parent_uid in parts else retired.get(p.parent_uid)
        if branch is not None:
            path=branch+(p.params['component_ref'],)
            table[p.uid]=path
            return path
    for p in parts.values():lookup(p)
    paths={v:k for k,v in table.items()}
    if len(paths)!=len(table):raise ValueError('同一实例下有重复的配方部位，请先核对件号')
    return paths


def _retire(current,base,report,history,path,root=None):
    """自动减数与人手删除分开。手改、换件或受保护的部件不能随配方悄悄消失。"""
    changed=set(current.manual_override_fields)-{'state'}
    if current.is_locked('delete') or any(current.locks.values()):changed.add('保护')
    if current.params.get('qx_authored_part'):changed.add('自换件')
    coordinated=bool(root and root.link and current.link and not current.link.get('exceptions')
                     and current.link['family']==root.link['family'] and current.link['instance']==root.link['instance'])
    if current.link and not coordinated:changed.add('联动')
    if current.mesh_digest and current.source_meta.get('canonical_mesh') not in (None,current.mesh_digest):
        changed.add('手改网格')
    for ch in live.compare({base.uid:base},{current.uid:current}):
        field=ch.get('path','state')
        if field in {'mesh_digest','source_meta','generated_baseline','state','name'}:continue
        if coordinated and (field=='link' or field.startswith('link.') or field in ('cloned_from_uid','params.qx_copy_set')):continue
        changed.add(field)
    if changed:
        raise ValueError(f'{current.name} 有 '+ '、'.join(sorted(changed)[:5])+'，减件会丢失改动，已保留原稿')
    history[_digest(path)]=dict(path=list(path),uid=current.uid,hidden=current.state=='temp_hidden')
    report.setdefault('removed',[]).append(current.uid)


def recompile(before,work,root,values,decisions=None):
    """每个实例用自身位置、例外与上次参数重算。所有实例都通过才提交。"""
    if not root.link:return _recompile(before,work,root,values,decisions)
    refs=root.link
    old=root.params.get('assembly_values',{})
    changed={k:v for k,v in values.items() if k not in old or not live.same(v,old[k])}
    removed=set(old)-set(values)
    peers=[root]
    if not refs.get('variant') and not linked.protected(refs,'params'):
        for p in work.active_parts():
            if (p.uid==root.uid or p.link.get('family')!=refs['family'] or p.link.get('member')!=refs['member']
                or linked.protected(p.link,'params')):continue
            if p.params.get('definition')!=root.params.get('definition'):
                raise ValueError('联动配方的定义不再相同，请先设参数例外')
            peers.append(p)
    rebuilt=set(getattr(work,'_qx_rebuilt_links',set()))
    result={}
    for index,other in enumerate(peers):
        if index and not changed and not removed:continue
        params=values if not index else dict(other.params.get('assembly_values',{}),**changed)
        if index:
            for key in removed:params.pop(key,None)
        paths=_path_index(work.parts,other.uid)
        rebuilt.update([other.uid,*paths.values()])
        choices=deepcopy(decisions or {})
        if index:
            for uid in paths.values():
                piece=work.parts[uid]
                for aspect in linked.LOCK_FIELDS:
                    if linked.protected(piece.link,aspect):
                        choices.setdefault(uid,{})[aspect]='current'
        report=_recompile(before,work,other,params,choices)
        fresh=set(report['created'])
        if fresh:
            for path,uid in _path_index(work.parts,other.uid).items():
                if uid not in fresh:continue
                member='member_'+_digest([refs['member'],path])[:16]
                work.parts[uid].link=linked.relation(dict(other.link,member=member))
        rebuilt.update(fresh)
        if index:result.setdefault('linked_instances',{})[other.uid]=report
        else:result=report
    work._qx_rebuilt_links=rebuilt
    return result

def _recompile(before,work,root,values,decisions=None):
    row=_root_row(root)
    old_params=root.params.get('assembly_values',{})
    _,previous=generate(before,row,old_params)
    upcoming,staged=generate(work,row,values)
    known=_path_index(work.parts,root.uid)
    old=_path_index(previous,root.uid)
    new=_path_index(staged,root.uid)
    history=deepcopy(root.params.get('slot_history',{}))
    prior_ids={uid:known[k] for k,uid in old.items() if k in known}
    mapping={uid:known.get(path,history.get(_digest(path),{}).get('uid',uid)) for path,uid in new.items()}
    for path,key in new.items():
        if mapping[key] in work.parts and path not in known:
            mapping[key]=new_uid('member')
    report={'created':[],'updated':[],'retained_deletions':[],'locked':{}}
    conflicts=[]
    skipped=[]
    for path in sorted(old.keys()|new.keys()):
        if any(path[:len(a)]==a for a in skipped):continue
        current=work.parts.get(known.get(path))
        if current and current.state=='deleted_by_user':
            skipped.append(path)
            report['retained_deletions'].append(current.uid)
            continue
        if path not in new:
            if not current:continue
            base=deepcopy(previous[old[path]])
            base.uid=current.uid
            base.parent_uid=known.get(path[:-1],root.uid)
            rebuild.remap_ports(base,prior_ids)
            _retire(current,base,report,history,path,root)
            work.parts.pop(current.uid)
            continue
        else:
            planned=deepcopy(staged[new[path]])
            planned.uid=mapping[new[path]]
            planned.parent_uid=mapping.get(planned.parent_uid,planned.parent_uid)
            rebuild.remap_ports(planned,mapping)
        if not current:
            if path in old:
                raise ValueError(f'{root.name} 的部位 {path[-1]} 已改挂，先确认新的上级再重算')
            planned.generated_baseline=rebuild.snapshot(planned)
            if history.pop(_digest(path),{}).get('hidden'):planned.state='temp_hidden'
            work.add_part(planned)
            report['created'].append(planned.uid)
            continue
        if path not in old:raise ValueError('新增部位与现有部位编号相同，请核对对应关系')
        base=deepcopy(previous[old[path]])
        base.uid=current.uid
        base.parent_uid=known.get(path[:-1],root.uid)
        rebuild.remap_ports(base,prior_ids)
        base.generated_baseline=planned.generated_baseline=None
        planned.uid=current.uid
        merged,issues,locked=rebuild.merge(base,current,planned,(decisions or {}).get(current.uid,{}))
        conflicts.extend(issues)
        if locked:report['locked'][current.uid]=locked
        if live.compare({current.uid:current},{current.uid:merged}):
            work.parts[current.uid]=merged
            report['updated'].append(current.uid)
    if conflicts:raise rebuild.Conflict(conflicts)
    if history:root.params['slot_history']=history
    else:root.params.pop('slot_history',None)
    if root.params.get('qx_recipe_root'):
        from ..modeling import recipes
        recipes.update_root(root,upcoming)
    if 'assembly_values' in upcoming.params:root.params['assembly_values']=upcoming.params['assembly_values']
    return report


def revised_definitions(before,work):
    changed={key for key in before.definitions if key in work.definitions and before.definitions[key]!=work.definitions[key]}
    if not changed:return
    # 由内向外只查引用了这些定义的组合。每个顶层实例只展开一次。
    while True:
        affected=changed|{k for k,d in work.definitions.items() if any(patch.asset_id(n) in changed for n in d['components'])}
        if affected==changed:break
        changed=affected
    for p in work.active_parts():
        if (p.uid in before.parts and p.params.get('definition') in changed and
            not p.params.get('component_ref') and p.params['definition'] in before.definitions):
            recompile(before,work,p,p.params.get('assembly_values',{}))


def dispatch(doc,obs,r,actor='user',*,preview_only=False):
    replayed=proposals.replay(doc,r)
    if replayed:return replayed
    cmd=r['cmd']
    if cmd=='list_assemblies':
        return dict(definitions={k:describe(d) for k,d in doc.definitions.items() if d.get('qx_assembly')})
    if r.get('decisions') and actor!='user':raise ValueError('手改冲突由你本人处理')
    work=deepcopy(doc)
    result={}
    if cmd=='capture_assembly':
        key,d=capture(doc,obs,r)
        patch.update_project(work,dict(upsertDefinitions={key:d}))
        result.update(definition=key,recipe=describe(d))
    elif cmd=='place_assembly':
        key=r.get('definition')
        row=dict(id=r.get('id') or new_uid('assembly'),assetId=key,position=r.get('position',[0.,0.,0.]),
                 rotation=r.get('rotation',[0.,0.,0.]),scale=r.get('scale',[1.,1.,1.]),group=r.get('group',key))
        if r.get('name'):row['name']=r['name']
        if r.get('alignToGround'):row.update(alignToGround=True,groundY=r.get('groundY',0))
        root,parts=generate(work,row,r.get('params',{}))
        for p in parts.values():
            p.lock_owners={k:actor for k,b in p.locks.items() if b}
            work.add_part(p)
        result.update(root=root.uid,members={p.params.get('component_ref'):k for k,p in parts.items() if k!=root.uid})
    elif cmd=='adjust_assembly':
        root=tx.by_id(work,r.get('id'))
        while root.parent_uid and 'assembly_values' not in root.params:root=tx.by_id(work,root.parent_uid)
        if 'assembly_values' not in root.params:raise ValueError('请先选中手搭配方的实例')
        if not isinstance(r.get('params'),dict):raise ValueError('需要一组配方参数')
        reset=strict_bool(r.get('reset',False),'复位实例')
        if reset:
            if r['params']:raise ValueError('复位使用原配方参数，请把 params 留空')
            if root.link:raise ValueError('请先把要复位的实例设为独立，避免改到其他联动件')
            if root.is_locked('params'):raise ValueError('实例参数已锁定，已保留原稿')
            definition=work.definitions.get(root.params.get('definition'),{})
            if not definition.get('qx_assembly') or definition.get('qx_recipe'):
                raise ValueError('请先选中手搭配方的实例')
            members=set(_path_index(work.parts,root.uid).values())
            if any(work.parts[k].link for k in members):
                raise ValueError('部件仍与其他实例联动，不能单独复位')
            preview_only=True
            # evaluate 读取原件默认尺寸。复用三方合并保留作者对具体部位的改动和删除。
            values={}
        else:values=dict(root.params['assembly_values'],**r['params'])
        try:result=recompile(doc,work,root,values,r.get('decisions'))
        except rebuild.Conflict as err:return dict(changed=False,conflicts=err.rows,revision=doc.revision,message=str(err))
        result.update(root=root.uid,params=root.params['assembly_values'])
        if reset:
            result.update(reset=True,retained_manual=[k for k in sorted(members) if k in work.parts
                          and (work.parts[k].manual_override_fields or work.parts[k].params.get('qx_authored_part'))])
    elif cmd=='own_component':
        from . import own
        result=own.replace(work,obs,r)
    label=TITLES[cmd]+' · '+str(result.get('definition') or r.get('definition') or r.get('name') or work.name)
    answer=proposals.commit_plan(doc,work,obs,r,actor,label,preview_only=preview_only)
    answer.update(result)
    return answer


def draw(layout,context,button):
    import json
    p=context.scene.qx
    header,body=layout.panel('QX_HAND_ASSEMBLY',default_closed=True)
    header.label(text='手搭配方和接口',icon='MOD_BUILD')
    if body is None:return
    try:doc=live.read(context.scene)
    except ValueError:
        body.label(text='请先检查这份稿件')
        return
    ids=[ob.get('qx_id') for ob in context.selected_objects if ob.get('qx_id') in doc.parts]
    key=context.active_object.get('qx_id') if context.active_object else None
    current=doc.parts.get(key)
    body.prop(p,'assembly_name')
    button(body,'选中的部分存为配方',dict(cmd='capture_assembly',name=p.assembly_name,ids=ids),'ADD')
    for name,d in doc.definitions.items():
        if d.get('qx_assembly'):
            label=f"放入 {d['name']} · {d['count']} 件"
            button(body,label,dict(cmd='place_assembly',definition=name,position=list(context.scene.cursor.location)),'PIVOT_CURSOR')
    if not current:return
    root=current
    while root.parent_uid in doc.parts and 'assembly_values' not in root.params:
        root=doc.parts[root.parent_uid]
    values=root.params.get('assembly_values')
    if values and not doc.definitions.get(root.params.get('definition'),{}).get('qx_recipe'):
        sub=body.box()
        sub.label(text=root.name,icon='OUTLINER_OB_GROUP_INSTANCE')
        sub.prop(p,'assembly_value')
        for k,v in values.items():
            label={'width':'宽','depth':'深','height':'高'}.get(k,k)
            button(sub,f'改{label} · 现为 {v:.4g}',dict(cmd='adjust_assembly',id=root.uid,params={k:p.assembly_value}))
        button(sub,'试复位这个实例',dict(cmd='adjust_assembly',id=root.uid,params={},reset=True,preview_only=True))
    if len(ids)==2 and key in ids:
        other=next(k for k in ids if k!=key)
        button(body,'用另一件替换活动件',dict(cmd='own_component',id=key,source=other),'FILE_REFRESH')
    box=body.box()
    button(box,'记下选中件的原稿',dict(cmd='remember_parts',ids=ids),'BOOKMARKS')
    if current.generated_baseline:
        button(box,'按上方新尺寸重算相邻件',dict(cmd='regenerate',operations=[dict(id=key,size=list(p.size))]))
    box.prop(p,'socket_name')
    box.prop(p,'socket_position')
    box.prop(p,'socket_directed')
    if p.socket_directed:
        box.prop(p,'socket_normal')
        box.prop(p,'socket_up')
    if p.socket_name:
        anchor=dict(current.anchors.get(p.socket_name,{}),position=list(p.socket_position))
        if p.socket_directed:anchor.update(normal=list(p.socket_normal),up=list(p.socket_up))
        button(box,'添加或改接口',dict(cmd='edit',id=key,
            anchors={**current.anchors,p.socket_name:anchor}))
    if len(ids)==2:
        box.prop(p,'socket_align')
        if p.socket_align:box.prop(p,'socket_spin')
        box.prop(p,'socket_gap')
    for name,a in current.anchors.items():
        if a.get('mate'):
            button(box,'分开 '+name,dict(cmd='disconnect_socket',id=key,port=name),'UNLINKED')
        elif len(ids)==2 and key in ids:
            second=doc.parts[next(k for k in ids if k!=key)]
            for port,b in second.anchors.items():
                if not b.get('mate'):
                    button(box,f'{name} 接到 {second.name} 的 {port}',dict(
                        cmd='connect_sockets',id=key,port=name,other=second.uid,other_port=port,
                        auto_align=p.socket_align,spin=p.socket_spin if p.socket_align else 0,gap=p.socket_gap,
                        preview_only=bool(p.socket_align or p.socket_gap)),'LINKED')
        else:box.label(text='空接口 · '+name)
    conflict=json.loads(context.window_manager.get('qx_rebuild_conflict','[]'))
    if conflict and doc.revision==conflict[1]:
        r,revision,rows=conflict
        box=body.box()
        box.alert=True
        box.label(text='原稿和新值都改过这里')
        decisions=deepcopy(r.get('decisions',{}))
        item=rows[0]
        key,path=item['uid'],item['field']
        field=aspect_label=path
        if path.startswith('appearance.'):field=rebuild.aspect(path)
        box.label(text=item.get('name',key)+' · '+aspect_label)
        box.label(text='手改 '+str(item.get('kept_manual','保留')))
        box.label(text='新值 '+str(item.get('rejected_planned','移除')))
        for label,value in [('保留手改','current'),('采用新值','proposal')]:
            decisions.setdefault(key,{})[field]=value
            button(box,label,dict(r,decisions=decisions,revision=revision,project=doc.project_uid))
