"""茶铺的生活细节。招牌的平面轮廓与建模使用同一套控制点。"""
from math import pi,cos,sin
from .kit import extrusion,cylinder_rings

CUP=[(-.333,.047),(.255,.047),(.19,-.143),(.098,-.206),(-.154,-.206),(-.252,-.143)]
STEAM=[(-.072,.123),(-.105,.182),(-.06,.235),(-.014,.292),(-.069,.355)]
LEAF=[(-.01,.224),(.077,.333),(.214,.354),(.154,.265),(.05,.229)]


def sketch():
    def pts(ps):return ' '.join(f'{x},{-z}' for x,z in ps)
    return f'''<svg xmlns="http://www.w3.org/2000/svg" width="920" height="920" viewBox="-.75 -.75 1.5 1.5">
<rect x="-.75" y="-.75" width="1.5" height="1.5" fill="#fff1d6"/>
<circle r=".54" stroke="#234858" stroke-width=".105" fill="none"/>
<circle r=".491" stroke="#dfad56" stroke-width=".027" fill="none"/>
<path d="M .213 -.03 C .45 -.08 .43 .165 .17 .135" fill="none" stroke="#ae633e" stroke-width=".042"/>
<polygon points="{pts(CUP)}" fill="#177770"/><path d="M-.32 -.025H.23 M-.27 .251H.218" stroke="#ca822f" stroke-width=".031"/>
<polyline points="{pts(STEAM)}" stroke="#d18942" stroke-width=".026" fill="none" stroke-linecap="round"/>
<polygon points="{pts(LEAF)}" fill="#4c9656"/><path d="M-.036 .039l.054 .059 -.054 .06 -.054 -.06z" fill="#d34530"/>
</svg>'''


def sign(k,t,p):
    x=-t['width']/2+.51
    y=-p['awning']-.832
    z=2.396 if p['code']=='A' else 2.458
    beam,gold=t['beam'],t['gold']
    near=(p['sign_detail'] or p['detail'])=='near'
    k.focus('sign','sign.arm','茶盏招牌 · 出挑木臂',False)
    k.box('sign.arm',(x,y+.39,z+.886),(.136,1.252,.135),beam)
    k.beam('sign.stay',(x,y+.826,z+.292),(x,y+.217,z+.871),.091,t['trim'])
    k.ball('sign.knob',(x,y-.231,z+.89),(.172,.168,.174),gold)
    for s in (-1,1):
        k.cyl('sign.chain.'+str(s),(x+.183*s,y,z+.674),(.036,.036,.339),gold)
    k.focus('sign','sign.ring','茶盏招牌 · 镂空外圈',False)
    count=32 if near else 16
    k.circle('sign.rim',(x,y,z),.548,.112,'234858',count,h=.135)
    k.circle('sign.fillet',(x,y-.061,z),.494,.038,gold,count)
    k.focus('sign','sign.cup','茶盏招牌 · 杯与叶',False)
    k.mesh('sign.cup',(x,y,z),extrusion(CUP,.093),'227D76')
    k.box('sign.lip',(x-.038,y,z+.044),(.637,.128,.043),'F5CA75')
    k.box('sign.saucer',(x-.032,y,z-.242),(.501,.122,.053),'E1A948')
    k.box('sign.stem',(x-.036,y,z-.213),(.236,.09,.056),'205062')
    k.circle('sign.handle',(x+.249,y,z-.058),.114,.046,'E0A24E',
             8 if near else 4,-pi*.64,pi*.54,circle=True)
    k.strip('sign.steam',[(x+a,y,z+b) for a,b in STEAM],.038,'FFE7A4',circle=True)
    k.mesh('sign.leaf',(x,y,z),extrusion(LEAF,.067),'68A13F')
    # 跨空的小件以细铜条连接到背面，不堵正面负形。
    k.beam('sign.steam.pin',(x-.072,y+.031,z+.123),(x-.072,y+.031,z+.064),.021,gold)
    k.beam('sign.leaf.pin',(x-.051,y+.014,z+.23),(x+.053,y+.014,z+.257),.019,gold)
    k.box('sign.saucer.pin',(x-.032,y+.064,z-.386),(.032,.038,.257),beam)
    k.box('sign.brass',(x-.035,y-.057,z-.083),(.126,.021,.126),gold,(0,pi/4,0))
    k.box('sign.seal',(x-.035,y-.074,z-.083),(.088,.018,.088),'E44232',(0,pi/4,0),lock=['color','shape'],
          l='茶盏招牌 · 朱砂印')
    k.cyl('sign.link',(x,y,z-.624),(.07,.07,.122),gold)
    k.ball('sign.red',(x,y,z-.717),(.123,.127,.135),t['red'])
    k.cone('sign.tassel',(x,y,z-.927),(.146,.146,.34),t['red'])


