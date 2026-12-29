"""模型转千星直接模式。用原程序出片，逐片追回原面，不跨部件、材质或锁定边界。"""
import json
import os
import subprocess
from collections import defaultdict
import numpy as np
from . import ROOT, engine, _certify

MODES=('triangles','both','squares')

def scope(raw):
    if not isinstance(raw,dict) or not {'direct','parts'}.intersection(raw):return None
    if raw.get('direct') not in MODES:raise ValueError('直接拼法请选择 triangles、both 或 squares')
    parts=raw.get('parts')
    if not isinstance(parts,list) or not parts or not all(isinstance(k,str) and k for k in parts) or len(set(parts))!=len(parts):
        raise ValueError('直接拼法需要不重复的自由网格编号')
    return set(parts)

def build(part,mesh,records,mode,add,notes,capture):
    node=engine()
    if not node:raise ValueError('指定直拼需要本机 Node，请检查 QIANXING_NODE')
    protected=part.source_meta.get('segments') or any(part.locks.values()) or part.params.get('sockets')
    groups=defaultdict(list)
    for row in records:
        face=row['face']
        groups[mesh.polygons[face].material_index,row['color'],face if protected else None].append(row)
    batches=[]
    inputs=[]
    for (_,color,_),rows in groups.items():
        xyz=np.array([row['points'] for row in rows],float)
        center=xyz.mean(axis=(0,1))
        raw=xyz-center
        inputs.append((raw,center,[row['face'] for row in rows],color))
        batches.append(dict(xyz=raw.tolist(),rgb=list(bytes.fromhex(color.lstrip('#')[:6])),merge=not protected))
    body=json.dumps(dict(mode=mode,buckets=batches),allow_nan=False,separators=(',',':')).encode('ascii')
    env={k:v for k,v in os.environ.items() if k.upper() not in ('NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS')}
    env['NODE_DISABLE_COMPILE_CACHE']='1'
    try:
        proc=subprocess.run([node,str(ROOT/'original.mjs')],cwd=ROOT,env=env,input=body,timeout=90,
                            capture_output=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (OSError,subprocess.TimeoutExpired) as exc:raise ValueError('原直拼未能启动或超时，请分部位处理') from exc
    if proc.returncode:
        msg=next((s for s in proc.stderr.decode('utf8','replace').splitlines() if 'Error:' in s),'')
        raise ValueError('原直拼未完成，保留原稿。'+msg[:160])
    batches=json.loads(proc.stdout)
    if len(inputs)!=len(batches):raise ValueError('原直拼遗漏材质')
    extra=0.
    covers=[]
    for (raw,center,ids,color),pieces in zip(inputs,batches):
        polygons=[np.array(row['source'],float) for row in pieces]
        if any(p.shape not in ((3,3),(4,3)) or not np.isfinite(p).all() for p in polygons):
            raise ValueError('原直拼返回的顶点无效')
        mapped,_=_certify(raw,ids,polygons,0.)
        for (points,owner),row in zip(mapped,pieces):
            if 'cover' in row:
                assert mode=='squares' and len(points)==3
                extra+=float(np.linalg.norm(np.cross(points[1]-points[0],points[2]-points[0]))*.5)
                covers.append(owner)
                # 原有边界仍逐段核对。只把已声明的镜像半片计入预期面积，不豁免穿插或叠片。
                a,b,c=points+center
                capture([dict(points=np.array([b,b+c-a,c]),face=owner if isinstance(owner,int) else owner[0],
                              color=color,reconstructed=True)])
                points=np.asarray(row['cover'],float)
            add(points+center,color,owner)
    detail=dict(direct=mode,source_triangles=len(records),square_approx=len(covers),extra_area=extra,faces=covers)
    if covers:
        detail['notes']=[f'仅方片会补齐 {len(covers)} 个余三角，合计多铺 {extra:.6g} 平方米（未扣重叠），可能盖孔或盖色，请检查后确认。']
    notes.append(detail)
