"""真开槽的桌椅。米制，+Z 朝上，正面在 -Y。
2026-12-26 主对话接入透榫斜背椅与斜撑站桌。斜撑几何据 Joseph Paul 的公共领域 standesk 改写。来源见上级 NOTICE.md。
"""
from __future__ import annotations

from dataclasses import dataclass
from itertools import product
from math import sin, cos, tan, atan, radians, degrees, isfinite
import re
import numpy as np

from . import Kit
from stage4.kit import rot, world, geometry, tx
from .wedge import right, tri

I = np.eye(3)
X,Y,Z = I
ZERO = np.zeros(3)
EPS = 1.e-10
WOOD = '634031'
WARM = '975636'
SUN = 'CC8953'
SEA = '215852'
GOLD = 'E4AB59'
JADE = '42AC9B'
PEARL = 'F4D999'


class Frame:
    """零件局部坐标。斜面、镜像的孔与插头只算一次锚点。"""
    def __init__(self, kit, p=ZERO, axes=I):
        self.k, self.p, self.A = kit, np.asarray(p, float), np.asarray(axes, float)

    def point(self, p):
        return self.p + self.A @ np.asarray(p,float)

    def frame(self, p, axes=I):
        return Frame(self.k, self.point(p), self.A @ axes)

    def box(self, key, p, dims, color, axes=I, **flags):
        r = self.k.box(key,self.point(p),dims,color,**flags)
        m = np.eye(4)
        m[:3,:3] = (self.A @ axes) * np.asarray(dims,float)
        m[:3,3] = self.point(p)
        if not np.isfinite(m).all() or np.linalg.det(m[:3,:3])<=0:
            raise ValueError('盒体坐标系无效 '+key)
        r['m'] = m.ravel().tolist()
        return r

    def corner(self, name, o, a, b, h, color):
        return right(self.k,name,self.point(o),self.A@a,self.A@b,h,color)

    def triangle(self, name, a,b,c, thick, color):
        return tri(self.k,name,self.point(a),self.point(b),self.point(c),thick,color)


@dataclass(frozen=True)
class Slot:
    """孔的轴向、横向偏移、中高、净宽、净高和绕通孔轴的倾角。"""
    key: str
    axis: int
    u: float
    z: float
    width: float
    height: float
    tilt: float = 0.  # 弧度

    @property
    def cross(self):
        return 1-self.axis

    @property
    def center(self):
        return I[self.cross]*self.u + Z*self.z

    @property
    def basis(self):
        return rot(self.tilt,0,0) if self.axis==0 else rot(0,-self.tilt,0)

    @property
    def corners(self):
        b=self.basis
        return np.array([self.center+b[:,self.cross]*(i*self.width/2)+b[:,2]*(j*self.height/2)
                         for i,j in ((-1,-1),(-1,1),(1,1),(1,-1))])

    def space(self, depth):
        d = np.empty(3)
        d[self.axis],d[self.cross],d[2] = depth,self.width,self.height
        return d

    def cutter(self, depth):
        poly=self.corners
        lo,hi=poly.min(0),poly.max(0)
        lo[self.axis],hi[self.axis]=-depth/2,depth/2
        return lo,hi


def _remove(boxes, c0,c1, order):
    """对方盒做正交差。仅切实际相交的局部，不产生隐形覆盖物。"""
    out=[]
    for low,high in boxes:
        a,b=np.maximum(low,c0),np.minimum(high,c1)
        if min(b-a) <= EPS:
            out.append((low,high))
            continue
        lo,hi=low.copy(),high.copy()
        for i in order:
            if a[i]>lo[i]+EPS:
                end=hi.copy()
                end[i]=a[i]
                out.append((lo.copy(),end))
                lo[i]=a[i]
            if b[i]<hi[i]-EPS:
                start=lo.copy()
                start[i]=b[i]
                out.append((start,hi.copy()))
                hi[i]=b[i]
    return out


def post(f, key, dims, slots, color, method='layers'):
    """整块木料按槽分层。可在两面开不同高度的孔，同一孔可倾斜。"""
    d=np.asarray(dims,float)
    if d.shape!=(3,) or min(d)<=0 or not np.isfinite(d).all():
        raise ValueError('木料尺寸无效 '+key)
    boxes=[(-d/2, d/2)]
    ids=set()
    prior=[]
    # 一列直槽共用两根通长侧条，每多一个槽只增加一道横档。
    # 若中途换面或偏心，改用高度分层，避免把无关木料也切碎。
    slots=list(slots)
    column=(len(slots)>1 and all(abs(s.tilt)<EPS for s in slots)
            and len({(s.axis,s.u,s.width) for s in slots})==1)
    for s in sorted(slots,key=lambda q:q.z):
        if (s.axis not in (0,1) or s.key in ids or not np.isfinite([s.width,s.height,s.u,s.z,s.tilt]).all()
                or min(s.width,s.height)<.003 or abs(s.tilt)>radians(45)):
            raise ValueError('槽尺寸、角度或编号不合适 '+key+'.'+s.key)
        ids.add(s.key)
        i=s.cross
        low,high=s.cutter(d[s.axis])
        if min(*(low+d/2)[[i,2]], *(d/2-high)[[i,2]])<.0015-EPS:
            raise ValueError('槽外至少留 1.5 mm 木料 '+key+'.'+s.key)
        if any(min(np.minimum(high,b)-np.maximum(low,a))>-.0015+EPS for a,b in prior):
            raise ValueError('槽间余量不到 1.5 mm '+key+'.'+s.key)
        prior.append((low,high))
        order=(2,i) if method=='layers' and not column else (i,2)
        boxes=_remove(boxes,low,high,order)
        if abs(s.tilt)>EPS:
            # 倾斜矩形在外接框上各触一边，四角恰好是四块直角厚板。
            poly=s.corners
            for j,(a,b) in enumerate(product([low[i],high[i]],[low[2],high[2]])):
                o=I[i]*a+Z*b
                u=poly[np.argmin(abs(poly[:,i]-a))]-o
                v=poly[np.argmin(abs(poly[:,2]-b))]-o
                if min(np.linalg.norm(u),np.linalg.norm(v))<1.e-6:
                    raise ValueError('斜槽有小于 0.001 mm 的余边，请回正或加大斜度')
                f.corner(f'{key}.slope.{s.key}.{j}',o,u,v,d[s.axis],color)
    for ix,(a,b) in enumerate(boxes):
        if min(b-a) <= 1.e-6:
            raise ValueError('分片余量太小 '+key)
        f.box(f'{key}.wood.{ix:02d}',(a+b)/2,b-a,color)


