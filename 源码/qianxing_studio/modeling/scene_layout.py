"""星构离线布局转工坊试改指令。此模块不修改当前稿。"""
from collections import Counter
from itertools import chain
from types import SimpleNamespace
import math
import random
import re
import numpy as np

from ..assets import native
from ..protocol import normalize_appearance
from ..project.schema import new_uid
from . import xinggou_offline as xg
from . import streetscape as street
from . import street_plan as plans
from .scene_contract import PLAN

_REGIONS = ('蒙德','璃月','稻妻','须弥','枫丹','纳塔','至冬','挪德卡莱','渊下宫','雪山')
_DIGITS = '零一二三四五六七八九'
_FEATURES = {'bridge':'桥','arch':'门|牌坊|鸟居|入口','tower':'塔','well':'井','stall':'摊'}
_ROLES = {'建筑':0,'原生设施':1,'自然':2,'道路':3,'原生水体':4,
          street.GROUND:-2,street.BED:-1,street.VISTA:5}


def _check(value, field, at):
    types = {'object':(dict,), 'string':(str,), 'array':(list,), 'boolean':(bool,),
             'integer':(int,), 'number':(float,int)}
    kinds=field['type']
    if isinstance(kinds,list):
        if value is None and 'null' in kinds:
            return
        kinds=next((k for k in kinds if type(value) in types.get(k,())),None)
    if type(value) not in types.get(kinds,()):
        raise ValueError(at+' 类型不对')
    if 'enum' in field and value not in field['enum']:
        raise ValueError(at+' 不支持此值')
    if isinstance(value,dict):
        options=field.get('properties',{})
        if len(value)>field.get('maxProperties',10000) or any(k not in value for k in field.get('required',())):
            raise ValueError(at+' 缺字段或数量过多')
        for k,v in value.items():
            child=options.get(k,field.get('additionalProperties',False))
            if not child or not isinstance(k,str) or not k or len(k)>100 or '\0' in k:
                raise ValueError(at+' 不认识参数 '+str(k))
            _check(v,child,at+'.'+k)
    elif isinstance(value,list):
        if not field.get('minItems',0)<=len(value)<=field.get('maxItems',16000):
            raise ValueError(at+' 项数不对')
        for n,v in enumerate(value):
            _check(v,field['items'],f'{at}[{n}]')
        if field.get('uniqueItems') and len(set(value))!=len(value):
            raise ValueError(at+' 不能重号')
    elif isinstance(value,str):
        if not field.get('minLength',0)<=len(value)<=field.get('maxLength',6000) or '\0' in value:
            raise ValueError(at+' 文字过长或含空字符')
    elif type(value) in (int,float):
        if not field.get('minimum',-1.e6)<=value<=field.get('maximum',2147483647 if isinstance(field['type'],list) else 1.e6):
            raise ValueError(at+' 超出允许范围')


def _number(s):
    if s.isdecimal():
        return int(s)
    s=s.replace('两','二')
    n=0
    for unit,v in (('百',100),('十',10)):
        if unit in s:
            head,s=s.split(unit,1)
            n+=(_DIGITS.index(head[-1]) if head else 1)*v
    return n+(_DIGITS.index(s[-1]) if s else 0)


