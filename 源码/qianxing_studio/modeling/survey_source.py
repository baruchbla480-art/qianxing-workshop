"""Restruct 7a5ddce5 直接复用段，保留原计算。工坊组合调整导入。
src/indoor_recon/colmap.py 与 perception.py，Apache-2.0。
blender/homespatial_model/parameter_scene.py，GPL-3.0-or-later。
版权与许可见 licenses/Restruct*.txt。
"""
import io
import struct
import numpy as np
from collections import Counter
from itertools import product
from mathutils import Vector
from mathutils.geometry import delaunay_2d_cdt
from . import survey_model as sm

ContractError=ValueError

MODELS = {0: ("SIMPLE_PINHOLE", 3), 1: ("PINHOLE", 4), 2: ("SIMPLE_RADIAL", 4),
    3: ("RADIAL", 5), 4: ("OPENCV", 8), 5: ("OPENCV_FISHEYE", 8),
    6: ("FULL_OPENCV", 12), 7: ("FOV", 5), 8: ("SIMPLE_RADIAL_FISHEYE", 4),
    9: ("RADIAL_FISHEYE", 5), 10: ("THIN_PRISM_FISHEYE", 12)}


def unpack(stream, pattern):
    size = struct.calcsize("<" + pattern)
    data = stream.read(size)
    if len(data) != size:
        raise ContractError("Truncated COLMAP binary")
    return struct.unpack("<" + pattern, data)


def read_cameras(data):
    stream = io.BytesIO(data)
    cameras = {}
    for _ in range(unpack(stream, "Q")[0]):
        cid, model, w, h = unpack(stream, "iiQQ")
        if model not in MODELS:
            raise ContractError(f"Unknown COLMAP camera model ID: {model}")
        name, n = MODELS[model]
        if cid in cameras:
            raise ContractError("Duplicate COLMAP camera ID")
        cameras[cid] = {"model": name, "size": [w, h], "params": unpack(stream, "d" * n)}
    return cameras


def quaternion_matrix(q):
    q = np.asarray(q, float)
    if not np.isfinite(q).all() or abs(np.linalg.norm(q)-1) > 1e-5:
        raise ContractError("COLMAP quaternion must be unit length")
    w, x, y, z = q / np.linalg.norm(q)
    return np.array([[1-2*y*y-2*z*z, 2*x*y-2*w*z, 2*x*z+2*w*y],
        [2*x*y+2*w*z, 1-2*x*x-2*z*z, 2*y*z-2*w*x],
        [2*x*z-2*w*y, 2*y*z+2*w*x, 1-2*x*x-2*y*y]])


def read_images(data):
    stream = io.BytesIO(data)
    images = []
    for _ in range(unpack(stream, "Q")[0]):
        row = unpack(stream, "idddddddi")
        name = bytearray()
        while True:
            c = stream.read(1)
            if not c:
                raise ContractError("Truncated COLMAP image name")
            if c == b"\0":
                break
            name.extend(c)
        n = unpack(stream, "Q")[0]
        data2d = stream.read(n * 24)
        if len(data2d) != n * 24:
            raise ContractError("Truncated COLMAP observations")
        observations = np.frombuffer(data2d, dtype=[("x", "<f8"), ("y", "<f8"), ("point_id", "<i8")])
        r = quaternion_matrix(row[1:5])
        pose = np.eye(4)
        pose[:3, :3], pose[:3, 3] = r.T, -r.T @ np.array(row[5:8])
        images.append({"id": str(row[0]), "camera_id": row[8], "name": name.decode("utf-8"), "pose": pose,
            "uv": np.column_stack((observations["x"], observations["y"])), "point_ids": observations["point_id"]})
    if len({r["id"] for r in images}) != len(images):
        raise ContractError("Duplicate COLMAP image ID")
    return sorted(images, key=lambda r: int(r["id"]))


def read_points(data,colors=None):
    # 工坊保留原点附带的 RGB 列。
    stream = io.BytesIO(data)
    points = {}
    for _ in range(unpack(stream, "Q")[0]):
        row = unpack(stream, "QdddBBBd")
        if row[0] in points:raise ContractError('Duplicate COLMAP point ID')
        points[row[0]] = np.array(row[1:4])
        if colors is not None:colors[row[0]]=list(row[4:7])
        tracks = unpack(stream, "Q")[0]
        if len(stream.read(tracks * 8)) != tracks * 8:
            raise ContractError("Truncated COLMAP tracks")
    return points


