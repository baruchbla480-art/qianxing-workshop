"""Blender Agent Studio 3f4fc0a26，MIT，Copyright (c) 2026 Bars。
许可见 licenses/BlenderAgentStudio.txt。复用 inspect_motion.sample_motion、
inspect_attachments 的 topology/bind/sample。工坊在当前场景执行，默认只查工作区缓存。
按 attachment-inspection.ts 的世界坐标间距和基线比较规则复算采样，不依赖 Rust。
"""
import hashlib
import json
import math
import struct
from pathlib import Path
from uuid import uuid4

import bpy
from mathutils import Vector

from ..config import WORK,checked_path,atomic_write
from ..bridge.inspect_contract import PARAMS,REQUIRED


def cache_files(directory):
    """Bound traversal, including directories; never follow directory symlinks."""
    import os
    if not directory or str(directory).startswith("\\\\"):
        return dict(nonempty_files=0, truncated=False)
    # 只统计当前工作区下的缓存，不跨工程读取目录。
    root = Path(bpy.path.abspath(directory)).resolve()
    if not root.is_relative_to(WORK) or any(k.casefold() in {'.git','$recycle.bin','_清理工作','beyond_local_save_level','external_lua_file'} for k in root.parts):
        return dict(nonempty_files=None, truncated=True, scope='outside_work')
    if root is None or not root.is_dir():
        return dict(nonempty_files=0, truncated=False)
    visited, files = 0, 0
    pending = [root]
    while pending:
        with os.scandir(pending.pop()) as entries:
            for entry in entries:
                visited += 1
                if visited > 10_000:
                    return dict(nonempty_files=files, truncated=True)
                if (entry.is_symlink() or entry.name.casefold() in {'.git','$recycle.bin','_清理工作','beyond_local_save_level','external_lua_file'}
                        or getattr(entry.stat(follow_symlinks=False),'st_file_attributes',0) & 1024):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    pending.append(entry.path)
                elif entry.is_file(follow_symlinks=False) and entry.stat().st_size > 0:
                    files += 1
    return dict(nonempty_files=files, truncated=False)


def modifier_summary(obj):
    result = []
    for mod in obj.modifiers:
        item = dict(type=mod.type, enabled=bool(mod.show_viewport))
        if mod.type == 'FLUID':
            item['fluid_type'] = mod.fluid_type
            settings = mod.domain_settings
            if settings:
                item.update(domain_type=settings.domain_type,
                            cache_type=settings.cache_type,
                            frame_start=settings.cache_frame_start,
                            frame_end=settings.cache_frame_end,
                            baked_data=bool(settings.has_cache_baked_data),
                            baked_mesh=bool(settings.has_cache_baked_mesh),
                            use_mesh=bool(settings.use_mesh),
                            cache_files=cache_files(settings.cache_directory))
        if mod.type == 'CLOTH':
            cache = mod.point_cache
            item.update(baked=bool(cache.is_baked), frame_start=cache.frame_start,
                        frame_end=cache.frame_end)
        result.append(item)
    return result


