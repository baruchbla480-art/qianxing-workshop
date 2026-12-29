"""换梯、抬层、复制与连桥试验。修改先在内存副本计算，确认通过才可落入新稿。

试件为独立的两层剖开模型。第二栋与连桥不放进临水小店成品。
"""
from __future__ import annotations

import copy
import math
import numpy as np

from .clearance import MeshIndex, audit_route, sightline
from .fixtures import Fixture, bounds, compact, ends

HALF_W, HALF_D = 3.75, 4.15
BRIDGE_Y = -3.04
ROOF = 2.82
TOL = .00008
BASE = "河岸"


def initial(*, lamp_x=3.43):
    """原楼带一座连往固定岸台的桥，壁灯是手摆位置，调用联动不移动它。"""
    return {"schema": "waterfront.stair-lab.1", "revision": 1,
            "style": {"window": 1.42, "roof": "teal", "trim": "oak"},
            "buildings": {"A": {"x": 0., "height": 3.24, "kind": "straight",
                                "lamp": [lamp_x,.31,3.79], "overrides": {}, "cap": False}},
            "connections": [{"id": "A岸", "from": [BASE,"east"], "to": ["A","west"]}],
            "history": [{"id": "初建", "revision": 1}]}


def _spec(key, ob):
    H, x, kind = ob["height"], ob["x"], ob["kind"]
    # 上下两跑共用同一阶高，超出可用长度时拒绝而不削短落脚区。
    n = math.ceil(H / .185 - 1e-9)
    if kind == "turn" and n % 2:
        n += 1
    if not (2.94 <= H <= 3.96):
        raise ValueError(f"{key} 层高 {H:g} 超出本试件 2.94 至 3.96 米的工作范围")
    if kind == "straight":
        flights = [(x-1.91, -2.9, 2.5, 0., H, n)]
        hole = [x-2.73, x-1.09, -2.90, 2.50]
    elif kind == "turn":
        flights = [(x+.22, -1.52, 1.45, 0., H/2, n//2),
                   (x+1.90, 1.45, -1.52, H/2, H, n//2)]
        hole = [x-.60, x+2.72, -1.52, 2.94]
    else:
        raise ValueError("未知楼梯类型")
    run = abs(flights[0][1]-flights[0][2])/flights[0][5]
    if not .24 <= run <= .385:
        raise ValueError(f"{key} 踏面 {run:.3f} 米超出本试件的 0.24 至 0.385 米范围")
    return {"steps": n, "rise": H/n, "going": run, "flights": flights, "hole": hole,
            "anchors": {"start": key+"/base", "end": key+"/deck",
                        "landing": key+"/turn/pad" if kind=="turn" else None}}


def _socket(state, node):
    key, side = node
    if key == BASE:
        if side != "east":
            raise ValueError("岸台只有东边的连接口")
        return [-7.95, BRIDGE_Y, 3.24]
    obj = state["buildings"][key]
    return [obj["x"]+{"east":HALF_W,"west":-HALF_W}[side], BRIDGE_Y, obj["height"]]


def _rebind(state, new):
    occupied = set(tuple(edge[q]) for edge in state["connections"] for q in ("from","to"))
    options = []
    for old in state["buildings"]:
        if old == new:
            continue
        left, right = sorted((old,new), key=lambda k: state["buildings"][k]["x"])
        a, b = [left,"east"], [right,"west"]
        if tuple(a) in occupied or tuple(b) in occupied:
            continue
        p, q = _socket(state,a), _socket(state,b)
        span = q[0]-p[0]
        if 1.0 <= span <= 5.2 and abs(q[2]-p[2]) <= .20*span:
            options.append((span, a, b))
    if not options:
        raise ValueError(f"{new} 未找到空闲且能接上的对岸平台，原连接不复制")
    _, a, b = min(options)
    state["connections"].append({"id": a[0]+b[0], "from": a, "to": b})


def propose(state, operation):
    """生成独立状态。发现重复操作号、过期版本、无对岸接点和不安全楼高时拒绝。"""
    if operation.get("revision") != state["revision"]:
        raise ValueError("试验稿已变，请重新选中对应的楼")
    if not operation.get("id") or any(k["id"] == operation["id"] for k in state["history"]):
        raise ValueError("操作号缺失或已用")
    result = copy.deepcopy(state)
    action = operation["action"]
    key = operation.get("target")
    if action != "common":
        obj = result["buildings"][key]
    if action == "turn":
        obj["kind"] = "turn"
    elif action == "raise":
        obj["height"] = round(obj["height"]+operation["delta"], 7)
    elif action == "copy":
        name = operation["name"]
        if not isinstance(name,str) or not name.isascii() or not name.isalpha() or name in result["buildings"]:
            raise ValueError("楼号必须为独立的英文字母")
        delta = operation["x"]-obj["x"]
        if any(abs(b["x"]-operation["x"]) < 2*HALF_W for b in result["buildings"].values()):
            raise ValueError("副楼与原楼位置重叠")
        new = copy.deepcopy(obj)
        new["x"] += delta
        new["lamp"][0] += delta
        result["buildings"][name] = new
        _rebind(result,name)
    elif action == "refine":
        # 窗的几何与楼层上移的屋顶色独立锁定。扶手顶挂件仍跟随扶手接点。
        obj["overrides"].update(roof="red", window=1.04, window_trim="gold")
        obj["cap"] = True
    elif action == "common":
        result["style"].update(window=1.86, trim="lagoon", roof="blue")
        for q in result["buildings"].values():
            q["height"] = round(q["height"]+operation["delta"], 7)
    else:
        raise ValueError(f"不支持此试验操作 {action}")
    for name, building in result["buildings"].items():
        _spec(name, building)
    result["revision"] += 1
    result["history"].append(copy.deepcopy(operation))
    return result


def scenarios():
    """先建、换梯、抬层、复制、精修，再在重开后改单栋和改共用结构。"""
    return [dict(action="turn",target="A",id="折返",revision=1),
            dict(action="raise",target="A",id="抬楼",delta=.36,revision=2),
            dict(action="copy",target="A",id="对岸复制",name="B",x=11.5,revision=3),
            dict(action="refine",target="B",id="红顶和锁窗",revision=4),
            dict(action="raise",target="B",id="只改副楼",delta=.18,revision=5),
            dict(action="common",id="同步结构",delta=.18,revision=6)]


def _floor(f, k, ob, spec, style):
    x, H = ob["x"], ob["height"]
    def box(name,*args,**kw):
        return f.box(k+"/"+name,*args,**kw)
    box("base",(x,0,-.12),(2*HALF_W,2*HALF_D,.24),"stone",walk=True)
    a,b,y0,y1 = spec["hole"]
    for name, l,r,s,t in (("west",x-HALF_W,a,-HALF_D,HALF_D),
                           ("east",b,x+HALF_W,-HALF_D,HALF_D),
                           ("front",a,b,-HALF_D,y0),("back",a,b,y1,HALF_D)):
        box("deck/"+name,((l+r)*.5,(s+t)*.5,H-.10),(r-l,t-s,.20),"cream",walk=True,
            link=k+"/deck")
    # 主结构只做剖开试件，留出栏杆、洞口、连桥和壁灯的观察方向。
    for side in (-1,1):
        for front in (-1,1):
            label = f"{side}_{front}"
            box("pillar/"+label,(x+side*3.60,front*4.0,(H+ROOF)/2),(.25,.25,H+ROOF),"walnut")
            box("plinth/"+label,(x+side*3.60,front*4.0,.15),(.30,.30,.30),"slate")
        box(f"fascia/{side}",(x,side*4.0,H-.15),(7.50,.25,.30),style["trim"])
        box(f"roof/join/{side}",(x+side*3.6,0,H+ROOF-.11),(.24,8.04,.22),"wood")
    for edge in (-1,1):
        box(f"roof/trim/{edge}",(x,edge*4.03,H+ROOF+.075),(7.96,.53,.15),style["roof"],
            locks=("colour",) if "roof" in ob["overrides"] else (),link=k+"/wall/crown")
    box("wall/crown",(x,3.99,H+ROOF-.12),(7.50,.26,.24),"wood")
    box("roof/gutter",(x,4.28,H+ROOF+.013),(8.08,.068,.087),"gold")
    # 整块锁窗在一楼，底面和侧边各跟着建立的窗洞分件。
    wx = x-.28
    w = style["window"]
    freeze = ("colour","transform","shape") if "window" in ob["overrides"] else ()
    for i in (-1,1):
        box(f"window/sill/{i}",(wx,-4.00,1.51+i*.645),(w+.16,.20,.09),
            style.get("window_trim","oak"),locks=freeze)
        box(f"window/side/{i}",(wx+i*(w/2+.04),-4.00,1.51),(.08,.16,1.20),
            style.get("window_trim","oak"),locks=freeze)
        end = wx+i*(w/2+.08)
        box(f"panel/jamb/{i}",((end+wx+i*1.36)*.5,-4.00,1.51),
            (abs(wx+i*1.36-end),.13,1.38),"salt")
    box("window/cross",(wx,-4.00,1.51),(.048,.138,1.2),style.get("window_trim","oak"),locks=freeze)
    box("panel/bottom",(wx,-4.00,.41),(2.72,.136,.82),"sky")
    box("panel/top",(wx,-4.,(2.20+H-.3)/2),(2.72,.136,H-.3-2.2),"sky")
    box("wall/lantern",(x+2.97,.31,(H+ROOF)/2),(.17,.17,H+ROOF),"wood")
    lx,ly,lz = ob["lamp"]
    box("lamp/shade",(lx,ly,lz),(.32,.31,.43),"amber",locks=("transform",))
    box("lamp/top",(lx,ly,lz+.237),(.37,.36,.044),"walnut",locks=("transform",))
    box("lamp/arm",((lx+x+2.97)/2,ly,lz+.305),(abs(x+2.97-lx)+.055,.065,.095),"walnut",
        locks=("transform",))


def _stairs(f, k, ob, spec):
    path, rails = [], []
    def box(name,*args,**kw):
        return f.box(k+"/"+name,*args,**kw)
    def beam(name,*args,**kw):
        return f.beam(k+"/"+name,*args,**kw)
    for flight, (x, a, b, low, high, count) in enumerate(spec["flights"]):
        step, rise = (b-a)/count, (high-low)/count
        if not flight:
            path.extend([[x,a-.68,low],[x,a,low]])
        else:
            path.extend([[x,a+.72,low],[x,a,low]])
        path.append([x,b,high])
        for i in range(count):
            part = f"steps/{flight}/{i:02d}"
            box(part,(x,a+(i+.5)*step,low+(i+.5)*rise),(1.44,abs(step),rise),
                "oak" if i % 2 == 0 else "plank",walk=True,link=k+"/flight/"+str(flight))
        for side in (-1,1):
            code = f"{flight}/{side}"
            sx = x+side*.53
            beam("stringer/"+code,(sx,a,low-.12),(sx,b,high-.12),.116,.151,"wood")
            px = x+side*.65
            p, q = (px,a,low+1.02), (px,b,high+1.02)
            obj = beam("rail/"+code,p,q,.092,.090,"teal", link=k+"/flight/"+str(flight))
            rails.append({"id":obj["id"], "a":p,"b":q})
            for j in range(0,count+1):
                if j not in (0,count) and j % 3:
                    continue
                base = low+j*rise
                box(f"baluster/{code}/{j:02d}",(px,a+j*step,base+.51),(.076,.076,1.02),"wood")
            if ob["cap"] and side == -1 and flight == len(spec["flights"])-1:
                # 可拆的顶端精修件，单独变色或加花，不改变楼梯与楼板的身份。
                box("inlay/cap",(px,b,high+1.095),(.145,.145,.064),"gold",
                    role="inlay",locks=("colour","shape"),link=obj["id"])
                detail = box("inlay/crest",(px,b,high+1.152),(.092,.092,.05),"red",
                             yaw=math.pi/4,role="inlay",locks=("colour","shape"),link=obj["id"])
                if "cap_taper" in ob:
                    detail["taper"] = ob["cap_taper"]
        if flight == 0 and ob["kind"] == "turn":
            l,r,_,back = spec["hole"]
            box("turn/pad",((l+r)/2,(b+back)/2,high-.095),(r-l,back-b,.19),"plank",walk=True)
            for s in (-1,1):
                at = (l+r)*.5+s*1.49
                box(f"turn/leg/{s}",(at,back-.14,(high-.19)/2),(.14,.14,high-.19),"walnut")
                box(f"turn/guard/{s}",(at,back-.14,high+.51),(.076,.076,1.02),"wood")
                beam(f"turn/side/{s}",(at,b,high+1.02),(at,back-.14,high+1.02),
                     .092,.09,"teal")
            beam("turn/back",(l+.17,back-.14,high+1.02),(r-.17,back-.14,high+1.02),.092,.09,"teal")
            beam("turn/gap",(x+.65,b,high+1.02),(x+1.68-.65,b,high+1.02),.092,.09,"teal")
            path.append([x,b+.72,high])
        else:
            path.append([x,b+math.copysign(.68,step),high])
    return path, rails


def build(state):
    """给每个实例计算自己的楼梯与洞口，桥的端点独立从两边的当前楼层读取。"""
    f = Fixture()
    report = {"buildings":{}, "bridges":{}}
    for k,ob in state["buildings"].items():
        style = {**state["style"], **ob["overrides"]}
        spec = _spec(k,ob)
        _floor(f,k,ob,spec,style)
        path, rails = _stairs(f,k,ob,spec)
        report["buildings"][k] = {**spec,"route":path,"rails":rails}
    f.box("bank/base",(-9.,BRIDGE_Y,3.10),(2.1,2.10,.28),"stone",walk=True)
    for edge in state["connections"]:
        part = "bridge/"+edge["id"]
        a, b = _socket(state,edge["from"]), _socket(state,edge["to"])
        if b[0] <= a[0] or abs(b[2]-a[2]) > .2*(b[0]-a[0]):
            raise ValueError(f"{part} 连接后坡度或方向超出可用范围")
        f.beam(part+"/deck",a,b,1.44,.18,"oak",align_top=True,walk=True,link=edge)
        for side in (-1,1):
            x,y,z = a
            u,v,w = b
            bar = y+side*.65
            f.beam(part+f"/rail/{side}",(x,bar,z+1.02),(u,bar,w+1.02),.09,.09,"teal")
            for j in range(5):
                f.box(part+f"/post/{side}/{j}",(x+(u-x)*j/4,bar,z+(w-z)*j/4+.51),
                      (.078,.078,1.02),"wood")
        report["bridges"][part] = {"endpoints":[a,b],"link":edge,
                                   "route":[[a[0]-.36,a[1],a[2]],a,b,[b[0]+.36,b[1],b[2]]]}
    return f, report


def measure(state, actual, *, retain_samples=False):
    """对实际网格再次测位。actual 为 Fixture 或 Blender 重开后读取的部位字典。"""
    expected, specs = build(state)
    if set(expected.parts) != set(actual.parts):
        raise ValueError("实物与本版部位表不同")
    p = actual.parts
    idx = MeshIndex(actual.meshes())
    results = {"ok":True,"revision":state["revision"],"buildings":{},"bridges":{},
               "parts":len(p),"in_game_verified":False,"issues":[]}
    def check(value, message):
        if not value:
            results["ok"] = False
            results["issues"].append(message)
    for k, spec in specs["buildings"].items():
        ob = state["buildings"][k]
        h, x = ob["height"], ob["x"]
        flight_tops, hand_errors, joints = [], [], []
        for n, (sx,a,b,lo,hi,count) in enumerate(spec["flights"]):
            z = []
            old = a
            for i in range(count):
                lower, upper = bounds(p[f"{k}/steps/{n}/{i:02d}"])
                start, end = (lower[1],upper[1]) if b>a else (upper[1],lower[1])
                joints.append(abs(start-old))
                old = end
                z.append(float(upper[2]))
            joints.extend((abs(old-b),abs(z[-1]-hi)))
            flight_tops.append(z)
        actual_rises = np.diff([0.,*[z for flight in flight_tops for z in flight]])
        check(abs(actual_rises-spec["rise"]).max() < TOL, k+" 阶高不连续")
        if ob["kind"]=="turn":
            low, high = bounds(p[k+"/turn/pad"])
            joints.extend([abs(high[2]-h*.5),abs(low[1]-spec["flights"][0][2]),
                           abs(low[1]-spec["flights"][1][1])])
        for rail in spec["rails"]:
            u,v = ends(p[rail["id"]])
            hand_errors.extend([math.dist(u,rail["a"]),math.dist(v,rail["b"])])
            run = int(rail["id"].split("/")[2])
            side = rail["id"].split("/")[-1]
            flight = spec["flights"][run]
            for j in range(flight[5]+1):
                key=f"{k}/baluster/{run}/{side}/{j:02d}"
                if key not in p:
                    continue
                pt = p[key]["center"]
                lower, upper = bounds(p[key])
                hand_errors.extend([abs(lower[2]-(flight[3]+j*spec["rise"])),
                                    math.dist([*pt[:2],upper[2]], u+(v-u)*(j/flight[5]))])
        check(max(joints)<TOL and max(hand_errors)<TOL,k+" 平台、楼层或扶手未接合")
        deck_ids = [j for j in p if j.startswith(k+"/deck/")]
        slabs = MeshIndex([m for m in actual.meshes() if m["id"] in deck_ids])
        # 用楼板的真实三角面查旧洞和新洞。在洞内、洞口四边外都留出探针。
        holes = {}
        for kind in ("straight","turn"):
            l,r,a,b = _spec(k,{**ob,"kind":kind})["hole"]
            inside = [(xx,yy) for xx in np.linspace(l+.02,r-.02,7) for yy in np.linspace(a+.02,b-.02,9)]
            outside = [(xx,yy) for xx in (l-.015,r+.015) for yy in np.linspace(a,b,5)]
            outside.extend((xx,yy) for xx in np.linspace(l,r,5) for yy in (a-.015,b+.015))
            def floor_hit(xy):
                return sightline(slabs,(*xy,h+.15),(*xy,h-.32))["first"] is not None
            hits = sum(map(floor_hit,inside))
            edge = sum(map(floor_hit,outside))
            holes[kind] = {"inside":len(inside),"floor_hits":hits,
                           "outside":len(outside),"edge_hits":edge}
            check(hits==(0 if kind==ob["kind"] else len(inside)) and edge==len(outside),
                  k+" "+kind+" 洞口或补板异常")
        roof_bottom = bounds(p[k+"/roof/trim/1"])[0][2]
        wall_top = bounds(p[k+"/wall/crown"])[1][2]
        check(abs(roof_bottom-wall_top)<TOL and abs(roof_bottom-h-ROOF)<TOL,k+" 屋顶脱开")
        if ob["cap"]:
            cap = p[k+"/inlay/cap"]
            parent = p[cap["link"]]
            check(abs(bounds(cap)[0][2]-(ends(parent)[1][2]+.045))<.003,k+" 精修盖脱开")
        route = audit_route(idx, spec["route"], radius=.35, height=1.83, max_step=.21)
        check(route["ok"], k+" 楼梯路线被挡")
        results["buildings"][k] = {"anchors": spec["anchors"],"opening":spec["hole"],
            "holes":holes,"height":h,"steps":spec["steps"],"going":spec["going"],
            "rise":float(max(actual_rises)),"last_treads":[flight[-1] for flight in flight_tops],
            "roof_z":float(roof_bottom),"roof_rgb":p[k+"/roof/trim/1"]["colour"],
            "roof_gap":float(abs(roof_bottom-wall_top)), "joint_error":float(max(joints)),
            "handrail_error":float(max(hand_errors)), "handrail_checks":len(hand_errors),
            "lamp":p[k+"/lamp/shade"]["center"],"window_width":p[k+"/window/sill/1"]["size"][0]-.16,
            "route":route if retain_samples else compact(route)}
    for k, spec in specs["bridges"].items():
        a,b = ends(p[k+"/deck"],top=True)
        error = max(math.dist(u,v) for u,v in zip((a,b),spec["endpoints"]))
        route = audit_route(idx, spec["route"],radius=.35,height=1.83,max_step=.21)
        check(error<TOL and route["ok"], k+" 桥端错位或被挡")
        results["bridges"][k] = {"max_end_error": error,"measure":[a.tolist(),b.tolist()],
                                  "bind":spec["link"],"route":route if retain_samples else compact(route)}
    return results


def preview(state, operation):
    """返回可读预演。与手摆物冲突时，state 仍为本次输入，预演几何单列。"""
    candidate = propose(state, operation)
    before, _ = build(state)
    after, _ = build(candidate)
    checks = measure(candidate, after)
    a, b = before.parts, after.parts
    changed = sorted(k for k in a.keys() & b.keys() if a[k]!=b[k])
    return {"ok": checks["ok"], "state": candidate if checks["ok"] else copy.deepcopy(state),
            "proposal": candidate, "checks": checks, "added": sorted(b.keys()-a.keys()),
            "removed": sorted(a.keys()-b.keys()), "changed": changed,
            "unchanged": sorted((a.keys()&b.keys())-set(changed))}
