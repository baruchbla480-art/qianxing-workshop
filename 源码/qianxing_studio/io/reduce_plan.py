"""Read-only reduction proposals for a separately imported assembly.

Upstream semantics: 3D Model → GIA Converter 29932424, js/editor/picking.js,
js/editor/optimize.js and engine/convert/coalesce.js. GPL-3.0. The browser picker
depends on a Three.js WebGLRenderer. Reproject the actual Blender triangles into
CPU depth and identity buffers instead. This module never changes a document.
"""
from collections import defaultdict
from itertools import product
import json
import math
import os
from pathlib import Path
import subprocess
import numpy as np
from ..protocol.verifier import discover_node_exe


def _parameters(raw,parts):
    if not isinstance(raw,dict):raise ValueError('省件设置需要对象')
    mode=raw.get('mode','duplicate')
    fields={'duplicate':(), 'layer':(), 'merge':('tolerance',),'target':('target',),'hidden':('resolution',)}
    if not isinstance(mode,str) or mode not in fields:raise ValueError('省件请选择 duplicate、layer、merge、target 或 hidden')
    if set(raw)-{'mode','ids','keep',*fields[mode]}:raise ValueError('当前方式有不适用的省件参数')
    for k in ('ids','keep'):
        if k not in raw:continue
        v=raw[k]
        if (not isinstance(v,list) or (k=='ids' and not v) or any(not isinstance(i,str) or i not in parts for i in v)
                or len(v)!=len(set(v))):raise ValueError(f'{k} 必须是当前拼装稿内不重复的零件编号')
    if mode=='target' and (type(raw.get('target')) is not int or raw['target']<1):raise ValueError('请填写正整数目标件数')
    n=raw.get('resolution',512)
    if type(n) is not int or not 128<=n<=2048:raise ValueError('观察分辨率须为 128 到 2048 之间的整数')
    tol=raw.get('tolerance',0)
    if type(tol) not in (int,float) or not 0<=tol<=442:raise ValueError('合并色差应在 0 到 442 之间')
    return mode,set(raw.get('ids',parts)),set(raw.get('keep',()))


def _guard(p,ob,branch,edited,parents,keep):
    m=p.source_meta
    origin=m.get('assembly_origin',{})
    if p.kind!='primitive' or not origin or not m.get('source_guid') or p.cloned_from_uid:
        return '非原始拼装基础体'
    if any(not branch.get(k) or origin.get(k)!=branch[k] for k in ('project','revision','sha256')):
        return '拼装来源不一致'
    if p.uid in keep or p.params.get('qx_keep'):return '指定保留'
    if any(p.locks.values()) or origin.get('protected') or origin.get('piece',{}).get('manual'):
        return '锁定或原件受保护'
    if p.uid in edited or p.manual_override_fields or m.get('manual_origins') or p.params.get('qx_reduced_from'):
        return '已手改或编辑过'
    if p.uid in parents or p.anchors or p.link or p.gameplay_mounts or p.params.get('sockets'):
        return '有挂接或子件'
    if not p.is_static or not p.should_export() or not p.model_visible or p.state!='normal':
        return '动态、不可见或已排除'
    if p.shape in ('wire_box','wire_cylinder'):return '线框无可靠遮挡实面'
    if (ob is None or ob.type!='MESH' or ob.mode!='OBJECT' or ob.hide_get() or ob.hide_render
            or not ob.visible_get() or ob.parent or ob.constraints or ob.modifiers or ob.animation_data or ob.data.shape_keys):
        return '缺少可核对的静态实物'
    if (not p.mesh_digest or p.mesh_digest!=m.get('canonical_mesh') or
            not np.allclose(p.delta_location,0) or not np.allclose(p.delta_rotation_euler,0) or
            not np.allclose(p.delta_scale,1) or min(p.scale)<=0):
        return '几何或附加变换已改变'
    if not np.allclose(p.location,ob.matrix_world.translation,atol=1e-6,rtol=1e-7):
        return '实物和登记位置不符'
    return None


