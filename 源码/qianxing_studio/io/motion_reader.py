"""子进程读取二进制 FBX 或内嵌矩阵通道的 Collada，转换为无材质资源的 GLB。"""
import bpy,os,struct,json,math
from pathlib import Path
from mathutils import Matrix,Quaternion
home=Path.cwd()
assert bpy.app.background and home==Path(os.environ['QIANXING_WORK']) and home.name.startswith('动作读取_')
assert '--disable-autoexec' in __import__('sys').argv
entities=[];channels={}
turn=Matrix.Rotation(-math.pi/2,4,'X')


def node(name,parent,m):
    if len(entities)>=1024:raise ValueError('骨骼过多')
    i=len(entities)
    entities.append(dict(name=name,translation=list(m.translation),rotation=quat(m)))
    if parent is not None:entities[parent].setdefault('children',[]).append(i)
    return i


def quat(m):
    q=m.to_quaternion()
    return [q.x,q.y,q.z,q.w]


def fbx(path):
    from io_scene_fbx.parse_fbx import parse
    tree,_=parse(str(path))
    def inspect(obj):
        if obj.id in (b'Video',b'Texture',b'FileName',b'RelativeFilename',b'Content'):
            raise ValueError('请导出仅含骨架及动画的 FBX')
        for c in obj.elems:inspect(c)
    for obj in tree.elems:
        if obj.id==b'Objects':inspect(obj)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if 'FINISHED' not in bpy.ops.wm.fbx_import(filepath=str(path),use_anim=True):raise ValueError('无法读入 FBX')
    rigs=[ob for ob in bpy.context.scene.objects if ob.type=='ARMATURE']
    if len(rigs)!=1:raise ValueError('请给一套骨骼')
    rig=rigs[0];scene=bpy.context.scene
    act=rig.animation_data and rig.animation_data.action
    if not act:raise ValueError('FBX 骨架没有动画')
    first,last=map(float,act.frame_range)
    count=math.ceil(last-first)+1
    if count<2 or count*len(rig.pose.bones)>500000:raise ValueError('帧数无效或过多')
    fps=scene.render.fps/scene.render.fps_base
    by={}
    def add(b):
        if b.name in by:return by[b.name]
        p=add(b.parent) if b.parent else None
        inv=b.parent.bone.matrix_local.inverted() if b.parent else turn@rig.matrix_world
        i=node(b.name,p,inv@b.bone.matrix_local)
        by[b.name]=i;channels[i]=[]
        return i
    for b in rig.pose.bones:add(b)
    for k in range(count):
        f=min(first+k,last)
        scene.frame_set(math.floor(f),subframe=f%1)
        for b in rig.pose.bones:
            inv=b.parent.matrix.inverted() if b.parent else turn@rig.matrix_world
            channels[by[b.name]].append(((f-first)/fps,inv@b.matrix))


def dae(path):
    import xml.etree.ElementTree as ET
    text=path.read_bytes().decode('utf-8-sig')
    if '<!DOCTYPE' in text or '<!ENTITY' in text:raise ValueError('不接受外部声明')
    doc=ET.fromstring(text)
    for el in doc.iter():el.tag=el.tag.rsplit('}',1)[-1]
    up=doc.findtext('asset/up_axis','Y_UP').strip()
    if up not in ('Y_UP','Z_UP'):raise ValueError('仅支持 Y/Z 向上')
    unit=float(doc.find('asset/unit').get('meter','1')) if doc.find('asset/unit') is not None else 1
    if not 0<unit<1e6:raise ValueError('错误单位')
    axis=turn if up=='Z_UP' else Matrix.Identity(4)
    by={};roots=set()
    def matrix(seq):
        if len(seq)!=16:raise ValueError('需要 4x4 矩阵')
        m=Matrix([seq[j:j+4] for j in range(0,16,4)])
        m.translation=m.translation*unit
        return m
    def visit(el,parent):
        key=el.get('id')
        if not key or key in by:raise ValueError('重复或缺少节点编号')
        if any(c.tag in ('rotate','translate','scale','lookat','skew') for c in el):raise ValueError('请导出烘焙矩阵')
        local=matrix(list(map(float,el.findtext('matrix').split()))) if el.find('matrix') is not None else Matrix.Identity(4)
        if parent is None:roots.add(key);local=axis@local
        i=by[key]=node(el.get('name') or el.get('sid') or key,parent,local)
        for c in el.findall('node'):visit(c,i)
    for el in doc.findall('library_visual_scenes/visual_scene/node'):visit(el,None)
    index={e.get('id'):e for e in doc.iter() if e.get('id')}
    for c in doc.findall('.//channel'):
        key,kind=c.get('target').split('/',1)
        if key not in by or kind not in ('matrix','transform'):raise ValueError('仅支持关节整矩阵通道')
        src=index[c.get('source').removeprefix('#')]
        values={e.get('semantic'):index[e.get('source').removeprefix('#')] for e in src.findall('input')}
        if 'INTERPOLATION' in values:
            curve=values['INTERPOLATION']
            modes=(curve.findtext('Name_array') or curve.findtext('IDREF_array') or '').split()
            if not modes or set(modes)!={'LINEAR'}:raise ValueError('请先烘焙为线性矩阵轨')
        times=list(map(float,values['INPUT'].findtext('float_array').split()))
        poses=list(map(float,values['OUTPUT'].findtext('float_array').split()))
        if len(poses)!=16*len(times) or by[key] in channels or any(b<=a for a,b in zip(times,times[1:])):raise ValueError('矩阵动画键异常')
        channels[by[key]]=[(t,(axis if key in roots else Matrix.Identity(4))@matrix(poses[j*16:(j+1)*16])) for j,t in enumerate(times)]


if (home/'input.fbx').exists():fbx(home/'input.fbx')
else:dae(home/'input.dae')
if not channels:raise ValueError('缺少骨骼运动')
raw=bytearray()
anim=dict(samplers=[],channels=[])
child={j for e in entities for j in e.get('children',[])}
g=dict(asset=dict(version='2.0'),scene=0,scenes=[dict(nodes=[i for i in range(len(entities)) if i not in child])],
       animations=[anim],nodes=entities,accessors=[],bufferViews=[])
def put(rows,kind):
    i=len(g['accessors']);off=len(raw)
    for v in rows:
        if not all(map(math.isfinite,v)):raise ValueError('非有限变换')
        raw.extend(struct.pack('<'+'f'*len(v),*v))
    g['bufferViews'].append(dict(buffer=0,byteOffset=off,byteLength=len(raw)-off))
    g['accessors'].append(dict(componentType=5126,count=len(rows),type=kind,bufferView=i))
    return i
for i,keys in channels.items():
    if keys and any((m.to_scale()-keys[0][1].to_scale()).length>1.e-4 for _,m in keys):
        raise ValueError('动作含缩放变化，请先烘焙为刚体位姿')
    idx=put([[t] for t,_ in keys],'SCALAR')
    for label,vals,kind in [('translation',[m.translation for t,m in keys],'VEC3'),('rotation',[quat(m) for t,m in keys],'VEC4')]:
        anim['channels'].append(dict(sampler=len(anim['samplers']),target=dict(node=i,path=label)))
        anim['samplers'].append(dict(input=idx,output=put(vals,kind)))
g['buffers']=[dict(byteLength=len(raw))]
js=json.dumps(g,allow_nan=False).encode()
js+=b' '*(-len(js)%4)
(home/'pose.glb').write_bytes(struct.pack('<4sIII4s',b'glTF',2,28+len(js)+len(raw),len(js),b'JSON')+js+struct.pack('<I4s',len(raw),b'BIN\0')+raw)
