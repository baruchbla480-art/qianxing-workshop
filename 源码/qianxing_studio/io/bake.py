"""将原稿中的程序底色在临时场景里烘焙。原物体、材质、贴图和 UV 不作目标。"""
import bpy
import numpy as np
from ..project import colors

def albedo(obj,mesh,slot,quality,resolution=None):
    if bpy.context.mode!='OBJECT':raise ValueError('烘焙前请退出编辑模式，原稿未变')
    original=obj.material_slots[slot].material
    if not original or not original.node_tree:raise ValueError('没有可烘焙的底色节点')
    size=resolution or {'high':256,'balanced':128,'light':64}[quality]
    if type(size)!=int or not 8<=size<=2048:raise ValueError('底色烘焙尺寸为 8 至 2048 像素')
    temp=bpy.data.scenes.new('工坊临时底色')
    data=sample=mat=target=None
    window=bpy.context.window
    prior=window.scene
    try:
        temp['qx_trial_copy']=True
        temp.render.engine='CYCLES'
        temp.cycles.device='CPU'
        temp.cycles.samples=1
        temp.render.threads_mode='FIXED'
        temp.render.threads=2
        data=mesh.copy()
        sample=bpy.data.objects.new(obj.name+' · 底色采样',data)
        sample.matrix_world=obj.matrix_world
        temp.collection.objects.link(sample)
        mat=original.copy()
        tree=mat.node_tree
        if any(n.type=='SCRIPT' for n in tree.nodes):raise ValueError('脚本节点不参加自动烘焙')
        out=next((n for n in tree.nodes if n.type=='OUTPUT_MATERIAL' and n.is_active_output),None)
        if out is None or not out.inputs['Surface'].is_linked:raise ValueError('找不到活动表面输出')
        shader=out.inputs['Surface'].links[0].from_node
        if shader.type=='BSDF_PRINCIPLED':base=shader.inputs['Base Color']
        elif shader.type in ('BSDF_DIFFUSE','EMISSION','BSDF_GLASS','BSDF_TRANSLUCENT'):base=shader.inputs['Color']
        else:base=None
        if base is not None:
            emission=tree.nodes.new('ShaderNodeEmission')
            if base.is_linked:tree.links.new(base.links[0].from_socket,emission.inputs['Color'])
            else:emission.inputs['Color'].default_value=base.default_value
            tree.links.new(emission.outputs[0],out.inputs['Surface'])
        data.materials.clear()
        data.materials.append(mat)
        for f in data.polygons:f.material_index=0
        source=next((l for l in data.uv_layers if l.active_render),data.uv_layers.active)
        label=source.name if source else ''
        if label:
            refs=tree.nodes.new('ShaderNodeUVMap')
            refs.uv_map=label
            for n in list(tree.nodes):
                if n.type=='TEX_IMAGE' and not n.inputs['Vector'].is_linked:tree.links.new(refs.outputs[0],n.inputs['Vector'])
                if n.type=='TEX_COORD':
                    for link in list(n.outputs['UV'].links):tree.links.new(refs.outputs[0],link.to_socket)
                if n.type=='UVMAP' and not n.uv_map:n.uv_map=label
        layer=data.uv_layers.new(name='工坊底色展开',do_init=False)
        if not layer:raise ValueError('临时网格没有空余的 UV 层')
        data.uv_layers.active=layer
        layer.active_render=True
        target=bpy.data.images.new('工坊临时采样',size,size,alpha=True,float_buffer=True)
        target.colorspace_settings.name='Non-Color'
        dest=tree.nodes.new('ShaderNodeTexImage')
        dest.image=target
        tree.nodes.active=dest
        view=temp.view_layers[0]
        window.scene=temp
        with bpy.context.temp_override(window=window,scene=temp,view_layer=view):
            view.update()
            sample.select_set(True)
            view.objects.active=sample
            try:
                bpy.ops.object.mode_set(mode='EDIT')
                bpy.ops.mesh.select_all(action='SELECT')
                if 'FINISHED' not in bpy.ops.uv.smart_project(island_margin=.008):raise ValueError('临时展开失败')
            finally:
                if sample.mode!='OBJECT':bpy.ops.object.mode_set(mode='OBJECT')
            view.update()
            layer=data.uv_layers.active
            kwargs=dict(margin=2,uv_layer=layer.name,use_clear=True,use_selected_to_active=False)
            if base is None:kwargs.update(type='DIFFUSE',pass_filter={'COLOR'})
            else:kwargs['type']='EMIT'
            if 'FINISHED' not in bpy.ops.object.bake(**kwargs):raise ValueError('底色烘焙未完成')
            uv=[list(x.uv) for x in layer.data]
            pixels=np.empty((size,size,4),dtype=np.float32)
            target.pixels.foreach_get(pixels.ravel())
            if not np.all(np.isfinite(pixels)) or not np.max(pixels[:,:,3])>0:
                raise ValueError('底色烘焙无有效像素')
            # 烘焙图的第四通道是展开覆盖率，并非材质透明度。单独采集实际透明输入。
            alpha=shader.inputs.get('Alpha') if shader.type=='BSDF_PRINCIPLED' else None
            if alpha and alpha.is_linked:
                tree.links.new(alpha.links[0].from_socket,emission.inputs['Color'])
                tree.nodes.active=dest
                view.update()
                if 'FINISHED' not in bpy.ops.object.bake(**kwargs):
                    raise ValueError('透明遮罩烘焙未完成，已保留原稿')
                mask=np.empty_like(pixels)
                target.pixels.foreach_get(mask.ravel())
                if not np.all(np.isfinite(mask)) or not np.max(mask[:,:,3])>0:
                    raise ValueError('透明遮罩烘焙无有效像素')
                pixels[:,:,3]=np.clip(mask[:,:,0],0.,1.)
                alpha_source='节点烘焙'
            else:
                pixels[:,:,3]=alpha.default_value if alpha else 1.
                alpha_source='主着色器常量' if alpha else '无独立透明通道'
        return pixels,uv,dict(resolution=size,method=kwargs['type'],material=original.name,alpha_source=alpha_source)
    finally:
        if window.scene==temp:window.scene=prior
        bpy.data.scenes.remove(temp)
        if sample:bpy.data.objects.remove(sample,do_unlink=True)
        if data and not data.users:bpy.data.meshes.remove(data)
        if mat and not mat.users:bpy.data.materials.remove(mat)
        if target and not target.users:bpy.data.images.remove(target)
