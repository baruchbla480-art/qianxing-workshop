"""可单独生成的千星构件。沿用项目构件和导出链，保留细楔方向的精度。"""
from copy import deepcopy
from stage4.kit import Kit as BaseKit, matrix, ZERO


class Kit(BaseKit):
    def add(self, key, kind, p, d, color, r=ZERO, **options):
        row = super().add(key, kind, p, d, color, r, **options)
        row['m'] = matrix(p, d, r).ravel().round(12).tolist()
        return row


def recipe(name, changes=None):
    from . import arch, gear, joints, hull
    choices = {
        '拱窗': (arch, 'main'), '加宽窗': (arch, 'edit'), '步桥': (arch, 'transfer'),
        '齿轮': (gear, 'main'), '改齿': (gear, 'edit'), '绞盘': (gear, 'transfer'),
        '拱窗对角拆分': (arch, 'base'), '齿轮对角拆分': (gear, 'base'),
        '斜背椅': (joints, 'main'), '加宽椅': (joints, 'edit'), '站桌': (joints, 'transfer'),
        '斜背椅逐孔拆分': (joints, 'base'),
        '雪松舟': (hull, 'main'), '宽舱': (hull, 'edit'), '卷边浴缸': (hull, 'transfer'),
    }
    mod, key = choices[name]
    p = deepcopy(mod.CASES[key])
    if changes is None:
        changes = {}
    fixed = {'kind','mode','name','variant','split','form','method','floor_mode','spacing'}
    if type(changes) is not dict or set(changes) - (p.keys() - fixed):
        raise ValueError('参数与所选配方不符')
    for k, v in changes.items():
        if k in ('paint', 'tuning'):
            if type(v) is not dict:
                raise ValueError('手色和钉位需要部位名')
            p[k].update(v)
        else:
            p[k] = v
    rows = mod.build(p)
    for r in rows:
        if type(r.get('lock')) is bool:
            r['lock'] = ['all'] if r['lock'] else []
    measure = mod.check(p, rows)
    if len(rows) != len({r['i'] for r in rows}):
        raise ValueError('配方内出现重复部位')
    return mod, p, rows, measure
