"""Tumblify 投放选项。协议宿主可单独读取，不加载 Blender 或求解器。"""


def _num(default, minimum, maximum=None, *, integer=False, text=''):
    spec = dict(type='integer' if integer else 'number', default=default, minimum=minimum)
    if maximum is not None:
        spec['maximum'] = maximum
    if text:
        spec['description'] = text
    return spec


def _triple(item):
    return dict(type='array', minItems=3, maxItems=3, items=item)


_XYZ = _triple(dict(type='number', minimum=-1000000., maximum=1000000.))
_IDS = dict(type='array', items=dict(type='string', minLength=1), uniqueItems=True)
MATERIALS = ('CONCRETE', 'RUBBER', 'PLASTIC', 'WOOD', 'METAL', 'STONE')
# 对应 Tumblify constants.SHAPES，保留工坊原来用的小写拼法。
DYNAMIC = ('DETECT', 'BOX', 'SPHERE', 'CAPSULE', 'CYLINDER', 'HULL',
           'COMPOUND', 'LOOSE', 'CONTAINER', 'MANUAL')
STATIC = (*DYNAMIC, 'TERRAIN', 'MESH')


def _choice(values, **more):
    return dict(type='string', enum=[*values, *(v.lower() for v in values)], **more)


_MANUAL = dict(type='object', additionalProperties=False, properties=dict(
    kind=_choice(('BOX', 'SPHERE', 'CAPSULE', 'CYLINDER', 'HULL'), default='HULL'),
    pos=dict(_XYZ, description='来源局部中心，未乘缩放'),
    rot=dict(type='array', minItems=4, maxItems=4, items=dict(type='number'), description='xyzw 四元数'),
    params=dict(_XYZ, description='盒用三轴半长，球用半径和两个零。胶囊用直段半长、半径、零。圆柱用半高、半径、边数。后两者沿局部 Y。'),
    points=dict(type='array', items=_XYZ, minItems=4, description='原版存的局部凸包点，已含子件的位移和旋转'),
    faces=dict(type='array', items=dict(type='array', minItems=3, items=dict(type='integer', minimum=0))),
    max_vertices=_num(32, 4, 240, integer=True), fit=dict(type='string')))
OBJECT_FIELDS = dict(
    container_form=_choice(('AUTO', 'BOX', 'ROUND'), default='AUTO'),
    container_wall_depth_override=_num(0., 0., text='壁厚，零为自动'),
    container_open_top=dict(type='boolean', default=True),
    container_top_offset=_num(0., -100000., 100000.),
    container_bottom_offset=_num(0., -100000., 100000.),
    terrain_resolution=_num(129, 3, 1025, integer=True, text='地形最长轴采样数'),
    mesh_quality=_choice(('AUTO', 'CUSTOM', 'ORIGINAL'), default='AUTO'),
    mesh_detail_percent=_num(50., .1, 100.),
    mesh_thickness_mode=_choice(('AUTO', 'NONE', 'INWARD'), default='AUTO'),
    mesh_thickness=_num(.01, 0.),
    manual_parts=dict(type='array', minItems=1, items=_MANUAL, description='Tumblify 手工复合的 parts 数组，按来源局部坐标写。'))
