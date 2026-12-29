"""店和实际回读件共用的量测。检测只读，输出保留坐标、对象和未测范围。"""
from __future__ import annotations

from collections import Counter
from math import cos,sin,pi
import numpy as np

from stage4_layout import MeshIndex,sightline
from .kit import world,tx,geometry
from .checks import triangles,audit_paths
from .quality import flicker,survey
from .web import measured_views
from .house import THEMES
from .safe import serialize,digest


def visibility_index(rows):
    return MeshIndex([dict(id=k,triangles=f,solid=rows[k]['solid'],walk=rows[k].get('walk',False))
                      for k,f in triangles(rows)])


def in_board(row,board,*,tolerance=.0004):
    """逐三角面裁进指定承板的局部净体。擦表面的相接不算穿插。"""
    return _clip_board(row,board,next(triangles({row['i']:row}))[1],tolerance)


def _clip_board(row,board,t,tolerance,extents=None):
    if board['k']!='box':raise ValueError('第二项须为有平面的板件')
    vm=world(board)
    dims=np.linalg.norm(vm[:3,:3],axis=0)
    if not np.allclose((vm[:3,:3]/dims).T@(vm[:3,:3]/dims),np.eye(3),rtol=0,atol=2e-6):
        raise ValueError('测量板含剪切')
    p=tx(t,np.linalg.inv(vm))
    bound=.5-tolerance/dims
    possible=np.all((p.min(axis=1)<bound)&(p.max(axis=1)>-bound),axis=1)
    points=[]
    for face in p[possible]:
        poly=list(face)
        for a in range(3):
            for direction in (1,-1):
                if not poly:break
                prev=poly[-1];w=direction*prev[a]-bound[a]
                out=[]
                for q in poly:
                    d=direction*q[a]-bound[a]
                    if (w<=0)!=(d<=0):out.append(prev+(q-prev)*w/(w-d))
                    if d<=0:out.append(q)
                    prev=q;w=d
                poly=out
        if len(poly)>=3:
            n=np.sum(np.cross(np.array(poly)-poly[0],np.roll(np.array(poly)-poly[0],-1,axis=0)),axis=0)
            if np.linalg.norm(n)>1e-12:
                points.append(np.mean(poly,axis=0))
                if extents is not None:extents.extend(tx(poly,vm).tolist())
    return dict(ids=[row['i'],board['i']],tested=len(t),candidates=int(possible.sum()),tolerance=tolerance,
                count=len(points),ok=not points,spot=max(tx(points,vm),key=lambda q:q[2]).tolist() if points else None)


def sight(rows,doc):
    m=visibility_index(rows)
    cams=measured_views(doc)
    data=[]
    def trace(name,from_,to,want=None,using=m):
        r=sightline(using,from_,to,margin=.0005)
        first=r['first']['id'] if r['first'] else None
        hit=first is None if not want else bool(first and (first==want or first.startswith(want+'~') or first.startswith(want+'@')))
        data.append(dict(name=name,start=list(from_),end=list(to),wanted=want,actual=first,
                         point=r['first']['point'] if first else None,tested=r['triangles_after_prefilter'],ok=hit))
    def on(view,key):
        trace(view+' → '+key,cams[view][0],world(rows[key])[:3,3],key)
    for n in (4,5):on('look',f'lotus.core.{n}')
    on('inside','order.0');on('sign','sign.seal')
    trace('路口正对门洞',cams['gate'][0],[0,1.46,1.6])
    # 低、中、高三层各看五点，留开两侧边框不足 4 厘米的擦边区域。
    w=doc['p']['door']
    for height in (.3,1.56,2.48):
        for x in (-.5*w+.04,-.23*w,0,.23*w,.5*w-.04):
            trace('门内外通透',[x,-.335,height],[x,.335,height])
    # 只查茶招的投影段。在杯把里取两圈和中心，穿过孔后面的瓦檐不参与。
    sign=visibility_index({k:v for k,v in rows.items() if v['g']=='sign'})
    x,y,z=world(rows['sign.lip'])[:3,3]+[.038,0,-.044]
    for u,v,want in [(-.035,-.083,'sign.seal'),(0,0,'sign.cup'),(-.398,.09,None),(.23,.23,None)]+[
            (.268+a*cos(j*pi/8),-.058+a*sin(j*pi/8),None) for a in (0,.024,.045) for j in range(1 if a==0 else 16)]:
        trace('茶招正面',[x+u,y-.16,z+v],[x+u,y+.22,z+v],want,sign)
    trace('茶招背面',[x,y+.22,z],[x,y-.16,z],'sign.cup',sign)
    return dict(total=len(data),passed=sum(i['ok'] for i in data),failed=[i for i in data if not i['ok']],rays=data,
                geometry_count=len(m.names),faces=m.n_faces,criteria='实网格首个交点。两端留 0.5 毫米，不按叶片贴图剔除。')


