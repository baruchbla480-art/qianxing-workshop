"""疯狂世界原文导航、真网格检查及离线预览。动作和上游程序均为固定白名单。"""
from pathlib import Path
import math
import uuid
from . import cw_schema as schema

# 每种题材同时给出原文、原始作品、实物配图和对应检查的方法，正文按原样返回。
TOPICS = {
 'planting':('树|种植|草丛|植被|灌木|花坛|园林|植物','planting scenic-prefab-recipes','valley-loop/build.py','valley-loop/route-overview.jpg','planting'),
 'dressing':('陈设|店铺|摊位|商铺|重复|街面|摆设','decoration-review dressing-repetition macro-worldbuilding-guide','room-entry/build.py','room-entry/room-entry.jpg','check_dressing'),
 'road':('路面|路径|道路|斜坡|转角|通行|栈道|坡道|沿路|路口','roads-and-terrain road-bend-example visibility','road-bend/check.py','road-bend/before-after.jpg','check_visibility'),
 'reference':('参考图|粗模|初稿|精修|还原|对照|地标|同机位','scene-craftsmanship art-comparisons visibility','road-bend/plate.py','road-bend/before-after.jpg','check_landmark'),
 'light':('灯光|夕阳|夜景|光照|氛围','lighting-and-atmosphere art-comparisons','gallery/build.py','gallery/harbour-night.png','compare_vistas'),
 'interior':('室内|内部|房间|室外|机关室|展厅','interior-art-direction gameplay-and-interior-guide room-entry-example','room-entry/build.py','room-entry/room-entry.jpg','check_visibility'),
 'landscape':('景观|庭园|远山|景点|自然|风景|背景山','scenic-composition scenic-prefab-recipes valley-loop-example','valley-loop/check.py','valley-loop/route-overview.jpg','audit_scene'),
 'painting':('像素|图案|图元画|折画|纸雕|抠图|体素','2d-primitive-art folded-painting','no-install/bench.json','skyfin/stages.jpg','build_folded_painting'),
 'export':('导出|回读|gia|网页|交付','routes-and-capabilities backend-compatibility','no-install/bench.json','kits/terrace.png','export_gia'),
 'prop':('车辆|汽车|飞船|道具|家具|雕塑|提灯|机甲|战舰|船体','hero-props modeling-cases prefab-assemblies','skyfin/check_clearance.py','skyfin/exploded.jpg','scene_builder'),
 'shape':('白模|形状|构件|拱窗|轮廓|基本体|基础体','shape-language primitive-building-and-dressing modeling-cases','kits/assemblies.py','kits/wall_corner.png','assembly_repetition'),
 'building':('楼|殿|房|屋|建筑|城市|城镇|小镇|村|亭|塔|街|檐|窗|门|墙|庭院|山城|璃月|稻妻|枫丹|蒙德','building-art-direction building-art-cases macro-worldbuilding-guide region-style-guides','kits/assemblies.py','gallery/island-city.png','audit_scene'),
}


def guide(question,topic,actor,offset=0):
    import re
    from . import archive
    topics=([key for key,(words,*_) in TOPICS.items() if re.search(words,question,re.I)] or ['shape']) if topic=='auto' else [topic]
    files=['SKILL.md','references/geometry-and-visual-qa.md','references/shape-language.md']
    images=[]
    for name in topics:
        _,refs,case,image,checker=TOPICS[name]
        files.extend('references/'+s+'.md' for s in refs.split())
        files.extend(['examples/'+case,'scripts/'+checker+'.py'])
        images.append('assets/'+image)
    if 'building' in topics:
        images.insert(0,'references/building-art-color-study.webp')
    if {'building','shape'} & set(topics):
        files.append('scripts/scene_builder.py')
    if 'shape' in topics:files.append('scripts/voxel_art.py')
    if 'reference' in topics:
        files.extend(['scripts/compare_vistas.py','scripts/review_views.py'])
    if 'painting' in topics:
        files.extend(['scripts/prepare_painting_cutout.py','scripts/geometric_art.py','scripts/voxel_art.py'])
    sources=[]; originals={}; keys=[]
    for path in dict.fromkeys(files+images):
        key='疯狂世界/'+path
        sources.append(archive.describe(key))
        real=archive.source_path(key)
        if path not in images:
            originals[key]=real.read_bytes().decode('utf8')
        else:
            keys.append(key)
    for source in sources:
        if source['kind']=='text':
            keys.extend(k for k in source['related'] if archive.kind(archive.catalog()[k])=='image')
    # 联读沿用 originals 全文接口，首篇与单篇检索用同一套配图与续读字段。
    doc=archive.read('疯狂世界/SKILL.md',lines=15 if actor=='user' else None)
    doc['images']=list(dict.fromkeys(keys))
    result=dict(document=doc,originals=originals,message='原文、示例与配图只供阅读。未获准执行、联网或操作存档。',
                topics=topics,sources=sources,results=[])
    return archive.illustrations(result,actor,offset)


