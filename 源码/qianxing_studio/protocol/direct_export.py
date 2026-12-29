"""Batch preflight, independent readback and atomic publication to an explicit directory.

Ported from Miliastra Blender Toolkit direct_export.py 97402a1e49f1
(GPL-3.0), merged with fresh ID ranges and export manifests from
miliastra-mcp src/scene-build.mjs 70470757d6fc (MIT). No editor or save access.
"""
from __future__ import annotations

import copy
import hashlib
import json
from collections import Counter
from pathlib import Path

from .files import filename, candidate, stage, publish
from .gia_codec import GiaDocument, _preflight, export_gia_bytes, reserve_ids
from .specs import HOST_PREFAB_ID
from .verifier import verify_gia_dual


def fresh_document(doc: GiaDocument) -> GiaDocument:
    """Assign IDs for one new export without changing the live draft, its stable source IDs or its owners."""
    if doc._source_fields or any(obj.raw_entry_bytes is not None for obj in doc.entities + doc.all_decorations()):
        raise ValueError("旧稿需要保留原引用，不能全量换号。请先另存外观")
    if doc.node_graphs or doc.unknown_root_fields:
        raise ValueError("新稿包含外部节点图或未解析的记录，无法安全替换编号")
    _preflight(doc)
    new = copy.deepcopy(doc)
    taken = {item.guid for item in doc.entities + doc.all_decorations()}
    root_ids = reserve_ids(len(new.entities), kind="entity", avoid=taken)
    child_ids = iter(reserve_ids(len(new.all_decorations()), kind="decoration", avoid=taken))
    for host, ident in zip(new.entities, root_ids):
        if host.source_id is None:
            host.source_id = f"root:{host.guid}"
        host.guid = ident
        for child in host.decorations:
            if child.source_id is None:
                child.source_id = f"child:{child.guid}"
            child.owner_id = ident
            child.guid = next(child_ids)
        host.dep_decoration_ids = [child.guid for child in host.decorations]
    if new.mode == "dynamic_auto_assemble":
        new.graph_guid = reserve_ids(1, kind="graph", avoid=taken)[0]
    taken = {i["guid"] for i in new.lights + new.environments}
    light_ids = {}
    for item, ident in zip(new.lights, reserve_ids(len(new.lights), kind="light", avoid=taken)):
        light_ids[item["guid"]] = ident
        item.setdefault("source_id", f"light:{item['guid']}")
        item["guid"] = ident
    for item, ident in zip(new.environments, reserve_ids(len(new.environments), kind="environment", avoid=taken)):
        item.setdefault("source_id", f"sky:{item['guid']}")
        item["guid"] = ident
        item["light_ids"] = [light_ids[n] for n in item["light_ids"]]
    return new


def source_ids(item):
    """Keep every contributing source of a merged piece. The native GUID alone has no edit history."""
    keys = list(getattr(item, "source_ids", ()))
    if getattr(item, "source_id", None) is not None:
        keys.insert(0, item.source_id)
    return list(dict.fromkeys(str(v) for v in keys if v is not None))


def document_manifest(doc: GiaDocument, report):
    """The SHA and counts come from the actual readback, the provenance comes from the authoring draft."""
    metrics = report["metrics"]
    pieces = []
    colors = Counter()
    def add(item, owner):
        app = item.appearance
        support = not item.model_visible and item.collision
        visible = item.model_visible and item.template_id != HOST_PREFAB_ID
        if visible and app.custom_color_enabled:
            colors[app.color_hex] += 1
        ids = source_ids(item)
        pieces.append(dict(id=item.guid, owner_id=owner, name=item.name, template_id=item.template_id,
                           source_ids=ids, visible=visible, support=support, collision=item.collision,
                           climbable=item.climbable, color=app.color_hex if app.custom_color_enabled else None))
    for i, host in enumerate(doc.entities):
        add(host, None)
        if (doc.mode == "dynamic_auto_assemble" and not doc._source_fields and i == 0 and
                not host.name.startswith("(Main) ")):
            pieces[-1]["name"] = "(Main) " + host.name
        for child in host.decorations:
            add(child, host.guid)
    return dict(
        schema="qianxing.gia.manifest/1", name=doc.export_name, game_version=doc.game_version,
        asset_mode=doc.asset_mode, sha256=metrics["sha256"], file_size=metrics["file_size"],
        primary_count=metrics["primary_count"], decoration_count=metrics["decoration_count"],
        piece_count=len(pieces), visible_count=sum(int(p["visible"]) for p in pieces),
        support_count=sum(int(p["support"]) for p in pieces),
        group_count=sum(bool(host.decorations) for host in doc.entities),
        color_count=len(colors), color_counts=dict(colors), pieces=pieces,
        sources_missing=[p["id"] for p in pieces if not p["source_ids"]],
        lights=[{k: r.get(k) for k in ("guid", "name", "source_id", "kind")} for r in doc.lights],
        environments=[{k: r.get(k) for k in ("guid", "name", "source_id", "light_ids")} for r in doc.environments],
        light_count=metrics["light_count"], environment_count=metrics["environment_count"],
        node_graph_count=metrics["node_graph_count"], delivery=dict(report["delivery"]),
    )


