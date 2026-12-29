# 2026-12-26 主对话从机械轮真轴孔·立轴绞盘接入。使用项目内构件和独立实物核对。
"""从实物面、顶点和矩阵重测。校核时不调用 build 或 tooth_profile。"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
import re
from math import pi,tau,atan2,cos,sin,tan,sqrt,radians
import numpy as np
from stage4.kit import geometry, world, tx
from .cq_ref import reference

TOL=0.00005  # 单边 0.05 毫米。两倍为直径容差。
EPS=1.e-6


def require(flag,msg):
    if not flag:
        raise ValueError('轮作实物核验失败，'+msg)


def cross(a,b):
    return a[...,0]*b[...,1]-a[...,1]*b[...,0]


def area(poly):
    return .5*abs(float(cross(poly,np.roll(poly,-1,axis=0)).sum()))


def hull(points):
    slots=sorted(set(map(tuple,np.round(points,8))))
    def chain(seq):
        result=[]
        for c in seq:
            while len(result)>=2:
                a,b=result[-2:]
                if (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])>1.e-11:
                    break
                result.pop()
            result.append(c)
        return result[:-1]
    p=np.asarray(chain(slots)+chain(reversed(slots)),float)
    require(len(p)>=3 and area(p)>1.e-10,'实体投影退化')
    return p


@dataclass
class Part:
    key:str
    poly:np.ndarray
    low:float
    high:float
    color:str

    @property
    def depth(self):
        return self.high-self.low


def angle(d,i,n):
    return (radians(d['phase'])+tau*i/n)*(-1 if d['mirror'] else 1)


def local(points,a):
    return points@np.array([[cos(a),sin(a)],[-sin(a),cos(a)]])


def radial(point,a):
    return point@np.array([[cos(a),-sin(a)],[sin(a),cos(a)]])


def read(d,rows):
    """实测轴长与截面。先消除已声明的整体变换，逐件查两个端盖是否平行。"""
    yaw=radians(d['yaw'])
    c,s=cos(yaw),sin(yaw)
    undo=np.array([[c,-s,0],[s,c,0],[0,0,1.]])
    if d['kind']=='reel':
        undo=undo@np.array([[1.,0,0],[0,0,-1],[0,1,0]])
    data={}
    for row in rows:
        key=row['i'].removeprefix(d['name']+'.')
        require(key not in data,'部件重号 '+key)
        points,faces=geometry(row)
        points=(tx(points,world(row))-d['origin'])@undo
        require(np.isfinite(points).all(),'顶点有非有限值 '+key)
        depth=points[:,1]
        lo,hi=depth.min(),depth.max()
        require(hi-lo>EPS and np.minimum(abs(depth-lo),abs(depth-hi)).max()<TOL,
                '板厚轴方向有误 '+key)
        p=hull(points[:,[0,2]])
        # 各端盖必须有完整三角面，挡住仅存顶点或缺一片面的坏件。
        f=np.asarray(faces,int)
        require(f.ndim==2 and f.shape[1]==3,'只接收三角网格 '+key)
        a,b,c3=points[f].transpose((1,0,2))
        v=abs(np.einsum('ij,ij->i',a,np.cross(b,c3)).sum()/6.)
        require(abs(v-area(p)*(hi-lo))<max(1e-9,1e-4*area(p)*(hi-lo)),'面与体积不闭合 '+key)
        edges=np.vstack((f[:,[0,1]],f[:,[1,2]],f[:,[2,0]]))
        raw=[tuple(sorted(pair)) for pair in edges.tolist()]
        require(len(set(raw))*2==len(raw) and len({tuple(e) for e in edges.tolist()})==len(raw),
                '缺面或法线方向不一致 '+key)
        data[key]=Part(key,p,float(lo),float(hi),row['c'])
    require(len(data)>0,'空模型')
    return data


def grouped(data):
    """按同一截面的面片重组，保留实际几何和面积。不按导出顺序配对。"""
    a=defaultdict(list)
    for k,p in data.items():
        key=re.sub(r'\.(?:mid|L|R|a(?:\.[01])?|b(?:\.[01])?)$','',k)
        a[key].append(p)
    out={}
    for key,parts in a.items():
        if len(parts)==1:
            out[key]=parts[0]
            continue
        cloud=np.vstack([p.poly for p in parts])
        shape=hull(cloud)
        perimeter=np.linalg.norm(np.roll(shape,1,axis=0)-shape,axis=1).sum()
        require(abs(sum(area(p.poly) for p in parts)-area(shape))<=TOL*perimeter,
                '切分缺片或重叠 '+key)
        lo,hi=min(p.low for p in parts),max(p.high for p in parts)
        require(all(abs(p.low-lo)<TOL and abs(p.high-hi)<TOL for p in parts),'同层错位 '+key)
        out[key]=Part(key,shape,lo,hi,parts[0].color)
    return out


def rays(parts,angles):
    """沿指定各方向用半平面裁剪取闭区间，整厚投影查真透孔。"""
    dirs=np.stack((np.sin(angles),np.cos(angles)),axis=1)
    results=[[] for _ in angles]
    for p in parts:
        poly=p.poly
        e=np.roll(poly,-1,axis=0)-poly
        lengths=np.linalg.norm(e,axis=1)
        e=e[lengths>3e-7]/lengths[lengths>3e-7,None]
        base=poly[lengths>3e-7]
        a=cross(e[:,None,:],dirs[None,:,:])
        b=cross(e,base)[:,None]-EPS
        t=np.divide(b,a,out=np.zeros_like(a),where=abs(a)>1e-10)
        lo=np.maximum(0.,np.where(a>1.e-10,t,-np.inf).max(axis=0))
        hi=np.where(a< -1.e-10,t,np.inf).min(axis=0)
        valid=(lo<=hi)&~np.any((abs(a)<=1.e-10)&(b>0.),axis=0)
        for i in np.flatnonzero(valid):
            results[i].append((float(lo[i]),float(hi[i])))
    for i,pairs in enumerate(results):
        joined=[]
        for a,b in sorted(pairs):
            if joined and joined[-1][1]+TOL>=a:
                joined[-1]=(joined[-1][0],max(b,joined[-1][1]))
            else:
                joined.append((a,b))
        results[i]=joined
    return results


def span(bands,a,b):
    return any(x<=a+TOL and y>=b-TOL for x,y in bands)


def gap(bands,a,b):
    return not any(x<b-TOL and y>a+TOL for x,y in bands)


def windows(d,data,inner,outer):
    """透孔穿越整件，轮毂和轮缘连续性另在正中截面复核。"""
    is_reel=d['kind']=='reel'
    solid=d['kind']=='disc'
    n=d['spokes']
    samples=np.linspace(0,tau,720,endpoint=False)
    b=d['bore']/2
    bore_count=24 if is_reel else 2*d['teeth'] if solid else 20
    hole_angles=np.asarray([angle(d,j,bore_count) for j in range(bore_count)]+
                            [angle(d,j+.5,bore_count) for j in range(bore_count)])
    light=[angle(d,i+f,n) for i in range(n) for f in (.32,.50,.68)]
    dirs=np.concatenate((samples,hole_angles,light))
    allrays=rays(data.values(),dirs)
    require(all(a for a in allrays),'轴孔或轴套出现贯穿裂缝')
    hole=np.array([a[0][0] for a in allrays])
    # 轴线上任意朝向，投影最小距离还要用各凸板边上的垂足复核。
    minr=1e9
    for p in data.values():
        poly=p.poly
        e=np.roll(poly,-1,axis=0)-poly
        coeff=np.clip(-np.sum(poly*e,axis=1)/np.sum(e*e,axis=1),0.,1.)
        minr=min(minr,float(np.linalg.norm(poly+e*coeff[:,None],axis=1).min()))
    require(abs(minr-b)<TOL and abs(hole.min()-b)<TOL and hole.max()<=b*1.013+TOL,'轴孔净空或圆度不符')
    result=dict(through_diameter_m=2*minr,hole_radius_max_m=float(hole.max()),
                radius_growth_pct=100*float(hole.max()/b-1),axis_samples=len(dirs))
    if not solid:
        safe0=d['hub']*1.015+.010
        safe1=inner-.014
        slots=allrays[-3*n:]
        hits=[sum(gap(ray,safe0,safe1) for ray in slots[k:k+3]) for k in range(0,3*n,3)]
        require(min(hits)>=1,'至少一个辐窗被封住')
        result.update(open_windows=len(hits),clear_lines_per_window=hits,clear_radial_span_m=safe1-safe0)
    heights=[0] if not is_reel else [d['width']*.5,d['drum']+1.5*d['width']]
    counts=[]
    for h in heights:
        parts=[p for p in data.values() if p.low+EPS<h<p.high-EPS]
        centerline=[angle(d,i,n) for i in range(n)]
        tests=rays(parts,np.concatenate((samples,centerline)))
        for rr in tests:
            require(span(rr,b*1.014,outer if solid else d['hub']-TOL),'轮毂径向有缺口')
            if not solid:
                far=inner/cos(pi/(24 if is_reel else d['teeth']))
                require(span(rr,far+TOL,outer-TOL),'轮缘有裂隙')
        if not solid:
            for rr in tests[-n:]:
                require(span(rr,b*1.014,outer-TOL),'辐端没有连续接住轮毂与轮缘')
            counts.append(n)
    result.update(connected_spokes_by_deck=counts,section_rays=len(heights)*(720+n))
    return result


def distance(ref,poly):
    start=poly[:-1]
    e=poly[1:]-start
    delta=ref[:,None,:]-start[None,:,:]
    t=np.clip(np.sum(delta*e,axis=2)/np.sum(e*e,axis=1),0.,1.)
    dist2=np.sum((delta-t[:,:,None]*e)**2,axis=2)
    return float(np.sqrt(np.max(np.min(dist2,axis=1))))


def arc_at_pitch(side,r):
    for a,b in zip(side,side[1:]):
        if np.linalg.norm(a)-TOL<r<np.linalg.norm(b)+TOL:
            e=b-a
            proj=float(e@a)/(e@e)
            t=-proj+sqrt(max(0,proj*proj+(r*r-a@a)/(e@e)))
            x,y=a+np.clip(t,0.,1.)*e
            return abs(atan2(x,y))*r
    raise ValueError('未穿过分度圆')


def measured_tooth(groups,d,j):
    """从实际分段截面的四角重组单齿，方向为右谷底 → 齿顶 → 左谷底。"""
    n=d['teeth']
    key='t%02d.land.'%j
    sections=sorted((p for k,p in groups.items() if k.startswith(key)),key=lambda v:v.key)
    require(len(sections)>=3,'外齿缺失 '+key)
    a=angle(d,j,n)
    L,R=[],[]
    z=[]
    for p in sections:
        pts=local(p.poly,a)
        bottom,top=pts[:,1].min(),pts[:,1].max()
        low=pts[abs(pts[:,1]-bottom)<=TOL,0]
        high=pts[abs(pts[:,1]-top)<=TOL,0]
        require(len(low)>1 and len(high)>1,'齿侧没有厚实的四边截面 '+p.key)
        s=np.array([[low.min(),bottom],[low.max(),bottom]])
        t=np.array([[high.min(),top],[high.max(),top]])
        if L:
            require(np.linalg.norm(np.array([L[-1],R[-1]])-s,axis=1).max()<TOL,
                    '齿身层间接缝 '+p.key)
        else:
            L.append(s[0]);R.append(s[1])
        L.append(t[0]);R.append(t[1])
        z.extend([p.low,p.high])
        require(abs(p.low+d['width']/2)<TOL and abs(p.high-d['width']/2)<TOL,'齿宽或轴向错位 '+p.key)
    return np.vstack((R,L[::-1])),max(z)-min(z)


def tooth_measure(d,groups):
    m,n=d['module'],d['teeth']
    ref=reference(m,n,d['pressure'],257)
    profiles=[]
    errors=[]
    diam=[]
    roots=[]
    pitches=[]
    widths=[]
    joins=[]
    for j in range(n):
        p,width=measured_tooth(groups,d,j)
        h=len(p)//2
        profiles.append(radial(p,angle(d,j,n)))
        errors.append(distance(ref,p))
        diam.append(2*np.max(np.linalg.norm(p,axis=1)))
        roots.extend(2*np.linalg.norm(p[[0,-1]],axis=1))
        pitches.append(arc_at_pitch(p[:h],m*n/2)+arc_at_pitch(p[h:][::-1],m*n/2))
        widths.append(width)
    for j,p in enumerate(profiles):
        adj=profiles[(j+(-1 if d['mirror'] else 1))%n]
        joins.append(float(np.linalg.norm(adj[-1]-p[0])))
    require(max(joins)<TOL,'邻齿谷底没有合拢')
    for values,goal,title in [(diam,(n+2)*m,'外径'),(roots,(n-2.5)*m,'根径'),
                              (pitches,pi*m/2,'分度圆齿厚弧长'),(widths,d['width'],'齿宽')]:
        require(max(abs(x-goal) for x in values)<=2*TOL,title+'偏离标准值')
    require(max(errors)/m<=.060,'齿廓离参考曲线超过 0.06 模数')
    return dict(teeth=n,reference_points=len(ref)*n,tip_diameter_m=float(max(diam)),
                root_diameter_m=float(min(roots)),pitch_arc_mean_m=float(np.mean(pitches)),
                width_m=max(widths),reference_to_profile_max_mm=max(errors)*1e3,
                error_per_module=max(errors)/m,valley_join_max_mm=max(joins)*1000)


def reel_measure(d,data):
    w,h,b=d['width'],d['drum'],d['bore']*.5
    drum=[p for k,p in data.items() if k.startswith('drum.')]
    require(drum and all(abs(p.low-w)<TOL and abs(p.high-w-h)<TOL for p in drum),'鼓筒没有贴住双盘')
    pins=[p for k,p in data.items() if k.endswith('.stud.lower')]
    bands=[p for k,p in data.items() if k.startswith('band.0.')]
    require(len(pins)==d['spokes'] and bands,'下盘铆钉或鼓箍缺件')
    gap_r=min(float(np.linalg.norm(p.poly,axis=1).min()) for p in pins)-d['barrel']/cos(pi/24)
    gap_y=min(p.low for p in bands)-max(p.high for p in pins)
    require(gap_r>0 and gap_y>0,'下盘铆钉埋在鼓筒或鼓箍中')
    A=np.linspace(0,tau,720,endpoint=False)
    require(all(span(bands,b*1.014,d['barrel']-TOL) for bands in rays(drum,A)),'鼓筒沿轴漏缝')
    deck_center=[]
    for key,target in [('lower',0),('upper',w+h)]:
        flange=[p for k,p in data.items() if k.startswith('flange.'+key+'.')]
        hub=[p for k,p in data.items() if k.startswith('hub.'+key+'.')]
        require(flange and hub and all(abs(p.low-target)<TOL and abs(p.high-target-w)<TOL
                                      for p in flange+hub),'端盘错位 '+key)
        raw=np.vstack([p.poly for p in flange])
        outline=hull(raw)
        deck_center.append((outline.min(axis=0)+outline.max(axis=0))*.5)
        require(abs(np.linalg.norm(outline,axis=1).max()-d['outer'])<TOL,'绞盘轮缘半径不符')
    require(max(np.linalg.norm(m) for m in deck_center)<TOL,'上、下盘偏心')
    wanted=['post','arm','shoe','shaft','crown','screw']
    require(all('handle.'+s in data for s in wanted),'手柄缺件')
    grip=[data['handle.'+s] for s in wanted]
    post,arm,shoe,shaft,crown,screw=grip
    links=[h+2*w-post.low,post.high-arm.low,arm.high-shoe.low,shoe.high-shaft.low,
           shaft.high-crown.low,arm.high-screw.low]
    require(max(abs(x) for x in links)<TOL,'摇柄沿轴方向脱节')
    a=angle(d,.5,d['spokes'])
    start=(b+d['hub'])*.5
    for p,x in zip(grip,[start,(start+d['crank'])/2,d['crank'],d['crank'],d['crank'],start]):
        points=local(p.poly,a)
        center=(points.max(axis=0)+points.min(axis=0))*.5
        require(np.linalg.norm(center-[0.,x])<TOL,'摇柄偏离支点 '+p.key)
    require(abs(min(p.low for p in data.values()))<TOL,'底面未落在原点平面')
    height=max(p.high for p in data.values())
    require(abs(height-(2*w+h+.192+d['grip']))<TOL,'绞盘总高不符')
    return dict(drum_height_m=drum[0].depth,total_height_m=height,flange_radius_m=d['outer'],
                crank_reach_m=d['crank'],axis_offset_mm=1000*max(float(np.linalg.norm(m)) for m in deck_center),
                handle_gap_mm=1000*max(abs(x) for x in links),
                lower_pin_clearance_to_drum_mm=gap_r*1000,lower_pin_clearance_to_band_mm=gap_y*1000)


def inspect(d,rows):
    data=read(d,rows)
    groups=grouped(data)
    is_reel=d['kind']=='reel'
    outer=d['outer']*cos(pi/24) if is_reel else (d['teeth']/2-1.25)*d['module']*cos(pi/d['teeth'])
    result=dict(parts=len(data),closed_solids=len(data),**windows(d,data,outer-d['rim'],outer))
    result.update(reel_measure(d,data) if is_reel else tooth_measure(d,groups))
    return result
