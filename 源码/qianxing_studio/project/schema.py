# 自家 441f40d · miliastra_studio/project/schema.py，适配工坊主稿与实测支点。
"""Canonical project data model (Blender RH Z-up meters, immutable UUIDs, 3-state visibility, property locks, full fingerprints).

Provenance & License:
- Design synthesizes TrenchBroom LinkedGroupUtils protected exceptions (GPL-3.0, commit 6b68189a4),
  Pascal authored-scene-merge (MIT, commit e5520a9f2), and miliastra_scene/stage4 identity/fingerprint lessons.
- Fixes all known legacy flaws:
  1. Never uses object name or list index as identity.
  2. Native 3-state separation: normal / temp_hidden (still exported) / deleted_by_user (template recompute never restores).
  3. Property-level locks with strict booleans (updating one lock never clears others).
  4. Full fingerprint includes Blender delta transform + ALL 6 appearance booleans + lights + cameras.
"""
from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass, field
from typing import Any

from ..protocol.appearance import AppearanceSpec, normalize_appearance, strict_bool
from ..protocol.math3d import eval_blender_matrix_with_delta
from ..protocol.specs import TARGET_GAME_VERSION

PROJECT_FORMAT_VERSION = "qianxing-studio/1"
COORDINATE_SYSTEM = "blender-rh-zup-xyz-rad"
VALID_STATES = frozenset({"normal", "temp_hidden", "deleted_by_user"})
LOCK_FIELDS = frozenset({"all", "transform", "size", "appearance", "material", "delete", "topology", "params", "position", "rotation", "color", "structure", "style", "group", "geometry"})
STRUCTURED_RESTORE_ROOTS = frozenset({"transform", "size", "appearance", "material_slot", "params", "locks", "collision", "climbable", "state"})


def new_uid(prefix: str = "prt") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _round_seq(vals: Any, ndigits: int = 5) -> list[float]:
    return [round(float(v), ndigits) for v in vals]


