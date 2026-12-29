"""疯狂世界 scripts/prefab_shape.py，GPL-3.0。仅取纯计算，完整原件见 workart/library/疯狂世界。"""
AXES = ("x", "y", "z")
BINS = 20
FLAT_EPS = 0.02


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


def span_of(prof) -> float:
    tops = [p[2] for p in prof]
    return (max(tops) - min(tops)) if tops else 0.0


def analyse(verts, lo, hi, bins: int = BINS):
    profiles: dict[str, list] = {}
    for a in range(3):
        for c in range(3):
            if a == c:
                continue
            profiles[f"{AXES[a]}/{AXES[c]}"] = profile(verts, a, c, lo, hi, bins)

    # Extrusion axis: the cross-section is constant along it.
    extrusion = None
    for e in range(3):
        p, q = [k for k in range(3) if k != e]
        if span_of(profiles[f"{AXES[e]}/{AXES[p]}"]) < FLAT_EPS and \
           span_of(profiles[f"{AXES[e]}/{AXES[q]}"]) < FLAT_EPS:
            extrusion = e
            break

    if extrusion is None:
        return "freeform", profiles, None, None, None

    p, q = [k for k in range(3) if k != extrusion]
    # Treat world Z as "height" when it is in the cross-section; otherwise the smaller extent.
    if q == 2:
        along, across = p, q
    elif p == 2:
        along, across = q, p
    else:
        along, across = (p, q) if (hi[p] - lo[p]) >= (hi[q] - lo[q]) else (q, p)

    prof = profiles[f"{AXES[along]}/{AXES[across]}"]
    tops = [r[2] for r in prof]
    cross = {f"{AXES[along]}/{AXES[across]}": prof,
             f"{AXES[across]}/{AXES[along]}": profiles[f"{AXES[across]}/{AXES[along]}"]}

    if span_of(prof) < FLAT_EPS:
        return "box", profiles, AXES[extrusion], cross, None

    rising = all(tops[i + 1] >= tops[i] - FLAT_EPS for i in range(len(tops) - 1))
    falling = all(tops[i + 1] <= tops[i] + FLAT_EPS for i in range(len(tops) - 1))
    if rising or falling:
        return "extruded_right_triangle", profiles, AXES[extrusion], cross, None

    peak = tops.index(max(tops))
    if 0.2 * len(tops) <= peak <= 0.8 * len(tops):
        left, right = tops[:peak], tops[peak + 1:][::-1]
        n = min(len(left), len(right))
        if n >= 2 and max(abs(left[-1 - i] - right[i]) for i in range(n)) < 0.08:
            return "extruded_isoceles", profiles, AXES[extrusion], cross, None

    # Curved profile: emit a roof envelope with t=0 at the HIGH end.
    env = prof if tops[0] >= tops[-1] else [[round(1 - r[0], 4), r[1], r[2]] for r in reversed(prof)]
    return "extruded_curve", profiles, AXES[extrusion], cross, env


