"""导出回编页中的旧稿、朝向与文件差别。GPL-3.0。"""
import json
import time

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, PointerProperty, StringProperty

from ... import command
from . import pose
from .difference import LABELS


_AXES = [('+Z', '前 +Z', '游戏 +Z 对应 Blender +Y'), ('+X', '右 +X', '游戏和 Blender 都是 +X'),
         ('-Z', '后 −Z', '游戏 −Z 对应 Blender −Y'), ('-X', '左 −X', '游戏和 Blender 都是 −X')]
_MODES = {'classic': '经典', 'overlimit': '超限', 'unknown': '无法确定'}
_WAITING = {}
_UI_TOKENS = {}


def _parameters(settings):
    req = dict(cmd='model_preview', current=settings.facing, scope=settings.scope, pivot=settings.pivot,
               factor=settings.factor, show=settings.show_preview)
    if settings.custom:
        if settings.facing == 'AUTO':
            del req['current']
        req['rotation'] = list(settings.degrees)
    else:
        req['target'] = settings.target
    return req


def _redraw():
    for window in bpy.context.window_manager.windows:
        if window.screen:
            for area in window.screen.areas:
                if area.type == 'VIEW_3D':
                    area.tag_redraw()


def _preview(context):
    sc = context.scene
    key = sc.as_pointer()
    _WAITING.pop(key, None)
    _UI_TOKENS.pop(key, None)
    opts = sc.qx_file_tools
    opts.allow_oversize = False
    report = command(_parameters(opts))
    _UI_TOKENS[key] = report['token']
    opts.page = 0
    sc.qx.status = f"预览涉及 {report['count']} 件，原稿未动"
    if report['unshown']:
        sc.qx.status += f"，{len(report['unshown'])} 件没显示"
    _redraw()
    return report


def _tick():
    context = bpy.context
    sc = getattr(context, 'scene', None)
    if sc is None or not hasattr(sc, 'qx_file_tools'):
        _WAITING.clear()
        return None
    key = sc.as_pointer()
    due = _WAITING.pop(key, None)
    _WAITING.clear()
    if due is None or key not in _UI_TOKENS:
        return None
    delta = due - time.monotonic()
    if delta > .001:
        _WAITING[key] = due
        return delta
    if (pose.current() or {}).get('token') != _UI_TOKENS[key]:
        _UI_TOKENS.pop(key, None)
        return None
    try:
        _preview(context)
    except Exception as exc:
        sc.qx.status = str(exc)
        _redraw()
    return None


def _changed(self, context):
    # Slider updates can run during RNA evaluation. Read geometry later, once per drag.
    if not context or not context.scene:
        return
    key = context.scene.as_pointer()
    if key in _UI_TOKENS:
        _WAITING[key] = time.monotonic() + .25
        if not bpy.app.timers.is_registered(_tick):
            bpy.app.timers.register(_tick, first_interval=.25)


def _get_percent(self):
    return self.factor * 100.


def _set_percent(self, value):
    self.factor = value / 100.


class QX_FileTools(bpy.types.PropertyGroup):
    expand_motion: BoolProperty(name='整体转向和缩放', default=False)
    expand_files: BoolProperty(name='核对两份文件、另存模式', default=False)
    scope: EnumProperty(items=[('ALL', '整稿', '包括原稿中的灯和隐藏件，独立相机和天色保持不动'),
                               ('SOURCE', '活动件所属文件', '调整压缩包中的一份稿件'),
                               ('SELECTED', '选中组合', '包括所选零件的整组和全部子件')],
                        name='一起改', update=_changed)
    pivot: EnumProperty(items=[('BASE', '底面中心', '实际模型最低处'), ('CENTER', '整体中心', '实际网格范围中心'),
                               ('ORIGIN', '原点', '场景原点'), ('CURSOR', '游标', '三维游标'),
                               ('ACTIVE', '活动件', '当前活动零件的支点')], name='绕哪里', update=_changed)
    facing: EnumProperty(name='现在', items=_AXES + [('AUTO', '认骨架', '用骨架左右关节判断正面')], update=_changed)
    target: EnumProperty(name='转到', items=_AXES, update=_changed)
    custom: BoolProperty(name='自定转角', default=False, update=_changed)
    degrees: FloatVectorProperty(name='游戏轴角度', default=(0., 0., 0.), size=3, subtype='XYZ',
                                 precision=1, step=1500, update=_changed)
    factor: FloatProperty(name='倍率', default=1., min=.0001, soft_max=4, step=10, precision=4, update=_changed)
    percent: FloatProperty(name='百分比', min=.01, soft_max=400., subtype='PERCENTAGE', precision=2,
                           get=_get_percent, set=_set_percent)
    show_preview: BoolProperty(name='叠在原稿上看', default=True, update=_changed)
    allow_oversize: BoolProperty(name='保留超限草稿', default=False, options={'SKIP_SAVE'})
    page: IntProperty(name='超限清单页', min=0, default=0, options={'SKIP_SAVE'})
    before: StringProperty(name='原文件', subtype='FILE_PATH', default='')
    after: StringProperty(name='对照文件', subtype='FILE_PATH', default='')
    description: StringProperty(name='对比摘要', default='', options={'SKIP_SAVE'})
    details: StringProperty(name='报告名', default='', options={'SKIP_SAVE'})


