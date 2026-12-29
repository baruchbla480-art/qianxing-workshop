"""两份茶铺构思共用的门墙、窗景和主体。每个洞四边由实体围合。"""
from __future__ import annotations
from math import pi,sin,cos,atan2,hypot
from .kit import Kit,extrusion
from stage4_native.contact import pin_hanging

THEMES={
    'A':dict(title='听潮 · 碧瓦长檐',width=8.4,depth=5.9,eave=3.76,door=2.,awn=1.38,
        wall='FFE4BA',wood='7B402A',beam='542F27',trim='B76036',gold='E7AE57',
        roof='28616B',tile='458B8C',dark='183D4A',edge='7AB6A8',red='C7422F',
        cloth='D4633B',light='FFE2AB',sash='297272',base='81776A',deck='BE8957'),
    'B':dict(title='风帆 · 红瓦深廊',width=6.8,depth=7.35,eave=3.92,door=1.75,awn=2.12,
        wall='FFF0CE',wood='744439',beam='3B3841',trim='B45632',gold='ECB65F',
        roof='AD4A30',tile='D1603C',dark='743128',edge='E6905C',red='AE3935',
        cloth='19788B',light='FFE9BB',sash='1F6572',base='938674',deck='C29A71')
}
MIN_WIDTH=1.24
WINDOW_MASONRY=.18
WINDOW_MIN={'A':1.22,'B':1.04}  # 相邻窗保留三根格条与两侧窗梃的最小整扇宽


def max_width(code):
    t=THEMES[code]
    # 侧端留 0.62 m，窗净开口、洞边垛和门框另计。两侧对称。
    return round(t['width']-2*(.62+WINDOW_MIN[code]+.56),2)


def parameters(code='A',**overrides):
    t=THEMES[code]
    p=dict(code=code,door=t['door'],awning=t['awn'],wall=t['wall'],roof=t['roof'],
           lamp=20002641,lamp_L=None,lamp_R=None,life=True,region_seed=14,tree=[-t["width"]*.5-2.133,1.788,-.0185],detail='near',
           sign_detail=None,shore_shift=0.,display='mixed',extra_tree=None)
    p.update(overrides)
    if not MIN_WIDTH<=p['door']<=max_width(code):
        raise ValueError(f'门洞净宽可设 {MIN_WIDTH:.2f} 至 {max_width(code):.2f} 米，继续加宽会挤占相邻窗。')
    if not 1.0<=p['awning']<=2.65:raise ValueError('雨棚伸出 1.00 至 2.65 米，越界会挡路或超出挑梁支撑。')
    if p['detail'] not in ('near','light') or p['sign_detail'] not in (None,'near','light'):
        raise ValueError('未知的细节档位')
    for key in ('lamp','lamp_L','lamp_R'):
        if key!='lamp' and p[key] is None:continue
        if p[key] not in (20002525,20002641,20001093):raise ValueError('灯具没有核对顶部挂点')
    return p


