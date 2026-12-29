"""平街的铺装、门前空地和视线层次。用星构节点，仍由 scene_layout 落成普通试改指令。"""
import math
import re

import numpy as np

from . import xinggou_offline as xg
from . import street_plan as plan

GROUND = '街区地面'
BED = '连铺'
ENTRY = '入户路'
EDGE = '路边'
VISTA = '街尾'
SUPPORT = (GROUND, BED, ENTRY)
# 街石仍是原生道路。这里只给成片种植地、连续承托面和入户支路。
_LAWN = '20001041'
_PAVING = '20003420'
_LAMPS = {'20002570', '20001016', '20001056', '20001015', '20002581'}


def _part(key, name, layer, x, y, z, sx, sy, sz, yaw=0, **fields):
    node = xg.node(key, name, (-x,z,y), (sx,sz,sy), (0,yaw,0), layer=layer)
    return dict(node, **fields)


def _assign_slots(nodes):
    serial = {}
    for n in nodes:
        # 只看角色和序号，不能按重排时会自动加后缀的显示名判定。
        role = n['layer']
        if role == '自然':
            role = '树' if n['name'].startswith('林木 ') else '石'
        if role == '原生设施':
            role += '/' + n['name']
        serial[role] = serial.get(role,0) + 1
        n['slot'] = role + '/' + str(serial[role])


def prepare(scene, cat, notes, *, explicit_features=False):
    """Use a continuous lawn, then plan paved negative space before planting."""
    p = scene['design']
    if (not p.get('streetscape', True) or p['theme'] not in ('village','market')
            or not p['road'] or p['water'] or not p['buildings']):
        return
    nodes = scene['nodes']
    if not any(n['layer']=='道路' for n in nodes):
        return
    if not all(k in cat.by_id for k in (_LAWN, _PAVING)):
        notes.append('缺原生草台或铺地，保留基础布局，未模拟地面。')
        return
    w,d = p['width'],p['depth']
    text = p.get('prompt','')
    excluded = ' '.join(re.findall(r'(?:不需要|不要|不放|不铺|不种|不设|无|禁止)([^，。；,;但只要带有]+)',text))
    if re.search('草坪|草地|地面|铺地|地板', excluded):
        return
    _assign_slots(nodes)
    # 疯狂世界 planting.md 的平台 7 仅用中央平顶，台边放在可行走区外。
    # 不借未绑定的游戏地块。实测顶面归到场地 0，高度与平面倍率分开。
    street = scene['street'] = plan.plan(p)
    if street['kind']=='围院' and p.get('region')=='璃月':
        street['courtyard'] = dict(walls=not re.search('院墙|围墙|围合|墙体',excluded),
            tea=not re.search('茶|桌|凳|家具|陈设',excluded),
            stone=p['rocks']>0 and not re.search('假山|庭石|景石',excluded))
    elif street['kind'] in ('沿街','折街') and p.get('region')=='璃月':
        from . import street_life
        street['frontage'] = street_life.options(p, explicit_features)
    # 这些岩台的 GLB 底图并不含游戏草层。用工坊支持的原件染色保留部分底纹。
    market = 'frontage' in street and street['kind']=='折街'
    lawn = (dict(tint='#789642',color_strength=72) if market else
            dict(tint='#83AE2C',color_strength=83) if 'courtyard' in street or 'frontage' in street else
            dict(tint='#A1B864',color_strength=74))
    nodes.append(_part(_LAWN, '街区草台', GROUND, 0, -2, 0,
        (w+8)/6.4, (d+16)/6.4, .32, slot='ground',appearance=lawn))
    for i,(x,y,sx,sy) in enumerate(plan.paving(street['roadbed'])):
        nodes.append(_part(_PAVING,'通街石板',BED,x,y,.018,sx/10,sy/10,1,slot=f'bed/{i}'))
    road=street['road']
    if road not in cat.by_id:
        road=next(n['assetId'] for n in nodes if n['layer']=='道路')
    nodes[:]=[n for n in nodes if n['layer']!='道路']
    for i,(x,y,sx,sy,yaw) in enumerate(plan.stepping_stones(street,cat.by_id[road]),1):
        nodes.append(_part(road,'原生石路','道路',x,y,0,sx,sy,1,yaw,slot=f'道路/{i}'))
    if market:
        # 直段退出了各自的转角。横铺两段原生步石把这条带接起来，沿用原直段槽号。
        breadth,_,length=cat.by_id[road]['dimensions']
        span=min(4.32,street['half']*1.34)
        for i,(x,y) in enumerate(street['points'][1:-1]):
            nodes.append(_part(road,'铺前转角石路','道路',x,y,0,span/breadth,span/length,1,90,
                               slot=f'street/bend/{i}'))
    _woodland(street,nodes,p,cat)
    if not re.search('远景|背景|远山|山石|山峰|边界外|场外',excluded):
        _horizon(street,nodes,p,cat)
    street.update(lamps=not re.search('灯|照明',excluded),
                  plants=not re.search('花|灌木|植被|绿化|植物',excluded))
    notes[:] = [s for s in notes if not s.startswith('沿用游戏已有地面')]
    notes.append(f"种子 {p['seed']} · {street['kind']}。{street['use']}。")
    notes.append('场地尺寸指主体区，支撑台边和远景延伸到区外。草台与远山用原件染色，游戏内色感未验证。')


