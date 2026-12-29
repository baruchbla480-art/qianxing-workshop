"""取自自家 源码/harbor/bundle.py 的实物提取和三表审计。仅核对，不修写。"""
import copy, hashlib, json
import numpy as np
from . import archive as store
from ...config import checked_path

TABLES = {'素材': 'assets', '摆放': 'placement', '画面': 'visual'}
HEADER = ('project_id', 'instance_id', 'lineage_id', 'revision', 'units', 'coordinate_system', 'blend_sha256')
EPS = 1e-5  # 浮点矩阵及位置，表内为 7 位小数，Blender 以单精度求值


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def parse(raw):
    def unique(pairs):
        require(len(dict(pairs)) == len(pairs), 'JSON 键重复')
        return dict(pairs)
    data = json.loads(raw, object_pairs_hook=unique)
    json.dumps(data, allow_nan=False)  # 包括溢出到无限大的指数记法
    return data


def probe(scene,anchors,views):
    """仅由新的隔离后台 Blender 进入。读取求值网格和世界矩阵，绝不执行工程中的脚本。"""
    import bpy
    require(bpy.app.background and bpy.app.version[:2] == (5, 3), '需要隔离后台 Blender 5.3')
    require(bpy.ops.wm.open_mainfile(filepath=str(scene), load_ui=False, use_scripts=False)=={'FINISHED'}, '无法读取旧稿实物')
    bpy.context.view_layer.update()
    require(not bpy.data.libraries, '样件仍链接外部库')
    images = [im for im in bpy.data.images if im.source == 'FILE']
    require(all(im.packed_file for im in images), '样件缺少内嵌贴图')
    deps = bpy.context.evaluated_depsgraph_get()
    rows, ids = {}, set()
    for ob in bpy.context.scene.objects:
        if ob.type != 'MESH':
            continue
        key, uid = ob.get('ag_part_id'), ob.get('ag_source_uid')
        require(key and uid and key not in rows and uid not in ids, '实物部位或 UID 缺失或重复')
        ids.add(uid)
        ev = ob.evaluated_get(deps)
        row = dict(source_uid=uid, role=ob.get('ag_role'), name=ob.name,
                   world_matrix=[list(r) for r in ev.matrix_world])
        rows[key] = row
        if 'official_prefab_id' not in ob:
            continue
        verts = np.empty(3 * len(ev.data.vertices), dtype=np.float32)
        ev.data.vertices.foreach_get('co', verts)
        verts = verts.reshape(-1, 3)
        require(len(verts) and np.isfinite(verts).all(), '缺网格 ' + key)
        row.update(asset_id=int(ob['official_prefab_id']), locked=ob.get('ag_locked'),
                   display_source=ob.get('ag_display_source'), geometry=ob.get('ag_geometry_evidence'),
                   standin=ob.get('ag_is_standin'), asset_revision=ob.get('miliastra_asset_revision'),
                   catalog_revision=ob.get('native_catalog_revision'), location=list(ev.location),
                   scale=list(ev.scale), rotation_xyz_rad=list(ev.rotation_euler),
                   bounds_min=verts.min(axis=0).tolist(), bounds_max=verts.max(axis=0).tolist(),
                   vertices=len(verts), vertex_sha256=digest(verts.tobytes()))
        for flag in ('owner_id', 'group_id', 'hand_placed', 'lock_color'):
            if 'ag_' + flag in ob:
                row[flag] = ob['ag_' + flag]
    from mathutils import Vector
    from mathutils.bvhtree import BVHTree
    # 在实际承托网格上找最近点。世界坐标构树，避免非均匀缩放改变法向。
    trees={}
    need={r['hit_part_id'] for r in anchors.values()}
    samples={}
    for ob in bpy.context.scene.objects:
        key=ob.get('ag_part_id')
        if key not in rows:continue
        ev=ob.evaluated_get(deps)
        if key in need:
            trees[key]=BVHTree.FromPolygons([ev.matrix_world @ v.co for v in ev.data.vertices],
                                             [tuple(p.vertices) for p in ev.data.polygons])
        if views and any(key in v['ids'] for v in views):
            samples[key]=[ev.matrix_world @ p.center for p in ev.data.polygons[::max(1,len(ev.data.polygons)//32)]]
    mounts={}
    for key,r in anchors.items():
        target=r['hit_part_id']
        require(target in trees and target!=key,'无效承托 '+key)
        anchor=Vector(values(r,'anchor_world'))
        hit,n,idx,d=trees[target].find_nearest(anchor)
        require(hit is not None,'承托面不存在 '+target)
        if d>.0005:
            mounts[key]=dict(target=target,anchor=list(anchor),nearest=list(hit),normal=list(n),distance_m=d,
                              verified=False,issue='记录落点偏离实物表面，须核对支撑')
            require(r['mount_mode']!='hang_under_beam','挂点离开承托面 '+key+' → '+target)
            continue
        normal=Vector(values(r,'hit_normal'))
        require(abs(normal.length-1)<.0001 and n.dot(normal)>.9999,'承托面方向不符 '+key)
        mode=r['mount_mode']
        mat=np.asarray(rows[key]['world_matrix'])
        if mode=='hang_under_beam':
            tip=(mat @ np.r_[values(r['contact_report'],'tip_local'),1.])[:3]
            expected=np.asarray(anchor)+[0.,0.,float(r['contact_report']['effective_sink_m'])]
            require(n.z<0 and error(tip,expected)<.0005,'挂灯顶点和挂点不符 '+key)
        else:
            axis=normal if mode=='surface_align_slope' else Vector((0,0,1))
            delta=Vector(mat[:3,3])-anchor
            require(n.z>0 and delta.cross(axis).length<=.0005,'落地点与实物轴心错位 '+key)
        mounts[key]=dict(target=target,verified=True,face=idx,distance_m=d,normal=list(n),anchor=list(hit),mode=mode)
    from .harbor_visibility import analyze_visibility_bpy
    sight=[]
    for view in views:
        eye=Vector(values(view,'eye'))
        blocked={};clear=0
        for k in view['ids']:
            for pt in samples.get(k,[]):
                vec=pt-eye
                if vec.length<1e-5:continue
                found,_,_,_,ob,_=bpy.context.scene.ray_cast(deps,eye,vec.normalized(),distance=vec.length+.0001)
                if not found:continue
                first=ob.get('ag_part_id')
                if first in view['ids']:clear+=1
                else:blocked[first]=blocked.get(first,0)+1
        analysis=analyze_visibility_bpy(bpy.context.scene,view['camera'],view['ids'],
                                        placements_meta=anchors,resolution=tuple(view['resolution']),
                                        samples=view['samples'])
        sight.append(dict(vista=view['vista'],subject=view['subject'],clear=clear,blocked=blocked,
                          stage=view['stage'],current_geometry=analysis))
    return dict(mounts=mounts,sight=sight,blender=bpy.app.version_string, packed=len(images),
                                 blend_sha256=digest(scene.read_bytes()), objects=rows)


def values(row, key, shape=(3,)):
    a = np.asarray(row[key])
    require(a.shape == shape and a.dtype.kind in 'fiu' and np.isfinite(a).all(), '无效向量或矩阵 ' + key)
    return a.astype(float)


def error(a, b):
    return float(np.max(np.abs(a - b)))


def transforms(key, row, ob):
    """只读核对。镜像轴不一致也必须报告，不能静默修改原表。"""
    for name in ('location', 'rotation_xyz_rad'):
        require(error(values(row, name), values(ob, name)) <= EPS, key + ' 位移或旋转不符')
    old = values(row, 'world_matrix', (4,4))
    actual = values(ob, 'world_matrix', (4,4))
    scale, true_scale = values(row, 'scale'), values(ob, 'scale')
    delta = error(old, actual)
    if delta <= EPS and error(scale, true_scale) <= EPS:
        return delta, None
    raise ValueError(key + ' 世界矩阵或缩放不符，原件未改')


def references(value, objects):
    if isinstance(value, list):
        return sum(references(item, objects) for item in value)
    if not isinstance(value, dict):
        return 0
    if 'part_id' in value:
        key = value['part_id']
        require(key in objects, '画面引用未知部件 ' + str(key))
        if 'source_uid' in value:
            require(value['source_uid'] == objects[key]['source_uid'], '画面 UID 不符 ' + key)
    return int('part_id' in value) + sum(references(v, objects) for v in value.values())


def audit(tables, scene):
    """纯数据复核。返回单独副本，调用方负责对照首查清单和原件。"""
    tables = copy.deepcopy(tables)
    require(set(tables) in ({'摆放'}, set(TABLES)), '三表缺件')
    p = tables['摆放']
    for k, t in tables.items():
        require(t['schema'] == 'ag.studio.v1.' + TABLES[k] and t['in_game_verified'] is False, '格式或实机标志不符')
        require(all(t[x] and t[x] == p[x] for x in HEADER) and type(t['revision']) is int, '三表身份或代次不符')
    require(p['units'] == 'metres' and p['coordinate_system'] == 'Blender +Z-up metres, front -Y, right +X',
            '不支持的坐标系')
    require(p['blend_sha256'] == scene['blend_sha256'], '工程摘要不符')
    require(p['revision'] == len(p['history']) + 1 and all(item['revision'] == i
            for i,item in enumerate(p['history'], 2)), '摆放历史代次不连续')
    objects, rows = scene['objects'], p['placements']
    require(rows and set(rows) == {k for k,x in objects.items() if 'asset_id' in x}, '摆放件与原生实物不全')
    uids = [r['source_uid'] for r in rows.values()]
    require(len(uids) == len(set(uids)) and all(uids), '摆放 UID 重复或为空')
    require(len({x['source_uid'] for x in objects.values()}) == len(objects), '实物 UID 重复')
    summary = p['summary']
    require(summary['total_placements'] == summary['real_mesh_count'] == len(rows)
            and summary['locked_count'] == sum(r['locked'] for r in rows.values())
            and summary['hand_placed_count'] == sum(r['hand_placed'] for r in rows.values()), '摆放统计不符')
    fixes, errors, refs = [], {}, 0
    if '素材' in tables:
        a, v = tables['素材'], tables['画面']
        require(sorted({r['asset_id'] for r in rows.values()}) == sorted(a['used_asset_ids']), '使用清单不符')
        require(a['summary']['included_assets'] == len(a['assets']), '素材统计不符')
        for k,r in a['assets'].items():
            require(str(r['asset_id']) == k and r['asset_id'] == r['prefab_id']
                    and r['template_binding']['source_revision'] == a['catalog_revision']
                    and r['template_binding']['source'] == a['catalog_source']
                    and r['collision_evidence']['game_collision_verified'] is False, '素材身份或来源不符 ' + k)
        refs = references(v, objects)
        require(v['visibility_checks'], '缺少画面检查')
        for check in v['visibility_checks']:
            require(check['vista'] in v['cameras'] and check['subject_id'] in objects
                    and set(check['subject_part_ids']) <= objects.keys(), '机位或主体部件不符')
            require(all(o.get('source_uid') for o in check['occluders_detail']), '遮挡身份缺失')
    for k,r in rows.items():
        ob = objects[k]
        require(k == r['part_id'] and r['hit_object']==r['hit_part_id'] and r['hit_part_id'] in objects and
                all(r[x] == ob[x] for x in ('source_uid','asset_id','role','locked','owner_id',
                    'group_id','hand_placed','lock_color') if x in ob), '实物身份、归属、承托或锁定不符 ' + k)
        binding, src = r['template_binding'], r['display_source']
        require(r['geometry_evidence'] == ob['geometry'] == 'evaluated_mesh' and r['real_mesh_verified'] is True
                and ob['standin'] is r['is_standin'] is False and binding['status'] == 'bound'
                and binding['template_id'] == ob['asset_id'] and binding['asset_revision'] == ob['asset_revision']
                and binding['source_revision'] == src['catalog_revision'] == ob['catalog_revision']
                and binding['source'] == src['library'] and ob['display_source'] == src['library']+'/'+src['file']
                and r['collision_evidence']['game_collision_verified'] is False, '来源或绑定不实 ' + k)
        if '素材' in tables:
            asset = a['assets'][str(r['asset_id'])]
            require(asset['name'] == r['asset_name'] and all(asset[x] == r[x] for x in
                    ('template_binding','display_source','geometry_evidence','is_standin','collision_evidence')),
                    '素材与摆放来源不一致 ' + k)
            require(all(error(values(ob,x), values(asset,x)) <= 0.0005 for x in ('bounds_min','bounds_max')),
                    '网格包围盒偏差超过 0.5 毫米 ' + k)
        errors[k], fix = transforms(k,r,ob)
        if fix:
            fixes.append(fix)
    return tables, dict(identity={x:p[x] for x in HEADER}, placed=len(rows), objects=len(objects),
                        visual_refs=refs, packed=scene['packed'], blender=scene['blender'],
                        max_input_matrix_error=max(errors.values()), corrections=fixes,
                        in_game_verified=False, collision_verified=False,
                        scope='工程未存项目号与代次，按文件摘要和表头核对。部位身份、来源、锁定与矩阵按实物核。实物挂点核面距和方向。sight 保留面中心抽测，同时从原相机复算当前实物的遮挡与单层 Alpha 或蓝通道裁切。不模拟折射，旧阶段另列。')


def verify_sight(check,actual):
    label=check['vista']+' · '+check['subject_id']
    for field in ('subject_part_ids','grid_dims','status','isolated_hits','opaque_visible_hits',
                  'alpha_aware_visible_hits','alpha_transparent_pass_events','alpha_leaf_occluded_rays',
                  'solid_occluded_rays','support_occluded_rays','opaque_bvh_visible_fraction','alpha_aware_visible_fraction'):
        require(actual[field]==check[field],'实物可见率与画面记录不符 '+label+' · '+field)
    def counts(record):
        return sorted((detail['part_id'],detail['source_uid'],detail['lost_rays'])
                      for detail in record['occluders_detail'])
    require(counts(check)==counts(actual),'实物遮挡者或遮挡量不符 '+label)


def inspect(path, request, run_worker):
    """只拼固定同级文件名，不跟随 JSON 内的路径或脚本。"""
    folder=path.parent
    pins={}
    def member(name):
        target=folder/name
        file=checked_path(target,{'.blend','.json'})
        require(file==target and not target.is_symlink(),'配套文件不能重定向')
        pins[file]=store.file_sha(file)
        return file
    def read(file):
        require(file.stat().st_size<=64*1024*1024,'单表超过 64 MiB，请分开检查')
        return parse(file.read_bytes().decode('utf-8-sig'))

    manifest=folder/'清单.json'
    table_names={'摆放.json','素材.json','画面.json'}
    prior=None
    if path.name in table_names|{'清单.json','核对.json','实物.blend'} and manifest.exists():
        checks=read(member('清单.json'))
        require(isinstance(checks,dict),'清单须按文件名列出摘要')
        required={'摆放.json','实物.blend'}
        require(set(checks)-{'核对.json'} in (required,required|table_names),'清单缺件、三表不全或含未知路径')
        require(path==manifest or path.name in checks,'指定表未登记在清单中')
        for name,expected in checks.items():
            require(pins[member(name)]==expected,'清单摘要不符 '+name)
        if '核对.json' in checks:prior=read(folder/'核对.json')
        tables={name:read(folder/(name+'.json')) for name in TABLES if name+'.json' in checks}
        blend=folder/'实物.blend'
    elif path.stem.startswith(('placements_','waiting_hall_')):
        code=path.stem.removeprefix('placements_').removeprefix('waiting_hall_')
        blend=member('waiting_hall_'+code+'.blend')
        tables={'摆放':read(member('placements_'+code+'.json'))}
    else:
        require(path.name in table_names,'请使用同目录清单、摆放表或配套样件名，不能跟随表内路径')
        blend=member('实物.blend')
        tables={name:read(member(name+'.json')) for name in TABLES if (folder/(name+'.json')).exists()}
    require(tables['摆放']['blend_sha256']==pins[blend],'实物文件与摆放表摘要不符')
    visual=tables.get('画面',{})
    views=[]
    history=[]
    expected=[]
    for v in visual.get('visibility_checks',[]):
        label=v['vista']+' · '+v['subject_id']
        cam=visual['cameras'][v['vista']]
        recorded=v['camera']
        require(cam['location']==recorded['location'] and cam['target']==recorded['target']
                and cam['lens']==recorded['lens'] and cam['lens']>0,'画面相机与机位不符 '+label)
        isolated,visible=v['isolated_hits'],v['alpha_aware_visible_hits']
        require(0<=v['opaque_visible_hits']<=visible<=isolated and
                sum(row['lost_rays'] for row in v['occluders_detail'])==isolated-visible,
                '遮挡计数不符 '+label)
        if v['stage']=='before_fix':
            history.append(dict(vista=v['vista'],subject=v['subject_id'],stage=v['stage'],
                                reason='只存有历史画面记录，当前实物已经移动',verified=False))
            continue
        samples=v.get('coarse_pass',{}).get('samples_cols',v['samples_used'])
        resolution=recorded['resolution']
        require(type(samples)==int and 1<=samples<=2048 and len(resolution)==2 and
                all(type(k)==int and k>0 for k in resolution) and
                samples**2*resolution[1]/resolution[0]<=4_194_304,'原网格过大或无效 '+label)
        views.append(dict(eye=cam['location'],camera=dict(cam,name=v['vista']),resolution=resolution,samples=samples,
                          vista=v['vista'],subject=v['subject_id'],ids=v['subject_part_ids'],stage=v['stage']))
        expected.append(v)
    anchors={key:{f:row[f] for f in ('anchor_world','hit_part_id','hit_normal','mount_mode','contact_report')}
             for key,row in tables['摆放']['placements'].items()}
    scene=run_worker(dict(cmd='harbor',source=str(blend),sha256=pins[blend],anchors=anchors,views=views))
    tables,report=audit(tables,scene)
    report.update(mounts=scene['mounts'],sight=scene['sight'],unverified_history=history)
    require(len(expected)==len(scene['sight']),'缺少实际画面复核')
    for check,actual in zip(expected,scene['sight']):
        verify_sight(check,actual['current_geometry'])
        actual['verified']=True
    if prior is not None:
        require(all(prior[k]==report[k] for k in ('identity','placed','objects','visual_refs')),
                '原核对记录与当前实物或表头不符')
    require(all(member_path.resolve()==member_path and store.file_sha(member_path)==sha
                for member_path,sha in pins.items()),'核对期间有文件变动，请重新读取')
    p=tables['摆放']
    matches={}
    for key,row in p['placements'].items():
        if request.get('part_id') and key!=request['part_id']:continue
        matches[key]={field:row[field] for field in ('source_uid','asset_id','asset_name','hit_part_id','world_matrix','locked','hand_placed')}
    for key,item in matches.items():
        item['mount']=scene['mounts'][key]
        item['sight']=[r for r in scene['sight'] if key in r['current_geometry']['subject_part_ids'] or
                       any(o['part_id']==key for o in r['current_geometry']['occluders_detail'])]
    require(matches,'这组清单里没有指定部位')
    return dict(project=p['project_id'],revision=p['revision'],name=p['instance_id'],count=report['placed'],
                audit=report,matches=matches,files={k.name:v for k,v in pins.items()},
                **({'document':tables} if request.get('full') else {}))