def _plan(idea, override):
    if not idea.strip() and not override:
        raise ValueError('先写下场景想法或给出设计草案')
    p=xg.offline_plan(idea) if idea.strip() else xg.bounded_plan({})
    p['region']=next((word for word in _REGIONS if word in idea),'')
    p['road']=True
    dims=re.search(r'(\d+)\s*米?\s*[×xX*]\s*(\d+)\s*米?',idea)
    if dims:
        p.update(width=int(dims[1]),depth=int(dims[2]))
    for key,tail in [('buildings',r'(?:栋|座|间|个|顶)\s*(?:木质|石质|木|石)?(?:房屋|房|屋|建筑|帐篷|民居)'),
                     ('trees',r'(?:棵|株|个)\s*(?:乔木|松树|树木|树)'),
                     ('rocks',r'(?:块|个)\s*(?:岩石|石头|石块)')]:
        number=re.search(r'(\d+|[一二三四五六七八九十百零两]+)\s*'+tail,idea)
        if number:
            p[key]=_number(number[1])
    negative=re.compile(r'(?:不要|不放|不建|不铺|不需要|不种|不设|没有|无|禁止)([^，。；,;但只要带有]+)')
    excluded=' '.join(negative.findall(idea))
    positive=negative.sub('',idea)
    if re.search('道路|石路|步道|路',excluded):
        p['road']=False
    if re.search('水体|水面|河流?|溪流?|湖|水(?!井)',excluded) or not re.search('水(?!井)|河|溪|桥|湖',positive):
        p['water']=False
    if '树' in excluded or '乔木' in excluded:
        p['trees']=0
    if re.search('岩石|石块|石头',excluded):
        p['rocks']=0
    if re.search('房屋|建筑|木屋|帐篷',excluded):
        p['buildings']=0
    p['nativeFeatures']=[k for k in p['nativeFeatures'] if not re.search(_FEATURES[k],excluded)]
    if '纳塔' in idea and '塔' not in positive.replace('纳塔',''):
        p['nativeFeatures']=[k for k in p['nativeFeatures'] if k!='tower']
    if 'customAssets' in override:
        if 'nativeFeatures' in override:
            raise ValueError('原生设施列表只传 nativeFeatures 或 customAssets 一种')
        override=dict(override)
        override['nativeFeatures']=override.pop('customAssets')
    p.update(override)
    if 'nativeFeatures' not in override:
        if not p['water']:
            p['nativeFeatures']=[k for k in p['nativeFeatures'] if k!='bridge']
        elif override.get('water') and 'bridge' not in p['nativeFeatures'] and '桥' not in excluded:
            p['nativeFeatures'].append('bridge')
    if 'summary' not in override:
        p['summary']=('沿原生石路' if p['road'] else '沿预留通行带')+'组织建筑。'+('预留河道。' if p['water'] else '')+('优先选择'+p['region']+'建筑。' if p['region'] else '')
    return xg.bounded_plan(p)


def _catalog(p,notes):
    catalog=native.catalog()
    assets=[]
    for a in catalog.assets:
        if not xg.is_native_model(a) or a.get('conflict') or a.get('sizeUnknown'):
            continue
        # 圆形水体的原始 GLB 是水平薄片，索引高度确为零。
        if not all(math.isfinite(k) and (k>0 or (i==1 and k==0 and a['templateId']==10005108))
                   for i,k in enumerate(a['dimensions'])):
            continue
        # A stale primary ID must never resolve to another template at batch time.
        if catalog.by_template.get(a['templateId'],{}).get('identity')!=a['identity']:
            continue
        assets.append(a)
    region=p.get('region','').strip()
    if region and p['buildings']:
        def house(a):
            return (('帐篷' in a['name'] if p['theme']=='camp' else
                '石质' in a['name'] and ('房屋' in a['name'] or '遗迹' in a['name']) if p['theme']=='ruins'
                else a['name']=='木质房屋') and 4<max(a['dimensions'][::2])<16)
        keep={a['id'] for a in assets if house(a) and region in (a.get('desc','')+a['name']+' '.join(a.get('tags',[])))}
        if keep:
            assets=[a for a in assets if not house(a) or a['id'] in keep]
        else:
            notes.append('没有找到描述匹配「'+region+'」的合规格原生建筑，草案改用主题候选，请核对后再采用。')
    return SimpleNamespace(assets=assets,by_id={a['id']:a for a in assets})


