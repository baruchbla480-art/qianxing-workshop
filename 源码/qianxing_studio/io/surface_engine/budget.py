"""在智能色界原有件数内重排切线。

只处理小调色板的独立曲面三角形。每张原面在 UV 中沿实际色界切开，
保留不同件数下错色面积最小的候选。相同颜色不用被别处的像素边界切碎。
空出的件数用于受损面积最大的色界。跨面拼板及超大图块沿用原拼法。
"""
from collections import Counter, defaultdict
from functools import lru_cache
import math
import numpy as np

from ...workart import texture as T


def _offer(table, cost, loss, rows):
    if cost not in table or loss < table[cost][0]:
        table[cost] = (loss, rows)


def _frontier(table):
    """每多花一件都必须带来实际收益。平局保留先来的原排法。"""
    best = math.inf
    out = {}
    for cost in sorted(table):
        if table[cost][0] < best:
            out[cost] = table[cost]
            best = table[cost][0]
    return out


def _area(points):
    # 三角面内 XYZ 与 UV 是仿射关系。以第一个点为原点，避免大图块窄边相消。
    a = points[0]
    return .5*abs(sum((p[3]-a[3])*(q[4]-a[4]) - (p[4]-a[4])*(q[3]-a[3])
                      for p,q in zip(points[1:-1],points[2:])))


def _contains_center(poly, x, y):
    # 对凸交集直接检查中心。边界两侧都保留，避免反向 UV 混淆。
    pos = neg = False
    for a,b in zip(poly,poly[1:]+poly[:1]):
        det = (b[3]-a[3])*(y+.5-a[4]) - (b[4]-a[4])*(x+.5-a[3])
        pos |= det > 1.e-12
        neg |= det < -1.e-12
    return not (pos and neg)


def _row(face, points, color, scale):
    q = np.asarray(points)
    return dict(face=face, points=q[:,:3].tolist(), uv=(q[:,3:]/scale).tolist(),
                color=f'#{color:06X}')


def _units(q):
    """该面已在倍率上限内。与 shell.right 对直角和退化面的判定相同。"""
    a,b,c = q[0][:3],q[1][:3],q[2][:3]
    edges = (b-a,c-b,a-c)
    sizes = tuple(math.sqrt(p@p) for p in edges)
    if min(sizes)<1.e-9 or np.linalg.norm(np.cross(edges[0],edges[1]))<1.e-12:
        return None
    for i,line in enumerate(edges):
        if abs(line @ edges[i-1]) < 1.e-7*sizes[i]*sizes[i-1]:
            return 1
    return 2


def _fan(poly):
    """三角化不能改动边界。几个扇形中优先选用原本就有直角的对角线。"""
    best = None
    for i in range(1 if len(poly)==3 else len(poly)):
        ring = poly[i:]+poly[:i]
        fan = [(ring[0],a,b) for a,b in zip(ring[1:-1],ring[2:])]
        counts = [_units(tri) for tri in fan]
        if None not in counts and (best is None or sum(counts)<best[0]):
            best = sum(counts),fan
    return best


def _long_edges(labels, scale, locations):
    """同一条细带的长边必须整段连贯。按现存色损选被挤歪更严重的一侧。"""
    witness = defaultdict(list)
    for change in locations:
        if not change['rgb_error']:
            continue
        u,v = np.asarray(change['uv'])*scale
        for name in ('before','after'):
            if change[name]:
                witness[int(change[name][1:],16)].append((u,v,change['surface_area']))
    lines = set()
    for axis,pixels in ((1,labels),(0,labels.T)):
        for x,y,u,v,color in T._rects(pixels):
            if (color<0 or u-x<4 or v-y!=1 or not y or v>=len(pixels)
                    or color not in witness):
                continue
            if np.any(pixels[y-1,x:u]==color) or np.any(pixels[v,x:u]==color):
                continue
            scores = {y:0.,v:0.}
            for point in witness[color]:
                t = point[axis]
                if x<=point[1-axis]<u and y-1<=t<=v+1:
                    scores[y if t<y+.5 else v] += point[2]
            edge = max(scores,key=scores.get)
            if scores[edge]>0:
                for z in range(x,u):
                    lines.add((axis,edge,z))
    return lines


