"""独立拆窗样件。只在新建的 Blender 工程内调用，打开成稿无需运行脚本。"""
from __future__ import annotations

import json
from math import radians
from uuid import uuid4

import bpy
from mathutils import Vector
import numpy as np

from stage3_car.identity import _mesh_digest, _material_digest
from stage4.kit import shape, BASIS
from stage4.safe import digest, serialize
from stage4.studio import base_color, hexcolor, linear, new_mat
from . import load_asset, verify_web_asset
from .contact import pin_hanging
from .preview import web_asset

WALL, PANE = 20001377, 20002604
LAMP, OTHER = 20002641, 20002525
W, H, SILL = 1.70, 2.10, 1.490418
CENTER = SILL+H/2
ANCHOR = (1.445,-.555,3.764)
PANE_WEB = '006fbe50de3ca6714b818b1f4b6f7ad5e347e953ca0f6bb5dd974d7b4a883bd6'
COLS = dict(common='共用  门墙和挂点',native='甲  原生木墙和整窗',fixed='乙  对位拆窗',
            edit='丙  拖宽与开扇',main='灯 A  宫灯',other='灯 B  提灯')
VIEWS = {
    'native': ('① 原生整窗', 'native', 'main'),
    'fixed':  ('② 分件对位', 'fixed', 'main'),
    'edit':   ('③ 拓窗与开扇', 'edit', 'main'),
    'other':  ('④ 同一窗换灯', 'edit', 'other'),
}
ROOT_ID = 'stage4.single-window.v1'


def verified_visual(ob):
    data = web_asset(ob)
    if data['id'] == PANE:
        if digest(serialize(data)) != PANE_WEB:
            raise ValueError('木质窗户的实物、贴图或版本已变')
    else:
        verify_web_asset(data, data['id'])
    return data


def _register(coll, ob, key, owner, *, origin=None, solid=True):
    ob['window_id'] = key
    ob['window_uid'] = uuid4().hex
    ob['window_owner'] = owner
    ob['window_origin'] = origin or key
    ob['window_solid'] = solid
    coll.objects.link(ob)
    return ob


def _native(coll, key, owner, code, xyz, scale, colour):
    ob = load_asset(code)
    verified_visual(ob)
    ob.location = xyz
    ob.scale = (scale,)*3 if isinstance(scale,float) else scale
    for mat in ob.data.materials:
        mat.diffuse_color = (*linear(colour),1)
        nodes = mat.node_tree.nodes
        # 实体视图也显示纹样。材质预览仍使用源库的 UV 映射和全套节点。
        nodes.active = next(n for n in nodes if n.type=='TEX_IMAGE' and
                            n.image.colorspace_settings.name=='sRGB')
    return _register(coll, ob, key, owner, solid=owner!='lamp')


def _box(coll, key, owner, title, location, scale, colour, *, origin=None, parent=None):
    me = bpy.data.meshes.new(key)
    me.from_pydata(shape('box')[0],[],shape('box')[1])
    me.update()
    me.materials.append(new_mat(dict(c=colour, o=owner, g=title),shared=False))
    ob = bpy.data.objects.new(title+' · '+key,me)
    ob.parent = parent
    ob.location = location
    ob.scale = scale
    return _register(coll, ob, key, owner, origin=origin)


def _fixture(cols):
    c = cols['common']
    brick, wood, edge, gold = '846E5B','58392C','965438','D4A663'
    def add(key,title,p,d,col,owner='door'):
        obj = _box(c,key,owner,title,p,d,col)
        obj.lock_location = obj.lock_rotation = obj.lock_scale = (True,)*3
        return obj
    # 门腔从地面到 2.7 m。装饰边只在墙外，与门洞相切。
    for s,tag in ((-1,'L'),(1,'R')):
        add('door.side.'+tag,'门墙',(2.50+s*1.05,0,1.35),(.40,.40,2.70),brick)
        add('door.post.'+tag,'门柱',(2.50+s*.929,-.256,1.35),(.158,.112,2.70),wood)
        add('door.shoe.'+tag,'柱脚',(2.50+s*.929,-.34,.109),(.158,.056,.218),edge)
    add('door.header','过梁上墙',(2.50,0,3.85),(2.50,.40,2.30),brick)
    add('door.lintel','门楣',(2.50,-.27,2.792),(2.104,.14,.184),wood)
    add('door.inlay','门楣金线',(2.50,-.35,2.811),(1.923,.02,.025),gold)
    add('door.mark','右端独立铜牌',(3.272,-.357,2.745),(.072,.034,.068),gold)
    add('lamp.hook','挑梁',(ANCHOR[0],-.426,ANCHOR[2]+.054),(.14,.452,.108),wood,'hook')
    add('top','檐口',(1.25,-.045,5.066),(5.20,.63,.132),wood,'base')
    add('floor','台基',(1.25,0,-.077),(5.26,1.20,.154),edge,'base')
    for col,code,scale,colour in [('main',LAMP,.55,'E0A852'),('other',OTHER,.86,'B49864')]:
        ob = _native(cols[col], 'lamp.'+col, 'lamp', code, pin_hanging(code,ANCHOR,scale,0.),scale,colour)
        ob['window_anchor'] = 'lamp.hook'
    _native(cols['native'],'native.wall','wall',WALL,(0,0,2.5),1.,'7C6959')
    _native(cols['native'],'native.pane','window',PANE,(0,-.15,SILL),(W/1.6,1.,H/1.7),'927A6A')