def _validate(value, spec, label):
    if 'oneOf' in spec:
        for branch in spec['oneOf']:
            try:_validate(value,branch,label)
            except ValueError:continue
            return
        raise ValueError(label+' 类型或数据无效，请核对体素坐标和颜色')
    ty=spec.get('type')
    valid={'integer':type(value) is int,'number':type(value) in (int,float),'boolean':type(value) is bool,
           'object':isinstance(value,dict),'array':isinstance(value,list),'string':isinstance(value,str)}
    if not valid[ty] or ('enum' in spec and value not in spec['enum']):
        raise ValueError(label+' 类型或选项无效')
    if ty=='object':
        for key in spec.get('required',()):
            if key not in value:raise ValueError(label+' 缺少 '+key)
        if len(value)<spec.get('minProperties',0):raise ValueError(label+' 内容不完整')
        for key,item in value.items():
            child=spec.get('properties',{}).get(key,spec.get('additionalProperties'))
            if not key.strip() or not child:raise ValueError(label+' 不接受字段 '+key)
            _validate(item,child,label+'.'+key)
    elif ty=='array':
        if not spec.get('minItems',0)<=len(value)<=spec.get('maxItems',math.inf):
            raise ValueError(label+' 长度不符')
        for n,item in enumerate(value):_validate(item,spec['items'],f'{label}[{n}]')
        if spec.get('uniqueItems') and len(set(value))!=len(value):raise ValueError(label+' 重复')
    elif ty in ('integer','number'):
        if (not math.isfinite(value) or value<=spec.get('exclusiveMinimum',-math.inf)
            or not spec.get('minimum',-math.inf)<=value<=spec.get('maximum',math.inf)):
            raise ValueError(label+' 数值超出范围')
    elif ty=='string' and not value.strip():raise ValueError(label+' 不能为空')


def execute(doc,obs,r,actor):
    params=r['context']['crazyworld']
    _validate(params,schema.SCHEMA,'crazyworld')
    mode=params['mode']
    unused=(params.keys()-schema.MODES[mode].keys())-{'mode'}
    if unused:raise ValueError(mode+' 不接受 '+', '.join(sorted(unused)))
    if set(r['context'])!={'crazyworld'} or any(k in r for k in ('document','start','lines')):
        raise ValueError('场景检查和单篇阅读请分开提交')
    if mode in ('build','voxel'):
        from .cw_plan import plan
        return plan(doc,params)
    if mode=='cutout':
        from .cw_evidence import cutout
        return cutout(doc,params,actor)
    if mode=='guide':return guide(r.get('question',''),params.get('topic','auto'),actor,r.get('image_offset',0))
    if mode=='proof':
        from .cw_proof import proof
        geometry=_geometry(doc,obs)
        return proof(audit(doc,obs,params,geometry),geometry,params,actor)
    if mode=='audit':return audit(doc,obs,params)
    if mode=='web':return web(doc,obs,params)
    from .cw_evidence import evidence
    return evidence(doc,params,actor)


