"""居中的像素射线、可见实例和真实体块。

纳西妲 frontend/src/three/StudioViewportEngine.ts 572–601；
Blender Agent Studio live.py 128–200 MIT；自家 harbor/view.js 234；
模型转千星 js/editor/picking.js 96、117、TrenchBroom Map_Selection.cpp GPL-3.0。
工坊适配 Blender Z 向上。每个命中都来自求值网格，临时数据不写入场景。
"""
from dataclasses import dataclass
import math
import bpy
import numpy as np
from mathutils import Vector, Matrix, geometry
from mathutils.bvhtree import BVHTree
from ..colors import surface
from ...bridge.live import object_info

EPS = 1.e-5


def check_point(xy, dims=2):
    if (not isinstance(xy, (list, tuple)) or len(xy) != dims or
            any(type(v) not in (float, int) or not math.isfinite(v)
                or (dims == 2 and not 0 <= v <= 1) for v in xy)):
        raise ValueError('点必须是画面内 0 到 1 的相对坐标' if dims == 2 else '世界坐标必须是三个有限的数')
    return list(xy)


def image_point(x, y, rect, width, height):
    """Blender 助手 imagePoint，宽高不同比例时去掉预览留白。"""
    if isinstance(rect, dict):
        rect=[rect.get(k) for k in ('left','top','width','height')]
    if (not isinstance(rect,(list,tuple)) or len(rect)!=4 or
            any(type(n) not in (int,float) or not math.isfinite(n) for n in (x,y,*rect,width,height))):
        raise ValueError('图像位置或尺寸无效')
    left, top, w, h = rect
    if min(w, h, width, height) <= 0:
        raise ValueError('图像尺寸无效')
    scale = min(w / width, h / height)
    dw, dh = width * scale, height * scale
    return check_point([(x - left - (w - dw) / 2) / dw, (y - top - (h - dh) / 2) / dh])


def ray(camera, xy):
    x, y = check_point(xy)
    inv = np.linalg.inv(np.asarray(camera, dtype=float))
    p = inv @ np.array(((2*x-1, 2*x-1), (1-2*y, 1-2*y), (-1, 1), (1, 1)))
    if min(abs(p[3])) < 1.e-14:
        raise ValueError('当前相机无法反投影，请缩小远裁剪距离')
    a, b = (Vector(v[:3] / v[3]) for v in p.T)
    return a, (b-a).normalized(), (b-a).length


def project(camera, pt):
    v = camera @ Vector((*pt, 1))
    if v.w <= 0 or abs(v.z) > v.w:
        return None
    return [(v.x / v.w + 1) / 2, (1 - v.y / v.w) / 2]


def _alpha(mat):
    if not mat:
        return 1.
    shader = surface(mat)
    if shader and not shader.inputs['Alpha'].is_linked:
        return min(mat.diffuse_color[3], shader.inputs['Alpha'].default_value)
    return mat.diffuse_color[3]


