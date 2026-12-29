"""渊星 1.2.7 本店挂件和三角板的原枢轴与定位，Blender XYZ 米制。

来源为 load_asset 的实际网格。只取离顶面 0.2 毫米内的独立顶点，
排除网格法线和 UV 接缝生成的重复点。测试会从来源重量并比对。
"""
import math


HANGING_TIPS = {
    20002641: (.007798, -.009532, 2.1041200),
    20002525: (0., 0., 1.3163104),
    20001093: (-.002721, .001759, 0.),
}


def pin_hanging(code, anchor_xyz, scale, angle_z):
    """使实际吊绳顶端对准挂点。支持 XYZ 非等比正缩放，绕 Z 角度用弧度。"""
    try:
        tip = HANGING_TIPS[code]
    except KeyError as exc:
        raise ValueError(f'未实测此原生件的吊绳顶端 {code}') from exc
    if isinstance(scale, (float, int)):
        scale = (scale,) * 3
    x, y, z = anchor_xyz
    if (len(scale) != 3 or any(type(v) is bool or not math.isfinite(v) or v <= 0 for v in scale)
            or any(type(v) is bool or not math.isfinite(v) for v in (x, y, z, angle_z))):
        raise ValueError('挂点与角度必须有限，缩放需是正值')
    u, v, w = (offset*s for offset, s in zip(tip, scale))
    c, s = math.cos(angle_z), math.sin(angle_z)
    return x-c*u+s*v, y-s*u-c*v, z-w


def prism_matrix(origin_xyz, base_vector, rise_vector, thickness):
    """给 20001925 生成 4×4 Blender 变换。直角点位于厚度中面。

    base_vector、rise_vector 分别是直角点至另两角的垂直向量。
    局部 −Y 长 2.7，+Z 高 1.3，两面在 X=±0.05。厚度轴随底和高翻转，
    保持右手坐标与正缩放。超过舍入误差的斜切不能用这个原生件。
    """
    import numpy as np
    vectors = np.asarray([origin_xyz, base_vector, rise_vector])
    if (vectors.shape != (3,3) or vectors.dtype.kind not in 'iuf'
            or not np.isfinite(vectors).all() or np.ndim(thickness) != 0
            or np.asarray(thickness).dtype.kind not in 'iuf'
            or not math.isfinite(thickness) or thickness <= 0):
        raise ValueError('三角板需要有限的三维坐标和正厚度')
    origin, base, rise = vectors.astype(float)
    run, height = math.hypot(*base), math.hypot(*rise)
    if min(run,height) <= 0 or not math.isfinite(max(run, height, thickness/.1)):
        raise ValueError('三角板底边、高和厚度的缩放必须为正且有限')
    b, h = base/run, rise/height
    if abs(b@h) > 1e-6:
        raise ValueError('底边与高不垂直，不能由 20001925 的旋转和正缩放得到')
    normal = np.cross(h, b)
    normal /= math.hypot(*normal)
    matrix = np.eye(4)
    matrix[:3,0] = normal*(thickness/.1)
    matrix[:3,1] = -base/2.7
    matrix[:3,2] = np.cross(b, normal)*(height/1.3)
    matrix[:3,3] = origin
    return matrix
