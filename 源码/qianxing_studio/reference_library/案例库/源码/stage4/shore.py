"""石岸、折入店门的矮栈道、临水侧步行带与有边界的装饰水面。"""
import math
from math import pi,sin,cos
import random
from stage4_layout import rail_spans
from .kit import extrusion


def routes(t,p):
    x=t['width']*.5; d=t['depth']; sh=p['shore_shift']
    cy=3.27 if p['code']=='A' else 4.4
    back=cy+1.19
    start=[[-7.925,-5.69+sh,-.48],[-6.07,-5.69+sh,-.48],[-3.26,-5.394+sh,-.48],
           [-1.24,-5.394+sh,-.48],[-.25,-4.946+sh,-.48],[0,-4.48+sh,-.48]]
    for i in range(3):
        start.append([0,-4.01+sh+i*.355,-.36+i*.12])
    entrance=start+[[0,-2.76+sh,0],[0,-1.16,0],[0,.6,0],[0,cy-1.23,0]]
    loop=[[0,cy-1.23,0],[1.37,cy-1.23,0],[1.59,cy+.25,0],[1.32,back,0],[-.86,back,0],
          [1.34,back,0],[x-1.18,cy+.11,0],[x-.94,1.69,0],[1.97,1.294,0],[.21,.825,0],[0,-.78,0]]
    outer=-2.446+sh*.57-max(p['awning']-1.49,0)*.26
    shore=[[0,-.78,0],[0,outer+.062,0],[x-1.82,outer+.052,0],
           [x+.996,outer,0],[x+1.056,-.1,0],[x+1.056,d-.46,0]]
    if p['awning']>=1.82:
        # 门旁花盆伸出约 0.928 米，柱脚半径 0.207 米。到 1.82 米才有
        # 0.685 米的内侧净空。两边至少留 0.34 米，浅棚沿柱外走。
        y=-min(1.47,p['awning']-.55)
        shore=[[0,-.78,0],[0,y,0],[x-1.36,y,0],[x+1.056,y,0],[x+1.056,-.51,0],[x+1.056,d-.46,0]]
    return {'entry':entrance,'inside':loop,'shore':shore}


def railing(k,key,path,t,gap=(),spacing=1.55,share_end=False):
    spans=rail_spans(path,spacing=spacing,openings=gap)
    posts={}
    for i,row in enumerate(spans):
        a,b=row['a'],row['b']
        for pt in (a,b):
            posts.setdefault(tuple(round(v,5) for v in pt),pt)
        for z,w,c,name in ((.84,.091,t['wood'],'top'),(.357,.059,t['trim'],'rail')):
            k.beam(f'{key}.{name}.{i}',(a[0],a[1],a[2]+z),(b[0],b[1],b[2]+z),w,c)
    for j,(x,y,z) in enumerate(posts.values()):
        if share_end and math.dist((x,y,z),path[-1])<1e-6:continue
        k.box(f'{key}.pier.{j}',(x,y,z+.455),(.138,.138,.91),t['beam'])
        k.box(f'{key}.cap.{j}',(x,y,z+.956),(.183,.183,.104),t['gold'])


