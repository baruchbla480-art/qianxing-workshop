"""Membership-filtered root picker and configuration dialogs.

GuillermoAM / Miliastra-Blender-Toolkit prefab_setup.py and settings.py,
GPL-3.0, 97402a1e49f1. Scene state comes from the active workbench draft.
Each dialog commits one ordinary workbench command.
"""
import json
from collections import OrderedDict

import bpy

from ... import command
from ...project import live
from .ownership import Hierarchy, active_owner, object_owner, shapes_for_owner, settings_for, LEAVES


_root_items_cache = OrderedDict()


def loose_shapes(context):
    objects = list(context.selected_objects)
    if not objects:
        raise ValueError("请先选中要建组的原件")
    if any(o.get('qx_role') not in LEAVES for o in objects):
        raise ValueError("请选择散件。组合已有的组请用“嵌套组合”")
    for obj in objects:
        if object_owner(obj) != obj or any(o.get('qx_role') in LEAVES for o in obj.children_recursive):
            raise ValueError("这些物体已有组，请用“换根”或“嵌套组合”")
        if obj.library or not obj.is_editable:
            raise ValueError("请使用本地可编辑的原件")
    return sorted(objects, key=lambda o: o.name)


def target_owner(operator, context):
    if getattr(operator, 'target_uid', ''):
        return context.scene.get(live.LINKS, {}).get(operator.target_uid)
    if getattr(operator, 'target_name', ''):
        if operator.target_collection:
            return next((c for c in (context.scene.collection, *context.scene.collection.children_recursive)
                         if c.name == operator.target_name), None)
        return bpy.data.objects.get(operator.target_name)
    return active_owner(context)


def dialog_shapes(operator, context):
    action = getattr(operator, 'action', None)
    if action is None:
        action = 'CREATE' if operator.bl_rna.identifier.lower().endswith('create_prefab') else 'EDIT'
    if action == 'CREATE':
        if getattr(operator, 'source_ids', ''):
            bindings = context.scene.get(live.LINKS, {})
            return [obj for uid in json.loads(operator.source_ids)
                    if (obj := bindings.get(uid)) and obj.get('qx_role') in LEAVES]
        try:
            return loose_shapes(context)
        except ValueError:
            return []
    owner = target_owner(operator, context)
    return sorted(shapes_for_owner(owner), key=lambda o: o.name) if owner else []


def root_items(operator, context):
    names = tuple((o.get('qx_id'), o.name) for o in dialog_shapes(operator, context) if o.get('qx_id')) if context else ()
    if names not in _root_items_cache:
        _root_items_cache[names] = tuple((uid, name, '选这件作为实际导出的根') for uid, name in names) or (
            ('__NONE__', '没有可用原件', '请先选择原件'),)
    return _root_items_cache[names]


def setup_properties():
    return dict(
        prefab_name=bpy.props.StringProperty(name='组名', default='元件'),
        kind=bpy.props.EnumProperty(name='根类型', items=[
            ('EMPTY', '空根', '保留所有原件，用一个可调整的支点统一控制'),
            ('OBJECT', '组内原件', '选一个原件当根，其余物体作为装饰')], default='EMPTY'),
        root_choice=bpy.props.EnumProperty(name='选根', items=root_items),
        dynamic=bpy.props.BoolProperty(name='动态', description='固定布景用静态，只有需要移动或运行时才打开', default=False),
        size=bpy.props.FloatVectorProperty(name='空根倍率', size=3, subtype='XYZ', default=(.1, .1, .1),
                                           min=.000001, max=50., precision=4),
        anchor=bpy.props.EnumProperty(name='放置位置', items=[('BASE', '底部正中', '按所有求值顶点的最低点与水平中心放置'),
                                                             ('CUSTOM', '自定义', '给出 Blender 世界坐标'),
                                                             ('CURSOR', '三维游标', '使用当前游标位置')], default='BASE'),
        position=bpy.props.FloatVectorProperty(name='偏移或位置', size=3, subtype='TRANSLATION'),
        target_name=bpy.props.StringProperty(options={'HIDDEN'}),
        target_uid=bpy.props.StringProperty(options={'HIDDEN'}),
        target_collection=bpy.props.BoolProperty(options={'HIDDEN'}),
        source_ids=bpy.props.StringProperty(options={'HIDDEN'}),
        project_id=bpy.props.StringProperty(options={'HIDDEN'}),
        source_revision=bpy.props.IntProperty(default=-1, options={'HIDDEN'}),
    )


def apply_settings(owner, operator, root):
    options = dict(name=operator.prefab_name.strip() or '元件', root_kind=operator.kind,
                   size=list(operator.size), anchor=operator.anchor, position=list(operator.position),
                   dynamic=operator.dynamic, root_uid=root.get('qx_id') if root else None)
    if operator.project_id and operator.source_revision >= 0:
        options.update(project=operator.project_id, revision=operator.source_revision)
    if operator.action == 'CREATE':
        options.update(cmd='group', ids=json.loads(operator.source_ids))
    else:
        options.update(cmd='set_root', id=owner['qx_id'])
    return command(options)


