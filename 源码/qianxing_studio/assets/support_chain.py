"""显式承托关系只作用于这次试排，采用和撤回沿用项目事务。
原件和许可见 assets/reference/Mira-Scene。将 Blender (x,y,z) 旋至 (x,z,-y)，保持面朝向。
"""
import math
from types import SimpleNamespace

import numpy as np
from . import mira_support as mira,settle
from .contact import TOL,_conflict
from ..project import transaction as tx

_TO_Y=np.array(((1.,0.,0.),(0.,0.,1.),(0.,-1.,0.)))
_REASONS={
    'invalid_child':'没有找到要落位的子件','invalid_parent':'没有找到承托物',
    'non_resting_relation':'仅接受 rests_on，悬挂请用挂放',
    'non_operational_edge':'关系未启用','below_confidence_threshold':'关系置信度不足',
    'multiple_operational_supporters':'同一件指定多个支撑关系','self_support':'不能自己支撑自己',
    'support_cycle':'支撑关系形成循环','missing_child_mesh':'子件没有网格',
    'missing_parent_mesh':'承托物没有网格','no_upward_support_surface':'指定承托物没有可用的朝上表面',
    'excessive_horizontal_shift':'超出水平移动距离',
}


def _reject(decisions,edges):
    for d in decisions:
        if d['status']!='skipped':continue
        e=edges[d['edge_index']]
        code=d['reason']
        extra=''
        if code=='excessive_horizontal_shift':
            extra=f" {d['horizontal_shift']:.5g} 米，上限 {d['horizontal_shift_limit']:.5g} 米"
        raise ValueError(f"{e['child']} → {e['parent']}，{_REASONS.get(code,code)}{extra} ({code})")


def _graph(ids,stable,options):
    g=options['support_graph']
    if not isinstance(g,dict) or set(g)-{'edges','moves','confidence_threshold','max_shift','floor_z'}:
        raise ValueError('请核对支撑关系 support_graph 参数')
    threshold=g.get('confidence_threshold',.9)
    floor=g.get('floor_z',0.)
    limit=g.get('max_shift')
    if not settle._positive(threshold,True) or threshold>1:raise ValueError('置信度阈值应在 0 到 1')
    if type(floor) not in (int,float) or not math.isfinite(floor):raise ValueError('地面高度须为有限值')
    if limit is not None and not settle._positive(limit,True):raise ValueError('最大水平移动距离须为非负数')
    edges=g.get('edges')
    if not isinstance(edges,list) or not 1<=len(edges)<=400:raise ValueError('请给出 1 至 400 条支撑关系')
    lookup=list(ids)
    names={k:f'object_{i:03d}' for i,k in enumerate(lookup)}
    normalized=[]
    parents={}
    for e in edges:
        if not isinstance(e,dict) or set(e)-{'child','parent','relation','confidence','operational'}:
            raise ValueError('请给出 child、parent、relation、confidence 和 operational 中的适用字段')
        child=e.get('child')
        parent=e.get('parent')
        confidence=e.get('confidence',1.)
        flag=e.get('operational',True)
        if not isinstance(child,str) or child not in ids:raise ValueError(f'{child} 不在本次选中范围内')
        if not isinstance(parent,str) or not parent:raise ValueError('缺少支撑件编号')
        if not settle._positive(confidence,True) or confidence>1 or type(flag)!=bool:
            raise ValueError('支撑关系置信度应为 0 到 1，启用标志须为布尔值')
        if parent=='floor':
            if child=='floor':raise ValueError('floor 代表虚拟地面，不能自己支撑自己')
            ref='floor'
        else:
            if parent not in names:
                if parent not in stable:raise ValueError(f'指定承托物 {parent} 不存在或不可见')
                names[parent]=f'object_{len(lookup):03d}'
                lookup.append(parent)
            ref=names[parent]
        normalized.append(dict(child=names[child],parent=ref,relation=e.get('relation','rests_on'),
                               confidence=confidence,operational=flag))
        parents[child]=parent
    source=dict(edges=normalized)
    decisions,order,children=mira.prepare_support_graph(source,len(lookup),threshold)
    _reject(decisions,edges)
    # 不要把同名的稿件当成约定的虚拟地面。
    if 'floor' in ids and 'floor' in parents.values():
        raise ValueError('选中的 floor 与虚拟地面重名，无法确定支撑关系')
    moves=g.get('moves',[])
    if not isinstance(moves,list) or len(moves)>400 or ('moves' in g and not moves):
        raise ValueError('根件移动请给出 1 至 400 项')
    intents={}
    for spec in moves:
        if not isinstance(spec,dict) or set(spec)-{'id','translation','yaw'}:raise ValueError('请核对支撑链根件变换')
        k=spec.get('id')
        if not isinstance(k,str) or k not in ids or parents.get(k) in ids:
            raise ValueError(f'{k} 不是本次选中的支撑链根件')
        if k in intents:raise ValueError(k+' 的根件变换重复')
        if k not in parents and not children[lookup.index(k)]:raise ValueError(k+' 与本次支撑关系无关')
        if not ('translation' in spec or 'yaw' in spec):raise ValueError(k+' 没有给出根件位移或转角')
        yaw=spec.get('yaw',0.)
        if type(yaw) not in (int,float) or not math.isfinite(yaw):raise ValueError('转角须为有限数值')
        intents[k]=(np.array(tx.vec3(spec.get('translation',[0.,0.,0.]),'根件位移')),math.radians(yaw))
    missing=set(ids)-set(parents)-set(intents)
    if missing:raise ValueError('选中件未指明承托关系或根件变换 '+str(sorted(missing)))
    return lookup,source,[lookup[i] for i in order if lookup[i] in ids],parents,intents,threshold,floor,limit


