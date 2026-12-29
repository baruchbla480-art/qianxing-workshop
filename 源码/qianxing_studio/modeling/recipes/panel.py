"""同一个造型页上的动态控件，提交 qx.execute，保留同一套提案和冲突处理。"""
import json
import bpy
from bpy.props import (StringProperty, FloatProperty, FloatVectorProperty, BoolProperty, EnumProperty,
                       IntProperty, PointerProperty)
from ...project import colors, live
from . import controls
from .generate import find_root


class QX_RecipeSettings(bpy.types.PropertyGroup):
    recipe_path: StringProperty(name='配方文件', subtype='FILE_PATH')
    preset_path: StringProperty(name='参数组文件', subtype='FILE_PATH')
    preset_name: StringProperty(name='组名')
    show_parts: BoolProperty(name='部位名称')
    show_surfaces: BoolProperty(name='安装面和台面')
    show_limits: BoolProperty(name='可用空间和件数')
    space: FloatVectorProperty(name='长宽高', size=3, min=.000001, default=(3., 3., 3.),
                                subtype='XYZ', unit='LENGTH', precision=4)
    budget: IntProperty(name='件数上限', min=0, default=1000)
    normal: FloatVectorProperty(name='面朝向', size=3, subtype='XYZ', default=(0., 0., 1.))
    offset: FloatVectorProperty(name='台面偏移', size=2, unit='LENGTH', precision=4)
    show_pivots: BoolProperty(name='按子件外框放轴')
    pivot: FloatVectorProperty(name='外框比例', size=3, min=0., max=1., default=(0., .5, .5), precision=3)
    time: FloatProperty(name='取第几秒', min=0., precision=3)


# Blender 枚举保存字符串地址，缓存活动对话框可能引用的选项，注销时释放。
_choices = {}


def _items(op, context):
    if op.spec not in _choices:
        data = json.loads(op.spec or '{}')
        _choices[op.spec] = [(str(i), text, text, i) for i, text in enumerate(data.get('options', []))]
    return _choices[op.spec]


class QX_OT_recipe_field(bpy.types.Operator):
    bl_idname = 'qx.recipe_field'
    bl_label = '调整配方'
    bl_options = {'INTERNAL'}
    spec: StringProperty(options={'SKIP_SAVE'})
    target: StringProperty(options={'SKIP_SAVE'})
    revision: IntProperty(options={'SKIP_SAVE'})
    number: FloatProperty(precision=6)
    count: IntProperty()
    toggle: BoolProperty()
    choice: EnumProperty(items=_items)
    text: StringProperty()
    color: FloatVectorProperty(size=3, subtype='COLOR', min=0., max=1.)
    vector1: FloatVectorProperty(size=1, precision=6)
    vector2: FloatVectorProperty(size=2, precision=6)
    vector3: FloatVectorProperty(size=3, precision=6)
    vector4: FloatVectorProperty(size=4, precision=6)
    pose: FloatProperty(subtype='FACTOR', min=0., max=1., precision=3)

    def invoke(self, context, event):
        field = json.loads(self.spec)
        kind, value = field['kind'], field['value']
        if kind == 'toggle':
            value = bool(value)
        elif kind == 'choice':
            value = str(int(value))
        elif kind == 'count':
            value = int(value)
        elif kind == 'color':
            value = colors.rgba(value)[:3]
        elif kind == 'vector':
            kind += str(len(value))
        setattr(self, kind, value)
        return context.window_manager.invoke_props_dialog(self, width=350)

    def draw(self, context):
        field = json.loads(self.spec)
        kind = field['kind']
        if kind == 'vector':
            prop = kind + str(len(field['value']))
            for index, spec in enumerate(field['specs']):
                self.layout.prop(self, prop, index=index, text=spec['label'])
                self.layout.label(text=_hint(spec))
        else:
            self.layout.prop(self, kind, text=field['label'])
            if kind in ('number', 'count'):
                self.layout.label(text=_hint(field))

    def execute(self, context):
        field = json.loads(self.spec)
        kind, key = field['kind'], field['id']
        request = dict(cmd='adjust_recipe', id=self.target, revision=self.revision)
        if kind == 'vector':
            raw = list(getattr(self, kind + str(len(field['value']))))
            value = [_number(v, s) for v, s in zip(raw, field['specs'])]
        elif kind == 'choice':
            value = int(self.choice)
        elif kind == 'number':
            value = _number(self.number, field)
        elif kind == 'color':
            request['colors'] = {key.split('.', 1)[1]: colors.hex_color(self.color)}
        elif kind == 'text':
            request['labels'] = {key.split('.', 1)[1]: self.text}
        elif kind == 'pose':
            values = field['current']
            if not isinstance(values, dict):
                values = {'*': values}
            request['pose'] = {**values, key: float(self.pose)}
        else:
            value = getattr(self, kind)
        if kind not in ('color', 'text', 'pose'):
            request['params'] = {key: value}
        return bpy.ops.qx.execute(payload=json.dumps(request, ensure_ascii=False))