def _drive(ob, field, control, a, b):
    """a × 窗宽 + b。只用 Blender 自带的简单表达式，无外部脚本依赖。"""
    f = ob.driver_add(field,0)
    drv = f.driver
    var = drv.variables.new()
    var.name = 'x'
    var.type = 'TRANSFORMS'
    target = var.targets[0]
    target.id = control
    target.transform_type = 'LOC_X'
    target.transform_space = 'WORLD_SPACE'
    drv.expression = f'{a*2:.12g}*x+({b:.12g})'


def _split(coll, prefix, width, angle):
    editable = prefix=='edit'
    control = None
    if editable:
        control = bpy.data.objects.new('拖宽 · G X 改右边  左右等量联动',None)
        coll.objects.link(control)
        control.empty_display_type = 'CUBE'
        control.empty_display_size = .09
        control.location = (width/2,-.302,CENTER)
        control.show_in_front = True
        control.lock_location = (False,True,True)
        control.lock_rotation = control.lock_scale = (True,)*3
        limit = control.constraints.new('LIMIT_LOCATION')
        limit.use_min_x = limit.use_max_x = True
        limit.min_x, limit.max_x = .63,1.09
        limit.use_transform_limit = True
        control['window_role'] = 'width'
    hinge = bpy.data.objects.new(('开扇 · R Z 转动左铰链' if editable else '原宽闭合铰链'),None)
    coll.objects.link(hinge)
    hinge.empty_display_type = 'CIRCLE'
    hinge.empty_display_size = .12 if editable else .001
    hinge.location = (-.428*width+.003,-.20,CENTER)
    hinge.rotation_euler.z = radians(angle)
    hinge.lock_location = hinge.lock_scale = (True,)*3
    hinge.lock_rotation = (True,True,not editable)
    hinge['window_role'] = prefix+'.hinge'
    if editable:
        _drive(hinge,'location',control,-.428,.003)
        limit = hinge.constraints.new('LIMIT_ROTATION')
        limit.use_limit_z = True
        limit.min_z,limit.max_z = radians(-85.),0.
        limit.use_transform_limit = True
        hinge.show_in_front = True

    def piece(key,title,x,y,z,w,d,h,col, *, leaf=False, wall=False):
        value = lambda q: q[0]*width+q[1]
        ob = _box(coll,prefix+'.'+key,'wall' if wall else 'window',title,
                  (value(x),y,z),(value(w),d,h),col, parent=hinge if leaf else None,
                  origin='native.wall' if wall else 'native.pane')
        if editable:
            if x[0]: _drive(ob,'location',control,*x)
            if w[0]: _drive(ob,'scale',control,*w)
        return ob

    zero = (0,0)
    wood,frame,grid,paper = '7C6959','614C3C','634E40','968E83'
    piece('wall.foot','窗下墙',zero,0,SILL/2,(0,2.5),.4,SILL,wood,wall=True)
    piece('wall.head','窗上墙',zero,0,(5+SILL+H)/2,(0,2.5),.4,5-SILL-H,wood,wall=True)
    for s,tag in ((-1,'L'),(1,'R')):
        piece('wall.'+tag,'随窗收放的墙垛',(s*.25,s*.625),0,CENTER,(-.5,1.25),.4,H,wood,wall=True)
        piece('jamb.'+tag,'窗梃',(.464*s,0),-.15,CENTER,(.072,0),.1,H,frame)
        piece('rail.'+tag,'窗台' if s<0 else '上框',zero,-.15,CENTER+s*.465*H,(.856,0),.1,.07*H,frame)
    # 铰链在外表面。给转动留出分缝，避免扇背扫入右框。
    mid, span = (.428,-.005),(.856,-.010)
    hh = .86*H-.006
    piece('paper','整扇纸面',mid,.05,0,span,.052,hh,paper,leaf=True)
    for side,sign in (('front',-1),('back',1)):
        for s,tag in ((-1,'L'),(1,'R')):
            for kind,off,bar,short in (('cross',.23,.035,False),('ring',.365,.042,True)):
                key = f'{side}.{kind}.{tag}'
                # 先横后竖，两层只在相接面贴合。内外两面保留相同的可选窗格。
                piece(key+'.h','窗格横档',mid,.05+sign*.032,s*off*H,
                      (.772,0) if short else span,.012,bar*H,grid,leaf=True)
                piece(key+'.v','窗格竖档',(.428+s*off,-.005),.05+sign*.044,0,
                      (bar,0),.012,.772*H if short else hh,grid,leaf=True)