def _geometry(doc,obs):
    import bpy
    from ..assets import native
    from ..preview.render import subjects
    visible=set(subjects(doc,obs,{},'scene'))
    graph=bpy.context.evaluated_depsgraph_get()
    vertices={}; triangles={}; names={}; meta={}; yaws={}; inverse={}; catalog={}; entities=[]; omitted={}
    for key,obj in obs.items():
        part=doc.parts.get(key)
        if obj not in visible or obj.hide_render:
            omitted[key]='隐藏或非原稿';continue
        if obj.type not in {'MESH','CURVE','FONT','SURFACE','META'}:
            omitted[key]='非几何对象 '+obj.type;continue
        eo=obj.evaluated_get(graph)
        mesh=eo.to_mesh()
        if not mesh:
            omitted[key]='未取得求值网格';continue
        try:
            mesh.calc_loop_triangles()
            if not mesh.loop_triangles:
                omitted[key]='没有三角面';continue
            mat=eo.matrix_world.copy()
            mirrored=mat.to_3x3().determinant()<0
            vertices[key]=[mat@v.co for v in mesh.vertices]
            triangles[key]=[tuple(reversed(t.vertices)) if mirrored else tuple(t.vertices) for t in mesh.loop_triangles]
        finally:eo.to_mesh_clear()
        if mat.determinant():inverse[key]=mat.inverted()
        names[key]=part.name
        pid=part.prefab_id
        meta[key]=(pid,part.name)
        yaws[key]=-math.degrees(math.atan2(mat[1][0],mat[0][0]))
        if pid and part.kind in ('native','native_asset') and pid not in catalog:
            try:
                row=native.part_entry(part)
                catalog[pid]=' '.join(str(row.get(k) or '') for k in ('name','category','internalName','tags')).strip()
            except (ValueError,OSError,KeyError):
                catalog[pid]=''
        scale=dict(zip('xyz',list(mat.to_scale())))
        entities.append(dict(entity_id=key,name=part.name,prefab_id=pid,scale=scale,collision={'is_active':part.collision}))
    if not vertices:raise ValueError('当前可见原稿没有可检查的三角面')
    return vertices,triangles,names,meta,yaws,inverse,catalog,entities,omitted


def _enclosure(vertices,names,prefixes,center,gap):
    # 逐件求从观察点看去的水平角区间。只量方位，窗洞、视高与遮挡另用视线复核。
    segments=[]
    for key,name in names.items():
        if not name.lower().startswith(tuple(s.lower() for s in prefixes)):continue
        angles=sorted(math.degrees(math.atan2(v.y-center[1],v.x-center[0]))%360 for v in vertices[key])
        if not angles:continue
        nxt=angles[1:]+[angles[0]+360]
        _,start,end=max((b-a,b%360,a) for a,b in zip(angles,nxt))
        if start>end:segments.extend([(0,end),(start,360)])
        else:segments.append((start,end))
    merged=[]
    for a,b in sorted(segments):
        if merged and a<=merged[-1][1]:merged[-1][1]=max(b,merged[-1][1])
        else:merged.append([a,b])
    openings=[]
    if not merged:openings=[dict(start=0,end=360,degrees=360)]
    else:
        for i,(_,b) in enumerate(merged):
            stop=merged[(i+1)%len(merged)][0]+(360 if i+1==len(merged) else 0)
            if stop-b>gap:openings.append(dict(start=round(b,2),end=round(stop%360,2),degrees=round(stop-b,2)))
    return dict(center=center,gap_deg=gap,openings=openings,note='按背景件在水平面的角范围筛查，按相应方向复看实景。')


