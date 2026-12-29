"""按真实世界三角面测行进横断面、承托面、镜头和视线，完全只读。

Blender 世界坐标，Z 向上，所有长度单位为米。实际游戏的角色碰撞和相机
收缩行为无法从显示面推出。所有结果说明的是给定几何与本地量尺的关系。
"""
from __future__ import annotations

import math
import numpy as np

from .placement import _path, _vector, _positive

EPS = 2e-6


def box_mesh(id, center, size, yaw=0., walk=False, **flags):
    """一个带真实 12 个外向三角面的箱件。yaw 是绕 Z 的弧度，size 是全尺寸。"""
    c = np.asarray(_vector(center, 3))
    d = np.asarray([_positive(x) for x in _vector(size, 3)]) * .5
    a, b = math.cos(yaw), math.sin(yaw)
    p = np.array([[-1,-1,-1], [1,-1,-1], [1,1,-1], [-1,1,-1],
                  [-1,-1,1], [1,-1,1], [1,1,1], [-1,1,1]], float)*d
    p = p @ np.array([[a,b,0.],[-b,a,0.],[0.,0.,1.]]) + c
    indices = [[0,2,1], [0,3,2], [4,5,6], [4,6,7], [0,1,5], [0,5,4],
               [1,2,6], [1,6,5], [2,3,7], [2,7,6], [3,0,4], [3,4,7]]
    return {"id": id, "triangles": p[indices].tolist(), "walk": walk, **flags}


def blender_mesh(obj, depsgraph, *, id=None, walk=False, solid=True, camera=True, **flags):
    """读取 Blender 应用修改器后的实际网格，按矩阵行列式修复镜像件的绕序。

    由调用者从正确的场景与实例选择对象。缺网格或奇异变换直接报错。
    若有集合实例，请传入已经按实例解析的几何，不在此处猜测父级关系。
    """
    evaluated = obj.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    if mesh is None:
        raise ValueError(f"{obj.name} 无可读网格")
    try:
        world = np.array(evaluated.matrix_world, dtype=float)
        det = float(np.linalg.det(world[:3, :3]))
        if abs(det) < 1e-15:
            raise ValueError(f"{obj.name} 变换不可逆")
        mesh.calc_loop_triangles()
        xyz = np.empty((len(mesh.vertices), 3), np.float32)
        idx = np.empty((len(mesh.loop_triangles), 3), np.int32)
        mesh.vertices.foreach_get("co", xyz.ravel())
        mesh.loop_triangles.foreach_get("vertices", idx.ravel())
        if det < 0:
            idx = idx[:, ::-1]
        vertices = xyz @ world[:3, :3].T + world[:3, 3]
        return {"id": id if id is not None else obj.name, "triangles": vertices[idx],
                "walk": walk, "solid": solid, "camera": camera, **flags}
    finally:
        evaluated.to_mesh_clear()


