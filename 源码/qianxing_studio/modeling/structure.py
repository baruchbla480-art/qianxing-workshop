"""把可复用的结构计算送入同一自由网格、选面、预演和回读路径。局部 XYZ，米。"""
import math
import numpy as np
from ..protocol.math3d import blender_euler_to_matrix
from . import structure_source as src

LABELS={'round_panel':'圆角板','ring':'圆管环','surface_grid':'网格曲面',
        'facade':'带洞墙与窗棂','flight':'净空楼梯','truss':'桁架','roof':'屋面与檐口',
        'joint':'榫头与榫眼','shell':'等厚围板','cut_panel':'挖孔板','floorplan':'平面图起墙','rooms':'房间与走廊','vehicle':'车身分件','survey':'多视图重建'}
EXAMPLES={
    'round_panel':dict(width=2,height=1.2,radius=.15,depth=.12,segments=6,bevel=.015),
    'ring':dict(radius=.7,radius_y=.5,wire=.05,segments=48,sides=12,axis=[0,0,1]),
    'surface_grid':dict(rows=[[[0,0,0],[1,0,.2],[2,0,0]],[[0,1,.1],[1,1,.35],[2,1,0]]],thickness=.05),
    'facade':dict(width=8,height=3,depth=.2,openings=[dict(id='door',kind='door',offset=0,width=1.2,height=2.2,locked=True)],
                  reflow=dict(bay_width=2.2,window_width=1.25,window_height=1.4,sill_height=.9,mullions_x=3,mullions_z=2),frame_width=.08),
    'flight':dict(total_height=1.6,width=1.2,available_depth=2.6,headroom_z=4,handrails=True),
    'truss':dict(span=4.,depth=.7,bays=4,chord_thickness=.09),
    'roof':dict(roof_type='gable',width=5,depth=3,base_z=3,roof_height=1.1,eave_outset=.3),
    'joint':dict(beam_width=.3,beam_height=.26,tenon_length=.18,clearance=.004),
    'shell':dict(points=[[0,0],[2,0],[2,1],[0,1]],thickness=.12,height=1),
    'cut_panel':dict(outer_rect=[0,0,3,2],cutout_rects=[[.3,.4,1.4,1.6],[2,.5,2.7,1.5]],depth=.15),
    'survey':dict(survey=''),
    'rooms':dict(width=12,depth=9,height=3,weights=[1,1,1.5,1],corridor=1.6,door_width=1),
    'vehicle':dict(width=1.8,depth=4.5,height=1.5,model='basic',piece='roof',segments=12),
    'floorplan':dict(image='',known_width_m=0,height=3),
    'gear':dict(teeth=18,module=.1,bore=.4,depth=.15,pressure=20,quality='standard'),
    'arch':dict(width=2,height=1.5,rise=.8,rim=.1,depth=.15,segments=12),
    'stairs':dict(count=6,width=1,rise=.16,run=.28)
}
FIELDS={
    'survey':'','rooms':'width depth height','vehicle':'width depth height segments',
    'arch':'width height rise rim depth segments','gear':'teeth module bore depth mate_teeth','stairs':'width count rise run',
    'facade':'width height depth frame_width','truss':'span depth bays chord_thickness',
    'flight':'total_height width available_depth headroom_z handrails','roof':'width depth base_z roof_height eave_outset',
    'joint':'beam_width beam_height tenon_length clearance','shell':'height thickness','cut_panel':'depth','floorplan':'height',
    'round_panel':'width height depth radius bevel','ring':'radius radius_y wire segments','surface_grid':'thickness'
}
INPUTS={
 'width':'宽度','height':'高度','depth':'厚度或进深','rise':'上升高度','rim':'框边厚度','segments':'分段',
 'teeth':'齿数','module':'模数','bore':'轴孔直径','mate_teeth':'配对轮齿数，0 不配对','count':'阶数','run':'每阶进深',
 'frame_width':'门窗框宽','span':'跨度','bays':'分跨数','chord_thickness':'弦杆截面',
 'total_height':'总高度','available_depth':'可用进深','headroom_z':'顶板标高','handrails':'扶手',
 'base_z':'底部标高','roof_height':'屋脊高度','eave_outset':'出檐','beam_width':'梁宽','beam_height':'梁高',
 'tenon_length':'榫长','clearance':'单边余隙','radius':'半径','radius_y':'纵向半径','wire':'管截面半径',
 'thickness':'壁厚','bevel':'倒角半径'
}
def number(x,lo=1.e-5,hi=10000):
    if type(x) not in (int,float) or not lo<=x<=hi:raise ValueError(f'结构尺寸需在 {lo} 到 {hi} 内')
    return x