def _number(value, field):
    # Blender 控件是 float32。原版按 double 守边界，按点中的步长还原小数，避免 0.2 变成 0.200000003。
    lo, step = field['min'], field['step']
    candidates = [lo, field['max'], field['default'], lo + step * round((value - lo) / step)]
    for candidate in candidates:
        if abs(value - candidate) <= max(abs(candidate) * 1.e-7, 1.e-12):
            return float(f'{candidate:.15g}')
    return float(f'{value:.8g}')


def _hint(spec):
    return f"{spec['min']:g} 至 {spec['max']:g} {controls.UNITS[spec['unit']]}，步长 {spec['step']:g}"


def _field(row, root, doc, field, value):
    kind = field['kind']
    if kind == 'choice':
        display = field['options'][int(value)]
    elif kind == 'toggle':
        display = '开' if value else '关'
    elif kind == 'vector':
        display = '，'.join(f'{x:.6g}' for x in value)
    elif kind == 'pose':
        display = f'{value:.1%}'
    elif kind in ('text', 'color'):
        display = value
    else:
        display = f"{value:.8g} {controls.UNITS[field['unit']]}"
    op = row.operator('qx.recipe_field', text=field['label'] + ' · ' + display)
    op.target = root.uid
    op.revision = doc.revision
    op.spec = json.dumps(dict(field, value=value), ensure_ascii=False)


