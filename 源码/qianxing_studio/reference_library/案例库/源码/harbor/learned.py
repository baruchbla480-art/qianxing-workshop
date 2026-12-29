"""GPL-3.0. Adapted 2026-12-26 from miliastra-crazyworld-3d-modeling
98f0f770: scripts/prefab_shape.py (profile), examples/road-bend/build.py (route),
scripts/blender_editor.py (matches). See NOTICE.md. Blender independent.
"""
import math

def route(s,offset,radius,turn):
    if radius<=abs(offset) or not 0<turn<=math.pi:raise ValueError('弯道内侧没有净宽')
    angle=min(max(s/radius,0.),turn)
    run=min(s,0.)+max(s-turn*radius,0.)
    return (radius*(1-math.cos(angle))+run*math.sin(angle)+offset*math.cos(angle),
            radius*math.sin(angle)+run*math.cos(angle)-offset*math.sin(angle))

def matches(index,query,hang=None,limit=None):
    terms=query.casefold().split()
    return [pid for pid,m in index.items() if (hang is None or m['top']==hang)
            and (limit is None or all(a<=b for a,b in zip(m['size'],limit)))
            and all(t in (str(pid)+' '+m['title']+' '+m['tags']).casefold() for t in terms)]

def profile(verts, along: int, across: int, lo, hi, bins: int):
    """Bin `verts` along `along`; per bin record the min/max of `across`, both normalised to [0,1]."""
    a0, a1 = lo[along], hi[along]
    c0, c1 = lo[across], hi[across]
    if a1 - a0 < 1e-9 or c1 - c0 < 1e-9:
        return []
    lo_bins: list[float | None] = [None] * (bins + 1)
    hi_bins: list[float | None] = [None] * (bins + 1)
    for v in verts:
        i = min(bins, max(0, int(round((v[along] - a0) / (a1 - a0) * bins))))
        c = (v[across] - c0) / (c1 - c0)
        lo_bins[i] = c if lo_bins[i] is None else min(lo_bins[i], c)
        hi_bins[i] = c if hi_bins[i] is None else max(hi_bins[i], c)
    return [[round(i / bins, 4), round(lo_bins[i], 4), round(hi_bins[i], 4)]
            for i in range(bins + 1) if hi_bins[i] is not None]