class MeshIndex:
    """一次核对后，可对同一遍读取的三角面反复查路和视线。编辑工程后须重建。"""
    def __init__(self, meshes):
        names, faces, flags, proxy_ids = [], [], [], []
        seen = set()
        degenerate = 0
        for m in meshes:
            name = m["id"]
            if not isinstance(name, str) or not name.strip() or name in seen:
                raise ValueError(f"网格编号重复或为空 {name}")
            seen.add(name)
            t = np.array(m["triangles"], dtype=float, copy=True)
            if t.ndim != 3 or t.shape[1:] != (3, 3) or not len(t) or not np.isfinite(t).all():
                raise ValueError(f"{name} 的世界三角面无效，须为有限 N×3×3 数据")
            cross = np.cross(t[:,1]-t[:,0], t[:,2]-t[:,0])
            valid = np.einsum("ij,ij->i", cross, cross) > 1e-24
            if not np.any(valid):
                raise ValueError(f"{name} 只有零面积面")
            if not np.all(valid):
                degenerate += int(np.count_nonzero(~valid))
                t = t[valid]
            for k in ("walk", "solid", "camera", "proxy"):
                if k in m and not isinstance(m[k], (bool, np.bool_)):
                    raise ValueError(f"{name} 的 {k} 需要布尔值")
            if m.get("proxy"):
                if m.get("walk"):
                    raise ValueError(f"{name} 是替身，不能作为落脚依据")
                proxy_ids.append(name)
            names.append(name)
            flags.append((m.get("walk", False), m.get("solid", True), m.get("camera", True)))
            faces.append(t)
        if not names:
            raise ValueError("没有读取到可检查的网格")
        self.names = names
        self.faces = faces
        self.flags = np.asarray(flags, bool)
        self.low = np.array([t.min(axis=(0,1)) for t in faces])
        self.high = np.array([t.max(axis=(0,1)) for t in faces])
        self.mid = (self.high+self.low)*.5
        self.half = (self.high-self.low)*.5
        self.n_faces = sum(len(t) for t in faces)
        self.invalid = degenerate
        self.proxies = proxy_ids

    def near(self, start, end, side_limit, below, above):
        # 只用包围盒做剔除。真正判定用切过的三角形。
        vec = end[:2]-start[:2]
        length = float(np.linalg.norm(vec))
        f = vec/length
        u = np.array([-f[1], f[0]])
        fwd = (self.mid[:,:2]-start[:2]) @ f
        side = (self.mid[:,:2]-start[:2]) @ u
        width = self.half[:,:2] @ abs(u)
        depth = self.half[:,:2] @ abs(f)
        mask = ((fwd+depth >= -EPS) & (fwd-depth <= length+EPS) &
                (np.abs(side)-width <= side_limit+EPS) &
                (self.low[:,2] <= max(start[2],end[2])+above) &
                (self.high[:,2] >= min(start[2],end[2])-below) &
                self.flags.any(axis=1))
        return np.flatnonzero(mask), f, u, length


def _index(meshes):
    return meshes if isinstance(meshes, MeshIndex) else MeshIndex(meshes)


def sightline(meshes, start, end, *, margin=.001, all_hits=False):
    """查一条实际射线是否被挡。start、end 为 XYZ。端点外留 margin 米。

    只查 camera=True 的三角面，按距离返回最近阻挡物。all_hits 时保留全部命中。
    不对非网格特效、透明贴图逐像素判断。纯共面的擦边不计作穿过。
    """
    index = _index(meshes)
    a, b = (np.asarray(_vector(q, 3)) for q in (start, end))
    length = float(np.linalg.norm(b-a))
    if not math.isfinite(margin) or margin < 0 or length <= margin*2+EPS:
        raise ValueError("视线长度须大于两端留量")
    direction = (b-a)/length
    mask = (index.flags[:, 2] & (index.low <= np.maximum(a,b)+EPS).all(axis=1) &
            (index.high >= np.minimum(a,b)-EPS).all(axis=1))
    hits, n = [], 0
    for idx in np.flatnonzero(mask):
        t = index.faces[idx]
        n += len(t)
        u, v = t[:,1]-t[:,0], t[:,2]-t[:,0]
        h = np.cross(direction, v)
        det = np.einsum("ij,ij->i", u, h)
        inv = np.divide(1., det, where=abs(det)>1e-13, out=np.zeros_like(det))
        origin = a-t[:,0]
        p = inv*np.einsum("ij,ij->i", origin, h)
        cross = np.cross(origin, u)
        q = inv*(cross @ direction)
        distance = inv*np.einsum("ij,ij->i", v, cross)
        valid = ((abs(det)>1e-13) & (p>=-EPS) & (q>=-EPS) & (p+q <= 1+EPS) &
                 (distance > margin) & (distance < length-margin))
        if not valid.any():
            continue
        for d in (np.unique(np.round(distance[valid], 8)) if all_hits else [distance[valid].min()]):
            hits.append({"id": index.names[idx], "distance": float(d),
                         "point": (a+direction*d).tolist()})
    hits.sort(key=lambda q: q["distance"])
    return {"ok": not hits, "first": hits[0] if hits else None, "hits": hits if all_hits else hits[:1],
            "length": length, "checked": len(index.names), "triangles_after_prefilter": n,
            "proxy_ids": index.proxies}


def _divide(a, b):
    return np.divide(a, b, out=np.zeros_like(b), where=abs(b)>1e-12)


