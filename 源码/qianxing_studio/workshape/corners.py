"""逐角处理二维轮廓或三维路径。由 BOSL2 rounding.scad 390–542 的
round_corners、_bezcorner、_chamfcorner、_circlecorner 适配。许可见 BOSL2-BSD.txt。
"""
import math

import numpy as np


def _values(raw, n, closed, label):
    from .forms import numeric
    value = numeric(raw, label)
    if not value.ndim:
        value = np.full(n, value.item())
    if not closed and value.shape == (n-2,):
        value = np.r_[0., value, 0.]
    if value.shape != (n,) or np.any(value < 0):
        raise ValueError(f'{label} 需要非负数或按顶点给值，当前共 {n} 点')
    return value


def round_path(path, *, closed=True, method='circle', cut=None, radius=None, width=None,
               joint=None, k=None, segments=8):
    from .forms import points, count
    where = [name for name, value in (('radius',radius),('cut',cut),('joint',joint),('width',width))
             if value is not None]
    if len(where)!=1:
        raise ValueError('圆角度量只选一项 radius、cut、joint 或 width')
    if (method not in ('circle','chamfer','smooth') or (k is not None and method!='smooth') or
            (radius is not None and method!='circle') or (width is not None and method!='chamfer')):
        raise ValueError('radius 适用于 circle，width 适用于 chamfer，k 适用于 smooth')
    count(segments,2,256,'圆角分段')
    if not isinstance(path,(tuple,list,np.ndarray)) or len(path)<3 or len(path[0]) not in (2,3):
        raise ValueError('过渡需要至少三个二维或三维点')
    p = points(path,'过渡轮廓',3,len(path[0]))
    n = len(p)
    size = _values(dict(radius=radius,joint=joint,width=width,cut=cut)[where[0]],n,closed,'切角尺寸')
    bend = _values(.5 if k is None else k,n,closed,'曲率系数 k')
    if np.any(bend>1):
        raise ValueError('曲率系数 k 在 0 到 1 之间')
    if not closed:
        size = size.copy()
        size[[0,-1]] = 0
    delta = np.roll(p,-1,axis=0)-p
    length = np.linalg.norm(delta,axis=1)
    spans = n if closed else n-1
    if np.any(length[:spans]<1.e-8):
        raise ValueError('切角路径含重复相邻点')
    forward = delta/np.maximum(1.e-12,length[:,None])
    backward = -np.roll(forward,1,axis=0)
    half = .5*np.arccos(np.clip(np.sum(forward*backward,axis=1),-1,1))
    joint_dist = np.zeros(n)
    radii = np.zeros(n)
    for i in np.flatnonzero(size):
        angle = half[i]
        if angle<1.e-7:
            raise ValueError(f'第 {i} 角原路折回，无法过渡')
        if math.pi/2-angle<1.e-7:
            if cut is not None:
                raise ValueError(f'第 {i} 角是直线，不能指定切深')
            continue
        if joint is not None:
            joint_dist[i] = size[i]
            radii[i] = size[i]*math.tan(angle)
        elif method=='circle':
            r = size[i] if radius is not None else size[i]/(1/math.sin(angle)-1)
            joint_dist[i] = r/math.tan(angle)
            radii[i] = r
        elif method=='smooth':
            joint_dist[i] = 8*size[i]/(math.cos(angle)*(1+4*bend[i]))
        else:
            joint_dist[i] = size[i]/(2*math.sin(angle) if width is not None else math.cos(angle))
    used = joint_dist+np.roll(joint_dist,-1)
    excess = np.flatnonzero(used[:spans]>length[:spans]+1.e-9)
    if len(excess):
        i = int(excess[0])
        raise ValueError(f'相邻两角 {i}、{(i+1)%n} 占用 {used[i]:g} 米，超过边长 {length[i]:g} 米')
    count(n+int(np.count_nonzero(joint_dist))*(1 if method=='chamfer' else segments),
          3,50000,'过渡后的点数')
    t = np.linspace(0,1,segments+1)[:,None]
    out = []
    for i,point in enumerate(p):
        d = joint_dist[i]
        a,b = backward[i],forward[i]
        if not d:
            row = [point]
        elif method=='chamfer':
            row = [point+d*a,point+d*b]
        elif method=='smooth':
            # 控制点沿相邻直边分布，曲线上端和直线的切向、曲率均连续。
            row = point+d*((1-t)**4*a + 4*(1-t)**3*t*bend[i]*a +
                           4*(1-t)*t**3*bend[i]*b + t**4*b)
        else:
            center = point + (a+b)*radii[i]/math.sin(2*half[i])
            angle = math.pi-2*half[i]
            row = center+np.cos(t*angle)*(point+d*a-center)-np.sin(t*angle)*radii[i]*a
        for v in row:
            if not out or np.linalg.norm(v-out[-1])>1.e-8:
                out.append(v)
    if closed and len(out)>1 and np.linalg.norm(out[0]-out[-1])<=1.e-8:
        out.pop()
    if len(out)<3:
        raise ValueError('切角已耗尽轮廓')
    return np.asarray(out)


def process(kind,params):
    """在计算实物之前裁切拐角。原始参数由上层保存，可反复改动。"""
    if 'corners' in params:
        name = {'panel':'points_2d','shell':'points','sweep':'profile','lathe':'profile'}.get(kind)
        settings = params.pop('corners')
        if not isinstance(settings,dict):
            raise ValueError('corners 需要逐角参数')
        if kind=='loft':
            params['sections'] = [round_path(r,**settings) for r in params['sections']]
        elif name and name in params:
            params[name] = round_path(params[name],closed=kind!='lathe',**settings)
        else:
            raise ValueError('corners 需要板件、围板、扫描、车削或放样轮廓')
    if 'path_corners' in params:
        if kind not in ('tube','sweep'):
            raise ValueError('路径过渡仅用于圆管和扫描')
        settings = params.pop('path_corners')
        params['path'] = round_path(params['path'],closed=params.get('closed',False),**settings)

