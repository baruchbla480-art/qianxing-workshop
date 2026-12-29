"""把导出时的实际范围、核对值和逐面来源随 .blend 保存。核验时不再读取当前选区。"""
from pathlib import Path
import hashlib
import numpy as np
from ..project.fingerprint import _digest
from .. import protocol as P
from ..config import checked_path

def owners(x):
    return list(x.get('source_ids') or [x['uid']])

def hit_sources(ids,lineage,world):
    """按实读输出的局部坐标确定击中的原板。交界上的两段都返回。"""
    if len(ids)<=1 or not lineage or not any('block_bounds' in s for s in lineage):
        return lambda point:ids
    if [s.get('part') for s in lineage]!=list(ids) or any('block_bounds' not in s for s in lineage):
        raise ValueError('合并件的原件区段和来源不符')
    bounds=np.asarray([s['block_bounds'] for s in lineage],float)
    if (bounds.shape!=(len(ids),2,3) or not np.isfinite(bounds).all() or
            np.any(bounds[:,0]>=bounds[:,1])):
        raise ValueError('合并件原件范围无效')
    inverse=np.linalg.inv(world)
    def locate(point):
        local=inverse[:3,:3]@point+inverse[:3,3]
        # Blender BVH 使用单精度，沿局部各轴换算舍入余量。
        eps=max(2.e-6,2.*float(np.max(np.spacing(np.abs(np.asarray(point,np.float32))))))
        margin=np.linalg.norm(inverse[:3,:3],axis=1)*eps
        matches=((bounds[:,0]-margin<=local)&(bounds[:,1]+margin>=local)).all(1)
        if not np.any(matches):raise ValueError('命中位置不属于登记的任何原件，请核对归并范围')
        return [ids[i] for i in np.flatnonzero(matches)]
    return locate

def flatten(v):
    if isinstance(v,(tuple,list)):
        for i in v:yield from flatten(i)
    elif v is not None:yield int(v)

def origin(doc,x):
    ids=owners(x)
    part=doc.parts[ids[0]]
    faces=list(flatten(x.get('face')))
    table=part.source_meta.get('face_origins') or []
    lineage=x.get('lineage')
    if lineage is None:
        if table and any(i>=len(table) or i<0 for i in faces):raise ValueError(part.name+' 的面来源已变化，请核对修改器')
        lineage=[table[i] for i in faces] if table else [dict(part=part.cloned_from_uid or part.uid,face=i) for i in faces]
        if not faces:lineage=table
    return dict(part=part.uid,parts=ids,face=x.get('face'),group=x['group'],lineage=lineage,
                copied_from=part.cloned_from_uid,manual=part.source_meta.get('manual_origins',[]),
                output=x['uid'],owner=x.get('owner'),template=x['row']['template_id'])

def fields(x):
    from ..assets import native
    row=x['row']
    pts=native.actual(row['template_id'])[0]
    if row['template_id']==10009003:
        pts=pts.copy()
        pts[:,2]=0
    return dict(native_hash=_digest(pts.round(7).tolist()),uid=x['uid'],group=x['group'],matrix=np.asarray(x['matrix']).tolist(),
                row=dict(row,appearance=row['appearance'].to_dict()),extra=x['extra'],
                **({'block_map':_digest(x['lineage'])} if len(owners(x))>1 and x.get('lineage') else {}),
                **{k:x[k] for k in ('source_ids','face','part_id','seam_piece','seam_offset') if x.get(k) is not None},
                guid=x.get('guid'),owner=x.get('owner'),model=_digest(np.asarray(x['world']).round(7).tolist()))

def transforms(rows):
    import bpy
    scale=bpy.context.scene.unit_settings.scale_length
    default=np.diag([scale,scale,scale,1.]).tolist()
    matrices={}
    for x in rows:
        mat=(x.get('group_plan') or {}).get('output_matrix',default)
        for k in owners(x):
            if matrices.setdefault(k,mat)!=mat:raise ValueError('同一零件有多套输出变换，请先拆分')
    return matrices

