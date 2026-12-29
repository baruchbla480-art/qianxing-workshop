"""第三阶段候选车的轮组。局部 XZ 为轮面，朝外方向为 ±Y，原点在轮轴。

build_wheels 在 Blender 中生成独立、可选的单色网格。wheel_primitives 只给
未经造型修改的轮组提供千星简化建议，不读取、写回或替换 Blender 网格。
"""

from math import cos, isfinite, pi, sin, tau


_LOCATIONS = {"fl": "左前", "fr": "右前", "rl": "左后", "rr": "右后"}
# 零件名、材质名、sRGB、金属度、粗糙度
_FINISH = {
    "tire": ("轮胎", "炭黑橡胶", "26292C", 0.00, 0.60),
    "barrel": ("内轮辋", "深石墨", "333940", 0.48, 0.36),
    "rotor": ("刹车盘", "磨砂钢", "74797B", 0.77, 0.43),
    "caliper": ("刹车钳", "赤陶烤漆", "AF4730", 0.34, 0.29),
    "rim": ("轮缘", "切削铝", "DEDFD6", 0.86, 0.22),
    "spokes": ("轮辐", "缎面铝", "C4C4BA", 0.72, 0.30),
    "insets": ("轴盖座", "墨黑钢", "22292F", 0.58, 0.34),
    "studs": ("轮毂螺帽", "铬钢", "E1DDD1", 0.90, 0.24),
    "cap": ("铜轴盖", "琥珀铜", "DB974E", 0.70, 0.265),
}


def _validate(center, radius, width):
    if (len(center) != 3 or not all(isfinite(v) for v in (*center, radius, width))
            or radius <= 0 or width <= 0):
        raise ValueError("轮心必须为有限三维坐标，轮胎半径和宽度必须为正值")


class _Shape:
    """截面为 (半径比例、向外半宽比例)，可把多个闭合件装入同一网格。"""

    def __init__(self):
        self.vertices = []
        self.faces = []

    def _loop(self, xyz):
        start = len(self.vertices)
        self.vertices.extend(xyz)
        return list(range(start, len(self.vertices)))

    def loft(self, sections, *, closed=False):
        loops = [self._loop(section) for section in sections]
        if closed:
            loops.append(loops[0])
        else:
            self.faces += [tuple(reversed(loops[0])), tuple(loops[-1])]
        for a, b in zip(loops, loops[1:]):
            self.faces.extend((a[i-1], a[i], b[i], b[i-1]) for i in range(len(a)))

    def turn(self, profile, n=72, *, solid=False, origin=(0., 0.)):
        """环形截面首尾相接，实心截面的两端封盖。"""
        x, z = origin
        unit = [(cos(i*tau/n), sin(i*tau/n)) for i in range(n)]
        self.loft([[(x+r*c, d, z+r*s) for c, s in unit] for r, d in profile],
                  closed=not solid)


def _polar(r, d, a):
    return r*cos(a), d, r*sin(a)


def _tire(tire):
    # 胎冠的三条排水沟与圆肩直接做进截面。外胎在 ±90° 处保留额定半径。
    half = [(.680, .830), (.686, .902), (.705, .928), (.735, .969),
            (.782, .993), (.814, 1.), (.859, .992), (.910, .955),
            (.953, .884), (.976, .804), (.986, .685), (.989, .522),
            (.984, .499), (.980, .470), (.998, .449), (1., .415),
            (1., .058), (.986, .043), (.981, .025)]
    tire.turn(half + [(r, -d) for r, d in reversed(half)])
    # 细窄的压线和抬起的肩块位于两侧，轮胎内侧与后方也有实际结构。
    for sign in (-1, 1):
        for profile in (
            [(.728, .946), (.732, .972), (.741, .978), (.746, .953)],
            [(.885, .961), (.886, .981), (.891, .978), (.895, .958)],
        ):
            tire.turn([(r, sign*d) for r, d in profile])
        for i in range(40):
            a = tau*(i + (0.36 if sign < 0 else 0))/40.
            sections = []
            for d, r, shift in ((.513, .998, 0.), (.690, .995, .036),
                                (.802, .984, .038), (.880, .958, .073),
                                (.909, .935, .078)):
                b = a+sign*shift
                sections.append([_polar(r+dr, sign*d, b+da)
                                 for dr, da in ((-.016, -.069), (0., -.065),
                                                (0., .065), (-.016, .069))])
            tire.loft(sections)