def _pose(work,order,parents,intents):
    """根件绕自己的世界支点转向，同时带走所有指定承托后代。"""
    poses={}
    for k in order:
        owner=parents[k] if k in parents else None
        if owner in poses:
            poses[k]=poses[owner]
            continue
        t,angle=intents.get(k,(np.zeros(3),0.))
        pivot=np.array(tx.by_id(work,k).location)
        c,s=math.cos(angle),math.sin(angle)
        rot=np.array([[c,-s,0.],[s,c,0.],[0.,0.,1.]])
        poses[k]=(rot,t+pivot-rot@pivot,angle,k)
    return poses


def _model(tri,floor):
    # 消除同一顶点随三角面重复出现造成的底部中位数偏移。
    v,idx=np.unique(tri.reshape(-1,3),axis=0,return_inverse=True)
    v[:,2]-=floor
    return SimpleNamespace(vertices=v@_TO_Y.T,faces=idx.reshape(-1,3))


def _actual_contacts(body,parent,stable,floor):
    if parent=='floor':
        points=body.mesh.reshape(-1,3)
        return [(0.,p,parent) for p in points if abs(p[2]-floor)<TOL]
    return [h for h in settle._contacts(body,stable[parent],3*TOL) if h[0]<=3*TOL]


def _check_collision(body,other):
    if np.any(body.lo>=other.hi-TOL) or np.any(other.lo>=body.hi-TOL):return
    problem=_conflict(body.mesh,other.mesh,0.)
    if problem:raise ValueError(f'{body.uid} 落位时与 {other.uid} 穿插，{problem}')


def _inset(key,mesh,parent,stable,decision,margin,floor):
    """最近点在台沿时，沿原纠偏方向寻找能满足实际接触安全余量的最近位置。"""
    shift=np.array(decision['xy_shift'])
    distance=float(np.linalg.norm(shift))
    if distance<TOL:return np.zeros(3)
    direction=np.r_[shift/distance,0.]
    available=decision['horizontal_shift_limit']-distance
    center,_,_=settle._mass(mesh)
    # 不跨第二处台口。仅在同一段持续接触的承托面上微调，不横穿其它物件。
    step=max(margin+2*TOL,4*TOL)
    depth=0.
    for _ in range(24):
        delta=direction*depth
        body=settle.Body(key,mesh+delta)
        hits=_actual_contacts(body,parent,stable,floor)
        if not hits:break
        try:
            settle._balance(key,hits,(center+delta)[:2],margin)
        except ValueError:
            if depth>=available:break
            depth=min(available,depth+step)
            step*=2
            continue
        return delta
    raise ValueError(key+' 最近承托点在台沿，限距内找不到满足安全余量的承托面')