def shore(k,t,p):
    x=t['width']/2; d=t['depth']; a=p['awning']
    rng=random.Random(34)
    sh=p['shore_shift']
    if not -.35<=sh<=.16:raise ValueError('岸线仅可在接岸留空带内移动 −0.35 至 0.16 米。')
    w=x+1.948
    top=-3.1275+sh
    k.focus('walk','promenade','门前 · 石板路',True,walk=True)
    # 支撑与拼缝不混用。每块铺石都是可落脚的厚体。
    xl=-x-2.226; xr=x+.2
    length=xr-xl
    for row in range(4):
        n=(7,8,7,8)[row]
        start=top+(-.18-top)*row/4
        end=top+(-.18-top)*(row+1)/4
        for i in range(n):
            col=['C3AD8C','CDB796','C9B391','C9AF8F','D0BC9F'][rng.randrange(5)]
            k.box(f'paving.{row}.{i}',(xl+length*(i+.5)/n,(start+end)/2,-.119),
                  (length/n,end-start,.238),col)
    k.focus('bank','bank','石岸 · 砌基')
    k.box('bank.apron',((xl+xr)/2,(top-.172)/2,-.808),(length-.122,-.172-top,1.14),t['base'])
    for j in range(11):
        k.box(f'bank.ashlar.{j}',(xl+length*(j+.5)/11,top-.01,-.422),
              (length/11-.019,.126,.379),['9B8D79','B8A286','9E9281'][j%3])
    k.focus('walk','stairs','石阶 · 入店',True,walk=True)
    k.box('entry.stringer',(0,top-.5325,-.931),(2.568,.986,.951),t['base'],walk=False)
    for j in range(3):
        h=-.36+.12*j
        k.box(f'entry.step.{j}',(0,top-(2.5-j)*.355,h-.17),(2.61,.355,.34),
              ['B8A388','D4BA96','DBC3A0'][j])
        for s in (-1,1):
            k.box(f'entry.step.edge.{j}.{s}',(s*1.289,top-(2.5-j)*.355,h-.024),(.078,.356,.075),t['gold'])
    step_start=top-1.065
    k.focus('walk','arrival','转弯 · 木栈道',True,walk=True)
    for i in range(26):
        k.box(f'walk.in.{i:02}',(-8.65+(i+.5)*10.13/26,step_start-1.23,-.578),
              (10.13/26,2.46,.196),['A57049','C18653','B77D4F','C88F5B'][i%4])
    k.focus('walk','water.walk','临水 · 绕店木廊',True,walk=True)
    lo=top;hi=d+.39
    for i in range(28):
        k.box(f'walk.side.{i:02}',((xr+w)/2,lo+(hi-lo)*(i+.5)/28,-.107),
              (w-xr,(hi-lo)/28,.214),['B87548','CE955D','C28A54'][i%3])
    k.focus('bank','piles','栈桥 · 杉木桩')
    for xx in (x+.44,w-.161):
        k.box(f'walk.beam.{xx:.3f}',(xx,(lo+hi)/2,-.3585),(.168,hi-lo-.122,.289),t['beam'])
        for j in range(6):
            y=lo+.184+j*(hi-lo-.368)/5
            k.cyl(f'walk.pier.{xx}.{j}',(xx,y,-.986),(.308,.308,1.21),t['wood'])
    for j,y in enumerate((step_start-.174,step_start-2.285)):
        k.box(f'walk.sleeper.{j}',(-3.585,y,-.773),(10.02,.172,.194),t['beam'])
        for i in range(7):
            k.cyl(f'walk.pile.{j}.{i}',(-8.46+1.623*i,y,-1.178),(.288,.288,.93),t['wood'])
    k.focus('rail','rail','临水 · 扶栏')
    railing(k,'rail.in',[[-8.49,step_start-2.285,-.48],[1.305,step_start-2.285,-.48],
                         [1.305,step_start,-.48],[1.34,top+.12,0]],t,spacing=1.85,share_end=True)
    railing(k,'rail.land',[[-8.49,step_start-.159,-.48],[-1.34,step_start-.159,-.48],
                            [-1.34,top+.12,0]],t,spacing=1.85,share_end=True)
    # 留出入口，端点随折角与岸线一起重算。
    railing(k,'rail.edge',[[xl+.09,top+.12,0],[w-.138,top+.12,0],[w-.138,hi-.16,0],
                           [xr+.215,hi-.16,0]],t,gap=[(-xl-.09-1.34,-xl-.09+1.34)],
            spacing=1.78 if p['code']=='A' else 1.72)
    k.focus('bank','earth','靠岸 · 土坡')
    k.box('land.mass',(-x-1.35,d/2,-.762),(2.414,d+.418,1.486),'758C53')
    k.box('land.shoulder',(-x-2.562,d/2,-.848),(.382,d+.463,1.27),'847C67')
    for i in range(10):
        k.ball(f'land.rock.{i}',(-x-2.57+.286*rng.uniform(-1,1),-.476+(d+1.12)*i/9,-.826),
               (rng.uniform(1.24,1.927),rng.uniform(1.08,1.683),rng.uniform(.83,1.921)),
               ['938879','928C75','9F9781'][i%3],(.2,.4,rng.random()*pi))
    k.focus('tree','tree','手摆 · 靠岸绿枫',False,lock=['position'])
    if p['display']=='mixed':
        k.native('land.maple',p['tree'],.958,20001199,-1.18)
        if p.get('extra_tree'):k.native('land.sapling',p['extra_tree'],.647,20001199,.57)
    else:
        k.cyl('land.maple',p['tree'],(.42,.42,4.62),'908C78')
    k.focus('life','plants','水边 · 灌丛',False)
    if p['display']=='mixed':
        for i in range(5):
            k.native(f'land.bush.{i}',(-x-1.59-.444*cos(i*2),.461+(d-.97)*i/4,-.018),
                     .502+.14*(i%3),20002359,i*.83)
        k.native('street.light',(-5.488,step_start-.412,-.4833722),1.,20002111,pi,
                 o='street.light',l='独立岸灯 · 不随雨棚移动',solid=True)
        k.native('street.barrel',(-7.342,step_start-.58,-.4780527),.557,20002780,.39,
                 o='cargo',l='岸边 · 卸货木桶',solid=True)
    k.focus('pond','pond','水面 · 静态装饰，非地形水',False,water=True)
    k.box('pond.water',(1.245,.896,-1.149),(35.1,31.8,.102),'539F9F')
    k.focus('pond','lotus','水上 · 浮叶与莲花',False)
    for i,(u,v) in enumerate(((3,-4.293),(6.992,.552),(2.725,-5.316),(7.123,5.139),(x+5.23,d*.5+1.113),(x+6.55,d*.5-.682),(-2.983,-3.621))):
        for q in range(4):
            a=1.83*q; r=rng.uniform(.258,.558)
            k.cyl(f'lotus.pad.{i}.{q}',(u+.392*cos(a),v+.392*sin(a),-1.087+.005*q),(r,r*.833,.024),
                  ['548958','72A863','71A879','97B868'][q],(0,0,a))
        for q in range(5):
            a=2*pi*q/5
            k.ball(f'lotus.petal.{i}.{q}',(u+.084*cos(a),v+.084*sin(a),-1.018),(.09,.103,.197),
                   'F7B8AA' if q%2 else 'FFE4C4',(0,.972,a))
        k.ball(f'lotus.core.{i}',(u,v,-.994),(.128,.128,.116),'FFD38A')
