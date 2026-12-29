"""A03 纯数据配方。按钮与命令统一调用此入口，工程写入统一走 proposals。"""
from copy import deepcopy

from ...project import assembly, limits, patch, proposals, rebuild, transaction as tx
from ...project.fingerprint import _digest
from ...project.schema import new_uid
from . import controls
from .controls import validate_definition
from .generate import find_root, generate, mount, place_on_surface, update_root
from .mesh import apply_emission, make_object, replace_mesh
from .panel import draw, register, unregister

TITLES = {
    'make_recipe': '按参数搭建', 'define_recipe': '收下配方', 'adjust_recipe': '调整配方',
    'pose_recipe': '摆开合姿态', 'inspect_recipe': '查看配方', 'list_recipes': '配方一览',
    'check_recipe': '核对配方', 'recipe_limit': '量可调上限', 'recipe_schema': '配方格式',
    'preset_recipe': '管理参数组', 'place_on_surface': '落到台面', 'mount_recipe': '贴合安装面',
    'write_recipe': '写出配方',
}
READ_ONLY = {'inspect_recipe', 'list_recipes', 'check_recipe', 'recipe_limit', 'recipe_schema', 'write_recipe'}


def handles(cmd):
    return cmd in TITLES


def _definition(doc, key):
    d = doc.definitions.get(key)
    if not d or not d.get('qx_recipe'):
        raise ValueError(f'找不到参数配方 {key}')
    return d


def _inline(r):
    if 'path' in r and 'recipe' in r:
        raise ValueError('请只选配方原文或配方文件中的一种')
    raw = controls.read_file(r['path']) if 'path' in r else r['recipe']
    if not isinstance(raw, dict):
        raise ValueError('配方应为纯数据 JSON 对象')
    if raw.get('qx_recipe') is True:
        return dict(qx_recipe=True, components=[], recipe=raw.get('recipe'),
                    controls=raw.get('controls', {}), presets=raw.get('presets', {}))
    return dict(qx_recipe=True, components=[], recipe=raw, controls=r.get('controls', {}), presets={})


def _describe(key, d):
    recipe = d['recipe']
    return dict(definition=key, name=recipe['name'], description=recipe['description'],
                controls=controls.widgets(d), presets=list(d.get('presets', {})),
                mounting=recipe.get('mounting', {'attachTo': 'floor'}), slots=recipe['slots'])


def _report(root):
    info = root.params['qx_recipe_info']
    ev = info['evaluation']
    return dict(root=root.uid, definition=root.params['definition'], params=deepcopy(root.params['assembly_values']),
                pivots=info['pivots'], timeline=info['timeline'], motions=ev['motions'], surfaces=root.anchors,
                cuts=ev['cuts'], shape_count=len(ev['shapes']), mesh_count=info['meshes'],
                light_count=len(ev['lights']), triangles=ev['triangles'], dimensions=root.params['assembly_size'])


def _check(d, values):
    args = controls.arguments(d, values)
    report = controls.WORKER.call(dict(cmd='validate', recipe=args['recipe'], parameters=args['parameters']))
    diagnostics = report.get('diagnostics', [])
    report['diagnostics'] = diagnostics[:20]
    report['omitted'] = max(0, len(diagnostics) - 20)
    sweep = report.get('sweep') or {}
    report['message'] = ('配方求值通过' if report.get('valid') else '配方求值未通过') + (
        f" · 扫参 {sweep}" if sweep else '') + (
        ' · ' + str(diagnostics[0]['message']) if diagnostics else '')
    return report


def _read(doc, obs, r):
    cmd = r['cmd']
    if cmd == 'recipe_schema':
        return controls.WORKER.call(dict(cmd='schema'))
    if cmd == 'list_recipes':
        return dict(definitions={k: _describe(k, d) for k, d in doc.definitions.items() if d.get('qx_recipe')})
    root = None
    if 'recipe' in r or ('path' in r and cmd in ('check_recipe', 'recipe_limit')):
        d = _inline(r)
        key = r.get('definition')
    elif r.get('id') or 'definition' not in r:
        root = find_root(doc, r.get('id'))
        key = root.params['definition']
        d = _definition(doc, key)
    else:
        key = r['definition']
        d = _definition(doc, key)
    if cmd in ('write_recipe', 'preset_recipe'):
        data = controls.export_sets(d) if cmd == 'preset_recipe' else d
        path = controls.write_file(r.get('path'), data)
        return dict(path=path, definition=key, message='已写到 ' + path)
    if cmd == 'check_recipe' and not root and not r.get('params'):
        # 交给上游检查完整的错误路径，包含缺字段、无效树、表达式和默认值。
        try:
            controls.WORKER.call(dict(cmd='parse', recipe=d['recipe']))
        except ValueError:
            report = controls.WORKER.call(dict(cmd='validate', recipe=d['recipe']))
            report['omitted'] = max(0, len(report.get('diagnostics', [])) - 20)
            report['diagnostics'] = report.get('diagnostics', [])[:20]
            report['message'] = '配方未通过 · ' + report['diagnostics'][0]['message']
            return report
    values = controls.updated(d, root.params['assembly_values'] if root else {}, r)
    if cmd == 'check_recipe':
        report = _check(d, values)
        try:
            result = controls.evaluate(d, values, scale=root.scale if root else [1.] * 3)
            report['needs'] = result['needs']
        except limits.LimitError as e:
            report.update(valid=False, message=str(e), **e.report())
        return report
    if cmd == 'recipe_limit':
        args = controls.arguments(d, values, root.scale if root else [1.] * 3)
        keys = [r['parameter']] if r.get('parameter') else None
        rows = controls.feasible(args, keys)
        message = ' · '.join(x['label'] + (' 按步长最多 ' + str(x['maximum']) if 'maximum' in x else
            ' 没有单项可行值' if x['status'] == 'none' else ' 未查明') for x in rows)
        return dict(parameters=rows, message=message)
    report = _describe(key, d)
    if root:
        report.update(_report(root), info=root.params['qx_recipe_info'])
    if r.get('full'):
        report['data'] = deepcopy(d)
    return report