@dataclass
class Piece:
    uid: str
    source: object
    instance: tuple
    mat: Matrix
    coords: list
    triangles: list
    faces: list
    opacity: list
    normals: list
    solid: bool

    def __post_init__(self):
        self.tree = BVHTree.FromPolygons(self.coords, self.triangles, all_triangles=True)
        self._opaque = None

    def closest(self, start, direction, limit, cutoff):
        if min(self.opacity) > cutoff:
            loc, _, idx, dist = self.tree.ray_cast(start, direction, limit)
        else:
            if not self._opaque or self._opaque[0] != cutoff:
                ids = [i for i, v in enumerate(self.opacity) if v > cutoff]
                t = BVHTree.FromPolygons(self.coords, [self.triangles[i] for i in ids],
                                         all_triangles=True) if ids else None
                self._opaque = cutoff, t, ids
            _, t, ids = self._opaque
            if not t:
                return None
            loc, _, idx, dist = t.ray_cast(start, direction, limit)
            if idx is not None:
                idx = ids[idx]
        if loc is None:
            return None
        return (dist, self, idx, loc)

    def contains(self, pt):
        """奇偶交点法。边界算接触，退化穿过锐边时另换方向表决。"""
        near = self.tree.find_nearest(pt, EPS)
        if near[0] is not None:
            return True
        votes = 0
        for axis in ((1, .313, .197), (.181, 1, .283), (.427, .237, 1)):
            d = Vector(axis).normalized()
            p, crossings = pt, 0
            for _ in range(len(self.triangles)+1):
                q, normal, _, _ = self.tree.ray_cast(p, d)
                if q is None:
                    break
                if abs(normal.dot(d)) > 1.e-6:
                    crossings += 1
                nxt = q + d * max(EPS, q.length * 3.e-7)
                if nxt == p:
                    break
                p = nxt
            votes += crossings % 2
        return votes >= 2

    def encloses(self, other, entirely):
        overlap = self.tree.overlap(other.tree)
        if not entirely:
            return bool(overlap or any(self.contains(p) for p in other.coords)
                        or any(other.contains(p) for p in self.coords))
        if not all(self.contains(p) for p in other.coords):
            return False
        # 凹壳的两个内点之间也可能穿出。逐边按交点分段，验每个开区间。
        for idx in {j for _, j in overlap}:
            a, b, c = [other.coords[k] for k in other.triangles[idx]]
            if not self.contains((a+b+c)/3):
                return False
            for start, end in ((a,b), (b,c), (c,a)):
                d = (end-start).normalized()
                p = start
                for _ in range(len(self.triangles)+1):
                    size = (end-p).dot(d)
                    if size <= EPS:
                        break
                    q, *_ = self.tree.ray_cast(p+d*EPS, d, size-EPS)
                    if q is None:
                        q = end
                    if not self.contains((q+p)/2):
                        return False
                    if q == end or q == p:
                        break
                    p = q
        return True


def pieces(doc, obs, space=None, only=None):
    layer = bpy.context.view_layer
    registered = {ob.as_pointer(): k for k, ob in obs.items()}
    for inst in bpy.context.evaluated_depsgraph_get().object_instances:
        ev = inst.object
        if not ev or ev.type not in {'MESH','CURVE','FONT','SURFACE','META'} or not inst.show_self:
            continue
        src = ev.original
        host = inst.parent.original if inst.is_instance and inst.parent else src
        k = registered.get(host.as_pointer())
        if not k or (only is not None and k not in only):
            continue
        if host.name not in layer.objects or not host.visible_get(view_layer=layer, viewport=space):
            continue
        if host.display_type == 'BOUNDS' or src.get('qx_preview') or src.get('qx_helper'):
            continue
        part = doc.parts[k]
        if part.state != 'normal':
            continue
        mat = inst.matrix_world.copy()
        try:
            normal_transform = mat.to_3x3().inverted().transposed()
        except ValueError:
            continue
        path = tuple(i for i in inst.persistent_id if i != 2147483647) if inst.is_instance else ()
        mesh = ev.data if ev.type == 'MESH' else ev.to_mesh()
        if not mesh:
            continue
        try:
            if not mesh.polygons:
                continue
            alphas = [_alpha(slot.material) for slot in ev.material_slots]
            coords = [mat @ v.co for v in mesh.vertices]
            normals = [(normal_transform @ p.normal).normalized() for p in mesh.polygons]
            triangles, faces, opacity = [], [], []
            for tri in mesh.loop_triangles:
                triangles.append(tuple(tri.vertices))
                faces.append(tri.polygon_index)
                alpha = alphas[tri.material_index] if tri.material_index < len(alphas) else 1.
                opacity.append(min(alpha, host.color[3], src.color[3]))
            if triangles:
                yield Piece(k, src, path, mat, coords, triangles, faces, opacity, normals,
                            part.collision and part.should_export())
        finally:
            if ev.type != 'MESH':
                ev.to_mesh_clear()


