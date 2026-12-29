"""纳西妲 59216889c06b，GPL-3.0。地形只读和工坊试改数据。
2026-12-28 改自 backend/core/gia_import.py:155，frontend/src/three/scene-effects.ts:919。
加载本机地砖和内嵌底图，转 Blender 世界坐标。同一批次禁用 GIA 导出。
"""
from collections import Counter
import hashlib
import io
import json
import math
import re
from pathlib import Path
import struct
import tempfile
import zipfile

from ..assets import native, raw_glb
from ..config import checked_path
from ..project.migrate.nahida import validate_terrain
from ..project.schema import new_uid
from ..protocol import wire as w
from ..protocol.files import available,atomic_write

BIOMES = {1:'Stone',2:'Gravel',3:'Sand',4:'DrySoil',5:'Grass',6:'Ruin',7:'Lava'}
PALETTE = dict(Grass='#83A557',DrySoil='#AB8866',Stone='#9D9B92',Gravel='#908A79',Sand='#D9BF81',
               Ruin='#939283',Lava='#984D34',Bed='#789074',Bank='#AB8866',Water='#489AA4')
_READ_MAX = 32*1024**2


def _messages(fields,number):
    return (w.parse_fields(f.value) for f in fields if f.number==number and f.wire_type==2)


def _message(fields,number):
    return w.parse_fields(w.first_bytes(fields,number) or b'')


def _block(asset):
    core=_message(_message(asset,16),1)
    axes=_message(_message(core,3),1)
    origin=[w.unpack_fixed32(w.first_field(axes,i,5)) or 0. for i in (1,2,3)]
    if not all(math.isfinite(x) and abs(x)<=1e6 for x in origin):
        raise ValueError('地形原点无效')
    cells=[]
    for cell in _messages(core,4):
        key=w.first_varint(cell,1) or 0
        cells.append(dict(gx=key&0xffff,gz=key>>16,layers=w.first_varint(cell,2) or 0,
                          biome=w.first_varint(cell,3,5),water=bool(w.first_varint(cell,4)),
                          surface=bool(w.first_varint(cell,5))))
        if len(cells)>65536:
            raise ValueError('地形格超过 65536')
    return dict(origin=origin,cellSize=5,cells=cells,name=(w.first_bytes(asset,3) or b'').decode('utf8').strip() or '地形')


def _decode(blob,suffix):
    if suffix=='.zip':
        try:
            with zipfile.ZipFile(io.BytesIO(blob)) as archive:
                for ext in ('.nahidagia.json','.maplemw.json','.gia'):
                    candidate=next((x for x in archive.infolist() if x.filename.lower().endswith(ext) and not x.is_dir()),None)
                    if candidate is not None:
                        if candidate.file_size>_READ_MAX:
                            raise ValueError('压缩包内场景超过 32 MiB')
                        return _decode(archive.read(candidate),Path(ext).suffix if ext.endswith('json') else ext)
        except (zipfile.BadZipFile,RuntimeError,EOFError) as e:
            raise ValueError('无法打开地形压缩包') from e
        raise ValueError('压缩包里没有纳西妲工程或 GIA')
    if suffix=='.json':
        doc=json.loads(blob)
        if not isinstance(doc,dict) or doc.get('schema') not in ('nahidagia/1','maplemw/1'):
            raise ValueError('需要纳西妲工程 JSON')
        terrain=doc.get('terrain')
    else:
        if len(blob)<24:
            raise ValueError('GIA 过短')
        size,_,magic,kind,payload=struct.unpack_from('>5I',blob)
        if (size,magic,kind,payload,blob[-4:])!=(len(blob)-4,0x326,3,len(blob)-24,b'\0\0\x06\x79'):
            raise ValueError('GIA 文件长度或头尾标记错误')
        terrain=None
        for asset in _messages(w.parse_fields(blob[20:-4]),1):
            if w.first_varint(asset,5)!=5 or w.first_bytes(asset,16) is None:
                continue
            block=_block(asset)
            if not block['cells']:
                continue
            if terrain is None:
                terrain=block
            else:
                if block['origin']!=terrain['origin']:
                    for cell in block['cells']:
                        cell['origin']=block['origin']
                terrain['cells'].extend(block['cells'])
                if len(terrain['cells'])>65536:
                    raise ValueError('地形格超过 65536')
    if not terrain:
        raise ValueError('文件中没有可读的地形格。模型请走普通导入。')
    validate_terrain(terrain)
    for cell in terrain['cells']:
        for k in ('_paint','_slope','_height','_water_level','_erase'):
            cell.pop(k,None)
    if not terrain['cells']:
        raise ValueError('空地形没有可预览的格子')
    return terrain


