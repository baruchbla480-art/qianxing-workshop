"""承托、空气墙、逐件碰撞和脚下检查。所有修改走同一批事务。
千星MCP 70470757d PLATFORM_RULES.zh-CN.md 的矮墙实测用于警示。
可能漏铺的地面词表取自 疯狂世界 058267536b99 scripts/audit_scene.py，GPL-3.0。
"""
import math
import re
import collections
import numpy as np
import bpy
from mathutils import Matrix
from .. import command
from ..project.schema import new_uid
from ..project.transaction import vec3
from ..protocol.appearance import strict_bool
from . import bearing, clearance

NON_WALKABLE_PART = re.compile(r"剪刀撑|斜撑|护栏|栏杆|桥墩|栈柱|路灯|brace|railing|bridge_pier", re.I)
WALKABLE_COLLISION_KW = (
    "路面", "道路", "街道", "石阶", "台阶", "楼梯", "步道", "桥面", "地板", "平台", "台基",
    "铺面", "石板路", "栈道", "路基", "road", "street", "stair", "step", "bridge", "floor", "platform", "pad", "walkway", "deck",
)
COMMANDS={'support','collision_policy','collision_report','route','sightline','bearings','collision_view','distance_policy'}
ISSUES={'NO_SUPPORT':'脚下有缺口','STEP_TOO_HIGH':'落差太大','CROSS_STEP':'两脚横向落差太大',
        'SIDE_CLEARANCE':'肩宽不够','HEADROOM':'碰头','CAMERA_BLOCKED':'挡住镜头'}
MODES={'auto':'自动承托','floor':'隐形地板','step':'台阶','wall':'挡墙','rail':'护栏','ramp':'斜坡',
       'direct':'使用实物碰撞','none':'取消碰撞'}
MESHES={'MESH','FONT','CURVE','SURFACE','META'}


def targets(doc,obs,r,*,whole=False):
    ids=r.get('ids')
    if ids is None:
        ids=[r['id']] if r.get('id') else [k for k,o in obs.items() if whole or o.select_get()]
    if not isinstance(ids,list) or not ids or not all(type(x)==str and x in obs for x in ids):
        raise ValueError('请选中要处理的零件')
    parts=[doc.parts[k] for k in dict.fromkeys(ids) if obs[k].type in MESHES or doc.parts[k].kind=='group']
    if not parts:raise ValueError('当前选择没有实体')
    return parts


def _batch(ops,r,actor,label):
    from .. import command
    if not ops:raise ValueError('当前范围没有适用的零件')
    data=dict(cmd='batch',operations=ops,label=label,**{k:r[k] for k in ('op_id','revision','project') if k in r})
    if strict_bool(r.get('preview',False),'预演') or strict_bool(r.get('preview_only',False),'预演'):
        data['preview_only']=True
    return command(data,actor=actor)


def _positive(value,name,zero=False):
    if type(value) not in (float,int) or not math.isfinite(value) or value<0 or (not zero and value==0):
        raise ValueError(name+'需要有限'+('非负数' if zero else '正数'))
    return value


