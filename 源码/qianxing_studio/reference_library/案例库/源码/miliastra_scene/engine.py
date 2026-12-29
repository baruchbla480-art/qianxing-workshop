"""Single formal write path for miliastra-scene projects.

Guarantees:
  - Optimistic concurrency via expected_revision (rejects stale edits & stale shot tags).
  - Operation idempotency via operation_id (prevents duplicate execution).
  - Ownership & management enforcement (generated vs protected vs readonly_ref).
  - Atomic save via temp file + fsync + os.replace, plus immutable revision snapshots.
  - Full-revision disaster rollback AND selective/partial local undo with dependency conflict detection.
  - Unambiguous object targeting (part_id -> owner_id, shot_tag -> owner_id, duplicate-name ambiguity error).
"""
from __future__ import annotations

import base64
import copy
import datetime
import hashlib
import json
import os
import re
import time
import uuid
from pathlib import Path
from typing import Any, Iterable

from .io_safety import (
    PathConflictError,
    _is_within_dir,
    assert_no_path_overlap,
    assert_not_managed_snapshot_target,
    atomic_write_bytes,
    atomic_write_json,
    canonical_key,
    exclusive_file_lock,
    recover_paired_commit,
    sha256_bytes,
)
from .parametric import CompiledScene, ParametricConstraintError, compile_scene
from .schema import ALLOWED_PARAM_KEYS_BY_KIND, VALID_MANAGEMENT, SchemaError, clone_doc, make_empty_scene, validate_scene_doc

REF_PATTERN = re.compile(r"@ref\[([^\]]+)\]")


