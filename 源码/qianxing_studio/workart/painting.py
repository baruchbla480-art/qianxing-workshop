"""独立招牌、提线和折画。只生成可修改的基础体，由工坊统一管理预演、版本、锁和导出。"""
import math
import hashlib
import json
import numpy as np
from mathutils import Matrix,Euler
from ..config import checked_path
from ..project import transaction as tx
from ..project.limits import capacity,MAX_PARTS
from . import strokes,layers,folded

def _image(path,o,mode):
    from ..workshop import image_data
    data=image_data(path)[::-1]
    h,w=data.shape[:2]
    if not w or not h:raise ValueError('图片为空')
    area=o.get('crop',[0,0,w,h])
    x,y,x2,y2=area
    if any(type(i)!=int for i in area) or not (0<=x<x2<=w and 0<=y<y2<=h):
        raise ValueError('crop 填左上和右下角坐标，右、下边不包含')
    rgba=data[y:y2,x:x2]
    a,b=rgba.shape[:2]
    edge=o.get('long_edge',max(a,b))
    if not isinstance(edge,int) or edge<1:raise ValueError('采样长边需要正整数')
    if edge<max(a,b):
        rows,cols=max(1,round(a*edge/max(a,b))),max(1,round(b*edge/max(a,b)))
        rgba=rgba[((np.arange(rows)+.5)*a/rows).astype(int)[:,None],((np.arange(cols)+.5)*b/cols).astype(int)[None,:]]
    if np.prod(rgba.shape[:2])>4194304:raise ValueError('请分区处理超过四百万像素的独立画片，或设置采样长边')
    rgb=np.rint(rgba[...,:3].clip(0.,1.)*255).astype(np.uint8)
    alpha=np.rint(rgba[...,3]*255).astype(int) if rgba.shape[-1]==4 else np.full(rgb.shape[:2],255)
    if mode!='lines' and np.any((alpha!=0)&(alpha!=255)) and 'alpha_threshold' not in o:
        raise ValueError('存在半透明边缘，不能当不透明片处理。请预演时明确指定 alpha_threshold（1 到 255）')
    opaque=alpha>=o.get('alpha_threshold',1)
    bg_stats={}
    if 'background' in o or 'background_tolerance' in o:opaque,bg_stats=strokes.cutout(rgb,opaque,o)
    if not opaque.any():raise ValueError('没有可见像素')
    return rgb,opaque,dict(original_size=[w,h],crop=area,partial_alpha=int(((alpha>0)&(alpha<255)).sum()),
                           sampled=rgba.shape[:2]!=(a,b),**bg_stats)