def audit(doc,obs,p,geometry=None):
    from . import cw_checks as cw
    vertices,triangles,names,meta,yaws,inverse,catalog,entities,omitted=geometry or _geometry(doc,obs)
    for field in ('expected_float','detail_ids','focus'):
        missing=set(p.get(field,()))-vertices.keys()
        if missing:raise ValueError(field+' 找不到可见实物 '+', '.join(sorted(missing)))
    mode=p.get('scene_scale','auto')
    span=max(max(v[i] for vs in vertices.values() for v in vs)-min(v[i] for vs in vertices.values() for v in vs) for i in range(2))
    scale=cw.infer_scene_scale(span,len(vertices)) if mode=='auto' else mode
    cap=p.get('max_findings',30)
    rules=dict(name_prefixes=[],prefab_ids=set(),entity_ids=set(p.get('expected_float',())))
    integrity,warnings=cw.analyze_request_entities(entities,mode,catalog)
    integrity.update(warnings=warnings,roundtrip=dict(status='skipped',reason='当前原稿几何检查，文件回读请用 verify'))
    grounding=cw.check_grounding(vertices,triangles,names,p.get('gap_threshold',.02 if scale=='prop' else .25),
        cap,meta,rules,None if p.get('no_world_ground') else p.get('ground_z',0.),scale,catalog,inverse)
    if 'expected_plants' in p:
        grounding['expected_plants']=p['expected_plants']
        if grounding['planting_count']!=p['expected_plants']:
            grounding['warnings'].append(dict(code='planting_count_mismatch',message='地栽数量与计划不符'))
    prefixes=p.get('backdrop_prefixes') or ['背景山','远山','背景·','backdrop']
    comp=cw.check_composition(vertices,names,meta,yaws,rules,mode,cap,p.get('allow_primitives',False),
          p.get('composition_goals',[]),catalog,prefixes,p.get('ground_z'),
          set(p['detail_ids']) if 'detail_ids' in p else None,p.get('expected_assemblies'))
    if p.get('intentional_repetition'):
        codes={'clone_army_grid','assembled_building_repetition','adjacent_duplicate_building','repeated_building_prefab'}
        comp['intentional']=[row for row in comp['warnings'] if row['code'] in codes]
        comp['warnings']=[row for row in comp['warnings'] if row['code'] not in codes]
        comp['warning_count']=len(comp['warnings'])
    if 'enclosure_center' in p:
        comp['enclosure']=_enclosure(vertices,names,prefixes,p['enclosure_center'],p.get('enclosure_gap_deg',15))
        if comp['enclosure']['openings']:comp['warnings'].append(dict(code='enclosure_gap',message='围合有开口，请按方位核对'))
        comp['warning_count']=len(comp['warnings'])
    elif 'enclosure_gap_deg' in p:raise ValueError('请传围合观察点 enclosure_center')
    checks=dict(integrity=integrity,composition=comp,grounding=grounding,
                coplanar=cw.check_coplanar(vertices,triangles,names,cap),
                clipping=cw.check_clipping(vertices,triangles,names,cap,meta,catalog))
    if 'vistas' in p:
        checks.update(_route(vertices,triangles,meta,inverse,p))
    elif set(p)&{'focus','groups','samples','width','height','tolerance'}:raise ValueError('请指定行进机位 vistas')
    coverage=cw.audit_coverage(checks)
    decision=cw.audit_decision(checks)
    decision['blockers'].append('current_geometry_only')
    codes=[row['code'] for val in checks.values() for row in val.get('warnings',[])]
    summary=f"原稿 {len(vertices)} 件，天际线高比 {comp['skyline_ratio']}，台地 {comp['terrace_tiers']} 层，种植待查 {grounding['planting_review_count']} 棵，意外悬空 {grounding['unexpected_full_float_count']} 件。"
    text='、'.join(codes) if codes else '未触发规则警告，仍请检查候选和未覆盖项。'
    return dict(message=summary+text+' 文件回读另验。',results=[dict(title=key,**val) for key,val in checks.items()],
                sources=[],checks=checks,coverage=coverage,acceptance=decision,omitted=omitted,
                unresolved_catalog=[k for k,v in catalog.items() if not v],parts=names,revision=doc.revision,
                limitations=['当前可见原稿，隐藏件、非网格和未采到的表面不能判合格。','按上游语义筛查碰撞与种植。松散网格、透明材质和名称识别须结合实物复核。'])