def sample_motion(frames, names):
    if not 2 <= len(frames) <= 12 or frames != sorted(set(frames)):
        raise ValueError('Provide 2-12 distinct increasing frames')
    if any(type(frame) is not int or abs(frame) > 1_048_574 for frame in frames):
        raise ValueError('Invalid frame')
    if not 1 <= len(names) <= 8 or len(set(names)) != len(names):
        raise ValueError('Provide 1-8 distinct mesh targets')
    scene = bpy.context.scene
    targets = [scene.objects.get(name) for name in names]
    if any(obj is None or obj.type != 'MESH' for obj in targets):
        raise ValueError('Every target must be an exact mesh object in the active scene')
    if any(len(obj.modifiers) > 64 for obj in targets):
        raise ValueError('At most 64 modifiers per target')
    metadata = {obj.name: modifier_summary(obj) for obj in targets}
    samples = []
    for frame in frames:
        scene.frame_set(frame)
        graph = bpy.context.evaluated_depsgraph_get()
        objects, total_vertices = [], 0
        for obj in targets:
            evaluated = obj.evaluated_get(graph)
            mesh = evaluated.to_mesh()
            try:
                total_vertices += len(mesh.vertices)
                if total_vertices > 2_000_000 or len(mesh.polygons) > 2_000_000:
                    raise ValueError('Motion sample geometry limit exceeded')
                digest = hashlib.sha256()
                for vertex in mesh.vertices:
                    coords = [round(float(v), 6) for v in vertex.co]
                    if not all(math.isfinite(v) for v in coords):
                        raise ValueError('Non-finite evaluated geometry')
                    digest.update(struct.pack('<3d', *coords))
                matrix = [round(float(v), 6) for row in evaluated.matrix_world for v in row]
                if not all(math.isfinite(v) for v in matrix):
                    raise ValueError('Non-finite evaluated transform')
                objects.append(dict(name=obj.name, vertices=len(mesh.vertices),
                                    polygons=len(mesh.polygons), local_geometry_sha256=digest.hexdigest(),
                                    world_matrix=matrix))
            finally:
                evaluated.to_mesh_clear()
        samples.append(dict(frame=frame, objects=objects))
    return dict(schema_version=1, frames=frames, modifiers=metadata, samples=samples,
                limitations=[
                    'Viewport evaluated meshes at explicit samples; no guarantee between frames.',
                    'Geometry digest includes vertex order; change is not proof of useful deformation.',
                    'Bake flags and cache-file presence do not prove cache completeness or physical correctness.',
                    'Modifier evaluation memory is not bounded by the post-evaluation vertex limit.',
                ])


PREFIX = "bas:surface:"
DEFORMERS = {
    "ARMATURE", "CAST", "CORRECTIVE_SMOOTH", "CURVE", "DISPLACE",
    "HOOK", "LAPLACIANDEFORM", "LAPLACIANSMOOTH", "LATTICE",
    "MESH_DEFORM", "SHRINKWRAP", "SIMPLE_DEFORM", "SMOOTH",
    "SURFACE_DEFORM", "WARP", "WAVE", "NORMAL_EDIT", "WEIGHTED_NORMAL",
}


def topology(mesh):
    """Hash ordered connectivity, excluding positions that may deform."""
    digest = hashlib.sha256()
    digest.update(str(len(mesh.vertices)).encode())
    for edges in mesh.edges:
        digest.update(("e" + ",".join(map(str, edges.vertices)) + ";").encode())
    for polygon in mesh.polygons:
        digest.update(("p" + ",".join(map(str, polygon.vertices)) + ";").encode())
    return digest.hexdigest()


def bind(spec, signatures=None):
    """Bind one patch, sharing immutable source topology within this request."""
    obj = bpy.context.scene.objects.get(spec["objectName"])
    if obj is None or obj.type != "MESH":
        raise ValueError(f'Anchor requires an existing mesh: {spec["objectName"]}')
    if len(obj.data.vertices) > 500_000 or len(obj.data.polygons) > 500_000:
        raise ValueError("Anchor mesh exceeds 500000 vertices or polygons")
    if ("vertexIndices" in spec) == ("vertexGroup" in spec):
        raise ValueError("Each anchor requires exactly one vertexIndices or vertexGroup selector")
    if "vertexGroup" in spec:
        group = obj.vertex_groups.get(spec["vertexGroup"])
        if group is None:
            raise ValueError(f'Missing vertex group: {spec["vertexGroup"]}')
        weights = [(v.index, g.weight) for v in obj.data.vertices
                   for g in v.groups if g.group == group.index and g.weight > 0]
    else:
        indices = spec["vertexIndices"]
        if any(type(i) is not int or i < 0 or i >= len(obj.data.vertices) for i in indices):
            raise ValueError("Vertex index outside original mesh")
        if len(indices) != len(set(indices)):
            raise ValueError("Duplicate vertex index")
        weights = [(i, 1.0) for i in indices]
    if not 1 <= len(weights) <= 4096:
        raise ValueError("An anchor must bind 1..4096 vertices; use a small boundary patch")
    weights.sort()
    if signatures is None:
        signatures = {}
    if obj.name not in signatures:
        signatures[obj.name] = topology(obj.data)
    signature = signatures[obj.name]
    binding = hashlib.sha256(json.dumps([obj.name, signature, weights]).encode()).hexdigest()
    # The centroid is invariant under uniform rescaling of the group weights.
    # Identify aliases without changing the historical repair-binding hash.
    total = sum(weight for _, weight in weights)
    normalized = [(index, weight / total) for index, weight in weights]
    return obj, weights, signature, dict(
        id=PREFIX + spec["id"], object_name=obj.name, selector=spec,
        vertex_count=len(weights), binding_sha256=binding,
        surface_weights=normalized,
        topology_sha256=signature,
    )


