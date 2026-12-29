"""离线接收 ag.studio.v1 三表或独立摆放表。仅用显式提供的本地文件和首查摘要。

在项目根目录执行 python -I -B -X utf8 源码/harbor/bundle.py --help。
源表中的绝对路径、脚本、启动命令都不跟随。输出只在主对话的新目录。
"""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import uuid4

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / '草稿/能力吸收/Codex/三表修复'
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


def write(path, data):
    with path.open('xb') as f:
        f.write(data if isinstance(data, bytes) else
                json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False).encode())


def probe(folder):
    """仅由新的隔离后台 Blender 进入。读取求值网格和世界矩阵，绝不执行工程中的脚本。"""
    import bpy
    require(bpy.app.background and bpy.app.version[:2] == (5, 3), '需要隔离后台 Blender 5.3')
    scene = folder / '实物.blend'
    bpy.ops.wm.open_mainfile(filepath=str(scene), load_ui=False, use_scripts=False)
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
    write(folder/'实物.json', dict(blender=bpy.app.version_string, packed=len(images),
                                 blend_sha256=digest(scene.read_bytes()), objects=rows))


def read_scene(folder):
    from stage4.safe import blender_args, room
    room()
    env = os.environ.copy()
    for key in ('PYTHONPATH', 'PYTHONHOME', 'STAGE4_YUANXING_LIBRARY', 'AG_MCP_CATALOG_PATH'):
        env.pop(key, None)
    for key in ('TEMP', 'TMP', 'HOME', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA',
                'BLENDER_USER_RESOURCES', 'BLENDER_USER_CONFIG', 'BLENDER_USER_SCRIPTS',
                'BLENDER_USER_EXTENSIONS', 'CUDA_CACHE_PATH', 'OPTIX_CACHE_PATH', 'XDG_CACHE_HOME'):
        path = folder / key
        path.mkdir()
        env[key] = str(path)
    env.update(PYTHONDONTWRITEBYTECODE='1', AG_YUANXING_LIBRARY='DISABLED',
               OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', PYTHONUTF8='1')
    with (folder/'后台.log').open('xb') as log:
        subprocess.run(blender_args(Path(__file__).resolve(), folder), cwd=folder, env=env,
                       stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, check=True,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    return parse((folder/'实物.json').read_bytes())


def values(row, key, shape=(3,)):
    a = np.asarray(row[key])
    require(a.shape == shape and a.dtype.kind in 'fiu' and np.isfinite(a).all(), '无效向量或矩阵 ' + key)
    return a.astype(float)


def error(a, b):
    return float(np.max(np.abs(a - b)))


def transforms(key, row, ob, repair):
    """唯一可纠正的是实物多出一条镜像轴。原始摆放点只在同一支撑平面重投影。"""
    for name in ('location', 'rotation_xyz_rad'):
        require(error(values(row, name), values(ob, name)) <= EPS, key + ' 位移或旋转不符')
    old = values(row, 'world_matrix', (4,4))
    actual = values(ob, 'world_matrix', (4,4))
    scale, true_scale = values(row, 'scale'), values(ob, 'scale')
    delta = error(old, actual)
    if delta <= EPS and error(scale, true_scale) <= EPS:
        return delta, None
    require(repair and not row['locked'] and not row['hand_placed'], key + ' 世界矩阵或缩放不符')
    axes = np.flatnonzero(scale * true_scale < 0)
    require(len(axes) == 1 and error(abs(scale), abs(true_scale)) <= EPS, key + ' 非单轴镜像')
    axis = int(axes[0])
    mirrored = old.copy()
    mirrored[:,axis] *= -1
    require(error(mirrored, actual) <= EPS and np.linalg.det(old[:3,:3]) > 0
            and np.linalg.det(actual[:3,:3]) < 0, key + ' 镜像以外的矩阵差异')
    contact = row['contact_report']
    require(contact.get('slope_mode') == 'align_slope' and contact.get('foot_contacts')
            and error(values(contact, 'scale'), scale) <= EPS, key + ' 非顺坡落脚样件')
    before = copy.deepcopy(row)
    normal, origin = values(row, 'hit_normal'), values(row, 'anchor_world')
    require(abs(np.linalg.norm(normal) - 1) < EPS, '支撑面法向异常')
    move = actual @ np.linalg.inv(old)
    for foot in contact['foot_contacts']:
        xyz = (move @ np.r_[values(foot, 'world_xyz'), 1.0])[:3]
        gap = float((xyz - origin) @ normal)
        require(abs(gap - foot['signed_gap_m']) <= EPS, '镜像改变了承托，需重做落脚')
        foot.update(world_xyz=xyz.tolist(), signed_gap_m=gap)
    gaps = [f['signed_gap_m'] for f in contact['foot_contacts']]
    contact.update(scale=true_scale.tolist(), max_gap_m=max(gaps), min_gap_m=min(gaps))
    row.update(scale=true_scale.tolist(), world_matrix=actual.tolist())
    return delta, dict(part_id=key, source_uid=row['source_uid'], axis='XYZ'[axis],
                       note='按实物修表。原脚点按镜像重投影至原支撑平面，未测游戏碰撞。',
                       before={k:before[k] for k in ('scale','world_matrix','contact_report')},
                       after={k:row[k] for k in ('scale','world_matrix','contact_report')})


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


def audit(tables, scene, repair=False):
    """纯数据复核。返回单独副本，调用方负责对照首查清单和原件。"""
    tables = copy.deepcopy(tables)
    require(set(tables) in ({'摆放'}, set(TABLES)), '三表缺件')
    require(not repair or len(tables) == 1, '修镜像只处理独立摆放表')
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
        require(k == r['part_id'] and r['hit_part_id'] in objects and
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
        errors[k], fix = transforms(k,r,ob,repair)
        if fix:
            fixes.append(fix)
    require(not repair or len(fixes) == 1, '须恰有一处单轴镜像差异')
    return tables, dict(identity={x:p[x] for x in HEADER}, placed=len(rows), objects=len(objects),
                        visual_refs=refs, packed=scene['packed'], blender=scene['blender'],
                        max_input_matrix_error=max(errors.values()), corrections=fixes,
                        in_game_verified=False, collision_verified=False,
                        scope='工程未存项目号与代次，按首查文件摘要和表头核对。部位身份、来源、锁定与矩阵按实物核。画面仅核引用，不证明图像和游戏效果。')


def checked_inputs(blend, documents, receipt):
    from stage4.safe import check_path
    def read(path):
        return check_path(path, file=True, roots=(ROOT/'草稿/能力吸收', ROOT/'样板/能力吸收')).read_bytes()
    hashes = parse(read(receipt))
    paths = dict(documents, blend=blend)
    raw = {key:read(path) for key,path in paths.items()}
    for key, path in paths.items():
        require(digest(raw[key]) == hashes.get(path.name), '与首查摘要不符或清单缺项 ' + path.name)
    require(blend.suffix.lower() == '.blend', '只接受 .blend 工程')
    return raw


def receive(blend, documents, receipt, repair=False):
    from stage4.safe import check_path
    raw = checked_inputs(blend, documents, receipt)
    tables = {k:parse(raw[k]) for k in documents}
    require(tables['摆放']['blend_sha256'] == digest(raw['blend']), '禁止重定位到异版工程')
    d = check_path(OUT/uuid4().hex[:12], roots=(OUT,), new=True)
    d.mkdir(parents=True)
    write(d/'实物.blend', raw['blend'])
    scene = read_scene(d)
    clean, report = audit(tables, scene, repair)
    # 修正后再走严格核对。新建目录保留输入摘要，不推测缺失渲染的文件位置。
    _, strict = audit(clean, scene)
    report['max_verified_matrix_error'] = strict['max_input_matrix_error']
    report['input_sha256'] = {k:digest(v) for k,v in raw.items()}
    report['remapped_from'] = tables['摆放']['sample_path']
    report['note'] = '原始缩略图和渲染路径仅作出处，未跟随。重验时使用同目录的清单和工程。'
    sealed = {'实物.blend':scene['blend_sha256']}
    for key, table in clean.items():
        table['sample_path'] = '实物.blend'
        table['reproduce_entry'] = '源码/harbor/bundle.py'
        name = key + '.json'
        write(d/name, table)
        sealed[name] = digest((d/name).read_bytes())
    require(raw == checked_inputs(blend, documents, receipt)
            and digest((d/'实物.blend').read_bytes()) == sealed['实物.blend'], '读取期间输入发生变化')
    write(d/'核对.json', report)
    sealed['核对.json'] = digest((d/'核对.json').read_bytes())
    write(d/'清单.json', sealed)
    return d


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--blend', type=Path, required=True, help='显式指定独立工程，以摘要重定位')
    parser.add_argument('--receipt', type=Path, required=True, help='主线独立记录的文件名到 SHA-256 对照表')
    data = parser.add_mutually_exclusive_group(required=True)
    data.add_argument('--bundle', type=Path, help='含素材、摆放、画面三张表的目录')
    data.add_argument('--placement', type=Path, help='只读独立摆放表')
    parser.add_argument('--repair-mirror', action='store_true', help='仅另存一次可核实的单轴镜像差异')
    args = parser.parse_args()
    docs = ({k:args.bundle/(k+'.json') for k in TABLES} if args.bundle else {'摆放':args.placement})
    try:
        print(receive(args.blend, docs, args.receipt, args.repair_mirror))
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.CalledProcessError) as exc:
        parser.error('未发布核对结果，保留原件。' + str(exc))


if __name__ == '__main__':
    if 'bpy' in sys.modules:
        probe(Path(sys.argv[sys.argv.index('--')+1]))
    else:
        sys.path.insert(0, str(ROOT/'源码'))
        main()