_FIELDS = {
    'transform': '局部', 'world_transform': '实际', 'position': '位置', 'rotation': '旋转', 'scale': '倍率',
    'name': '名称', 'template_id': '模板号', 'template_reference': '模板引用', 'owner_id': '所属根件',
    'appearance': '外观', 'color_rgb': '颜色', 'color_argb': '带强度的颜色', 'color_strength': '染色强度',
    'collision': '碰撞', 'climbable': '可攀爬', 'model_visible': '显示', 'blend_mode': '混色方式',
    'metallic': '金属度', 'smoothness': '平滑度', 'fill_material': '材质', 'is_static': '静态',
    'child_ids': '子件', 'dep_decoration_ids': '装饰依赖', 'graph_guid': '节点图',
    'graph_dependencies': '节点图依赖', 'light_ids': '灯号', 'star_intensity': '星光亮度',
    'hour': '时间', 'intensity': '亮度', 'color': '颜色', 'radius': '范围', 'angle': '张角',
    'out_of_range_display_mode': '远处显示', 'enable_out_of_range_run': '远处运行',
    'asset_mode': '模式', 'game_version': '游戏版本', 'raw_source_name': '源文件标记',
}


def _value(field, value):
    if value is None:
        return '无'
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, int) and field in ('appearance.color_rgb', 'color'):
        return f'#{value:06X}'
    if field == 'asset_mode':
        return _MODES.get(value, str(value))
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def _report_text(result):
    lines = ['千星逐件对照 · 位置和倍率用游戏 XYZ，距离用毫米，转角用度', *result['paths']]
    for key, title in (('before', '原文件'), ('after', '对照文件')):
        info = result[key]
        lines += [f"{title} · {info['file_size']} 字节 · {info['sha256']}"]
        lines.extend(f"  核对异常 · {s}" for s in info['checks']['errors'])
    lines += [f"原始字节相同 · {'是' if result['identical_bytes'] else '否'}",
              f"顶层字段有变化 · {result['changed_top_fields']}",
              f"条目顺序有变化 · {'是' if result['top_order_changed'] else '否'}",
              f"核对一致 {result['unchanged']} 项，无法唯一配对 {len(result['ambiguous'])} 项",
              '原模型没查，没在游戏里看过。', '']
    for item in result['metadata']:
        key = item['field']
        lines.append(f"{_FIELDS.get(key,key)} · {_value(key,item['before'])} → {_value(key,item['after'])}")
    for key, label in (('removed', '移除或未配对'), ('added', '新增或未配对')):
        for entry in result[key]:
            lines.append(f"{label} · {LABELS[entry['group']]} {entry['name']}（{entry['id']}）")
    for item in result['ambiguous']:
        lines.append(f"同名难确定 · {item['before']['name']}（{item['before']['id']}）　候选 {item['candidates']}")
    for item in result['changed']:
        src = item['before']
        lines.append(f"变更 · {LABELS[item['group']]} {src['name']}（{src['id']}）")
        for change in item['fields']:
            field = change['field']
            display = ' · '.join(_FIELDS.get(s, s) for s in field.split('.'))
            extra = ''
            if 'distance_mm' in change:
                extra = f"　偏移 {change['distance_mm']:.6g} 毫米"
            if 'angle_deg' in change:
                extra = f"　转过 {change['angle_deg']:.6g}°"
            lines.append(f"    {display}　{_value(field, change['before'])} → {_value(field, change['after'])}{extra}")
    for item in result['reordered']:
        lines.append(f"顺序变化 · {item['before']['name']}（{item['before']['id']}）"
                     f"　第 {item['from_index']} 条 → 第 {item['to_index']} 条")
    for item in result['renumbered']:
        lines.append(f"重新编号 · {item['before']['name']}　{item['before']['id']} → {item['after']['id']}")
    for item in result['raw_changes_without_decoded_delta']:
        lines.append(f"字节有变化，其他已解字段相同 · {item['before']['name']}（{item['before']['id']}）")
    return '\n'.join(lines) + '\n'


