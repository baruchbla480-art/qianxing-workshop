"""仅供项目的离线 Blender 子进程使用。构件不使用渡口的开间历史。"""
from pathlib import Path
import bpy
from mathutils import Vector
from harbor.model import digest, serialize, write


def process(args, sc, make, snap, get, put, save, d):
    if args['action'] == 'form_create':
        if bpy.data.filepath:
            raise ValueError('构件只在新建工程内构造')
        for ob in list(sc.objects):
            bpy.data.objects.remove(ob, do_unlink=True)
        sc.unit_settings.system = 'METRIC'
        sc.view_settings.view_transform = 'Standard'
        for row in args['rows']:
            ob = make(row['i'], row, row['uid'])
            # 单件改色不带走同色的其他构件。
            ob.data.materials[0] = ob.data.materials[0].copy()
        bpy.context.view_layer.update()
        points = [ob.matrix_world @ Vector(v) for ob in sc.objects for v in ob.bound_box]
        lo, hi = [Vector([f(col) for col in zip(*points)]) for f in (min, max)]
        for area in bpy.context.screen.areas:
            if area.type == 'VIEW_3D':
                space = area.spaces.active
                rv = space.region_3d
                rv.view_location = (lo + hi) / 2
                rv.view_distance = (hi - lo).length * 1.1
                rv.view_rotation = Vector((-.4, 1., -.36)).to_track_quat('-Z', 'Y')
                space.overlay.show_overlays = False
                space.shading.color_type = 'MATERIAL'
                space.shading.show_cavity = True
        put('identity', args['ident'])
        put('form', args['form'])
        put('basis', snap())
        save(Path(args['dest']))
    current = snap()
    if get('basis') != current:
        raise ValueError('工程含手改，保留工作稿，停止配方直出')
    if len({v['uid'] for v in current.values()}) != len(current):
        raise ValueError('构件身份重复')
    write(d/'result.json', dict(ident=get('identity'), form=get('form'),
          basis=digest(serialize(current)), parts={k: [v['uid'], v['m']] for k,v in current.items()}))
