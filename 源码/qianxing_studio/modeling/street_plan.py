"""先画通行线、街角和院心，再根据临街面分房基地。所有长度为米，坐标以场地中心为原点。"""
import math
import random
import re
from collections import Counter


def stream(seed, role):
    # 抽取一棵树不应让同个地块的店铺改位置。
    return random.Random(f'{seed}/{role}')


def crosses(rect, others, margin=.1):
    x,y,rx,ry=rect
    return any(abs(x-u)<rx+a+margin and abs(y-v)<ry+b+margin for u,v,a,b in others)


def bands(points, half):
    return [((a+x)/2,(b+y)/2,abs(x-a)/2+half,abs(y-b)/2+half)
            for (a,b),(x,y) in zip(points,points[1:])]


def paving(rectangles):
    """将路、拐角与宽坪的并集水平切开。相邻支路共用一块转角，不放共面重叠地板。"""
    edges=[(x-r,x+r,y-s,y+s) for x,y,r,s in rectangles]
    rows=sorted({v for _,_,a,b in edges for v in (a,b)})
    spans=[]
    for bottom,top in zip(rows,rows[1:]):
        if top-bottom<1.e-5:
            continue
        ranges=[]
        for a,b in sorted((a,b) for a,b,l,h in edges if l<=bottom and h>=top):
            if ranges and a<=ranges[-1][1]+1.e-5:
                ranges[-1]=(ranges[-1][0],max(ranges[-1][1],b))
            else:
                ranges.append((a,b))
        for a,b in ranges:
            # 合并连续的等宽路，避免把街口边缘切成许多窄条。
            prev=next((item for item in reversed(spans) if item[0:3]==[a,b,bottom]),None)
            if prev is None:
                spans.append([a,b,top,bottom])
            else:
                prev[2]=top
    for left,right,top,bottom in spans:
        nx,ny=math.ceil((right-left)/10),math.ceil((top-bottom)/10)
        width,depth=(right-left)/nx,(top-bottom)/ny
        for j in range(ny):
            for i in range(nx):
                yield left+(i+.5)*width,bottom+(j+.5)*depth,width,depth


def plan(p):
    # 三种空间关系：沿人流看远山、沿正对的店面折走、入门后绕树回到原处。
    rng=stream(p['seed'],'road')
    kind=('围院','沿街','折街')[p['seed']%3]
    w,d=p['width'],p['depth']
    a,b=w/48.,d/54.
    unit=min(1.18,a,b)
    hand=rng.choice((-1,1))
    end=d/2+1
    half=max(1.7,unit*{'沿街':3.63,'折街':2.62,'围院':2.25}[kind]*rng.uniform(.96,1.04))
    plaza=[]
    if kind=='沿街':
        points=[(0.,end),(0.,-end)]
        pause=rng.uniform(-2.1,1.6)*b
        # 宽坪只在一边让开，避免整街无差别加宽。
        plaza=[(hand*(half+1.8*unit),pause,1.8*unit,3.1*unit)]
        road='20001073'
        use='街心向一侧让出小坪，远山对准主路，两侧房檐引向山口'
    elif kind=='折街':
        pause=rng.uniform(3.7,5.2)*b
        lane=hand*rng.uniform(10.9,12.6)*a
        points=[(0.,end),(0.,pause),(lane,pause),(lane,-end)]
        plaza=[((lane-hand*half)*.5,pause,abs(lane)*.5+half*.5,half+1.1*unit)]
        road='20001052'
        use='正对门楼的铺子收住第一段街，沿楼前小场折入侧巷'
    else:
        pause=rng.uniform(8.25,9.45)*b
        far=-rng.uniform(7.65,9.3)*b
        x=hand*rng.uniform(7.65,8.55)*a
        other=-hand*rng.uniform(7.4,8.9)*a
        points=[(0.,end),(0.,pause),(x,pause),(x,far),(other,far),(other,pause),(0.,pause)]
        road='20001116'
        use='门内分路，绕种有主树的院心一周，正厅留出迎客面'
    strips=bands(points,half)
    # 门外、街尾仅多铺半米，其余角点保留足够的转身面。
    for i,(x,y,h,k) in enumerate(strips):
        lo,hi=max(-end-.5,y-k),min(end+.5,y+k)
        strips[i]=x,(lo+hi)*.5,h,(hi-lo)*.5
    return dict(kind=kind,seed=p['seed'],half=half,hand=hand,unit=unit,reach=end+.5,
                points=points,road=road,pause=pause,roadbed=strips+plaza,
                clear=bands(points,min(1.36,half*.58)),use=use)


def stepping_stones(design, row):
    """按实际段长整分步石。转折点留出平面供人换向。"""
    points=design['points']
    breadth,_,length=row['dimensions']
    span=min(4.32,design['half']*1.34)
    for i,((a,b),(x,y)) in enumerate(zip(points,points[1:])):
        size=math.hypot(x-a,y-b)
        # 院路在分流处闭合。入口只铺一次。
        inset0=span*.54 if i else .08
        inset1=span*.54 if i<len(points)-2 or design['kind']=='围院' else .08
        total=size-inset0-inset1
        if total<.75:
            continue
        n=max(1,round(total/(length*span/breadth)))
        for j in range(n):
            t=(inset0+total*(j+.5)/n)/size
            angle=90 if a!=x else 0
            yield a+(x-a)*t,b+(y-b)*t,span/breadth,(total/n-.045)/length,angle