def _triangles(ob):
    mesh=ob.data
    mesh.calc_loop_triangles()
    xyz=np.empty(len(mesh.vertices)*3,np.float32)
    mesh.vertices.foreach_get('co',xyz)
    indices=np.empty(3*len(mesh.loop_triangles),np.int32)
    mesh.loop_triangles.foreach_get('vertices',indices)
    mat=np.asarray(ob.matrix_world,float)
    return (xyz.reshape((-1,3))@mat[:3,:3].T+mat[:3,3])[indices.reshape((-1,3))]


def _view(triangles,labels,center,rad,ray,n):
    """Perspective depth is reciprocal-linear in screen coordinates, double sided."""
    f=-np.asarray(ray,dtype=float)/np.linalg.norm(ray)
    u=np.cross(f,[0,0,1] if abs(f[2])<.99 else [0,1,0])
    u/=np.linalg.norm(u)
    v=np.cross(u,f)
    cam=(triangles-center)@np.stack([u,v,f],axis=1)
    cam[:,:,2]+=3*rad
    inv=1/cam[:,:,2]
    uv=(cam[:,:,:2]*inv[:,:,None]*(.5/math.tan(math.radians(20)))+.5)*n-.5
    bounds_lo=np.maximum(0,np.ceil(uv.min(1)).astype(np.int32))
    bounds_hi=np.minimum(n-1,np.floor(uv.max(1)).astype(np.int32))
    z=np.zeros((n,n),np.float64)
    owner=np.full((n,n),-1,np.int32)
    hit=np.zeros(int(labels.max())+1,bool)
    ties=set()
    d1=uv[:,1]-uv[:,0]
    d2=uv[:,2]-uv[:,0]
    area=d1[:,0]*d2[:,1]-d1[:,1]*d2[:,0]
    test=(abs(area)>1e-12)&(bounds_lo<=bounds_hi).all(axis=1)
    for j in np.flatnonzero(test):
        x0,y0=map(int,bounds_lo[j])
        x1,y1=map(int,bounds_hi[j]+1)
        a=uv[j,0]
        x=np.arange(x0,x1)[None,:]-a[0]
        # Bound temporary arrays independently of render size.
        for start in range(y0,y1,128):
            end=min(start+128,y1)
            y=np.arange(start,end)[:,None]-a[1]
            s=(x*d2[j,1]-y*d2[j,0])/area[j]
            t=(y*d1[j,0]-x*d1[j,1])/area[j]
            inside=(s>=-1e-9)&(t>=-1e-9)&(s+t<=1+1e-9)
            if not inside.any():continue
            idx=labels[j]
            hit[idx]=True
            cell=np.s_[start:end,x0:x1]
            depth=z[cell]
            a0,a1,a2=inv[j]
            q=a0+s*(a1-a0)+t*(a2-a0)
            equal=inside&(abs(q-depth)<1e-9/rad)&(owner[cell]!=idx)
            if equal.any():
                ties.add(int(idx))
                ties.update(map(int,np.unique(owner[cell][equal])))
            front=inside&(q>depth)
            depth[front]=q[front]
            owner[cell][front]=idx
    pixels=np.bincount(owner.ravel()+1,minlength=len(hit)+1)[1:]
    return pixels,hit,ties