def _span(r, axis, lo, hi, plane):
    # r 是每个三角面在断面内留下的线段，完全共面时保留整片三角形。
    # 先按一个轴裁，再求另一个轴覆盖的精确区间。空集用 (inf, -inf)。
    def clip(p, q, left, right):
        x, y = p[:,axis], q[:,axis]
        v, w = p[:,1-axis], q[:,1-axis]
        valid = (np.maximum(x,y) >= left-EPS) & (np.minimum(x,y) <= right+EPS)
        diff = y-x
        t0 = np.clip(_divide(left-x, diff), 0., 1.)
        t1 = np.clip(_divide(right-x, diff), 0., 1.)
        a = v+t0*(w-v)
        b = np.where(np.abs(diff) > 1e-12, v+t1*(w-v), w)
        return np.where(valid, np.minimum(a,b), np.inf), np.where(valid, np.maximum(a,b), -np.inf)
    l, h = clip(r[:,0], r[:,1], lo, hi)
    if len(plane):
        left = lo[plane] if isinstance(lo, np.ndarray) else lo
        right = hi[plane] if isinstance(hi, np.ndarray) else hi
        q = r[plane]
        for p in (0,1):
            a, b = clip(q[:,p], q[:,2], left, right)
            l[plane] = np.minimum(a, l[plane])
            h[plane] = np.maximum(b, h[plane])
    return l, h


class _Section:
    def __init__(self, index, a, b, lateral, below, above, slope):
        sel, self.forward, self.left, self.length = index.near(a, b, lateral, below, above)
        self.a = a
        self.b = b
        self.selected = sel
        items, ids = [], []
        for k in sel:
            t = index.faces[k]
            xy = t[:,:,:2] - a[:2]
            s, u = xy@self.forward, xy@self.left
            mask = ((s.max(axis=1) >= -EPS) & (s.min(axis=1) <= self.length+EPS) &
                    (u.min(axis=1)<=lateral+EPS) & (u.max(axis=1)>=-lateral-EPS))
            if mask.any():
                items.append(np.stack((s[mask], u[mask], t[mask,:,2]), axis=2))
                ids.append(np.full(np.count_nonzero(mask), k, dtype=np.int32))
        raw = np.concatenate(items) if items else np.empty((0,3,3))
        self.ids = np.concatenate(ids) if ids else np.empty(0, np.int32)
        self.flags = index.flags[self.ids]
        n = np.cross(raw[:,1]-raw[:,0], raw[:,2]-raw[:,0])
        self.top = self.flags[:,0] & (n[:,2] >= math.cos(math.radians(slope))*np.linalg.norm(n, axis=1))
        order = raw[:,:,0].argsort(axis=1)
        self.t = np.take_along_axis(raw, order[:,:,None], axis=1)
        self.lo = self.t[:,0,0]
        self.hi = self.t[:,2,0]

    def reference(self, d):
        return self.a[2] + d/self.length*(self.b[2]-self.a[2])

    def stations(self, spacing, radius, height, depth):
        n = max(1, int(math.ceil(self.length/spacing)))
        base = np.linspace(0., self.length, n+1)
        t = self.t
        # 补查脚底五线与支撑边界、薄障碍物。起点和终点始终保留。
        z = t[:,:,2] - self.reference(t[:,:,0])
        near = ((t[:,:,1].min(axis=1) <= radius+EPS) & (t[:,:,1].max(axis=1) >= -radius-EPS) &
                (z.min(axis=1)<=height+EPS) & (z.max(axis=1)>=-depth-EPS))
        t = t[near]
        if not len(t):
            return base
        events = [t[:,:,0][abs(t[:,:,1])<=radius+EPS], np.array([0., self.length])]
        u = t[:,:,1].ravel()
        du = np.roll(t[:,:,1], -1, axis=1).ravel()-u
        x = t[:,:,0].ravel()
        dx = np.roll(t[:,:,0], -1, axis=1).ravel()-x
        for pos in (-radius, -.5*radius, 0., .5*radius, radius):
            frac = _divide(pos-u, du)
            mask = (abs(du)>EPS) & (frac>=-EPS) & (frac<=1+EPS)
            events.append(x[mask] + frac[mask]*dx[mask])
        e = np.unique(np.clip(np.concatenate(events), 0., self.length))
        e = e[np.r_[True, np.diff(e)>EPS]]
        mid = (e[1:]+e[:-1])*.5
        # 过窄的事件区间至少测一次内部，避免仅查两个边界而漏掉孔或薄阶。
        extra = mid[(np.diff(e) < 1.1*spacing) & (np.diff(e) > 4*EPS)]
        out = np.unique(np.concatenate((base, e, extra)))
        out = out[np.r_[True, np.diff(out)>EPS]]
        out[0], out[-1] = 0., self.length
        return out

    def cut(self, d):
        idx = np.flatnonzero((self.lo<d+EPS) & (self.hi>d-EPS))
        raw = self.t[idx]
        t = raw.copy()
        # Blender 的单精度旋转可令原本重合的门槛边跨越断面几十纳米。
        # 在同一 2 微米几何容差内先对齐，避免把完整踏面读成某一条脚线。
        t[:,:,0][np.abs(t[:,:,0]-d)<=EPS] = d
        a, b, c = t[:,0], t[:,1], t[:,2]
        def interp(p,q):
            frac = np.clip(_divide(d-p[:,0], q[:,0]-p[:,0]), 0., 1.)
            return p[:,1:] + frac[:,None]*(q[:,1:]-p[:,1:])
        first = interp(a,c)
        before = ((d<=b[:,0]) & (b[:,0]-a[:,0]>1e-12)) | (c[:,0]-b[:,0]<1e-12)
        second = interp(np.where(before[:,None],a,b), np.where(before[:,None],b,c))
        ring = np.stack((first,second,second), axis=1)
        plane = np.flatnonzero(c[:,0]-a[:,0]<1e-11)
        ring[plane] = t[plane,:,1:]
        # raw 保留未贴断面的实物三角形。这里只做刚性旋转和平移，长度仍为世界米。
        raw[:,:,0] -= d
        return ring, plane, self.ids[idx], self.flags[idx], self.top[idx], raw