def peg(f,key,dims,slot,side,extra,color):
    """榫从肩线到外露端头，槽宽高与方向由同一个 Slot 给出。"""
    a=slot.axis
    length=dims[a]+extra
    return f.box(key,slot.center+side*(extra/2)*I[a],slot.space(length),color,slot.basis)


def _local_points(row,pts):
    m=world(row)
    return (np.asarray(pts,dtype=float)-m[:3,3]) @ np.linalg.inv(m[:3,:3]).T


def _contains(row,pts):
    p=_local_points(row,pts)
    if row['k']=='box':
        return (np.abs(p)<=.5+1.e-9).all(-1)
    x,y,z=p.T
    return ((np.abs(x)<=.05+1.e-9)&(y<=1.e-9)&(z>=-1.e-9)&
            (-y/2.7+z/1.3<=1+1.e-9))


def _volume(row):
    return float(np.linalg.det(world(row)[:3,:3]))*(1. if row['k']=='box' else .5*.1*2.7*1.3)


def slot_sample():
    """先量 12 mm 试件。核对外接矩形四角、孔心、通孔体积和插榫。"""
    result=[]
    for angle in (15,-19,0):
        k=Kit('slot')
        f=Frame(k)
        d=np.array([.012,.18,.16])
        slot=Slot('r',0,0,0,.06,.012,radians(angle))
        post(f,'block',d,[slot],SEA)
        host=k.rows()
        volume=sum(_volume(r) for r in host)
        target=np.prod(d)-.012*.06*.012
        grid=np.mgrid[-.0885:.089:.002,-.0785:.079:.002]
        pts=np.column_stack((np.zeros(grid[0].size),grid[0].ravel(),grid[1].ravel()))
        q=pts@slot.basis
        inside=(np.abs(q[:,1])<.03)&(np.abs(q[:,2])<.006)
        solid=np.any([_contains(r,pts) for r in host],axis=0)
        tab=peg(f,'tab',d,slot,1,.01,GOLD)
        bad=int(np.sum(solid==inside)+np.sum(_contains(tab,pts)!=inside))
        if bad or abs(volume-target)>1.e-12:
            raise ValueError('小样通孔或实积错误')
        result.append(dict(tilt=angle,host_parts=len(host),section_probes=len(pts),errors=bad,
                           hole_mm3=round((np.prod(d)-volume)*1.e9,4)))
    return result

# 名义尺寸见 比较.md。两个分支的 span 都是两侧木料之间的净跨。
_COMMON=dict(method='layers',yaw=0.,origin=[0.,0.,0.],mark_x=.012,mark_color='49B6A3',mark_on=True)
_CHAIR=dict(_COMMON,form='chair',span=.4318,depth=.4064,seat=.4445,back=.5715,
            lean=6.,rake=5.,apron=.0889,post_w=.0254,post_d=.04445,tip=.028575,
            board=.01905,bars=2,pitch=.127)
_DESK=dict(_COMMON,form='desk',span=1.12,depth=.80,deck=1.10,board=.012,
           stand=.18,overhang=.2,rest=.240,tilt=15.,yaw=-9.,mark_x=-.084,mark_color='7BC9C2')
CASES=dict(main=dict(_CHAIR),edit=dict(_CHAIR,span=.5518),transfer=dict(_DESK),
           base=dict(_CHAIR,method='crosscut'))
TITLES=dict(main='双档斜背椅',edit='加宽十二厘米',transfer='插销斜撑站桌',base='同形逐孔切分')
for _case in CASES.values():
    _case['origin']=list(_case['origin'])


def _range(name,x,lo,hi):
    if type(x) not in (int,float) or not isfinite(x) or not lo-1e-10<=x<=hi+1e-10:
        raise ValueError(f'{name} 需要在 {lo:.6g} 至 {hi:.6g} 之间')