@dataclass
class PartRecord:
    uid: str
    name: str
    kind: str  # primitive | native_asset | free_mesh | group | parametric | external_part | support_surface
    parent_uid: str | None = None
    template_uid: str | None = None
    cloned_from_uid: str | None = None
    semantic_role: str = "part"
    export_group: str = "default"
    state: str = "normal"  # normal | temp_hidden | deleted_by_user
    export_enabled: bool = True
    # Blender RH Z-up meters & radians
    location: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    rotation_euler: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    scale: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])
    delta_location: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    delta_rotation_euler: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    delta_scale: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])
    size: list[float] = field(default_factory=lambda: [1.0, 1.0, 1.0])
    # Miliastra & modeling parameters
    prefab_id: int | None = 10009001
    shape: str | None = "box"
    model_visible: bool = True
    out_of_range_display_mode: int = 0
    enable_out_of_range_run: bool = False
    material_slot: str = "default"
    appearance: dict[str, Any] = field(default_factory=lambda: AppearanceSpec().to_dict())
    collision: bool = True
    climbable: bool = False
    is_static: bool = True
    gameplay_mounts: list[str] = field(default_factory=list)  # Warn before static-export strips these
    params: dict[str, Any] = field(default_factory=dict)
    locks: dict[str, bool] = field(default_factory=dict)
    lock_owners: dict[str, str] = field(default_factory=dict)
    link: dict[str, Any] = field(default_factory=dict)
    anchors: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Tracking manual edits & source mapping
    generated_baseline: dict[str, Any] | None = None
    manual_override_fields: list[str] = field(default_factory=list)
    mesh_digest: str | None = None
    source_meta: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if self.state not in VALID_STATES:
            raise ValueError(f"Invalid part state {self.state!r}; expected one of {sorted(VALID_STATES)}")
        self.appearance = normalize_appearance(self.appearance).to_dict()
        clean_locks: dict[str, bool] = {}
        for k, v in (self.locks or {}).items():
            if k not in LOCK_FIELDS:
                raise ValueError(f"Unknown lock field {k!r}")
            clean_locks[k] = strict_bool(v, f"locks.{k}")
        self.locks = clean_locks
        self.collision = strict_bool(self.collision, "collision")
        self.climbable = strict_bool(self.climbable, "climbable")
        self.is_static = strict_bool(self.is_static, "is_static")
        self.export_enabled = strict_bool(self.export_enabled, "export_enabled")

    def should_export(self) -> bool:
        """`temp_hidden` still exports; `deleted_by_user` never exports."""
        return self.export_enabled and self.state in ("normal", "temp_hidden")

    def protecting_lock(self,aspect: str="all") -> str | None:
        if self.locks.get(aspect):return aspect
        if self.locks.get("all"):return "all"
        for key,aspects in (("transform",("position","rotation","size")),
                            ("appearance",("material","color")),
                            ("structure",("delete","geometry","topology","group"))):
            if aspect in aspects and self.locks.get(key):return key
        return None

    def is_locked(self, aspect: str = "all") -> bool:
        return self.protecting_lock(aspect) is not None

    def set_lock(self, aspect: str, value: bool) -> None:
        """Update a single lock key without wiping any other existing locks (fixes H/app.js:269)."""
        if aspect not in LOCK_FIELDS:
            raise ValueError(f"Unknown lock field {aspect!r}")
        self.locks[aspect] = strict_bool(value, f"locks.{aspect}")

    def evaluated_matrix_list(self) -> list[list[float]]:
        mat = eval_blender_matrix_with_delta(
            self.location,
            self.rotation_euler,
            self.scale,
            self.delta_location,
            self.delta_rotation_euler,
            self.delta_scale,
        )
        return [[round(float(x), 6) for x in row] for row in mat.tolist()]

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "kind": self.kind,
            "parent_uid": self.parent_uid,
            "template_uid": self.template_uid,
            "cloned_from_uid": self.cloned_from_uid,
            "semantic_role": self.semantic_role,
            "export_group": self.export_group,
            "state": self.state,
            "export_enabled": self.export_enabled,
            "location": list(self.location),
            "rotation_euler": list(self.rotation_euler),
            "scale": list(self.scale),
            "delta_location": list(self.delta_location),
            "delta_rotation_euler": list(self.delta_rotation_euler),
            "delta_scale": list(self.delta_scale),
            "size": list(self.size),
            "prefab_id": self.prefab_id,
            "shape": self.shape,
            "model_visible": self.model_visible,
            "out_of_range_display_mode": self.out_of_range_display_mode,
            "enable_out_of_range_run": self.enable_out_of_range_run,
            "material_slot": self.material_slot,
            "appearance": copy.deepcopy(self.appearance),
            "collision": self.collision,
            "climbable": self.climbable,
            "is_static": self.is_static,
            "gameplay_mounts": list(self.gameplay_mounts),
            "params": copy.deepcopy(self.params),
            "locks": dict(self.locks),
            "lock_owners": dict(self.lock_owners),
            "link": copy.deepcopy(self.link),
            "anchors": copy.deepcopy(self.anchors),
            "generated_baseline": copy.deepcopy(self.generated_baseline),
            "manual_override_fields": list(self.manual_override_fields),
            "mesh_digest": self.mesh_digest,
            "source_meta": copy.deepcopy(self.source_meta),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PartRecord":
        d = dict(data)
        if "climbable" not in d and "penetrable" in d:
            d["climbable"] = bool(d.pop("penetrable"))
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})


