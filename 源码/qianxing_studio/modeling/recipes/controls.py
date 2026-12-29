"""配方标量、向量控件、部位文字及 OpenSCAD 参数组。文件仅作为数据解析。"""
from copy import deepcopy
import json
import math
import re
import unicodedata

from ...config import checked_path
from ...project import limits, transaction as tx
from ...protocol.files import atomic_write, available
from ...vendor.pascal.runtime import Worker

WORKER = Worker('recipes.mjs')
SPECIAL = ('@pose', '@time', '@pivots', '@labels', '@colors', '@space', '@budget', '@mount')
UNITS = dict(m='米', count='个', rad='弧度', s='秒', bool='开关', choice='选项')


def name(value):
    if not isinstance(value, str) or not value.strip() or '\x00' in value:
        raise ValueError('请输入名称')
    return unicodedata.normalize('NFC', value.strip())


def _no_duplicate(pairs):
    result = {}
    for key, value in pairs:
        key = unicodedata.normalize('NFC', key)
        if key in result:
            raise ValueError('文件中有重复的名称 ' + key)
        result[key] = value
    return result


def read_file(path):
    path = checked_path(path, {'.json'})
    if path.stat().st_size > 8 * 1024 * 1024:
        raise ValueError('配方或参数组文件超过 8 MiB，无法读入')
    try:
        value = json.loads(path.read_text('utf-8-sig'), object_pairs_hook=_no_duplicate)
    except (RecursionError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f'请检查 JSON 文件 {path.name}，{exc}') from exc
    if not isinstance(value, dict):
        raise ValueError('配方或参数组应为 JSON 对象')
    return value


def write_file(path, value):
    dest = available(checked_path(path, {'.json'}, write=True))
    data = json.dumps(value, indent=2, allow_nan=False, ensure_ascii=False) + '\n'
    atomic_write(dest, data.encode('utf8'))
    return str(dest)


def _mapping(value, text):
    if not isinstance(value, dict) or not all(isinstance(k, str) for k in value):
        raise ValueError(text + ' 应为按编号列出的对象')
    return value


def _number(value, label):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(label + ' 需要有限数值')
    return value


def _ratio(x, label):
    if not 0 <= _number(x, label) <= 1:
        raise ValueError(label + ' 应在 0 到 1 之间')
    return x


def _declared(recipe):
    specs = {p['id']: p for p in recipe['parameters']}
    parts = {p['id']: p for p in recipe['parts']}
    slots = {s['id']: s for s in recipe['slots']}
    return specs, parts, slots


def widgets(d):
    specs, parts, slots = _declared(d['recipe'])
    fields, used = [], set()
    for key, item in _mapping(d.get('controls', {}), '控件').items():
        if (not key or key.startswith('@') or key in specs or not isinstance(item, dict)
                or set(item) - {'label', 'bind'}):
            raise ValueError(f'控件 {key} 需要独立名称、说明和绑定参数')
        bind = item.get('bind')
        if (not isinstance(bind, list) or not 1 <= len(bind) <= 4 or
                not all(isinstance(b, str) and b in specs and specs[b]['unit'] not in ('choice', 'bool')
                        for b in bind) or len(set(bind)) != len(bind) or used.intersection(bind)):
            raise ValueError(f'{key} 的向量要绑定 1 到 4 个不同的数值参数，每个只绑定一次')
        used.update(bind)
        fields.append(dict(id=key, label=name(item.get('label', key)), kind='vector', bind=bind,
                           specs=[specs[b] for b in bind]))
    for key, spec in specs.items():
        if key not in used:
            unit = spec['unit']
            kind = {'bool': 'toggle', 'choice': 'choice', 'count': 'count'}.get(unit, 'number')
            fields.append(dict(spec, kind=kind))
    for key, part in parts.items():
        fields.append(dict(id='@label.' + key, label=part['label'], kind='text', default=part['label']))
    for key, slot in slots.items():
        fields.append(dict(id='@color.' + key, label=slot['label'], kind='color', default=slot['color']))
    return fields


