"""璃月围院。先定环路和正厅，庭石、茶座和灯的位置随实物走，不随拍摄机位走。"""
import math
from copy import deepcopy

from ..project.schema import new_uid
from ..protocol import normalize_appearance
from . import street_plan
from . import streetscape as street


def ridges(design, nodes, plan, cat):
    """前后错开的主峰与低山脊。山脚保持在地块外，不侵入环路、门洞和院墙。"""
    rocks = [n for n in nodes if n['name'].startswith('岩石 ')][:2]
    if not rocks:
        return
    rng = street_plan.stream(plan['seed'], 'courtyard-ridge')
    side = design['hand']
    size = min(1.55, plan['width']/48, plan['depth']/54)
    # 石峰的峰尖并不在外框中点。近峰留出正厅屋脊，后排再压低、退灰蓝。
    profiles = [
        ('20003309', 16.1, 160, 45., 27., 10.4, 4., '#7A9EAF', 53),
        ('20003671',-20.4,  46, 34., 25., 14.1, 9., '#86A7BA', 58),
        ('20003309', 33.0,  24, 57., 32., 13.4, 32., '#99B6C9', 71),
        ('20003309',-49.0,  12, 66., 29., 11.8, 37., '#A3BFD1', 79),
        ('20003312',-22.5,  24, 32., 19.,  6.3,  3., '#739994', 57)]
    if len(rocks) == 1:
        profiles = profiles[:1]
    for i,(key,u,angle,w,d,h,setback,tint,power) in enumerate(profiles):
        if key not in cat.by_id:
            continue
        if i < len(rocks):
            n = rocks[i]
        else:
            n = street._part(key,'山脚缓坡' if i==4 else '远层山脊',street.VISTA,
                             0,0,0,1,1,1,slot=f'court/ridge/{i}')
            nodes.append(n)
        dx,dz,dy = cat.by_id[key]['dimensions']
        sx,sy,sz = w*size/dx,d*size/dy,h*size*rng.uniform(.97,1.06)/dz
        x = side*size*(u+rng.uniform(-1.8,1.8))
        yaw = (angle if side==1 else -angle)+rng.uniform(-6,6)
        n.update(assetId=key, layer=street.VISTA, position=[-x,-.22*size,-design['reach']],
                 scale=[sx,sz,sy], rotation=[0,yaw,0], setback=setback*size,
                 appearance=dict(tint=tint,color_strength=power))