def _woodland(street,nodes,p,cat):
    """Frame a view, turn, or courtyard. Remaining trees follow the outer garden edges."""
    rng=plan.stream(p['seed'],'trees')
    half,u,side=street['half'],street['unit'],street['hand']
    w,d=p['width']/2,p['depth']/2
    y=street['pause']
    if street['kind']=='沿街':
        # 山口留空。门外两侧与街尾分别成组，坪后有树，坪内不放树。
        anchors=[(side*(half+5.4*u),-.76*d,8.1,'20002377'),
                 (-side*(half+4.8*u),-.66*d,6.7,'20002342'),
                 (side*.67*w,y,6.8,'20001472'),(-side*.45*w,.67*d,7.1,'20002344'),
                 (side*.41*w,.78*d,6.3,'20002342'),(-side*.59*w,-.8*d,5.5,'20001469')]
    elif street['kind']=='折街':
        lane=street['points'][2][0]
        # 转弯前一株矮木，转弯后用两团高低不同的树标出下一段街。
        anchors=[(-side*.49*w,y-10*u,8.3,'20002344'),
                 (lane-side*(half+3.3*u),-.68*d,5.55,'20001469'),
                 (lane+side*(half+4.6*u),-.74*d,7.5,'20002377'),
                 (side*.73*w,y+6.8*u,7.1,'20002342'),
                 (-side*.28*w,.67*d,6.1,'20002692'),(-side*.65*w,-.54*d,7.9,'20001472')]
    else:
        x,far=street['points'][3]
        other=street['points'][4][0]
        # 不拿树挡住端景正厅。主树偏到院心一侧，另一侧是看向台阶的空隙。
        gap=min(abs(x),abs(other))-half
        anchors=[(.24*x,.14*y,min(9.,1.23*gap/u),'20002377'),
                 (other,.7*d,7.5,'20002342'),(x*1.95,.69*d,7.8,'20001472'),
                 (other+math.copysign(6.7*u,other),far-6*u,7.3,'20002344'),
                 (x+math.copysign(5.4*u,x),far-10*u,6.6,'20002692')]
    trees=[n for n in nodes if n['name'].startswith('林木 ')]
    for i,n in enumerate(trees):
        if i<len(anchors):
            x,y,size,preferred=anchors[i]
        else:
            # 林缘按原有空地分层。稍后用真实冠幅和接路面逐件避让。
            x=rng.choice((-1,1))*rng.uniform(.69,.86)*w
            y=rng.choice((-1,1))*rng.uniform(.31,.81)*d
            size=rng.uniform(4.2,6.35)
            preferred=rng.choice(('20002342','20002693','20001472','20001469'))
        key=preferred if p.get('region')=='璃月' and preferred in cat.by_id else n['assetId']
        row=cat.by_id[key]
        span=size*u*rng.uniform(.93,1.04)
        k=min(span/max(row['dimensions'][::2]),11/row['dimensions'][1])
        dx,dy=rng.uniform(-.64,.64)*u,rng.uniform(-.66,.66)*u
        n.update(assetId=key,position=[-x-dx,0,y+dy],scale=[k]*3,
                 rotation=[0,rng.uniform(0.,360.),0],collision=False,plant=True)


