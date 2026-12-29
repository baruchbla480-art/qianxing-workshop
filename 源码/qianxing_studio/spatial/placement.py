"""店前沿线布置和店内局部重排。输入坐标以 Blender 世界 XYZ、米、Z 向上为准。

只返回新值，不修改传入的点、手摆记录或工程。每层搁板分别调用一次区域排布。
"""
from __future__ import annotations

import bisect
import copy
import math
import random

EPS = 1e-8


def _vector(p, n):
    p = tuple(float(a) for a in p)
    if len(p) != n or not all(math.isfinite(a) for a in p):
        raise ValueError(f"需要 {n} 个有限坐标")
    return p


def _path(points):
    p = [_vector(q, 3) for q in points]
    if len(p) < 2 or any(math.dist(a[:2], b[:2]) < EPS for a, b in zip(p, p[1:])):
        raise ValueError("沿线至少要两点，相邻两点水平位置不能重合")
    return p


def _positive(x):
    if not math.isfinite(x) or x <= EPS:
        raise ValueError("间距与尺寸必须是正的有限数值")
    return x


def _lerp(p, q, u):
    return [a + u * (b - a) for a, b in zip(p, q)]


def _arc(p, spacing):
    if len(p) != 3:
        raise ValueError("圆弧请给起点、经过点和终点")
    a, b, c = p
    x, y = b[0] - a[0], b[1] - a[1]
    u, v = c[0] - a[0], c[1] - a[1]
    cross = x * v - y * u
    if abs(cross) <= EPS * math.hypot(x, y) * max(EPS, math.hypot(u, v)):
        raise ValueError("三个控制点在水平面上不能共线或重合")
    ox = a[0] + ((x*x+y*y)*v - (u*u+v*v)*y) / (2*cross)
    oy = a[1] + ((u*u+v*v)*x - (x*x+y*y)*u) / (2*cross)
    radius = math.hypot(ox-a[0], oy-a[1])
    sign = 1 if cross > 0 else -1
    angles = [math.atan2(q[1]-oy, q[0]-ox) for q in p]
    out = [list(a)]
    for i in range(2):
        theta = angles[i]
        angle = sign * ((sign * (angles[i+1] - theta)) % math.tau)
        start, end = p[i], p[i+1]
        n = max(1, math.ceil(math.hypot(radius * angle, end[2] - start[2]) / spacing))
        for j in range(1, n):
            t = j/n
            out.append([ox + radius * math.cos(theta + angle*t),
                        oy + radius * math.sin(theta + angle*t),
                        start[2] + (end[2] - start[2]) * t])
        out.append(list(end))
    return out


def _smooth(p, spacing):
    # 三次 Hermite 曲线。水平切向取相邻弦的归一化平均，高度保持单调。
    lengths = [math.dist(a[:2], b[:2]) for a, b in zip(p, p[1:])]
    slopes = [[(b[j]-a[j])/d for j in range(3)] for a, b, d in zip(p, p[1:], lengths)]
    tangents = [slopes[0]]
    for a, b in zip(slopes, slopes[1:]):
        dz = 2*a[2]*b[2]/(a[2]+b[2]) if a[2]*b[2] > 0 else 0.
        tangents.append([.5*(a[0]+b[0]), .5*(a[1]+b[1]), dz])
    tangents.append(slopes[-1])
    out = [list(p[0])]
    for i, (a, b) in enumerate(zip(p, p[1:])):
        def at(t):
            return [(1-t)**2 * ((1+2*t)*x+t*lengths[i]*u)
                    + t*t * ((3-2*t)*y + (t-1)*lengths[i]*v)
                    for x, y, u, v in zip(a, b, tangents[i], tangents[i+1])]

        def rec(lo, hi, start, end, depth):
            mid = at((lo+hi)/2)
            if depth and (math.dist(start, end) > spacing+EPS or
                          math.dist(mid, _lerp(start, end, .5)) > min(.0025, spacing*.03)):
                rec(lo, (lo+hi)/2, start, mid, depth-1)
                rec((lo+hi)/2, hi, mid, end, depth-1)
            else:
                out.append(list(end))
        # 一开始二分，以免 S 型的中点恰好落在弦上。
        center = at(.5)
        rec(0., .5, a, center, 20)
        rec(.5, 1., center, b, 20)
    return out