@dataclass
class LightRecord:
    uid: str
    name: str
    light_type: str = "POINT"  # POINT | SPOT | SUN | AREA
    location: list[float] = field(default_factory=lambda: [0.0, 0.0, 3.0])
    rotation_euler: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    color_rgb: list[float] = field(default_factory=lambda: [1.0, 0.96, 0.90])
    energy: float = 100.0
    radius: float = 0.25
    spot_size_rad: float = 0.785
    shared_environments: list[str] = field(default_factory=lambda: ["day_noon"])
    locks: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "light_type": self.light_type,
            "location": list(self.location),
            "rotation_euler": list(self.rotation_euler),
            "color_rgb": list(self.color_rgb),
            "energy": float(self.energy),
            "radius": float(self.radius),
            "spot_size_rad": float(self.spot_size_rad),
            "shared_environments": list(self.shared_environments),
            "locks": dict(self.locks),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "LightRecord":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class CameraRecord:
    uid: str
    name: str
    role: str = "custom"  # eye_level | back | eaves_underside | overview | reference | custom
    location: list[float] = field(default_factory=lambda: [0.0, -6.0, 1.55])
    target: list[float] = field(default_factory=lambda: [0.0, 0.0, 1.55])
    fov_deg: float = 50.0
    width: int = 960
    height: int = 640
    locks: dict[str, bool] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "uid": self.uid,
            "name": self.name,
            "role": self.role,
            "location": list(self.location),
            "target": list(self.target),
            "fov_deg": float(self.fov_deg),
            "width": int(self.width),
            "height": int(self.height),
            "locks": dict(self.locks),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "CameraRecord":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class OperationRecord:
    op_id: str
    revision_before: int
    revision_after: int
    summary: str
    payload_hash: str
    actor: str = "user"
    frame_id: int | None = None
    changes: list[dict[str, Any]] = field(default_factory=list)
    undone: bool = False
    receipts: dict[str, str] = field(default_factory=dict)
    proposal: str | None = None
    achieved: dict[str, Any] = field(default_factory=dict)
    gesture: str | None = None
    recovery: dict[str, str] = field(default_factory=dict)
    # 原操作的创建版本用于来源、回执和合并。另存最近一次撤回/重做顺序。
    action_revision: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "op_id": self.op_id,
            "revision_before": self.revision_before,
            "revision_after": self.revision_after,
            "summary": self.summary,
            "payload_hash": self.payload_hash,
            "actor": self.actor,
            "frame_id": self.frame_id,
            "changes": copy.deepcopy(self.changes),
            "undone": self.undone,
            "receipts": dict(self.receipts),
            "proposal": self.proposal,
            "achieved": copy.deepcopy(self.achieved),
            "gesture": self.gesture,
            "recovery": dict(self.recovery),
            **({"action_revision": self.action_revision} if self.action_revision is not None else {}),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "OperationRecord":
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


