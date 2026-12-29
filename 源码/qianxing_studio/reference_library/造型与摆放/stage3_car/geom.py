"""车身建模通用件。米制 Z 向上，-X 是车头，-Y 为展示侧。"""
import json
from math import sin, cos, pi, sqrt

import bpy
from mathutils import Vector, Matrix


def linear(hexcode):
    def cv(v):
        v = int(v, 16) / 255
        return v / 12.92 if v <= .04045 else ((v + .055) / 1.055) ** 2.4
    return tuple(cv(hexcode[i:i+2]) for i in (0, 2, 4))


def finish(title, color, metal=0., rough=.32, coat=0., light=0., glazing=False):
    m = bpy.data.materials.new(title)
    m.use_nodes = True
    rgb = linear(color)
    m.diffuse_color = (*rgb, .27 if glazing else 1.)
    m.metallic = metal
    m.roughness = rough
    node = m.node_tree.nodes.get('Principled BSDF')
    for key, value in {
        'Base Color': (*rgb, 1.), 'Metallic': metal, 'Roughness': rough,
        'Coat Weight': coat, 'Coat Roughness': .14,
        'Emission Color': (*rgb, 1.), 'Emission Strength': light
    }.items():
        node.inputs[key].default_value = value
    if glazing:
        node.inputs['Transmission Weight'].default_value = .87
        node.inputs['IOR'].default_value = 1.46
        nt = m.node_tree
        mix = nt.nodes.new('ShaderNodeMixShader')
        transparent = nt.nodes.new('ShaderNodeBsdfTransparent')
        mix.inputs[0].default_value = .45
        nt.links.new(node.outputs[0], mix.inputs[1])
        nt.links.new(transparent.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], nt.nodes['Material Output'].inputs[0])
    return m


def materials():
    return {
        'paint':finish('车漆 · 深湾青','157978', .38,.225,.55),
        'roof':finish('顶漆 · 温瓷白','F4E4C3',.22,.24,.5),
        'trim':finish('细边 · 浅镍','D0D3C9',.82,.20,.22),
        'bright':finish('刃边 · 亮铬','E4E9EC',.92,.135,.3),
        'brass':finish('识别色 · 蜜铜','D99552',.67,.24,.4),
        'night':finish('消光深靛','101B24',.16,.34),
        'shadow':finish('缝 · 石墨','0B1015',.05,.57),
        'rubber':finish('橡胶 · 暗灰','222C33',.02,.54),
        'vent':finish('格栅 · 蓝黑镀层','263942',.55,.26),
        'glass':finish('风挡 · 青灰夹层','B1DBE2',.07,.12,.38,glazing=True),
        'mirror':finish('镜面 · 水银','98BDC3',.94,.07,.7),
        'lens':finish('灯芯 · 暖瓷','FFEAC2',.12,.16,.44,.48),
        'spark':finish('灯丝 · 象牙白','FFF3D8',.06,.13,.46,2.2),
        'red':finish('尾灯 · 石榴','CE241E',.2,.20,.52,.28),
        'cherry':finish('尾灯 · 深樱','720E1B',.31,.20,.6),
        'amber':finish('转向 · 琥珀','FF962F',.17,.21,.55,.64),
        'leather':finish('坐垫 · 焦糖皮','AF5C32',.02,.455,.11),
        'piping':finish('滚边 · 沙色','E1AF74',.05,.39,.08),
        'wood':finish('仪表板 · 胡桃','754127',.16,.34,.32),
    }


def lerp(a,b,t):
    return a + (b-a)*t


def clamp(t, lo=0., hi=1.):
    return min(hi,max(lo,t))


def steps(n,lo=0.,hi=1.):
    return [lerp(lo,hi,i/n) for i in range(n+1)]


def rounded(w,h,r,sub=6):
    r = min(r,w*.4999,h*.4999)
    for j,(sx,sy) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
        for t in steps(sub,j*pi/2,(j+1)*pi/2):
            yield sx*(w/2-r)+r*cos(t),sy*(h/2-r)+r*sin(t)


def offset(p, dx=0.,dy=0.,dz=0.):
    return p[0]+dx,p[1]+dy,p[2]+dz


def connect(n,m,wrap=False):
    return [(i*m+j,i*m+(j+1)%m,(i+1)*m+(j+1)%m,(i+1)*m+j)
            for i in range(n-1) for j in range(m if wrap else m-1)]