def read(path):
    file=checked_path(path,{'.gia','.json','.zip'})
    with file.open('rb') as f:
        data=f.read(_READ_MAX+1)
    if len(data)>_READ_MAX:
        raise ValueError('单个地形文件超过 32 MiB，请分区读取')
    return _decode(data,file.suffix.lower()),hashlib.sha256(data).hexdigest()


def _tile(kind):
    internal='Beyd_Tile_Grass_WaterBottom_01_01_Lod0' if kind=='Bed' else f'Beyd_Tile_{kind}_111_Lod0'
    row=next((a for a in native.catalog().assets if a['internalName']==internal and a.get('glb')),None)
    if row is None:
        raise ValueError('没有本机地砖 '+internal)
    return row['id']


def _texture(key):
    file,digest=native.checked_model(key)
    g,b=raw_glb.load(file)
    primitive=g['meshes'][0]['primitives'][0]
    tex=g['materials'][primitive['material']]['pbrMetallicRoughness']['baseColorTexture']
    image=g['images'][g['textures'][tex['index']]['source']]
    view=g['bufferViews'][image['bufferView']]
    start=view.get('byteOffset',0)
    data=b[start:start+view['byteLength']]
    if image['mimeType']!='image/png' or not data.startswith(b'\x89PNG\r\n\x1a\n') or len(data)<24:
        raise ValueError('本机地砖不是内嵌 PNG')
    width,height=struct.unpack_from('>II',data,16)
    if not width or not height or width*height>16777216:
        raise ValueError('地砖底图无效或尺寸过大')
    tf=tex.get('extensions',{}).get('KHR_texture_transform',{})
    if tf.get('rotation',0)!=0:
        raise ValueError('地砖底图旋转未经核对')
    uv=raw_glb.acc(g,b,primitive['attributes']['TEXCOORD_0'])*tf.get('scale',[1,1])+tf.get('offset',[0,0])
    uv[:,1]=1-uv[:,1]
    return digest,data,uv.round(6).tolist()


def apply_material(mat,kind,digest):
    """Only resolves a bundled semantic tile name via the checked local catalog."""
    import bpy
    from ..project.colors import surface
    shader=surface(mat)
    if kind=='Water':
        rgba=list(mat.diffuse_color)
        rgba[3]=.72
        mat.diffuse_color=rgba
        shader.inputs['Alpha'].default_value=.72
        mat.surface_render_method='DITHERED'
        return
    if kind not in BIOMES.values() and kind!='Bed':
        raise ValueError('未知地砖')
    actual,data,_=_texture(_tile(kind))
    if actual!=digest:
        raise ValueError('原生地砖已更新。请重读地形。')
    image=bpy.data.images.new('千星地砖·'+kind,width=1,height=1)
    image.source='FILE'
    image.filepath_raw='//'+actual+'.png'
    image.pack(data=data,data_len=len(data))
    if not image.packed_file or tuple(image.size)!=struct.unpack_from('>II',data,16):
        raise ValueError('地砖底图未载入')
    tree=mat.node_tree
    node=tree.nodes.new('ShaderNodeTexImage')
    node.image=image
    tree.links.new(node.outputs['Color'],shader.inputs['Base Color'])