def jar(k,i,x,y,z,h,color,seal=True):
    # 罐底、肩、压口和标签分开，标签在罐身正面。
    r=h*.385
    k.cyl(i+'.body',(x,y,z+h*.39),(2*r,2*r,h*.78),color)
    k.cyl(i+'.lid',(x,y,z+h*.858),(1.93*r,1.93*r,h*.156),'845036')
    k.cyl(i+'.ring',(x,y,z+h*.715),(2.045*r,2.045*r,h*.077),'EFC47B')
    k.ball(i+'.knob',(x,y,z+h*.949),(.51*r,.51*r,h*.126),'BF8854')
    if seal:k.box(i+'.tag',(x,y-r,z+h*.403),(r*.718,.016,r*.72),'FFE5AA',(0,pi/4,0))


def teapot(k,prefix,loc,mul=1.,color='348180'):
    x,y,z=loc
    def v(a,b,c):return (x+a*mul,y+b*mul,z+c*mul)
    def d(*sz):return [a*mul for a in sz]
    k.ball(prefix+'.body',v(0,0,.148),d(.431,.419,.302),color)
    k.cyl(prefix+'.foot',v(0,0,.022),d(.234,.234,.044),'E4B968')
    k.cyl(prefix+'.lid',v(0,0,.284),d(.236,.236,.043),'EDD496')
    k.ball(prefix+'.pearl',v(0,0,.329),d(.081,.081,.074),color)
    k.strip(prefix+'.spout',[v(-.125,0,.093),v(-.26,0,.161),v(-.303,0,.254),v(-.355,0,.292)],
            .071*mul,color,circle=True)
    k.circle(prefix+'.handle',v(.196,0,.174),.095*mul,.038*mul,'A65C34',7,-pi*.636,pi*.59,circle=True)


def planters(k,t,p):
    x=t['width']/2
    for i,(a,b) in enumerate([(-x-.185,-1.964 if p['code']=='A' else -2.397),(x-.070,-.620)]):
        k.focus('life','pots','檐下 · 开花的盆栽',False)
        base=.65 if i==0 else .54
        s=base/.65
        if p['display']=='mixed':
            k.native(f'pot.stone.{i}',(a,b,.00000013),base,20002001,solid=True)
        else:k.cyl(f'pot.stone.{i}',(a,b,.315*s),(.733*s,.733*s,.63*s),t['base'])
        # 花盆内真实土面在杯口下，叶束由杯口内部长出。
        for j in range(6):
            u=j*2.4
            k.ball(f'pot.foliage.{i}.{j}',(a+s*.16*cos(u),b+s*.16*sin(u),s*(.665+.052*(j%3))),
                   (.176*s,.189*s,.405*s),['5A8C43','659D4A','A9BA5A'][j%3],(0,.94,u))
            k.ball(f'pot.bloom.{i}.{j}',(a+s*.229*cos(u),b+s*.229*sin(u),s*(.81+.052*(j%3))),
                   (.128*s,.109*s,.122*s),['FAAE64','F36E53','FFE3AB'][j%3])


def rearrange(t,seed,gap=.086):
    """圈定窄柜顶板，后侧留出纸封区。罐盖、铜边、标签与罐身成组。"""
    from stage4_layout import plan_region
    x=-t['width']/2+.48
    zone=[(x-.335,.891),(x+.336,.891),(x+.336,3.462),(x-.335,3.462)]
    block=[(x-.319,3.028),(x+.329,3.028),(x+.329,3.445),(x-.319,3.445)]
    jars=[dict(id=f'store.{i}',center=[x+.006,1.39+i*.54,1.002],
               size=[(.52-i*.076)*.8+.019]*2) for i in range(3)]
    result=plan_region(zone,jars,exclusions=[block],seed=seed,gap=gap,allow_ids=[j['id'] for j in jars],
                       density=.84,yaw=0.)
    return {**result,'zone':zone,'keep':block}


