"""Persistent prefab ownership for parent groups and standalone primitives.

GuillermoAM / Miliastra-Blender-Toolkit 97402a1e49f1, ownership.py and
prefabs.py export_groups, GPL-3.0. The active PartRecord is the only saved
configuration. READ compatibility for legacy toolkit properties is deliberate.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import bpy

from ...project import live

LEAVES = frozenset(('primitive', 'native', 'proxy'))
ROOTS = LEAVES | {'group'}
MAX_DEPTH = 8


def _eligible(obj):
    return obj is not None and not (obj.get('safe_root_guide') or obj.get('qx_helper') or obj.get('qx_preview'))


def _shape(obj):
    return _eligible(obj) and (obj.get('qx_role') in LEAVES or
                               (getattr(obj, 'type', None) == 'MESH' and bool(obj.get('safe_primitive'))))


def object_owner(obj):
    if not _eligible(obj):
        return None
    root = obj
    while root.parent:
        root = root.parent
    if _shape(root) or root.get('qx_role') == 'group' or any(_shape(o) for o in root.children_recursive):
        return root
    return None


def _selected(context):
    if 'qx_return' in context.scene:
        import json
        prior=json.loads(context.scene['qx_return'])['objects']
        return [o for o in context.view_layer.objects if prior.get(o.get('qx_id'),(False,False))[1]]
    if context.scene.get('qx_trial_copy'):
        return [o for o in context.view_layer.objects if o.select_get(view_layer=context.view_layer)]
    return context.selected_objects

def _collection_enabled(collection, marked):
    old = getattr(collection, 'safe_prefab', None)
    return collection.get('qx_trial_collection',collection.name) in marked if marked else bool(old and old.enabled)


def active_owner(context, *, marked=()):
    scene = context.scene
    if marked or getattr(scene, 'safe_prefab_mode', '') == 'COLLECTION':
        if getattr(scene, 'safe_collection', None):
            return scene.safe_collection
        obj = context.view_layer.objects.active
        if obj:
            collections = [c for c in (scene.collection, *scene.collection.children_recursive)
                           if _collection_enabled(c, marked) and obj.name in c.all_objects]
            if len(collections) == 1:
                return collections[0]
        return context.collection
    return object_owner(context.view_layer.objects.active)


def shapes_for_owner(owner):
    if hasattr(owner, 'all_objects'):
        return [o for o in owner.all_objects if _shape(o)]
    return [o for o in (owner, *owner.children_recursive) if _shape(o)]


class Hierarchy:
    """Build parent and sibling indices in one pass. ID order in the project JSON is irrelevant."""
    def __init__(self, doc, obs):
        self.doc = doc
        self.obs = obs
        self.parts = {p.uid: p for p in doc.active_parts()}
        self.children = defaultdict(list)
        for p in self.parts.values():
            if p.parent_uid and p.parent_uid not in self.parts:
                raise ValueError(f"{p.name} 找不到父件 {p.parent_uid}，请先解除旧的父子关系")
            self.children[p.parent_uid].append(p.uid)
        for members in self.children.values():
            members.sort(key=self.order_key)
        self._owners = {}
        for uid in self.parts:
            self.owner(uid)

    def order_key(self, uid):
        part = self.parts[uid]
        index = part.params.get('child_order')
        return (index if type(index) is int else 2**31, part.name.casefold(), uid)

    def part(self, uid):
        if not uid or uid not in self.parts or uid not in self.obs:
            raise ValueError(f"活稿中找不到零件 {uid or '（未选择）'}")
        return self.parts[uid]

    def owner(self, uid):
        if uid in self._owners:
            return self._owners[uid]
        seen = set()
        node = uid
        while node:
            if node in seen:
                raise ValueError(f"{self.parts[uid].name} 的父子关系形成了循环")
            seen.add(node)
            if node in self._owners:
                root = self._owners[node]
                break
            parent = self.part(node).parent_uid
            if not parent:
                root = node
                break
            node = parent
        else:
            raise ValueError("请先选中一个零件")
        self._owners.update(dict.fromkeys(seen, root))
        return root

    def edge_depth(self, parent_id, child_id):
        parent,child=self.parts[parent_id],self.parts[child_id]
        # 配方宿主和形状本身并非关节。只跳过由真实配方定义产生的首尾包装。
        if parent.kind=='group' and parent.params.get('qx_recipe_root') and child.params.get('recipe_instance'):
            if self.doc.definitions.get(parent.params.get('definition'),{}).get('qx_recipe'):return 0
        if (parent.kind=='group' and parent.params.get('recipe_instance') and child.kind!='group' and
                child.params.get('component_ref')):
            root=self.parts[self.owner(parent_id)]
            if root.params.get('qx_recipe_root') and self.doc.definitions.get(root.params.get('definition'),{}).get('qx_recipe'):
                return 0
        return 1

    def descendants(self, uid, *, include_self=False):
        stack = [(uid, 0)]
        while stack:
            current, level = stack.pop()
            if level > MAX_DEPTH:
                raise ValueError(f"{self.parts[current].name} 超过了 {MAX_DEPTH} 层组合")
            if include_self or current != uid:
                yield current
            stack.extend((value,level+self.edge_depth(current,value)) for value in reversed(self.children[current]))

    def members(self, uid, *, export=False):
        return [k for k in self.descendants(uid, include_self=True)
                if self.parts[k].kind in LEAVES and (not export or self.parts[k].should_export())]

    def direct(self, uid):
        return list(self.children[uid])

    def selected_roots(self, ids):
        selected = set(ids)
        for uid in ids:
            parent = self.part(uid).parent_uid
            while parent and parent not in selected:
                parent = self.parts[parent].parent_uid
            if parent is None:
                yield uid

    def level(self, uid):
        depth = 0
        while self.part(uid).parent_uid:
            parent=self.parts[uid].parent_uid
            depth+=self.edge_depth(parent,uid)
            uid=parent
        return depth

    def validate_target(self, uid, destination, *, new_level=False):
        if destination and destination in self.descendants(uid, include_self=True):
            raise ValueError(f"{self.part(uid).name} 不能挂在自己或下属零件下面")
        depth = self.level(destination) + 1 if destination else 0
        depth += int(new_level)
        prior = self.level(uid)
        subtree = max(self.level(k) - prior for k in self.descendants(uid, include_self=True))
        if depth + subtree > MAX_DEPTH:
            raise ValueError(f"{self.part(uid).name} 组合后将超过 {MAX_DEPTH} 层")

    def native_root(self, uid):
        part = self.part(uid)
        root = part.params.get('qx_root_uid')
        if root:
            members = self.members(uid)
            if root in members:
                return root
            # Shift+D clones object properties verbatim. A copy of a copy can retain the
            # original ID in its root setting. Follow recorded ancestry and require uniqueness.
            candidates = []
            for member in members:
                source = self.parts[member]
                visited = {member}
                while source.cloned_from_uid:
                    previous = source.cloned_from_uid
                    if previous == root:
                        candidates.append(member)
                        break
                    if previous in visited or previous not in self.doc.parts:
                        break
                    visited.add(previous)
                    source = self.doc.parts[previous]
            if len(candidates) == 1:
                return candidates[0]
            raise ValueError(f"{part.name} 选定的根不在组里，请重新换根")
        return uid if part.kind in LEAVES and part.params.get('qx_root_kind') != 'EMPTY' else None


@dataclass(frozen=True)
class GroupSettings:
    name: str = ''
    root_kind: str = 'EMPTY'
    root_object: object = None
    size: tuple = (.1, .1, .1)
    anchor: str = 'BASE'
    position: tuple = (0., 0., 0.)
    dynamic: bool = False
    owner_uid: str | None = None
    output: dict | None = None
    configured: bool = False
    host_properties: dict | None = None


def settings_for(owner, hierarchy=None):
    if hierarchy is None and hasattr(owner, 'get') and owner.get('qx_id'):
        sc = bpy.context.scene
        hierarchy = Hierarchy(live.read(sc), dict(sc.get(live.LINKS, {})))
    uid = owner.get('qx_id') if owner else None
    if hierarchy is not None and uid in hierarchy.parts:
        p = hierarchy.part(uid)
        root = hierarchy.native_root(uid)
        configured = bool(p.params.get('qx_tree') or hierarchy.children[uid] or p.kind == 'group')
        anchor = p.params.get('qx_anchor', 'CUSTOM' if p.kind == 'group' else 'BASE')
        empty = p.kind == 'group' and not root
        position = p.location if empty and anchor == 'CUSTOM' else p.params.get('qx_anchor_position', (0.,)*3)
        size = p.scale if empty else p.params.get('qx_root_size', (.1,)*3)
        return GroupSettings(name=p.params.get('qx_group_name') or p.name,
                             root_kind='OBJECT' if root else 'EMPTY',
                             root_object=hierarchy.obs.get(root),
                             size=tuple(size), anchor=anchor, position=tuple(position),
                             dynamic=not p.is_static, owner_uid=uid, output=p.params.get('qx_output'),
                             configured=configured)
    old = getattr(owner, 'safe_prefab', None)
    primitive = _shape(owner)
    if old:
        kind = old.root_kind if old.is_property_set('root_kind') else ('OBJECT' if primitive else 'EMPTY')
        root = (old.root_object or (owner if primitive else None)) if kind == 'OBJECT' else None
        return GroupSettings(old.name, kind, root, tuple(old.size), old.anchor, tuple(old.position),
                             old.dynamic, uid, configured=True)
    return GroupSettings(name=owner.name, root_kind='OBJECT' if primitive else 'EMPTY',
                         root_object=owner if primitive else None, owner_uid=uid)


def root_kind(owner, hierarchy=None):
    return settings_for(owner, hierarchy).root_kind


def chosen_root(owner, hierarchy=None):
    return settings_for(owner, hierarchy).root_object


def auto_groups(context, hierarchy=None, *, selected=False):
    scene = context.scene
    if hierarchy is None:
        hierarchy = Hierarchy(live.read(scene), dict(scene.get(live.LINKS, {})))
    candidates = _selected(context) if selected else scene.objects
    owners = set()
    for obj in candidates:
        uid = obj.get('qx_id')
        if uid in hierarchy.parts and _eligible(obj):
            p = hierarchy.parts[uid]
            if p.kind in ROOTS or (p.should_export() and obj.type not in {'LIGHT', 'CAMERA'}):
                owners.add(hierarchy.owner(uid))
    for key in sorted(owners, key=hierarchy.order_key):
        owner = hierarchy.obs[key]
        objects = []
        for uid in hierarchy.descendants(key, include_self=True):
            p = hierarchy.parts[uid]
            obj = hierarchy.obs[uid]
            if not p.should_export() or p.kind in ('group', 'light', 'environment') or obj.type == 'CAMERA':
                continue
            if p.kind not in LEAVES and obj.type not in {'MESH','FONT','SURFACE','CURVE','META'}:
                raise ValueError(f"{p.name} 尚未转成千星件，不能漏掉它")
            objects.append(obj)
        if not objects:
            continue
        config = settings_for(owner, hierarchy)
        root = config.root_object
        if config.root_kind == 'OBJECT' and root not in objects:
            raise ValueError(f"{owner.name} 的根件未包含在本次导出范围")
        yield owner, config, objects, root, config.name or owner.name, config.dynamic


def _parents(ob):
    while ob.parent:
        ob=ob.parent
        yield ob

def export_groups(context, hierarchy=None, request=None):
    """Return owner, settings, shapes, root, name, dynamic for every requested prefab."""
    request = request or {}
    scene = context.scene
    mode = request.get('group_scope', 'AUTO')
    if hierarchy is None:
        hierarchy = Hierarchy(live.read(scene), dict(scene.get(live.LINKS, {})))
    active = context.view_layer.objects.active
    wanted = request.get('groups')
    if wanted is not None:
        if not isinstance(wanted, (list, tuple, set)) or any(not isinstance(v, str) for v in wanted):
            raise ValueError("请按名称列出要导出的组")
        wanted = set(wanted)

    def in_scope(obj):
        if wanted is None:
            return True
        part = hierarchy.part(obj.get('qx_id'))
        if part.export_group in wanted:
            return True
        # 临时空根、活动根和集合名称都是本次包装规则，不应扩大原稿的选组范围。
        owner = hierarchy.part(hierarchy.owner(part.uid))
        return bool(owner.kind == 'group' or owner.params.get('qx_tree') or hierarchy.children[owner.uid]) and (
            owner.params.get('qx_group_name') or owner.name) in wanted

    if mode in ('AUTO', 'SCENE', 'SELECTED'):
        groups = list(auto_groups(context, hierarchy, selected=mode == 'SELECTED' or request.get('selected', False)))
        if mode=='SELECTED' or request.get('selected'):
            selected=set(_selected(context))
            narrowed=[]
            for owner,settings,objects,root,label,dynamic in groups:
                keep=[ob for ob in objects if ob in selected or any(p in selected and p.type=='EMPTY' for p in _parents(ob))]
                if not keep:continue
                if root and root not in keep:
                    if settings.configured and request.get('mode')!='static_entities':
                        raise ValueError(label+' 的实物根不在选区，请选中根或改用空根')
                    root=None
                narrowed.append((owner,settings,keep,root,label,dynamic))
            groups=narrowed
        if wanted is not None:
            filtered=[]
            for owner,settings,objects,root,label,dynamic in groups:
                keep=[obj for obj in objects if label in wanted or in_scope(obj)]
                if not keep:continue
                if root and root not in keep:
                    if settings.configured and request.get('mode')!='static_entities':raise ValueError(label+' 的实物根未包含在导出范围')
                    root=None
                filtered.append((owner,settings,keep,root,label,dynamic))
            groups=filtered
        return groups
    if mode == 'COLLECTION':
        marked = request.get('collections', ())
        if not isinstance(marked, (list, tuple)):
            raise ValueError("请按名称列出要导出的集合")
        from ...bridge.contracts import COLLECTION_SETTINGS, IDS
        from ...bridge.mcp_server import _deep
        if 'collections' in request:_deep(list(marked),dict(IDS,uniqueItems=True),'collections')
        configs=request.get('collection_settings',{})
        _deep(configs,COLLECTION_SETTINGS,'collection_settings')
        if set(configs)-set(marked):raise ValueError('集合设置必须与本次选定的集合对应')
        collections = [c for c in (scene.collection, *scene.collection.children_recursive)
                       if _collection_enabled(c, marked)]
        if len({c.get('qx_trial_collection',c.name) for c in collections})!=len(collections):
            raise ValueError('集合同名，无法唯一定位导出范围')
        missing = set(marked) - {c.get('qx_trial_collection',c.name) for c in collections}
        if missing:
            raise ValueError("找不到集合 " + "、".join(sorted(missing)))
        if not collections:
            raise ValueError("请先选中需要导出的集合")
        groups, used = [], {}
        for collection in sorted(collections, key=lambda c: c.name):
            objects = [o for o in collection.all_objects if o.type in {'MESH','FONT','SURFACE','CURVE','META'} and _eligible(o)]
            if request.get('selected'):
                selected=set(_selected(context))
                objects=[ob for ob in objects if ob in selected or any(p in selected and p.type=='EMPTY' for p in _parents(ob))]
                if not objects:continue
            if not objects:
                raise ValueError(f"{collection.name} 集合里没有物件")
            if wanted is not None:
                objects = [o for o in objects if in_scope(o)]
                if not objects:
                    continue
            label=collection.get('qx_trial_collection',collection.name)
            overlap=[ob for ob in objects if ob in used]
            if overlap:
                detail='、'.join(f'{ob.name}（{ob.get("qx_id","")}，{used[ob]} 和 {label}）' for ob in overlap)
                raise ValueError('多个导出集合包含同一个物件。请只在其中一个集合导出这些物件。'+detail)
            used.update((ob,label) for ob in objects)
            settings = settings_for(collection)
            config = request.get('collection_settings', {}).get(collection.get('qx_trial_collection',collection.name), {})
            kind=config.get('root_kind','OBJECT' if 'root_uid' in config else settings.root_kind)
            root=hierarchy.obs.get(config['root_uid']) if 'root_uid' in config else settings.root_object
            if kind=='OBJECT':
                if root not in objects:raise ValueError(f"{collection.name} 请选择集合内的一个原件作根")
                if set(config)-{'name','root_uid','root_kind','dynamic'}:
                    raise ValueError('实物根沿用该物件自己的外观、尺寸和支点')
            else:
                if 'root_uid' in config:raise ValueError('空根不能指定根件编号')
                root=None
            props={k:config[k] for k in ('collision','climbable','appearance') if k in config}
            if 'appearance' in props:
                from ..appearance import normalize_appearance
                props['appearance']=normalize_appearance(props['appearance']).to_dict()
            settings = GroupSettings(name=config.get('name', settings.name or collection.name),
                                     root_kind='OBJECT' if root else 'EMPTY', root_object=root,
                                     size=tuple(config.get('size', settings.size)),
                                     anchor=config.get('anchor', settings.anchor),
                                     position=tuple(config.get('position', settings.position)),
                                     dynamic=config.get('dynamic', settings.dynamic), configured=True,
                                     host_properties=props)
            if not settings.name.strip() or any(g[4]==settings.name for g in groups):
                raise ValueError('各导出集合需要不同的非空名称')
            groups.append((collection, settings, objects, root, settings.name, settings.dynamic))
        return groups
    if mode not in ('ACTIVE', 'EMPTY', 'MULTI'):
        raise ValueError("未知的导出范围")
    selected = set(_selected(context))
    for obj in list(selected):
        if obj.type=='EMPTY' or not request.get('selected'):selected.update(obj.children_recursive)
    shapes = sorted((o for o in selected if o.type in {'MESH','FONT','SURFACE','CURVE','META'} and _eligible(o)
                     and in_scope(o)), key=lambda o: o.name)
    if not shapes:
        raise ValueError("请先选择原件或组合")
    # 自动空根没有指定外观，使用单位倍率，避免把 50 的上限意外缩到 5。
    settings = GroupSettings(name=request.get('group_name', ''), size=(1.,1.,1.),
                             dynamic=request.get('dynamic', False), configured=True)
    if mode == 'ACTIVE':
        root = hierarchy.obs.get(request.get('root_uid')) if 'root_uid' in request else active
        if root not in shapes:
            raise ValueError("请同时选中根和子件")
        return [(scene, settings, shapes, root, settings.name or root.name, settings.dynamic)]
    if mode == 'MULTI':
        groups = defaultdict(list)
        for obj in shapes:
            root = obj
            while root.parent and root.parent in selected:
                root = root.parent
            groups[root].append(obj)
        return [(group, settings, objects, None, group.name, settings.dynamic) for group, objects in groups.items()]
    return [(scene, settings, shapes, None, settings.name or (active.name if active in selected else ''), settings.dynamic)]


def migrate_scene(scene):
    """Read an identifiable legacy root without inventing settings or mutating a user's old scene."""
    old = getattr(scene, 'safe_prefab', None)
    if not old:
        return {}
    scope = getattr(scene, 'safe_export_scope', None)
    if not scope:
        scope = 'COLLECTION' if getattr(scene, 'safe_prefab_mode', '') == 'COLLECTION' else 'SCENE'
    out = {'group_scope': scope, 'roots': {}}
    if getattr(scene, 'safe_prefab_mode', '') == 'ACTIVE' and old.root_object:
        owner = object_owner(old.root_object)
        if owner:
            out['roots'][owner.name] = old.root_object.get('qx_id')
    return out


def migrate_loaded_scenes(scenes=None):
    return {sc.name: migrate_scene(sc) for sc in (scenes if scenes is not None else bpy.data.scenes)
            if not sc.library and hasattr(sc, 'safe_prefab')}

