# 2026-12-26 主对话从拱窗等厚真孔·石券步桥接入。使用项目内构件和独立实物核对。
"""可拆窗券与桥券。米制，+Z 向上，正面 -Y。
arc_samples、split 由 Ian Karanja 的 Building Tools 移植，MIT 见 BuildingTools-MIT.txt。
其余为本项目的直角板构造。单元可导出，未作结构承载计算。
"""
from math import sin,cos,pi,hypot,atan2,radians,isfinite
import numpy as np
from . import Kit
from stage4.kit import rot,tx,geometry,world
from .wedge import right,tri

STYLE=dict(wall='E2CFAB',edge='B99367',plinth='88604B',stone='AF7050',stone2='BE835E',
           frame='245559',dark='193B40',light='418380',gold='D49B49',brass='F6CB78',pane='8FB6BD')
WINDOW=dict(mode='window',width=2.16,height=1.73,rise=1.02,rim=.11,sill=.78,wall_w=4.42,
            wall_h=4.05,wall_d=.42,cuts=17,style='sphere',cols=3,rows=3,bar=.042,fan=5,
            variant='keel',yaw=0.,mirror=False,at=[0.,0.,0.],accent='C8723B',trim=True)
CONTROL=dict(WINDOW,mode='panel',width=1.,height=1.,rise=.4,rim=.1,sill=.5,wall_w=4.,wall_h=2.,
             wall_d=.24,cuts=6,cols=1,rows=1,fan=0,trim=False,window_recess=.05,arch_recess=.05,
             variant='split')
BRIDGE=dict(WINDOW,mode='bridge',width=5.68,height=1.06,rise=1.26,rim=.28,sill=0.,wall_w=8.10,
            wall_h=2.75,wall_d=2.18,cuts=15,cols=1,rows=1,fan=0,yaw=24.,mirror=True,
            at=[.23,-.38,0.],bays=6,accent='386D69')
CASES={'main':WINDOW,'edit':dict(WINDOW,width=2.84),'transfer':BRIDGE,
       'base':dict(WINDOW,variant='split'),'control':CONTROL,
       'low':dict(CONTROL,rise=.34,arch_recess=.12)}
TITLES={'main':'日轮拱窗','edit':'拓宽 68 厘米','transfer':'石券步桥','base':'对角拆券',
        'control':'原例尺寸 · 高拱','low':'原例尺寸 · 矮拱'}
LINEAGE='sun-arc'
FOCUS={'main':[0.,0.,2.54],'transfer':[0.,0.,2.13],'control':[0.,0.,1.49],'low':[0.,0.,1.49]}
def unit(v):
    return v/np.linalg.norm(v)

def cross(a,b):return float(a[0]*b[1]-a[1]*b[0])

def arc_samples(span,height,cuts,style='sphere'):
    """MIT, Copyright (c) 2019 Ian Karanja. Adapted from util_mesh.arc_edge.
    去 BMesh。端点直接赋值，保留 cuts + 1 条弦的语义。"""
    n=cuts+1
    if style not in ('sphere','sine'):raise ValueError('只支持 sphere 和 sine')
    pts=[]
    for i in range(n+1):
        theta=pi*i/n
        x=(-span*cos(theta)/2 if style=='sphere' else span*(i/n-.5))
        pts.append((x,height*sin(theta) if i not in (0,n) else 0.))
    return np.array(pts)

def split(span,frame):
    # Building Tools / make_window_inset 的边、净宽、边。无效输入在分格前拒绝。
    return frame,span-2*frame,frame

def offset(curve,rim):
    """相邻弦的平行线相交。首尾以前后两根竖框延伸线封口。"""
    t=np.diff(np.vstack([curve[0]-[0.,1.],curve,curve[-1]-[0.,1.]]),axis=0)
    t/=np.linalg.norm(t,axis=1)[:,None]
    n=np.column_stack([t[:,1],-t[:,0]])
    return curve + rim*(n[:-1]+n[1:])/(1+(n[:-1]*n[1:]).sum(axis=1)[:,None])