def _box(dx,dy,dz,z0=0):
    v=[[x*dx/2,y*dy/2,z] for z in (z0,z0+dz) for x,y in ((-1,-1),(1,-1),(1,1),(-1,1))]
    f=[[0,3,2,1],[4,5,6,7],[0,1,5,4],[1,2,6,5],[2,3,7,6],[3,0,4,7]]
    return v,f,None,None


def _geometry(kind,notes):
    if kind=='Water':
        return [[-2.5,-2.5,0],[2.5,-2.5,0],[2.5,2.5,0],[-2.5,2.5,0]],[[0,1,2,3]],None,None
    try:
        key=_tile(kind)
        vertices,faces=native.actual(key)
        digest,_,uv=_texture(key)
        if len(vertices)!=len(uv):
            raise ValueError('地砖纹理坐标不匹配')
        return vertices.round(6).tolist(),faces.tolist(),uv,digest
    except (ValueError,OSError,KeyError,IndexError,TypeError,struct.error) as exc:
        notes.append(f'{kind} 改用原版预览色和尺寸。{exc}')
        return _box(5,5,.25,-.125) if kind=='Bed' else _box(2.5,2.5,2.5)


def _instances(terrain):
    # Coordinates: Three.js (x,y,z) -> Blender (-x,z,y). Keep distinct block origins.
    def location(c):
        return -c['x'],c['z'],c.get('origin',terrain['origin'])[1]
    by_xyz={location(c):c for c in terrain.get('_neighbors',[])}
    by_xyz.update({location(c):c for c in terrain['cells']})
    for c in terrain['cells']:
        x,y,z=location(c)
        if c['water']:
            yield 'Bed',(x,y,z),None
            yield 'Water',(x,y,c['waterY']),None
            for dx,dy in ((-1,0),(1,0),(0,-1),(0,1)):
                adjacent=by_xyz.get((x+5*dx,y+5*dy,z))
                if adjacent and adjacent['water']:
                    continue
                h=adjacent['topY']-z if adjacent else 2.5
                if h>0:
                    yield 'Bank',(x+2.48*dx,y+2.48*dy,z),(.04 if dx else 5,.04 if dy else 5,max(h,c['waterY']-z))
        else:
            for layer in range(c['layers']):
                kind=BIOMES.get(c['biome'],'Grass') if c['surface'] and layer==c['layers']-1 else 'DrySoil'
                for dx in (-1.25,1.25):
                    for dy in (-1.25,1.25):
                        cap=None
                        if layer==c['layers']-1:
                            if '_paint' in c:
                                if not re.fullmatch(r'#[A-Fa-f0-9]{6}',str(c['_paint'])):
                                    raise ValueError('笔刷色号无效')
                                kind=c['_paint']
                            if '_height' in c:
                                u,v=c.get('_slope',[0.,0.])
                                cap=dict(h=c['topY']-z-2.5*layer+u*dx+v*dy,u=u,v=v)
                        yield kind,(x+dx,y+dy,z+2.5*layer),cap


def generate(doc,path,options=None):
    from .scene_layout import _check
    from .scene_contract import TERRAIN
    options={} if options is None else options
    _check(options,TERRAIN['options'],'options')
    terrain,source=read(path)
    terrain.pop('_neighbors',None)
    bounds=options.get('bounds')
    full=len(terrain['cells'])
    if bounds:
        x0,y0,x1,y1=bounds
        if x0>=x1 or y0>=y1:
            raise ValueError('分区下限应小于上限')
        included=[]
        outside={}
        for c in terrain['cells']:
            x,y,z=-c['x'],c['z'],c.get('origin',terrain['origin'])[1]
            if x0<=x<x1 and y0<=y<y1:
                included.append(c)
            else:
                outside[x,y,z]=c
        if not included:
            raise ValueError('选定分区没有地形格心')
        # Retain the adjoining ring only for shoreline continuity, including after a brush.
        near=set()
        for c in included:
            for dx,dy in ((-5,0),(5,0),(0,-5),(0,5)):
                near.add((-c['x']+dx,c['z']+dy,c.get('origin',terrain['origin'])[1]))
        terrain['_neighbors']=[c for key,c in outside.items() if key in near]
        terrain['cells']=included
        validate_terrain(terrain)
    result=build(doc,terrain,source)
    if bounds:
        result['summary'].update(bounds=bounds,total_cells=full)
        result['notes'].append(f'只显示选定区域，共 {len(included)} / {full} 格。相邻区不重复计算上界。')
    return result


