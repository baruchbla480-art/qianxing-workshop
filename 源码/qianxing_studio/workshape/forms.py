"""自由构件与阵列。仅产生 Blender 本地米制顶点和变换，不写场景。"""
import re

import numpy as np

from ..protocol.math3d import blender_matrix_to_euler, blender_euler_to_matrix
from . import profiles, arrays


def numeric(value, label, shape=None):
    a = np.asarray(value)
    if (a.dtype.kind not in 'iuf' or (shape is not None and a.shape != shape)
            or a.size > 6_000_000 or not np.isfinite(a).all() or np.any(np.abs(a) > 1e6)):
        raise ValueError(f'{label} 的尺寸、个数或数值不对')
    return a.astype(float, copy=False)


def points(value, label='顶点', minimum=1, dim=3):
    v = numeric(value, label)
    if v.ndim != 2 or v.shape[1] != dim or len(v) < minimum:
        raise ValueError(f'{label} 需要至少 {minimum} 个 {dim} 维点')
    return v


def count(n, lo=1, hi=2048, label='数量'):
    if type(n) is not int or not lo <= n <= hi:
        raise ValueError(f'{label} 需要 {lo} 到 {hi} 之间的整数')
    return n


def positive(**params):
    for k, x in params.items():
        if type(x) not in (float, int) or not 1e-6 <= x <= 1e5:
            raise ValueError(f'{k} 需要正的有限尺寸')


def _arch(width=2, height=1.5, rise=.8, rim=.1, depth=.15, segments=12, style='sphere'):
    """width、height 是净宽和直段净高，rise 是净拱高。"""
    positive(width=width, height=height, rise=rise, rim=rim, depth=depth)
    inner = profiles.arc_samples(width, rise, count(segments, 2, 256)-1, style) + [0, height]
    outer = profiles.offset(inner, -rim)
    # 依次走过左下、左立边、拱顶、右立边和窗台。两道平行轮廓之间才有实体。
    def ring(arc, z):
        return np.vstack(([arc[0, 0], z], arc, [arc[-1, 0], z]))
    return _band(ring(outer, -rim), ring(inner, 0), depth, vertical=True)


def _band(outer, inner, depth, vertical=False):
    n = len(outer)
    v = np.vstack([np.column_stack((r, np.full(n, z))) for r in (outer, inner)
                   for z in (-depth/2, depth/2)])
    if vertical:
        v = v[:, (0, 2, 1)]
    faces = []
    for i in range(n):
        j = (i+1) % n
        faces.extend([[i, j, j+n, i+n], [j+2*n, i+2*n, i+3*n, j+3*n],
                      [i+n, j+n, j+3*n, i+3*n], [j, i, i+2*n, j+2*n]])
    return v, faces


def _gear(teeth=18, module=.1, bore=.4, depth=.15, pressure=20, quality='standard'):
    count(teeth, 17, 32, '齿数')
    positive(module=module, bore=bore, depth=depth, pressure=pressure)
    if not 18 <= pressure <= 23 or quality not in ('standard', 'fine'):
        raise ValueError('压力角需在 18° 到 23°，精度用 standard 或 fine')
    if bore >= (teeth-2.5)*module:
        raise ValueError('轴孔不能切穿齿根')
    half = profiles.tooth_profile(dict(teeth=teeth, module=module, pressure=pressure, quality=quality))
    tooth = np.array([(y, -x) for x, y in half]+[(y, x) for x, y in half[:0:-1]])
    rim = np.vstack([tooth @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])
                     for a in np.arange(teeth)*(2*np.pi/teeth)])
    inner = rim*(bore*.5/np.linalg.norm(rim, axis=1))[:, None]
    return _band(rim, inner, depth)


def _stairs(count=6, width=1., rise=.16, run=.28):
    positive(width=width, rise=rise, run=run)
    if type(count) is not int or not 1 <= count <= 128:
        raise ValueError('台阶数为 1 到 128')
    profile = [(0., 0.)]
    for i in range(count):
        profile.extend([(i*run, (i+1)*rise), ((i+1)*run, (i+1)*rise)])
    profile.append((count*run, 0))
    return profiles.loft_sections([[(x, y, z) for y, z in reversed(profile)]
                                   for x in (-width/2, width/2)])


