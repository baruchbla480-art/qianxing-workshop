"""从 Blender 活稿生成同原点的千星部位请求。只写新目录，绝不加载旧原型工程。"""
from datetime import datetime
import argparse
import hashlib
import json
import math
from pathlib import Path
import struct
import sys
from uuid import uuid4

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage3_car import edit, identity, surfaces
from stage3_car.geom import linear
from stage3_car.model import KEY
from stage3_car.wheels import wheel_primitives

ROOT=Path(__file__).resolve().parents[2]
REQUESTS=ROOT/'样板'/'第三阶段'/'汽车'/'转换请求'
I=Matrix.Identity(4)
S=Matrix(((1,0,0,0),(0,0,1,0),(0,1,0,0),(0,0,0,1)))
ROLES={'box':10009001,'sphere':10009002,'cylinder':10009008}


def canonical(data):
    return json.dumps(data,ensure_ascii=False,allow_nan=False,sort_keys=True,separators=(',',':')).encode('utf8')


def put(path,data):
    with path.open('xb') as f:f.write(data)


def rgbhex(values):
    def f(x):
        if not math.isfinite(x) or x<0 or x>1.000001:raise ValueError('基础色越界。')
        v=12.92*x if x<=.0031308 else 1.055*x**(1./2.4)-.055
        return int(round(v*255))
    return '#'+''.join(f'{f(x):02X}' for x in values[:3])


def make_glb(verts,faces,rgb):
    """输入为世界坐标。GLB 的 X 取反、Y=高、Z=横向，与项目的标准换算互逆。"""
    v=np.asarray(verts,dtype='<f4')[:,[0,2,1]].copy()
    v[:,0]*=-1.
    ff=np.asarray(faces,dtype='<u4')
    if not len(ff) or not np.isfinite(v).all() or ff.shape[1]!=3:
        raise ValueError('网格为空或坐标无效。')
    aa=v[ff].astype(np.float64)
    cross=np.cross(aa[:,1]-aa[:,0],aa[:,2]-aa[:,0])
    if np.any(np.linalg.norm(cross,axis=1)<1.e-15):
        raise ValueError('存在零面积面，未自动删面。')
    b=v.tobytes()+ff.tobytes()
    doc={'asset':{'version':'2.0','generator':'Stage 3 · millimetre-preserving world geometry'},
         'scene':0,'scenes':[{'nodes':[0]}],'nodes':[{'mesh':0}],
         'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1,'material':0}]}],
         'materials':[{'pbrMetallicRoughness':{'baseColorFactor':[*rgb,1.],'metallicFactor':0.,'roughnessFactor':.5},
                       'doubleSided':True}],
         'accessors':[{'bufferView':0,'componentType':5126,'count':len(v),'type':'VEC3',
                       'min':v.min(axis=0).tolist(),'max':v.max(axis=0).tolist()},
                      {'bufferView':1,'componentType':5125,'count':ff.size,'type':'SCALAR'}],
         'bufferViews':[{'buffer':0,'byteLength':v.nbytes,'target':34962},
                        {'buffer':0,'byteOffset':v.nbytes,'byteLength':ff.nbytes,'target':34963}],
         'buffers':[{'byteLength':len(b)}]}
    j=canonical(doc)
    j+=b' '*(-len(j)%4)
    return (struct.pack('<4sIIII',b'glTF',2,28+len(j)+len(b),len(j),0x4E4F534A)+j+
            struct.pack('<II',len(b),0x004E4942)+b)


