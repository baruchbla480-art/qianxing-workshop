"""All 4 Asset Reimport & Packaging Error-Prevention Guards (Total Outline L547-550 & 9_Gemini Section 4.2.6).

  1. Delete one same-name part & reimport -> remaining same-name part keeps its local color (no cross-bleed).
  2. Rename source material -> preserve Blender hand-tuned material with side-by-side confirmation (no auto-overwrite).
  3. Model bytes unchanged, only texture/colorspace/converter config changed -> invalidate cache & verified badge.
  4. Package handoff audit -> check external links across ALL variants including currently INACTIVE variants!

License: GPL-3.0-or-later.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


def reimport_match_same_name_parts(
    existing_parts: list[dict[str, Any]],
    incoming_nodes: list[dict[str, Any]],
    *,
    pos_tol_m: float = 0.05,
) -> dict[str, Any]:
    """Guard #1: Two-tier GUID + spatial/local-ID matching so deleting one of two same-name windows never bleeds color onto the other."""
    matched: list[dict[str, Any]] = []
    unmatched_existing: list[dict[str, Any]] = []
    ambiguous: list[dict[str, Any]] = []
    used_incoming: set[int] = set()

    # Pass 1: exact local_file_id / node_uid match
    for ex in existing_parts:
        lid = ex.get("local_file_id")
        if lid is not None:
            cand = [i for i, inc in enumerate(incoming_nodes) if i not in used_incoming and inc.get("local_file_id") == lid]
            if len(cand) == 1:
                idx = cand[0]
                used_incoming.add(idx)
                matched.append({"existing_uid": ex["uid"], "incoming_index": idx, "method": "local_file_id", "preserved_color": ex.get("color")})
                continue

        # Pass 2: spatial proximity match among same-name candidates (prevents index shift bleed!)
        ex_name = ex.get("name")
        ex_pos = ex.get("location")
        same_name_cands = [i for i, inc in enumerate(incoming_nodes) if i not in used_incoming and inc.get("name") == ex_name]
        if len(same_name_cands) == 1 and ex_pos is not None and incoming_nodes[same_name_cands[0]].get("location") is not None:
            inc_pos = incoming_nodes[same_name_cands[0]]["location"]
            dist = sum((float(ex_pos[k]) - float(inc_pos[k])) ** 2 for k in range(3)) ** 0.5
            if dist <= pos_tol_m:
                idx = same_name_cands[0]
                used_incoming.add(idx)
                matched.append({"existing_uid": ex["uid"], "incoming_index": idx, "method": "name_and_position", "preserved_color": ex.get("color")})
            else:
                # Same name exists, but it is a DIFFERENT instance spatially -> DO NOT bleed color onto it!
                unmatched_existing.append({"existing_uid": ex["uid"], "name": ex_name, "reason": "deleted_in_source_spatial_mismatch"})
        elif len(same_name_cands) > 1 and ex_pos is not None:
            close = []
            for idx in same_name_cands:
                inc_pos = incoming_nodes[idx].get("location")
                if inc_pos is not None:
                    d = sum((float(ex_pos[k]) - float(inc_pos[k])) ** 2 for k in range(3)) ** 0.5
                    if d <= pos_tol_m:
                        close.append((d, idx))
            if len(close) == 1:
                idx = close[0][1]
                used_incoming.add(idx)
                matched.append({"existing_uid": ex["uid"], "incoming_index": idx, "method": "disambiguated_by_position", "preserved_color": ex.get("color")})
            else:
                ambiguous.append({"existing_uid": ex["uid"], "name": ex_name, "candidate_indices": same_name_cands})
        else:
            unmatched_existing.append({"existing_uid": ex["uid"], "name": ex_name, "reason": "not_found_in_incoming"})

    new_incoming = [i for i in range(len(incoming_nodes)) if i not in used_incoming]
    return {
        "matched": matched,
        "unmatched_existing": unmatched_existing,
        "ambiguous_relink": ambiguous,
        "new_incoming_indices": new_incoming,
    }


def reimport_preserve_material_rename(
    blender_materials: dict[str, dict[str, Any]],
    incoming_material_names: list[str],
) -> dict[str, Any]:
    """Guard #2: When source renames a material, preserve hand-tuned Blender material & surface side-by-side review."""
    incoming_set = set(incoming_material_names)
    preserved: list[str] = []
    disconnected_review: list[dict[str, Any]] = []

    for mat_name, meta in blender_materials.items():
        if mat_name in incoming_set:
            preserved.append(mat_name)
        else:
            disconnected_review.append({
                "blender_material": mat_name,
                "hand_tuned": bool(meta.get("hand_tuned", True)),
                "action": "PRESERVED_FOR_SIDE_BY_SIDE_CONFIRM",
                "candidates_in_incoming": sorted(incoming_set - set(blender_materials.keys())),
                "note": f"源材质名已变，保留手调材质 {mat_name}，不自动覆盖，等待并排确认重连",
            })

    return {
        "auto_overwritten": 0,
        "preserved_matched": preserved,
        "disconnected_for_confirm": disconnected_review,
    }


def compute_asset_dependency_fingerprint(
    mesh_bytes: bytes,
    *,
    texture_files: list[bytes] | None = None,
    color_space: str = "sRGB",
    converter_config: dict[str, Any] | None = None,
    previous_fingerprint: str | None = None,
) -> dict[str, Any]:
    """Guard #3: Hash mesh + texture bytes + colorspace + converter config so changing ANY invalidates cache & verified mark."""
    h = hashlib.sha256()
    h.update(b"MESH:")
    h.update(hashlib.sha256(mesh_bytes).digest())
    for idx, tb in enumerate(texture_files or []):
        h.update(f"TEX{idx}:".encode("ascii"))
        h.update(hashlib.sha256(tb).digest())
    h.update(f"CS:{color_space}".encode("utf-8"))
    h.update(json.dumps(converter_config or {}, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    digest = h.hexdigest()[:24]
    changed = previous_fingerprint is not None and previous_fingerprint != digest
    return {
        "fingerprint": digest,
        "changed": changed,
        "cache_invalidated": changed,
        "verified_badge_invalidated": changed,
    }


def audit_package_all_variants_links(
    variants: dict[str, dict[str, Any]],
    *,
    base_dir: str | Path,
) -> dict[str, Any]:
    """Guard #4: Check external resource links across ALL variants including INACTIVE variants (e.g. winter snow tiles)."""
    root = Path(base_dir)
    checked: list[dict[str, Any]] = []
    missing: list[dict[str, Any]] = []

    for vname, vdata in variants.items():
        active = bool(vdata.get("active", False))
        for ref in vdata.get("external_files") or []:
            rp = Path(ref)
            resolved = rp if rp.is_absolute() else (root / rp)
            exists = resolved.is_file()
            rec = {"variant": vname, "active": active, "ref": str(ref), "exists": exists}
            checked.append(rec)
            if not exists:
                missing.append(rec)

    return {
        "ok": len(missing) == 0,
        "total_links_checked": len(checked),
        "missing_count": len(missing),
        "missing_links": missing,
        "checked_inactive_variants": any(not r["active"] for r in checked),
    }