def _alternatives(face, whole, source, scale, old_error, lines):
    """按真实的像素交面积评分，不使用给定相机、抽查点或预设纹样。"""
    cells = {}
    lo = np.floor(whole[:,3:].min(0)).astype(int)
    hi = np.ceil(whole[:,3:].max(0)).astype(int)
    for y in range(lo[1],hi[1]):
        for x in range(lo[0],hi[0]):
            clip = T._clip(whole,x,y,x+1,y+1)
            if not clip:
                continue
            area = _area(clip)
            if not area:
                continue
            color = int(source[y,x])
            cells[x,y] = (color, area, _contains_center(clip,x,y))
    if not cells:
        return {},False

    # 只在真实色界上落刀。同一条直线不能有的面切在边界、有的面切在三角形的高上。
    locked = {(0,x) for x,y in cells if (0,x,y) in lines and (x-1,y) in cells}
    locked.update((1,y) for x,y in cells if (1,y,x) in lines and (x,y-1) in cells)

    def swatch(keys):
        votes = defaultdict(float)
        centers = set()
        for pos in keys:
            col,area,center = cells[pos]
            if col<0:
                return None
            votes[col] += area
            if center:
                centers.add(col)
        if not votes or len(centers)>1:
            return None
        chosen = next(iter(centers)) if centers else max(votes,key=votes.get)
        # 在旧图完全正确的纹素上制造新色差，要额外支付固定代价，避免分散成细碎缺口。
        cost = sum(cells[x,y][1] + (0. if old_error[y,x] else .025)
                   for x,y in keys if cells[x,y][0]!=chosen)
        return chosen,cost

    @lru_cache(maxsize=None)
    def visit(x0,y0,x1,y1):
        keys = [(x,y) for x,y in cells if x0<=x<x1 and y0<=y<y1]
        if not keys or all(cells[pos][0]<0 for pos in keys):
            return {0:(0.,())}
        poly = T._clip(whole,x0,y0,x1,y1)
        if not poly:
            return {}
        table = {}
        crossing = any((x0<n<x1 if axis==0 else y0<n<y1) and
                       min(k[axis] for k in keys)<n<=max(k[axis] for k in keys)
                       for axis,n in locked)
        picked = None if crossing else swatch(keys)
        if picked is not None:
            fan = _fan(poly)
            if fan:
                cost, tris = fan
                _offer(table,cost,picked[1],tuple(_row(face,t,picked[0],scale) for t in tris))
                if picked[1]==0:
                    return table
        cuts = []
        for u in range(x0+1,x1):
            if any((u-1,y) in cells and (u,y) in cells and cells[u-1,y][0]!=cells[u,y][0]
                   for y in range(y0,y1)):
                cuts.append(((x0,y0,u,y1),(u,y0,x1,y1)))
        for v in range(y0+1,y1):
            if any((x,v-1) in cells and (x,v) in cells and cells[x,v-1][0]!=cells[x,v][0]
                   for x in range(x0,x1)):
                cuts.append(((x0,y0,x1,v),(x0,v,x1,y1)))
        for a,b in cuts:
            for ca,(ea,ra) in visit(*a).items():
                for cb,(eb,rb) in visit(*b).items():
                    _offer(table,ca+cb,ea+eb,ra+rb)
        return _frontier(table)

    plans = visit(*lo,*hi)
    visit.cache_clear()
    return plans,bool(locked)