def activate(key):
    scene = bpy.context.scene
    if scene.get('window_project') != ROOT_ID:
        raise ValueError('不是本次独立拆窗试验')
    layer = scene.view_layers[VIEWS[key][0]]
    bpy.context.window.view_layer = layer
    layer.update()
    return layer


def _view(scene):
    for area in bpy.context.screen.areas:
        if area.type != 'VIEW_3D':
            continue
        space = area.spaces.active
        space.shading.type = 'SOLID'
        space.shading.color_type = 'TEXTURE'
        space.shading.light = 'STUDIO'
        space.shading.show_cavity = True
        space.overlay.show_floor = space.overlay.show_axis_x = space.overlay.show_axis_y = False
        space.overlay.show_relationship_lines = False
        view = space.region_3d
        view.view_rotation = Vector((-.26,1.,-.13)).to_track_quat('-Z','Y')
        view.view_location = (1.17,-.15,2.506)
        view.view_perspective = 'ORTHO'
        view.view_distance = 6.42
    text = bpy.data.texts.new('点此读开窗方法.txt')
    text.write('右上角切换视图层。① 是整窗，② 是拆开的原宽窗，③ 和 ④ 只换同一处的灯。\n'
               '在 ③ 或 ④ 里选右侧线框，按 G X 再输入 -0.10 并回车，净宽从 2.04 变为 1.84 米。\n'
               '净宽可在 1.26 至 2.18 米之间调节。另一侧移动同样距离，中心不动。\n'
               '选左侧圆环，按 R Z 转动窗扇。Alt R 合上。角度从 −85° 到 0°。\n'
               '原生窗格在贴图上。点原生件只能整窗改。拆窗保留双面窗格和活动缝，墙板底色省略木纹。\n'
               '只在副本试改。本地样板不代表游戏内可以开合。')
    scene['window_help'] = text.name


def make_study():
    """仅允许在测试启动器的新后台空白工厂工程构建。"""
    import os
    if (not bpy.app.background or bpy.data.filepath or not os.environ.get('S4_NATIVE_SCRATCH')
            or {o.type for o in bpy.data.objects} != {'MESH','CAMERA','LIGHT'}
            or len(bpy.data.objects) != 3):
        raise ValueError('只在独立空白后台工程新建拆窗试验')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    scene.name = '拆窗试验 · 同一位置切换视图层'
    scene.unit_settings.system = 'METRIC'
    scene['window_project'] = ROOT_ID
    scene['window_lineage'] = uuid4().hex
    cols = {k:bpy.data.collections.new(v) for k,v in COLS.items()}
    for col in cols.values(): scene.collection.children.link(col)
    _fixture(cols)
    _split(cols['fixed'],'fixed',W,0.)
    _split(cols['edit'],'edit',2.04,-55.)
    for i,(key,(title,version,bulb)) in enumerate(VIEWS.items()):
        view = scene.view_layers.new(title) if i else scene.view_layers[0]
        view.name = title
        for group,col in cols.items():
            view.layer_collection.children[col.name].exclude = group not in ('common',version,bulb)
    _view(scene)
    table = {}
    links = {}
    cache = {}
    for o in scene.objects:
        if o.type!='MESH': continue
        uid = o['window_uid']
        links[uid] = o
        table[o['window_id']] = dict(uid=uid, owner=o['window_owner'], origin=o['window_origin'],
             collection=o.users_collection[0].name, asset=o.get('official_prefab_id'),
             mesh=_mesh_digest(o.data),material=_material_digest(o.data.materials[0],cache))
    scene['window_table'] = serialize(table).decode('utf8')
    scene['window_links'] = links
    layer = activate('edit')
    control = next(o for o in layer.objects if o.get('window_role')=='width')
    control.select_set(True)
    layer.objects.active = control
    return scene


