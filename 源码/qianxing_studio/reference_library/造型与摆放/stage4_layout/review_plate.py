"""用重开实物的顶点和测量结果绘制审查图。带问题的预演不覆盖原工程。

python -B -X utf8 源码/stage4_layout/review_plate.py 草稿/第四阶段/Codex/布局/复测-具体编号
"""
from __future__ import annotations

import argparse
from html import escape
import json
import math
from pathlib import Path
import sys

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4_layout.lab_paths import (SOURCE_FILE, SAMPLES, run_dir, lab_version, digest, safe)
from stage4_layout.seating import solve_seating

BG="#FAFAF6"
INK="#173B39"
BLUE="#2468A2"
WARM="#BF381C"
MINT="#20816A"


def hull(points):
    pts = sorted(set(tuple(p) for p in points))
    if len(pts)<=2:
        return pts
    def half(seq):
        result=[]
        for v in seq:
            while len(result)>1:
                a,b=result[-2:]
                if (b[0]-a[0])*(v[1]-b[1])>(b[1]-a[1])*(v[0]-b[0])+1e-9:
                    break
                result.pop()
            result.append(v)
        return result
    return half(pts)[:-1]+half(reversed(pts))[:-1]


def label(q):
    return escape(str(q),quote=True)


class Plot:
    """按米同比例投影，禁止用单边自适应缩放掩盖变化。"""
    def __init__(self, bounds, w=560,h=430,axis=(0,1)):
        l,r,b,t=bounds
        self.w,self.h=w,h
        self.origin=((r+l)*.5,(t+b)*.5)
        self.scale=min((w-22)/(r-l),(h-22)/(t-b))
        self.axis=axis
        self.data=[f'<svg viewBox="0 0 {w} {h}" role="img" xmlns="http://www.w3.org/2000/svg"><rect width="{w}" height="{h}" fill="{BG}"/>']

    def xy(self,p):
        return self.w*.5+(p[0]-self.origin[0])*self.scale,self.h*.5-(p[1]-self.origin[1])*self.scale

    def pts(self,pts):
        return " ".join("%.3f,%.3f"%self.xy(p) for p in pts)

    def shape(self, points, fill="none", stroke=INK, width=.85, note="", extra=""):
        self.data.append(f'<polygon points="{self.pts(points)}" fill="{fill}" stroke="{stroke}" stroke-width="{width}" {extra}><title>{label(note)}</title></polygon>')

    def objects(self,parts,show,*,fill=None,alpha=1.):
        h,v=self.axis
        for k,p in parts.items():
            if not show(k,p):
                continue
            poly=hull([(pt[h],pt[v]) for pt in p["corners"]])
            self.shape(poly,fill or "#"+p["rgb"],"#2A4A454D",.9,k,f'opacity="{alpha}"')

    def line(self,pts,colour=BLUE,width=3.,dash=None,extra=""):
        style=f'stroke-dasharray="{dash}"' if dash else ""
        self.data.append(f'<polyline points="{self.pts(pts)}" fill="none" stroke="{colour}" stroke-linejoin="round" stroke-linecap="round" stroke-width="{width}" {style} {extra}/>')

    def mark(self,p,r=15,colour=WARM):
        x,y=self.xy(p)
        self.data.append(f'<circle cx="{x:g}" cy="{y:g}" r="{r}" stroke="{colour}" stroke-width="3" fill="{colour}" fill-opacity=".12"/>')

    def tag(self,pt,text,colour=INK):
        x,y=self.xy(pt)
        width=sum(15 if ord(c)>255 else 9 for c in str(text))+18
        self.data.append(f'<g transform="translate({x:g},{y:g})"><rect x="{-width*.5:g}" y="-13" width="{width}" height="26" rx="5" fill="{BG}" stroke="{colour}" stroke-opacity=".3"/><text x="0" y="5" text-anchor="middle" font-size="15" fill="{colour}" font-weight="600">{label(text)}</text></g>')

    def finish(self):
        return "".join(self.data)+"</svg>"


def runline(report):
    return [r["point"] for r in report["samples"]]


def stair(data,which):
    plot=Plot((-5,5,-4.52,4.52))
    parts=data["objects"][which]["parts"]
    stats=data["actual"][which]["buildings"]["A"]
    for section in ("base","deck","steps","turn","pillar","baluster","rail"):
        plot.objects(parts,lambda k,p:k.startswith("A/"+section+"/") or k=="A/"+section)
    old=data["actual"]["straight"]["buildings"]["A"]["opening"]
    x,X,y,Y=old
    plot.shape([(x,y),(X,y),(X,Y),(x,Y)],"none",BLUE,1.7,"旧洞位置",'stroke-dasharray="6 5"')
    pts=runline(stats["route"])
    plot.line(pts,"#FFFFFF",6.)
    plot.line(pts,MINT)
    for q in (pts[0],pts[-1]):
        plot.mark(q,5,MINT)
    if which=="turn":
        plot.tag(((x+X)/2,0),"已补回",BLUE)
        plot.tag((1.06,3.46),"转台 1.62 m")
    else:
        plot.tag((1.,2.62),"直梯上层")
        plot.tag((-1.91,-3.76),"起步")
    return plot.finish()