def _visibility(objects,resolution):
    keys=list(objects)
    arrays=[_triangles(objects[k]) for k in keys]
    if not arrays or not any(map(len,arrays)):raise ValueError('没有可从26向观察的静态工作面')
    labels=np.repeat(np.arange(len(keys),dtype=np.int32),[len(a) for a in arrays])
    triangles=np.concatenate(arrays)
    if not np.isfinite(triangles).all():raise ValueError('遮挡计算遇到无效顶点')
    pts=triangles.reshape(-1,3)
    center=(pts.min(0)+pts.max(0))*.5
    rad=max(.1,float(np.linalg.norm(pts-center,axis=1).max()))
    seen=set()
    covered=set()
    ambiguous=set()
    views=[]
    for ray in product((-1,0,1),repeat=3):
        if ray==(0,0,0):continue
        pixels,hits,ties=_view(triangles,labels,center,rad,ray,resolution)
        ids=np.flatnonzero(pixels)
        seen.update(map(int,ids))
        covered.update(map(int,np.flatnonzero(hits)))
        ambiguous.update(ties)
        views.append(dict(direction=list(ray),pixels={keys[j]:int(pixels[j]) for j in ids}))
    # Pixel centres can straddle a narrow aperture. For would-be deletions
    # trace exact rays to the real centre and exposed extrema from the same
    # camera positions before proposing removal. A hit can only keep a part.
    rescued=[]
    candidates=covered-seen-ambiguous
    if candidates:
        from mathutils.bvhtree import BVHTree
        tree=BVHTree.FromPolygons(pts.tolist(),np.arange(len(pts)).reshape(-1,3).tolist(),all_triangles=True)
        for j in sorted(candidates):
            cloud=arrays[j].reshape(-1,3)
            mid=(cloud.min(0)+cloud.max(0))*.5
            indices=np.unique(np.r_[cloud.argmin(0),cloud.argmax(0)])
            targets=[mid,*((cloud[indices]+mid)*.5)]
            for view in views:
                ray=np.asarray(view['direction'],float)
                eye=center+3*rad*ray/np.linalg.norm(ray)
                for target in targets:
                    point,_,index,_=tree.ray_cast(eye,target-eye)
                    if index is not None and labels[index]==j:
                        seen.add(j)
                        rescued.append(dict(id=keys[j],direction=view['direction'],point=list(point)))
                        break
                if j in seen:break
    def ids_for(indices):return [keys[j] for j in sorted(indices) if j>=0]
    return dict(resolution=resolution,center=center.tolist(),radius=rad,angle=40,views=views,
                slit_probes=rescued,
                visible=ids_for(seen),hidden=ids_for(covered-seen-ambiguous),
                unresolved=ids_for((set(range(len(keys)))-covered)|(ambiguous-seen)))


def _style(p):
    return (p.prefab_id,p.parent_uid,p.collision,p.climbable,p.out_of_range_display_mode,p.enable_out_of_range_run,
            tuple(sorted((k,v) for k,v in p.appearance.items() if k not in ('color','color_argb','color_rgb'))))


def _thin(p):
    return p.shape in ('plane','triangle_patch') or p.shape=='box' and min(p.scale)<=.01