def stock_key(o):
    """形态键数值可以动。形态键控制点、曲线、修改器、网格及代理描述一变就退出预设。"""
    h=hashlib.sha256()
    h.update(canonical([o.type,o.get('s3_guide'),o.get('s3_motion')]))
    data=o.data
    if o.type=='CURVE':
        h.update(canonical([data.bevel_depth,data.bevel_resolution,data.resolution_u,
                            data.extrude,data.offset,data.dimensions,data.use_fill_caps,data.twist_mode,
                            data.bevel_mode,data.bevel_factor_start,data.bevel_factor_end,
                            [[sp.type,sp.use_cyclic_u,[[list(p.co),p.radius,p.tilt] for p in sp.points]] for sp in data.splines]]))
        if data.bevel_object or data.taper_object: h.update(b'external')
    elif o.type=='MESH':
        for seq,attr,width,dtype in ((data.vertices,'co',3,np.float32),(data.loops,'vertex_index',1,np.int32),
                                     (data.polygons,'loop_start',1,np.int32)):
            a=np.empty(len(seq)*width,dtype=dtype)
            seq.foreach_get(attr,a)
            h.update(a)
    if data.shape_keys:
        for kb in data.shape_keys.key_blocks:
            a=np.empty(len(kb.data)*3,dtype=np.float32)
            kb.data.foreach_get('co',a)
            h.update(a)
            h.update(canonical([kb.name,kb.mute,kb.vertex_group,kb.relative_key.name,kb.value if kb.name!=KEY else None]))
    for m in o.modifiers:
        vals=[m.type,m.show_viewport,m.show_render]
        for p in m.bl_rna.properties:
            if not p.is_readonly and p.type in {'BOOLEAN','INT','FLOAT','ENUM'} and not p.identifier.startswith('show_expanded'):
                v=getattr(m,p.identifier)
                vals.append([p.identifier,sorted(v) if isinstance(v,set) else list(v) if hasattr(v,'__len__') and not isinstance(v,str) else v])
        h.update(canonical(vals))
    return h.hexdigest()