def _parse(params):
    if not isinstance(params,dict) or params.get('form') not in ('desk','chair'):
        raise ValueError('form 需要是 chair 或 desk')
    chair=params['form']=='chair'
    p=(_CHAIR if chair else dict(_DESK,brace_from='L')).copy()
    unknown=set(params)-set(p)
    if unknown:
        raise ValueError('未知尺寸 '+str(sorted(unknown)))
    p.update(params)
    if p['method'] not in ('crosscut','layers'):
        raise ValueError('method 需要是 layers 或 crosscut')
    _range('yaw',p['yaw'],-360,360)
    if not isinstance(p['origin'],(list,tuple)) or len(p['origin'])!=3:
        raise ValueError('origin 需要三个数')
    for o in p['origin']:
        _range('origin',o,-30,30)
    if type(p['mark_on']) is not bool or not isinstance(p['mark_color'],str) or not re.fullmatch('[0-9a-fA-F]{6}',p['mark_color']):
        raise ValueError('嵌饰需布尔开关和六位十六进制颜色')
    if chair:
        for k,lo,hi in (('span',.29,.85),('depth',.28,.68),('seat',.32,.68),('back',.32,.80),
                        ('lean',1.,18.),('rake',1.,14.),('apron',.065,.107),
                        ('post_w',.021,.05),('post_d',.037,.066),('board',.014,.027),
                        ('pitch',.09,.22)):
            _range(k,p[k],lo,hi)
        _range('tip',p['tip'],.022,p['post_d']-.004)
        if type(p['bars']) is not int or not 1<=p['bars']<=5:
            raise ValueError('背档数量必须是 1 至 5 的整数')
        if p['bars']>1 and p['pitch']-p['apron']<.015-EPS:
            raise ValueError('两道横档至少留 15 mm 透缝')
        if (p['back']/cos(radians(p['lean']))-.12065-(p['bars']-1)*p['pitch']
            -p['apron']/2 < .105):
            raise ValueError('下档太低，减少横档或加高靠背，保留 105 mm 空档')
        if p['board']>p['tip']*cos(radians(p['lean']))-.001:
            raise ValueError('背档比柱身厚，请加厚柱头或减薄座板')
    else:
        for k,lo,hi in (('span',.62,2.1),('depth',.48,1.2),('deck',.63,1.48),
                        ('board',.010,.018),('rest',.182,.45),('tilt',-25.,30.),
                        ('stand',.15,.26),('overhang',.08,.36)):
            _range(k,p[k],lo,hi)
        if p['brace_from'] not in ('L','R'):
            raise ValueError('后斜撑低端 brace_from 要选 L 或 R')
        if p['depth']-2*p['stand']-p['overhang']<.075-EPS:
            raise ValueError('两根侧立板间至少留 75 mm，增加桌深或减小前悬')
        if 0<abs(p['tilt'])<.1:
            raise ValueError('脚踏角度请用 0 或至少 0.1°，避免极小碎边')
    _range('mark_x',p['mark_x'],-p['span']/2+.108,p['span']/2-.108)
    return p


def _badge(f,p):
    """锚点在宿主正面，偏移量以米计，不随跨度缩放。"""
    if not p['mark_on']:
        return
    f.k.focus('detail','inlay','手调铜嵌花',False)
    a=f.frame([p['mark_x'],0,0])
    slope=rot(0,radians(45),0)
    for key,edge,t,dep,color in (('rim',.036,.0035,0,GOLD),('jade',.024,.003,.0035,p['mark_color']),
                                 ('seed',.009,.0025,.0065,PEARL)):
        a.box('mark.'+key,(0,-dep-t/2,0),(edge,t,edge),color,slope,manual=True,lock=True)
    for i,s in (('L',-1),('R',1)):
        a.box('mark.line.'+i,(s*.063,-.0018,0),(.057,.0036,.0045),GOLD,manual=True,lock=True)
        a.box('mark.tip.'+i,(s*.100,-.0018,0),(.007,.0036,.007),GOLD,slope,manual=True,lock=True)


def _foot(f,name,x,outer,sgn,h,depth,tip,off,style,width):
    """前后腿沿侧面拉厚，窄端和粗端都水平。sgn=+1 指后脚。"""
    p=np.array([x,outer,h])
    q=p-sgn*depth*Y
    r=np.array([x,outer+sgn*off,0.])
    t=r-sgn*tip*Y
    if style=='layers' and tip-off>=.0015:
        inner=tip-off
        f.box(name+'.core',(x,outer-sgn*inner/2,h/2),(width,inner,h),WOOD)
        if off>EPS:
            f.corner(name+'.toe',r-sgn*off*Y,sgn*off*Y,h*Z,width,WOOD)
        f.corner(name+'.taper',t+h*Z,-sgn*(depth-inner)*Y,-h*Z,width,WOOD)
    else:
        f.triangle(name+'.shoulder',p,q,r,width,WOOD)
        f.triangle(name+'.taper',q,r,t,width,WOOD)


