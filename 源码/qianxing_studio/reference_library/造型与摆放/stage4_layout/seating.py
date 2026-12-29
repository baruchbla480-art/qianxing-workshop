"""八座店内试验。门扇扫过的空间、椅背拉出、坐满后的上菜和坐姿水景分开量。"""
from __future__ import annotations

from functools import lru_cache
import math
import numpy as np

from .clearance import MeshIndex, audit_route, sightline
from .fixtures import Fixture, compact, bounds, part_mesh
from .placement import footprint, _separate, _covered

ROOM = [(-4.2,0.),(4.2,0.),(4.2,6.8),(-4.2,6.8)]
HINGE = (-.74,.125)
DOOR_WIDTH, DOOR_DEPTH = 1.48,.074
DEFAULT_SEAT = (.48,.54)
PULL, RADIUS = .43,.385
KITCHEN = [(-2.8,6.12,0.),(-1.04,6.12,0.),(-1.04,4.48,0.)]


def layouts():
    """按固定座位、人物、吧台与窗景比较。允许改变的是 A 桌朝向、桌位或椅款。"""
    return [
        {"name":"原摆法","x":-2.07,"turned":False,"chair":DEFAULT_SEAT},
        {"name":"换窄椅","x":-2.07,"turned":False,"chair":(.42,.43)},
        {"name":"转桌","x":-2.07,"turned":True,"chair":DEFAULT_SEAT},
        {"name":"向西移桌","x":-2.39,"turned":False,"chair":DEFAULT_SEAT},
    ]


def leaf_at(angle):
    c, s = math.cos(angle), math.sin(angle)
    return footprint((HINGE[0]+.5*DOOR_WIDTH*c,HINGE[1]+.5*DOOR_WIDTH*s),
                     (DOOR_WIDTH,DOOR_DEPTH), angle)


