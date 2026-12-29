"""潮汐渡口。世界采用米、Z 向上。所有连接由局部端点计算。"""
from math import sin,cos,pi,atan2,hypot,ceil
import copy,json
from functools import lru_cache
import numpy as np
from stage4.kit import Kit,world,tx,rot,clean,matrix,geometry
from stage4.safe import ROOT,check_path,digest,serialize
from stage4_native import verify_web_asset
from .learned import route,profile

WORK=ROOT/'样板/能力吸收'
OUT=ROOT/'成品/能力吸收'
TMP=ROOT/'草稿/能力吸收/Codex'
BASE=ROOT/'样板/第四阶段/小店/显示依赖'
IDS={20002525:('笼灯','挂 梁 细长 灯 木 璃月'),20002641:('穗灯','挂 梁 金属 灯 枫丹'),20001699:('靠背椅','坐 长椅 木'),20001199:('乔木','树 遮阴'),20002359:('灌木','树 低矮'),20002273:('行李箱','方 货 木箱'),20002780:('木桶','圆 货'),20002111:('岸灯','立 路灯 木')}
LAMPS=(20002525,20002641)
GOLD='E8AD52'
INK='214050'
STONE='E8D8B8'
RED='A44231'
def safe(p,**kw):return check_path(p,roots=(WORK,OUT,TMP),**kw)

@lru_cache(None)
def asset(code):
    data=json.loads(check_path(BASE/f'{code}.json',roots=(BASE,),file=True).read_bytes())
    verify_web_asset(data,code)
    return data

@lru_cache(None)
def measure(code):
    a=asset(code)
    v=np.array(a['v']).reshape(-1,3)
    lo,hi=v.min(0),v.max(0)
    up=code in LAMPS
    z=(hi if up else lo)[2]
    contact=v[abs(v[:,2]-z)<.015]
    p=(contact.max(0)+contact.min(0))/2
    p[2]=z
    return dict(title=IDS[code][0],tags=IDS[code][1],size=clean(hi-lo),anchor=clean(p),top=up,
                lo=clean(lo),hi=clean(hi),profile=profile(v,2,0,lo,hi,8),
                support=np.unique(contact[:,:2].round(3),axis=0).tolist(),version=a['revision'],
                binding=code,collision='游戏未验',source='项目已核显示网格 · 渊星 1.2.7')

def place(k,key,code,at,s=1,angle=0,**kw):
    p=np.array(at)-rot(0,0,angle)@np.array(measure(code)['anchor'])*s
    row=k.native(key,p,s,code,angle,at=clean(at),**kw)
    row.update(scale=s,angle=angle)
    return row

