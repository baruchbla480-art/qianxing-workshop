"""将求值网格转换成千星件。通过协议解码后再单独载入本地原模型，绝不根据写入值补齐画面。"""
import hashlib
import itertools
import math
from collections import Counter
from pathlib import Path
import bpy
import numpy as np
from mathutils.kdtree import KDTree
from .. import protocol as P
from ..protocol import math3d as M
from ..protocol.direct_export import document_manifest
from ..protocol.verifier import discover_node_exe
from ..assets import native
from ..config import EXPORT, checked_path, filename, available, atomic_write
from ..project import live,scene_lights
from . import reedit,receipts
require_current=receipts.current
from ..project.fingerprint import _digest

def tx(v,m):
    m=np.asarray(m,float)
    return np.asarray(v,float) @ m[:3,:3].T + m[:3,3]

def vertices(mesh):
    a=np.empty(3*len(mesh.vertices),np.float32)
    mesh.vertices.foreach_get('co',a)
    return a.reshape(-1,3).astype(float)

def scale_limit(request,source):
    by=request.get('group_by','group')
    k={'group':source['group'],'collection':source.get('collection'),'name':source['row']['name'],'part':source.get('part_id')}.get(by)
    if request.get('mode')=='prefab':k=request.get('group_name','主体')
    scales=request.get('host_scales',{})
    if not isinstance(scales,dict):raise ValueError('请按组名指定各宿主的倍率')
    return dict(request,host_scale=scales[k]) if k in scales else request

def split_large(source,p,request):
    """按局部轴切实心盒、薄面、直柱。保留原支点的旋转、偏心、镜像和部位身份。"""
    origin=source['row']
    request=scale_limit(request,source)
    factor=request.get('host_scale',1.) if request.get('mode') not in (None,'static_entities','preserve') else 1.
    if not isinstance(factor,(float,int)) or not math.isfinite(factor) or factor<=0:
        raise ValueError('宿主倍率必须是有限正数')
    cap=min(float(factor),1.)*P.MAX_SCALE_AXIS
    base=np.asarray(source['matrix'],float)
    scales=np.linalg.norm(base[:3,:3],axis=0)
    if max(scales)<=cap:
        return [source]
    counts=list(P.plan_scale50_splits(tuple(scales),max_axis=cap))
    if p.shape=='plane':
        counts[2]=1
    if p.shape not in ('box','plane') and not (p.shape in ('cylinder','tri_prism','pent_prism') and counts[:2]==[1,1]):
        raise ValueError('此件超出轴倍率且不能无损切成同种原件，请用表面转换')
    if math.prod(counts)>16000:
        raise ValueError(f"单件要拆成 {math.prod(counts)} 件，请减小尺寸或加大宿主倍率")
    if request.get('mode')=='preserve':
        raise ValueError("切分会改变原始父子结构，请用新分组导出")
    local=tx(source['world'],np.linalg.inv(base))
    extent=np.ptp(local,axis=0)
    chunks=[]
    for seq,idx in enumerate(itertools.product(*(range(c) for c in counts)),1):
        change=np.eye(4)
        for j,n in enumerate(counts):
            change[j,j]=1./n
            change[j,3]=extent[j]*((idx[j]+.5)/n-.5)
        m=base@change
        if p.shape=='plane' and scales[2]>cap:
            m[:3,2]*=cap/scales[2]
        trs=M.blender_matrix_to_native_trs(m,mirror_symmetric_x=True)
        r=dict(origin,name=origin['name']+f' · {seq}',**trs)
        chunks.append(dict(source,row=r,uid=source['uid']+f'~{seq}',matrix=m,world=tx(local,m),
                           source_ids=tuple(source.get('source_ids') or (p.uid,)),part_id=source.get('part_id',p.uid)))
    if not source.get('converted'):
        from .seams import track
        track(chunks)
    return chunks