def integer(x,lo=1,hi=128):
    if type(x)!=int or not lo<=x<=hi:raise ValueError(f'个数应为 {lo} 到 {hi} 的整数')
    return x

def gear_info(teeth,module,pressure,mate_teeth,*,internal_ring=False,helical_deg=0,profile_shift1=0,profile_shift2=0,backlash=0):
    integer(teeth,17,32);number(module);number(pressure,18,23)
    integer(mate_teeth,1,100000)
    if type(internal_ring)!=bool or (internal_ring and mate_teeth<=teeth):raise ValueError('内啮合的齿圈齿数必须大于第一轮')
    number(helical_deg,-85,85)
    number(profile_shift1,-3,3);number(profile_shift2,-3,3);number(backlash,0)
    result=src.gear_center_distance(teeth,mate_teeth,module,pressure_angle_deg=pressure,helical_deg=helical_deg,
              internal_ring=internal_ring,profile_shift1=profile_shift1,profile_shift2=profile_shift2,backlash=backlash)
    if result['center_distance']<=0 or not 0<result['operating_pressure_angle_deg']<90:raise ValueError('这组变位或齿隙没有可用的工作压力角或中心距')
    result['summary']=f"轴距 {result['center_distance']} 米 · 按配对参数算距离，当前网格是直齿单轮"
    return result

def facade(width=8,height=3,depth=.2,openings=None,reflow=None,**params):
    number(width);number(height);number(depth)
    if openings is None:openings=[]
    if not isinstance(openings,list) or len(openings)>64:raise ValueError('请指定最多 64 个矩形开口')
    from . import openings as windows
    pattern=params.pop('pattern',None)
    if pattern is not None:
        if openings or reflow is not None:raise ValueError('混排、手填洞口和自动重排请分开使用')
        openings=windows.expand(pattern,width,height,number(params.get('frame_width',.08)),params.pop('layout',{}))
    details={};items=[]
    for raw in openings:
        row=dict(raw)
        circle=row.get('kind')=='circle'
        if circle:
            row['kind']='window'
            if any(row.get(k,1)!=1 for k in ('mullions_x','mullions_z')):raise ValueError('圆窗不能套用方窗分格')
        elif 'segments' in row:raise ValueError('只有圆窗可指定分段')
        if circle or 'recess' in row:
            seg=integer(row.pop('segments',32),8,256)
            if seg%4:raise ValueError('圆窗分段请取四的倍数')
            details[row['id']]=(circle,seg,number(row.pop('recess',0),-depth,depth))
        items.append(src.WallOpening(**row))
    if reflow is not None:
        cfg=dict(reflow)
        nx=integer(cfg.pop('mullions_x',1));nz=integer(cfg.pop('mullions_z',1))
        for k,v in cfg.items():number(v,0 if k in ('corner_width','sill_height') else 1.e-4)
        if width/max(cfg.get('bay_width',2.4),cfg.get('window_width',1.2)+.3)>65:raise ValueError('窗格太密，请分段生成')
        locked=[op for op in items if op.locked or op.kind=='door']
        items=src.reflow_facade_bays_preserving_locked(width,locked_openings=locked,**cfg)
        for op in items[len(locked):]:op.mullions_x,op.mullions_z=nx,nz
    integer(len(items),0,64)
    if len({op.id for op in items})!=len(items):raise ValueError('开口编号重复，请给锁定窗单独编号')
    fw=number(params.get('frame_width',.08))
    for op in items:
        if not isinstance(op.id,str) or not op.id or op.kind not in ('door','window') or type(op.locked)!=bool:raise ValueError('开口需要编号、door 或 window 和布尔锁定值')
        number(op.offset,-10000);number(op.width);number(op.height);number(op.sill_height,0)
        integer(op.mullions_x);integer(op.mullions_z)
        if params.get('add_frames',True) and min(op.width,op.height)<=fw*2:raise ValueError('框厚会封住开口')
        if op.kind=='window' and params.get('add_frames',True):
            # 端格从窗框内侧量到棂的近边。下沿实物为 0.4 + 0.9 / 2 倍框宽的窗台。
            bar=fw*.55
            for name,span,count,lower in [('横向',op.width,op.mullions_x,fw),('纵向',op.height,op.mullions_z,fw*.85)]:
                if count<2:continue
                step=span/count
                widest=max(step-lower-bar/2,step-fw-bar/2,step-bar if count>=3 else 0.)
                if widest<=1e-7:
                    raise ValueError(f'{op.id} 的{name}窗棂会封死开口，请减少分格或减小框宽')
    for k,v in params.items():
        if k=='add_frames':
            if type(v)!=bool:raise ValueError('add_frames 需为布尔值')
        else:number(v,0)
    data=src.split_wall_with_openings(width,height,depth,items,**params)
    rows=data.pop('panels')+data.pop('frames')
    if details:windows.fit(rows,data,details,depth,params)
    for op in items:
        if op.kind=='door' and params.get('add_frames',True):
            if op.width-2*fw<2*params.get('agent_radius',.32) or op.height-fw<params.get('agent_height',1.85):
                data['warnings'].append(op.id+' 装框后通行净宽或净高不足')
    data['summary']=f'{len(items)} 个洞口 · {len(rows)} 个墙段和框件'
    return rows,data