class Shop:
    def __init__(self, scene, instance):
        self.sc = scene
        self.instance = instance
        self.m = materials()
        self.parts = {}
        self.groups = {}
        self.c = bpy.data.collections.new('候选车 · '+instance)
        scene.collection.children.link(self.c)

    def group(self,key):
        if key not in self.groups:
            c = bpy.data.collections.new(key)
            self.c.children.link(c)
            self.groups[key] = c
        return self.groups[key]

    def tag(self,o,key,name,material=None,guide=None,owner=None):
        if key in self.parts:
            raise ValueError(key)
        self.parts[key] = o
        o.name = name
        o['s3_part'] = key
        o['s3_owner'] = owner or key.split('.')[0]
        o['s3_label'] = name
        o['s3_instance'] = self.instance
        o['s3_protected'] = False
        o['s3_source'] = 'stage3.design'
        if material:
            o.data.materials.append(self.m[material])
            o['s3_finish'] = material
        if guide is not None:
            o['s3_guide'] = json.dumps(guide,ensure_ascii=False,separators=(',',':'))
        return o

    def obj(self, data, key, name, material, guide, owner=None):
        o=bpy.data.objects.new(name,data)
        self.group(self.section).objects.link(o)
        return self.tag(o,key,name,material,guide,owner)

    def mesh(self,k,name,material,verts,faces,normal=None,smooth=True,guide=None,owner=None):
        m=bpy.data.meshes.new(name+' · 面')
        m.from_pydata(verts,[],faces)
        m.update()
        if normal and len(faces):
            n = Vector(normal)
            if sum(p.normal.dot(n)*p.area for p in m.polygons)<0.:
                m.flip_normals()
        if smooth:
            m.polygons.foreach_set('use_smooth',[True]*len(faces))
        return self.obj(m,k,name,material,guide,owner)

    def grid(self,k,name,material,rows,normal,thick=0.,bevel=0.,lod=(3,2),wrap=False,owner=None):
        n,m=len(rows),len(rows[0])
        guide={'type':'grid','shape':[n,m],'step':list(lod),'wrap':wrap,'thick':thick}
        o = self.mesh(k,name,material,[p for row in rows for p in row],connect(n,m,wrap),normal,True,guide,owner)
        if thick:
            mod = o.modifiers.new('真实内缘','SOLIDIFY')
            mod.thickness = thick
            mod.offset = -1.
            mod.use_even_offset = True
        if bevel:
            self.bevel(o,bevel,3)
        return o

    @staticmethod
    def bevel(o,r,seg=4):
        b=o.modifiers.new('圆角','BEVEL')
        b.width=r
        b.segments=seg
        b.limit_method='ANGLE'
        b.angle_limit=.53
        b.harden_normals=True
        n=o.modifiers.new('面板法线','WEIGHTED_NORMAL')
        n.keep_sharp=True
        return o

    def box(self,k,name,m,p,d,r=0.,angle=(0.,0.,0.),seg=5):
        x,y,z=[v/2 for v in d]
        vv=[(-x,-y,-z),(x,-y,-z),(x,y,-z),(-x,y,-z),(-x,-y,z),(x,-y,z),(x,y,z),(-x,y,z)]
        ff=[(3,2,1,0),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
        o=self.mesh(k,name,m,vv,ff,smooth=False,guide={'type':'box','size':d})
        o.location=p
        o.rotation_euler=angle
        if r:
            self.bevel(o,r,seg)
        return o

    def cyl(self,k,name,m,p,axis,r,depth,bevel=.002,seg=48):
        rx,ry = r if isinstance(r,(list,tuple)) else (r,r)
        vv=[(rx*cos(t),ry*sin(t),z) for z in (-depth/2,depth/2) for t in steps(seg,0.,2*pi)[:-1]]
        ff=connect(2,seg,True)+[tuple(reversed(range(seg))),tuple(range(seg,2*seg))]
        o=self.mesh(k,name,m,vv,ff,smooth=True,guide={'type':'cylinder','size':[rx*2,ry*2,depth]})
        o.data.polygons[-1].use_smooth=o.data.polygons[-2].use_smooth=False
        o.location=p
        o.rotation_euler = Vector(axis).to_track_quat('Z','Y').to_euler()
        if bevel:
            self.bevel(o,min(bevel,.49*depth,min(rx,ry)*.49),3)
        return o

    def tube(self,k,name,m,points,r,closed=False,step=4,bevres=3,owner=None):
        data=bpy.data.curves.new(name+' · 路径','CURVE')
        data.dimensions='3D'
        data.resolution_u=1
        data.bevel_depth=r
        data.bevel_resolution=bevres
        data.use_fill_caps=not closed
        data.twist_mode='MINIMUM'
        a=data.splines.new('POLY')
        a.points.add(len(points)-1)
        for v,p in zip(a.points,points):
            v.co=(*p,1.)
        a.use_cyclic_u=closed
        return self.obj(data,k,name,m,{'type':'tube','step':step},owner)

    def ring(self,k,name,m,c,axis,r,wire,seg=48,lod=5):
        x,y = r if isinstance(r,(tuple,list)) else (r,r)
        q = Vector(axis).to_track_quat('Z','Y')
        return self.tube(k,name,m,[tuple(Vector(c)+q@Vector((x*cos(t),y*sin(t),0))) for t in steps(seg,0.,2*pi)[:-1]],wire,True,lod)

    def panel(self,k,name,m,c,ax,w,h,r,d,bevel=.003):
        # 正面圆角矩形，轴向厚度独立于四角圆弧。
        uv=list(rounded(w,h,r))
        rows=[[(ax*s,y,z) for y,z in uv] for s in (-d/2,d/2)]
        n=len(uv)
        ff=connect(2,n,True)+[tuple(reversed(range(n))),tuple(range(n,2*n))]
        if ax<0: ff=[tuple(reversed(f)) for f in ff]
        o=self.mesh(k,name,m,rows[0]+rows[1],ff,smooth=False,guide={'type':'panel','size':[d,w,h],'r':r})
        o.location=c
        if bevel: self.bevel(o,min(bevel,d*.47),3)
        return o