def _checked(doc, *, node_exe=None, fresh_ids=None, **encode_options):
    if fresh_ids is None:
        fresh_ids = not (doc._source_fields or doc.unknown_root_fields or doc.node_graphs)
    target = fresh_document(doc) if fresh_ids else doc
    blob = export_gia_bytes(target, **encode_options)
    report = verify_gia_dual(blob, expected_document=target, node_exe=node_exe, include_decodes=False)
    report["warnings"].extend(target.warnings)
    if not report["ok"]:
        raise ValueError("\n".join(report["errors"] + report["warnings"]) or report["status_label"])
    report["manifest"] = document_manifest(target, report)
    return blob, report


def check_gia_document(doc, *, node_exe=None, fresh_ids=False, **encode_options):
    """Same preflight as an export. No temporary files or output directories are created."""
    try:
        _, result = _checked(doc, node_exe=node_exe, fresh_ids=fresh_ids, **encode_options)
        return result
    except (ValueError, OSError, KeyError, TypeError, OverflowError) as exc:
        return dict(ok=False, status_label="离线校验未通过", errors=str(exc).splitlines(), warnings=[],
                    metrics={}, delivery=dict(file=False, in_import_folder=False, editor_received=False,
                                              seen_in_game=False))


def export_documents(documents, *, replace_existing=False, node_exe=None,
                     fresh_ids=None, reports=None, write_manifest=False, **encode_options):
    """Preflight every document before staging any file, then publish each file atomically.

    documents is an iterable of (GiaDocument, target_path) tuples. Per-plan reports
    include the final filename, byte digest and source manifest. A fresh draft is
    allocated a new range by default. Source-preserving exports retain their IDs.
    """
    if type(replace_existing) is not bool:
        raise ValueError("覆盖选项必须为开关值")
    plans, used = [], set()
    for doc, out_path in documents:
        target = candidate(Path(out_path), ".gia", used, replace_existing)
        manifest_path = target.with_suffix(".manifest.json")
        if write_manifest:
            while manifest_path.exists() and not replace_existing:
                target = candidate(Path(out_path), ".gia", used, replace_existing)
                manifest_path = target.with_suffix(".manifest.json")
            if manifest_path.is_symlink() or manifest_path.is_dir():
                raise ValueError(f"清单位置不是普通文件 {manifest_path}")
        data, report = _checked(doc, node_exe=node_exe, fresh_ids=fresh_ids, **encode_options)
        report["path"] = str(target)
        plans.append((target, data, report, manifest_path))
    if not plans:
        raise ValueError("没有选择要导出的文件")
    staged = []
    try:
        for target, data, report, manifest_path in plans:
            staged.append((stage(target, data), target))
            if write_manifest:
                content = (json.dumps(report["manifest"], ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
                staged.append((stage(manifest_path, content), manifest_path))
                report["manifest_path"] = str(manifest_path)
        for temporary, target in staged:
            publish(temporary, target, replace_existing)
        for target, data, report, _ in plans:
            if hashlib.sha256(target.read_bytes()).hexdigest() != report["metrics"]["sha256"]:
                raise OSError(f"{target} 落盘后内容发生变化")
            if reports is not None:
                reports.append(report)
    finally:
        for temporary, _ in staged:
            temporary.unlink(missing_ok=True)
    return [target for target, _, _, _ in plans]