def boxes(tiles,depth):
    return [dict(name=f'板段{i}',role='panel',location=[(a+c)/2,0,(b+d)/2],size=[c-a,depth,d-b]) for i,(a,b,c,d) in enumerate(tiles)]

def parts(kind,**p):
    if kind=='survey':
        from .survey import parts as survey_parts
        return survey_parts(**p)
    if kind in ('rooms','vehicle'):
        from .layout_parts import rooms,vehicle
        return (rooms if kind=='rooms' else vehicle)(**p)
    if kind=='facade':return facade(**p)
    if kind=='cut_panel':
        outer=p.pop('outer_rect')
        holes=p.pop('cutout_rects')
        if not isinstance(holes,list) or len(holes)>128:raise ValueError('请指定最多 128 个切除框')
        for a,b,c,d in [outer,*holes]:
            for t in (a,b,c,d):number(t,-10000)
            if c<=a or d<=b:raise ValueError('矩形应按左下和右上两点指定')
        rows=boxes(src.cross_section_boolean_rects(outer,holes),number(p.pop('depth',.1)))
        if p:raise ValueError('未知挖孔板参数 '+str(list(p)))
        return rows,dict(summary=f'差集保留 {len(rows)} 段')
    if kind=='floorplan':
        from ..workshop import image_data,checked_path,IMAGES
        path=checked_path(p.pop('image'),IMAGES)
        height=number(p.pop('height',3))
        width=number(p.pop('known_width_m',0))
        building=p.pop('building',None)
        if building is not None and not isinstance(building,dict):
            raise ValueError('请用对象指定 building 的楼板、楼梯及通路参数')
        if not set(p)<={'wall_ink_threshold','thin_ink_threshold'}:
            raise ValueError('请核对平面图参数')
        for val in p.values():integer(val,0,255)
        rgba=image_data(path)[::-1]
        if rgba.shape[0]*rgba.shape[1]>4000000:raise ValueError('平面图超过四百万像素，请选取目标楼层')
        # 灰度阈值按原图八位通道解释。Blender 的像素已转为线性值，透明底按白纸处理。
        c=np.clip(rgba[:,:,:3],0,1)
        rgb=np.where(c<=.0031308,c*12.92,1.055*c**(1/2.4)-.055)
        gray=np.rint(255*(1-(1-rgb)*rgba[:,:,3:4])).mean(2)
        info=src.recognize_floorplan_image(gray,known_width_m=width,include_layout=True,**p)
        if not info['ok']:raise ValueError('没有检测到连续粗墙线')
        # 半开区间以像素外沿计尺寸，朝向转成 Blender 的 +Y 向上。
        left=min(w['px_bounds'][0] for w in info['walls']);right=max(w['px_bounds'][2] for w in info['walls'])
        high=max(w['px_bounds'][3] for w in info['walls'])
        ratio=width/(right-left)
        info['meters_per_pixel']=ratio
        rows=[]
        for i,w in enumerate(info['walls']):
            x,y,u,v=w['px_bounds']
            w.update(center=[((x+u)/2-left)*ratio,(high-(y+v)/2)*ratio],size=[(u-x)*ratio,(v-y)*ratio])
            rows.append(dict(name=f'墙{i}',role='wall',location=w['center']+[height/2],size=w['size']+[height]))
        vertical=src.recognize_floorplan_image(gray.T,known_width_m=width,**p)
        for op in vertical.get('openings',[]):
            op['orientation']='vertical'
            op['px_center'].reverse()
            op['width']=round(op['width']/vertical['meters_per_pixel']*ratio,4)
        info['openings'].extend(vertical.get('openings',[]))
        if building is not None:
            rows=build_storeys(info,rows,height,building)
        info.update(summary=f"{len(rows)} 段{'墙' if building is None else '结构'} · {len(info['openings'])} 个待核对缺口",warnings=['按粗墙线起草，门扇弧线和窗位仍需核对'])
        return rows,info
    for k,v in p.items():
        if k in ('handrails','double_layer_eaves'):
            if type(v)!=bool:raise ValueError(k+' 需为布尔值')
        elif k=='bays':integer(v,1,256)
        elif k!='roof_type':
            number(v,-10000 if k=='base_z' else 0 if k in ('parapet_height','clearance','eave_outset') else 1e-5)
    if kind=='truss':return src.build_truss_beam(**p),dict(summary=f"桁架 {p['bays']} 跨")
    if kind=='roof' and p.get('roof_type')=='hip_cut':
        from .openings import hip
        p.pop('roof_type')
        return hip(**p),dict(summary='按角脊裁边的四坡屋顶')
    if kind=='roof':return src.build_roof_structure(**p),dict(summary='屋面和收边')
    if kind=='joint':
        info=src.build_mortise_tenon_joint(**p)
        slot=info['mortise_pocket'];tongue=info['tenon']['size']
        if min(tongue)<=0:raise ValueError('榫头余隙已超过材料厚度')
        a,b=slot['width']/2,slot['height']/2
        w,h=p.get('beam_width',.2)/2,p.get('beam_height',.2)/2
        rows=boxes(src.cross_section_boolean_rects([-w,-h,w,h],[[-a,-b,a,b]]),slot['depth'])
        rows.append(dict(name='榫头',role='tenon',location=[0,0,0],size=tongue))
        return rows,dict(info,summary=f"单边余隙 {info['clearance_m']*1000:g} 毫米")
    if kind=='flight':
        if p['total_height']/p.get('max_riser',.2)>2048:raise ValueError('单段楼梯超过 2048 阶')
        info=src.build_stairs_with_clearance(**p)
        return info.pop('parts'),dict(info,summary=f"{info['step_count']} 阶 · 进深 {info['total_run_m']} 米")
    raise ValueError('未知构件')

