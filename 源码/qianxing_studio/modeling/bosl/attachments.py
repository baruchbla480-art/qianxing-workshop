"""BOSL2 attachments.scad: position, orient, attach, align, reorient, define_part.
Copyright (c) 2017-2019, Revar Desmera. BSD-2-Clause, ../../workshape/BOSL2-BSD.txt.
"""
import numpy as np
from .geometry import (CTR,RIGHT,UP,DOWN,FRONT,BACK,EPS,TWO,axis_rot,zrot,yrot,from_to,
    number,v3,unit,transform,matrix,signed_spin,geometry,find,legal,resolve,two_d_anchor)


def attach_transform(g,anchor=CTR,spin=0,orient=UP,*,to=None,override=None,alignment=None):
    is2=g[0] in TWO
    if to is not None:
        ref=find(to,g)
        pos=ref[1] if override is None else find(legal(override,g),g)[1]
        R=(zrot(spin)@from_to(ref[2],FRONT) if is2 else
           yrot(180)@zrot(-ref[3]-spin)@from_to(ref[2],UP))
    else:
        R=zrot(spin) if is2 else from_to(UP,orient,spin)
        if alignment is not None:anchor=legal(R.T@alignment,g)
        pos=find(anchor,g)[1]
    return transform(R,-R@v3(pos))


def named_part(rows,key,index=0):
    row=next((v for v in rows if v['name']==key),None)
    if row is None:raise ValueError('父件缺少部位 '+key)
    gs=row['geom']
    if isinstance(gs,dict):gs=[gs]
    poses=row.get('T',np.eye(4))
    if np.asarray(poses).ndim==2:poses=[poses]
    count=max(len(gs),len(poses))
    if not count or len(gs) not in (1,count) or len(poses) not in (1,count):
        raise ValueError('部位的 geom、T 必须同数或单个')
    inside=row.get('inside',False)
    if isinstance(inside,bool):inside=[inside]*count
    if len(inside)!=count or not all(isinstance(k,bool) for k in inside):raise ValueError('部位的 inside 数量不符')
    i=index%count
    return geometry(gs[i%len(gs)]),inside[i],matrix(poses[i%len(poses)])


def sequence(raw):
    if isinstance(raw,(list,tuple)):
        if not raw:raise ValueError('锚点列表不能为空')
        if isinstance(raw[0],(list,tuple,str,np.ndarray)):return raw
    return [raw]


def orient_at(anchor_data,is2,spin):
    d,angle=anchor_data[2:4]
    a=angle if spin is None else spin
    return zrot(a)@from_to(BACK,d) if is2 else from_to(UP,d,a)


def _orthogonal(face,edge):
    if isinstance(face,str) or isinstance(edge,str):raise ValueError('align 需要方向向量，不能用具名点')
    if np.max(np.abs(face*edge))>EPS:raise ValueError('对齐方向不可含有父锚点的同轴分量')


def _align(g,face,edge,data,inset,out,overlap,inside,cavity):
    _orthogonal(face,edge)
    factor=(-1 if inside else 1)*(-1 if cavity else 1)
    at=find(face+edge,g)
    if g[0] in TWO:
        inward=unit(data[1]-at[1],CTR)
    else:
        inward=sum((unit(data[1]-find(face+v*edge,g)[1],CTR) for v in np.eye(3)),CTR)
    step=overlap*(-1 if inside else 1)
    pos=at[1]+inset*inward+out*(data[2]-inward)-step*data[2]
    return transform(pos=pos),dict(alignment=edge-factor*face),[at[0],at[1],UP,*at[3:]]


def _reference(g):
    if g[0]=='conoid':return geometry(dict(r=2,h=2,axis=g[5]))
    if g[0]=='prismoid':return geometry(dict(size=[2,2,2],axis=g[4]))
    return geometry(dict(size=[2,2,2]))


def _spin(face,edge,pabs):
    if not np.any(edge):return 0.
    if np.abs(face).sum()==1:
        ref=BACK if np.array_equal(np.abs(face),UP) else UP
        return signed_spin(face,ref,edge)
    native_back=from_to(UP,pabs[2],pabs[3])@BACK
    return -180. if native_back@edge<0 else 0.


