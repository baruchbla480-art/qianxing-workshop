# 自家 441f40d · miliastra_studio/project/undo.py，适配工坊主稿与实测支点。
"""Property-level selective undo, three-way merge preserving manual edits, and cross-version attribute restore.

Provenance & License:
- Three-way merge pattern adapted from Pascal authored-scene-merge.ts (MIT, commit e5520a9f2).
- Fixes miliastra_scene/engine.py:2383 object-level undo conflict bug: two edits to different attributes on the
  SAME object (e.g., widen door then recolor wall) can selectively undo the first while keeping the second!
- Respects Red Line #3: cross-version attribute restore applies ONLY to registered structured attributes,
  never arbitrary manual vertex topology.
"""
from __future__ import annotations

import copy
from typing import Any
from . import fields

from .schema import (
    STRUCTURED_RESTORE_ROOTS,
    OperationRecord,
    PartRecord,
    ProjectDocument,
)


def get_attr_path(part: PartRecord, path: str) -> Any:
    """Read a dotted structured attribute path like 'location', 'params.opening_width', 'appearance.color'."""
    parts = path.split(".")
    root = parts[0]
    if not hasattr(part, root):
        raise KeyError(f"PartRecord has no attribute {root!r}")
    cur: Any = getattr(part, root)
    if path=='source_meta':return copy.deepcopy(fields.authored_source(cur))
    for seg in parts[1:]:
        if isinstance(cur, dict):
            cur = cur.get(fields.decode(seg))
        elif isinstance(cur, list) and seg.isdecimal():
            cur = cur[int(seg)]
        else:
            raise KeyError(f"Cannot traverse {seg!r} on {type(cur).__name__}")
    return copy.deepcopy(cur)


def _lock_aspect_for_path(path: str) -> str:
    root = path.split(".")[0]
    if root in ("location", "delta_location"):
        return "position"
    if root in ("rotation_euler", "delta_rotation_euler"):
        return "rotation"
    if root in ("scale", "delta_scale"):
        return "size"
    if root in ("anchors","kind","template_uid","link"):
        return "topology"
    if root in ("parent_uid", "export_group"):
        return "group"
    if root in ("mesh_digest", "shape", "prefab_id"):
        return "geometry"
    if root == "appearance":
        return "color" if any(x in path for x in ("color","blend_mode")) else "material"
    if root == "size":
        return "size"
    if root == "material_slot":
        return "material"
    if root == "params":
        key=path.split('.')[1] if '.' in path else ''
        if key in ('style','palette','season','theme','variant','style_id','style_seed'):
            return "style"
        if key in ('socket','sockets','connector','interface','children','geometry','footprint'):
            return "topology"
        if key in ('qx_tree','qx_root_uid','child_order','qx_root_kind'):
            return 'group'
        return "params"
    if root == "state":
        return "delete"
    return "all"


def set_attr_path(part: PartRecord, path: str, value: Any, *, check_lock: bool = True, present=None) -> None:
    if check_lock and path.split(".")[0] not in ("locks","lock_owners"):
        aspect = _lock_aspect_for_path(path)
        if part.is_locked(aspect):
            raise PermissionError(f"Part {part.uid} ({part.name}) is locked on {aspect!r}; cannot modify {path!r}")
    parts = path.split(".")
    root = parts[0]
    if len(parts) == 1:
        if not hasattr(part, root):
            raise KeyError(f"PartRecord has no attribute {root!r}")
        if root=="source_meta":
            value=dict(value)
            for derived in ("observed","canonical_mesh","free_observed"):
                if derived in part.source_meta:value[derived]=part.source_meta[derived]
        setattr(part, root, copy.deepcopy(value))
    else:
        cur = getattr(part, root)
        if not isinstance(cur, (dict, list)):
            raise KeyError(f"Attribute {root!r} is not a dict")
        for seg in parts[1:-1]:
            cur = cur[int(seg)] if isinstance(cur,list) else cur.setdefault(fields.decode(seg), {})
        last = int(parts[-1]) if isinstance(cur,list) else fields.decode(parts[-1])
        if isinstance(cur,dict) and (present is False or (present is None and value is None and root in ("locks","params","lock_owners"))):
            cur.pop(last,None)
        else:
            cur[last] = copy.deepcopy(value)
    # Re-validate canonical invariants
    if root != "appearance" or len(parts)==1:
        part.__post_init__()


