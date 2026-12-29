"""车厢遮蔽和轮口检查。双面中面是本地标尺，不代表游戏材质或碰撞。"""
from __future__ import annotations
import json, math, gc
from collections import Counter,defaultdict
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from stage3_car import reconstruct
from .paths import *


def shape_tree(parts,owners=None,skip=(),flags=None,triangle=None):
    # 成品由实际 GIA 变换和模板重建，不能依靠导出前的玻璃网格。
    verts=[];polys=[];labels=[]
    for pid,batch in parts.items():
        key=pid.split(':',1)[-1].split('~',1)[0]
        owner=key.split('.',1)[0]
        if owner in skip or (owners is not None and key not in owners):continue
        for _,parent,prefab,matrix,look,face in batch:
            loc,faces=triangle if triangle is not None and prefab==reconstruct.TRIANGLE else reconstruct.TEMPLATES[prefab]
            v=reconstruct._apply(matrix,loc)[:,reconstruct.SWAP]
            if flags and not flags(key,v):continue
            n=len(verts)
            verts.extend(v.tolist())
            polys.extend(tuple(n+k for k in row) for row in faces)
            labels.extend([key]*len(faces))
    guard(polys,'没有可测的三角面。')
    return BVHTree.FromPolygons(verts,polys,epsilon=0.),labels


def inside(drop,step):
    # 这些点有意缩入真实窗框。即使从斜下方照向正上方，也只要测到车厢之前的遮挡。
    xs=np.arange(-.23,1.226,step)
    ys=np.arange(-.49,.491,step)
    zs=np.arange(.74,1.205,step)
    pts=[]
    for x in xs:
        top=min(1.215,1.06+(x+.23)*.5,1.04+(1.227-x)*.367)-drop*.01
        for z in zs:
            if z<top:
                pts.extend(Vector((x,y,z)) for y in ys)
    return pts


DIRECTIONS={
    '左侧':(0,-1,0),'右侧':(0,1,0),'前风挡':(-1,0,.24),'后风挡':(1,0,.22),
    '左前斜上':(-.86,-1,.59),'右前斜上':(-.86,1,.59),
    '左后斜上':(.76,-1,.48),'右后斜上':(.76,1,.48),
    '左低':(.1,-1,-.155),'右低':(-.1,1,-.155),'前低':(-1,.03,-.123),'后低':(1,-.03,-.12),
    '正上':(0.,0.,1.),
}


def measure(tree,labels,drop,*,spacing=.035,rings=17,count=128):
    points=inside(drop,spacing)
    rays={}
    surface=Counter();samples=[]
    def test(p,d):
        hit,_,idx,dist=tree.ray_cast(p,d,8.)
        if hit is not None:
            surface[labels[idx].split('.')[0]]+=1
            return 1
        if len(samples)<320:
            # 只供反例定位，找出从内部出射时擦过的最近边缘。
            a=.025
            nearest=(999,None,None)
            for i in range(100):
                q=p+d*a
                pt,n,t,sep=tree.find_nearest(q,5.)
                if sep is None:break
                if sep<nearest[0]:nearest=(sep,labels[t],list(pt))
                a+=max(.0035,sep*.94)
                if a>3.9 or abs(q.y)>1.16 or q.z>1.57:break
            samples.append({'point':list(p),'direction':list(d),'near':nearest})
        return 0
    for k,vec in DIRECTIONS.items():
        d=Vector(vec).normalized()
        hit=sum(test(p,d) for p in points)
        rays[k]={'rays':len(points),'open':len(points)-hit}
    # 附加从前排、后排、方向盘上方等处扫过全部方位的视锥。加入非整角偏置以免只打在柱上。
    stations=[Vector((x,y,z-.01*drop)) for x,z in ((-.172,.936),(.19,1.08),(.589,1.126),(.826,.942),(1.08,1.023))
              for y in (-.452,0.,.452)]
    directs=[]
    for pitch in np.linspace(-.20,math.pi/2-.005,rings):
        for az in np.arange(count)*(2*math.pi/count)+.0137:
            directs.append(Vector((math.cos(az)*math.cos(pitch),math.sin(az)*math.cos(pitch),math.sin(pitch))))
    total=len(stations)*len(directs)
    hit=sum(test(p,d) for p in stations for d in directs)
    rays['舱内反向扫查']={'rays':total,'open':total-hit}
    return dict(drop_cm=drop,samples=spacing,viewpoints=len(points),angular_stations=len(stations),rays=rays,
                total=sum(r['rays'] for r in rays.values()),open=sum(r['open'] for r in rays.values()),
                by_surface=dict(surface),examples=samples,nearby=dict(Counter(r['near'][1] for r in samples)))


