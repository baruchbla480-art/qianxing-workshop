"""Building Tools, Copyright (c) 2019 Ian Karanja, MIT.
原件 vendor/btools，许可 workshape/BuildingTools-MIT.txt。
只在未连接到用户稿件的临时场景构造。用原属性回调、BMesh 函数与直骨架。
"""
from contextlib import contextmanager, ExitStack
import random

_COLORS=dict(walls='#E3D9C0',slabs='#A3917A',columns='#865F4D',
             roof='#486582',roof_hangs='#644D43',floorplan='#C9BEAA',
             door='#99593C',window='#81BDCA',frame='#644333',door_panels='#86452B',
             window_bars='#443B39',window_panes='#E6DDCC',door_panes='#79B9CD',
             road='#666666',sidewalk='#C8BEAD',shoulder='#938D84',railing_posts='#745545',
             railing_rails='#624737',stairs='#BDA794',balcony='#B6A088')


def _property_group(stack,cls):
    import bpy
    # 用户装有同名插件时不注销或替换其类型。
    previous=bpy.types.PropertyGroup.bl_rna_get_subclass_py(cls.__name__,None)
    if previous is not None:return previous
    bpy.utils.register_class(cls)
    stack.callback(bpy.utils.unregister_class,cls)
    return cls


def _parameters(stack,scene,name,cls,values):
    import bpy
    prop='qx_building_'+name
    if hasattr(bpy.types.Scene,prop):raise ValueError('已有平面或屋顶任务运行中')
    group=_property_group(stack,cls)
    setattr(bpy.types.Scene,prop,bpy.props.PointerProperty(type=group))
    stack.callback(delattr,bpy.types.Scene,prop)
    dst=getattr(scene,prop)
    known=[f.identifier for f in group.bl_rna.properties if f.identifier not in ('rna_type','name')]
    unknown=set(values)-set(known)
    if unknown:raise ValueError(name+' 不支持 '+', '.join(sorted(unknown)))
    # 先宽度，再按原面板顺序设定各条翼宽，让 H 形的相邻翼约束生效。
    for k in known:
        if k in values:setattr(dst,k,values[k])
    return dst,{k:getattr(dst,k) for k in known}


@contextmanager
def _scratch():
    import bpy
    from ..vendor.btools.building.material import BTMaterial
    with ExitStack() as stack:
        rng=random.getstate()
        stack.callback(random.setstate,rng)
        if not hasattr(bpy.types.Object,'bt_materials'):
            group=_property_group(stack,BTMaterial)
            bpy.types.Object.bt_materials=bpy.props.CollectionProperty(type=group)
            stack.callback(delattr,bpy.types.Object,'bt_materials')
        scene=bpy.data.scenes.new('工坊 · 平面屋顶临时')
        stack.callback(bpy.data.scenes.remove,scene)
        data=bpy.data.meshes.new('工坊 · 临时平面')
        stack.callback(bpy.data.meshes.remove,data)
        obj=bpy.data.objects.new('工坊 · 临时屋顶',data)
        stack.callback(bpy.data.objects.remove,obj,do_unlink=True)
        scene.collection.objects.link(obj)
        layer=scene.view_layers[0]
        layer.objects.active=obj
        obj.select_set(True,view_layer=layer)
        ctx=bpy.context
        with ctx.temp_override(scene=scene,view_layer=layer,collection=scene.collection,object=obj,
                               active_object=obj,edit_object=None,selected_objects=[obj],selected_editable_objects=[obj]):
            try:yield scene,obj,stack
            finally:
                if obj.mode=='EDIT':bpy.ops.object.mode_set(mode='OBJECT')


def _base(r,stack,scene,mesh,applied):
    import bmesh
    from ..vendor.btools.building.floorplan import floorplan_types as types, FloorplanProperty
    if 'source' in r:
        from .free import validate
        if 'floorplan' in r:raise ValueError('已有网格和新平面只能选一项')
        source=validate(r['source'])
        mesh.from_pydata(source['vertices'],[],source['faces'])
        return
    prop,applied['floorplan']=_parameters(stack,scene,'floorplan',FloorplanProperty,r.get('floorplan',{}))
    functions={'RECTANGULAR':types.create_rectangular_floorplan,'CIRCULAR':types.create_circular_floorplan,
        'COMPOSITE':types.create_composite_floorplan,'H-SHAPED':types.create_hshaped_floorplan,
        'RANDOM':types.create_random_floorplan}
    bm=bmesh.new()
    try:
        functions[prop.type](bm,prop)
        bm.normal_update()
        bm.to_mesh(mesh)
    finally:bm.free()