def lots(design,p,count):
    """地块顺序按沿途揭示的角色分配。主房面对街道或院心，铺面留出不同进深。"""
    rng=stream(p['seed'],'plots')
    u=design['unit']
    a,b=p['width']/48.,p['depth']/54.
    hand=design['hand']
    points=design['points']
    y=design['pause']
    def lot(x0,y0,orientation,span,role):
        return (x0+rng.uniform(-.48,.48)*u, y0+rng.uniform(-.63,.63)*u, orientation,
                span*u*rng.uniform(.96,1.04),role)
    if design['kind']=='沿街':
        first=rng.uniform(8.5,10.4)*a
        last=rng.uniform(10.9,12.9)*a
        group=[lot(hand*first,y-9.35*b,hand*90,9.6,'楼'),
               lot(-hand*last,y-7.25*b,-hand*90,10.3,'楼'),
               lot(-hand*first,y+6.5*b,-hand*90,8.15,'铺'),
               lot(hand*(last+.8*u),y+10.15*b,hand*90,9.25,'居')]
    elif design['kind']=='折街':
        lane=points[2][0]
        group=[lot(.65*hand*a,y-10.55*b,0,12.75,'楼'),
               lot(-hand*rng.uniform(9.5,11.6)*a,y+2.05*b,-hand*90,9.35,'铺'),
               lot(lane+hand*7.1*a,y-11.1*b,hand*90,6.85,'居'),
               lot(hand*8.05*a,y+10.6*b,hand*90,7.2,'铺')]
    else:
        x=points[2][0]
        other,far=points[4]
        group=[lot(.34*hand*a,far-10.2*b,0,15.1,'厅'),
               lot(x+hand*8.18*a,-1.5*b,hand*90,9.2,'楼'),
               lot(other-hand*7.85*a,2.5*b,-hand*90,8.25,'居'),
               lot(x,y+8.7*b,180,7.75,'铺')]
    if count<=len(group):
        return group[:count]
    # 较多房屋按每一条临街边可用的长度加排，避开路口的工作交给占地筛选。
    if count>6:
        ratio=max(.58,min(1.,2.65/math.sqrt(count)))
        group=[(x,y,t,k*ratio,r) for x,y,t,k,r in group]
    for (x0,y0),(x1,y1) in zip(points,points[1:]):
        dist=math.hypot(x1-x0,y1-y0)
        lanes=max(1,int(dist/(u*6.5)))
        for j in range(lanes):
            t=(j+.5)/lanes
            x,y=x0+(x1-x0)*t,y0+(y1-y0)*t
            for side in (-1,1):
                gap=side*(design['half']+u*rng.uniform(4.25,5.25))
                group.append(lot(x+gap if x0==x1 else x,y+gap if y0==y1 else y,
                                 side*90 if x0==x1 else (180 if side>0 else 0),5.9,'居'))
    return group[:count]


def assign_houses(nodes,design,p,cat,notes,kept):
    """Filter whole houses before fitting. A scale or color change does not reset a prefab's use count."""
    rng=stream(p['seed'],'houses')
    houses=[n for n in nodes if n['layer']=='建筑']
    region=p.get('region','')
    pool=sorted((a for a in cat.assets if a['name']=='木质房屋' and
                 4<max(a['dimensions'][::2])<24),key=lambda a:a['id'])
    regional=[a for a in pool if region and region in (a.get('desc','')+' '.join(a.get('tags',[])))]
    pool=regional or [a for a in pool if max(a['dimensions'][::2])<16]
    if not pool:
        return
    preferred={'厅':['20002237','20002239','20002238'],'楼':['20002093','20002091','20002238'],
               '铺':['20002092','20002094'],'居':['20002403','20002402','20002239']}
    repeat=bool(re.search('整齐街区|整排同款|排屋|兵营|营房|重复同|相同房屋|同一栋|统一制式',p.get('prompt','')))
    use=Counter(str(tid) for tid,_,_ in kept.values())
    prior={str(tid):(x,y) for tid,x,y in kept.values()}
    positions=lots(design,p,len(houses))
    for idx,n in enumerate(houses):
        if n['slot'] in kept:
            continue
        if idx>=len(positions):
            nodes.remove(n)
            continue
        x,y,yaw,span,role=positions[idx]
        choices=[a for a in pool if repeat or use[str(a['templateId'])]<2]
        if not choices:
            notes.append('整楼原件已用满两次，保留空地：'+n['name'])
            nodes.remove(n)
            continue
        def rank(a):
            key=str(a['templateId'])
            dx,dz,dy=a['dimensions']
            # 长巷错开同款，能选未见过的型号时优先选它。
            apart=math.dist(prior.get(key,(x,y)),(x,y))
            matches=region=='璃月' and a['id'] in preferred[role]
            limit=24 if role=='厅' else 16
            return (use[key],max(dx,dy)>limit,not matches,-apart,
                    abs(span-max(dx,dy))*.065+rng.random())
        a=min(choices,key=rank)
        key=str(a['templateId'])
        use[key]+=1
        prior[key]=(x,y)
        k=span/max(a['dimensions'][::2])
        n.update(assetId=a['id'],position=[-x,0,y],rotation=[0,yaw,0],scale=[k]*3)