def _floor_profile(ring, top, ref, probe, shifts):
    ground, keys = [], []
    tri = np.flatnonzero(top)
    if not len(tri):
        return [None]*len(shifts), [None]*len(shifts)
    a = ring[tri,0]
    b = ring[tri,1]
    for u in shifts:
        mask = (np.minimum(a[:,0],b[:,0])<=u+EPS) & (np.maximum(a[:,0],b[:,0])>=u-EPS)
        z = a[:,1]+(b[:,1]-a[:,1])*np.clip(_divide(u-a[:,0],b[:,0]-a[:,0]),0.,1.)
        valid = np.where(mask & (abs(z-ref)<=probe+EPS), z, -np.inf)
        if not np.isfinite(valid).any():
            ground.append(None)
            keys.append(None)
            continue
        k = int(np.argmax(valid))
        ground.append(float(valid[k]))
        keys.append(int(tri[k]))
    return ground, keys


def _edge_gap(ring, raw, i, j, end, start):
    """复查斜切接缝。两侧断点必须各自落在对面有限三角边的 2 微米内。

    近平行横切会把亚微米的拼缝放大数十倍。只查垂线到无限直线的距离会
    把真实缺角误认为连续面，所以要在两个方向都检查带高度的有限边。
    """
    def distance(row, u, other):
        a,b=ring[row,:2]
        du=b[0]-a[0]
        t=min(1.,max(0.,(u-a[0])/du)) if abs(du)>1e-12 else 0.
        point=np.array([0.,u,a[1]+t*(b[1]-a[1])])
        triangle=raw[other]
        smallest=math.inf
        for first,last in ((0,1),(1,2),(2,0)):
            vec=triangle[last]-triangle[first]
            delta=point-triangle[first]
            length2=vec@vec
            s=min(1.,max(0.,(delta@vec)/length2)) if length2 else 0.
            diff=delta-s*vec
            smallest=min(smallest,float(diff@diff))
        return math.sqrt(smallest)
    first=distance(i,end,j)
    if first>EPS:
        return first
    return max(first,distance(j,start,i))