def collect(doc,obs,request,*,split_files=False):
    from . import appearance_guard
    if request.get('mode')=='preserve' and not math.isclose(bpy.context.scene.unit_settings.scale_length,1.,abs_tol=1e-7):
        raise ValueError('保留回编须沿用 GIA 米制，换单位后请选普通导出或分组导出')
    request['_empty_surfaces']=[]
    request['_empty_losses']={}
    from .surface_engine import options
    surface=options(request.get('surface_options',{}))
    targets=set(surface.get('parts',()))
    if targets:
        if request.get('mode')=='preserve' or 'voxel' in request:
            raise ValueError('直接拼法不能与体素或原样回编同用')
        for uid in targets:
            if uid not in doc.parts or doc.parts[uid].kind!='manual':
                raise ValueError(f'{uid} 不是当前稿件的自由网格')
    if surface['mode']!='classic' and request.get('mode')=='preserve':
        raise ValueError('原样回编不能重新分色，请切换到普通或分组导出')
    threshold=request.get('alpha_cutoff',0)
    if type(threshold) not in (float,int) or not 0<=threshold<=1:raise ValueError('镂空阈值应在 0 至 1 之间')
    if request.get('collections') and request.get('group_scope','AUTO')=='AUTO':request['group_scope']='COLLECTION'
    if request.get('collections') or request.get('collection_settings'):
        if request.get('group_scope')!='COLLECTION' or request.get('mode')=='preserve':
            raise ValueError('指定集合必须按集合范围转换，不能切到场景或原样回编')
        if request.get('collection_settings') and request.get('mode')=='static_entities':
            raise ValueError('独立静态件没有集合根，请切换到分组导出')
    if 'voxel' in request:
        from .voxel import validate_scope,check_scope
        validate_scope(request,doc)
    if '_bottom_factor_by_uid' in request:raise ValueError('不接受手工指定内部采样倍率')
    request.pop('_bottom_report',None)
    if type(request.get('bottom_auto',False)) is not bool:raise ValueError('请明确是否简化朝下的贴图')
    if request.get('bottom_auto'):
        from . import bottom
        rows=bottom.collect(doc,obs,request,_packed,split_files=split_files)
    else:rows=_packed(doc,obs,request)
    if 'voxel' in request:check_scope(request,rows)
    if targets:
        targets.difference_update(r['part_id'] for r in rows if any('direct' in d for d in r.get('loss',())))
        if targets:raise ValueError('直接拼法未产生实物，请核对隐藏、选区、分组及透明区域。'+', '.join(sorted(targets)))
    if not rows and request['_empty_surfaces'] and request.get('cmd')!='convert':
        raise ValueError('选中范围全部透明，没有可输出的实物')
    from . import relief
    if request.get('antiZFight') and reedit.use_source(doc,request):
        raise ValueError('保留回编不改原文件位置，请先用普通或分组模式预览防闪烁')
    request['_z_report']=relief.check(rows,request)
    if request.get('cmd')=='export':receipts.check_loss(doc,rows,request)
    appearance_guard.check(doc,obs,[x for x in rows if not x.get("converted")])
    return rows

def _packed(doc,obs,request):
    if request.get('pack_blocks') is not False and 'pack_blocks' in request or 'pack_keep' in request:
        from .pack_blocks import collect as collect_packed
        return collect_packed(doc,obs,request,_collect)
    return _collect(doc,obs,request)