def _unmodified(part,parents):
    data=part.params.get('qx_scene')
    if not isinstance(data,dict) or data.get('uid')!=part.uid:
        return False
    if part.kind!='native':
        # 点光与天色只有初始值、灯表、昼夜曲线都没变时才随同一稿重排。
        if (part.kind not in ('light','environment') or data.get('resource')!=part.kind
                or {k:v for k,v in part.params.items() if k!='qx_scene'}!=data.get('settings')):
            return False
    if (part.kind=='native' and 'resource' in data
        or part.state!='normal' or not part.export_enabled or part.link or part.parent_uid
        or part.template_uid or part.cloned_from_uid or part.uid in parents or part.anchors
        or any(part.locks.values()) or part.manual_override_fields or part.gameplay_mounts
        or part.prefab_id!=data.get('template') or part.name!=data.get('name')
        or part.export_group!=data.get('layer') or part.semantic_role!=data.get('role','part')
        or part.climbable or part.collision!=data.get('collision',True) or not part.is_static or not part.model_visible
        or part.material_slot!='default' or part.out_of_range_display_mode or part.enable_out_of_range_run
        or (part.appearance!=data['appearance'] if 'appearance' in data else
            any(part.appearance.get(k) for k in ('custom_color_enabled','custom_material_enabled','custom_finish_enabled')))):
        return False
    if part.mesh_digest and part.mesh_digest!=part.source_meta.get('canonical_mesh'):
        return False
    if (any(part.delta_location) or any(part.delta_rotation_euler) or list(part.delta_scale)!=[1.,1.,1.]):
        return False
    for field,values in [('position',part.location),('rotation',list(map(math.degrees,part.rotation_euler))),('scale',part.scale)]:
        expected=data.get(field)
        if not isinstance(expected,list) or len(expected)!=3 or any(type(v) not in (int,float) for v in expected):
            return False
        if not all(math.isclose(a,b,rel_tol=1e-6,abs_tol=1e-5) for a,b in zip(expected,values)):
            return False
    return True


def _replacement(doc,ids):
    removable,protected=[],[]
    parents={p.parent_uid for p in doc.parts.values() if p.state!='deleted_by_user'}
    for key in ids:
        if key not in doc.parts or doc.parts[key].state=='deleted_by_user':
            raise ValueError('旧件已不在稿内，请刷新后重试 '+key)
        (removable if _unmodified(doc.parts[key],parents) else protected).append(key)
    # 删除一盏灯会改写所有关联的天色。只要存在保留的天色，就连同它的灯一起保留。
    replacing=set(removable)
    linked={i for sky in doc.parts.values() if sky.kind=='environment'
            and sky.state!='deleted_by_user' and sky.uid not in replacing
            for i in sky.params.get('light_ids',[])}
    if linked:
        protected.extend(k for k in removable if k in linked)
        removable=[k for k in removable if k not in linked]
    return removable,protected


def _old_bounds(doc,removable):
    """取已应用修改器及父级后的外框。保留实际偏心，不以物件支点充当中心。"""
    try:
        import bpy
        from ..project import live
        refs=bpy.context.scene.get(live.LINKS,{})
        graph=bpy.context.evaluated_depsgraph_get()
    except ImportError:
        refs={}
    from ..protocol.math3d import blender_euler_to_matrix
    for part in doc.parts.values():
        if (part.uid in removable or part.state=='deleted_by_user' or part.kind in ('environment','light','group')
            or (not part.export_enabled and part.params.get('qx_terrain'))):
            continue
        ob=refs.get(part.uid)
        if ob and ob.type in ('MESH','CURVE','SURFACE','META','FONT'):
            ev=ob.evaluated_get(graph)
            m=np.asarray(ev.matrix_world)
            points=np.asarray(ev.bound_box)@m[:3,:3].T+m[:3,3]
            yield part,points.min(axis=0),points.max(axis=0)
        else:
            half=np.abs(blender_euler_to_matrix(part.rotation_euler))@np.asarray(part.size)*.5
            yield part,part.location-half,part.location+half