def front(k,t,p):
    x=t['width']/2
    h=t['eave']
    w=p['door']/2
    door=2.61
    wall=p['wall']
    beam,wood,trim,gold=t['beam'],t['wood'],t['trim'],t['gold']
    side=x-.62
    k.focus('front','front.wall','正门墙 · 墙顶')
    k.box('wall.front.beam',(0,0,(h+door+.18)/2),(2*x,.24,h-door-.18),wall)
    k.box('front.tie',(0,-.015,h-.31),(2*x+.18,.39,.23),beam)
    k.box('front.inlay',(0,-.219,h-.31),(2*x+.12,.03,.043),gold,solid=False)
    k.box('front.under',(0,.136,door+.22),(2*x-.055,.12,.095),wood)
    k.focus('front','front.gate','正门 · 门楣')
    k.box('gate.lintel',(0,0,door+.09),(w*2+.36,.39,.18),beam)
    k.box('gate.lintel.gold',(0,-.21,door+.1),(w*2+.48,.048,.035),gold,solid=False)
    for s,L in ((-1,'L'),(1,'R')):
        def rect(key,start,end,bottom,top,depth,material,cy=0,**kw):
            return k.box(key+'.'+L,(s*(start+end)/2,cy,(bottom+top)/2),(end-start,depth,top-bottom),
                         material,**kw)
        k.focus('front','front.gate','正门 · '+('左' if s<0 else '右')+'门框')
        rect('gate.jamb',w,w+.18,.257,door-.16,.39,wood)
        rect('gate.jamb.line',w+.022,w+.056,.266,door-.168,.036,gold,-.211,solid=False)
        rect('gate.jamb.heel',w,w+.205,0,.21,.43,beam)
        rect('gate.jamb.band',w,w+.2,.21,.257,.408,gold)
        rect('gate.jamb.head',w,w+.205,door-.16,door,.42,trim)
        # 槛下继续使用整块地板，上部没有透明碰撞块。
        k.focus('front','front.wall','正门墙 · 窗边墙垛')
        start=w+.56
        low,high=.89,2.48
        rect('wall.front.outer',side,x,.24,door+.18,.24,wall)
        rect('wall.front.pier',w+.18,start,.24,door+.18,.24,wall)
        rect('wall.front.spandrel',start,side,.24,low,.24,wall)
        rect('wall.front.head',start,side,high,door+.18,.24,wall)
        rect('wall.front.base',w+.20,x-.004,0,.24,.34,beam)
        rect('wall.front.dado',w+.22,x-.14,.27,.72,.04,wood,-.138)
        rect('wall.front.dado.top',w+.2,x-.129,.69,.76,.12,trim,-.15)
        k.focus('front','front.window.'+L,'临街'+('左' if s<0 else '右')+'窗 · 窗框')
        for j,u in enumerate((start,side)):
            rect('window.post.'+str(j),u-.052,u+.052,low,high,.315,wood)
        rect('window.sill',start-.13,side+.13,low-.095,low+.03,.47,trim,-.055,l='临街窗 · 木窗台')
        rect('window.top',start-.13,side+.13,high-.04,high+.065,.34,wood)
        rect('window.transom',start,side,high-.39,high-.333,.15,wood)
        for i in range(1,4):
            a=start+(side-start)*i/4
            rect(f'window.lattice.{i}',a-.023,a+.023,low+.03,high-.39,.095,t['sash'])
        for i in range(1,7):
            a=start+(side-start)*i/7
            rect(f'window.upper.{i}',a-.021,a+.021,high-.333,high-.035,.091,wood)
        if p['code']=='B':
            for j,u in enumerate((start-.17,side+.17)):
                rect(f'window.shutter.{j}',u-.117,u+.117,low+.04,high-.01,.10,t['sash'],-.208)
                for q in range(3):
                    rect(f'window.shutter.band.{j}.{q}',u-.12,u+.12,1.08+q*.59,1.132+q*.59,
                         .062,t['beam'],-.284)
        else:
            for j in range(3):
                a=start+(side-start)*(j+.5)/3
                k.box(f'window.gem.{L}.{j}',(s*a,-.092,high-.194),(.174,.05,.174),gold,(0,pi/4,0),solid=False)
        k.focus('front','front.post','外墙 · 柱脚')
        k.box('facade.post.'+L,(s*(x-.18),-.115,(h+.018)*.5),(.235,.27,h+.018),beam)
        for j,z in enumerate([.28,h-.53]):
            k.box(f'facade.shoe.{L}.{j}',(s*(x-.18),-.115,z),(.288,.338,.13),gold)
    k.focus('front','front.wall','正门墙 · 过梁')
    k.box('facade.crown',(0,-.148,door+.271),(x*2-.097,.073,.092),wood)