def design(p):
    w,h,t,s,d,r=p['width'],p['height'],p['rim'],p['sill'],p['wall_d'],p['rise']
    if any(type(p[k]) not in (int,float) or not isfinite(p[k]) for k in ('width','height','rim','sill','rise','wall_w','wall_h','wall_d','bar','yaw')):
        raise ValueError('尺寸需为有限数字')
    if p['mode'] not in ('panel','window','bridge') or p['variant'] not in ('keel','split'):raise ValueError('未知构造')
    if p['mode']=='panel' and p['variant']!='split':raise ValueError('原例的内外弧不平行，请用 split')
    if type(p['mirror'])!=bool or type(p['trim'])!=bool or np.shape(p['at'])!=(3,) or not np.isfinite(p['at']).all():raise ValueError('安装点或镜像错误')
    for k,a,b in [('cols',1,18),('rows',1,18),('fan',0,13),('cuts',2,63)]:
        if type(p[k])!=int or not a<=p[k]<=b:raise ValueError(f'{k} 需要 {a} 到 {b} 的整数')
    if w<=0 or h<=0 or s<0 or r<=0 or d<.10 or t<.008 or t>=min(w*.5,r,h*.5):
        raise ValueError(f'框厚至少 8 mm 且须小于 {min(w*.5,r,h*.5):.3f} m，检查净宽、拱高、直段高和墙厚')
    if (p['wall_w']-w)/2<(.55 if p['mode']=='bridge' else .32):
        raise ValueError('侧墙或桥墩不足，建议最大宽 %.3f m'%(p['wall_w']-(1.10 if p['mode']=='bridge' else .64)))
    if p['wall_h']-(s+h+r)<(.22 if p['trim'] else .008):raise ValueError('拱顶上方余量不足')
    if p['mode']=='bridge':
        if s!=0. or d<.84 or type(p['bays'])!=int or not 2<=p['bays']<=20 or p['wall_w']/p['bays']<.5:
            raise ValueError('桥台从零高起，桥宽至少 0.84 m，栏间距至少 0.5 m')
    elif s<(.38 if p['trim'] else .01):raise ValueError('需要窗下墙')
    if p['mode']=='panel':
        if min(p['arch_recess'],p['window_recess'])<0 or max(p['arch_recess'],p['window_recess'])+.016>d:
            raise ValueError('嵌板超出墙厚')
    outer=arc_samples(w,r,p['cuts'],p['style'])+[0.,s+h]
    inner=offset(outer,t) if p['mode']!='panel' else arc_samples(w-2*t,r-t,p['cuts'],p['style'])+[0.,s+h]
    if np.min(np.diff(inner[:,0]))<1e-5 or abs(inner[0,0]+w*.5-t)>1e-6:
        raise ValueError('内弧已反折，请减薄券边，或把宽高调得更接近圆拱')
    if p['mode']=='window':
        bw=p['bar'];n=p['cols'];m=p['rows']
        clearx=(w-2*t-(n-1)*bw)/n
        clearz=(inner[0,1]-s-2*t-(m-1)*bw)/m
        if min(clearx,clearz)<.065 or bw<.008 or bw>t or p['fan'] and min(r-t,w*.5-t)<.23 or (p['fan']+1)*bw>min(r*1.65,w):
            raise ValueError(f'每格至少净空 65 mm。当前每格 {clearx:.3f} × {clearz:.3f} m，请减少分格或减薄格条')
    return outer,inner

def local_basis(p):
    return rot(0,0,radians(p['yaw']))@np.diag([-1. if p['mirror'] else 1.,1.,1.])

def install(rows,p):
    m=np.eye(4);m[:3,:3]=local_basis(p);m[:3,3]=p['at']
    for row in rows:
        a=m@world(row)
        # 盒、圆柱与实测直角板都关于其局部 x=0 对称。
        if p['mirror']:a[:,0]*=-1.
        row['m']=a.ravel().tolist()
        if 'native_prism' in row:row['native_prism']=row['m'][:]
    return rows

def xyz(a,y=0.):return np.array([a[0],y,a[1]])
def brick(k,key,x0,x1,z0,z1,d,color,y=0.,**kw):
    if min(x1-x0,z1-z0,d)<=1e-9:raise ValueError('边界无效 '+key)
    return k.box(key,[(x0+x1)*.5,y,(z0+z1)*.5],[x1-x0,d,z1-z0],color,**kw)