def build_storeys(info, walls, height, options):
    """可选的楼层实体。首层使用追踪图，追加层可沿用首层或传入上游楼层清单。"""
    import copy
    from .floor_plan import _build_floor_plan, floor_plan_walk_check
    p=dict(options)
    if set(p)-{'roof','stairs','glass','heights','levels','entrance','cell','margin','panels'}:
        raise ValueError('请核对楼层参数')
    for name in ('roof','glass','panels'):
        if name in p and type(p[name])!=bool:raise ValueError(name+' 应使用布尔值')
    cell=number(p.pop('cell',.1),.001)
    margin=number(p.pop('margin',.22),0)
    levels=p.pop('levels',[])
    if not isinstance(levels,list):raise ValueError('levels 请填追加层的列表')
    first=copy.deepcopy(info['floor_trace'])
    if not first.get('slab'):raise ValueError('无法确定楼板，请检查建筑尺寸和外墙开口')
    dx,dy=np.asarray(first['size'])/2
    for kind in ('slab','doors','windows'):
        for v in first[kind]:
            for k in range(6 if kind=='doors' else 4):
                v[k]=round(float(v[k]+(dy if k%2 else dx)),6)
    if first.get('entrance'):
        first['entrance']=[float(first['entrance'][0]+dx),float(first['entrance'][1]+dy)]
    # 原来的门扇半径每次递增 4 像素。若与实测洞口仅相差一个步长，过梁要接到两端的墙头。
    left=min(w['px_bounds'][0] for w in info['walls'])
    bottom=max(w['px_bounds'][3] for w in info['walls'])
    ratio=info['meters_per_pixel']
    for d in first.get('doors',[]):
        axis=int(d[2]-d[0]<d[3]-d[1])
        for o in info['openings']:
            if o['kind']!='door' or (o['orientation']=='vertical')!=axis:continue
            x,y=o['px_center']
            center=((x-left)*ratio,(bottom-y)*ratio)
            if math.dist(center,((d[0]+d[2])/2,(d[1]+d[3])/2))>4*ratio:continue
            if abs(d[axis+2]-d[axis]-o['width'])>4*ratio+.0001:continue
            d[axis]=center[axis]-o['width']/2
            d[axis+2]=center[axis]+o['width']/2
            d[axis+4]=d[axis] if d[axis+4]<center[axis] else d[axis+2]
            break
    # 避免按楼板网格重采样时切掉薄墙。
    first['walls']=[[c['location'][k%2]+sign*c['size'][k%2]/2 for k,sign in enumerate((-1,-1,1,1))] for c in walls]
    p['floors']=[first]+[copy.deepcopy(first) if f=='repeat' else f for f in levels]
    for f in p['floors']:
        if not isinstance(f,dict):raise ValueError('附加楼层请填 repeat 或楼层数据')
        for key in ('slab','windows','doors','walls'):
            for rect in f.get(key,[]) or []:
                for x in rect[:6 if key=='doors' else 4]:number(x,-10000)
                if rect[2]<=rect[0] or rect[3]<=rect[1]:raise ValueError('楼层矩形范围为空')
    if 'entrance' in p:
        if not isinstance(p['entrance'],list) or len(p['entrance'])!=2:raise ValueError('入口需要二维位置')
        for x in p['entrance']:number(x,-10000)
    p.setdefault('heights',[height])
    p.setdefault('glass',False)
    rows,layout=_build_floor_plan(p,0)
    if p.get('panels'):
        for x,y,z,angle,length,h in layout['door_panels']:
            if length<=0 or h<=0:raise ValueError('门板比预留间隙还小')
            rows.append(dict(name='门板'+str(len(rows)),role='door',size=[length,.04,h],
                             location=[x+math.cos(angle)*length/2,y+math.sin(angle)*length/2,z+h/2],
                             rotation_euler=[0,0,angle]))
    info.update(layout=layout,walk=floor_plan_walk_check(layout,cell,margin))
    return rows