def sample(bindings):
    """Evaluate each bound object once per frame and preserve anchor order."""
    scene = bpy.context.scene
    graph = bpy.context.evaluated_depsgraph_get()
    anchors_by_id = {}
    groups = {}
    for binding in bindings:
        groups.setdefault(binding[0].name, []).append(binding)
    for group in groups.values():
        obj = group[0][0]
        for modifier in obj.modifiers:
            if modifier.show_viewport and modifier.type not in DEFORMERS:
                raise ValueError(f"Unsupported modifier for stable surface binding: {obj.name}/{modifier.name} ({modifier.type}); use a topology-stable inspection copy and rebind")
        evaluated = obj.evaluated_get(graph)
        mesh = evaluated.to_mesh(preserve_all_data_layers=True, depsgraph=graph)
        try:
            signature = topology(mesh)
            for _, weights, expected_signature, metadata in group:
                if signature != expected_signature:
                    raise ValueError(f"Evaluated topology changed: {obj.name}; rebind on a stable inspection copy")
                position = sum((evaluated.matrix_world @ mesh.vertices[i].co * weight
                                for i, weight in weights), Vector()) / sum(w for _, w in weights)
                if not all(math.isfinite(v) and abs(v) <= 1e9 for v in position):
                    raise ValueError("Invalid evaluated anchor position")
                anchors_by_id[metadata["id"]] = dict(
                    id=metadata["id"], kind="SURFACE_ANCHOR", parent=None,
                    semantic_role="bas:evaluated_surface_anchor",
                    world_matrix=[[1, 0, 0, position.x], [0, 1, 0, position.y],
                                  [0, 0, 1, position.z], [0, 0, 0, 1]],
                    bounds=None, mesh=None,
                )
        finally:
            evaluated.to_mesh_clear()
    return dict(
        schema_version="bas-scene-ir/0.1", source="", blender_version=bpy.app.version_string,
        frame=scene.frame_current, meters_per_unit=scene.unit_settings.scale_length,
        limitations=["Derived surface-anchor projection only; not a complete scene.",
                     "Weighted centroids of fixed vertex patches, not closest-surface distance.",
                     "Evaluated viewport modifiers; no baking, collision, orientation or unsampled-frame guarantee."],
        objects=[anchors_by_id[binding[3]["id"]] for binding in bindings],
    )



def _check(values):
    if not values or len(set(values))!=len(values):
        raise ValueError('名称或编号重复')
    return values