def upstairs(data,which):
    p=Plot((-2.7,2.65,1.1,5.0),axis=(1,2))
    parts=data["objects"][which]["parts"]
    stats=data["actual"][which]["buildings"]["A"]
    for key in ("A/turn/pad","A/deck/front","A/steps/1","A/rail/1","A/baluster/1"):
        p.objects(parts,lambda k,r:k.startswith(key))
    p.objects(parts,lambda k,r:k.startswith("A/lamp/") and min(abs(v[0]-1.9) for v in r["corners"])<.60)
    pts=[[r["point"][1],r["point"][2]] for r in stats["route"]["samples"]
         if abs(r["point"][0]-1.90)<.02]
    upper=[[y,z+1.83] for y,z in pts]
    p.shape([*pts,*upper[::-1]],"#22826B1A","none")
    p.line(upper,MINT,2.4,"6 4")
    p.line(pts,INK,2.)
    p.tag((1.6,4.4),"身高 1.83 m",MINT)
    if which=="lamp":
        low=stats["route"]["lowest"]
        p.mark((.31,3.79),30)
        p.tag((.06,4.54),f'余高 {stats["route"]["minimum_height"]:.3f} m',WARM)
        p.line([(.13,4.39),(.31,4.12)],WARM,1.6)
        p.line([(low["point"][1],low["point"][2]),(low["point"][1],3.575)],WARM,2.0,"4 4")
    else:
        p.tag((.08,4.0),"壁灯在通行带外",MINT)
    return p.finish()


def linked(data):
    p=Plot((-10.4,15.9,-.74,7.52),w=1120,h=380,axis=(0,2))
    parts=data["objects"]["active"]["parts"]
    report=data["actual"]["active"]
    for group in ("base","pillar","fascia","deck","wall","panel","window","roof"):
        p.objects(parts,lambda k,r:k.startswith(("A/"+group,"B/"+group)))
    p.objects(parts,lambda k,r:k.startswith(("bank/","bridge/")))
    for k,offset in (("A",0.),("B",11.5)):
        b=report["buildings"][k]
        p.tag((offset,b["height"]+.64),f'{k} 楼   {b["height"]:.2f} m')
        p.tag((offset,1.48),f'窗宽 {b["window_width"]:.2f} m')
    for k,info in report["bridges"].items():
        a,b=info["measure"]
        p.line([(a[0],a[2]),(b[0],b[2])],MINT,3.)
        p.mark((a[0],a[2]),7,MINT)
        p.mark((b[0],b[2]),7,MINT)
    p.tag((-8.98,2.45),"固定岸台")
    p.tag((5.75,2.82),"重新接桥",MINT)
    return p.finish()


def table(data,which):
    p=Plot((-4.7,5.65,-1.32,7.28))
    parts=data["objects"][which]["parts"]
    check=data["actual"]["seating_rejected" if which in ("seat_bad","seat_before") else "seating"]
    for group in ("water","ground","back","front","doorframe","west","sill","east","counter","tray","hinge"):
        p.objects(parts,lambda k,r:k.startswith("shop/"+group))
    for group in ("/top","/seat","/back","/guest","/head"):
        p.objects(parts,lambda k,r:k.startswith(("shop/seat","shop/table")) and k.endswith(group))
    door=parts["shop/door"]["corners"]
    dw=math.dist(door[0],door[1])
    x,y=tuple(.5*(door[0][j]+door[3][j]) for j in range(2))
    arc=[(x+dw*math.cos(i*.5*math.pi/50),y+dw*math.sin(i*.5*math.pi/50)) for i in range(51)]
    p.shape([(x,y),*arc],"#BF381C15","none")
    p.line(arc,WARM,1.25,"4 3")
    p.objects(parts,lambda k,r:k=="shop/door")
    if which=="seat_bad":
        issue=check["issues"][0]
        p.mark(issue["location"],18)
        p.tag((.84,1.65),"撞椅背",WARM)
        p.line([(-.22,1.49),(.20,1.62)],WARM,1.8)
    elif which=="seat_pull":
        for r in check["arrivals"]:
            p.line(r["path"],BG,5.)
            p.line(r["path"],MINT,2.4)
            p.mark(r["path"][-1],3.6,MINT)
        p.tag((1.42,1.15),"进座",MINT)
    else:
        for k,r in check["service"].items():
            p.line(runline(r),BG,5.5)
            p.line(runline(r),MINT if k!="进店" else INK,2.6)
        for v in check["views"]:
            a,b=v["eye"],v["target"]
            t=(5.47-a[0])/(b[0]-a[0])
            p.line([a,[5.47,a[1]+t*(b[1]-a[1])]],BLUE,1.85,"5 3")
            p.mark(a,3,BLUE)
        p.tag((4.93,3.58),"水景",BLUE)
    p.tag((-2.8,5.17),"吧台")
    p.tag((2.38,3.6),"B")
    p.tag((-2.07,1.92),"A")
    p.tag((0.,-.58),"门口")
    return p.finish()


