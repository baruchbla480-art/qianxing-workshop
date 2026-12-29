"""Buttons for the workbench panel. Dialog values are local to each operator."""
import math
from pathlib import Path

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

from ... import command
from ...config import EXPORT
from ...project import live
from . import live_preview as preview, selection
from .actions import TITLES
from . import collection_panel
from .transform_dialog import QXG_OT_transform_nodes
from .ownership import Hierarchy, active_owner
from .prefabs import output_settings
from .prefab_setup import QXG_OT_create_prefab, QXG_OT_edit_prefab, _root_items_cache


def _report(operator, context, kind, text):
    if hasattr(context.scene, 'qx'):
        context.scene.qx.status = text
    operator.report({kind}, text)


class QXG_OT_action(bpy.types.Operator):
    bl_idname = 'qxg.action'
    bl_label = '分组操作'
    bl_options = {'REGISTER', 'UNDO'}
    action: StringProperty(options={'HIDDEN'})
    hide: BoolProperty(options={'HIDDEN', 'SKIP_SAVE'})
    parameter: StringProperty(name='名称', default='零件_{i}')
    offset: FloatVectorProperty(name='每步位移', subtype='TRANSLATION', default=(1., 0., 0.))
    count: IntProperty(name='包含原组', min=2, default=3)
    rotation: FloatVectorProperty(name='每步旋转', subtype='EULER')
    pivot: FloatVectorProperty(name='中心', subtype='TRANSLATION')
    index: IntProperty(name='放到第几件', min=1, default=1)
    axis: EnumProperty(name='镜像轴', items=[(x, x, '') for x in ('X', 'Y', 'Z', 'XY', 'XZ', 'YZ', 'XYZ')])
    dynamic: BoolProperty(name='动态')
    whole_group: BoolProperty(name='包含整个组', default=True)
    source_revision: IntProperty(default=-1, options={'HIDDEN'})
    project_id: StringProperty(options={'HIDDEN'})

    @classmethod
    def description(cls, context, properties):
        cmd = properties.action
        return {
            'attach': '活动件为父件，其他所选物体及其原有下属一起挂接，保持世界位置',
            'reparent': '活动件作为新父件，移动其余选中项，保持世界位置',
            'group_array': '复制当前组，按统一步长位移与旋转，每份都有独立身份',
            'group_mirror': '镜像所选组，原件保留。默认以三维游标为镜像中心',
            'mesh_copy': '将带修改器的物件转出独立网格，保留原件。副本暂不参与千星导出',
            'copy_appearance': '以活动件为准，把外观、碰撞和攀爬复制给其他选中件和它们的子件',
            'select_root': '选中当前组合的实物根或空根',
            'select_group': '点击组内任意原件后选择完整的组合',
            'group_selection': '只在当前视图层生效。点组内一件即选中整组，保留活动件与其他选择。换稿关闭',
            'root_cursor': '把支点移到三维游标，保持原件在原处',
            'order_children': '按照原有相对顺序，把选中件一起移动到指定位置',
        }.get(cmd, TITLES.get(cmd, '当前组或输出预览操作'))

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT'

    def invoke(self, context, event):
        if self.action in ('rename_parts', 'order_children', 'group_copy', 'group_array', 'group_mirror', 'group_static'):
            try:
                doc, obs, _ = live.sync()
                self.project_id, self.source_revision = doc.project_uid, doc.revision
                if self.action == 'group_static':
                    owner = active_owner(context)
                    if owner is None:
                        raise ValueError("请先选择要修改的组")
                    self.dynamic = not doc.parts[owner['qx_id']].is_static
                self.pivot = context.scene.cursor.location
                return context.window_manager.invoke_props_dialog(self, width=350,
                    title=TITLES.get(self.action, '分组'), confirm_text='应用')
            except (ValueError, KeyError, RuntimeError) as exc:
                _report(self, context, 'ERROR', str(exc))
                return {'CANCELLED'}
        return self.execute(context)

    def draw(self, context):
        layout = self.layout
        if self.action == 'rename_parts':
            layout.prop(self, 'parameter')
            layout.label(text='用 {i} 放序号，用 {old} 放原名。')
        elif self.action == 'order_children':
            layout.prop(self, 'index')
            layout.label(text='选中件先取出，再插入这一个位置。')
        elif self.action == 'group_static':
            layout.prop(self, 'dynamic')
            layout.label(text='固定布景建议使用静态。')
        elif self.action in ('group_copy', 'group_array', 'group_mirror'):
            if self.action == 'group_array':
                layout.prop(self, 'count')
            if self.action != 'group_mirror':
                layout.prop(self, 'offset')
                layout.prop(self, 'rotation')
            else:
                layout.prop(self, 'axis')
            layout.prop(self, 'pivot')
            layout.prop(self, 'whole_group')

    def execute(self, context):
        try:
            request = dict(cmd=self.action)
            if self.project_id and self.source_revision >= 0:
                request.update(project=self.project_id, revision=self.source_revision)
            if self.action == 'rename_parts':
                request.update(name=self.parameter)
            elif self.action == 'order_children':
                request.update(target_index=self.index - 1)
            elif self.action == 'group_static':
                request.update(dynamic=self.dynamic)
            elif self.action in ('group_copy', 'group_array', 'group_mirror'):
                request.update(whole_group=self.whole_group, pivot=list(self.pivot), count=self.count, axis=self.axis)
                if self.action != 'group_mirror':
                    request.update(offset=list(self.offset), rotation=list(map(math.degrees, self.rotation)))
            elif self.action in ('root_preview', 'output_preview'):
                request.update(hide=self.hide)
            elif self.action == 'reparent':
                parent = context.view_layer.objects.active
                if not parent or not parent.get('qx_id'):
                    raise ValueError("请最后选中目标父件，让它成为活动件")
                request.update(parent=parent['qx_id'], ids=[
                    o.get('qx_id') for o in context.selected_objects if o != parent and o.get('qx_id')])
            result = command(request)
            if self.action in ('root_preview', 'output_preview'):
                label = '已关闭预览' if self.hide else f"显示 {result['count']} 件，更新 {result['changed']} 件"
            elif self.action == 'group_selection':
                label = '已开启点选整组' if result['enabled'] else '已关闭点选整组'
            elif self.action in ('select_root', 'select_group'):
                label = f"已选中 {len(result['selected'])} 件"
                if result.get('skipped'):
                    label += f"，另有 {len(result['skipped'])} 件隐藏或不可选"
            else:
                label = result.get('note') or f"{TITLES[self.action]}，共 {result.get('count', 0)} 件"
            _report(self, context, 'INFO', label)
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError, TypeError, AttributeError, OSError) as exc:
            _report(self, context, 'ERROR', str(exc))
            return {'CANCELLED'}


