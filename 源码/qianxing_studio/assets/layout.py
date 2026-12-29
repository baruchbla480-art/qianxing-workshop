"""接入原工坊的沿线与区域计算。用受修改器影响的实际包围框，保留模型支点偏差和高度。"""
import math
import bpy
import numpy as np
from ..spatial import placement as geo
from ..spatial.clearance import blender_mesh
from ..project import live,transaction as tx


def _rotation(yaw):
    return np.array([[math.cos(yaw),-math.sin(yaw)],[math.sin(yaw),math.cos(yaw)]])


def _item(part,ob,graph):
    v=blender_mesh(ob,graph)['triangles'].reshape(-1,3)
    if not len(v):raise ValueError(part.name+' 缺少可用表面')
    yaw=part.rotation_euler[2]
    rot=_rotation(yaw)
    local=(v[:,:2]-part.location[:2])@rot
    lo,hi=local.min(0),local.max(0)
    offset=(hi+lo)/2
    center=(offset@rot.T+part.location[:2]).tolist()
    locks=[k for k in ('position','rotation','transform') if part.is_locked(k)]
    return dict(id=part.uid,center=center+[float(v[:,2].min())],yaw=yaw,
                size=np.maximum(hi-lo,.0001).tolist(),offset=offset.tolist(),
                foot=float(part.location[2]-v[:,2].min()),height=float(np.ptp(v[:,2])),locks=locks)


def _foot(item):
    return geo.footprint(item['center'],item['size'],item['yaw'])


def _overlap_z(a,b):
    z1,z2=a['center'][2],b['center'][2]
    return z1+a['height']>z2+1e-5 and z2+b['height']>z1+1e-5


def _line(items,fixed,opts):
    allowed={'points','spacing','openings','offset','initial','yaw','gap','exclusions','curve'}
    if set(opts)-allowed:raise ValueError('未识别的沿路选项 '+str(set(opts)-allowed))
    if 'points' not in opts or 'spacing' not in opts:raise ValueError('沿路线请指定路径点 points 和间距 spacing')
    points=opts['points']
    spacing=float(opts['spacing'])
    openings=opts.get('openings',[])
    path=geo._path(points)
    length=geo._lengths(path)[-1]
    if not 0<spacing or not math.isfinite(spacing) or length/spacing>50000:
        raise ValueError('沿路间距过小或线路过长')
    if opts.get('curve','line')!='line':
        if length>5000:raise ValueError('曲线试排过长，请分段')
        if opts['curve']=='arc' and len(path)==3:
            u,v=np.diff(np.array(path)[:,:2],axis=0)
            # 近乎折返的三点圆弧可能绕远数万米，先算半径和圆心角再采样。
            theta=abs(math.atan2(u[0]*v[1]-u[1]*v[0],u@v))
            if theta>math.pi/2:
                arc=theta*np.linalg.norm(u+v)/max(1e-14,math.sin(theta))
                if arc>5000 or arc/spacing>50000:raise ValueError('过控制点的大圆弧过长，请核对先后顺序')
        path=geo.sample_line(points,kind=opts['curve'],spacing=max(.1,spacing*.2))
        if geo._lengths(path)[-1]/spacing>50000:raise ValueError('曲线试排间距过小')
    args={k:opts[k] for k in ('offset','initial','yaw') if k in opts}
    candidates=geo.line_fittings(path,spacing,openings,**args)
    gap=opts['gap']
    keep=[geo._poly(p) for p in opts.get('exclusions',[])]
    placed=[]
    skipped=[]
    for slot in candidates:
        item=dict(items[len(placed)],**slot)
        footprint=_foot(item)
        angle=item['yaw']-opts.get('yaw',0.)
        tangent=np.array([math.cos(angle),math.sin(angle)])
        arc=slot['s']+(np.array(footprint)-slot['center'][:2])@tangent
        reason=''
        if any(arc.min()<end+gap and arc.max()>start-gap for start,end in openings):
            reason='占到开口'
        elif any(not geo._separate(footprint,q,gap) for q in keep):reason='占到禁区'
        else:
            for x in (*placed,*fixed):
                if _overlap_z(x,item) and not geo._separate(footprint,_foot(x),gap):
                    reason='靠近 '+x['id']
                    break
        if reason:
            skipped.append(dict(s=slot['s'],reason=reason))
            continue
        placed.append(item)
        if len(placed)==len(items):return placed,skipped
    raise ValueError(f'沿路只容 {len(placed)} 件，需 {len(items)} 件。保留原稿。'+str(skipped[:3]))


