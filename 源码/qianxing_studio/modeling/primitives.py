"""米制白模。原点是原件支点，尺寸按局部三轴量，与包围盒中心分开。"""
import math
import numpy as np
import bpy
import bmesh
from ..assets.native import indexed
from ..protocol import get_primitive_spec, primitive_local_scale_from_size_blender

def scaled(spec, size):
    return list(primitive_local_scale_from_size_blender(spec["name"],tuple(size)))

def canonical(spec, *, library=True):
    key = spec['name']
    if key == 'empty_host':
        return [],[],[]
    if key == 'plane':
        return [(-.5,-.5,0),(.5,-.5,0),(.5,.5,0),(-.5,.5,0)],[],[(0,1,2,3)]
    if key in ('box','wire_box'):
        v=[(x,y,z) for z in (-.5,.5) for x,y in ((-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5))]
        f=[(3,2,1,0),(4,5,6,7)]+[(i,(i+1)%4,(i+1)%4+4,i+4) for i in range(4)]
        if key=='wire_box':
            return v,sorted({tuple(sorted((a,b))) for face in f for a,b in zip(face,face[1:]+face[:1])}),[]
        return v,[],f
    if key == 'triangle_patch':
        h,w,d=spec['unit_size_blender']
        v=[(x,y,z) for x in (-h/2,h/2) for y,z in ((-w,0),(0,0),(0,d))]
        return v,[],[(2,1,0),(3,4,5),(0,1,4,3),(1,2,5,4),(2,0,3,5)]
    if library and key not in ('wire_cylinder',):
        try:
            v,f=indexed(spec['prefab_id'])
            return v.tolist(),[],f.tolist()
        except FileNotFoundError:
            pass
    n=spec.get('base_sides',36)
    if key=='sphere':
        b=bmesh.new()
        try:
            bmesh.ops.create_uvsphere(b,u_segments=36,v_segments=18,radius=.5)
            b.verts.index_update()
            return [tuple(x.co) for x in b.verts],[],[tuple(x.index for x in face.verts) for face in b.faces]
        finally:
            b.free()
    ring=[(.5*math.sin(2*math.pi*i/n),-.5*math.cos(2*math.pi*i/n)) for i in range(n)]
    v=[(x,y,-.5) for x,y in ring]
    f=[tuple(reversed(range(n)))]
    if key.endswith('pyramid') or key=='cone':
        v.append((0,0,.5))
        f.extend((i,(i+1)%n,n) for i in range(n))
    else:
        v.extend((x,y,.5) for x,y in ring)
        if key=='wire_cylinder':
            edges=[(i+z,(i+1)%n+z) for z in (0,n) for i in range(n)]
            return v,edges+[(i,i+n) for i in range(0,n,n//4)],[]
        f.append(tuple(range(n,2*n)))
        f.extend((i,(i+1)%n,(i+1)%n+n,i+n) for i in range(n))
    return v,[],f

def make_mesh(kind, *, library=True):
    spec=get_primitive_spec(kind,include_extra=True)
    v,e,f=canonical(spec,library=library)
    if not v:
        return None
    me=bpy.data.meshes.new(spec['zh'])
    try:
        me.from_pydata(v,e,f)
        me.update()
        if f:
            bm=bmesh.new()
            try:
                bm.from_mesh(me)
                if spec['name'] not in ('sphere','plane','box','triangle_patch'):
                    bmesh.ops.dissolve_limit(bm, angle_limit=1e-5, verts=list(bm.verts),edges=list(bm.edges))
                bmesh.ops.recalc_face_normals(bm,faces=list(bm.faces))
                bm.to_mesh(me)
            finally:
                bm.free()
            for face in me.polygons:
                face.use_smooth = (spec['name']=='sphere' or (spec['name'] in ('cylinder','cone') and abs(face.normal.z)<.99))
        me.update()
        return me
    except Exception:
        bpy.data.meshes.remove(me)
        raise