def _rounded(width=2,height=1,radius=.1,depth=.12,segments=6,bevel=0,bevel_steps=3):
    # stage3_car/geom.py rounded 和 panel。按四角和前后倒角弧分别取样。
    from ..workshape.profiles import loft_sections
    number(width);number(height);number(depth);integer(segments,1,126);integer(bevel_steps,1,32)
    number(radius,1.e-5,min(width,height)*.5-1.e-6)
    number(bevel,0,min(radius,depth*.5)-1.e-6)
    rings=[]
    for side in (-1,1):
        for a in (np.linspace(0,.5*math.pi,bevel_steps+1)[::side] if bevel else [0.]):
            r=radius-bevel*(1-math.cos(a))
            z=side*(depth*.5-bevel+bevel*math.sin(a))
            ring=[]
            for j,(sx,sy) in enumerate(((1,1),(-1,1),(-1,-1),(1,-1))):
                for t in np.linspace(j*math.pi/2,(j+1)*math.pi/2,segments+1):
                    ring.append([sx*(width/2-radius)+r*math.cos(t),sy*(height/2-radius)+r*math.sin(t),z])
            rings.append(ring)
    if sum(map(len,rings))>50000:raise ValueError('圆角板超过五万个点，请减小细分')
    return loft_sections(rings)

def _ring(radius=.7,radius_y=None,wire=.05,segments=48,sides=12,axis=(0,0,1)):
    from mathutils import Vector
    rx=number(radius);ry=rx if radius_y is None else number(radius_y)
    number(wire,1.e-5,min(rx,ry)**2/max(rx,ry)-1.e-6)
    integer(segments,3,512);integer(sides,3,256);integer(segments*sides,9,50000)
    if len(axis)!=3 or not np.isfinite(axis).all() or np.linalg.norm(axis)<1e-8:raise ValueError('环的轴向必须是非零三维向量')
    rot=np.asarray(Vector(axis).to_track_quat('Z','Y').to_matrix())
    vs=[];fs=[]
    # 椭圆截面的朝向取实际切线的垂线，连接最后一个环到第一个环。
    for i in range(segments):
        a=i*2*math.pi/segments
        x,y=math.cos(a),math.sin(a)
        n=np.array([x/rx,y/ry])
        n/=np.linalg.norm(n)
        for j in range(sides):
            b=j*2*math.pi/sides
            q=np.array([rx*x,ry*y])+wire*math.cos(b)*n
            vs.append([*q,wire*math.sin(b)])
            k=i*sides;h=(i+1)%segments*sides
            t=(j+1)%sides
            fs.append([k+j,h+j,h+t,k+t])
    return np.asarray(vs)@rot.T,fs