def wall_art(k,t):
    """窄柜上方的茶山挂轴。实际凸起的山形和日轮，落款独立保色。"""
    base=-t['width']*.5+.125
    y=2.45;z=2.36
    k.focus('inside','side.scroll','窄柜 · 茶山挂轴',False)
    k.box('scroll.silk',(base+.012,y,z),(.024,1.094,1.49),t['sash'])
    k.box('scroll.paper',(base+.029,y,z),(.01,.964,1.224),'F9DFB0')
    for n,s in (('top',1),('base',-1)):
        k.cyl('scroll.rod.'+n,(base+.038,y,z+s*.741),(.067,.067,1.213),t['wood'],(pi/2,0,0))
    k.cyl('scroll.sun',(base+.04,y+.165,z+.186),(.343,.343,.012),'E68B41',(0,pi/2,0))
    for i,(outline,c) in enumerate([([(-.478,-.367),(-.118,.171),(.429,-.367)],'518883'),
                                     ([(-.425,-.452),(.21,.034),(.477,-.452)],'28596A')]):
        k.mesh('scroll.peak.'+str(i),(base+.041+.012*i,y,z),extrusion(outline,.014),c,(0,0,pi/2))
    k.box('scroll.stamp',(base+.04,y-.34,z+.392),(.012,.105,.171),t['red'],lock=['color','shape'])