class _SetupDialog:
    def invoke(self, context, event):
        try:
            doc, obs, _ = live.sync()
            self.project_id, self.source_revision = doc.project_uid, doc.revision
            if self.action == 'CREATE':
                objects = loose_shapes(context)
                self.prefab_name = '元件'
                self.source_ids = json.dumps([obj['qx_id'] for obj in objects])
                preferred = context.object if context.object in objects else objects[0]
            else:
                owner = active_owner(context)
                if owner is None or not owner.get('qx_id'):
                    raise ValueError("请先选中一个组或其中一件")
                self.target_name = owner.name
                self.target_uid = owner['qx_id']
                self.target_collection = isinstance(owner, bpy.types.Collection)
                config = settings_for(owner, Hierarchy(doc, obs))
                self.prefab_name = config.name
                self.kind = config.root_kind
                self.dynamic = config.dynamic
                self.size, self.anchor, self.position = config.size, config.anchor, config.position
                objects = dialog_shapes(self, context)
                preferred = config.root_object or (objects[0] if objects else None)
            if preferred:
                self.root_choice = preferred['qx_id']
            opts = dict(width=420)
            if 'confirm_text' in bpy.types.WindowManager.bl_rna.functions['invoke_props_dialog'].parameters:
                opts['confirm_text'] = '建组' if self.action == 'CREATE' else '应用'
            return context.window_manager.invoke_props_dialog(self, **opts)
        except (ValueError, RuntimeError, KeyError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

    def draw(self, context):
        layout = self.layout
        layout.use_property_decorate = False
        objects = dialog_shapes(self, context)
        if self.action == 'EDIT':
            owner = target_owner(self, context)
            if owner:
                layout.label(text=owner.name, icon='OUTLINER_COLLECTION')
        layout.prop(self, 'prefab_name')
        row = layout.row()
        row.scale_y = 1.25
        row.prop(self, 'kind', expand=True)
        box = layout.box()
        if self.kind == 'OBJECT':
            box.prop(self, 'root_choice', text='根')
            box.label(text='实物根须等比缩放，其余原件作为装饰。', icon='INFO')
        else:
            box.prop(self, 'size')
            if max(self.size)-min(self.size) > 1e-6:
                box.label(text='三轴要一样大，避免把旋转的子件压斜。', icon='ERROR')
            box.prop(self, 'anchor')
            if self.anchor != 'CURSOR':
                box.prop(self, 'position', text='偏移' if self.anchor == 'BASE' else '位置')
        layout.prop(self, 'dynamic')
        count = len(objects) - (1 if self.kind == 'OBJECT' and objects else 0)
        layout.label(text=f"{count} 件装饰" + ('，超过 999 件时将按部位拆组' if count > 999 else ''), icon='CHECKMARK')

    def execute(self, context):
        try:
            objects = dialog_shapes(self, context)
            if not objects:
                raise ValueError("未找到可用的组内原件")
            if self.action == 'CREATE' and not self.source_ids:
                self.source_ids = json.dumps([obj['qx_id'] for obj in objects])
            root = next((o for o in objects if o.get('qx_id') == self.root_choice), None) if self.kind == 'OBJECT' else None
            if self.kind == 'OBJECT' and root is None:
                raise ValueError("请从这个组里选一个原件当根")
            owner = target_owner(self, context) if self.action == 'EDIT' else None
            if self.action == 'EDIT' and (owner is None or owner.library or not owner.is_editable):
                raise ValueError("组已改变或来自外链，请重新打开换根")
            answer = apply_settings(owner, self, root)
            from .live_preview import status, refresh_guides
            if status(context)['roots']:
                refresh_guides(context)
            text = self.prefab_name + ' · ' + (root.name if root else '空根')
            if hasattr(context.scene, 'qx'):
                context.scene.qx.status = text
            self.report({'INFO'}, text)
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


class QXG_OT_create_prefab(_SetupDialog, bpy.types.Operator):
    bl_idname = 'qxg.create_prefab'
    bl_label = '建组'
    bl_description = '选中散件，指定组名、根件和动静态'
    bl_options = {'REGISTER', 'UNDO'}
    action = 'CREATE'
    __annotations__ = setup_properties()

    @classmethod
    def poll(cls, context):
        if context.mode != 'OBJECT':
            return False
        try:
            loose_shapes(context)
        except ValueError as exc:
            cls.poll_message_set(str(exc))
            return False
        return True


class QXG_OT_edit_prefab(_SetupDialog, bpy.types.Operator):
    bl_idname = 'qxg.edit_prefab'
    bl_label = '换根与设置'
    bl_description = '改空根支点或指定组内实物根，保持各件世界位置'
    bl_options = {'REGISTER', 'UNDO'}
    action = 'EDIT'
    __annotations__ = setup_properties()

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and active_owner(context) is not None