def fill(k,key,a,b,datum,above,depth,col,y=0.):
    """一段弦与水平线间的实心墙。矩形和直角板各不超过一个。"""
    x0,z0=a;x1,z1=b
    zl,zh=sorted([z0,z1])
    top,bot=(datum,zh) if above else (zl,datum)
    if top-bot>1e-7:brick(k,key+'.fill',x0,x1,bot,top,depth,col,y)
    if zh-zl>1e-7:
        corn=zh if above else zl
        x=x0 if abs(z0-corn)>abs(z1-corn) else x1
        right(k,key+'.slope',[x,y,corn],[x0+x1-2*x,0,0],[0,0,zh+zl-2*corn],depth,col)

def voussoir(k,key,a,b,c,d,thick,col,variant,y=0.):
    """a→b 为外缘，d→c 为内缘。等厚时在弦坐标分为一芯两端。"""
    if variant=='split':
        for j,(q,r,s) in enumerate(((a,b,c),(a,c,d))):
            tri(k,key+'.cut'+str(j),xyz(q,y),xyz(r,y),xyz(s,y),thick,col)
        return
    tangent=unit(b-a)
    e=a+tangent*((d-a)@tangent);f=a+tangent*((c-a)@tangent)
    length=(f-e)@tangent
    if length<1e-6 or (e-a)@tangent< -1e-7 or (b-f)@tangent< -1e-7 or np.linalg.norm((c-f)-(d-e))>1e-7:
        raise ValueError('非平行或反折的内外弧')
    k.box(key+'.spine',xyz((e+f+c+d)/4,y),[length,thick,np.linalg.norm(d-e)],col,
          (0.,-atan2(tangent[1],tangent[0]),0.))
    for side,x,o,i in (('L',a,e,d),('R',b,f,c)):
        if np.linalg.norm(x-o)>1e-7:right(k,key+'.'+side,xyz(o,y),xyz(x-o),xyz(i-o),thick,col)

def end_on(curve,origin,direction):
    for j,(a,b) in enumerate(zip(curve,curve[1:])):
        u=b-a;det=cross(direction,u)
        if abs(det)<1e-10:continue
        t=cross(a-origin,u)/det;q=cross(a-origin,direction)/det
        if t>0 and -1e-7<=q<=1.+1e-7:return origin+t*direction,j
    raise ValueError('拱格未交内弦')

def bars(k,p,inner):
    col=STYLE;w=p['width'];t=p['rim'];s=p['sill'];n=p['cols'];m=p['rows'];bar=p['bar']
    half=split(w,t)[1]/2;z=inner[0,1];zlo=s+t;zhi=z-t
    cx=(2*half+bar)/n;cz=(zhi-zlo+bar)/m
    k.focus('grille','lattice','下扇 · 独立分格',False)
    for j in range(1,n):
        x=-half+cx*j
        brick(k,'upright.%02d'%j,x-bar,x,zlo,zhi,.115,col['frame'])
    for i in range(1,m):
        z1=zlo+i*cz
        for j in range(n):
            x=-half+j*cx
            brick(k,'rail.%02d.%02d'%(i,j),x,x+cx-bar,z1-bar,z1,.091,col['light'])
    if p['fan']:
        k.focus('fan','rose','上悬扇 · 端点跟随内拱',False)
        origin=np.array([0.,z-t*.44])
        for j in range(1,p['fan']+1):
            theta=pi*j/(p['fan']+1)
            v=unit(np.array([half*cos(theta),(p['rise']-t)*sin(theta)]))
            finish,seg=end_on(inner,origin,v)
            k.beam('spoke.%02d'%j,xyz(origin+v*.044),xyz(finish+v*.003),bar*.73,col['gold'],h=.085,segment=seg)
        # 圆帽在横枋两侧都有厚度。饰钉留作局部手改。
        k.cyl('sun.body',xyz(origin),(.194,.194,.178),col['dark'],(pi/2,0,0))
        for i in (-1,1):
            k.cyl('sun.cap.'+str(i),xyz(origin,i*.097),(.143,.143,.02),col['gold'],(pi/2,0,0))
            k.cyl('sun.eye.'+str(i),xyz(origin,i*.111),(.087,.087,.014),p['accent'],(pi/2,0,0),lock=['color'])

