from .model import *
from stage4_layout.clearance import MeshIndex,sightline,audit_route
from collections import Counter

def faces(r):
    v,f=geometry(r,{str(r['a']):asset(r['a'])} if r.get('a') else None)
    return tx(v,world(r))[np.array(f)]
def meshes(rows):
    for i,r in rows.items():
        yield dict(id=i,triangles=faces(r),walk=i.startswith(('plank.','bend.','step.','rim.','lip.','base.','bank.')) or i=='landing')
def _clock_hits(idx,c,eye):
    hits=Counter()
    for a in np.linspace(-.46,.46,19):
        for b in np.linspace(-.46,.46,19):
            if a*a+b*b>.47**2:continue
            r=sightline(idx,eye,c+[a,-.065,b])
            hits['visible' if r['ok'] else r['first']['id']]+=1
    return dict(eye=eye,samples=sum(hits.values()),hits=dict(hits))
def clock_survey(st):
    """相同钟面采样，从桥头和弯桥再各看一次。只提议还原试验中移过的牌组。"""
    rows=build(st)
    idx=MeshIndex([m for m in meshes(rows) if rows[m['id']]['o']!='dial'])
    c=world(rows['dial.2'])[:3,3]
    views=[_clock_hits(idx,c,p) for p in ([-1.25,-7.1,1.6],[2.38,-5.64,1.6])]
    lost=Counter()
    for v in views:
        lost.update({k:n for k,n in v['hits'].items() if k!='visible'})
    return dict(views=views,blockers=[k for k,_ in lost.most_common()],
                visible=[v['hits'].get('visible',0) for v in views])

def clock_view(st):
    return clock_survey(st)['views'][0]

def clear_sign(st,before):
    if not st['block']:return
    old=build(st)
    if not any(old[k]['o']=='flag' for k in before['blockers']):return
    candidate=dict(st,block=False)
    rows=build(candidate)
    if any(r.get('manual') or r.get('lock') for r in old.values() if r['o']=='flag'):return
    if any(r.get('host') and old[r['host']]['o']=='flag' for r in old.values()):return
    if any(r!=rows[i] for i,r in old.items() if r['o']!='flag'):return
    guard(old,rows)
    after=clock_survey(candidate)
    if after['visible']==before['visible'] or any(a<b for a,b in zip(after['visible'],before['visible'])):return
    if not route_test(candidate)['ok'] or any(v.get('misses') for v in contacts(candidate).values()):return
    return dict(proposal=candidate,visible=after['visible'])
def route_test(st):
    rows=build(st)
    idx=MeshIndex(list(meshes(rows)))
    points=[(6.76,-5.89,0)]+[(1.28+3.35*(1-cos(t)),-2.49-3.35*sin(t),0) for t in np.linspace(pi/2,0,15)]+[(1.28,-.41,0),(0,-.12,0),(-3.7,0,0),(-5.82,0,-.08)]
    r=audit_route(idx,points,spacing=.16)
    r['stations']=len(r.pop('samples'))
    return r
@lru_cache(None)
def support_patches(code):
    """按底带实测顶点分组。连续底座的离散采样不能推断为脚数。"""
    verts=np.array(asset(code)['v']).reshape(-1,3)
    points=np.unique(verts[verts[:,2]<=verts[:,2].min()+.025].round(6),axis=0)
    pending=set(range(len(points)));out=[]
    while pending:
        group={min(pending)};pending-=group
        stack=list(group)
        while stack:
            center=points[stack.pop(),:2]
            near={j for j in pending if np.linalg.norm(points[j,:2]-center)<=.14}
            pending-=near;group.update(near);stack.extend(near)
        band=points[sorted(group)]
        low=band[band[:,2]<=band[:,2].min()+.002]
        out.append([*low[:,:2].mean(0),low[:,2].min()])
    return out

def bearing_points(r,deck):
    rows=[]
    for point in tx(support_patches(r['a']),world(r)):
        hit=sightline(deck,point+[0,0,.055],point-[0,0,.6])['first']
        gap=None if hit is None else round(float(point[2]-hit['point'][2])*1000,3)
        rows.append(dict(point=clean(point),support=hit['id'] if hit else None,gap_mm=gap,
                         ok=gap is not None and abs(gap)<=8))
    return rows

