"""工作台 measure、placement 与渡口 lamp_fit 的纯几何版本。统一世界 Z 向上。"""
import numpy as np

from ..protocol.math3d import blender_euler_to_matrix, blender_matrix_to_euler
from .forms import points, numeric


def _groups(v, width):
    """把接触带上相距足够近的采样点连成脚，避免将环上空白区当实心脚。"""
    keys, idx = np.unique(np.floor(v[:, :2]/width+.5).astype(int), axis=0, return_inverse=True)
    cells = {tuple(k): i for i,k in enumerate(keys)}
    labels = np.full(len(cells), -1, int)
    group = 0
    while cells:
        stack = [next(iter(cells))]
        while stack:
            k = stack.pop()
            i = cells.pop(k, None)
            if i is not None:
                labels[i] = group
                x, y = k
                stack.extend((x+a, y+b) for a in (-1, 0, 1) for b in (-1, 0, 1)
                             if (x+a, y+b) in cells)
        group += 1
    labels = labels[idx.reshape(-1)]
    order = labels.argsort()
    return np.split(v[order], np.cumsum(np.bincount(labels))[:-1])


def measure(vertices):
    v = points(vertices)
    low, high = v.min(0), v.max(0)
    size = high-low
    tol = max(1e-6, min(.005, size[2]*.002))
    step = max(1e-6, np.linalg.norm(size[:2])*.05)
    def ends(i, sign):
        d = sign*v[:, i]
        band = np.unique(v[d >= d.max()-tol], axis=0)
        mid = (band.min(0)+band.max(0))*.5
        mid[i] = d.max()*sign
        return mid.tolist(), band
    top, upper = ends(2, 1)
    bottom, lower = ends(2, -1)
    feet = [chunk[np.argmin(chunk[:, 2])].tolist() for chunk in _groups(lower, step)]
    bands = np.clip(5*(v[:, 2]-low[2])/max(1e-9,size[2]), 0, 4).astype(int)
    profile = [np.ptp(v[bands==i,:2], axis=0).tolist() if np.any(bands==i) else None for i in range(5)]
    return dict(min=low.tolist(), max=high.tolist(), size=size.tolist(), center=((high+low)/2).tolist(),
                top=top, bottom=bottom, feet=feet, back=ends(1, 1)[0], profile=profile,
                sockets=[((x.min(0)+x.max(0))/2).tolist() for x in _groups(upper, step)],
                top_count=len(upper), top_span=np.ptp(upper[:, :2], axis=0).tolist())


def _align(a, b):
    x = np.cross(a,b)
    dot = float(np.dot(a,b))
    if dot < -.999999999:
        axis = np.cross(a, np.eye(3)[np.argmin(abs(a))])
        return 2*np.outer(axis,axis)/(axis @ axis)-np.eye(3)
    k = np.array([[0.,-x[2],x[1]], [x[2],0.,-x[0]], [-x[1],x[0],0.]])
    return np.eye(3)+k+k@k/(1+dot)


def wall_local_rotation(world_rotation, normal):
    """从既有世界姿态中去掉旧墙的对齐量。之后由 place 应用实际命中的墙面。"""
    n=numeric(normal,'原墙面法线',(3,))
    if np.linalg.norm(n)<1e-6:raise ValueError('原墙面法线不能为零')
    old=_align(np.array([0.,-1.,0.]),n/np.linalg.norm(n))
    local=old.T@blender_euler_to_matrix(world_rotation)
    return np.degrees(blender_matrix_to_euler(local)).tolist()


