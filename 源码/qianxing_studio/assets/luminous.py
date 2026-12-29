"""按可追溯的材质和模型信息识别已有光源。不会从名字推断游戏实测。
灯具候选词来自 疯狂世界/scripts/render_preview.py 058267536b99、纳西妲
frontend/src/three/StudioViewportEngine.ts 59216889c06b，GPL-3.0。
"""
import json
import struct
import math
import functools
import re
from . import native

LANTERN_KEYWORDS = ("灯笼", "石灯", "路灯", "壁灯", "灯", "lantern", "lamp")
LAMP_NAMES=re.compile('(?:'+('|'.join(LANTERN_KEYWORDS))+r'|照明|火把|火盆|蜡烛|烛台|(?:^|_)light_|torch|candle)',re.I)


def candidate(row):
    return bool(LAMP_NAMES.search(' '.join([row.get('name',''),row.get('internalName',''),*row.get('tags',[])])))


def metadata(doc):
    lights=doc.get('extensions',{}).get('KHR_lights_punctual',{}).get('lights',[])
    active=[n['extensions']['KHR_lights_punctual']['light'] for n in doc.get('nodes',())
            if 'light' in n.get('extensions',{}).get('KHR_lights_punctual',{})]
    powered=[k for k in active if type(k)==int and 0<=k<len(lights)
             and lights[k].get('intensity',1.)>0 and max(lights[k].get('color',[1.]*3))>0.]
    materials=[]
    used={prim.get('material') for mesh in doc.get('meshes',[]) for prim in mesh.get('primitives',[])}
    for k,m in enumerate(doc.get('materials',())):
        gain=m.get('extensions',{}).get('KHR_materials_emissive_strength',{}).get('emissiveStrength',1.)
        if k in used and max(m.get('emissiveFactor',(0.,0.,0.)))*gain>0:
            materials.append(k)
    return dict(punctual=powered,emissive=materials)


@functools.lru_cache(maxsize=512)
def _read(path,stamp,size):
    with path.open('rb') as fp:
        header=fp.read(20)
        if len(header)!=20:raise ValueError('模型头缺失')
        magic,version,total,n,k=struct.unpack('<4sIII4s',header)
        if magic!=b'glTF' or version!=2 or total!=size or n>size-20 or k!=b'JSON':
            raise ValueError('无法确认模型的内置光源')
        return metadata(json.loads(fp.read(n).decode('utf8')))


def inspect(row):
    path,digest=native.checked_model(row['id'])
    found=_read(path,digest,path.stat().st_size)
    guessed=candidate(row)
    if found['punctual']:status='原模型带光源'
    elif found['emissive']:status='原模型带发光材质'
    elif guessed:status='灯具候选，自亮没查'
    else:status='原模型未记录光源'
    return dict(**found,candidate=guessed,status=status,
                avoid_auto_light=bool(found['punctual'] or found['emissive'] or guessed))


def material_state(mat):
    """只追踪通往生效输出的路径，孤立的发光节点不算。"""
    if not mat or not mat.node_tree:return None
    stack=[n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output]
    seen=set()
    may=False
    while stack:
        node=stack.pop()
        if node in seen:continue
        seen.add(node)
        if not node.mute and node.type in ('EMISSION','BSDF_PRINCIPLED'):
            light=node.type=='EMISSION'
            strength=node.inputs.get('Strength' if light else 'Emission Strength')
            color=node.inputs.get('Color' if light else 'Emission Color')
            if color and strength and (strength.is_linked or strength.default_value>0) and (
                    color.is_linked or max(color.default_value[:3])>0):
                if strength.is_linked or color.is_linked:may=True
                else:return '检测到发光节点'
        for port in node.inputs:
            if not port.enabled or port.type!='SHADER':continue
            stack.extend(link.from_node for link in port.links if not link.is_muted)
    return '发光受贴图或节点控制' if may else None


def scene(doc,obs):
    lamps=[p for p in doc.exportable_parts() if p.uid in obs and obs[p.uid].type=='LIGHT']
    cache={};reports=[]
    for part in doc.active_parts():
        ob=obs.get(part.uid)
        if not ob or ob.type!='MESH' or not part.model_visible:continue
        row=None
        if part.kind=='native' and part.prefab_id:
            row=native.entry(part.prefab_id)
            if part.prefab_id not in cache:cache[part.prefab_id]=inspect(row)
        desc=cache.get(part.prefab_id,{})
        seen={s.material for s in ob.material_slots if s.material}
        shader=next((v for v in (material_state(m) for m in seen) if v),None)
        if not shader and not desc.get('avoid_auto_light'):continue
        center=[sum((ob.matrix_world@__vector(c))[i] for c in ob.bound_box)/8 for i in range(3)]
        nearby=[p.uid for p in lamps if math.dist(center,p.location)<=max(.15,.55*max(part.size))]
        reports.append(dict(id=part.uid,name=part.name,template_id=part.prefab_id,location=center,
                       status=shader or desc['status'],origin=desc,nearby=nearby,avoid_auto_light=True,
                       message='附近已有灯，请核对' if nearby else '自动配光不再叠灯'))
    return reports


def __vector(v):
    from mathutils import Vector
    return Vector(v)