def _chair(f,p):
    k=f.k
    w,d,h=p['span'],p['depth'],p['seat']
    t,U,D,A=p['board'],p['post_w'],p['post_d'],p['apron']
    tip,H=p['tip'],p['back']
    ankle=h-t-A
    lean=radians(p['lean'])
    rake=tan(radians(p['rake']))*ankle
    over=.014
    xf=(w+U)/2
    yf=(d+D)/2
    zc=ankle+A/2
    method=p['method']
    slots=[Slot('rail',0,0,.205*A,t/2,.29*A),Slot('side',1,0,-.205*A,t/2,.29*A)]
    dims=(U,D,A)
    for side,sx in (('L',-1),('R',1)):
        x=sx*xf
        for tag,sy in (('F',-1),('B',1)):
            prefix='leg.'+tag+side
            k.focus('feet',prefix,('前脚' if sy<0 else '后脚')+('左' if sx<0 else '右'))
            y=sy*yf
            _foot(f,prefix+'.lower',x,y+sy*D/2,sy,ankle,D,tip,rake if sy>0 else 0.,method,U)
            seat=f.frame((x,y,zc))
            post(seat,prefix+'.head',dims,slots,WOOD,method)
            for slot,sg in zip(slots,(sx,sy)):
                k.focus('rails','rim.'+(tag if slot.axis==0 else side),'围板 · 错高明榫')
                peg(seat,'pin.'+tag+side+'.'+slot.key,dims,slot,sg,.004,GOLD)
        k.focus('rails','rim.'+side,'侧围板')
        f.box('rim.'+side,(x,0,zc),(t,d,A),WARM)
    for tag,sy in (('F',-1),('B',1)):
        k.focus('rails','rim.'+tag,'前围板' if sy<0 else '后围板')
        f.box('rim.'+tag,(0,sy*yf,zc),(w,t,A),WARM)
    k.focus('rails','rim.F','前围板 · 铜线')
    f.box('rim.F.line',(0,-yf-t/2-.0015,zc-A*.29),(w-.026,.003,.005),GOLD)
    k.focus('seat','board','缺口座板 · 前缘削角')
    seat_width=w+2*U+2*over
    front=-d/2-D-over
    bevel=.004
    f.box('board.main',(0,(front+bevel+d/2)/2,h-t/2),(seat_width,d/2-front-bevel,t),SUN)
    f.box('board.rear',(0,yf,h-t/2),(w,D,t),SUN)
    f.box('board.lip',(0,front+bevel/2,h-t/2),(seat_width,bevel,t-2*bevel),SUN)
    f.corner('board.upper',(0,front+bevel,h-bevel),-bevel*Y,bevel*Z,seat_width,SUN)
    f.corner('board.lower',(0,front+bevel,h-t+bevel),-bevel*Y,-bevel*Z,seat_width,SUN)
    # 背柱后缘倾斜，座下围板至座上立柱之间补满，两侧座板留出柱位。
    length=H/cos(lean)
    thick=tip*cos(lean)
    cap=tip*sin(lean)
    y0=yf+D/2-tip/2
    spine=f.frame((0,y0,h),rot(-lean,0,0))
    levels=[length-.12065-j*p['pitch'] for j in range(p['bars'])]
    holes=[Slot(f'b{j}',0,0,v-length/2,t/2,A*.60) for j,v in enumerate(levels)]
    upright=(U,thick,length-cap)
    for tag,sx in (('L',-1),('R',1)):
        x=xf*sx
        name='back.'+tag
        k.focus('back',name,'左背柱' if sx<0 else '右背柱')
        f.box(name+'.sill',(x,yf,h-t/2),(U,D,t),WOOD)
        a=spine.frame((x,0,length/2))
        post(a,name+'.post',upright,holes,WOOD,method)
        spine.corner(name+'.low',(x,-thick/2,cap/2),thick*Y,-cap*Z,U,WOOD)
        spine.corner(name+'.high',(x,thick/2,length-cap/2),-thick*Y,cap*Z,U,WOOD)
        front_y=y0-tip/2
        f.triangle(name+'.taper',(x,yf-D/2,h),(x,front_y,h),(x,front_y+tan(lean)*H,h+H),U,WOOD)
        for j,slot in enumerate(holes):
            k.focus('back',f'slat.{j}','背档 · 透榫')
            peg(a,f'slat.{j}.pin.'+tag,upright,slot,sx,.004,GOLD)
    for j,v in enumerate(levels):
        k.focus('back',f'slat.{j}',f'第 {j+1} 根背档')
        spine.box(f'slat.{j}',(0,0,v),(w,t,A),SEA if j==0 else WARM)
    _badge(spine.frame((0,-t/2,levels[0])),p)


def _brace(f,w,h,t,y,cut,method,sense=1):
    """转写 Joseph Paul 的 standesk 0.1.5 cross 端部几何（公有领域）。
    本作加上沿长边法向的矩形拆法，使左右端面竖直、斜面连续。
    """
    c=np.array([-sense*w/2,y,0.])
    u=np.array([sense*w,0.,h-cut])
    v=Z*cut
    if method=='crosscut':
        f.triangle('brace.bottom',c,c+u,c+v,t,SEA)
        f.triangle('brace.top',c+v,c+u,c+u+v,t,SEA)
        return
    r=(u@v)/(u@u)
    if not 0.<r<1.:
        raise ValueError('斜撑端高超出净跨')
    edge=v-u*r
    axis=u/np.linalg.norm(u)
    basis=np.column_stack([axis,sense*Y,edge/np.linalg.norm(edge)])
    f.box('brace.core',c+(u+v)/2,(np.linalg.norm(u)*(1-r),t,np.linalg.norm(edge)),SEA,basis)
    f.corner('brace.heel',c+u*r,-u*r,edge,t,SEA)
    f.corner('brace.head',c+v+u*(1-r),u*r,-edge,t,SEA)


def _keyed(f,name,t,slot,side,method,color):
    """榫头自身再开孔。片厚方向穿楔，宽边贴侧板外面，厚端朝上。"""
    normal,a=(Z,Y) if slot.width>=slot.height else (-Y,Z)
    axes=slot.basis @ np.column_stack([normal,X,a])
    length=.045
    face=max(slot.width,slot.height)
    l=t*1.2
    block=f.frame(slot.center+side*(length-t)/2*X,axes)
    slit=Slot('key',0,side*(t+l/2-length/2),0.,l,t)
    post(block,name+'.tongue',(t,length,face),[slit],color,method)
    # 越过侧面后再插销，楔子的有效宽度在榫头上表面恰等于孔长。
    head=.0185
    key_h=.05
    p=slit.center+(t/2+head)*X-side*l/2*Y
    block.corner(name+'.key',p,-X*key_h,side*Y*l/(1-head/key_h),t,GOLD)