def _tree(items, cutoff=0., *, solid=False):
    verts, faces, owners = [], [], []
    for part in items:
        if solid and not part.solid:
            continue
        offset = len(verts)
        verts.extend(part.coords)
        for tri, opacity in zip(part.triangles, part.opacity):
            if not solid and opacity <= cutoff:
                continue
            faces.append(tuple(i+offset for i in tri))
            owners.append(part.uid)
    tree = BVHTree.FromPolygons(verts, faces, all_triangles=True) if faces else None
    return tree, owners


def can_stand(items, piece, pt, normal):
    # 与 spatial.clearance 中的坡度条件同步。脚下检测与头部碰撞同用实体网格。
    if not piece.solid:
        return False, '没有实体碰撞支撑'
    if normal.z < math.cos(math.radians(38)):
        return False, '底面或坡度过陡'
    tree, _ = _tree(items, solid=True)
    prefs=getattr(bpy.context.scene,'qx_spatial',None)
    radius=getattr(prefs,'width',.64)*.5
    height=getattr(prefs,'height',1.85)
    step=getattr(prefs,'step',.22)
    samples=[(0,0)]+[(radius*scale*math.cos(i*math.pi/8),radius*scale*math.sin(i*math.pi/8))
                     for i in range(16) for scale in (.5,1.)]
    for x, y in samples:
        p = pt + Vector((x,y,-(x*normal.x+y*normal.y)/normal.z + .012))
        if tree.ray_cast(p, Vector((0,0,-1)), step+.012)[0] is None:
            return False, '脚下支撑不完整'
        if tree.ray_cast(p, Vector((0,0,1)), max(.001,height-.012))[0] is not None:
            return False, '头顶空间不足'
    return True, '有支撑，坡度和净空允许站立'


def hit(doc, obs, items, camera, xy, request):
    start, direction, limit = ray(camera, xy)
    threshold = .999 if request.get('skip_transparent') else 0.
    hits = [h for p in items if (h := p.closest(start,direction,limit,threshold))]
    hits.sort(key=lambda h: (h[0], h[1].uid, h[1].instance))
    if hits:
        n = request.get('depth', 0)
        if type(n) is not int or n < 0 or n >= len(hits):
            raise ValueError('该点没有这一层表面')
        if request.get('through') and 'depth' not in request:
            active = bpy.context.view_layer.objects.active
            prior = next((i for i, h in enumerate(hits) if obs[h[1].uid] == active), -1)
            n = (prior+1) % len(hits)
        dist, piece, idx, loc = hits[n]
        face = piece.faces[idx]
        normal = piece.normals[face]
        allowed, reason = can_stand(items, piece, loc, normal)
        return dict(kind='surface', object=object_info(obs[piece.uid]), uid=piece.uid,
                    face=face, point=list(loc), normal=list(normal), distance=dist,
                    instance=dict(path=list(piece.instance), source=piece.source.name_full,
                                  source_uid=piece.source.get('qx_id'), matrix=[list(v) for v in piece.mat]),
                    alpha=piece.opacity[idx], canStand=allowed, stand_reason=reason,
                    depth=n, layers=[dict(uid=p.uid,instance=list(p.instance),face=p.faces[t],
                                          distance=d,alpha=p.opacity[t]) for d,p,t,_ in hits])
    if request.get('plane') is not None:
        plane = request['plane']
        if not isinstance(plane, dict):
            raise ValueError('工作平面需提供原点和法线')
        p = Vector(check_point(plane.get('origin',[0,0,0]), 3))
        normal = Vector(check_point(plane.get('normal',[0,0,1]), 3)).normalized()
        if normal.length < EPS:
            raise ValueError('工作平面的法线不能为零')
        denominator = normal.dot(direction)
        if abs(denominator) > 1.e-9:
            distance = (p-start).dot(normal)/denominator
            if 0 <= distance <= limit:
                return dict(kind='plane', uid=None, face=None, object=None, point=list(start+distance*direction),
                            normal=list(normal),canStand=False, message='只点到辅助平面')
    return dict(kind='empty', object=None, uid=None, face=None, point=None, normal=None, canStand=False,
                message='没点到')