def history_order(op: OperationRecord) -> int:
    return op.action_revision if op.action_revision is not None else op.revision_after


def _legacy_redos(doc: ProjectDocument):
    """旧稿只记撤回标记。仅推断末尾连续段，版本缺口之前可能是已弃分支。"""
    if not doc.history:
        return
    expected = doc.history[-1].revision_after
    stamp = expected + 1
    for op in reversed(doc.history):
        if (not op.undone or op.action_revision is not None or
                op.revision_after != expected or stamp > doc.revision):
            break
        yield op, stamp
        expected, stamp = op.revision_before, stamp + 1


def history_candidate(doc: ProjectDocument, redo: bool, target: str | None) -> OperationRecord | None:
    """所有路由只读查询同一个候选。新编辑切断默认重做，指定编号仍走完整校验。"""
    candidates = (op for op in doc.history if op.undone == redo and (not target or op.op_id == target))
    if not redo or target:
        return max(candidates, key=history_order, default=None)
    newest_edit = doc.history[-1].revision_after if doc.history else 0
    inferred = {op.op_id: stamp for op, stamp in _legacy_redos(doc)}
    def rank(op):
        return inferred.get(op.op_id, history_order(op))
    return max((op for op in candidates if rank(op) > newest_edit), key=rank, default=None)


def mark_replay(work: ProjectDocument, op: OperationRecord, redo: bool):
    """保留创建版本及回执。只在成功生成更改后更新操作次序。"""
    for old, stamp in _legacy_redos(work):
        old.action_revision = stamp
    work.parent_revision, work.revision = work.revision, work.revision + 1
    op.undone = not redo
    op.action_revision = work.revision


