"""拍摄与试改共用的取景范围。按实际视图层和局部视口取交集，多条集合路径取并集。"""
import json
import bpy


def viewport():
    if bpy.app.background or bpy.context.scene.get('qx_trial_copy'):
        return None
    space = bpy.context.space_data
    if space and space.type == 'VIEW_3D':
        return space
    screen = bpy.context.screen
    if screen:
        area = max((a for a in screen.areas if a.type == 'VIEW_3D'), key=lambda a: a.width * a.height, default=None)
        return area.spaces.active if area else None


def eligible(*, original=True):
    """区分 H 隐藏、临时拼装遮住原稿、视图层排除和仅渲染关闭。"""
    layer = bpy.context.view_layer
    space = viewport()
    saved = json.loads(bpy.context.scene.get('qx_return', '{}')) if original else {}
    prior = saved.get('objects', {})
    local_excluded = set(saved.get('local_excluded', ()))
    visible = set()
    def visit(branch):
        coll = branch.collection
        if branch.exclude or branch.hide_viewport or coll.hide_viewport or coll.hide_render:
            return
        for ob in coll.objects:
            if ob.hide_viewport or ob.hide_render or ob.name not in layer.objects:
                continue
            state = prior.get(ob.get('qx_id'))
            if state is not None:
                if state[0]:
                    continue
                # hide_set(True) 也会把 visible_in_viewport_get 置假。试摆时只补查局部视图成员关系。
                if space and space.local_view and not ob.local_view_get(space):
                    continue
                if space and space.use_local_collections and ob.get('qx_id') in local_excluded:
                    continue
            elif not (ob.visible_get(view_layer=layer, viewport=space) if space else ob.visible_get(view_layer=layer)):
                continue
            visible.add(ob)
        for child in branch.children:
            visit(child)
    visit(layer.layer_collection)
    return visible


def remap(scene, source, mapping):
    """保留集合成员关系，重定向布尔、几何节点、约束、曲线和驱动里的引用。"""
    collections = {source.collection: scene.collection}
    def make(old):
        if old not in collections:
            copy = bpy.data.collections.new(old.name)
            copy['qx_trial_collection'] = old.name
            copy.instance_offset = old.instance_offset
            collections[old] = copy
            fill(old)
        return collections[old]

    def fill(old):
        dest = collections[old]
        for obj in old.objects:
            if obj in mapping:
                dest.objects.link(mapping[obj])
        for child in old.children:
            dest.children.link(make(child))
    fill(source.collection)
    refs = {**mapping, **collections}
    refs.update({ob.data: duplicate.data for ob, duplicate in mapping.items() if ob.data is not None})
    trees = {}

    def redirect(value):
        if not isinstance(value, bpy.types.ID):
            return value
        if value in refs:
            return refs[value]
        if isinstance(value, bpy.types.Collection) and any(o in mapping for o in value.all_objects):
            return make(value)
        return value

    def pointers(item):
        for prop in item.bl_rna.properties:
            if prop.type != 'POINTER' or prop.is_readonly:
                continue
            key = prop.identifier
            old = getattr(item, key, None)
            updated = redirect(old)
            if updated is not old:
                setattr(item, key, updated)

    def drivers(data):
        animation = getattr(data, 'animation_data', None)
        if animation:
            for curve in animation.drivers:
                for variable in curve.driver.variables:
                    for target in variable.targets:
                        if target.id and target.id in refs:
                            target.id = refs[target.id]

    def tree(group):
        if group in trees:
            return trees[group]
        dest = trees[group] = group.copy()
        drivers(dest)
        for node in dest.nodes:
            pointers(node)
            if getattr(node, 'node_tree', None):
                node.node_tree = tree(node.node_tree)
            for socket in (*node.inputs, *node.outputs):
                if isinstance(getattr(socket, 'default_value', None), bpy.types.ID):
                    pointers(socket)
        return dest

    for o in mapping.values():
        if o.parent in refs:
            o.parent = refs[o.parent]
        if o.instance_collection:
            o.instance_collection = redirect(o.instance_collection)
        drivers(o)
        if o.data:
            drivers(o.data)
            if o.type in ('CURVE','SURFACE','FONT','CAMERA'):
                pointers(o.data)
                if o.type == 'CAMERA':
                    pointers(o.data.dof)
        for item in (*o.modifiers, *o.constraints):
            pointers(item)
            for target in getattr(item, 'targets', ()):
                pointers(target)
            if item.type == 'NODES' and item.node_group:
                item.node_group = tree(item.node_group)
                # Blender 5.3 的输入在 properties.inputs，修改器不再接受 IDProperty 下标。
                inputs = item.properties.inputs
                for attr in inputs.bl_rna.properties:
                    if attr.type=='POINTER' and attr.identifier!='rna_type':
                        socket=getattr(inputs,attr.identifier,None)
                        if socket is not None:pointers(socket)