def model_digests(rows):
    """同一模板只读一次。顶点相同的两个版本也可能用了不同三角面、UV、贴图和材质。"""
    from ..assets import native
    return {str(tid):native.checked_model(tid)[1] for tid in sorted({x['row']['template_id'] for x in rows})}

def record(doc,out,sources,g,request,lamp_ids=None,*,file_report=None):
    mapping={str(x['guid']):[x['uid'],x['owner']] for x in sources}
    origins={str(x['guid']):origin(doc,x) for x in sources}
    values=[fields(x) for x in sources]
    import bpy
    meta=dict(unit=bpy.context.scene.unit_settings.scale_length,origins=origins,path=str(out),project=doc.project_uid,sha256=hashlib.sha256(out.read_bytes()).hexdigest(),
         transforms=transforms(sources),mapping=mapping,revision=doc.revision,lamp_ids=lamp_ids or {},game_version=g.game_version,asset_mode=g.asset_mode,
         pieces=values,glb_sha256=model_digests(sources),scope=sorted({k for x in sources for k in owners(x)}),hosts=groups(g),
         surface_losses={**request.get('_empty_losses',{}),**{x['part_id']:x['loss'] for x in sources if x.get('part_id') and x.get('loss')}}, 
         adjustments=[x['z_adjustment'] for x in sources if x.get('z_adjustment')],
         relief_reasons=[dict(outputs=h['outputs'],faces=h['faces'],reason=h['reason'])
                         for h in (file_report or {}).get('remaining',()) if h.get('reason')],
         options={k:v for k,v in request.items() if not k.startswith('_') and k not in ('path','cmd','directory','op_id')})
    meta['receipt']=_digest(meta)
    doc.gia_mapping.setdefault('exports',{})[str(out)]=meta
    choose_export(doc,meta)
    return meta

def groups(g):
    return [dict(name=e.name,template=e.template_id,root=e.guid,decorations=len(e.decorations),
                 kind=e.kind,scale=list(e.scale),count=len(e.decorations)+int(e.template_id!=P.HOST_PREFAB_ID)) for e in g.entities]

def chosen(doc):
    import bpy
    sc=bpy.context.scene
    return sc.get('qx_review_file') or doc.gia_mapping.get('path','')

def choose_export(doc,meta):
    import bpy
    doc.gia_mapping.update(meta)
    sc=bpy.context.scene
    sc['qx_review_file']=meta['path']
    if hasattr(sc,'qx'):sc.qx.path=meta['path']

def current(doc,r):
    import bpy
    root=doc.gia_mapping
    path=r.get('path',chosen(doc))
    if not path:raise ValueError('请先选定需要核对的千星文件')
    file=checked_path(path,{'.gia'})
    if not file.is_file():raise ValueError('选定的千星文件不存在，请重新选择')
    m=root.get('exports',{}).get(str(file))
    if m is None and str(file)==root.get('path'):m=root
    if not m or doc.project_uid!=m.get('project',doc.project_uid) or doc.revision!=m.get('revision'):
        raise ValueError('文件不属于当前稿件版本，请重新导出后再对照')
    if Path(m.get('path','')).resolve()!=file.resolve():raise ValueError('所选路径与登记的文件不符')
    if m.get('unit',1.)!=bpy.context.scene.unit_settings.scale_length:raise ValueError('导出后场景单位已变化，请重新导出')
    if m.get('receipt') and _digest({k:v for k,v in m.items() if k not in ('receipt','imports','exports')})!=m['receipt']:
        raise ValueError('导出记录的来源、分组或核验值不完整')
    if hashlib.sha256(file.read_bytes()).hexdigest()!=m.get('sha256'):raise ValueError('文件在导出后已改变，请重新核对')
    if m.get('pieces'):
        expected=m.get('glb_sha256')
        if not expected:raise ValueError('旧导出缺少原模型文件指纹，请重新导出后再核对')
        now=model_digests(m['pieces'])
        if now!=expected:
            changed=sorted(k for k in now.keys()|expected.keys() if now.get(k)!=expected.get(k))
            raise ValueError('原模型版本与导出时不符，请恢复原库或重新导出。编号 '+ '、'.join(changed[:8]))
    return m