def camera_parameters(camera):
    name, p = camera["model"], camera["params"]
    if name == "SIMPLE_PINHOLE":
        fx, cx, cy = p
        fy, distortion = fx, np.zeros(4)
    elif name == "PINHOLE":
        fx, fy, cx, cy = p
        distortion = np.zeros(4)
    elif name == "OPENCV":
        fx, fy, cx, cy, *distortion = p
        distortion = np.array(distortion)
    else:
        raise ContractError(f"Undistortion is not implemented for {name}; retain raw data and use a supported adapter")
    # COLMAP pixel centres start at .5; our pinhole centres start at 0.
    k = np.array([[fx, 0, cx-.5], [0, fy, cy-.5], [0, 0, 1.]])
    return k, distortion


def distort(xy, distortion):
    k1, k2, p1, p2 = distortion
    x, y = np.asarray(xy)[..., 0], np.asarray(xy)[..., 1]
    r2 = x*x + y*y
    radial = 1 + k1*r2 + k2*r2*r2
    return np.stack((x*radial+2*p1*x*y+p2*(r2+2*x*x), y*radial+p1*(r2+2*y*y)+2*p2*x*y), axis=-1)


def corners(candidate):
    g = candidate["geometry"]
    return np.array(list(product((-1, 1), repeat=3))) * np.array(g["size_m"])/2 @ np.array(g["R_work_from_object"]).T + g["center_m"]


def reconcile(candidates, tolerance=.1):
    """Conservative seam deduplication; retain unmatched boundary predictions."""
    kept, merged = [], []
    for candidate in candidates:
        points = corners(candidate)
        match = None
        for previous in kept:
            if previous["category"] != candidate["category"] or previous.get("floor_id") != candidate.get("floor_id"):
                continue
            # A seam merge requires evidence from different input regions.
            references = lambda c: {s.get("reference", {}).get("path") for s in c["sources"]}
            if references(previous) & references(candidate):
                continue
            distances = np.linalg.norm(points[:, None, :] - corners(previous)[None, :, :], axis=-1)
            if max(distances.min(0).max(), distances.min(1).max()) <= tolerance:
                match = previous
                break
        if match is None:
            kept.append(candidate)
        else:
            match["sources"].extend(candidate["sources"])
            merged.append({"kept": match["id"], "duplicate": candidate["id"]})
    return kept, merged


def _triangulate(loops,bottom=0,top=0):
    coords=[];edges=[]
    for loop in loops:
        first=len(coords);coords.extend(Vector(p) for p in loop)
        edges.extend((first+i,first+(i+1)%len(loop)) for i in range(len(loop)))
    vertices,_,faces,originals,*_=delaunay_2d_cdt(coords,edges,[],0,1e-8,True)
    triangles=[]
    for face in faces:
        center=[sum(vertices[i][k] for i in face)/len(face) for k in range(2)]
        if sm.inside(center,loops[0]) and not any(sm.inside(center,h,boundary=False) for h in loops[1:]):
            face=list(face)
            if sm.area([[vertices[i].x,vertices[i].y] for i in face])<0:face.reverse()
            triangles.append(face)
    if not triangles:raise ValueError("Surface has no area after openings")
    used=sorted({i for face in triangles for i in face});remap={old:i for i,old in enumerate(used)}
    xy=[[vertices[i].x,vertices[i].y] for i in used];triangles=[[remap[i] for i in face] for face in triangles]
    source_indices=[originals[i][0] if originals[i] else None for i in used]
    if top==bottom:return [[x,y,bottom] for x,y in xy],triangles,source_indices
    n=len(xy);points=[[x,y,z] for z in (bottom,top) for x,y in xy]
    out=[list(reversed(f)) for f in triangles]+[[i+n for i in f] for f in triangles]
    counts=Counter(tuple(sorted((a,b))) for f in triangles for a,b in zip(f,f[1:]+f[:1]))
    for f in triangles:
        for a,b in zip(f,f[1:]+f[:1]):
            if counts[tuple(sorted((a,b)))]==1:out.append([a,b,b+n,a+n])
    return points,out,source_indices+source_indices


