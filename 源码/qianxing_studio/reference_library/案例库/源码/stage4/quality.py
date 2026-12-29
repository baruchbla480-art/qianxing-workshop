"""检测用实际三角面。接触时不算穿插，只有同向、相近且有面积的重叠面记为闪烁候选。"""
from __future__ import annotations

from collections import defaultdict,Counter
from itertools import product
from math import floor
import numpy as np
from .checks import triangles
from .kit import world,geometry,tx
from .scene import cameras,THEMES
from .web import assets

FLICKER_GAP=.00028
OVERLAP_AREA=.000003
ANGLE_TOL=4.e-6
SURFACE_TOL=.001


def _cross(a,b):return a[0]*b[1]-a[1]*b[0]


def _clip(a,b):
    """在面积最大的投影上做凸多边形裁切。"""
    points=list(a)
    co=1 if _cross(b[1]-b[0],b[2]-b[0])>0 else -1
    for u,v in ((b[0],b[1]),(b[1],b[2]),(b[2],b[0])):
        if not points:return 0,None
        e=v-u
        tail=points[-1]
        d0=_cross(e,tail-u)*co
        out=[]
        for head in points:
            d1=_cross(e,head-u)*co
            if (d1<0)!=(d0<0):
                out.append(tail+(head-tail)*(d0/(d0-d1)))
            if d1>=0:out.append(head)
            tail=head;d0=d1
        points=out
    if len(points)<3:return 0,None
    a=abs(sum(_cross(p,q) for p,q in zip(points,points[1:]+points[:1])))*.5
    return a,sum(points)/len(points)


def _mesh_data(rows):
    keys=[];ids=[];tris=[]
    for i,(key,faces) in enumerate(triangles(rows)):
        keys.append(key);ids.extend([i]*len(faces));tris.append(faces)
    tri=np.vstack(tris).astype(float,copy=False)
    n=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0])
    double=np.linalg.norm(n,axis=1)
    if not np.all(np.isfinite(double)):raise ValueError('网格包含非数值')
    return keys,np.asarray(ids),tri,n/np.maximum(double[:,None],1.e-15),double*.5


def flicker(rows):
    keys,ids,tri,norm,areas=_mesh_data(rows)
    lo=tri.min(1);hi=tri.max(1)
    normal_distance=np.einsum('ij,ij->i',tri[:,0],norm)
    bins=defaultdict(list)
    # 相同法线、相近有向平面、相交的世界包围盒，只复核不同物体的真实相交面积。
    # 法线按 ±4e-6 留重叠区。相对平面的号数以第一项为基准。
    ncell=ANGLE_TOL*5
    eligible=np.flatnonzero(areas>=OVERLAP_AREA)
    for i,key in zip(eligible,np.floor(norm[eligible]/ncell).astype(np.int32)):
        bins[tuple(key)].append(i)
    pairs=defaultdict(lambda:dict(area=0.,triangles=0,max_gap=0.,spot=None,peak=0.))
    attempted=0;overlaps=0
    for cell,seq in bins.items():
        if len(seq)<2:
            if all(abs(norm[seq[0]]/ncell-np.round(norm[seq[0]]/ncell))>ANGLE_TOL/ncell):continue
        idx=[]
        for offset in product((-1,0,1),repeat=3):
            key=tuple(int(k)+o for k,o in zip(cell,offset))
            if key>=cell:idx.extend(bins.get(key,()))
        if len(idx)<2:continue
        if len(idx)==len(seq) and len({ids[i] for i in idx})==1:continue
        idx=np.array(idx)
        order=np.argsort(normal_distance[idx]);idx=idx[order]
        planes=normal_distance[idx]
        for i in seq:
            margin=FLICKER_GAP+ANGLE_TOL*np.linalg.norm(tri[i,0])+.000001
            candidates=idx[np.searchsorted(planes,normal_distance[i]-margin):np.searchsorted(planes,normal_distance[i]+margin,'right')]
            candidates=candidates[(ids[candidates]!=ids[i]) & np.all(hi[candidates]>=lo[i]-FLICKER_GAP,1)&
                                     np.all(lo[candidates]<=hi[i]+FLICKER_GAP,1)]
            if not len(candidates):continue
            axis=np.argmax(abs(norm[i]));axes=[a for a in (0,1,2) if a!=axis]
            for j in candidates:
                if j<=i and tuple(np.floor(norm[j]/ncell).astype(np.int32))==cell:continue
                if np.linalg.norm(norm[i]-norm[j])>ANGLE_TOL:continue
                gap=max(abs((tri[j]-tri[i,0])@norm[i]))
                if gap>FLICKER_GAP:continue
                attempted+=1
                area,anchor=_clip(tri[i][:,axes],tri[j][:,axes])
                area/=abs(norm[i,axis])
                if area<OVERLAP_AREA:continue
                overlaps+=1
                ab=tuple(sorted([keys[ids[i]],keys[ids[j]]]))
                ob=pairs[ab]
                ob['area']+=area;ob['triangles']+=1;ob['max_gap']=max(ob['max_gap'],gap)
                if area>ob['peak']:
                    spot=np.zeros(3);spot[axes]=anchor
                    spot[axis]=(normal_distance[i]-spot@norm[i])/norm[i,axis]
                    ob.update(peak=area,spot=spot.tolist(),normal=norm[i].tolist())
    result=[]
    for (a,b),row in pairs.items():
        row.update(ids=[a,b],same_color=rows[a]['c']==rows[b]['c'] and rows[a].get('a')==rows[b].get('a'))
        result.append(row)
    return dict(total_objects=len(keys),total_triangles=len(tri),checks=len(eligible),
                tiny_triangles_excluded=int(len(tri)-len(eligible)),exact_tests=attempted,
                gap_limit=FLICKER_GAP,normal_limit=ANGLE_TOL,area_limit=OVERLAP_AREA,
                coorientated_pairs=len(result),triangle_overlaps=overlaps,
                alerts=sorted(result,key=lambda x:-x['area']))


