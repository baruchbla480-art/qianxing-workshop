"""把显示器上的十六进制色号按 sRGB 曲线写到 Blender 线性槽。"""
import bpy
import json
from ..protocol.appearance import normalize_appearance,parse_hex_rgb

# 疯狂世界 scripts/render_preview.py 的 0–1 标准曲线。
def srgb_to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

def linear_to_srgb(x):
    x=max(0.,min(1.,x))
    return round((12.92*x if x<=.0031308 else 1.055*x**(1./2.4)-.055)*255.)

def rgba(rgb):
    c=parse_hex_rgb(rgb)
    return tuple(srgb_to_linear(((c>>bit)&255)/255.) for bit in (16,8,0))+(1.,)

def hex_color(color):
    return '#' + ''.join(f'{linear_to_srgb(float(x)):02X}' for x in color[:3])

def material_color(mat):
    if not mat:
        return None
    if mat.node_tree:
        node=surface(mat)
        if node and not node.inputs['Base Color'].is_linked:
            return hex_color(node.inputs['Base Color'].default_value)
    return hex_color(mat.diffuse_color)

def surface(mat):
    if not mat or not mat.node_tree:
        return None
    out=next((n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
    if not out or not out.inputs['Surface'].is_linked:
        return None
    n=out.inputs['Surface'].links[0].from_node
    return n if n.type=='BSDF_PRINCIPLED' else None

def new_swatch(spec, label="色板 · "):
    mat=bpy.data.materials.new(label+spec.color_hex)
    color=rgba(spec.color_rgb)
    mat.diffuse_color=color
    mat.metallic=spec.metallic/100
    mat.roughness=1-spec.smoothness/100 if spec.custom_finish_enabled else .53
    if not mat.node_tree:
        mat.use_nodes=True
    shader=surface(mat)
    if not shader:
        raise ValueError("找不到材质输出连接的主着色器")
    shader.inputs["Base Color"].default_value=color
    shader.inputs["Metallic"].default_value=mat.metallic
    shader.inputs["Roughness"].default_value=mat.roughness
    return mat

def matches(mat,spec):
    node=surface(mat)
    if not node or any(s.is_linked for s in node.inputs):
        return False
    return (hex_color(mat.diffuse_color)==spec.color_hex==hex_color(node.inputs['Base Color'].default_value)
            and abs(mat.metallic-spec.metallic/100)<1e-5
            and abs(mat.roughness-(1-spec.smoothness/100 if spec.custom_finish_enabled else .53))<1e-5
            and abs(node.inputs['Metallic'].default_value-mat.metallic)<1e-5
            and abs(node.inputs['Roughness'].default_value-mat.roughness)<1e-5)

def paint_existing(ob, app, before, *, slot=0):
    """只换目标材质槽和本次更改的输入。保留用户已有的其他节点、参数和连接。"""
    old=ob.material_slots[slot].material
    if old is None:
        return paint(ob,app,slot=slot)
    cur,prior=normalize_appearance(app),normalize_appearance(before)
    color=rgba(cur.color_rgb)
    shader=surface(old)
    inputs={}
    if cur.color_rgb!=prior.color_rgb or cur.custom_color_enabled!=prior.custom_color_enabled:
        inputs['Base Color']=color
    if (cur.metallic,cur.custom_finish_enabled)!=(prior.metallic,prior.custom_finish_enabled):
        inputs['Metallic']=cur.metallic/100
    if (cur.smoothness,cur.custom_finish_enabled)!=(prior.smoothness,prior.custom_finish_enabled):
        inputs['Roughness']=1-cur.smoothness/100 if cur.custom_finish_enabled else .53
    if not inputs:
        return
    if old.node_tree and (not shader or any(shader.inputs[k].is_linked for k in inputs)):
        raise ValueError(f"{ob.name} 的目标面由节点连线控制，已保留连线，请先指定可修改的底色或材质")
    mat=old.copy()
    if 'qx_palette' in mat:
        del mat['qx_palette']
    node=surface(mat)
    for key,value in inputs.items():
        if node:
            node.inputs[key].default_value=value
        if key=='Base Color':
            mat.diffuse_color=ob.color=color
        elif key=='Metallic':
            mat.metallic=value
        elif key=='Roughness':
            mat.roughness=value
    sl=ob.material_slots[slot]
    sl.link='OBJECT'
    sl.material=mat

def paint(ob, app, *, slot=0):
    spec=normalize_appearance(app)
    color=rgba(spec.color_rgb)
    ob.color=color
    if not hasattr(ob.data,'materials'):
        return
    key=json.dumps(spec.fingerprint_tuple(),separators=(',',':'))
    mat=None
    for m in bpy.data.materials:
        if m.get('qx_palette')==key and matches(m,spec):
            mat=m
            break
    if mat is None:
        mat=new_swatch(spec)
        mat['qx_palette']=key
    if not ob.material_slots:
        ob.data.materials.append(mat)
    else:
        if not 0<=slot<len(ob.material_slots):
            raise ValueError(f'{ob.name} 没有第 {slot+1} 个材质槽')
        ob.material_slots[slot].link='OBJECT'
        ob.material_slots[slot].material=mat