def _collect(doc,obs,request):
    graph=bpy.context.evaluated_depsgraph_get()
    sources=[]
    errors=[]
    groups=request.get('groups')
    source=reedit.use_source(doc,request)
    from ..protocol import blender_groups
    if not source and blender_groups.needs_group_export(doc,obs,request):
        return blender_groups.collect(doc,obs,request)
    unit=bpy.context.scene.unit_settings.scale_length
    scale=np.diag([unit,unit,unit,1.])
    from ..protocol.blender_groups.ownership import _selected
    selected=set(_selected(bpy.context)) if request.get('selected') else None
    for p in doc.exportable_parts():
        ob=obs.get(p.uid)
        if not ob:
            errors.append(p.name+" 已不在活稿里")
            continue
        if selected is not None and ob not in selected:
            continue
        if groups is not None and p.export_group not in groups:
            continue
        if source is not None and p.source_meta.get('gia_doc') not in (source,None):
            continue
        if p.kind in ('group','environment') or ob.type in ('LIGHT','CAMERA'):
            continue
        from . import shell
        try:
            if shell.required(p,ob,graph,scale):
                if source:raise ValueError("改过形状或外观，请另选新分组导出，保留原文件")
                sources.extend(shell.convert(p,ob,graph,request,transform=scale))
                continue
        except (ValueError,TypeError) as exc:
            errors.append(f"{p.name} · {exc}")
            continue
        if p.kind not in ('primitive','native','proxy'):
            errors.append(f"{p.name} 还未转换成千星件，不能漏掉它")
            continue
        if not p.prefab_id:
            errors.append(f'{p.name} 缺少千星编号，请换件或重新搭建')
            continue
        ev=ob.evaluated_get(graph)
        if p.kind in ('primitive','native') and p.mesh_digest!=p.source_meta.get('canonical_mesh'):
            errors.append(f"{p.name} 已手改网格，请先按新形状转换，不能继续用旧白模")
            continue
        try:
            matrix=scale@np.asarray(ev.matrix_world)
            tr=M.blender_matrix_to_native_trs(matrix,mirror_symmetric_x=p.kind=='primitive')
            row=dict(name=reedit.actual_name(p) if source else p.name,template_id=p.prefab_id,source_id=p.uid,
                     appearance=P.normalize_appearance(p.appearance),collision=p.collision,climbable=p.climbable,**tr)
            extra=dict(model_visible=p.model_visible, out_of_range_display_mode=p.out_of_range_display_mode,
                       enable_out_of_range_run=p.enable_out_of_range_run)
            v=vertices(ev.data) if p.kind!='proxy' else np.zeros((1,3))
            if not len(v):
                raise ValueError('没有实物顶点')
            piece=dict(uid=p.uid,group=p.export_group,row=row,extra=extra,world=tx(v,matrix),
                       matrix=matrix,static=p.is_static,proxy=p.kind=='proxy',
                       part_id=p.params.get('part_id',p.uid),collection=ob.users_collection[0].name if ob.users_collection else p.export_group)
            if source:
                sources.append(piece)
            else:
                sources.extend(split_large(piece,p,request))
        except (ValueError,TypeError) as e:
            errors.append(f"{p.name} · {e}")
    if errors:
        raise ValueError("；".join(errors[:10])+ (f" 等 {len(errors)} 处" if len(errors)>10 else ""))
    if not sources and not request.get('_empty_surfaces') and not any(p.kind in ('light','environment') or (p.uid in obs and obs[p.uid].type=='LIGHT') for p in doc.exportable_parts()):
        raise ValueError('没有可导出的物体，请先造件或调整导出范围')
    from ..project.limits import check_budget
    check_budget(len(sources),request.get('budget'))
    return sources

def build(name,sources,request):
    from ..protocol import blender_groups
    return blender_groups.build_models(name,sources,request)

def reconstruct(g):
    for e in g.entities:
        root=dict(position=e.position,rotation=e.rotation,scale=e.scale)
        if e.template_id!=P.HOST_PREFAB_ID:
            yield e,None,root
        for d in e.decorations:
            child=dict(position=d.position,rotation=d.rotation,scale=d.scale)
            yield d,e.guid,M.compose_native_trs(root,child)
    for d in g.loose_decorations:
        yield d,d.owner_id,dict(position=d.position,rotation=d.rotation,scale=d.scale)

def matrix(tr):
    return M.native_to_blender_matrix(M.compose_native_matrix(tr['position'],tr['rotation'],tr['scale']))