def inside(k,t,p):
    x=t['width']/2; d=t['depth']; b=p['code']=='B'
    beam,wood,gold,trim,sash=t['beam'],t['wood'],t['gold'],t['trim'],t['sash']
    cy=3.27 if not b else 4.4
    cx=-1.17 if not b else -.75
    cw=3.02 if not b else 2.85
    k.focus('inside','counter','柜台 · 柜身',True,lock=['position'])
    k.box('counter.body',(cx,cy,.478),(cw,.878,.935),wood)
    k.box('counter.plinth',(cx,cy,.072),(cw+.08,.94,.144),beam,l='柜台 · 踢脚')
    k.box('counter.top',(cx,cy,.979),(cw+.222,1.078,.106),'D39A5B',l='柜台 · 台面')
    k.box('counter.rail',(cx,cy-.482,.861),(cw+.04,.126,.097),gold,l='柜台 · 黄铜收边')
    for j in range(3):
        a=cx+cw*(j-1)/3
        k.box('counter.panel.'+str(j),(a,cy-.45,.491),(cw/3-.096,.062,.574),sash)
        k.box('counter.floret.'+str(j),(a,cy-.494,.491),(.211,.045,.211),gold,(0,pi/4,0))
        k.box('counter.inset.'+str(j),(a,cy-.525,.491),(.13,.034,.13),wood,(0,pi/4,0))
    k.focus('inside','backbar','后墙 · 分格茶架')
    bx=-.17 if b else -.74; sy=d-.438; w=4.08 if b else 4.72
    k.box('shelf.cabinet',(bx,sy,.38325),(w,.596,.7665),wood)
    for j in range(4):
        k.box('shelf.door.'+str(j),(bx+w*(j-1.5)/4,sy-.321,.403),(w/4-.05,.055,.635),trim)
        k.ball('shelf.pull.'+str(j),(bx+w*(j-1.5)/4,sy-.388,.483),(.101,.095,.1),gold)
    for j in range(5):
        k.box('shelf.post.'+str(j),(bx+w*(j-2)/4,sy,1.851),(.111,.534,2.197),beam)
    for j in range(4):
        hz=.811+j*.699
        k.box(f'shelf.board.{j}',(bx,sy,hz),(w+.246,.615,.089),wood)
        k.box(f'shelf.band.{j}',(bx,sy-.318,hz-.017),(w+.234,.037,.035),gold)
    k.focus('inside','shelf.goods','茶架 · 茶罐与纸包',False)
    for j in range(3):
        for n in range(4):
            a=bx+w*(n-1.5)/4
            sz=(.408,.322,.467,.386)[(j+n*3)%4]
            if (n+j)%3==0:
                for q in range(3):
                    k.box(f'pack.{j}.{n}.{q}',(a-.1+q*.01,sy-.032,.9365+j*.699+q*.162),
                          (.607-q*.026,.401,.162),['C98B4D','E4B86D','C95B36'][q])
                    k.box(f'pack.band.{j}.{n}.{q}',(a-.16+q*.01,sy-.238,.9365+j*.699+q*.162),
                          (.074,.022,.155),'FCD789')
            else:
                jar(k,f'jar.{j}.{n}',a-.198,sy-.022,.8555+j*.699,sz,['BA5939','397274','F4D191'][n%3])
                if p['life']:jar(k,f'jar.pair.{j}.{n}',a+.227,sy+.045,.8555+j*.699,sz*.78,'5A9487',False)
    k.focus('inside','side.shelf','靠岸墙 · 窄柜')
    k.box('side.board',(-x+.47,2.18,.467),(.68,2.63,.934),wood)
    k.box('side.worktop',(-x+.48,2.18,.968),(.749,2.71,.068),'CD955F',l='靠岸的窄柜 · 台面')
    k.focus('inside','window.seat','窗边 · 长椅')
    # 椅背朝向后墙，面向前门及右手的水景，保留窗边绕行。
    if p['display']=='mixed':
        k.native('seat.native',(x-.498,d-1.29,.00702758) if b else (x-1.14,d-.598,.00702758),.62,20001699,pi/2 if b else pi)
    else:
        k.box('seat.native',(x-1.14,d-.598,.262),(1.617,.444,.524),trim)
    k.focus('inside','work','柜台 · 茶具',False)
    top=1.032
    k.box('service.tray',(cx+.516,cy-.149,top+.022),(1.149,.581,.044),'60382B',l='柜台 · 木茶盘')
    teapot(k,'kettle',(cx+.67,cy-.114,top+.044),1.04)
    for j,(dx,dy) in enumerate(((.094,-.297),(.139,-.026),(.912,-.321))):
        k.cyl(f'service.cup.{j}',(cx+dx,cy+dy,top+.124),(.163,.163,.16),'FDE2AA')
        k.cyl(f'service.tea.{j}',(cx+dx,cy+dy,top+.205),(.125,.125,.008),'AD571D')
    if p['life']:
        k.focus('inside','orders','备货 · 封签的茶包',False)
        for i in range(3):
            k.box('order.'+str(i),(cx-1.01+.025*i,cy-.149,top+.073+.146*i),(.633,.481,.146),
                  ['C05D36','DBC282','E3A05B'][i],(0,0,.08*(i-1)))
            k.box('order.ribbon.'+str(i),(cx-1.008+.025*i,cy-.15,top+.073+.146*i),(.069,.495,.148),'F5CE73')
        pts=[(-x+.486,1.39+i*.54,1.002) for i in range(3)]
        if p['region_seed']!=14:
            layout=rearrange(t,p['region_seed'])
            if not layout['ok']:raise ValueError('窄柜货物排不下，保留原位')
            pts=[q['center'] for q in layout['items']]
        for i in range(3):jar(k,'store.'+str(i),*pts[i],.52-i*.076,['548E7B','BC5E40','E4C791'][i])
        wall_art(k,t)
        k.focus('life','delivery','靠岸备货 · 箱桶')
        if p['display']=='mixed':
            k.native('delivery.box',(-x-.704,-.616,-.0001872),.50,20002273,-.21)
            k.native('delivery.barrel',(-x-1.457,-1.327,.001825),.522,20002780,-.14)
        else:
            k.box('delivery.box',(-x-.704,-.616,.296),(.62,.62,.592),wood)
            k.cyl('delivery.barrel',(-x-1.457,-1.327,.338),(.60,.60,.677),trim)
        planters(k,t,p)
    k.focus('light','interior.lamps','室内 · 吊灯',False)
    for i,xx in enumerate((cx-.744,cx+.744)):
        k.cyl(f'hang.{i}',(xx,cy,(t['eave']+2.771)/2),(.034,.034,t['eave']-2.771),beam)
        k.ball(f'shade.{i}',(xx,cy,2.576),(.542,.542,.527),'FFB254',emission=.4)
        for j,z in enumerate((2.342,2.81)):
            k.cyl(f'shade.ring.{i}.{j}',(xx,cy,z),(.294,.294,.077),beam)
    k.box('light.cross',(0,cy,t['eave']-.086),(2*x,.166,.166),wood)