def build_seating(layout, *, pulled=False, angle=math.pi/2, curtain=False):
    """生成可见三维零件，在外拉极限和满座状态间切换。坐姿用占位体表示。"""
    if not 0 <= angle <= math.pi/2:
        raise ValueError("试验门扇转角范围为 0 到 90 度")
    f = Fixture()
    def box(key,*args,**kw):
        return f.box("shop/"+key,*args,**kw)
    box("ground",(0,2.82,-.105),(8.65,8.00,.21),"cream",walk=True)
    box("back",(0,6.87,1.5),(8.66,.14,3.),"salt")
    for i in (-1,1):
        box(f"front/{i}",(i*2.49,-.07,1.5),(3.46,.14,3.),"stone")
        box(f"doorframe/{i}",(i*.79,0,1.32),(.08,.17,2.64),"wood")
    box("lintel",(0,0,2.70),(1.66,.17,.20),"walnut")
    box("west",(-4.27,3.4,1.5),(.14,6.8,3.),"salt")
    for i in (-1,1):
        box(f"east/{i}",(4.27,3.4+i*2.93,1.5),(.14,.94,3.),"sky")
    box("sill",(4.27,3.4,.305),(.14,4.92,.61),"teal",locks=("transform",))
    box("header",(4.27,3.4,2.775),(.14,4.92,.45),"teal")
    box("water",(8.83,3.4,-.34),(9.,9.,.16),"sea",locks=("transform",),
        walk=False,solid=False,camera=False)
    if curtain:
        box("看水反例",(4.19,3.4,1.58),(.06,4.92,1.94),"red")
    box("counter",(-2.8,5.15,.52),(1.9,.8,1.04),"teal",locks=("transform",))
    box("counter/top",(-2.8,5.15,1.08),(1.96,.84,.08),"plank",locks=("transform",))
    for n in range(3):
        box(f"tray/{n}",(-3.23+n*.43,5.15,1.167),(.34,.29,.094),
            ("walnut","lime","gold")[n],locks=("transform",))
    # 门的铰点在框的内侧。门厚不能在开到 90° 时吃进门框，底边也要避开地板。
    box("door",(HINGE[0]+math.cos(angle)*DOOR_WIDTH/2,HINGE[1]+math.sin(angle)*DOOR_WIDTH/2,1.284),
        (DOOR_WIDTH,DOOR_DEPTH,2.552),"red",yaw=angle,role="door")
    for i in (-1,1):
        box(f"hinge/{i}",(HINGE[0]-.025,HINGE[1]-.020,1.28+i*.90),(.05,.04,.132),"gold")
    chairs, tables = [], {}
    for name, tx, ty, turned in (("A",layout["x"],1.92,layout["turned"]),("B",2.38,3.60,True)):
        w,d = (1.72,.94) if turned else (.94,1.72)
        key = f"table/{name}"
        lock = ("transform",) if name=="B" else ()
        box(key+"/top",(tx,ty,.75),(w,d,.10),"plank",locks=lock)
        tables[name] = {"center":[tx,ty],"size":[w,d],"locked":bool(lock)}
        for i in (-1,1):
            for j in (-1,1):
                box(f"{key}/{i}/{j}",(tx+i*(w/2-.11),ty+j*(d/2-.11),.35),
                    (.09,.09,.70),"walnut",locks=lock)
        width, depth = layout["chair"] if name=="A" else DEFAULT_SEAT
        if width < .415 or depth < .41:
            raise ValueError("不能用放不下坐姿量尺的椅子绕过冲突")
        for side in (-1,1):
            for column in (-1,1):
                chair = f"seat/{name}/{side}/{column}"
                axis = np.array([0.,side]) if turned else np.array([side,0.])
                cross = np.array([-axis[1],axis[0]])
                angle_seat = math.atan2(axis[1],axis[0])
                anchor = np.array([tx,ty])+cross*column*.44
                center = anchor + axis*(.47+.035+.5*depth)
                pos = center + axis*(PULL if pulled else 0.)
                end = pos + axis*(depth/2-.024)
                rear = f"shop/{chair}/back"
                box(chair+"/seat",(*pos,.448),(depth,width,.064),"wood",yaw=angle_seat,locks=lock)
                box(chair+"/back",(*end,.731),(.048,width,.50),"teal",yaw=angle_seat,locks=lock)
                for i in (-1,1):
                    for j in (-1,1):
                        foot = pos + axis*(depth/2-.056)*i + cross*(width/2-.056)*j
                        box(f"{chair}/leg/{i}/{j}",(*foot,.208),(.055,.055,.416),"walnut",
                            yaw=angle_seat,locks=lock)
                head = center - axis*.05
                if not pulled:
                    # 固定同一人体占位量尺，窄椅也不把肩宽、眼高缩小。
                    box(chair+"/guest",(*(center-axis*.04),.752),(.31,.416,.544),"lagoon",
                        yaw=angle_seat,role="seated-volume")
                    box(chair+"/head",(*head,1.152),(.225,.225,.255),"amber",
                        yaw=angle_seat,role="seated-volume")
                # 采用椅座加背板的连续扫过矩形，实际搬动的前后轮廓也会从 Blender 复测。
                envelope = footprint(center+axis*(PULL/2),(depth+PULL,width),angle_seat)
                chairs.append({"id": "shop/"+chair, "table": name, "rear":rear, "eye":[*head,1.20],
                               "center":center.tolist(), "axis":axis.tolist(), "size":[width,depth],
                               "envelope":envelope,"pull":PULL})
    return f, {"chairs":chairs,"tables":tables,"layout":layout,"pulled":pulled}


@lru_cache(maxsize=2)
def _leaves(divisions):
    step = math.pi/(2*divisions)
    leaves = [leaf_at(i*step) for i in range(divisions+1)]
    # 采样角间的门尖最大可能位移。余量也要大于它，才判定整个扫角安全。
    return leaves, 2*math.hypot(DOOR_WIDTH,.5*DOOR_DEPTH)*math.sin(step/4)


def _separation(poly, other):
    """对两矩形沿分离轴找最小分离余量。负值表示穿入深度。"""
    gaps = []
    for shape in (poly,other):
        for a,b in zip(shape[:2],shape[1:3]):
            x,y = b[0]-a[0],b[1]-a[1]
            scale = math.hypot(x,y)
            p = [(z[0]*x+z[1]*y)/scale for z in poly]
            q = [(z[0]*x+z[1]*y)/scale for z in other]
            gaps.append(max(min(q)-max(p),min(p)-max(q)))
    return max(gaps)


def _contact(back, other, movement):
    """门扇固定在观察角度时，椅背沿运动方向最早、最迟接触门扇的行程分数。"""
    start, stop = 0., 1.
    for shape in (back,other):
        for a,b in zip(shape[:2],shape[1:3]):
            axis = np.array(b)-a
            shift = float(axis@movement)
            left = np.asarray(back)@axis
            right = np.asarray(other)@axis
            lo, hi = right.min()-left.max(),right.max()-left.min()
            if abs(shift)<1e-12:
                if lo>0 or hi<0:
                    return None
            else:
                enter, leave = sorted([lo/shift,hi/shift])
                start, stop = max(start,enter),min(stop,leave)
    return (float(start),float(stop)) if start<=stop else None