def support(doc,obs,r,actor):
    graph=bpy.context.evaluated_depsgraph_get()
    mode=r.get('mode','auto')
    if mode not in MODES:raise ValueError('未知承托模式')
    options={k:r[k] for k in ('spacing','thickness','wall_height') if k in r}
    if mode in ('wall','rail') and r.get('climbable'):
        raise ValueError('挡墙需关闭攀爬。需要攀爬的墙请改用实物碰撞')
    existing=collections.defaultdict(list)
    for p in doc.active_parts():
        if p.params.get('support_for'):
            existing[p.params['support_for']].append(p)
    ops=[];helpers=[];sources=[];warnings=[]
    ids={}
    for part in targets(doc,obs,r):
        parent=part.params.get('support_for') or part.uid
        if parent not in obs:raise ValueError('承托块找不到原件')
        ids[parent]=doc.parts[parent]
    deck=None
    if mode=='rail':
        faces=[_mesh(p,obs[p.uid],graph,camera=True) for p in doc.exportable_parts()
               if p.collision and p.params.get('walk',True) and p.uid not in ids and p.uid in obs
               and p.params.get('support_for') not in ids and obs[p.uid].type in MESHES]
        if faces:deck=clearance.MeshIndex(faces)
    for part in ids.values():
        uid=part.uid
        ob=obs[uid]
        if ob.type not in MESHES or not part.model_visible:continue
        old=sorted(existing[uid],key=lambda p:p.params.get('support_index',0))
        if not r.get('replace_manual',False) and any(p.manual_override_fields for p in old):
            raise ValueError(part.name+' 的承托块有手改，请保留它，或明确允许重算该块')
        sources.append(uid)
        if mode=='direct':
            ops.append(dict(cmd='edit',id=uid,collision=True,climbable=r.get('climbable',part.climbable),
                            params={'walk':strict_bool(r.get('walk',True),'walk')}))
        elif part.collision:
            ops.append(dict(cmd='edit',id=uid,collision=False))
        pieces=[]
        if mode not in ('none','direct'):
            mesh=clearance.blender_mesh(ob,graph,id=uid)
            pieces=bearing.fit(mesh['triangles'],mode,**options)
            if any(p['approx'] for p in pieces):
                warnings.append(f"{part.name} 曲边用 {max(p['approx'] for p in pieces)*100:.1f} 厘米分格近似，请看承托外框")
        for index,patch in enumerate(pieces):
            if mode=='rail':
                span=patch['size']
                along=int(np.argmax(span[:2]))
                heights=[]
                for f in np.linspace(-.497,.497,9):
                    origin=patch['center']+patch['axes'][:,along]*(span[along]*f)
                    origin[2]+=span[2]*.5
                    if deck:
                        hit=clearance.sightline(deck,origin,origin-[0.,0.,span[2]+4.])['first']
                        if hit:heights.append(hit['point'][2])
                if heights:
                    low=min(heights)
                    span[2]=max(heights)-low+max(bearing.MIN_WALL,options.get('wall_height',bearing.MIN_WALL))
                    patch['center'][2]=low+span[2]*.5
                else:
                    warnings.append(part.name+' 下面找不到可走面，先按本件下沿设防，请核对')
            angle=list(map(math.degrees,Matrix(patch['axes'].tolist()).to_euler('XYZ')))
            props=dict(position=patch['center'].tolist(),rotation=angle,size=patch['size'].tolist(),
                       collision=True,climbable=False,model_visible=False,group=part.export_group,
                       parent=uid,role='support',is_static=part.is_static,
                       params=dict(support_for=uid,support_index=index,walk=patch['walk'],support_mode=patch['mode'],
                                   part_id=part.params.get('part_id',uid)))
            if index<len(old):
                k=old[index].uid
                ops.append(dict(cmd='edit',id=k,**props))
            else:
                k=new_uid('support')
                ops.append(dict(cmd='create',kind='box',id=k,name=MODES[patch['mode']]+' · '+part.name,
                                color='#289CBB',**props))
            helpers.append(k)
        for unused in old[len(pieces):]:
            ops.append(dict(cmd='delete',id=unused.uid))
    if not sources:raise ValueError('请选可见的实体，空根和代理件没有踏面')
    if not ops:
        return dict(helpers=[],source_ids=sources,count=0,message='所选件没有碰撞可取消')
    result=_batch(ops,r,actor,MODES[mode])
    result.update(helpers=helpers,source_ids=sources,warnings=warnings,
                  message=f"{len(sources)} 件 · {len(helpers)} 个承托块"+(' · '+warnings[0] if warnings else ''))
    return result


def _policy(doc,obs,r,actor):
    ops=[]
    dist=r['cmd']=='distance_policy'
    keys=('out_of_range_display_mode','enable_out_of_range_run') if dist else ('climbable','collision')
    fields={f:r[f] for f in keys if f in r}
    if not fields:raise ValueError('请先指定要统一的设置')
    minimum=_positive(r.get('minimum',0.),'最小尺寸',True)
    maximum=_positive(r.get('maximum',1e9),'最大尺寸',True)
    if minimum>maximum:raise ValueError('尺寸下限大于上限')
    for p in targets(doc,obs,r,whole=r.get('all',False)):
        if r.get('visible_only',False) and (not p.model_visible or p.kind=='group'):continue
        if minimum<=max(p.size)<=maximum:
            ops.append(dict(cmd='edit',id=p.uid,**fields))
    return _batch(ops,r,actor,'成批设置远处显示' if dist else '成批设置碰撞和攀爬')


