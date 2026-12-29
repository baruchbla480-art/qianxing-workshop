# 2026-12-26 主对话从拱窗等厚真孔·石券步桥接入。使用项目内构件和独立实物核对。
"""米制直角厚板。锚点约定来自项目 stage4_native.contact.prism_matrix。
前四个向量量均在 Blender 右手 Z-up 世界系。"""
import numpy as np

V = [[x, y, z] for x in (-.05, .05) for y, z in ((0., 0.), (-2.7, 0.), (0., 1.3))]
F = [[0, 1, 2], [3, 5, 4], [0, 3, 4], [0, 4, 1], [1, 4, 5], [1, 5, 2], [2, 5, 3], [2, 3, 0]]


def right(kit, key, origin, u, v, thick, color, **kwargs):
    """两直角边向量 u、v 均由中面直角点 origin 发出，thick 为总厚。"""
    p, a, b = np.asarray([origin, u, v], float)
    na, nb = np.linalg.norm(a), np.linalg.norm(b)
    if not np.isfinite([*a, *b, *p, thick]).all() or min(na, nb, thick) <= 1e-7:
        raise ValueError('退化或非有限厚板 '+key)
    if abs(a@b) > 1e-7 * na * nb:
        raise ValueError('需要直角 '+key)
    m = np.eye(4)
    m[:3, 0] = np.cross(b/nb, a/na) * (thick/.1)
    m[:3, 1], m[:3, 2], m[:3, 3] = -a/2.7, b/1.3, p
    row = kit.mesh(key, (0,0,0), (V, F), color, **kwargs)
    row['m'] = m.ravel().tolist()
    row['native_prism'] = row['m'][:]
    return row


def tri(kit, key, a, b, c, thick, color, **kwargs):
    """任意三角形厚板。直角一件，斜角沿最长边作高，最多两件。返回行列表。"""
    pts = np.array([a,b,c], float)
    i = np.linalg.norm(np.roll(pts, -1, axis=0)-pts, axis=1).argmax()
    a,b,c = np.roll(pts, -i, axis=0)
    if np.linalg.norm(np.cross(a-c,b-c)) < 1e-11:
        raise ValueError('三点共线 '+key)
    if abs((a-c)@(b-c)) <= 1e-8*np.linalg.norm(a-c)*np.linalg.norm(b-c):
        return [right(kit, key, c, a-c, b-c, thick, color, **kwargs)]
    f = a + (b-a)*(((c-a)@(b-a))/((b-a)@(b-a)))
    return [right(kit, key+'.'+str(j), f, x-f, c-f, thick, color, **kwargs)
            for j,x in enumerate((a,b))]