def build(doc,terrain,source):
    group=new_uid('grid')
    notes=['地形仅作 Blender 及 GLB 预览。GIA 输出已排除这些网格。文件中的素材请用原有导入入口另读。']
    cache={}
    ops=[]
    chunks={}
    counts=Counter()
    vertices=0
    for kind,(x,y,z),dims in _instances(terrain):
        if isinstance(dims,tuple):
            vs,fs,uv,digest=_box(*dims)
        else:
            if kind not in cache:
                cache[kind]=_box(2.5,2.5,2.5) if kind.startswith('#') else _geometry(kind,notes)
            vs,fs,uv,digest=cache[kind]
            if dims:
                vs=[[a,b,c*(dims['h']+a*dims['u']+b*dims['v'])/2.5] for a,b,c in vs]
        counts[kind]+=1
        vertices+=len(vs)
        if vertices>95000:
            raise ValueError('地形细节超过一次外部批次容量，需按区域拆分后再读。未生成半份地形。')
        chunk=chunks.get(kind)
        if chunk is None or len(chunk['mesh']['vertices'])+len(vs)>42000 or max(abs(xyz-o) for xyz,o in zip((x,y,z),chunk['position']))>9000:
            key=new_uid('land')
            label='千星地形·'+kind
            material=dict(name=label,color=PALETTE.get(kind,kind),roughness=.18 if kind=='Water' else .8,metallic=.18 if kind=='Water' else 0.)
            mesh=dict(vertices=[],faces=[],materials=[material],indices=[])
            if uv:
                mesh['uv']=[]
            chunk=dict(cmd='mesh',id=key,name=label,group='地形预览',position=[x,y,z],mesh=mesh)
            chunks[kind]=chunk
            stamp=dict(source=source,kind=kind,model=digest,cellSize=5,origin=terrain['origin'],
                       group=group,uid=key,position=chunk['position'])
            edit=dict(cmd='edit',id=key,export_enabled=False,params={'qx_terrain':stamp})
            if not terrain['visible']:
                edit['state']='temp_hidden'
            ops.extend((chunk,edit))
        mesh=chunk['mesh']
        start=len(mesh['vertices'])
        ox,oy,oz=chunk['position']
        mesh['vertices'].extend([[round(x-ox+a,6),round(y-oy+b,6),round(z-oz+c,6)] for a,b,c in vs])
        mesh['faces'].extend([[start+i for i in face] for face in fs])
        mesh['indices'].extend([0]*len(fs))
        if uv:
            mesh['uv'].extend([[uv[i] for i in face] for face in fs])
    if not ops:
        raise ValueError('地形没有可见层或水面')
    cells=terrain['cells']
    heights=[c['topY'] for c in cells if not c['water']]
    levels=sorted({c['waterY'] for c in cells if c['water']})
    summary=dict(name=terrain['name'],visible=terrain['visible'],cells=len(cells),water=terrain['waterCount'],
                 land=terrain['landCount'],land_heights=[min(heights),max(heights)] if heights else [],
                 water_levels=levels,tiles=dict(counts),sha256=source)
    owner=ops[1]['params']['qx_terrain']
    owner['grid']={k:terrain[k] for k in ('name','origin','cellSize','cells')}
    if '_neighbors' in terrain:
        owner['grid']['_neighbors']=terrain['_neighbors']
    owner['members']=[op['id'] for op in ops[::2]]
    summary['id']=owner['uid']
    if len(json.dumps(ops,ensure_ascii=False).encode())>7*1024**2:
        raise ValueError('地形超过桥接批次 7 MiB 预留，请分区读取。')
    return dict(operations=ops,notes=notes,summary=summary,project=doc.project_uid,revision=doc.revision)


