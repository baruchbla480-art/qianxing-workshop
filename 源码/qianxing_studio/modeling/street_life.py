"""璃月沿街和折街。歇脚处依坪，货摊依铺，连墙收在屋角，灯光随实物入稿。"""
import math
import re
from copy import deepcopy

from ..project.schema import new_uid
from ..protocol import normalize_appearance
from . import street_plan
from . import streetscape as street


def options(plan, explicit):
    text = plan.get('prompt','')
    off = ' '.join(re.findall(r'(?:不需要|不要|不放|不建|不设|不种|没有|无|禁止)([^，。；,;但只要带有]+)',text))
    features = plan['nativeFeatures']
    # 需求里指定的井或摊位照常由星构放置，不在它旁边再造一套。
    return dict(well=not explicit and 'well' not in features and not re.search('井|取水',off),
                cart=not explicit and 'stall' not in features and not re.search('车|摊|商贩|集市',off),
                shelter=not re.search('亭|棚|休息|歇脚',off),
                goods=not re.search('货|摊|陈设|食物|菜|集市',off),
                walls=not re.search('围墙|院墙|墙体|围合|栏杆',off),
                signs=not re.search('牌|招幌|指引',off),
                stone=plan['rocks']>0 and not re.search('石景|景石|假山',off),
                extent=(plan['width']/2,plan['depth']/2))


def ridges(design, nodes, plan, cat):
    """主路尽头看山口。折街让出铺子屋脊，在侧巷方向叠前后两层山。"""
    rocks = [n for n in nodes if n['name'].startswith('岩石 ')][:2]
    if not rocks:
        return
    rng = street_plan.stream(plan['seed'],'street-ridges')
    side = design['hand']
    unit = min(1.56,plan['width']/48,plan['depth']/54)
    if design['kind']=='沿街':
        layers = [
            ('20003309', 16.9, 13,29,21,19.1, 6,'#789BAD',54),
            ('20003671',-16.1,135,20,19,19.4,11,'#83A2B6',59),
            ('20003309',-14.8,187,54,29,16.2,46,'#B5CEDD',82),
            ('20003312',-17.2,  9,27,18, 5.4, 2,'#769A91',47),
            ('20003312', 14.9,164,22,13, 5.1, 1,'#779D89',46)]
    else:
        layers = [
            ('20003309', 16.7,151,50,27,14.8, 4,'#7A9EAD',53),
            ('20003671',-33.1, 81,49,26,17.4,10,'#86A7BB',59),
            ('20003309',-55.1, 31,58,31,11.9,28,'#A4BDCB',73),
            ('20003312', 18.5, 13,34,22, 5.4, 2,'#769A91',48)]
    if len(rocks)==1:
        layers=layers[:1]
    for i,(key,u,yaw,w,d,h,offset,tint,power) in enumerate(layers):
        if key not in cat.by_id:
            continue
        if i<len(rocks):
            n=rocks[i]
        else:
            n=street._part(key,'远峰' if i==2 else '山口缓坡',street.VISTA,
                           0,0,0,1,1,1,slot=f'pass/ridge/{i}')
            nodes.append(n)
        dx,dz,dy = cat.by_id[key]['dimensions']
        x = side*(u+rng.uniform(-1.3,1.3))*unit
        sz=h*rng.uniform(.956,1.047)*unit/dz
        # 三角峰的底面向两端抬起，底缘在原点以上约 3.8 米。把两端也埋到地平面下。
        root=-3.82*sz if key=='20003309' else -.25*unit
        n.update(assetId=key,layer=street.VISTA,position=[-x,root,-design['reach']],
                 scale=[w*unit/dx,sz,d*unit/dy],
                 rotation=[0,side*(yaw+rng.uniform(-5.,5.)),0],setback=offset*unit,
                 appearance=dict(tint=tint,color_strength=power))


def _box(x,y,w,d,deg):
    angle=math.radians(deg)
    c,s=abs(math.cos(angle)),abs(math.sin(angle))
    return x,y,(c*w+s*d)*.5,(s*w+c*d)*.5


def _offset(x,y,yaw,dx,dy):
    a=math.radians(yaw)
    return x+dx*math.cos(a)-dy*math.sin(a),y+dx*math.sin(a)+dy*math.cos(a)


