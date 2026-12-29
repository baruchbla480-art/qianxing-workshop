"""同源接缝压力样本。只对已选中的两片徽记面按 UV 对应端点修正，拒绝全局焊接。"""
from __future__ import annotations

import numpy as np

from stage3_fallback.geometry import _access
from .source import require, unpack_glb, pack, surfaces, digest
from .parts import plate_frame


def append_accessor(doc,bin0,a,kind):
    a = np.ascontiguousarray(a,dtype='<u2' if kind=='SCALAR' else '<f4')
    b = a.tobytes()
    desc = {'type':kind,'componentType':5123 if kind=='SCALAR' else 5126,
            'count':len(a),'bufferView':len(doc['bufferViews'])}
    if kind=='VEC3':
        desc.update(min=a.min(0).tolist(),max=a.max(0).tolist())
    doc['accessors'].append(desc)
    doc['bufferViews'].append({'buffer':0,'byteOffset':len(bin0),'byteLength':len(b),
                               'target':34963 if kind=='SCALAR' else 34962})
    return len(doc['accessors'])-1,bin0+b+b'\0'*(-len(b)%4)


def stress_copy(blob,drift_mm=.08):
    """人工制造一条可量测的窄缝，原件没有这处缺陷。"""
    doc,binary = unpack_glb(blob)
    prim = doc['meshes'][0]['primitives'][24]
    ids = _access(doc,binary,prim['indices'],{'SCALAR'},indices=True).reshape(-1)
    attrs = prim['attributes']
    pos = _access(doc,binary,attrs['POSITION'],{'VEC3'})[ids].astype(float)
    uv = _access(doc,binary,attrs['TEXCOORD_0'],{'VEC2'})[ids]
    require(np.array_equal(uv[3:5],uv[[0,2]]),'测试原件对角关系已变')
    pos[3:5,:2] += drift_mm*.001/np.sqrt(2)
    attrs['POSITION'],binary = append_accessor(doc,binary,pos,'VEC3')
    attrs['TEXCOORD_0'],binary = append_accessor(doc,binary,uv,'VEC2')
    prim['indices'],binary = append_accessor(doc,binary,np.arange(6),'SCALAR')
    return pack(doc,binary)


def repair_badge(blob,primitive=24,held_face=0,limit_mm=.1):
    """保留一侧坐标，另一面只对位两个端点。保持 UV 索引分开，不吞掉颜色接缝。"""
    doc,binary = unpack_glb(blob)
    require(len(doc['nodes'])==1 and doc['nodes'][0]['mesh']==0 and held_face in (0,1),
            '此操作限单节点、已选定的两面矩形')
    target = surfaces(blob)[primitive]
    attrs = doc['meshes'][0]['primitives'][primitive]['attributes']
    require(len(target.f)==2 and target.uv is not None and 0<limit_mm<=.1 and
            set(attrs)=={'POSITION','TEXCOORD_0'},'目标不适用两面接缝对位')
    pos = _access(doc,binary,attrs['POSITION'],{'VEC3'}).copy()
    fixed = {tuple(target.uv[i]):int(i) for i in target.f[held_face]}
    free = {tuple(target.uv[i]):int(i) for i in target.f[1-held_face]}
    keys = sorted(set(fixed) & set(free))
    require(len(keys)==2 and np.all(abs(np.subtract(*keys))==1) and
            len(set(fixed.values()) | set(free.values()))==6,'对角端点不明确，保留原样')
    displacement = []
    for key in keys:
        p,q = fixed[key],free[key]
        distance = float(np.linalg.norm(target.v[p]-target.v[q])*1000)
        require(distance<=limit_mm,'接缝超过本次允许的对位范围')
        displacement.append(distance)
        pos[q] = pos[p]
    attrs['POSITION'],binary = append_accessor(doc,binary,pos,'VEC3')
    fixed_blob = pack(doc,binary)
    out = surfaces(fixed_blob)[primitive]
    plate_frame(out)
    require(np.array_equal(target.uv,out.uv) and np.array_equal(target.f,out.f) and
            np.array_equal(target.rgb,out.rgb) and
            np.array_equal(target.v[target.f[held_face]],out.v[target.f[held_face]]),
            '对位误改 UV、纹理、面索引或固定面')
    meta = {'artificial_slit':True,'before_mm':displacement,'after_mm':
            [float(np.linalg.norm(out.v[fixed[k]]-out.v[free[k]])*1000) for k in keys],
            'vertices_after':len(out.v),'physical_corners_after':len(np.unique(out.v,axis=0)),
            'uv_indices_remain_separate':True,'texture_and_held_face_preserved':True,
            'before_sha256':digest(blob),'after_sha256':digest(fixed_blob)}
    return fixed_blob,meta