def sample_line(points, kind="line", spacing=.25):
    """把 XYZ 控制点采成不超过 spacing 米的折线，完整保留原控制点。

    kind='line' 沿折线，'arc' 过三点圆弧并按弧长插值高程，'smooth' 平滑经过各点。
    弧线与平滑线按水平轨迹计算，Z 为地面标高。返回 [[x,y,z], ...]。
    """
    p = _path(points)
    _positive(spacing)
    if kind == "arc":
        return _arc(p, spacing)
    if kind == "smooth":
        return _smooth(p, spacing)
    if kind != "line":
        raise ValueError(f"未知线型 {kind}")
    out = [list(p[0])]
    for a, b in zip(p, p[1:]):
        n = max(1, math.ceil(math.dist(a, b) / spacing - EPS))
        out.extend(_lerp(a, b, j/n) for j in range(1, n))
        out.append(list(b))
    return out


def _lengths(p):
    s = [0.]
    for a, b in zip(p, p[1:]):
        s.append(s[-1]+math.dist(a, b))
    return s


def _at(p, s, d):
    i = max(0, min(len(p)-2, bisect.bisect_right(s, d)-1))
    return _lerp(p[i], p[i+1], (d-s[i])/(s[i+1]-s[i])), i


def _clear_ranges(length, openings):
    start = 0.
    for a, b in sorted(_vector(q, 2) for q in openings):
        if a >= b or a < -EPS or b > length+EPS:
            raise ValueError(f"开口 {a, b} 应在 0 至 {length:g} 米内，按沿线距离递增")
        if start < a-EPS:
            yield start, a
        start = max(start, b)
    if start < length-EPS:
        yield start, length


def rail_spans(points, spacing=1.25, openings=(), *, chord_tol=.012):
    """返回栏杆段 [{a:XYZ,b:XYZ,s0:米,s1:米},...]，s0/s1 是三维累计距离。

    points 可直接用折线或 sample_line 的结果。spacing 是最大立柱间距。
    openings 为 [(起始米,截止米), ...]，重叠开口自动取并集。保留转角、坡折，
    平滑段按 chord_tol 米限定杆件离原折线的偏差。每段两头就是可复用的柱脚。
    """
    p = _path(points)
    _positive(spacing)
    if not math.isfinite(chord_tol) or chord_tol < 0:
        raise ValueError("栏杆对原线的允许偏差须为非负数")
    s = _lengths(p)
    out = []
    def divide(lo, hi):
        a, i = _at(p, s, lo)
        b, j = _at(p, s, hi)
        err, split = 0., None
        for k in range(i+1, j+1):
            d = math.dist(_lerp(a, b, (s[k]-lo)/(hi-lo)), p[k])
            if d > err:
                err, split = d, s[k]
        if err > chord_tol + EPS:
            divide(lo, split)
            divide(split, hi)
            return
        n = max(1, math.ceil((hi-lo)/spacing - EPS))
        v, at = a, lo
        for idx in range(1, n+1):
            to = hi if idx == n else lo + (hi-lo)*idx/n
            w, _ = _at(p, s, to)
            out.append({"a": v, "b": w, "s0": at, "s1": to})
            v, at = w, to
    for lo, hi in _clear_ranges(s[-1], openings):
        divide(lo, hi)
    return out