def _route(vertices,triangles,meta,inverse,p):
    import bpy
    from collections import Counter
    from types import SimpleNamespace
    from . import cw_checks as cw
    from ..preview.render import studio

    def index(keys):
        points=[]; faces=[]; owners=[]
        for key in keys:
            base=len(points)
            points.extend(vertices[key])
            for face in triangles[key]:
                faces.append(tuple(base+v for v in face))
                owners.append(key)
        return cw.BVHTree.FromPolygons(points,faces,all_triangles=True),owners

    class Entity(SimpleNamespace):
        def get(self,label):
            return meta[self.name][0] if label=='gil_prefab_id' else None

    groups={}; owners={}
    for g in p.get('groups',[]):
        gid=g['id']
        if gid in groups or 'anchor' in g['members']:raise ValueError('陈设组编号或 anchor 重复')
        refs={}
        for role,key in dict(g['members'],anchor=g['anchor']).items():
            if key in owners or key not in inverse:raise ValueError('陈设组有重复件、无效矩阵或找不到的可见件 '+key)
            owners[key]=gid
            refs[role]=Entity(name=key,matrix_world=inverse[key].inverted())
        groups[gid]=dict(kind=g['kind'],zone=g.get('zone'),intent=g.get('intent'),refs=refs)
    cw.describe(groups,vertices)
    if 'tolerance' in p and not groups:raise ValueError('tolerance 需要填写陈设组 groups')
    focus=p.get('focus',[])
    if not groups and not focus:raise ValueError('行进机位需要焦点 focus 或陈设组 groups')
    vistas=p['vistas']
    if len({v['name'] for v in vistas})!=len(vistas):raise ValueError('行进机位名不能重复')
    bounds=tuple(cw.Vector([fn(v[i] for points in vertices.values() for v in points) for i in range(3)]) for fn in (min,max))
    world,faces=index(vertices)
    subject=index(focus)[0] if focus else None
    width,height=p.get('width',1280),p.get('height',800)
    samples=p.get('samples',160)
    grid=(samples,max(1,round(samples*height/width)))
    if grid[0]*grid[1]>1048576:raise ValueError('单帧采样过大，请降低采样宽度或核对画幅')
    seen=[]; views=[]; warnings=[]
    with studio() as (scene,owned):
        camera=bpy.data.cameras.new('千星工坊 · 行进检查')
        owned.append(camera)
        scene.render.resolution_x=width
        scene.render.resolution_y=height
        for vista in vistas:
            if focus:
                item=cw.measure(scene,camera,vista,grid,subject,set(focus),world,faces,bounds)
                item['deliberate_reveal']=vista.get('deliberate_reveal',False)
                if item['occluders'] and not item['deliberate_reveal']:item['warnings'].append('blocked_subject')
                warnings.extend(dict(code=c,message=vista['name']) for c in item['warnings'])
                seen.append(item)
            if groups:
                hits=Counter(); parts=Counter()
                for _,_,start,ray,distance in cw.camera_rays(scene,camera,vista,grid,bounds):
                    face=world.ray_cast(start,ray,distance)[2]
                    if face is not None and faces[face] in owners:
                        key=faces[face]
                        hits[owners[key]]+=1; parts[key]+=1
                views.append(dict(name=vista['name'],hits=hits,object_hits=parts))
    data=dict(visibility=dict(grid=grid,focus=focus,vistas=seen,warnings=warnings,scope='不透明几何投射，不含透明穿透'))
    if groups:
        report=cw.summarize(groups,views,p.get('tolerance',.25))
        report.update(grid=grid,tolerance_m=p.get('tolerance',.25),scope='仅传入的陈设组')
        if p.get('intentional_repetition'):report['intentional']=report.pop('candidates');report['candidates']=[]
        if report['candidates']:report['warnings']=[dict(code='dressing_repetition',count=len(report['candidates']))]
        data['dressing']=report
    return data


