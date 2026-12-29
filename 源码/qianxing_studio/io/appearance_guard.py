"""导出按本次选中的实际几何和用到的表面核对，防止贴图被悄悄扔掉。"""
import bpy
import numpy as np
from ..project import colors
from ..project.fingerprint import _material_digest
from ..protocol import normalize_appearance
from ..assets import native,raw_glb,surface


def _plain(mat,spec):
    """单色实物允许手改底色。程序纹理、遮罩、自发光和替换过的光照模型不能当普通底色。"""
    if not mat:return '没有材质'
    if mat.node_tree:
        node=colors.surface(mat)
        if not node:return '主表面用了其他着色器'
        if any(s.is_linked for s in node.inputs):return '主表面接了手工贴图或节点'
        output=next(n for n in mat.node_tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output)
        if any(s.is_linked for s in output.inputs if s.name!='Surface'):return '表面还有体积或位移连线'
        for name,default in [('Alpha',1.),('Transmission Weight',0.),('Subsurface Weight',0.),
                             ('Coat Weight',0.),('Sheen Weight',0.),('Anisotropic',0.)]:
            if name in node.inputs and abs(node.inputs[name].default_value-default)>1.e-5:
                return '改过 '+name
        if (node.inputs['Emission Strength'].default_value>0 and
                any(c>0 for c in node.inputs['Emission Color'].default_value[:3])):return '另加了发光'
        metallic=node.inputs['Metallic'].default_value
        rough=node.inputs['Roughness'].default_value
    else:
        if abs(mat.diffuse_color[3]-1.)>1.e-5:return '改过透明度'
        metallic,rough=mat.metallic,mat.roughness
    if colors.material_color(mat)!=spec.color_hex:return '表面颜色与导出颜色不一致'
    if (abs(metallic-spec.metallic/100)>1.e-5 or
        abs(rough-(1.-spec.smoothness/100 if spec.custom_finish_enabled else .53))>1.e-5):
        return '粗糙度或金属度与导出值不一致'
    return None


def _native(mat,part,spec,cache,owned):
    if mat is None or mat.get('qx_asset')!=str(part.prefab_id) or 'qx_material_index' not in mat:
        return '原生件换过材质'
    index=int(mat['qx_material_index'])
    expected=mat.get('qx_surface_fingerprint')
    observed=_material_digest(mat,cache)
    if expected and expected==observed and mat.get('qx_surface_spec')==surface.spec_key(spec):
        return None
    # 对加标记前的旧稿和有变化的槽，按本机 GLB 和要写进文件的实际染色参数另建参照。
    key=('glb',str(part.prefab_id))
    if key not in cache:cache[key]=raw_glb.load(native.file_of(part.prefab_id))
    doc,buf=cache[key]
    if index<-1 or index>=len(doc.get('materials',[])):return '原模型没有这个材质槽'
    match=surface.native_material(doc,buf,part.prefab_id,None if index<0 else index,spec,cache,owned)
    if _material_digest(match,cache)!=observed:return '原生件的贴图、节点或染色值已手改'
    return None


def check(doc,obs,sources):
    cache={}
    owned=[]
    graph=bpy.context.evaluated_depsgraph_get()
    seen=set()
    issues=[]
    try:
        for row in sources:
            for uid in row.get('source_ids') or (row['uid'],):
                if uid in seen:continue
                seen.add(uid)
                p=doc.parts[uid]
                if p.kind not in ('primitive','native'):continue
                ev=obs[uid].evaluated_get(graph)
                spec=normalize_appearance(p.appearance)
                indices=np.empty(len(ev.data.polygons),np.int32)
                ev.data.polygons.foreach_get('material_index',indices)
                for i in np.unique(indices):
                    m=ev.material_slots[int(i)].material if 0<=i<len(ev.material_slots) else None
                    memo=('surface',m.as_pointer() if m else 0,p.kind,str(p.prefab_id),spec.fingerprint_tuple())
                    if memo not in cache:
                        cache[memo]=_plain(m,spec) if p.kind=='primitive' else _native(m,p,spec,cache,owned)
                    if cache[memo]:
                        issues.append(f"{p.name}（{uid}）第 {i+1} 个材质槽{cache[memo]}")
                        break
                if len(issues)>=8:break
            if len(issues)>=8:break
    finally:
        if owned:bpy.data.batch_remove(ids=owned)
    if issues:
        raise ValueError('、'.join(issues)+'。千星件无法按现有参数还原，请先把贴图转成分色件，或在副本中恢复可用材质')
    return sources
