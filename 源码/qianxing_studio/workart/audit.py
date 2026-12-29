"""按实际拍摄机位复查求值网格、图上灰阶、重复与遮挡。只提示疑点。"""
import hashlib
import base64
import json
import math
import re
from collections import Counter
from pathlib import Path
import numpy as np
from mathutils import Euler,Vector
import bpy
from . import deep_checks as checks, sampling as rays
from ..config import checked_path,atomic_write,WORK

def record_shot(pic,project,**identity):
    path=Path(pic['images'][0])
    camera=next(iter(pic['cameras'].values()))
    info=dict(project=project,camera=camera,revision=pic['revision'],sha256=hashlib.sha256(path.read_bytes()).hexdigest(),**identity)
    field=pic.get('audit',{}).pop('_field',None)
    if field is not None:info['field']=field
    meta=checked_path(path.with_suffix('.json'),{'.json'},write=True)
    atomic_write(meta,json.dumps(info).encode())
    return info

def prior_shot(path,project,*,full=False):
    if not path.is_relative_to(WORK/'看图'):raise ValueError('改前图须来自当前工坊拍摄')
    meta=checked_path(path.with_suffix('.json'),{'.json'})
    data=json.loads(meta.read_bytes())
    if data.get('project')!=project or data.get('sha256')!=hashlib.sha256(path.read_bytes()).hexdigest():
        raise ValueError('改前图来自另一工程或文件已改动')
    return data if full else data['camera']

def _field(data):
    if not data or 'field' not in data:return None,{}
    field=data['field']
    h,w=field['shape']
    if not (type(h)==type(w)==int and 1<=h<=512 and 1<=w<=512):raise ValueError('拍摄记录的采样尺寸有误')
    pixels=np.frombuffer(base64.b64decode(field['data'],validate=True),dtype='<u4').reshape(h,w)
    return pixels,field['ids']

def _resize(array,h,w):
    a,b=array.shape[:2]
    return array[np.minimum(a-1,((np.arange(h)+.5)*a/h).astype(int))[:,None],
                 np.minimum(b-1,((np.arange(w)+.5)*b/w).astype(int))[None,:]]

def _owner_diff(current,reference,color_error):
    """定位移走、移入和被遮住的表面。遮挡件与原件外框相交时不把重叠区误算给整个外框。"""
    from .reference import compare_silhouette_iou
    now,ids=_field(current)
    if now is None:return {}
    ny,nx=now.shape
    h,w=color_error.shape
    if isinstance(reference,np.ndarray):
        then=_resize(reference,ny,nx)
        prior={}
    else:
        then,prior=_field(reference)
        if then is None:return {}
        if then.shape!=now.shape:then=_resize(then,ny,nx)
    result=compare_silhouette_iou(now[::-1]>0,then[::-1]>0)
    result.update(sample_size=[nx,ny],basis='同机位可见面采样' if prior else '参考图透明边界与机位可见面采样')
    errors=_resize(color_error,ny,nx)
    changed=[]
    for key in sorted(set(ids)|set(prior)):
        a=now==ids.get(key,-1)
        b=then==prior.get(key,-1) if prior else a&(then>0)
        delta=(a!=b)|((a|b)&(errors>.05))
        iy,ix=np.nonzero(delta)
        if not len(ix):continue
        peak=int(np.argmax(errors[iy,ix]))
        row=dict(id=key,changed_samples=len(ix),peak_xy=[int((ix[peak]+.5)*w/nx),h-1-int((iy[peak]+.5)*h/ny)])
        if prior:row.update(lost_samples=int((b&~a).sum()),gained_samples=int((a&~b).sum()))
        changed.append(row)
    result['parts']=sorted(changed,key=lambda r:-r['changed_samples'])
    return result