class QXG_OT_output(bpy.types.Operator):
    bl_idname = 'qxg.output'
    bl_label = '输出变换'
    bl_description = '输出时才使用这些缩放、支点和旋转，原稿保持不动。旋转后有斜切会提示对应的件'
    bl_options = {'REGISTER', 'UNDO'}
    unit_scale: FloatProperty(name='每单位米数', default=1., min=.000001, precision=5)
    scale: FloatVectorProperty(name='三轴倍率', size=3, default=(1., 1., 1.), min=.000001, subtype='XYZ')
    pivot: FloatVectorProperty(name='支点', size=3, subtype='TRANSLATION')
    rotation: FloatVectorProperty(name='旋转', size=3, subtype='EULER')
    selected: BoolProperty(name='只对选中组生效', default=False)
    display: BoolProperty(name='显示输出预览', default=True)
    source_revision: IntProperty(default=-1, options={'HIDDEN'})
    project_id: StringProperty(options={'HIDDEN'})

    def invoke(self, context, event):
        try:
            doc, obs, _ = live.sync()
            self.project_id, self.source_revision = doc.project_uid, doc.revision
            obj = context.active_object
            if obj and obj.get('qx_id') in obs:
                owner = Hierarchy(doc, obs).owner(obj['qx_id'])
                spec = output_settings(doc.parts[owner].params.get('qx_output'))
                self.unit_scale = spec['unit_scale']
                self.scale, self.pivot = spec['scale'], spec['pivot']
                self.rotation = list(map(math.radians, spec['rotation']))
            self._previous = preview.status(context)['output']
            self._error = ''
            return context.window_manager.invoke_props_dialog(self, width=380, confirm_text='应用')
        except (ValueError, RuntimeError, KeyError) as exc:
            _report(self, context, 'ERROR', str(exc))
            return {'CANCELLED'}

    def _settings(self):
        return dict(unit_scale=self.unit_scale, scale=list(self.scale), pivot=list(self.pivot),
                    rotation=list(map(math.degrees, self.rotation)))

    def check(self, context):
        try:
            if self.display:
                doc = live.read(context.scene)
                obs = dict(context.scene.get(live.LINKS, {}))
                if self.selected:
                    from .prefabs import output_matrix
                    h = Hierarchy(doc, obs)
                    owners = {h.owner(o['qx_id']) for o in context.selected_objects if o.get('qx_id') in obs}
                    matrix = output_matrix(self._settings())
                    transforms = {k: matrix for owner in owners for k in h.descendants(owner, include_self=True)}
                    preview.refresh_output_preview(context, doc, obs, transforms=transforms)
                else:
                    preview.refresh_output_preview(context, doc, obs, output=self._settings())
            else:
                preview.clear_output_preview(context)
            self._error = ''
        except (ValueError, RuntimeError, KeyError) as exc:
            self._error = str(exc)
        return True

    def draw(self, context):
        layout = self.layout
        for key in ('unit_scale', 'scale', 'pivot', 'rotation', 'selected', 'display'):
            layout.prop(self, key)
        layout.label(text='先减去支点，再缩放和旋转。原件不移动。', icon='INFO')
        if getattr(self, '_error', ''):
            layout.label(text=self._error, icon='ERROR')

    def cancel(self, context):
        if getattr(self, '_previous', False):
            preview.refresh_output_preview(context)
        else:
            preview.clear_output_preview(context)

    def execute(self, context):
        request = dict(cmd='output_transform', selected=self.selected, **self._settings())
        if self.source_revision >= 0:
            request.update(project=self.project_id, revision=self.source_revision)
        try:
            answer = command(request)
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            self.cancel(context)
            _report(self, context, 'ERROR', str(exc))
            return {'CANCELLED'}
        try:
            if self.display:
                preview.refresh_output_preview(context)
            else:
                preview.clear_output_preview(context)
            _report(self, context, 'INFO', answer.get('note') or f"已设置 {len(answer['owners'])} 组输出变换")
        except (ValueError, RuntimeError, KeyError) as exc:
            _report(self, context, 'WARNING', f"输出变换已保存，预览失败。{exc}")
        return {'FINISHED'}