def _panel(points_2d, depth=.1):
    positive(depth=depth)
    p = points(points_2d, '板件轮廓', 3, 2)
    count(len(p), 3, 2048)
    return profiles.loft_sections([np.column_stack((p, np.full(len(p), z))) for z in (0, depth)])


def _sweep(profile, path, cap=True, **options):
    p = points(profile, '截面', 3, 2)
    v = points(path, '路径', 2)
    count(len(p)*len(v), 6, 50000, '扫掠总点数')
    if np.any(np.linalg.norm(np.diff(v, axis=0), axis=1) < 1e-7):
        raise ValueError('路径有重合点')
    if np.any(np.linalg.norm(v[2:]-v[:-2], axis=1) < 1e-7):
        raise ValueError('路径有原路折回的尖点')
    if options:
        from .skin import sweep
        return sweep(p, v, cap, **options)
    return profiles.sweep_profile_along_path(p, v, cap_ends=cap)


def _tube(path, radius=.05, segments=12, cap=True, **options):
    positive(radius=radius)
    a = np.arange(count(segments, 3, 256))*2*np.pi/segments
    return _sweep(radius*np.column_stack((np.cos(a), np.sin(a))), path, cap, **options)


def _brace(start, end, width=.1, depth=.1):
    positive(width=width, depth=depth)
    return _sweep(np.array([[-1,-1], [1,-1], [1,1], [-1,1]])*[width/2, depth/2],
                  [start, end])


def _loft(sections, cap=True, **options):
    if not options and len(sections)>=2 and len(set(map(len,sections)))==1:
        a = numeric(sections, '截面组')
        if a.ndim != 3 or a.shape[-1] != 3 or a.size > 150000:
            raise ValueError('放样需要三维闭合截面，总点数最多 50000')
        return profiles.loft_sections(a, cap_ends=cap)
    from .skin import loft
    return loft(sections, cap, **options)


def _lathe(profile, segments=24, angle=360, cap=True):
    p = points(profile, '半径和高度', 2, 2)
    count(segments, 3, 256)
    count((segments+1)*len(p), 6, 50000, '车削总点数')
    positive(angle=angle)
    if (angle > 360 or np.any(p[:, 0] < 0) or np.any(p[1:-1, 0] <= 0)
            or not np.any(p[:, 0] > 0)):
        raise ValueError('车削角度不超过 360°，半径只允许端点为零')
    v, f = profiles.lathe_profile(p, segments=segments, angle_deg=angle, cap_ends=cap)
    # 在轴心处每圈共用一个点，退化四边形收成三角形。
    remap={i:i for i in range(len(v))}
    if np.any(p[:, 0] == 0):
        keep = [i for i in range(len(v)) if i < len(p) or p[i % len(p), 0] != 0]
        remap = {orig: i for i, orig in enumerate(keep)}
        v, f = v[keep], [list(dict.fromkeys(remap.get(i, i % len(p)) for i in face)) for face in f]
    if cap and abs(angle-360.)>=1.e-4:
        # 端面、径向切面共用轴点，不把扇形首尾两条半径误连成弦。
        n=len(p)
        ring=lambda i:[remap.get(i*n+j,j) for j in range(n)]
        vert=v.tolist()
        def pole(j):
            if p[j,0]==0:return ring(0)[j]
            vert.append([0.,0.,float(p[j,1])])
            return len(vert)-1
        low,high=pole(0),pole(n-1)
        if abs(p[-1,1]-p[0,1])<1.e-9:
            raise ValueError('轮廓首尾同高，径向封口会重叠。请调整轮廓或关闭封口')
        for i in range(segments):
            u,w=ring(i),ring(i+1)
            if p[0,0]:f.append([low,w[0],u[0]])
            if p[-1,0]:f.append([high,u[-1],w[-1]])
        for idx in (0,segments):
            face=list(dict.fromkeys([low,*ring(idx),high]))
            if idx:face.reverse()
            for _ in face:
                a,b,c=(np.asarray(vert[j]) for j in face[:3])
                if np.linalg.norm(np.cross(b-a,c-a))>1e-12:break
                face=face[1:]+face[:1]
            f.append(face)
        v=np.asarray(vert)
    return v, f