def distance(a,b):
    if not len(a) or not len(b):
        raise ValueError("无法核验空网格")
    if a.shape==b.shape:
        direct=float(np.max(np.linalg.norm(a-b,axis=1)))
        if direct<2e-5:
            return direct
    if len(a)*len(b)<=16384:
        q=np.linalg.norm(a[:,None,:]-b[None,:,:],axis=2)
        return float(max(q.min(0).max(),q.min(1).max()))
    def directed(src,dst):
        tree=KDTree(len(dst))
        for i,p in enumerate(dst):
            tree.insert(p,i)
        tree.balance()
        return max(tree.find(p)[2] for p in src)
    return max(directed(a,b),directed(b,a))

def check_geometry(g,sources,*,file_rows=None):
    rem={x['guid']:x for x in sources}
    if len(rem)!=len(sources):
        raise ValueError("来源记录有重号")
    worst=0.
    total=0
    unchecked=[]
    planes=[]
    wires=[]
    measured=[]
    for item,host,world in reconstruct(g):
        x=rem.pop(item.guid,None)
        if not x or x['owner']!=host:
            raise ValueError(f"{item.name} 来源或归属不对，编号 {item.guid}")
        src=x['row']
        dynamic_root=host is None and g.mode=='dynamic_auto_assemble'
        expected_name=src['name']
        if dynamic_root and g.entities[0].guid==item.guid and not expected_name.startswith('(Main) '):
            expected_name='(Main) '+expected_name
        if item.template_id!=src['template_id'] or item.name!=expected_name:
            raise ValueError(f"{item.name} 原件或名称不对")
        if item.appearance.fingerprint_tuple()!=src['appearance'].fingerprint_tuple():
            raise ValueError(f"{item.name} 颜色或材质不符")
        for field in ('collision','climbable'):
            if getattr(item,field)!=src[field]:
                raise ValueError(f"{item.name} 的 {field} 与活稿不符")
        for field,val in x['extra'].items():
            if dynamic_root and field=='enable_out_of_range_run':
                val=True
            if not hasattr(item,field) or getattr(item,field)!=val:
                raise ValueError(f"{item.name} 的 {field} 与活稿不符")
        if not np.allclose(matrix(world),x['matrix'],atol=2e-5,rtol=1e-6) and np.linalg.det(x['matrix'][:3,:3])>0:
            raise ValueError(f"{item.name} 世界变换和活稿不符")
        if x.get('proxy'):
            raise ValueError(item.name+' 缺原件，无法独立核验')
        try:
            points,_=native.actual(item.template_id)
        except FileNotFoundError as exc:
            raise ValueError(f'{item.name} 缺本机原件，无法独立核验') from exc
        if item.template_id==10009003:
            planes.append(float(np.max(abs(points[:,2]))*1000))
            points=points.copy()
            points[:,2]=0
        if item.template_id in (10009010,10009011):
            wires.append(item.name)
        actual_matrix=matrix(world)
        actual=tx(points,actual_matrix)
        if x.get('seam_piece'):
            measured.append(dict(x,matrix=actual_matrix,world=actual))
        err=distance(x['world'],actual)
        if err>2e-5:
            raise ValueError(f"{item.name} 用原模型还原后偏了 {err*1000:.4f} 毫米，已停止导出")
        if file_rows is not None:
            # 只把通过独立核对的实物交给共面和贴图检查。文件中的装饰物已合成宿主变换。
            # 同一原生网格逐轴量出合成误差；镜像对称件的顶点顺序可能相反，以实测点集距离为上界。
            delta=np.minimum(err,np.max(np.abs(actual-tx(points,x['matrix'])),axis=0)) if host is not None else 0.
            file_rows.append(dict(x,row=dict(src,template_id=item.template_id,appearance=item.appearance,**world),
                                  matrix=actual_matrix,world=actual,wire_error=delta))
        worst=max(worst,err)
        total+=len(actual)
    if rem:
        raise ValueError("文件缺件 "+'、'.join(x['row']['name'] for x in list(rem.values())[:6]))
    from .seams import audit
    seams=audit(measured,partial=True)
    broken=next((u for u in seams['issues'] if u['confirmed']),None)
    if broken:
        raise ValueError(f"{broken['part']} 实读片缝不符 · {broken['kind']} · {broken['outputs']}")
    return dict(checked=len(sources)-len(unchecked),vertices=total,unchecked=unchecked,internal_seams=seams,
                max_vertex_error_mm=worst*1000,plane_shell_offset_mm=max(planes,default=0.),
                wire_outlines_only=wires,line_width='未知' if wires else None)