def export_glb(path='场景.glb'):
    return _capture(path)


def _rock_layers(spec,notes):
    """Only allow bundled rock names under the configured public asset root."""
    import base64
    from ..config import LIBRARY
    rock={k:v for k,v in spec.items() if k in {'stoneTint','medST','medTint','medDarken','grassST','grassTint'}}
    for key in ('grassTex','medTex'):
        name=spec.get(key)
        if not name:
            continue
        if not re.fullmatch(r'/textures/rock/[a-zA-Z0-9_-]+\.webp',name):
            raise ValueError('岩石材质来源含无效纹理名')
        root=Path(LIBRARY).resolve()
        file=(root/name.lstrip('/')).resolve()
        if not (file.is_relative_to(root) and file.is_file() and file.stat().st_size<=4*1024**2):
            notes.add('缺少纳西妲岩石附加纹理，保留模型底图与已知色调。'+Path(name).name)
            continue
        blob=file.read_bytes()
        if blob[:4]!=b'RIFF' or blob[8:12]!=b'WEBP':
            raise ValueError('岩石附加纹理文件损坏')
        rock[key]='data:image/webp;base64,'+base64.b64encode(blob).decode('ascii')
    return rock


def _check_glb_world(raw,buf,expected):
    """按场景根逐件解码真实 POSITION 和世界变换，不能只数节点。"""
    import numpy as np
    seen=set()
    triangles=0
    for i in raw['scenes'][raw.get('scene',0)]['nodes']:
        batches=[]
        raw_glb.walk(raw,buf,i,np.eye(4),batches)
        groups={}
        for name,xyz,faces in batches:
            if name not in expected or faces is None or not len(faces) or faces.min()<0 or faces.max()>=len(xyz):
                raise ValueError('GLB 节点或三角面回读失败 '+str(name))
            triangles+=len(faces)
            pts=xyz[:,[0,2,1]]*[1.,-1.,1.]
            groups.setdefault(name,[]).append((pts.min(axis=0),pts.max(axis=0)))
        for name,boxes in groups.items():
            lo,hi=zip(*boxes)
            measured=np.stack((np.min(lo,axis=0),np.max(hi,axis=0)))
            if name in seen or not np.allclose(measured,expected[name],rtol=2e-6,atol=1e-4):
                raise ValueError('GLB 物件位置或实际尺寸回读不符 '+name)
            seen.add(name)
    if seen!=set(expected):
        raise ValueError('GLB 可见物件未全部连入场景')
    for item in raw.get('images',[]):
        view=raw['bufferViews'][item['bufferView']]
        offset=view.get('byteOffset',0)
        if offset<0 or view['byteLength']<=0 or offset+view['byteLength']>len(buf):
            raise ValueError('GLB 内嵌图像回读失败')
    return dict(objects=len(seen),triangles=triangles)