def furnish(rows, design, cat, base, existing, held, fronts, notes):
    """以落地后的实物为依据。旧件位置、入户支路和环路中心始终优先。"""
    placed = {}
    for item in rows:
        node,row,pos,scale,yaw = item
        x,y,z = (p-b for p,b in zip(pos,base))
        placed[node['slot']] = (node['assetId'],x,y,z,*scale,yaw)
        yield item
    if not placed:
        return
    details = []
    options = design['courtyard']
    side,h,u = design['hand'],design['half'],design['unit']
    x,far = design['points'][3]
    other = design['points'][4][0]
    inner = min(abs(x),abs(other))-h
    front = design['pause']-h
    main = placed.get('建筑/1')
    old = list(existing)
    access = [r[1:] for r in fronts]
    route = design['clear']
    missing = set()

    def add(slot, key, title, group, x, y, bottom, size, yaw=0., *,
            tint=None, collision=True, doorway=False, plant=False):
        """size 为局部宽、进深、高。按原件实际包围盒落底，旋转后同步修正偏心。"""
        slot = 'court/'+slot
        if slot in held or min(size)<.003:
            return
        if key not in cat.by_id:
            missing.add(key)
            return
        row = cat.by_id[key]
        w,d,height = size
        dx,dz,dy = row['dimensions']
        sx,sy,sz = w/dx,d/dy,height/dz
        co,si = math.cos(math.radians(yaw)),math.sin(math.radians(yaw))
        box = (x,y,(abs(w*co)+abs(d*si))/2,(abs(w*si)+abs(d*co))/2)
        if (street_plan.crosses(box,old,.025) or street_plan.crosses(box,route,.08)
                or not doorway and street_plan.crosses(box,access,.06)):
            return
        bx,bz,by = row['boundsCenter']
        px,py = x+bx*sx*co+by*sy*si,y+bx*sx*si-by*sy*co
        pz = bottom if plant and bz<dz/2 else bottom+(dz/2-bz)*sz
        node = dict(assetId=key,slot=slot,name=title,layer=group,collision=collision)
        if tint:
            node['appearance'] = dict(tint=tint[0],color_strength=tint[1])
        details.append((node,row,[base[0]+px,base[1]+py,base[2]+pz],[sx,sy,sz],yaw))
        return bottom+height

    def run_of_wall(slot, x1, y1, x2, y2):
        span = math.hypot(x2-x1,y2-y1)
        if span < .95*u:
            return
        count = max(1,round(span/(4.7*u)))
        for j in range(count):
            t = (j+.5)/count
            add(f'{slot}/{j}','20002334','青瓦院墙','院墙',
                x1+(x2-x1)*t,y1+(y2-y1)*t,-.015*u,
                (span/count+.006,.86*u,2.12*u),0 if y1==y2 else 90)

    if main and main[-1] == 0:
        model,cx,cy,cz,sx,sy,sz,_ = main
        width,_,depth = cat.by_id[model]['dimensions']
        # 只在实物青瓦正厅上使用实测廊柱、屋檐和石阶的本地锚点。
        palace = model == '20002237'
        half = width*sx*(.429 if palace else .47)
        step_y = cy+(7.79 if palace else depth*.46)*sy
        edge = far-h-.08*u
        tall = cz+.786*sz
        if palace and edge-step_y>.9*u and half>3.6*u:
            # 三级石阶把环路和原有门槛接起来。两侧分段做矮栏，中线始终敞开。
            tread = min(.41*u,(edge-step_y)/3)
            threshold = 2.82*sx
            landing = edge-3*tread
            rear = cy+5.78*sy
            add('landing','20002449','迎客台基','门前石阶',cx,(rear+landing)/2,0.,
                (2*half,landing-rear,tall),doorway=True)
            for j in range(3):
                add(f'step/{j}','20002325','正厅踏步','门前石阶',cx,edge-(j+.5)*tread,0.,
                    (tread,threshold*2,tall*(j+1)/3),90,doorway=True)
            for sign in (-1,1):
                width = half-threshold
                tx = cx+sign*(half+threshold)/2
                add(f'wing/{sign}','20002449','台沿压石','门前石阶',tx,(edge+landing)/2,0.,
                    (width,edge-landing,tall))
                v = edge-.24*u
                for j in range(3):
                    offset = threshold+width*(j+.5)/3
                    add(f'rail/{sign}/{j}','20002441','浮雕石栏','门前石阶',cx+sign*offset,v,tall,
                        (width/3,.23*u,.62*u))
                add(f'stringer/{sign}','20002325','踏步收边','门前石阶',
                    cx+sign*threshold,(edge+landing)/2,0.,(.17*u,edge-landing,tall+.045*u))
                for j,t in enumerate((.025,.5,.975)):
                    add(f'post/{sign}/{j}','20002440','石栏望柱','门前石阶',
                        cx+sign*(threshold+width*t),v,tall,(.254*u,.27*u,.85*u))
        if options['walls']:
            back = min(edge-3.68*u,step_y-1.33*u)
            for lane in (x,other):
                sign = 1 if lane>0 else -1
                end = lane+sign*(h+3.04*u)
                start = cx+sign*(half-.18*u)
                distance = abs(end-start)
                if (end-start)*sign<2.65*u:
                    continue
                run_of_wall(f'wall/{sign}/back',start,back,end,back)
                if palace:
                    run_of_wall(f'wall/{sign}/join',start,back,start,cy+1.22*sy)
                # 厢房自身围合侧面。墙在房屋后角收头，不能穿进厢房或挡住入户支路。
                limit = design['pause']-h
                wing = None
                for slot,(key,ax,ay,_,kx,ky,_,yaw) in placed.items():
                    if slot.startswith('建筑/') and sign*ax>abs(lane) and abs(yaw)==90:
                        corner = ay-cat.by_id[key]['dimensions'][0]*kx*.5-.16*u
                        if back<corner<limit:
                            limit,wing = corner,ax
                run_of_wall(f'wall/{sign}/side',end,back,end,limit)
                if wing is not None:
                    run_of_wall(f'wall/{sign}/return',end,limit,wing+sign*1.1*u,limit)
                if design['plants']:
                    # 后墙与正厅接缝上方只露两小簇暖叶，不动原有的八棵树。
                    amber = sign==side
                    add(f'copse/{sign}', '20002355' if amber else '20002376',
                        '墙外秋色','花境',start+sign*2.76*u,back-1.78*u,0.,
                        (3.88*u,2.77*u,(4.18 if amber else 3.69)*u),sign*20,
                        tint=('#E17739',35) if amber else None,plant=True,collision=False)
                terrace = min(5.42*u,distance-.74*u)
                dy = edge-back-.43*u
                tx = start+sign*terrace/2
                add(f'platform/{sign}','20002191','侧院登台','门前石阶',tx,edge-dy/2,0.,
                    (terrace,dy,.66*u))
                # 靠角收在同一个活动点里。花盆和箱子都落在原实物地面，不占台阶。
                ledge = abs(end-tx)-terrace/2
                if ledge>1.18*u and design['plants']:
                    px = end-sign*.94*u
                    py = back+1.2*u
                    add(f'pot/{sign}','20002242','石盆春花','院墙',px,py,0.,
                        (.92*u,.92*u,1.28*u))
                    if ledge>1.86*u:
                        add(f'box/{sign}','20002273','靠墙货箱','院墙',px,py+1.01*u,0.,
                            (.73*u,.73*u,.68*u),sign*7)
        if palace and design['lamps']:
            for sign in (-1,1):
                # 廊梁的下沿挂灯。红纸灯自带上端系绳，灯底保持通行净空。
                add(f'lantern/{sign}','20001173','廊下红灯','院灯',
                    cx+sign*3.42*sx,cy+5.76*sy,cz+3.53*sz,
                    (1.09*sx,1.06*sy,1.52*sz),collision=False)

    tree = placed.get('树/1')
    if front>2.85*u and inner>3.0*u:
        # 草坪空白留在茶席和门槛之间。端石只收两头，正中仍可进草坪。
        for sign in (-1,1):
            span = min(2.03*u,inner*.38)
            xx = (max(x,other)-h if sign>0 else min(x,other)+h)-sign*span/2
            yy = front-.13*u
            add(f'curb/{sign}','20002325','花境压边','花境',xx,yy,0.,
                (.20*u,span,.135*u),90)
            for j in (-1,1):
                add(f'curbpost/{sign}/{j}','20002440','花境角石','花境',
                    xx+j*(span/2-.095*u),yy,0.,(.2*u,.24*u,.20*u))
        # 茶座共六件。按桌面实际高度摆壶杯，禁放在旧件或主树根部。
        tx = -side*min(1.87*u,inner*.34)
        ty = front*.623
        tea_box = (tx,ty,1.34*u,.65*u)
        tree_clear = not tree or math.dist((tx,ty),tree[1:3])>1.82*u
        if (options['tea'] and tree_clear and not street_plan.crosses(tea_box,old+access)
                and not street_plan.crosses(tea_box,design['roadbed'])):
            top = add('table','20002461','树下茶桌','庭院茶座',tx,ty,0.,(1.19*u,.83*u,.566*u))
            if top:
                for sign in (-1,1):
                    add(f'stool/{sign}','20001009','石鼓凳','庭院茶座',tx+sign*.953*u,ty+.06*u,
                        0.,(.535*u,.51*u,.446*u),sign*17,tint=('#D4CBB1',54))
                    add(f'cup/{sign}','20001687','茶盏','庭院茶座',tx+sign*.346*u,ty+.11*u,
                        top,(.225*u,.225*u,.126*u),30*sign,collision=False)
                add('pot','20001684','白瓷茶壶','庭院茶座',tx,ty-.041*u,
                    top,(.50*u,.347*u,.36*u),-8,collision=False)
        if tree and abs(tree[1])+1.64*u<inner and abs(tree[2])+1.7*u<front:
            ax,ay = tree[1:3]
            beds = [(ax,ay,side,'树下'),(-side*(inner-1.61*u),front-1.47*u,-side,'院角')]
            for i,(bx,by,sign,name) in enumerate(beds):
                if options['stone']:
                    for j,(dx,dy,w,d,z) in enumerate(((.58,.68,1.21,1.08,.94),(-.19,.96,.73,.58,.48))):
                        add(f'rock/{i}/{j}','20001045',name+'景石','花境',bx+sign*dx*u,by+dy*u,-.21*z*u,
                            (w*u,d*u,z*u),sign*(28+j*91),tint=('#AEAB96',23))
                if design['plants']:
                    for j,(key,dx,dy,w,d,z) in enumerate((
                            ('20001860',1.13,.81,1.06,.97,.52),('20001189',.82,.02,1.26,1.13,1.07),
                            ('20002379',-.66,.32,1.05,.87,.76),('20001184',-.72,.62,.96,1.04,.56),
                            ('20001860',.05,1.08,.8,.84,.42))):
                        add(f'sprig/{i}/{j}',key,name+'花木','花境',bx+sign*dx*u,by+dy*u,0.,
                            (w*u,d*u,z*u),j*97-41*i,plant=True,collision=False)
    if missing:
        notes.append('围院缺少这些可选原件，已留空。'+'、'.join(sorted(missing)))
    budget = max(0,500-len(placed)-len(held))
    if len(details)>budget:
        notes.append('围院优先保留道路、房屋和树，余量不足的装饰已略去。')
    yield from details[:budget]



