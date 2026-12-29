"""纳西妲 Nahida-GIAStudio 59216889c06b backend/core/anti_z_fight.py。
GPL-3.0，许可见 ../licenses/Nahida.txt。2026-12-27 千星工坊适配。
保留凸面裁切、遮挡、候选生成、穿层和厘米网格复查。直接使用实际模型的截面、
工坊的世界米制坐标与局部轴，避免把千星欧拉角误当成上游编辑器欧拉角。
"""
import math
from collections import defaultdict
import numpy as np

def add(a,b):return [x+y for x,y in zip(a,b)]
def mv(a,b):return [dot(row,b) for row in a]
def affine(obj):
    return (obj['axes'] * obj['scale']).tolist(),obj['position']

STEP = .01
PLANE_EPS = .0005
BOX = 10009001
SIDES = {10009004: 3, 10009005: 5, 10009006: 3, 10009007: 5, 10009008: 36, 10009009: 36}


def dot(a, b):
    return a[0]*b[0] + a[1]*b[1] + a[2]*b[2]


def sub(a, b):
    return (a[0]-b[0], a[1]-b[1], a[2]-b[2])


def cross(a, b):
    return (a[1]*b[2]-a[2]*b[1], a[2]*b[0]-a[0]*b[2], a[0]*b[1]-a[1]*b[0])


def solid(obj, snapped=False):
    # Same local vertices as modelLibrary.ts. Work before the GIA basis change.
    tid = obj['template_id']
    if tid==20001925:
        # 使用实物工作三角形，居中后仅为平面裁切生成两微米的辅助厚度。
        p=np.asarray(obj['position'])
        if snapped:p=np.round(p,2)
        delta=obj['axes'][:,0]*.000001
        bottom,top=[(np.asarray(obj['triangle'])+p+d).tolist() for d in (-delta,delta)]
        p=np.mean(np.array(bottom+top),axis=0).tolist()
    elif tid in (BOX,10009003):
        ring = [(-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5)]
    else:
        n = SIDES[tid]
        ring = obj['ring']
    if tid!=20001925:
        m, p = affine(obj)
        if snapped:
            p = [round(x, 2) for x in p]
        bottom, top = [[add(p, mv(m, (x, y, z))) for x, z in ring] for y in (-.5, .5)]
    polygons = [bottom]
    if tid in (10009006, 10009007, 10009009):
        tip = add(p, mv(m, (0, .5, 0)))
        polygons += [[bottom[i-1], bottom[i], tip] for i in range(len(bottom))]
    else:
        polygons.append(top)
        polygons += [[bottom[i-1], bottom[i], top[i], top[i-1]] for i in range(len(bottom))]
    faces = []
    for pts in polygons:
        normal = cross(sub(pts[1], pts[0]), sub(pts[2], pts[0]))
        length = math.copysign(math.hypot(*normal), dot(normal, sub(pts[0], p)))
        normal = tuple(x/length for x in normal)
        faces.append((normal, dot(normal, pts[0]), pts))
    return faces


def overlap(pts, faces, skip):
    """Clip a convex face against the other solid. Edge contact has zero area."""
    for k, (n, h, _) in enumerate(faces):
        if k == skip:
            continue
        out = []
        a = pts[-1]
        da = dot(n, a) - h
        for b in pts:
            db = dot(n, b) - h
            if (da > 0) != (db > 0):
                t = da/(da-db)
                out.append(tuple(x+t*(y-x) for x, y in zip(a, b)))
            if db <= 0:
                out.append(b)
            a, da = b, db
        if len(out) < 3:
            return None
        pts = out
    area = sum(math.hypot(*cross(sub(a, pts[0]), sub(b, pts[0])))
               for a, b in zip(pts[1:], pts[2:])) / 2
    if area > 0:
        return tuple(sum(axis)/len(pts) for axis in zip(*pts))


