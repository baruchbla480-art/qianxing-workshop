"""疯狂世界 scripts/render_preview.py 058267536b99，GPL-3.0。保留原函数和色板，渲染只在独立摄影棚发生。"""
import bpy, math, base64, uuid
from pathlib import Path
from mathutils import Vector,Matrix
from mathutils.bvhtree import BVHTree
from ..project.colors import srgb_to_linear
from ..config import WORK,checked_path

def adjust_camera_sightline(bvh, face_names, loc: Vector, tgt: Vector, fit_span: float, view_name: str):
    """Nudge camera away from foreground occluders when a ray toward target hits within 38% of distance."""
    if bvh is None:
        return loc, None
    vec = tgt - loc
    total_dist = vec.length
    if total_dist < 0.5:
        return loc, None
    dir_v = vec.normalized()
    hit_loc, _norm, fidx, hit_dist = bvh.ray_cast(loc, dir_v, total_dist)
    if hit_loc is None or hit_dist >= 0.38 * total_dist:
        return loc, None

    occluder = face_names[fidx] if fidx is not None and fidx < len(face_names) else "unknown"
    back_vec = -dir_v
    up_vec = Vector((0.0, 0.0, 1.0))
    right_vec = dir_v.cross(up_vec)
    if right_vec.length < 1e-4:
        right_vec = Vector((1.0, 0.0, 0.0))
    else:
        right_vec.normalize()

    lift_1 = 0.8 if view_name in ("02_front_eye_level.png", "04_closeup_entry.png") else 1.8
    candidates = [
        loc + back_vec * (0.25 * fit_span) + Vector((0.0, 0.0, lift_1)),
        loc + right_vec * (0.22 * fit_span) + Vector((0.0, 0.0, 0.6)),
        loc - right_vec * (0.22 * fit_span) + Vector((0.0, 0.0, 0.6)),
    ]
    if view_name == "02_front_eye_level.png":
        candidates.append(loc + dir_v * min(1.8, total_dist * 0.35) + Vector((0.0, 0.0, 0.3)))
    candidates.append(loc + back_vec * (0.45 * fit_span) + Vector((0.0, 0.0, 2.0)))

    best_loc = loc
    best_frac = hit_dist / total_dist
    for cand in candidates:
        cvec = tgt - cand
        cdist = cvec.length
        if cdist < 0.5:
            continue
        c_hit, _, _, c_hdist = bvh.ray_cast(cand, cvec.normalized(), cdist)
        frac = 1.0 if c_hit is None else (c_hdist / cdist)
        if c_hit is None or c_hdist >= 0.45 * cdist:
            return cand, {"view": view_name, "occluder": occluder, "adjusted": True}
        if frac > best_frac:
            best_frac = frac
            best_loc = cand

    if best_loc != loc:
        return best_loc, {"view": view_name, "occluder": occluder, "adjusted": True}
    return loc, None


def extract_qa_overlay_targets(report_data: dict) -> dict[str, set[str]]:
    """Extract entity ID/name keys per diagnostic category from an audit_report.json payload."""
    checks = report_data.get("checks", {}) if isinstance(report_data, dict) else {}
    buckets = {category: set() for category in ("unexpected_float", "planting", "clipping", "coplanar")}

    def add(category, *keys):
        # A numeric entity ID is definitive. A repeated label cannot identify a second entity.
        for key in keys:
            if key is not None and str(key).strip():
                buckets[category].add(str(key))
                break

    grounding = checks.get("grounding") or {}
    for row in grounding.get("full_float_candidates") or []:
        if isinstance(row, dict) and not row.get("expected", False):
            add("unexpected_float", row.get("entity_id"), row.get("key"), row.get("name"))
    for row in grounding.get("planting_candidates") or []:
        if isinstance(row, dict):
            add("planting", row.get("key"), row.get("entity_id"), row.get("name"))
    for category in ("clipping", "coplanar"):
        for row in (checks.get(category) or {}).get(category + "_candidates") or []:
            if isinstance(row, dict):
                for side in ("a", "b"):
                    value = row.get(side)
                    if isinstance(value, (list, tuple)):
                        add(category, *value)
                    else:
                        add(category, value)
    return buckets


def compute_prop_pivot_check(lo_xyz: tuple[float, float, float], hi_xyz: tuple[float, float, float]) -> dict:
    """Evaluate whether a single prop's bounding box is grounded near Z=0 and centered near XY=(0,0)."""
    cx = (lo_xyz[0] + hi_xyz[0]) * 0.5
    cy = (lo_xyz[1] + hi_xyz[1]) * 0.5
    sx = hi_xyz[0] - lo_xyz[0]
    sy = hi_xyz[1] - lo_xyz[1]
    xy_off = math.hypot(cx, cy)
    tol_xy = max(0.08, max(sx, sy) * 0.12)
    return {
        "bottom_z_m": round(lo_xyz[2], 3),
        "origin_offset_xy_m": round(xy_off, 3),
        "pivot_grounded": abs(lo_xyz[2]) <= 0.05,
        "pivot_centered_xy": xy_off <= tol_xy,
    }