class QXG_OT_export_prefabs(bpy.types.Operator):
    bl_idname = 'qxg.export_prefabs'
    bl_label = '每组导出一个文件'
    bl_description = '各组先全部核对通过，再按组名逐个写出。允许覆盖时保留 .bak 备份'
    directory: StringProperty(name='导出文件夹', subtype='DIR_PATH')
    scope: EnumProperty(name='范围', items=[('SCENE', '场景全部', ''), ('SELECTED', '选中组', ''),
                                           ('COLLECTION', '当前集合', ''), ('MARKED', '指定多个集合', '各集合设置随稿件保存')])
    replace: BoolProperty(name='允许覆盖并保留备份', default=False)
    write_manifest: BoolProperty(name='另存来源清单', default=False)

    def draw(self,context):
        self.layout.prop(self,'directory')
        self.layout.prop(self,'scope')
        if self.scope=='MARKED':collection_panel.draw(self.layout,context.scene)
        self.layout.prop(self,'replace')
        self.layout.prop(self,'write_manifest')

    def invoke(self, context, event):
        self.directory = str(EXPORT)
        return context.window_manager.invoke_props_dialog(self, width=430, confirm_text='逐组导出')

    def execute(self, context):
        try:
            q = dict(cmd='export_prefabs', directory=self.directory, group_scope=self.scope,
                     write_manifest=self.write_manifest, replace=self.replace,
                     quality=context.scene.qx.quality, accept_loss=context.scene.qx.accept_loss,
                     antiZFight=context.scene.qx.anti_z, alpha_cutoff=context.scene.qx.cut_alpha,
                     loss_token=context.window_manager.get('qx_split_checked',''))
            from ...ui import advanced_output
            q.update(advanced_output(context))
            if self.scope=='MARKED':
                q.update(collection_panel.options(context.scene))
            elif self.scope == 'COLLECTION':
                q['collections'] = [context.collection.name]
            check=command(dict(q,preview_only=True))
            if check['requires_confirmation'] and (not q['accept_loss'] or check['loss_token']!=q['loss_token']):
                context.window_manager['qx_split_checked']=check['loss_token']
                context.scene.qx.accept_loss=False
                _report(self,context,'WARNING','请先复看分组外观损失，在导出页确认后按相同选项重试')
                return {'CANCELLED'}
            answer = command(q)
            labels = '、'.join(Path(x).name for x in answer['files'])
            _report(self, context, 'INFO', f"已导出 {answer['count']} 份。{labels[:100]}")
            return {'FINISHED'}
        except (ValueError, RuntimeError, KeyError, OSError) as exc:
            _report(self, context, 'ERROR', str(exc))
            return {'CANCELLED'}