def place(vertices, mode, target, normal=None, *, rotation=(0,0,0), scale=(1,1,1),
          align=None, anchor=None, feet=None, beam_thickness=None, beam_axes=None,
          beam_limits=None, faces=None, gap=0., slope_mode=None, corner_normal=None):
    """输入局部实测顶点，若已旋转缩放，请勿再次传 rotation 和 scale。
    target 是接触面上的世界点。beam_axes 是梁底两个单位轴，beam_limits 是从命中点量的两个范围。
    默认保持灯竖直，按悬挂环最高带校核斜面。未提供厚度、侧界时不承诺梁内余量。
    """
    v = points(vertices)
    target = numeric(target, '目标', (3,))
    rot = blender_euler_to_matrix(np.radians(numeric(rotation, '旋转角', (3,))))
    scl = numeric(scale, '缩放', (3,))
    if np.any(abs(scl) < 1e-7):
        raise ValueError('尺寸不能为零')
    gap = float(numeric(gap, '间隙', ()))
    if gap<0:raise ValueError('间隙不能为负')
    if slope_mode is not None:
        if mode not in ('floor','stack') or slope_mode not in ('align_slope','upright','upright_embed_all'):
            raise ValueError('请选择顺坡、直立或逐脚埋入')
        align=slope_mode=='align_slope'
    if align is not None and type(align)!=bool:raise ValueError('对齐需要布尔值')
    if mode not in ('wall','floor','stack','hang','free'):
        raise ValueError('检查摆放方式')
    default = {'wall':[0,-1,0], 'hang':[0,0,-1]}.get(mode, [0,0,1])
    n = numeric(default if normal is None else normal, '表面法线', (3,))
    if np.linalg.norm(n) < 1e-6:
        raise ValueError('表面法线不能为零')
    n = n/np.linalg.norm(n)
    if (mode == 'hang' and n[2] >= -.05) or (mode in ('floor','stack') and n[2] <= .05):
        raise ValueError('接触面方向与挂放方式不符')
    if align is None:
        align = mode in ('wall','floor','stack')
    if align:
        if mode=='wall':
            # 绕墙法线转动，不把用户的角度再次对齐掉。
            rot = _align(np.asarray(default), n) @ rot
        else:
            rot = _align(rot @ default, n) @ rot
    world = (v*scl) @ rot.T
    m = measure(world)
    user_anchor = None if anchor is None else rot @ (numeric(anchor, '挂点', (3,))*scl)
    tol = max(1e-6, min(.005, m['size'][2]*.002))
    warnings = []
    contacts = []
    if mode == 'free':
        loc = target - (user_anchor if anchor is not None else 0)
    elif mode == 'hang':
        if anchor is None and len(m['sockets']) > 1 and max(m['top_span']) > .25*max(m['size'][:2]):
            warnings.append('顶部存在多个候选挂点，确认顶端位置后再用 anchor 指定')
        loc = target - (m['top'] if anchor is None else user_anchor)
        contact = world[:, 2] >= m['max'][2]-tol
        # 沿竖轴推进到最高带的最浅点触及斜面，再查所有实际顶点和与梁底相交的边。
        if anchor is None:
            loc[2] += ((world[contact]+loc-target) @ n).max()/(-n[2])
        loc += gap*n
        depth = (target-loc-world) @ n
        contacts = (world[contact]+loc).tolist()
        if beam_thickness is not None:
            if float(numeric(beam_thickness,'梁厚',())) - max(depth) < .005:
                raise ValueError('灯顶会穿梁或余量不足 5 毫米，请调整挂点')
        else:
            warnings.append('未给梁厚，尚未检查是否穿梁')
        if beam_axes is not None or beam_limits is not None:
            axes = numeric(beam_axes, '梁底两轴', (2,3))
            lim = numeric(beam_limits, '梁底边界', (2,2))
            if not np.allclose(axes@axes.T,np.eye(2),atol=1e-5) or not np.allclose(axes@n,0,atol=1e-5):
                raise ValueError('梁底两轴须垂直，且与法线正交')
            side = world[depth >= -1e-8]
            if faces is not None:
                a,b = _edges(faces, len(world))
                hits = (depth[a] > 0) != (depth[b] > 0)
                a,b = a[hits], b[hits]
                cuts = world[a]+(world[b]-world[a])*(depth[a]/(depth[a]-depth[b]))[:,None]
                side = np.vstack((side,cuts))
            else:
                warnings.append('未给面，未检查梁底切边')
            uv = (side+loc-target) @ axes.T
            if np.any((uv < lim[:,0]+.001) | (uv > lim[:,1]-.001)):
                raise ValueError('挂点靠近梁边，灯顶或切边会露出')
        else:
            warnings.append('未给梁底边界，尚未检查是否露边')
    else:
        d = world@n
        band = world[d <= d.min()+tol]
        base = user_anchor if anchor is not None else (band.max(0)+band.min(0))*.5
        loc = target-base+n*(gap-d.min()+base@n)
        if mode == 'wall':
            if corner_normal is not None:
                other=numeric(corner_normal,'另一侧墙面法线',(3,))
                if np.linalg.norm(other)<1e-7:raise ValueError('墙角法线不能为零')
                other=other/np.linalg.norm(other)
                tangent=other-n*(n@other)
                if tangent@tangent<1e-6:raise ValueError('两面墙平行，不能确定墙角')
                loc+=tangent*((gap-((world+loc-target)@other).min())/(tangent@tangent))
            contacts = (band+loc).tolist()
        else:
            if feet is not None:
                samples = (points(feet,'脚点')*scl) @ rot.T
            else:
                raw = v*scl
                samples = np.asarray(measure(raw)['feet']) @ rot.T
            if slope_mode in ('upright','upright_embed_all'):
                # 旧工作台 seat_multi_foot_on_surface，直立取均值，全部着地取最小。
                heights=(gap-(samples+loc-target)@n)/n[2]
                loc[2]+=float(heights.mean() if slope_mode=='upright' else heights.min())
            contacts = (samples+loc).tolist()
            if np.max((samples+loc-target)@n-gap) > .015:
                warnings.append('至少一处脚点离面超过 1.5 厘米')
            if np.min((samples+loc-target)@n-gap) < -.015:
                warnings.append('至少一处脚点埋入超过 1.5 厘米')
    if corner_normal is not None and mode!='wall':raise ValueError('墙角只用于贴墙')
    gaps=((np.asarray(contacts)-target)@n).tolist() if contacts else []
    return dict(location=loc.tolist(), rotation=np.degrees(blender_matrix_to_euler(rot)).tolist(),
                scale=scl.tolist(), contacts=contacts, warnings=warnings,gaps=gaps,normal=n.tolist(),
                per_foot=[dict(index=i,point=c,gap=g) for i,(c,g) in enumerate(zip(contacts,gaps))]
                         if mode in ('floor','stack') else [],
                min_gap=float(((world+loc-target)@n).min()), ok=not warnings)


