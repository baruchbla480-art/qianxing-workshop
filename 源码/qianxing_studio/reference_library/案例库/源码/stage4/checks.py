"""实际三角形上的落脚、净空、朝向、支撑和视线检测。未知不判通过。"""
from __future__ import annotations

from collections import Counter
from math import pi, radians
import numpy as np
from stage4_layout import MeshIndex, audit_route, sightline
from .kit import world,tx,geometry
from .scene import model,THEMES,cameras,parameters,routes
from .web import assets


def triangles(rows,library=None):
    if library is None:library=assets({r['a'] for r in rows.values() if r['k']=='native'})
    for key,row in rows.items():
        v,f=geometry(row,library)
        yield key,tx(v,world(row))[np.asarray(f)]


def route_index(rows):
    objs=[]
    disabled=[]
    for key,faces in triangles(rows):
        obj=rows[key]
        # 走面标记只表示用途。手改禁用碰撞、或候选实际可穿透时，不能充当地板。
        floor=obj.get('walk',False)
        solid=obj.get('solid',True)
        if floor and not solid:disabled.append(key)
        objs.append(dict(id=key,triangles=faces,walk=floor and solid,
                         solid=solid,camera=not obj.get('water',False)))
    return MeshIndex(objs),disabled


def audit_paths(rows,p,*,evidence=False,spacing=.07):
    idx,disabled=route_index(rows)
    paths=routes(THEMES[p['code']],p)
    data={}
    for name,pts in paths.items():
        res=audit_route(idx,pts,spacing=spacing)
        if not evidence:res.pop('samples')
        res['coverage']['excluded_meshes']=len(res['coverage']['excluded_meshes'])
        res['coverage']['non_solid_floors']=disabled
        data[name]=res
    return data


def print_results(data):
    for k,v in data.items():
        print(k, v['ok'], 'min W/H',v['minimum_width'],v['minimum_height'],v['max_rise'],
              'narrowest',v['narrowest'],'lowest',v['lowest'],'stations',v['coverage']['stations'])
        print('failures',len(v['issues']),Counter(q['code'] for q in v['issues']))
        print(str(v['issues'][:3])[:850])


if __name__=='__main__':
    for code in 'AB':
        p=parameters(code)
        print(code)
        print_results(audit_paths(model(p),p))