def _extrude(r,stack,scene,obj,applied):
    import bmesh,bpy
    from ..vendor.btools.building import materialgroup as mg
    from ..vendor.btools.building.floor import FloorProperty,floor_ops
    from ..vendor.btools.building.roof import RoofProperty,roof_ops,roof_types
    from ..vendor.btools.utils import select
    def report(message,*_,**kw):
        raise ValueError('Building Tools · '+message)
    stack.callback(setattr,roof_types,'popup_message',roof_types.popup_message)
    roof_types.popup_message=report
    mesh=obj.data
    mg.verify_matgroup_attribute_for_object(obj)
    if 'floors' in r:
        prop,applied['floors']=_parameters(stack,scene,'floors',FloorProperty,r['floors'])
        # 原函数会清空废组。新网格仍处于物体模式时调用，避免套用窗口中另一物件的编辑模式。
        floor_ops.add_floor_matgroups(bpy.context,prop)
    bpy.ops.object.mode_set(mode='EDIT')
    with bpy.context.temp_override(edit_object=obj,objects_in_mode=[obj],objects_in_mode_unique_data=[obj]):
        bm=bmesh.from_edit_mesh(mesh)
        bm.normal_update()
        bm.faces.ensure_lookup_table()
        selected=r.get('selected_faces')
        if selected is not None:
            if not selected or min(selected)<0 or max(selected)>=len(bm.faces) or len(set(selected))!=len(selected):
                raise ValueError('selected_faces 需要不重复的有效面序号，从 0 起')
            faces=[bm.faces[i] for i in selected]
        else:faces=list(bm.faces)
        for f in faces:
            if f.normal.z<0:f.normal_flip()
        select(bm.faces,False)
        select(faces,True)
        if 'floors' in r:
            if not floor_ops.validate_floor_faces(bm):raise ValueError('起楼层需要同一高度的平面')
            floor_ops.create_floors(bm,faces,prop)
            bm.normal_update()
            select(bm.faces,False)
            layer=bm.faces.layers.int.get('.bt_material_group_index')
            group=next(m.index for m in obj.bt_materials if m.name=='roof')
            faces=[f for f in bm.faces if f[layer]==group and round(f.normal.z,1)>0]
            select(faces,True)
        if 'roof' in r:
            prop,applied['roof']=_parameters(stack,scene,'roof',RoofProperty,r['roof'])
            if not faces or not roof_ops.validate_roof_faces(bm):raise ValueError('选定的面不能按原程序起屋顶')
            roof_ops.add_roof_matgroups()
            roof_types.create_roof(bm,faces,prop)
        bmesh.update_edit_mesh(mesh,loop_triangles=True)
        bpy.ops.object.mode_set(mode='OBJECT')


def _mesh(obj,colors):
    data=obj.data
    attr=data.attributes.get('.bt_material_group_index')
    names=[g.name for g in obj.bt_materials] or ['floorplan']
    materials=[dict(name=g,color=colors.get(g,_COLORS.get(g,'#D9D3C5'))) for g in names]
    mesh=dict(vertices=[list(v.co) for v in data.vertices],faces=[list(f.vertices) for f in data.polygons],
              materials=materials,indices=[v.value for v in attr.data] if attr else [0]*len(data.polygons))
    if data.uv_layers:
        maps={uv.name:[[list(uv.data[i].uv) for i in f.loop_indices] for f in data.polygons] for uv in data.uv_layers}
        mesh.update(uv_layers=maps,active_uv=data.uv_layers.active.name)
    return mesh


def generate(r,obs=None):
    if any(k in r for k in ('source_id','door','window','balcony','stairs','fill','multigroup','custom','road','array','curve')):
        from . import building_detail
        return building_detail.generate(r,obs or {})
    from .free import validate
    applied={}
    with _scratch() as (scene,obj,stack):
        _base(r,stack,scene,obj.data,applied)
        if 'roof' in r or 'floors' in r:_extrude(r,stack,scene,obj,applied)
        mesh=_mesh(obj,r.get('colors',{}))
    validate(mesh)
    plan=applied.get('floorplan',{}).get('type','原网格')
    roof=applied.get('roof',{}).get('type','')
    title=f'{plan} {roof}'.strip()
    op=dict(cmd='mesh',id=r.get('prefix','bt')+'_house',name=r.get('name',title),mesh=mesh,
            position=r.get('origin',[0,0,0]),rotation=r.get('rotation',[0,0,0]))
    return dict(message=f"Building Tools · {title}，{len(mesh['faces'])} 面。",applied=applied,
        operations=[op],groups=[m['name'] for m in mesh['materials']])