def _horizon(street,nodes,p,cat):
    # 主体区外的山脚不能封住出口。保留原要求里石头的数量。
    if 'courtyard' in street:
        from .courtyard import ridges
        return ridges(street,nodes,p,cat)
    if 'frontage' in street:
        from .street_life import ridges
        return ridges(street,nodes,p,cat)
    rng=plan.stream(p['seed'],'horizon')
    side=street['hand']
    if street['kind']=='沿街':
        palette=(('20003309',-.22,173,.65,.55,'#8EABAE'),('20003671',.099,94,.321,.91,'#B0C8CF'))
    elif street['kind']=='折街':
        palette=(('20003307',.34,122,.46,.88,'#90ABA5'),('20003671',.14,188,.31,1.12,'#A4BDCB'))
    else:
        palette=(('20003311',-.29,148,.49,.52,'#8CA9AB'),('20003309',.095,245,.71,.61,'#ABBDCB'))
    for i,n in enumerate([n for n in nodes if n['name'].startswith('岩石 ')][:2]):
        key,x,angle,span,rise,tone=palette[i]
        row=cat.by_id.get(key)
        if not row:
            continue
        k=min(p['width'],1.06*p['depth'],74)*span/max(row['dimensions'][::2])
        x=side*p['width']*(x+rng.uniform(-.034,.034))
        rise*=rng.uniform(.93,1.075)
        n.update(assetId=key,layer=VISTA,position=[-x,-1.6*k*rise,-street['reach']],
                 scale=[k,k*rise,k],rotation=[0,angle+rng.uniform(-13,13),0],
                 appearance=dict(tint=tone,color_strength=66 if not i else 78))


def carries_own_footing(layer, template):
    """An existing portal spans the pavement. Its bounding box is not a solid wall."""
    key = str(template)
    return layer == EDGE or key in _LAMPS or key in xg.FEATURE_IDS['arch']


def doorway(street,slot,cx,cy,rx,ry,yaw,footing=None):
    """沿真立面朝向接到最近铺地。俯视外沿可能是屋檐，接路要延伸至低处墙脚。"""
    theta=math.radians(yaw)
    along_x=abs(math.sin(theta))>.707
    direction=math.copysign(1.,-math.sin(theta) if along_x else math.cos(theta))
    a,b,ra,rb=(cx,cy,rx,ry) if along_x else (cy,cx,ry,rx)
    width=min(1.425,.65*rb)
    first=math.inf
    for x,y,h,k in street['roadbed']:
        u,v,r,s=(x,y,h,k) if along_x else (y,x,k,h)
        front=(u-a)*direction-r
        if front>=ra-.1 and abs(v-b)+width<=s+.001:
            first=min(first,front)
    if not math.isfinite(first):
        return None
    target=max(0.,ra-min(ra*.64,1.8))
    if footing is not None:
        xy,height=footing
        px,py=(xy[:,0],xy[:,1]) if along_x else (xy[:,1],xy[:,0])
        low=(height<.65) & (np.abs(py-b)<width+.15)
        if np.any(low):
            target=max(0.,float(((px[low]-a)*direction).max())-.38)
    length=max(.12,first-target)
    center=a+direction*(first-length/2)
    return (slot,center,b,length/2,width) if along_x else (slot,b,center,width,length/2)