def projection_error(obj):
    """位置与局部尺寸各自按 binary32 最近值舍入，求每个世界轴的最大位移。"""
    # GIA 写的是中心、欧拉角和倍率，并非已经拼到一起的顶点。每项的
    # 单次相对舍入误差上界为 2^-24。角分量误差乘支点到角点的距离。
    if obj['template_id']==20001925:
        extent=np.max(np.abs(obj['triangle']),axis=0)
    else:
        extent=np.abs(obj['axes']) @ (np.asarray(obj['scale'])*.5)
    angle=math.radians(sum(map(abs,obj.get('rotation',()))))
    bound=(np.abs(obj['position'])+extent+math.hypot(*extent)*angle)*2.**-24
    # 分组会先量化宿主和子件再合成。验过来源的文件可直接测得合成误差。
    return np.maximum(bound,obj.get('wire_error',0.)).tolist()


def common_area(pts,corners,normal,other,error):
    """检查两个有限凸面的分离轴。只在边缘判舍入，不抹去被整块覆盖的细片。"""
    planes=[]
    for face,opposite,n in ((pts,corners,normal),(corners,pts,other)):
        for k,p in enumerate(face):
            axis=cross(n,sub(face[k-1],p))
            # 使多边形内侧为负。用边上一点作局部原点，减少大坐标的相减损失。
            if dot(axis,sub(face[(k+1)%len(face)],p))>0:
                axis=tuple(-v for v in axis)
            distances=[dot(axis,sub(q,p)) for q in opposite]
            depth=-min(distances)
            if depth<=0:return
            if max(distances)>0 and depth<=dot(tuple(map(abs,axis)),error):
                # 一方比另一方薄且完全被包含时，两侧投影都伸进内部，仍须报告。
                if any(dot(axis,sub(q,p)) < -depth for q in face):return
            if face is corners:planes.append((axis,dot(axis,p),None))
    # 在工作面上裁切。薄片为构造法线而加的辅助厚度没有实体侧面。
    return overlap(pts,planes,None)


def contacts(i, j, solids, objects, errors):
    sides_i=2 if objects[i]['template_id'] in (10009003,20001925) else len(solids[i])
    sides_j=2 if objects[j]['template_id'] in (10009003,20001925) else len(solids[j])
    error=add(errors[i],errors[j])
    for a, (n, h, pts) in enumerate(solids[i][:sides_i]):
        for b, (other, _, corners) in enumerate(solids[j][:sides_j]):
            if dot(n, other) < .9999999 or any(abs(dot(n, p)-h) > PLANE_EPS for p in corners):
                continue
            center = common_area(pts,corners,n,other,error)
            if center:
                yield (i, a, j, b), center


def crosses_layer(old, new, neighbor, shared=()):
    """A candidate can leap over a thinner detail without ending coplanar."""
    for a, ((n, start, _), (_, end, pts)) in enumerate(zip(old, new)):
        if abs(end-start) < PLANE_EPS:
            continue
        for b, (other, _, corners) in enumerate(neighbor):
            if (a, b) in shared or dot(n, other) < .9999999:
                continue
            height = dot(n, corners[0])
            if abs(height-start) <= PLANE_EPS or (height-start)*(height-end) >= 0:
                continue
            projected = [add(p, [v*(height-end) for v in n]) for p in pts]
            if overlap(projected, neighbor, b):
                return True
    return False


def inside(point, faces):
    return all(dot(n, point) <= h + 1e-5 for n, h, _ in faces)


def neighbors(solids):
    # Sweep on the widest world axis. Include both possible adjustment margins.
    bounds = {i: [(min(ax), max(ax)) for ax in zip(*(p for _, _, face in faces for p in face))]
              for i, faces in solids.items()}
    nearby = defaultdict(set)
    if not bounds:
        return nearby
    axis = max(range(3), key=lambda k: max(b[k][1] for b in bounds.values()) -
                                      min(b[k][0] for b in bounds.values()))
    active = []
    count = 0
    margin = 7*STEP  # 0.02 shift, 0.01 expansion and rounding on both sides
    for i in sorted(bounds, key=lambda j: bounds[j][axis][0]):
        active = [j for j in active if bounds[j][axis][1]+margin >= bounds[i][axis][0]]
        for j in active:
            if all(lo <= end+margin and start <= hi+margin
                   for (lo, hi), (start, end) in zip(bounds[i], bounds[j])):
                count += 1
                if count > 100000:
                    raise ValueError('重叠基元过密，请单独导出拼模或取消勾选防闪烁。')
                nearby[i].add(j)
                nearby[j].add(i)
        active.append(i)
    return nearby


