"""工坊与 BOSL2 通用锚定的接口。几何算法及署名见本目录各模块。
不直接改物件。批次沿用工坊自身的属性锁、联动、预演和撤销。
"""
import numpy as np
from .geometry import (CTR,UP,EPS,TWO,transform,matrix,geometry,find,size,from_to)
from .attachments import mate,sequence,named_part,attach_transform
from ...protocol.math3d import blender_euler_to_matrix,blender_matrix_to_euler


def _plain(data):
    if isinstance(data,np.ndarray):return data.tolist()
    if isinstance(data,np.generic):return data.item()
    if isinstance(data,dict):return {k:_plain(v) for k,v in data.items()}
    if isinstance(data,(tuple,list)):return [_plain(v) for v in data]
    return data


def _actual(part,obj,mode):
    k=part.shape if part.kind=='primitive' else ''
    if mode=='auto' and k in ('box','sphere','cylinder','cone','plane'):
        dims=np.array(part.size,dtype=float)
        if k=='sphere':return dict(r=dims/2)
        if k=='cylinder':return dict(r=dims[:2]/2,h=dims[2])
        if k=='cone':
            cone=dict(r1=dims[:2]/2,r2=0,h=dims[2])
            if part.scale[2]<0:cone.update(r1=0,r2=dims[:2]/2)
            return cone
        return dict(size=dims)
    if obj is None:raise ValueError(part.name+' 需要先同步到 Blender 或手动给 geom')
    if mode=='bounds':
        box=np.array([list(p) for p in obj.bound_box])*np.asarray(part.scale)
        if np.ptp(box,axis=0).max()<=EPS:raise ValueError('物件没有可计算的包围盒')
        return dict(size=np.ptp(box,axis=0),cp=(box.max(0)+box.min(0))/2)
    import bpy
    graph=bpy.context.evaluated_depsgraph_get()
    evaluated=obj.evaluated_get(graph)
    mesh=evaluated.to_mesh()
    if mesh is None:raise ValueError(part.name+' 无三维表面，请指定部位几何')
    try:
        vertices=np.empty(3*len(mesh.vertices),np.float32)
        mesh.vertices.foreach_get('co',vertices)
        vertices=vertices.reshape((-1,3))*np.asarray(part.scale)
        if not len(vertices):raise ValueError('网格为空。组合根需要手动给 geom 或指定带表面的件')
        # Blender 正面逆时针，BOSL2 VNF 正面顺时针。奇数次镜像已经翻转一次。
        step=-1 if np.prod(part.scale)>0 else 1
        faces=[list(p.vertices)[::step] for p in mesh.polygons]
        return dict(vnf=[vertices.tolist(),faces],cp='box',extent=mode!='intersect')
    finally:evaluated.to_mesh_clear()


def describe(spec,doc,obs,*,parent=False):
    uid=spec.get('id')
    part=None
    world=np.eye(4)
    if uid is not None:
        part=doc.parts.get(uid)
        if part is None or part.state=='deleted_by_user':raise ValueError('找不到构件 '+uid)
        world=transform(blender_euler_to_matrix(part.rotation_euler),part.location)
    raw=spec.get('geom',{})
    if part and not any(k in raw for k in ('size','r','r1','d','d1','vnf','region','path')) and spec.get('shape')!='point':
        raw={**_actual(part,obs.get(uid),spec.get('shape','auto')),**raw}
    g=geometry(raw)
    local=matrix(spec['T']) if 'T' in spec else np.eye(4)
    if parent and any(k in spec for k in ('anchor','spin','orient')):
        local=local@attach_transform(g,spec.get('anchor',CTR),spec.get('spin',0),spec.get('orient',UP))
    cavity=False
    if spec.get('part') is not None:
        g,cavity,t=named_part(spec.get('parts',[]),spec['part'],spec.get('index',0))
        local=local@t
    return part,g,world@local,local,cavity


def anchor_record(data,frame):
    normal=data[2]
    orient=from_to(UP,normal,data[3])
    m=frame@transform(orient,data[1])
    return dict(anchor=data[0],pos=data[1],orient=normal,spin=data[3],
                info=data[4] if len(data)>4 else {},matrix=m,world_pos=m[:3,3],world_dir=m[:3,2])


def _edit(child,target,copy):
    rot=target[:3,:3]
    if not (np.allclose(rot.T@rot,np.eye(3),atol=1e-6,rtol=0) and abs(np.linalg.det(rot)-1)<1e-6):
        raise ValueError('结果含缩放、镜像或剪切。请按实际米数定义 geom，部位 T 只传刚体变换')
    if not copy and (child.is_locked('position') or child.is_locked('rotation')):
        raise ValueError(child.name+' 已锁定，未移动')
    return dict(cmd='copy' if copy else 'edit',id=child.uid,position=target[:3,3],
                rotation=np.degrees(blender_matrix_to_euler(rot)))


def _inspect(g,W,r):
    rows=[]
    if r.get('all_anchors'):
        anchors=[[x,y,z] for z in ([0] if g[0] in TWO else [1,0,-1])
                 for y in (-1,0,1) for x in (-1,0,1)]+[v[0] for v in g[-1]]
    else:anchors=sequence(r.get('parent_anchor',CTR))
    for key in anchors:
        rows.append(anchor_record(find(key,g),W))
    out=dict(message=f'{g[0]} · {len(rows)} 个锚点',anchors=rows,size=size(g),operations=[])
    if 'edge' in r:
        from .primitives import edge_path
        out['edge_path']=edge_path(g,r['edge'])
    return out


def generate(doc,obs,r):
    parent,g,W,_,cavity=describe(r['parent'],doc,obs,parent=True)
    mode=r.get('mode','attach')
    if mode=='inspect':return _plain(_inspect(g,W,r))
    child=cg=None
    local=np.eye(4)
    if 'child' in r:
        child,cg,_,local,_=describe(r['child'],doc,obs)
        if mode=='attach' and 'child_anchor' not in r:
            r=dict(r,child_anchor='FRONT' if cg[0] in TWO else 'BOTTOM')
    elif r.get('child_anchor') is not None:raise ValueError('给定子锚点时也需要给子件')
    if parent is not None and child is not None and not r.get('copy'):
        cursor=parent
        visited=set()
        while cursor is not None and cursor.uid not in visited:
            if cursor.uid==child.uid:raise ValueError('子件是父件本身或其上级，不能移动。请改用独立的件')
            visited.add(cursor.uid)
            cursor=doc.parts.get(cursor.parent_uid)
    result=dict(message='',parent_type=g[0],size=size(g),placements=[],operations=[])
    if cg:result.update(child_type=cg[0],child_size=size(cg))
    inverse=np.linalg.inv(local)
    for M,info,edge,child_args in mate(g,cg,r,cavity):
        geom_target=W@M
        target=geom_target@inverse
        row=dict(parent=anchor_record(info,W),alignment=edge,matrix=target,geometry_matrix=geom_target)
        if cg:
            to=child_args.get('to')
            if to is not None:row['child']=anchor_record(find(to,cg),geom_target)
            row['alignment_anchor']=child_args.get('alignment',child_args.get('override'))
        if child is not None:
            op=_edit(child,target,r.get('copy',False) or len(result['operations'])>0)
            result['operations'].append(op)
        result['placements'].append(row)
    result['message']=f"BOSL2 · {g[0]}，{len(result['placements'])} 个位置，{len(result['operations'])} 项试摆。"
    return _plain(result)
