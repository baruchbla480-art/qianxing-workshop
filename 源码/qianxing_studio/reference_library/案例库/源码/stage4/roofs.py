"""远看轮廓、近看檐底、过门回望都成立的两种分件屋顶。"""
from math import pi,cos,sin,atan2,hypot
from .kit import extrusion


def turned_eave(side,s,profile):
    """同一挑角从根到梢用连续截面，共用接缝的点，不穿插三块独立封口。"""
    vs=[];fs=[]
    y0,z0=profile[0]
    for i,(y,z) in enumerate(profile):
        w=.54+.02*(y-y0)/(profile[-1][0]-y0)
        u,v=s*(y-y0),z-z0
        end=v+(y-y0)*.16
        vs.extend([(0,u,v),(side*w,u,end),(side*w,u,end-.122),(0,u,v-.122)])
        if i:
            a=(i-1)*4
            for j in range(4):
                b=a+j;c=a+(j+1)%4
                fs.extend([[b,c,c+4],[b,c+4,b+4]])
    t=len(vs)-4
    fs.extend([[2,1,0],[3,2,0],[t,t+1,t+2],[t,t+2,t+3]])
    if s*side<0:fs=[f[::-1] for f in fs]
    return vs,fs


def roofs(k,t,p):
    x=t['width']/2; d=t['depth']; h=t['eave']
    col=p['roof']; beam=t['beam']; trim=t['trim']; edge=t['edge']; gold=t['gold']
    # 结构与剖开显示分离。顶下无封死的整片黑面。
    k.focus('roof','ceiling','屋顶 · 木椽和拉梁')
    for j,y in enumerate((.1,d*.38,d*.74,d-.09)):
        k.box('roof.tie.'+str(j),(0,y,h-.015),(x*2+.36,.165,.192),beam)
    if p['code']=='A':
        long_eaves(k,t,p)
    else:
        tall_gable(k,t,p)