def structure(k,t,p):
    x=t['width']*.5; d=t['depth']; h=t['eave']
    base,beam,wall,wood,gold=t['base'],t['beam'],p['wall'],t['wood'],t['gold']
    k.focus('floor','house.floor','室内 · 木地板',walk=True)
    k.box('floor.main',(0,d/2,-.142),(2*x+.40,d+.36,.284),t['deck'])
    # 木板拼缝拼在接轨之上，和支撑面分开；室内视线沿 Y 延伸。
    if p['detail']=='near':
        for i in range(1,19):
            k.box(f'floor.seam.{i:02}',(-x+2*x*i/19,d/2,.001),(.012,d-.27,.002),'845D45',
                  solid=False,walk=False,l='木地板 · 拼缝',detail='plank')
    k.focus('body','house.foundation','临水石基')
    k.box('stone.bottom',(0,d/2,-.859),(2*x+.15,d+.1,1.15),base)
    for y,n in [(0,'front'),(d,'back')]:
        k.box('stone.curb.'+n,(0,y,-.235),(2*x+.56,.47,.205),'B1A08A')
    k.focus('body','wall.back','背街墙')
    k.box('wall.back',(0,d,h/2),(2*x,.25,h),wall)
    for z in (.25,1.12,h-.32):
        k.box('back.belt.'+str(z),(0,d,z),(2*x+.18,.355,.152),wood)
    for j,u in enumerate([-.92,-.51,.0,.51,.92]):
        k.box('back.post.'+str(j),(u*x,d+.15,(h+.018)/2),(.148,.118,h+.018),beam)
    k.focus('body','wall.land','靠岸墙')
    k.box('wall.land',(-x,d/2,h/2),(.25,d-.24,h),wall)
    # 临水方向一整面分扇抬高落地窗，无玻璃遮挡。
    start,end=.67,d-.68
    low,high=.77,2.795
    k.focus('body','wall.water','临水墙 · 真开口')
    def panel(name,y0,y1,z0,z1):
        k.box('water.'+name,(x,(y0+y1)/2,(z0+z1)/2),(.25,y1-y0,z1-z0),wall)
    panel('near',.12,start,0,h);panel('far',end,d-.12,0,h)
    panel('dado',start,end,0,low);panel('head',start,end,high,h)
    k.focus('body','water.window','临水长窗 · 看水')
    for z in (low,high):
        k.box('water.lintel.'+str(z),(x,(end+start)/2,z),(.455,end-start+.32,.128),wood)
        k.box('water.pin.'+str(z),(x+.232,(end+start)/2,z),(.033,end-start+.2,.036),gold)
    for j in range(4):
        y=start+(end-start)*j/3
        k.box('water.fin.'+str(j),(x,y,(low+high)/2),(.32,.119,high-low),beam)
        for z in (low+.145,high-.145):
            k.box(f'water.cap.{j}.{z}',(x,y,z),(.349,.15,.11),t['trim'])
    k.box('water.upper',(x,(end+start)/2,high-.362),(.16,end-start,.062),wood)
    for j in range(1,12):
        a=start+(end-start)*j/12
        if j%4:k.box('water.grille.'+str(j),(x,a,high-.177),(.095,.052,.312),t['sash'])
    if p['code']=='B':
        for j in range(3):
            y=start+(end-start)*(j+.5)/3
            k.box('water.sash.'+str(j),(x,y,(low+high-.37)/2),(.072,.06,high-low-.37),t['sash'])
    for sx,n in ((-x,'land'),(x,'water')):
        k.focus('body','wall.'+n,'临水侧梁柱' if sx>0 else '靠岸侧梁柱')
        for j,z in enumerate([.22,h-.39,h-.168]):
            k.box(f'side.frieze.{n}.{j}',(sx,d/2,z),(.35,d+.27,.128),wood)
        for j,y in enumerate((.21,d-.21)):
            k.box(f'side.pier.{n}.{j}',(sx,y,(h+.024)/2),(.362,.246,h+.024),beam)
        k.box(f'stone.belt.{n}',(sx,d/2,-.245),(.51,d+.16,.236),'B1A08A')
    front(k,t,p)