def button(layout, action, text, icon='NONE', hide=False):
    op = layout.operator('qxg.action', text=text, icon=icon)
    op.action, op.hide = action, hide
    return op


class QXG_MT_tools(bpy.types.Menu):
    bl_idname = 'QXG_MT_tools'
    bl_label = '组合与输出'

    def draw(self, context):
        layout = self.layout
        layout.operator_context = 'INVOKE_DEFAULT'
        button(layout, 'group_selection', '点选整组', 'CHECKBOX_HLT' if selection.enabled(context) else 'CHECKBOX_DEHLT')
        button(layout, 'combine', '嵌套组合', 'OUTLINER_COLLECTION')
        button(layout, 'split_group', '拆出新组')
        button(layout, 'attach', '挂到活动件')
        button(layout, 'reparent', '移到新父件')
        button(layout, 'detach', '拆为独立件')
        button(layout, 'order_children', '调整子件顺序')
        button(layout, 'rename_parts', '批量改名')
        button(layout, 'copy_appearance', '复制活动件外观')
        layout.separator()
        button(layout, 'root_cursor', '空根移到三维游标', 'PIVOT_CURSOR')
        button(layout, 'group_static', '静态或动态')
        status = preview.status(context)
        button(layout, 'root_preview', '刷新空根' if status['roots'] else '显示空根', 'EMPTY_AXIS')
        if status['roots']:
            button(layout, 'root_preview', '隐藏空根', hide=True)
        layout.separator()
        layout.operator('qxg.transform_nodes', text='批量变换和贴地', icon='ORIENTATION_GLOBAL')
        button(layout, 'group_copy', '复制组合', 'DUPLICATE')
        button(layout, 'group_array', '组合阵列', 'MOD_ARRAY')
        button(layout, 'group_mirror', '镜像副本', 'MOD_MIRROR')
        button(layout, 'mesh_copy', '转网格副本', 'MESH_DATA')
        layout.separator()
        layout.operator('qxg.export_prefabs', icon='EXPORT')


def draw(layout, context):
    box = layout.box()
    row = box.row(align=True)
    row.operator('qxg.create_prefab', text='建组', icon='OUTLINER_COLLECTION')
    row.operator('qxg.edit_prefab', text='换根')
    button(row, 'ungroup', '解组')
    row = box.row(align=True)
    button(row, 'select_group', '选整组')
    button(row, 'select_root', '选根')
    row.menu('QXG_MT_tools', text='更多')
    row = box.row(align=True)
    row.operator('qxg.output', text='输出变换')
    state = preview.status(context)
    button(row, 'output_preview', '关预览' if state['output'] else '看输出', 'HIDE_OFF', hide=state['output'])
    if state['error']:
        box.label(text=state['error'], icon='ERROR')


ui_classes = (collection_panel.QXG_CollectionExport, QXG_OT_create_prefab, QXG_OT_edit_prefab, QXG_OT_action, QXG_OT_output,
              QXG_OT_export_prefabs, QXG_OT_transform_nodes, QXG_MT_tools)


def register():
    added = []
    try:
        for cls in ui_classes:
            bpy.utils.register_class(cls)
            added.append(cls)
        bpy.types.Collection.qx_export_group=bpy.props.PointerProperty(type=collection_panel.QXG_CollectionExport)
        preview.register()
        selection.register()
    except Exception:
        if hasattr(bpy.types.Collection,'qx_export_group'):del bpy.types.Collection.qx_export_group
        for cls in reversed(added):
            bpy.utils.unregister_class(cls)
        raise


def unregister():
    if hasattr(bpy.types.Collection,'qx_export_group'):del bpy.types.Collection.qx_export_group
    selection.unregister()
    preview.unregister()
    for cls in reversed(ui_classes):
        if 'bl_rna' in cls.__dict__:
            bpy.utils.unregister_class(cls)
    _root_items_cache.clear()