def shop_fit(rows,source):
    t=THEMES[source['p']['code']]
    pts={}
    def edges(k):
        if k not in pts:
            v=next(triangles({k:rows[k]}))[1]
            pts[k]=np.stack((v.min((0,1)),v.max((0,1))))
        return pts[k]
    left=edges('gate.jamb.L')[1,0];right=edges('gate.jamb.R')[0,0]
    total=edges('wall.front.beam')
    w=right-left;cx=(left+right)/2;top=total[1,2];span=total[1,0]-total[0,0]
    base=edges('floor.main')[1,2]
    gate_height=edges('gate.lintel')[0,2]-base
    fields={'center_x':[cx,0],'clear_width':[w,source['p']['door']],'top':[top,t['eave']],
            'wall_total':[span,t['width']],'ground':[base,0]}
    tests={name:dict(value=real,nominal=goal,error=abs(real-goal)) for name,(real,goal) in fields.items()}
    return dict(metrics=tests,height=gate_height,ok=bool(max(v['error'] for v in tests.values())<=.00001 and gate_height>2.4))


def diagnose(rows,source,*,seams=True,evidence=True,spacing=.07):
    material=digest(serialize(rows))
    data=dict(schema='stage4.site-check.v1',project=source['project_id'],lineage=source['lineage_id'],
              version=source['version'],blend_sha256=source['blend_sha256'],data_sha256=material,
              level=source.get('variant','source'),parts=len(rows),in_game_verified=False)
    data['support']=survey(rows)
    data['fit']=shop_fit(rows,source)
    data['paths']=audit_paths(rows,source['p'],evidence=evidence,spacing=spacing)
    data['rays']=sight(rows,source)
    data['clashes']=[in_board(rows[k],rows['wall.land']) for k in ('land.maple','delivery.box','land.sapling') if k in rows]
    if seams:
        info=flicker(rows)
        for i in info['alerts']:
            i['category']='同色接缝' if i['same_color'] else (
                '落地端面' if abs(i['spot'][2])<.0001 and i['normal'][2]<-.99999 else '异色同向')
        info['classes']=dict(Counter(i['category'] for i in info['alerts']))
        data['seams']=info
    errors=[]
    if not data['support']['checked'] or data['support']['failed']:errors.append('落点')
    if not data['fit']['ok']:errors.append('门墙')
    if set(data['paths'])!={'entry','inside','shore'}:errors.append('漏查路线')
    for name,r in data['paths'].items():
        if not r['ok'] or not r['coverage']['camera_checked'] or r['coverage']['proxy_ids']:errors.append('路线 '+name)
    if not data['rays']['total'] or data['rays']['failed']:errors.append('视线')
    if not data['clashes'] or not all(r['ok'] for r in data['clashes']):errors.append('穿墙')
    if seams and (not info['checks'] or info['classes'].get('异色同向',0)):errors.append('异色重面')
    if digest(serialize(rows))!=material:raise AssertionError('量测改动了源表')
    return dict(data,errors=errors,ok=not errors)