def _mesh(p,o,graph,*,camera=None,walk=None):
    if o.type not in MESHES:return None
    if walk is None:
        walk=p.params.get('walk',p.semantic_role not in ('wall','rail','barrier','guard'))
    if camera is None:
        camera=p.model_visible or p.collision
    return clearance.blender_mesh(o,graph,id=p.uid,walk=bool(p.collision and walk),
                                  solid=bool(p.collision),camera=bool(camera))


def _route(doc,obs,r):
    from . import overlay
    graph=bpy.context.evaluated_depsgraph_get()
    walk=r.get('walkable')
    if walk is not None and (not isinstance(walk,list) or any(k not in obs for k in walk)):
        raise ValueError('指定的可走件已失效')
    vision=r['cmd']=='sightline'
    points=r.get('points')
    if not isinstance(points,list) or len(points)<2:raise ValueError('请先标记路线的起点和终点')
    points=[vec3(p,'路点') for p in points]
    items=[];unknown=[]
    for p in doc.exportable_parts():
        o=obs.get(p.uid)
        if not o:continue
        if p.kind=='proxy' and (p.model_visible or p.collision):
            unknown.append(p.uid)
            continue
        if not (p.collision or (p.model_visible and (vision or r.get('camera_visual',True)))):continue
        m=_mesh(p,o,graph,camera=p.model_visible if vision else None,
                walk=p.uid in walk if walk is not None else None)
        if m is not None:items.append(m)
    if not items:raise ValueError('没有可测的网格，请先建立碰撞')
    if vision:
        result=clearance.sightline(items,*points[:2],margin=r.get('margin',.001),all_hits=r.get('all_hits',True))
        result['message']='视线通畅' if result['ok'] else '被 '+doc.parts[result['first']['id']].name+' 遮挡'
    else:
        kwargs={k:r[k] for k in ('radius','height','max_step','spacing','eye','camera_radius','max_slope',
                                    'probe','lateral_limit','overhead_limit') if k in r}
        if not any(x['walk'] for x in items):raise ValueError('没有可落脚的碰撞面，请先给地板加承托')
        result=clearance.audit_route(items,points,**kwargs)
        for issue in result['issues']:
            issue['message']=ISSUES.get(issue['code'],issue['code'])
            issue['names']=[doc.parts[k].name for k in issue['ids']]
        result['message']=f"{result['coverage']['stations']} 个断面 · "+(
            '通过本地量尺' if result['ok'] else '、'.join(dict.fromkeys(i['message'] for i in result['issues'])))
        if unknown:result['ok']=False
        if r.get('display',True):
            overlay.route(doc,result)
        if not r.get('samples',True):result.pop('samples')
    if unknown:
        result['ok']=False
        result['message']=f"有 {len(unknown)} 个未知模型，没查全"
    result.update(unknown=unknown,game='没在游戏里看过')
    return result


def _bearings(doc,obs,r):
    graph=bpy.context.evaluated_depsgraph_get()
    targets_=targets(doc,obs,r)
    ids={p.uid for p in targets_}
    deck=[]
    for p in doc.exportable_parts():
        if p.uid in ids:continue
        if (p.uid not in r['deck'] if 'deck' in r else not p.collision):continue
        o=obs.get(p.uid)
        if not o or o.type not in MESHES:continue
        deck.append(_mesh(p,o,graph,camera=True))
    index=clearance.MeshIndex(deck)
    rows={}
    for p in targets_:
        mesh=_mesh(p,obs[p.uid],graph)
        if mesh is None:raise ValueError(p.name+' 没有接触面')
        rows[p.uid]=bearing.bearing_points(mesh['triangles'],index)
    misses=sum(not q['ok'] for row in rows.values() for q in row)
    return dict(items=rows,ok=not misses,misses=misses,message=f"检查 {len(rows)} 件 · {misses} 处悬空或陷入")