@dataclass
class ProjectDocument:
    project_uid: str = field(default_factory=lambda: new_uid("prj"))
    name: str = "untitled_miliastra"
    format_version: str = PROJECT_FORMAT_VERSION
    coordinate_system: str = COORDINATE_SYSTEM
    target_game_version: str = TARGET_GAME_VERSION
    tri_prism_profile: str = "centroid"
    branch: str = "main"
    revision: int = 1
    parent_revision: int = 0
    parts: dict[str, PartRecord] = field(default_factory=dict)
    lights: dict[str, LightRecord] = field(default_factory=dict)
    cameras: dict[str, CameraRecord] = field(default_factory=dict)
    environments: dict[str, dict[str, Any]] = field(default_factory=lambda: {
        "day_noon": {"preset": "day_noon", "exposure": 1.0, "sun_elevation_deg": 55.0},
    })
    active_environment: str = "day_noon"
    variants: dict[str, dict[str, Any]] = field(default_factory=dict)
    active_variant: str = "default"
    history: list[OperationRecord] = field(default_factory=list)
    annotations: list[dict[str, Any]] = field(default_factory=list)
    gia_mapping: dict[str, Any] = field(default_factory=dict)
    migration_notes: list[str] = field(default_factory=list)
    settings: dict[str, Any] = field(default_factory=dict)
    definitions: dict[str, Any] = field(default_factory=dict)
    design: dict[str, Any] | None = None

    def add_part(self, part: PartRecord) -> PartRecord:
        if part.uid in self.parts:
            raise ValueError(f"Duplicate part uid: {part.uid}")
        self.parts[part.uid] = part
        return part

    def active_parts(self) -> list[PartRecord]:
        return [p for p in self.parts.values() if p.state != "deleted_by_user"]

    def exportable_parts(self) -> list[PartRecord]:
        return [p for p in self.parts.values() if p.should_export()]

    def find_parts_by_name(self, name: str) -> list[PartRecord]:
        return [p for p in self.parts.values() if p.name == name and p.state != "deleted_by_user"]

    def to_dict(self) -> dict[str, Any]:
        return {
            "project_uid": self.project_uid,
            "name": self.name,
            "format_version": self.format_version,
            "coordinate_system": self.coordinate_system,
            "target_game_version": self.target_game_version,
            "tri_prism_profile": self.tri_prism_profile,
            "branch": self.branch,
            "revision": self.revision,
            "parent_revision": self.parent_revision,
            "content_digest": compute_project_digest(self),
            "parts": {uid: p.to_dict() for uid, p in sorted(self.parts.items())},
            "lights": {uid: l.to_dict() for uid, l in sorted(self.lights.items())},
            "cameras": {uid: c.to_dict() for uid, c in sorted(self.cameras.items())},
            "environments": copy.deepcopy(self.environments),
            "active_environment": self.active_environment,
            "variants": copy.deepcopy(self.variants),
            "active_variant": self.active_variant,
            "history": [op.to_dict() for op in self.history],
            "annotations": copy.deepcopy(self.annotations),
            "gia_mapping": copy.deepcopy(self.gia_mapping),
            "migration_notes": list(self.migration_notes),
            "settings": copy.deepcopy(self.settings),
            "definitions": copy.deepcopy(self.definitions),
            "design": copy.deepcopy(self.design),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ProjectDocument":
        if data.get("format_version") != PROJECT_FORMAT_VERSION:
            raise ValueError(f"Unsupported project format_version: {data.get('format_version')!r}")
        return cls(
            project_uid=str(data["project_uid"]),
            name=str(data.get("name", "untitled")),
            format_version=str(data["format_version"]),
            coordinate_system=str(data.get("coordinate_system", COORDINATE_SYSTEM)),
            target_game_version=str(data.get("target_game_version", TARGET_GAME_VERSION)),
            tri_prism_profile=str(data.get("tri_prism_profile", "centroid")),
            branch=str(data.get("branch", "main")),
            revision=int(data.get("revision", 1)),
            parent_revision=int(data.get("parent_revision", 0)),
            parts={uid: PartRecord.from_dict(p) for uid, p in (data.get("parts") or {}).items()},
            lights={uid: LightRecord.from_dict(l) for uid, l in (data.get("lights") or {}).items()},
            cameras={uid: CameraRecord.from_dict(c) for uid, c in (data.get("cameras") or {}).items()},
            environments=copy.deepcopy(data.get("environments") or {}),
            active_environment=str(data.get("active_environment", "day_noon")),
            variants=copy.deepcopy(data.get("variants") or {}),
            active_variant=str(data.get("active_variant", "default")),
            history=[OperationRecord.from_dict(o) for o in (data.get("history") or [])],
            annotations=copy.deepcopy(data.get("annotations") or []),
            gia_mapping=copy.deepcopy(data.get("gia_mapping") or {}),
            migration_notes=list(data.get("migration_notes") or []),
            settings=copy.deepcopy(data.get("settings",{})),
            definitions=copy.deepcopy(data.get("definitions",{})),
            design=copy.deepcopy(data.get("design")),
        )


def compute_part_fingerprint(part: PartRecord) -> str:
    """Full fingerprint including Blender evaluated matrix (with delta transform), ALL 6 appearance booleans, and topology digest."""
    app = normalize_appearance(part.appearance)
    payload = {
        "uid": part.uid,
        "kind": part.kind,
        "parent_uid": part.parent_uid,
        "state": part.state,
        "export_enabled": part.export_enabled,
        "eval_matrix": part.evaluated_matrix_list(),
        "size": _round_seq(part.size),
        "prefab_id": part.prefab_id,
        "shape": part.shape,
        "material_slot": part.material_slot,
        "appearance_sig": app.fingerprint_tuple(),
        "collision": part.collision,
        "climbable": part.climbable,
        "is_static": part.is_static,
        "params": part.params,
        "locks": part.locks,
        "mesh_digest": part.mesh_digest,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def compute_project_digest(doc: ProjectDocument) -> str:
    payload = {
        "parts": {uid: compute_part_fingerprint(p) for uid, p in sorted(doc.parts.items())},
        "lights": {uid: l.to_dict() for uid, l in sorted(doc.lights.items())},
        "cameras": {uid: c.to_dict() for uid, c in sorted(doc.cameras.items())},
        "environments": doc.environments,
        "active_environment": doc.active_environment,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:24]


def reissue_identity_on_copy(part: PartRecord, *, new_name: str | None = None) -> PartRecord:
    """Duplicate a PartRecord with a guaranteed fresh immutable UID while preserving template & clone provenance."""
    cloned = PartRecord.from_dict(copy.deepcopy(part.to_dict()))
    cloned.cloned_from_uid = part.uid
    cloned.uid = new_uid("prt")
    cloned.name = new_name or f"{part.name}_copy"
    return cloned