def _select(group):
    """按原排法的预算，在每个面上只选一个完整方案，不会截断最后一面。"""
    room = sum(old-min(choices) for _,old,choices in group)
    states = {0:(0.,())}
    for _,_,choices in group:
        base = min(choices)
        nxt = {}
        for taken,(loss,plan) in states.items():
            for cost,(delta,rows) in choices.items():
                used = taken + cost - base
                if used<=room and (used not in nxt or loss+delta<nxt[used][0]):
                    nxt[used] = loss+delta,plan+(cost,)
        states = _frontier(nxt)
    return min(states.values(),key=lambda s:s[0])[1]


def refine(triangles, xyz, uv, scale, source, solid, owners, cap, locations, error):
    """在整组原面之间分配预算，保持原始表面和透明孔，优先还原整条连续色界。"""
    from . import island_rectangles
    from ..shell import right
    if owners is None or not locations:
        return triangles,None
    by_face = defaultdict(list)
    damage = defaultdict(float)
    for row in triangles:
        by_face[row['face']].append(row)
    for loc in locations:
        if loc['rgb_error']:
            damage[loc['face']] += loc['surface_area']
    if not damage:
        return triangles,None
    frequency = Counter(owners)
    indexed = np.where(solid,source,-1)
    # 整条线须在一个预算组内决定；大型网格仍按完整原面分组优化。
    lines = _long_edges(indexed,scale,locations) if len(by_face)<=192 else set()
    work = []
    revised = {}
    before = after = 0

    def count(rows):
        # 成本用后续发片的同一套矩形合并与直角剖分规则，不以 UV 片数代替件数。
        return sum(1 if len(row['points'])==4 else
                   sum(1 for _ in right(np.asarray(row['points']),cap))
                   for row in island_rectangles(rows,owners))

    def allocate():
        nonlocal before,after
        if not work:
            return
        # 直线只能整组恢复。没有足够件数时保留它原来的位置，不混入半截修正。
        room = sum(old-min(choices) for _,old,choices,_ in work if choices)
        feasible = room>=0 and all(choices for _,_,choices,_ in work)
        group = [(face,old,choices) for face,old,choices,required in work if feasible or not required]
        for (face,old,choices),units in zip(group,_select(group)):
            loss,rows = choices[units]
            if rows is not None:
                revised[face] = rows
                before += old
                after += units
        work.clear()

    for i,rows in by_face.items():
        # 同一标签若横跨原面，留给整岛合并器，防止重复计算它省下的件数。
        if frequency[owners[i]]!=1 or (not damage[i] and len(rows)==1):
            continue
        q = xyz[i]
        coords = uv[i]*scale
        span = np.ceil(coords.max(0))-np.floor(coords.min(0))
        if span.max()>6 or span.prod()>20 or np.linalg.norm(np.ptp(q,axis=0))>1.3*cap:
            continue
        p = np.column_stack([q,coords])
        area = .5*float(np.linalg.norm(np.cross(q[1]-q[0],q[2]-q[0])))
        weight = area/_area(p)
        plans,locked = _alternatives(i,p,indexed,scale,error,lines)
        if not plans and not locked:
            continue
        old = count(rows)
        required = locked and damage[i]>0.
        choices = {} if required else {old:(damage[i],None)}
        target = sum(_area(np.column_stack((row['points'],np.asarray(row['uv'])*scale)))
                     for row in rows)
        for estimate,(uv_loss,proposal) in plans.items():
            loss = uv_loss*weight
            if not required and loss>=damage[i] and estimate>=old:
                continue
            if not math.isclose(sum(_area(np.column_stack((row['points'],np.asarray(row['uv'])*scale)))
                                    for row in proposal),target,rel_tol=1.e-9):
                continue
            units = count(proposal)
            _offer(choices,units,loss,proposal)
        choices = _frontier(choices)
        if required or any(row is not None for _,row in choices.values()):
            work.append((i,old,choices,required))
        # 限制大模型的局部预算表，不能让百万片的候选同时驻留内存。
        if len(work)>=192:
            allocate()
    allocate()
    if not revised or after>before:
        return triangles,None
    return ([row for face,rows in by_face.items() for row in revised.get(face,rows)],
            dict(faces=sorted(revised),pieces_before=before,pieces_after=after))