def _capture(path,*,as_bytes=False,capture_flags=None):
    """Snapshot visible evaluated meshes in a private scene. No selection or transform changes."""
    import bpy
    import numpy as np
    if not isinstance(path,str) or not path.strip():
        raise ValueError('请指定新 GLB 文件名')
    target=available(checked_path(path,{'.glb'},write=True))
    target.parent.mkdir(parents=True,exist_ok=True)
    context=bpy.context
    if context.mode!='OBJECT':
        raise ValueError('请先回到物体模式，保留当前编辑后再导出')
    deps=context.evaluated_depsgraph_get()
    source=[ob for ob in context.visible_objects if ob.type in {'MESH','CURVE','FONT','SURFACE','META'}
            and not ob.get('qx_helper') and not ob.get('qx_invisible')]
    if not source:
        raise ValueError('当前没有可见模型或地形')
    temp_scene=bpy.data.scenes.new('千星 GLB 导出副本')
    objects=[]
    meshes=[]
    flags={}
    expected={}
    notes=set()
    try:
        for ob in source:
            ev=ob.evaluated_get(deps)
            mesh=bpy.data.meshes.new_from_object(ev,preserve_all_data_layers=True,depsgraph=deps)
            meshes.append(mesh)
            if not mesh or not mesh.polygons:
                raise ValueError(ob.name+' 没有可导出表面')
            for i,slot in enumerate(ev.material_slots):
                if slot.link=='OBJECT' and i<len(mesh.materials):
                    mesh.materials[i]=slot.material
            copy=bpy.data.objects.new(ob.name+' · GLB',mesh)
            objects.append(copy)
            temp_scene.collection.objects.link(copy)
            copy.matrix_world=ev.matrix_world.copy()
            if not as_bytes:
                # 斜切不能用单个物件的平移、转角和缩放表示。在导出副本里烘焙该矩阵。
                matrix=ev.matrix_world.copy()
                world=np.asarray(matrix,dtype=float)
                vertices=np.empty((len(mesh.vertices),3),np.float32)
                mesh.vertices.foreach_get('co',vertices.ravel())
                indices=np.empty(len(mesh.loops),np.int32)
                mesh.loops.foreach_get('vertex_index',indices)
                xyz=vertices[np.unique(indices)]@world[:3,:3].T+world[:3,3]
                expected[copy.name]=np.stack((xyz.min(axis=0),xyz.max(axis=0)))
                gram=world[:3,:3].T@world[:3,:3]
                if not np.allclose(gram,np.diag(gram.diagonal()),atol=1.e-6):
                    mesh.transform(matrix)
                    if matrix.to_3x3().determinant()<0:
                        mesh.flip_normals()
                    copy.matrix_world=matrix.Identity(4)
            if as_bytes and capture_flags:
                flags.update(capture_flags(ob,copy.name))
            if as_bytes and str(ob.get('qx_prefab','')).isdecimal():
                try:
                    row=native.entry(int(ob['qx_prefab']))
                except ValueError:
                    continue
                rock=_rock_layers(row.get('rockMaterial',{}),notes)
                flags.setdefault(copy.name,{}).update(rock=rock,internal=row['internalName'],category=row['name'])
        layer=temp_scene.view_layers[0]
        layer.update()
        with tempfile.NamedTemporaryFile(dir=target.parent,prefix='qx-glb-',suffix='.glb',delete=False) as handle:
            stage=Path(handle.name)
        try:
            with context.temp_override(scene=temp_scene,view_layer=layer):
                result=bpy.ops.export_scene.gltf(filepath=str(stage),export_format='GLB',
                    use_active_scene=True,export_animations=False,export_cameras=False,export_lights=False,
                    export_materials='EXPORT',export_yup=True,export_texcoords=True)
            if 'FINISHED' not in result or not stage.is_file():
                raise ValueError('Blender 未完成 GLB 导出')
            blob=stage.read_bytes()
            if len(blob)<20 or struct.unpack_from('<4sII',blob)!=(b'glTF',2,len(blob)):
                raise ValueError('GLB 头部核验失败')
            raw,buf=raw_glb.load(stage)
            mesh_nodes=[n for n in raw['nodes'] if 'mesh' in n]
            if len(mesh_nodes)!=len(objects) or any('uri' in item for item in raw.get('images',[])):
                raise ValueError('GLB 网格数量或内嵌材质核验失败')
            if as_bytes:
                return blob,flags,dict(objects=len(objects),meshes=len(raw['meshes']),notes=sorted(notes),
                                       materials=len(raw.get('materials',[])),images=len(raw.get('images',[])))
            verified=_check_glb_world(raw,buf,expected)
            atomic_write(target,blob,replace=False)
            return dict(path=str(target),objects=len(objects),meshes=len(raw['meshes']),verified=verified,
                        materials=len(raw.get('materials',[])),images=len(raw.get('images',[])),
                        sha256=hashlib.sha256(blob).hexdigest())
        finally:
            stage.unlink(missing_ok=True)
    finally:
        for ob in objects:
            bpy.data.objects.remove(ob,do_unlink=True)
        for mesh in meshes:
            if mesh and not mesh.users:
                bpy.data.meshes.remove(mesh)
        bpy.data.scenes.remove(temp_scene)