def threshold(data,which):
    p=Plot((-5.35,5.35,-5.35,5.35))
    parts=data["objects"][which]["parts"]
    check=data["actual"][which]
    for group in ("base","wall","sill","side"):
        p.objects(parts,lambda k,r:k.startswith("gate/"+group))
    pts=runline(check)
    p.line(pts,BG,6.)
    p.line(pts,INK,3.)
    c=WARM if not check["ok"] else MINT
    p.mark((0,0),20,c)
    p.tag((-2.18,-.17),f'高差 {check["max_rise"]:.2f} m',c)
    p.line([(-.52,0.),(-.80,-.07)],c,1.6)
    p.tag((-.49,2.53),"旁路")
    p.tag((2.65,-2.6),"来路")
    return p.finish()


def figure(art,caption):
    return f"<figure>{art}<figcaption>{label(caption)}</figcaption></figure>"


def side(left,right):
    return '<div class="pair">'+left+right+"</div>"


def section(n,name,text,content):
    return f'<section id="p{n}"><h2><small>0{n}</small>{label(name)}</h2><p>{label(text)}</p>{content}</section>'


def build_page(data):
    current=data["actual"]["active"]["buildings"]
    seat=data["actual"]["seating"]
    issue=data["actual"]["seating_rejected"]["issues"][0]
    first,last=issue["contact_pull_m"]
    controls=solve_seating()["versions"]
    if [q["ok"] for q in controls]!=[False,False,True,True]:
        raise ValueError("窄椅或移桌对照已变化，需更新图注")
    worst=100*controls[1]["issues"][0]["deficit"]
    lamp=data["actual"]["lamp"]["buildings"]["A"]["route"]
    defs="""<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>空间试验 · 重开实测</title><style>
*{box-sizing:border-box}body{margin:0 auto;padding:28px 24px 72px;max-width:1220px;background:#F1F2ED;color:#183A37;font:16px/1.75 "Microsoft YaHei UI",sans-serif}
header{padding:4px 0 20px}h1,h2,p,figure{margin:0}h1{font-size:32px}h2{display:flex;gap:12px;align-items:baseline;font-size:23px}small{font-size:14px;color:#527972;letter-spacing:.09em}p{margin:8px 0 16px;max-width:79ch}
nav{position:sticky;top:0;padding:11px 0;background:#F1F2ED;display:flex;gap:8px 18px;flex-wrap:wrap;z-index:1}
a{color:#216D59;text-underline-offset:4px}nav a{font-weight:bold;text-decoration:none}nav a:hover{text-decoration:underline}
section{border-top:1px solid #BCCAC3;padding:22px 0 26px;scroll-margin-top:60px}.pair{display:grid;grid-template-columns:1fr 1fr;gap:18px}
figure{border:1px solid #D5DAD2;border-radius:9px;overflow:hidden;background:#FAFAF6;break-inside:avoid}
figcaption{padding:12px 16px;color:#294B47;border-top:1px solid #D5DAD2;font-size:15px;line-height:1.7}
svg{display:block;width:100%;height:auto}polygon:hover{stroke:#C54425;stroke-width:1.8px}footer{font-size:14px;color:#53695F;overflow-wrap:anywhere}
@media(max-width:900px){body{padding:19px 14px}.pair{grid-template-columns:1fr}nav{font-size:14px;gap:6px 12px}h1{font-size:26px}h2{font-size:20px}}
@media(max-width:375px){nav{font-size:13px;gap:6px 10px}section{scroll-margin-top:77px}}
@media print{nav{display:none}body{padding:0;font-size:13px}section{break-inside:avoid}}
</style><header><small>第四阶段 · 局部空间验证</small><h1>楼梯、门槛与八个座位</h1>
<p>图形来自重新打开的 Blender 试件。按米等比例画出俯视图和剖面图。红圈标出冲突，绿线为实测路线或接点。把鼠标停在构件上可看部位编号。只核对本地几何，未进游戏。</p></header>
<nav><a href="#p1">换梯</a><a href="#p2">连桥与锁窗</a><a href="#p3">壁灯</a><a href="#p4">门槛</a><a href="#p5">拉椅</a><a href="#p6">上菜和水景</a></nav>"""
    body=section(1,"换成折返梯，旧洞补回",
        "相同楼层和视角。蓝色虚线标出旧洞。换梯后，旧洞内的 63 个探针全部落在楼板上。新洞内 63 个探针都穿过，洞口四边外另测 20 个点。",
        side(figure(stair(data,"straight"),"直梯从左侧上楼，共 18 级。"),
             figure(stair(data,"turn"),"两跑各 9 级，中间转台与第 9 级齐平。")))
    body+=section(2,"两栋楼分别改，桥的两端跟着走",
        "复制楼梯后，乙楼重新寻找甲楼东侧接点。重开后单独加高乙楼，再一起改共用结构。金色锁窗保持原宽，红顶随乙楼升高，手修的菱帽保留原形。",
        figure(linked(data),f'甲、乙楼各为 22 级。沿两条楼梯测得最窄净宽分别为 {current["A"]["route"]["minimum_width"]:.3f} 米和 {current["B"]["route"]["minimum_width"]:.3f} 米。'))
    body+=section(3,"同一架楼梯，壁灯挡住上半段",
        "剖面沿折返梯的第二跑切开。浅色带为站在踏面上的人体量尺，绿虚线是头顶。灯位受保护，受阻预演单独保留，原副本没动。",
        side(figure(upstairs(data,"turn"),"原有安全灯位。视线和净高都满足本地量尺。"),
             figure(upstairs(data,"lamp"),f'冲突预演中，灯底最低只留 {lamp["minimum_height"]:.3f} 米。')))
    body+=section(4,"转过 45° 后，仍要从门洞正中量",
        "洞宽 1.20 米，旁路宽 1.18 米。旁路中心偏了 1.20 米，靠门这条边仍离洞口 1 厘米。脚下量五条线。本例沿用旧反例的 35 厘米上限，只用来区分正常门槛和高门槛。",
        side(figure(threshold(data,"gate_bad"),"72 厘米高槛被拦下。蓝绿色的旁路无法替门口垫脚。"),
             figure(threshold(data,"gate_good"),"同角度和同宽门洞，换成 8 厘米门槛后可通过。")))
    access_width=min(q["route"]["minimum_width"] for q in seat["arrivals"])
    body+=section(5,"A 桌和四把椅子一起转，八个座位都能用",
        f"八把椅子都试拉 43 厘米。原摆法把门开到 90° 时，椅背在拉出 {first*100:.1f} 至 {last*100:.1f} 厘米的途中会碰门。另在程序里试了窄椅，仍差 {worst:.1f} 厘米。也可以把 A 桌向西挪 32 厘米。",
        side(figure(table(data,"seat_bad"),"红圈是移动途中的接触点。图中椅背已拉到最外面。"),
             figure(table(data,"seat_pull"),f"转桌 90°，椅背避开门扇。绿线依次进座，先里后外。按肩宽 41.6 厘米量，最窄处 {access_width*100:.1f} 厘米。")))
    paths=seat["service"]
    body+=section(6,"八座坐满，送餐与坐着看水分开查",
        f'两幅图都按满座状态看。绿线从吧台后方到两桌，最窄处 {min(paths[q]["minimum_width"] for q in ("A","B")):.2f} 米。托盘和人共按 0.77 米宽量。蓝色虚线是窗边四个座位从 1.20 米眼高看向装饰水面的视线。',
        side(figure(table(data,"seat_before"),"原摆法在满座后可以送餐，但拉椅过程会卡门。"),
             figure(table(data,"seat_full"),"转桌后门前留空。上菜两条路线和 4 条看水视线全部保留。")))
    return defs+body+f'<footer>Blender {label(data["blender"])}　{len(data["objects"])} 个试验场景　{sum(data["scenes"].values())} 个实件（各场景分别计数）<br>核对文件 SHA-256　{label(data["sha256"])}</footer></html>'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run",type=Path)
    args=parser.parse_args()
    job=run_dir(args.run)
    result=safe(job/"verify.json")
    blend=safe(job/"重开改稿.blend")
    if not result.is_file():
        result=safe(job/"verify_sample.json")
        blend=safe(SAMPLES/SOURCE_FILE,SAMPLES)
    data=json.loads(result.read_text("utf8"))
    if (data.get("code_digest")!=lab_version() or not data["ok"] or data["in_game_verified"] is not False
            or data["sha256"]!=digest(blend) or data["job"]!=job.name):
        raise ValueError("图与实物版本不同，请重新核验")
    page=build_page(data)
    output=safe(job/"空间实测.html")
    with output.open("x",encoding="utf8",newline="\n") as fp:
        fp.write(page)
    print(output)


if __name__=="__main__":
    main()