def _desk(f,p):
    k=f.k
    w,d,h,t=p['span'],p['depth'],p['deck'],p['board']
    D,front=p['stand'],p['overhang']
    method=p['method']
    H=h+3.3*t
    c=max(.14,h/7)
    yf=-d/2+front+D/2
    yr=(d-D)/2
    angle=radians(p['tilt'])
    R=rot(angle,0,0)
    rest=np.array([0.,yf-.065,p['rest']])+R@np.array([0.,.065,t/2])
    cap=Slot('top',0,0,h+t/2-H/2,.06,t)
    foot=Slot('rest',0,rest[1]-yf,rest[2]-H/2,.06,t,angle)
    support=Slot('apron',0,0.,h-.055-H/2,t,.06)
    for side,sx in (('L',-1),('R',1)):
        x=sx*(w+t)/2
        end=c/2 if side==p['brace_from'] else h-c/2
        brace=Slot('brace',0,t/2,end-H/2,t,.06)
        name='stand.'+side
        k.focus('supports',name,'左脚板' if sx<0 else '右脚板')
        # 侧立板贯到底，接缝两边补底板，避免孔跨过两个独立块。
        f.box(name+'.toe',(x,-d/2+front/2,.10),(t,front,.20),SEA)
        f.box(name+'.bridge',(x,(yf+yr)/2,.10),(t,yr-yf-D,.20),SEA)
        for code,y,holes in (('F',yf,[cap,foot,support]),('B',yr,[cap,brace])):
            parent=f.frame((x,y,H/2))
            k.focus('supports',name,'前立板与脚踏斜孔' if code=='F' else '后立板与斜撑榫孔')
            post(parent,name+'.'+code,(t,D,H),holes,SEA,method)
            for slot in holes:
                k.focus('fasteners',slot.key,'穿榫与楔销')
                _keyed(parent,'tab.'+side+code+'.'+slot.key,t,slot,sx,method,
                       {'top':SUN,'rest':WARM,'brace':SEA,'apron':WOOD}[slot.key])
    k.focus('deck','top','工作面')
    f.box('top',(0,0,h+t/2),(w,d,t),SUN)
    k.focus('supports','apron','板下面撑')
    f.box('apron',(0,yf,h-.055),(w,t,.110),WOOD)
    k.focus('supports','rest','斜脚踏')
    f.box('rest',rest,(w,.13,t),WARM,R)
    k.focus('supports','brace','单斜撑 · 两头垂直截齐')
    _brace(f,w,h,t,yr+t/2,c,method,1 if p['brace_from']=='L' else -1)
    _badge(f.frame((0,yf-t/2,h-.055)),p)


def build(params):
    """按参数重建，返回可序列化的图元表，不读旧稿、不写文件。"""
    p=_parse(params)
    k=Kit(p['form'])
    f=Frame(k,p['origin'],rot(0,0,radians(p['yaw'])))
    (_chair if p['form']=='chair' else _desk)(f,p)
    return k.rows()


def _unit(v):
    return v/np.linalg.norm(v)


class _Solid:
    """从实际回读矩阵取棱、面法线、支撑点和半空间。"""
    def __init__(self,row,inv):
        self.name=row['i']
        self.m=m=inv@world(row)
        if not np.isfinite(m).all() or np.linalg.det(m[:3,:3])<=0:
            raise ValueError('实物变换非法 '+self.name)
        v,_=geometry(row)
        self.v=tx(v,m)
        self.lo,self.hi=self.v.min(0),self.v.max(0)
        self.edges=self.normals=np.array([_unit(x) for x in m[:3,:3].T])
        if not np.allclose(self.edges@self.edges.T,I,atol=1.e-5):
            raise ValueError('实物混入了剪切 '+self.name)
        if row['k']=='box':
            planes=np.vstack([I,-I])
            limit=np.full(6,.5)
        elif row['k']=='mesh' and 'native_prism' in row:
            hypo=_unit(2.7*m[:3,1]+1.3*m[:3,2])
            self.edges=np.vstack([self.edges,hypo])
            self.normals=np.vstack([self.normals,_unit(np.cross(self.normals[0],hypo))])
            planes=np.array([X,-X,Y,-Z,-Y/2.7+Z/1.3])
            limit=np.array([.05,.05,0.,0.,1.])
        else:
            raise ValueError('木作只接受实盒和直角厚板 '+self.name)
        # 世界点 x 在木料中，当且仅当 n @ x <= b。
        local=np.linalg.inv(m)
        n=planes@local[:3,:3]
        lengths=np.linalg.norm(n,axis=1)
        self.n=n/lengths[:,None]
        self.b=(limit-planes@local[:3,3])/lengths

    def clips(self,points,direction):
        pts=np.atleast_2d(points)
        distance=self.b-pts@self.n.T
        delta=self.n@direction
        co=np.abs(delta)<1e-10
        visible=np.all(distance[:,co]>=-1e-9,axis=1)
        lower=np.max(distance[:,delta<-1.e-10]/delta[delta<-1.e-10],axis=1)
        upper=np.min(distance[:,delta>1.e-10]/delta[delta>1.e-10],axis=1)
        return np.where(visible,lower,np.inf),upper