def contacts(st):
    rows=build(st)
    deck=MeshIndex([m for m in meshes(rows) if m['walk']])
    result={}
    for i,r in rows.items():
        if r.get('a') in LAMPS:
            p=tx([measure(r['a'])['anchor']],world(r))[0]
            q=tx([r['local']],world(rows[r['host']]))[0]
            q[2]+=r.get('fit',{}).get('embed_m',0.)
            result[i]=dict(error_m=float(np.linalg.norm(p-q)),support=r['host'])
            if 'fit' in r:result[i]['fit']=r['fit']
        elif r.get('a') in IDS:
            support=deck
            if r.get('host') and not r['host'].startswith('plank.'):
                host=rows[r['host']]
                support=MeshIndex([dict(id=r['host'],triangles=faces(host))])
            m=measure(r['a'])
            low=np.array([[u,v,m['lo'][2]] for u,v in m['support']])
            pts=tx(low,world(r))
            misses=[]
            for p in pts:
                q=sightline(support,p+[0,0,.042],p-[0,0,.042])
                if q['ok']:misses.append(clean(p))
            patches=bearing_points(r,support)
            misses.extend(p['point'] for p in patches if not p['ok'])
            result[i]=dict(checked=len(pts),misses=misses,patches=patches)
    return result
def intersect(rows,lo,hi):
    return [i for i,r in rows.items() if (faces(r).max((0,1))>=lo).all() and (faces(r).min((0,1))<=hi).all()]


def arrange(st):
    """只整理窗前行李区。保留跨界件、手摆椅、使用带、区外岸灯及人工新增。"""
    from stage4_layout.placement import plan_region
    rows=build(st);items=[]
    for i,r in rows.items():
        if r.get('a') not in IDS or r['a'] in LAMPS:continue
        m=measure(r['a'])
        items.append(dict(id=i,center=r['at'],size=[s*r['scale'] for s in m['size'][:2]],yaw=r['angle'],
                          locked=bool(r.get('lock') or i not in ('cargo','case') or r.get('manual'))))
    plan=plan_region([[-3.1,.45],[3.1,.45],[3.1,1.61],[-3.1,1.61]],items,
                     exclusions=[[(-2.3,.22),(.33,.22),(.33,.76),(-2.3,.76)]],seed=12,gap=.12)
    if not plan['ok'] or not plan['moved']:raise ValueError('没有可安全调整的行李，保留原摆法')
    result=copy.deepcopy(st)
    for item in plan['items']:
        i=item['id']
        if i not in plan['moved']:continue
        r=rows[i];p=item['center']
        for host in rows.values():
            if not host['i'].startswith('plank.'):continue
            loc=tx([p],np.linalg.inv(world(host)))[0]
            if max(abs(loc))<=.500001:
                result['placed'][i]=dict(host=host['i'],code=r['a'],local=clean(loc),angle=item['yaw'],scale=r['scale'])
                break
        else:raise ValueError('行李没有落点')
    check=contacts(result)
    if any(check[i]['misses'] for i in plan['moved']) or not route_test(result)['ok']:raise ValueError('不能同时满足承托和通路')
    guard(rows,build(result))
    return result,plan

def swept(rows,positions,size,ignore=()):
    """沿折线连续扫过一个轴对齐使用区。以三角网格整体外框保守筛查。"""
    half=np.array(size)*.5;out={}
    for i,r in rows.items():
        if i in ignore:continue
        v=faces(r).reshape(-1,3)
        lo,hi=v.min(0)-half,v.max(0)+half
        for a,b in zip(positions,positions[1:]):
            delta=np.subtract(b,a);moving=abs(delta)>1.e-9
            if np.any((~moving)&((a<lo)|(a>hi))):continue
            u,v=(lo[moving]-np.array(a)[moving])/delta[moving],(hi[moving]-np.array(a)[moving])/delta[moving]
            start=max([0,*np.minimum(u,v)]);end=min([1,*np.maximum(u,v)])
            if start<=end:out[i]=clean(a+start*delta);break
    return out