def long_eaves(k,t,p):
    x=t['width']*.5; d=t['depth']; h=t['eave']; half=d*.5
    col=p['roof']; beam=t['beam']; trim=t['trim']; edge=t['edge']; gold=t['gold']
    k.focus('roof','roof.gable','山面 · 木构三角')
    # 真实三角封板，不以一堵方墙穿出屋面。
    side_points=[(-half,-.03),(half,-.03),(0,.83)]
    for s,n in ((-1,'L'),(1,'R')):
        for j,(a,za,b,zb) in enumerate(((-half,.064,-2.06,.319),(-2.06,.319,-.89,.991),(-.89,.991,0,1.681),
                                                     (0,1.681,.89,.991),(.89,.991,2.06,.319),(2.06,.319,half,.064))):
            k.mesh('roof.gable.'+n+str(j),(s*x,half,h),extrusion([(a,-.03),(b,-.03),(b,zb),(a,za)],.166),p['wall'],(0,0,pi/2))
        k.box('roof.king.'+n,(s*(x+.117),half,h+.769),(.14,.19,1.642),beam)
        k.box('roof.cross.'+n,(s*(x+.1),half,h+.286),(.145,3.53,.123),trim)
        for sign in (-1,1):
            k.beam(f'roof.truss.{n}.{sign}',(s*(x+.106),half+sign*1.99,h+.065),
                   (s*(x+.106),half,h+1.297),.131,beam)
        # 装饰八角漏窗，纹样围绕中心排列。
        k.cyl('roof.vent.'+n,(s*(x+.204),half,h+.88),(.93,.93,.10),t['dark'],(0,pi/2,0))
        k.circle('roof.round.'+n,(s*(x+.265),half,h+.88),.437,.065,gold,n=12,angle=pi/2)
        for j in range(-1,2):
            k.box(f'roof.mullion.{n}.{j}',(s*(x+.28),half+j*.18,h+.88),(.061,.052,.74-abs(j)*.1),edge)
    # 瓦面前后横铺，由陡到缓再挑起。边梢由多段扬起。
    z0=h+1.79
    profile=[(0,z0),(.89,h+1.10),(2.06,h+.427),(3.20,h+.127),(3.87,h+.093),(4.08,h+.157)]
    run=x+.52
    for s,n in ((-1,'front'),(1,'back')):
        k.focus('roof','roof.tile','青瓦 · 弧坡')
        for j,((y0,z1),(y1,z2)) in enumerate(zip(profile,profile[1:])):
            y=half+s*(y0+y1)/2
            ln=hypot(y1-y0,z2-z1)
            a=atan2(z2-z1,y1-y0)*s
            z=(z1+z2)/2
            k.box(f'roof.deck.{n}.{j}',(0,y,z-.084),(2*run,ln+.054,.165),t['dark'],(a,0,0))
            # 两端埋入深色包边。交错退让 3 mm，折角侧面不留异色共面。
            k.box(f'roof.tile.{n}.{j}',(0,y,z+.017),(2*run+.035-.006*(j%2),ln+.031,.056),
                  col if j%2==0 else t['tile'],(a,0,0))
            # 瓦垄在面上有实厚；远看版只保留主要分缝。
            count=32 if p['detail']=='near' else 16
            for i in range(count+1):
                a0=-run+2*run*i/count
                k.beam(f'roof.roll.{n}.{j}.{i*32//count:02}',(a0,half+s*y0,z1+.056),
                       (a0,half+s*y1,z2+.056),.096 if i%4==0 else .076,
                       t['tile'] if i%4 else edge,circle=True,detail='tile')
            # 前后两侧云头挑角。外檐不挤破端墙。
            for side,name in [(-1,'L'),(1,'R')]:
                a0=(side*run,half+s*y0,z1+.065)
                a1=(side*run,half+s*y1,z2+.065)
                k.beam(f'roof.verge.{n}.{name}.{j}',a0,a1,.215,t['dark'])
                k.beam(f'roof.verge.trim.{n}.{name}.{j}',(side*(run+.143),a0[1],a0[2]),
                       (side*(run+.143),a1[1],a1[2]),.071,gold)
                add0=max(0,(y0-2.06)*.16)
                add1=max(0,(y1-2.06)*.16)
                if add1>0:
                    if j==2:
                        k.mesh(f'roof.wing.{n}.{name}',a0,turned_eave(side,s,profile[2:]),col)
                    def out(y):return side*(run+.54+.02*(y-2.06)/2.02)
                    k.beam(f'roof.tip.{n}.{name}.{j}',(out(y0),a0[1],a0[2]+add0),
                            (out(y1),a1[1],a1[2]+add1),.153,edge)
        k.focus('roof','roof.fascia','出檐 · 绘金封檐板')
        ye=half+s*4.08
        k.box('roof.fascia.'+n,(0,ye,h+.017),(2*run+.16,.17,.191),beam)
        k.box('roof.fascia.gold.'+n,(0,ye+s*.091,h+.016),(2*run+.134,.031,.039),gold)
        for j in range(13):
            u=run*(j/6-1)
            k.box(f'roof.tail.{n}.{j}',(u,half+s*3.53,h-.121),(.128,1.13,.167),trim)
            k.box(f'roof.tipcap.{n}.{j}',(u,ye,h-.114),(.155,.137,.155),gold,(0,pi/4,0))
        for side,name in ((-1,'L'),(1,'R')):
            pts=[(side*run,ye,h+.06),(side*(run+.24),ye,h+.145),
                 (side*(run+.546),ye+s*.037,h+.426),(side*(run+.742),ye+s*.173,h+.752)]
            k.strip('roof.up.'+n+name,pts,.181,t['dark'])
            k.strip('roof.up.gold.'+n+name,[(a,b+s*.106,c+.022) for a,b,c in pts],.049,gold)
            k.ball('roof.lobe.'+n+name,pts[-1],(.151,.156,.246),gold)
            a,b,c=pts[-2]
            k.beam('roof.bell.string.'+n+name,(a,b,c-.04),(a,b,c-.35),.024,gold,circle=True)
            k.cone('roof.bell.'+n+name,(a,b,c-.456),(.196,.196,.23),gold)
            k.ball('roof.bell.bead.'+n+name,(a,b,c-.614),(.098,.098,.105),t['red'])
    k.focus('roof','roof.ridge','正脊 · 卷云')
    k.cyl('roof.ridge',(0,half,z0+.025),(.33,.33,run*2+.27),t['dark'],(0,pi/2,0))
    k.box('roof.ridge.line',(0,half,z0+.197),(2*run+.14,.231,.066),edge)
    for s,n in ((-1,'L'),(1,'R')):
        k.strip('roof.horn.'+n,[(s*(run-.55),half,z0+.149),(s*(run-.145),half,z0+.248),
                               (s*(run+.20),half,z0+.523),(s*(run+.22),half,z0+.76)],.184,t['dark'])
        k.cyl('roof.horn.ring.'+n,(s*(run+.205),half,z0+.594),(.244,.244,.145),gold)
        k.ball('roof.pearl.'+n,(s*(run+.217),half,z0+.763),(.213,.213,.208),gold)


