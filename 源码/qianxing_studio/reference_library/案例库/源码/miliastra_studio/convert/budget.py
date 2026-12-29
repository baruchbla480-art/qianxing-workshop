"""Unified Budget & Semantic Host-Splitting Engine (estimate == actual, zero silent drops, single-part delta reconversion).

Pipeline order (Section 5.1 & Hard Nail #2):
  1. Expand every exportable part keeping `part_uid` & `source_part_name`.
  2. Verify native template bindings (blocks 404 unbound yellow-warning assets!).
  3. Enforce scale-50 split cap.
  4. Group semantically by `export_group` / `part_uid` into hosts (<= 999 decorations per host).
  5. Hard budget guard: NEVER silently deletes small or protected parts (`protect_small=True` / `locked`);
     if over budget, tries safe thin-rect coalescing (skipping `full_volume=True` voxels and protected parts),
     and if still over budget raises `BudgetExceededError` with exact shortfall and per-part breakdown!
  6. Incremental single-part re-conversion: `new_total = old_total - old_part + new_part` + exact host delta.

License: GPL-3.0-or-later.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..assets.library import OfflineAssetLibrary
from ..protocol.appearance import normalize_appearance
from ..protocol.gia_codec import (
    DECORATION_DOMAIN,
    ENTITY_DOMAIN,
    GiaDocument,
    export_gia_file,
    make_host_with_world_decorations,
)
from ..protocol.math3d import blender_to_native_pos, blender_to_native_rot_deg, blender_to_native_scale
from ..protocol.specs import HOST_PREFAB_ID, MAX_DECORATIONS_PER_HOST, PREFAB_ID_TO_PRIMITIVE, TRIANGLE_PATCH_PREFAB_ID
from .mesh_ops import coalesce_thin_rects_safe, enforce_scale50_cap


class BudgetExceededError(ValueError):
    def __init__(self, message: str, *, breakdown: dict[str, Any]):
        super().__init__(message)
        self.breakdown = breakdown


class UnboundAssetExportError(ValueError):
    def __init__(self, message: str, *, unbound_items: list[dict[str, Any]]):
        super().__init__(message)
        self.unbound_items = unbound_items


@dataclass
class UnifiedBudgetPlan:
    total_decorations: int
    host_count: int
    per_host_counts: list[int]
    per_part_counts: dict[str, int]
    hosts: list[dict[str, Any]]
    source_mapping: dict[int, str]  # decoration_guid -> source_part_id
    warnings: list[str] = field(default_factory=list)
    parent_scale: float = 1.0


def build_unified_budget_plan(
    expanded_items: list[dict[str, Any]],
    *,
    max_total_budget: int | None = None,
    max_per_host: int = MAX_DECORATIONS_PER_HOST,
    parent_scale: float = 1.0,
    asset_library: OfflineAssetLibrary | None = None,
    allow_safe_coalesce: bool = True,
) -> UnifiedBudgetPlan:
    """Single canonical budget & host-packing operator used identically for estimation AND actual GIA export."""
    if not expanded_items:
        raise ValueError("Cannot build budget plan from 0 exportable items")

    # 1. Binding guard: block 404 unbound yellow-warning native assets before spending effort
    unbound: list[dict[str, Any]] = []
    for item in expanded_items:
        tid = item.get("template_id")
        if tid is None:
            unbound.append({"name": item.get("name"), "source_part_id": item.get("source_part_id"), "reason": "template_id is None (unbound)"})
            continue
        tid_int = int(tid)
        if tid_int in PREFAB_ID_TO_PRIMITIVE or tid_int in (HOST_PREFAB_ID, TRIANGLE_PATCH_PREFAB_ID):
            continue
        if asset_library is not None:
            chk = asset_library.check_export_binding(tid_int)
            if not chk["exportable"]:
                unbound.append({"name": item.get("name"), "template_id": tid_int, "reason": chk["reason"]})
    if unbound:
        raise UnboundAssetExportError(
            f"检测到 {len(unbound)} 个未绑定素材，导出前须换件或补绑定",
            unbound_items=unbound,
        )

    # 2. Enforce scale-50 split cap
    capped = enforce_scale50_cap(expanded_items, parent_scale=parent_scale)

    # 3. Over-budget check: attempt ONLY safe thin-rect coalescing (skipping protected/small & full_volume voxels!)
    if max_total_budget is not None and len(capped) > max_total_budget and allow_safe_coalesce:
        protected = [it for it in capped if it.get("protect_small") or it.get("locked")]
        coalescable = [it for it in capped if not (it.get("protect_small") or it.get("locked"))]
        capped = protected + coalesce_thin_rects_safe(coalescable)

    per_part: dict[str, int] = {}
    for it in capped:
        pid = str(it.get("source_part_id") or it.get("name") or "default")
        per_part[pid] = per_part.get(pid, 0) + 1

    # 4. Hard budget refusal (NEVER silently drops small or protected parts!)
    if max_total_budget is not None and len(capped) > max_total_budget:
        shortfall = len(capped) - max_total_budget
        raise BudgetExceededError(
            f"预算不足：实际需要 {len(capped)} 件，预算上限 {max_total_budget} 件（超出 {shortfall} 件）；已拒绝静默丢弃小件",
            breakdown={
                "required": len(capped),
                "budget": max_total_budget,
                "shortfall": shortfall,
                "per_part_counts": per_part,
                "protected_count": sum(1 for it in capped if it.get("protect_small") or it.get("locked")),
            },
        )

    # 5. Semantic host packing by export_group -> keeps semantic groups intact whenever <= max_per_host
    by_group: dict[str, list[dict[str, Any]]] = {}
    for it in capped:
        grp = str(it.get("export_group") or it.get("source_part_id") or "default")
        by_group.setdefault(grp, []).append(it)

    hosts: list[dict[str, Any]] = []
    cur_dec_guid = DECORATION_DOMAIN
    cur_host_guid = ENTITY_DOMAIN + 1
    source_mapping: dict[int, str] = {}

    for grp_name, items in by_group.items():
        # Split only if a single semantic group itself exceeds max_per_host
        for chunk_idx in range(0, len(items), max_per_host):
            chunk = items[chunk_idx : chunk_idx + max_per_host]
            hname = grp_name if chunk_idx == 0 else f"{grp_name}_part{chunk_idx // max_per_host + 1}"
            assigned = []
            for it in chunk:
                rec = copy.deepcopy(it)
                rec["guid"] = cur_dec_guid
                source_mapping[cur_dec_guid] = str(it.get("source_part_id") or it.get("name") or grp_name)
                cur_dec_guid += 1
                assigned.append(rec)
            hosts.append({
                "host_guid": cur_host_guid,
                "host_name": hname,
                "export_group": grp_name,
                "parent_scale": parent_scale,
                "items": assigned,
            })
            cur_host_guid += 1

    return UnifiedBudgetPlan(
        total_decorations=len(capped),
        host_count=len(hosts),
        per_host_counts=[len(h["items"]) for h in hosts],
        per_part_counts=per_part,
        hosts=hosts,
        source_mapping=source_mapping,
        parent_scale=parent_scale,
    )


def reconvert_single_part_delta(
    previous_plan: UnifiedBudgetPlan,
    part_id: str,
    new_part_items: list[dict[str, Any]],
    *,
    max_total_budget: int | None = None,
    max_per_host: int = MAX_DECORATIONS_PER_HOST,
) -> tuple[UnifiedBudgetPlan, dict[str, Any]]:
    """Hard Nail #2: Reconvert ONLY `part_id` and recompute `new_total = old_total - old_part + new_part` incrementally."""
    old_part_count = previous_plan.per_part_counts.get(part_id, 0)
    preserved_items: list[dict[str, Any]] = []
    for h in previous_plan.hosts:
        for it in h["items"]:
            if str(it.get("source_part_id")) != part_id:
                preserved_items.append(copy.deepcopy(it))

    tagged_new = []
    for it in new_part_items:
        r = copy.deepcopy(it)
        r["source_part_id"] = part_id
        tagged_new.append(r)

    new_plan = build_unified_budget_plan(
        preserved_items + tagged_new,
        max_total_budget=max_total_budget,
        max_per_host=max_per_host,
        parent_scale=previous_plan.parent_scale,
    )
    delta_info = {
        "changed_part_id": part_id,
        "old_total": previous_plan.total_decorations,
        "old_part_count": old_part_count,
        "new_part_count": new_plan.per_part_counts.get(part_id, 0),
        "new_total": new_plan.total_decorations,
        "formula_verified": new_plan.total_decorations == (previous_plan.total_decorations - old_part_count + new_plan.per_part_counts.get(part_id, 0)),
        "host_delta": new_plan.host_count - previous_plan.host_count,
    }
    return new_plan, delta_info