def selective_undo_operation(
    doc: ProjectDocument,
    op_id: str,
    *,
    recompute_hook: Any = None,
) -> dict[str, Any]:
    """Undo a specific historical operation at ATTRIBUTE granularity without clobbering later edits on the same object.

    Raises PermissionError if any target attribute is now locked (Counterexample #06).
    Raises ValueError on attribute-level conflict (a later active op modified the exact same (uid, attr_path)).
    """
    target_idx = next((i for i, op in enumerate(doc.history) if op.op_id == op_id), None)
    if target_idx is None:
        raise KeyError(f"Operation {op_id!r} not found in project history")
    target_op = doc.history[target_idx]
    if target_op.undone:
        raise ValueError(f"Operation {op_id!r} was already undone")

    # Collect (uid, path) pairs touched by later non-undone operations
    later_touched: dict[tuple[str, str], str] = {}
    for later in doc.history:
        if later.undone or history_order(later) <= history_order(target_op):
            continue
        for ch in later.changes:
            uid = ch.get("uid")
            path = ch.get("path") or "*"
            if uid and path:
                later_touched[(uid, path)] = later.op_id

    # Pre-validate ALL changes atomically before mutating doc (all-or-nothing)
    conflicts: list[dict[str, Any]] = []
    for ch in target_op.changes:
        kind = ch.get("change_kind", "attr")
        uid = ch["uid"]
        if kind in ("attr","project_attr"):
            path = ch["path"]
            blocking = next((v for (k,p),v in later_touched.items()
                             if k == uid and (p=="*" or p==path or p.startswith(path+".") or path.startswith(p+"."))),None)
            if blocking:
                conflicts.append({
                    "uid": uid,
                    "path": path,
                    "blocking_op_id": blocking,
                })
            if kind=="project_attr":
                if getattr(doc,path)!=ch['after']:
                    conflicts.append(dict(uid=uid,path=path,reason='project_changed'))
                continue
            part = doc.parts.get(uid)
            if part is None:
                conflicts.append({"uid": uid, "path": path, "reason": "part_missing"})
                continue
            aspect = _lock_aspect_for_path(path)
            if path.split('.')[0] not in ('locks','lock_owners') and part.is_locked(aspect):
                raise PermissionError(
                    f"Undo blocked: part {uid} ({part.name}) has lock {aspect!r} protecting {path!r}"
                )
        elif kind == "add_part":
            if any(k==uid for k,p in later_touched):
                raise ValueError(f"{uid} 新增后还有改动，撤销会丢失这些改动，请先处理后续修改")
            part = doc.parts.get(uid)
            if part is not None and part.is_locked("delete"):
                raise PermissionError(f"Undo blocked: part {uid} ({part.name}) has delete lock")
        elif kind == "delete_part":
            part = doc.parts.get(uid)
            if part is not None and part.state!='deleted_by_user':
                raise ValueError(f'{part.name} 的编号已被重新使用，撤销会覆盖当前部件')
            if part is not None and part.is_locked("delete"):
                raise PermissionError(f"Undo blocked: part {uid} ({part.name}) has delete lock")

    if conflicts:
        raise ValueError(f"Property-level undo conflict on op {op_id!r}: {conflicts}")

    # Apply inverse changes on a copy first, then commit
    work = ProjectDocument.from_dict(doc.to_dict())
    reverted: list[dict[str, Any]] = []
    for ch in reversed(target_op.changes):
        kind = ch.get("change_kind", "attr")
        uid = ch["uid"]
        if kind=="project_attr":
            setattr(work,ch['path'],copy.deepcopy(ch['before']))
            reverted.append(dict(uid=uid,path=ch['path'],restored=ch['before']))
        elif kind == "attr":
            part = work.parts[uid]
            fields.write(part,ch,'before',check_lock=True)
            reverted.append({"uid": uid, "path": ch["path"], "restored": ch["before"]})
        elif kind == "add_part":
            work.parts.pop(uid, None)
            reverted.append({"uid": uid, "action": "removed_added_part"})
        elif kind == "delete_part":
            if "before_part" in ch and ch["before_part"] is not None:
                work.parts[uid] = PartRecord.from_dict(ch["before_part"])
            elif uid in work.parts:
                work.parts[uid].state = ch.get("before_state", "normal")
            reverted.append({"uid": uid, "action": "restored_deleted_part"})

    if recompute_hook is not None:
        recompute_hook(work, reverted)

    # Commit back to doc
    mark_replay(work, work.history[target_idx], False)
    for ch in target_op.changes:
        if ch['change_kind']=='project_attr':
            setattr(doc,ch['path'],getattr(work,ch['path']))
    doc.parts = work.parts
    doc.lights = work.lights
    doc.cameras = work.cameras
    doc.history = work.history
    doc.parent_revision = work.parent_revision
    doc.revision = work.revision
    return {
        "ok": True,
        "undone_op_id": op_id,
        "new_revision": doc.revision,
        "reverted": reverted,
    }


