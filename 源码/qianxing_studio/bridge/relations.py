"""原版 SceneIR 的输入直接取当前依赖图。几何计算和回归判定均交给上游 Rust。"""
import json
import bpy
import math
import os
from pathlib import Path
import re
import subprocess
import uuid
from ..config import ROOT,WORK,checked_path
from ..protocol.files import atomic_write
from .validation.extract_scene_ir import extract_scene

CAP = 32 * 1024 * 1024


def runtime():
    default = Path(__file__).resolve().parent/'bin'/('bas-runtime.exe' if os.name=='nt' else 'bas-runtime')
    return Path(os.environ.get('QIANXING_BAS_RUNTIME') or default).resolve()


def execute(request, *, timeout=30):
    data=json.dumps(request,allow_nan=False,separators=(',',':'),ensure_ascii=False).encode('utf8')
    if len(data)>CAP:
        raise ValueError('场景摘要超过 32 MiB，请单独检查一个组合')
    exe=runtime()
    if not exe.is_file():
        raise ValueError('缺少 bas-runtime，请在本机设置中指定 QIANXING_BAS_RUNTIME')
    try:
        result=subprocess.run([str(exe)],input=data,capture_output=True,timeout=timeout,
                              creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except subprocess.TimeoutExpired as exc:
        raise ValueError('本次关系计算超时，请减少检查的物件') from exc
    if result.returncode:
        raise ValueError(result.stderr.decode('utf8','replace')[:800] or '关系检查失败')
    return json.loads(result.stdout.decode('utf8'))


def read(path):
    src=checked_path(path,{'.json'})
    if src.stat().st_size>CAP:
        raise ValueError('场景摘要超过 32 MiB')
    data=json.loads(src.read_text(encoding='utf-8-sig'))
    if isinstance(data,dict) and 'scene' in data:data=data['scene']
    if not isinstance(data,dict) or data.get('schema_version')!='bas-scene-ir/0.1':
        raise ValueError('需要原版或工坊产生的 SceneIR 文件')
    return data


def scene(doc,obs):
    data=extract_scene()
    lookup={ob.name_full:uid for uid,ob in obs.items()}
    for entry in data['objects']:
        uid=lookup.get(entry['id'])
        if not uid:
            continue
        entry['id']=uid
        if not entry.get('semantic_role') and doc.parts[uid].semantic_role:
            entry['semantic_role']=doc.parts[uid].semantic_role
    for entry in data['objects']:
        entry['parent']=lookup.get(entry['parent'],entry['parent'])
    return data


def _snake(value):
    if isinstance(value,dict):
        return {re.sub(r'(?<!^)(?=[A-Z])','_',key).lower():_snake(v) for key,v in value.items()}
    if isinstance(value,list):
        return [_snake(v) for v in value]
    return value


def _corrections(data,result):
    bounds={o['id']:o['bounds'] for o in data['objects']}
    for row in result.get('contact_checks',[]):
        a,b=(bounds[key] for key in row['objects'])
        delta=[max(0,b['min'][i]-a['max'][i])+min(0,b['max'][i]-a['min'][i]) for i in range(3)]
        row.update(move_a_world=delta,distance_lower_bound=math.hypot(*delta))
    for row in result.get('connection_checks',[]):
        row['move_a_world']=row['delta_world_b_minus_a']


def dispatch(doc,obs,r):
    options=_snake(r.get('options',{}))
    if not isinstance(options,dict):
        raise ValueError('请提供一组关系检查参数')
    source=r.get('candidate') or r.get('scene')
    data=read(source) if source else scene(doc,obs)
    if r['cmd']=='blender_compare_scenes':
        before=read(r.get('baseline',''))
        result=execute(dict(baseline=before,candidate=data,options=options))
        message=f"发现 {result['regression']['count']} 项违反指定条件的变化"
    else:
        result=execute(dict(scene=data,options=options))
        _corrections(data,result)
        message=f"检查 {len(data['objects'])} 件 · {len(result['quality']['issues'])} 条提示"
        if r.get('save') or r.get('path'):
            path=checked_path(r.get('path') or WORK/'关系留底'/(uuid.uuid4().hex+'.json'),{'.json'},write=True)
            atomic_write(path,json.dumps(data,ensure_ascii=False,allow_nan=False).encode('utf8'))
            result['baseline']=str(path)
            if hasattr(bpy.context.scene,'qx_bridge'):
                bpy.context.scene.qx_bridge.baseline=str(path)
    if r.get('outputJson'):
        out=checked_path(r['outputJson'],{'.json'},write=True)
        evidence=(dict(baseline=before,candidate=data) if r['cmd']=='blender_compare_scenes' else dict(scene=data))
        atomic_write(out,json.dumps(dict(evidence,options=options,report=result),ensure_ascii=False,allow_nan=False).encode('utf8'))
        result['reportFile']=str(out)
    return dict(result,message=message,project=doc.project_uid,revision=doc.revision)


def measure(doc,obs,r):
    from mathutils import Vector
    ids=r.get('ids') or ([r['id']] if 'id' in r else [k for k,o in obs.items() if o.select_get()])
    if not isinstance(ids,list) or not ids or len(ids)>2048 or len(set(ids))!=len(ids):
        raise ValueError("请指定 1 至 2048 个不重复的零件")
    graph=bpy.context.evaluated_depsgraph_get()
    items=[]
    for uid in ids:
        if uid not in obs:
            raise ValueError(f'找不到物件 {uid}')
        obj=obs[uid].evaluated_get(graph)
        corners=[obj.matrix_world@Vector(co) for co in obj.bound_box]
        if not corners or obj.type in ('EMPTY','CAMERA','LIGHT'):
            corners=[obj.matrix_world.translation]
        low=[min(v[i] for v in corners) for i in range(3)]
        high=[max(v[i] for v in corners) for i in range(3)]
        items.append(dict(id=uid,name=obj.name,origin=list(obj.matrix_world.translation),min=low,max=high,
                          dimensions=list(obj.dimensions),worldSize=[b-a for a,b in zip(low,high)]))
    low=[min(o['min'][i] for o in items) for i in range(3)]
    high=[max(o['max'][i] for o in items) for i in range(3)]
    size=[b-a for a,b in zip(low,high)]
    result=dict(items=items,min=low,max=high,worldSize=size,unit='m',message=' × '.join(f'{x:.4g}' for x in size)+' 米')
    if len(items)==2:
        a,b=items
        result['originDistance']=math.dist(a['origin'],b['origin'])
        result['gapLowerBound']=math.hypot(*(max(0,b['min'][i]-a['max'][i],a['min'][i]-b['max'][i]) for i in range(3)))
    return result