def expected(x):
    r=x['row']
    return dict(name=r['name'],template_id=r['template_id'],world_position=r['position'],
                world_rotation=r['rotation'],world_scale=r['scale'],collision=r['collision'],climbable=r['climbable'],
                expected_rgb=r['appearance'].color_rgb if r['appearance'].custom_color_enabled else None)

def inspect_file(path,src,document=None,*,file_rows=None):
    kwargs=dict(require_node=bool(discover_node_exe()),include_decodes=False)
    if document is not None:
        kwargs['expected_document']=document
    else:
        kwargs['expected_items']=[expected(x) for x in src]
    v=P.verify_gia_dual(path,**kwargs)
    if not v['ok']:
        raise ValueError("独立校验未过。"+'；'.join(map(str,v['errors'][:4])))
    decoded=P.import_gia_bytes(path) if isinstance(path,bytes) else P.import_gia_file(path)
    geom=check_geometry(decoded,src,file_rows=file_rows)
    result=dict(levels=v['levels'],metrics=v['metrics'],geometry=geom,
                warnings=v['warnings'],game='没在游戏里看过',delivery='未投送',editor='没查')
    if file_rows is not None:
        from . import relief
        result['antiZFight']=relief.check(file_rows,{},report_only=True)
    return result

def export(doc,obs,r):
    out=checked_path(r.get('path') or EXPORT/(filename(doc.name)+'.gia'),{'.gia'},write=True)
    overwrite=bool(r.get('replace',False))
    if not overwrite:
        out=available(out)
    sources=collect(doc,obs,r)
    source=reedit.use_source(doc,r)
    if source:
        g=reedit.repack(doc,obs,sources,source)
        lamp_ids=scene_lights.add_to(g,doc,obs,source=source)
    else:
        resources=P.GiaDocument()
        lamp_ids=scene_lights.add_to(resources,doc,obs,request=r)
        g=build(out.stem,sources,dict(r,lights=resources.lights,environments=resources.environments))
    blob=P.export_gia_bytes(g)
    inspection=inspect_file(blob,sources,g,file_rows=[])
    measured=inspection.pop('antiZFight')
    inspection['warnings'].extend(g.warnings)
    from ..spatial.collisions import overlaps
    pairs=overlaps(sources)
    inspection['overlaps']=pairs
    if pairs:
        first=pairs[0]
        inspection['warnings'].append(f"有 {len(pairs)} 对碰撞需要核对 · "+' 和 '.join(first['names']))
    if inspection['geometry']['unchecked']:
        inspection['warnings'].append('未找到原模型，部分位置只核对了记录')
    result=dict(count=len(sources),groups=len(g.entities),colors=len({s['row']['appearance'].color_rgb for s in sources}),
                templates=dict(Counter(str(s['row']['template_id']) for s in sources)),size_bytes=len(blob),
                mode=g.mode,revision=doc.revision,lights=len(g.lights),environments=len(g.environments),
                source=source,game_version=g.game_version,asset_mode=g.asset_mode,**inspection)
    result['manifest']=document_manifest(g,dict(inspection,delivery=dict(file=False,in_import_folder=False,
                                                                   editor_received=False,seen_in_game=False)))
    result.update(receipts.check_loss(doc,sources,r),hosts=receipts.groups(g))
    from . import relief
    result['antiZFight']=relief.file_result(result['antiZFight'],measured)
    if r.get('cmd')=='preflight':
        return result
    atomic_write(out,blob,replace=overwrite)
    if out.read_bytes()!=blob:
        raise ValueError("落盘后读到的内容变了，不能标成已验")
    inspect_file(out,sources,g)
    result['manifest']['delivery']['file']=True
    meta=receipts.record(doc,out,sources,g,r,lamp_ids,file_report=measured)
    live.write(bpy.context.scene,doc,obs)
    return dict(result,path=str(out),mapping=meta['mapping'],origins=meta['origins'],receipt=meta['receipt'])