def _integrity(objects,tol):
    """两件凸体的全部面法线加棱边叉积作为分离轴，查全对接触和交叠。"""
    solids=list(objects.values())
    lo=np.array([s.lo for s in solids])
    hi=np.array([s.hi for s in solids])
    joined={i:set() for i in objects}
    pen=-np.inf
    gap=0.
    contacts=0
    for i,a in enumerate(solids):
        candidates=np.where(((lo[:i]<=a.hi+tol)&(hi[:i]>=a.lo-tol)).all(axis=1))[0]
        for j in candidates:
            b=solids[j]
            cross=np.cross(a.edges[:,None,:],b.edges).reshape(-1,3)
            lens=np.linalg.norm(cross,axis=1)
            active=lens>1.e-7
            axes=np.vstack([a.normals,b.normals,cross[active]/lens[active,None]])
            ap=a.v@axes.T
            bp=b.v@axes.T
            overlap=float(min((ap.max(0)-bp.min(0)).min(),(bp.max(0)-ap.min(0)).min()))
            if overlap>tol:
                raise ValueError(f'互穿 {overlap*1000:.5f} mm，{a.name} 与 {b.name}')
            if overlap>=-tol:
                joined[a.name].add(b.name)
                joined[b.name].add(a.name)
                contacts+=1
                pen=max(pen,overlap)
                gap=max(gap,-overlap)
    todo=[next(iter(objects))]
    live=set()
    while todo:
        a=todo.pop()
        if a not in live:
            live.add(a)
            todo.extend(joined[a]-live)
    if live!=set(objects):
        raise ValueError('存在脱离主结构的件 '+','.join(sorted(set(objects)-live)[:8]))
    return dict(contact_pairs=contacts,components=1,max_contact_gap_mm=round(1000*gap,8),
                max_overlap_mm=round(1000*max(pen,0.),8))


def _points(objs):
    if not objs:
        raise ValueError('没有找到量测的实物')
    return np.vstack([r.v for r in objs])


def _partset(objs,prefix):
    result=[v for i,v in objs.items() if i==prefix or i.startswith(prefix+'.')]
    if not result:
        raise ValueError('缺少部件 '+prefix)
    return result


def _bbox(blocks,axes=I):
    points=_points(blocks)@axes
    return points.min(0),points.max(0)


def _rays(blocks,centers,direction,limit=np.inf):
    seen=np.zeros(len(centers),bool)
    for row in blocks:
        a,b=row.clips(centers,direction)
        seen |= np.minimum(b,limit)-np.maximum(a,-limit)>1.e-7
    return seen


class _Gauge:
    def __init__(self,objs,tol):
        self.o=objs
        self.tol=tol
        self.dist=0.
        self.angles=0.
        self.slots=self.probes=self.clear=0

    def measure(self,actual,desired,label):
        delta=float(np.abs(np.asarray(actual)-np.asarray(desired)).max())
        self.dist=max(delta,self.dist)
        if not np.isfinite(delta) or delta>self.tol:
            raise ValueError(f'{label} 尺寸误差 {delta*1000:.4f} mm')
        return actual

    def angle(self,actual,desired,label):
        delta=abs(actual-desired)
        self.angles=max(delta,self.angles)
        if not np.isfinite(delta) or delta>.02:
            raise ValueError(f'{label} 角度误差 {delta:.4f}°')
        return actual

    def window(self,points,normal,label,limit=np.inf):
        hits=_rays(self.o.values(),points,normal,limit)
        if hits.any():
            raise ValueError(f'{label} 被遮了 {hits.sum()} 条测线')
        self.clear+=len(points)

    def aperture(self,host,center,axis,u,v,label,plug=None):
        """拆掉榫后测穿透及孔边。随后沿原来的光线检查榫是否充实。"""
        probes=np.array([center+a*u+b*v for a,b in product((-.46,0.,.46),repeat=2)])
        if _rays(host,probes,axis).any():
            raise ValueError('抽榫后没有通孔 '+label)
        # 另取四条贴近孔内沿的光线和四条靠外光线，按原先公差约束内沿。
        inner=[center+s*(q/2-_unit(q)*self.tol) for q in (u,v) for s in (-1,1)]
        outer=[center+s*(q/2+_unit(q)*self.tol) for q in (u,v) for s in (-1,1)]
        if _rays(host,inner,axis).any() or not _rays(host,outer,axis).all():
            raise ValueError('榫口外沿误差超限 '+label)
        if plug is not None and not _rays(plug,probes,axis).all():
            raise ValueError('插回的榫头没有填满孔 '+label)
        self.slots+=1
        self.probes+=17+(9 if plug is not None else 0)

    def output(self):
        return dict(max_feature_error_mm=round(self.dist*1000,8),max_angle_error_deg=round(self.angles,8),
                    holes=self.slots,slot_rays=self.probes,opening_rays=self.clear)


