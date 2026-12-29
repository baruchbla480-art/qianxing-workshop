"""GPL-3.0. 模型转千星 marchingcubes.js → Blender/NumPy. See SOURCE.md."""
import numpy as np
from itertools import product
from functools import lru_cache
from .table import CASES
from .grid import neighbours

CORNERS=((0,0,0),(1,0,0),(1,1,0),(0,1,0),(0,0,1),(1,0,1),(1,1,1),(0,1,1))
EDGES=((0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7))
RINGS=[[(dx,dy,dz,1./(1+dx*dx+dy*dy+dz*dz))
        for dz,dy,dx in product(range(-r,r+1),repeat=3) if max(abs(dx),abs(dy),abs(dz))==r] for r in range(4)]

def field_of(outside,smooth):
    field=outside.astype(np.float32)*2-1
    for _ in range(smooth):
        total=field.astype(np.float64)*2
        count=np.full(field.shape,2,np.uint8)
        for a,b in neighbours(3):
            total[a]+=field[b]
            total[b]+=field[a]
            count[a]+=1
            count[b]+=1
        total/=count
        field=total.astype(np.float32)
    return field

def surface(acc,origin,outside,options,info):
    """Reconstruct the crossing, interpolate colours, orient the surface outwards."""
    size=info['size']
    iso=options.get('iso_offset',0.)
    smooth=options.get('smooth',1)
    field=field_of(outside,smooth)
    if any((field.take((0,-1),axis=ax)<=iso).any() for ax in range(3)):
        # The upstream two-cell margin is too small for high positive offsets.
        if np.prod(np.asarray(outside.shape)+8)>24_000_000:
            raise ValueError('外扩曲面超出体素网格，请减少平滑或降低外扩偏移')
        field=field_of(np.pad(outside,4,constant_values=True),smooth)
        origin=origin-4*size
        acc={(x+4,y+4,z+4):row for (x,y,z),row in acc.items()}
        info['extra_padding']=4
    cubes=np.zeros(tuple(np.asarray(field.shape)-1),np.uint8)
    for index,delta in enumerate(CORNERS):
        selected=tuple(slice(d,d+n) for d,n in zip(delta,cubes.shape))
        cubes|=(field[selected].astype(np.float64)<iso).astype(np.uint8)<<index
    count=int(((cubes!=0)&(cubes!=255)).sum())
    if not count:raise ValueError('曲面完全消失，请减小平滑或提高等值偏移')
    if count>125000:raise ValueError('曲面超过十二万五千个相交格，请降低分辨率或分部件转换')
    info.update(smooth=smooth,iso_offset=iso,cells=count,uncolored_corners=0)
    @lru_cache(maxsize=65536)
    def corner_color(x,y,z):
        for ring in RINGS:
            color=np.zeros(3)
            total=0.
            faces=set()
            for dx,dy,dz,w in ring:
                row=acc.get((x+dx,y+dy,z+dz))
                if row is None:continue
                color+=row[0]*w
                faces.update(row[2])
                total+=w
            if total:return color/total,faces
        info['uncolored_corners']+=1
        return np.full(3,200.),set()

    @lru_cache(maxsize=65536)
    def crossing(a,b):
        fa,fb=float(field[a])-iso,float(field[b])-iso
        weight=.5 if abs(fa-fb)<1e-9 else fa/(fa-fb)
        pa=origin+(np.asarray(a)+.5)*size
        pb=origin+(np.asarray(b)+.5)*size
        ca,f1=corner_color(*a)
        cb,f2=corner_color(*b)
        return pa+(pb-pa)*weight,ca+(cb-ca)*weight,f1|f2

    tris=[]
    for z,y,x in np.argwhere(((cubes!=0)&(cubes!=255)).T).tolist():
        seq=CASES[cubes[x,y,z]]
        corners=[(x+dx,y+dy,z+dz) for dx,dy,dz in CORNERS]
        edges={}
        for i in set(seq):
            a,b=EDGES[i]
            # Shared edges resolve to the exact same crossing in both cells.
            edges[i]=crossing(*sorted((corners[a],corners[b])))
        for i in range(0,len(seq),3):
            u,v,w=(edges[j] for j in seq[i:i+3])
            # The source table points inwards for an interior marked negative.
            tris.append((np.array([u[0],w[0],v[0]]),(u[1]+v[1]+w[1])/3,sorted(u[2]|v[2]|w[2])))
    crossing.cache_clear()
    corner_color.cache_clear()
    pts=np.asarray([t[0] for t in tris])
    a,b,c=pts.transpose(1,0,2)
    normals=np.cross(b-a,c-a)
    volume=float(np.einsum('ij,ij->',a-origin,normals)/6)
    if volume<=0:raise ValueError('体素曲面方向或体积异常，请更换格长或等值偏移')
    info.update(triangles=len(tris),signed_volume=volume,degenerate=int((np.linalg.norm(normals,axis=1)==0).sum()))
    return tris