def _wheel_shapes():
    shapes = {name: _Shape() for name in _FINISH}
    _tire(shapes["tire"])
    shapes["barrel"].turn([(.607, -.903), (.646, -.947), (.692, -.929),
                           (.686, .836), (.652, .875), (.610, .813),
                           (.592, .728), (.592, -.805)])
    shapes["rotor"].turn([(.507, .093), (.521, .112), (.521, .297),
                          (.509, .311), (.302, .311), (.285, .367),
                          (.285, .448), (.272, .468)], solid=True)
    # 包住刹车盘的钳体在轮轴后方。弧形两端收窄，避免方块穿过轮圈。
    caliper = []
    for a, taper in ((-.325, .72), (-.260, 1.), (.004, 1.),
                     (.260, 1.), (.325, .72)):
        caliper.append([_polar(.482 + u*taper, (.243 + v*taper), a)
                        for u, v in ((-.069, -.177), (.038, -.177), (.065, -.110),
                                     (.065, .187), (.038, .257), (-.057, .257),
                                     (-.079, .194), (-.079, .006))])
    shapes["caliper"].loft(caliper)
    shapes["rim"].turn([(.606, .756), (.649, .745), (.687, .818),
                        (.696, .902), (.686, .941), (.671, .957),
                        (.652, .956), (.643, .923), (.642, .888),
                        (.616, .860), (.597, .816), (.597, .779)])
    # 八片腰部收窄的弧面辐条，迎光面有窄倒角。每片之间留有真空隙。
    for i in range(8):
        sections = []
        for r, d, a, spread in ((.156, .803, -.062, .327),
                                (.215, .834, -.049, .245),
                                (.305, .784, -.028, .162),
                                (.430, .717, .018, .135),
                                (.541, .743, .059, .148),
                                (.601, .826, .080, .196),
                                (.632, .848, .088, .235)):
            theta = i*tau/8 + pi/8 + a
            sections.append([_polar(r, d+off, theta+spread*t)
                             for t, off in ((-1., -.156), (-1., -.045),
                                            (-.80, -.010), (0., .011),
                                            (.79, -.010), (1., -.045),
                                            (1., -.156), (0., -.186))])
        shapes["spokes"].loft(sections)
    shapes["spokes"].turn([(.204, .422), (.221, .496), (.220, .764),
                           (.207, .815), (.166, .854), (.117, .855),
                           (.109, .890)], solid=True)
    shapes["insets"].turn([(.106, .850), (.119, .886), (.119, .910),
                           (.112, .932), (.098, .954)], solid=True, n=48)
    shapes["cap"].turn([(.084, .932), (.094, .955), (.094, .970),
                        (.086, .988), (.071, .995), (.043, .999)], solid=True, n=40)
    for i in range(5):
        a = tau*i/5 + pi/2
        at = (.158*cos(a), .158*sin(a))
        shapes["insets"].turn([(.038, .812), (.038, .860), (.034, .876)],
                              n=16, solid=True, origin=at)
        shapes["studs"].turn([(.025, .871), (.026, .906), (.020, .925)],
                             n=6, solid=True, origin=at)
    # 盘面的沉孔与轴盖使用相同材质，简化版不重建细孔。
    for i in range(24):
        a = tau*i/24
        r = .453 if i%2 else .397
        shapes["insets"].turn([(.015, .306), (.015, .315)], n=8, solid=True,
                              origin=(r*cos(a), r*sin(a)))
    return shapes


