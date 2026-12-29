"""Opt in to whole-group selection in the current view layer. No preference or saved scene changes."""

import bpy
from bpy.app.handlers import persistent

from ... import command
from ...project import live
from ..appearance import strict_bool
from .ownership import ROOTS, Hierarchy

_layer = None
_exempt = None
_last_active = None
_witness = None


def _key(context):
    if not context.scene or not context.view_layer:
        return None
    return context.scene.as_pointer(), context.view_layer.as_pointer()


def enabled(context):
    return _layer is not None and _layer == _key(context)


def _selection(context):
    active = context.view_layer.objects.active
    items = frozenset(obj.get('qx_id') for obj in context.selected_objects)
    return active.get('qx_id') if active else None, items


def explicit(context):
    """An explicit selection such as 'select the root' always wins over the automatic mode."""
    global _exempt
    if enabled(context):
        _exempt = _selection(context)


def selectable(ob, layer):
    return (ob.name in layer.objects and ob.visible_get(view_layer=layer) and
            not ob.hide_select and not ob.hide_get(view_layer=layer))


def _extend():
    """Run after the active-object notification. Do not change selection inside an RNA callback."""
    global _exempt
    context = bpy.context
    if not enabled(context) or context.mode != 'OBJECT':
        return None
    key, selected = _selection(context)
    skip, _exempt = _exempt, None
    if not key or key not in selected or None in selected or (key, selected) == skip:
        return None
    scene = context.scene
    obs = dict(scene.get(live.LINKS, {}))
    if obs.get(key) != context.view_layer.objects.active or selected - obs.keys():
        return None
    try:
        h = Hierarchy(live.read(scene), obs)
        if key not in h.parts or h.parts[key].kind not in ROOTS:
            return None
        owner = h.owner(key)
        if owner == key and not h.children[owner]:
            return None
        visible = [uid for uid in h.descendants(owner, include_self=True)
                   if uid not in selected and selectable(obs[uid], context.view_layer)]
        if visible:
            ids = sorted(selected - {key}) + visible + [key]
            command(dict(cmd='select', ids=ids), actor='user')
    except (ValueError, RuntimeError, ReferenceError, KeyError, AttributeError) as exc:
        if hasattr(scene, 'qx'):
            scene.qx.status = f"整组选取已暂停。{exc}"
        reset()
    return None


def _follow():
    """C-side View3D selection does not always send RNA messages. Poll two pointers only."""
    global _last_active, _witness
    context = bpy.context
    if not enabled(context):
        _last_active = _witness = None
        return .12
    if context.mode != 'OBJECT':
        return .12
    active = context.view_layer.objects.active
    if not active or not active.select_get():
        _last_active = _witness = None
        return .08
    key = active.as_pointer()
    if key == _last_active:
        if _witness is None:
            return .08
        try:
            if _witness.select_get():
                return .08
        except ReferenceError:
            pass
    _last_active = key
    _extend()
    _witness = next((ob for ob in context.selected_objects if ob != active), None)
    return .08 if enabled(context) else None


@persistent
def reset(*_args):
    global _layer, _exempt, _last_active, _witness
    if bpy.app.timers.is_registered(_follow):
        bpy.app.timers.unregister(_follow)
    _layer = _exempt = _last_active = _witness = None


def register():
    if reset not in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.append(reset)


def unregister():
    reset()
    if reset in bpy.app.handlers.load_pre:
        bpy.app.handlers.load_pre.remove(reset)


def set_mode(context, request):
    global _layer
    requested = strict_bool(request.get('enabled', not enabled(context)), '点选整组')
    reset()
    if requested:
        _layer = _key(context)
        bpy.app.timers.register(_follow, first_interval=.04)
        register()
    return dict(enabled=enabled(context))

