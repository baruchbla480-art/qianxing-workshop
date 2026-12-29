"""把当前稿件的实际墙轴交给 Pascal 求解。这里只改事务副本，统一校锁、核对范围和记历史。
源算法与许可见 vendor/pascal/墙体来源.md。不要就近拼接无关手搭件或不同变体实例。
"""
from collections import defaultdict
from copy import deepcopy
import math
import numpy as np
from ..project import live, transaction as tx, linked
from ..project.schema import new_uid
from ..vendor.pascal.runtime import Worker

_runner=Worker('wall-move.mjs')


def _changed(a,b):
    return not (live.same(a.location[:2],b.location[:2]) and live.same(a.size[0],b.size[0])
                and live.same(a.rotation_euler,b.rotation_euler) and a.scale[0]*b.scale[0]>0)


def _ends(p):
    if p.kind!='primitive' or p.prefab_id!=10009001 or any(abs(a)>2e-5 for a in p.rotation_euler[:2]):
        raise ValueError(p.name+' 已不是竖直白模直墙，请拆开后独立调整')
    if p.mesh_digest and p.source_meta.get('canonical_mesh')!=p.mesh_digest:
        raise ValueError(p.name+' 墙体形状已经手改，请拆开后独立调整')
    a=p.rotation_euler[2]
    d=np.array([math.cos(a),math.sin(a)])*math.copysign(.5*p.size[0],p.scale[0])
    return p.location[:2]-d,p.location[:2]+d


def _line(parts):
    a=_ends(parts[0])[0]
    b=_ends(parts[-1])[1]
    if np.linalg.norm(b-a)<.01:raise ValueError('相连的墙不能移动到两端重合')
    return dict(start=a.tolist(),end=b.tolist())


def _fit(work,p,a,b,*,explicit=False):
    """只调整指定端点。局部轴、厚度、底标高、手调的颜色和材质均保留。"""
    part=work.parts[p.uid]
    x,y=_ends(part)
    if live.same(x.tolist(),list(a)) and live.same(y.tolist(),list(b)):return
    if explicit:raise ValueError(p.name+' 的目标位置与相邻墙冲突，未覆盖指定位置')
    a,b=np.array(a),np.array(b)
    d=b-a
    size=float(np.linalg.norm(d))
    if size<.01:raise ValueError(p.name+' 靠近墙端，移墙将挤占门洞或令端墙消失')
    if part.scale[0]<0:d=-d
    old=part.rotation_euler[2]
    yaw=old+math.remainder(math.atan2(d[1],d[0])-old,2*math.pi)
    xy=((a+b)*.5).tolist()
    todo={}
    if not live.same(size,part.size[0]):
        tx.allowed(p,'mesh_digest')
        todo['size']=[size,*part.size[1:]]
    if not live.same(xy,part.location[:2]):todo['position']=[*xy,part.location[2]]
    if not live.same(yaw,old):todo['rotation']=[0,0,math.degrees(yaw)]
    if not todo:return
    if p.link and any(linked.protected(p.link,k) for k in (*todo,'geometry')):
        raise ValueError(p.name+' 设有联动例外，未更改。请确认后拆开或取消对应例外')
    tx.edit(part,todo)


def _doors(key,parts,line):
    """读取门楣的实际跨度。每个门洞两侧各有一段全高墙，门套不属于墙轴。"""
    a,b=np.array(line['start']),np.array(line['end'])
    d=(b-a)/np.linalg.norm(b-a)
    i=0
    while i<len(parts):
        if i+2>=len(parts):raise ValueError('门洞两侧墙体缺失，不能自动移动')
        head=parts[i+1]
        j=i+2
        while j<len(parts) and parts[j].semantic_role=='opening_frame':j+=1
        if j>=len(parts) or any(parts[k].semantic_role!='wall' for k in (i,i+1,j)):
            raise ValueError('墙体门套已拆开，不能自动移动')
        pos=float((head.location[:2]-a)@d)
        h=parts[i].size[2]-head.size[2]
        yield dict(type='door',id=f'door_{key}_{i}',parentId=key,wallId=key,object='node',
                   position=[pos,h/2,0],width=head.size[0],height=h,rotation=[0,0,0])
        i=j+1


def _expand(work,parts,old,line,explicit):
    """带门墙只伸缩两端的实墙，门套和墙楣仍落在原来的世界坐标。"""
    start,end=np.array(line['start']),np.array(line['end'])
    if len(parts)==1:
        _fit(work,parts[0],start,end,explicit=explicit)
        return
    if explicit:
        current=_line([work.parts[p.uid] for p in parts])
        if not all(live.same(current[k],line[k]) for k in ('start','end')):
            raise ValueError('带门墙的新位置和相邻墙有冲突，请重试')
        return
    if all(live.same(old[k],line[k]) for k in ('start','end')):return
    direction=end-start
    axis=np.subtract(old['end'],old['start'])
    if not np.allclose(direction/np.linalg.norm(direction),axis/np.linalg.norm(axis),atol=2e-6,rtol=0):
        raise ValueError('带门墙会翻转或倾斜，无法原地保留门洞，整批未执行')
    for p,at_start,new in ((parts[0],True,start),(parts[-1],False,end)):
        a,b=_ends(p)
        if at_start:a=new
        else:b=new
        if (b-a)@axis<=0:raise ValueError(p.name+' 需要保留门洞，不能把墙端移过门框')
        _fit(work,p,a,b)


