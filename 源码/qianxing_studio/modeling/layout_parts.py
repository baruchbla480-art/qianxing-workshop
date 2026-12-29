"""离线参数构件。房间以通路为硬约束，车身各段共享接缝截面。"""
import numpy as np
from .structure import number,integer


def rooms(width=12,depth=9,height=3,thickness=.15,corridor=1.6,door_width=1,door_height=2.2,
          weights=None,min_room=2,agent_radius=.32,agent_height=1.85):
    weights=[1,1,1.5,1] if weights is None else weights
    if not isinstance(weights,list) or not 2<=len(weights)<=48:raise ValueError('请给出 2 到 48 个房间的面积权重')
    for n in [*weights,width,depth,height,thickness,corridor,door_width,door_height,min_room,agent_radius,agent_height]:number(n)
    if min(corridor,door_width)<=agent_radius*2 or door_height<=agent_height or door_height>=height or corridor<door_width:
        raise ValueError('门洞、走廊净宽或净高不足')
    t=thickness
    free=depth-corridor-4*t
    least=max(min_room,door_width+2*t)
    # 在保持房间顺序的前提下，选择分界。水平均摊净面积，扣除分墙占位。
    best=None
    for split in range(1,len(weights)):
        if free<2*min_room:continue
        banks=weights[:split],weights[split:]
        lengths=[width-(len(bank)+1)*t for bank in banks]
        if any(n<least*len(bank) for n,bank in zip(lengths,banks)):continue
        z=[sum(bank)/n for bank,n in zip(banks,lengths)]
        bottom=min(free-min_room,max(min_room,free*z[0]/sum(z)))
        plan=[]
        for bank,n,span in zip(banks,lengths,(bottom,free-bottom)):
            sizes=np.array(bank,float)
            fixed=np.zeros(len(bank),bool)
            while not fixed.all():
                sizes[~fixed]*=(n-fixed.sum()*least)/sizes[~fixed].sum()
                small=(sizes<least-1e-9)&~fixed
                if not small.any():break
                sizes[small]=least
                fixed|=small
            plan.append((span,sizes.tolist()))
        areas=[s*x for s,xs in plan for x in xs]
        error=sum((a/sum(areas)-wt/sum(weights))**2 for a,wt in zip(areas,weights))
        if best is None or error<best[0]:best=error,plan
    if best is None:raise ValueError('扣掉墙、通道和最小净宽后放不下所有房间')
    plan=best[1]
    cy=plan[0][0]+2*t+corridor/2
    rows=[];layout=[]
    def block(name,x,y,w,d,z=0,top=height):
        rows.append(dict(name=name,role='floor' if top==0 else 'wall',location=[x,y,(z+top)/2],size=[w,d,top-z]))
    block('地坪',width/2,depth/2,width,depth,-t,0)
    for k,y in enumerate([t/2,depth-t/2]):block('外墙'+str(k),width/2,y,width,t)
    block('端墙',width-t/2,depth/2,t,depth-2*t)
    lo,hi=cy-door_width/2,cy+door_width/2
    block('入口左',t/2,(lo+t)/2,t,lo-t)
    block('入口右',t/2,(hi+depth-t)/2,t,depth-t-hi)
    block('入口过梁',t/2,cy,t,door_width,door_height)
    for side,(span,sizes) in zip((-1,1),plan):
        y=cy+side*(corridor+t)/2
        mid=y+side*(span+t)/2
        x=t
        for j,size in enumerate(sizes):
            name='房'+str(len(layout)+1)
            center=x+size/2
            wing=(size-door_width)/2
            block(name+'左',x+wing/2,y,wing,t)
            block(name+'右',x+size-wing/2,y,wing,t)
            block(name+'过梁',center,y,door_width,t,door_height)
            layout.append(dict(name=name,center=[center,mid],size=[size,span],door=[center,y],
                path=[[0,cy],[center,cy],[center,mid]]))
            x+=size
            if j<len(sizes)-1:
                block(name+'隔墙',x+t/2,y+side*(span/2),t,span+t)
                x+=t
    return rows,dict(summary=f'{len(layout)} 间房 · 走廊净宽 {corridor:g} 米',rooms=layout,corridor_y=cy)