def _edges(faces, n):
    a,b = [],[]
    for face in faces:
        if len(face)<3:
            raise ValueError('面需要至少三个点')
        a.extend(face)
        b.extend(face[1:])
        b.append(face[0])
    a,b = np.asarray(a), np.asarray(b)
    if not len(a) or a.dtype.kind not in 'iu' or a.min() < 0 or a.max() >= n:
        raise ValueError('面引用了无效顶点')
    return a,b


def candidates(vertices, faces, *, materials=None, material=None, colors=None, color=None,
               selected=None, bounds=None, normal=None, angle=20, by_material=True,
               by_color=False, seed=None):
    """按筛选的面中心、面朝向与边连通性取候选。只返回面号，接缝由主线在副本预演。"""
    v = points(vertices)
    if not len(faces):
        return []
    a,b = _edges(faces, len(v))
    n = len(faces)
    if any(x is not None and len(x) != n for x in (materials, colors)):
        raise ValueError('材质或颜色数量不等于面数')
    if material is not None and materials is None or (color is not None or by_color) and colors is None:
        raise ValueError('缺少逐面材质或颜色')
    if bounds is not None:
        lo,hi = numeric(bounds, '筛选范围', (2,3))
        if np.any(lo>hi):
            raise ValueError('筛选范围应当从小到大')
    if normal is not None:
        normal = numeric(normal, '筛选法线', (3,))
        if np.linalg.norm(normal) < 1e-8 or not 0 <= angle <= 180:
            raise ValueError('检查筛选法线和夹角')
        normal = normal/np.linalg.norm(normal)
    chosen = set(range(n) if selected is None else selected)
    if any(type(i) is not int or not 0 <= i < n for i in chosen):
        raise ValueError('选区面号越界')
    parents = {}
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    edges = {}
    start = 0
    for i,f in enumerate(faces):
        ptr, start = start, start+len(f)
        if i not in chosen:
            continue
        mat = None if materials is None else materials[i]
        col = None if colors is None else str(colors[i]).casefold()
        if (material is not None and mat != material) or (color is not None and str(color).casefold() != col):
            continue
        if bounds is not None or normal is not None:
            poly = v[a[ptr:start]]
            center = poly.mean(0)
            if bounds is not None and (np.any(center < lo) or np.any(center > hi)):
                continue
            if normal is not None:
                axis = np.cross(poly-center, np.roll(poly,-1,axis=0)-center).sum(0)
                if np.linalg.norm(axis) < 1e-10 or axis @ normal < np.linalg.norm(axis)*np.cos(np.radians(angle)):
                    continue
        parents[i] = i
        for x,y in zip(a[ptr:start], b[ptr:start]):
            key = min(x,y),max(x,y),mat if by_material else None,col if by_color else None
            if key in edges:
                parents[root(i)] = root(edges[key])
            else:
                edges[key] = i
    groups = {}
    for i in parents:
        groups.setdefault(root(i), []).append(i)
    result = []
    for group in groups.values():
        if seed is not None and seed not in group:
            continue
        indices = sorted(set(x for i in group for x in faces[i]))
        pts = v[indices]
        low, high = pts.min(0),pts.max(0)
        result.append(dict(faces=group, center=((low+high)/2).tolist(), size=(high-low).tolist(),
                           bounds=[low.tolist(),high.tolist()], whole=len(group)==n,
                           materials=list(dict.fromkeys(materials[i] for i in group)) if materials is not None else []))
    return result
