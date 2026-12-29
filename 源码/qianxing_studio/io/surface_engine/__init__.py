"""Shared surface adapter. Blender world metres, bottom-up RGBA, immutable source artwork."""
import base64
import json
import os
from pathlib import Path
import subprocess
from collections import defaultdict
import numpy as np
from ...workart import texture as T,pattern
from ...protocol.verifier import discover_node_exe

ROOT=Path(__file__).resolve().parent
PRESETS={'high':(12,4),'balanced':(30,3),'light':(60,2)}

def options(raw,quality='balanced'):
    if not isinstance(raw,dict):raise ValueError('surface_options 需要对象')
    mode=raw.get('mode','classic')
    if mode not in ('classic','smart','pixel'):raise ValueError('贴图拼法请选择 classic、smart 或 pixel')
    d={'mode':mode}
    from ..reduction.original import scope
    if scope(raw):d.update(direct=raw['direct'],parts=raw['parts'])
    if mode=='smart':
        t,n=PRESETS[quality]
        d.update(tolerance=t,depth=n)
    elif mode=='pixel':
        d.update(tolerance=0,overdraw=True,max_texels=16384)
    if set(raw)-d.keys():raise ValueError('当前贴图拼法不支持 '+str(sorted(set(raw)-d.keys())))
    d.update(raw)
    for k,lo,hi in [('tolerance',0,441),('depth',0,8),('max_texels',1,16777216)]:
        if k in d and (type(d[k]) is not int or not lo<=d[k]<=hi):
            raise ValueError(f'{k} 应为 {lo} 到 {hi} 的整数')
    if type(d.get('overdraw',True)) is not bool:raise ValueError('overdraw 需要布尔值')
    if mode=='smart':d['tolerance']=max(1,d['tolerance'])  # converter.js:126
    return d