def _assess(evidence,params):
    records=evidence['bindings']
    scene_rows=evidence['scenes']
    labels={PREFIX+a['id'] for a in params['anchors']}
    if (evidence['schema_version']!='bas-surface-motion/0.1' or
            len(evidence['source_sha256'])!=64 or
            [s['frame'] for s in scene_rows]!=params['frames'] or
            {r['id'] for r in records}!=labels or len(records)!=len(labels)):
        raise ValueError('挂点样本帧或绑定记录不全')
    by_id={r['id']:r for r in records}
    scale=scene_rows[0]['meters_per_unit']
    points={label:[] for label in labels}
    for row in scene_rows:
        if (row['meters_per_unit']!=scale or row['source']!=scene_rows[0]['source']
                or len(row['objects'])!=len(labels) or {o['id'] for o in row['objects']}!=labels):
            raise ValueError('采样对象、来源或单位改变')
        for obj in row['objects']:
            p=[obj['world_matrix'][i][3] for i in range(3)]
            if not all(type(t) in (float,int) and math.isfinite(t) and abs(t)<=1.e9 for t in p):
                raise ValueError('挂点世界坐标无效')
            points[obj['id']].append(p)
    checks=[dict(frame=f,checks=[]) for f in params['frames']]
    summary=[]
    for c in params['connections']:
        ai,bi=PREFIX+c['anchorA'],PREFIX+c['anchorB']
        a,b=by_id[ai],by_id[bi]
        aw,bw=a.get('surface_weights',[]),b.get('surface_weights',[])
        if a['binding_sha256']==b['binding_sha256'] or (
                aw and a['object_name']==b['object_name'] and len(aw)==len(bw)
                and all(i==j and math.isclose(x,y,rel_tol=1.e-6) for (i,x),(j,y) in zip(aw,bw))):
            raise ValueError('连接两端绑定了相同的表面区域')
        limit=c['maxDistance']
        distances=[math.dist(x,y) for x,y in zip(points[ai],points[bi])]
        failed=[]
        for row,d in zip(checks,distances):
            if d>limit:failed.append(row['frame'])
            row['checks'].append(dict(name=c['name'],object_a=ai,object_b=bi,distance=d,max_distance=limit,
                                      status='gap_detected' if d>limit else 'within_tolerance'))
        idx=distances.index(max(distances))
        summary.append(dict(name=c['name'],maxDistance=limit,worstFrame=checks[idx]['frame'],
                            maximumDistance=distances[idx],failingFrames=failed,
                            status='gap_detected' if failed else 'within_tolerance'))
    motion=[dict(id=k,maximumDisplacementFromFirstFrame=max(math.dist(points[k][0],p) for p in points[k])) for k in sorted(points)]
    return dict(status='constraints_failed' if any(c['failingFrames'] for c in summary) else 'review_required',
                metersPerUnit=scale,sourceSha256=evidence['source_sha256'],
                bindings=[{k:v for k,v in b.items() if k not in ('surface_weights','selector')} for b in records],
                connections=summary,samples=checks,anchorMotion=motion,
                limitations=['只检查指定帧和固定顶点的加权中心。局部穿插、旋转或未采样的帧可能被遗漏。',
                             '静止点不证明动作充分。更换拓扑后重新确认选点，导出再导入的网格须另验。'])


def _compare(old,new):
    if old['metersPerUnit']!=new['metersPerUnit']:raise ValueError('基线场景单位不同')
    previous={b['id']:b['binding_sha256'] for b in old['bindings']}
    changed=[b['id'] for b in new['bindings'] if previous[b['id']]!=b['binding_sha256']]
    changes=[]
    for x,y in zip(old['connections'],new['connections']):
        first,second=set(x['failingFrames']),set(y['failingFrames'])
        changes.append(dict(name=x['name'],baselineMaximumDistance=x['maximumDistance'],
                            candidateMaximumDistance=y['maximumDistance'],
                            distanceDelta=y['maximumDistance']-x['maximumDistance'],
                            repairedFrames=sorted(first-second),newlyFailingFrames=sorted(second-first)))
    status=('rebind_review_required' if changed else
            'constraints_regressed' if any(c['newlyFailingFrames'] for c in changes) else
            'selected_constraints_improved' if any(c['repairedFrames'] for c in changes) else
            'no_constraint_status_change')
    return dict(status=status,changedBindings=changed,changes=changes,
                baselineSourceSha256=old['sourceSha256'],candidateSourceSha256=new['sourceSha256'])