def export_budget_plan_to_gia(
    plan: UnifiedBudgetPlan,
    out_path: str | Path,
    *,
    export_name: str = "miliastra_studio_export",
    mode: str = "grouped_hosts",
) -> dict[str, Any]:
    """Export a UnifiedBudgetPlan directly to .gia using the exact same item list that produced the estimate."""
    entities = []
    for h in plan.hosts:
        ps = float(h["parent_scale"])
        world_decs = []
        for it in h["items"]:
            pos_n = blender_to_native_pos(it.get("location", (0.0, 0.0, 0.0)))
            rot_n = blender_to_native_rot_deg(it.get("rotation_euler", (0.0, 0.0, 0.0)))
            scl_bl = it.get("world_scale_blender") or it.get("size") or (1.0, 1.0, 1.0)
            scl_n = blender_to_native_scale(scl_bl)
            app = it.get("appearance")
            if app is None and it.get("color_rgb") is not None:
                app = {"color": int(it["color_rgb"])}
            world_decs.append({
                "guid": it["guid"],
                "name": it.get("name", f"Dec_{it['guid']}"),
                "template_id": int(it["template_id"]),
                "position": pos_n,
                "rotation": rot_n,
                "scale": scl_n,
                "collision": bool(it.get("collision", True)),
                "climbable": bool(it.get("climbable", False)),
                "appearance": normalize_appearance(app),
                "source_id": it.get("source_part_id"),
            })
        entities.append(
            make_host_with_world_decorations(
                host_guid=int(h["host_guid"]),
                host_name=str(h["host_name"]),
                host_scale=(ps, ps, ps),
                world_decorations=world_decs,
                kind="prefab" if mode in ("prefab", "dynamic_auto_assemble") else "grouped_host",
            )
        )

    doc = GiaDocument(export_name=export_name, mode=mode, entities=entities)
    p = export_gia_file(doc, out_path)
    return {
        "gia_path": str(p),
        "status_label": "离线已验待校验，游戏未验",
        "estimated_decorations": plan.total_decorations,
        "exported_decorations": sum(len(e.decorations) for e in entities),
        "estimate_matches_actual": plan.total_decorations == sum(len(e.decorations) for e in entities),
        "host_count": len(entities),
        "source_mapping": dict(plan.source_mapping),
    }