def optimize(objects, *, enabled=False, accept=None):
    """Only replace records in the flattened export list, never project nodes."""
    # 同色不可能产生异色覆盖，跳过构建无效的候选对。
    if objects and all(o['color']==objects[0]['color'] for o in objects):
        empty=dict(before=0,after=0,exposedBefore=0,exposedAfter=0,remaining=[])
        return dict(**empty,enabled=enabled,adjusted=0,step=STEP,regions=[],changes=[],grid=empty)
    solids = {i: solid(o) for i, o in enumerate(objects)
              if o.get('active',True) and (o['template_id'] in (BOX,10009003,20001925) or o['template_id'] in SIDES)
              and o.get('color', {}).get('opacity', 100) == 100}
    nearby = neighbors(solids)
    snapped = {i: solid(objects[i], True) for i in solids}
    errors = {i: projection_error(objects[i]) for i in solids}

    def pairs(i, j, geometry=solids):
        if objects[i].get('color') != objects[j].get('color'):
            yield from contacts(min(i, j), max(i, j), geometry,objects,errors)

    def scan(geometry):
        return dict(hit for i in geometry for j in sorted(nearby[i]) if i < j
                    for hit in pairs(i, j, geometry))

    def hidden(key, center, geometry):
        i, a, j, b = key
        probe = add(center, [v*.001 for v in geometry[i][a][0]])
        return any(inside(probe, geometry[k]) for k in nearby[i] if k != j)

    def risks(geometry):
        hits = scan(geometry)
        exposed = {key for key, center in hits.items() if not hidden(key, center, geometry)}
        return hits, exposed

    before, exposed = risks(solids)
    grid_before, grid_exposed = risks(snapped)
    regions=[dict(indices=[i+1,j+1],faces=[a+1,b+1],center=list(point),
                  covered=key not in exposed)
             for key,point in before.items() for i,a,j,b in [key]]
    initial = objects[:]
    reasons={}

    def cap(k, face):
        tid = objects[k]['template_id']
        return tid == BOX or (face < 2 and tid in (10009004, 10009005))

    # Separate stacked end caps first, so side offsets can be checked against
    # the final layer thicknesses.
    for key in sorted(exposed if enabled else (), key=lambda key: (not cap(key[0], key[1]), key)):
        i, a, j, b = key
        center = dict(pairs(i, j)).get(key)
        if center is None:
            continue
        if any(objects[t]['template_id']==20001925 for t in (i,j)):
            reasons[key]='直角片需保留工作面和接缝，未单独偏移'
            continue
        n, h, _ = solids[i][a]
        # Recess the narrow trim into its backing. Moving large panels apart
        # breaks their shared seams and can introduce new coplanar end caps.
        depth = {k: h-min(dot(n, v) for _, _, face in solids[k] for v in face) for k in (i, j)}
        k, backing = sorted((i, j), key=depth.get)
        candidates = []
        planes=[t for t in (i,j) if objects[t]['template_id']==10009003]
        if planes:
            if len(planes)!=1 or (a if planes[0]==i else b)!=1:
                reasons[key]='薄片工作面重合，单独挪动可能破坏贴合或接缝'
                continue
            k=planes[0]
            backing=i if k==j else j
            obj=objects[k]
            if obj['position']!=initial[k]['position']:continue
            candidates.append(dict(obj,position=add(obj['position'],[STEP*x for x in n])))
        elif cap(i, a) and cap(j, b):
            # A flush decal would disappear if pushed inside a larger face.
            if depth[k] >= depth[backing]*.9:
                if abs(h-solids[j][b][1]) < 1e-5:
                    reasons[key]='两件厚度相似且表面齐平，需先指定哪件在上'
                    continue
                k = i if h > solids[j][b][1] else j
            obj = objects[k]
            if obj['scale'] != initial[k]['scale']:
                continue
            axes = list(zip(*affine(obj)[0]))
            axis = max(range(3), key=lambda u: abs(dot(n, axes[u]))/obj['scale'][u])
            scale = list(obj['scale'])
            scale[axis] += 2*STEP
            if scale[axis] > 50:
                reasons[key]='增加厚度会超出单轴倍率 50'
                continue
            candidates.append(dict(obj, scale=scale))
        elif not cap(i, a) and not cap(j, b) and all(
                objects[t]['template_id'] in (10009004, 10009005) for t in (i, j)):
            if depth[k] >= depth[backing]*.75:
                k, backing = sorted((i, j), key=lambda t: math.prod(objects[t]['scale']))
                if math.prod(objects[k]['scale']) >= .9*math.prod(objects[backing]['scale']):
                    continue
            obj = objects[k]
            if obj['position'] != initial[k]['position']:
                continue
            # The underlying panel must also support the old footprint. Probe
            # corners and edge midpoints halfway between the two prism caps.
            ring = [tuple((u+v)/2 for u, v in zip(x, y))
                    for x, y in zip(solids[k][0][2], solids[k][1][2])]
            probes = ring + [tuple((u+v)/2 for u, v in zip(x, ring[l-1])) for l, x in enumerate(ring)]
            if not all(any(inside(p, solids[t]) for t in nearby[k]
                           if objects[t].get('color') != obj.get('color')) for p in probes):
                continue
            offsets = [[-round(steps*x)*STEP for x in n] for steps in (2, 1)]
            offsets.append([-math.copysign(STEP, x) if abs(x) > .01 else 0 for x in n])
            for delta in offsets:
                if any(inside(add(center, delta), solids[t]) for t in nearby[k]):
                    candidates.append(dict(obj, position=add(obj['position'], delta)))
        if not candidates:
            continue
        existing = {hit for t in nearby[k] for hit, _ in pairs(k, t)}
        # Rounding can move a flush trim slightly in front of its own backing.
        # Insetting it across that same face is intentional.
        shared = defaultdict(set)
        for u, f, v, g in existing:
            if u == k:
                shared[v].add((f, g))
            else:
                shared[u].add((g, f))
        grid_hits = {hit for t in nearby[k] for hit, _ in pairs(k, t, snapped)}
        original, grid_original = solids[k], snapped[k]
        for candidate in candidates:
            solids[k] = solid(candidate)
            trial = {hit for t in nearby[k] for hit, _ in pairs(k, t)}
            if key in trial or not trial < existing:
                continue
            if any(crosses_layer(original, solids[k], solids[t]) for t in nearby[k]
                   if obj.get('color') != objects[t].get('color')):
                reasons[key]='调整会穿过另一色层'
                continue
            # The editor may quantize positions. Simulate it without rounding
            # away the actual GIA precision or snapping unrelated objects.
            snapped[k] = solid(candidate, True)
            grid_trial = {hit for t in nearby[k] for hit, _ in pairs(k, t, snapped)}
            if key in grid_trial or not grid_trial <= grid_hits:
                reasons[key]='厘米取整后仍会重叠或产生新的重叠'
                continue
            if any(crosses_layer(grid_original, snapped[k], snapped[t], shared.get(t, ())) for t in nearby[k]
                   if obj.get('color') != objects[t].get('color')):
                continue
            if accept is not None and not accept(k,obj,candidate,backing,original,solids[k]):
                continue
            objects[k] = candidate
            break
        else:
            solids[k], snapped[k] = original, grid_original
    def reported_delta(new, old):
        return [round(x, 2) for x in sub(new, old)]

    def summary(geometry, prior, exposed_keys):
        after,visible = risks(geometry) if changes else (prior,exposed_keys)
        remaining = [dict(indices=[i+1, j+1], faces=[a+1, b+1],
                          center=list(center),reason=reasons.get((i,a,j,b)),covered=(i,a,j,b) not in visible)
                     for (i, a, j, b), center in after.items()]
        return dict(before=len(prior), after=len(after), exposedBefore=len(exposed_keys),
                    exposedAfter=len(visible), remaining=remaining)

    changes = [dict(index=k+1, name=o['name'], offset=reported_delta(o['position'], old['position']),
                    scaleDelta=reported_delta(o['scale'], old['scale']))
               for k, (old, o) in enumerate(zip(initial, objects)) if old is not o]
    return dict(regions=regions,enabled=enabled,**summary(solids, before, exposed), adjusted=len(changes), step=STEP,
                changes=changes, grid=summary(snapped, grid_before, grid_exposed))
