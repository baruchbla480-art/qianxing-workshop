"""以米为单位的建模构件。Blender 世界坐标 +Z 向上，门外在 -Y，水在 +X。
一件物体一个稳定局部编号。网页、Blender、通路核验和转换共用这份几何。
"""
from __future__ import annotations

import math
from math import sin, cos, atan2, pi, hypot, sqrt
from functools import lru_cache
from itertools import product
import numpy as np

ZERO=(0.,0.,0.)
ONE=(1.,1.,1.)
PREFAB={'box':10009001,'ball':10009002,'cyl':10009008,'cone':10009009}
BASIS=[0,2,1,3]


def rot(rx=0.,ry=0.,rz=0.):
    a,b,c,d,e,f=cos(rx),sin(rx),cos(ry),sin(ry),cos(rz),sin(rz)
    return np.array([[e*c,e*d*b-f*a,e*d*a+f*b],[f*c,f*d*b+e*a,f*d*a-e*b],[-d,c*b,c*a]])


def matrix(p,d,r=ZERO):
    m=np.eye(4)
    m[:3,3]=p
    m[:3,:3]=rot(*r)*np.asarray(d)
    return m


def world(row):
    return np.array(row['m']).reshape(4,4)


def tx(points,m):
    return np.asarray(points) @ m[:3,:3].T + m[:3,3]


def cylinder_rings(rings, n=16, capped=True, phase=0.):
    """闭合回转体，rings 为自下至上的 (半径, 高度)。支持半径为零的尖顶。"""
    vs,fs,rows=[],[],[]
    for r,h in rings:
        line=[]
        if r==0:
            line=[len(vs)]*n
            vs.append([0.,0.,h])
        else:
            for j in range(n):
                t=phase+2*pi*j/n
                line.append(len(vs))
                vs.append([r*cos(t),r*sin(t),h])
        rows.append(line)
    for a,b in zip(rows,rows[1:]):
        for j in range(n):
            k=(j+1)%n
            if a[j]!=a[k]:fs.append([a[j],a[k],b[k]])
            if b[j]!=b[k]:fs.append([a[j],b[k],b[j]])
    if capped:
        for i in range(1,n-1):
            if rings[0][0]:fs.append([rows[0][0],rows[0][i+1],rows[0][i]])
            if rings[-1][0]:fs.append([rows[-1][0],rows[-1][i],rows[-1][i+1]])
    return vs,fs


def extrusion(points, thickness):
    """简单凸多边形在 XZ 平面，逆时针正面朝门外。"""
    if sum(p[0]*q[1]-q[0]*p[1] for p,q in zip(points,points[1:]+points[:1]))<0:
        points=list(reversed(points))
    n=len(points)
    vs=[[x,y,z] for y in (-thickness*.5,thickness*.5) for x,z in points]
    fs=[]
    for i in range(1,n-1):fs.extend([[0,i,i+1],[n,n+i+1,n+i]])
    for i in range(n):
        j=(i+1)%n
        fs.extend([[i,n+i,n+j],[i,n+j,j]])
    return vs,fs


@lru_cache(None)
def shape(kind):
    if kind=='box':
        return extrusion([(-.5,-.5),(.5,-.5),(.5,.5),(-.5,.5)],1.)
    if kind=='ball':
        return cylinder_rings([(0,-.5)]+[(.5*cos(i*pi/10),.5*sin(i*pi/10)) for i in range(-4,5)]+[(0,.5)],16)
    if kind=='cyl':return cylinder_rings([(.5,-.5),(.5,.5)],20)
    if kind=='cone':return cylinder_rings([(.5,-.5),(0,.5)],20)
    raise ValueError('未知几何 '+kind)


def geometry(row, assets=None):
    if row['k']=='native':
        a=assets[str(row['a'])]
        return np.asarray(a['v']).reshape(-1,3),np.asarray(a['tri']).reshape(-1,3)
    if row['k']=='mesh':return row['v'],row['f']
    return shape(row['k'])


def clean(values):
    return [round(float(x),8) for x in values]


class Kit:
    def __init__(self,code):
        self.code=code
        self.parts={}
        self.group='structure'
        self.label='主体'
        self.owner='body'
        self.collides=True
        self.flags={}

    def focus(self,group,owner,label,solid=True,**flags):
        self.group,self.owner,self.label,self.collides,self.flags=group,owner,label,solid,flags

    def add(self,key,kind,p,d,color,r=ZERO,**kw):
        if key in self.parts:raise ValueError('部位重号 '+key)
        if len(d)!=3 or min(d)<=0 or not np.isfinite([*p,*d,*r]).all():raise ValueError('构件尺寸无效 '+key)
        m=matrix(p,d,r)
        row=dict(i=key,k=kind,m=clean(m.ravel()),c=color.strip('#').upper(),
                 o=self.owner,l=self.label,g=self.group,solid=self.collides)
        row.update(self.flags)
        row.update(kw)
        self.parts[key]=row
        return row

    def box(self,key,p,d,color,r=ZERO,**kw):
        return self.add(key,'box',p,d,color,r,**kw)

    def ball(self,key,p,d,color,r=ZERO,**kw):
        return self.add(key,'ball',p,d,color,r,**kw)

    def cyl(self,key,p,d,color,r=ZERO,**kw):
        return self.add(key,'cyl',p,d,color,r,**kw)

    def cone(self,key,p,d,color,r=ZERO,**kw):
        return self.add(key,'cone',p,d,color,r,**kw)

    def native(self,key,p,scale,code,angle=0.,**kw):
        d=(scale,)*3 if isinstance(scale,(int,float)) else scale
        return self.add(key,'native',p,d,'FFFFFF',(0,0,angle),a=code,**kw)

    def beam(self,key,a,b,w,color,*,h=None,circle=False,**kw):
        x,y,z=(v-u for u,v in zip(a,b))
        rotz=atan2(y,x) if abs(x)+abs(y)>1e-10 else 0.
        return self.add(key,'cyl' if circle else 'box',[(u+v)/2 for u,v in zip(a,b)],
                        [w,h or w,hypot(x,y,z)], color,(0,atan2(hypot(x,y),z),rotz),**kw)

    def mesh(self,key,p,vf,color,r=ZERO,**kw):
        v,f=vf
        return self.add(key,'mesh',p,ONE,color,r,v=[clean(t) for t in v],f=[list(t) for t in f],**kw)

    def strip(self,key,points,w,color,**kw):
        for j,(a,b) in enumerate(zip(points,points[1:])):
            self.beam(f'{key}.{j:02}',a,b,w,color,**kw)

    def circle(self,key,p,radius,w,color,n=24,from_angle=0.,to_angle=2*pi,angle=0.,**kw):
        points=[]
        for j in range(n+1):
            a=from_angle+(to_angle-from_angle)*j/n
            points.append((p[0]+radius*cos(a)*cos(angle),p[1]+radius*cos(a)*sin(angle),p[2]+radius*sin(a)))
        self.strip(key,points,w,color,**kw)

    def rows(self):
        return list(self.parts.values())