def _clicked(context, action, value):
    sc = context.scene
    f = sc.qx_file_tools
    key = sc.as_pointer()
    if action == 'PREVIEW':
        _preview(context)
        return sc.qx.status
    if action in ('QUICK', 'FACTOR'):
        if action == 'QUICK':
            f.custom = True
            f.degrees = (0., value, 0.)
        else:
            f.factor = value
        _preview(context)
        return sc.qx.status
    if action in ('APPLY', 'CANCEL'):
        if action == 'APPLY' and key in _WAITING:
            _preview(context)
            return '已按新数值更新预览，请看过再应用'
        token = (pose.current() or {}).get('token')
        if not token:
            raise ValueError('请先预览整稿')
        if action == 'APPLY':
            res = command(dict(cmd='model_commit', token=token, allow_oversize=f.allow_oversize))
            message = f"已一起调整 {res['count']} 件" if res['count'] else '尺寸和方向不变'
        else:
            command(dict(cmd='model_cancel', token=token))
            message = '已关闭预览，原稿未动'
        _UI_TOKENS.pop(key, None)
        _WAITING.pop(key, None)
        return message
    if action == 'REPACK':
        res = command(dict(cmd='gia_repack_source'))
        sc.qx.path = res['path']
        return f"已回编 {res['count']} 件到新文件"
    if action == 'USE_PATH':
        f.before = sc.qx.path
        return '已选用上方千星文件'
    before = bpy.path.abspath(f.before)
    if action == 'DIFF':
        result = command(dict(cmd='gia_diff', before=before, after=bpy.path.abspath(f.after)))
        text = bpy.data.texts.new('千星逐件对照.txt')
        text.write(_report_text(result))
        text.use_fake_user = True
        n = sum(len(result[k]['checks']['errors']) for k in ('before', 'after'))
        brief = (f"改动 {len(result['changed'])}　增 {len(result['added'])}　减 {len(result['removed'])}　"
                 f"重编号 {len(result['renumbered'])}")
        if result['reordered']:
            brief += f"　调序 {len(result['reordered'])}"
        if result['raw_changes_without_decoded_delta']:
            brief += f"　其他字节不同 {len(result['raw_changes_without_decoded_delta'])}"
        if not result['identical_bytes'] and not any(result[k] for k in
                ('changed', 'added', 'removed', 'renumbered', 'reordered', 'raw_changes_without_decoded_delta')):
            brief = f"仅文件字段变化 {result['changed_top_fields']}"
        if n:
            brief += f'　异常 {n}'
        if result['ambiguous']:
            brief += f"　待认 {len(result['ambiguous'])}"
        f.description = brief
        f.details = text.name
        return brief
    if action not in ('MODE', 'CLASSIC', 'OVERLIMIT'):
        raise ValueError('请先选文件操作')
    req = dict(cmd='gia_mode', path=before)
    if action != 'MODE':
        req['target'] = action.lower()
    result = command(req)
    if 'path' in result:
        f.after = result['path']
        return f"已另存{_MODES[result['target']]}副本到对照文件"
    return f"原文件模式 · {_MODES[result['mode']]}"


class QX_OT_file_tools(bpy.types.Operator):
    bl_idname = 'qx.file_tools'
    bl_label = '工坊旧稿工具'
    bl_options = {'REGISTER', 'UNDO'}
    action: StringProperty(options={'SKIP_SAVE'})
    value: FloatProperty(options={'SKIP_SAVE'})

    def execute(self, context):
        try:
            message = _clicked(context, self.action, self.value)
            context.scene.qx.status = message
            self.report({'INFO'}, message)
            return {'FINISHED'}
        except Exception as exc:
            context.scene.qx.status = str(exc)
            self.report({'ERROR'}, str(exc))
            return {'CANCELLED'}


def _button(layout, title, action, value=0., icon='NONE'):
    op = layout.operator('qx.file_tools', text=title, icon=icon)
    op.action, op.value = action, value


def _dims(value):
    if value is None:
        return '没量到'
    return ' × '.join(f'{v:.3f}' for v in value) + ' 米'