def _material(description, color, metal, rough):
    import bpy

    def linear(c):
        c /= 255
        return c/12.92 if c <= .04045 else ((c+.055)/1.055)**2.4

    rgba = tuple(linear(x) for x in bytes.fromhex(color)) + (1.,)
    mat = bpy.data.materials.new("轮组 · "+description)
    mat.use_nodes = True
    mat.diffuse_color = rgba
    mat.metallic, mat.roughness = metal, rough
    shader = next(n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED')
    shader.inputs['Base Color'].default_value = rgba
    shader.inputs['Metallic'].default_value = metal
    shader.inputs['Roughness'].default_value = rough
    return mat


def build_wheels(collection, centers, radius, width):
    """米制。每个车轮独立网格，同次生成的同类表面共用材质。"""
    import bpy
    import bmesh

    for k, center in centers.items():
        if k not in _LOCATIONS:
            raise ValueError(f"未知轮位 {k}，只接受 fl、fr、rl、rr")
        _validate(center, radius, width)
    if not centers:
        return []
    shapes = _wheel_shapes()
    finishes = {k: _material(*vals[1:]) for k, vals in _FINISH.items()}
    result = []
    for pos, center in centers.items():
        axis = .5*width*(-1 if pos.endswith('l') else 1)
        for key, shape in shapes.items():
            part_id = f"wheel.{pos}.{key}"
            name = _LOCATIONS[pos]+_FINISH[key][0]
            mesh = bpy.data.meshes.new(part_id)
            mesh.from_pydata([(x*radius, y*axis, z*radius)
                              for x, y, z in shape.vertices], [], shape.faces)
            bm = bmesh.new()
            try:
                bm.from_mesh(mesh)
                bmesh.ops.recalc_face_normals(bm, faces=list(bm.faces))
                for face in bm.faces:
                    face.smooth = True
                for e in bm.edges:
                    e.smooth = e.calc_face_angle(pi) < .60
                bm.to_mesh(mesh)
            finally:
                bm.free()
            mesh.update()
            mesh.materials.append(finishes[key])
            obj = bpy.data.objects.new(name, mesh)
            obj.location = center
            collection.objects.link(obj)
            result.append((obj, part_id, name))
    return result


def wheel_primitives(center, radius, width, *, keep_details=False):
    """返回以车体坐标计的低件数静态候选。传入车体局部中心，负 Y 为左侧。

    每项沿 Y 的半宽参数为同轴压叠位置。简化后胎纹、轮缘曲面、盘面沉孔、
    曲面轮辐变成平面分层；在导出副本中使用，整车变换须由调用者统一应用。
    """
    _validate(center, radius, width)
    x, y, z = center
    h = width/2
    outward = -h if y < 0 else h
    parts = {key: [] for key in _FINISH}

    def cylinder(key, r, d0, d1, dx=0., dz=0.):
        diameter = 2*r*radius
        parts[key].append({
            'type': 'cylinder',
            'center': (x+dx*radius, y+outward*(d0+d1)/2, z+dz*radius),
            'size': (diameter, h*(d1-d0), diameter), 'angle': 0.})

    def box(key, dx, dz, length, breadth, d0, d1, angle):
        parts[key].append({
            'type': 'box',
            'center': (x+dx*radius, y+outward*(d0+d1)/2, z+dz*radius),
            'size': (length*radius, h*(d1-d0), breadth*radius), 'angle': angle})

    # 接地圆柱与轮心同轴同心，左右轮落地带的中心间距才等于实际轮距。
    cylinder("tire", 1., -.681, .681)
    cylinder("tire", .961, -.835, .768)
    cylinder("tire", .888, -1., .826)
    cylinder("rim", .693, .617, .847)
    cylinder("barrel", .603, .653, .865)
    cylinder("rotor", .514, .688, .883)
    box("caliper", .477, 0., .156, .304, .725, .899, 0.)
    for i in range(8):
        a = i*tau/8 + pi/8 + .017
        box("spokes", .394*cos(a), .394*sin(a), .447, .119, .760, .914, -a-.099)
    cylinder("spokes", .214, .764, .931)
    cylinder("insets", .117, .768, .949)
    cylinder("cap", .091, .827, 1.)
    for i in range(5):
        a = tau*i/5 + pi/2
        cylinder("studs", .029, .809, .965, .157*cos(a), .157*sin(a))
    if keep_details:
        # 盘面浅孔留在原来的双色层级。避开轮辐的前表面，刹车钳仍在它们外侧。
        for i in range(24):
            a = tau*i/24
            r = .453 if i%2 else .397
            cylinder("insets", .015, .874, .887, r*cos(a), r*sin(a))
        for i in range(5):
            a = tau*i/5 + pi/2
            cylinder("insets", .039, .915, .947, .157*cos(a), .157*sin(a))
    return parts