def three_way_merge_part(
    base: PartRecord,
    current_live: PartRecord,
    planned: PartRecord,
) -> tuple[PartRecord, list[dict[str, Any]]]:
    """Three-way merge (base_generated, current_live_with_manual_edits, planned_update).

    - Fields changed ONLY in current_live (manual edits) are preserved.
    - Fields changed ONLY in planned are applied (unless locked).
    - Fields changed differently in BOTH current_live and planned are flagged as conflicts and NOT overwritten.
    - If current_live.state == 'deleted_by_user', template recompute will NEVER resurrect it.
    """
    if current_live.state == "deleted_by_user":
        return copy.deepcopy(current_live), [
            {"uid": current_live.uid, "field": "state", "status": "preserved_user_deletion"}
        ]

    from . import live
    if len({base.uid,current_live.uid,planned.uid})!=1:
        raise ValueError("三份记录必须属于同一零件")
    merged=copy.deepcopy(current_live)
    conflicts=[]
    for c in live.compare({base.uid:base},{base.uid:planned}):
        if c['change_kind']=='delete_part':
            if live.compare({base.uid:base},{base.uid:current_live}) or current_live.is_locked('delete'):
                conflicts.append(dict(uid=base.uid,field='state',reason='edited_after_generation'))
            else:merged.state='deleted_by_user'
            continue
        path=c['path']
        if path.split('.')[0] in ('locks','lock_owners','mesh_digest','source_meta','generated_baseline','link'):continue
        if fields.matches(current_live,c,'after',live.same):continue
        aspect=_lock_aspect_for_path(path)
        if merged.is_locked(aspect):
            conflicts.append(dict(uid=base.uid,field=path,reason='locked:'+aspect))
            continue
        if fields.matches(current_live,c,'before',live.same):
            fields.write(merged,c,'after',False)
            continue
        cur=fields.property_value(current_live,path)
        old,nxt=c['before'],c['after']
        if path.endswith('.children') and all(isinstance(v,list) for v in (old,cur,nxt)):
            if all(isinstance(x,str) for row in (old,cur,nxt) for x in row):
                value=list(dict.fromkeys([i for i in cur if i not in old or i in nxt]+[i for i in nxt if i not in old]))
                set_attr_path(merged,path,value)
                continue
        conflicts.append(dict(uid=base.uid,field=path,reason='manual_vs_planned_conflict',
                       kept_manual=None if cur is fields.ABSENT else copy.deepcopy(cur),
                       manual_present=cur is not fields.ABSENT,rejected_planned=copy.deepcopy(nxt)))
    if conflicts:
        # Never expose an invalid half of a coupled value such as a fill switch without its material.
        return copy.deepcopy(current_live),conflicts
    merged.__post_init__()
    return merged,conflicts


def restore_attribute_from_revision(
    doc: ProjectDocument,
    source_rev_doc: ProjectDocument,
    uid: str,
    attr_path: str,
    *,
    op_id: str | None = None,
) -> dict[str, Any]:
    """Cross-version single structured attribute restore (Red Line #3: forbids raw vertex topology merge)."""
    root = attr_path.split(".")[0]
    if root not in STRUCTURED_RESTORE_ROOTS and root not in ("location", "rotation_euler", "scale"):
        raise ValueError(
            f"Cross-version restore only supports structured attributes {sorted(STRUCTURED_RESTORE_ROOTS)}, got {attr_path!r}"
        )
    if uid not in doc.parts:
        raise KeyError(f"Part {uid!r} not in current project")
    if uid not in source_rev_doc.parts:
        raise KeyError(f"Part {uid!r} not in source revision {source_rev_doc.revision}")

    if source_rev_doc.project_uid != doc.project_uid:
        raise ValueError("不能跨工程取回属性")
    from . import live,transaction
    from .recovery.restore import _restore_attr
    work=copy.deepcopy(doc)
    _restore_attr(work,source_rev_doc,dict(id=uid,attribute=attr_path))
    transaction.move_descendants(doc,work)
    changes=live.diff(doc,work)
    transaction.validate(doc,work,changes)
    if not changes:return dict(ok=True,op_id=None,new_revision=doc.revision,changes=[])
    if op_id and any(h.op_id==op_id for h in work.history):raise ValueError("恢复操作号重复")
    rec=live.record(work,changes,"user",
        f"从第 {source_rev_doc.revision} 版取回 {work.parts[uid].name} · {attr_path}",
        live._digest([source_rev_doc.project_uid,source_rev_doc.revision,uid,attr_path,changes]),op_id)
    doc.parts,doc.history=work.parts,work.history
    doc.parent_revision,doc.revision=work.parent_revision,work.revision
    return dict(ok=True,op_id=rec.op_id,new_revision=doc.revision,changes=changes)