def snapshot():
    """只读当前视图层。未登记对象、同号副本、手改网格和原生贴图不能静默重置。"""
    scene = bpy.context.scene
    layer = bpy.context.view_layer
    if scene.get('window_project')!=ROOT_ID or layer.name not in {v[0] for v in VIEWS.values()}:
        raise ValueError('需要独立拆窗试验的视图层')
    _,version,bulb = next(v for v in VIEWS.values() if v[0]==layer.name)
    expected = {COLS[k] for k in ('common',version,bulb)}
    table,links = json.loads(scene['window_table']),scene['window_links']
    layer.update()
    deps = bpy.context.evaluated_depsgraph_get()
    rows,cache = {},{}
    for ob in layer.objects:
        if ob.type=='EMPTY' and ob.get('window_role'): continue
        key = ob.get('window_id')
        if key not in table or key in rows or links.get(table[key]['uid'])!=ob:
            raise ValueError('出现未知物件、同号副本或替换过的绑定')
        ref = table[key]
        if (not ob.visible_get() or ob.hide_render or ob.get('window_uid')!=ref['uid']
                or ob.get('window_owner')!=ref['owner'] or ob.get('window_origin')!=ref['origin']
                or [c.name for c in ob.users_collection]!=[ref['collection']]
                or ob.get('official_prefab_id')!=ref['asset'] or len(ob.data.materials)!=1
                or ob.modifiers or ob.data.shape_keys or _mesh_digest(ob.data)!=ref['mesh']):
            raise ValueError(f'{key} 的实物、归属或可见性已改变，请保留此副本单独核对')
        material = ob.data.materials[0]
        mat_sha = _material_digest(material,cache)
        asset = ref['asset']
        if asset and mat_sha!=ref['material']:
            raise ValueError('原生整件的材质被修改，保留现场 '+key)
        colour = None if asset else hexcolor(base_color(material))
        ev = ob.evaluated_get(deps)
        matrix = np.asarray(ev.matrix_world)
        row = dict(owner=ref['owner'],uid=ref['uid'],origin=ref['origin'],origin_uid=table[ref['origin']]['uid'],
                   label=ob.name,mesh=ref['mesh'],material=mat_sha,solid=bool(ob['window_solid']),
                   asset=int(asset) if asset else None, colour=colour, matrix=matrix.tolist(),
                   triangles=len(ev.data.loop_triangles), anchor=ob.get('window_anchor'))
        rows[key] = row
    if set(rows)!={k for k,v in table.items() if v['collection'] in expected}:
        raise ValueError('视图层出现缺件或混入其他状态')
    return dict(project_id=ROOT_ID,lineage_id=scene['window_lineage'],view=layer.name,
                parts=rows,in_game_verified=False)


def request(source):
    """将实物快照转给第四阶段通用离线入口，保留可追溯的源件编号。"""
    parts = []
    for k,r in sorted(source['parts'].items()):
        asset = r['asset']
        matrix = np.array(r['matrix'])
        parts.append(dict(part_id=k,owner_id=r['owner'],source_uid=r['uid'],
            source_part_id=r['origin'],source_origin_uid=r['origin_uid'],
            kind='native' if asset else 'primitive',prefab_id=asset or 10009001,
            protected=r['owner'] in ('door','hook','base'),world_matrix=matrix[BASIS][:,BASIS].tolist(),
            appearance={} if asset else {'color':'#'+r['colour']},
            collision=dict(is_active=r['solid'],penetrable=not r['solid'])))
    return dict(schema='stage3.request.v1',project_id=source['project_id'],lineage_id=source['lineage_id'],
                revision=source['revision'],variant=source['view'],mode='grouped',max_per_host=999,
                glb_basis='project_yup',parts=parts,source_sha256=digest(serialize(source)),
                in_game_verified=False)