class _Street:
    """先拿到这次实际摆出的屋、灯、树和门前路。附属件不依赖镜头或另一个种子的落点。"""

    def __init__(self, design, cat, base, existing, held, fronts):
        self.design=design
        self.opts=design['frontage']
        self.cat=cat
        self.base=base
        self.u=design['unit']
        self.side=design['hand']
        self.h=design['half']
        self.y=design['pause']
        self.held=held
        self.old=list(existing)
        self.fixed=list(existing)
        self.entries=[f[1:] for f in fronts]
        self.rows=[]
        self.placed={}
        self.missing=set()
        self.budget=500-len(held)

    def remember(self, item):
        node,row,pos,scale,yaw=item
        slot=node['slot']
        x,y,z=(p-b for p,b in zip(pos,self.base))
        sx,sy,sz=scale
        self.placed[slot]=(node['assetId'],x,y,z,sx,sy,sz,yaw)
        self.budget-=1
        # 树冠可以挑出墙外，只避开树根。灯杆、房屋和设施预留实际占地。
        if slot.startswith(('树/','lamp/')):
            radius=self.u*(.45 if slot.startswith('树/') else .22)
            self.fixed.append((x,y,radius,radius))
        elif node['layer'] in ('建筑','原生设施'):
            dx,_,dy=row['dimensions']
            bx,_,by=row['boundsCenter']
            cx,cy=_offset(x,y,yaw,-bx*sx,by*sy)
            self.fixed.append(_box(cx,cy,dx*sx,dy*sy,yaw))

    def add(self,slot,ident,name,group,x,y,dims,yaw=0.,*,bottom=0.,tint=None,
            inside=False,opening=False,plant=False,solid=True):
        """尺寸按宽、深、高。校正模型支点偏移后落底，檐下附件仍避开旧件和通行带。"""
        slot='street/'+slot
        if slot in self.held or min(dims)<.005 or self.budget<=0:
            return
        key=str(20000000+ident)
        if key not in self.cat.by_id:
            self.missing.add(key)
            return
        w,d,height=dims
        box=_box(x,y,w,d,yaw)
        mx,my=self.opts['extent']
        if abs(x)+box[2]>mx or abs(y)+box[3]>my:
            return
        if (street_plan.crosses(box,self.old if inside else self.fixed,.036)
                or street_plan.crosses(box,self.design['clear'],.11)
                or not opening and street_plan.crosses(box,self.entries,.04)):
            return
        row=self.cat.by_id[key]
        dx,dz,dy=row['dimensions']
        sx,sy,sz=w/dx,d/dy,height/dz
        bx,bz,by=row['boundsCenter']
        px,py=_offset(x,y,yaw,bx*sx,-by*sy)
        pz=bottom if plant and bz<dz/2 else bottom+(dz*.5-bz)*sz
        node=dict(assetId=key,slot=slot,name=name,layer=group,collision=solid and not plant)
        if tint:
            node['appearance']=dict(tint=tint[0],color_strength=tint[1])
        pos=[p+b for p,b in zip((px,py,pz),self.base)]
        self.rows.append((node,row,pos,[sx,sy,sz],yaw))
        self.budget-=1
        return bottom+height

    def screen(self,slot,x1,y1,x2,y2,height=2.15,*,join=False):
        """从墙脚到屋角。折回来挡住背面空地，两侧入户路和主路保持敞开。"""
        if not self.opts['walls']:
            return
        u=self.u
        length=math.hypot(x2-x1,y2-y1)
        if length<1.2*u:
            return
        count=max(1,round(length/(4.81*u)))
        for i in range(count):
            t=(i+.5)/count
            self.add(f'{slot}/{i}',2068,'粉墙黛瓦','街坊围墙',
                     x1+t*(x2-x1),y1+t*(y2-y1),(length/count+.008,.60*u,height*u),
                     90 if x1==x2 else 0,bottom=-.022*u,inside=join and i==0)

    def garden(self,slot,x,y,side,scale=1.,autumn=False):
        """一簇花木只占一处石脚。后高前低，留给人走的路不补满。"""
        u=self.u*scale
        if self.opts['stone']:
            self.add(slot+'/rock',1045,'花境压脚石','街边花境',x+.38*side*u,y,
                     (1.32*u,.96*u,.87*u),side*29,bottom=-.18*u,tint=('#B5AB90',25))
        if not self.design['plants']:
            return
        for i,(model,dx,dy,w,d,h) in enumerate((
                (2351 if autumn else 2347,.39,-.48,1.83,1.60,1.31 if autumn else 1.93),
                (2380 if autumn else 2379,-.32,.23,1.23,.97,.86),
                (1860,.27,.55,1.13,.92,.56),
                (1184,-.63,.65,1.14,.98,.53))):
            self.add(f'{slot}/green/{i}',model,'街角花木','街边花境',x+side*dx*u,y+dy*u,
                     (w*u,d*u,h*u),i*87+side*22,plant=True)

    def parapet(self,x,start,end,sign):
        """山口边线每段三栏四柱，不横切路面。"""
        u=self.u
        if not self.opts['walls'] or end-start<2.5*u:
            return
        length=(end-start)/3
        for i in range(3):
            self.add(f'rail/{sign}/{i}',2202,'路边石栏','山口石栏',x,start+(i+.5)*length,
                     (length,.24*u,.91*u),90)
        for i in range(4):
            self.add(f'post/{sign}/{i}',2203,'石栏望柱','山口石栏',x,start+i*length,
                     (.38*u,.38*u,1.29*u),90)

    def street_end(self,axis):
        """以真实出路为轴，向远山收窄。较近一侧错开一节，保留树、门和登高处。"""
        u,h=self.u,self.h
        edge=self.opts['extent'][1]
        for sign in (-1,1):
            x=axis+sign*(h+.35*u)
            y=-edge+u*(4.25 if sign==self.side else 2.1)
            self.parapet(x,y,y+5.54*u,sign)
            bx=axis+sign*(h+1.59*u)
            self.screen(f'end/{sign}',bx,y-.95*u,bx+sign*6.15*u,y-.95*u,1.59)
            if self.design['plants']:
                self.add(f'end/green/{sign}',2376 if sign==self.side else 2347,
                         '山脚树丛','街尾花木',bx+sign*2.6*u,y-2.42*u,
                         (4.50*u,3.53*u,(3.66 if sign==self.side else 4.33)*u),sign*36,plant=True)
            self.garden(f'end/bed/{sign}',bx,y+.52*u,sign,.95,sign!=self.side)

    def straight(self):
        u,s,h,y=self.u,self.side,self.h,self.y
        # 侧坪已有铺装，亭柱坐在坪内，保留通往长街尽头的视线。
        px,py=s*(h+2.29*u),y-.26*u
        if self.opts['shelter']:
            roof=self.add('shelter',2185,'会面坪歇脚亭','歇脚亭',px,py,(4.91*u,4.38*u,4.23*u),
                          bottom=.018)
            if roof:
                self.add('bench',1699,'歇脚长椅','歇脚亭',px-s*.50*u,py-1.56*u,
                         (2.28*u,.63*u,1.01*u),s*9,bottom=.018)
                if self.design['lamps']:
                    self.add('red/shade',1173,'亭檐小红灯','歇脚亭',px+s*.41*u,py+1.65*u,
                             (.58*u,.58*u,.94*u),bottom=.018+1.68*u,solid=False)
                if self.opts['signs']:
                    self.add('map',1225,'山口路牌','歇脚亭',s*(h+1.03*u),y+1.51*u,
                             (1.17*u,.41*u,1.71*u),s*19,bottom=.018)
        self.garden('near/flowers',s*(h+1.24*u),y+4.05*u,s,1.08,True)
        # 井和木盆共用小石台。实际门前路、已有井和作者留的物件优先。
        if self.opts['well']:
            wx,wy=-s*(h+1.79*u),y+.07*u
            level=self.add('well/base',2449,'井边石台','井边取水',wx,wy,(3.55*u,3.46*u,.108*u))
            if level:
                well=self.add('well',2112,'街坊水井','井边取水',wx-s*.31*u,wy-.39*u,
                              (2.47*u,2.24*u,2.64*u),-s*15,bottom=level-.024*u)
                if well:
                    self.add('basin',1782,'洗水木盆','井边取水',wx+s*.45*u,wy+1.14*u,
                             (.84*u,.84*u,.41*u),s*17,bottom=level)
                    if self.design['plants']:
                        self.add('well/flower',2459,'井边盆花','井边取水',wx-s*1.24*u,wy+1.12*u,
                                 (.77*u,.65*u,.94*u),-8,bottom=level)
        self.garden('well/garden',-s*(h+1.7*u),y-2.67*u,-s,.91)
        # 墙只封住两家之间的背面。对街仍有草木露出，有房屋时以实物墙角收口。
        for sign in (-s,s):
            left,right=y-5.55*u,y+5.66*u
            for slot,(key,cx,cy,_,sx,sy,_,yaw) in self.placed.items():
                if not slot.startswith('建筑/') or cx*sign<=0 or abs(yaw)!=90:
                    continue
                span=self.cat.by_id[key]['dimensions'][0]*sx*.5+.12*u
                if cy>y:
                    right=min(right,cy-span)
                else:
                    left=max(left,cy+span)
            x=sign*(h+(5.23 if sign==s else 4.83)*u)
            self.screen(f'back/{sign}',x,left,x,right,2.14 if sign==s else 1.84)
            if self.design['plants']:
                self.add(f'grove/{sign}',2376 if sign==s else 2347,'墙后竹木','街边花境',
                         x+sign*1.46*u,y-.64*u,(4.9*u,3.12*u,4.28*u),sign*10,plant=True)
        self.street_end(0.)

    def shop(self,main):
        """临街楼的柜面、门槛和檐口都不是外接框边缘。只在这间实物楼上用本地锚点。"""
        key,x,y,z,sx,sy,sz,yaw=main
        if key!='20002093' or yaw!=0:
            return
        u=self.u
        lip=self.y-self.h-1.1*u-.05*u
        rear=y+1.98*sy
        if lip>rear+.6*u:
            top=self.add('stoop',2449,'铺前石台','铺前候客',x,(lip+rear)/2,
                         (7.69*sx,lip-rear,.106*u),inside=True,opening=True)
            if top:
                step=min((z+.30*sz+top)*.5,top+.21*u)
                self.add('step',2325,'入铺踏步','铺前候客',x+2.19*sx,rear+.237*sy,
                         (.51*sy,2.04*sx,step),90,inside=True,opening=True)
                if self.opts['goods']:
                    self.add('produce',1499,'门外菜筐','铺前候客',x-2.84*sx,y+3.65*sy,
                             (1.80*u,1.09*u,.87*u),-6,bottom=top,inside=True)
                if self.design['plants']:
                    self.add('pot',2242,'门柱盆花','铺前候客',x+3.43*sx,y+3.29*sy,
                             (.92*u,.90*u,1.32*u),bottom=top,inside=True)
        # 顶板 y=1.97..2.926、z=1.104。实际门在 x=1.01..3.4，货物只占另一侧。
        if self.opts['goods']:
            for i,(key,name,dx,w,d,h) in enumerate((
                    (2010,'温茶炉',-3.05,.54,.48,.87),
                    (2678,'当季鲜蔬',-2.17,.98,.59,.50),
                    (2281,'熟食拼盘',-1.16,.84,.78,.51),
                    (2242,'柜台小花',-.31,.51,.51,.72))):
                if key==2242 and not self.design['plants']:
                    continue
                self.add(f'shelf/{i}',key,name,'临街柜台',x+dx*sx,y+2.47*sy,
                         (w*sx,d*sy,h*sz),bottom=z+1.104*sz,inside=True,opening=True,solid=False)
        if self.opts['signs']:
            self.add('shopfront',2496,'朱底金边铺招','临街柜台',x-1.28*sx,y+3.53*sy,
                     (2.93*sx,.14*sy,1.12*sz),bottom=z+2.59*sz,inside=True,opening=True,solid=False)
        if self.design['lamps']:
            for sign in (-1,1):
                self.add(f'red/shop/{sign}',1173,'檐下红灯','临街柜台',x+sign*3.23*sx,y+3.07*sy,
                         (.81*sx,.80*sy,1.19*sz),bottom=z+2.31*sz,inside=True,opening=True,solid=False)

    def market_edges(self):
        """来路内角顺着转弯收石边，另一侧贴入户路留低矮花草。"""
        if 'ground' not in self.placed:
            return
        u,s,h=self.u,self.side,self.h
        front=self.y+h+1.1*u
        # 宽坪在内角结束。两截压边只落在草台上，另一端敞开，仍能走到两边铺前。
        if self.opts['stone']:
            for i,(dx,dy,w,d) in enumerate(((1.12,.13,2.12,.17),(.15,.95,.18,1.46))):
                self.add(f'bend/curb/{i}',2325,'转角压边石','街边花境',
                         s*(h+dx*u),front+dy*u,(d*u,w*u,.132*u) if i==0 else (w*u,d*u,.132*u),
                         90 if i==0 else 0)
        # 货摊侧的支路可能比宽坪更靠近来人。由实际接路外沿算花木的起点。
        outer=max([front]+[y+ry for x,y,rx,ry in self.entries
                           if -s*x>0 and abs(x)-rx<h+2.5*u and y-ry<front+1.4*u])
        # 近处只用低草、石脚和小花。两侧铺地与落脚处、卸货处的视线都留出来。
        beds=(
            (s,front,(
                (1644,1.54,1.05,1.59,1.02,.63,12),
                (2379,2.25,1.26,1.35,1.14,.93,-15),
                (1860,.82,.89,.86,.94,.36,21),
                (1184,.93,2.09,1.07,1.87,.37,-7),
                (1190,1.59,2.61,1.86,1.14,.54,35))),
            (-s,outer,(
                (1644,.94,.74,1.16,.84,.54,-15),
                (2380,.67,1.32,.91,1.13,.55,11),
                (1190,1.46,.64,1.62,.95,.58,9),
                (1860,.51,1.48,.83,.93,.34,-14))),
        )
        # 只借备货台和入户路之间的草角，沿路留出通往餐车的空隙。
        if any(item[0]['slot']=='street/stock/base' for item in self.rows):
            beds+=((-s,self.y,(
                (1644,1.65,-.78,1.34,1.07,.58,14),
                (2351,2.29,-1.04,1.25,1.14,.81,-16),
                (2379,1.22,-.21,1.37,.97,.64,27),
                (1860,1.80,.19,1.03,.87,.41,8))),)
        for j,(sign,edge,parts) in enumerate(beds):
            for i,(model,dx,dy,w,d,z,deg) in enumerate(parts):
                stone=model==1644
                if not (self.opts['stone'] if stone else self.design['plants']):
                    continue
                x,y=sign*(h+dx*u),edge+dy*u
                if street_plan.crosses(_box(x,y,w*u,d*u,deg),self.design['roadbed'],.015):
                    continue
                self.add(f'bend/verge/{j}/{i}',model,'草边苔石' if stone else '铺前花草',
                         '街边花境',x,y,(w*u,d*u,z*u),s*deg,
                         bottom=-.13*u if stone else 0.,plant=not stone,
                         tint=('#B5AB90',26) if stone else None)

    def market(self):
        u,s,h=self.u,self.side,self.h
        lane=self.design['points'][2][0]
        near=self.y-h-1.1*u
        main=self.placed.get('建筑/1')
        if main and main[-1]==0.:
            self.shop(main)
            key,cx,cy,_,sx,sy,_,_=main
            width=self.cat.by_id[key]['dimensions'][0]*sx/2
            # 只在无出路的一端靠墙卸货。面向侧巷的一端留出回转空间和路牌。
            far=near-4.51*u
            shoulder=cx-s*(width+.14*u)
            back=shoulder-s*6.84*u
            # 青瓦楼屋角比挑檐内收。第一段回墙伸到墙柱，卸货台仍在屋檐外。
            join=key=='20002093' and cy-1.49*sy<far<cy+2.05*sy
            corner=3.65*sx if join else width+.14*u
            self.screen('stock/wall',cx-s*corner,far,back,far,2.69,join=join)
            self.screen('stock/return',back,far,back,near+1.21*u,2.18)
            if self.design['plants']:
                self.add('stock/leaf',2355,'铺后秋叶','街边花境',shoulder-s*3.07*u,far-1.68*u,
                         (5.17*u,3.78*u,5.36*u),s*18,tint=('#E87E30',42),plant=True)
            if self.opts['cart'] and self.opts['goods']:
                x,y=shoulder-s*2.19*u,near-1.04*u
                top=self.add('stock/base',2449,'备货石台','巷口备货',x,y,(4.23*u,4.52*u,.086*u))
                if top:
                    self.add('stock/cart',2427,'沿街餐车','巷口备货',x-s*.19*u,y-.34*u,
                             (3.53*u,1.91*u,3.20*u),s*62,bottom=top)
                    for i,(dx,dy,w,k) in enumerate(((1.45,1.12,.94,2273),(.57,1.72,.70,1019))):
                        self.add(f'stock/load/{i}',k,'卸货木箱' if not i else '备货木桶','巷口备货',
                                 x+s*dx*u,y+dy*u,(w*u,w*u,.88*u),-s*7,bottom=top)
            self.garden('stock/flowers',back+s*1.24*u,near+.08*u,-s,.91)
            opening=cx+s*corner
            end=lane-s*(h+.58*u)
            if s*(end-opening)>1.2*u:
                self.screen('turn/wall',opening,far,end,far,2.02,join=join)
                self.screen('turn/corner',end,far,end,far-4.73*u,1.62)
                if self.design['plants']:
                    self.add('turn/bamboo',2347,'巷口竹影','街边花境',(opening+end)*.5,
                             far-1.47*u,(3.26*u,2.71*u,4.46*u),s*19,plant=True)
            # 双面箭牌共用同向纹理，局部箭尖朝负 X。按实际出路转动整块牌。
            anchor=lane-s*(h+2.47*u)
            if self.opts['signs']:
                self.add('turn/marker',1010,'转角路牌','侧巷指引',
                         anchor,near-.82*u,(1.35*u,.42*u,2.13*u),s*4+(180 if s>0 else 0))
            self.garden('turn/flowers',anchor+s*.92*u,near-.47*u,s,.84,True)
        self.market_edges()
        self.street_end(lane)