_FORMS = dict(arch=_arch, gear=_gear, brace=_brace, stairs=_stairs, panel=_panel,
              sweep=_sweep, tube=_tube, loft=_loft, lathe=_lathe)


def _closed_surface(faces):
    # 每条边须由恰好两个反向面共用。开口网格的伪体积会随平移而变号。
    edges=set()
    for face in faces:
        for i,j in zip(face,face[1:]+face[:1]):
            if i==j or (i,j) in edges:
                return False
            edges.add((i,j))
    return all((j,i) in edges for i,j in edges)


def mesh(kind, color='#D8D0BD', **params):
    from ..modeling import structure
    if (kind not in _FORMS and kind not in structure.LABELS) or not isinstance(color, str) or not re.fullmatch(r'#[0-9a-fA-F]{6}', color):
        raise ValueError('检查造型类型和 #RRGGBB 颜色')
    if 'cap' in params and type(params['cap']) is not bool:
        raise ValueError('cap 必须是真或假')
    if kind == 'panel' and 'points' in params and 'points_2d' not in params:
        params['points_2d'] = params.pop('points')
    info={}
    paint=None
    try:
        if 'corners' in params or 'path_corners' in params:
            from .corners import process
            process(kind,params)
        if kind=='joint' and params.get('joiner')=='dovetail':
            from .joiners import dovetail
            params.pop('joiner')
            v,f,info=dovetail(**params)
        elif kind=='joint' and 'assembly' in params:
            from .assembly import build
            v,f,info,paint=build(base=color,**params)
        elif kind=='panel' and 'fill' in params:
            from .fills import build
            v,f,info,paint=build(base=color,**params)
        elif kind in structure.LABELS:
            v,f,info=structure.build(kind,**params)
            if kind=='survey':paint=info.pop('survey_colors',None)
        else:
            if kind=='gear' and 'mate_teeth' in params:
                args={k:params.pop(k) for k in ('mate_teeth','profile_shift2','internal_ring','backlash') if k in params}
                info=structure.gear_info(params.get('teeth',18),params.get('module',.1),params.get('pressure',20),
                        helical_deg=params.get('helical_deg',0),profile_shift1=params.get('profile_shift1',0),**args)
            if kind=='gear' and any(k in params for k in ('helical_deg','profile_shift1','helical_steps','herringbone')):
                from . import gear
                args = dict(teeth=18,module=.1,bore=.4,depth=.15,pressure=20,quality='standard')
                args.update(params)
                count(args['teeth'],17,32,'齿数')
                positive(**{k:args[k] for k in ('module','bore','depth','pressure')})
                if not 18<=args['pressure']<=23 or args['quality'] not in ('standard','fine'):
                    raise ValueError('压力角需在 18° 到 23°，精度用 standard 或 fine')
                v,f,details=gear.build(**args)
                info.update(details)
                label='人字齿' if info['herringbone'] else '斜齿' if info['helical_deg'] else '直齿'
                info['summary']=f"{label}单轮 · 螺旋角 {info['helical_deg']:g}° · 变位 {info['profile_shift1']:g}"
                if 'center_distance' in info:
                    info['summary']+=f" · 配对轴距 {info['center_distance']:g} 米"
            else:
                v, f = _FORMS[kind](**params)
    except (TypeError,KeyError,ArithmeticError) as e:
        raise ValueError(f'{kind} 参数有误 {e}') from e
    v = points(v)
    f = [list(face) for face in f]
    a = v[[face[0] for face in f]]
    b = v[[face[1] for face in f]]
    c = v[[face[2] for face in f]]
    # 以有向体积确定闭合体整体朝向，允许使用顺时针轮廓。
    if _closed_surface(f):
        tri = np.asarray([(face[0], j, k) for face in f for j,k in zip(face[1:], face[2:])])
        x, y, z = (v[tri[:, i]]-v[0] for i in range(3))
        if (x*np.cross(y, z)).sum() < 0:
            f = [face[::-1] for face in f]
    if (np.linalg.norm(np.cross(b-a, c-a), axis=1) < 1e-12).any():
        raise ValueError('退化面，请检查轮廓顺序、重复点和零厚度')
    result=dict(vertices=v.tolist(), faces=f, colors=paint or [color]*len(f))
    if info:result['construction']=info
    return result