def restore(doc,m):
    from ..assets import native
    from .exchange import tx
    if len(m['pieces'])!=len(m['mapping']) or set(m['mapping'])!=set(m['origins']):
        raise ValueError('文件与部位对应数量不一致')
    for x in m['pieces']:
        key=str(x['guid'])
        if m['mapping'].get(key)!=[x['uid'],x['owner']] or (
                m['origins'][key]['part']!=owners(x)[0] or m['origins'][key].get('parts',[m['origins'][key]['part']])!=owners(x)
                or any(k not in doc.parts for k in owners(x))):
            raise ValueError('文件归属记录与输出不符')
        if 'block_map' in x:
            lineage=m['origins'][key].get('lineage')
            if not lineage or x['block_map']!=_digest(lineage) or [s.get('part') for s in lineage]!=owners(x):
                raise ValueError('合并件的原件区段记录不完整')
        row=dict(x['row'],appearance=P.normalize_appearance(x['row']['appearance']))
        pts=native.actual(row['template_id'])[0]
        if row['template_id']==10009003:
            pts=pts.copy()
            pts[:,2]=0
        mat=np.asarray(x['matrix'],float)
        world=tx(pts,mat)
        if _digest(world.round(7).tolist())!=x['model']:
            # 原件顶点顺序、单精度和镜像可能不同；独立核对时仍须用导出时的同版原件。
            if _digest(pts.round(7).tolist())!=x.get('native_hash'):raise ValueError(row['name']+' 原件版本与导出时不符')
        yield dict(x,row=row,matrix=mat,world=world)

def signature(doc,rows,r):
    # 不包括随机分配的文件内 GUID、输出路径、缓存命中、刷新请求和交互开关。
    options={k:r[k] for k in ('groups','group_by','group_scope','selected','root_kind','root_uid','roots','pivot',
        'pack_blocks','pack_keep','bottom_auto','voxel','surface_options','alpha_cutoff','antiZFight','bake_size','host_scale','host_scales','parent_groups','output_transform','max_per_parent','quality','part_quality','collections',
        'collection_settings','host_rotation','random_seed','mode','pivots','anchors','anchor','group_name','dynamic',
        'host_properties','group_properties','asset_mode','game_version','source') if k in r}
    options.setdefault('mode','static_entities')
    options.setdefault('quality','balanced')
    return _digest([doc.project_uid,doc.revision,options,r.get('_empty_losses',{}),doc.settings.get('qx_precision',{}),model_digests(rows),
        [(x['uid'],x['group'],x['row']['template_id'],x['row']['appearance'].to_dict(),np.asarray(x['matrix']).tolist(),
          x.get('face'),x.get('loss'),[doc.parts[k].source_meta.get('observed',{}).get('materials') for k in owners(x)],
          *([x.get('lineage')] if len(owners(x))>1 else [])) for x in rows]])

def check_loss(doc,rows,r):
    token=signature(doc,rows,r)
    risks=[x for x in rows if x.get('issues')]
    for uid,notes in r.get('_empty_losses',{}).items():
        if any(x.get('loss',{}).get('loss_pixels') for x in notes):risks.append(dict(uid=uid))
    from .seams import audit
    seams=audit(rows)
    broken=next((i for i in seams['issues'] if i['confirmed']),None)
    if broken and r.get('cmd') in ('export','export_prefabs','scene_export','preflight') and not r.get('preview_only'):
        raise ValueError('发现内部接缝错误，请先检查 '+str(broken['part'])+' · '+str(broken['kind']))
    if risks and not r.get('preview_only') and r.get('cmd') in ('export','export_prefabs','scene_export'):
        if r.get('accept_loss') is not True or r.get('loss_token')!=token:
            raise ValueError(doc.parts[owners(risks[0])[0]].name+' 有外观近似。请用相同分组、范围和精度重新预览并确认本次结果')
    return dict(loss_token=token,requires_confirmation=bool(risks),internal_seams=seams,antiZFight=r.get('_z_report',{}),
                **({'bottom_auto':r['_bottom_report']} if '_bottom_report' in r else {}))