def overlaps(items):
    """items 为实际导出件。OBB 只对未改造的实心白盒下定论，其他形状给出候选。"""
    entries=[]
    for x in items:
        if not x['row']['collision'] or x.get('proxy'):continue
        world=np.asarray(x['world'])
        axis=np.array(x['matrix'],float)[:3,:3]
        axis/=np.linalg.norm(axis,axis=0)
        local=world@axis
        lo,hi=local.min(axis=0),local.max(axis=0)
        entries.append(dict(uid=x['uid'],name=x['row']['name'],box=x['row']['template_id']==10009001,
                            axes=axis,center=axis@((hi+lo)/2),size=hi-lo,lo=world.min(axis=0),hi=world.max(axis=0)))
    pairs=[]
    if len(entries)<2:return pairs
    # 先在整批包围盒上取交，保持原 X 排序和窄相位判据不变。
    entries.sort(key=lambda e:e['lo'][0])
    low=np.asarray([e['lo'] for e in entries])
    high=np.asarray([e['hi'] for e in entries])
    active=np.empty(0,dtype=np.intp)
    for i,b in enumerate(entries):
        active=active[high[active,0]>low[i,0]+bearing.EPS]
        ok=(np.minimum(high[active],high[i])-np.maximum(low[active],low[i])>bearing.EPS).all(axis=1)
        for j in active[ok]:
            a=entries[j]
            depth=bearing.obb_overlap(a,b)
            if depth:
                pairs.append(dict(ids=[a['uid'],b['uid']],names=[a['name'],b['name']],depth_mm=depth*1000.,
                                  confirmed=a['box'] and b['box']))
        active=np.append(active,i)
    return pairs


def report(doc,obs):
    graph=bpy.context.evaluated_depsgraph_get()
    items=[];uncovered=[];bad=[];unknown=[]
    count=0
    protected={p.params.get('support_for') for p in doc.exportable_parts() if p.collision}
    for p in doc.exportable_parts():
        if not p.collision:
            name=p.name
            hay=(name+' '+p.semantic_role).lower()
            if p.uid not in protected and not NON_WALKABLE_PART.search(name) and any(k in hay for k in WALKABLE_COLLISION_KW):
                uncovered.append(p.uid)
            continue
        if p.kind=='proxy':
            unknown.append(p.uid)
            continue
        ob=obs.get(p.uid)
        if not ob or ob.type not in MESHES:continue
        ev=ob.evaluated_get(graph)
        if not p.model_visible:
            count+=1
            if p.params.get('support_mode') in ('wall','rail') and (p.size[2]+1e-5<bearing.MIN_WALL or p.climbable):
                bad.append(p.uid)
        mesh=_mesh(p,ob,graph)
        items.append(dict(uid=p.uid,world=mesh['triangles'].reshape(-1,3),matrix=np.asarray(ev.matrix_world),
                          row=dict(collision=True,name=p.name,template_id=p.prefab_id if not ob.modifiers else None)))
    pairs=overlaps(items)
    return dict(collision_count=len(items),support_count=count,visible_count=len(items)-count,overlaps=pairs,
                wall_warnings=bad,missing_support=uncovered,unknown=unknown,
                message=f"{len(items)} 件碰撞 · {count} 件隐形 · {len(pairs)} 对重叠待查 · {len(uncovered)} 处疑似漏铺",
                game='按显示网格检查，没在游戏里看过')


def dispatch(doc,obs,r,actor):
    cmd=r['cmd']
    if cmd=='support':return support(doc,obs,r,actor)
    if cmd in ('collision_policy','distance_policy'):return _policy(doc,obs,r,actor)
    if cmd in ('sightline','route'):return _route(doc,obs,r)
    if cmd=='bearings':return _bearings(doc,obs,r)
    if cmd=='collision_report':return report(doc,obs)
    if cmd=='collision_view':
        from . import overlay
        return overlay.set_view(r.get('scope','ALL'),doc,obs)
    raise ValueError('未识别的检查命令')