def line_fittings(points, spacing, openings=(), *, offset=0., initial=0., yaw=0.):
    """沿路等距放灯或柱。offset 正值朝行进左侧，initial 为首件里程，yaw 为弧度偏角。

    返回中心、落脚标高、绕 Z 朝向和里程。手摆例外可用 openings 把原位置留空。
    """
    p = _path(points)
    s = _lengths(p)
    _positive(spacing)
    _vector((offset, initial, yaw), 3)
    if initial < 0:
        raise ValueError("首件里程不能小于零")
    ranges = list(_clear_ranges(s[-1], openings))
    out = []
    count = max(0, 1+math.floor((s[-1] - initial)/spacing + EPS))
    for i in range(count):
        d = min(s[-1], initial + i*spacing)
        if not any(a-EPS <= d <= b+EPS for a, b in ranges):
            continue
        center, k = _at(p, s, d)
        angle = math.atan2(p[k+1][1]-p[k][1], p[k+1][0]-p[k][0])
        center[0] -= offset * math.sin(angle)
        center[1] += offset * math.cos(angle)
        out.append({"center": center, "yaw": angle+yaw, "s": d})
    return out


def _edges(poly):
    return zip(poly, (*poly[1:], poly[0]))


def _cross(a, b, c):
    return (b[0]-a[0])*(c[1]-a[1]) - (b[1]-a[1])*(c[0]-a[0])


def _proj_dist2(p, a, b):
    dx, dy = b[0]-a[0], b[1]-a[1]
    length2 = dx*dx + dy*dy
    t = max(0., min(1., ((p[0]-a[0])*dx+(p[1]-a[1])*dy)/length2)) if length2 else 0.
    return (p[0]-a[0]-t*dx)**2 + (p[1]-a[1]-t*dy)**2


def _crosses(a, b, c, d):
    # 叉积等于边长乘有符号距离。按边长换算容差，避免漏判短边十字相交。
    def straddles(p, q, u, v):
        left, right = _cross(p, q, u), _cross(p, q, v)
        if left * right >= 0:
            return False
        return min(abs(left), abs(right)) > EPS * math.dist(p, q)
    return straddles(a, b, c, d) and straddles(c, d, a, b)


def _poly(poly):
    q = [_vector(a, 2) for a in poly]
    if q and q[-1] == q[0]:
        q.pop()
    if len(q) < 3 or abs(sum(a[0]*b[1] - a[1]*b[0] for a, b in _edges(q))) < EPS:
        raise ValueError("区域须有三个以上不共线的 XY 顶点")
    for i, (a, b) in enumerate(_edges(q)):
        if math.dist(a, b) < EPS:
            raise ValueError("多边形不接受重复相邻点")
        for j, (c, d) in enumerate(_edges(q)):
            if j > i+1 and not (i == 0 and j == len(q)-1):
                if (_crosses(a, b, c, d) or min(_proj_dist2(p, u, v) for p, u, v in
                    ((a,c,d), (b,c,d), (c,a,b), (d,a,b))) < EPS**2):
                    raise ValueError("区域不应自交或自触")
    return q


def _inside(p, poly):
    inside = False
    for a, b in _edges(poly):
        if _proj_dist2(p, a, b) < EPS*EPS:
            return True
        if (a[1] > p[1]) != (b[1] > p[1]):
            if p[0] < (b[0]-a[0])*(p[1]-a[1])/(b[1]-a[1])+a[0]:
                inside = not inside
    return inside


def _covered(q, poly):
    if not all(_inside(p, poly) for p in q):
        return False
    # 凹区可能把矩形边切开。补查所有在线上的交点之间的中点。
    for a, b in _edges(q):
        cuts = [a, b]
        for c, d in _edges(poly):
            if _crosses(a, b, c, d):
                return False
            if _proj_dist2(c, a, b) < EPS**2:
                cuts.append(c)
        if len(cuts) > 2:
            cuts.sort(key=lambda p: math.dist(a, p))
            if not all(_inside(_lerp(u, v, .5), poly) for u, v in zip(cuts, cuts[1:])):
                return False
    return True


def _bounds(q):
    x, y = zip(*q)
    return min(x), min(y), max(x), max(y)


def _separate(a, b, gap=0.):
    x, y, X, Y = _bounds(a)
    u, v, U, V = _bounds(b)
    if X+gap < u-EPS or U+gap < x-EPS or Y+gap < v-EPS or V+gap < y-EPS:
        return True
    if _inside(a[0], b) or _inside(b[0], a):
        return False
    r2 = max(EPS, gap-EPS)**2
    for p, q in _edges(a):
        for m, n in _edges(b):
            if _crosses(p, q, m, n) or _proj_dist2(p, m, n) < r2 or _proj_dist2(m, p, q) < r2:
                return False
    return True