def dress_window(k,p,inner):
    w,d,t,s,W,H,h=(p[n] for n in ('width','wall_d','rim','sill','wall_w','wall_h','height'))
    c=STYLE;f=d+.12
    k.focus('trim','stonework','石檐与墙脚',False)
    for suffix,a,b,u,pad,col in [('foot',0,.15,.22,.04,c['plinth']),('step',.15,.207,.134,.02,c['edge']),
                                  ('cove',H-.19,H-.118,.12,.014,c['edge']),
                                  ('crown',H-.118,H,.235,.07,c['stone']),
                                  ('sill',s-.112,s,.32,.0,c['edge'])]:
        half=w/2+.226 if suffix=='sill' else W/2+pad
        # 侧墙上下直接坐到压顶和墙脚，不让墙体伸进檐口。
        if suffix=='sill':
            for side in (-1,1):brick(k,'trim.'+suffix+str(side),-half,half,a,b,u*.5,col,side*(d/2+u*.25))
        else:brick(k,'trim.'+suffix,-half,half,a,b,d+u,col)
    for hand in (-1,1):
        x=hand*(W/2-.102)
        brick(k,'end.'+str(hand),x-.102,x+.102,.207,H-.19,d+.088,c['edge'])
        for side in (-1,1):
            y=side*(d/2+.064)
            brick(k,'flute.'+str(hand)+'.'+str(side),x-.045,x+.045,.239,H-.222,.04,c['stone'],y)
            x1=hand*(w*.5-t*.5)
            z=inner[0,1]-t*.45
            brick(k,'joint.'+str(hand)+'.'+str(side),x1-t*.5,x1+t*.5,z-.047,z+.047,.044,c['gold'],side*(f/2+.022))
            brick(k,'stripe.'+str(hand)+'.'+str(side),x1-t*.13,x1+t*.13,s+.06,z-.05,.014,c['light'],side*(f/2+.007))
    # 背面也能看见的拱顶束带。比弧面略凸，避免贴面。
    ztop=s+h+p['rise']
    k.focus('trim','keystone','顶心束带',False)
    for side in (-1,1):
        key='crest.'+str(side);y=side*(f/2+.019)
        brick(k,key,-.088,.088,ztop-t-.052,ztop+.067,.038,c['gold'],y)
        k.box(key+'.jewel',(0,y+.024*side,ztop-t*.43),(.071,.017,.071),c['dark'],(0,pi/4,0))
        brick(k,key+'.cap',-.111,.111,ztop+.049,ztop+.082,.058,c['brass'],y)
    for side in (-1,1):
        brick(k,'sillnose.'+str(side),-w/2-.247,w/2+.247,s-.055,s-.012,.048,c['stone'],side*(d/2+.176))

def bridge_rails(k,p):
    W,H,D,n=(p[i] for i in ('wall_w','wall_h','wall_d','bays'))
    c=STYLE;lo=H+.116
    k.focus('deck','road','桥面与两岸接头',True)
    brick(k,'deck',-W/2-.06,W/2+.06,H,lo,D+.31,c['edge'])
    for i in (-1,1):
        x=(W/2-.256)*i
        def post(name,extension,z0,z1,dep,col):
            a,b=sorted((i*(W/2-.515),i*(W/2+extension)))
            brick(k,name+'.'+str(i),a,b,z0,z1,dep,col)
        post('pier',.01,.242,H-.24,D+.16,c['stone'])
        post('foot',.076,0.,.242,D+.35,c['plinth'])
        post('crown',.054,H-.24,H-.15,D+.235,c['gold'])
        post('pier.top',.01,H-.15,H,D+.16,c['stone'])
    span=W-.42;pitch=span/n
    for hand in (-1,1):
        y=hand*(D/2+.015)
        k.focus('balustrade','bank.'+str(hand),'贯通栏板与端柱',True)
        for j in range(n+1):
            x=-span/2+j*pitch;end=j in (0,n)
            key='piercap.%s.%s'%(hand,j)
            brick(k,key,x-.065,x+.065,lo,lo+.76,.151,c['dark'],y)
            if end:
                brick(k,key+'.boot',x-.108,x+.108,lo,lo+.20,.22,c['gold'],y)
                brick(k,key+'.neck',x-.118,x+.118,lo+.824,lo+.925,.237,c['gold'],y)
                k.ball(key+'.lamp',[x,y,lo+.991],[.172,.172,.184],c['light'])
        for tag,z1,z2,d,c1 in [('top',.746,.834,.181,'frame'),('low',.122,.18,.097,'frame')]:
            if tag=='low':
                for j in range(n):
                    x=-span/2+j*pitch
                    brick(k,'rail.%s.%s.%s'%(hand,tag,j),x+.065,x+pitch-.065,lo+z1,lo+z2,d,c[c1],y)
            else:brick(k,'rail.%s.%s'%(hand,tag),-span/2-.11,span/2+.11,lo+z1,lo+z2,d,c[c1],y)
        for j in range(n):
            x=-span/2+j*pitch
            for direction in (-1,1):
                a=[x+.059,y+direction*.026,lo+(.18 if direction==1 else .746)]
                b=[x+pitch-.059,a[1],lo+(.746 if direction==1 else .18)]
                k.beam('brace.%s.%s.%s'%(hand,j,direction),a,b,.057,c['light'],h=.053)
            k.cyl('pin.%s.%s'%(hand,j),(x+pitch*.5,y,lo+.463),(.128,.128,.135),c['gold'],(pi/2,0,0))
    k.focus('marker','seal','只在一头的定位印',False)
    k.box('seal',(-W/2+.256,-D/2-.109,H-.47),(.225,.068,.225),p['accent'],(0.,pi/4,0.),lock=['color'])
    k.cyl('stud',(-W/2+.256,-D/2-.155,H-.47),(.112,.112,.034),c['brass'],(pi/2,0.,0.))

