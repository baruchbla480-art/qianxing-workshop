"""只在中文预演时估静态装饰数。手改变化不能解释时保留活稿，不冒用原来的件数。"""
from __future__ import annotations
import numpy as np
from stage4_car.simplify import _right
from .kit import tx,world
from .reduce import arrange


def measure(p,parts,snapshot,level):
    info={}
    for k,r in parts.items():
        actual=snapshot.get(k,{})
        info[k]=dict(altered=[],parent=actual.get('parent'),lock=actual.get('lock',r.get('lock',[])),
                     mat=actual.get('mat',r['c']))
    rows,_,_=arrange(dict(p=p,info=info,parts=parts),level)
    n=0
    for row in rows.values():
        if row['k']!='mesh' or row.get('native_prism'):
            n+=1
            continue
        tri=tx(row['v'],world(row))[np.asarray(row['f'])]
        n+=2*len(tri)-int(_right(tri).sum())
    return dict(decorations=n,hosts=(n+998)//999,request_rows=len(rows))


def preview_count(plan,manual,level,budget):
    if level not in ('near','light','sign'):raise ValueError('预演只支持近看、轻量或保细招')
    if type(budget)!=int or budget<0:raise ValueError('预算须为非负整数')
    snapshot=plan['snap']['parts']
    old,new=plan['old'],plan['new']
    affected=plan['report']['changed']
    data=dict(level=level,limit=budget,estimate_only=True,known=False,
              added=sorted(new.keys()-old.keys()),removed=sorted(old.keys()-new.keys()),
              moved=sorted(k for k,fields in affected.items() if 'm' in fields),
              source_before=len(snapshot),source_after=len(snapshot)+len(new)-len(old))
    if manual or old.keys()!=snapshot.keys() or any(o.get('hide_render') for o in snapshot.values()) or (
            plan['snap']['scene'].get('hidden_collections')):
        return dict(data,reason='含手改或禁渲染，按工作快照核算')
    try:
        before=measure(plan['st']['p'],old,snapshot,level)
        after=measure(plan['p2'],new,snapshot,level)
    except (ValueError,ArithmeticError,KeyError) as ex:
        return dict(data,reason='需按工作快照核算。'+str(ex))
    data.update(known=True,before=before,after=after,
                delta=after['decorations']-before['decorations'],
                over_by=max(0,after['decorations']-budget) if budget else 0)
    return data