def furnish(rows, design, cat, base, existing, held, fronts, notes):
    placed=list(rows)  # 门前路在布局迭代完毕时才完整。
    yield from placed
    if not placed:
        return
    site=_Street(design,cat,base,existing,held,fronts)
    for row in placed:
        site.remember(row)
    if design['kind']=='沿街':
        site.straight()
    else:
        site.market()
    if site.missing:
        notes.append('街边缺少这些可选原件，已留空。'+'、'.join(sorted(site.missing)))
    if site.budget<=0:
        notes.append('先保留道路、房屋和树，超过余量的陈设已略去。')
    yield from site.rows


def _lights(original, design):
    """优先让人看清拐角、灯纸与檐下的交易。点光落在实物外，不塞进不透光的灯纸或柜面。"""
    u=design['unit']
    for slot,op in original.items():
        x,y,z=op['position']
        sx,sy,sz=op['scale']
        yaw=op['rotation'][2]
        if slot.startswith('lamp/'):
            if op['assetId']=='20002570':
                # 两只灯笼共用一盏散光，稍偏向路心，沿街形成疏密不同的光潭。
                inward=1 if slot=='lamp/0' else -1 if slot=='lamp/1' else (
                    -design['hand'] if slot=='lamp/2' else design['hand'])
                pos=(x+inward*.89*sx,y+1.63*sy,z+5.65*sz)
                yield slot,'引路灯暖光',pos,'#FFAD52',5.48*sz*sz,12.64*sz
            elif op['assetId']=='20002581':
                yield slot,'巷口灯光',(x+.56*sx,y+1.42*sy,z+5.86*sz),'#FF8E3B',5.24*sz*sz,11.6*sz
        elif slot.startswith('street/red/'):
            yield slot,'檐下暖光',(x,y+2.53*sy,z+.83*sz),'#FF8424',1.05*u*u,4.94*u
        elif slot=='street/stock/cart':
            px,py=_offset(x,y,yaw,.87*sx,.06*sy)
            yield slot,'餐车暖光',(px,py,z+2.08*sz),'#FFB85F',1.09*u*u,4.18*u
        elif slot=='street/well':
            yield slot,'井沿反光',(x+.89*design['hand']*u,y+1.57*u,z+1.34*u),'#FFD38A',.34*u*u,3.73*u
        elif slot=='street/turn/marker':
            yield slot,'路牌反光',(x-.74*design['hand']*u,y+1.27*u,z+1.29*sz),'#FFD297',.33*u*u,3.53*u

    for slot,op in original.items():
        if not slot.startswith('建筑/'):
            continue
        x,y,z=op['position']
        sx,sy,sz=op['scale']
        yaw=op['rotation'][2]
        if op['assetId']=='20002093' and yaw==0:
            for i,(px,py,pz,k) in enumerate(((-1.76,3.15,2.28,.98),(2.21,2.91,2.34,.89),
                                             (-1.94,2.88,5.52,.61),(1.94,2.88,5.56,.56))):
                yield f'{slot}/{i}','铺面灯火',(x+px*sx,y+py*sy,z+pz*sz),'#FFC072',k*sz*sz,4.08*sz
        else:
            local={'20002093':(-1.21,3.11,2.3),'20002091':(.66,2.56,2.51),
                   '20002092':(-1.49,3.59,2.51),'20002094':(-1.13,3.13,2.28),
                   '20002403':(.65,2.67,2.01)}.get(op['assetId'])
            if not local:
                continue
            dx,dy,dz=local
            px,py=_offset(x,y,yaw,dx*sx,dy*sy)
            yield slot,'门廊暖光',(px,py,z+dz*sz),'#FFC379',1.31*sz*sz,5.33*sz


