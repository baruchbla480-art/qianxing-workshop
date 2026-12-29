# 自家 441f40d · 文档/最终开发/依据/量原模型顶点.py。批量读取 accessor，归一化四元数。
from pathlib import Path
import json,struct,sys,glob,os
import numpy as np
def load(p):
    b=Path(p).read_bytes(); l,=struct.unpack_from('<I',b,12); j=json.loads(b[20:20+l]); o=20+l
    bl,=struct.unpack_from('<I',b,o); return j,b[o+8:o+8+bl]
CT={5120:'i1',5121:'u1',5122:'<i2',5123:'<u2',5125:'<u4',5126:'<f4'};N={'SCALAR':1,'VEC2':2,'VEC3':3,'VEC4':4,'MAT4':16}
def acc(j,bin,i):
    a=j['accessors'][i];v=j['bufferViews'][a['bufferView']];t=np.dtype(CT[a['componentType']]);n=N[a['type']]
    off=v.get('byteOffset',0)+a.get('byteOffset',0);st=v.get('byteStride',0) or t.itemsize*n
    return np.ndarray((a['count'],n), dtype=t, buffer=bin, offset=off, strides=(st,t.itemsize)).copy()
def nm(n):
    if 'matrix' in n: return np.array(n['matrix']).reshape(4,4).T
    M=np.eye(4);q=np.asarray(n.get('rotation',[0,0,0,1]),float);x,y,z,w=q/np.linalg.norm(q);s=n.get('scale',[1,1,1])
    R=np.array([[1-2*(y*y+z*z),2*(x*y-z*w),2*(x*z+y*w)],[2*(x*y+z*w),1-2*(x*x+z*z),2*(y*z-x*w)],[2*(x*z-y*w),2*(y*z+x*w),1-2*(x*x+y*y)]])
    M[:3,:3]=R*np.array(s);M[:3,3]=n.get('translation',[0,0,0]);return M
def walk(j,bin,i,P,out):
    n=j['nodes'][i];M=P@nm(n)
    if 'mesh' in n:
        for pr in j['meshes'][n['mesh']]['primitives']:
            v=acc(j,bin,pr['attributes']['POSITION']).astype(float); f=acc(j,bin,pr['indices']).reshape(-1,3) if 'indices' in pr else None
            out.append((n.get('name'),(np.c_[v,np.ones(len(v))]@M.T)[:,:3],f))
    for c in n.get('children',[]): walk(j,bin,c,M,out)