def survey(rows):
    """只验有明确上下关系的件。以实测最低环顶点相对支撑面逐个测算。"""
    library=assets({r['a'] for r in rows.values() if r['k']=='native'})
    verts={}
    def points(k):
        if k not in verts:verts[k]=tx(geometry(rows[k],library)[0],world(rows[k]))
        return verts[k]
    def names(prefix):return [k for k in rows if k.startswith(prefix)]
    def landing(k,support,mode='bottom',margin=SURFACE_TOL):
        # 此处的被承面由水平长方体组成。灯挂于水平挑梁的底面。
        pool=[support] if isinstance(support,str) else support
        q=points(k)
        offset=1 if mode=='bottom' else -1
        cut=min(offset*q[:,2])
        q=q[offset*q[:,2]<=cut+.00045]
        q=np.unique(q.round(7),axis=0)
        valid=[];errors=[];outside=[];used=set()
        for j in pool:
            if rows[j]['k']!='box' or max(abs(world(rows[j])[2,:2]))>1e-6:raise ValueError('被承面须为水平板 '+j)
        for v in q:
            supports=[]
            for j in pool:
                top=points(j)
                # 在真实板面自己的局部坐标内查落点，旋转后的外接矩形有四块空角。
                base=world(rows[j])
                uv=np.linalg.solve(base[:2,:2],v[:2]-base[:2,3])
                if np.all(abs(uv)<=.5+.000002/np.linalg.norm(base[:2,:2],axis=0)):
                    supports.append((float(offset*v[2]-max(offset*top[:,2])),j))
            if not supports:outside.append(v.tolist());continue
            dz,which=min(supports,key=lambda x:abs(x[0]));used.add(which)
            if abs(dz)>margin:errors.append([v.tolist(),dz])
            valid.append(dz)
        return dict(part=k,mode=mode,face='向上' if offset>0 else '向下',against=sorted(used),samples=len(q),
                    outside=outside,errors=errors,min_gap=min(valid,default=None),max_gap=max(valid,default=None),
                    ok=bool(len(q)) and not outside and not errors)
    data=[]
    def inspect(k,surface,mode='bottom'):
        if k in rows:data.append(landing(k,surface,mode))
    for k in ('seat.native','counter.plinth','shelf.cabinet','side.board',
              'side.pier.land.0','side.pier.land.1','side.pier.water.0','side.pier.water.1'):
        inspect(k,'floor.main')
    for side in 'LR':
        inspect('gate.jamb.heel.'+side,['floor.main',*names('paving.')])
        inspect('gate.jamb.'+side,'gate.jamb.band.'+side)
    for k in ('awn.foot.L','awn.foot.R','pot.stone.0','pot.stone.1','delivery.box','delivery.barrel'):
        inspect(k,names('paving.'))
    for k in ('awn.lamp.L','awn.lamp.R'):inspect(k,'awn.outer','top')
    for k in ('street.light','street.barrel'):inspect(k,names('walk.in.'))
    # 两根横梁都必须托住每一块桥板。测试交叠段自身，允许木板悬挑。
    for deck,axes,primary in (('walk.in.','walk.sleeper.',0),('walk.side.','walk.beam.',1)):
        for k in names(deck):
            checks=[]
            low=points(k).min(0);high=points(k).max(0)
            for support in names(axes):
                board=points(support)
                dims=np.minimum(board[:,:2].max(0),high[:2])-np.maximum(board[:,:2].min(0),low[:2])
                gap=float(low[2]-board[:,2].max())
                broad=dims[primary]>.18 and dims[1-primary]>.13
                checks.append(dict(part=support,area=dims.tolist(),gap=gap,ok=bool(broad and abs(gap)<SURFACE_TOL)))
            data.append(dict(part=k,mode='bearers',samples=len(checks),outside=[],contacts=checks,
                         ok=len(checks)==2 and all(r['ok'] for r in checks)))
    for k in ('service.tray','order.0'):inspect(k,'counter.top')
    for k in ['kettle.foot',*names('service.cup.')]:inspect(k,'service.tray')
    for k in list(rows):
        if k.startswith('store.') and k.endswith('.body'):inspect(k,'side.worktop')
        if k.startswith('jar.') and k.endswith('.body'):inspect(k,'shelf.board.'+k.split('.')[-3])
        if k.startswith('pack.') and '.band.' not in k:
            a,j,n,q=k.split('.')
            inspect(k,'shelf.board.'+j if q=='0' else f'pack.{j}.{n}.{int(q)-1}')
    return dict(parts=len(data),checked=sum(r['samples'] for r in data),failed=[r for r in data if not r['ok']],
                tests=data,tolerance=SURFACE_TOL)