def source_color(o):
    if len(o.material_slots)!=1 or not o.active_material:
        raise ValueError('多材质零件需先在副本按材质切面。')
    mat=o.active_material
    if not mat.node_tree:raise ValueError('请先核对未使用节点的材质。')
    nodes=mat.node_tree.nodes
    bs=[n for n in nodes if n.type=='BSDF_PRINCIPLED']
    out=[n for n in nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
    def fed_by(port,node):
        return len(port.links)==1 and port.links[0].from_node==node and not port.links[0].is_muted
    if (len(bs)!=1 or len(out)!=1 or any(n.mute for n in nodes) or
            any(port.is_linked for port in bs[0].inputs) or
            any(p.is_linked for p in out[0].inputs if p.identifier!='Surface')):
        raise ValueError('当前车稿出口不对外贴图或混合网络猜色，已保留原物。')
    if bs[0].inputs['Alpha'].default_value<.999 or bs[0].inputs['Alpha'].is_linked:
        raise ValueError('透明贴片没有既定替代方式，未导出。')
    rgb=tuple(bs[0].inputs['Base Color'].default_value)[:3]
    # 依赖图可能只刷新材质，未刷新物体上的自定义锁。保护状态始终从活稿原物读取。
    if o.original.get('s3_finish')=='glass':
        if o.original['s3_protected']:raise ValueError('透明风挡已锁，不自动改成色片。')
        mix=[n for n in nodes if n.type=='MIX_SHADER']
        clear=[n for n in nodes if n.type=='BSDF_TRANSPARENT']
        if (len(nodes)!=4 or len(mix)!=1 or len(clear)!=1 or
                not fed_by(out[0].inputs['Surface'],mix[0]) or
                not fed_by(mix[0].inputs[1],bs[0]) or not fed_by(mix[0].inputs[2],clear[0]) or
                mix[0].inputs[0].is_linked or abs(mix[0].inputs[0].default_value-.45)>1.e-5 or
                any(port.is_linked for port in clear[0].inputs) or
                rgbhex(clear[0].inputs[0].default_value)!='#FFFFFF'):
            raise ValueError('风挡的混合方式已改变，请先在副本确认如何替代。')
        if rgbhex(rgb)!='#B1DBE2':
            return rgb,'风挡保留本次改过的基础色，转换为不透明色片。'
        return linear('597883'),'风挡用不透明的烟蓝色面代替，侧窗保留真孔。'
    if bs[0].inputs['Transmission Weight'].default_value>.001 or len(nodes)!=2 or not fed_by(out[0].inputs['Surface'],bs[0]):
        raise ValueError('此部件存在未支持的材质组合，请先在副本确认替代材质。')
    return rgb,None


def points(o):
    if o.type=='CURVE':
        if len(o.data.splines)!=1 or o.data.splines[0].type!='POLY':
            raise ValueError('已不是单条控制线。')
        ctrl=o.data.splines[0].points
    else: ctrl=o.data.vertices
    if o.data.shape_keys:
        base=o.data.shape_keys.reference_key
        active=o.data.shape_keys.key_blocks[KEY]
        return [Vector(b.co[:3]).lerp(Vector(t.co[:3]),active.value) for b,t in zip(base.data,active.data)]
    return [Vector(p.co[:3]) for p in ctrl]


def sample(n,step,wrap=False):
    if n<=step:return [0,n-1] if not wrap else list(range(n))
    if wrap:
        k=max(3,round(n/step))
        return [round(i*n/k) for i in range(k)]
    k=math.ceil((n-1)/step)
    return [round(i*(n-1)/k) for i in range(k+1)]


def grid_shape(o,g,lod):
    n,m=g['shape']
    da,db=g['step']
    k=o['s3_part']
    if lod=='roof' and k=='roof.skin': da,db=2,2
    if lod=='light':
        da,db=math.ceil(da*1.54),math.ceil(db*1.4)
    if k.startswith('post.') and k.count('.')==2:
        da,db=4,4
    v=points(o)
    if len(v)!=n*m:raise ValueError('控制网格的行列已变化。')
    rows=sample(n,da)
    cols=sample(m,db,g['wrap'])
    if k.startswith('shell.'):
        return surfaces.shell_surface(v,n,m,lod)
    if k.endswith(('.lip','.liner')):
        rows=surfaces.arch_ids(n,lod)
        if k.endswith('.lip'):cols=[0,2,4,6] if lod!='light' else [0,3,6]
        else:cols=[0,1,2] if lod!='light' else [0,2]
    count=len(cols)
    indexes=[i*m+j for i in rows for j in cols]
    out=[v[i] for i in indexes]
    flipped=o.data.polygons[0].vertices[1]!=1
    triangles=[]
    def pair(a,b,c,d,reverse=False):
        for face in [(a,b,c),(a,c,d)]:
            triangles.append(tuple(reversed(face)) if reverse else face)
    for i in range(len(rows)-1):
        for j in range(count if g['wrap'] else count-1):
            a=i*count+j;b=i*count+(j+1)%count
            pair(a,b,b+count,a+count,flipped)
    # 顶沿、A/B/C柱和轮眉边口保留内折厚度。其余由相邻挡板封边。
    if k=='roof.skin' or k.startswith('post.') or k.endswith('.lip'):
        old=list(out); t=g['thick']; n0=len(out)
        out+=[p-o.data.vertices[src].normal*t for p,src in zip(old,indexes)]
        rim=list(range(count))+[j*count+count-1 for j in range(1,len(rows))]
        rim+=list(range(n0-2,n0-count-1,-1))+[j*count for j in range(len(rows)-2,0,-1)]
        for a,b in zip(rim,rim[1:]+rim[:1]):pair(a,b,b+n0,a+n0,not flipped)
        if k=='roof.skin' and lod=='roof':
            triangles.extend([tuple(i+n0 for i in reversed(f)) for f in triangles.copy() if max(f)<n0])
    return out,triangles


def facet_end(obj,g):
    v=points(obj)
    n=g['n']
    # 保住同一侧围边界的截面，中央扇面保留统一的法线方向。
    if len(v)!=n+1:raise ValueError('端面顶点个数不符。')
    return v,[tuple(p.vertices) for p in obj.data.polygons]


def cylinder_basis(a,b,diam):
    delta=Vector(b)-Vector(a)
    if delta.length<1.e-6:raise ValueError('折线出现重合点。')
    quat=delta.to_track_quat('Z','Y')
    return Matrix.LocRotScale((Vector(a)+Vector(b))*.5,quat,Vector((diam,diam,delta.length+min(.001,diam*.12))))


def to_kind(matrix):
    # Blender Z 轴圆柱和千星 Y 轴圆柱都以中心为原点。
    m=S@matrix@S
    if m.to_3x3().determinant()<=0: raise ValueError('镜像或退化的基础件要先烘焙成正向网格。')
    return [[float(c) for c in row] for row in m]


def simple_parts(o,guide,lod,trim=None):
    w=o.matrix_world.copy()
    typ=guide['type']
    if typ in ('box','panel','cylinder'):
        yield from surfaces.rigid(o['s3_part'],typ,w,guide,lod)
    elif typ=='wheel':
        center=guide['center']
        names=o['s3_part'].split('.',2)
        parts=wheel_primitives(center,guide['radius'],guide['width'],keep_details=lod!='light')[names[2]]
        for part in parts:
            p=Vector(part['center'])-Vector(center)
            axis=surfaces.Z_TO_Y if part['type']=='cylinder' else I
            yield (part['type'],w@Matrix.Translation(p)@Matrix.Rotation(part['angle'],4,'Y')@
                   Matrix.Diagonal((*part['size'],1.))@axis)
    elif typ=='tube':
        p=trim if trim is not None else points(o)
        closed=o.data.splines[0].use_cyclic_u
        ids=surfaces.wire_ids(o['s3_part'],p,closed,lod)
        if closed:ids+=[0]
        for a,b in zip(ids,ids[1:]):yield ('cylinder',w@cylinder_basis(p[a],p[b],2*o.data.bevel_depth))
    else:raise ValueError('未知形体描述 '+typ)


def actual_mesh(item):
    mesh=item.to_mesh()
    try:
        mesh.calc_loop_triangles()
        v=[item.matrix_world@p.co for p in mesh.vertices]
        faces=[list(t.vertices) for t in mesh.loop_triangles]
        if item.matrix_world.to_3x3().determinant()<0:faces=[f[::-1] for f in faces]
        return v,faces
    finally:
        item.to_mesh_clear()


def allowed(dest):
    dest=Path(dest).resolve()
    roots=[ROOT/'草稿'/'第三阶段'/'Codex',REQUESTS]
    if not any(base in dest.parents for base in roots) or dest.exists():
        raise FileExistsError('只写项目内新建的转换请求目录，不接管旧目录。')
    return dest


def export_scene(sc,instance,out,lod='balanced',*,budget=None,remember=False):
    if lod not in ('balanced','roof','light'):raise ValueError('未知精度档。')
    dest=allowed(out)
    staging=dest.with_name('.request-'+uuid4().hex)
    (staging/'mesh').mkdir(parents=True)
    try:
        return _export(sc,instance,dest,staging,lod,budget,remember)
    finally:
        # 仅移除本次新建的临时请求，发布后的正式目录不在这里处理。
        if staging.exists() and staging.resolve()==staging and (staging/'mesh').resolve()==staging/'mesh':
            for p in (staging/'mesh').glob('*.glb'):
                if len(p.stem)==20 and all(ch in '0123456789abcdef' for ch in p.stem):p.unlink()
            for leaf in ('request.json','source.json'):(staging/leaf).unlink(missing_ok=True)
            (staging/'mesh').rmdir()
            staging.rmdir()


def _export(sc,instance,dest,staging,lod,budget,remember):
    before=identity.snapshot(sc)
    items=edit.read(sc,instance)
    edit.check_alignment(items)
    roof=edit.height(items['roof.skin'])
    if any(abs(edit.height(o)-roof)>.0001 for o in items.values() if o.get('s3_motion')):
        raise edit.EditError('车顶与窗柱还未接回，未生成脱节的候选。')
    if sc.get('s3_derived'):raise ValueError('还原图不能充当源工程。')
    expected=json.loads(sc.get('_s3_build_keys','{}'))
    baseline=json.loads(sc['_s3_origin'])
    known_motion={**json.loads(sc.get('_s3_roof_'+instance,'{}')),
                  **json.loads(sc.get('_s3_joints_'+instance,'{}'))}
    last=json.loads(sc.get('_s3_export_'+instance,sc['_s3_origin']))
    delta=identity.diff(last,before)
    g=bpy.context.evaluated_depsgraph_get()
    src=[];parts=[];nfull=0
    request={'schema':'stage3.request.v1','project_id':sc['s3_project'],'lineage_id':sc['s3_lineage'],
             'revision':sc['s3_revision'],'instance':instance,'live_digest':before['digest'],
             'lod':lod,'mode':'grouped','max_per_host':999,'parts':parts}
    if budget is not None:request['budget']=budget
    def eligible(k):
        o=items[k]
        a=baseline['parts'].get('car'+sc['s3_variant']+':'+k)
        b=before['parts'][identity.key(o)]
        return (a and all(a[key]==b[key] for key in ('geometry','parameters'))
                and not o['s3_protected'] and o.matrix_world.to_3x3().determinant()>0)
    patches=surfaces.connected_patches(items,lod,eligible)
    trims=surfaces.trim_paths(items,eligible,lod)
    for i,(k,o) in enumerate(sorted(items.items())):
        code=identity.key(o)
        try:
            obj=o.evaluated_get(g)
            protected=o['s3_protected']
            rgb,sub=source_color(obj)
            raw=before['parts'][code]
            orig=baseline['parts']['car'+sc['s3_variant']+':'+k]
            guide=json.loads(o.get('s3_guide','{}'))
            topo_match=(expected.get(k)==stock_key(o)) if expected else False
            untouched=(orig['geometry']==raw['geometry'] and orig['parameters']==raw['parameters'])
            marked=known_motion.get(k,{})
            form_ok=untouched or (topo_match and o.get('s3_motion') and
                     all(marked.get(f)==raw[f] for f in ('geometry','parameters')))
            exact=protected or not form_ok or obj.matrix_world.to_3x3().determinant()<=0 or not guide
            mesh=obj.to_mesh()
            try:
                mesh.calc_loop_triangles()
                full=len(mesh.loop_triangles)
            finally:obj.to_mesh_clear()
            nfull+=full
            hint={'source_part':code,'owner_id':instance+':'+o['s3_owner'],'source_uid':o['s3_uid'],
                  'source_digest':raw['digest'],'protected':protected,
                  'collision':{'is_active':False,'penetrable':False}}
            info={'part_id':code,'label':o.get('s3_label',k),'input_triangles':full,'method':'exact' if exact else guide['type'],
                  'protected':protected,'phase':'source' if not sub else 'replacement','notes':[],'requests':[],
                  'color':rgbhex(rgb),'hidden':raw['hidden'],'hide_render':raw['hide_render']}
            if sub:info['notes'].append(sub)
            if exact or guide['type'] in ('grid','end'):
                if exact:v,ff=actual_mesh(obj)
                else:
                    if k in patches:
                        v,ff=patches[k]
                        info['notes'].append('用共边曲面连接盖板和车身。')
                    else:v,ff=grid_shape(o,guide,lod) if guide['type']=='grid' else facet_end(o,guide)
                    v=[obj.matrix_world@pt for pt in v]
                blob=make_glb(v,ff,rgb)
                fn='mesh/'+hashlib.sha256(code.encode('utf8')).hexdigest()[:20]+'.glb'
                if staging:put(staging/fn,blob)
                hint.update(kind='mesh',part_id=code,glb=fn,glb_sha256=hashlib.sha256(blob).hexdigest(),appearance={})
                parts.append(hint)
                info['requests'].append(code)
                info['output_triangles']=len(ff)
                if not exact:info['notes'].append('按控制线抽取表面，保留外轮廓，部分内壁及圆倒角缩减。')
            else:
                batch=list(simple_parts(o,guide,lod,trims.get(k)))
                if not batch:raise ValueError('零件没有产生几何。')
                if k in trims:info['notes'].append('细线按简化侧围重新贴合，允许小幅调整位置。')
                for idx,(kind,m) in enumerate(batch):
                    pid=code if len(batch)==1 else code+'~'+str(idx).zfill(3)
                    parts.append(dict(hint,kind='primitive',part_id=pid,prefab_id=ROLES[kind],
                                      world_matrix=to_kind(m),appearance={'color':rgbhex(rgb)}))
                    info['requests'].append(pid)
                info['output_triangles']=0
                info['notes'].append({'wheel':'轮胎用分层圆柱，保留轮辐和轴盖，不含胎纹。'+('省略盘面孔。' if lod=='light' else '浅孔用小色片表示。'),
                                      'tube':'圆管改为短圆柱分段，有弦差和接头。',
                                      'panel':'以方盒和圆柱近似面板，省去窄边倒角。','box':'以基础件近似外轮廓，倒角有所缩减。',
                                      'cylinder':'圆柱省去倒角，镜壳和挡把用椭球。'}[guide['type']])
            src.append(info)
        except Exception as err:
            raise ValueError(f'{code} · {err}') from err
    after=identity.snapshot(sc)
    if after['digest']!=before['digest'] or after['revision']!=before['revision']:
        raise ValueError('请求生成过程中活稿发生改变，未发布。')
    info={'schema':'stage3.source.v1','live_digest':before['digest'],'request_sha256':hashlib.sha256(canonical(request)).hexdigest(),
          'instance':instance,'revision':sc['s3_revision'],'lineage_id':sc['s3_lineage'],'lod':lod,
          'source_parts':len(src),'input_triangles':nfull,'parts':src,'request_parts':len(parts),'drop_cm':roof,
          'paint_locked':edit.protect_state(sc,instance),'in_game_verified':False,
          'changes':{k:delta[k] for k in ('changed','added','removed','unchanged','visibility','protection','fields')}}
    if staging is None:return request,info
    put(staging/'source.json',canonical(info))
    put(staging/'request.json',canonical(request))
    staging.rename(dest)
    if remember:
        sc['_s3_request_'+instance]=edit.encode(dict(request_sha256=info['request_sha256'],
                                               relative_path=(dest/'request.json').relative_to(ROOT).as_posix(),
                                               digest=before['digest'],revision=sc['s3_revision']))
    return dest/'request.json',info


def export_new(sc,inst,lod='balanced',budget=None):
    dest=REQUESTS/(datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid4().hex[:6])
    return export_scene(sc,inst,dest,lod,budget=budget,remember=True)


def expected(sc,inst,lod,budget=None):
    """仅在内存重建本次请求和内容指纹，用于排除错文件或过期结果。"""
    if lod not in ('balanced','roof','light'):raise ValueError('未知精度档。')
    return _export(sc,inst,None,None,lod,budget,False)


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--instance')
    p.add_argument('--lod',choices=('balanced','roof','light'),default='balanced')
    p.add_argument('--budget',type=int)
    opt=p.parse_args(sys.argv[sys.argv.index('--')+1:])
    if not bpy.app.background or '--factory-startup' not in sys.argv:raise ValueError('请用隔离的后台 Blender 启动')
    sc=bpy.context.scene
    path,info=export_scene(sc,opt.instance or sc['s3_active'],opt.out,opt.lod,budget=opt.budget)
    print('REQUEST',path,'source',info['source_parts'],'triangles',info['input_triangles'],
          'parts',info['request_parts'],'reduced',sum(i['output_triangles'] for i in info['parts']),
          'exact',sum(i['method']=='exact' for i in info['parts']))

if __name__=='__main__':main()
