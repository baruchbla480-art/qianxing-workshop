"""Parametric surface operations: lathe (revolution), loft/skin, sweep.

Provenance & License:
- Lathe concept adapted from Sverchok lathe.py (GPL-3.0, commit via upstream reference).
- Loft/skin concept adapted from BOSL2 skin.scad (BSD-2-Clause, commit e3d33174a).
- 调整扫掠截面，保证纵向与正面方向一致。
"""
from __future__ import annotations

import math
from math import pi, tan, atan, atan2, cos, sin, sqrt, radians

import numpy as np


def lathe_profile(
    profile_rz: list[tuple[float, float]],
    *,
    segments: int = 24,
    angle_deg: float = 360.0,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Revolve a 2D (radius, z) profile around the Z axis (Sverchok lathe principle)."""
    if len(profile_rz) < 2 or segments < 3:
        raise ValueError("lathe_profile requires >=2 profile points and >=3 segments")
    closed_rev = abs(angle_deg - 360.0) < 1e-4
    ring_count = segments if closed_rev else segments + 1
    angles = np.linspace(0.0, math.radians(angle_deg), ring_count, endpoint=not closed_rev)

    verts: list[list[float]] = []
    for ang in angles:
        ca, sa = math.cos(float(ang)), math.sin(float(ang))
        for r, z in profile_rz:
            verts.append([float(r) * ca, float(r) * sa, float(z)])

    n_prof = len(profile_rz)
    faces: list[tuple[int, ...]] = []
    step_rings = segments if closed_rev else segments
    for s in range(step_rings):
        s_next = (s + 1) % ring_count
        base0 = s * n_prof
        base1 = s_next * n_prof
        for k in range(n_prof - 1):
            faces.append((base0 + k, base1 + k, base1 + k + 1, base0 + k + 1))

    if cap_ends and closed_rev:
        if abs(profile_rz[0][0]) > 1e-6:
            faces.append(tuple(s * n_prof for s in range(ring_count - 1, -1, -1)))
        if abs(profile_rz[-1][0]) > 1e-6:
            faces.append(tuple(s * n_prof + (n_prof - 1) for s in range(ring_count)))
    return np.array(verts, dtype=np.float64), faces


def loft_sections(
    sections: list[list[tuple[float, float, float]]],
    *,
    closed_profile: bool = True,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Loft/skin across N ordered 3D cross-section rings with equal vertex counts (BOSL2 skin principle)."""
    if len(sections) < 2:
        raise ValueError("loft_sections requires at least 2 cross-sections")
    m = len(sections[0])
    if m < 3 or any(len(sec) != m for sec in sections):
        raise ValueError("All loft sections must have the same vertex count (>=3)")

    verts = np.vstack([np.asarray(sec, dtype=np.float64) for sec in sections])
    faces: list[tuple[int, ...]] = []
    edge_count = m if closed_profile else m - 1
    for si in range(len(sections) - 1):
        b0 = si * m
        b1 = (si + 1) * m
        for j in range(edge_count):
            jn = (j + 1) % m
            faces.append((b0 + j, b0 + jn, b1 + jn, b1 + j))

    if cap_ends and closed_profile:
        faces.append(tuple(range(m - 1, -1, -1)))
        last = (len(sections) - 1) * m
        faces.append(tuple(last + j for j in range(m)))
    return verts, faces


def sweep_profile_along_path(
    profile_2d: list[tuple[float, float]],
    path_3d: list[tuple[float, float, float]],
    *,
    cap_ends: bool = True,
) -> tuple[np.ndarray, list[tuple[int, ...]]]:
    """Sweep a 2D closed profile along a 3D path using parallel-transport frames."""
    pts = np.asarray(path_3d, dtype=np.float64)
    if len(pts) < 2 or len(profile_2d) < 3:
        raise ValueError("sweep requires >=2 path points and >=3 profile points")

    sections: list[list[tuple[float, float, float]]] = []
    prev_up = np.array([0.0, 0.0, 1.0], dtype=np.float64)
    for i in range(len(pts)):
        if i == 0:
            t = pts[1] - pts[0]
        elif i == len(pts) - 1:
            t = pts[-1] - pts[-2]
        else:
            t = pts[i + 1] - pts[i - 1]
        t /= max(1e-12, float(np.linalg.norm(t)))
        up = prev_up - np.dot(prev_up, t) * t
        if float(np.linalg.norm(up)) < 1e-6:
            alt = np.array([1.0, 0.0, 0.0]) if abs(t[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
            up = alt - np.dot(alt, t) * t
        up /= np.linalg.norm(up)
        prev_up = up
        right = np.cross(up, t)
        right /= np.linalg.norm(right)
        sec = [tuple(float(c) for c in (pts[i] + right * px + up * py)) for px, py in profile_2d]
        sections.append(sec)
    return loft_sections(sections, closed_profile=True, cap_ends=cap_ends)


# 取自本项目 harbor/forms/arch.py，许可见 BuildingTools-MIT.txt。
def arc_samples(span,height,cuts,style='sphere'):
    """MIT, Copyright (c) 2019 Ian Karanja. Adapted from util_mesh.arc_edge.
    去 BMesh。端点直接赋值，保留 cuts + 1 条弦的语义。"""
    n=cuts+1
    if style not in ('sphere','sine'):raise ValueError('只支持 sphere 和 sine')
    pts=[]
    for i in range(n+1):
        theta=pi*i/n
        x=(-span*cos(theta)/2 if style=='sphere' else span*(i/n-.5))
        pts.append((x,height*sin(theta) if i not in (0,n) else 0.))
    return np.array(pts)

def offset(curve,rim):
    """相邻弦的平行线相交。首尾以前后两根竖框延伸线封口。"""
    t=np.diff(np.vstack([curve[0]-[0.,1.],curve,curve[-1]-[0.,1.]]),axis=0)
    t/=np.linalg.norm(t,axis=1)[:,None]
    n=np.column_stack([t[:,1],-t[:,0]])
    return curve + rim*(n[:-1]+n[1:])/(1+(n[:-1]*n[1:]).sum(axis=1)[:,None])

# 取自本项目 harbor/forms/gear.py，参考 cq_gears e73874cf，许可见 CQ-Gears-Apache-2.0.txt。
def _need(test, msg):
    if not test:
        raise ValueError(msg)


def tooth_profile(p):
    """一个外齿在局部中面中的分段截面 (半宽, 轴心到此层高度)。
    先算谷底圆心和扫角，再用展开量 t 求渐开线，保留分度圆采样。
    """
    n,m=p['teeth'],p['module']
    h=pi/n
    a=radians(p['pressure'])
    rp=n*.5*m
    rb=rp*cos(a)
    rd=rp-1.25*m
    ra=rp+m
    f=h/2+tan(a)-a
    dx=rb*sin(h-f)
    dy=rb*cos(h-f)-rd
    _need(dx>0 and dy>m*.006, '该压力角与齿数组合超出圆谷配方，需降低压力角或减少齿数')
    rho=.5*(dx*dx/dy+dy)
    sweep=atan2(dx,rho-dy)
    fine=p['quality']=='fine'
    # 保证不同压力角、不同齿数时，圆谷局部也满足误差界。
    steps = 2
    while rho*(1-cos(.5*sweep/steps))>m*(.018 if fine else .054):
        steps += 1
    samples=[]
    for i in range(steps+1):
        t=sweep*i/steps
        y=rd+rho*(1-cos(t))
        x=rho*sin(t)
        samples.append((y*sin(h)-x*cos(h),y*cos(h)+x*sin(h)))
    pitch_t=tan(a)
    end_t=sqrt((ra/rb)**2-1)
    for start,end,count in ((0.,pitch_t,2 if fine else 1),(pitch_t,end_t,2 if fine else 1)):
        for j in range(1,count+1):
            t=start+(end-start)*j/count
            r=rb*sqrt(1+t*t)
            ang=f-(t-atan(t))
            samples.append((r*sin(ang),r*cos(ang)))
    _need(all(min(u)>0 and v[1]>u[1]+1e-6 for u,v in zip(samples,samples[1:]))
          and samples[-1][0]>.05*m, '当前角度产生退化齿面或尖角，请调整齿数、压力角')
    return samples
