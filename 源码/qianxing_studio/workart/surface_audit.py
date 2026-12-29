"""从实际切片定位原稿上的变化。回读只用解码得到的 GIA 变换、颜色和编号。"""
from collections import defaultdict
import numpy as np


def _flatten(values):
    if isinstance(values,(list,tuple)):
        for x in values:yield from _flatten(x)
    elif values is not None:
        yield int(values)


def _polygons(sources,origins=None):
    by_face=defaultdict(list)
    for x in sources:
        row=x['row']
        if row['template_id']==10009003:
            basis=[[-.5,-.5,0],[.5,-.5,0],[.5,.5,0],[-.5,.5,0]]
        elif row['template_id']==20001925:
            basis=[[0,0,0],[0,-2.7,0],[0,0,1.3]]
        else:continue
        m=np.asarray(x['matrix'],float)
        q=np.asarray(basis)@m[:3,:3].T+m[:3,3]
        origin=origins[str(x['guid'])] if origins is not None else x
        p=origin.get('part',x.get('part_id'))
        for f in set(_flatten(origin.get('face'))):
            by_face[p,f].append((x['uid'],x.get('guid'),q,row['appearance'].color_hex))
    return {k:(np.array([r[2].min(0) for r in cells]),np.array([r[2].max(0) for r in cells]),cells)
            for k,cells in by_face.items()}


def _area(poly):
    q=np.asarray(poly)
    return abs(float(q[:,0]@np.roll(q[:,1],-1)-q[:,1]@np.roll(q[:,0],-1)))*.5


def _intersection(region,patch,eps):
    """在该片自身二维正交基计算交面积，不能用包围框交叠或中心点代替。"""
    origin=patch[0]
    u=patch[1]-origin
    v=patch[-1]-origin
    u,v=u/np.linalg.norm(u),v/np.linalg.norm(v)
    n=np.cross(u,v)
    if np.max(abs((region-origin)@n))>eps:return 0.
    xy=np.column_stack((u,v))
    poly=(region-origin)@xy
    q=(patch-origin)@xy
    for a,b in zip(q,np.roll(q,-1,axis=0)):
        edge=b-a
        inside=(poly[:,1]-a[1])*edge[0]-(poly[:,0]-a[0])*edge[1]
        if np.all(inside>=0):continue
        if np.all(inside<=0):return 0.
        out=[]
        for i,t in enumerate(inside):
            s=inside[i-1]
            if s*t<0:out.append(poly[i-1]+(poly[i]-poly[i-1])*(s/(s-t)))
            if t>=0:out.append(poly[i])
        if len(out)<3:return 0.
        poly=np.asarray(out)
    return _area(poly)


def _hits(loc,idx,eps):
    k=(loc['part'],loc['polygon'])
    if k not in idx:return
    lo,hi,rows=idx[k]
    region=np.asarray(loc['boundary'])
    close=(hi>=region.min(0)-eps)&(lo<=region.max(0)+eps)
    for i in np.flatnonzero(close.all(1)):
        uid,guid,q,color=rows[i]
        area=_intersection(region,q,eps)
        if area>loc['surface_area']*1.e-10:
            yield dict(output=uid,guid=guid,color=color,area=area)


def bind_outputs(notes,sources):
    index=_polygons(sources)
    for note in notes:
        loss=note.get('loss',{})
        for loc in loss.get('locations',[])+loss.get('restored_locations',[]):
            loc['outputs']=[x['output'] for x in _hits(loc,index,1.e-8)]
            if bool(loc['outputs'])!=(loc['after'] is not None):
                raise ValueError(f"{loc['part']} 面 {loc['polygon']} 的损失位置无法对应到输出")


def readback(m,rows):
    """调用方已检查文件、版本和每一件原生模型。此处复核损失区域和实际孔洞。"""
    from copy import deepcopy
    losses=deepcopy(m.get('surface_losses',{}))
    index=_polygons(rows,m['origins']) if losses else {}
    changes=[]
    checked=holes=restored=0
    for part,notes in losses.items():
        for entry in notes:
            loss=entry.get('loss',{})
            for kind in ('locations','openings','restored_locations'):
                for loc in loss.get(kind,()):
                    if kind=='locations':checked+=1
                    elif kind=='restored_locations':restored+=1
                    else:holes+=1
                    hits=list(_hits(loc,index,2.e-5))
                    want=loc.get('after')
                    # GIA 位置按独立几何校验的最大允许误差 0.02 mm。只容许沿边的数值误差。
                    q=np.asarray(loc['boundary'])
                    perimeter=np.linalg.norm(np.roll(q,-1,axis=0)-q,axis=1).sum()
                    tol=min(loc['surface_area']*.05,float(perimeter)*2.e-5)
                    if want is not None:
                        hits=[x for x in hits if x['output'] in loc['outputs'] or x['area']>tol]
                    else:hits=[x for x in hits if x['area']>tol]
                    loc['file_outputs']=hits
                    measured=sum(x['area'] for x in hits)
                    expected=loc['surface_area'] if want is not None else 0.
                    if (abs(measured-expected)>tol or any(x['color']!=want for x in hits)
                            or set(loc.get('outputs',()))!={x['output'] for x in hits}):
                        changes.append(dict(part=part,polygon=loc['polygon'],point=loc['point'],
                                            expected_color=want,expected_area=expected,measured_area=measured,
                                            file_outputs=hits))
    return dict(surface_losses=losses,file_discrepancies=changes,
                checked_surface_locations=checked,checked_cutout_regions=holes,
                **({'checked_restored_locations':restored} if restored else {}))
