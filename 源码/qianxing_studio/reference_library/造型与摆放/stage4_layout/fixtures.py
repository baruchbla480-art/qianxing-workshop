"""可重建的空间试件。每块有独立身份、旋转基向量、实尺和明确的支撑用途。"""
from __future__ import annotations

import math
import numpy as np

from .clearance import box_mesh
from .placement import _vector, _positive

COLOURS = {
    "teal": "286760", "lagoon": "557F85", "blue": "325666", "red": "A74D35",
    "gold": "E7AA53", "wood": "915C3F", "walnut": "563C36", "oak": "CD8D53",
    "plank": "E3B079", "cream": "F2E5C9", "salt": "F4EDDC", "slate": "546066",
    "lime": "B6CBAC", "stone": "B2B8AC", "sea": "4F9FA6", "amber": "FBD674",
    "accent": "F16943", "dark": "38444A", "sky": "B7D5C8", "ivory": "EEEAD9",
}


class Fixture:
    """在相同世界系中组装几组可独立改动的试验件。yaw 为绕 Z 的弧度。"""
    def __init__(self):
        self.parts = {}

    def box(self, key, center, size, colour, *, yaw=0., axes=None, walk=False, solid=True,
            camera=True, role="", locks=(), link=None):
        if key in self.parts or not key:
            raise ValueError(f"部位编号重复或为空 {key}")
        pos = _vector(center, 3)
        dims = [_positive(a) for a in _vector(size, 3)]
        if axes is None:
            c, s = math.cos(yaw), math.sin(yaw)
            axes = ((c,s,0.),(-s,c,0.),(0.,0.,1.))
        axis = np.asarray(axes)
        if not np.allclose(axis @ axis.T, np.eye(3), atol=1e-7) or np.linalg.det(axis) < .999999:
            raise ValueError(f"试件 {key} 坐标轴无效")
        self.parts[key] = {"id": key, "center": list(pos), "size": dims, "axes": axis.tolist(),
                           "colour": COLOURS[colour], "walk": walk, "solid": solid,
                           "camera": camera, "role": role or key.split("/")[1],
                           "locks": list(locks), "link": link}
        return self.parts[key]

    def beam(self, key, a, b, width, height, colour, *, align_top=False, **options):
        """梁沿两点放置。align_top 时以顶面的两个边中点为连接点。"""
        p, q = np.asarray(a, float), np.asarray(b, float)
        dx, dy, dz = q-p
        length, horiz = _positive(math.dist(a,b)), _positive(math.hypot(dx,dy))
        x, y = (q-p)/length, np.array([-dy,dx,0.])/horiz
        z = np.cross(x,y)
        middle = (p+q)*.5 - (z*height*.5 if align_top else 0.)
        return self.box(key, middle, [length, width, height], colour,
                        axes=np.stack((x, y, z)), **options)

    def meshes(self):
        return [part_mesh(p) for p in self.parts.values()]


def part_mesh(p):
    if "measured_faces" in p:
        return {"id":p["id"], "walk":p["walk"], "solid":p["solid"], "camera":p["camera"],
                "triangles":p["measured_faces"]}
    box = box_mesh(p["id"], (0,0,0), p["size"], walk=p["walk"],
                   solid=p["solid"], camera=p["camera"])
    local = np.asarray(box["triangles"])
    if "taper" in p:
        local[local[:,:,2]>0,:2] *= p["taper"]
    box["triangles"] = local @ p["axes"] + p["center"]
    return box


def vertices(p):
    return np.asarray(part_mesh(p)["triangles"]).reshape((-1, 3))


def ends(p, *, top=False):
    x, y, z = np.asarray(p["axes"])
    center = np.asarray(p["center"])
    if top:
        center = center + z*p["size"][2]*.5
    return center-x*p["size"][0]*.5, center+x*p["size"][0]*.5


def bounds(p):
    v = vertices(p)
    return v.min(axis=0), v.max(axis=0)


def compact(report):
    """保留测量口径、最差位置和问题，整条采样数据另存。"""
    return {k:v for k,v in report.items() if k != "samples"}
