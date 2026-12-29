"""One named GIA file per group. Miliastra-Blender-Toolkit direct_export.py
97402a1e49f1 (GPL-3.0), merged with the project's atomic writer and source check.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import replace
from pathlib import Path
import time

import bpy

from ...config import EXPORT, checked_path
from ...io.exchange import inspect_file
from ..appearance import strict_bool
from ..files import filename
from ..gia_codec import export_gia_bytes
from ..direct_export import export_documents
from .prefabs import collect, build_models


def file_batches(sources, options):
    # 估算和写文件必须在同一批零件上再处理集合、部位或名称分组。
    grouped = defaultdict(list)
    for item in sources:
        plan = item.get('group_plan') or {}
        uid = ('owner', plan['owner']) if plan.get('configured') and plan.get('owner') else ('group', item['group'])
        grouped[uid].append(item)
    defaults=options.copy()
    for rows in grouped.values():
        label = rows[0]['group']
        plan = rows[0].get('group_plan') or {}
        if not plan.get('configured') and len(rows) == 1:
            # A standalone primitive remains the model root. No empty holder is added.
            options = dict(defaults, root_kind='OBJECT', root_uid=rows[0]['uid'])
        else:
            options = defaults.copy()
            if plan.get('configured'):
                from .prefabs import _options
                options.update(_options(plan))
        yield rows, options


def export_prefabs(doc, obs, request):
    raw = request.get('directory', str(EXPORT))
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("请先选择导出文件夹")
    folder = Path(bpy.path.abspath(raw)) if raw.startswith('//') else Path(raw)
    folder = checked_path(folder/'检查.gia', {'.gia'}, write=True).parent
    if folder.exists() and not folder.is_dir():
        raise ValueError("导出目标需要是一个文件夹")
    replace_existing = strict_bool(request.get('replace', False), '允许覆盖')
    write_manifest = strict_bool(request.get('write_manifest', False), '导出清单')
    options = dict(request, mode='grouped_hosts')
    from ...io import receipts, relief
    from ...project import live
    options['group_scope']=options.get('group_scope','AUTO')
    from ...io.exchange import collect as collect_output
    sources = collect_output(doc, obs, options, split_files=True)
    confirmation=receipts.check_loss(doc,sources,options)
    from ...io.appearance_guard import check as guard
    guard(doc,obs,[x for x in sources if not x.get('converted')])
    from ...project import scene_lights
    from ..gia_codec import GiaDocument
    lighting=GiaDocument(export_name='灯光与天色')
    lamps=scene_lights.add_to(lighting,doc,obs,request=options)
    if not sources and not lamps:raise ValueError("没有选中可导出的组")
    defaults=options.copy()
    plans, checks, batches, records = [], [], [], []
    timestamp = int(time.time())
    for rows, options in file_batches(sources,defaults):
        label = rows[0]['group']
        group = build_models(label, rows, options)
        for entity in group.entities:
            chosen = [r for r in rows if r['guid'] == entity.guid or r['owner'] == entity.guid]
            if not chosen:
                raise ValueError(f"{entity.name} 没有可核对的实物来源")
            native = replace(entity, kind='prefab')
            model_name = entity.name if len(group.entities) > 1 else label
            export = replace(group, entities=[native], mode='prefab', export_name=model_name)
            path = checked_path(folder / (filename(model_name) + '.gia'), {'.gia'}, write=True)
            check = inspect_file(export_gia_bytes(export, timestamp=timestamp), chosen, export,file_rows=[])
            if confirmation['antiZFight'].get('enabled'):
                relief.explain(check['antiZFight'],confirmation['antiZFight']['remaining'],exporting=True)
            checks.append(check)
            batches.append(chosen)
            records.append(options.copy())
            plans.append((export, path))
    if lamps:
        path=checked_path(folder/'灯光与天色.gia',{'.gia'},write=True)
        checks.append(inspect_file(export_gia_bytes(lighting,timestamp=timestamp),[],lighting,file_rows=[]))
        batches.append([])
        records.append(defaults.copy())
        plans.append((lighting,path))
    if request.get('preview_only'):
        return dict(checked=[c['geometry'] for c in checks], count=len(plans),
                    fileAntiZFight=[c['antiZFight'] for c in checks],
                    names=[d.export_name for d, _ in plans], written=False,**confirmation)
    reports = []
    paths = export_documents(plans, replace_existing=replace_existing, fresh_ids=False, reports=reports,
                             write_manifest=write_manifest, timestamp=timestamp)
    saved=[]
    for path,batch,(model,_),options,check in zip(paths,batches,plans,records,checks,strict=True):
        disk=inspect_file(path,batch,model)
        if disk['metrics']['sha256']!=check['metrics']['sha256']:
            raise ValueError('分组文件落盘后与核对时的内容不符，不能沿用共面检查结果')
        saved.append(receipts.record(doc,path,batch,model,dict(options,mode='grouped_hosts'),
                                     lamps if model is lighting else None,file_report=check['antiZFight']))
    # 只允许首份模型成为新的默认核对文件，独立灯光仍可点名回读。
    receipts.choose_export(doc,next((m for m in saved if m['pieces']),saved[0]))
    live.write(bpy.context.scene,doc,obs)
    return dict(**confirmation,origins=[{str(x['guid']):[x['source_ids'][0],x.get('face')] for x in batch} for batch in batches],count=len(paths), files=list(map(str, paths)), written=True,
                checked=[c['geometry'] for c in checks], revision=doc.revision,
                fileAntiZFight=[c['antiZFight'] for c in checks],
                reports=reports,receipts=[v['receipt'] for v in saved],file_origins=[v['origins'] for v in saved], game='没在游戏里看过')