def illuminate(doc, operations, removable, held, token, design, counts, notes, names):
    """只为本次生成的实物配灯。工程已有天色时不接管作者的灯表和时间。"""
    if not design['lamps'] or not operations:
        return
    available = 500-len(operations)-len(held)
    if available<2:
        return
    removed = set(removable)
    keep = [p for p in doc.parts.values() if p.kind in ('environment','light')
            and p.state!='deleted_by_user' and p.uid not in removed]
    if any(p.kind=='environment' for p in keep):
        notes.append('保留原天色和关联灯，围院不另建天色。')
        return
    previous = {i for k in removable if doc.parts[k].kind=='environment'
                for i in doc.parts[k].params.get('light_ids',[])}
    # 新增全局天色会令未挂接的已有光源失效，不能擅自改变其他场景的光照。
    if any(p.uid not in previous for p in keep):
        notes.append('保留原有独立光源，围院不接管全局天色。')
        return
    reserved = {p.params.get('qx_scene',{}).get('slot') for p in keep
                if isinstance(p.params.get('qx_scene'),dict)}
    links = [p.uid for p in keep]
    original = {op['params']['qx_scene']['slot']:op for op in operations if op['cmd']=='native'}

    def record(kind, slot, label, data, pos=None, color=None):
        group = '围院灯光' if kind=='light' else '围院天色'
        key = new_uid('site')
        text = label
        index = 1
        while text in names:
            index += 1
            text = f'{label} · {index}'
        names.add(text)
        operation = dict(cmd=kind,id=key,group=group,name=text,params=data)
        stamp = dict(uid=key,slot=slot,layout=token,layer=group,name=text,resource=kind,
                     role='灯光' if kind=='light' else '天色',settings=deepcopy(data),
                     collision=False,position=pos or [0.,0.,0.],rotation=[0.,0.,0.],scale=[1.,1.,1.])
        if kind=='light':
            operation.update(position=pos,rotation=[0.,0.,0.],color=color)
            stamp['appearance'] = normalize_appearance(dict(color=color)).to_dict()
            links.append(key)
        if kind=='environment':
            stamp['sky_style'] = 'warm_sunset'
        operation['params']['qx_scene'] = stamp
        operations.append(operation)
        counts[group] += 1

    def glow(slot, caption, x, y, z, color, power, radius):
        if slot in reserved or len(links)>=available-1:
            return
        record('light',slot,caption,
               dict(kind='point',radius=radius,intensity=power,draw_distance=100.,enabled=True),
               [x,y,z],color)

    # 本地 GLB 的灯笼、格栅及窗纸是实心贴图。光源在灯纸外或窗格前，避免被灯罩遮死。
    for slot,op in original.items():
        x,y,z = op['position']
        sx,sy,sz = op['scale']
        if slot.startswith('lamp/') and op['assetId']=='20001015':
            glow('light/'+slot,'石灯暖光',x,y+.80*sy,z+2.49*sz,'#FFAB4A',1.46*sz*sz,6.9*sz)
        if slot.startswith('court/lantern/'):
            glow('light/'+slot,'廊下灯光',x,y+2.42*sy,z+.81*sz,'#FF7625',1.16,5.1)
    hall = original.get('建筑/1')
    if hall and hall['assetId']=='20002237' and hall['rotation'][2]==0.:
        x,y,z = hall['position']
        sx,sy,sz = hall['scale']
        for sign in (-1,1):
            for j,(px,py,level) in enumerate(((4.10,2.78,.81),(8.03,2.09,.75))):
                glow(f'light/window/{sign}/{j}','窗下暖光',x+sign*px*sx,y+py*sy,z+2.69*sz,
                     '#FFCA80',level*sz*sz,3.1*sz)
        glow('light/door','门廊暖光',x,y+4.56*sy,z+3.54*sz,'#FF9134',1.83*sz*sz,7.*sz)
    tea = original.get('court/table')
    if tea and 'lamp/1' in original:
        x,y,z = tea['position']
        u = design['unit']
        glow('light/tea','茶席暖色反光',x-.64*design['hand']*u,y+.91*u,z+2.65*u,
             '#FFD49B',.77*u*u,4.15*u)
    if not links:
        return
    # 工坊工程的昼夜曲线。午后只留很弱的檐下反光，日落后让灯随天色渐亮。
    curve = [dict(hour=hour,weather=weather,sun=sun,cloud=cloud,lamps=power)
             for hour,weather,sun,cloud,power in (
                 (5.,'thin',.6,.54,.85),(8.,'clear',1.23,.52,0.),
                 (13.,'thin',1.79,.587,.08),(16.,'clear',1.4,.55,0.),
                 (18.,'thin',1.03,.56,.8),(19.1,'thin',1.02,.61,1.68),
                 (20.,'clear',.43,.4,1.))]
    record('environment','sky/court','围院天色',
           dict(hour=13,light_ids=links,day_curve=curve,clouds=True,cloud_intensity=.52,
                stars=False,star_density=100.,star_intensity=.5,milky_way=False,milky_intensity=.5,
                follows_clock=False,applies_at_start=True))
    notes.append('围院天色关联点光。气氛图建议 13 点和 19.1 点。昼夜亮度曲线只随工坊工程保存。')
