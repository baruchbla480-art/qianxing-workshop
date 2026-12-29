"""One atomic batch transform. The dialog edits no stored settings."""
import json
import math
import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty

from ... import command
from ...project import live


class QXG_OT_transform_nodes(bpy.types.Operator):
    bl_idname = 'qxg.transform_nodes'
    bl_label = '批量变换和贴地'
    bl_description = '按同一支点缩放、旋转再平移，用实际最低点贴地。开启阵列后只改新增件'
    bl_options = {'REGISTER', 'UNDO'}

    translate: FloatVectorProperty(name='最后平移', subtype='TRANSLATION')
    rotate: FloatVectorProperty(name='总旋转', subtype='EULER')
    scale: FloatVectorProperty(name='缩放', subtype='XYZ', default=(1.,)*3, min=.001, max=10000.)
    anchor: EnumProperty(name='支点', items=[('MEAN', '所选件中心', ''), ('CURSOR', '游标', ''), ('CUSTOM', '指定', '')])
    pivot: FloatVectorProperty(name='指定支点', subtype='TRANSLATION')
    align: BoolProperty(name='贴地')
    ground: FloatProperty(name='地面高度', subtype='DISTANCE')
    array: BoolProperty(name='阵列复制')
    copies: IntProperty(name='新增份数', min=1, default=1)
    step: FloatVectorProperty(name='每步位移', subtype='TRANSLATION', default=(1., 0., 0.))
    turn: FloatVectorProperty(name='每步旋转', subtype='EULER')
    source_ids: StringProperty(options={'HIDDEN'})
    project_id: StringProperty(options={'HIDDEN'})
    revision: IntProperty(default=-1, options={'HIDDEN'})

    @classmethod
    def poll(cls, context):
        return context.mode == 'OBJECT' and bool(context.selected_objects)

    def invoke(self, context, event):
        try:
            doc, obs, _ = live.sync()
            self.project_id, self.revision = doc.project_uid, doc.revision
            self.source_ids = json.dumps([o.get('qx_id') for o in context.selected_objects])
            return context.window_manager.invoke_props_dialog(self, width=400, confirm_text='应用')
        except (ValueError, RuntimeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}

    def draw(self, context):
        layout = self.layout
        layout.prop(self, 'anchor', expand=True)
        if self.anchor == 'CUSTOM':
            layout.prop(self, 'pivot')
        layout.prop(self, 'array')
        if self.array:
            box = layout.box()
            box.prop(self, 'copies')
            box.prop(self, 'step')
            box.prop(self, 'turn')
            box.label(text='先生成副本，下面的变换只改副本。', icon='INFO')
        for name in ('scale', 'rotate', 'translate', 'align'):
            layout.prop(self, name)
        if self.align:
            layout.prop(self, 'ground')
            layout.label(text='按最低顶点落地，组内相对位置不变。', icon='INFO')

    def execute(self, context):
        request = dict(cmd='transform_nodes', translate=list(self.translate), rotate=list(map(math.degrees, self.rotate)),
                       scale=list(self.scale), alignToGround=self.align, groundZ=self.ground)
        if self.project_id:
            request.update(project=self.project_id, revision=self.revision, nodeIds=json.loads(self.source_ids))
        if self.anchor != 'MEAN':
            request['pivot'] = list(context.scene.cursor.location if self.anchor == 'CURSOR' else self.pivot)
        if self.array:
            request['array'] = dict(count=self.copies, stepPosition=list(self.step),
                                    stepRotation=list(map(math.degrees, self.turn)))
        try:
            result = command(request)
        except (ValueError, RuntimeError, KeyError, TypeError) as exc:
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}
        text = f"新增 {len(result.get('created', []))} 件" if self.array else f"改动 {result['count']} 件"
        if hasattr(context.scene, 'qx'):
            context.scene.qx.status = text
        self.report({'INFO'}, text)
        return {'FINISHED'}