def platform(k,x):
    k.focus('walk','pier','候船台')
    # 同材底板可精确合并，面层留真实板缝。
    for i in range(round((x+3)/2)+1):
        k.box(f'base.{i}',(-3+2*i,0,-.25),(2,5,.32),'654336')
    for i in range(20):
        k.box(f'plank.{i}',((x-3)/2,-2.375+i*.25,-.045),(x+5,.25,.09),['C18B58','BD8656','CE9864','B98051'][i%4])
    for j,y in enumerate([-2.5,2.5]):
        k.box(f'rim.{j}',((x-3)/2,y,-.18),(x+5.1,.13,.35),'804836')
        k.box(f'lip.{j}',((x-3)/2,y,-.07),(x+5.12,.148,.055),'E6B376')
        for i,u in enumerate([-3,0,x]):
            k.cyl(f'pile.{j}.{i}',(u,y,-.77),(.33,.33,1.64),'543730')
            k.cyl(f'cap.{j}.{i}',(u,y,.055),(.37,.37,.082),'88604A')
    k.focus('ground','shore','岸坡与水')
    k.box('water',(0,0,-.91),(30,30,.08),'398997',water=True,solid=False)
    for i in range(5):
        k.box(f'bank.{i}',(-6.1-i*1.25,.4,-.75+i*.165),(1.25,10-i*.59,1.34),'83A364' if i else 'C7B99B')
    for i in range(4):
        k.box(f'step.{i}',(-4.185-i*.37,0,-.44-i*.007),(.37,2.48,.88-i*.025),'E1CDAB')
    for i in range(14):
        y=i*.72-4.6
        if abs(y)<1.48:continue
        k.ball(f'rock.{i}',(-5.61+.19*sin(i*4),y,-.6),(.92+.4*cos(i*3),1,.93+.24*sin(i)),['768985','8B968F','ACAEA1'][i%3])
    for i,(u,v,s) in enumerate([(-7.2,2.5,1.35),(-8.5,-2,.89),(-6.1,-2,.62),(-5.9,2.7,.73),(-6.4,3.6,.55)]):
        ground=-.08+.165*int((-u-5.475)/1.25)
        place(k,f'grove.{i}',20001199 if i<2 else 20002359,(u,v,ground),s,i*1.7)
    place(k,'street.light',20002111,(-5.8,-1.66,-.08),.95,0)
    k.focus('walk','bridge','弯桥')
    # 起点沿 -Y，转到 +X。内外栏使用相同桩号，不共享弦长。
    R=3.35
    for i in range(14):
        a,b=i*pi/28,(i+1)*pi/28
        def pos(t,d,z):
            u,v=route(t*R,d,R,pi/2)
            return (1.28+u,-2.49-v,z)
        u,v,z=pos((a+b)/2,0,-.11+.003*(i%2))
        k.box(f'bend.{i}',(u,v,z),(2.08,2*(R+1.04)*sin((b-a)/2),.22),['B97E50','C68E5F'][i%2],(0,0,(a+b)/2))
        for j,d in enumerate([-.97,.97]):
            for h in [.44,.87]:
                k.beam(f'rail.{j}.{i}.{h}',pos(a,d,h),pos(b,d,h),.085,'8A4936' if h<.6 else 'DC9956')
            if i%2==0:
                k.cyl(f'boll.{j}.{i}',pos(a,d,-.25),(.17,.17,2.46),'573535')
                k.cyl(f'tip.{j}.{i}',pos(a,d,.96),(.2,.2,.12),GOLD)
    k.box('landing',(5.94,-5.89,-.12),(2.68,2.14,.24),'BF875A')
    for i in range(4):
        p=(4.68+2.42*(i//2),-5.89+(-1)**i*.96,-.27)
        k.cyl(f'end.{i}',p,(.26,.26,2.27),'704232')
        k.cyl(f'rope.{i}',(*p[:2],.71),(.29,.29,.19),'DBBB83')

def roof_profile(svg=None):
    # 只解析自绘折线坐标，不解释脚本、外链或 SVG 变换。
    import xml.etree.ElementTree as ET
    ref=svg or (ROOT/'源码/harbor/檐口参考.svg').read_bytes()
    line=ET.fromstring(ref).find(".//*[@id='section']")
    coords=[tuple(map(float,item.split(','))) for item in line.attrib['points'].split()]
    p=[(round((u-390)/100,5),round((590-v)/100,5)) for u,v in coords]
    if len(p)<3 or p[0][0]!=0 or any(b[0]<=a[0] for a,b in zip(p,p[1:])) or not all(3.35<=z<6 and 0<=u<4 for u,z in p):
        raise ValueError('剖面顺序或净空不合适')
    return p

def canopy(k,x,east):
    timber,trim,top=('79352A','D38945','206568') if east else ('EADAB8','BC8844','253F65')
    center=(x-3)/2
    k.focus('frame','frame','候船亭 · 承重')
    for j,y in enumerate([-1.79,1.79]):
        for end,u in [('left',-3),('right',x)]:
            key=f'post.{end}.{j}'
            for n,(h,z,w,c) in enumerate([(.3,.15,.62,'8A8378'),(.12,.36,.53,trim),(2.59,1.71,.33,timber),(.09,2.65,.39,trim),(.18,2.93,.52,timber),(.1,3.06,.66,trim)]):
                k.add(key+'.'+str(n),'cyl' if east and n in (2,3) else 'box',(u,y,z),(w,w,h),c,l='立柱')
            if east:
                for side in [-1,1]:
                    k.beam(key+f'.brace{side}',(u,y,2.5),(u+side*.66,y,3.09),.135,timber,lampSeat='strut')
                k.box(key+'.dou',(u,y,2.85),(.98,.5,.12),timber)
            else:
                k.box(key+'.line',(u,y+(-.174 if j==0 else .174),1.51),(.062,.04,2.13),trim)
        k.box(f'beam.{j}',(center,y,3.22),(x+4.6,.26,.24),timber,l='横梁',socket=True)
        k.box(f'band.{j}',(center,y,3.27),(x+4.63,.28,.058),trim)
        if not east:
            for i in range(int((x+3)/2)):
                if j==0 and i==2:continue
                wide=j==0 and i==1
                cx=1 if wide else -2+i*2
                points=[(cx+(1.998 if wide else .998)*cos(t*pi/12),y,2.32+.79*sin(t*pi/12)) for t in range(13)]
                k.strip(f'arch.{j}.{i}',points,.165,timber,lampSeat='strut')
                k.strip(f'arch.gilt.{j}.{i}',[(u,v+(-1)**j*-.081,z) for u,v,z in points],.043,GOLD)
                if i:k.box(f'iron.{j}.{i}',(cx-(2 if wide else 1),y,1.22),(.11,.11,2.44),INK)
    for end,u in [('left',-3),('right',x)]:
        k.box('cross.'+end,(u,0,3.17),(.24,4.45,.24),timber,l='横梁',socket=True)
        place(k,'pendant.'+end,LAMPS[0 if east else 1],(u,-1.09,3.05),.69 if east else .45,host='cross.'+end,local=[0,-1.09/4.45,-.5],l='挂灯')
    k.focus('roof','shell','飞檐' if east else '铜肋穹廊',False)
    if east:
        profile_yz=roof_profile()
    else:
        profile_yz=[(2.31*sin(i*pi/16),3.36+1.76*cos(i*pi/16)) for i in range(9)]
    for side in [-1,1]:
        for j,((y,z),(v,w)) in enumerate(zip(profile_yz,profile_yz[1:])):
            tilt=side*atan2(w-z,v-y)
            for b in range(int((x+3)/2)+1):
                u=-3+2*b
                k.box(f'tile.{side}.{j}.{b}',(u,side*(y+v)*.5,(z+w)*.5),(2,hypot(w-z,v-y)+.025,.14),top,(tilt,0,0),lampSeat='panel')
        for i in range(round((x+5)* (3 if east else 1))+1):
            u=-4+i/(3 if east else 1)
            points=[(u,side*y,z+.095) for y,z in profile_yz]
            k.strip(f'rib.{side}.{i}',points,.062 if east else .085,'408987' if east else 'BD914F',detail='ribs')
        y,z=profile_yz[-1]
        k.box(f'fascia.{side}',(center,side*y,z-.126),(x+5.13,.14,.22),timber)
        k.box(f'gilt.{side}',(center,side*y,z-.045),(x+5.2,.163,.055),GOLD)
        for end,u,sign in [('l',-4,-1),('r',x+1,1)]:
            k.strip(f'gable.{end}.{side}',[(u,side*y,z) for y,z in profile_yz],.19,trim)
            if east:
                k.strip(f'wing.{end}.{side}',[(u-sign*.8,side*2.94,3.61),(u,side*2.96,3.78),(u+sign*.44,side*3.08,4.12),(u+sign*.54,side*3.14,4.39)],.151,'235456')
                k.ball(f'bell.{end}.{side}',(u,side*2.93,3.14),(.19,.19,.27),GOLD)
                k.cyl(f'cord.{end}.{side}',(u,side*2.93,3.32),(.03,.03,.32),RED)
    high=profile_yz[0][1]
    k.box('ridge',(center,0,high+.08),(x+5.36,.24,.22),trim)
    for end,u,sign in [('l',-4,-1),('r',x+1,1)]:
        k.cyl('spire.'+end,(u,0,high+.28),(.14,.14,.63),INK)
        k.ball('pearl.'+end,(u,0,high+.55),(.285,.285,.32),GOLD)
        if east:k.beam('horn.'+end,(u,0,high+.09),(u+.46*sign,0,high+.55),.165,trim)
        else:
            for d in range(1,12):
                a=pi*d/12
                k.beam(f'fan.{end}.{d}',(u,0,3.39),(u,2.31*cos(a),3.36+1.76*sin(a)),.049,GOLD)
            k.box('lintel.'+end,(u,0,3.36),(.18,4.71,.17),INK)


def fixtures(k,x,east):
    # 真孔窗，跨窗不补暗面。嵌进挡风墙的内外两圈窗框。
    k.focus('room','screen','临水望窗')
    for j,(u,z,w,h) in enumerate([(-2.44,1.49,.56,2.98),(.44,1.49,.56,2.98),(-1,.46,2.32,.92),(-1,2.78,2.32,.4)]):
        k.box(f'wall.{j}',(u,1.82,z),(w,.19,h),STONE)
    for side,y in enumerate([1.685,1.955]):
        for j,u in enumerate([-2.16,.16]):
            k.box(f'jamb.{side}.{j}',(u,y,1.75),(.09,.09,1.78),INK)
        for j,z in enumerate([.92,2.58]):
            k.box(f'sill.{side}.{j}',(-1,y,z),(2.48,.17,.105),'9B5336')
    k.focus('room','waiting','候船椅')
    place(k,'seat',20001699,(-1,1.13,0),.94,pi,manual=True)
    place(k,'cargo',20002780,(-2.65,1.02,0),.62,l='木桶')
    place(k,'case',20002273,(x-.91,1.17,0),.69,.16,l='行李箱')
    k.focus('sign','dial','潮汐钟',False)
    for j,(r,y,c) in enumerate([(.64,-2.07,INK),(.565,-2.16,GOLD),(.49,-2.22,'FBEAC1')]):
        k.cyl(f'dial.{j}',(-.98,y,3.08),(2*r,2*r,.12),c,(pi/2,0,0))
    for i in range(12):
        a=i*pi/6
        k.box(f'hour.{i}',(-.98+.406*sin(a),-2.29,3.08+.406*cos(a)),(.045,.035,.111 if i%3==0 else .06),INK,(0,a,0))
    for j,(u,h) in enumerate([(.25,.21),(-.19,.1)]):
        k.beam(f'hand.{j}',(-.98,-2.326,3.08),(-.98+u,-2.326,3.08+h),.052,RED)
    k.ball('axis',(-.98,-2.36,3.08),(.123,.08,.123),GOLD)
    for row in k.parts.values():
        if row['o']=='dial':row['m'][11]-=.32;row['m'][7]-=.61
    for j,u in enumerate([-1.27,-.69]):k.cyl(f'hook.{j}',(u,-2.68,3.36),(.046,.046,.37),GOLD)
    if not east:
        for j,u in enumerate([-1.27,-.69]):k.beam(f'link.{j}',(u,-2.68,3.51),(u,-1.79,3.31),.073,GOLD)
    k.focus('sign','flag','乘船指引',False)
    k.cyl('staff',(-2.32,-2.21,1.18),(.084,.084,2.36),INK)
    k.ball('finial',(-2.32,-2.21,2.39),(.17,.17,.21),GOLD)
    k.box('banner',(-2.32,-2.21,1.63),(.86,.115,.59),RED)
    k.box('arrow',(-2.32,-2.286,1.63),(.49,.042,.07),STONE)
    for j,t in enumerate([1,-1]):
        k.beam('chev.'+str(j),(-2.06,-2.29,1.63),(-2.24,-2.29,1.63+.16*t),.074,STONE)

def rack():
    k=Kit('news')
    k.focus('rack','shelf','斜顶书报架')
    for i,x in enumerate([-.86,.86]):
        k.box(f'edge{i}',(x,0,1.085),(.1,.64,2.17),INK)
        for j in range(2):k.cyl(f'foot{i}{j}',(x,.23*(-1)**j,-.06),(.14,.14,.12),GOLD)
    for j in range(3):
        for i in range(6):
            k.box(f'board{j}.{i}',(-.675+.27*i,0,.18+.59*j),(.27,.59,.08),'A75938')
        k.box(f'silver{j}',(0,-.296,.267+.59*j),(1.62,.032,.039),'CCD8DB',lock=['color'])
        for i in range(4):
            k.box(f'book{j}.{i}',(-.57+.38*i,.042,.45+.59*j),(.33,.11,.47),[RED,STONE,'337D76',GOLD][(i+j)%4],(-.21,0,0))
    for i in range(5):
        k.box(f'hood{i}',(-.8+.4*i,0,2.27),(.4,1,.114),'32726E',(.21,0,0))
    return k.parts

@lru_cache(None)
def recipe(style='wood',n=3):
    if style=='rack':return rack()
    if style not in ('wood','stone') or type(n)!=int or n not in (3,4,5):raise ValueError('未知结构或开间')
    k=Kit(style)
    x=-3+2*n
    platform(k,x)
    vista(k)
    canopy(k,x,style=='wood')
    fixtures(k,x,style=='wood')
    if style=='wood':refine(k,x)
    return k.parts

def initial(style='wood'):
    return dict(style=style,n=3,paint={},locks={},placed={},compact=False,keep=[],accent=False,block=False)

def hanging_face(host):
    """以承重类别和实际箱体轴选择下表面。不同于横梁，斜撑的长度沿局部 Z。"""
    if host.get('k')!='box':return
    basis=world(host)[:3,:3];size=np.linalg.norm(basis,axis=0)
    if min(size)<1e-6:return
    axes=basis/size
    if not np.allclose(axes.T@axes,np.eye(3),atol=2e-6):return
    if host.get('socket'):axis=2
    elif host.get('lampSeat')=='panel' and size[2]<min(size[:2]):
        axis=2
    elif host.get('lampSeat')=='strut' and size[2]>max(size[:2]):
        axis=int(np.argmax(abs(axes[2,:2])))
    else:return
    z=axes[2,axis]
    if abs(z)<.5 or (not host.get('socket') and abs(z)>.999999):return
    sign=-1 if z>0 else 1
    return dict(axis=axis,side=sign*.5,normal=(sign*axes[:,axis]).tolist())

def lamp_fit(basis,u,face,offsets,top,triangles):
    """将实测灯顶垂直嵌到最浅点刚好接触。核对最高点和入梁部分的全部切边。"""
    axis=face['axis'];normal=-np.asarray(face['normal'])
    size=np.linalg.norm(basis,axis=0)
    depth=offsets@normal
    embed=max(0.,-float(depth[top].min())/normal[2])
    depth=depth+normal[2]*embed
    spare=float(size[axis]-depth.max())
    if spare<.005:raise ValueError('斜面太薄，灯顶余量不足 5 毫米')
    local=(offsets+[0,0,embed])@(basis/size)
    contact=local[depth>=-1e-9]
    # 长杆的上端可能在梁内，下端在梁外，交点仍须落在这块面的边界内。
    edges=np.asarray(triangles).reshape(-1,3)
    a=edges.ravel();b=np.roll(edges,-1,axis=1).ravel()
    cross=(depth[a]>0)!=(depth[b]>0)
    a,b=a[cross],b[cross]
    if len(a):
        cuts=local[a]+(local[b]-local[a])*(depth[a]/(depth[a]-depth[b]))[:,None]
        contact=np.vstack((contact,cuts))
    sides=[i for i in range(3) if i!=axis]
    margin=float((size*.5-abs(contact+size*u))[:,sides].min())
    if margin<.001:raise ValueError('挂点太靠边，灯顶会露出侧面')
    return dict(embed_m=round(float(embed),9),spare_m=round(spare,9),edge_m=round(margin,9))

def _clips_box(triangle):
    """在单位箱的六个半空间内裁切灯面。相切不判为穿入。"""
    poly=list(triangle)
    for j in range(3):
        for sign in (-1,1):
            out=[]
            for a,b in zip(poly[-1:]+poly[:-1],poly):
                da,db=sign*a[j]-.49999,sign*b[j]-.49999
                if (da<0)!=(db<0):out.append(a+(b-a)*da/(da-db))
                if db<0:out.append(b)
            if not out:return False
            poly=out
    return True

def check_nearby(lamp,rows):
    a=asset(lamp['a'])
    p=tx(np.array(a['v']).reshape(-1,3),world(lamp))
    lo=p.min(0);hi=p.max(0)
    index=np.asarray(a['tri']).reshape(-1,3)
    for key,obj in rows.items():
        if obj['k']!='box' or key==lamp['host']:continue
        m=world(obj);center=m[:3,3];radius=abs(m[:3,:3]).sum(1)*.5
        if np.any((center-radius>=hi)|(center+radius<=lo)):continue
        v=tx(p,np.linalg.inv(m))
        if np.any((v.min(0)>=.5)|(v.max(0)<=-.5)):continue
        faces=v[index]
        mask=((faces.min(1)<.5)&(faces.max(1)>-.5)).all(1)
        if any(_clips_box(tri) for tri in faces[mask]):raise ValueError('灯与相邻构件相交 '+key)

def native_row(key,entry,rs):
    host=rs[entry['host']]
    u=entry['local']
    if host['k']!='box' or len(u)!=3 or max(abs(t) for t in u)>.50001:raise ValueError('落点不在承托件上')
    top=entry['code'] in LAMPS
    face=hanging_face(host) if top else None
    if top:
        if not face or abs(u[face['axis']]-face['side'])>.00001:raise ValueError('请选择横梁、斜撑或坡顶的底面')
    elif abs(u[2]-.5)>.0001 or abs(world(host)[2,2]/np.linalg.norm(world(host)[:3,2])-1)>.0001:
        raise ValueError('需要水平承托面')
    at=tx([u],world(host))[0]
    code=entry['code']
    angle=entry['angle']
    scale=entry['scale']
    if not .1<=scale<=2 or not abs(angle)<=100:raise ValueError('摆放数值越界')
    k=Kit('drop')
    k.focus('room','manual',IDS[code][0])
    if top and not host.get('socket'):
        a=asset(code);v=np.array(a['v']).reshape(-1,3)
        cap=v[:,2]>=v[:,2].max()-.002
        offsets=(v-measure(code)['anchor'])@rot(0,0,angle).T*scale
        fit=lamp_fit(world(host)[:3,:3],u,face,offsets,cap,a['tri'])
        center=at+[0,0,fit['embed_m']]
        row=place(k,key,code,center,scale,angle,host=host['i'],local=u,manual=True)
        row.update(at=clean(at),fit=fit)
        return row
    return place(k,key,code,at,scale,angle,host=host['i'],local=u,manual=True)

def build(st):
    if set(st)!=set(initial()):raise ValueError('不支持的操作')
    r=copy.deepcopy(recipe(st['style'],st['n']))
    for i,t in st['placed'].items():
        if not (i in r and r[i]['k']=='native' or i.startswith('placed.') and len(i)<60):raise ValueError('不可替换该部位')
        if r.get(i,{}).get('manual') and i=='seat':raise ValueError('手摆椅受保护')
        r[i]=native_row(i,t,r)
    for i,c in st['paint'].items():
        if i not in r or r[i]['k']=='native' or len(c)!=6 or any(x not in '0123456789ABCDEF' for x in c):raise ValueError('颜色或目标无效')
        r[i]['c']=c
    for i,v in r.items():
        if st['accent'] and v['o']=='flag' and i=='banner' and i not in st['paint']:v['c']='34797B'
        if st['block'] and v['o']=='flag':
            v['m'][3]+=1.36;v['m'][7]-=1.01;v['m'][11]+=1.095
            if i=='staff':v['m'][10]+=1.095;v['m'][11]-=.5475
    for i,lock in st['locks'].items():
        if lock not in ('all','color','position'):raise ValueError('未知保护范围')
        r[i]['lock']=[lock]
    for i in st['placed']:
        if 'fit' in r[i]:check_nearby(r[i],r)
    # 挂面是构造时的约束。保留旧工程的实物指纹和部位表。
    for obj in r.values():obj.pop('lampSeat',None)
    return r

def guard(old,new):
    for i,a in old.items():
        locks=a.get('lock',[])+(['all'] if a.get('manual') and i=='seat' else [])
        b=new.get(i)
        for item in locks:
            fields={'color':['c'],'position':['m'],'all':['m','a','k','c','o','v','f']}[item]
            if b is None or any(a.get(f)!=b.get(f) for f in fields):raise ValueError('保护冲突，保留现场 '+i)


def refine(k,x):
    k.focus('roof','brackets','檐下斗拱',False)
    for u,key,d in [(-3,'west',-1),(x,'east',1)]:
        for side in [-1,1]:
            y=side*1.79
            b=f'bracket.{key}.{side}'
            for j in range(3):
                k.box(b+f'.step{j}',(u,y+side*.14*j,2.98+.13*j),(.47+.16*j,.48+.21*j,.117),['BF713B','763324','DE9952'][j])
            k.beam(b+'.spar',(u,y,2.64),(u,y+side*.91,3.42),.135,'833628',lampSeat='strut')
            k.box(b+'.drop',(u,y+side*.245,2.42),(.13,.076,.28),GOLD,(0,0,pi/4))
            k.ball(b+'.end',(u+d,side*2.958,3.64),(.205,.21,.21),GOLD)
            for j in range(3):
                k.beam(b+f'.fin{j}',(u+d*(.71-j*.18),side*(2.65-j*.17),3.55),
                       (u+d*(1.41-j*.2),side*(3.1-j*.125),4.07-j*.18),.105,'317370')
    # 顺结构收边。保持后窗中心留空。
    k.focus('room','lattice','窗角回纹',False)
    for j,u in enumerate([-2.16,.16]):
        d=1 if not j else -1
        for side in [-1,1]:
            z=1.75+.82*side
            k.strip(f'lattice.{j}.{side}',[(u+d*a,1.67,z-side*b) for a,b in [(0,.39),(.22,.39),(.22,.22),(.39,.22),(.39,0)]],.045,'924932')
    k.focus('walk','berth','缆桩与救生圈',False)
    for j in range(16):
        k.circle(f'ring.{j}',(5.86,-6.91,.55),.436,.127,'F0D5A9' if j%4==0 else 'CB4A29',1,j*pi/8,(j+1)*pi/8)
    k.box('tie',(5.89,-6.85,.675),(2.42,.095,.092),'59382D')
    for i in range(2):k.cyl(f'knot.{i}',(5.69+i*.34,-6.91,.815),(.048,.048,.32),'DDC491')


import os
def write(p,b):
    safe(p,new=True);p.parent.mkdir(exist_ok=True,parents=True)
    with p.open('xb') as f:
        f.write(b if isinstance(b,bytes) else serialize(b));f.flush();os.fsync(f.fileno())


def vista(k):
    # 背窗借景。剪影始终是实体，水线到船底按同一高度算。
    k.focus('vista','islet','远岸',False)
    for j,(x,y,w,h) in enumerate([(-8,13,7,4),(-5.9,13,4.7,5.6),(-3.9,13.3,4,3.6),(3,13,5,3.1),(6.1,13,6,4.9),(9,13,5,3.2)]):
        k.ball(f'cliff.{j}',(x,y,-1.7),(w,w*.64,h*1.8),['84AAA0','688F8F','94B1A3'][j%3],(0,.13*(-1)**j,0))
        k.ball(f'ledge.{j}',(x,y-.4,-.84),(w*1.27,w*.94,.58),'667F74')
    k.focus('vista','sail','远帆',False)
    k.box('boat.hull',(-.15,9.1,-.49),(3.04,.86,.46),'6A3224')
    k.box('boat.trim',(-.15,9.1,-.23),(3.2,.92,.1),GOLD)
    for i,d in enumerate([-1,1]):
        k.beam(f'boat.end.{i}',(-.15+1.38*d,9.1,-.5),(-.15+1.92*d,9.1,-.035),.37,'7D402E',h=.82)
    k.cyl('mast',(-.88,9.1,1.56),(.092,.092,3.68),'613623')
    for j in range(8):
        z=.27+j*.36;w=1.27+.63*sin((j+1)*.41)-.055*j
        k.box(f'sail.{j}',(-.86+w*.5,9.06-.12*sin(j*.42),z),(w,.103,.37),'DA6033' if j<6 else 'EC8F43')
        k.box(f'batten.{j}',(-.86+w*.5,8.99-.12*sin(j*.42),z-.169),(w+.12,.068,.044),'91442E')
    k.box('pennant',(-1.24,9.1,3.24),(.75,.09,.27),'AE3524')
    k.beam('line',(-.86,9.1,3.04),(1.6,9.1,-.15),.033,'6B4E24')