def _measure_chair(p,g):
    o=g.o
    w,d,h,H=p['span'],p['depth'],p['seat'],p['back']
    U,D,A=p['post_w'],p['post_d'],p['apron']
    t,tip=p['board'],p['tip']
    L=h-t-A
    lean=radians(p['lean'])
    B=rot(-lean,0,0)
    y0=d/2+D-tip/2
    _,backnerve,up=B.T
    seat0,seat1=_bbox(_partset(o,'board'))
    g.measure(seat1[2],h,'座面高度')
    g.measure(seat1-seat0,(w+2*U+.028,d+2*D+.014,t),'座板外廓')
    for side,sx in (('L',-1),('R',1)):
        x=sx*(w+U)/2
        for end,sy in (('F',-1),('B',1)):
            tag=end+side
            group='leg.'+tag
            y=sy*(d+D)/2
            head=_partset(o,group+'.head')
            feet=_points(_partset(o,group+'.lower'))
            zmin,zmax=feet[:,2].min(),feet[:,2].max()
            g.measure([zmin,zmax],[0,L],group+' 脚底及围板下沿')
            low=feet[abs(feet[:,2]-zmin)<g.tol]
            high=feet[abs(feet[:,2]-zmax)<g.tol]
            g.measure(np.ptp(low[:,:2],axis=0),[U,tip],group+' 脚底截面')
            g.measure(np.ptp(high[:,:2],axis=0),[U,D],group+' 榫下截面')
            g.measure((high[:,:2].min(0)+high[:,:2].max(0))/2,[x,y],group+' 上端定位')
            slope=(max(sy*low[:,1])-max(sy*high[:,1]))/(zmax-zmin)
            g.angle(degrees(atan(slope)),p['rake'] if sy>0 else 0.,group+' 外撇')
            for kind,axis,across,shift,depth,sgn in (('rail',X,Y,1,U,sx),('side',Y,X,-1,D,sy)):
                plug=_partset(o,'pin.'+tag+'.'+kind)
                center=np.array([x,y,L+A/2+.205*A*shift])
                u,v=across*t/2,Z*A*.29
                g.aperture(head,center,axis,u,v,tag+'.'+kind,plug)
                a,b=_bbox(plug)
                g.measure((a+b)/2,center+.002*sgn*axis,tag+' 榫心')
                g.measure(b-a,(depth+.004)*axis+u+v,tag+' 插头尺寸')
        leg=_points(_partset(o,'back.'+side))
        top=leg[leg[:,2]>leg[:,2].max()-g.tol]
        g.measure(leg[:,2].max(),h+H,'靠背总高')
        g.measure(np.ptp(top[:,1]),tip,'柱头收分')
        g.angle(degrees(atan((top[:,1].max()-(d/2+D))/H)),p['lean'],'背柱外缘倾角')
    bottom=None
    gaps=[]
    for j in range(p['bars']):
        name=f'slat.{j}'
        bar=o[name]
        center=np.array([0,y0,h])+up*(H/cos(lean)-.12065-j*p['pitch'])
        a,b=_bbox([bar],B)
        g.measure(b-a,[w,t,A],name+' 净长和厚度')
        g.measure(B@((a+b)/2),center,name+' 中心')
        g.angle(degrees(atan(bar.m[1,2]/bar.m[2,2])),p['lean'],name+' 倾角')
        for side,sx in (('L',-1),('R',1)):
            host=_partset(o,'back.'+side+'.post')
            plug=_partset(o,name+'.pin.'+side)
            c=center+X*sx*(w+U)/2
            g.aperture(host,c,X,backnerve*t/2,up*A*.60,name+'.'+side,plug)
            lo,hi=_bbox(plug,B)
            g.measure(B@((lo+hi)/2),c+X*sx*.002,'斜背榫心')
            g.measure(hi-lo,[U+.004,t/2,A*.60],'背档榫宽与外露')
        if bottom is not None:
            gap=g.measure(bottom-b[2],p['pitch']-A,'两档之间净空')
            gaps.append(round(float(gap)*1000,5))
            lines=[center+X*w*s+up*(A/2+gap*q) for s in np.linspace(-.49,.49,11)
                   for q in (.04,.25,.5,.75,.96)]
            g.window(lines,backnerve,'背档间通缝')
        bottom=a[2]
    room=bottom-np.array([0,y0,h])@up
    lines=[np.array([u*w,y0,h])+up*(room*s) for u in np.linspace(-.49,.49,11)
           for s in (.1,.33,.67,.95)]
    g.window(lines,backnerve,'下档至座面',.07)
    return dict(seat_mm=round(float(seat1[2])*1000,6),
                back_top_mm=round(float(leg[:,2].max())*1000,6),
                back_gaps_mm=gaps,span_mm=round(float(b[0]-a[0])*1000,6),
                feet_checked=4,rail_tenons=8,back_tenons=2*p['bars'])


def _measure_desk(p,g):
    o=g.o
    w,d,h,t=p['span'],p['depth'],p['deck'],p['board']
    D,front=p['stand'],p['overhang']
    c=max(.14,h/7)
    yf=-d/2+front+D/2
    yr=(d-D)/2
    a=radians(p['tilt'])
    R=rot(a,0,0)
    foot_center=np.array([0.,yf-.065+.065*cos(a)-.5*t*sin(a),
                          p['rest']+.065*sin(a)+.5*t*cos(a)])
    b0,b1=_bbox([o['top']])
    g.measure(b0,[-w/2,-d/2,h],'桌面底')
    g.measure(b1-b0,[w,d,t],'桌面外廓')
    s=o['rest']
    g.angle(degrees(atan(s.m[2,1]/s.m[1,1])),p['tilt'],'脚踏倾角')
    g.measure(s.m[:3,3],foot_center,'脚踏转轴')
    g.measure(np.linalg.norm(s.m[:3,:3],axis=0),[w,.13,t],'脚踏板')
    brace=_points(_partset(o,'brace'))
    for side,sx in (('L',-1),('R',1)):
        leg=_partset(o,'stand.'+side)
        l0,l1=_bbox(leg)
        g.measure(l0[2],0,'侧板落地')
        g.measure(l1-l0,[t,d,h+3.3*t],'侧板外廓')
        g.measure((_points(_partset(o,'stand.'+side+'.bridge')))[:,2].max(),.2,'连脚板高')
        z0=0 if side==p['brace_from'] else h-c
        vertices=brace[abs(brace[:,0]-sx*w/2)<g.tol]
        if len(vertices)<4:
            raise ValueError('斜撑端点不足')
        g.measure(vertices.min(0),[sx*w/2,yr,z0],'斜撑端面下角')
        g.measure(vertices.max(0),[sx*w/2,yr+t,z0+c],'斜撑端面上角')
        x=sx*(w+t)/2
        for end,name,y,z,axes in (('F','top',yf,h+t/2,I),('B','top',yr,h+t/2,I),
                                  ('F','rest',foot_center[1],foot_center[2],R),
                                  ('F','apron',yf,h-.055,I),('B','brace',yr+t/2,z0+c/2,I)):
            # 沿横穿木板的方向取样，从实际分件检验孔和榫头各自的边界。
            normal,longside=(axes[:,2],axes[:,1]) if name in ('top','rest') else (-Y,Z)
            ctr=np.array([x,y,z])
            lab='tab.'+side+end+'.'+name
            host=_partset(o,'stand.'+side+'.'+end)
            tail=_partset(o,lab+'.tongue')
            g.aperture(host,ctr,X,normal*t,longside*.06,lab,tail)
            basis=np.column_stack([normal,X,longside])
            lo,hi=_bbox(tail,basis)
            g.measure(hi-lo,[t,.045,.06],'桌榫宽高')
            g.measure(basis@((lo+hi)/2),ctr+X*sx*(.045-t)/2,'桌榫位置')
            key_ctr=ctr+X*sx*(t/2+.60*t)
            g.aperture(tail,key_ctr,normal,X*1.2*t,longside*t,lab+' 销孔')
            key=o[lab+'.key']
            # 楔销通过截面逐渐变细，验证两面都有伸出且接住内侧孔边。
            p0,p1=_bbox([key],basis)
            k=key_ctr@basis
            g.measure([p0[0]-k[0],p1[0]-k[0]],[-.0315+t/2,.0185+t/2],'销尖与销头')
            g.measure(p1[2]-p0[2],t,'销厚')
            v=key.v@basis
            g.measure((sx*v[:,1]).min(),sx*k[1]-.60*t,'楔销贴住侧板')
    g.measure([brace[:,2].min(),brace[:,2].max()],[0,h],'后撑上下接齐')
    gap=yr-yf-D
    lines=[np.array([0.,yf+D/2+gap*q,.20+(h-.20)*s])
           for q in (.02,.25,.5,.75,.98) for s in (.04,.23,.58,.83,.97)]
    g.window(lines,X,'两端侧板开口')
    lines=[np.array([w*a,yr+t/2,h*b]) for a in (-.39,-.33,-.29,.29,.33,.39)
           for b in (.44,.50,.56)]
    g.window(lines,Y,'后斜撑两侧',.055)
    return dict(footplates=2,tenons=10,keys=10,stand_clear_mm=round(float(gap)*1000,6),
                deck_low_mm=round(float(b0[2])*1000,6),deck_high_mm=round(float(b1[2])*1000,6),
                rest_degrees=round(degrees(atan(s.m[2,1]/s.m[1,1])),6))