def draw(layout, context, button):
    header, body = layout.panel('QX_PARAMETER_RECIPE', default_closed=True)
    header.label(text='参数配方与开合', icon='NODETREE')
    if body is None:
        return
    p = context.scene.qx_recipe
    cursor = list(context.scene.cursor.location)
    body.prop(p, 'recipe_path')
    line = body.row(align=True)
    path = bpy.path.abspath(p.recipe_path) if p.recipe_path else ''
    button(line, '检查文件', dict(cmd='check_recipe', path=path), 'CHECKMARK')
    button(line, '游标处搭建', dict(cmd='make_recipe', path=path, position=cursor, mount=True), 'ADD')
    try:
        doc = live.read(context.scene)
    except ValueError:
        body.label(text='请先核对稿件')
        return
    for key, d in doc.definitions.items():
        if d.get('qx_recipe'):
            button(body, '再搭一份 · ' + d['recipe']['name'],
                   dict(cmd='make_recipe', definition=key, position=cursor, mount=True), 'DUPLICATE')
    active = context.active_object
    try:
        root = find_root(doc, active.get('qx_id') if active else None)
    except ValueError:
        body.label(text='选中配方里的任意一件即可调参数')
        return
    key = root.params['definition']
    d = doc.definitions.get(key)
    if not d:
        body.label(text='配方定义已丢失')
        return
    rid = root.uid
    values = root.params['assembly_values']
    info = root.params['qx_recipe_info']
    ev = info['evaluation']
    body.label(text=f"{root.name} · {len(ev['shapes'])} 件 · {len(ev['lights'])} 盏灯")
    if info['meshes']:
        body.label(text=f"{info['meshes']} 件需转为千星件", icon='INFO')
    body.prop(p, 'show_parts')
    for field in controls.widgets(d):
        k, kind = field['id'], field['kind']
        if kind == 'text':
            if not p.show_parts:
                continue
            value = values.get('@labels', {}).get(k.split('.', 1)[1], field['default'])
        elif kind == 'color':
            value = values.get('@colors', {}).get(k.split('.', 1)[1], field['default'])
        elif kind == 'vector':
            value = [values[c] for c in field['bind']]
        else:
            value = values[k]
        row = body.row(align=True)
        _field(row, root, doc, field, value)
        if kind in ('number', 'count'):
            for sign in (-1, 1):
                step = float(f"{value + sign * field['step']:.15g}")
                button(row, '', dict(cmd='adjust_recipe', id=rid, params={k: step}), 'ADD' if sign > 0 else 'REMOVE')
    if ev['motions']:
        line = body.row(align=True)
        for text, ratio in (('合上', 0.), ('半开', .5), ('全开', 1.)):
            button(line, text, dict(cmd='pose_recipe', id=rid, pose=ratio))
        line = body.row(align=True)
        line.prop(p, 'time')
        button(line, '摆到这一刻', dict(cmd='pose_recipe', id=rid, time=float(p.time)))
        body.prop(p, 'show_pivots')
        if p.show_pivots:
            body.label(text='配方 XYZ 轴，从最小到最大')
            body.prop(p, 'pivot')
        current = values.get('@pose', 0.)
        for m in ev['motions']:
            key = m['id']
            value = current.get(key, current.get(m['partId'], current.get('*', 0.))) if isinstance(current, dict) else current
            if '@time' in values and m['amount'] != 0:
                value = (info['pivots'][key]['amount'] / m['amount']) % 1 if m['kind'] == 'spin' else (
                    info['pivots'][key]['amount'] / m['amount'])
            line = body.row(align=True)
            _field(line, root, doc, dict(id=key, kind='pose', label=key, current=current), value)
            if p.show_pivots and m['kind'] != 'slide':
                button(line, '放轴', dict(cmd='adjust_recipe', id=rid, pivots={key: list(p.pivot)}))
        if p.show_pivots:
            button(body, '恢复原轴', dict(cmd='adjust_recipe', id=rid, pivots=None))
    body.prop(p, 'show_surfaces')
    if p.show_surfaces:
        body.prop(p, 'normal')
        button(body, '安装面贴到游标', dict(cmd='mount_recipe', id=rid, position=cursor, normal=list(p.normal)))
        body.prop(p, 'offset')
        items = []
        for ob in context.selected_objects:
            uid = ob.get('qx_id')
            if not uid or uid not in doc.parts:
                continue
            try:
                if find_root(doc, uid).uid == rid:
                    continue
            except ValueError:
                pass
            items.append(uid)
        if len(items) != 1:
            body.label(text='另选一件摆件，最后选中配方')
        for port, surface in root.anchors.items():
            if surface.get('recipe_surface') and not surface.get('mounting'):
                line = body.row()
                line.enabled = len(items) == 1
                button(line, '落在 ' + surface['label'], dict(cmd='place_on_surface', id=rid,
                       item=items[0] if items else None, surface=port, offset=list(p.offset)))
    body.prop(p, 'show_limits')
    if p.show_limits:
        body.prop(p, 'space')
        body.prop(p, 'budget')
        row = body.row(align=True)
        button(row, '设置范围', dict(cmd='adjust_recipe', id=rid, space=list(p.space), budget=p.budget))
        button(row, '解除范围', dict(cmd='adjust_recipe', id=rid, space=None, budget=None))
        button(body, '试算可调上限', dict(cmd='recipe_limit', id=rid, space=list(p.space), budget=p.budget))
    line = body.row(align=True)
    button(line, '核对配方', dict(cmd='check_recipe', id=rid), 'CHECKMARK')
    button(line, '另存配方', dict(cmd='write_recipe', id=rid, path=path), 'FILE_TICK')
    body.prop(p, 'preset_name')
    button(body, '存下这套参数', dict(cmd='preset_recipe', id=rid, name=p.preset_name, action='save'), 'ADD')
    for label in d.get('presets', {}):
        row = body.row(align=True)
        button(row, label, dict(cmd='preset_recipe', id=rid, name=label, action='load'))
        button(row, '', dict(cmd='preset_recipe', id=rid, name=label, action='remove'), 'X')
    body.prop(p, 'preset_path')
    row = body.row(align=True)
    for action, text in [('read', '读入参数组'), ('write', '写出参数组')]:
        button(row, text, dict(cmd='preset_recipe', id=rid,
            path=bpy.path.abspath(p.preset_path) if p.preset_path else '', action=action))


def register():
    bpy.utils.register_class(QX_RecipeSettings)
    bpy.utils.register_class(QX_OT_recipe_field)
    bpy.types.Scene.qx_recipe = PointerProperty(type=QX_RecipeSettings)


def unregister():
    controls.WORKER.close()
    del bpy.types.Scene.qx_recipe
    bpy.utils.unregister_class(QX_OT_recipe_field)
    bpy.utils.unregister_class(QX_RecipeSettings)
    _choices.clear()