def _grid(rows,wrap=False,thickness=0):
    a=np.asarray(rows,float)
    if a.ndim!=3 or a.shape[2]!=3 or a.shape[0]<2 or a.shape[1]<(3 if wrap else 2) or not np.isfinite(a).all():
        raise ValueError('曲面网格每行给相同数量的 XYZ 点')
    n,m,_=a.shape
    number(thickness,0);integer(n*m,4,25000 if thickness else 50000)
    if type(wrap)!=bool:raise ValueError('wrap 应为布尔值')
    v=a.reshape(-1,3)
    fs=[(i*m+j,i*m+(j+1)%m,(i+1)*m+(j+1)%m,(i+1)*m+j) for i in range(n-1) for j in range(m if wrap else m-1)]
    if not thickness:return v,fs
    edges=set();normals=[[] for _ in v]
    for face in fs:
        for i,k in enumerate(face):
            j=face[(i+1)%4]
            if (j,k) in edges:edges.remove((j,k))
            else:edges.add((k,j))
            d=np.cross(v[j]-v[k],v[face[i-1]]-v[k])
            if np.linalg.norm(d)<1.e-10:raise ValueError('曲面网格退化')
            normals[k].append(d/np.linalg.norm(d))
    offsets=[]
    for basis in normals:
        u=np.mean(basis,axis=0)
        u/=max(np.linalg.norm(u),1.e-7)
        scale=np.min(np.asarray(basis)@u)
        if scale<1.e-4:raise ValueError('网格法线折返，无法确定内侧')
        offsets.append(u*thickness/scale)
    k=len(v)
    return np.vstack((v,v-offsets)),fs+[tuple(i+k for i in reversed(face)) for face in fs]+[(j,i,i+k,j+k) for i,j in edges]

def build(kind,**params):
    if kind=='joint' and any(k in params for k in ('slot_width','slot_height','slot_offset','slot_axis','tilt','piece','pullout')):
        from .joint import joint
        return joint(**params)
    if kind in ('round_panel','ring','surface_grid'):
        v,f={'round_panel':_rounded,'ring':_ring,'surface_grid':_grid}[kind](**params)
        return v,f,dict(summary=f'{LABELS[kind]} · {len(v)} 点 {len(f)} 面')
    if kind=='shell':
        points=params.pop('points')
        for k,v in params.items():number(v,-10000 if k=='z0' else 1.e-5)
        a=np.asarray(points,float)
        if a.ndim!=2 or a.shape[1]!=2 or len(a)>2048 or not np.isfinite(a).all():raise ValueError('围板需闭合的二维轮廓')
        v,f=src.shell_thick_polygon(a,**params)
        inner=v[2*len(a):3*len(a),:2]
        same=(np.diff(v[:len(a),:2],axis=0,append=v[:1,:2])*np.diff(inner,axis=0,append=inner[:1])).sum(1)
        if np.min(same)<1e-10:raise ValueError('边厚过大使内圈反折')
        return v,f,dict(summary=f'{len(a)} 边围板')
    rows,info=parts(kind,**params)
    if not rows or len(rows)>6000:raise ValueError('请检查构件，无实体或切分超过 6000 段')
    vertices=[];faces=[];ranges=[]
    for row in rows:
        if 'geometry' in row:v,f=row['geometry']
        elif row.get('shape')=='tri_prism':
            # 端墙尖顶朝 +Z，左右沿墙厚。直接构造两片三角，不依赖早期三棱柱轴向。
            depth,height,t=row['size']
            v=np.array([[x,y,z] for x in (-t/2,t/2) for y,z in ((-depth/2,-height/2),(depth/2,-height/2),(0,height/2))])
            f=[[0,2,1],[3,4,5],[0,1,4,3],[1,2,5,4],[2,0,3,5]]
        else:
            v=np.array([[x,y,z] for z in (-.5,.5) for y in (-.5,.5) for x in (-.5,.5)])*row['size']
            if 'rotation_euler' in row:v=v@blender_euler_to_matrix(row['rotation_euler']).T
            f=[[0,2,3,1],[4,5,7,6],[0,1,5,4],[2,6,7,3],[0,4,6,2],[1,3,7,5]]
        ranges.append(dict(name=row['name'],role=row['role'],first=len(faces),count=len(f)))
        faces.extend([[i+len(vertices) for i in face] for face in f])
        vertices.extend(v+row['location'])
    return np.asarray(vertices),faces,dict(info,components=ranges)