def _align(axis):
    if isinstance(axis,str):
        if axis.upper() not in ('X','Y','Z'):raise ValueError('轴向请用 X、Y、Z 或非零三维向量')
        axis=np.eye(3)['XYZ'.index(axis.upper())]
    z = numeric(axis, '旋转轴', (3,))
    if np.linalg.norm(z) < 1e-8:
        raise ValueError('轴向不能为零')
    z = z / np.linalg.norm(z)
    ref = [1, 0, 0] if abs(z[0]) < .95 else [0, 1, 0]
    y = np.cross(z, ref)
    y /= np.linalg.norm(y)
    return np.column_stack([np.cross(y, z), y, z])


def footprint(box,position,rotation,scale):
    a,b=box
    return dict(center=np.asarray(position)+rotation@((a+b)*.5*scale),axes=rotation,
                size=np.maximum(1e-6,(b-a)*np.abs(scale)))


def arrange(kind, *, origin=(0, 0, 0), skip=(), overrides=None, avoid=(), clearance=0.,
            gaps=(), axis=None, bounds=None, base_rotation=(0,0,0), base_scale=(1,1,1),
            avoid_each=False, _obstacles=(), _skipped=None, **params):
    """返回世界坐标和 XYZ 欧拉角（度）。avoid 为 [minXYZ,maxXYZ] 列表，gaps 为路径弧长米区间。"""
    o = numeric(origin, '起点', (3,))
    for key, value in params.items():
        if key in ('count', 'nx', 'ny', 'nz'):
            count(value)
        elif key in ('centered', 'align_radial', 'endpoint'):
            if type(value) is not bool:
                raise ValueError(key+' 需要真或假')
        elif key in ('step', 'up_hint', 'center', 'point'):
            numeric(value, key, (3,))
        elif key != 'points':
            numeric(value, key, ())
    basis = np.eye(3)
    length = 0.
    if kind == 'line':
        rows = arrays.linear_array(origin=o, **params)
    elif kind == 'grid':
        count(params.get('nx', 1)*params.get('ny', 1)*params.get('nz', 1))
        rows = arrays.grid_array(origin=o, **params)
    elif kind in ('sphere', 'arc'):
        basis = _align(axis) if axis is not None else basis
        o = numeric(params.pop('center', o), '圆心', (3,))
        rows = (arrays.sphere_array if kind == 'sphere' else arrays.arc_array)(**params)
    elif kind == 'path':
        v = points(params.pop('points'), '路径', 2)
        lengths = np.linalg.norm(np.diff(v, axis=0), axis=1)
        if len(v) > 50000 or np.any(lengths < 1e-7):
            raise ValueError('检查路径长度，去掉重合点')
        length = float(lengths.sum())
        directions=np.diff(v,axis=0)/lengths[:,None]
        cumulative=np.r_[0.,np.cumsum(lengths[:-1])]
        if 'count' not in params:
            positive(spacing=params.get('spacing'))
            count(max(2, round(length/params['spacing'])+1))
        rows = arrays.sample_curve_3d_array(v+o, **params)
    elif kind == 'mirror':
        normal=_align('X' if axis is None else axis)[:,2]
        i=int(np.argmax(np.abs(normal)))
        p = numeric(params.pop('point', (0, 0, 0)), '原位置', (3,)).copy()
        if params:
            raise ValueError('镜像仅接收 origin、axis、point')
        reflection=np.eye(3)-2*np.outer(normal,normal)
        p=o+reflection@(p-o)
        scale = [1., 1., 1.]
        scale[i] = -1.
        # 反射拆成正旋转和局部单轴负缩放，保留下方原件旋转与手调的合成顺序。
        rows = [dict(index=0, location=p, rotation_euler=blender_matrix_to_euler(reflection@np.diag(scale)), scale=scale)]
    else:
        raise ValueError('仅支持 line、grid、arc、path、sphere、mirror')
    excluded = set(skip)
    manual = {int(k): item for k, item in (overrides or {}).items()}
    if any(type(i) is not int or not 0 <= i < len(rows) for i in excluded | set(manual)):
        raise ValueError('跳过或手调的序号不在阵列里')
    boxes = numeric(avoid, '避让盒').reshape(-1, 2, 3)
    spans = numeric(gaps, '留空段').reshape(-1, 2)
    if len(boxes) > 4096 or len(spans) > 4096 or np.any(boxes[:, 0] > boxes[:, 1]):
        raise ValueError('避让盒或留空段范围无效')
    if np.any(spans[:, 0] > spans[:, 1]) or (len(spans) and kind != 'path'):
        raise ValueError('沿路留空需要按起点到终点的弧长米数指定')
    clearance = float(numeric(clearance, '避让半径', ()))
    if clearance < 0:
        raise ValueError('避让半径不能为负')
    from ..spatial.bearing import obb_overlap
    obstacles=list(_obstacles)
    if type(avoid_each)!=bool:raise ValueError('逐件避让需要真或假')
    if bounds is not None:
        bounds=numeric(bounds,'原件范围',(2,3))
        if np.any(bounds[0]>bounds[1]):raise ValueError('原件范围相反')
        base=blender_euler_to_matrix(np.radians(numeric(base_rotation,'原件旋转',(3,))))
        initial=numeric(base_scale,'原件缩放',(3,))
        for j,(a,b) in enumerate(boxes):
            obstacles.append(('避让盒 '+str(j),footprint((a,b),np.zeros(3),np.eye(3),np.ones(3))))
    out = []
    for row in rows:
        i = row['index']
        if i in excluded:
            continue
        loc = row['location']
        rot = row['rotation_euler']
        if kind in ('arc', 'sphere'):
            loc = o + basis @ loc
            rot = blender_matrix_to_euler(basis @ blender_euler_to_matrix(rot))
        item = dict(location=loc, rotation=np.degrees(rot), scale=row.get('scale', [1., 1., 1.]))
        if i in manual:
            if set(manual[i]) - item.keys():
                raise ValueError('手调只支持 location、rotation、scale')
            item.update(manual[i])
        item = {key: numeric(val, key, (3,)).tolist() for key, val in item.items()}
        if 0 in item['scale']:
            raise ValueError('手调缩放不能为零')
        pos = np.array(item['location'])
        d = row.get('factor', 0)*length
        if len(spans):
            tangent=np.asarray(row['tangent'])
            if i in manual and 'location' in manual[i]:
                # 在整条折线上找距新位置最近的投影，交叉或折返时用原弧长消歧。
                offset=pos-(v[:-1]+o)
                along=np.clip(np.einsum('ij,ij->i',offset,directions),0.,lengths)
                distance=np.linalg.norm(offset-along[:,None]*directions,axis=1)
                nearest=np.flatnonzero(distance<=distance.min()+1.e-9)
                arc=cumulative+along
                j=nearest[np.argmin(abs(arc[nearest]-d))]
                tangent=directions[j]
                d=float(arc[j])
        start=end=d
        reason=None
        if bounds is not None:
            rotation=blender_euler_to_matrix(np.radians(item['rotation']))
            if kind=='mirror':
                flip=np.diag(row['scale'])
                rotation=rotation@flip@base@flip
            else:rotation=rotation@base
            scale=np.asarray(item['scale'])*initial
            item.update(rotation=np.degrees(blender_matrix_to_euler(rotation)).tolist(),scale=scale.tolist())
            box=footprint(bounds,pos,rotation,scale)
            if len(spans):
                radius=float(abs(tangent@rotation)@box['size']*.5)
                s=d+float(tangent@(box['center']-pos))
                start,end=s-radius,s+radius
            inflated=dict(box,size=box['size']+2*clearance)
            for label,target in obstacles:
                if obb_overlap(inflated,target,eps=1e-8):
                    reason=label
                    break
        elif np.any(((pos >= boxes[:, 0]-clearance) & (pos <= boxes[:, 1]+clearance)).all(axis=1)):
            reason='避让盒'
        if np.any((spans[:, 0]-clearance <= end) & (start <= spans[:, 1]+clearance)):reason='沿路留空'
        if reason is not None:
            if _skipped is not None:_skipped.append(dict(index=i,reason=reason))
            continue
        if bounds is not None and avoid_each:obstacles.append(('阵列 '+str(i),box))
        out.append(dict(index=i, **item))
    return out