OPTIONS_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'mode': dict(type='string', enum=['brush', 'volume', 'surface'], default='brush',
                     description='画刷按下立即落一批，长按每 0.12 秒继续。体积和表面按 rate 持续投放。'),
        'backend': dict(type='string', enum=['auto', 'box3d', 'bullet'], default='auto',
                        description='自动优先原生 Box3D，缺原生库可用 Blender Bullet。指定后端时不替换。'),
        'stroke': dict(type='array', items=_XYZ, minItems=1,
                       description='按弧长移动的世界坐标路径，单位米。用于画刷或未指定物件的球形发射器。'),
        'emitters': dict(**_IDS, description='表面须有一个网格。体积可选一个或多个网格，留空使用可移动球。'),
        'statics': dict(**_IDS, description='碰撞静物的 ID。省略时使用稿中可见网格，排除来源及体积发射器。'),
        'seconds': _num(1., 0., text='按住时间，秒。画刷填 0 只点一下。'),
        'settle': _num(3., 0., 60., text='停止投放后继续模拟的秒数。'),
        'rate': _num(20., 1., 2000., text='体积或表面每秒投放数，原实时模式每物理步最多补投 32 件。'),
        'weights': dict(type='object', additionalProperties=dict(type='number', minimum=0., maximum=100.),
                        description='来源 ID 到相对权重，缺省 100。全为零时按原程序等概率选择。'),
        'materials': dict(type='object', additionalProperties=dict(type='string', enum=list(MATERIALS)),
                          description='来源 ID 到物理材质，默认 CONCRETE。仅影响碰撞。'),
        'mass_multiplier': dict(type='object', additionalProperties=dict(type='number', minimum=.01, maximum=100.),
                                description='来源 ID 到密度倍数，默认 1。'),
        'scale_min': _num(1., .05, 10.),
        'scale_max': _num(1., .05, 10.),
        'axis_random': dict(**_triple(dict(type='boolean')),
                            description='沿自身 XYZ 三轴随机转向。画刷默认全关，体积和表面默认全开。'),
        'radius': _num(1.25, .05, 50., text='球形发射器半径，米。原程序取半径的 72% 采样。'),
        'spread': _num(0., 0., text='画刷列中心在光标平面内的散布半径，米。'),
        'columns': _num(1, 1, 10, integer=True),
        'stack': _num(1, 1, 10, integer=True),
        'rotation': dict(**_triple(dict(type='number')), description='画刷平面的 XYZ 欧拉角，度。'),
        'snap': dict(type='boolean', default=False, description='沿画刷负 Z 轴吸附到静物、已投物或地面，并按法线对齐。'),
        'vertex_group': dict(type='string', default='', description='表面发射器顶点组，空为全部。'),
        'magnetized': dict(type='boolean', description='表面或给出 targets 时默认开启，其他模式默认关闭。'),
        'targets': dict(type='array', items=_XYZ, minItems=1,
                        description='按实际发射顺序一件一个世界磁吸点。表面默认逐件从采样面和法线取点。'),
        'strength': _num(55., 1., 300.),
        'damping': _num(10., 0., 50.),
        'floor': dict(type='boolean', default=True),
        'floor_z': dict(type='number', default=0.),
        'friction': _num(.7, 0., 2., text='静物和地面摩擦。'),
        'gravity': _num(9.81, 0., 1000., text='重力，米每平方秒。'),
        'hz': dict(type='integer', minimum=10, maximum=240, description='画刷默认 60，体积和表面默认 30。'),
        'substeps': dict(type='integer', minimum=1, maximum=64, description='画刷默认 2，体积和表面默认 1。'),
        'collider': _choice(DYNAMIC, default='DETECT', description='所有未单独指定的来源，默认用原版自动识别'),
        'source_colliders': dict(type='object', additionalProperties=_choice(DYNAMIC), description='每个来源 ID 各选一种形体'),
        'static_colliders': dict(type='object', additionalProperties=_choice(STATIC), description='每个静物或表面发射器 ID 各选一种形体'),
        'collision_settings': dict(type='object', additionalProperties=dict(type='object', additionalProperties=False,
                                    properties=OBJECT_FIELDS), description='按件号调容器、地形、表面精度或给出手工复合子件'),
        'convex_simplify': _num(.65, 0., 1.),
        'compound_max_hulls': _num(8, 2, 32, integer=True),
        'loose_max_parts': _num(32, 1, 128, integer=True),
        'loose_auto_split_connected': dict(type='boolean', default=True),
        'loose_split_angle': _num(0.4886921905584123, 0.05235987755982989, 1.5707963267948966,
                                  text='原版以弧度计，默认 28 度'),
        'auto_fit_tolerance': _num(.035, .005, .15),
        'seed': dict(type='integer', default=0, description='随机种子，按每次投放独立使用。'),
    },
}