def _encode(value):
    return json.dumps(value,sort_keys=True,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode('utf8')


def _baseline(reference,params):
    path=checked_path(reference,{'.json'})
    if path.stat().st_size>16*1024*1024:raise ValueError('挂点基线超过 16 MiB')
    try:
        data=json.loads(path.read_bytes())
        if any(data['request'][k]!=params[k] for k in ('frames','anchors','connections')):
            raise ValueError('基线选点、帧号、连接或容差不同')
        return _assess(data['evidence'],params)
    except (KeyError,IndexError,TypeError,json.JSONDecodeError) as exc:
        raise ValueError('基线缺少完整的挂点证据') from exc


def inspect(doc,obs,r):
    """直接检查当前 Blender 求值结果，成功与失败均归还原来的帧和子帧。"""
    from ..bridge.mcp_server import _deep
    cmd=r['cmd']
    params={k:r[k] for k in PARAMS[cmd] if k in r}
    _deep(params,dict(type='object',properties=PARAMS[cmd],required=REQUIRED[cmd]),cmd)
    frames=params['frames']
    if frames!=sorted(set(frames)):raise ValueError('帧号必须严格递增，不能重复')
    target=params.get('outputJson',WORK/'逐帧检查'/(uuid4().hex+'.json'))
    path=checked_path(target,{'.json'},write=True)
    if path.exists():raise ValueError('只允许输出新 JSON，不能覆盖旧证据')
    scene=bpy.context.scene
    def resolve(name):
        ob=obs.get(name)
        exact=scene.objects.get(name)
        if ob is not None and exact is not None and ob!=exact:
            raise ValueError('部件编号与另一个物体重名，请填写完整物体名')
        ob=ob if ob is not None else exact
        if not ob or ob.type!='MESH' or scene.objects.get(ob.name)!=ob:
            raise ValueError('找不到当前场景网格 '+name)
        return ob.name
    source='scene://'+str(getattr(doc,'project_uid',''))+'/'+scene.name
    prior=scene.frame_current,scene.frame_subframe
    comparison=None
    try:
        if cmd=='blender_inspect_motion':
            names=_check([resolve(n) for n in params['objectNames']])
            report=sample_motion(frames,names)
            report.update(source=source,blender_version=bpy.app.version_string,
                          source_sha256=hashlib.sha256(_encode([source,report['samples']])).hexdigest(),
                          hash_scope='当前稿指定帧的世界矩阵和求值网格摘要')
            data=report
        else:
            anchors=params['anchors']
            ids=_check([spec['id'] for spec in anchors])
            _check([c['name'] for c in params['connections']])
            for item in params['connections']:
                a,b=item['anchorA'],item['anchorB']
                if a==b or a not in ids or b not in ids:
                    raise ValueError('连接需要两个不同的已声明挂点')
            previous=_baseline(params['baselineJson'],params) if 'baselineJson' in params else None
            signatures={}
            bindings=[bind(dict(a,objectName=resolve(a['objectName'])),signatures) for a in anchors]
            rows=[]
            for f in frames:
                scene.frame_set(f)
                rows.append(dict(sample(bindings),source=source))
            evidence=dict(schema_version='bas-surface-motion/0.1',bindings=[b[3] for b in bindings],scenes=rows)
            evidence['source_sha256']=hashlib.sha256(_encode(evidence)).hexdigest()
            evidence['hash_scope']='当前稿挂点绑定及采样场景'
            report=_assess(evidence,params)
            if previous is not None:comparison=_compare(previous,report)
            data=dict(request=params,evidence=evidence,report=report,comparison=comparison)
    finally:
        if (scene.frame_current,scene.frame_subframe)!=prior:scene.frame_set(prior[0],subframe=prior[1])
    raw=_encode(data)
    atomic_write(path,raw)
    disk=path.read_bytes()
    if disk!=raw or _encode(json.loads(disk))!=raw:raise ValueError('逐帧证据回读不一致')
    return dict(report=report,outputJson=str(path),comparison=comparison,sha256=hashlib.sha256(disk).hexdigest())