def illuminate(doc, operations, removable, held, token, design, counts, notes, names):
    if not design['lamps'] or not operations or len(operations)+len(held)>498:
        return
    removed=set(removable)
    keep=[p for p in doc.parts.values() if p.kind in ('environment','light')
          and p.state!='deleted_by_user' and p.uid not in removed]
    previous={i for k in removable if doc.parts[k].kind=='environment'
              for i in doc.parts[k].params.get('light_ids',[])}
    if any(p.kind=='environment' or p.uid not in previous for p in keep):
        notes.append('保留原有天色或独立灯光，街道不改全局灯表。')
        return
    reserved={p.params['qx_scene'].get('slot') for p in keep if isinstance(p.params.get('qx_scene'),dict)}
    links=[p.uid for p in keep]
    original={op['params']['qx_scene']['slot']:op for op in operations if op['cmd']=='native'}
    kind=design['kind']

    def append(cmd,slot,caption,params,pos=None,color=None):
        key=new_uid('site')
        label=caption
        index=1
        while label in names:
            index+=1
            label=f'{caption} · {index}'
        names.add(label)
        role='灯光' if cmd=='light' else '天色'
        group=kind+role
        op=dict(cmd=cmd,id=key,group=group,name=label,params=params)
        stamp=dict(uid=key,slot=slot,layout=token,layer=group,name=label,resource=cmd,role=role,
                   settings=deepcopy(params),collision=False,position=list(pos) if pos else [0.,0.,0.],
                   rotation=[0.,0.,0.],scale=[1.,1.,1.])
        if cmd=='light':
            op.update(position=list(pos),rotation=[0.,0.,0.],color=color)
            stamp['appearance']=normalize_appearance(dict(color=color)).to_dict()
            links.append(key)
        if cmd=='environment':
            stamp['sky_style']='warm_sunset'
        op['params']['qx_scene']=stamp
        operations.append(op)
        counts[group]+=1

    # 留出天色本身的一件。旧灯如被锁住或手改，保留 UID，原灯位不再叠第二盏。
    for slot,caption,pos,color,power,radius in _lights(original,design):
        if len(operations)+len(held)+len(keep)>=499:
            break
        if 'light/'+slot not in reserved:
            append('light','light/'+slot,caption,
                   dict(kind='point',radius=radius,intensity=power,draw_distance=100.,enabled=True),
                   pos,color)
    if not links:
        return
    curve=[dict(hour=t,weather=weather,sun=sun,cloud=cloud,lamps=lamps)
           for t,weather,sun,cloud,lamps in (
               (5.,'thin',.60,.54,.85),(8.,'clear',1.23,.52,0.),
               (13.,'thin',1.79,.587,.08),(16.,'clear',1.40,.55,0.),
               (18.,'thin',1.03,.56,.8),(19.1,'thin',1.02,.61,1.28),
               (20.,'clear',.43,.4,1.))]
    append('environment','sky/street',kind+'天色',
           dict(hour=13,light_ids=links,day_curve=curve,clouds=True,cloud_intensity=.52,
                stars=False,star_density=100.,star_intensity=.5,milky_way=False,milky_intensity=.5,
                follows_clock=False,applies_at_start=True))
    notes.append(kind+'天色已关联点光。气氛图建议 13 点和 19.1 点。昼夜亮度曲线只随工坊工程保存。')