def _sets(d, root, r):
    action = r.get('action')
    presets = d.setdefault('presets', {})
    if action == 'read':
        incoming = controls.import_sets(d, controls.read_file(r.get('path')))
        duplicates = set(incoming) & presets.keys()
        if duplicates and r.get('replace') is not True:
            raise ValueError('以下参数组重名，请先另存或明确替换 ' + '、'.join(sorted(duplicates)))
        presets.update(incoming)
    else:
        key = controls.name(r.get('name'))
        if action == 'save':
            if key in presets and r.get('replace') is not True:
                raise ValueError('参数组已经存在，请换一个名称或明确替换')
            presets[key] = deepcopy(root.params['assembly_values'])
        elif action == 'remove':
            if key not in presets:
                raise ValueError('找不到参数组 ' + key)
            del presets[key]
        else:
            raise ValueError('参数组可选 save、load、remove、read、write')
    return dict(presets=list(presets))


def dispatch(doc, obs, r, actor='user', *, preview_only=False):
    cmd = r['cmd']
    if not handles(cmd):
        raise ValueError('未知配方操作 ' + str(cmd))
    if cmd in READ_ONLY or (cmd == 'preset_recipe' and r.get('action') == 'write'):
        if preview_only or r.get('preview_only'):
            raise ValueError('预演需要会改动稿件的操作')
        return _read(doc, obs, r)
    replayed = proposals.replay(doc, r)
    if replayed:
        return replayed
    if r.get('decisions') and actor != 'user':
        raise ValueError('手改冲突由你本人处理')
    work = deepcopy(doc)
    answer = {}
    if cmd in ('make_recipe', 'define_recipe'):
        key = r.get('definition')
        if 'recipe' in r or 'path' in r:
            d = _inline(r)
            key = controls.name(key or 'recipe_' + _digest([d['recipe'], d['controls']])[:20])
            if key in doc.definitions:
                old = _definition(doc, key)
                if d['recipe'] != old['recipe'] or d['controls'] != old.get('controls', {}):
                    raise ValueError('同名配方已存在，请保留原稿并换一个配方编号')
                d = old
            else:
                patch.update_project(work, dict(upsertDefinitions={key: d}))
            validation = _check(d, {})
            answer['validation'] = validation
        else:
            d = _definition(work, key)
        answer['definition'] = key
        if cmd == 'make_recipe':
            values = controls.updated(d, {}, r)
            if r.get('preset'):
                preset = controls.name(r['preset'])
                if preset not in d.get('presets', {}):
                    raise ValueError('找不到参数组 ' + preset)
                values = controls.updated(d, d['presets'][preset], r)
            row = dict(id=r.get('id') or new_uid('recipe'), assetId=key,
                       **{k: r[k] for k in ('name', 'group', 'position', 'rotation', 'scale') if k in r})
            root, parts = assembly.generate(work, row, values)
            limits.capacity(len(doc.active_parts()) + len(parts), len(doc.active_parts()))
            for part in parts.values():
                work.add_part(part)
            answer.update(_report(root), members={p.params['component_ref']: p.uid
                                                  for p in parts.values() if p.uid != root.uid})
    else:
        root = find_root(work, r.get('id'))
        key = root.params['definition']
        d = _definition(work, key)
        if cmd == 'mount_recipe':
            answer.update(mount(work, root, r))
            tx.move_descendants(doc, work)
        elif cmd == 'place_on_surface':
            answer.update(place_on_surface(doc, work, obs, root, r))
        elif cmd == 'preset_recipe' and r.get('action') != 'load':
            answer.update(_sets(d, root, r), definition=key, root=root.uid)
        else:
            if cmd == 'preset_recipe':
                preset = controls.name(r.get('name'))
                if preset not in d.get('presets', {}):
                    raise ValueError('找不到参数组 ' + preset)
                values = deepcopy(d['presets'][preset])
            else:
                if cmd == 'pose_recipe' and 'pose' not in r and 'time' not in r:
                    raise ValueError('请输入开合比例或时间')
                values = controls.updated(d, root.params['assembly_values'], r)
            try:
                answer.update(assembly.recompile(doc, work, root, values, r.get('decisions')))
            except rebuild.Conflict as error:
                return dict(changed=False, conflicts=error.rows, revision=doc.revision, message=str(error))
            answer.update(_report(root))
    title = TITLES[cmd] + ' · ' + d['recipe']['name']
    if answer.get('validation', {}).get('valid') is False:
        title += ' · 有参数组合未通过，请点核对配方'
    if answer.get('mesh_count'):
        title += f" · {answer['mesh_count']} 个自由网格需要转件"
    result = proposals.commit_plan(doc, work, obs, r, actor, title, preview_only=preview_only)
    result.update(answer)
    return result