def footprint(center, size, yaw=0.):
    """给有朝向的矩形返回四个 XY 角。center、size 取前两维，yaw 为弧度。"""
    x, y = _vector(center[:2], 2)
    w, d = (_positive(a)/2 for a in _vector(size[:2], 2))
    co, si = math.cos(yaw), math.sin(yaw)
    return [(x+i*co-j*si, y+i*si+j*co) for i, j in ((-w,-d),(w,-d),(w,d),(-w,d))]


def _scatter_source(region, center, radius):
    """按 ExoticRealmTools 基础功能/Math/RandLoc 的面积分布生成候选中心。

    实物占地、禁区和间距在候选生成后另验。一般多边形在其外接框中取点，
    外框内落在多边形外的点也计入试排次数。
    """
    if region is None:
        def draw(rng):
            r, angle = radius * math.sqrt(rng.random()), math.tau * rng.random()
            return center[0] + r * math.cos(angle), center[1] + r * math.sin(angle)
        return draw

    a, b, c = region[:3]
    if len(region) == 3:
        def draw(rng):
            t, v = math.sqrt(rng.random()), rng.random()
            return tuple((1-t)*x + t*((1-v)*y + v*z) for x, y, z in zip(a, b, c))
        return draw
    if len(region) == 4 and all(abs((a[j]-b[j]) + (c[j]-region[3][j])) < EPS for j in (0, 1)):
        def draw(rng):
            u, v = rng.random(), rng.random()
            return tuple(x + u*(y-x) + v*(z-x) for x, y, z in zip(a, b, region[3]))
        return draw
    x, y, X, Y = _bounds(region)
    return lambda rng: (rng.uniform(x, X), rng.uniform(y, Y))


class _Footprints:
    """按占地包围框查近邻，最终仍用完整多边形判断。超大障碍单独保存。"""
    def __init__(self,cell):
        self.cell=cell
        self.bins={}
        self.large={}
        self.stack=[]

    def _cells(self,q,padding=0.):
        x,y,X,Y=_bounds(q)
        pad=padding+2*EPS
        lo,bo,hi,to=[math.floor(v/self.cell) for v in (x-pad,y-pad,X+pad,Y+pad)]
        if (hi-lo+1)*(to-bo+1)>128:return None
        return [(i,j) for i in range(lo,hi+1) for j in range(bo,to+1)]

    def push(self,q):
        keys=self._cells(q)
        self.stack.append((q,keys))
        if keys is None:self.large[id(q)]=q
        else:
            for k in keys:self.bins.setdefault(k,{})[id(q)]=q

    def pop(self):
        q,keys=self.stack.pop()
        if keys is None:self.large.pop(id(q))
        else:
            for k in keys:
                self.bins[k].pop(id(q))
                if not self.bins[k]:del self.bins[k]

    def clear(self,q,gap):
        keys=self._cells(q,gap)
        if keys is None:return all(_separate(q,other,gap) for other,_ in self.stack)
        near=self.large.copy()
        for k in keys:near.update(self.bins.get(k,{}))
        return all(_separate(q,other,gap) for other in near.values())