def seam_probe(tree,labels,parts,drop,quick):
    # 从车内对准每一段真实文件解出的框边，沿垂直于投影的方向跨过胶条双侧。
    # 这样能覆盖正侧面规则格子偶尔会跳过的窄缝。任何未遮挡的射线都另存位置。
    targets=[f'glass.{side}.{pos}' for side in ('front','rear') for pos in ('head','foot')]
    for suffix in ('l','r'):
        targets+=['roof.seal.'+suffix,'belt.seat.'+suffix]
        targets+=[f'post.{letter}.{suffix}.{edge}' for letter in 'ABC' for edge in (0,1)]
    curves=defaultdict(list)
    for pid,batch in parts.items():
        key=pid.split(':')[-1].split('~')[0]
        if key not in targets:continue
        for _,_,prefab,matrix,_,_ in batch:
            guard(prefab==10009008,'密封条不是圆柱，需另测。')
            axis=Vector(matrix[reconstruct.SWAP,1])
            origin=Vector(matrix[reconstruct.SWAP,3])
            curves[key].append((origin,axis))
    guard(set(curves)==set(targets),'缺少窗框，不能确认窗口遮光。')
    starts=[Vector((x,y,z-drop*.01)) for x,y,z in
        ((.43,0,1.04),(-.125,.404,.946),(.86,-.40,1.015),(-.09,-.44,.965),(1.065,.393,.967))]
    if quick:starts=starts[:2]
    out={}
    shifts=[d/1000 for d in range(-39,40,3 if quick else 1)]
    details=[]
    for k,segments in curves.items():
        count=leaks=0
        for pos,axis in segments:
            n=max(3,round(axis.length/(.032 if quick else .012)))
            for i in range(n):
                point=pos+axis*((i+.3881)/n-.5)
                for start in starts:
                    d=point-start
                    normal=d.cross(axis).normalized()
                    for span in shifts:
                        count+=1
                        dest=d+normal*span
                        hit,_,idx,dist=tree.ray_cast(start,dest.normalized(),8.)
                        if hit is None:
                            leaks+=1
                            if len(details)<100:details.append({'key':k,'start':list(start),
                                    'end':list(start+dest),'offset':span})
        out[k]={'rays':count,'open':leaks,'segments':len(segments)}
    return {'total':sum(v['rays'] for v in out.values()),'open':sum(v['open'] for v in out.values()),
            'on_edges':out,'examples':details,'step_mm':3 if quick else 1,'band_mm':39}


def candidate(path,drop,quick=False,triangle=None):
    package,meta,receipt=reconstruct.read_package(path)
    tree,names=shape_tree(package,skip=CABIN,flags=lambda k,v:v[:,2].max()>.10,triangle=triangle)
    edges=seam_probe(tree,names,package,drop,quick)
    del package
    gc.collect()
    hits=measure(tree,names,drop,spacing=.059 if quick else .032,rings=17 if quick else 47,count=121 if quick else 331)
    hits['hash']=receipt['sha256']['candidate.gia']
    hits['model_count']=receipt['counts']['pieces']
    hits['source']='GIA 双解码后的本地几何重建'+('，采用本机实测三角板全八面' if triangle is not None else '')
    hits['edges']=edges
    return hits


def wheel_rays(parts,triangle=None):
    result={}
    for which in ('fl','fr','rl','rr'):
        tire='wheel.'+which+'.tire'
        arch='arch.'+which+'.'
        well=tuple(arch+k for k in ('liner','lip','trim','well'))
        wheel,names=shape_tree(parts,(tire,))
        metal,metal_names=shape_tree(parts,well,triangle=triangle)
        center=max((matrix for key,batch in parts.items() if key.split(':')[-1].split('~')[0]==tire
                   for _,_,prefab,matrix,_,_ in batch if prefab==reconstruct.CYLINDER),
                   key=lambda mat:np.linalg.norm(mat[:3,0]))
        p=center[reconstruct.SWAP,3]
        contacts=wheel.overlap(metal)
        # 轮胎由 GIA 同轴圆柱重建，按实际宽度取不同的横向剖面。
        width=np.linalg.norm(center[:3,1])
        gaps=[];top=[];shell=Counter()
        misses=0
        for j in np.linspace(-.495,.495,11):
            pos=Vector(p)+Vector((0.,j*width,0.))
            for i in np.linspace(-.14,math.pi+.14,361):
                d=Vector((math.cos(i),0.,math.sin(i)))
                a=wheel.ray_cast(pos,d,.8)
                b=metal.ray_cast(pos,d,.8)
                if a[0] is None or b[0] is None:
                    misses+=1;continue
                gap=(b[3]-a[3])*1000.
                gaps.append(gap)
                if abs(i-math.pi*.5)<.005:top.append(gap)
                shell[metal_names[b[2]]]+=1
        guard(len(gaps)>3500 and top,'轮口射线覆盖不足。')
        result[which]={'wheel_center':p.tolist(),'sampled':len(gaps),'misses':misses,
                       'min_mm':min(gaps),'top_center_mm':top[len(top)//2],'median_mm':float(np.median(gaps)),
                       'contacts':len(contacts),'at_part':dict(shell)}
    return result


def live_tree(sc):
    """从当前求值面直接建树，与文件回读互相独立。不要把内饰或透明玻璃当作外壳遮挡。"""
    import bpy
    from . import glazing
    items=glazing.car(sc)
    graph=bpy.context.evaluated_depsgraph_get()
    vertices=[];faces=[];labels=[]
    for key,obj in items.items():
        if obj['s3_owner'] in CABIN or obj.hide_render or obj.get('s3_finish')=='glass':continue
        o=obj.evaluated_get(graph)
        mesh=o.to_mesh()
        try:
            mesh.calc_loop_triangles()
            n=len(vertices)
            vertices.extend((o.matrix_world@v.co)[:] for v in mesh.vertices)
            faces.extend(tuple(n+i for i in tri.vertices) for tri in mesh.loop_triangles)
            labels.extend([key]*len(mesh.loop_triangles))
        finally:o.to_mesh_clear()
    return BVHTree.FromPolygons(vertices,faces,all_triangles=True),labels