def pixel_owners(items, camera, width, height, rect, through=False, skip_transparent=False):
    """在原始截图分辨率取像素中心。反投影分条处理，保留前后裁剪面。"""
    if not isinstance(rect, (list,tuple)) or len(rect) != 4:
        raise ValueError('请给出框选左上角和右下角')
    x, y = check_point(rect[:2])
    u, v = check_point(rect[2:])
    left, right = max(0,int(min(x,u)*width)), min(width,math.ceil(max(x,u)*width))
    top, bottom = max(0,int(min(y,v)*height)), min(height,math.ceil(max(y,v)*height))
    if left == right or top == bottom:
        return {}
    cutoff = .999 if skip_transparent else 0.
    found = {}
    inv = np.linalg.inv(np.asarray(camera, dtype=float))
    # 只需最前面的可见像素时合并整个场景。穿透模式逐实例保留像素归属。
    for batch in ([p] for p in items) if through else (items,):
        tree, ids = _tree(batch, cutoff)
        if not tree:
            continue
        x0,x1,y0,y1 = left,right,top,bottom
        if through:
            clip = np.asarray([(*pt,1.) for pt in batch[0].coords]) @ np.asarray(camera).T
            if np.all(clip[:,3] <= 0):
                continue
            if np.all(clip[:,3] > 0):
                xy = clip[:,:2]/clip[:,3:]
                x0 = max(x0, math.floor((xy[:,0].min()+1)*width/2))
                x1 = min(x1, math.ceil((xy[:,0].max()+1)*width/2))
                y0 = max(y0, math.floor((1-xy[:,1].max())*height/2))
                y1 = min(y1, math.ceil((1-xy[:,1].min())*height/2))
        if x1 <= x0 or y1 <= y0:
            continue
        cast = tree.ray_cast
        for row in range(y0,y1,24):
            ys, xs = np.mgrid[row:min(row+24,y1), x0:x1].reshape(2,-1)
            coords = np.stack((2*(xs+.5)/width-1, 1-2*(ys+.5)/height, np.ones_like(xs), np.ones_like(xs)))
            far = inv @ coords
            coords[2] = -1
            near = inv @ coords
            start = near[:3] / near[3]
            line = far[:3] / far[3] - start
            length = np.linalg.norm(line,axis=0)
            for i, (a,d,l) in enumerate(zip(start.T.tolist(),(line/length).T.tolist(),length.tolist())):
                index = cast(a,d,l)[2]
                if index is not None:
                    key = ids[index]
                    # 离中心最近的可见像素由后续布局取用，不能用被挡住的包围盒中心。
                    found.setdefault(key, []).append(int(ys[i])*width+int(xs[i]))
                    if through:
                        break
            if through and ids[0] in found:
                break
    return found


def _project2(p, axis):
    return Vector((p[(axis+1)%3], p[(axis+2)%3]))


def along(source, other, axis, entire):
    """TrenchBroom 沿坐标轴的无限凸棱柱；候选仍按每个真实三角形判定。"""
    pts = [_project2(p,axis) for p in source.coords]
    hull = [pts[i] for i in geometry.convex_hull_2d(pts)]
    if len(hull)<3:
        return False
    edges = list(zip(hull,hull[1:]+hull[:1]))
    def inside(p):
        vals = [(b-a).cross(p-a) for a,b in edges]
        return min(vals) >= -EPS or max(vals) <= EPS
    target = [_project2(p,axis) for p in other.coords]
    if entire:
        return all(inside(p) for p in target)
    if any(inside(p) for p in target):
        return True
    for tri in other.triangles:
        a,b,c = (target[i] for i in tri)
        if (abs((b-a).cross(c-a)) > EPS and geometry.intersect_point_tri_2d(hull[0],a,b,c)):
            return True
        if any(geometry.intersect_line_line_2d(x,y,p,q) is not None
               for p,q in edges for x,y in ((a,b),(b,c),(c,a))):
            return True
    return False
