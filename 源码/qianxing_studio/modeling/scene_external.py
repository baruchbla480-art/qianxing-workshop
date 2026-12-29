# SPDX-License-Identifier: GPL-3.0-only
"""星构 5e05593e1c39 core/generator.py:295–337 和 core/scene.py:flatten。
2026-12-28 修改。由外部设计者传入数据，保留原始目录与展开预算，不接触服务或凭据。
"""
import math
from . import xinggou_offline as xg
from ..assets import native


def brief(data):
    from ..bridge.guide import guide
    result=guide(data)
    if not result['readyForConcept']:
        raise ValueError('先补齐并确认需求卡。缺少'+ '、'.join(r['label'] for r in result['missingQuestions']))
    return result['brief']


def candidates(idea,eligible):
    source=native.catalog()
    seen=set()
    result=[]
    def add(row):
        if row['id'] in seen or row['id'] not in eligible.by_id:
            return
        seen.add(row['id'])
        result.append(dict(assetId=row['id'],name=row['name'],internalName=row.get('internalName',''),
                           dimensions=[round(v,3) for v in row['dimensions']],primitive=None))
    for feature in ('bridge','arch','stall','well','road','water'):
        for asset in xg.native_candidates(feature,source)[:3]:
            add(asset)
    for query,limit in [(idea,25),('房屋',20),('乔木',15),('岩石',8),('灯笼',6),('地板',8)]:
        for item in source.search(query,ready=True,limit=limit):
            add(source.by_id[item['id']])
    return result


def expand(scene,catalog,base,notes):
    """Return the same tuple format as _layout. Only explicit scenes use this path."""
    import numpy as np
    from ..project.migrate.web import local
    from ..protocol.math3d import blender_matrix_to_euler
    checked=xg.validate(scene,native.catalog())
    defs=checked['definitions']
    for block in [checked['nodes'],*(d['components'] for d in defs.values())]:
        seen=set()
        for n in block:
            if n['id'] in seen:
                raise ValueError('同一组内部件重号 '+n['id'])
            seen.add(n['id'])
            if n['assetId'] not in defs and n['assetId'] not in catalog.by_id:
                raise ValueError('外部设计仅支持可核验的原生整件，不能混入白模、未绑定或冲突模型。')
    rows=[]
    visited=0
    def visit(node,parent,path,group,locked):
        nonlocal visited
        visited+=1
        if visited>25000:
            raise ValueError('组合访问量超过 25000，请分区提交。')
        if not node['visible']:
            return
        locked=locked or node['locked']
        world=parent@local(node)
        key=node['assetId']
        if key in defs:
            for c in defs[key]['components']:
                visit(c,world,path+node['name']+' / ',group,locked)
            return
        if len(rows)>=800:
            raise ValueError('外部设计展开后超过 800 件，请分区提交。')
        basis=world[:3,:3]
        scale=np.linalg.norm(basis,axis=0)
        if not np.all(np.isfinite(scale)) or min(scale)<.001 or max(scale)>50.000001:
            raise ValueError('展开后单轴倍率须为 0.001 到 50。'+node['name'])
        rotation=basis/scale
        if np.max(np.abs(rotation.T@rotation-np.eye(3)))>1e-5:
            raise ValueError('组合出现剪切变形，请改为等比缩放。'+node['name'])
        position=world[:3,3]+base
        if not np.all(np.isfinite(position)) or max(abs(position))>1.e6:
            raise ValueError('展开后位置越界。'+node['name'])
        angles=list(map(math.degrees,blender_matrix_to_euler(rotation)))
        out=dict(node,name=path+node['name'],layer=group or '场景',locked=locked)
        rows.append((out,catalog.by_id[key],position.tolist(),scale.tolist(),angles))
    for n in checked['nodes']:
        visit(n,np.eye(4),'',n['layer'],False)
    notes.extend(t[:400] for t in checked.get('notes',[])[:20])
    notes.append('按外部星构坐标展开可见件，保留位置与原生材质。未再自动避让，请在试摆中检查重叠。')
    return rows