def compare(pic,others,load,*,current=None,previous=None):
    # 实测 Blender 5.3 非浮点 PNG 的 pixels 已是显示字节，不能再做一次 sRGB 编码。
    actual=load(pic['images'][0])[...,:3]
    h,w=actual.shape[:2]
    ret=[]
    for path in others:
        ref=load(path)
        a,b=ref.shape[:2]
        if abs(w/h-b/a)>1/min(h,a):
            ret.append(dict(file=path,note='宽高比不同，仅并排展示'))
            continue
        pixels=ref[np.arange(h)[:,None]*a//h,np.arange(w)[None,:]*b//w,:3]
        error=np.max(np.abs(pixels-actual),axis=-1)
        baseline=(previous or {}).get(path)
        if ref.shape[-1]==4 and np.min(ref[...,3])<.5:
            error*=ref[np.arange(h)[:,None]*a//h,np.arange(w)[None,:]*b//w,3]
            if np.max(ref[...,3])>=.5:baseline=ref[...,3]>=.5
        parts=[]
        for key,box in pic['audit']['bounds'].items():
            x,y,u,v=box
            area=error[h-v:h-y,x:u]
            if area.size and np.max(area)>.05:
                pos=np.unravel_index(int(np.argmax(area)),area.shape)
                parts.append(dict(id=key,peak_xy=[x+int(pos[1]),v-1-int(pos[0])],
                                  fraction=round(float((area>.05).mean()),5)))
        match=_owner_diff(current,baseline,error)
        ret.append(dict(file=path,mean_rgb_error=round(float(error.mean()),6),silhouette=match,
                        affected=sorted(parts,key=lambda x:-x['fraction']),
                        note='左上角像素坐标。affected 按外框初筛，silhouette.parts 按可见表面采样，参考图差异也可能来自光照或背景。'))
    return ret

def cast(tree,meta,origin,direction,end,counters):
    if tree is None:return None
    d=0.
    for _ in range(17):
        if d>=end:return None
        pos,_,idx,length=tree.ray_cast(origin+direction*d,direction,end-d)
        if pos is None:return None
        entry=meta[idx]
        sampler=entry['alpha_sampler']
        if sampler:
            weights=rays._barycentric_weights(pos,entry['v0'],entry['v1'],entry['v2'])
            uv=[sum(w*entry[f'uv{j}'][i] for j,w in enumerate(weights)) for i in (0,1)]
            if rays._sample_alpha_uv(sampler,*uv)<.5:
                counters[entry['part_id']]+=1
                d+=length+1.e-5
                continue
        return entry['part_id'],d+length
    counters['透明层超过16层，按遮挡保守处理']+=1
    return entry['part_id'],d

def project(objects,cam,focus,context):
    graph=bpy.context.evaluated_depsgraph_get()
    images={}
    def index(rows):return rays._build_rich_bvh_bpy(rows,graph,images)
    world,meta,wb=index([o for o in objects if o['qx_art_id']!=focus])
    isolated,only,sb=index([o for o in objects if o['qx_art_id']==focus])
    if focus and not sb:raise ValueError('焦点零件不在本次可见范围')
    supports=rays._classify_legitimate_supports({focus},(sb[focus]['min'],sb[focus]['max']),wb,{}) if sb else {}
    w,h=cam['width'],cam['height']
    basis=Euler(cam['rotation']).to_matrix()
    origin=Vector(cam['location'])
    ortho=cam['ortho_scale']
    span=ortho or 36./cam['lens']
    def run(cols):
        nx,ny=max(4,round(cols*w/max(w,h))),max(4,round(cols*h/max(w,h)))
        plane=np.zeros((ny,nx),np.int32)
        indexes={key:i+1 for i,key in enumerate(sorted(set(wb)|set(sb)))}
        hidden,translucent=Counter(),Counter()
        samples=0
        for row in range(ny):
            for col in range(nx):
                x=((col+.5)/nx-.5+cam.get('shift_x',0.))*span
                y=(((row+.5)/ny-.5)*h/w+cam.get('shift_y',0.))*span
                start=origin+basis@Vector((x,y,0)) if ortho else origin
                axis=Vector((0,0,-1) if ortho else (x,y,-1))
                direction=basis@axis.normalized()
                start=start+direction*(cam['clip_start']*axis.length)
                end=(cam['clip_end']-cam['clip_start'])*axis.length
                subject=cast(isolated,only,start,direction,end,translucent)
                other=cast(world,meta,start,direction,subject[1]-1e-5 if subject else end,translucent)
                if subject:
                    samples+=1
                    if other:hidden[other[0]]+=1
                hit=other or subject
                if hit:plane[row,col]=indexes[hit[0]]
        count=sum(hidden.values())
        stats=dict(focus=focus,sample_size=[nx,ny],isolated=samples,visible=samples-count,
                   visible_fraction=round((samples-count)/samples,5) if samples else None,
                   occluders=dict(hidden),support_candidates={k:v for k,v in supports.items() if k in hidden},
                   alpha_passes=dict(translucent))
        return plane,indexes,stats
    cols=context.get('samples',144)
    if type(cols)!=int or not 16<=cols<=512:raise ValueError('检查采样长边应为 16 到 512')
    plane,keys,visibility=run(cols)
    if focus and visibility['isolated']<25 and cols<512:
        plane,keys,visibility=run(min(cols*2,512))
        visibility['refined']=True
    return plane,keys,visibility

def repeated(objects,doc,counts,context):
    ignored=set(context.get('repeat_exceptions',[]))
    rows=[]
    for o in objects:
        key=o['qx_art_id']
        part=doc.parts.get(key)
        if not counts[key] or key in ignored or (part and part.semantic_role in {'ground','floor','wall_shell','water'}):continue
        mesh=o.data
        cloud=np.asarray([tuple(o.matrix_world@v.co) for v in mesh.vertices])
        if not len(cloud):continue
        mesh.calc_loop_triangles()
        if len(mesh.loop_triangles):
            tri=np.asarray([tuple(t.vertices) for t in mesh.loop_triangles])
            a,b,c=cloud[tri].transpose(1,0,2)
            cloud=np.vstack((cloud,(a+b+c)/3,(a+b)/2,(a+c)/2,(b+c)/2))
        sig=rays._voxel_signature_z_up(cloud)
        size=np.asarray(sig['canonical_size_xyz'])
        for other,keys in rows:
            if key in keys:continue
            osize=np.asarray(other['canonical_size_xyz'])
            if np.any(abs(size-osize)>.06*np.maximum(np.maximum(size,osize),.0001)):continue
            if sig['canonical_voxel_hash']==other['canonical_voxel_hash'] or rays._max_symmetry_iou(sig['symmetry_grids'],other['symmetry_grids'])>=.8:
                keys.append(key)
                break
        else:rows.append((sig,[key]))
    return [keys for _,keys in rows if len(keys)>1]

def _assemblies(objects,doc,context):
    """沿用疯狂世界的“建筑名·部位”约定。检测本次画面中的求值模型，不改稿件或导出数据。"""
    from .assembly_repetition import assembly_repetition
    inventory={}
    boxes=[]
    keys={}
    expected=context.get('expected_assemblies')
    cap=context.get('max_findings',max(1,2*len(objects)))
    if type(cap)!=int or cap<1 or (expected is not None and (type(expected)!=int or expected<1)):
        raise ValueError('预期建筑数和明细上限需为正整数')
    ignored=set(context.get('repeat_exceptions',[]))
    for obj in objects:
        key=obj['qx_art_id']
        part=doc.parts.get(key)
        if key in ignored or not part or '·' not in part.name:continue
        pts=[tuple(obj.matrix_world@vertex.co) for vertex in obj.data.vertices]
        if not pts:continue
        if key not in inventory:
            # 同一部位在回读稿上可能由多个输出片组成。每个原部位只算一次。
            inventory[key]=[]
            keys.setdefault(part.name.partition('·')[0].strip(),[]).append(key)
            axes=obj.matrix_world.to_3x3()
            yaw=-math.degrees(math.atan2(axes[1][0],axes[0][0]))
            boxes.append(dict(key=key,name=part.name,yaw=yaw))
        inventory[key].extend(pts)
    for box in boxes:
        lo,hi=np.ptp(np.asarray(inventory[box['key']]),axis=0)[:2]
        box['footprint']=float(lo*hi)
    data,_=assembly_repetition(boxes,inventory,{},cap,expected)
    data.update(part_ids={k:keys[k] for k in data['assembly_names']},
                truncated=data['assembly_repetition_count']>cap,
                intentional=bool(context.get('intentional_repetition')))
    warnings=[]
    if expected is not None and data['assembly_count']!=expected:
        warnings.append(f"预计 {expected} 栋，按“建筑名·主体”和“建筑名·屋顶”识别到 {data['assembly_count']} 栋，请核对命名、例外件和可见范围。")
    if not data['intentional']:
        for candidate in data['assembly_repetition_candidates']:
            what='体量与开口' if candidate['kind']=='shape' else '底层门窗与屋顶排布'
            warnings.append('、'.join(candidate['buildings'])+' 的'+what+'重复，请对照街景确认是否有意。')
    return data,warnings

def preference_checks(doc,rows,study):
    """只用作者原话里的明确色号比对本色画面。不把“暖一点”等描述擅自解释成某个颜色。"""
    if study!='base':return []
    items=[]
    for pref in doc.settings.get('qx_notes',{}).get('preferences',[]):
        if pref.get('confirmed') is not True:continue
        codes={v.upper() for v in re.findall(r'#[0-9a-fA-F]{6}(?![0-9a-fA-F])',pref['reason'])}
        target=pref['part'].casefold()
        for row in rows:
            if target not in ('整体','全稿','全局',row['role'].casefold(),row['id'].casefold()) and target not in row['name'].casefold():continue
            matched=row['color'] in codes
            items.append(dict(id=row['id'],part=pref['part'],reason=pref['reason'],like=pref['like'],
                              sampled_color=row['color'],exact_code=matched,review=bool(codes and matched!=pref['like'])))
    return items

def inspect(sc,cam,path,*,doc,focus,context,study):
    from ..io.shell import pixels
    objs=[o for o in sc.objects if o.type=='MESH' and 'qx_art_id' in o and not o.hide_render]
    bpy.context.view_layer.update()
    plane,indexes,visibility=project(objs,cam,focus,context)
    image=bpy.data.images.load(str(path),check_existing=False)
    try:rgb=pixels(image)[...,:3]
    finally:bpy.data.images.remove(image)
    h,w=rgb.shape[:2]
    ny,nx=plane.shape
    sampled=rgb[np.minimum(h-1,((np.arange(ny)+.5)*h/ny).astype(int))[:,None],
                np.minimum(w-1,((np.arange(nx)+.5)*w/nx).astype(int))[None,:]]
    rows=[];counts=Counter();bounds={};notes=[]
    for k in ('intentional_repetition','intentional_corner_reveal','deliberate_reveal','intentional_emissive_sign',
              'locked_palette','locked_occluder','is_far_background_only','color_only_brief','monochrome'):
        if k in context and type(context[k])!=bool:raise ValueError(k+' 应为布尔值')
    if not isinstance(context.get('roles',{}),dict):raise ValueError('请按零件号填写角色')
    visible_ids,visible_counts=np.unique(plane,return_counts=True)
    reverse={v:k for k,v in indexes.items()}
    for n,count in zip(visible_ids,visible_counts):
        if not n:continue
        key=reverse[n]
        part=doc.parts.get(key)
        where=(plane==n)
        counts[key]=int(count)
        y,x=np.nonzero(where)
        bounds[key]=[int(x.min()*w/nx),h-int(math.ceil((y.max()+1)*h/ny)),
                     int(math.ceil((x.max()+1)*w/nx)),h-int(y.min()*h/ny)]
        if not part:continue
        role=context.get('roles',{}).get(key,part.semantic_role)
        if role in ('part',''):
            role=next((v for k,v in (('屋檐','roof'),('屋顶','roof'),('台基','plinth'),('窗台','window_sill'),
                            ('窗框','window_frame'),('窗','window'),('墙','wall'),('收边','trim')) if k in part.name),'part')
        rgb_value=np.median(sampled[where],axis=0)*255
        color='#%02X%02X%02X'%tuple(np.rint(rgb_value).astype(int))
        rows.append(dict(id=key,name=part.name,kind=part.kind,role=role,color=color,size=list(part.size)))
    main=focus or (counts.most_common(1)[0][0] if counts else None)
    focal=plane==indexes[main] if main in indexes else None
    silhouette=checks.check_silhouette_and_negative_space(plane>0)
    exempt={row['id'] for row in rows if row['role']=='emissive_sign'}
    if context.get('intentional_emissive_sign') and main:exempt.add(main)
    values=checks.check_grayscale_hierarchy_and_overexposure(sampled,focal_mask=focal,
             part_colors_hex=[(row['id'],row['color']) for row in rows if row['id'] not in exempt] if study=='base' else [],
             overexpose_luma_threshold=.88)
    if exempt:values['intentional_emissive']=sorted(exempt)
    values['focal_part']=main
    values['color_basis']='画面采样中位色，灰模和试光不当作原稿底色'
    cohesion=checks.check_cross_source_mashup_cohesion(rows)
    if context.get('locked_palette') or context.get('monochrome') or study=='gray':
        cohesion.update(calibration_suggestions=[],note='原稿锁色或仅查造型，保留统计，不建议改配色。')
    structure=checks.audit_whitebox_geometric_detail(rows)
    for row in rows:
        if row['role'] in ('trim','plinth','window','roof') and row['size']:
            threshold={'trim':.03,'plinth':.25,'window':.08,'roof':.14}[row['role']]
            size=row['size'][2] if row['role'] in ('plinth','roof') else min(row['size'])
            if size<threshold:
                structure['warnings'].append(f"{row['id']} · {row['role']} 外框厚度 {size:.3f} m 小于参考 {threshold} m，请核对实际厚度或退进。")
                structure['ok']=False
    if context.get('is_far_background_only') or context.get('color_only_brief'):
        structure['note']='远景或只授权调色，结构测量仅供参考。'
    for sub in (silhouette,values,cohesion,structure):
        if not sub.get('note'):notes.extend(sub['warnings'])
    repeats=repeated(objs,doc,counts,context) if not context.get('intentional_repetition') else []
    if repeats:notes.append(f'同机位看到 {len(repeats)} 组类似轮廓，请区分有意阵列和陈设重复。')
    assemblies,notices=_assemblies(objs,doc,context)
    notes.extend(notices)
    preferences=preference_checks(doc,rows,study)
    for item in preferences:
        if item['review']:
            why='采到作者不喜欢的色号' if not item['like'] else '中位色没有命中偏好色号'
            notes.append(f"{item['id']} · {why}。本色采样 {item['sampled_color']}，请对照原话「{item['reason']}」和画面。")
    if focus:
        if not visibility['isolated']:notes.append('机位中没有采到焦点，可能在画外、太小或完全透空。')
        elif visibility['isolated']<25:notes.append('加密后焦点采样仍不足，请局部放大再观察。')
        if visibility['occluders'] and not (context.get('deliberate_reveal') or context.get('intentional_corner_reveal') or context.get('locked_occluder')):
            notes.append('焦点被遮挡，先看挡住它的零件及承托关系，再决定是否修改。')
    # 可见面归属只随拍摄记录保存，不把大数组塞进工具回复。
    field=dict(shape=list(plane.shape),ids=indexes,data=base64.b64encode(plane.astype('<u4').tobytes()).decode())
    return dict(_field=field,preferences=preferences,silhouette=silhouette,values=values,visibility=visibility,cohesion=cohesion,structure=structure,
                repetition=repeats,assemblies=assemblies,warnings=notes,parts=rows,bounds=bounds,
                limitations=['画面判据用于筛查。角色可用 context.roles 指定，机位内未采到的细节请放大检查。',
                    '按直连蒙版或透明纹理采样。半透明折射和复杂材质节点需看原图。',
                    '支撑件、仪仗阵列、特意遮挡或纯色发光不能套用一般陈设建议。'])