def _bearing(ring, ids, top, foot, max_step, raw, seams):
    q = np.flatnonzero(top)
    lo, hi = _span(ring[q], 1, foot-max_step, foot+max_step, ())
    order = np.argsort(lo)
    left, right = np.inf, -np.inf
    left_id = right_id = previous = None
    for j in order:
        if not np.isfinite(lo[j]):
            break
        separated=lo[j]>right+EPS
        if separated and previous is not None:
            physical=_edge_gap(ring,raw,previous,q[j],right,lo[j])
            if physical>EPS:
                # 横断面恰穿 T 形接缝时，几块三角面可能只在端点接触。
                # 固定两端的实际坐标，逐对核查同点其他承托边，避免依赖三角形排序。
                before=q[np.abs(hi-right)<=EPS]
                after=q[np.abs(lo-lo[j])<=EPS]
                for a in before:
                    for b in after:
                        if a==previous and b==q[j]:
                            continue
                        physical=min(physical,_edge_gap(ring,raw,a,b,right,lo[j]))
                        if physical<=EPS:
                            break
                    if physical<=EPS:
                        break
            if physical<=EPS:
                separated=False
                seams["joins"]+=1
                seams["max_section_gap"]=max(seams["max_section_gap"],float(lo[j]-right))
                seams["max_world_gap"]=max(seams["max_world_gap"],physical)
        if separated:
            if left <= EPS and right >= -EPS:
                break
            left, right = lo[j], hi[j]
            left_id = right_id = ids[q[j]]
            previous=q[j]
        elif hi[j]>right:
            right = hi[j]
            right_id = ids[q[j]]
            previous=q[j]
    if not (left <= EPS and right >= -EPS):
        return 0., 0., None, None
    return max(0., float(-left)), max(0., float(right)), left_id, right_id


def _body(ring, plane, ids, flags, top, foot, radius, height, max_step, eye, cam, raw, seams):
    right, left, ri, li = _bearing(ring, ids, top, foot, max_step,raw,seams)
    # 台阶的下一立面在当前一步的允许范围内可跨越，普通陈设不享受这项豁免。
    lower = foot + np.where(flags[:,0], max_step, .002) + 2*EPS
    a, b = _span(ring, 1, lower, foot + height - 2*EPS, plane)
    a[~flags[:,1]], b[~flags[:,1]] = np.inf, -np.inf
    if len(a):
        pos = np.where(b >= -EPS, np.maximum(0., a), np.inf)
        neg = np.where(a <= EPS, np.maximum(0., -b), np.inf)
        k, j = int(np.argmin(pos)), int(np.argmin(neg))
        if pos[k] < left:
            left, li = float(pos[k]), ids[k]
        if neg[j] < right:
            right, ri = float(neg[j]), ids[j]
    z0, z1 = _span(ring, 0, -radius+2*EPS, radius-2*EPS, plane)
    ceilings = np.where((z1>=lower) & flags[:,1], np.maximum(foot,z0)-foot, np.inf)
    overhead, ci = None, None
    if np.isfinite(ceilings).any():
        j = int(np.argmin(ceilings))
        overhead, ci = float(ceilings[j]), ids[j]
    z0, z1 = _span(ring, 0, -cam, cam, plane)
    blocked = np.flatnonzero(flags[:,2] & (z1>=foot+eye-cam-EPS) & (z0<=foot+eye+cam+EPS))
    return left, right, li, ri, overhead, ci, sorted(set(int(v) for v in ids[blocked]))


def _sections(index, path, lateral, probe, above, slope, spacing, radius, top):
    # 拐弯时身体原地转过外侧象限。只查进、出两个断面会漏斜前方的柱角。
    for edge, (a,b) in enumerate(zip(path,path[1:])):
        if edge:
            u, v = (a-path[edge-1])[:2], (b-a)[:2]
            angle = math.atan2(u[1],u[0])
            delta = math.atan2(u[0]*v[1]-u[1]*v[0], u@v)
            count = max(1, math.ceil(abs(delta)/min(math.pi/16,spacing/radius)))
            for j in range(1,count):
                theta = angle+delta*j/count
                q = a + np.array([math.cos(theta),math.sin(theta),0.])*.001
                corner = _Section(index,a,q,lateral,probe+EPS,above+probe,slope)
                yield edge,corner,[0.],True
        section = _Section(index,a,b,lateral,probe+EPS,above+probe,slope)
        yield edge,section,section.stations(spacing,radius,top+probe,probe),False