def door_clearances(scene):
    """对内开 0 至 90° 的扇，算与墙、门框、门楣和地板最小的平面间隔下界。"""
    p=scene.parts
    leaf=p["shop/door"]
    origin=np.asarray(leaf["center"])-.5*leaf["size"][0]*np.asarray(leaf["axes"][0])
    if (math.dist(origin[:2],HINGE)>.00005 or
            math.dist(leaf["size"][:2],[DOOR_WIDTH,DOOR_DEPTH])>.00005):
        raise ValueError("实物门轴或门宽偏离试验设定")
    lo,hi=bounds(leaf)
    # 对任意开角，扇上任一点的 y 至少等于轴线 y 减半厚。该下界在关门时达到。
    gap={"floor":lo[2]-bounds(p["shop/ground"])[1][2],
         "lintel":bounds(p["shop/lintel"])[0][2]-hi[2]}
    for side in (-1,1):
        for group in ("doorframe","front"):
            key=f"shop/{group}/{side}"
            gap[key]=origin[1]-.5*leaf["size"][1]-bounds(p[key])[1][1]
        # 两块铰链的外边接框，内边恰好到轴线。铰片在轴的左后侧，开扇扫过右前方。
        low,high=bounds(p[f"shop/hinge/{side}"])
        frame_top=bounds(p["shop/doorframe/-1"])[1][1]
        if math.dist(high[:2],origin[:2])>.00005 or abs(low[1]-frame_top)>.00005:
            raise ValueError("铰片和门框或门轴脱开")
    return {k:float(v) for k,v in gap.items()}


def check_arrivals(scene,slide,chairs,*,retain_samples=False):
    """逐座量到达和就坐空间。后到的人须绕过已坐下的人与其已收好的椅子。

    先走到拉开椅子与桌边之间，再用相同肩宽量座面、靠背、腿和桌底余量。
    手脚动作未做骨骼模拟，按明确的占位尺寸复核几何。
    """
    body=.416
    leg_height=.18
    floor_tol=.00008
    parts=scene.parts
    opened={k:part_mesh(p) for k,p in slide.parts.items()}
    occupied={k:part_mesh(p) for k,p in scene.parts.items()}
    def order(chair):
        x,y=chair["center"]
        dx,dy=chair["axis"]
        # 从桌边靠过道的一头进座。先入座较远一把，避免被近侧已坐的人截住。
        return chair["table"],dx,dy,(y if dx else -x)
    rows=[]
    for chair in sorted(chairs,key=order):
        key=chair["id"]
        table="shop/table/"+chair["table"]
        platform=parts[table+"/top"]
        seat,back,guest=[parts[key+"/"+name] for name in ("seat","back","guest")]
        free=slide.parts[key+"/seat"]
        ax=np.array(free["axes"][0][:2])
        center=np.array(seat["center"][:2])
        far=np.array(free["center"][:2])
        target=np.array(platform["center"][:2])
        edge=.5*np.dot(np.abs(ax),platform["size"][:2])
        opening=float((far-target)@ax-.5*free["size"][0]-edge)
        stand=far-ax*(opening+free["size"][0])*.5
        path=[(0.,-.67,0.),(0.,2.02,0.)]
        if abs(ax[0])>.5:
            path.extend([(0.,3.45,0.),(stand[0],3.45,0.)])
        elif chair["table"]=="A":
            # 门扇与东桌端之间仅有 43.3 厘米。绕到西侧，从更宽的通道入座。
            passage=(bounds(parts["shop/west"])[1][0]+bounds(platform)[0][0])*.5
            path.extend([(0.,4.02,0.),(passage,4.02,0.),(passage,stand[1],0.)])
        else:
            path.extend([(.63,2.02,0.),(.63,stand[1],0.)])
        path.append((*stand,0.))
        route=audit_route(list(opened.values()),path,radius=body/2,height=1.83,eye=1.56,spacing=.08)
        seat_z=bounds(seat)[1][2]
        guest_z=bounds(guest)[0][2]
        top_z=bounds(platform)[0][2]
        thigh_space=float(top_z-seat_z-leg_height)
        body_space=float(.5*(seat["size"][1]-body))
        back_space=float((np.array(back["center"][:2])-guest["center"][:2])@ax
                         -.5*(back["size"][0]+guest["size"][0]))
        front_space=float((np.array(guest["center"][:2])-target)@ax-.5*guest["size"][0]-edge)
        # 膝前缘在座心前 47 厘米。检查从拉出位置收到桌边的整段，不能碰桌腿。
        first,last=center-.47*ax,far+.115*ax
        legs=footprint((first+last)*.5,(math.dist(first,last),body),math.atan2(ax[1],ax[0]))
        supports=[k for k in parts if k.startswith(table+"/") and not k.endswith("/top")]
        collisions=[k for k in supports if not _separate(
            legs,footprint(parts[k]["center"],parts[k]["size"]),.02)]
        real_support=all(abs(bounds(parts[f"{key}/leg/{i}/{j}"])[0][2]-
                             bounds(parts["shop/ground"])[1][2])<floor_tol
                         for i in (-1,1) for j in (-1,1))
        ok=(route["ok"] and opening>=body and min(body_space,front_space,back_space,thigh_space)>=0.
            and abs(guest_z-seat_z)<floor_tol and not collisions and real_support)
        rows.append({"id":key,"ok":bool(ok),"standing_gap":opening,"seat_side_margin":body_space,
                     "knee_margin":thigh_space,"seat_to_back":back_space,"seat_to_table":front_space,
                     "shoulder":body,"thigh_height":leg_height,"chair_feet_supported":bool(real_support),
                     "leg_conflicts":collisions,"path":path,"route":route if retain_samples else compact(route)})
        for k,m in occupied.items():
            if k.startswith(key+"/"):
                opened[k]=m
    return rows