def build(p):
    outer,inner=design(p);k=Kit('arc')
    w,h,t,s,d,W,H=(p[n] for n in ('width','height','rim','sill','wall_d','wall_w','wall_h'))
    bridge=p['mode']=='bridge';ref=p['mode']=='panel';col=STYLE
    z0=s+h;zi=inner[0,1];y0=0.;thick=d if ref else d+.12
    color=col['stone'] if bridge else col['frame']
    k.focus('wall','abutment','侧墙与拱肩',True)
    framed=p['mode']=='window' and p['trim']
    outside=W/2-(.515 if bridge else .204 if framed else 0.)
    low,high=(.207,H-.19) if framed else (0.,H)
    for sign in (-1,1):
        a,b=sorted((sign*outside,sign*w/2))
        brick(k,'wall.'+str(sign),a,b,low,high,d,col['wall'])
    if s:brick(k,'wall.under',-w*.5,w*.5,low,s,d,col['wall'])
    for j,(a,b) in enumerate(zip(outer,outer[1:])):
        fill(k,'haunch.%02d'%j,a,b,high,True,d,col['wall'])
    k.focus('ring','jamb','拱脚及侧框',True)
    for i in (-1,1):
        xa=i*w/2;xb=i*(w/2-t)
        brick(k,'jamb.'+str(i),min(xa,xb),max(xa,xb),s,zi,thick,color)
        if z0-zi>1e-8:
            right(k,'scarf.'+str(i),[xa,y0,zi],[xb-xa,0,0],[0,0,z0-zi],thick,color)
    for j,(a,b,c,e) in enumerate(zip(outer,outer[1:],inner[1:],inner)):
        key='arch.%02d'%j
        k.focus('ring',key,'券石 %02d'%(j+1),True)
        voussoir(k,key,a,b,c,e,thick,(col['stone2'] if bridge and j%2 else color),p['variant'])
    if bridge:
        bridge_rails(k,p)
    else:
        k.focus('ring','transom','窗台与横枋',True)
        brick(k,'bottom',-w/2+t,w/2-t,s,s+t,thick,color)
        brick(k,'transom',-w/2+t,w/2-t,zi-t,zi,d if ref else .201,color)
        if ref:
            k.focus('panel','inset','同题实色嵌板',False)
            brick(k,'pane',-w/2+t,w/2-t,s+t,zi-t,.016,col['pane'],-d/2+p['window_recess']+.008)
            for j,(a,b) in enumerate(zip(inner,inner[1:])):
                fill(k,'pane.%02d'%j,a,b,zi,False,.016,col['pane'],-d/2+p['arch_recess']+.008)
        else:
            bars(k,p,inner)
            if p['trim']:dress_window(k,p,inner)
    return install(k.rows(),p)

def check(params,rows):
    from .arch_check import inspect
    return inspect(params,rows)