class EditConflictError(RuntimeError):
    def __init__(self, message: str, *, code: str = "EDIT_CONFLICT", details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


def _utc_now() -> str:
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _atomic_write_json(path: Path, data: Any) -> bytes:
    return atomic_write_json(path, data)


def revisions_dir(scene_path: Path) -> Path:
    return scene_path.parent / "revisions"


def _doc_lineage(doc: dict[str, Any]) -> str:
    lid = str(doc.get("lineage_id") or "").strip()
    if lid:
        return lid
    return f"legacy_{doc.get('project_id', 'unknown')}"


def _scene_lock_path(scene_path: Path) -> Path:
    key_hash = hashlib.sha1(canonical_key(scene_path).encode("utf-8")).hexdigest()[:10]
    return scene_path.parent / ".miliastra_history" / ".locks" / f"{scene_path.stem}_{key_hash}.lock"


_CANONICAL_REV_RE = re.compile(r"^rev_\d{4}\.json$")


def _scene_tx_dir(scene_path: Path) -> Path:
    return scene_path.parent / ".miliastra_history" / ".tx"


def _scene_tx_path(scene_path: Path) -> Path:
    """A legal scene filename is already a legal basename. Preserve Unicode and punctuation."""
    return _scene_tx_dir(scene_path) / f"{scene_path.name}.pending.json"


def _find_pending_scene_tx_files(scene_path: Path) -> list[Path]:
    """Locate current (v2) AND any legacy (v1 path-hashed) pending tx journals matching scene_path.name."""
    tx_dir = _scene_tx_dir(scene_path)
    if not tx_dir.is_dir():
        return []
    found: list[Path] = []
    primary = _scene_tx_path(scene_path)
    # Older v2 journals replaced every non-ASCII character with an underscore.
    # A shared legacy basename is never proof of ownership.
    legacy_name = re.sub(r"[^A-Za-z0-9_\-\.]", "_", scene_path.name) + ".pending.json"
    legacy_v1 = re.compile(re.escape(scene_path.stem)+r"_[0-9a-f]{10}\.pending\.json$", re.I)
    for cand in sorted(tx_dir.glob("*.pending.json")):
        if cand != primary and cand.name != legacy_name and not legacy_v1.fullmatch(cand.name):
            continue
        try:
            tx = json.loads(cand.read_text(encoding="utf-8"))
            rec_file = tx.get("scene_file") or Path(str(tx.get("scene_path") or "")).name
            if not rec_file or tx.get("schema") not in {"miliastra-scene-commit-tx.v1","miliastra-scene-commit-tx.v2"}:
                raise ValueError("Missing owner or unknown journal schema")
        except (OSError, TypeError, AttributeError, ValueError) as exc:
            raise EditConflictError(f"Cannot verify pending journal {cand}. Preserving it.",
                                    code="SCENE_TX_UNVERIFIED") from exc
        if os.path.normcase(rec_file) == os.path.normcase(scene_path.name):
            found.append(cand)
        elif cand == primary:
            raise EditConflictError(f"Pending journal {cand} belongs to another scene. Preserving it.",
                                    code="SCENE_TX_OWNER_MISMATCH")
    if len(found) > 1:
        raise EditConflictError("More than one pending journal claims this scene. Preserving all.",
                                code="SCENE_TX_AMBIGUOUS")
    return found


def _resolve_tx_local_path(proj_root: Path, rel_val: str | None, legacy_abs: str | None) -> Path | None:
    """Resolve a scene-tx artifact strictly inside proj_root; NEVER follow absolute paths into another directory."""
    proj_resolved = proj_root.resolve()
    rel_clean: str | None = None
    if rel_val:
        rel_clean = str(rel_val)
    elif legacy_abs:
        parts = Path(str(legacy_abs)).parts
        lower_parts = [p.lower() for p in parts]
        for marker in (".miliastra_history", "revisions"):
            if marker in lower_parts:
                idx = lower_parts.index(marker)
                rel_clean = Path(*parts[idx:]).as_posix()
                break
    if not rel_clean:
        return None
    cand = (proj_resolved / rel_clean).resolve()
    if not _is_within_dir(cand, proj_resolved):
        raise EditConflictError(
            f"Pending scene transaction path escapes project root {proj_resolved}: {rel_clean!r}",
            code="SCENE_TX_PATH_ESCAPE",
        )
    return cand


def _owned_mirror_revision(path: Path, prior_owner: bytes | None) -> bool:
    """Only reclaim copies that can be tied to the previous mirror owner and its index."""
    if not prior_owner or not _CANONICAL_REV_RE.fullmatch(path.name):
        return False
    try:
        owner = json.loads(prior_owner)
        raw = path.read_bytes()
        doc = json.loads(raw)
        name = owner["scene_file"]
        lineage = owner["lineage_id"]
        revision = int(doc["revision"])
        if (owner.get("schema") != "miliastra-revisions-owner.v1"
                or doc.get("schema_version") != "miliastra-scene.v1"
                or doc.get("project_id") != owner["project_id"]
                or _doc_lineage(doc) != lineage or Path(name).name != name
                or path.name != f"rev_{revision:04d}.json"):
            return False
        hist = path.parent.parent / ".miliastra_history"
        index = hist / f"{Path(name).stem}__{lineage}" / ".index.json"
        if not _is_within_dir(index, hist):
            return False
        saved = json.loads(index.read_bytes())
        entry = saved["revisions"][str(revision)]
        return (saved["project_id"] == owner["project_id"] and saved["lineage_id"] == lineage
                and saved["scene_file"] == name and entry["file"] == path.name
                and entry["sha256"] in (sha256_bytes(raw), _sha256_text_canonical(raw)))
    except (AttributeError, ValueError, OSError, KeyError, TypeError, OverflowError):
        return False


def _prune_old_mirror_revisions(
    rdir: Path,
    *,
    keep_name: str,
    prior_owner: bytes | None,
) -> list[str]:
    """Remove only canonical managed revision snapshots (rev_XXXX.json) from prior lineages; preserve foreign notes."""
    removed: list[str] = []
    if not rdir.is_dir():
        return removed
    for old_rev in rdir.glob("rev_*.json"):
        if old_rev.name == keep_name:
            continue
        if not _owned_mirror_revision(old_rev, prior_owner):
            continue
        try:
            old_rev.unlink()
            removed.append(old_rev.name)
        except OSError:
            pass
    return removed


def _lf_bytes(raw: bytes) -> bytes:
    """Normalize CRLF line endings to LF for cross-platform JSON text integrity checks."""
    return raw.replace(b"\r\n", b"\n")


def _sha256_text_canonical(raw: bytes) -> str:
    return sha256_bytes(_lf_bytes(raw))


def _b64_encode_opt(raw: bytes | None) -> str | None:
    if raw is None:
        return None
    return base64.b64encode(raw).decode("ascii")


def _b64_decode_opt(val: str | None) -> bytes | None:
    if val is None:
        return None
    return base64.b64decode(val.encode("ascii"))


def history_dir_for(scene_path: Path, doc: dict[str, Any]) -> Path:
    return scene_path.parent / ".miliastra_history" / f"{scene_path.stem}__{_doc_lineage(doc)}"


def _mirror_owner_path(scene_path: Path) -> Path:
    return revisions_dir(scene_path) / ".owner.json"


def _can_use_mirror(scene_path: Path, doc: dict[str, Any], *, allow_reclaim_same_file: bool = False) -> tuple[bool, bool]:
    """Return (can_write_mirror, needs_clear_old_revs) for human-friendly revisions/ mirror."""
    rdir = revisions_dir(scene_path)
    owner_p = _mirror_owner_path(scene_path)
    lineage = _doc_lineage(doc)
    if owner_p.exists():
        try:
            owner = json.loads(owner_p.read_text(encoding="utf-8"))
        except Exception:
            return False, False
        if owner.get("scene_file") == scene_path.name:
            if owner.get("project_id") == doc["project_id"] and owner.get("lineage_id") == lineage:
                return True, False
            if allow_reclaim_same_file:
                return True, True
        return False, False

    if not rdir.exists():
        return True, False

    existing_revs = sorted(rdir.glob("rev_*.json"))
    if not existing_revs:
        return True, False
    try:
        sample = json.loads(existing_revs[0].read_text(encoding="utf-8"))
    except Exception:
        return False, False
    if sample.get("project_id") == doc["project_id"] and _doc_lineage(sample) == lineage:
        return True, False
    if allow_reclaim_same_file and scene_path.name == "scene.json":
        return True, True
    return False, False


def _mirror_owner_bytes(scene_path: Path, doc: dict[str, Any]) -> bytes:
    owner_doc = {
        "schema": "miliastra-revisions-owner.v1",
        "scene_file": scene_path.name,
        "project_id": doc["project_id"],
        "lineage_id": _doc_lineage(doc),
    }
    return json.dumps(owner_doc, ensure_ascii=False, indent=2).encode("utf-8")


def _write_mirror_owner(scene_path: Path, doc: dict[str, Any]) -> bytes:
    raw = _mirror_owner_bytes(scene_path, doc)
    atomic_write_bytes(_mirror_owner_path(scene_path), raw)
    return raw


def _ensure_baseline_snapshot_locked(scene_path: Path, doc: dict[str, Any]) -> Path:
    """Write-ahead ensure immutable snapshot & index entry exist for doc under lock."""
    hdir = history_dir_for(scene_path, doc)
    rev = int(doc["revision"])
    snap_path = hdir / f"rev_{rev:04d}.json"
    index_path = hdir / ".index.json"
    raw = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    digest = _sha256_text_canonical(raw)

    assert_no_path_overlap(
        [scene_path],
        [snap_path, index_path],
        allow_managed_history=True,
        context="save baseline snapshot",
    )

    if not snap_path.exists():
        atomic_write_bytes(snap_path, raw)
    else:
        existing_bytes = snap_path.read_bytes()
        if _lf_bytes(existing_bytes) != _lf_bytes(raw):
            # Verify whether it's an identical semantic doc with different formatting vs genuine mismatch
            try:
                existing_doc = json.loads(existing_bytes.decode("utf-8"))
            except Exception:
                existing_doc = None
            if existing_doc != doc:
                # Baseline already exists from earlier commit; keep existing immutable snapshot intact,
                # and compute canonical digest from existing bytes for index consistency.
                digest = _sha256_text_canonical(existing_bytes)
            else:
                digest = _sha256_text_canonical(existing_bytes)

    index_doc: dict[str, Any]
    if index_path.exists():
        index_doc = json.loads(index_path.read_text(encoding="utf-8"))
    else:
        index_doc = {
            "schema": "miliastra-history-index.v1",
            "scene_file": scene_path.name,
            "project_id": doc["project_id"],
            "lineage_id": _doc_lineage(doc),
            "revisions": {},
        }
    if str(rev) not in index_doc.setdefault("revisions", {}):
        index_doc["revisions"][str(rev)] = {
            "file": snap_path.name,
            "sha256": digest,
            "revision": rev,
            "project_id": doc["project_id"],
            "lineage_id": _doc_lineage(doc),
        }
        atomic_write_json(index_path, index_doc)

    can_mirror, _ = _can_use_mirror(scene_path, doc, allow_reclaim_same_file=False)
    if can_mirror:
        owner_p = _mirror_owner_path(scene_path)
        if not owner_p.exists():
            _write_mirror_owner(scene_path, doc)
        mpath = revisions_dir(scene_path) / f"rev_{rev:04d}.json"
        if not mpath.exists():
            atomic_write_bytes(mpath, raw)
    return snap_path


def _archive_pre_overwrite_workcopy_locked(
    scene_path: Path,
    old_raw: bytes,
    old_doc: dict[str, Any] | None,
) -> Path:
    """Durably archive & verify the live file before --overwrite rebuild.

    Never swallows I/O or verification errors: if the live workcopy cannot be saved and verified,
    raises immediately so the caller aborts without touching scene_path or its history.
    """
    raw_sha = sha256_bytes(old_raw)
    canon_sha = _sha256_text_canonical(old_raw)
    ts = f"{datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{time.time_ns() % 1_000_000:06d}"

    if isinstance(old_doc, dict) and old_doc.get("schema_version") and old_doc.get("project_id") and old_doc.get("revision") is not None:
        rev = int(old_doc["revision"])
        snap_path = _ensure_baseline_snapshot_locked(scene_path, old_doc)
        hdir = history_dir_for(scene_path, old_doc)
        index_path = hdir / ".index.json"

        # Check whether the immutable rev snapshot ALREADY holds this exact working copy
        snap_bytes = snap_path.read_bytes()
        snap_matches = False
        if _lf_bytes(snap_bytes) == _lf_bytes(old_raw):
            snap_matches = True
        else:
            try:
                snap_matches = json.loads(snap_bytes.decode("utf-8")) == old_doc
            except Exception:
                snap_matches = False

        if snap_matches:
            # Independently verify snapshot integrity against index before allowing overwrite
            idx = json.loads(index_path.read_text(encoding="utf-8"))
            entry = (idx.get("revisions") or {}).get(str(rev)) or {}
            if not entry.get("sha256") or _sha256_text_canonical(snap_bytes) != entry["sha256"]:
                raise EditConflictError(
                    f"Pre-overwrite archive verification failed for {snap_path}; refusing overwrite.",
                    code="ARCHIVE_VERIFICATION_FAILED",
                    details={"snapshot": str(snap_path), "revision": rev},
                )
            return snap_path

        # Existing rev snapshot had earlier content -> preserve the unarchived manual workcopy verbatim!
        backup_path = hdir / f"workcopy_before_overwrite_rev_{rev:04d}_{ts}_{raw_sha[:8]}.json"
        assert_no_path_overlap(
            [scene_path, snap_path],
            [backup_path],
            allow_managed_history=True,
            context="archive pre-overwrite workcopy",
        )
        atomic_write_bytes(backup_path, old_raw)
        if not backup_path.exists() or sha256_bytes(backup_path.read_bytes()) != raw_sha:
            raise EditConflictError(
                f"Failed to verify pre-overwrite workcopy backup at {backup_path}; refusing overwrite.",
                code="ARCHIVE_VERIFICATION_FAILED",
                details={"backup": str(backup_path)},
            )
        idx = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {
            "schema": "miliastra-history-index.v1",
            "scene_file": scene_path.name,
            "project_id": old_doc["project_id"],
            "lineage_id": _doc_lineage(old_doc),
            "revisions": {},
        }
        idx.setdefault("pre_overwrite_backups", []).append({
            "file": backup_path.name,
            "sha256": canon_sha,
            "raw_sha256": raw_sha,
            "revision": rev,
            "backed_up_at": _utc_now(),
            "reason": "unarchived_workcopy_differs_from_saved_revision_snapshot",
        })
        atomic_write_json(index_path, idx)
        return backup_path

    # Existing file is not a valid miliastra-scene document (e.g. corrupted JSON): still archive verbatim!
    bdir = scene_path.parent / ".miliastra_history" / ".overwrite_backups"
    backup_path = bdir / f"{scene_path.stem}_before_overwrite_{ts}_{raw_sha[:8]}.bak.json"
    assert_no_path_overlap(
        [scene_path],
        [backup_path],
        allow_managed_history=True,
        context="archive raw file before overwrite",
    )
    atomic_write_bytes(backup_path, old_raw)
    if not backup_path.exists() or sha256_bytes(backup_path.read_bytes()) != raw_sha:
        raise EditConflictError(
            f"Failed to verify raw backup at {backup_path}; refusing overwrite.",
            code="ARCHIVE_VERIFICATION_FAILED",
            details={"backup": str(backup_path)},
        )
    return backup_path


def _recover_pending_scene_commit_locked(scene_path: Path) -> dict[str, Any] | None:
    """Recover an interrupted write-ahead scene commit strictly inside `scene_path.parent`.

    - Finds both v2 (`scene.json.pending.json`) and relocated legacy v1 (`scene_<oldhash>.pending.json`) journals.
    - Resolves EVERY path strictly relative to `scene_path.parent` so a copied/moved directory B recovers locally
      and NEVER touches directory A!
    - Strictly acts ONLY on artifacts whose SHA-256 hashes match the journal, so unknown/untracked conflicting
      snapshot files are NEVER deleted automatically.
    """
    tx_files = _find_pending_scene_tx_files(scene_path)
    if not tx_files:
        return None

    proj_root = scene_path.parent.resolve()
    last_result: dict[str, Any] | None = None
    for tx_path in tx_files:
        tx = json.loads(tx_path.read_text(encoding="utf-8"))
        cur_scene_sha = _sha256_text_canonical(scene_path.read_bytes()) if scene_path.exists() else None
        target_scene_sha = tx.get("target_scene_sha256")
        origin_dir = tx.get("origin_dir") or (Path(str(tx["scene_path"])).parent if tx.get("scene_path") else None)
        relocated = bool(origin_dir) and canonical_key(origin_dir) != canonical_key(proj_root)

        # A mismatch with the new scene alone does not imply the old scene is still
        # present. The user may have edited it after a successful interrupted save.
        if cur_scene_sha != target_scene_sha:
            if "prior_scene_sha256" in tx:
                changed = cur_scene_sha != tx["prior_scene_sha256"]
            elif cur_scene_sha is not None:
                # Legacy journals did not record the prior digest. The live revision
                # cannot already be the committed one with different bytes.
                live = json.loads(scene_path.read_bytes())
                changed = (int(live.get("revision", -1)) == int(tx["new_revision"]) and
                           (not tx.get("lineage_id") or tx["lineage_id"] == _doc_lineage(live)))
            else:
                changed = False
            if changed:
                raise EditConflictError(f"Live workcopy changed after an interrupted save: {scene_path}. "
                                        "Preserving the current file, journal and all snapshots.",
                                        code="SCENE_TX_WORKCOPY_CHANGED")

        # Validate the entire set before changing even the first mirror. This prevents
        # partial cleanup on an incomplete copy or a manually repaired history index.
        mirror_snap_p = _resolve_tx_local_path(proj_root, tx.get("mirror_snap_rel"), tx.get("mirror_snap_path"))
        owner_p = _resolve_tx_local_path(proj_root, tx.get("owner_rel"), tx.get("owner_path"))
        index_p = _resolve_tx_local_path(proj_root, tx.get("index_rel"), tx.get("index_path"))
        snap_p = _resolve_tx_local_path(proj_root, tx.get("snap_rel"), tx.get("snap_path"))
        rev_name = f"rev_{int(tx['new_revision']):04d}.json"
        if (snap_p is None or snap_p.name != rev_name or snap_p.parent.parent != proj_root/".miliastra_history"
                or not snap_p.parent.name.startswith(scene_path.stem+"__")
                or (tx.get("lineage_id") and snap_p.parent.name != f"{scene_path.stem}__{tx['lineage_id']}")
                or index_p != snap_p.parent/".index.json"
                or (mirror_snap_p is not None and mirror_snap_p != revisions_dir(scene_path)/rev_name)
                or (owner_p is not None and owner_p != _mirror_owner_path(scene_path))):
            raise EditConflictError(f"Pending artifacts do not match {scene_path}. Preserving all files.",
                                    code="SCENE_TX_EVIDENCE_CONFLICT")
        for member, target, encoded in (
            (mirror_snap_p, tx.get("target_mirror_snap_sha256"), tx.get("prior_mirror_snap_b64")),
            (owner_p, tx.get("target_owner_sha256"), tx.get("prior_owner_b64")),
            (index_p, tx.get("target_index_sha256"), tx.get("prior_index_b64")),
            (snap_p, tx.get("target_snap_sha256"), None),
        ):
            if member is None:
                continue
            prior = _b64_decode_opt(encoded)
            allowed = {target}
            if prior is not None and cur_scene_sha != target_scene_sha:
                allowed.add(_sha256_text_canonical(prior))
            if ((member.exists() and _sha256_text_canonical(member.read_bytes()) not in allowed)
                    or (not member.exists() and cur_scene_sha == target_scene_sha)):
                raise EditConflictError(f"Unverified history artifact {member}. Preserving all files.",
                                        code="SCENE_TX_EVIDENCE_CONFLICT")

        if cur_scene_sha == target_scene_sha:
            if tx.get("is_overwrite_recreate") and tx.get("can_mirror") and tx.get("needs_clear"):
                rdir = revisions_dir(scene_path)
                keep_name = f"rev_{int(tx['new_revision']):04d}.json"
                _prune_old_mirror_revisions(
                    rdir,
                    keep_name=keep_name,
                    prior_owner=_b64_decode_opt(tx.get("prior_owner_b64")),
                )
            tx_path.unlink(missing_ok=True)
            last_result = {"recovered": True, "action": "finalized_committed_scene", "relocated": relocated}
            continue

        if mirror_snap_p is not None:
            prior_m = _b64_decode_opt(tx.get("prior_mirror_snap_b64"))
            target_m_sha = tx.get("target_mirror_snap_sha256")
            if prior_m is not None:
                if not mirror_snap_p.exists() or _sha256_text_canonical(mirror_snap_p.read_bytes()) == target_m_sha:
                    atomic_write_bytes(mirror_snap_p, prior_m)
            elif mirror_snap_p.exists() and _sha256_text_canonical(mirror_snap_p.read_bytes()) == target_m_sha:
                mirror_snap_p.unlink()

        if owner_p is not None and tx.get("touched_owner"):
            prior_o = _b64_decode_opt(tx.get("prior_owner_b64"))
            target_o_sha = tx.get("target_owner_sha256")
            if prior_o is not None:
                if not owner_p.exists() or _sha256_text_canonical(owner_p.read_bytes()) == target_o_sha:
                    atomic_write_bytes(owner_p, prior_o)
            elif owner_p.exists() and _sha256_text_canonical(owner_p.read_bytes()) == target_o_sha:
                owner_p.unlink()

        if index_p is not None:
            prior_idx = _b64_decode_opt(tx.get("prior_index_b64"))
            target_idx_sha = tx.get("target_index_sha256")
            if prior_idx is not None:
                if not index_p.exists() or _sha256_text_canonical(index_p.read_bytes()) == target_idx_sha:
                    atomic_write_bytes(index_p, prior_idx)
            elif index_p.exists() and _sha256_text_canonical(index_p.read_bytes()) == target_idx_sha:
                index_p.unlink()

        if snap_p is not None and not tx.get("snap_existed_before", False):
            if snap_p.exists() and _sha256_text_canonical(snap_p.read_bytes()) == tx.get("target_snap_sha256"):
                snap_p.unlink()

        tx_path.unlink(missing_ok=True)
        last_result = {"recovered": True, "action": "rolled_back_uncommitted_scene", "relocated": relocated}
    return last_result


def recover_pending_scene_commit(scene_path: str | Path) -> dict[str, Any] | None:
    """Fast no-op when no pending scene commit journal exists; otherwise recovers locally under exclusive lock."""
    path = Path(scene_path).resolve()
    if not _find_pending_scene_tx_files(path):
        return None
    with exclusive_file_lock(_scene_lock_path(path)):
        return _recover_pending_scene_commit_locked(path)


def _commit_scene_atomic_locked(
    scene_path: Path,
    new_doc: dict[str, Any],
    *,
    baseline_doc: dict[str, Any] | None = None,
    is_overwrite_recreate: bool = False,
) -> Path:
    """Crash-safe write-ahead snapshot commit with transaction journal.

    Writes journal -> snapshot + index + mirror -> live scene.json LAST -> clears journal.
    - If ANY step raises (e.g. PermissionError on snapshot, mirror owner, or scene.json), rolls back
      uncommitted artifacts so scene.json, index, mirror owner, and revisions stay strictly consistent.
    - If the process exits abruptly (os._exit / power loss) at ANY point, the next load/edit/rollback
      recovers cleanly via `.pending.json` without ever deleting unknown conflicting snapshot files.
    """
    _recover_pending_scene_commit_locked(scene_path)

    if baseline_doc is not None and not is_overwrite_recreate:
        _ensure_baseline_snapshot_locked(scene_path, baseline_doc)

    new_rev = int(new_doc["revision"])
    hdir = history_dir_for(scene_path, new_doc)
    snap_path = hdir / f"rev_{new_rev:04d}.json"
    index_path = hdir / ".index.json"
    tx_path = _scene_tx_path(scene_path)
    new_bytes = json.dumps(new_doc, ensure_ascii=False, indent=2).encode("utf-8")
    new_sha = _sha256_text_canonical(new_bytes)

    assert_no_path_overlap(
        [scene_path],
        [snap_path, index_path, tx_path],
        allow_managed_history=True,
        context="commit scene snapshot",
    )

    snap_existed_before = snap_path.exists()
    if snap_existed_before and _lf_bytes(snap_path.read_bytes()) != _lf_bytes(new_bytes):
        raise EditConflictError(
            f"Revision snapshot {snap_path} already exists with different content.",
            code="SNAPSHOT_CONFLICT",
            details={"snapshot": str(snap_path), "revision": new_rev},
        )

    old_index_bytes = index_path.read_bytes() if index_path.exists() else None
    if old_index_bytes is not None:
        index_doc = json.loads(old_index_bytes.decode("utf-8"))
    else:
        index_doc = {
            "schema": "miliastra-history-index.v1",
            "scene_file": scene_path.name,
            "project_id": new_doc["project_id"],
            "lineage_id": _doc_lineage(new_doc),
            "revisions": {},
        }
    index_doc.setdefault("revisions", {})[str(new_rev)] = {
        "file": snap_path.name,
        "sha256": new_sha,
        "revision": new_rev,
        "project_id": new_doc["project_id"],
        "lineage_id": _doc_lineage(new_doc),
    }
    new_index_bytes = json.dumps(index_doc, ensure_ascii=False, indent=2).encode("utf-8")
    new_index_sha = _sha256_text_canonical(new_index_bytes)

    can_mirror, needs_clear = _can_use_mirror(
        scene_path, new_doc, allow_reclaim_same_file=is_overwrite_recreate
    )
    owner_p = _mirror_owner_path(scene_path)
    mpath = revisions_dir(scene_path) / f"rev_{new_rev:04d}.json"
    old_owner_bytes: bytes | None = owner_p.read_bytes() if (can_mirror and owner_p.exists()) else None
    new_owner_bytes = _mirror_owner_bytes(scene_path, new_doc)
    new_owner_sha = _sha256_text_canonical(new_owner_bytes)
    will_write_owner = can_mirror and (is_overwrite_recreate or not owner_p.exists())
    old_mirror_snap_bytes: bytes | None = mpath.read_bytes() if (can_mirror and mpath.exists()) else None
    will_write_mirror_snap = can_mirror and (is_overwrite_recreate or not mpath.exists())

    if will_write_mirror_snap:
        if old_mirror_snap_bytes is not None and not _owned_mirror_revision(mpath, old_owner_bytes):
            raise EditConflictError(f"Cannot establish ownership of {mpath}. Existing content preserved.",
                                    code="MIRROR_CONTENT_CONFLICT")
        assert_no_path_overlap([scene_path], [mpath], allow_managed_history=True, context="mirror revision snapshot")

    proj_root = scene_path.parent.resolve()
    tx_record = {
        "schema": "miliastra-scene-commit-tx.v2",
        "scene_file": scene_path.name,
        "origin_dir": str(proj_root),
        "project_id": new_doc["project_id"],
        "lineage_id": _doc_lineage(new_doc),
        "new_revision": new_rev,
        "prior_scene_sha256": _sha256_text_canonical(scene_path.read_bytes()) if scene_path.exists() else None,
        "target_scene_sha256": new_sha,
        "snap_rel": snap_path.resolve().relative_to(proj_root).as_posix(),
        "snap_existed_before": snap_existed_before,
        "target_snap_sha256": new_sha,
        "index_rel": index_path.resolve().relative_to(proj_root).as_posix(),
        "prior_index_b64": _b64_encode_opt(old_index_bytes),
        "target_index_sha256": new_index_sha,
        "can_mirror": can_mirror,
        "is_overwrite_recreate": is_overwrite_recreate,
        "needs_clear": needs_clear,
        "owner_rel": owner_p.resolve().relative_to(proj_root).as_posix() if will_write_owner else None,
        "touched_owner": will_write_owner,
        "prior_owner_b64": _b64_encode_opt(old_owner_bytes) if will_write_owner else None,
        "target_owner_sha256": new_owner_sha if will_write_owner else None,
        "mirror_snap_rel": mpath.resolve().relative_to(proj_root).as_posix() if will_write_mirror_snap else None,
        "prior_mirror_snap_b64": _b64_encode_opt(old_mirror_snap_bytes) if will_write_mirror_snap else None,
        "target_mirror_snap_sha256": new_sha if will_write_mirror_snap else None,
    }

    created_snap = False
    updated_index = False
    wrote_owner = False
    wrote_mirror_snap = False
    scene_replaced = False

    # Write durable transaction journal BEFORE mutating any history/mirror/live file!
    atomic_write_json(tx_path, tx_record)

    try:
        # Step A1: write authoritative snapshot + index FIRST
        if not snap_existed_before:
            atomic_write_bytes(snap_path, new_bytes)
            created_snap = True
        atomic_write_bytes(index_path, new_index_bytes)
        updated_index = True

        # Step A2: update owned revisions/ mirror (owner FIRST, then rev snapshot) BEFORE touching scene.json
        # Note: for overwrite recreate, old stale rev_0002..N files are NOT deleted until AFTER scene.json commits!
        if will_write_owner:
            atomic_write_bytes(owner_p, new_owner_bytes)
            wrote_owner = True
        if will_write_mirror_snap:
            atomic_write_bytes(mpath, new_bytes)
            wrote_mirror_snap = True

        # Step B: commit live scene.json LAST
        atomic_write_bytes(scene_path, new_bytes)
        scene_replaced = True
    except Exception:
        rollback_ok = True
        if not scene_replaced:
            if wrote_mirror_snap:
                try:
                    if old_mirror_snap_bytes is not None:
                        atomic_write_bytes(mpath, old_mirror_snap_bytes)
                    elif mpath.exists():
                        mpath.unlink()
                except OSError:
                    rollback_ok = False
            if wrote_owner:
                try:
                    if old_owner_bytes is not None:
                        atomic_write_bytes(owner_p, old_owner_bytes)
                    elif owner_p.exists():
                        owner_p.unlink()
                except OSError:
                    rollback_ok = False
            if updated_index:
                try:
                    if old_index_bytes is not None:
                        atomic_write_bytes(index_path, old_index_bytes)
                    elif index_path.exists():
                        index_path.unlink()
                except OSError:
                    rollback_ok = False
            if created_snap and snap_path.exists():
                try:
                    snap_path.unlink()
                except OSError:
                    rollback_ok = False
            if rollback_ok:
                try:
                    tx_path.unlink(missing_ok=True)
                except OSError:
                    pass
        raise

    # Step C (only after scene.json committed): prune only canonical old-lineage snapshots in mirror, preserve user notes!
    if is_overwrite_recreate and can_mirror and needs_clear:
        rdir = revisions_dir(scene_path)
        keep_name = f"rev_{new_rev:04d}.json"
        _prune_old_mirror_revisions(
            rdir,
            keep_name=keep_name,
            prior_owner=old_owner_bytes,
        )
    tx_path.unlink(missing_ok=True)
    return snap_path


def _verify_snapshot_digest_against_index(
    raw: bytes,
    snap_path: Path,
    rev: int,
    index_path: Path,
    *,
    allow_unverified_rescue: bool = False,
) -> bool:
    """Verify snapshot bytes (raw or LF-normalized CRLF) against .index.json digest."""
    if index_path.exists():
        try:
            idx = json.loads(index_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise EditConflictError(
                f"History index {index_path} is corrupted: {exc}",
                code="SNAPSHOT_CORRUPTED",
                details={"index_path": str(index_path), "revision": rev},
            ) from exc
        entry = (idx.get("revisions") or {}).get(str(rev))
        if entry and entry.get("sha256"):
            expected_sha = str(entry["sha256"])
            raw_sha = sha256_bytes(raw)
            lf_sha = _sha256_text_canonical(raw) if b"\r\n" in raw else raw_sha
            if raw_sha != expected_sha and lf_sha != expected_sha:
                raise EditConflictError(
                    f"Revision snapshot {snap_path} failed SHA256 integrity check against {index_path}.",
                    code="SNAPSHOT_CORRUPTED",
                    details={"snapshot": str(snap_path), "index_path": str(index_path), "revision": rev},
                )
            return True
        if not allow_unverified_rescue:
            raise EditConflictError(
                f"Revision snapshot {snap_path} has no integrity digest entry for revision {rev} in {index_path}; "
                "refusing unverified rollback. Use rescue_snapshot_as_new_project() for explicit unverified save-as.",
                code="SNAPSHOT_INTEGRITY_UNVERIFIED",
                details={"snapshot": str(snap_path), "index_path": str(index_path), "revision": rev},
            )
        return False
    if not allow_unverified_rescue:
        raise EditConflictError(
            f"History integrity index missing at {index_path}; cannot verify snapshot {snap_path}. "
            "Use rescue_snapshot_as_new_project() for explicit unverified save-as.",
            code="SNAPSHOT_INTEGRITY_UNVERIFIED",
            details={"snapshot": str(snap_path), "index_path": str(index_path), "revision": rev},
        )
    return False


def _load_verified_snapshot(
    scene_path: Path,
    current_doc: dict[str, Any],
    target_revision: int,
    *,
    allow_unverified_rescue: bool = False,
) -> dict[str, Any]:
    """Load and verify a revision snapshot strictly belonging to current_doc's project & lineage."""
    rev = int(target_revision)
    lineage = _doc_lineage(current_doc)
    hdir = history_dir_for(scene_path, current_doc)
    snap_path = hdir / f"rev_{rev:04d}.json"
    index_path = hdir / ".index.json"

    if snap_path.exists():
        raw = snap_path.read_bytes()
        _verify_snapshot_digest_against_index(
            raw, snap_path, rev, index_path, allow_unverified_rescue=allow_unverified_rescue
        )
        target_doc = json.loads(raw.decode("utf-8"))
        validate_scene_doc(target_doc)
        if target_doc["project_id"] != current_doc["project_id"] or _doc_lineage(target_doc) != lineage:
            raise EditConflictError(
                f"Snapshot {snap_path} belongs to project={target_doc['project_id']!r} lineage={_doc_lineage(target_doc)!r}, "
                f"expected project={current_doc['project_id']!r} lineage={lineage!r}.",
                code="HISTORY_ISOLATION_MISMATCH",
            )
        if int(target_doc["revision"]) != rev:
            raise EditConflictError(
                f"Snapshot {snap_path} contains revision {target_doc['revision']}, expected {rev}.",
                code="SNAPSHOT_REVISION_MISMATCH",
            )
        return target_doc

    # Mirror/legacy fallback: verify lineage/revision AND verify against .index.json digest!
    legacy_path = revisions_dir(scene_path) / f"rev_{rev:04d}.json"
    owner_p = _mirror_owner_path(scene_path)
    if owner_p.exists():
        owner = json.loads(owner_p.read_text(encoding="utf-8"))
        if (
            owner.get("scene_file") != scene_path.name
            or owner.get("project_id") != current_doc["project_id"]
            or owner.get("lineage_id") != lineage
        ):
            raise FileNotFoundError(
                f"Revision snapshot rev_{rev:04d}.json not found for {scene_path.name} "
                f"(project={current_doc['project_id']}, lineage={lineage})."
            )
    if not legacy_path.exists():
        raise FileNotFoundError(f"Revision snapshot not found: {snap_path} (and no matching legacy {legacy_path})")
    raw_legacy = legacy_path.read_bytes()
    target_doc = json.loads(raw_legacy.decode("utf-8"))
    validate_scene_doc(target_doc)
    if target_doc["project_id"] != current_doc["project_id"] or _doc_lineage(target_doc) != lineage:
        raise EditConflictError(
            f"Refusing cross-project/cross-lineage rollback: snapshot {legacy_path} belongs to "
            f"project={target_doc['project_id']!r} lineage={_doc_lineage(target_doc)!r}, "
            f"current scene is project={current_doc['project_id']!r} lineage={lineage!r}.",
            code="HISTORY_ISOLATION_MISMATCH",
        )
    if int(target_doc["revision"]) != rev:
        raise EditConflictError(
            f"Snapshot {legacy_path} contains revision {target_doc['revision']}, expected {rev}.",
            code="SNAPSHOT_REVISION_MISMATCH",
        )
    _verify_snapshot_digest_against_index(
        raw_legacy, legacy_path, rev, index_path, allow_unverified_rescue=allow_unverified_rescue
    )
    return target_doc


def rescue_snapshot_as_new_project(
    scene_path: str | Path,
    target_revision: int,
    out_scene_path: str | Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    """Explicit non-destructive Save-As rescue for snapshots lacking index digest evidence."""
    src_path = Path(scene_path).resolve()
    dst_path = Path(out_scene_path).resolve()
    assert_not_managed_snapshot_target(dst_path, context="rescue_snapshot_as_new_project")
    assert_no_path_overlap([src_path], [dst_path], context="rescue_snapshot_as_new_project")
    current = load_project(src_path)
    target_doc = _load_verified_snapshot(src_path, current, int(target_revision), allow_unverified_rescue=True)
    prov = copy.deepcopy(target_doc.get("provenance") or {})
    prov["unverified_rescue"] = True
    prov["rescued_from_scene"] = str(src_path)
    prov["rescued_revision"] = int(target_revision)
    prov["rescue_warning"] = "此工程来自缺少完整摘要证据的快照另存抢救，非已校验回滚。"
    new_doc = create_project(
        dst_path,
        project_id=target_doc["project_id"],
        name=target_doc.get("name", dst_path.stem),
        description=target_doc.get("description", ""),
        objects=target_doc.get("objects"),
        templates=target_doc.get("templates"),
        cameras=target_doc.get("cameras"),
        environment=target_doc.get("environment"),
        provenance=prov,
        asset_dependencies=target_doc.get("asset_dependencies"),
        unsupported_fields_notice=target_doc.get("unsupported_fields_notice"),
        overwrite=overwrite,
        source_paths=[src_path],
    )
    return {
        "ok": True,
        "verified_rollback": False,
        "unverified_rescue": True,
        "source_scene": str(src_path),
        "rescued_revision": int(target_revision),
        "out_scene_path": str(dst_path),
        "new_lineage_id": new_doc["lineage_id"],
    }


def save_revision_snapshot(scene_path: Path, doc: dict[str, Any]) -> Path:
    path = Path(scene_path).resolve()
    assert_not_managed_snapshot_target(path, context="save_revision_snapshot")
    with exclusive_file_lock(_scene_lock_path(path)):
        return _ensure_baseline_snapshot_locked(path, doc)


def create_project(
    scene_path: str | Path,
    *,
    project_id: str,
    name: str,
    description: str = "",
    objects: list[dict[str, Any]] | None = None,
    templates: dict[str, Any] | None = None,
    cameras: dict[str, Any] | None = None,
    environment: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
    asset_dependencies: list[dict[str, Any]] | None = None,
    unsupported_fields_notice: list[str] | None = None,
    overwrite: bool = False,
    source_paths: Iterable[str | Path | None] = (),
) -> dict[str, Any]:
    path = Path(scene_path).resolve()
    assert_not_managed_snapshot_target(path, context="create_project")
    assert_no_path_overlap(list(source_paths), [path], context="create_project")

    with exclusive_file_lock(_scene_lock_path(path)):
        _recover_pending_scene_commit_locked(path)
        was_existing = path.exists()
        if was_existing and not overwrite:
            raise FileExistsError(f"Scene already exists: {path}")

        old_lineage: str | None = None
        old_raw: bytes | None = None
        old_doc: dict[str, Any] | None = None
        if was_existing:
            old_raw = path.read_bytes()
            try:
                parsed_old = json.loads(old_raw.decode("utf-8"))
                if isinstance(parsed_old, dict) and parsed_old.get("schema_version") and parsed_old.get("project_id"):
                    old_doc = parsed_old
                    old_lineage = _doc_lineage(old_doc)
            except Exception:
                old_doc = None

        new_lineage = uuid.uuid4().hex[:16]
        while new_lineage == old_lineage:
            new_lineage = uuid.uuid4().hex[:16]

        doc = make_empty_scene(project_id, name, description=description, lineage_id=new_lineage)
        if templates:
            doc["templates"] = copy.deepcopy(templates)
        if objects:
            doc["objects"] = copy.deepcopy(objects)
        if cameras:
            doc["cameras"] = copy.deepcopy(cameras)
        if environment:
            doc["environment"].update(copy.deepcopy(environment))
        if provenance is not None:
            doc["provenance"] = copy.deepcopy(provenance)
        if asset_dependencies is not None:
            doc["asset_dependencies"] = copy.deepcopy(asset_dependencies)
        if unsupported_fields_notice is not None:
            doc["unsupported_fields_notice"] = copy.deepcopy(unsupported_fields_notice)
        validate_scene_doc(doc)
        compile_scene(doc)  # verify parametric feasibility before archiving or saving!

        if was_existing and old_raw is not None:
            # Durably archive & verify current live workcopy BEFORE replacing anything!
            # Propagates any PermissionError / I/O / verification error so original file stays untouched.
            _archive_pre_overwrite_workcopy_locked(path, old_raw, old_doc)

        _commit_scene_atomic_locked(path, doc, is_overwrite_recreate=was_existing)
        return doc


def load_project(scene_path: str | Path) -> dict[str, Any]:
    path = Path(scene_path).resolve()
    if _find_pending_scene_tx_files(path):
        recover_pending_scene_commit(path)
    if not path.exists():
        raise FileNotFoundError(f"Scene file not found: {path}")
    doc = json.loads(path.read_text(encoding="utf-8"))
    validate_scene_doc(doc)
    return doc


def _scene_content_digest(doc: dict[str, Any]) -> str:
    """Deterministic SHA256 over semantic scene content (objects, templates, cameras, environment)."""
    payload = {
        "project_id": doc.get("project_id"),
        "templates": doc.get("templates", {}),
        "objects": doc.get("objects", []),
        "cameras": doc.get("cameras", {}),
        "environment": doc.get("environment", {}),
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(raw)


def _find_existing_snapshot_for_revision(scene_path: Path, doc: dict[str, Any]) -> dict[str, Any] | None:
    """Return saved snapshot doc for doc['revision'] if one exists for this project & lineage, else None."""
    rev = int(doc["revision"])
    lineage = _doc_lineage(doc)
    hdir = history_dir_for(scene_path, doc)
    snap_path = hdir / f"rev_{rev:04d}.json"
    if snap_path.exists():
        try:
            snap = json.loads(snap_path.read_text(encoding="utf-8"))
            if snap.get("project_id") == doc["project_id"] and _doc_lineage(snap) == lineage and int(snap.get("revision", -1)) == rev:
                return snap
        except Exception:
            return None
    owner_p = _mirror_owner_path(scene_path)
    legacy_path = revisions_dir(scene_path) / f"rev_{rev:04d}.json"
    if legacy_path.exists():
        if owner_p.exists():
            try:
                owner = json.loads(owner_p.read_text(encoding="utf-8"))
                if owner.get("scene_file") != scene_path.name or owner.get("project_id") != doc["project_id"] or owner.get("lineage_id") != lineage:
                    return None
            except Exception:
                return None
        try:
            snap = json.loads(legacy_path.read_text(encoding="utf-8"))
            if snap.get("project_id") == doc["project_id"] and _doc_lineage(snap) == lineage and int(snap.get("revision", -1)) == rev:
                return snap
        except Exception:
            return None
    return None


def _check_external_content_drift(scene_path: Path, doc: dict[str, Any], *, expected_content_sha256: str | None = None) -> None:
    live_sha = _scene_content_digest(doc)
    if expected_content_sha256 and str(expected_content_sha256).strip() != live_sha:
        raise EditConflictError(
            f"Scene content drifted at revision {doc['revision']}: expected content digest {str(expected_content_sha256)[:12]}, "
            f"actual {live_sha[:12]}. Re-run plan against current file before applying.",
            code="EXTERNAL_CONTENT_DRIFT",
            details={"expected_content_sha256": expected_content_sha256, "actual_content_sha256": live_sha, "revision": doc["revision"]},
        )
    snap = _find_existing_snapshot_for_revision(scene_path, doc)
    if snap is not None:
        snap_sha = _scene_content_digest(snap)
        if snap_sha != live_sha:
            raise EditConflictError(
                f"Detected out-of-band manual edit on {scene_path.name} at revision {doc['revision']} "
                f"(live digest {live_sha[:12]} != saved rev {doc['revision']} snapshot {snap_sha[:12]}). "
                "Refusing to overwrite manual edits silently; inspect diff or pass allow_external_drift=true explicitly.",
                code="EXTERNAL_CONTENT_DRIFT",
                details={"snapshot_content_sha256": snap_sha, "actual_content_sha256": live_sha, "revision": doc["revision"]},
            )


def _canonical_actions_sha256(
    doc: dict[str, Any],
    actions: list[dict[str, Any]],
    *,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Normalize actions by resolving target expressions to canonical semantic IDs for exact idempotency hashing."""
    resolved_list: list[dict[str, Any]] = []
    for act in actions:
        norm = copy.deepcopy(act)
        if isinstance(norm, dict):
            for key in ("target", "from_target", "to_target"):
                if key in norm and isinstance(norm[key], str):
                    try:
                        loc = locate_target(doc, norm[key], shotmap=shotmap, catalog=catalog)
                        if loc.get("resolved"):
                            norm[key] = loc["object_id"]
                            if loc.get("selection_scope") == "part" and loc.get("part_id"):
                                norm[f"_{key}_scope"] = "part"
                                norm[f"_{key}_part_id"] = loc["part_id"]
                    except Exception:
                        pass
        resolved_list.append(norm)
    raw = json.dumps(resolved_list, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return sha256_bytes(raw), resolved_list


def parse_versioned_ref(ref_text: str) -> dict[str, Any]:
    """Parse viewer-copied '@ref[scene=courtyard rev=2 scope=owner obj=front_gate_wall part=front_gate_wall.left_wall tag=#2]'."""
    m = REF_PATTERN.search(ref_text)
    if not m:
        raise ValueError(f"Invalid @ref token: {ref_text!r}")
    kv: dict[str, Any] = {}
    key_order: list[str] = []
    for tok in m.group(1).split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            ks = k.strip()
            vs = v.strip()
            key_order.append(ks)
            if ks == "rev":
                if not vs.isdigit():
                    raise EditConflictError(f"Invalid revision {vs!r} in @ref token", code="INVALID_REF")
                kv[ks] = int(vs)
            else:
                kv[ks] = vs
    kv["_key_order"] = key_order
    return kv


def locate_target(
    doc: dict[str, Any],
    query: str,
    *,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve a target query (exact object ID, part ID, @ref token, shot tag '#2', or display name).

    Never guesses on ambiguity, cross-project refs, mismatched parent/part pairs, or stale shotmaps:
      - Structured @ref checks project_id, revision, optional lineage, exact obj/part ownership, and scope (owner vs part).
      - Shot tags check project_id and revision on shotmap.
      - Multiple objects with the same name returns ambiguous=True with all candidates.
    """
    q = query.strip()
    if q.startswith("@ref["):
        parsed = parse_versioned_ref(q)
        key_order = parsed.get("_key_order") or []
        clean_ref = {k: v for k, v in parsed.items() if k != "_key_order"}

        ref_scene = parsed.get("scene")
        if not ref_scene:
            raise EditConflictError(f"Reference token missing scene project_id: {q}", code="INVALID_REF", details={"ref": clean_ref})
        if str(ref_scene) != str(doc["project_id"]):
            raise EditConflictError(
                f"Cross-project reference rejected: ref scene={ref_scene!r}, current scene project_id={doc['project_id']!r}. "
                "Re-select the target inside the current project's preview.",
                code="CROSS_PROJECT_REFERENCE",
                details={"ref_scene": ref_scene, "current_project_id": doc["project_id"], "ref": clean_ref},
            )

        ref_rev = parsed.get("rev")
        if ref_rev is None:
            raise EditConflictError(
                f"Reference token missing required rev=<N>: {q}",
                code="MISSING_REF_REVISION",
                details={"current_revision": doc["revision"], "ref": clean_ref},
            )
        if int(ref_rev) != int(doc["revision"]):
            raise EditConflictError(
                f"Reference token is from revision {ref_rev}, but current scene is revision {doc['revision']}. "
                "Re-render or confirm against current version before editing.",
                code="STALE_REFERENCE",
                details={"ref_revision": ref_rev, "current_revision": doc["revision"], "ref": clean_ref},
            )

        ref_lineage = parsed.get("lineage")
        cur_lineage = str(doc.get("lineage_id") or "").strip()
        if cur_lineage:
            if not ref_lineage:
                raise EditConflictError(
                    f"Reference token is missing lineage=<id> (current project lineage={cur_lineage!r}). "
                    "Re-select the target in the current preview to obtain a lineage-bound @ref.",
                    code="MISSING_REF_LINEAGE",
                    details={"current_lineage": cur_lineage, "ref": clean_ref},
                )
            if str(ref_lineage) != cur_lineage:
                raise EditConflictError(
                    f"Reference token lineage={ref_lineage!r} does not match current project lineage={cur_lineage!r}.",
                    code="STALE_LINEAGE_REFERENCE",
                    details={"ref_lineage": ref_lineage, "current_lineage": cur_lineage, "ref": clean_ref},
                )

        raw_scope = parsed.get("scope")
        if raw_scope is not None:
            if raw_scope not in ("owner", "part"):
                raise EditConflictError(f"Invalid scope {raw_scope!r} in @ref token", code="INVALID_REF", details={"ref": clean_ref})
            selection_scope = str(raw_scope)
        elif "part" in parsed and "obj" in parsed:
            selection_scope = "part" if key_order.index("part") < key_order.index("obj") else "owner"
        elif "part" in parsed:
            selection_scope = "part"
        else:
            selection_scope = "owner"

        ref_obj_id = parsed.get("obj")
        ref_part_id = parsed.get("part")
        if not ref_obj_id and not ref_part_id:
            raise EditConflictError(f"Reference token missing obj/part: {q}", code="INVALID_REF", details={"ref": clean_ref})

        # Structured @ref MUST resolve by exact ID only (NEVER fall back to substring/fuzzy matching!)
        compiled = compile_scene(doc, catalog=catalog)
        obj = None
        part = None

        if ref_obj_id is not None:
            obj = next((o for o in doc["objects"] if o["id"] == str(ref_obj_id)), None)
            if obj is None:
                raise EditConflictError(
                    f"Reference token obj={ref_obj_id!r} not found as an exact object ID in project {doc['project_id']!r}.",
                    code="MISSING_OBJECT",
                    details={"ref": clean_ref},
                )
        if ref_part_id is not None:
            part = compiled.parts_by_id.get(str(ref_part_id))
            if part is None:
                raise EditConflictError(
                    f"Reference token part={ref_part_id!r} not found in compiled scene.",
                    code="MISSING_PART",
                    details={"ref": clean_ref},
                )
        if obj is not None and part is not None and part.owner_id != obj["id"]:
            raise EditConflictError(
                f"Inconsistent @ref: part={part.part_id!r} belongs to owner {part.owner_id!r}, not obj={obj['id']!r}.",
                code="MISMATCHED_PART_OWNER",
                details={"ref": clean_ref, "actual_owner_id": part.owner_id},
            )
        if obj is None and part is not None:
            obj = next((o for o in doc["objects"] if o["id"] == part.owner_id), None)
            if obj is None:
                raise EditConflictError(f"Owner {part.owner_id!r} of part {part.part_id!r} missing", code="MISSING_OBJECT")

        ref_tag = parsed.get("tag")
        if ref_tag and shotmap is not None:
            if shotmap.get("project_id") and shotmap.get("project_id") != doc["project_id"]:
                raise EditConflictError("Shotmap belongs to another project", code="CROSS_PROJECT_SHOTMAP")
            if cur_lineage and shotmap.get("lineage_id") and str(shotmap.get("lineage_id")) != cur_lineage:
                raise EditConflictError("Shotmap belongs to another project lineage", code="STALE_LINEAGE_REFERENCE")
            sm_entry = (shotmap.get("tags") or {}).get(str(ref_tag))
            if sm_entry is not None and sm_entry.get("owner_id") != obj["id"]:
                raise EditConflictError(
                    f"Inconsistent @ref tag {ref_tag}: shotmap points to {sm_entry.get('owner_id')!r}, ref points to {obj['id']!r}.",
                    code="MISMATCHED_SHOT_TAG",
                    details={"ref": clean_ref, "shotmap_owner": sm_entry.get("owner_id")},
                )

        return {
            "resolved": True,
            "ambiguous": False,
            "object_id": obj["id"],
            "part_id": part.part_id if part is not None else None,
            "selection_scope": selection_scope,
            "object": obj,
            "resolved_via": "versioned_ref_part" if selection_scope == "part" else "versioned_ref_owner",
            "ref": clean_ref,
        }

    # Check shot tag like '#2' when shotmap supplied
    if q.startswith("#") and shotmap is not None:
        sm_proj = shotmap.get("project_id")
        if not sm_proj or str(sm_proj) != str(doc["project_id"]):
            raise EditConflictError(
                f"Shot tag {q} uses shotmap from project {sm_proj!r}, but current project is {doc['project_id']!r}.",
                code="CROSS_PROJECT_SHOTMAP",
                details={"shotmap_project_id": sm_proj, "current_project_id": doc["project_id"], "tag": q},
            )
        sm_rev = shotmap.get("scene_revision")
        if sm_rev is None or int(sm_rev) != int(doc["revision"]):
            raise EditConflictError(
                f"Shot tag {q} belongs to outdated or unversioned image revision {sm_rev} (current revision is {doc['revision']}).",
                code="STALE_SHOTMAP",
                details={"shotmap_revision": sm_rev, "current_revision": doc["revision"], "tag": q},
            )
        cur_lineage = str(doc.get("lineage_id") or "").strip()
        if cur_lineage:
            sm_lineage = str(shotmap.get("lineage_id") or "").strip()
            if not sm_lineage:
                raise EditConflictError(
                    f"Shot tag {q} uses a shotmap missing lineage_id (current lineage={cur_lineage!r}). Re-render preview first.",
                    code="MISSING_SHOTMAP_LINEAGE",
                    details={"current_lineage": cur_lineage, "tag": q},
                )
            if sm_lineage != cur_lineage:
                raise EditConflictError(
                    f"Shot tag {q} uses shotmap from lineage {sm_lineage!r}, but current project lineage is {cur_lineage!r}.",
                    code="STALE_LINEAGE_REFERENCE",
                    details={"shotmap_lineage": sm_lineage, "current_lineage": cur_lineage, "tag": q},
                )
        entry = (shotmap.get("tags") or {}).get(q)
        if not entry:
            raise EditConflictError(f"Shot tag {q} not found in shotmap", code="UNKNOWN_SHOT_TAG")
        obj_id = entry["owner_id"]
        obj = next((o for o in doc["objects"] if o["id"] == obj_id), None)
        if obj is None:
            raise EditConflictError(f"Shot tag {q} points to deleted object {obj_id!r}", code="MISSING_OBJECT")
        return {
            "resolved": True,
            "ambiguous": False,
            "object_id": obj_id,
            "part_id": entry.get("part_id"),
            "selection_scope": "owner",
            "object": obj,
            "resolved_via": "shot_tag",
            "tag": q,
            "camera_id": shotmap.get("camera_id"),
        }

    # Exact semantic object ID match
    for obj in doc["objects"]:
        if obj["id"] == q:
            return {
                "resolved": True,
                "ambiguous": False,
                "object_id": obj["id"],
                "part_id": None,
                "selection_scope": "owner",
                "object": obj,
                "resolved_via": "object_id",
            }

    # Compiled sub-part ID match -> resolves up to owning semantic object!
    compiled = compile_scene(doc, catalog=catalog)
    if q in compiled.parts_by_id:
        part = compiled.parts_by_id[q]
        owner = next(o for o in doc["objects"] if o["id"] == part.owner_id)
        return {
            "resolved": True,
            "ambiguous": False,
            "object_id": owner["id"],
            "part_id": part.part_id,
            "selection_scope": "owner",
            "object": owner,
            "resolved_via": "part_to_owner",
        }

    # Name match (exact then substring) — NEVER silently pick first on collision!
    exact_matches = [o for o in doc["objects"] if o.get("name") == q]
    if len(exact_matches) == 1:
        return {
            "resolved": True,
            "ambiguous": False,
            "object_id": exact_matches[0]["id"],
            "part_id": None,
            "object": exact_matches[0],
            "resolved_via": "exact_name",
        }
    if len(exact_matches) > 1:
        return {
            "resolved": False,
            "ambiguous": True,
            "query": q,
            "candidates": [{"id": o["id"], "name": o.get("name"), "kind": o["kind"], "position": o["transform"]["position"]} for o in exact_matches],
            "message": f"Found {len(exact_matches)} objects named {q!r}; specify exact object ID or shot tag.",
        }

    sub_matches = [o for o in doc["objects"] if q in str(o.get("name", "")) or q in o["id"]]
    if len(sub_matches) == 1:
        return {
            "resolved": True,
            "ambiguous": False,
            "object_id": sub_matches[0]["id"],
            "part_id": None,
            "object": sub_matches[0],
            "resolved_via": "unique_partial_match",
        }
    if len(sub_matches) > 1:
        return {
            "resolved": False,
            "ambiguous": True,
            "query": q,
            "candidates": [{"id": o["id"], "name": o.get("name"), "kind": o["kind"], "position": o["transform"]["position"]} for o in sub_matches],
            "message": f"Ambiguous target {q!r} matches {len(sub_matches)} objects.",
        }

    return {
        "resolved": False,
        "ambiguous": False,
        "query": q,
        "candidates": [],
        "message": f"No object or part found matching {q!r}.",
    }


def _set_nested(d: dict[str, Any], path: str, value: Any) -> None:
    keys = path.split(".")
    curr = d
    for k in keys[:-1]:
        if k not in curr or not isinstance(curr[k], dict):
            curr[k] = {}
        curr = curr[k]
    curr[keys[-1]] = copy.deepcopy(value)


def _get_nested(d: dict[str, Any], path: str, default: Any = None) -> Any:
    curr: Any = d
    for k in path.split("."):
        if not isinstance(curr, dict) or k not in curr:
            return default
        curr = curr[k]
    return curr


def _collect_descendants(doc: dict[str, Any], root_oid: str) -> list[dict[str, Any]]:
    """Return all descendant objects transitively parented under root_oid."""
    children_map: dict[str, list[dict[str, Any]]] = {}
    for o in doc.get("objects", []):
        pid = o.get("parent_id")
        if pid is not None:
            children_map.setdefault(pid, []).append(o)
    result: list[dict[str, Any]] = []
    stack = list(children_map.get(root_oid, []))
    seen: set[str] = set()
    while stack:
        cur = stack.pop()
        cid = cur["id"]
        if cid in seen:
            continue
        seen.add(cid)
        result.append(cur)
        stack.extend(children_map.get(cid, []))
    return result


def _apply_actions_to_doc(
    doc: dict[str, Any],
    actions: list[dict[str, Any]],
    *,
    allow_protected: bool = False,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], list[str], set[str]]:
    """Apply atomic edit actions to a cloned doc.

    Returns (new_doc, touched_object_ids, touched_template_ids, authorized_protected_ids).
    """
    new_doc = clone_doc(doc)
    touched_objects: list[str] = []
    touched_templates: list[str] = []
    authorized_protected: set[str] = set()

    # Track anchored connectors left stale by a move AFTER their last reconnect_anchor in this batch!
    stale_anchored_objects: dict[str, set[str]] = {}

    def mark_obj(oid: str) -> None:
        if oid not in touched_objects:
            touched_objects.append(oid)

    def resolve_unique_loc(target: str) -> dict[str, Any]:
        loc = locate_target(new_doc, target, shotmap=shotmap, catalog=catalog)
        if not loc["resolved"]:
            code = "AMBIGUOUS_TARGET" if loc.get("ambiguous") else "TARGET_NOT_FOUND"
            raise EditConflictError(loc.get("message", f"Cannot resolve {target!r}"), code=code, details=loc)
        return loc

    def resolve_unique(target: str) -> dict[str, Any]:
        return resolve_unique_loc(target)["object"]

    def check_writable(obj: dict[str, Any], *, action_name: str, force_flag: bool = False, check_descendants: bool = False) -> None:
        mgmt = obj.get("management", "generated")
        if mgmt == "readonly_ref":
            raise EditConflictError(
                f"Object {obj['id']!r} is readonly_ref and cannot be modified by {action_name}.",
                code="READONLY_REF",
                details={"object_id": obj["id"], "management": mgmt},
            )
        if mgmt == "protected":
            if not (allow_protected or force_flag):
                raise EditConflictError(
                    f"Object {obj['id']!r} ({obj.get('name')}) is protected (hand-placed/locked). "
                    "Refusing to modify without explicit allow_protected/unlock.",
                    code="PROTECTED_OBJECT",
                    details={"object_id": obj["id"], "management": mgmt},
                )
            authorized_protected.add(obj["id"])
        if check_descendants:
            for desc in _collect_descendants(new_doc, obj["id"]):
                dmgmt = desc.get("management", "generated")
                if dmgmt == "readonly_ref":
                    raise EditConflictError(
                        f"Cannot {action_name} parent {obj['id']!r}: descendant {desc['id']!r} is readonly_ref.",
                        code="READONLY_REF_DESCENDANT",
                        details={"parent_id": obj["id"], "descendant_id": desc["id"]},
                    )
                if dmgmt == "protected":
                    if not (allow_protected or force_flag):
                        raise EditConflictError(
                            f"Cannot {action_name} parent {obj['id']!r}: descendant {desc['id']!r} ({desc.get('name')}) is protected.",
                            code="PROTECTED_DESCENDANT",
                            details={"parent_id": obj["id"], "descendant_id": desc["id"]},
                        )
                    authorized_protected.add(desc["id"])

    def guard_part_scope(loc: dict[str, Any], *, action_name: str) -> None:
        if loc.get("selection_scope") != "part":
            return
        obj = loc["object"]
        compiled_now = compile_scene(new_doc, catalog=catalog)
        owner_parts = compiled_now.parts_by_owner.get(obj["id"]) or []
        if len(owner_parts) > 1 or obj["kind"] in ("wall_opening", "stairs", "repeat", "template_instance"):
            raise EditConflictError(
                f"Sub-part {loc.get('part_id')!r} belongs to parametric/composite object {obj['id']!r} ({len(owner_parts)} parts) "
                f"and cannot be independently edited by {action_name}. Switch to '选上层构件' (scope=owner) to edit {obj['id']!r}, "
                "or use set_part_override (appearance only) / explode_object to detach parts.",
                code="PART_NOT_INDEPENDENTLY_EDITABLE",
                details={
                    "part_id": loc.get("part_id"),
                    "owner_id": obj["id"],
                    "owner_kind": obj["kind"],
                    "owner_part_count": len(owner_parts),
                    "action": action_name,
                },
            )

    def _run_reconnect_anchor(road: dict[str, Any], act_cfg: dict[str, Any], *, force_flag: bool) -> None:
        import math
        import numpy as np
        from .math3d import transform_points

        check_writable(road, action_name="reconnect_anchor", force_flag=force_flag, check_descendants=True)
        obj_a = resolve_unique(str(act_cfg["from_target"]))
        obj_b = resolve_unique(str(act_cfg["to_target"]))
        c_now = compile_scene(new_doc, catalog=catalog)
        m_a = c_now.object_world_matrices[obj_a["id"]]
        m_b = c_now.object_world_matrices[obj_b["id"]]
        off_a = np.array(act_cfg.get("from_offset", [0.0, 0.0, 0.0]), dtype=np.float64)
        off_b = np.array(act_cfg.get("to_offset", [0.0, 0.0, 0.0]), dtype=np.float64)
        pa = transform_points(m_a, off_a)
        pb = transform_points(m_b, off_b)
        delta = pb - pa
        horiz_len = float(math.hypot(delta[0], delta[2]))
        if horiz_len < 0.15:
            raise EditConflictError(
                f"Anchor distance between {obj_a['id']} and {obj_b['id']} is too short ({horiz_len:.3f}m)",
                code="ANCHOR_TOO_CLOSE",
            )
        start_trim = float(act_cfg.get("start_trim", 0.0))
        end_trim = float(act_cfg.get("end_trim", 0.0))
        total_raw = float(np.linalg.norm(delta))
        if start_trim + end_trim >= total_raw - 0.15:
            raise EditConflictError(
                f"start_trim ({start_trim}) + end_trim ({end_trim}) exceeds anchor distance ({total_raw:.3f}m)",
                code="ANCHOR_TRIM_EXCEEDS_LENGTH",
            )
        dir_u = delta / total_raw
        pa_eff = pa + dir_u * start_trim
        pb_eff = pb - dir_u * end_trim
        eff_delta = pb_eff - pa_eff
        eff_horiz = float(math.hypot(eff_delta[0], eff_delta[2]))
        mid = (pa_eff + pb_eff) * 0.5
        yaw_deg = math.degrees(math.atan2(float(eff_delta[0]), float(eff_delta[2])))
        pitch_deg = -math.degrees(math.atan2(float(eff_delta[1]), eff_horiz))
        total_len = float(np.linalg.norm(eff_delta))
        width = float(act_cfg.get("width", road.get("params", {}).get("size", [2.0, 0.08, 2.0])[0]))
        thickness = float(act_cfg.get("thickness", road.get("params", {}).get("size", [2.0, 0.08, 2.0])[1]))
        road["transform"] = {
            "position": [round(float(mid[0]), 4), round(float(mid[1]), 4), round(float(mid[2]), 4)],
            "rotation": [round(pitch_deg, 3), round(yaw_deg, 3), 0.0],
            "scale": [1.0, 1.0, 1.0],
        }
        road.setdefault("params", {})["size"] = [round(width, 4), round(thickness, 4), round(total_len, 4)]
        road["params"]["anchor"] = "bottom_center"
        road.setdefault("relations", {})["anchors"] = {
            "from": obj_a["id"],
            "to": obj_b["id"],
            "from_offset": [round(float(x), 4) for x in off_a],
            "to_offset": [round(float(x), 4) for x in off_b],
            "start_trim": start_trim,
            "end_trim": end_trim,
            "width": round(width, 4),
            "thickness": round(thickness, 4),
        }
        mark_obj(road["id"])

    for idx, act in enumerate(actions):
        op = act.get("op")
        force = bool(act.get("allow_protected", False))
        if op == "set_param":
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            obj = loc["object"]
            check_writable(obj, action_name=op, force_flag=force)
            if obj["kind"] == "template_instance":
                # Instance-level parameter edit writes into overrides.params and optionally locks the field!
                ov = obj.setdefault("overrides", {})
                ov.setdefault("params", {})
                _set_nested(ov["params"], act["key"], act["value"])
                if act.get("lock", True):
                    locked = obj.setdefault("locked_fields", [])
                    if act["key"] not in locked:
                        locked.append(act["key"])
                    ov.setdefault("locked_values", {})[act["key"]] = copy.deepcopy(act["value"])
            else:
                _set_nested(obj.setdefault("params", {}), act["key"], act["value"])
            mark_obj(obj["id"])

        elif op == "set_transform":
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            obj = loc["object"]
            check_writable(obj, action_name=op, force_flag=force, check_descendants=True)
            tf = obj.setdefault("transform", {"position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1]})
            for k in ("position", "rotation", "scale"):
                if k in act and act[k] is not None:
                    tf[k] = list(act[k])
            if "delta_position" in act and act["delta_position"] is not None:
                tf["position"] = [float(a) + float(b) for a, b in zip(tf["position"], act["delta_position"])]
            mark_obj(obj["id"])

            # Check if any anchored connector/road depends on this moved object (or its descendants)!
            moved_ids = {obj["id"]} | {d["id"] for d in _collect_descendants(new_doc, obj["id"])}
            dep_anchors: list[dict[str, Any]] = []
            for other in new_doc["objects"]:
                if other["id"] in moved_ids:
                    continue
                anc = (other.get("relations") or {}).get("anchors")
                if isinstance(anc, dict) and (anc.get("from") in moved_ids or anc.get("to") in moved_ids):
                    dep_anchors.append(other)
            if dep_anchors and not bool(act.get("allow_stale_anchors", False)):
                if bool(act.get("auto_reconnect", False)):
                    for dep_r in dep_anchors:
                        anc = dep_r["relations"]["anchors"]
                        if "from_offset" in anc and "to_offset" in anc:
                            _run_reconnect_anchor(
                                dep_r,
                                {
                                    "from_target": anc["from"],
                                    "to_target": anc["to"],
                                    "from_offset": anc["from_offset"],
                                    "to_offset": anc["to_offset"],
                                    "start_trim": anc.get("start_trim", 0.0),
                                    "end_trim": anc.get("end_trim", 0.0),
                                    "width": anc.get("width"),
                                    "thickness": anc.get("thickness"),
                                },
                                force_flag=force,
                            )
                            stale_anchored_objects.pop(dep_r["id"], None)
                        else:
                            raise EditConflictError(
                                f"Moving {obj['id']!r} leaves anchored connector {dep_r['id']!r} stale (missing saved anchor offsets). "
                                "Include an explicit reconnect_anchor action AFTER this move.",
                                code="ANCHOR_RECONNECT_REQUIRED",
                                details={"moved_object": obj["id"], "dependent_anchors": [d["id"] for d in dep_anchors]},
                            )
                else:
                    for dep_r in dep_anchors:
                        stale_anchored_objects.setdefault(dep_r["id"], set()).add(obj["id"])

        elif op == "set_management":
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            obj = loc["object"]
            new_mgmt = act["management"]
            if new_mgmt not in VALID_MANAGEMENT:
                raise EditConflictError(f"Invalid management {new_mgmt!r}", code="INVALID_MANAGEMENT")
            cur_mgmt = obj.get("management", "generated")
            if cur_mgmt == "readonly_ref" and new_mgmt != "readonly_ref":
                raise EditConflictError(
                    f"Object {obj['id']!r} is readonly_ref and cannot be downgraded to {new_mgmt!r} via set_management.",
                    code="READONLY_REF",
                    details={"object_id": obj["id"], "management": cur_mgmt},
                )
            if cur_mgmt == "protected" and new_mgmt != "protected":
                if not (allow_protected or force):
                    raise EditConflictError(
                        f"Unlocking protected object {obj['id']!r} requires explicit allow_protected=True",
                        code="PROTECTED_OBJECT",
                    )
                authorized_protected.add(obj["id"])
            obj["management"] = new_mgmt
            mark_obj(obj["id"])

        elif op == "add_object":
            obj_data = copy.deepcopy(act["object"])
            oid = obj_data.get("id")
            if any(o["id"] == oid for o in new_doc["objects"]):
                raise EditConflictError(f"Object id {oid!r} already exists", code="DUPLICATE_ID", details={"object_id": oid})
            new_doc["objects"].append(obj_data)
            mark_obj(oid)

        elif op == "remove_object":
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            obj = loc["object"]
            check_writable(obj, action_name=op, force_flag=force, check_descendants=True)
            oid = obj["id"]
            children = [o["id"] for o in new_doc["objects"] if o.get("parent_id") == oid]
            if children:
                raise EditConflictError(
                    f"Cannot remove object {oid!r} while children reference it: {children}",
                    code="HAS_CHILDREN",
                    details={"object_id": oid, "children": children},
                )
            dep_rels: list[dict[str, str]] = []
            for other in new_doc["objects"]:
                if other["id"] == oid:
                    continue
                rels = other.get("relations") or {}
                if rels.get("attached_to") == oid:
                    dep_rels.append({"object_id": other["id"], "relation": "attached_to"})
                if rels.get("foundation_for") == oid:
                    dep_rels.append({"object_id": other["id"], "relation": "foundation_for"})
                anc = rels.get("anchors")
                if isinstance(anc, dict) and oid in (anc.get("from"), anc.get("to")):
                    dep_rels.append({"object_id": other["id"], "relation": "anchors"})
            if dep_rels and not bool(act.get("ignore_dependents", False)):
                raise EditConflictError(
                    f"Cannot remove object {oid!r}: referenced by dependent object(s) {dep_rels}. "
                    "Remove or detach dependent objects first.",
                    code="HAS_DEPENDENT_RELATIONS",
                    details={"object_id": oid, "dependents": dep_rels},
                )
            new_doc["objects"] = [o for o in new_doc["objects"] if o["id"] != oid]
            mark_obj(oid)

        elif op == "set_part_override":
            loc = resolve_unique_loc(str(act["target"]))
            obj = loc["object"]
            check_writable(obj, action_name=op, force_flag=force)
            patch = act.get("patch")
            if not isinstance(patch, dict):
                raise EditConflictError("set_part_override requires a dict 'patch'", code="INVALID_PATCH")
            ov = obj.setdefault("overrides", {})
            if "child_id" in act:
                cid = str(act["child_id"])
                if obj["kind"] != "template_instance":
                    raise EditConflictError(
                        f"Object {obj['id']!r} ({obj['kind']}) is not a template_instance and has no child {cid!r}.",
                        code="MISSING_CHILD",
                    )
                tmpl = new_doc.get("templates", {}).get(obj.get("template_id") or "") or {}
                child_map = {c["id"]: c for c in (tmpl.get("children") or []) if isinstance(c, dict) and c.get("id")}
                if cid not in child_map:
                    raise EditConflictError(
                        f"Template instance {obj['id']!r} has no child_id {cid!r}; valid children: {sorted(child_map.keys())}.",
                        code="MISSING_CHILD",
                        details={"object_id": obj["id"], "child_id": cid, "valid_children": sorted(child_map.keys())},
                    )
                if loc.get("selection_scope") == "part":
                    sel_part = str(loc.get("part_id") or "")
                    child_prefix = f"{obj['id']}.{cid}."
                    if not sel_part.startswith(child_prefix):
                        raise EditConflictError(
                            f"Selected sub-part {sel_part!r} (scope=part) does not belong to child_id {cid!r}; "
                            "refusing to modify a different child. Switch to '选上层构件' (scope=owner) or select the target child.",
                            code="PART_SCOPE_MISMATCH",
                            details={"selected_part_id": sel_part, "child_id": cid, "owner_id": obj["id"]},
                        )
                    compiled_now = compile_scene(new_doc, catalog=catalog)
                    child_parts = [p for p in compiled_now.parts_by_owner.get(obj["id"], []) if p.part_id.startswith(child_prefix)]
                    child_kind = child_map[cid].get("kind")
                    if len(child_parts) > 1 or child_kind in ("wall_opening", "stairs", "repeat", "template_instance"):
                        raise EditConflictError(
                            f"Sub-part {sel_part!r} belongs to composite child {cid!r} ({child_kind}, {len(child_parts)} parts) "
                            "and cannot override the entire child under scope=part. Switch to '选上层构件' (scope=owner) to edit the whole facade/child.",
                            code="PART_NOT_INDEPENDENTLY_EDITABLE",
                            details={
                                "selected_part_id": sel_part,
                                "child_id": cid,
                                "child_kind": child_kind,
                                "child_part_count": len(child_parts),
                                "owner_id": obj["id"],
                            },
                        )
                co = ov.setdefault("children", {}).setdefault(cid, {})
                for k, v in patch.items():
                    if isinstance(v, dict) and isinstance(co.get(k), dict):
                        co[k].update(copy.deepcopy(v))
                    else:
                        co[k] = copy.deepcopy(v)
            else:
                sub_id = act.get("sub_id")
                if not sub_id and loc.get("part_id") and str(loc["part_id"]).startswith(f"{obj['id']}."):
                    sub_id = str(loc["part_id"])[len(obj["id"]) + 1:]
                if not sub_id:
                    raise EditConflictError("set_part_override requires child_id or sub_id", code="MISSING_PART")
                if loc.get("selection_scope") == "part" and loc.get("part_id") and f"{obj['id']}.{sub_id}" != loc["part_id"]:
                    raise EditConflictError(
                        f"Selected sub-part {loc['part_id']!r} (scope=part) does not match sub_id {sub_id!r}.",
                        code="PART_SCOPE_MISMATCH",
                        details={"selected_part_id": loc["part_id"], "sub_id": sub_id},
                    )
                compiled_now = compile_scene(new_doc, catalog=catalog)
                full_pid = f"{obj['id']}.{sub_id}"
                if full_pid not in compiled_now.parts_by_id:
                    raise EditConflictError(
                        f"Part {full_pid!r} not found on object {obj['id']!r}.",
                        code="MISSING_PART",
                        details={"object_id": obj["id"], "sub_id": sub_id},
                    )
                allowed_part_patch = {"color", "appearance", "deleted"}
                bad_pk = sorted(set(patch.keys()) - allowed_part_patch)
                if bad_pk:
                    raise EditConflictError(
                        f"Part-level override on {full_pid!r} only supports {sorted(allowed_part_patch)}, got unknown key(s): {bad_pk}",
                        code="UNKNOWN_PARAM_KEY",
                        details={"part_id": full_pid, "unknown_keys": bad_pk},
                    )
                po = ov.setdefault("parts", {}).setdefault(str(sub_id), {})
                po.update(copy.deepcopy(patch))
            mark_obj(obj["id"])

        elif op == "update_template":
            tid = str(act["template_id"])
            if tid not in new_doc.get("templates", {}):
                raise EditConflictError(f"Template {tid!r} not found", code="MISSING_TEMPLATE")
            # Check all instances of this template (and their descendants) for protection / readonly_ref!
            for inst in new_doc["objects"]:
                if inst.get("template_id") == tid:
                    check_writable(inst, action_name=op, force_flag=force, check_descendants=True)
            tmpl = new_doc["templates"][tid]
            if "key" in act:
                valid_tmpl_keys = set((tmpl.get("params") or {}).keys())
                if tmpl.get("kind") in ALLOWED_PARAM_KEYS_BY_KIND:
                    valid_tmpl_keys |= set(ALLOWED_PARAM_KEYS_BY_KIND[tmpl["kind"]])
                for ch in tmpl.get("children") or []:
                    for src_k in (ch.get("param_bindings") or {}).values():
                        valid_tmpl_keys.add(str(src_k))
                    for src_spec in (ch.get("transform_bindings") or {}).values():
                        if isinstance(src_spec, dict) and src_spec.get("key"):
                            valid_tmpl_keys.add(str(src_spec["key"]))
                        elif isinstance(src_spec, str):
                            valid_tmpl_keys.add(src_spec)
                top_key = str(act["key"]).split(".")[0]
                if top_key not in valid_tmpl_keys:
                    raise EditConflictError(
                        f"Template {tid!r} has no parameter key {act['key']!r}; valid keys: {sorted(valid_tmpl_keys)}",
                        code="UNKNOWN_PARAM_KEY",
                        details={"template_id": tid, "key": act["key"], "valid_keys": sorted(valid_tmpl_keys)},
                    )
                _set_nested(tmpl.setdefault("params", {}), act["key"], act["value"])
            if "child_id" in act and "patch" in act:
                found = False
                for ch in tmpl.get("children", []):
                    if ch["id"] == act["child_id"]:
                        for k, v in act["patch"].items():
                            if isinstance(v, dict) and isinstance(ch.get(k), dict):
                                ch[k].update(copy.deepcopy(v))
                            else:
                                ch[k] = copy.deepcopy(v)
                        found = True
                        break
                if not found:
                    raise EditConflictError(f"Template {tid!r} has no child {act['child_id']!r}", code="MISSING_CHILD")
            if tid not in touched_templates:
                touched_templates.append(tid)
            for o in new_doc["objects"]:
                if o.get("template_id") == tid:
                    mark_obj(o["id"])

        elif op == "set_environment":
            env = new_doc.setdefault("environment", {})
            for k, v in act.get("patch", {}).items():
                if isinstance(v, dict) and isinstance(env.get(k), dict):
                    env[k].update(copy.deepcopy(v))
                else:
                    env[k] = copy.deepcopy(v)

        elif op == "set_camera":
            cam = copy.deepcopy(act["camera"])
            if not isinstance(cam, dict) or not cam.get("id"):
                raise SchemaError("set_camera requires a camera dict with non-empty 'id'", code="INVALID_CAMERA")
            new_doc.setdefault("cameras", {})[cam["id"]] = cam

        elif op == "reconnect_anchor":
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            _run_reconnect_anchor(loc["object"], act, force_flag=force)
            stale_anchored_objects.pop(loc["object"]["id"], None)

        elif op == "explode_object":
            # Decompose a parametric object (e.g. stairs or repeat) into individually editable child box/primitive/native objects
            loc = resolve_unique_loc(str(act["target"]))
            guard_part_scope(loc, action_name=op)
            obj = loc["object"]
            check_writable(obj, action_name=op, force_flag=force, check_descendants=True)
            oid = obj["id"]
            compiled_now = compile_scene(new_doc, catalog=catalog)
            parts = compiled_now.parts_by_owner.get(oid) or []
            if not parts:
                raise EditConflictError(f"Object {oid!r} has no compiled parts to explode", code="EMPTY_EXPLODE")
            new_children = []
            for p in parts:
                sub_slug = p.part_id.replace(".", "__")
                if p.shape in ("native_mesh", "native_proxy"):
                    child_obj = {
                        "id": sub_slug,
                        "name": p.name,
                        "kind": "native_asset",
                        "management": obj.get("management", "generated"),
                        "transform": {
                            "position": [round(float(x), 5) for x in p.position],
                            "rotation": [round(float(x), 4) for x in p.rotation],
                            "scale": [round(float(x), 5) for x in p.scale],
                        },
                        "params": {
                            "asset_id": str(p.prefab_id),
                            "seat_on_ground": False,
                            "semantic_role": p.semantic_role,
                            "collision": dict(p.collision),
                        },
                        "relations": {"ground_mode": p.ground_mode, "exploded_from": oid},
                    }
                else:
                    child_obj = {
                        "id": sub_slug,
                        "name": p.name,
                        "kind": "box" if p.shape == "box" else "primitive",
                        "management": obj.get("management", "generated"),
                        "transform": {
                            "position": [round(float(x), 5) for x in p.position],
                            "rotation": [round(float(x), 4) for x in p.rotation],
                            "scale": [1.0, 1.0, 1.0],
                        },
                        "params": {
                            **({"shape": p.shape} if p.shape != "box" else {}),
                            "size": [round(float(x), 5) for x in p.world_size],
                            "anchor": "center",
                            "appearance": {
                                "custom_color_enabled": p.appearance["custom_color_enabled"],
                                "color": p.appearance["color"],
                                "opacity": p.appearance["opacity"],
                                "blend_mode": p.appearance["blend_mode"],
                                "custom_material_enabled": p.appearance["custom_material_enabled"],
                                "fill_material": p.appearance["fill_material"],
                            },
                            "semantic_role": p.semantic_role,
                            "collision": dict(p.collision),
                        },
                        "relations": {"ground_mode": p.ground_mode, "exploded_from": oid},
                    }
                new_children.append(child_obj)
            # Replace original object with exploded editable child objects
            rebuilt = []
            for o in new_doc["objects"]:
                if o["id"] == oid:
                    rebuilt.extend(new_children)
                else:
                    rebuilt.append(o)
            new_doc["objects"] = rebuilt
            mark_obj(oid)
            for ch in new_children:
                mark_obj(ch["id"])

        else:
            raise EditConflictError(f"Unsupported edit op {op!r} at action index {idx}", code="UNSUPPORTED_OP")

    if stale_anchored_objects:
        stale_summary = {k: sorted(v) for k, v in stale_anchored_objects.items()}
        raise EditConflictError(
            f"Anchored object(s) {sorted(stale_summary.keys())} were left stale because endpoint(s) moved AFTER "
            "the last reconnect_anchor (or without reconnect_anchor). Place reconnect_anchor AFTER the final move, "
            "pass auto_reconnect=true, or pass allow_stale_anchors=true explicitly.",
            code="ANCHOR_RECONNECT_REQUIRED",
            details={"stale_anchors": stale_summary, "dependent_anchors": sorted(stale_summary.keys())},
        )

    return new_doc, touched_objects, touched_templates, authorized_protected


def _part_fingerprint(p) -> dict[str, Any]:
    return {
        "prefab_id": p.prefab_id,
        "pos": [round(x, 6) for x in p.position],
        "rot": [round(x, 4) for x in p.rotation],
        "scl": [round(x, 6) for x in p.scale],
        "color": p.appearance["color"],
        "blend": p.appearance["blend_mode"],
        "opacity": round(float(p.appearance["opacity"]), 3),
        "material": p.appearance["fill_material"],
        "collision": p.collision,
        "is_static": bool(p.is_static),
        "export_group": p.export_group,
    }


def _assert_no_unauthorized_protected_mutation(
    before_doc: dict[str, Any],
    before_compiled: CompiledScene,
    after_compiled: CompiledScene,
    *,
    allow_protected: bool,
    authorized_protected: set[str],
) -> None:
    """Universal post-compile invariant: NO readonly_ref or unauthorized protected object may change in world space!"""
    diff = compute_semantic_diff(before_compiled, after_compiled)
    changed_set = set(diff["changed_objects"])
    for o in before_doc.get("objects", []):
        oid = o["id"]
        if oid not in changed_set:
            continue
        mgmt = o.get("management", "generated")
        if mgmt == "readonly_ref":
            raise EditConflictError(
                f"Invariant violation: readonly_ref object {oid!r} would be modified by this edit.",
                code="READONLY_REF",
                details={"object_id": oid},
            )
        if mgmt == "protected" and not (allow_protected or oid in authorized_protected):
            raise EditConflictError(
                f"Invariant violation: protected object {oid!r} would be indirectly modified by this edit.",
                code="PROTECTED_OBJECT",
                details={"object_id": oid},
            )


def compute_semantic_diff(before: CompiledScene, after: CompiledScene) -> dict[str, Any]:
    """Compare two compiled scenes object-by-object and part-by-part."""
    all_owners = sorted(set(before.parts_by_owner.keys()) | set(after.parts_by_owner.keys()))
    changed_objects: list[str] = []
    unchanged_objects: list[str] = []
    added_objects: list[str] = []
    removed_objects: list[str] = []

    for oid in all_owners:
        in_b = oid in before.parts_by_owner
        in_a = oid in after.parts_by_owner
        if not in_b and in_a:
            added_objects.append(oid)
            changed_objects.append(oid)
            continue
        if in_b and not in_a:
            removed_objects.append(oid)
            changed_objects.append(oid)
            continue
        bp = {p.part_id: _part_fingerprint(p) for p in before.parts_by_owner[oid]}
        ap = {p.part_id: _part_fingerprint(p) for p in after.parts_by_owner[oid]}
        if bp == ap:
            unchanged_objects.append(oid)
        else:
            changed_objects.append(oid)

    b_parts = {p.part_id: _part_fingerprint(p) for p in before.parts}
    a_parts = {p.part_id: _part_fingerprint(p) for p in after.parts}
    added_parts = sorted(set(a_parts) - set(b_parts))
    removed_parts = sorted(set(b_parts) - set(a_parts))
    modified_parts = sorted(k for k in (set(a_parts) & set(b_parts)) if a_parts[k] != b_parts[k])
    unchanged_parts = sorted(k for k in (set(a_parts) & set(b_parts)) if a_parts[k] == b_parts[k])

    return {
        "before_revision": before.revision,
        "after_revision": after.revision,
        "changed_objects": changed_objects,
        "unchanged_objects": unchanged_objects,
        "added_objects": added_objects,
        "removed_objects": removed_objects,
        "part_counts": {
            "before": len(before.parts),
            "after": len(after.parts),
            "delta": len(after.parts) - len(before.parts),
            "added": len(added_parts),
            "removed": len(removed_parts),
            "modified": len(modified_parts),
            "unchanged": len(unchanged_parts),
        },
        "modified_parts": modified_parts,
        "added_parts": added_parts,
        "removed_parts": removed_parts,
    }


def _check_existing_operation_id(
    doc: dict[str, Any],
    op_id: str,
    actions_sha: str,
    *,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Return idempotent replay response ONLY if existing op_id had identical canonical actions; else raise OPERATION_ID_CONFLICT."""
    for entry in doc.get("edit_log", []):
        if entry.get("operation_id") == op_id:
            prev_sha = entry.get("actions_sha256")
            if not prev_sha:
                prev_sha, _ = _canonical_actions_sha256(doc, entry.get("actions", []), shotmap=shotmap, catalog=catalog)
            if prev_sha == actions_sha:
                return {
                    "ok": True,
                    "idempotent_replay": True,
                    "operation_id": op_id,
                    "revision": doc["revision"],
                    "message": f"Operation {op_id!r} with identical actions was already applied at revision {entry['revision']}; skipping duplicate.",
                }
            raise EditConflictError(
                f"Operation ID {op_id!r} was already applied at revision {entry['revision']} with DIFFERENT actions/payload. "
                "Use a new unique operation_id for a different edit.",
                code="OPERATION_ID_CONFLICT",
                details={
                    "operation_id": op_id,
                    "previous_revision": entry["revision"],
                    "previous_actions_sha256": prev_sha[:16],
                    "incoming_actions_sha256": actions_sha[:16],
                },
            )
    return None


def plan_edit(
    scene_path: str | Path,
    edit_spec: dict[str, Any],
    *,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Dry-run an edit specification without modifying disk; returns exact semantic diff & checks."""
    path = Path(scene_path).resolve()
    doc = load_project(path)
    expected_rev = edit_spec.get("expected_revision")
    if expected_rev is None:
        raise EditConflictError("edit_spec must specify expected_revision", code="MISSING_EXPECTED_REVISION")
    if int(expected_rev) != int(doc["revision"]):
        raise EditConflictError(
            f"Stale edit rejected: expected_revision={expected_rev}, current scene revision={doc['revision']}",
            code="STALE_REVISION",
            details={"expected_revision": expected_rev, "current_revision": doc["revision"]},
        )

    if not bool(edit_spec.get("allow_external_drift", False)):
        _check_external_content_drift(path, doc, expected_content_sha256=edit_spec.get("expected_content_sha256"))

    raw_actions = edit_spec.get("actions", [])
    op_id = str(edit_spec.get("operation_id") or "").strip()
    actions_sha, _ = _canonical_actions_sha256(doc, raw_actions, shotmap=shotmap, catalog=catalog)
    if op_id:
        replay = _check_existing_operation_id(doc, op_id, actions_sha, shotmap=shotmap, catalog=catalog)
        if replay is not None:
            return replay

    allow_prot = bool(edit_spec.get("allow_protected", False))
    before_compiled = compile_scene(doc, catalog=catalog)
    new_doc, touched_objs, touched_tmpls, auth_prot = _apply_actions_to_doc(
        doc,
        raw_actions,
        allow_protected=allow_prot,
        shotmap=shotmap,
        catalog=catalog,
    )
    new_doc["revision"] = int(doc["revision"]) + 1
    validate_scene_doc(new_doc)
    after_compiled = compile_scene(new_doc, catalog=catalog)
    _assert_no_unauthorized_protected_mutation(
        doc, before_compiled, after_compiled, allow_protected=allow_prot, authorized_protected=auth_prot
    )
    diff = compute_semantic_diff(before_compiled, after_compiled)

    return {
        "ok": True,
        "idempotent_replay": False,
        "operation_id": op_id or None,
        "from_revision": doc["revision"],
        "to_revision": new_doc["revision"],
        "base_content_sha256": _scene_content_digest(doc),
        "touched_objects": touched_objs,
        "touched_templates": touched_tmpls,
        "diff": diff,
        "warnings": after_compiled.warnings,
    }


def apply_edit(
    scene_path: str | Path,
    edit_spec: dict[str, Any],
    *,
    shotmap: dict[str, Any] | None = None,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate, dry-run, and atomically commit an edit to scene_path.

    On any schema, parametric, protection, drift, or revision error, the original file on disk is UNTOUCHED.
    """
    path = Path(scene_path).resolve()
    assert_not_managed_snapshot_target(path, context="apply_edit")
    with exclusive_file_lock(_scene_lock_path(path)):
        doc = load_project(path)

        expected_rev = edit_spec.get("expected_revision")
        if expected_rev is None:
            raise EditConflictError("edit_spec must specify expected_revision", code="MISSING_EXPECTED_REVISION")
        if int(expected_rev) != int(doc["revision"]):
            raise EditConflictError(
                f"Stale edit rejected: expected_revision={expected_rev}, current scene revision={doc['revision']}",
                code="STALE_REVISION",
                details={"expected_revision": expected_rev, "current_revision": doc["revision"]},
            )

        op_id = str(edit_spec.get("operation_id") or "").strip()
        if not op_id:
            raise EditConflictError(
                "edit_spec must specify a non-empty operation_id (never silently auto-generated).",
                code="MISSING_OPERATION_ID",
            )

        if not bool(edit_spec.get("allow_external_drift", False)):
            _check_external_content_drift(path, doc, expected_content_sha256=edit_spec.get("expected_content_sha256"))

        raw_actions = edit_spec.get("actions", [])
        actions_sha, resolved_actions = _canonical_actions_sha256(doc, raw_actions, shotmap=shotmap, catalog=catalog)
        replay = _check_existing_operation_id(doc, op_id, actions_sha, shotmap=shotmap, catalog=catalog)
        if replay is not None:
            return replay

        allow_prot = bool(edit_spec.get("allow_protected", False))
        before_compiled = compile_scene(doc, catalog=catalog)
        new_doc, touched_objs, touched_tmpls, auth_prot = _apply_actions_to_doc(
            doc,
            raw_actions,
            allow_protected=allow_prot,
            shotmap=shotmap,
            catalog=catalog,
        )
        new_doc["revision"] = int(doc["revision"]) + 1
        validate_scene_doc(new_doc)
        after_compiled = compile_scene(new_doc, catalog=catalog)
        _assert_no_unauthorized_protected_mutation(
            doc, before_compiled, after_compiled, allow_protected=allow_prot, authorized_protected=auth_prot
        )
        diff = compute_semantic_diff(before_compiled, after_compiled)

        # Store per-object, template, camera & environment before/after snapshots for true selective undo!
        before_by_id = {o["id"]: o for o in doc["objects"]}
        after_by_id = {o["id"]: o for o in new_doc["objects"]}
        obj_deltas: dict[str, dict[str, Any]] = {}
        for oid in touched_objs:
            obj_deltas[oid] = {
                "before": copy.deepcopy(before_by_id.get(oid)),
                "after": copy.deepcopy(after_by_id.get(oid)),
            }
        tmpl_deltas: dict[str, dict[str, Any]] = {}
        for tid in touched_tmpls:
            tmpl_deltas[tid] = {
                "before": copy.deepcopy(doc.get("templates", {}).get(tid)),
                "after": copy.deepcopy(new_doc.get("templates", {}).get(tid)),
            }

        before_cams = doc.get("cameras") or {}
        after_cams = new_doc.get("cameras") or {}
        touched_cameras: list[str] = []
        camera_deltas: dict[str, dict[str, Any]] = {}
        for cid in sorted(set(before_cams.keys()) | set(after_cams.keys())):
            if before_cams.get(cid) != after_cams.get(cid):
                touched_cameras.append(cid)
                camera_deltas[cid] = {
                    "before": copy.deepcopy(before_cams.get(cid)),
                    "after": copy.deepcopy(after_cams.get(cid)),
                }

        before_env = doc.get("environment")
        after_env = new_doc.get("environment")
        env_changed = before_env != after_env
        environment_delta = (
            {"before": copy.deepcopy(before_env), "after": copy.deepcopy(after_env)}
            if env_changed
            else None
        )

        log_entry = {
            "revision": new_doc["revision"],
            "base_revision": doc["revision"],
            "operation_id": op_id,
            "actions_sha256": actions_sha,
            "timestamp": _utc_now(),
            "summary": str(edit_spec.get("summary") or f"Edit {', '.join(touched_objs) or 'scene'}"),
            "actions": copy.deepcopy(raw_actions),
            "resolved_actions": resolved_actions,
            "touched_objects": touched_objs,
            "touched_templates": touched_tmpls,
            "touched_cameras": touched_cameras,
            "touched_environment": env_changed,
            "object_deltas": obj_deltas,
            "template_deltas": tmpl_deltas,
            "camera_deltas": camera_deltas,
            "environment_delta": environment_delta,
            "undone": False,
        }
        new_doc.setdefault("edit_log", []).append(log_entry)

        _commit_scene_atomic_locked(path, new_doc, baseline_doc=doc)

        return {
            "ok": True,
            "idempotent_replay": False,
            "operation_id": op_id,
            "from_revision": doc["revision"],
            "to_revision": new_doc["revision"],
            "content_sha256": _scene_content_digest(new_doc),
            "touched_objects": touched_objs,
            "touched_templates": touched_tmpls,
            "touched_cameras": touched_cameras,
            "touched_environment": env_changed,
            "diff": diff,
            "warnings": after_compiled.warnings,
        }


def rollback_full(scene_path: str | Path, target_revision: int, *, summary: str = "") -> dict[str, Any]:
    """Level-1 Disaster Rollback: restore full scene content from saved revision snapshot as a new revision."""
    path = Path(scene_path).resolve()
    assert_not_managed_snapshot_target(path, context="rollback_full")
    with exclusive_file_lock(_scene_lock_path(path)):
        current = load_project(path)
        target_doc = _load_verified_snapshot(path, current, int(target_revision))

        restored = clone_doc(target_doc)
        new_rev = int(current["revision"]) + 1
        restored["revision"] = new_rev
        if current.get("lineage_id"):
            restored["lineage_id"] = current["lineage_id"]
        # Keep monotonic audit trail from current edit_log + append rollback record
        restored["edit_log"] = copy.deepcopy(current.get("edit_log", []))
        restored["edit_log"].append({
            "revision": new_rev,
            "base_revision": current["revision"],
            "operation_id": f"rollback_to_rev{target_revision}_at_{new_rev}",
            "timestamp": _utc_now(),
            "summary": summary or f"Full rollback to revision {target_revision}",
            "kind": "full_rollback",
            "rolled_back_to": int(target_revision),
            "touched_objects": sorted(set(o["id"] for o in current["objects"]) | set(o["id"] for o in restored["objects"])),
            "touched_templates": [],
            "object_deltas": {},
            "template_deltas": {},
            "undone": False,
        })

        before_c = compile_scene(current)
        after_c = compile_scene(restored)
        diff = compute_semantic_diff(before_c, after_c)
        _commit_scene_atomic_locked(path, restored, baseline_doc=current)
        return {
            "ok": True,
            "kind": "full_rollback",
            "rolled_back_to": int(target_revision),
            "from_revision": current["revision"],
            "to_revision": new_rev,
            "diff": diff,
        }


def undo_operation(
    scene_path: str | Path,
    operation_id: str,
    *,
    force: bool = False,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Level-2 Selective Local Undo: revert one historical operation (objects, templates, cameras, environment)
    while preserving unrelated later edits and blocking external drift or real forward conflicts.
    """
    path = Path(scene_path).resolve()
    assert_not_managed_snapshot_target(path, context="undo_operation")
    with exclusive_file_lock(_scene_lock_path(path)):
        current = load_project(path)
        if not force:
            _check_external_content_drift(path, current)

        log = current.get("edit_log", [])
        target_idx = None
        for idx, entry in enumerate(log):
            if entry.get("operation_id") == operation_id:
                target_idx = idx
                break
        if target_idx is None:
            raise EditConflictError(f"Operation {operation_id!r} not found in edit_log", code="UNKNOWN_OPERATION")
        target_entry = log[target_idx]
        if target_entry.get("undone"):
            raise EditConflictError(f"Operation {operation_id!r} was already undone", code="ALREADY_UNDONE")

        target_objs = set(target_entry.get("touched_objects", []))
        target_tmpls = set(target_entry.get("touched_templates", []))
        target_cams = set(target_entry.get("touched_cameras", []))
        target_env = bool(target_entry.get("touched_environment", False))
        later_conflicts: list[dict[str, Any]] = []
        for later in log[target_idx + 1:]:
            # Skip already-undone ops AND selective_undo records (which cancelled an op rather than creating a new forward conflict!)
            if later.get("undone") or later.get("kind") == "selective_undo":
                continue
            overlap_objs = sorted(target_objs & set(later.get("touched_objects", [])))
            overlap_tmpls = sorted(target_tmpls & set(later.get("touched_templates", [])))
            overlap_cams = sorted(target_cams & set(later.get("touched_cameras", [])))
            overlap_env = target_env and bool(later.get("touched_environment", False))
            if overlap_objs or overlap_tmpls or overlap_cams or overlap_env:
                later_conflicts.append({
                    "operation_id": later.get("operation_id"),
                    "revision": later.get("revision"),
                    "summary": later.get("summary"),
                    "overlap_objects": overlap_objs,
                    "overlap_templates": overlap_tmpls,
                    "overlap_cameras": overlap_cams,
                    "overlap_environment": overlap_env,
                })

        if later_conflicts and not force:
            raise EditConflictError(
                f"Selective undo of {operation_id!r} conflicts with {len(later_conflicts)} later operation(s) touching the same target(s).",
                code="UNDO_CONFLICT",
                details={"operation_id": operation_id, "conflicts": later_conflicts},
            )

        # Also guard against out-of-band manual edits on any target object even when no snapshot existed on disk!
        obj_deltas = target_entry.get("object_deltas") or {}
        if not force and not later_conflicts:
            cur_by_id = {o["id"]: o for o in current["objects"]}
            for oid, delta in obj_deltas.items():
                if "after" in delta and cur_by_id.get(oid) != delta["after"]:
                    raise EditConflictError(
                        f"Object {oid!r} current state differs from operation {operation_id!r}'s recorded result "
                        "(likely manually modified on disk). Refusing to overwrite; pass --force to override.",
                        code="EXTERNAL_CONTENT_DRIFT",
                        details={"operation_id": operation_id, "object_id": oid},
                    )

        new_doc = clone_doc(current)
        # Restore templates touched by target_entry
        for tid, delta in (target_entry.get("template_deltas") or {}).items():
            if delta.get("before") is None:
                new_doc.get("templates", {}).pop(tid, None)
            else:
                new_doc.setdefault("templates", {})[tid] = copy.deepcopy(delta["before"])

        # Restore cameras touched by target_entry
        reverted_cameras: list[str] = []
        for cid, delta in (target_entry.get("camera_deltas") or {}).items():
            if delta.get("before") is None:
                new_doc.get("cameras", {}).pop(cid, None)
            else:
                new_doc.setdefault("cameras", {})[cid] = copy.deepcopy(delta["before"])
            reverted_cameras.append(cid)

        # Restore environment touched by target_entry
        reverted_environment = False
        env_delta = target_entry.get("environment_delta")
        if env_delta is not None:
            if env_delta.get("before") is None:
                new_doc.pop("environment", None)
            else:
                new_doc["environment"] = copy.deepcopy(env_delta["before"])
            reverted_environment = True

        # Restore objects touched by target_entry while leaving all other objects (e.g. later-added trees!) untouched!
        rebuilt_objects: list[dict[str, Any]] = []
        restored_ids: set[str] = set()
        for obj in new_doc["objects"]:
            oid = obj["id"]
            if oid in obj_deltas:
                before_obj = obj_deltas[oid].get("before")
                if before_obj is not None:
                    rebuilt_objects.append(copy.deepcopy(before_obj))
                # if before_obj is None, the op had added this object -> undo removes it
                restored_ids.add(oid)
            else:
                rebuilt_objects.append(obj)
        # If op had removed an object, re-insert its before snapshot
        for oid, delta in obj_deltas.items():
            if oid not in restored_ids and delta.get("before") is not None:
                rebuilt_objects.append(copy.deepcopy(delta["before"]))
        new_doc["objects"] = rebuilt_objects

        new_rev = int(current["revision"]) + 1
        new_doc["revision"] = new_rev
        new_doc["edit_log"][target_idx]["undone"] = True
        new_doc["edit_log"].append({
            "revision": new_rev,
            "base_revision": current["revision"],
            "operation_id": f"undo_{operation_id}_at_{new_rev}",
            "timestamp": _utc_now(),
            "summary": f"Selective undo of {operation_id}",
            "kind": "selective_undo",
            "undid_operation_id": operation_id,
            "touched_objects": sorted(target_objs),
            "touched_templates": sorted(target_tmpls),
            "touched_cameras": sorted(target_cams),
            "touched_environment": target_env,
            "object_deltas": {},
            "template_deltas": {},
            "camera_deltas": {},
            "environment_delta": None,
            "undone": False,
        })

        validate_scene_doc(new_doc)
        before_c = compile_scene(current, catalog=catalog)
        after_c = compile_scene(new_doc, catalog=catalog)
        # Enforce protection invariant on selective undo: reverting a parent MUST NOT move a later-locked child!
        _assert_no_unauthorized_protected_mutation(
            current,
            before_c,
            after_c,
            allow_protected=force,
            authorized_protected=set(),
        )
        diff = compute_semantic_diff(before_c, after_c)
        _commit_scene_atomic_locked(path, new_doc, baseline_doc=current)

        return {
            "ok": True,
            "kind": "selective_undo",
            "undid_operation_id": operation_id,
            "from_revision": current["revision"],
            "to_revision": new_rev,
            "preserved_objects": diff["unchanged_objects"],
            "reverted_objects": diff["changed_objects"],
            "reverted_cameras": reverted_cameras,
            "reverted_environment": reverted_environment,
            "diff": diff,
        }


def check_external_sync(
    scene_path: str | Path,
    manifest_path: str | Path,
    gia_path: str | Path,
    *,
    catalog: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compare source scene against a derived GIA & manifest to detect project mismatch, source drift, or external edits."""
    from .verifier_gia import (
        compute_compiled_scene_digest,
        decode_gia_independent,
        verify_compiled_against_decoded,
        verify_gia_against_manifest,
    )

    recover_paired_commit(gia_path, manifest_path)
    doc = load_project(scene_path)
    compiled = compile_scene(doc, catalog=catalog)
    manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    source_rev = int(doc["revision"])
    manifest_rev = int(manifest.get("scene_revision", -1))
    source_pid = doc["project_id"]
    manifest_pid = manifest.get("project_id")

    if manifest_pid != source_pid:
        return {
            "ok": True,
            "sync_mode": "one_way_from_source",
            "status": "project_mismatch",
            "code": "PROJECT_MISMATCH",
            "source_project_id": source_pid,
            "manifest_project_id": manifest_pid,
            "source_revision": source_rev,
            "exported_revision": manifest_rev,
            "external_gia_drifted": False,
            "source_content_drifted": True,
            "external_drift_errors": [
                f"Project ID mismatch: scene={source_pid!r} vs manifest={manifest_pid!r}"
            ],
            "guidance": "源工程与导出清单属于不同项目，请核对路径后再做同步检查。",
        }

    gia_check = verify_gia_against_manifest(gia_path, manifest, run_node_crosscheck=False)
    external_modified = not gia_check["passed"]
    source_advanced = source_rev != manifest_rev

    # Independently cross-check live compiled scene against actual decoded GIA, source mapping, grouping, & merge reverse_lookup!
    source_content_errors: list[str] = []
    live_digest = compute_compiled_scene_digest(compiled)
    if manifest.get("source_scene_digest") and manifest["source_scene_digest"] != live_digest:
        source_content_errors.append(
            f"Source scene content digest drifted at revision {source_rev}: "
            f"live={live_digest[:12]} vs manifest={str(manifest['source_scene_digest'])[:12]}"
        )
    if not external_modified:
        try:
            py_dec = decode_gia_independent(gia_path)
            for err in verify_compiled_against_decoded(compiled, py_dec, manifest):
                if err not in source_content_errors:
                    source_content_errors.append(err)
        except Exception as exc:
            source_content_errors.append(f"Failed to compare source scene with GIA: {exc}")

    source_content_drifted = len(source_content_errors) > 0

    status = "in_sync"
    if external_modified and (source_advanced or source_content_drifted):
        status = "diverged_both_sides"
    elif external_modified:
        status = "external_gia_modified"
    elif source_content_drifted and not source_advanced:
        status = "source_content_drifted"
    elif source_advanced:
        status = "source_newer_than_export"

    return {
        "ok": True,
        "sync_mode": "one_way_from_source",
        "status": status,
        "source_project_id": source_pid,
        "manifest_project_id": manifest_pid,
        "source_revision": source_rev,
        "exported_revision": manifest_rev,
        "source_scene_digest": live_digest,
        "manifest_scene_digest": manifest.get("source_scene_digest"),
        "external_gia_drifted": external_modified,
        "source_content_drifted": source_content_drifted,
        "external_drift_errors": gia_check["errors"],
        "source_drift_errors": source_content_errors,
        "guidance": (
            "单向同步边界：源工程 scene.json 为唯一真源；若外部工具改动了导出 GIA，"
            "请先审阅 external_drift_errors 并决定是否手动迁回源工程，再重新导出，避免覆盖外部修改。"
        ),
    }