def normalize(d, values):
    """把数值、组合控件和开合、外框轴转换成可随装配重算的一份参数。"""
    specs, parts, slots = _declared(d['recipe'])
    controls = d.get('controls', {})
    out = {}
    for key, value in _mapping(values, '参数').items():
        if key in controls:
            bind = controls[key]['bind']
            if not isinstance(value, (tuple, list)) or len(value) != len(bind):
                raise ValueError(f'{key} 需要 {len(bind)} 个分量')
            for field, v in zip(bind, value):
                if field in values:
                    raise ValueError(f'请勿同时设置 {key} 和 {field}')
                out[field] = _number(v, field)
        elif key in specs:
            spec = specs[key]
            if spec['unit'] == 'bool' and type(value) is bool:
                value = int(value)
            if spec['unit'] == 'choice' and isinstance(value, str):
                if value not in spec['options']:
                    raise ValueError(spec['label'] + ' 没有这一项 ' + value)
                value = spec['options'].index(value)
            out[key] = _number(value, spec['label'])
        elif key in SPECIAL:
            out[key] = deepcopy(value)
        else:
            raise ValueError(f'配方没有参数 {key}')
    for key, value in _mapping(out.get('@labels', {}), '部位名称').items():
        if key not in parts:
            raise ValueError(f'配方没有部位 {key}')
        out['@labels'][key] = name(value)
    for key, value in _mapping(out.get('@colors', {}), '材质槽').items():
        if key not in slots or not isinstance(value, str) or not re.fullmatch('#[0-9a-fA-F]{6}', value):
            raise ValueError(f'{key} 应为现有材质槽，色号请写成 #RRGGBB')
    joint_parts = {j['child'] for j in d['recipe'].get('joints', []) if j['kind'] != 'fixed'}
    joint_parts.update(p['id'] for p in parts.values() if p.get('motion'))
    def check_joint(key):
        if key not in joint_parts and not any(re.fullmatch(re.escape(p) + r'~\d+', key) for p in joint_parts):
            raise ValueError(f'配方没有活动关节 {key}')
    if '@pose' in out:
        if '@time' in out:
            raise ValueError('请选开合比例或时间中的一种')
        pose = out['@pose']
        if isinstance(pose, dict):
            for key, ratio in _mapping(pose, '开合比例').items():
                if key != '*':
                    check_joint(key)
                _ratio(ratio, key + ' 开合比例')
        else:
            _ratio(pose, '开合比例')
    if '@time' in out:
        limits.scalar(out['@time'], '动作时间', nonnegative=True)
    if '@space' in out:
        space = tx.vec3(out['@space'], '可用长宽高')
        if min(space) <= 0:
            raise ValueError('可用长宽高均须大于零')
    if '@budget' in out and (type(out['@budget']) is not int or out['@budget'] < 0):
        raise ValueError('件数预算请用非负整数')
    if '@mount' in out and type(out['@mount']) is not bool:
        raise ValueError('贴合参考面请用开关')
    anchors = _mapping(out.get('@pivots', {}), '外框轴')
    for key, anchor in anchors.items():
        check_joint(key)
        if isinstance(anchor, list):
            anchors[key] = anchor = {'at': anchor}
        if (not isinstance(anchor, dict) or set(anchor) - {'shape', 'at', 'includeChildren'}
                or not isinstance(anchor.get('shape', ''), str)
                or type(anchor.get('includeChildren', False)) is not bool):
            raise ValueError(f'请指定 {key} 的轴点和可选的形状编号')
        for value in tx.vec3(anchor.get('at'), '轴点 XYZ 比例'):
            _ratio(value, '外框比例')
    return out


def updated(d, previous, request):
    incoming = dict(_mapping(request.get('params', {}), '参数'))
    for key in SPECIAL:
        if key[1:] in request:
            incoming[key] = request[key[1:]]
    previous = deepcopy(previous)
    for key in list(incoming):
        if key in SPECIAL and incoming[key] is None:
            del incoming[key]
            previous.pop(key, None)
    normalized = normalize(d, incoming)
    if '@pose' in normalized:
        previous.pop('@time', None)
    if '@time' in normalized:
        previous.pop('@pose', None)
    for key in ('@labels', '@colors', '@pivots'):
        if key in normalized:
            normalized[key] = {**previous.get(key, {}), **normalized[key]}
    return normalize(d, {**previous, **normalized})


