"""有方向、偏心和余隙的榫头与通榫眼。按旧工程 harbor/forms/joints.py 的横向和高度偏移。
母件外轮廓与通孔分环构造，孔壁共用顶点。没有藏在木料内部的相接封板。
"""
from math import cos,sin,radians
import numpy as np


def joint(*,beam_width=.2,beam_height=.2,tenon_length=.14,clearance=.004,piece='both',
          slot_axis='Y',slot_width=None,slot_height=None,slot_offset=(0,0),tilt=0,pullout=0):
    from .structure import number
    from ..workshape.forms import numeric
    for value in (beam_width,beam_height,tenon_length):
        number(value)
    number(clearance,0)
    number(pullout,0)
    if piece not in ('both','mortise','tenon') or slot_axis not in ('X','Y','Z'):
        raise ValueError('榫件类型应为 both、mortise、tenon，穿孔方向为 X、Y、Z')
    width = number(slot_width if slot_width is not None else beam_width*.36)
    height = number(slot_height if slot_height is not None else beam_height*.60)
    dims = np.array([width,height])/2
    skew = radians(number(tilt,-360,360))
    rotation = np.array([[cos(skew),sin(skew)],[-sin(skew),cos(skew)]])
    offset = numeric(slot_offset,'榫孔横向和高度偏移',(2,))
    half = np.array([beam_width,beam_height])/2
    corners = np.array([[-1,-1],[1,-1],[1,1],[-1,1]])
    opening = (corners*dims)@rotation+offset
    if not np.all(np.abs(opening)<half-1.e-6):
        raise ValueError('榫孔超出梁的边缘，请减小开口、倾角或偏移')
    if (dims-clearance).min()<=1.e-6:
        raise ValueError('榫头余隙已超过材料厚度')
    vertices,faces,components = [],[],[]
    def level(profile,z):
        base = len(vertices)
        vertices.extend(np.column_stack([profile,np.full(len(profile),z)]))
        return list(range(base,len(vertices)))
    def strip(a,b):
        for i in range(len(a)):
            j = (i+1)%len(a)
            faces.append([a[i],a[j],b[j],b[i]])
    if piece!='tenon':
        # 由榫眼中心向内外矩形的每个角发射一条射线。
        # 两环按同一极角切分，倾斜角很大时也不会交叉连面。
        rays = np.vstack((opening-offset,corners*half-offset))
        theta = np.unique(np.arctan2(rays[:,1],rays[:,0]).round(12))
        rays = np.column_stack([np.cos(theta),np.sin(theta)])
        outer_t = 1/np.max(rays/(np.where(rays>=0,half,-half)-offset),axis=1)
        inner_t = 1/np.max(np.abs(rays@rotation.T)/dims,axis=1)
        inner = offset+inner_t[:,None]*rays
        outer = offset+outer_t[:,None]*rays
        d = (tenon_length+clearance)/2
        a,b,c,e = level(outer,-d),level(outer,d),level(inner,d),level(inner,-d)
        strip(a,b)
        strip(b,c)
        strip(c,e)
        strip(e,a)
        components.append(dict(name='榫眼',role='mortise',first=0,count=len(faces)))
    if piece!='mortise':
        first = len(faces)
        profile = offset+(corners*(dims-clearance))@rotation
        low = level(profile,pullout-tenon_length/2)
        high = level(profile,pullout+tenon_length/2)
        strip(low,high)
        faces.extend([low[::-1],high])
        components.append(dict(name='榫头',role='tenon',first=first,count=len(faces)-first))
    axis = {'X':(2,0,1),'Y':(0,2,1),'Z':(0,1,2)}[slot_axis]
    info = dict(piece=piece,slot_axis=slot_axis,slot_offset=offset.tolist(),tilt=tilt,pullout=pullout,
                clearance_m=clearance,components=components,
                mortise_pocket=dict(width=width,height=height,depth=tenon_length+clearance),
                tenon=dict(name='Tenon',shape='box',size=[width-2*clearance,tenon_length,height-2*clearance]),
                summary=f'{slot_axis} 向通榫 · 倾角 {tilt:g}° · 单边余隙 {clearance*1000:g} 毫米')
    return np.array(vertices)[:,axis],faces,info