def _make_diagnostic_material(name: str, rgb: tuple[float, float, float], emit: float = 0.0, alpha: float = 1.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        lin = (srgb_to_linear(rgb[0]), srgb_to_linear(rgb[1]), srgb_to_linear(rgb[2]), 1.0)
        bsdf.inputs["Base Color"].default_value = lin
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = 0.75
        if emit > 0.0 and "Emission Color" in bsdf.inputs:
            bsdf.inputs["Emission Color"].default_value = lin
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emit
        if alpha < 0.999 and "Alpha" in bsdf.inputs:
            bsdf.inputs["Alpha"].default_value = alpha
            if hasattr(mat, "surface_render_method"):
                mat.surface_render_method = "DITHERED"
    return mat


def qa_overlay_coverage(report: dict) -> dict:
    checks = report["checks"]
    coverage = report.get("coverage") or {
        "complete": None, "missing": sorted({"grounding", "clipping", "coplanar"} - checks.keys()),
        "truncated": None,
    }
    return {
        **coverage,
        "total_candidate_counts": {
            key: checks[key].get("total_candidate_count")
            for key in ("grounding", "clipping", "coplanar") if key in checks
        },
    }


def _scale(foot):
    import bmesh
    for h,op,args in ((.69,bmesh.ops.create_cone,dict(segments=16,radius1=.20,radius2=.20,depth=1.38,cap_ends=True)),
                      (1.515,bmesh.ops.create_uvsphere,dict(u_segments=16,v_segments=12,radius=.135))):
        bm=bmesh.new()
        try:
            op(bm,**args)
            bm.verts.index_update()
            yield ([v.co+Vector(foot)+Vector((0,0,h)) for v in bm.verts],
                   [[v.index for v in face.verts] for face in bm.faces])
        finally:bm.free()


def proof(report,geometry,params,actor):
    from ..preview.render import render_set
    vertices,faces,names=geometry[:3]
    low,high=(tuple(fn(v[i] for vs in vertices.values() for v in vs) for i in range(3)) for fn in (min,max))
    buckets=extract_qa_overlay_targets(report)
    found={k:sorted(v & vertices.keys()) for k,v in buckets.items()}
    camera={}
    shift=None
    if params.get('proof_view'):
        shot=params['proof_view']
        eye,target=Vector(shot['location']),Vector(shot['target'])
        if (eye-target).length<1.e-5:raise ValueError('诊断机位和目标重合')
        if params.get('sightline') and not shot.get('deliberate_reveal'):
            pts=[];tri=[];owners=[]
            for key,vs in vertices.items():
                base=len(pts)
                pts.extend(vs)
                tri.extend(tuple(base+i for i in t) for t in faces[key])
                owners.extend([key]*len(faces[key]))
            tree=BVHTree.FromPolygons(pts,tri,all_triangles=True)
            eye,shift=adjust_camera_sightline(tree,owners,eye,target,max(b-a for a,b in zip(low,high)),
                                             '02_front_eye_level.png')
        camera['斜前']=dict(location=list(eye),target=list(target),lens=shot.get('lens',35))
    elif params.get('sightline'):raise ValueError('避让需要先填 proof_view')
    folder=checked_path(WORK/'看图'/'场景诊断'/uuid.uuid4().hex/'斜前.png',{'.png'},write=True).parent
    if not folder.is_relative_to(WORK):raise ValueError('诊断图目录已重定向')
    palette={};pending=[];details={}
    colors=dict(unexpected_float=((.95,.12,.12),1.6),clipping=((.95,.10,.85),1.5),
        coplanar=((.08,.90,.95),1.4),planting=((1.,.36,.025),1.5),neutral=((.38,.38,.4),0),
        scale=((.20,.75,.95),.35))
    def batch(vs,fs,label,category):
        if category not in palette:
            rgb,emit=colors[category]
            palette[category]=_make_diagnostic_material('CW '+category,rgb,emit,.55 if category=='scale' else 1.)
        mesh=bpy.data.meshes.new(label)
        pending.append(mesh)
        mesh.from_pydata(vs,[],fs)
        mesh.materials.append(palette[category])
        return mesh,Matrix.Identity(4),label,0
    def batches():
        for key,vs in vertices.items():
            role=next((k for k in colors if key in buckets.get(k,())), 'neutral')
            yield batch(vs,faces[key],key,role)
        if 'mannequin' in params:
            for vs,fs in _scale(params['mannequin']):yield batch(vs,fs,'比例尺','scale')
    try:
        path=render_set(folder,batches(),width=params.get('proof_width',640),views=['斜前'],
                        mode='studio',samples=3,raw_colors=True,camera=camera,details=details)[0]
    finally:
        for mesh in pending:
            try:
                if mesh.users==0:bpy.data.meshes.remove(mesh)
            except ReferenceError:pass
        for mat in palette.values():
            if mat.users==0:bpy.data.materials.remove(mat)
    description='红色意外悬空，紫色穿插，青色共面，橙色种植待查。'
    item=dict(title='实物诊断图',path=path,targets=found,pivot=compute_prop_pivot_check(low,high),
              coverage=qa_overlay_coverage(report),camera=details['cameras']['斜前'],shift=shift,
              mannequin=params.get('mannequin'),legend=description)
    report.update(proof=item,references=[dict(part='诊断图',purpose=description,path=path)],
                  message=description+report['message'])
    report['results'].insert(0,item)
    if actor!='user' and Path(path).stat().st_size<=3800000:
        report.update(media=[dict(type='image',mimeType='image/png',data=base64.b64encode(Path(path).read_bytes()).decode())],
                      media_keys=['proof'])
    return report
