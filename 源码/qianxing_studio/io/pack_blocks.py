"""从旧工程 源码/harbor/pack.py:9–36 移植。只调整本次输出，不改活稿或原始归属。

归并顺序沿白模局部 X/Y/Z。每次必须共用两个完整端面，只有一条边相邻不算。
同部位是旧稿登记的 owner_id 或当前稿显式指定的角色、部位号、父件。
"""
from collections import defaultdict
import math
from itertools import product
import numpy as np

from .. import protocol as P
from ..protocol import math3d as M
from ..project.limits import check_budget
from .receipts import owners
from . import reedit


def _identity(p):
    meta=p.source_meta
    legacy=meta.get('owner_id')
    role=p.semantic_role
    # 迁入时 part_id 是单件旧编号。它不取代旧稿的同属判定，但按部件分组时仍分开。
    part=None if legacy else p.params.get('part_id')
    if not (legacy or part or p.parent_uid or role and role!='part'):return None
    return (meta.get('legacy_instance'),legacy,role,p.parent_uid,p.template_uid,str(part))


def _protected(doc,p,ob,keep):
    meta=p.source_meta
    if (p.manual_override_fields or any(p.locks.values()) or p.anchors or p.gameplay_mounts or
            meta.get('manual_origins') or meta.get('legacy_changes') or meta.get('legacy_support') or
            p.link.get('exceptions') or ob.modifiers or ob.constraints or ob.children):
        return True
    if any(p.params.get(k) for k in ('manual','socket','sockets','connector','interface','support_for',
                                      'qx_gauge','qx_output','qx_tree')):
        return True
    if any(k in keep for k in (p.uid,p.semantic_role,meta.get('owner_id'),p.parent_uid,
                               str(p.params.get('part_id','')))):
        return True
    data=doc.settings.get('legacy_sources',{}).get(meta.get('legacy_instance'),{}).get('data',{})
    stored=data.get('document',{})
    key=meta.get('legacy_id')
    if isinstance(key,str) and meta.get('legacy_format') in ('harbor.source.1','harbor.capture','stage4.tea-source.v1'):
        original=stored.get('parts',stored.get('rows',{})).get(key,{})
        if (original.get('manual') or original.get('lock') or original.get('socket')
                or stored.get('manual',{}).get(key)):return True
        if meta.get('owner_id') in data.get('parameters',{}).get('keep',[]):return True
    return False


def _group(row,r):
    if r.get('mode')=='prefab':return r.get('group_name','主体')
    return {'name':row['row']['name'],'part':row.get('part_id'),
            'collection':row.get('collection')}.get(r.get('group_by')) or row['group']


def _cap(row,r,index):
    """避免引入超限件，保留显式实物根的尺度和转轴。"""
    if r.get('mode')=='static_entities' and not r.get('parent_groups') and not r.get('roots'):
        return P.MAX_SCALE_AXIS
    plan=row.get('group_plan') or {}
    group=_group(row,r)
    root=plan.get('root_uid') if plan.get('configured') else None
    root=root or r.get('roots',{}).get(group,r.get('root_uid'))
    if root==row['uid']:return 0.
    if root in index:
        factor=min(index[root]['row']['scale'])
    else:
        factor=plan.get('host_scale',r.get('host_scales',{}).get(group,r.get('host_scale',1.)))
    if type(factor) not in (float,int) or not math.isfinite(factor) or factor<=0:
        raise ValueError('归并宿主倍率须为有限正数')
    return min(1.,factor)*P.MAX_SCALE_AXIS


def _info(row,axis):
    mat=row['matrix']
    size=np.linalg.norm(mat[:3,:3],axis=0)
    if min(size)<=0 or not np.isfinite(mat).all():return
    basis=mat[:3,:3]/size
    if np.linalg.det(basis)<=0 or not np.allclose(basis.T@basis,np.eye(3),atol=1.e-6,rtol=0):return
    center=basis.T@mat[:3,3]
    return tuple(basis.round(7).flat),center[axis]-size[axis]/2,center[axis]+size[axis]/2


def _cell(x,axis,side):
    m=x['matrix']
    return tuple(np.floor((m[:3,3]+side*m[:3,axis]/2)/2.e-6).astype(np.int64))


def _merge(a,b,axis,cap):
    """以当前求值坐标复核四角和合并后的边界。绝不缩小或截断超长板。"""
    from .exchange import tx
    left=a['matrix']
    right=b['matrix']
    u=left[:3,axis]
    v=right[:3,axis]
    # 旧清单为双精度。Blender 活稿的矩阵为单精度，只容许端点计算的舍入误差。
    # 分轴判断，避免高处的一块板因为 Z 坐标大而掩盖真实 X 向留缝。
    eps=np.clip(np.maximum.reduce([np.spacing(np.abs(x).astype(np.float32))
                                   for x in (left[:3,3],right[:3,3],u,v)]),5.e-8,2.e-6)
    if np.linalg.norm(u)+np.linalg.norm(v)>cap:return
    shared=left[:3,3]+u/2-(right[:3,3]-v/2)
    other=[i for i in range(3) if i!=axis]
    delta=left[:3,other]-right[:3,other]
    for i,j in ((1,1),(-1,1),(1,-1),(-1,-1)):
        if np.any(np.abs(shared+delta@np.array([i*.5,j*.5]))>eps):return
    if np.any(np.abs(u/np.linalg.norm(u)-v/np.linalg.norm(v))*np.linalg.norm(v)>eps):return
    matrix=left.copy()
    matrix[:3,axis]=u+v
    matrix[:3,3]+=v*.5
    trs=M.blender_matrix_to_native_trs(matrix,mirror_symmetric_x=True)
    if max(trs['scale'])>cap:return
    ids=tuple(owners(a)+owners(b))
    item=dict(a['row'],**trs,source_ids=ids)
    local=tx(a['world'],np.linalg.inv(left))
    return dict(a,row=item,source_ids=ids,matrix=matrix,world=tx(local,matrix))