def _run(xyz,uv,rgb,solid,opts,thin_faces):
    node=discover_node_exe()
    if not node:raise ValueError('智能色界和逐像素分层需要本机 Node。可改用原拼法，或检查 QIANXING_NODE。')
    h,w=solid.shape
    data=np.empty((h,w,4),np.uint8)
    data[:,:,:3]=rgb
    data[:,:,3]=solid*255
    req=dict(width=w,height=h,rgba=base64.b64encode(data).decode('ascii'),holes=not bool(solid.all()),
             xyz=xyz.tolist(),uv=uv.tolist(),options=opts,thin=thin_faces)
    env={k:v for k,v in os.environ.items() if k.upper() not in {'NODE_PATH','NODE_OPTIONS','NODE_EXTRA_CA_CERTS'}}
    env['NODE_DISABLE_COMPILE_CACHE']='1'
    try:
        proc=subprocess.run([str(node),str(ROOT/'cut.mjs')],cwd=ROOT,env=env,timeout=120,capture_output=True,
            input=json.dumps(req,separators=(',',':'),allow_nan=False).encode('ascii'),
            creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    except (subprocess.TimeoutExpired,OSError) as e:
        raise ValueError('本机贴图算法超时或启动失败。请分部位处理，或检查 Node。') from e
    if proc.returncode:
        errors=proc.stderr.decode('utf8','replace').splitlines()
        raise ValueError('本机贴图算法未返回结果。'+next((line[:200] for line in errors if 'Error:' in line),str(proc.returncode)))
    return json.loads(proc.stdout)

def _area(q):
    return float(np.linalg.norm(T._normal(np.asarray(q)).sum(0))*.5)

def _color_warning(count,peak):
    return f'颜色变化涉及 {count} 个纹素，单通道最大差 {peak}/255。请检查变化区域和细线。'

def _fallback(vertices,faces,uv,pixels,quality,extension,cutoff,options,why,**kwargs):
    result=T.split_texture(vertices,faces,uv,pixels,quality,extension=extension,alpha_cutoff=cutoff,**kwargs)
    loss=result['loss']
    loss['surface_engine']=dict(requested=options,actual='classic',reason=why)
    warning=why+'，本材质沿用原像素裁切。'
    if loss['changed_pixels']:
        warning+=_color_warning(loss['changed_pixels'],loss['max_rgb_error'])
    loss['notes'].append(warning)
    result['warning']=warning
    return result

def _clip_checks(row,xyz,uv,scale,hidden):
    """Reject a cut which flips a triangle, leaves its original plane, or paints inside a hole."""
    j=row['face']
    # JSON numbers such as 1.0 return as ints. Rectangle normals and edge
    # vectors must remain floating point even for a whole-metre grid.
    q=np.asarray(row['points'],float)
    row['points']=q.tolist()
    t=np.asarray(row['uv'])
    a,b,c=xyz[j]
    n=np.cross(b-a,c-a)
    if not np.isfinite(q).all() or not np.isfinite(t).all() or T._normal(q)[0]@n<=0:
        raise ValueError(f'智能分色第 {j+1} 面发生翻面或无效坐标')
    if abs((q-a)@n).max()>np.linalg.norm(n)*1e-7:raise ValueError('智能色片离开原面')
    if hidden is not None:
        p=np.column_stack([q,t*scale])
        for x,y,u,v,col,*_ in hidden.candidates(p[:,3:].min(0),p[:,3:].max(0),False):
            if col:continue
            hit=T._clip(p,x,y,u,v)
            if hit and _area(hit)>1e-12:return False
    return True

def _bounds(t,scale):
    lo=np.floor(t.min(0)).astype(int).clip(0,scale-1)
    hi=np.ceil(t.max(0)).astype(int).clip(lo+1,scale)
    return (slice(lo[1],hi[1]),slice(lo[0],hi[0]))

def _rgb(c):
    return np.frombuffer(bytes.fromhex(c[1:]),dtype=np.uint8).astype(np.int16)

def _smart_loss(rows,rgb,alpha,hdr,source,visible,mask,scale,error,flags,locations):
    # Compare actual leaf polygons with all intersecting source texels, including partial coverage.
    local=np.zeros_like(error)
    issues=np.zeros_like(error)
    for row in rows:
        j=row['face']
        poly=np.column_stack([row['points'],np.asarray(row['uv'])*scale])
        s=_bounds(poly[:,3:],scale)
        color=int(row['color'][1:],16)
        local[s]=np.max(np.abs(rgb[s]-_rgb(row['color'])),axis=-1)
        issues[s]=np.where(local[s]>0,pattern.TONE,0)
        issues[s][hdr[s]]|=pattern.HDR
        issues[s][alpha[s]<1]|=pattern.ALPHA
        issues[s][mask[s]&(local[s]>0)]|=pattern.BLEED
        issues[s][~visible[s]]=0
        for loc in T._loss_points(poly,local,issues,(0,0),False,False,source,color,alpha,scale,_area(poly)*2):
            locations.append(dict(face=j,**loc))
            a,b,c,d=loc['pixel_bounds']
            section=np.s_[b:d,a:c]
            w,h=c-a,d-b
            used=T._used_uv([(np.asarray(loc['uv_boundary'])*scale-[a,b]).clip([0,0],[w,h])/[w,h]],(h,w),'EXTEND')
            np.maximum(error[section],local[section],out=error[section],where=used)
            flags[section][used]|=issues[section][used]

def _crosses_centres(row,scale):
    """A visibly lost stroke centre is more severe than a subpixel shift at its edge."""
    q=np.asarray(row['uv_boundary'])*scale
    a,b,c,d=row['pixel_bounds']
    # Scan centres in each affected row; no rectangular mask allocation for a long thin line.
    for y in range(b,d):
        heights=q[:,1]-(y+.5)
        nxt=np.roll(heights,-1)
        indices=np.flatnonzero((heights<=0)!=(nxt<=0))
        if len(indices)<2:continue
        u=heights[indices]/(heights[indices]-nxt[indices])
        xs=q[indices,0]+u*(q[(indices+1)%len(q),0]-q[indices,0])
        if max(a,np.ceil(xs.min()-.5))+.5<=min(c-.5,xs.max()):return True
    return False

def _at_file_resolution(loc):
    """Re-cut the original face when a clipped discrepancy is thinner than GIA precision.

    A texel edge recovered from XYZ can land one ULP across the integer pixel
    boundary. The resulting sliver is not a reliable area witness after
    serializing to float32. Never suppress it in the audit. Rebuild its
    complete source triangle from the original UVs and remeasure instead.
    """
    from ..seams import FILE
    q=np.asarray(loc['boundary'])
    perimeter=np.linalg.norm(np.roll(q,-1,axis=0)-q,axis=1).sum()
    return loc['surface_area']<=perimeter*FILE

def _restore_swatches(rows,scale,source,quality,visible):
    """Prefer an actual swatch to a mixed sample on indexed artwork.

    A smart leaf may touch several colours even when a full texel centre
    lies outside it. Integrate its exact intersection with each palette
    cell and use the majority only when it reduces the affected area.
    Don't recolour continuous tones or invent a new edge at file precision.
    """
    if quality=='high' or not rows or not visible.any():return 0
    if len(np.unique(source[visible]))>T._QUALITY[quality]:return 0
    index=T._Index(np.where(visible,source,-1))
    changed=0
    for row in rows:
        poly=np.column_stack([row['points'],np.asarray(row['uv'])*scale])
        votes=defaultdict(float)
        for x,y,u,v,col,*_ in index.candidates(poly[:,3:].min(0),poly[:,3:].max(0),False):
            if col<0:continue
            hit=T._clip(poly,x,y,u,v)
            if hit:votes[col]+=_area(hit)
        if not votes:continue
        best=max(votes,key=votes.get)
        old=int(row['color'][1:],16)
        if votes[best]>max(votes.get(old,0.),.5*_area(poly)):
            row['color']=f'#{best:06X}'
            changed+=1
    return changed

def _pixel_loss(planes,xyz,t,scale,rgb,solid,error,flags):
    """Repaint the visible texel centres in original face coordinates from the actual 3D layers."""
    groups=defaultdict(list)
    for pl in planes:groups[tuple(pl['faces'])].append(pl)
    changes=[]
    for pair,items in groups.items():
        j=pair[0]
        a,b,c=xyz[j]
        uv=t[j]*scale
        inverse=np.linalg.pinv(np.stack([b-a,c-a]))
        axes=inverse@(uv[1:]-uv[0])
        s=_bounds(uv,scale)
        size=rgb[s].shape[:2]
        observed=np.full((*size,3),-1,dtype=np.int16)
        depths=np.full(size,-1,dtype=np.int32)
        for pl in sorted(items,key=lambda p:p['layer']):
            coords=(np.asarray(pl['points'])-a)@axes+uv[0]
            low=np.rint(coords.min(0)).astype(int)-[s[1].start,s[0].start]
            high=np.rint(coords.max(0)).astype(int)-[s[1].start,s[0].start]
            x,y=low
            u,v=high
            if x<0 or y<0 or u>size[1] or v>size[0] or x>=u or y>=v:raise ValueError('逐像素色片超出了原面')
            if np.any(depths[y:v,x:u]==pl['layer']):raise ValueError('逐像素色片出现重叠同层')
            observed[y:v,x:u]=_rgb(pl['color'])
            depths[y:v,x:u]=pl['layer']
        if not np.array_equal(depths>=0,solid[s]):raise ValueError('逐像素分层改变了透明孔洞或漏件')
        delta=np.max(abs(observed-rgb[s]),axis=2)
        delta[~solid[s]]=0
        np.maximum(error[s],delta.astype(np.uint8),out=error[s])
        flags[s][delta>0]|=pattern.TONE
        if delta.any():
            changed=np.where(delta>0,T._pack(observed),-1)
            for x,y,u,v,col in T._rects(changed):
                if col<0:continue
                lo,hi=(x+s[1].start,y+s[0].start),(u+s[1].start,v+s[0].start)
                pos=a+((np.add(lo,hi)*.5-uv[0])@np.linalg.inv(uv[1:]-uv[0]))@np.stack([b-a,c-a])
                changes.append(dict(faces=list(pair),pixel_bounds=[*lo,*hi],after=f'#{col:06X}',
                                    point=pos.tolist(),rgb_error=int(delta[y:v,x:u].max())))
    return changes

def layer_unpaired(cut,xyz,uv,owners,labels,cap):
    """Extend pixelPerfect overdraw to unpaired, opaque triangular faces.

    Use only an intact triangle with a unique polygon and UV owner. The
    overlay keeps its exact clipped vertices; a normal offset is the only
    displacement. Reject a layer plan unless its actual native count drops.
    """
    from collections import Counter
    from ..shell import right
    loss=cut['loss']
    info=loss.get('surface_engine',{})
    opts=info.get('requested',{})
    if (opts.get('mode')!='pixel' or not opts.get('overdraw') or not cut['triangles']
            or 'bottom' in loss or loss['partial_alpha_pixels'] or loss['hdr_pixels']):return
    scale=np.asarray([loss['original']['width'],loss['original']['height']])
    counts=Counter(owners)
    label_counts=Counter(labels)
    grouped=defaultdict(list)
    for row in cut['triangles']:grouped[row['face']].append(row)
    skip={x['face'] for x in loss['openings']+loss['locations']}
    plans=[]
    for j,rows in grouped.items():
        if j in skip or counts[owners[j]]!=1 or label_counts[labels[j]]!=1 or len(rows)<4:continue
        t=np.asarray(uv[j],float)
        if t.min()<0 or t.max()>1 or abs(np.linalg.det(t[1:]-t[0]))<1e-14:continue
        if np.prod(np.ceil(t.max(0)*scale)-np.floor(t.min(0)*scale))>opts['max_texels']:continue
        q=np.asarray(xyz[j],float)
        edge=np.linalg.norm(q-np.roll(q,1,axis=0),axis=1)
        n=np.cross(q[1]-q[0],q[2]-q[0])
        if np.linalg.norm(n)<.01*edge.max() or edge.max()>cap:continue
        n/=np.linalg.norm(n)
        areas=Counter()
        for r in rows:areas[r['color']]+=_area(r['points'])
        if len(areas)<2 or not np.isclose(sum(areas.values()),_area(q),rtol=1e-8,atol=0):continue
        dominant=max(areas,key=areas.get)
        base=dict(face=j,points=q.tolist(),color=dominant,uv=t.tolist(),region=['base',j],layer=0)
        base_count=len(list(right(q,cap)))
        old=T.merge_rectangles([r for r in rows if r['color']==dominant],labels)
        prior=sum(1 if len(r['points'])==4 else len(list(right(np.asarray(r['points']),cap))) for r in old)
        if prior<=base_count:continue
        grouped[j]=[base]+[dict(r,points=(np.asarray(r['points'])+.001*n).tolist(),layer=1)
                           for r in rows if r['color']!=dominant]
        plans.append(dict(face=j,polygon=owners[j],color=dominant,saved=prior-base_count,offset_mm=1))
    if not plans:return
    cut['triangles']=[r for batch in grouped.values() for r in batch]
    info.update(actual='pixel',triangle_layers=plans)
    loss['triangles']=len(cut['triangles'])+2*len(cut.get('planes',()))
    note=(f"另有 {len(plans)} 个斜三角面按主色铺底，花纹沿法线抬高 1 毫米。"
          f"少用 {sum(p['saved'] for p in plans)} 件，需检查斜视、背面和相邻层。")
    loss['notes'].insert(0,note)
    cut['warning']=note

def split(vertices,faces,uv,pixels,quality,extension,alpha_cutoff,opts,bottom_faces=(),bottom_factor=1,
          *,owners=None,cap=50.):
    args=(vertices,faces,uv,pixels,quality,extension,alpha_cutoff,opts)
    if len(bottom_faces) and bottom_factor>1:
        return _fallback(*args,'朝下的贴图正在试算简化档',bottom_faces=bottom_faces,bottom_factor=bottom_factor)
    coords=np.asarray(uv,float)
    xyz=np.asarray(vertices,float)[np.asarray(faces)]
    if not np.isfinite(coords).all() or not np.isfinite(xyz).all():raise ValueError('顶点或 UV 含无效值')
    if coords.min()<0 or coords.max()>1:
        return _fallback(*args,'跨瓦片贴图须按延展方式裁切')
    if np.any(np.abs(np.linalg.det(coords[:,1:]-coords[:,:1]))<1e-14):
        return _fallback(*args,'退化 UV 须按点线裁切')
    rgb,alpha,hdr=T._image(pixels)
    h,w=alpha.shape
    scale=np.array([w,h])
    solid=(alpha>0)&(alpha>=alpha_cutoff)
    used=T._used_uv(coords,alpha.shape,extension)
    visible=used&solid
    partial=used&(alpha>0)&(alpha<1)
    hidden=None
    source=T._pack(rgb)
    mask=pattern.thin_strokes(np.where(solid,source,-1),extension=='REPEAT')&visible
    # Binary masks are clipped in original XYZ/UV space. Recheck every opening independently.
    cut=used&~solid
    openings=[]
    area=.5*np.linalg.norm(np.cross(xyz[:,1]-xyz[:,0],xyz[:,2]-xyz[:,0]),axis=1)
    wanted=area.copy()
    if cut.any():
        hidden=T._Index(solid.astype(np.int32))
        for i,(q,t) in enumerate(zip(xyz,coords)):
            p=np.column_stack([q,t*scale])
            for x,y,u,v,col,*_ in hidden.candidates(p[:,3:].min(0),p[:,3:].max(0),False):
                if col:continue
                hit=T._clip(p,x,y,u,v)
                if not hit or _area(hit)<area[i]*1e-15:continue
                hit=np.asarray(hit)
                size=_area(hit)
                openings.append(dict(face=i,boundary=hit[:,:3].tolist(),uv_boundary=(hit[:,3:]/scale).tolist(),
                                     point=hit[:,:3].mean(0).tolist(),surface_area=size))
                wanted[i]-=size
    # Keep the original palette and fitted boundary segments, but allow a 1-texel
    # minimum detail when a triangle spans a detected narrow stroke.
    thin_faces=[]
    if opts['mode']=='smart' and mask.any():
        for j,t in enumerate(coords):
            s=_bounds(t*scale,scale)
            # A hairline has adjacent high-contrast pixels along its length, not just an isolated tip.
            if np.count_nonzero(mask[s])>=3:thin_faces.append(j)
    result=_run(xyz,coords,rgb,solid,opts,thin_faces)
    info=result['stats']
    info.update(requested=opts,actual=opts['mode'])
    triangles=result.get('triangles',[])
    planes=result.get('planes',[])
    fallback=set(result.get('rest',[]))
    locations=[]
    changes=[]
    flags=np.zeros_like(used,dtype=np.uint8)
    flags[partial]|=pattern.ALPHA
    flags[hdr&visible]|=pattern.HDR
    error=np.zeros_like(flags)
    if opts['mode']=='smart':
        actual=np.zeros(len(area))
        for row in triangles:
            if not _clip_checks(row,xyz,coords,scale,hidden):fallback.add(row['face'])
            actual[row['face']]+=_area(row['points'])
        fallback.update(map(int,np.flatnonzero(~np.isclose(actual,wanted,rtol=1e-8,atol=1e-13))))
        triangles=[row for row in triangles if row['face'] not in fallback]
        _smart_loss(triangles,rgb,alpha,hdr,source,visible,mask,scale,error,flags,locations)
        info['original_triangles']=len(result['triangles'])
        info['thin_faces']=thin_faces
        # High precision also checks partial texels: a stroke can cross two
        # triangle edges without crossing a single texel centre in either.
        recut=set()
        protect=set()
        for loc in locations:
            if loc['rgb_error']>opts['tolerance'] and (quality=='high' or
                    pattern.TYPES[pattern.BLEED] in loc['issues'] and _crosses_centres(loc,scale)):
                protect.add(loc['face'])
            elif loc['face'] not in protect and _at_file_resolution(loc):
                recut.add(loc['face'])
        info.update(precision_recut=sorted(recut-protect),contrast_recut=sorted(protect),
                    initial_changed_pixels=int(np.count_nonzero(error)),initial_max_rgb_error=int(error.max()))
        protect.update(recut)
        if protect:
            fallback.update(protect)
            info['protected_faces']=sorted(protect)
            triangles=[row for row in triangles if row['face'] not in protect]
        restored=_restore_swatches(triangles,scale,source,quality,visible)
        if restored:info['restored_swatches']=restored
        if protect or restored:
            error.fill(0)
            flags.fill(0)
            flags[partial]|=pattern.ALPHA
            flags[hdr&visible]|=pattern.HDR
            locations.clear()
            _smart_loss(triangles,rgb,alpha,hdr,source,visible,mask,scale,error,flags,locations)
    else:
        changes=_pixel_loss(planes,xyz,coords,scale,rgb,solid,error,flags)
        emitted={j for row in planes for j in row['faces']}
        emitted.update(fallback)
        if any(i not in emitted and a>1e-12 for i,a in enumerate(wanted)):
            raise ValueError('逐像素分层漏掉可见原面')
        info.update(backgrounds=sum(row['base'] for row in planes),layers=max((row['layer']+1 for row in planes),default=0),
                    plane_count=len(planes),layer_changes=changes)
    reason='保护细线、明显色差、透明孔洞或文件精度范围内的窄边' if opts['mode']=='smart' else '不是连续、正交、像素对齐的矩形，或超过单面像素预算'
    extra=[]
    if fallback:
        indices=sorted(fallback)
        if len(indices)==len(faces):
            recomputed=_fallback(*args,reason)
            if opts['mode']=='smart':
                recomputed['loss']['surface_engine']['attempt']=info
            return recomputed
        classic=T.split_texture(vertices,[faces[i] for i in indices],coords[indices],pixels,quality,
                                extension=extension,alpha_cutoff=alpha_cutoff)
        for row in classic['triangles']:
            triangles.append(dict(row,face=indices[row['face']]))
        for loc in classic['loss']['locations']:
            locations.append(dict(loc,face=indices[loc['face']]))
            a,b,c,d=loc['pixel_bounds']
            cells=np.s_[b:d,a:c]
            used_here=T._used_uv([(np.asarray(loc['uv_boundary'])*scale-[a,b]).clip([0,0],[c-a,d-b])/[c-a,d-b]],(d-b,c-a),'EXTEND')
            np.maximum(error[cells],loc['rgb_error'],where=used_here,out=error[cells])
            for bit,name in pattern.TYPES.items():
                if name in loc['issues']:flags[cells][used_here]|=bit
        info.update(classic_faces=indices,reason=reason)
    if (opts['mode']=='smart' and quality in ('balanced','light') and owners is not None
            and error.any() and not partial.any() and not (hdr&visible).any()
            and len(np.unique(source[visible]))<=T._QUALITY[quality]):
        from .budget import refine
        proposed,stats=refine(triangles,xyz,coords,scale,source,solid,owners,cap,locations,error)
        if stats:
            # 保留原审计的面向、孔洞、细线、损失和精度标准。只在真实着色面积更好时采用。
            candidates=set(stats['faces'])
            replacements=[row for row in proposed if row['face'] in candidates]
            if all(_clip_checks(row,xyz,coords,scale,hidden) for row in replacements):
                after=[]
                revised_error=np.zeros_like(error)
                revised_flags=np.zeros_like(flags)
                _smart_loss(proposed,rgb,alpha,hdr,source,visible,mask,scale,revised_error,revised_flags,after)
                previous=sum(loc['surface_area'] for loc in locations)
                now=sum(loc['surface_area'] for loc in after)
                if now<previous and revised_error.max()<=error.max():
                    triangles,locations,error,flags=proposed,after,revised_error,revised_flags
                    stats.update(recovered_area=previous-now)
                    info['boundary_budget']=stats
                    if fallback:
                        info['classic_faces']=sorted(fallback-candidates)
                    extra.append(f"按原件数重排 {len(candidates)} 个曲面色界，局部 {stats['pieces_before']} → {stats['pieces_after']} 件。")
    if info.get('classic_faces'):
        extra.append(f"{len(info['classic_faces'])} 个三角面沿用原像素裁切。{reason}。")
    colors=sorted({r['color'] for r in triangles+planes})
    notes=['智能色界沿共享折线近似纹理，按实际切片统计覆盖色差。' if opts['mode']=='smart' else
           f"逐像素分层使用 {info['backgrounds']} 个底片、{info['layers']} 层。每层沿面法向错开 1 毫米，每侧扩边 {info['inflate_mm']:.5g} 毫米。请核对背面、边缘和斜视效果。"]
    if partial.any():notes.append('半透明按阈值留下实片或镂空，透明度有损失。')
    if (hdr&visible).any():notes.append('高动态范围颜色已截断。')
    if cut.any():notes.append('透明孔洞按原始像素分界复核。')
    if error.any():
        notes.insert(0,_color_warning(np.count_nonzero(error),error.max()))
    notes.extend(extra)
    changed={row['face'] for row in locations}|{i for change in changes for i in change['faces']}
    if partial.any() or (hdr&visible).any():
        changed.update(i for i,t in enumerate(coords) if (partial|hdr)[_bounds(t*scale,scale)].any())
    loss=dict(quality=quality,palette_size=len(colors),colors=colors,triangles=len(triangles)+2*len(planes),
        protected_pixels=0,rectangles=len(planes),extension=extension,**pattern.metrics(error,flags,mask,visible),
        original=dict(width=w,height=h,pixels=int(alpha.size),alpha_pixels=int((alpha<1).sum()),
            clear_pixels=int((alpha<=0).sum()),partial_alpha_pixels=int(((alpha>0)&(alpha<1)).sum()),
            hdr_pixels=int(hdr.sum()),colors=len(np.unique(source))),
        used_pixels=int(used.sum()),converted_pixels=int(visible.sum()),changed_pixels=int(np.count_nonzero(error)),
        max_rgb_error=int(error.max()),loss_pixels=int(np.count_nonzero(flags)),alpha_pixels=int((used&(alpha<1)).sum()),
        hdr_pixels=int((hdr&visible).sum()),changed_faces=sorted(changed),alpha_cutoff=alpha_cutoff,
        partial_alpha_pixels=int(partial.sum()),cutout_pixels=int(cut.sum()),source_area=float(area.sum()),
        output_area=float(wanted.sum()),cutout_area=float((area-wanted).sum()),openings=openings,
        lost_surface_area=sum(row['surface_area'] for row in locations),locations=locations,notes=notes,surface_engine=info)
    return dict(triangles=triangles,planes=planes,loss=loss,warning=notes[0] if planes or fallback or flags.any() else '')



def island_rectangles(triangles,owners):
    """Colour alone is not a region. A stroke can split a single background in two."""
    parent=list(range(len(triangles)))
    def find(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]]
            i=parent[i]
        return i
    edges={}
    for i,row in enumerate(triangles):
        points=[tuple(round(v,9) for v in p) for p in row['points']]
        key=owners[row['face']],row['color']
        for a,b in zip(points,points[1:]+points[:1]):
            other=edges.get((key,b,a))
            if other is not None:parent[find(i)]=find(other)
            edges[key,a,b]=i
    return T.merge_rectangles([dict(row,region=[find(i)]) for i,row in enumerate(triangles)],owners)
