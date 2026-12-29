"""One planning pass per action. All edits go through the normal workbench batch.

GuillermoAM Toolkit prefab_setup.py / appearance.py 97402a1e49f1, Nahida
useEditorStore.ts / DecorationListSection.vue 59216889c06b and Interverse
gia-splitter.js 11f13de640d1, all GPL-3.0. Object identity and undo are
managed exclusively by project.live and project.transaction.
"""
from __future__ import annotations

import copy
import math

import bpy
import numpy as np
from mathutils import Euler, Matrix, Vector

from ... import command
from ...project import live
from ...project.proposals import replay, wrap
from ...project.schema import new_uid
from ...project.transaction import vec3
from ..appearance import strict_bool
from ..specs import MAX_DECORATIONS_PER_HOST
from . import selection, transforms
from .ownership import GroupSettings, Hierarchy, LEAVES, ROOTS, settings_for
from .prefabs import _placement, empty_base, output_matrix, output_settings, uniform_scale, world_matrices


TITLES = {
    'group': '建组', 'combine': '嵌套组合', 'ungroup': '解组', 'split_group': '拆出新组',
    'set_root': '换根', 'root_cursor': '空根移到游标', 'group_static': '分组动静态',
    'reparent': '换父件', 'attach': '挂到第一件', 'detach': '拆成独立件',
    'order_children': '调整子件顺序', 'rename_parts': '批量改名', 'copy_appearance': '复制外观',
    'group_copy': '复制组合', 'group_array': '组合阵列', 'group_mirror': '镜像组合',
    'output_transform': '输出变换', 'mesh_copy': '转网格副本', 'transform_nodes': '批量变换',
}
READS = {'group_selection', 'select_root', 'select_group', 'group_info', 'groups', 'output_preview', 'root_preview', 'export_prefabs'}
ALIASES = {
    'scene_transform': 'transform_nodes', 'create_prefab': 'group', 'group_create': 'group', 'change_root': 'set_root', 'edit_prefab': 'set_root',
    'move_children': 'reparent', 'rename_group_members': 'rename_parts', 'apply_appearance': 'copy_appearance',
    'move_decorations': 'order_children', 'order_group': 'order_children', 'duplicate_group': 'group_copy',
}


def handles(cmd):
    return cmd in TITLES or cmd in READS or cmd in ALIASES


def _selected(obs):
    active = bpy.context.view_layer.objects.active
    objects = list(bpy.context.selected_objects)
    if active in objects:
        objects.remove(active)
        objects.insert(0, active)
    return [obj.get('qx_id') for obj in objects if obj.get('qx_id') in obs]