def web(doc,obs,p):
    import bpy
    import base64,json,struct
    from ..preview.render import studio,snapshot,subjects
    from ..config import WORK,checked_path,atomic_write
    if p.get('eye') and 'ground_z' in p:raise ValueError('请选玩家机位或地面高度中的一项')
    if bpy.context.mode!='OBJECT':raise ValueError('请先回物体模式再制作离线转看')
    eye=None
    if p.get('eye'):
        vista=p['eye']
        def yup(t):return [t[0],t[2],-t[1]]
        if vista['location']==vista['target']:raise ValueError('玩家视点和目标重合')
        eye=dict(position=yup(vista['location']),target=yup(vista['target']),lens=vista.get('lens',35))
    path=checked_path(WORK/'看图'/('转看_'+uuid.uuid4().hex)/'preview.html',{'.html'},write=True)
    glb=checked_path(path.with_suffix('.glb'),{'.glb'},write=True)
    source=[o for o in subjects(doc,obs,{},'scene') if not o.hide_render]
    if not source:raise ValueError('没有可转看的原稿')
    viewer=Path(__file__).with_name('cw_viewer')
    html=(viewer/'template.html').read_text('utf8')
    runtime=(viewer/'viewer.min.js').read_text('utf8')
    license_text=(viewer/'LICENSE').read_text('utf8')
    embed=p.get('embed',True)
    keep=p.get('keep_glb',False) or not embed
    path.parent.mkdir(parents=True,exist_ok=False)
    try:
        # 求值使用原场景的依赖图，在独立场景中只导出求值快照。
        items=[]
        try:
            items.extend(snapshot(source))
            if not items:raise ValueError('没有可转看的曲面或网格')
            window=bpy.context.window
            original=window.scene
            layer=window.view_layer
            with studio() as (scene,owned):
                owned.extend(item[0] for item in items)
                for mesh,matrix,name,_ in items:
                    item=bpy.data.objects.new(name,mesh)
                    scene.collection.objects.link(item)
                    item.matrix_world=matrix
                bpy.context.view_layer.update()
                try:
                    result=bpy.ops.export_scene.gltf(filepath=str(glb),export_format='GLB',export_yup=True,
                         export_apply=True,export_materials='EXPORT',export_texcoords=True,export_normals=True,
                         use_active_scene=True,use_visible=True,use_renderable=True,export_cameras=False,
                         export_lights=False,export_animations=False,export_extras=False)
                finally:
                    # Blender 5.3 的 glTF gather 会修改真实窗口，须在清理快照前复原。
                    if window.scene!=original:window.scene=original
                    if window.view_layer!=layer:window.view_layer=layer
                if 'FINISHED' not in result:raise ValueError('Blender 未能生成转看所需的 GLB')
        finally:
            for mesh,*_ in items:
                try:
                    if mesh.users==0:bpy.data.meshes.remove(mesh)
                except ReferenceError:pass
        data=glb.read_bytes()
        if len(data)<20 or data[:8]!=b'glTF\x02\x00\x00\x00' or int.from_bytes(data[8:12],'little')!=len(data):
            raise ValueError('GLB 长度或格式无效')
        manifest=json.loads(data[20:20+struct.unpack_from('<I',data,12)[0]])
        if not manifest.get('meshes'):raise ValueError('没有导出任何网格')
        if any('uri' in item for k in ('buffers','images') for item in manifest.get(k,[])):
            raise ValueError('GLB 仍依赖外置文件，不能制作独立预览')
        html=(html.replace('__TITLE__','千星工坊 · 作品转看')
              .replace('__META_HTML__',f'原稿 {len(items)} 件 · {len(data)/(1024**2):.2f} MiB · 材质与光照可能有差别')
              .replace('__PLAYER_VISTA__',json.dumps(eye)).replace('__GROUND_Z__',json.dumps(p.get('ground_z')))
              .replace('__GLB_BASE64__',base64.b64encode(data).decode('ascii') if embed else '')
              .replace('__GLB_URL__','' if embed else glb.name)
              .replace('__VIEWER_LICENSE__',license_text).replace('__VIEWER_JS__',runtime))
        atomic_write(path,html.encode('utf8'))
        result=dict(html=str(path),glb=str(glb) if keep else None,glb_bytes=len(data),embedded=embed,
                    meshes=len(manifest['meshes']),source_parts=len(items),revision=doc.revision)
        return dict(message='离线转看已生成。请双击打开 '+str(path),sources=[],results=[dict(title='转看文件',**result)],**result)
    finally:
        if not keep:glb.unlink(missing_ok=True)