def plan(work,obs,r):
    ids=r.get('ids')
    if not isinstance(ids,list) or not ids or not all(isinstance(x,str) and x in obs for x in ids) or len(set(ids))!=len(ids):
        raise ValueError('请选择稿内可移动的零件，每件只列一次')
    kind=r.get('kind')
    if kind!='region' and len(ids)>400:raise ValueError('沿路或下落每次最多排 400 件，请分区试排')
    opts=dict(r.get('options',{}))
    if kind=='physics':
        from . import physics
        if isinstance(r,physics.Computed):return r.apply(work)
        if opts.get('bake'):raise ValueError('另存下落动画请使用可取消的后台试排，先预演再采用')
        return physics.plan(work,obs,ids,opts)
    if kind=='drop':
        from . import settle
        return settle.plan(work,obs,ids,opts)
    opts['yaw']=math.radians(float(opts.get('yaw',0)))
    opts['gap']=float(opts.get('gap',.08))
    if not math.isfinite(opts['gap']) or opts['gap']<0:raise ValueError('间距需为非负数')
    graph=bpy.context.evaluated_depsgraph_get()
    items=[]
    fixed=[]
    moving=set(ids)
    for p in work.active_parts():
        if p.parent_uid in moving:raise ValueError('包含子件的组合请先核对挂接，不能只按父件占地排布')
        ob=obs.get(p.uid)
        if ob is None or ob.type not in ('MESH','FONT','CURVE','SURFACE','META') or not ob.visible_get():
            if p.uid in moving:raise ValueError(p.name+' 不是可见实体')
            continue
        if p.uid in moving:
            item=_item(p,ob,graph)
            if item['locks']:raise ValueError(p.name+' 已锁定位置或朝向')
            items.append(item)
        elif p.model_visible and p.export_enabled:fixed.append(_item(p,ob,graph))
    if len(items)!=len(ids):raise ValueError('所选零件已变化')
    order={key:i for i,key in enumerate(ids)}
    items.sort(key=lambda x:order[x['id']])
    metrics={}
    if kind=='path':
        placed,skipped=_line(items,fixed,opts)
    elif kind=='region':
        allowed={'distribution','polygon','center','radius','exclusions','gap','seed','density','yaw','trial_batches'}
        if set(opts)-allowed:raise ValueError('未识别的区域参数 '+str(set(opts)-allowed))
        if opts.get('distribution','grid')!='circle' and not opts.get('polygon'):
            raise ValueError('区域排布请给出 XY 边界 polygon')
        obstacles=[x for x in fixed if any(_overlap_z(i,x) for i in items)]
        opts.setdefault('trial_batches',min(16,math.ceil(len(items)/400)))
        report=geo.plan_region(items=items+obstacles,allow_ids=ids,**opts)
        metrics={k:report[k] for k in ('trials','trial_budget','batches')}
        if not report['ok']:
            conflict=report['conflicts'][0]
            if conflict['code']=='SEARCH_LIMIT':
                raise ValueError(f"已试排 {report['trials']} 次，最多排入 {conflict['maximum_assigned']}/{len(ids)} 件。"
                                 "请分区、减少选中件或调整禁区和间距，原稿已保留")
            raise ValueError('区域容不下选中件，请检查边界、禁区和间距，保留原稿 '+str(report['conflicts']))
        placed=[i for i in report['items'] if i['id'] in moving]
        skipped=[dict(id=k,reason=v) for k,v in report['reasons'].items() if k in moving]
    else:raise ValueError('请选择沿路或区域排布')
    moved=[]
    blocked={entry.get('id') for entry in skipped}
    for item in placed:
        p=tx.by_id(work,item['id'])
        if item['id'] in blocked:continue
        xy=item['center'][:2]-_rotation(item['yaw'])@item['offset']
        loc=[*xy.tolist(),item['center'][2]+item['foot']]
        rot=np.degrees([*p.rotation_euler[:2],item['yaw']]).tolist()
        tx.edit(p,dict(position=loc,rotation=rot))
        moved.append(dict(id=p.uid,position=loc,rotation=rot,footprint=_foot(item)))
    if not moved:raise ValueError('所选件均不在本次可排范围内')
    return dict(layout=moved,skipped=skipped,placement=dict(**metrics,warnings=[
        f'保留 {len(skipped)} 个占地不足或跨界的位置'] if skipped else []))