def vehicle(width=1.8,depth=4.5,height=1.5,thickness=.035,model='basic',piece='roof',segments=12,
            rim=.065,glass_depth=None,roof_height=None):
    """纵向为 +Y，底边和柱顶按车种定义，同一套尺寸可单独生成相邻零件。"""
    shapes={'basic':(.32,.46,.73,.88,.60,.82),'classic':(.39,.52,.68,.83,.56,.77),
            'van':(.15,.25,.88,.94,.54,.92)}
    if model not in shapes:raise ValueError('车型可用 basic、classic、van')
    integer(segments,4,64)
    for k in (width,depth,height,thickness,rim):number(k)
    a,b,c,d,belt,taper=shapes[model]
    if glass_depth is not None:b=a+number(glass_depth)/depth
    h=height if roof_height is None else height*belt+number(roof_height)
    if c-b<.04 or min(width*taper/2,h-height*belt,(b-a)*depth)<2*max(thickness,rim):
        raise ValueError('前挡、车顶或框宽与车身比例不符')
    # 曲面取相同的弦向参数，保留拱度。逐小格三角化，避免非平面四边形翻转。
    def edge(y,z,scale,bow):
        x=np.linspace(-1,1,segments+1)
        return np.stack([width*scale*x/2,(y-.5)*depth+0*x,z+bow*(1-x*x)],axis=1)
    first=edge(a,belt*height,1,0)
    last=edge(d,belt*height,1,0)
    front=edge(b,h,taper,.04*height)
    rear=edge(c,h,taper,.04*height)
    rows=[]
    def sheet(name,role,top):
        n,m,_=top.shape
        normal=np.cross(top[0,-1]-top[0,0],top[-1,0]-top[0,0])
        normal/=np.linalg.norm(normal)
        v=np.vstack((top.reshape(-1,3),top.reshape(-1,3)-thickness*normal))
        faces=[];off=n*m
        for row in range(n-1):
            for j in range(m-1):
                i=row*m+j
                for tri in ([i,i+1,i+m+1],[i,i+m+1,i+m]):faces.extend([tri,[a+off for a in reversed(tri)]])
        rim_ids=[*range(m),*range(2*m-1,off,m),*range(off-2,off-m-1,-1),*range(off-2*m,0,-m)]
        for i,j in zip(rim_ids,rim_ids[1:]+rim_ids[:1]):faces.append([i,i+off,j+off,j])
        rows.append(dict(name=name,role=role,geometry=(v,faces),location=[0,0,0]))
    if piece in ('roof','cabin'):
        sheet('顶盖','roof',np.array([(1-t)*front+t*rear+[0,0,.1*height*t*(1-t)] for t in np.linspace(0,1,7)]))
    for kind,name,low,high in [('windscreen','前挡',first,front),('rear','后挡',rear,last)]:
        if piece not in (kind,'cabin'):continue
        cut=rim/np.linalg.norm(high[0]-low[0])
        bands=np.array([low,(1-cut)*low+cut*high,cut*low+(1-cut)*high,high])
        for j,line in enumerate(bands):
            u=rim/(line[-1,0]-line[0,0])
            x=np.linspace(-1,1,segments+1)
            us=np.r_[-1,np.linspace(-1+2*u,1-2*u,segments-1),1]
            if j in (1,2):bands[j]=np.stack([np.interp(us,x,line[:,a]) for a in range(3)],axis=1)
        sheet(name+'下框','rim',bands[:2])
        sheet(name+'上框','rim',bands[-2:])
        sheet(name+'左柱','rim',bands[1:3,:2])
        sheet(name+'右柱','rim',bands[1:3,-2:])
        sheet(name+'玻璃','glass',bands[1:3,1:-1])
    if piece=='body':
        lines=[edge(0,.43*height,.86,0),edge(.06,.55*height,.96,0),first,last,edge(1,.5*height,.93,0)]
        sheet('发动机盖','bonnet',np.array(lines[:3]))
        sheet('后盖','trunk',np.array(lines[3:]))
        for sign in (-1,1):
            side=np.array([[v[0 if sign==-1 else -1] for v in lines]])
            base=side.copy();base[:,:,2]=height*.12
            sheet('侧围'+str(sign),'side',np.vstack((base,side))[:,::sign])
    if not rows:raise ValueError('未知车身构件')
    return rows,dict(summary=f'{model} · {piece} · {len(rows)} 个分件')
