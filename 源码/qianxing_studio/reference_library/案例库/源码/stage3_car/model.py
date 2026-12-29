"""两种独立车身比例共用轮组、结构接点和局部修改接口。"""
from math import sin, cos, pi, exp, sqrt, atan2, radians
from mathutils import Vector
from .geom import Shop, clamp, lerp, offset, rounded, steps


SIDES=((-1,'l','左'),(1,'r','右'))
KEY='压低后沿'
MAX_TRAVEL=.18


class Car(Shop):
    def __init__(self,scene,style='A'):
        assert style in ('A','B')
        super().__init__(scene,'car'+style)
        a = self.tall = (style=='A')
        self.style=style
        self.f,self.r=(-1.957,1.954) if a else (-2.193,2.151)
        self.axles=(-1.235,1.235) if a else (-1.383,1.346)
        self.wr=.348 if a else .355
        self.ww=.213 if a else .224
        self.track=.782 if a else .794
        self.arch=self.wr+.062
        self.base=(-.932,1.697) if a else (-.565,1.699)
        self.roof=(-.519,1.31) if a else (.067,.972)
        self.peak=1.581 if a else 1.37
        self.belt=.975 if a else .908
        self.bpost=.556 if a else .565
        self.seatx=.042 if a else .298
        self.sc['s3_variant']=style
        self.sc['s3_max_cm']=16 if a else 10
        self.sc['s3_design']='短鼻 · 圆顶旅行车' if a else '长鼻 · 溜背双门车'
        self.sc['s3_project']='tideline-car'
        self.sc['s3_lineage']='tideline-'+style.lower()+'-dec26'
        self.sc['s3_revision']=1
        self.sc['s3_active']=self.instance
        self.centers={letter+s:(x,sign*self.track,self.wr)
                      for letter,x in zip('fr',self.axles) for sign,s,_ in SIDES}

    def arch_d(self,x):
        return min(abs(x-q) for q in self.axles)

    def end(self,x):
        return max(0,1-min(x-self.f,self.r-x)/.525)**2

    def edge(self,x):
        return .758+.011*cos(1.5*x)-.108*self.end(x)

    def belt_z(self,x):
        return (self.belt+.013*x+.015*sin(x*1.8)+.027*exp(-((self.arch_d(x))/.43)**2)
                -.113*max(0,1-(x-self.f)/.70)**2-.04*max(0,1-(self.r-x)/.39)**2)

    def width(self,x):
        return (.879 if self.tall else .89)+.046*exp(-(self.arch_d(x)/.545)**2)-.112*self.end(x)

    def bottom(self,x):
        d=self.arch_d(x)
        if d<=self.arch:
            return self.wr+sqrt(max(0,self.arch**2-d*d))
        return max(.204+.033*self.end(x),self.wr-3.9*(d-self.arch))

    def profile(self,x):
        w,h,b,y=self.width(x),self.belt_z(x),self.bottom(x),self.edge(x)
        u=min(1.,(h-b)/.279)
        return [(y,h),(lerp(y,w,.38),h-.007*u),(lerp(y,w,.65),h-.024*u),
                (lerp(y,w,.85),h-.051*u),(w-.004,h-.087*u),(w,h-.124*u),
                (w-.002,lerp(h-.124*u,b,.20)),(w-.011,lerp(h-.124*u,b,.49)),
                (w-.028,lerp(h-.124*u,b,.79)),(w-.044,lerp(h-.124*u,b,.938)),
                (w-.056,b)]

    def flank(self,x,z,side,add=0.):
        pp=self.profile(x)
        y=pp[-1][0]
        for (y1,z1),(y2,z2) in zip(pp,pp[1:]):
            if z>=z2:
                y=lerp(y1,y2,clamp((z1-z)/(z1-z2)))
                break
        return (x,side*(y+add),z)

    def stations(self):
        # 轮拱处用等弧长采样，直段另取站点，避免缺口边缘拉扁。
        x1,x2=self.axles
        a=self.arch
        xs=[]
        left=self.f
        for x in (x1,x2):
            xs+=steps(max(5,round((x-a-.044-left)/.054)),left,x-a-.044)
            xs+=[x-a-.027,x-a-.011]
            xs+=[x+a*cos(t) for t in steps(36,pi,0)]
            xs+=[x+a+.011,x+a+.027]
            left=x+a+.044
        xs+=steps(8,left,self.r)
        return xs

    def bodywork(self):
        self.section='01   车身与轮拱'
        xs=self.stations()
        for s,lr,cn in SIDES:
            rows=[[(x,s*y,z) for y,z in self.profile(x)] for x in xs]
            self.grid('shell.'+lr,cn+' · 翼子板与门板','paint',rows,(0,s,0),.016,.003,(4,2))
            self.tube('belt.blade.'+lr,cn+' · 腰线亮条','trim',
                      [self.flank(x,self.belt_z(x)-.069,s,.003) for x in xs],.0085,step=8)
            self.tube('belt.inlay.'+lr,cn+' · 腰线铜丝','brass',
                      [self.flank(x,self.belt_z(x)-.088,s,.003) for x in xs],.0039,step=8)
            for j,cen in enumerate(self.axles):
                k='arch.'+'fr'[j]+lr
                name=cn+'前后'[j]
                # 压边和内衬分别成型。胎面离压边内侧至少四厘米。
                c=self.arch
                curve=[(cen-c-.040,.213, -1.,0.),(cen-c-.012,self.wr-.044, -1.,0.)]
                curve += [(cen+c*cos(t),self.wr+c*sin(t),cos(t),sin(t)) for t in steps(40,pi,0)]
                curve += [(cen+c+.012,self.wr-.044,1.,0.),(cen+c+.040,.213,1.,0.)]
                rows=[]; inner=[]; wire=[]
                for x,z,nx,nz in curve:
                    w=self.width(x)
                    sh=w-.046+(.023*nz)
                    rows.append([(x+e*nx,s*y,z+e*nz) for e,y in
                                ((-.007,sh-.042),(-.007,sh+.012),(.002,sh+.028),
                                 (.012,sh+.034),(.024,sh+.032),(.036,sh+.014),(.045,sh-.008))])
                    wire.append((x+.014*nx,s*(sh+.034),z+.014*nz))
                    inner.append([(x+e*nx,s*y,z+e*nz) for e,y in
                                  ((.002,sh-.016),(.002,.59),(.045,.56))])
                self.grid(k+'.lip',name+' · 冲压轮眉','paint',rows,(0,s,0),.006,.002,(4,3))
                self.grid(k+'.liner',name+' · 轮井内衬','shadow',inner,(0,0,-1),.006,0,(5,2))
                self.tube(k+'.trim',name+' · 轮眉窄边','trim',wire,.007,step=4)
                self.cyl(k+'.well',name+' · 内挡泥板','shadow',(cen,s*.568,self.wr+.025),(0,s,0),self.wr+.011,.019,.003)
            x0,x1=self.axles[0]+self.arch+.037,self.axles[1]-self.arch-.037
            self.box('sill.'+lr,cn+' · 门槛裙边','night',((x0+x1)/2,s*.821,.202),(x1-x0,.075,.094),.028)
            self.box('sill.trim.'+lr,cn+' · 门槛抛光边','trim',((x0+x1)/2,s*.857,.216),(x1-x0-.025,.022,.019),.008)
        self.box('floor.tub','座舱 · 底盘','shadow',(0,0,.238),(self.r-self.f-.235,1.18,.116),.041)
        self.box('floor.step','底盘 · 横梁','rubber',(.0,0,.229),(1.52,1.61,.084),.028)
        for j,x in enumerate(self.axles):
            self.cyl('floor.axle.'+str(j),'前后'[j]+'轮轴','vent',(x,0,self.wr),(0,1,0),.051,2*(self.track+self.ww*.10))
        self.hood()
        self.shutlines()

    def deck(self,x,t):
        crown=(1-t*t)
        return (x,self.edge(x)*t,self.belt_z(x)+.037*crown+.011*crown*crown)

    def hood(self):
        for sign,long,nm,end,bound in ((-1,'bonnet','前盖',self.f,self.base[0]),(1,'deck','后围',self.r,self.base[1])):
            rows=[[self.deck(x,t) for t in steps(28,-1.,1.)] for x in steps(18,end,bound)]
            self.grid(long+'.skin',nm+' · 弧面','paint',rows,(0,0,1),.018,.003,(5,5))
            # 发动机盖与前围之间的嵌缝，后窗落在后围上方。
            for s,lr,cn in SIDES:
                self.tube(long+'.seam.'+lr,cn+nm+' · 合缝','shadow',
                          [offset(self.deck(x,s*.841),dz=.0007) for x in steps(22,end+.025*(-sign),bound)],.0039,step=6)
            self.tube(long+'.shut',nm+' · 横向合缝','shadow',
                      [offset(self.deck(bound-.012*sign,t),dz=.0012) for t in steps(22,-.84,.84)],.0038,step=5)
        for s,lr,cn in SIDES:
            rows=[]
            for t in steps(23):
                x=lerp(self.f+.078,self.base[0]-.14,t)
                width=.013+.071*sin(pi*t)**.65
                center=s*(.364-.085*t)
                rows.append([offset(self.deck(x,(center+u*width)/self.edge(x)),dz=(1-u*u)**2*.017*sin(pi*t)) for u in steps(10,-1,1)])
            self.grid('bonnet.ridge.'+lr,cn+' · 引擎盖筋线','paint',rows,(0,0,1),.003,0,(6,5))
        self.tube('bonnet.spine','车头 · 中心棱线','trim',
                  [offset(self.deck(x,0),dz=.004) for x in steps(22,self.f+.026,self.base[0]-.12)],.006,step=5)
        for j in range(5):
            x=self.base[0]-.086-.017*j
            self.tube('bonnet.vent.'+str(j),'前盖 · 散热槽 '+str(j+1),'vent',
                      [offset(self.deck(x,t),dz=.001) for t in steps(12,-.44,.44)],.0049,step=6)

    def shutlines(self):
        x0,x1=self.base
        b=lerp(x0,x1,self.bpost)
        for s,lr,cn in SIDES:
            start=x0+.059
            end=b-.021
            lower=max(self.axles[0]+self.arch+.067,start+.028)
            points=[]
            def run(xa,za,xb,zb,n=9):
                for t in steps(n)[:-1]:
                    x,z=lerp(xa,xb,t),lerp(za,zb,t)
                    points.append(self.flank(x,z,s,.0017))
            run(start,self.belt_z(start)-.004,lower,.629)
            run(lower,.629,lower+.026,.342)
            run(lower+.026,.342,lower+.072,.296,4)
            run(lower+.072,.296,end-.147,.296)
            run(end-.147,.296,end-.048,.34,5)
            run(end-.048,.34,end,.613)
            run(end,.613,end,self.belt_z(end)-.003)
            points.append(self.flank(end,self.belt_z(end)-.003,s,.002))
            self.tube('door.gap.'+lr,cn+' · 车门轮廓','shadow',points,.0046,step=6)
            for j,cx in enumerate(([end-.184,1.111] if self.tall else [end-.204])):
                k='door.grip.'+lr+str(j)
                z=self.belt_z(cx)-.172
                p=self.flank(cx,z,s,.004)
                self.box(k+'.base',cn+' · 把手凹槽 '+str(j+1),'night',p,(.204,.019,.047),.009)
                self.box(k+'.bar',cn+' · 镍把手 '+str(j+1),'bright',offset(p,dy=s*.016,dz=.008),(.172,.029,.023),.011)
                self.cyl(k+'.lock',cn+' · 门锁 '+str(j+1),'brass',offset(p,dx=.072,dy=s*.036,dz=.007),(0,s,0),.011,.009)
            if self.tall:
                x=1.315
                points=[self.flank(x,z,s,.002) for z in steps(8,self.belt_z(x)-.005,.824)]
                for t in steps(15,pi/2,pi-.14):
                    X,Z=self.axles[1]+(self.arch+.063)*cos(t),self.wr+(self.arch+.063)*sin(t)
                    points.append(self.flank(X,Z,s,.002))
                points+=[self.flank(.714,.302,s,.002),self.flank(end-.147,.296,s,.002)]
                self.tube('door.rear.'+lr,cn+' · 后门分缝','shadow',points,.0046,step=4)
            # 柱脚外后视镜，独立的铬臂和双色镜壳。
            p=self.flank(x0+.175,self.belt_z(x0+.175)-.059,s,.003)
            q=offset(p,dx=-.039,dy=s*.153,dz=.128)
            self.tube('mirror.stem.'+lr,cn+' · 后视镜支架','bright',[p,offset(p,dx=-.012,dy=s*.08,dz=.023),q],.012,step=1)
            self.cyl('mirror.case.'+lr,cn+' · 后视镜外壳','paint',q,(1,0,.05),(.113,.071),.068,.029)
            self.ring('mirror.trim.'+lr,cn+' · 镜框','trim',offset(q,dx=.029),(1,0,.05),(.101,.061),.006)
            self.cyl('mirror.glass.'+lr,cn+' · 后视镜','mirror',offset(q,dx=.033),(1,0,.05),(.098,.057),.007,.002)
        x=self.r-.286
        p=self.flank(x,self.belt_z(x)-.228,-1,.002)
        self.cyl('fuel.cap','左后 · 加油盖','night',p,(0,-1,0),.074,.012)
        self.cyl('fuel.face','左后 · 单侧油盖面','paint',offset(p,dy=-.01),(0,-1,0),.064,.015)
        self.ring('fuel.rim','左后 · 油盖识别圈','brass',offset(p,dy=-.018),(0,-1,0),.066,.0045)

    def roofpoint(self,u,t):
        # 连续弧顶。顶边、上口密封条与每根窗柱共用这一条位置函数。
        h=self.peak-(.083 if self.tall else .069)*((u-.456)*2)**2
        if not self.tall: h-=.052*u**3
        y=(.644 if self.tall else .627)-.034*(2*u-1)**4
        x=lerp(*self.roof,u)+(.044*(2*u-1))*(1-t*t)
        return (x,t*y,h-.056*abs(t)**2.6)

    def side(self,u,v,s):
        x=lerp(*self.base,u)
        bot=(x,s*self.edge(x),self.belt_z(x)+.002)
        top=offset(self.roofpoint(u,s),dz=-.019)
        p=[lerp(a,b,v) for a,b in zip(bot,top)]
        p[1]+=s*.022*sin(pi*v)
        p[0]+=.019*(2*u-1)*sin(pi*v)
        return tuple(p)

    def screen(self,back,t,v):
        u=1. if back else 0.
        side=self.side(u,v,1)
        high=self.roofpoint(u,t)
        mid=1-t*t
        x=side[0]+mid*(.044*v+.034*sin(pi*v))*(2*u-1)
        h=side[2]+lerp(self.deck(self.base[int(back)],t)[2]-self.belt_z(self.base[int(back)]),high[2]-self.roofpoint(u,1)[2],v)
        return x,side[1]*t,h

    def travel(self,x):
        u=clamp((x-self.roof[0])/(self.roof[1]-self.roof[0]))
        return .052+.948*(u*u*(3-2*u))

    def deform(self,o,weights,mode):
        verts=o.data.vertices if o.type=='MESH' else [p for s in o.data.splines for p in s.points]
        assert len(verts)==len(weights),o.name
        o['s3_motion']=mode
        o['s3_cm']=0.
        o.shape_key_add(name='设计基准',from_mix=False)
        kb=o.shape_key_add(name=KEY,from_mix=False)
        for p,f in zip(kb.data,weights):
            p.co.z-=MAX_TRAVEL*f
        kb.slider_max=self.sc['s3_max_cm']/18
        kb.value=0.
        return o

    def cabin(self):
        self.section='02   车顶 · 独立控制线'
        us=steps(32); ts=steps(26,-1,1)
        rr=[[self.roofpoint(u,t) for t in ts] for u in us]
        top=self.grid('roof.skin','车顶 · 按住后沿调整','roof',rr,(0,0,1),.035,.010,(4,4))
        self.deform(top,[self.travel(p[0]) for row in rr for p in row],'roof')
        for s,lr,cn in SIDES:
            for tag,mat,rad,dz in [('line','trim',.012,-.027),('seal','night',.014,-.039)]:
                pts=[offset(self.roofpoint(u,s),dy=s*.003,dz=dz) for u in us]
                o=self.tube('roof.'+tag+'.'+lr,cn+' · 顶沿'+('镍边' if tag=='line' else '密封圈'),mat,pts,rad,step=4)
                self.deform(o,[self.travel(p[0]) for p in pts],'roof')
        self.section='03   窗柱与风挡 · 联动'
        for back,nm in ((False,'前'),(True,'后')):
            k='glass.'+('rear' if back else 'front')
            sign=1 if back else -1
            vs=steps(16)
            rows=[[self.screen(back,t,v) for t in ts] for v in vs]
            o=self.grid(k+'.pane',nm+'风挡 · 夹层玻璃','glass',rows,(sign,0,1),.005,0,(6,5))
            self.deform(o,[v*self.travel(self.screen(back,t,1)[0]) for v in vs for t in ts],'post')
            for tag,v in [('head',1),('foot',0)]:
                pts=[offset(self.screen(back,t,v),dx=sign*.002) for t in ts]
                o=self.tube(k+'.'+tag,nm+'风挡 · '+('上' if v else '下')+'框','rubber',pts,.014,step=5)
                if v: self.deform(o,[self.travel(p[0]) for p in pts],'post')
            if not back:
                for s,lr,cn in SIDES:
                    a=[offset(self.screen(False,t,.049+.106*u),dx=-.009,dz=.007)
                       for u,t in zip(steps(9),steps(9,s*.81,s*.112))]
                    self.tube('wiper.'+lr,cn+' · 雨刷片','night',a,.007,step=5)
                    self.tube('wiper.arm.'+lr,cn+' · 雨刷臂','vent',
                              [offset(self.screen(False,s*.261,.015),dx=-.010,dz=.003),offset(a[4],dx=-.005,dz=.008)],.006,step=1)
        for s,lr,cn in SIDES:
            pts=[offset(self.side(u,0,s),dy=s*.003) for u in steps(40)]
            self.tube('belt.seat.'+lr,cn+' · 侧窗底座','rubber',pts,.018,step=8)
            self.tube('belt.window.'+lr,cn+' · 下窗刃边','bright',[offset(p,dy=s*.016,dz=.004) for p in pts],.006,step=8)
            for tag,lo,hi,mat in [('A',0.,.04,'paint'),('B',self.bpost-.017,self.bpost+.017,'night'),('C',.862 if self.tall else .78,1.,'paint')]:
                vs=steps(16)
                def limits(v):
                    delta=.027*((2*v-1)**6)
                    if tag=='A': return (lo,hi+delta)
                    if tag=='B': return (lo-.25*delta,hi+.25*delta)
                    return (lo+.044*(1-v)-delta,hi)
                def sample(v,t):
                    u=lerp(*limits(v),t)
                    return offset(self.side(u,v,s),dy=s*.006*sin(pi*t)),v*self.travel(self.roofpoint(u,s)[0])
                coords=[[sample(v,t) for t in steps(8)] for v in vs]
                o=self.grid('post.'+tag+'.'+lr,cn+' · '+tag+' 柱',mat,[[p for p,_ in row] for row in coords],(0,s,0),.035,.004,(4,4))
                self.deform(o,[w for row in coords for _,w in row],'post')
                for d in (0,1):
                    pts,ws=zip(*(sample(v,d) for v in vs))
                    name=cn+' · '+tag+' 柱'+('后' if d else '前')+'包边'
                    o=self.tube('post.'+tag+'.'+lr+'.'+str(d),name,'trim' if tag!='B' else 'vent',
                                [offset(p,dy=s*.003) for p in pts],.007 if tag=='B' else .011,step=4)
                    self.deform(o,ws,'post')
            for j in range(3):
                v=.294+j*.092
                pts=[offset(self.side(u,v,s),dy=s*.011) for u in steps(7,.927-.008*j,.983)]
                o=self.tube('post.detail.'+lr+str(j),cn+' · 后柱风口 '+str(j+1),'brass' if j==2 else 'vent',pts,.007,step=4)
                self.deform(o,[v*self.travel(p[0]) for p in pts],'post')

    def fascias(self):
        self.section='04   前脸与行车灯'
        f,r=self.f,self.r
        for x,sign,tag,nm in ((f,-1,'nose','前'),(r,1,'tail','后')):
            # 收合横截面。内折的边缘和保险杠围到两侧。
            pp=self.profile(x)
            ring=[(x,-y,z) for y,z in reversed(pp)]+[self.deck(x,t) for t in steps(28,-1,1)[1:-1]]
            ring+=[(x,y,z) for y,z in pp]
            middle=(x,0,.55)
            n=len(ring)
            cap=self.mesh(tag+'.end',nm+' · 收边面板','paint',ring+[middle],
                          [(n,j,(j+1)%n) for j in range(n)],(sign,0,0),False,{'type':'end','n':n})
            mod=cap.modifiers.new('内翻折边','SOLIDIFY')
            mod.thickness=.015
            mod.offset=-1
            self.panel(tag+'.lower',nm+' · 下围','night',(x-sign*.023,0,.256),sign,1.464,.164,.081,.159,.023)
            self.box(tag+'.bumper',nm+' · 抛光保险杠','trim',(x+sign*.029,0,.378),(.117,1.632,.104),.047,seg=7)
            self.box(tag+'.buffer',nm+' · 防擦胶条','night',(x+sign*.087,0,.383),(.026,1.528,.036),.013)
            for s,lr,cn in SIDES:
                self.box(tag+'.guard.'+lr,cn+nm+' · 护角','bright',(x+sign*.087,s*.48,.371),(.069,.056,.14),.022)
                self.box(tag+'.return.'+lr,cn+nm+' · 包角','trim',(x-sign*.079,s*.792,.378),(.226,.052,.084),.024,(0,0,-sign*s*.315))
        # 下宽上窄的内凹式前格栅与灯环。
        self.panel('nose.surround','进气口 · 镍围框','trim',(f-.011,0,.59),-1,.894,.289,.119,.036,.011)
        self.panel('nose.intake','进气口 · 深腔','shadow',(f-.034,0,.59),-1,.854,.257,.104,.024,.009)
        for i,dz in enumerate(steps(5,-.093,.093)):
            w=.772-.078*(dz/.093)**2
            self.panel('nose.slat.'+str(i),'格栅 · 横叶 '+str(i+1),'vent' if i!=3 else 'trim',(f-.052,0,.59+dz),-1,w,.013,.006,.026,.003)
        self.cyl('nose.medal','车头 · 圆章底','night',(f-.071,0,.605),(-1,0,0),.072,.024)
        self.ring('nose.emblem','车头 · 铜圆章','brass',(f-.086,0,.605),(-1,0,0),.061,.006)
        for s,lr,cn in SIDES:
            self.tube('nose.mark.'+lr,cn+' · 飞翼','roof',[(f-.091,s*.039,.617),(f-.092,s*.014,.616),(f-.092,0,.588)],.007,step=1)
            x,y,z=f-.014,s*.594,.675 if self.tall else .643
            k='head.'+lr
            axis=(-1,0,.055)
            self.cyl(k+'.socket',cn+' · 大灯座','night',(x,y,z),axis,.158,.070,.017)
            self.cyl(k+'.ring',cn+' · 抛光灯盏','trim',(x-.027,y,z),axis,.149,.061,.015)
            self.cyl(k+'.gasket',cn+' · 灯圈橡胶','shadow',(x-.056,y,z),axis,.131,.022,.004)
            self.cyl(k+'.bulb',cn+' · 前灯透镜','lens',(x-.068,y,z),axis,.116,.026,.012)
            self.ring(k+'.halo',cn+' · 日行光环','spark',(x-.081,y,z),axis,.11,.008)
            self.cyl(k+'.eye',cn+' · 灯芯','spark',(x-.082,y,z),axis,.046,.012,.005)
            self.tube(k+'.brow',cn+' · 上灯眉','bright',[(x-.077,y+.147*cos(t),z+.147*sin(t)) for t in steps(24,.18,pi-.18)],.012,step=4)
            for j in range(3):
                dz=(j-1)*.03
                self.tube(k+'.rib.'+str(j),cn+' · 前灯棱线 '+str(j+1),'lens',[(x-.084,y-.092,z+dz),(x-.084,y+.092,z+dz)],.003,step=1)
            self.panel(k+'.signalbase',cn+' · 转向底座','night',(f-.032,y,.483),-1,.193,.056,.026,.044)
            self.panel(k+'.signal',cn+' · 琥珀转向灯','amber',(f-.055,y,.483),-1,.166,.032,.015,.018)
            pos=self.flank(self.f+.261,self.belt_z(self.f+.261)-.16,s,.008)
            self.box(k+'.reflector',cn+' · 侧标','amber',pos,(.098,.021,.029),.01,(0,0,s*.208))
        self.section='05   尾门与尾灯'
        # 锁定尾门时，外罩、饰框和门牌都跟着锁。后挡另属窗柱联动组。
        self.panel('hatch.skin','尾门 · 外板','paint',(r+.008,0,.697),1,.989,.468,.081,.036,.015)
        self.tube('hatch.edge','尾门 · 独立缝线','shadow',
                  [(r+.018,y,.697+z) for y,z in rounded(.998,.474,.083,10)],.006,True,step=5)
        self.panel('hatch.frame','尾门 · 牌照凹槽','night',(r+.033,0,.597),1,.53,.158,.028,.026)
        self.panel('hatch.plate','尾门 · 陶瓷门牌','roof',(r+.05,0,.597),1,.475,.122,.016,.015,.005)
        for j,w in enumerate((.053,.113,.053)):
            self.box('hatch.dash.'+str(j),'尾门 · 牌饰 '+str(j+1),'vent',(r+.06,(j-1)*.119,.597),(.011,w,.019),.004)
        self.panel('hatch.handle','尾门 · 握柄','bright',(r+.045,0,.761),1,.391,.038,.019,.049,.011)
        self.cyl('hatch.medal','尾门 · 铜扣',( 'brass'),(r+.058,0,.848),(1,0,0),.039,.024)
        for s,lr,cn in SIDES:
            k='lamp.'+lr
            y=s*.625
            self.panel(k+'.frame',cn+' · 尾灯镍框','trim',(r+.017,y,.702),1,.199,.385,.095,.06,.019)
            self.panel(k+'.shade',cn+' · 尾灯阴边','cherry',(r+.046,y,.702),1,.168,.353,.084,.029,.012)
            for j,(z,m) in enumerate(((.786,'red'),(.644,'amber'))):
                self.cyl(k+'.opt'+str(j),cn+' · 分光尾灯 '+str(j+1),m,(r+.061,y,z),(1,0,0),.067,.031,.013)
                self.ring(k+'.clad'+str(j),cn+' · 尾灯圈 '+str(j+1),'trim',(r+.066,y,z),(1,0,0),.071,.004)
            self.panel(k+'.fog',cn+' · 倒车灯','lens',(r+.062,y,.563),1,.093,.026,.012,.019,.003)
            self.cyl(k+'.exhaust',cn+' · 尾管','trim',(r-.003,s*.542,.224),(1,0,0),.055,.23,.012)
            self.cyl(k+'.bore',cn+' · 尾管内孔','shadow',(r+.112,s*.542,.224),(1,0,0),.044,.012,.004)

    def interior(self):
        self.section='06   座舱'
        x=self.seatx
        a,b=self.base
        z=self.belt-(.082 if self.tall else .097)
        self.box('inside.floor','座舱 · 地毯','rubber',((a+b)/2,0,.341),(b-a,1.222,.081),.038)
        self.box('inside.dash','仪表台 · 软包','night',(a+.109,0,z),(.363,1.525,.149),.061)
        self.box('inside.wood','仪表台 · 木饰条','wood',(a+.285,0,z),(.039,1.43,.094),.019)
        self.box('inside.rail','仪表台 · 铝边','trim',(a+.305,0,z+.026),(.011,1.38,.015),.005)
        self.box('inside.tunnel','座舱 · 中央扶手','vent',(x+.054,0,.509),(.819,.171,.212),.056)
        self.box('inside.armrest','座舱 · 皮扶手','leather',(x+.227,0,.637),(.332,.165,.083),.036)
        self.tube('inside.shift','换挡杆','trim',[(x-.203,0,.612),(x-.175,0,.759)],.012,step=1)
        self.cyl('inside.knob','换挡头','wood',(x-.175,0,.75),(0,0,1),.034,.063,.026)
        for s,lr,cn in SIDES:
            aa=max(a+.034,self.axles[0]+self.arch+.026)
            bb=self.axles[1]-self.arch-.027
            self.box('inside.card.'+lr,cn+' · 门内衬','night',((aa+bb)/2,s*.755,.645),(bb-aa,.076,.492),.036)
            self.box('inside.pad.'+lr,cn+' · 内护板','leather',((aa+bb)/2,s*.709,.769),(bb-aa-.04,.044,.206),.019)
            self.box('inside.rear.'+lr,cn+' · 后窗内衬','night',((b+bb)/2,s*.724,self.belt-.072),(b-bb,.093,.111),.029)
            self.box('inside.pull.'+lr,cn+' · 门内拉手','trim',(a+.548,s*.661,.799),(.247,.056,.037),.017)
            yy=s*.397
            k='seat.'+lr
            hi=self.tall
            self.box(k+'.base',cn+' · 座垫','leather',(x,yy,.553),(.507,.516,.168),.076)
            self.box(k+'.back',cn+' · 椅背','leather',(x+.205,yy,.824 if hi else .777),(.164,.517,.561 if hi else .525),.076,(0,.177,0))
            self.box(k+'.head',cn+' · 头枕','leather',(x+.263,yy,1.178 if hi else 1.079),(.15,.321,.164 if hi else .112),.052,(0,.156,0))
            self.ring(k+'.stud',cn+' · 靠背扣','brass',(x+.296,yy,.993),(1,0,-.17),.033,.004)
            for j in range(5):
                y=yy+.071*(j-2)
                self.tube(k+'.seam.'+str(j),cn+' · 皮革压线 '+str(j+1),'piping',[(x+.102,y,.686),(x+.159,y,1.012 if hi else .989)],.0031,step=1)
        if self.tall:
            self.box('seat.bench','后座 · 连排靠背','leather',(1.12,0,.805),(.196,1.208,.5),.085,(0,.23,0))
            self.box('seat.cushion','后座 · 坐垫','leather',(.899,0,.563),(.525,1.19,.186),.083)
        self.box('inside.shelf','后窗 · 置物板','night',((1.265+b)/2,0,self.belt-.07),(b-1.265,1.479,.102),.038)
        c=(a+.443,-.386,z+.021)
        axis=(.867,0,.498)
        self.ring('steer.rim','方向盘 · 胡桃木圈','wood',c,axis,.187,.016)
        self.ring('steer.inlay','方向盘 · 镍丝','trim',c,axis,.166,.004)
        self.cyl('steer.hub','方向盘 · 轮毂','night',c,axis,.054,.074,.014)
        self.cyl('steer.cap','方向盘 · 铜扣','brass',offset(c,dx=.037,dz=.021),axis,.032,.012)
        for i,t in enumerate((.1,pi-.1,1.5*pi)):
            self.tube('steer.spoke.'+str(i),'方向盘 · 辐条 '+str(i+1),'trim',[c,offset(c,dx=-.49*.183*sin(t),dy=.183*cos(t),dz=.87*.183*sin(t))],.011,step=1)

    def build(self):
        self.bodywork()
        self.cabin()
        self.fascias()
        self.interior()
        from .wheels import build_wheels
        import json
        for obj,key,label in build_wheels(self.group('07   轮组'),self.centers,self.wr,self.ww):
            pos=key.split('.')[1]
            self.tag(obj,key,label,guide={'type':'wheel','center':list(self.centers[pos]),'radius':self.wr,'width':self.ww},owner='wheel.'+pos)
        self.sc['s3_spec']=json.dumps({'wheel_radius':self.wr,'wheel_width':self.ww,'track':self.track*2,
                                       'axles':list(self.axles),'roof':list(self.roof),'peak':self.peak})
        self.sc['s3_links']=json.dumps({'roof':'post','source':'roof.skin','connections':['A','B','C','glass']})
        return self.parts