def _solve(work,group,level,rows,moved):
    walls=[]
    doors=[]
    targets={}
    members={}
    for parts in rows.values():
        parts.sort(key=lambda p:p.params['variant_piece'])
        if [p.params['variant_piece'] for p in parts]!=list(range(len(parts))):
            raise ValueError('相连的墙有重号或拆出的手改件，请先拆开相应墙体')
        key='wall_'+str(len(walls))
        members[key]=parts
        line=_line(parts)
        p=parts[0]
        walls.append(dict(id=key,height=p.size[2],thickness=p.size[1],**line))
        if len(parts)>1:doors.extend(_doors(key,parts,line))
        if any(p.uid in moved for p in parts):
            current=_line([work.parts[p.uid] for p in parts])
            if not all(live.same(line[k],current[k]) for k in ('start','end')):targets[key]=current
    if not targets:return
    answer=_runner.call(dict(walls=walls,targets=targets,doors=doors))
    by_id={row['id']:row for row in answer['walls']}
    if not members.keys()<=by_id.keys():raise ValueError('移动会删掉原有墙体，整批未执行')
    for wall in walls:
        key=wall['id']
        _expand(work,members[key],wall,by_id[key],key in targets)
    for key,line in by_id.items():
        if key in members:continue
        # Pascal 的离轴移动在保留原转角时生成接墙。新件也进入校锁、选区和撤回路径。
        source=members[next(iter(targets))][0]
        a,b=np.array(line['start']),np.array(line['end'])
        delta=b-a
        height=line.get('height') or source.size[2]
        p=tx.new_part(dict(kind='box',name='转角接墙',role='wall',parent=group,group=source.export_group,
                   position=[*((a+b)*.5).tolist(),source.location[2]+(height-source.size[2])*.5],
                   rotation=[0.,0.,math.degrees(math.atan2(delta[1],delta[0]))],
                   size=[float(np.linalg.norm(delta)),line.get('thickness') or source.size[1],height],
                   collision=source.collision,params=dict(variant_role='wall',variant_node=new_uid('wall'),
                   variant_piece=0,qx_wall_level=level,
                   qx_wall_origin=source.params.get('qx_wall_origin',source.params['variant_node']))))
        p.appearance=deepcopy(source.appearance)
        work.add_part(p)


def components(before,group,rows):
    # 求解器会重建几何接点。两套分离的墙偶然移到一起，仍应只在原图的连通组内推导。
    source=before.parts[group].params['variant_source']
    nodes=before.variants[source]['graph']['nodes']
    neighbors={k:set() for k in rows}
    for k,parts in rows.items():
        targets=[e.get('target') for e in nodes.get(k,{}).get('links',[])
                 if isinstance(e,dict) and e.get('mode')=='linked']
        targets.append(parts[0].params.get('qx_wall_origin'))
        for target in targets:
            if isinstance(target,str) and target in rows:
                neighbors[k].add(target)
                neighbors[target].add(k)
    seen=set()
    for k in rows:
        if k in seen:continue
        todo=[k]
        chunk={}
        while todo:
            n=todo.pop()
            if n in seen:continue
            seen.add(n)
            chunk[n]=rows[n]
            todo.extend(sorted(neighbors[n]-seen,reverse=True))
        yield chunk


def propagate(before,work):
    """只处理带有实际连接的平面图。移动整个父组不重算，独立复制、脱组、楼层之间不串联。"""
    if not before.variants:return
    rows=defaultdict(lambda:defaultdict(list))
    moved=defaultdict(set)
    for p in before.active_parts():
        if p.params.get('variant_role')!='wall':continue
        q=work.parts.get(p.uid)
        if not q or q.state=='deleted_by_user' or not q.parent_uid or p.parent_uid!=q.parent_uid:continue
        parent=before.parts.get(p.parent_uid)
        source=parent and parent.params.get('variant_source')
        if not isinstance(source,str) or source not in before.variants:continue
        original=before.parts.get(p.cloned_from_uid)
        if original and p.parent_uid==original.parent_uid:continue
        uid=p.params.get('variant_node')
        if not isinstance(uid,str):continue
        node=before.variants[source]['graph']['nodes'].get(uid,{})
        if 'qx_wall_level' in p.params:level=p.params['qx_wall_level']
        elif any(edge.get('mode')=='linked' for edge in node.get('links',[]) if isinstance(edge,dict)):
            level=node.get('parentId')
        else:continue
        tag=p.parent_uid,level
        rows[tag][uid].append(p)
        if _changed(p,q):moved[tag].add(p.uid)
    try:
        for tag,ids in moved.items():
            group,level=tag
            if len(rows[tag])<=1:continue
            if _changed(before.parts[group],work.parts[group]):continue
            for chunk in components(before,group,rows[tag]):
                if len(chunk)>1 and any(p.uid in ids for parts in chunk.values() for p in parts):
                    _solve(work,group,level,chunk,ids)
    finally:
        if moved:_runner.close()