def frontages(street, buildings, cat, p):
    """Use the street's open corners and decision points, not a repeating prop sequence."""
    for slot,x,y,rx,ry in buildings:
        yield _part(_PAVING, '门前接路', ENTRY, x, y, .018,
                    rx/5, ry/5, 1, slot='path/'+slot)
    rng=plan.stream(p['seed'],'corners')
    h,side,u=street['half'],street['hand'],street['unit']
    y=street['pause']
    d=p['depth']/2
    inset=h-.39
    if street['kind']=='沿街':
        # 在会面坪断开成行的灯。远端更轻，门后成对。
        lamps=[(-inset,.603*d,3.93,90),(inset,.603*d,3.93,90),
               (side*inset,y+2.5*u,3.71,90),(-side*inset,y-1.72*u,3.47,90),
               (-side*inset,-.59*d,3.06,90)]
        pockets=[(-side*(h+1.65*u),y), (side*(h+5.25*u),y+1.2*u),
                 (side*(h+1.74*u),-.55*d),(-side*(h+1.64*u),-.82*d),
                 (side*(h+1.88*u),.78*d)]
        lamp='20002570'
    elif street['kind']=='折街':
        lane=street['points'][2][0]
        # 错落的短边上只有一盏灯，另一对放在转折处，给正面店铺留一个大开口。
        lamps=[(-side*inset,.57*d,3.45,90),
               (-side*inset,y-inset,3.9,0),(lane+side*inset,y+inset,3.5,0),
               (lane-side*inset,-.42*d,3.22,90)]
        if 'frontage' in street:
            # 红幡退至来路外角，避开铺面和右侧入户路。下一盏从墙后移到侧巷口。
            lamps[1]=(-side*(h-.54*u),y+h+.77*u,3.04*u,0)
            lamps[3]=(lane-side*(h-.54*u),y-h-4.85*u,3.16*u,90)
        pockets=[(-side*(h+2.35*u),y-3.9*u),(lane+side*(h+1.86*u),y+.78*u),
                 (lane-side*(h+1.45*u),-.51*d),(side*(h+1.83*u),.695*d)]
        lamp='20002581'
    else:
        x,far=street['points'][3]
        other=street['points'][4][0]
        lamps=[(x-side*inset,y-inset,2.32,90),(other+side*inset,far+inset,2.4,90),
               (x-side*inset,far+inset,2.48,90),(inset,.64*d,2.84,90)]
        pockets=[(other+side*(h+1.6*u),y-h-1.6*u),(x-side*(h+1.32*u),far+h+1.35*u),
                 (other-side*(h+1.83*u),far-1.7*u), (side*(h+1.9*u),.784*d),
                 (-side*(h+1.8*u),.54*d)]
        lamp='20001015'
    if p.get('region')!='璃月' or lamp not in cat.by_id:
        lamp='20001016' if p.get('region')=='蒙德' else '20001056'
    if street['lamps'] and lamp in cat.by_id:
        height=cat.by_id[lamp]['dimensions'][1]
        for i,(x,y,desired,yaw) in enumerate(lamps):
            k=min(1.1,desired/height)
            yield _part(lamp,'引路灯',EDGE,x,y,.018,k,k,k,yaw,slot=f'lamp/{i}')
    if not street['plants']:
        return
    for i,(cx,cy) in enumerate(pockets):
        # 亭井与铺面有各自的花境。不要把散植灌木种进候客处，也不改变其余槽号。
        if 'frontage' in street and i<2:
            continue
        # 大叶、细竹、小花与低矮地被共享活动点，侧边留出不种花的停留处。
        n=rng.choice((1,2,2,3))
        turn=rng.uniform(-math.pi,math.pi)
        for j in range(n):
            key=rng.choice(('20002347','20002348') if j==0 else ('20002349','20002350','20002351'))
            if key not in cat.by_id:
                continue
            angle=turn+j*2.23
            step=(1.39+.15*j)*u if j else 0
            x,y=cx+step*math.cos(angle),cy+step*math.sin(angle)
            height=rng.uniform(1.17,1.97) if not j else rng.uniform(.51,.89)
            k=height*u/cat.by_id[key]['dimensions'][1]
            yield _part(key,'花木组 '+str(i+1),EDGE,x,y,0,k,k,k,rng.uniform(0.,360.),
                        slot=f'plant/{i}/{j}',plant=True,collision=False)


class PlantingSurface:
    """Read the highest real triangle at a given XY, including the platform's offset."""

    def __init__(self, vertices, faces, scale, x, y):
        tri = vertices[faces]*scale
        a,b,c = tri.transpose(1,0,2)
        a = a + (x,y,0.)
        self.a = a
        self.b = b-tri[:,0]
        self.c = c-tri[:,0]
        area = self.b[:,0]*self.c[:,1]-self.b[:,1]*self.c[:,0]
        self.inverse = np.divide(1.,area,out=np.full_like(area,np.nan),where=np.abs(area)>1.e-10)
        self.z = 0.
        top = self.height(x,y)
        if top is None:
            raise ValueError('原生草台中心没有可承托表面，请检查模型。')
        self.z = -top

    def height(self, x, y):
        dx,dy = x-self.a[:,0],y-self.a[:,1]
        u = (dx*self.c[:,1]-dy*self.c[:,0])*self.inverse
        v = (dy*self.b[:,0]-dx*self.b[:,1])*self.inverse
        mask = (u>=-1.e-7) & (v>=-1.e-7) & (u+v<=1.0000001)
        if mask.any():
            return self.z + float((self.a[mask,2] + u[mask]*self.b[mask,2] + v[mask]*self.c[mask,2]).max())

    def root(self,x,y,radius):
        sites = ((0.,0.), (radius,0.), (-radius,0.), (0.,radius), (0.,-radius))
        heights = [self.height(x+dx,y+dy) for dx,dy in sites]
        if None not in heights and max(heights)-min(heights) <= .08:
            return heights[0]


def ridge_y(node, reach, ry, cy):
    # 最近的山脚在通行带终点以外，两块山石各居一侧，前后拉开。
    return -reach-ry-cy-node.get('setback',3.6 if node['slot']=='石/1' else 12.6)