def plan_region(polygon=None, items=(), *, exclusions=(), seed=7, gap=.08, yaw=0., density=1.,
                allow_ids=None, max_trials=30000, distribution="grid", center=None, radius=None,trial_batches=1):
    """生成一次可预演的局部改稿，只挪动原占地完全在圈内且未锁位置的对象。

    grid 沿用多边形阵列，scatter 在多边形内连续散布，二者均给 polygon=[(x,y),...]。
    circle 在圆内连续散布，改给 center=[x,y] 和 radius。三种模式均允许
    exclusions 为多边形禁入区列表。散布按面积均匀提议位置，排斥会影响最终分布。
    每个 item 为
    {id:唯一字符串, center:[x,y,z], size:[宽,深], yaw:原角度弧度, locked:布尔}。
    可省原 yaw、locked，或用 locks=['color'] 单独锁颜色。allow_ids 限定能选用的
    实例。产物按 yaw 摆，density ∈(0,1] 调节可动件之间的目标间距，不删件。
    几何以给定矩形为准。凹形区域、固定物和禁区逐一检查。有限候选找不到解时
    保留整个输入，明确列出冲突。返回 {ok,items,moved,fixed,conflicts,...}。
    """
    if distribution not in ("grid", "scatter", "circle"):
        raise ValueError("区域排布方式须为 grid、scatter 或 circle")
    if distribution == "circle":
        if polygon is not None:
            raise ValueError("圆形散布请只给圆心和半径，不要混用 polygon")
        if (not isinstance(center, (list, tuple)) or len(center) != 2 or
                any(type(v) not in (int, float) for v in center) or type(radius) not in (int, float)):
            raise ValueError("圆形散布需给出 XY 圆心 center 和正半径 radius")
        center, radius = _vector(center, 2), _positive(radius)
        region = None
        def covered(q):
            return all(math.dist(p, center) <= radius for p in q)
    else:
        if center is not None or radius is not None or polygon is None:
            raise ValueError("多边形排布须给出 XY 边界 polygon，不能混用圆心或半径")
        region = _poly(polygon)
        def covered(q):
            return _covered(q, region)

    keep = [_poly(q) for q in exclusions]
    if not 0 < density <= 1 or not math.isfinite(gap) or gap < 0 or not math.isfinite(yaw):
        raise ValueError("密度须大于 0 且不超过 1，间距不能小于零，角度必须有限")
    if type(max_trials) is not int or max_trials < 1:
        raise ValueError("试排次数必须是正整数")
    if type(trial_batches) is not int or not 1<=trial_batches<=16:
        raise ValueError("试排批数必须是 1 至 16 的整数")
    batch_size=max_trials
    max_trials*=trial_batches
    rng = random.Random(seed)
    locked, moving, reasons, seen = [], [], {}, set()
    allow = None if allow_ids is None else set(allow_ids)
    items = list(items)
    if not items:
        raise ValueError("区域重排至少需要一个物件")
    for item in items:
        name = item["id"]
        if not isinstance(name, str) or not name or name in seen:
            raise ValueError(f"物件身份重复或为空 {name}")
        seen.add(name)
        pos = _vector(item["center"], 3)
        angle = item.get("yaw", 0.)
        if not math.isfinite(angle):
            raise ValueError("物件朝向必须有限")
        q = footprint(pos, item["size"], angle)
        if item.get("locked") or set(item.get("locks", ())) & {"all", "transform", "position", "rotation"}:
            reasons[name] = "保护位置或朝向"
        elif allow is not None and name not in allow:
            reasons[name] = "不在本次可动物件中"
        elif not covered(q):
            reasons[name] = "圈外或跨界"
        else:
            moving.append(item)
            continue
        locked.append(q)
    moving.sort(key=lambda k: (-math.prod(k["size"][:2]), k["id"]))
    if distribution == "grid":
        co, si = math.cos(yaw), math.sin(yaw)
        x, y, X, Y = _bounds([(a*co+b*si, -a*si+b*co) for a, b in region])
    else:
        draw = _scatter_source(region, center, radius)
    minsize = min((min(i["size"][:2]) for i in moving), default=0.)
    dist = gap + minsize*(density**-.5 - 1.)
    candidates = {}
    assigned = {}

    def grid_placements(size):
        """稀疏洗牌。只交换抽到的格号，空间与已尝试的格数相关。"""
        nonlocal trials
        key = tuple(size[:2])
        w, d = key
        # 每个轴先试居中规则阵列，再试四个边角锚点。加一点余隙，防止贴面重叠。
        dx, dy = w+max(dist, 1e-6), d+max(dist, 1e-6)
        cols, rows = (X-x-w+EPS)/dx, (Y-y-d+EPS)/dy
        if not all(map(math.isfinite,(dx,dy,cols,rows))):
            raise ValueError("边界或间距超过可计算范围，请核对单位并分区试排")
        nx, ny = math.floor(cols)+1, math.floor(rows)+1
        if nx<1 or ny<1:return
        mx, my = max(0., X-x-w-(nx-1)*dx), max(0., Y-y-d-(ny-1)*dy)
        used = set()
        for fx, fy in ((.5,.5), (0,0), (1,0), (0,1), (1,1)):
            swaps = {}
            for last in range(nx*ny-1, -1, -1):
                if trials >= max_trials:return
                pick = rng.randrange(last+1)
                i, j = divmod(swaps.get(pick,pick),ny)
                tail = swaps.pop(last,last)
                if pick != last:swaps[pick] = tail
                px, py = x+w/2+fx*mx+i*dx, y+d/2+fy*my+j*dy
                pos = (px*co-py*si, px*si+py*co)
                cell = tuple(round(f,8) for f in pos)
                if cell in used:continue
                used.add(cell)
                trials += 1
                q = footprint(pos,size,yaw)
                if covered(q) and obstacles.clear(q,gap):
                    yield pos,q

    widths=sorted(max(item['size'][:2]) for item in moving)
    cell=max(1.e-5,dist+(widths[len(widths)//2] if widths else 1.))
    obstacles,occupied=_Footprints(cell),_Footprints(cell)
    for q in locked+keep:obstacles.push(q)
    choices,trials,deepest = {},0,0

    def placements(size):
        nonlocal trials
        if distribution == "grid":
            key = tuple(size[:2])
            if key not in candidates:candidates[key] = [],grid_placements(size)
            cache, stream = candidates[key]
            # 同尺寸只需依次挑选不同格，不必在每层重试先前已占用的同一批格。
            first = assigned.get(key,0)
            index = first
            while trials < max_trials:
                if index == len(cache):
                    candidate = next(stream,None)
                    if candidate is None:break
                    cache.append(candidate)
                else:
                    candidate = cache[index]
                    trials += 1
                index += 1
                assigned[key] = index
                yield candidate
                assigned[key] = first
            return
        # 每层只取有限批次，卡住时允许上层改选。失败和成功的抽样都计入总预算。
        for _ in range(min(256, max_trials)):
            if trials >= max_trials:
                break
            trials += 1
            pos = draw(rng)
            q = footprint(pos, size, yaw)
            if covered(q) and obstacles.clear(q,gap):
                yield pos, q

    def search():
        nonlocal deepest
        # 保留候选流、随机数和当前放置状态，跨搜索批次无需重排先前各件。
        stack=[]
        i=0
        while i<len(moving):
            deepest=max(deepest,i)
            ob=moving[i]
            if i==len(stack):stack.append(placements(ob["size"]))
            for pos,q in stack[i]:
                if not occupied.clear(q,dist):continue
                choices[ob["id"]]=pos
                occupied.push(q)
                i+=1
                break
            else:
                stack.pop()
                if not i:return False
                i-=1
                occupied.pop()
                del choices[moving[i]["id"]]
        return True

    out = copy.deepcopy(items)
    ok = search()
    conflicts, moved = [], []
    if ok:
        for ob in out:
            if ob["id"] in choices:
                pos = choices[ob["id"]]
                if math.dist(pos, ob["center"][:2]) > EPS or abs(ob.get("yaw", 0.)-yaw) > EPS:
                    moved.append(ob["id"])
                    ob.update(center=[*pos, ob["center"][2]], yaw=yaw)
    else:
        conflicts.append({"id": moving[deepest]["id"], "code": "SEARCH_LIMIT" if trials >= max_trials
                          else "NO_PACKING_FOUND", "maximum_assigned": deepest,
                          "required": len(moving), "kept_input": True})
    return {"ok": ok, "items": out, "moved": moved, "fixed": list(reasons), "reasons": reasons,
            "conflicts": conflicts, "trials": trials, "gap": gap, "target_gap": dist, "seed": seed,
            "batches": (trials+batch_size-1)//batch_size, "trial_budget": max_trials}