def plan(work,r):
    mode=r['mode']
    if mode not in ('flat','sign','lines','fold','ellipses','raster'):raise ValueError('未知图画方式')
    o=r.get('options',{})
    from ..bridge.art_contracts import art
    from ..bridge.mcp_server import _deep
    _deep(o,art['painting']['options'],'图画参数')
    common={'canvas_width','layer_spacing','thickness','collision_mode','rotation','empty_root'}
    source={'long_edge','crop','alpha_threshold','protect','background','background_tolerance'}
    shape={'fold_y','elevation_deg'}
    line={'exclude','protect_curves','exclude_curves','curve_radius','protect_paths','exclude_paths',
          'curve_min_length','component_min_pixels','ribbon','ribbon_config','ink','edge_engine','edge_params','operator','threshold','low','high','blur','close','pick','tolerance','stroke','color','epsilon','min_length','backing'}
    allowed=common|({'ellipses':shape,'fold':source|shape|{'coarse'},'lines':source|line}.get(mode,source|{'coarse'}))
    block=mode=='raster' and 'block' in o
    if block:allowed=common|{'block','block_manifest','bottom_step','alpha_threshold'}
    elif mode=='raster':allowed=common|shape|{'raster','primitive','crop','protect','fit_plane','cache_plan','canvas_height','grid_cm'}
    if mode=='lines':allowed.update(('primitive','backing_collision'))
    if 'backing_collision' in o and not o.get('backing'):raise ValueError('独立白板碰撞需要先启用白板')
    if 'bottom_step' in o and o.get('block')!='cube':raise ValueError('只有六面方块才能简化底面')
    if mode in ('sign','fold'):allowed=allowed|{'rect_mode','rect_config'}
    from . import image_fit
    extensions=image_fit.IMAGE_EXT|{'.json'} if mode=='ellipses' else image_fit.IMAGE_EXT
    if mode=='raster':extensions={'.json'} if block else extensions|{'.bmp'}
    path=checked_path(r['path'],extensions)
    raster_fit=mode=='ellipses' and path.suffix.lower()!='.json'
    if mode=='ellipses' and not raster_fit:allowed.add('flatten_alpha')
    if raster_fit:
        allowed|=source|{'mask','candidates','seed','refine_passes','allowed_shapes','detail_scale',
                         'auto_mask','min_coverage','max_rmse','fit_plane','splat','native_fit'}
        if 'native_fit' in o:
            if 'splat' in o:raise ValueError('原图元引导和软边引导只能选一个')
            if 'engine' not in o['native_fit']:raise ValueError('请指定原图元引擎 engine')
    if o.get('fit_plane')=='flat' and ('fold_y' in o or 'elevation_deg' in o):
        raise ValueError('平面拟合不使用折线与仰角，请选 fit_plane=fold')
    if set(o)-allowed:raise ValueError('这项参数不适合当前图画方式 '+str(sorted(set(o)-allowed)))
    raw=path.read_bytes()
    digest=hashlib.sha256(raw).hexdigest()
    group=r.get('group') or path.stem[:44]
    base=np.asarray(tx.vec3(r.get('position',[0,0,0]),'画面原点'))
    budget=r.get('budget',999)
    if type(budget)!=int or not 1<=budget<=MAX_PARTS:raise ValueError('画片预算须在 1 到 16000 件内')
    collision=o.get('collision_mode','off')
    primitive=o.get('primitive','box')
    stats=dict(path=str(path),sha256=digest,mode=mode,group=group,planes=[],collision_mode=collision)
    if block:
        primitive='plane'
        w=h=64
    elif mode=='raster':
        from . import raster
        plan_data=raster.plan(raw,o,budget)
        pieces=plan_data.pop('pieces')
        w,h=plan_data['size']
        stats.update(raster=plan_data,primitive=primitive)
        stats.update({k:plan_data[k] for k in ('crop','sampled','partial_alpha','changed_pixels','protected_pixels','changed_protected')})
    elif mode=='ellipses' and not raster_fit:
        spec=json.loads(raw.decode('utf-8-sig'))
        if not isinstance(spec,dict) or not {'image_width','image_height','layers','expected_count','fold_y'}<=set(spec):
            raise ValueError('折画清单缺少画幅尺寸、图层、预期数量或折线')
        w,h=[folded.positive_int(spec['image_'+axis],axis) for axis in ('width','height')]
        if max(w,h)>1_000_000:raise ValueError('清单画幅过大')
        o={**{k:spec[k] for k in ('canvas_width','fold_y','elevation_deg','thickness','layer_spacing') if k in spec},**o}
        models=folded.load_layers(spec['layers'],path.parent,w,h,o['fold_y'],o.get('flatten_alpha'))
        # 根清单和各层都按实际解析的同一份字节留证。组合指纹依次包含根清单、各层的 SHA-256。
        source_ids=[digest]+[origin['layer_sha256'] for _,_,_,origin,_ in models]
        stats['composition_sha256']=hashlib.sha256(bytes.fromhex(''.join(source_ids))).hexdigest()
        if sum(origin.get('original_count',len(rows)) for _,_,_,origin,rows in models)!=folded.positive_int(spec['expected_count'],'expected_count'):
            raise ValueError('清单总数与原拟合片数不符')
    else:
        rgb,opaque,image_stats=image_fit.read_source(path,raw,o) if raster_fit else _image(path,o,mode)
        del raw
        soft_rgba=image_stats.pop("_soft_rgba",None)
        stats.update(image_stats)
        h,w=rgb.shape[:2]
        protected=np.zeros((h,w),bool)
        for x,y,x2,y2 in o.get('protect',[]):
            if not (0<=x<x2<=w and 0<=y<y2<=h):raise ValueError('保护框超出采样图')
            protected[y:y2,x:x2]=True
    width=folded.number(o.get('canvas_width',4),'画幅宽度',.0001,10000)
    thick=folded.number(o.get('thickness',.002),'单层厚度',.0001,50.)
    spacing=folded.number(o.get('layer_spacing',thick+.0002),'层间距',thick,50.)
    is_fold=(o.get('fit_plane')=='fold' or bool(shape&set(o))) if raster_fit or mode=='raster' else mode in ('fold','ellipses')
    fold=folded.number(o.get('fold_y',h//2),'折线',0,h,False) if is_fold else h/2
    elevation=folded.number(o.get('elevation_deg',30),'仰角',0,90,False) if is_fold else 0.
    if is_fold and (mode in ('fold','raster') or raster_fit) and type(fold)!=int:raise ValueError('原图折线请填整数行号')
    co,si=math.cos(math.radians(elevation)),math.sin(math.radians(elevation))
    s=width/w
    drawing_height=o.get('ribbon_config',{}).get('target_height_m',h*s) if mode=='lines' else o.get('canvas_height',h*s)
    sy=drawing_height/h if mode=='raster' else s
    if o.get('grid_cm'):
        # 对齐像素边界，避免逐片舍入中心产生错缝。
        if is_fold:raise ValueError('厘米网格仅适用于平面画幅，折画需保持逆投影')
        s=max(.01,round(s*100)/100)
        sy=max(.01,round(sy*100)/100)
        width,drawing_height=w*s,h*sy
    pose=np.asarray(Euler(np.radians(o.get('rotation',[0.,0.,0.])).tolist(),'XYZ').to_matrix(),float)
    root=None
    if o.get('empty_root',block and o['block']=='cube'):
        root=tx.new_part(dict(kind='empty_host',name=group+' · 图案原点',group=group,position=base.tolist(),
            rotation=o.get('rotation',[0.,0.,0.]),model_visible=False,collision=False,
            params=dict(qx_tree='ASSEMBLY',qx_root_kind='EMPTY',qx_root_size=[.1]*3)))
        work.add_part(root)
        stats['root']=root.uid
    if block:
        from .blocks import block as build_block
        tiles,stats['block']=build_block(path,o,budget,width,spacing)
    stats['height']=drawing_height
    stats.update(size=[w,h],width=width,thickness=thick,layer_spacing=spacing,elevation_deg=elevation,fold_y=fold)
    count=0
    def emit(center,axes,size,color,info,kind='box'):
        nonlocal count
        count+=1
        if count>budget:raise ValueError(f'超过 {budget} 件，未保留半张图或删除线条')
        if min([size[0],size[2]] if block else size)<.0001 or max(size)>50:raise ValueError('画片超出可写尺寸，请调整画幅或厚度')
        if primitive!='box' and info.get('plane')!='paper':
            # 立面局部 XY 与画幅对齐，局部 Z 对准法线，偏心基础体按包围盒中心放置。
            from ..protocol.specs import PRIMITIVE_SPECS
            kind=primitive
            axes=np.asarray(axes)
            if info.get('plane')!='ground':
                axes=np.array([axes[0],axes[2],-axes[1]])
                size=[size[0],size[2],size[1]]
            if kind=='plane':size[2]=0.
            spec=PRIMITIVE_SPECS[kind]
            bounds=np.add(spec['bounds_min_blender'],spec['bounds_max_blender'])/2
            dims=np.asarray(spec['unit_size_blender'])
            center=np.asarray(center)-axes.T@(bounds*np.divide(size,dims,out=np.ones(3),where=dims>0))
        rot=Matrix((pose@np.asarray(axes).T).tolist()).to_euler()
        body=o.get('backing_collision',collision) if info.get('plane')=='paper' else collision
        p=tx.new_part(dict(name=f'{group} · {count}',group=group,kind=kind,size=list(map(float,size)),
             color=color,climbable=body=='native_and_climb',collision=body!='off',
             position=(base+pose@center).tolist(),rotation=np.degrees(rot).tolist()))
        if root:p.parent_uid=root.uid
        p.source_meta['painting']=dict(source=str(path),sha256=digest,mode=mode,size=[w,h],crop=stats.get('crop'),**info)
        work.add_part(p)
    def center(x,y,depth,ground=False,baseline=fold):
        if ground:return [(x-w/2)*s,(fold-y)*sy/si-depth*co/si,depth]
        return [(x-w/2)*s,((fold-baseline)*sy/si if si else 0)-depth,((baseline-y)*sy+depth*si)/co]
    def rectangles(values,start=0,ground=False):
        if not (values>=0).any():return
        if o.get('rect_mode')=='pixel-perfect':
            if o.get('rect_config'):raise ValueError('像素精确分层不用其他矩形算法的 rect_config')
            try:pieces=layers.optimized(values,'pixel-perfect',{})
            except RuntimeError as exc:raise ValueError('像素精确分层需要本机 Node 和完整程序。'+str(exc)) from exc
            if len(pieces)>budget-count:
                raise ValueError(f'像素精确分层需要 {len(pieces)} 片，剩余预算 {budget-count} 片，未删细节')
            status=dict(optimizer='pixel-perfect',pieces=len(pieces),layers=1+max(p[1] for p in pieces),
                        checked_pixels=int(values.size),note='原图按透明阈值转为实片后，逐像素复核层序、颜色和开孔。')
        else:
            pieces,status=layers.plan(values,budget-count,stack=mode!='flat',optimizer=o.get('rect_mode','safe-overdraw'),config=o.get('rect_config'))
        stats['planes'].append(dict(status,plane='ground' if ground else 'backdrop',start=start))
        for code,level,a,b,c,d in pieces:
            b,d=b+start,d+start
            size=[(c-a)*s,(d-b)*s/si,thick] if ground else [(c-a)*s,thick,(d-b)*s/co]
            mid=center((a+c)/2,(b+d)/2,level*spacing,ground)
            emit(mid,np.eye(3),size,f'#{code:06X}',dict(layer=level,rect=[a,b,c,d],plane='ground' if ground else 'backdrop'))
    if block:
        for mid,axes,size,color,meta in tiles:emit(mid,axes,size,color,meta)
    elif mode=='raster':
        ranges=[(0,fold,False),(fold,h,True)] if is_fold else [(0,h,False)]
        required=sum(y<end and y+dy>start for x,y,dx,dy,*_ in pieces for start,end,_ in ranges)
        if required>budget:
            raise ValueError(f'跨折线切开后需要 {required} 件，超过预算 {budget} 件。未删减画面')
        for start,end,ground in ranges:
            initial=count
            name='ground' if ground else 'backdrop'
            for x,y,dx,dy,red,green,blue,alpha in pieces:
                top,bottom=max(y,start),min(y+dy,end)
                if top>=bottom:continue
                size=[dx*s,(bottom-top)*sy/si,thick] if ground else [dx*s,thick,(bottom-top)*sy/co]
                mid=center(x+dx/2,(top+bottom)/2,0,ground)
                emit(mid,np.eye(3),size,f'#{red:02X}{green:02X}{blue:02X}',
                     dict(layer=0,rect=[x,top,x+dx,bottom],plane=name,source_alpha=alpha,
                          raster_settings=plan_data['settings'],sampled_sha256=plan_data['sampled_rgba_sha256']))
            stats['planes'].append(dict(plane=name,pieces=count-initial,start=start))
    elif mode in ('flat','sign','fold'):
        codes=layers.code(rgb)
        if o.get('coarse'):
            if w%2 or h%2:raise ValueError('轻量合并需要偶数宽高')
            from .pattern import thin_strokes
            thin=thin_strokes(codes)
            protect=protected|thin|~opaque
            keep=protect.reshape(h//2,2,w//2,2).any((1,3)).repeat(2,0).repeat(2,1)
            rough=codes[1::2,1::2].repeat(2,0).repeat(2,1)
            rough[keep]=codes[keep]
            stats.update(changed_pixels=int((rough!=codes).sum()),protected_pixels=int(keep.sum()),
                         changed_protected=int(((rough!=codes)&protect).sum()))
            codes=rough
        codes[~opaque]=-1
        if mode=='fold':
            rectangles(codes[:fold])
            rectangles(codes[fold:],fold,True)
        else:rectangles(codes)
    elif mode=='lines':
        line_width=folded.number(o.get('stroke',s),'线宽',.0001,50.)
        ink=o.get('color','#242424')
        white=o.get('backing',False)
        ratio=drawing_height/(h*s)
        if white:emit(center(w/2,h/2,-spacing),np.eye(3),[width,thick,drawing_height],'#FFFFFF',dict(plane='paper'))
        segments,stats['linework']=strokes.line_geometry(rgb,opaque,o,protected,budget-count,s)
        for a,b,length_m,width_m,meta in segments:
            dx,dy=b[0]-a[0],b[1]-a[1]
            angle=math.atan2(dy*ratio,dx)+(math.pi/2 if meta.get('long_axis')=='Z' else 0)
            rot=Matrix.Rotation(angle,3,'Y')
            mid=center((a[0]+b[0]+1)/2,h/2+((a[1]+b[1]+1)/2-h/2)*ratio,0)
            emit(mid,np.asarray(rot).T,[length_m,thick,width_m],ink,dict(segment=[a,b],**meta))
    elif raster_fit:
        guide={}
        shapes,report,planes=image_fit.fit(rgb,opaque,protected,budget,o,fold if is_fold else None,soft_rgba,guide)
        source=json.dumps(dict(sha256=digest,mask=stats.get('mask_sha256'),options=o,budget=budget,
                               shapes=shapes),sort_keys=True,separators=(',',':')).encode()
        composition=hashlib.sha256(source).hexdigest()
        stats.update(fit=report,planes=planes,shapes=shapes,composition_sha256=composition)
        sizes={'circle':'cylinder','rect':'box','triangle':'tri_prism'}
        tile=max(1,math.ceil(max(w,h)/768))
        grids={item['plane']:np.zeros((math.ceil(h/tile),math.ceil(w/tile)),np.int32) for item in planes}
        pad=(.5*thick+.0002)/s
        for index,item in enumerate(shapes):
            kind=item['shape']
            floor=item['plane']=='ground'
            x,y,a,b,angle=item['data']
            left,top,right,bottom=image_fit._bounds((kind,x,y,a,b,angle))
            area=grids[item['plane']][max(0,math.floor((y+top-pad)/tile)):math.floor((y+bottom+pad)/tile)+1,
                                      max(0,math.floor((x+left-pad)/tile)):math.floor((x+right+pad)/tile)+1]
            level=int(area.max())
            area[:]=level+1
            c,t=math.cos(math.radians(angle)),math.sin(math.radians(angle))
            def vector(x,y):return (s*x,-s*y/si,0.) if floor else (s*x,0.,-s*y/co)
            axes=np.column_stack((vector(c*a,t*a),vector(-t*b,c*b)))
            if kind=='circle':
                axes,radii,_=np.linalg.svd(axes,full_matrices=False)
            else:
                radii=np.linalg.norm(axes,axis=0)
                axes/=radii
                if abs(axes[:,0]@axes[:,1])>1.e-7:raise ValueError('折画图元出现非正交投影')
            first,second=axes.T
            frame=[first,second,np.cross(first,second)]
            metadata=dict(layer=level,plane=item['plane'],shape=index,xy=[x,y],geometry=item,
                          mask=stats.get('mask'),mask_sha256=stats.get('mask_sha256'),
                          composition_sha256=composition)
            if guide and 'elements' in guide:
                metadata['elements_sha256']=guide['stats']['elements_sha256']
                if 'source_element' in item:metadata['seed_element']=guide['elements'][item['source_element']]
            elif guide:
                metadata['splat_ir_sha256']=guide['stats']['ir_sha256']
                if 'source_splat' in item:
                    metadata['splat_seed_shape']=guide['ir']['splats'][item['source_splat']]
            emit(center(x,y,spacing*level,floor),frame,[*(radii*2),thick],
                 '#%02X%02X%02X'%tuple(item['color'][:3]),metadata,sizes[kind])
    else:
        # 原折画算法沿观察射线错层，屏幕坐标保持不变。非等比裁切的旋转椭圆用 SVD 求轴。
        grids={}
        tile=max(1,math.ceil(max(w,h)/768))
        pad=(.5*thick+.0002)/s
        for name,plane,baseline,origin,items in models:
            rectangles_set=set(origin.get('rectangles',[]))
            provenance=dict({k:v for k,v in origin.items() if k!='rectangles'},composition_sha256=stats['composition_sha256'])
            floor=plane=='ground'
            key=('ground',) if floor else ('upright',baseline)
            if key not in grids:grids[key]=np.zeros((math.ceil(h/tile),math.ceil(w/tile)),dtype=np.int32)
            grid=grids[key]
            crossed=[]
            for index,(x,y,ax,ay,bx,by,color) in enumerate(items):
                dx,dy=math.hypot(ax,bx)+pad,math.hypot(ay,by)+pad
                crossing=baseline-(y-dy+pad) if floor else y+dy-pad-baseline
                if crossing>.001:crossed.append([index,crossing])
                area=grid[max(0,math.floor((y-dy)/tile)):math.floor((y+dy)/tile)+1,
                          max(0,math.floor((x-dx)/tile)):math.floor((x+dx)/tile)+1]
                level=int(area.max())
                area[:]=level+1
                def vector(a,b):return (s*a,-s*b/si,0.) if floor else (s*a,0.,-s*b/co)
                axes,radii,_=np.linalg.svd(np.column_stack((vector(ax,ay),vector(bx,by))),full_matrices=False)
                first,second=axes.T
                frame=[first,second,np.cross(first,second)]
                # 矩形源层保留直角边。清单的矩形没有旋转，因此投影两轴仍正交。
                emit(center(x,y,spacing*level,floor,baseline),frame,[*(radii*2),thick],'#%02X%02X%02X'%tuple(color[:3]),
                     dict(layer=level,plane=plane,tag=name,shape=index,xy=[x,y],**provenance),'box' if index in rectangles_set else 'cylinder')
            stats['planes'].append(dict(plane=plane,tag=name,pieces=len(items),baseline=baseline,crossings=crossed,**origin))
    if not count:raise ValueError('没有形成可用画片')
    capacity(len(work.active_parts()),len(work.active_parts())-count-int(bool(root)))
    target=base+pose@np.array([0.,si,co])*(fold-h/2)*sy
    distance=max(5.,max(width,drawing_height)*2/max(.001,min(si,co) if is_fold else 1))
    frame_width=max(256,min(512,math.floor(4096*w/h)))
    frame_height=round(frame_width*h/w)
    if not 4<=frame_height<=4096:
        frame_height=max(4,min(4096,frame_height))
        frame_width=max(256,min(4096,round(frame_height*w/h)))
    stats.update(count=count,rotation=o.get('rotation',[0,0,0]),camera=dict(location=(target+pose@np.array([0.,-co,si])*distance).tolist(),
                  target=target.tolist(),ortho_scale=1.04*max(width,drawing_height*frame_width/frame_height),lens=50.,width=frame_width,height=frame_height),
                 note='折画只在指定正交机位与原图对齐。立式招牌用轻微分层。线稿按路径重绘，须对照原图核对取舍。')
    if raster_fit:
        stats['note']=(f"按采样像素中心核对，前景覆盖 {report['mask_coverage']:.2%}，漏 {report['missing_pixels']} 像素，"
                       f"已覆盖区颜色均方根误差 {report['covered_rgb_rmse']:.2f}。细节与边缘请看提案图，"
                       "游戏里的薄片和三棱柱朝向未实机校准。")
        if guide:
            from . import splat
            if 'elements' in guide:
                from .splat import element
                element.preserve(guide)
            else:splat.preserve(guide)
            stats['note']+=' '+guide['stats']['note']
    if block:
        stats['note']='本地模型首帧为实色画片。面朝向使用 Blender 坐标，透明孔与底面简化详见各面。'
    elif mode=='raster':
        stats['note']=(f"栅格 {w}×{h}，去底 {plan_data['cleared_background']} 像素，"
                       f"调色或合并改变 {plan_data['changed_pixels']} 像素。半透明按阈值转为实色。"
                       +('折画只在指定机位对齐。' if is_fold else ''))
    if primitive not in ('box','plane'):stats['note']+='非矩形或线框基元会改变画面覆盖。'
    if collision!='off':stats['note']+='碰撞作用于单件，请导出独立静态件。分组装饰物碰撞不能按单件推断。'
    return dict(painting=stats)