def audit_route(meshes, points, *, radius=.32, height=1.85, max_step=.22, spacing=.07,
                eye=1.60, camera_radius=.12, max_slope=38., probe=.8,
                lateral_limit=10., overhead_limit=12.):
    """按步行方向实切三角面，检查门、转角、路肩、上下阶、头顶和镜头。

    meshes 是 MeshIndex 或 [{id, triangles:世界 N×3×3, walk:能落脚否,
    solid:是否挡人, camera:是否挡镜头, proxy:是否替身}]。布尔值依次默认
    False、True、True、False。必须显式指定可走面，替身不能当支撑面。
    points 为脚底参考折线 [(x,y,z), ...]，测量在真实表面上进行，Z 允许在
    probe 米内上下浮动，以兼容标在坡线上的踏步。原点两侧 0.5、1 倍半径
    与中心合计 5 个落点，逐站检查落差、横向连续有效承托区和阻挡边界。
    spacing 是水平最大采样间距。遇到台阶、薄面与间隙时补断面。斜切放大的
    地板缝仅在两端分别距对面真实三维边不超过 2 微米时视为接合，复核结果
    见 coverage.oblique_seams。此处理不改变人物量尺、镜头或挡路面。转角额外按
    不超过 11.25° 且肩部弧长不超过 spacing 补查外侧象限。max_slope 为
    支撑面允许坡度角（度）。eye 为眼高，camera_radius 为本地镜头半宽半高。
    lateral_limit 限定查宽的左右半径，overhead_limit 限定向上的查找范围。

    返回 ok、issues、minimum_width、minimum_height、max_rise、samples、
    coverage 等可写 JSON 的值。净宽为实际左右相加，同时查两侧各自够不够。
    未测到顶部或无法测宽用 None。镜头按跟随脚底的眼高测；外置镜头到目标另用
    sightline。仅检查给出的路线，不推论系统实际碰撞体、自动绕路或游戏表现。
    """
    index = _index(meshes)
    path = np.asarray(_path(points))
    for arg in (radius, height, max_step, spacing, eye, camera_radius, max_slope,
                probe, lateral_limit, overhead_limit):
        _positive(arg)
    if not (0 < max_slope < 90 and probe >= max_step and eye > camera_radius and
            lateral_limit >= max(radius,camera_radius) and overhead_limit >= max(height,eye+camera_radius)):
        raise ValueError("坡度、测高范围、脚底容差或镜头参数不适用")
    shifts = [-radius, -.5*radius, 0., .5*radius, radius]
    samples, issues, seen = [], {}, set()
    previous, prev_ids = None, None
    total = max_rise = max_cross = peak_error = 0.
    min_w, min_h = math.inf, math.inf
    narrowest = lowest = steepest = None
    feet_tested = feet_supported = camera_checked = cuts = turns = 0
    seams={"joins":0,"max_section_gap":0.,"max_world_gap":0.}
    name = lambda k: None if k is None else index.names[k]
    def issue(code, ids, pos, **data):
        labels = tuple(sorted({v for v in ids if v is not None}))
        key = (code, labels)
        if key not in issues:
            issues[key] = {"code": code, "ids": list(labels), "first": pos, "last": pos,
                           "count": 0, "sample": len(samples), **data}
        problems = issues[key]
        problems["count"] += 1
        problems["last"] = pos
        if "rise" in data:
            problems["rise"] = max(problems["rise"], data["rise"])

    for edge,section,distances,corner in _sections(
            index,path,lateral_limit,probe,overhead_limit,max_slope,spacing,
            max(radius,camera_radius),max(height,eye+camera_radius)):
        a = section.a
        seen.update(int(k) for k in section.selected)
        for d in distances:
            ring, plane, ids, flags, top, raw = section.cut(d)
            cuts += len(ring)
            ref = float(section.reference(d))
            floor, src = _floor_profile(ring, top, ref, probe, shifts)
            feet_tested += len(shifts)
            feet_supported += sum(z is not None for z in floor)
            foot = floor[2]
            pos = [*(a[:2]+section.forward*d).tolist(), foot if foot is not None else ref]
            supporting = [name(ids[k]) if k is not None else None for k in src]
            row = {"s": float(total+d), "section": edge, "point": pos, "ground": floor,
                   "support": supporting, "width": None, "height": None}
            if corner:
                turns += 1
                row["turn"] = True
                row["forward"] = section.forward.tolist()
            missing = [i for i, h in enumerate(floor) if h is None]
            if missing:
                issue("NO_SUPPORT", supporting, pos, missing_offsets=[shifts[j] for j in missing])
            if previous is not None:
                for j, (z, prev_z) in enumerate(zip(floor, previous)):
                    if z is None or prev_z is None:
                        continue
                    rise = abs(z-prev_z)
                    labels = [prev_ids[j],supporting[j]]
                    if rise > max_rise:
                        max_rise = rise
                        steepest = {"point": pos, "ids": labels, "offset": shifts[j]}
                    if rise > max_step+EPS:
                        issue("STEP_TOO_HIGH", labels, pos, rise=rise, offset=shifts[j])
            previous, prev_ids = floor, supporting
            if foot is not None:
                peak_error = max(peak_error, abs(foot-ref))
                cross = max(abs(q-foot) for q in floor if q is not None)
                max_cross = max(max_cross,cross)
                if cross > max_step+EPS:
                    issue("CROSS_STEP", supporting, pos, rise=cross)
                left, right, li, ri, h, hi, cam = _body(
                    ring, plane, ids, flags, top, foot, radius, height, max_step, eye, camera_radius,raw,seams)
                camera_checked += 1
                width = left+right
                limited = left > lateral_limit+EPS or right > lateral_limit+EPS
                row.update(left=left,right=right,left_id=name(li),right_id=name(ri),
                           width=None if limited else width,height=h,ceiling=name(hi))
                if not limited and width < min_w:
                    min_w = width
                    narrowest = {"point": pos, "left_id": name(li), "right_id": name(ri),
                                 "left": left, "right": right, "sample": len(samples)}
                if h is not None and h < min_h:
                    min_h = h
                    lowest = {"point": pos, "id": name(hi), "sample": len(samples)}
                if min(left, right) < radius-EPS:
                    blocks = [name(li) if left < radius-EPS else None, name(ri) if right < radius-EPS else None]
                    issue("SIDE_CLEARANCE", blocks, pos, left=left, right=right)
                if h is not None and h < height-EPS:
                    issue("HEADROOM", [name(hi)], pos, clearance=h)
                if cam:
                    issue("CAMERA_BLOCKED", [name(k) for k in cam], pos, eye_z=foot+eye)
            samples.append(row)
        if not corner:
            total += section.length
    return {"ok": not issues and feet_supported == feet_tested and camera_checked == len(samples),
            "issues": list(issues.values()), "minimum_width": min_w if math.isfinite(min_w) else None,
            "minimum_height": min_h if math.isfinite(min_h) else None, "max_rise": max_rise,
            "max_cross_rise": max_cross, "max_reference_offset": peak_error,
            "narrowest": narrowest, "lowest": lowest, "steepest": steepest, "length_xy": total,
            "coverage": {"meshes": len(index.names), "meshes_after_prefilter": len(seen),
                         "valid_triangles": index.n_faces, "ignored_zero_area": index.invalid,
                         "triangle_cuts": cuts, "segments": len(path)-1, "stations": len(samples),
                         "turn_stations": turns, "oblique_seams":seams,
                         "feet_tested": feet_tested, "feet_supported": feet_supported,
                         "camera_checked": camera_checked, "proxy_ids": index.proxies,
                         "excluded_meshes": [name(k) for k in np.flatnonzero(~index.flags.any(axis=1))]},
            "criteria": {"radius": radius, "height": height, "step": max_step, "max_slope_deg": max_slope,
                         "maximum_spacing": spacing, "eye": eye, "camera_radius": camera_radius,
                         "probe": probe, "foot_offsets": shifts, "lateral_limit": lateral_limit,
                         "overhead_limit": overhead_limit, "epsilon": EPS},
            "samples": samples, "in_game_verified": False}