def verify(doc,obs,r):
    if not r.get('path') and not doc.gia_mapping.get('path'):
        return dict(checked=False,reason='当前稿件没有已导出的文件')
    m=require_current(doc,r)
    path=Path(m['path'])
    if 'pieces' in m:
        src=list(receipts.restore(doc,m))
        measured=[]
        if src:
            result=inspect_file(path,src,file_rows=measured)
        else:
            g=P.GiaDocument(game_version=m['game_version'],asset_mode=m['asset_mode'])
            scene_lights.add_to(g,doc,obs,assigned=m['lamp_ids'],request=m.get('options'))
            g.lights=[v for v in g.lights if v['guid'] in m['lamp_ids'].values()]
            g.environments=[v for v in g.environments if v['guid'] in m['lamp_ids'].values()]
            result=inspect_file(path,src,g,file_rows=measured)
        from ..workart.surface_audit import readback
        from . import relief
        relief.explain(result['antiZFight'],m.get('relief_reasons',()))
        result.update(readback(m,measured))
        result.update(adjustments=m.get('adjustments',[]))
        if result['file_discrepancies']:
            result['reason']=f"回读发现 {len(result['file_discrepancies'])} 处颜色、面积或镂空不符，请核对对应面"
        return dict(result,origins=m['origins'],mapping=m['mapping'],scope=m['scope'],lamp_ids=m['lamp_ids'],hosts=m['hosts'],receipt=m['receipt'],
                    checked=not result['file_discrepancies'] and not result['geometry']['unchecked'],path=str(path),revision=m['revision'])
    if 'mapping' not in m or not m.get('sha256'):
        return dict(checked=False,reason='没查，当前稿件没有该文件的来源记录')
    if doc.revision!=m.get('revision'):
        raise ValueError("稿件已变，旧导出需要重新检查")
    src=collect(doc,obs,m.get('options',{}))
    index={x['uid']:x for x in src}
    for guid,(uid,owner) in m['mapping'].items():
        if uid not in index:
            raise ValueError("稿件已变，旧文件缺少对应部位 "+uid)
        index[uid].update(guid=int(guid),owner=owner)
    if any('guid' not in x for x in src):
        raise ValueError("旧导出缺少新零件")
    source=reedit.use_source(doc,m.get('options',{}))
    expected_doc=None
    if source:
        expected_doc=reedit.repack(doc,obs,src,source)
        scene_lights.add_to(expected_doc,doc,obs,source=source)
    elif not src and m.get('lamp_ids'):
        expected_doc=P.GiaDocument(game_version=m['game_version'],asset_mode=m['asset_mode'])
        scene_lights.add_to(expected_doc,doc,obs,selected=m.get('options',{}).get('selected',False),assigned=m['lamp_ids'])
    result=inspect_file(path,src,expected_doc,file_rows=[])
    if hashlib.sha256(path.read_bytes()).hexdigest()!=m.get('sha256'):
        raise ValueError("原导出已被改写，引用或其他字段有变化")
    return dict(result,origins=m.get('origins',{}),checked=not result['geometry']['unchecked'],path=str(path))