def expected_volume(params):
    """按整料算实积。榫眼已被插头填满，只额外算突出部分。与分片无关。"""
    p=_parse(params)
    w,d,t=p['span'],p['depth'],p['board']
    vol=(.036**2*.0035+.024**2*.003+.009**2*.0025+
         2*.0036*(.057*.0045+.007**2)) if p['mark_on'] else 0.
    if p['form']=='chair':
        U,D,A=p['post_w'],p['post_d'],p['apron']
        H,N,h,tip=p['back'],p['bars'],p['seat'],p['tip']
        # 腿与背按梯形面积乘以横向厚度。座板前侧两条倒角合计一条方木。
        vol+=4*U*((D+tip)*(h-t-A)/2+D*A)
        vol+=2*U*(D*t+(D+tip)*H/2)
        vol+=2*(w+d)*A*t+N*w*t*A+(w-.026)*.003*.005
        vol+=.004*(t/2)*A*(8*.29+N*2*.6)
        vol+=(w+2*U+.028)*((d+D+.014)*t-.004**2)+w*D*t
    else:
        H,D=p['deck'],p['stand']
        vol+=2*t*(2*D*(H+3.3*t)+(d-2*D)*.2)
        vol+=w*t*(d+.11+.13+max(H/7,.14))
        vol+=10*((.045-t)*.06*t-1.2*t**3+.5*t*.05*(1.2*t/(1-.0185/.05)))
    return float(vol)


def check(params,rows):
    """只用给来的实际几何和量测要求核验，不调用 build，不由初始源矩阵替代实物。"""
    p=_parse(params)
    if isinstance(rows,dict):
        rows=list(rows.values())
    if not rows:
        raise ValueError('实物为空')
    inv=np.eye(4)
    inv[:3,:3]=rot(0,0,-radians(p['yaw']))
    inv[:3,3]=-inv[:3,:3]@np.asarray(p['origin'])
    o={r['i']:_Solid(r,inv) for r in rows}
    if len(o)!=len(rows):
        raise ValueError('编号重复')
    tol=.0001 if any('gia' in r for r in rows) else .00002
    g=_Gauge(o,tol)
    if p['mark_on']:
        if 'mark.jade' not in o:
            raise ValueError('受保护的嵌饰丢失')
        mark=o['mark.jade']
        g.measure(mark.m[0,3],p['mark_x'],'受保护的嵌饰横移')
        g.measure(np.linalg.norm(mark.m[:3,:3],axis=0),[.024,.003,.024],'受保护的嵌饰原尺寸')
        jade=next(r for r in rows if r['i']=='mark.jade')
        if not jade.get('lock') or jade['c'].upper()!=p['mark_color'].upper():
            raise ValueError('手改嵌饰的锁或颜色丢失')
    elif any(i.startswith('mark.') for i in o):
        raise ValueError('已撤嵌饰仍残留')
    try:
        result=(_measure_chair if p['form']=='chair' else _measure_desk)(p,g)
    except KeyError as e:
        raise ValueError(f'关键部件缺失 {e}') from e
    result.update(g.output())
    result.update(_integrity(o,tol))
    actual=sum(_volume(r) for r in rows)
    target=expected_volume(p)
    if abs(actual-target)>(target*3.e-6 if tol>.00002 else 1.e-11):
        raise ValueError(f'整料验算相差 {(actual-target)*1e9:.4f} mm³')
    result.update(volume_m3=round(actual,12),volume_error_mm3=round((actual-target)*1e9,7))
    return result