def check_seating(layout, *, actual=None, actual_open=None, curtain=False, retain_samples=False):
    """比较门扇连续扫掠、全体椅背外拉、满座送餐路线和四个座位的视线。

    actual 为满座三维实件，actual_open 为椅子全部拉开的实件。
    """
    f, meta = build_seating(layout,curtain=curtain)
    pulled, _ = build_seating(layout,pulled=True,curtain=curtain)
    scene = actual if actual is not None else f
    slide = actual_open if actual_open is not None else pulled
    if set(scene.parts)!=set(f.parts) or set(slide.parts)!=set(pulled.parts):
        raise ValueError("满座或拉椅场景与对应试件不符")
    issues, seats = [], meta["chairs"]
    frame_gaps=door_clearances(scene)
    for name,gap in frame_gaps.items():
        if gap<.001:
            issues.append({"code":"DOOR_HITS_FRAME","id":name,"gap":gap})
    table_shapes = {name:footprint(t["center"],t["size"]) for name,t in meta["tables"].items()}
    counter = scene.parts["shop/counter/top"]
    fixed = footprint(counter["center"],counter["size"])
    leaves, tolerance = _leaves(90)
    checks = []
    envelopes = []
    for i,chair in enumerate(seats):
        key = chair["id"]
        occupied = scene.parts[key+"/seat"]
        free = slide.parts[key+"/seat"]
        rear0, rear1 = (np.asarray(q.parts[key+"/back"]["center"]) for q in (scene,slide))
        motion = (np.asarray(free["center"])-occupied["center"])[:2]
        horizontal_move = np.array(chair["axis"])*PULL
        if (math.dist(motion,horizontal_move)>.00005 or math.dist((rear1-rear0)[:2],motion)>.00005 or
                math.dist(free["size"],occupied["size"])>.00005):
            raise ValueError(f"{key} 未按量尺完整拉出")
        # 由实件重算拉动范围。门扇同时对照座面和实际椅背。
        center = (np.array(occupied["center"][:2])+free["center"][:2])*.5
        yaw = math.atan2(occupied["axes"][0][1],occupied["axes"][0][0])
        sweep = footprint(center,(occupied["size"][0]+PULL,occupied["size"][1]),yaw)
        envelopes.append(sweep)
        if not _covered(sweep,ROOM):
            issues.append({"code":"ROOM_EDGE","id":key})
        if not _separate(sweep,fixed,.02):
            issues.append({"code":"COUNTER_BUSY","id":key})
        for name,shape in table_shapes.items():
            if not _separate(sweep,shape,.02):
                issues.append({"code":"HIT_TABLE","id":key,"other":name})
        for j,prior in enumerate(envelopes[:-1]):
            if not _separate(sweep,prior,.02):
                issues.append({"code":"HIT_CHAIR","id":key,"other":seats[j]["id"]})
        scores = [_separation(sweep,shape) for shape in leaves]
        best = int(np.argmin(scores))
        margin = scores[best]
        checks.append({"id":key,"measured_pull":float(np.linalg.norm(motion)),
                       "worst_angle_deg":best,"margin":margin,"envelope":sweep})
        if margin <= tolerance:
            rear = footprint(rear0,scene.parts[key+"/back"]["size"],yaw)
            contact = _contact(rear, leaves[best],motion)
            item = key+"/back" if contact else key+"/seat"
            conflict = {"code":"DOOR_HITS_CHAIR" if margin < 0 else "DOOR_UNRESOLVED",
                        "id":item,"angle_deg":best,"deficit":float(max(0.,-margin))}
            if contact:
                conflict["contact_pull_m"] = [PULL*t for t in contact]
                conflict["location"] = (rear0 + .5*sum(contact)*(rear1-rear0)).tolist()
            issues.append(conflict)
    arrivals=check_arrivals(scene,slide,seats,retain_samples=retain_samples)
    for arrival in arrivals:
        if not arrival["ok"]:
            issues.append({"code":"SEAT_UNREACHABLE","id":arrival["id"],
                           "causes":arrival["route"]["issues"],"leg_conflicts":arrival["leg_conflicts"]})
    idx = MeshIndex(scene.meshes())
    # 送餐时门完全打开，人物量尺带托盘共宽 0.77 米，抵达桌边半米左右。
    a = meta["tables"]["A"]
    tx,ty = a["center"]
    serve_a = ([(*p,0.) for p in ((.14,4.48),(.14,ty+.18),(tx+.86+.5,ty+.18))]
               if layout["turned"] else [(tx,4.15,0.),(tx,ty+.86+.5,0.)])
    routes = {"进店":[(0.,-.67,0.),(0.,1.99,0.),(0.,4.48,0.)],
              "A":KITCHEN+serve_a,
              "B":KITCHEN+[(.14,4.48,0.),(.14,3.60,0.),(2.38-.86-.5,3.6,0.)]}
    route_reports = {}
    for label,route in routes.items():
        report = audit_route(idx,route,radius=RADIUS,height=1.85,spacing=.075)
        if not report["ok"]:
            issues.append({"code":"SERVICE_BLOCKED","id":label,"causes":report["issues"]})
        route_reports[label] = report if retain_samples else compact(report)
    views = []
    for seat in seats:
        if seat["table"]!="B":
            continue
        # 视点在头部占位体东侧前缘，保留同桌其他人的头肩体积。
        eye = list(scene.parts[seat["id"]+"/head"]["center"])
        eye[0] += .115
        eye[2] = 1.20
        side = -1 if eye[1] < 3.60 else 1
        target = [10., 3.60+side*3.35,-.26]
        result = sightline(idx,eye,target)
        frame_z = eye[2]+(4.27-eye[0])/(target[0]-eye[0])*(target[2]-eye[2])
        views.append({"id":seat["id"],"eye":eye,"target":target,"sill_plane_z":frame_z,
                      "ok":result["ok"],"first":result["first"]})
        if not result["ok"]:
            issues.append({"code":"VIEW_BLOCKED","id":seat["id"],"first":result["first"]})
    return {"ok":not issues,"layout":layout,"issues":issues,"seats":len(seats),
            "seated":len([p for p in scene.parts if p.endswith("/guest")]),
            "counter":counter["center"],"service":route_reports,"paths":routes,"views":views,
            "arrivals":arrivals,
            "door": {"samples":len(leaves),"max_unmeasured_motion":tolerance,"chairs":checks,
                     "minimum_frame_gaps":frame_gaps,
                     "worst_margin":min(s["margin"] for s in checks)},
            "limits":{"shoulder_diameter":.416,"service_diameter":2*RADIUS,"pull":PULL,
                      "eye_height":1.20,"angle_increment_deg":1,"gap":.02},
            "in_game_verified":False}


def solve_seating():
    """先满足全部使用条件，再优先选无需搬桌和换椅的可行摆法。"""
    versions = [check_seating(q) for q in layouts()]
    feasible = [r for r in versions if r["ok"]]
    if not feasible:
        return {"ok":False,"selected":None,"versions":versions}
    chosen = min(feasible,key=lambda v:(abs(v["layout"]["x"]+2.07),
                 v["layout"]["chair"]!=DEFAULT_SEAT,-v["door"]["worst_margin"]))
    return {"ok":True,"selected":chosen["layout"],"versions":versions}