def pack(doc,obs,rows,r,keep):
    from .seams import track
    from .exchange import tx
    index={x['uid']:x for x in rows}
    initial=index.copy()
    if len(index)!=len(rows):raise ValueError('归并前发现重复的输出编号')
    forced=set()
    for field in ('parent_groups','roots','host_scales'):
        if field in r and r[field] is not None and not isinstance(r[field],dict):
            raise ValueError(field+' 需要按组指定')
    for spec in (r.get('parent_groups') or {}).values():
        if isinstance(spec,dict):
            children=spec.get('children',[])
            if not isinstance(children,list) or any(not isinstance(v,str) for v in children):
                raise ValueError('父级归属需要有效子件名称列表')
            forced.update(children)
    groups={}
    for uid,x in index.items():
        p=doc.parts.get(uid)
        if (not p or p.kind!='primitive' or p.shape!='box' or x.get('converted') or x.get('seam_piece')
                or owners(x)!=[uid] or x['row']['name'] in forced):continue
        identity=_identity(p)
        if identity is None or _protected(doc,p,obs[uid],keep):continue
        plan=x.get('group_plan') or {}
        if str(r.get('root_kind','')).upper()=='RANDOM_GROUP_OBJECT':continue
        cap=_cap(x,r,index)
        if not cap:continue
        item=x['row']
        group_owner=plan.get('owner') if plan.get('configured') else None
        groups[uid]=(identity,x['group'],_group(x,r),group_owner,x.get('collection'),p.material_slot,
                     x['static'],item['template_id'],item['appearance'].fingerprint_tuple(),item['collision'],
                     item['climbable'],tuple(sorted(x['extra'].items())),cap)
    for axis in range(3):
        buckets=defaultdict(list)
        for uid,key in groups.items():
            if uid not in index:continue
            info=_info(index[uid],axis)
            if info:
                cross,lo,hi=info
                buckets[key,cross].append((lo,hi,uid))
        for (key,_),seq in buckets.items():
            if len(seq)<2:continue
            # 旋转长板的中心投影在单精度下会落到相邻舍入格。
            # 用实际端面的三维邻格取候选，再按四角检查，绝不只靠落格判断。
            ends=defaultdict(list)
            for _,_,uid in sorted(seq):
                x,y,z=_cell(index[uid],axis,-1)
                target=uid
                for i,j,k in product((-1,0,1),repeat=3):
                    choices=ends.get((x+i,y+j,z+k),())
                    for first in choices:
                        joined=_merge(index[first],index[uid],axis,key[-1])
                        if not joined:continue
                        index[first]=joined
                        del index[uid]
                        choices.remove(first)
                        target=first
                        break
                    if target!=uid:break
                ends[_cell(index[target],axis,1)].append(target)
    result=list(index.values())
    for x in result:
        if len(owners(x))>1 and x['uid'] in groups:
            track([x])
            # 用每块原件的实际顶点登记在合并件局部坐标内的范围。
            # 回读只需从文件所得的世界变换和射线命中点，不再求值当前原稿。
            inverse=np.linalg.inv(x['matrix'])
            x['lineage']=[]
            for k in owners(x):
                points=tx(initial[k]['world'],inverse)
                x['lineage'].append(dict(part=k,legacy_id=doc.parts[k].source_meta.get('legacy_id'),
                      copied_from=doc.parts[k].cloned_from_uid,
                      block_bounds=[points.min(0).tolist(),points.max(0).tolist()]))
    return result


def collect(doc,obs,request,collect_raw):
    enabled=request.get('pack_blocks',False)
    if type(enabled)!=bool:raise ValueError('长板归并开关必须为布尔值')
    keep=request.get('pack_keep',[])
    if not isinstance(keep,list) or any(not isinstance(x,str) or not x.strip() for x in keep):
        raise ValueError('请用部位角色或原件编号列表指定不归并的件')
    if not enabled:
        if keep:raise ValueError('指定不归并部位前需要开启长板归并')
        return collect_raw(doc,obs,request)
    if reedit.use_source(doc,request):
        raise ValueError('保留回编须保持原件和原归属。请换为普通或分组导出后再归并')
    has_budget='budget' in request
    budget=request.pop('budget',None)
    try:rows=collect_raw(doc,obs,request)
    finally:
        if has_budget:request['budget']=budget
    packed=pack(doc,obs,rows,request,set(keep))
    check_budget(len(packed),budget)
    return packed

