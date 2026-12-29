"""按求值后的本地点集和世界变换进行三维排列。"""
import numpy as np
from ..project import transaction as tx,batches,patch
from ..workshape.forms import footprint,arrange,blender_euler_to_matrix
from ..protocol.appearance import strict_bool

def _bounds(p):
    v=patch.points(p)
    if not len(v):raise ValueError(p.name+' 缺少实际尺寸，无法核对排列间隙')
    return np.stack([v.min(0),v.max(0)])

def plan(work,obs,r,actor):
    p=tx.by_id(work,r['id'])
    opts=dict(r.get('options',{}))
    if r['kind']=='mirror':opts.setdefault('point',p.location)
    else:opts.setdefault('origin',p.location)
    ids=opts.pop('avoid_ids',[])
    if not isinstance(ids,list) or not all(isinstance(i,str) for i in ids):raise ValueError('请选择需要避让的零件号')
    ids=set(ids)
    if strict_bool(opts.pop('avoid_scene',False),'避让场景'):
        ids.update(k for k,o in obs.items() if k!=p.uid and not o.hide_get() and o.type!='EMPTY')
    obstacles=[]
    for uid in sorted(ids):
        other=tx.by_id(work,uid)
        obstacles.append((uid,footprint(_bounds(other),other.location,blender_euler_to_matrix(other.rotation_euler),np.asarray(other.scale))))
    skipped=[]
    rows=arrange(r['kind'],bounds=_bounds(p),base_rotation=np.degrees(p.rotation_euler),base_scale=p.scale,
                 _obstacles=obstacles,_skipped=skipped,**opts)
    placed=[]
    for x in rows:
        if (np.allclose(p.location,x['location'],rtol=0,atol=1e-7)
            and np.allclose(blender_euler_to_matrix(p.rotation_euler),blender_euler_to_matrix(np.radians(x['rotation'])),atol=1e-7)
            and np.allclose(x['scale'],p.scale)):continue
        batches.apply_one(work,dict(cmd='copy',id=p.uid,position=x['location'],rotation=x['rotation'],scale=x['scale']),actor)
        placed.append(x['index'])
    return dict(arrangement=dict(placed=placed,skipped=skipped))