def _attach(g,face,edge,child,data,inset,out,overlap,inside,cavity,spin,norot):
    is2=g[0] in TWO
    if is2 and child is not None and spin!=0:raise ValueError('二维双锚点不能再指定 spin')
    if spin=='align' and edge is None:raise ValueError('spin=align 需要对齐方向')
    inside=bool(inside)!=bool(cavity)
    if child is None and (edge is not None or inside or inset or out):
        raise ValueError('需要给出子锚点才可使用内接、对齐或偏移')
    if edge is None and inset:raise ValueError('inset 需要 align')
    factor=-1 if inside else 1
    anchor_dir=factor*data[2]
    a_spin=data[3]
    if not is2 and inside and (isinstance(face,str) or not np.array_equal(np.abs(face),UP)):
        spin_dir=from_to(UP,-anchor_dir,a_spin)@BACK
        a_spin=signed_spin(anchor_dir,from_to(UP,anchor_dir)@BACK,spin_dir)
    ref=BACK if is2 else UP
    adjustment=inward=CTR
    pos=data[1]
    if edge is not None:
        _orthogonal(face,edge)
        if isinstance(child,str):raise ValueError('具名子件锚点不能与 align 合用')
        if np.any(edge):
            if g[0]=='conoid':
                unrotate=from_to(g[5],UP)
                if not any(np.allclose(np.abs(unrotate@u),UP,atol=EPS) for u in (face,edge)):
                    raise ValueError('锥柱曲边上对齐需沿轴向')
            elif g[0]=='spheroid':raise ValueError('球面锚点不能指定对齐边')
            elif np.abs(face).sum()==3:raise ValueError('角点不能继续往边对齐')
        pos=find(face+edge,g)[1]
        base=_reference(g)
        pabs=None if is2 else find(legal(face,base),base)
        if spin=='align':spin=_spin(face,edge,pabs)
        if is2:
            adjustment=from_to(-factor*face,child)@edge
            inward=from_to(face,ref)@edge
        else:
            cube=geometry(dict(size=[2,2,2]))
            cabs=find(legal(child,cube),cube)
            edge_local=zrot(-pabs[3]) @ from_to(pabs[2],UP) @ axis_rot(face,-spin) @ edge
            adjustment=from_to(UP,cabs[2],cabs[3]) @ yrot(0 if inside else 180) @ edge_local
            inward=yrot(180 if inside else 0) @ edge_local
    if np.linalg.norm(adjustment)<=EPS:override=child if inside else None
    else:override=child+adjustment
    delta=-overlap*ref-inset*inward+out*(inward+factor*ref*(-1 if cavity else 1))
    R=axis_rot(UP if is2 else anchor_dir,factor*spin)
    if not norot and not (np.linalg.norm(anchor_dir-ref)<=EPS and a_spin==0):
        R=R@from_to(ref,anchor_dir,a_spin)
    return transform(R,pos+R@delta),dict(to=child,override=override),[data[0],pos,*data[2:]]


def mate(parent,child,request,cavity=False):
    mode=request.get('mode','attach')
    is2=parent[0] in TWO
    if child is not None and mode in ('attach','align') and (child[0] in TWO)!=is2:
        raise ValueError('内外接与边对齐需要相同维数的几何说明')
    def direction(value,g):
        if value is None:return None
        a=resolve(value,g)
        return two_d_anchor(a) if g[0] in TWO and mode in ('attach','align') else a
    ca=direction(request.get('child_anchor',None),child) if child is not None else None
    edges=sequence(request.get('align',CTR if mode=='align' else None))
    face=request.get('parent_anchor',BACK if is2 else UP)
    spin=request.get('spin',None if mode=='orient' else 0)
    if spin is not None and spin!='align':spin=number(spin)
    if spin=='align' and mode!='attach':raise ValueError('spin=align 只用于 attach')
    inset,out,overlap=(number(request.get(k,0)) for k in ('inset','shiftout','overlap'))
    inside=request.get('inside',False)
    for f in sequence(face):
        parent_anchor=direction(f,parent)
        data=find(parent_anchor,parent)
        for e in edges:
            edge=direction(e,parent)
            info=data
            child_args={}
            if mode=='position':T=transform(pos=data[1])
            elif mode=='orient':T=transform(orient_at(data,is2,spin))
            elif mode=='align':
                T,child_args,info=_align(parent,parent_anchor,edge,data,inset,out,overlap,inside,cavity)
            elif mode=='attach':
                T,child_args,info=_attach(parent,parent_anchor,edge,ca,data,inset,out,overlap,inside,cavity,
                                          spin,request.get('norot',False))
            else:raise ValueError('未知对接方式 '+mode)
            if child is not None:
                child_spec=request.get('child',{})
                own=child_spec.get('anchor',CTR)
                own_spin=child_spec.get('spin',0)
                own_orient=child_spec.get('orient',UP)
                C=attach_transform(child,own,own_spin,own_orient,**child_args)
            else:C=np.eye(4)
            yield T@C,info,edge,child_args