def _layout(scene,catalog,base,notes,existing,files,held,fronts):
    p=scene['design']
    rng=random.Random(p['seed'])
    occupied=list(existing)
    design=scene.get('street')
    soil=None
    road_gap=3.
    width,depth=p['width'],p['depth']
    extra=street.frontages(design,fronts,catalog,p) if design else ()
    for node in chain(sorted(scene['nodes'],key=lambda n:_ROLES[n['layer']]),extra):
        layer=node['layer']
        if node.get('slot') in held:
            continue
        row=catalog.by_id[node['assetId']]
        if layer=='道路' and not p['road']:
            continue
        if layer==street.EDGE and row['templateId'] not in files:
            try:
                files[row['templateId']]=native.checked_model(row['templateId'])
            except FileNotFoundError as exc:
                raise ValueError('路边模型缺失，保留旧稿：'+node['assetId']) from exc
        if row['templateId'] not in files:
            continue
        a,b,c=node['position']
        sx,sz,sy=node['scale']
        yaw=node['rotation'][1]
        x,y,z=-a,c,b
        if design and layer=='道路':
            # 步石支点并不总在外框正中。按实际转向、尺寸校正偏心，顶面只略高于路床。
            path,digest=files[row['templateId']]
            vertices,_=native._read(str(path),digest)
            lo,hi=vertices.min(axis=0),vertices.max(axis=0)
            ox,oy,_=(lo+hi)*.5
            if yaw:
                x+=float(oy)*sy
                y-=float(ox)*sx
            else:
                x-=float(ox)*sx
                y-=float(oy)*sy
            sz=.276/max(.001,float(hi[2]-lo[2]))
            z=.096-float(hi[2])*sz
        elif layer=='道路' and node['assetId']=='20001073':
            z-=.035
        if layer in street.SUPPORT:
            path,digest=files[row['templateId']]
            vertices,faces=native._read(str(path),digest)
            if layer==street.GROUND:
                soil=street.PlantingSurface(vertices,faces,(sx,sy,sz),x,y)
                z=soil.z
            else:
                z-=float(vertices[:,2].max())*sz
            if layer==street.ENTRY:
                # 一侧接近屋檐，另一侧止于连铺。只保留门前这条通道，不能用来种树或放灯。
                occupied.append((x,y,row['dimensions'][0]*sx/2,row['dimensions'][2]*sy/2))
        # 原版水带常宽64米或96米，分割的仅是可精确拼接的1米立方形水体。
        if layer=='原生水体' and node['assetId']=='10005106' and sx>50:
            tiles=math.ceil(sx/50)
            notes.append(f'水带宽 {sx:g} 米，按单轴 50 倍上限分为 {tiles} 件。')
            for i in range(tiles):
                yield node,row,[base[0]+x+sx*((i+.5)/tiles-.5),base[1]+y,base[2]+z],[sx/tiles,sy,sz],yaw
            continue
        if layer in ('建筑','自然','原生设施',street.EDGE,street.VISTA) and node['assetId'] not in xg.FEATURE_IDS['bridge'] and not (layer=='原生设施' and '桥' in node['name']):
            # Use the true rotated model AABB, rather than fixed point radii for crowns and stalls.
            rad=math.radians(yaw)
            co,si=math.cos(rad),math.sin(rad)
            dx,_,dy=row['dimensions']
            rx=(abs(dx*sx*co)+abs(dy*sy*si))*.5
            ry=(abs(dx*sx*si)+abs(dy*sy*co))*.5
            bx,_,by=row.get('boundsCenter',(0,0,0))
            cx=-bx*sx*co-by*sy*si
            cy=-bx*sx*si+by*sy*co
            path,digest=files[row['templateId']]
            footing=None
            if path:
                vertices,_=native._read(str(path),digest)
                xy=(vertices[:,:2]*[sx,sy])@np.array([[co,si],[-si,co]])
                lo,hi=xy.min(axis=0),xy.max(axis=0)
                cx,cy=map(float,(lo+hi)*.5)
                rx,ry=map(float,(hi-lo)*.5)
                if layer in ('建筑','自然',street.EDGE):
                    z-=float(vertices[:,2].min())*sz
                if design and layer=='建筑':
                    footing=xy,vertices[:,2]*sz+z
            if layer==street.VISTA:
                y=street.ridge_y(node,design['reach'],ry,cy)
                # 允许两座山的山脚相交，避开旧稿，包括主体区外的保留件。
                if any(abs(x+cx-j)<rx+r+.1 and abs(y+cy-k)<ry+s+.1 for j,k,r,s in existing):
                    notes.append('街尾已有保留物，未叠放 '+node['name'])
                    continue
                yield node,row,[base[0]+x,base[1]+y,base[2]+z],[sx,sy,sz],yaw
                continue
            gate=layer=='原生设施' and ('门' in node['name'] or node['assetId'] in xg.FEATURE_IDS['arch'])
            gap=road_gap
            lamp=layer==street.EDGE and not node.get('plant')
            def free(ax,ay):
                u,v=ax+cx,ay+cy
                if abs(u)+rx>width/2 or abs(v)+ry>depth/2:
                    return False
                if design and not gate:
                    box=(u,v,rx,ry)
                    if plans.crosses(box,design['clear' if lamp else 'roadbed']):
                        return False
                    if lamp and not any(abs(ax-j)<r and abs(ay-k)<s for j,k,r,s in design['roadbed']):
                        return False
                    if plans.crosses(box,(f[1:] for f in fronts)):
                        return False
                    if layer=='建筑':
                        entry=street.doorway(design,node['slot'],u,v,rx,ry,yaw)
                        if not entry or plans.crosses(entry[1:],occupied):
                            return False
                elif (not gate and min(abs(u)-rx,abs(ax))<gap) or (p['water'] and abs(v)<4+ry):
                    return False
                return all(abs(u-j)>=rx+r+.1 or abs(v-k)>=ry+s+.1 for j,k,r,s in occupied)
            if layer==street.EDGE:
                # 只在原活动点附近错开。没有空间就留白，不把灯或花搬去另一条街。
                best=next(((x+offset,y+dy) for dy in (0.,.54,-.54,1.08,-1.08)
                           for offset in ((0.,math.copysign(.52,x)) if node.get('plant') else (0.,))
                           if free(x+offset,y+dy)),None)
                if best is None:
                    continue
                x,y=best
            if design and not free(x,y):
                # 先沿相邻空地、路沿、墙脚补位。每个候选仍要能面向真实道路接出入口。
                boxes=occupied+design['roadbed']+[f[1:] for f in fronts]
                us={x,-width/2+rx-cx,width/2-rx-cx}
                vs={y,-depth/2+ry-cy,depth/2-ry-cy}
                for j,k,r,s in boxes:
                    us.update((j-r-rx-cx-.16,j+r+rx-cx+.16))
                    vs.update((k-s-ry-cy-.16,k+s+ry-cy+.16))
                if gate:
                    us={x}
                us=sorted(us,key=lambda u:(abs(u-x),u))[:20]
                vs=sorted(vs,key=lambda v:(abs(v-y),v))[:20]
                order=sorted(((u-x)**2+(v-y)**2,u,v) for u in us for v in vs)
                place=next(((u,v) for _,u,v in order if free(u,v)),None)
                if place is None:
                    notes.append('无可用占地或入口被挡，保留空地：'+node['name'])
                    continue
                x,y=place
            elif not design and not free(x,y):
                for _ in range(180):
                    u=x if gate or layer=='建筑' else rng.uniform(-width/2,width/2)
                    v=rng.uniform(-depth/2,depth/2)
                    if free(u,v):
                        x,y=u,v
                        break
                else:
                    # 对密集布置，沿既有占地边缘作一次确定性补位。建筑仍在原来一侧。
                    us={x} if gate else {x,-width/2+rx-cx,width/2-rx-cx,gap+rx-cx,-gap-rx-cx}
                    vs={y,-depth/2+ry-cy,depth/2-ry-cy}
                    if p['water']:
                        vs.update((4+ry-cy,-4-ry-cy))
                    for j,k,r,s in occupied:
                        vs.update((k-s-ry-cy-.101,k+s+ry-cy+.101))
                    best=next(((u,v) for u in sorted(us,key=lambda t:(abs(t-x),t))
                        if layer!='建筑' or u*x>0
                        for v in sorted(vs,key=lambda t:(abs(t-y),t)) if free(u,v)),None)
                    if not best:
                        notes.append('留空，未能同时满足场地和间距要求：'+node['name'])
                        continue
                    x,y=best
            if node.get('plant') and soil is not None:
                root=soil.root(x,y,min(.42,.12*min(rx,ry)))
                if root is None:
                    notes.append('根部不在平整草台，留空：'+node['name'])
                    continue
                # 原生树根的根颈在局部零点。根须在零点下，不能把最低根须当成树干接地点。
                z=root-max(0.,float(vertices[:,2].min()))*sz
            occupied.append((x+cx,y+cy,rx,ry))
            if design and layer=='建筑':
                xyz=(footing[0]+(x,y),footing[1]) if footing else None
                entry=street.doorway(design,node['slot'],x+cx,y+cy,rx,ry,yaw,xyz)
                if entry:
                    fronts.append(entry)
        yield node,row,[base[0]+x,base[1]+y,base[2]+z],[sx,sy,sz],yaw