def draw(layout, context):
    f = context.scene.qx_file_tools
    def fold(field):
        opened = getattr(f, field)
        layout.prop(f, field, icon='TRIA_DOWN' if opened else 'TRIA_RIGHT', emboss=False)
        return opened
    if fold('expand_motion'):
        box = layout.box()
        box.prop(f, 'scope')
        box.prop(f, 'pivot')
        box.label(text='游戏 Y 朝上，Z 对应 Blender Y', icon='ORIENTATION_GLOBAL')
        box.prop(f, 'custom')
        if not f.custom:
            row = box.row(align=True)
            row.prop(f, 'facing')
            row.prop(f, 'target')
        else:
            box.prop(f, 'degrees', text='转角 °')
        row = box.row(align=True)
        for turn in (-90, 90, 180):
            _button(row, f'{turn:+d}°', 'QUICK', turn)
        row = box.row(align=True)
        row.prop(f, 'factor')
        row.prop(f, 'percent',text='')
        row = box.row(align=True)
        for scale in (.25, .5, 1., 2.):
            _button(row, f'{scale:g}×', 'FACTOR', scale)
        box.prop(f, 'show_preview')
        _button(box, '预览方向和大小', 'PREVIEW', icon='HIDE_OFF')
        plan = pose.current()
        if plan:
            box.label(text=f"{plan['count']} 件 · {plan['current']} → {plan['target'] or '垂直'}")
            if plan['owner'] != 'user':
                box.label(text='当前显示 AI 的预览。应用会采用下列参数。', icon='INFO')
            box.label(text='转角 °　' + ' / '.join(f"{v:g}" for v in plan['rotation']))
            box.label(text=f"倍率 {plan['factor']:.4g}×（{plan['percent']:.4g}%）")
            if plan['unshown']:
                box.label(text=f"{len(plan['unshown'])} 件无法叠加显示", icon='INFO')
            if plan['preserved_graphs']:
                box.label(text=f"保留 {plan['preserved_graphs']} 张节点图，只改摆放")
            if plan['detected']['axis']:
                box.label(text='骨架正面约为 ' + plan['detected']['axis'])
            box.label(text='原来　' + _dims(plan['before_size']))
            box.label(text='调整　' + _dims(plan['after_size']))
            if plan['unmeasured']:
                box.label(text=f"{len(plan['unmeasured'])} 件缺原模型，外形没量", icon='INFO')
            worst = plan['largest']
            if worst:
                box.label(text=f"最大件 · {worst['name']}")
                box.label(text=f"原来 {max(worst['before']):.3f}×　调整后 {worst['world_max']:.3f}×")
            blocked = plan['offenders']
            if blocked:
                err = box.box()
                err.alert = True
                err.label(text=f"{len(blocked)} 件有轴超过 50 倍", icon='ERROR')
                at = min(f.page, (len(blocked)-1)//12) * 12
                for item in blocked[at:at+12]:
                    suffix = f"（{item['guid']}）" if item['guid'] is not None else ''
                    err.label(text=item['name'] + suffix)
                    if item['axes']:
                        err.label(text=f"世界 {'/'.join(item['axes'])} · {item['world_max']:.4f}×")
                    if item['local'] is not None and item['export_axes']:
                        err.label(text=f"局部 {'/'.join(item['export_axes'])} · {max(item['local']):.4f}×")
                if len(blocked) > 12:
                    err.prop(f, 'page', text=f"清单页（0–{(len(blocked)-1)//12}）")
                box.label(text='回编前请调小，或另用新分组切分')
                box.prop(f, 'allow_oversize')
            row = box.row(align=True)
            _button(row, '取消', 'CANCEL')
            sub = row.row()
            sub.enabled = not blocked or f.allow_oversize
            _button(sub, '应用这一步', 'APPLY', icon='CHECKMARK')
    if fold('expand_files'):
        box = layout.box()
        _button(box, '回编活动件所属的整份旧稿', 'REPACK', icon='EXPORT')
        box.prop(f, 'before')
        if context.scene.qx.path:
            _button(box, '以上方文件为原文件', 'USE_PATH')
        row = box.row(align=True)
        _button(row, '认模式', 'MODE')
        _button(row, '另存经典', 'CLASSIC')
        _button(row, '另存超限', 'OVERLIMIT')
        box.prop(f, 'after')
        _button(box, '逐件比较两份千星文件', 'DIFF', icon='VIEWZOOM')
        if f.details and f.details in bpy.data.texts:
            box.label(text=f.description)
            box.label(text='文本编辑器 · ' + f.details, icon='TEXT')


_CLASSES = (QX_FileTools, QX_OT_file_tools)


@persistent
def _reset(_unused=None, *_args):
    if bpy.app.timers.is_registered(_tick):
        bpy.app.timers.unregister(_tick)
    _WAITING.clear()
    _UI_TOKENS.clear()
    if getattr(bpy.context, 'scene', None) is not None:
        pose.discard()
    pose.forget()


def register():
    if hasattr(bpy.types.Scene, 'qx_file_tools'):
        return
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.qx_file_tools = PointerProperty(type=QX_FileTools)
    for handlers in (bpy.app.handlers.load_pre, bpy.app.handlers.save_pre, bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre):
        if _reset not in handlers:
            handlers.append(_reset)


def unregister():
    if not hasattr(bpy.types.Scene, 'qx_file_tools'):
        return
    pose.discard()
    _reset()
    for handlers in (bpy.app.handlers.load_pre, bpy.app.handlers.save_pre, bpy.app.handlers.undo_pre, bpy.app.handlers.redo_pre):
        if _reset in handlers:
            handlers.remove(_reset)
    del bpy.types.Scene.qx_file_tools
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