def _label(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("请给物件起个名字")
    value = value.strip()
    if len(value.encode('utf8')) > 63 or '\x00' in value:
        raise ValueError(f"{value} 超过 Blender 名称长度，请将名称缩短到 63 字节以内")
    return value


def _angles(rot):
    return list(map(math.degrees, rot))


def _unique(name, taken, suffixes=None):
    value = _label(name)
    number = suffixes.get(name, 2) if suffixes is not None else 2
    while value in taken:
        suffix = f"_{number}"
        base = name
        while len((base + suffix).encode('utf8')) > 63:
            base = base[:-1]
        value = base + suffix
        number += 1
    taken.add(value)
    if suffixes is not None:
        suffixes[name] = number
    return value


def _choice(r, old, key, first, second):
    supplied = [v for v in (first, second) if v in r]
    if len(supplied) > 1 and r[first] == r[second]:
        raise ValueError(f"{first} 和 {second} 的取值矛盾")
    if first in r:
        return strict_bool(r[first], key)
    if second in r:
        return not strict_bool(r[second], key)
    return old


def _original(request):
    if 'preview_only' in request:
        return {k: v for k, v in request.items() if k != 'preview_only'}
    return request


class Plan:
    def __init__(self, doc, obs, request, actor):
        self.doc = doc
        self.obs = obs
        self.h = Hierarchy(doc, obs)
        self.r = request
        self.actor = actor
        self.cmd = ALIASES.get(request['cmd'], request['cmd'])
        self.graph = bpy.context.evaluated_depsgraph_get()
        self.ops = []
        self.result = {}
        self.taken = {ob.name for ob in bpy.data.objects}
        self.stamp = new_uid('hinge')
        self.created = []

    def primary(self):
        obj = bpy.context.view_layer.objects.active
        uid = self.r.get('id', self.r.get('owner', obj.get('qx_id') if obj else None))
        return self.h.part(uid).uid

    def _usable(self,p):
        if p.kind in ROOTS:return True
        if p.kind=='manual' and self.cmd in ('group_copy','group_array','group_mirror'):
            if p.source_meta.get('uncertain'):raise ValueError(f'{p.name} 需要先确认来源')
            return True
        return False

    def ids(self, field='ids'):
        values = self.r.get(field)
        if values is None and field == 'ids':
            values = [self.r['id']] if 'id' in self.r else _selected(self.obs)
        if not isinstance(values, (tuple, list)) or not values or any(not isinstance(k, str) for k in values):
            raise ValueError("请先选择要处理的零件")
        if len(values) != len(set(values)):
            raise ValueError("选择里有重复的零件")
        for uid in values:
            if not self._usable(self.h.part(uid)):
                raise ValueError(f"{self.h.part(uid).name} 不能当作千星原件挂接")
        return list(values)

    def controller(self):
        uid = self.primary()
        p = self.h.part(uid)
        if p.kind == 'group' or self.h.children[uid] and self.r.get('direct'):
            return uid
        return self.h.owner(uid)

    def checked(self, uid, *, structure=False, moving=False):
        p = self.h.part(uid)
        ob = self.obs[uid]
        if not self._usable(p):
            raise ValueError(f"{p.name} 不是可用的原件或组合")
        if ob.library or not ob.is_editable or len(ob.users_scene) != 1:
            raise ValueError(f"{p.name} 为外链或跨场景共用，请先建立独立副本")
        if ob.mode != 'OBJECT':
            raise ValueError(f"{p.name} 请先回到物体模式")
        if structure and p.is_locked('group'):
            raise ValueError(f"{p.name} 的组关系已锁定，整批未改")
        if moving:
            if any(not c.mute and c.influence for c in ob.constraints):
                raise ValueError(f"{p.name} 受约束控制，不能直接换父，请先保留求值后的独立副本")
            if ob.animation_data and (ob.animation_data.action or any(
                    d.data_path in ('location', 'rotation_euler', 'scale', 'rotation_quaternion')
                    for d in ob.animation_data.drivers)):
                raise ValueError(f"{p.name} 的变换仍由动作或驱动控制，不能保持各帧位置")
            if any(abs(v) < 1e-9 for v in ob.delta_scale):
                raise ValueError(f"{p.name} 的增量缩放为零，不能安全换父")
            world = ob.evaluated_get(self.graph).matrix_world
            _placement(ob, world, symmetric=True)
            reconstructed = Matrix.LocRotScale(Vector(p.location), Euler(p.rotation_euler, 'XYZ'), Vector(p.scale))
            if not np.allclose(world, reconstructed, rtol=2e-6, atol=2e-6):
                raise ValueError(f"{p.name} 的求值矩阵不能无损还原，请先解除剪切")
        return p

    def edit(self, uid, **kwargs):
        self.ops.append(dict(cmd='edit', id=uid, **kwargs))

    def _tag_subtree(self, uid, label):
        for k in self.h.descendants(uid, include_self=True):
            p = self.h.part(k)
            if p.kind in ROOTS and p.export_group != label:
                self.edit(k, group=label)

    def _set_parent(self, uid, parent, *, label, index):
        self.checked(uid, structure=True, moving=True)
        self.edit(uid, parent=parent, params={'child_order': index})
        self._tag_subtree(uid, label)

    def _scan_hosts(self, relocating, *, destination=None):
        moving = set()
        for uid in relocating:
            moving.update(self.h.descendants(uid, include_self=True))
        for key in {self.h.owner(uid) for uid in relocating}:
            if key in moving or (destination and key == self.h.owner(destination)):
                continue
            root = self.h.native_root(key)
            if root and root in moving:
                raise ValueError(f"{self.h.part(key).name} 的根也在选择中，请先换根再拆出它")

    def _parameters(self, members, config, *, nested=False):
        r = self.r
        chosen = ('OBJECT' if r['root_uid'] else 'EMPTY') if 'root_uid' in r else config.root_kind
        kind = str(r.get('root_kind', chosen)).upper()
        if kind not in ('EMPTY', 'OBJECT'):
            raise ValueError("请选择空根或组内原件")
        dynamic = _choice(r, config.dynamic, "动态", 'dynamic', 'is_static')
        anchor = str(r.get('anchor', config.anchor)).upper()
        offset = vec3(r.get('position', config.position), "根位置")
        if self.cmd == 'root_cursor' or anchor == 'CURSOR':
            kind, anchor, offset = 'EMPTY', 'CUSTOM', list(bpy.context.scene.cursor.location)
        if anchor not in ('BASE', 'CUSTOM'):
            raise ValueError("请选择底部正中、自定义位置或游标")
        root = r.get('root_uid', config.root_object.get('qx_id') if config.root_object else None)
        zoom = r.get('size', r.get('root_size', config.size))
        if type(zoom) in (int, float):
            zoom = (zoom,)*3
        size = vec3(zoom, "空根倍率")
        if kind == 'OBJECT':
            if root not in members:
                raise ValueError("只能选择本组内的一个原件作根")
            chosen = self.checked(root, structure=True)
            uniform_scale(chosen.scale, chosen.name)
            if self.obs[root].evaluated_get(self.graph).matrix_world.determinant() < 0:
                raise ValueError(f"{chosen.name} 作为实物根不能使用负缩放")
            position = chosen.location
            rotation = _angles(chosen.rotation_euler)
            scale = chosen.scale
        else:
            root = None
            uniform_scale(size, "空根")
            if nested and 'anchor' not in r and 'position' not in r and self.cmd == 'combine':
                anchor = 'CUSTOM'
                offset = np.mean([self.h.parts[k].location for k in self._direct_members], axis=0).tolist()
            position = list(empty_base(GroupSettings(anchor=anchor, position=tuple(offset)),
                                       [self.obs[k] for k in members], self.graph))
            previous = self.h.parts.get(config.owner_uid)
            prior_angle = (0., 0., 0.)
            if previous and previous.kind == 'group' and config.root_kind == 'EMPTY':
                prior_angle = _angles(previous.rotation_euler)
                if self.cmd == 'set_root' and 'anchor' not in r and 'position' not in r:
                    position = previous.location
            rotation = vec3(r.get('rotation', prior_angle), "空根旋转")
            scale = size
        return dict(position=position, rotation=rotation, scale=scale, is_static=not dynamic,
                    params=dict(qx_tree='ASSEMBLY' if nested else 'PREFAB', qx_root_kind=kind, qx_root_uid=root,
                                qx_root_size=size, qx_anchor=anchor, qx_anchor_position=offset))

    def create(self):
        r, h = self.r, self.h
        ids = self.ids()
        nested = self.cmd == 'combine'
        split = self.cmd == 'split_group'
        roots = list(h.selected_roots(ids))
        if not nested and not split:
            for uid in roots:
                p = self.checked(uid, structure=True, moving=True)
                if p.kind not in LEAVES or p.parent_uid or h.children[uid]:
                    raise ValueError(f"{p.name} 已在组中。要保留原组，请用“嵌套组合”")
        if not split and any(h.part(k).parent_uid for k in roots):
            raise ValueError("请选择完整的顶层组，或先把选中零件拆出")
        if split:
            parents = {h.part(k).parent_uid for k in roots}
            if None in parents or len(parents) != 1:
                raise ValueError("请选择同一个父件下的几个子件")
            prior = parents.pop()
            self.checked(prior, structure=True)
            self._scan_hosts(roots)
            default = h.part(prior).name
            nested = any(h.children[k] or h.part(k).kind == 'group' for k in roots)
        else:
            default = '组合' if nested else '元件'
        if nested and self.cmd == 'combine' and len(roots) < 2:
            raise ValueError("组合需要至少两件")
        if any(h.part(k).kind == 'group' for k in roots) and not nested:
            raise ValueError("建元件只接受散件，请用嵌套组合")
        members = []
        for uid in roots:
            h.validate_target(uid, None, new_level=True)
            members.extend(h.members(uid))
        if not members:
            raise ValueError("组合里没有实体")
        self._direct_members = roots
        name = _unique(_label(r.get('name', default)), self.taken)
        uid = r.get('new_id') or new_uid('grp')
        settings = GroupSettings(size=(1.,)*3 if nested else (.1,)*3)
        if split:
            original = self.h.part(prior)
            scale = tuple(original.scale) if (min(original.scale) > 0 and max(original.scale)-min(original.scale) <= 1e-6) else (.1,)*3
            settings = GroupSettings(size=scale, anchor='CUSTOM', position=tuple(original.location),
                                     dynamic=not original.is_static)
        args = self._parameters(members, settings, nested=nested)
        configs = [h.part(k).params.get('qx_output') for k in roots]
        if all(v == configs[0] for v in configs):
            if configs[0]:
                args['params']['qx_output'] = configs[0]
        elif any(configs):
            raise ValueError("各组输出变换不同，请先统一输出变换再组合")
        if split:
            previous = self.h.part(self.h.owner(prior)).params.get('qx_output')
            if previous:
                args['params']['qx_output'] = previous
        self.ops.append(dict(cmd='create', id=uid, kind='empty_host', name=name, group=name,
                             model_visible=False, collision=False, role='组合支点', **args))
        for index, item in enumerate(roots):
            self._set_parent(item, uid, label=name, index=index)
        self.created.append(uid)
        self.result.update(id=uid, owner=uid, root=args['params']['qx_root_uid'] or uid,
                           members=members, name=name)

    def root(self):
        uid = self.controller()
        h = self.h
        part = self.checked(uid, structure=True)
        members = h.members(uid)
        config = settings_for(self.obs[uid], h)
        if self.cmd == 'group_static':
            static = _choice(self.r, part.is_static, "静态", 'is_static', 'dynamic')
            self.edit(uid, is_static=static)
            self.result.update(id=uid, owner=uid, is_static=static)
            return
        if part.kind != 'group':
            # A physical parent must remain a visible object. Give the whole tree one invisible controller.
            self._direct_members = [uid]
            args = self._parameters(members, config)
            if args['params']['qx_root_uid'] == uid:
                self.edit(uid, is_static=args['is_static'], params=args['params'])
                self.result.update(id=uid, owner=uid, root=uid)
                return
            name = _unique(self.r.get('name') or part.name + '组', self.taken)
            new = new_uid('grp')
            if part.params.get('qx_output'):
                args['params']['qx_output'] = part.params['qx_output']
            h.validate_target(uid, None, new_level=True)
            self.ops.append(dict(cmd='create', id=new, kind='empty_host', name=name, group=name,
                                 model_visible=False, collision=False, role='组合支点', **args))
            self._set_parent(uid, new, label=name, index=0)
            self.created.append(new)
            self.result.update(id=new, owner=new, root=args['params']['qx_root_uid'] or new)
            return
        self.checked(uid, moving=True)
        args = self._parameters(members, config, nested=part.params.get('qx_tree') == 'ASSEMBLY')
        moved = (not live.same(part.location, args['position']) or
                 not live.same(part.scale, args['scale']) or
                 not live.same(_angles(part.rotation_euler), args['rotation']))
        if 'name' in self.r and self.r['name'] != part.name:
            title = _unique(self.r['name'], self.taken)
            args.update(name=title)
            self._tag_subtree(uid, title)
        self.edit(uid, **args)
        if moved:
            for k in h.direct(uid):
                self.checked(k, structure=True, moving=True)
                self.edit(k, params={'keep_world_stamp': self.stamp})
        self.result.update(id=uid, owner=uid, root=args['params']['qx_root_uid'] or uid,
                           position=args['position'], size=args['scale'])

    def ungroup(self):
        owner = self.controller()
        h, r = self.h, self.r
        p = self.checked(owner, structure=True)
        children = h.direct(owner)
        if not children:
            raise ValueError(f"{p.name} 没有可以拆开的子件")
        along = self.ids('member_ids') if r.get('member_ids') is not None else children
        if not set(along) <= set(children):
            raise ValueError("只可解开本组里的直接子件")
        all_moved = set(along) == set(children)
        if not all_moved:
            self._scan_hosts(along)
        parent = p.parent_uid
        if parent:
            self.checked(parent, structure=True)
        for i, uid in enumerate(along):
            label = h.part(parent).export_group if parent else h.part(uid).name
            self._set_parent(uid, parent, label=label, index=i + len(h.children[parent]) if parent else i)
            if not parent and p.params.get('qx_output'):
                self.edit(uid, params=dict(qx_output=p.params['qx_output']))
        if all_moved and p.kind == 'group':
            self.ops.append(dict(cmd='delete', id=owner))
        elif all_moved:
            self.edit(owner, params=dict(qx_tree=None, qx_root_kind=None, qx_root_uid=None))
        self.result.update(id=along[0], freed=along, removed=owner if all_moved and p.kind == 'group' else None)

    def reparent(self):
        h, r = self.h, self.r
        ids = self.ids()
        if self.cmd == 'attach':
            parent, ids = ids[0], ids[1:]
        else:
            if self.cmd != 'detach' and not ('parent' in r or 'to' in r):
                raise ValueError("请指定新父件，或明确调用拆为独立件")
            parent = None if self.cmd == 'detach' else r.get('parent', r.get('to'))
        if not ids:
            raise ValueError("请选中父件和至少一个子件")
        if parent is not None:
            destination = self.checked(parent, structure=True)
            uniform_scale(destination.scale, destination.name)
            if parent in ids:
                raise ValueError("不能将物件挂到自己下面")
        moving = [uid for uid in h.selected_roots(ids) if h.part(uid).parent_uid != parent]
        self._scan_hosts(moving, destination=parent)
        if parent is not None:
            current = len(h.members(h.owner(parent)))
            current -= int(h.native_root(h.owner(parent)) is not None)
            increment = sum(len(h.members(uid)) for uid in moving if h.owner(uid) != h.owner(parent))
            if current + increment > MAX_DECORATIONS_PER_HOST:
                raise ValueError(f"{destination.name} 将有 {current + increment} 件装饰，单组最多 999 件，请先拆组")
        for index, uid in enumerate(moving):
            h.validate_target(uid, parent)
            src = h.part(uid).parent_uid
            if src:
                self.checked(src, structure=True)
            label = h.part(h.owner(parent)).name if parent else h.part(uid).name
            self._set_parent(uid, parent, label=label, index=len(h.children[parent])+index if parent else 0)
            old_output = h.part(h.owner(uid)).params.get('qx_output')
            if not parent and old_output:
                self.edit(uid, params=dict(qx_output=old_output))
            if parent and old_output != h.part(h.owner(parent)).params.get('qx_output'):
                raise ValueError("两个组合的输出变换不同，请先统一后再挂接")
        if parent and moving and not destination.params.get('qx_tree'):
            self.edit(parent, params=dict(qx_tree='PARENT'))
        self.result.update(id=parent or ids[0], moved=moving, owner=parent)

    def reorder(self):
        h, r = self.h, self.r
        parent = r.get('parent')
        if 'indices' in r:
            parent = parent or self.controller()
            siblings = h.direct(parent)
            indices = r['indices']
            if (not isinstance(indices, (list, tuple)) or not indices or
                    any(type(i) is not int or i < 0 or i >= len(siblings) for i in indices)):
                raise ValueError("子件序号不在组内")
            ids = {siblings[i] for i in indices}
        else:
            ids = set(self.ids())
            parent = parent or h.part(next(iter(ids))).parent_uid
            siblings = h.direct(parent)
        if not parent or not ids <= set(siblings):
            raise ValueError("请只选择同一父件下的直接子件")
        self.checked(parent, structure=True)
        target = r.get('target_index', r.get('index', 0))
        if type(target) not in (float, int) or not math.isfinite(target):
            raise ValueError("目标序号必须是有限数值")
        picked = [k for k in siblings if k in ids]
        remaining = [k for k in siblings if k not in ids]
        start = max(0, min(math.floor(target), len(remaining)))
        order = remaining[:start] + picked + remaining[start:]
        if order != siblings:
            for i, uid in enumerate(order):
                self.checked(uid, structure=True)
                self.edit(uid, params={'child_order': i})
        self.result.update(id=parent, order=order, start=start, changed=order != siblings)

    def rename(self):
        name = _label(self.r.get('name'))
        ids = self.ids()
        start = self.r.get('start', 1)
        if type(start) is not int:
            raise ValueError("编号起点须为整数")
        names = {}
        for i, uid in enumerate(ids, start):
            p = self.checked(uid)
            label = name.replace('{i}', str(i)).replace('{old}', p.name)
            if len(ids) > 1 and '{i}' not in name and '{old}' not in name:
                label += '_' + str(i)
            if label != p.name:
                label = _unique(label, self.taken)
                self.edit(uid, name=label)
                if p.kind == 'group':
                    self._tag_subtree(uid, label)
            names[uid] = label
        self.result.update(names=names)

    def appearance(self):
        h = self.h
        uid = self.r.get('source') or self.primary()
        source = h.part(uid)
        if source.kind not in ROOTS:
            raise ValueError("请选择要取外观的原件")
        targets = list(dict.fromkeys(k for item in self.ids() for k in h.descendants(item, include_self=True)
                                     if k != uid and h.parts[k].kind in LEAVES))
        if not targets:
            raise ValueError("请同时选中要接收外观的物件")
        for k in targets:
            self.checked(k)
            self.edit(k, appearance=copy.deepcopy(source.appearance), collision=source.collision,
                      climbable=source.climbable)
        self.result.update(source=uid, targets=targets)


    def transform_nodes(self):
        h, r = self.h, self.r
        if r.get('sceneId', self.doc.project_uid) != self.doc.project_uid:
            raise ValueError("指定的场景与当前活稿不一致")
        if r['cmd'] == 'scene_transform' and type(r.get('revision')) is not int:
            raise ValueError("scene_transform 需要整数 revision")
        if 'revision' in r and type(r['revision']) is not int:
            raise ValueError("revision 需要整数")
        targets = r.get('nodeIds', r.get('ids', [r['id']] if 'id' in r else _selected(self.obs)))
        if (not isinstance(targets, list) or not 1 <= len(targets) <= 500 or
                any(not isinstance(k, str) or not k for k in targets)):
            raise ValueError("请选择 1 至 500 个目标件")
        unique = list(dict.fromkeys(targets))
        for k in unique:
            self.checked(k, moving=True)
        ids = list(h.selected_roots(unique))
        pivot, total, ground = transforms.parameters(r, [h.part(k) for k in unique])
        array = transforms.array_parameters(r)
        self.result.update(pivot=pivot.tolist(), targets=ids, sceneId=self.doc.project_uid, removedIds=[])
        if array:
            self.duplicate(node_plan=(ids, pivot, total, ground, array))
            self.result.update(addedIds=self.created, updatedIds=[])
            return
        matrices = transforms.target_matrices(self, ids, total, ground)
        for k, transform in matrices.items():
            part = self.checked(k, moving=True)
            ob = self.obs[k]
            matrix = transform @ ob.evaluated_get(self.graph).matrix_world
            _placement(ob, matrix, symmetric=True)
            if k not in ids:
                continue
            pos, rot, scale = live.signed_trs(matrix, part.scale)
            if h.children[k] or part.kind == 'group':
                uniform_scale(scale, part.name)
            self.edit(k, position=list(pos), rotation=_angles(rot.to_euler('XYZ', Euler(part.rotation_euler, 'XYZ'))),
                      scale=list(scale))
        self.result.update(id=ids[0], updatedIds=ids, addedIds=[])

    def duplicate(self, *, node_plan=None):
        h, r = self.h, self.r
        if node_plan:
            ids, pivot, total, ground, array = node_plan
        else:
            ids = list(h.selected_roots(self.ids()))
            if strict_bool(r.get('whole_group', True), "包含整个组"):
                ids = list(dict.fromkeys(h.owner(uid) for uid in ids))
        members = [k for base in ids for k in h.descendants(base, include_self=True)]
        for k in members:
            self.checked(k, moving=True)
        if node_plan:
            count, delta, angle = array
        elif self.cmd == 'group_array':
            count = r.get('count', 2)
            if type(count) is not int or count < 2:
                raise ValueError("阵列总数至少为 2，包含原件")
        else:
            count = 2
        max_additional = max(0, (16000 - len(h.parts)) // len(members))
        if count - 1 > max_additional:
            raise ValueError(f"复制后本稿将超过 16,000 件。当前 {len(h.parts)} 件，每份含 {len(members)} 件，"
                             f"最多可再加 {max_additional} 份，含原件共 {max_additional + 1} 份")
        if not node_plan:
            delta = Vector(vec3(r.get('offset', [0., 0., 0.] if self.cmd == 'group_mirror' else [1., 0., 0.]), '位移'))
            angle = vec3(r.get('rotation', [0., 0., 0.]), '每步旋转')
            pivot = Vector(vec3(r.get('pivot', [0., 0., 0.]), "中心"))
        reflection = Matrix.Identity(4)
        if self.cmd == 'group_mirror':
            reference = r.get('mirror_object')
            if reference:
                h.part(reference)
                basis = self.obs[reference].evaluated_get(self.graph).matrix_world.copy()
                if abs(basis.determinant()) < 1e-10:
                    raise ValueError("镜像参照的倍率过小")
            else:
                basis = Matrix.Translation(pivot)
            axes = r.get('axes', r.get('axis', 'X'))
            if isinstance(axes, (list, tuple)):
                if len(axes) != 3 or not all(type(a) is bool for a in axes):
                    raise ValueError("请为镜像指定 X、Y、Z 或三个开关")
                axes = ''.join(a for a, enabled in zip('XYZ', axes) if enabled)
            if not isinstance(axes, str) or not axes or not set(axes.upper()) <= set('XYZ'):
                raise ValueError("请选择 X、Y 或 Z 镜像轴")
            reflection = basis @ Matrix.Diagonal((*[-1. if a in axes.upper() else 1. for a in 'XYZ'], 1.)) @ basis.inverted()
        copies, suffixes = [], {}
        for step_matrix in transforms.steps(count, pivot, delta, angle):
            token = new_uid('copy')
            if node_plan:
                matrices = transforms.target_matrices(self, ids, total @ step_matrix, ground)
            else:
                matrices = dict.fromkeys(members, Matrix(step_matrix) @ reflection)
            mapping = {k: new_uid('grp' if h.part(k).kind == 'group' else 'prt') for k in members}
            names = {k: _unique(h.part(k).name, self.taken, suffixes) for k in members}
            for k in members:
                part = h.part(k)
                ob = self.obs[k]
                transform = matrices[k]
                world = transform @ ob.evaluated_get(self.graph).matrix_world
                preferred = list(part.scale)
                if transform.determinant() < 0:
                    preferred[0] *= -1.
                if part.kind == 'group' and world.determinant() < 0:
                    # The empty hinge has no surface. Mirror descendants in world space and keep a valid right-handed hinge.
                    for row in range(3):
                        world[row][0] *= -1
                    preferred[0] *= -1
                _placement(ob, world, symmetric=True)
                p, q, s = live.signed_trs(world, preferred)
                if not np.allclose(world, Matrix.LocRotScale(p, q, s), atol=2e-6, rtol=2e-6):
                    raise ValueError(f"{part.name} 镜像后会有剪切，已停止")
                params = dict(qx_copy_set=token)
                if part.params.get('qx_root_uid'):
                    params['qx_root_uid'] = mapping[h.native_root(k)]
                    if transform.determinant() < 0:
                        # A mirrored solid remains a decoration. Native negative roots cannot represent a reflected basis.
                        params.update(qx_root_uid=None, qx_root_kind='EMPTY')
                if part.kind == 'group' and part.params.get('qx_anchor') == 'CUSTOM':
                    params['qx_anchor_position'] = list(p)
                parent = mapping.get(part.parent_uid, part.parent_uid)
                self.ops.append(dict(cmd='copy', id=k, new_id=mapping[k], position=list(p),
                                     rotation=_angles(q.to_euler('XYZ')), scale=list(s), parent=parent,
                                     group=names.get(h.owner(k), part.export_group), name=names[k], params=params))
                self.created.append(mapping[k])
            copies.append(mapping)
        self.result.update(id=copies[0][ids[0]], copies=copies)

    def bake(self):
        for uid in self.ids():
            part = self.checked(uid)
            obj = self.obs[uid]
            if obj.type != 'MESH':
                raise ValueError(f"{part.name} 不是可转出的网格")
            if not obj.modifiers:
                raise ValueError(f"{part.name} 没有需要求值的修改器")
            if obj.constraints or obj.animation_data:
                raise ValueError(f"{part.name} 仍有约束或动作，请先固定姿态")
            new = new_uid()
            self.created.append(new)
            name = _unique(part.name + ' · 网格', self.taken)
            self.ops.append(dict(cmd='copy', id=uid, new_id=new, name=name, evaluated_mesh=True,
                                 export_enabled=False, parent=None, group=name, role='待转千星网格'))
        self.result.update(id=self.created[0], note='原件与修改器已保留。网格副本未参与导出，转成千星件后再加入。')

    def output(self):
        r, h = self.r, self.h
        spec = output_settings(r.get('output', r))
        matrix = output_matrix(spec)
        if 'ids' in r or 'id' in r or r.get('selected'):
            keys = list(dict.fromkeys(h.owner(k) for k in self.ids()))
        else:
            keys = [uid for uid in h.children[None] if h.parts[uid].kind in ROOTS and h.members(uid, export=True)]
        if not keys:
            raise ValueError("场景里没有可预览的原件或组")
        for uid in keys:
            self.checked(uid)
            for k in h.members(uid, export=True):
                ob = self.obs[k]
                for world in world_matrices(ob, self.graph):
                    _placement(ob, matrix @ world, symmetric=h.parts[k].kind == 'primitive')
            self.edit(uid, params=dict(qx_output=spec))
        self.result.update(output=spec, owners=keys)

    def read(self):
        h, r = self.h, self.r
        if self.cmd == 'group_selection':
            return selection.set_mode(bpy.context, r)
        if self.cmd in ('root_preview', 'output_preview'):
            from .live_preview import show
            return show(bpy.context, self.doc, self.obs, self.cmd, r)
        if self.cmd == 'export_prefabs':
            from .direct_export import export_prefabs
            return export_prefabs(self.doc, self.obs, r)
        if self.cmd in ('groups', 'group_info'):
            ids = [self.controller()] if self.cmd == 'group_info' else [
                k for k in h.children[None] if h.parts[k].kind in ROOTS]
            rows = []
            for uid in ids:
                p = h.part(uid)
                rows.append(dict(id=uid, name=p.name, root=h.native_root(uid) or uid,
                                 root_kind='OBJECT' if h.native_root(uid) else 'EMPTY',
                                 members=h.members(uid), children=h.direct(uid), is_static=p.is_static,
                                 position=p.location, scale=p.scale, output=p.params.get('qx_output')))
            return dict(groups=rows, revision=self.doc.revision, project=self.doc.project_uid)
        uid = self.controller()
        if self.cmd == 'select_root':
            ids = [h.native_root(uid) or uid]
        else:
            ids = list(h.descendants(uid, include_self=True))
        layer = bpy.context.view_layer
        visible = [k for k in ids if selection.selectable(self.obs[k], layer)]
        if not visible:
            raise ValueError("根或组合在当前视图层不可选，请先取消隐藏或选择限制")
        # Preserve the user's hidden items. The shared selection command would unhide them.
        active = uid if uid in visible else visible[0]
        request = dict(cmd='select', ids=[k for k in visible if k != active] + [active])
        answer = command(request, actor=self.actor)
        selection.explicit(bpy.context)
        answer.update(owner=uid, active=active, skipped=[k for k in ids if k not in visible])
        return answer

    def run(self):
        if self.cmd in READS:
            return self.read()
        if self.cmd in ('group', 'combine', 'split_group'):
            self.create()
        elif self.cmd in ('set_root', 'group_static', 'root_cursor'):
            self.root()
        elif self.cmd == 'ungroup':
            self.ungroup()
        elif self.cmd in ('reparent', 'attach', 'detach'):
            self.reparent()
        elif self.cmd == 'order_children':
            self.reorder()
        elif self.cmd == 'rename_parts':
            self.rename()
        elif self.cmd == 'copy_appearance':
            self.appearance()
        elif self.cmd == 'transform_nodes':
            self.transform_nodes()
        elif self.cmd in ('group_copy', 'group_array', 'group_mirror'):
            self.duplicate()
        elif self.cmd == 'mesh_copy':
            self.bake()
        elif self.cmd == 'output_transform':
            self.output()
        else:
            raise ValueError(f"未知分组命令 {self.cmd}")
        if not self.ops:
            return dict(self.result, changes=[], count=0, revision=self.doc.revision, project=self.doc.project_uid)
        batch = dict(cmd='batch', operations=self.ops, label=TITLES[self.cmd],
                     project=self.doc.project_uid, revision=self.doc.revision)
        batch = wrap(_original(self.r), batch)
        if self.r.get('preview_only'):
            return dict(self.result, **command(dict(cmd='preview', request=batch), actor=self.actor))
        response = command(batch, actor=self.actor)
        response.update(self.result)
        response['created'] = self.created
        if self.created:
            response.setdefault('owner', self.created[0])
        if self.cmd in ('set_root', 'split_group', 'ungroup', 'attach', 'detach', 'combine', 'group', 'output_transform'):
            if any(self.h.parts.get(op.get('id')) and self.h.parts[op['id']].source_meta.get('gia_doc') for op in self.ops):
                response['note'] = '原稿结构或输出变换有变化，请用多组另存。原样回编会保留源稿的原始身份和结构。'
        return response


def dispatch(doc, obs, r, actor='user'):
    prior = replay(doc, _original(r))
    if prior:
        return prior
    if r.get('revision', doc.revision) != doc.revision or r.get('project', doc.project_uid) != doc.project_uid:
        raise ValueError(f"稿件或版本已变，当前版本 {doc.revision}，请先重新读取")
    return Plan(doc, obs, r, actor).run()