def _layer(records,parts,notes):
    """Use the editor's manual thin-sheet resolver with Blender world metres."""
    ids=[k for k in records if _thin(parts[k])]
    notes.append('只对本次可改薄片分层，可能改变前后顺序和接缝。请同时看正、反面和邻件。完全重复件另用去重检查。')
    if len(ids)<2:return {}
    if len(ids)>400:notes.append('同面密集区超过400件时原算法可能跳过。请缩小到疑似冲突的相邻件。')
    placements=[]
    for key in ids:
        p=parts[key]
        item=records[key]
        rot=item['axes'].copy()
        scale=item['scale'].copy()
        if p.shape=='triangle_patch':
            kind='triangle'
            rot[:,1]*=-1
            scale*=[.1,2.7,1.3]
        else:
            kind='plane' if p.shape=='plane' else 'square'
            normal=2 if kind=='plane' else int(np.argmin(scale))
            axes=[(normal+1)%3,normal,(normal+2)%3]
            rot=rot[:,axes]
            scale=scale[axes]
        placements.append(dict(kind=kind,position=dict(zip('xyz',item['at'].tolist())),
                               rotation=rot.tolist(),scale=dict(zip('xyz',scale.tolist()))))
    node=discover_node_exe()
    if not node:raise ValueError('薄片防闪烁需要本机 Node，请检查 QIANXING_NODE。')
    script=Path(__file__).parent/'surface_engine'/'layer.mjs'
    env={k:v for k,v in os.environ.items() if k.upper() not in {'NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS'}}
    env['NODE_DISABLE_COMPILE_CACHE']='1'
    try:
        proc=subprocess.run([str(node),str(script)],cwd=script.parent,env=env,capture_output=True,timeout=120,
                           input=json.dumps(placements,allow_nan=False).encode('ascii'),
                           creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (subprocess.TimeoutExpired,OSError) as exc:
        raise ValueError('薄片防闪烁超时或本机 Node 启动失败，请缩小选择范围并检查环境。') from exc
    if proc.returncode:raise ValueError('本机薄片防闪烁没有返回可用结果，请检查引擎文件。')
    result=json.loads(proc.stdout)
    pos=np.asarray(result['positions'],float)
    if pos.shape!=(len(ids),3) or not np.isfinite(pos).all():raise ValueError('防闪烁返回了无效位置')
    if result['unresolved']:notes.append('分层后仍检测到同面冲突，建议分区检查。')
    if any(np.linalg.norm(row-records[k]['at'])>.01 for k,row in zip(ids,pos)):
        notes.append('多层叠加后有薄片移动超过1厘米，请检查外形。')
    return {k:row for k,row in zip(ids,pos) if np.linalg.norm(row-records[k]['at'])>1e-8}


def _weight(p,scale):
    x,y,z=map(abs,scale)
    if p.shape=='triangle_patch':return 2.7*1.3*y*z*.5
    if p.shape=='plane':return x*y
    return max(x*y,x*z,y*z)


def _merge(records,parts,tol,drop,target):
    """Merge full shared faces only. Never bridge grid holes or exceed a native axis."""
    for axis in (0,1,2):
        groups=defaultdict(list)
        for uid,item in records.items():
            p=parts[uid]
            if p.shape not in ('plane','box') or (p.shape=='plane' and axis==2):continue
            axes=item['axes']
            pos=axes.T@item['at']
            scale=item['scale']
            other=[j for j in range(3) if j!=axis]
            key=(_style(p),tuple(np.round(axes,6).flat),tuple(np.round(pos[other],6)),tuple(np.round(scale[other],6)))
            groups[key].append((pos[axis]-scale[axis]/2,pos[axis]+scale[axis]/2,uid))
        for group in groups.values():
            prev=None
            for a,b,uid in sorted(group):
                if len(records)<=target:return
                row=records[uid]
                if prev is not None and abs(a-end)<1e-6 and b-start<=50:
                    first=records[prev]
                    delta=np.linalg.norm(first['rgb']-row['rgb'])
                    # Check every member against the surviving colour, even after multiple passes.
                    if (delta<=tol and all(np.linalg.norm(first['rgb']-c)<=tol for c in row['colors'])
                            and np.allclose(first['axes'],row['axes'],rtol=0,atol=1e-7)):
                        first['at']+=first['axes'][:,axis]*(b-end)*.5
                        first['scale'][axis]=b-start
                        first['colors'].extend(row['colors'])
                        first['members'].extend(row['members'])
                        drop(uid,'同色相邻合并' if not delta else '近色相邻合并',into=prev,tolerance=tol)
                        end=b
                        continue
                prev,start,end=uid,a,b


def make(doc,obs,options):
    branch=doc.settings.get('qx_branch')
    if not isinstance(branch,dict) or not branch.get('sha256'):
        raise ValueError('请先用已核对的 GIA 另存可编辑拼装，不能对原稿执行省件')
    parts={p.uid:p for p in doc.active_parts() if p.kind not in ('group','light','environment')}
    mode,want,keep=_parameters(options,parts)
    edited={x['uid'] for h in doc.history if not h.undone for x in h.changes
            if x.get('uid') and x.get('change_kind')!='add_part'}
    parents={p.parent_uid for p in doc.active_parts() if p.parent_uid}
    records={}
    protected={}
    for k,p in parts.items():
        ob=obs.get(k)
        reason=_guard(p,ob,branch,edited,parents,keep)
        if not reason and mode=='hidden' and p.appearance.get('fill_material')==6710:
            reason='冰材质不作可靠遮挡'
        if not reason and p.parent_uid:
            parent=doc.parts.get(p.parent_uid)
            if (parent is None or parent.kind!='group' or not parent.is_static or any(parent.locks.values())
                    or parent.manual_override_fields or parent.uid in edited):reason='所属组受保护'
        if reason:
            protected[k]=reason
            continue
        matrix=np.asarray(ob.matrix_world,float)
        basis=matrix[:3,:3]/np.asarray(p.scale)
        if not np.allclose(basis.T@basis,np.eye(3),rtol=0,atol=1e-6):
            protected[k]='非正交变换'
            continue
        rgb=np.array(list(bytes.fromhex(p.appearance['color'][1:])),float)
        records[k]=dict(at=np.array(p.location,float),axes=basis,scale=np.array(p.scale,float),
                        rgb=rgb,colors=[rgb],members=[k])
    vis={}
    notes=['仅对可编辑拼装副本提出试改。请先看删改清单和画面，再由作者决定是否采用。']
    if mode=='hidden' and records:
        vis=_visibility({k:obs[k] for k in records},options.get('resolution',512))
        if vis['slit_probes']:notes.append(f"有 {len(vis['slit_probes'])} 件在细缝射线中可见，已保留。")
        notes.append('26个外部方向可见性只覆盖可核对的静态拼装件，内部、狭缝和其他角度可能看见候选。无投影及深度重合的未决件保留。')
    records={k:v for k,v in records.items() if k in want}
    before=len(want)
    locked=before-len(records)
    removed=[]
    changes=[]
    def describe(uid):
        p=parts[uid]
        return dict(id=uid,name=p.name,shape=p.shape,color=p.appearance['color'],position=list(p.location),
                    scale=list(p.scale),rotation_radians=list(p.rotation_euler),collision=p.collision,
                    climbable=p.climbable,origin=p.source_meta['assembly_origin']['piece'])
    def drop(uid,reason,**details):
        removed.append(dict(describe(uid),reason=reason,**details))
        del records[uid]
    shifted={}
    if mode=='layer':
        shifted=_layer(records,parts,notes)
    elif mode=='hidden':
        for k in vis.get('hidden',()):
            if k in records:drop(k,'26向均被遮挡')
    elif mode=='duplicate':
        same={}
        for k in list(records):
            p=parts[k]
            if not _thin(p):continue
            # Compare the actual complete geometry, including thickness and rotated pivot.
            xyz=np.unique(np.round(_triangles(obs[k]).reshape(-1,3),7),axis=0)
            if not len(xyz):continue
            key=_style(p),p.appearance['color'],tuple(map(tuple,xyz))
            if key in same:drop(k,'同色同材质薄片完全重合',into=same[key])
            else:same[key]=k
    else:
        target=options['target'] if mode=='target' else 0
        for tol in ([0,12,24,48,96] if mode=='target' else [options.get('tolerance',0)]):
            if len(records)+locked<=target:break
            _merge(records,parts,tol,drop,target-locked)
        if mode=='target':
            notes.append('目标模式先逐档合并，再按最大面面积从小到大移除。可能改变轮廓、颜色、通行、碰撞或攀爬。')
            for uid in sorted(records,key=lambda k:(_weight(parts[k],records[k]['scale']),k)):
                if len(records)+locked<=target:break
                drop(uid,'按目标省掉小件',area=_weight(parts[uid],records[uid]['scale']))
    operations=[]
    for uid,item in records.items():
        if uid in shifted:
            pos=shifted[uid].tolist()
            changes.append(dict(describe(uid),reason='沿法线分层',new_position=pos,
                                shift_mm=round(float(np.linalg.norm(shifted[uid]-item['at'])*1000),4)))
            operations.append(dict(cmd='edit',id=uid,position=pos))
            continue
        if len(item['members'])<2:continue
        pos=item['at'].tolist()
        size=item['scale'].tolist()
        changes.append(dict(describe(uid),reason='合并相邻件',new_position=pos,new_scale=size,members=item['members']))
        operations.append(dict(cmd='edit',id=uid,position=pos,scale=size,params=dict(qx_reduced_from=item['members'])))
    operations.extend(dict(cmd='delete',id=row['id']) for row in removed)
    after=before-len(removed)
    if any(r.get('reason')=='近色相邻合并' for r in removed):notes.append('近色合并使用保留件的颜色。')
    if any(r['collision'] or r['climbable'] for r in [*removed,*changes]):notes.append('会影响有碰撞或可攀爬的零件，请先检查通行。')
    if protected:notes.append(f'未动受保护、已改或不符合条件的 {len(protected)} 件。')
    if mode=='target' and after>options['target']:notes.append(f"受保护件不能删除，比目标多 {after-options['target']} 件。")
    return dict(mode=mode,operations=operations,removed=removed,changes=changes,notes=notes,before=before,
                after=after,saved=len(removed),protected=protected,visibility=vis,project=doc.project_uid,revision=doc.revision)