def plan(work,ids,moving,stable,options):
    lookup,source,order,parents,intents,threshold,floor,shift_limit=_graph(ids,stable,options)
    limit=options.get('max_drop',100.)
    margin=options.get('stability_margin',.001)
    basket=options.get('container')
    masses=options.get('masses',{})
    poses=_pose(work,order,parents,intents)
    prepared={k:moving[k].mesh@r.T+t for k,(r,t,_,_) in poses.items()}
    meshes=[_model(prepared[k] if k in moving else stable[k].mesh,floor) for k in lookup]
    transforms,decisions,diagnostics=mira.GeometryPlacementBackend().optimize(
        meshes,[np.eye(4) for _ in meshes],source,threshold)
    _reject(decisions,options['support_graph']['edges'])
    corrections={k:m[:3,3]@_TO_Y for k,m in zip(lookup,transforms) if k in moving}
    answers={}
    for d in decisions:
        k=lookup[mira.object_index(d['child'])]
        info=dict(d,child=k,parent=parents[k])
        info['translation']=(np.array(d['translation'])@_TO_Y).tolist()
        info['xy_shift']=info['translation'][:2]
        info.pop('xz_shift',None)
        if 'support_height' in info:info['support_height']+=floor
        answers[k]=info
    details={}
    contacts={}
    weights={}
    warnings=[]
    fixed=tuple(stable.values())
    inherited={}
    for k in order:
        part=tx.by_id(work,k)
        r,t,angle,root=poses[k]
        parent=parents.get(k)
        extra=inherited.get(parent,np.zeros(3))
        delta=corrections[k]+extra
        if k in answers:
            added=_inset(k,prepared[k]+delta,parent,stable,answers[k],margin,floor)
            answers[k]['inset']=added.tolist()
            extra=extra+added
            delta=delta+added
        inherited[k]=extra
        position=r@part.location+t+delta
        rotation=np.degrees(part.rotation_euler)
        rotation[2]+=math.degrees(angle)
        total=position-np.array(part.location)
        if angle and part.is_locked('rotation'):raise ValueError(k+' 转角已锁定')
        if max(abs(delta[2]),abs(total[2]),abs(answers.get(k,{}).get('gap_before',0.)))>limit+TOL:
            raise ValueError(f'{k} 超过最大下落距离 {limit:g} 米')
        if shift_limit is not None and max(np.linalg.norm(total[:2]),np.linalg.norm(delta[:2]),
                answers.get(k,{}).get('horizontal_shift',0.))>shift_limit+TOL:
            raise ValueError(f'{k} 超出水平移动距离 {shift_limit:g} 米')
        landed=settle.Body(k,prepared[k]+delta)
        for other in stable.values():_check_collision(landed,other)
        # 不允许在选定支撑物时穿过中间未参与摆放的实体。
        if delta[2]<-TOL:
            falling=settle.Body(k,landed.mesh-[0,0,delta[2]])
            for other in fixed:
                if any(h[0]<-delta[2]-3*TOL for h in settle._contacts(falling,other,-delta[2])):
                    raise ValueError(f'{k} 到达指定支撑面前会碰到 {other.uid}')
        if parent is not None:
            contacts[k]=_actual_contacts(landed,parent,stable,floor)
            if not contacts[k]:raise ValueError(f'{k} 落位后未接触指定支撑面 {parent}')
        if basket:
            rim=stable[basket]
            if (parent!=basket and parent not in details) or np.any(landed.lo<rim.lo-TOL) or np.any(landed.hi>rim.hi+TOL):
                raise ValueError(k+' 未落在指定容器内或高过容器口')
            settle._inside_rim(rim,landed)
        center,volume,method=settle._mass(landed.mesh)
        if method=='薄壳估算':warnings.append(k+' 重心按薄壳面积估算')
        mass=float(masses.get(k,volume))
        weights[k]=[(center[:2],mass)]
        stable[k]=landed
        details[k]=dict(id=k,position=position.tolist(),rotation=rotation.tolist(),root=root,
            drop=-float(total[2]),translation=total.tolist(),correction=delta.tolist(),
            supports=[parent] if parent is not None else [],decision=answers.get(k),
            contacts=np.unique([v for _,v,_ in contacts.get(k,[])],axis=0).tolist(),
            center=center.tolist(),mass=mass,mass_method=method)
    for k in reversed(order):
        weight=sum(m for p,m in weights[k])
        center=sum(p*m for p,m in weights[k])/weight
        details[k].update(loaded_center=center.tolist(),supported_weight=weight)
        if k not in contacts:
            warnings.append(k+' 为指定姿态的根件，未指定底部支撑面')
            continue
        depth,outline,reactions=settle._balance(k,contacts[k],center,margin)
        details[k].update(margin=depth,footprint=outline)
        for below,xy,fraction in reactions:
            if below in weights:weights[below].append((xy,fraction*weight))
    for k in order:
        edits=dict(position=details[k]['position'])
        if poses[k][2]:edits['rotation']=details[k]['rotation']
        tx.edit(tx.by_id(work,k),edits)
    pairs=[]
    for pair in diagnostics['pairs']:
        pair=dict(pair)
        pair['objects']=[lookup[mira.object_index(x)] for x in pair['objects']]
        x,z,y=pair['overlap_xyz']
        pair['overlap_xyz']=[x,y,z]
        pairs.append(pair)
    return dict(layout=list(details.values()),skipped=[],placement=dict(method='Mira-Scene geometry',
        order=order,confidence_threshold=threshold,floor_z=floor,warnings=warnings,
        overlap_candidates=pairs,axes='Blender XYZ，Z 向上，单位米'))