def generate(doc,idea='',options=None):
    """Return plain, externally replayable operations for an ordinary transactional batch."""
    from . import scene_external
    options={} if options is None else options
    _check(idea,PLAN['idea'],'idea')
    _check(options,PLAN['options'],'options')
    external=options.get('scene')
    card=scene_external.brief(options['brief']) if 'brief' in options else None
    if not idea.strip() and card:
        idea=card['idea']
    override=options.get('plan',{})
    if external is not None:
        design=dict(external.get('design') or {})
        embedded=design.pop('workflowBrief',None)
        if embedded is not None:
            validated=scene_external.brief(embedded)
            if card is not None and validated!=card:
                raise ValueError('外部设计与当前需求卡不一致，请先确认。')
            card=validated
        design.pop('mode',None)
        design.pop('notes',None)
        design.setdefault('title',external.get('name','外部设计'))
        override=dict(design,**override)
    plan=_plan(idea,override)
    origin=options.get('origin',[0,0,doc.settings.get('groundHeight',0.)])
    _check(origin,PLAN['options']['properties']['origin'],'origin')
    removable,protected=_replacement(doc,options.get('replace_ids',[]))
    notes=[]
    if protected:
        notes.append('保留手改、锁定、已挂接或非本工具生成的旧件：'+str(len(protected))+' 件。')
    cat=_catalog(plan if external is None else dict(plan,region=''),notes)
    if external is None:
        scene=xg.offline_scene(plan,cat)
        notes.extend(t for t in scene['design']['notes'] if plan['road'] or '原生道路' not in t)
        street.prepare(scene,cat,notes,explicit_features=bool({'nativeFeatures','customAssets'} & override.keys()))
    composed=external is None and 'street' in scene
    old=[]
    blockers=[]
    held=set()
    fronts=[]
    old_surfaces=[]
    retained=Counter()
    kept_houses={}
    current_slots={n['slot'] for n in scene['nodes']} if composed else set()
    protected_set=set(protected)
    for part,lo,hi in _old_bounds(doc,set(removable)) if external is None else ():
        stamp=part.params.get('qx_scene',{})
        if not isinstance(stamp,dict):
            stamp={}
        layer=stamp.get('layer')
        slot=stamp.get('slot')
        # 旧版没有稳定槽位。按旧的生成名认出房屋和树，不用用户重命名后的名字。
        if composed and not slot and part.uid in protected_set:
            slot=next((n['slot'] for n in scene['nodes'] if n['name']==stamp.get('name')
                       and n['layer'] in ('建筑','自然','原生设施',street.VISTA)),None)
        if not isinstance(slot,str):
            slot=None
        if composed and slot and part.uid in protected_set:
            if slot not in held and slot in current_slots:
                retained[slot.split('/')[0]]+=1
            held.add(slot)
        if hi[2]<origin[2]-1 or lo[2]>origin[2]+25:
            continue
        x,y,_=map(float,(lo+hi)*.5)
        rx,ry,_=map(float,(hi-lo)*.5)
        in_site=abs(x-origin[0])<=plan['width']*.5+rx and abs(y-origin[1])<=plan['depth']*.5+ry
        if not in_site and not composed:
            continue
        if composed and slot and in_site:
            if slot not in held and slot in current_slots:
                retained[slot.split('/')[0]]+=1
            held.add(slot)
            if layer=='建筑':
                kept_houses[slot]=part.prefab_id,x-origin[0],y-origin[1]
                entry=street.doorway(scene['street'],slot,x-origin[0],y-origin[1],rx,ry,
                                     math.degrees(part.rotation_euler[2]))
                if entry:
                    fronts.append(entry)
        if composed and (layer in street.SUPPORT or layer=='道路' or
                (hi[2]<=origin[2]+.04 and hi[2]>=origin[2]-.2 and min(rx,ry)>2.)):
            # 保留地板是支撑面，不是覆盖整个场地的障碍。新铺装不能与同层旧面重叠。
            old_surfaces.append((layer,x,y,rx,ry))
            if layer==street.ENTRY:
                old.append((x-origin[0],y-origin[1],rx,ry))
            continue
        old.append((x-origin[0],y-origin[1],rx,ry))
        if not composed or not street.carries_own_footing(layer,part.prefab_id):
            blockers.append((x,y,rx,ry))
    if composed:
        plans.assign_houses(scene['nodes'],scene['street'],plan,cat,notes,kept_houses)
    token=new_uid('layout')
    ops=[]
    counts=Counter()
    checked={}
    skipped=set()
    clashes=Counter()
    names={p.name for p in doc.parts.values()}
    serial=Counter()
    if external is None:
        for node in scene['nodes']:
            if node['layer']=='道路' and not plan['road']:
                continue
            key=cat.by_id[node['assetId']]['templateId']
            if key in checked or key in skipped:
                continue
            try:
                checked[key]=native.checked_model(key)
            except FileNotFoundError:
                skipped.add(key)
                notes.append(f'缺少原生文件 {key} {node["name"]}，跳过该模型。')
        if removable and (skipped or any(t.startswith('缺少') for t in notes)):
            raise ValueError('替换需要的模型缺失，保留全部旧稿。'+' '.join(t for t in notes if t.startswith('缺少')))
    rows=(_layout(scene,cat,origin,notes,old,checked,held,fronts) if external is None else
          scene_external.expand(external,cat,origin,notes))
    dressing=None
    if composed and 'courtyard' in scene['street']:
        from . import courtyard as dressing
    elif composed and 'frontage' in scene['street']:
        from . import street_life as dressing
    if dressing:
        rows=dressing.furnish(rows,scene['street'],cat,origin,old,held,fronts,notes)
    for node,row,pos,scale,yaw in rows:
        key=row['templateId']
        if key not in checked:
            try:
                checked[key]=native.checked_model(key)
            except FileNotFoundError as exc:
                raise ValueError(f'外部场景缺少原生文件 {key}，未生成半份方案。') from exc
        layer=node['layer']
        if external is None and (layer in ('道路','原生水体',*street.SUPPORT) or layer=='原生设施' and
            (node['assetId'] in xg.FEATURE_IDS['bridge'] or '桥' in node['name'])):
            # Fixed road, bridge and water spans cannot be nudged off axis. Leave holes for existing edits.
            dx,_,dy=row['dimensions']
            co,si=abs(math.cos(math.radians(yaw))),abs(math.sin(math.radians(yaw)))
            rx=(co*dx*scale[0]+si*dy*scale[1])/2
            ry=(si*dx*scale[0]+co*dy*scale[1])/2
            blocked=layer not in street.SUPPORT and any(
                abs(pos[0]-x)<rx+r-.001 and abs(pos[1]-y)<ry+s-.001 for x,y,r,s in blockers)
            if blocked or any((other==layer or (layer==street.GROUND and other is None))
                              and abs(pos[0]-x)<rx+r-.001 and abs(pos[1]-y)<ry+s-.001
                              for other,x,y,r,s in old_surfaces):
                clashes[layer]+=1
                continue
        label=stem=node['name'].encode('utf8')[:51].decode('utf8','ignore') or '原生物件'
        while label in names:
            serial[stem]+=1
            label=stem+' · '+str(serial[stem]+1)
        names.add(label)
        item=dict(cmd='native',id=new_uid('site'),assetId=str(key),name=label,position=pos,
                  rotation=[0.,0.,yaw] if external is None else yaw,scale=scale,group=node['layer'])
        stamp=dict(uid=item['id'],layout=token,template=key,layer=item['group'],name=item['name'],
                   position=pos,rotation=item['rotation'],scale=scale)
        item['params']={'qx_scene':stamp}
        if composed:
            stamp['slot']=node['slot']
            if 'appearance' in node:
                item['appearance']=node['appearance']
                # 比对这一件生成时的全部外观，作者改过颜色、强度、材质或饰面均不替换。
                stamp['appearance']=normalize_appearance(node['appearance']).to_dict()
            if not node.get('collision',True):
                item['collision']=stamp['collision']=False
        if external is not None:
            item['collision']=node.get('collision',True)
            stamp['source_id']=node['id']
        if not ops:
            stamp['plan']=plan
            stamp['origin']=origin
            if card is not None:
                stamp['brief']=card
        ops.append(item)
        if node.get('locked'):
            ops.append(dict(cmd='lock',id=item['id'],locks=dict(all=True)))
        counts[node['layer']]+=1
    if dressing:
        dressing.illuminate(doc,ops,removable,held,token,scene['street'],counts,notes,names)
    for layer,n in clashes.items():
        notes.append(f'{layer}有 {n} 段与保留件占地重叠，已跳过。请检查衔接和通行。')
    if composed:
        points=scene['street']['points']
        route=dict(points=[[origin[0]+dx,origin[1]+dy,origin[2]] for dx,dy in points],
                   radius=.6,height=2.1,eye=1.65,max_step=.25,spacing=.125)
        strip=plans.bands(points,.6)
        if any(plans.crosses((x-origin[0],y-origin[1],r,s),strip,0) for x,y,r,s in blockers):
            notes.append('原有占地进入中线，请沿实际路线查通行。不会挪动保留物件。')
    trees=sum(op.get('name','').startswith('林木 ') for op in ops)+retained['树']
    rocks=sum(op.get('name','').startswith('岩石 ') for op in ops)+retained['石']
    for label,requested,placed in [('建筑',plan['buildings'],counts['建筑']+retained['建筑']),('树木',plan['trees'],trees),('岩石',plan['rocks'],rocks)]:
        if external is None and placed<requested:
            notes.append(f'{label}要求 {requested} 件，实际布置 {placed} 件，余下 {requested-placed} 件需复核可用模型和占地。')
    if not ops:
        notes.append('没有可放置的新物件，保留全部旧稿。')
        protected.extend(removable)
    else:
        ops[:0]=[dict(cmd='delete',id=k) for k in removable]
    result=dict(plan=plan,notes=notes,operations=ops,counts=dict(counts),protected=protected,
                project=doc.project_uid,revision=doc.revision)
    if composed:
        result['street_route']=route
        result['retained_counts']=dict(retained)
    if card is not None:
        result['brief']=card
    if options.get('candidates'):
        result['candidates']=scene_external.candidates(idea or plan.get('prompt',plan['summary']),cat)
    return result