def awning(k,t,p):
    x=t['width']/2
    b=p['code']=='B'
    a=p['awning']
    pos=x-.52
    width=(pos+.32)*2
    beam,wood,trim,gold=t['beam'],t['wood'],t['trim'],t['gold']
    z=3.13 if b else 3.055
    k.focus('porch','awning.edge','雨棚 · 挑梁')
    # 两端挑梁的斜率恒定，棚仅加中段，支柱不拉伸。
    k.box('awn.outer',(0,-a,z-.094),(width+.1,.192,.214),beam)
    k.box('awn.outer.gold',(0,-a-.099,z-.094),(width+.03,.023,.042),gold,solid=False)
    for s,n in ((-1,'L'),(1,'R')):
        xp=s*pos
        k.focus('porch','awning.support','门廊 · 立柱')
        k.cyl('awn.foot.'+n,(xp,-a,.16),(.414,.414,.32),'BEA689')
        k.cyl('awn.plinth.'+n,(xp,-a,.365),(.306,.306,.10),beam)
        k.cyl('awn.post.'+n,(xp,-a,(.415+z-.198)*.5),(.204,.204,z-.613),wood)
        for i,h in enumerate((.51,z-.42,z-.302)):
            k.cyl(f'awn.band.{n}.{i}',(xp,-a,h),(.233,.233,.058),gold)
        k.box('awn.end.'+n,(xp,-a,z-.256),(.433,.28,.132),trim)
        k.beam('awn.brace.'+n,(xp,-a,z-.764),(xp-s*.62,-a,z-.17),.125,wood)
        k.box('awn.rib.'+n,(xp,-(a+.1)/2,z-.02),(.127,a-.1,.141),wood)
        # 原生灯按真实绳顶，而非包围盒中心贴到挑梁下方。
        k.focus('fitting','awning.lights','雨棚 · '+('左' if s<0 else '右')+'挂灯',False)
        lamp=p.get('lamp_'+n) or p['lamp']
        scale={20002641:.493,20002525:.79,20001093:.69}[lamp]
        if p['display']=='mixed':
            k.native('awn.lamp.'+n,pin_hanging(lamp,(s*(pos-.91),-a,z-.201),scale,.19*s),scale,lamp,.19*s,
                     anchor='awn.outer',contact='top')
        else:
            k.cyl('awn.lamp.'+n,(s*(pos-.91),-a,z-.71),(.22,.22,1.02),'DBCCB0')
    k.focus('porch','awning.middle','雨棚 · 可延伸中段',False)
    # 后端、可调中段和外端三段烘焙同一块布的折面。
    nb=13 if b else 11
    for i in range(nb):
        u=-width/2+(i+.5)*width/nb
        color=t['light'] if b and i%2 else t['cloth'] if b or i%2 else 'D9713E'
        for j,(y0,y1,z0,z1) in enumerate(((.16,.46,z+.417,z+.243),(.46,a-.185,z+.243,z+.118),
                                            (a-.185,a+.198,z+.118,z+.012))):
            k.box(f'awn.fabric.{i:02}.{j}',(u,-(y0+y1)/2,(z0+z1)/2),(width/nb,.063,hypot(y1-y0,z1-z0)),
                  color,(pi/2+atan2(z0-z1,y1-y0),0,0))
        k.box(f'awn.valance.{i:02}',(u,-a-.195,z-.079),(width/nb,.054,.218),color)
        if b:
            k.cyl(f'awn.fall.{i:02}',(u,-a-.195,z-.178),(width/nb-.004,.27,.056),color,(pi/2,0,0))
        else:
            k.box(f'awn.drop.{i:02}',(u,-a-.195,z-.21),(width/nb-.014,.052,.06),t['gold'])
            if i%2==0:k.box(f'awn.print.{i:02}',(u,-a-.23,z-.095),(.108,.018,.108),t['light'],(0,pi/4,0))
    k.box('awn.hem',(0,-a-.235,z+.005),(width+.047,.056,.051),gold)
    k.box('awn.anchor',(0,-.176,z+.438),(width+.17,.183,.141),beam)
