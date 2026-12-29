"""生成独立构件、重开比对，再以现有千星链路出包。所有生成均另建目录。"""
import argparse
import json
import sys
import time
from pathlib import Path
from uuid import uuid4
import numpy as np

if __name__ == '__main__':
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from harbor.forms import recipe
from harbor.model import TMP, WORK, asset, digest, safe, tx, world, write
from harbor.pack import package, verify
from harbor.reuse import real_rows
from harbor.runner import job
from stage4.kit import geometry


def display_mesh(rows):
    """用项目中实测的 20001925 替换理想直角板，只供实物检查和展示。"""
    wedge = asset(20001925)
    points = np.asarray(wedge['v']).reshape(-1, 3).tolist()
    faces = np.asarray(wedge['tri']).reshape(-1, 3).tolist()
    return [dict(r, v=points, f=faces) if 'native_prism' in r else r for r in rows]


def compare(rows, actual):
    if len(actual) != len(rows) or {r['i'] for r in actual} != rows.keys():
        raise ValueError('实际包件数或选回关系不符')
    worst = 0.
    for r in actual:
        src = rows[r['i']]
        if r.get('sources',[r['i']]) != [r['i']] or r['c'] != src['c']:
            raise ValueError('来源或颜色不符 ' + r['i'])
        v = tx(geometry(src)[0], world(src))
        w = tx(geometry(r)[0], world(r))
        if 'native_prism' in r:
            dist = np.linalg.norm(v[:, None] - w[None, :], axis=2)
            err = max(dist.min(0).max(), dist.min(1).max())
        else:
            err = np.linalg.norm(v - w, axis=1).max()
        if not np.isfinite(err) or err > .00002:
            raise ValueError('显示角点偏差超过 0.02 毫米 ' + r['i'])
        worst = max(worst, float(err))
    return worst * 1000


def read_shell(folder, rows):
    from .reconstruct import reconstruct
    verify(folder/'输入/request.json',folder/'千星候选')
    records=json.loads((folder/'千星候选/readback.json').read_bytes())['records']
    return reconstruct(rows,records)


def measure(mod,params,rows,folder):
    if params.get('form') in ('canoe','bath'):
        from .sheet import verify as sheet_check
        parts = list(rows.values())
        back, expanded, stats = read_shell(folder,parts)
        stats['shell'] = mod.check(params,back)
        stats['plates'] = sheet_check(params,parts,expanded)
        # 展示网格和理想板的差另量，不能用 6 个船壳源件冒充数百片实物。
        delta = compare({r['i']:r for r in expanded},display_mesh(expanded))
        return stats,delta
    actual = real_rows(folder)
    return mod.check(params,actual),compare(rows,display_mesh(actual))


def create(name, dest, changes=None, budget=999):
    mod, params, parts, _ = recipe(name, changes)
    if type(budget) != int or not 1 <= len(parts) <= budget:
        raise ValueError(f'需要 {len(parts)} 件，预算 {budget} 件')
    safe(dest, new=True)
    ident = dict(project_id='pier-forms', lineage_id=uuid4().hex, instance_id=uuid4().hex, revision=1)
    rows = {r['i']: dict(r, uid=uuid4().hex) for r in parts}
    state = dict(compact=False, keep=[], name=name, params=params)
    part = safe(TMP/('构件-'+ident['instance_id']), new=True)
    part.mkdir(parents=True)
    path = part/'构件.blend'
    start = job('form_create', dest=path, form=state, ident=ident, rows=list(rows.values()))
    after = job('form_check', src=path)
    if start != after or after['form'] != state or after['ident'] != ident or after['parts'].keys() != rows.keys():
        raise ValueError('重开后构件不符')
    for i, (uid, m) in after['parts'].items():
        # 缩放分量没有米制单位。厚板的局部厚度只有 0.1 米，改在世界坐标核每个顶点。
        src, actual = world(rows[i]), np.asarray(m).reshape(4, 4)
        v = geometry(rows[i])[0]
        error = np.linalg.norm(tx(v, src) - tx(v, actual), axis=1).max()
        if uid != rows[i]['uid'] or not np.isfinite(error) or error > .000003:
            raise ValueError('重开后世界顶点或编号不符 ' + i)
    # 打包沿用同一批 UID。轻微浮点舍入只在重开和实包回读时比较。
    stage = part/'完整'
    result = package(rows, state, ident, stage, budget=budget)
    metrics,delta = measure(mod,params,rows,stage)
    report = dict(name=name, params=params, ident=ident, counts=result['counts'],
                  measurements=metrics, display_error_mm=delta,
                  blend=digest(path.read_bytes()), basis=after['basis'],
                  gia=digest((stage/'千星候选/candidate.gia').read_bytes()), game=False)
    write(stage/'核验.json', report)
    write(stage/'参数.json', changes or {})
    path.rename(stage/'构件.blend')
    dest.parent.mkdir(parents=True, exist_ok=True)
    # Windows 新写完的工程偶尔仍被短暂占用。只重试本次新建目录的发布，绝不覆盖。
    for delay in (0,.15,.4,.8,1.5):
        if delay:
            time.sleep(delay)
        try:
            safe(dest, new=True)
            stage.rename(dest)
            break
        except PermissionError:
            if delay == 1.5:
                raise RuntimeError(f'新稿被占用，完整副本保留在 {stage}')
    return report


def prompt():
    options = [
        ('拱窗','width','窗宽，米',2.16), ('步桥','width','拱宽，米',5.68),
        ('齿轮','teeth','齿数，整数',19), ('绞盘','bore','轴孔直径，米',.20),
        ('斜背椅','span','椅脚间净跨，米',.4318), ('站桌','tilt','脚踏角度，度',15.),
        ('雪松舟','beam','船宽，米',.71628), ('卷边浴缸','length','缸长，米',1.79),
    ]
    print('从配方另做一份，原来的工程和手改都留在原处。')
    for j, (name, _, label, default) in enumerate(options, 1):
        print(f'{j}  {name}    {label}    默认 {default}')
    choice = int(input('选编号 1 到 8  '))
    if not 1 <= choice <= len(options):
        raise ValueError('请输入 1 到 8 的编号')
    name,key,label,default = options[choice-1]
    value = input(f'{name} · {label}（回车沿用 {default}）  ').strip()
    return name,{key:type(default)(value) if value else default}


if __name__ == '__main__':
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('name', nargs='?', choices=['拱窗','加宽窗','步桥','齿轮','改齿','绞盘','斜背椅','加宽椅','站桌','雪松舟','宽舱','卷边浴缸'])
    cli.add_argument('--params', default='{}', help='要改变的参数，使用 JSON 对象')
    cli.add_argument('--budget', type=int, default=999)
    args = cli.parse_args()
    try:
        name,changes = (args.name,json.loads(args.params)) if args.name else prompt()
        output = WORK/'构件续改'/(name+'-'+uuid4().hex[:10])
        data = create(name, output, changes, args.budget)
        print('已另存并重开核对',output/'构件.blend')
        print('本地回读',data['counts']['decorations'],'件，游戏未验。')
    except (ValueError, RuntimeError, TypeError, EOFError) as exc:
        raise SystemExit('未发布新稿。'+str(exc))