def tall_gable(k,t,p):
    x=t['width']/2; d=t['depth']; h=t['eave']; run=x+.67; peak=3.16
    beam,wood,gold,edge=t['beam'],t['wood'],t['gold'],t['edge']
    k.focus('roof','roof.gable','红瓦山墙 · 斜撑')
    for yy,n,s in ((0,'front',-1),(d,'back',1)):
        k.mesh('roof.gable.'+n,(0,yy,h-.08),extrusion([(-x,0),(x,0),(0,peak)],.216),p['wall'])
        for q in (-1,1):
            k.beam(f'roof.brace.{n}.{q}',(q*(x-.08),yy+s*.155,h),(0,yy+s*.155,h+peak-.07),.20,wood)
            k.beam(f'roof.chev.{n}.{q}',(q*1.52,yy+s*.147,h+.06),(q*.62,yy+s*.147,h+1.87),.138,wood)
        k.box('roof.half.'+n,(0,yy+s*.148,h+.258),(x*1.81,.162,.144),beam)
        k.box('roof.crown.'+n,(0,yy+s*.154,h+2.42),(.19,.174,1.12),beam)
        # 高窗圆环、中心八芒星和贯通两侧的眼眉板。
        p0=(0,yy+s*.29,h+1.32)
        k.cyl('roof.roundel.'+n,p0,(1.48,1.48,.104),t['sash'],(pi/2,0,0))
        for j,rc in enumerate([(.791,wood,.139),(.664,gold,.055)]):
            k.circle(f'roof.bead.{n}.{j}',(0,yy+s*.36,h+1.32),rc[0],rc[2],rc[1],16)
        for i in range(8):
            a=i*pi/4
            k.beam(f'roof.sun.{n}.{i}',(0,yy+s*.376,h+1.32),(.645*cos(a),yy+s*.376,h+1.32+.645*sin(a)),.053,t['light'])
        k.cyl('roof.seal.'+n,(0,yy+s*.433,h+1.32),(.344,.344,.096),gold,(pi/2,0,0))
    for side,n in ((-1,'L'),(1,'R')):
        k.focus('roof','roof.tile','陶瓦 · 高坡')
        angle=atan2(peak,x)
        rise=run*peak/x
        z=h+peak+.092
        length=hypot(run,rise)
        k.box('roof.under.'+n,(side*run*.5,d*.5,z-rise/2-.11),(length,d+1.57,.216),beam,
              (0,side*angle,0))
        seg=14 if p['detail']=='near' else 7
        for j in range(seg):
            u=(j+.5)/seg
            k.box(f'roof.scale.{n}.{j*14//seg}',(side*run*u,d/2,z-rise*u+.011),
                  (length/seg+.019,d+1.64-.006*(j%2),.104),p['roof'] if j%2 else t['tile'],
                  (0,side*angle+.06*side,0),detail='tile')
        for i in range(23 if seg==14 else 12):
            y=-.744+(d+1.488)*(i/(22 if seg==14 else 11))
            k.beam(f'roof.piping.{n}.{i*(1 if seg==14 else 2)}',(0,y,z+.082),
                   (side*run,y,z-rise+.082),.098 if i%4 else .138,t['tile'] if i%4 else edge,circle=True)
        for j,y in enumerate((-.862,d+.862)):
            k.beam(f'roof.end.{n}.{j}',(0,y,z+.019),(side*run,y,z-rise+.019),.249,t['dark'])
            # 铜面收进靠瓦的端头 3 毫米，避免暖色端面正叠在深木端面上。
            inset=.003/length
            k.beam(f'roof.end.light.{n}.{j}',(side*run*inset,y+(.135 if j else -.135),z+.019-rise*inset),
                   (side*run*(1-inset),y+(.135 if j else -.135),z-rise+.019+rise*inset),.093,edge)
        k.box('roof.gutter.'+n,(side*run,d*.5,z-rise-.071),(.198,d+1.98,.233),wood)
        for i in range(9):
            k.beam(f'roof.purlin.{n}.{i}',(side*(x-.05),i*d/8,h-1.11),
                   (side*(run-.11),i*d/8,z-rise-.31),.129,wood)
    k.cyl('roof.crest',(0,d/2,z+.127),(.283,.283,d+2.07),t['dark'],(pi/2,0,0))
    k.focus('roof','roof.chimney','窑火烟囱')
    for j,(u,z1,w) in enumerate(((0,0,.69),(.18,.43,.87),(.25,.605,.756),(.39,.779,.94))):
        k.box(f'chimney.{j}',(-1.77,d-.99,h+peak-1.2+z1+(0 if j else -.2575)),(w,w,1.218 if j==0 else .181),
              ['D2AB85',wood,'E9C494',t['roof']][j])
    k.focus('roof','roof.finial','山墙 · 风向标')
    k.cyl('roof.vane',(0,-.511,z+.535),(.083,.083,.868),beam)
    k.ball('roof.vane.gold',(0,-.511,z+.986),(.194,.194,.188),gold)
    k.mesh('roof.vane.flag',(0,-.511,z+.779),extrusion([(0,0),(.81,-.149),(0,-.334)],.066),t['cloth'])
