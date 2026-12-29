# 2026-12-26 主对话从机械轮真轴孔·立轴绞盘接入。使用项目内构件和独立实物核对。
"""CQ_Gears 比较尺，限于外直齿、无侧隙、标准齿高。

Derived from meadiode/cq_gears, cq_gears/spur_gear.py, SpurGear.__init__,
revision e73874cf17a25447a99b1e7c22a4d5af38560e9c.
Copyright 2021 meadiode@github
Licensed under the Apache License, Version 2.0.
See CQ-Gears-Apache-2.0.txt or http://www.apache.org/licenses/LICENSE-2.0
Provided on an AS IS basis without warranties or conditions of any kind.

2026-12-26 Codex 改动：仅移植标准齿高、零侧隙时的齿面采样计算。
去掉 CadQuery、样条、螺旋和构件装配，三点圆弧改由独立线性方程求解。
返回牙尖向上的单齿二维截面。模型生成不导入本文件。
"""
import numpy as np


def reference(module, teeth_number, pressure_angle=20., samples=20):
    # 由 CQ_Gears 的标准外直齿公式改编，单位和调用方一致。
    a0 = np.deg2rad(pressure_angle)
    d0 = module * teeth_number
    r0, ra, rd = d0 / 2., d0 / 2. + module, d0 / 2. - 1.25 * module
    rb = np.cos(a0) * r0
    r = np.linspace(max(rb, rd), ra, samples)
    a = np.arccos(np.clip(rb / r, -1., 1.))
    inv_a0 = np.tan(a0) - a0
    s0 = module * np.pi / 2.
    phi = s0 / d0 + inv_a0 - (np.tan(a) - a)
    flank = np.stack((np.sin(phi) * r, np.cos(phi) * r), axis=1)
    angle = np.linspace(phi[-1], -phi[-1], samples)
    tip = ra * np.stack((np.sin(angle), np.cos(angle)), axis=1)

    # 新写的三点圆解法，取左右两齿脚之间靠根圆一侧的半段。
    mid = np.pi / teeth_number
    pair = np.array([mid, 2 * mid - phi[0]])
    pts = np.vstack((flank[0], np.stack((np.sin(pair), np.cos(pair)), axis=1) *
                     np.array([rd, r[0]])[:, None]))
    center = np.linalg.solve(2 * (pts[1:] - pts[0]),
                             np.sum(pts[1:]**2 - pts[0]**2, axis=1))
    a, b = pts[1] - center, pts[0] - center
    u = np.arctan2(a[1], a[0])
    swing = np.arctan2(a[0] * b[1] - a[1] * b[0], a @ b)
    v = np.linspace(u, u + swing, samples)
    root = center + np.linalg.norm(a) * np.stack((np.cos(v), np.sin(v)), axis=1)
    side = np.vstack((root[:-1], flank[:-1]))
    return np.vstack((side, tip, side[::-1] * [-1., 1.]))