def arguments(d, values, scale=(1., 1., 1.), budget=None):
    values = normalize(d, values)
    parameters = {k: v for k, v in values.items() if not k.startswith('@')}
    options = {k[1:]: v for k, v in values.items() if k.startswith('@')}
    if 'space' in options:
        options['space'] = [v / abs(s) for v, s in zip(options['space'], scale)]
    if budget is not None:
        options['budget'] = min(options.get('budget', budget), budget)
    return dict(recipe=d['recipe'], parameters=parameters, options=options)


def feasible(args, keys=None):
    keys = list(keys or [p['id'] for p in args['recipe']['parameters']])
    return WORKER.call(dict(cmd='limit', keys=keys, **args))


def evaluate(d, values, *, scale=(1., 1., 1.), budget=None, build=False, keys=None, uid=None):
    args = arguments(d, values, scale, budget)
    try:
        return WORKER.call(dict(cmd='build' if build else 'evaluate', **args))
    except ValueError as error:
        findings = feasible(args, keys)
        choices = [f"{row['label']} 按步长最多 {row['maximum']:.15g}（其余值不变）"
                   for row in findings if row['status'] == 'feasible']
        if any(row['status'] in ('timeout', 'precision') for row in findings):
            choices.append('部分范围过大，未查明上限')
        if not choices:
            choices.append('只改一项仍放不下，请增加可用空间或同时调整关联参数')
        raise limits.LimitError(str(error), dict(parameters=findings), choices, object_id=uid) from error


def validate_definition(d):
    if not isinstance(d, dict) or d.get('qx_recipe') is not True or not isinstance(d.get('recipe'), dict):
        raise ValueError('请提供纯数据的 Pascal 配方')
    if d.get('components') or d.get('qx_assembly'):
        raise ValueError('手搭配方与参数配方不能重复展开')
    WORKER.call(dict(cmd='parse', recipe=d['recipe']))
    widgets(d)
    seen = set()
    for key, values in _mapping(d.get('presets', {}), '参数组').items():
        if name(key) in seen or key != name(key):
            raise ValueError('参数组，请用规范且不重复的名称')
        seen.add(key)
        WORKER.call(dict(cmd='evaluate', **arguments(d, values)))


def _literal(value):
    if isinstance(value, str):
        if value.strip().lower() in ('true', 'false'):
            return value.strip().lower() == 'true'
        try:
            return json.loads(value, object_pairs_hook=_no_duplicate)
        except json.JSONDecodeError:
            try:
                return float(value)
            except ValueError:
                return value
    return value


def export_sets(d):
    fields = widgets(d)
    sets = {}
    for key, values in d.get('presets', {}).items():
        row = {}
        for field in fields:
            id_, kind = field['id'], field['kind']
            if kind == 'vector':
                v = [values.get(spec['id'], spec['default']) for spec in field['specs']]
            elif kind in ('text', 'color'):
                continue
            elif kind == 'toggle':
                v = bool(values.get(id_, field['default']))
            else:
                v = values.get(id_, field['default'])
            row[id_] = json.dumps(v, ensure_ascii=False, allow_nan=False)
        for opt in SPECIAL:
            if opt in values:
                row[opt] = json.dumps(values[opt], ensure_ascii=False, allow_nan=False)
        sets[key] = row
    return dict(fileFormatVersion='1', parameterSets=sets)


def import_sets(d, data):
    if str(data.get('fileFormatVersion')) != '1':
        raise ValueError('只接受 OpenSCAD 第一版参数组文件')
    result = {}
    for key, values in _mapping(data.get('parameterSets'), '参数组').items():
        key = name(key)
        if key in result:
            raise ValueError('参数组重名 ' + key)
        values = normalize(d, {k: _literal(v) for k, v in _mapping(values, key).items()})
        evaluated = evaluate(d, values)
        result[key] = {**evaluated['evaluation']['parameters'], **values}
    return result
