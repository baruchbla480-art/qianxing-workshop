"""Offline 7.3.0 Miliastra asset library adapter (3,412 GLBs + 2,877 WebPs + 197 overrides = 3,008 bound + 404 yellow-warning unbound).

Provenance & License:
- Catalog loading, 197 template_overrides merging, and multi-token search scoring ported from
  Nahida-GIAStudio backend/core/catalog.py (GPL-3.0, commit 59216889c).
- Source code and game assets are strictly separated: game GLBs/WebPs live in user-configured `.gitignore`-excluded
  directory (`本地素材库/7.3.0/library`). Optional read-only mounts supported with zero hardcoded drive paths.
- Optional AssetRetrieval3D vector retriever hook auto-falls back to keyword + 3-axis geometric size search.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

from ..config import StudioConfig, default_asset_library_dir
from ..protocol.specs import PRIMITIVE_SPECS

OVERRIDES_DATA_PATH = Path(__file__).resolve().parent / "data" / "template_overrides.json"


class VectorRetrieverInterface(Protocol):
    """Optional AssetRetrieval3D-compatible embedding retriever interface (Red Line #2)."""

    def query_by_text(self, text: str, top_k: int = 20) -> list[tuple[str, float]]: ...
    def query_by_image(self, image_path: str | Path, top_k: int = 20) -> list[tuple[str, float]]: ...


@dataclass
class AssetEntry:
    key: str  # internalName or primitive name
    template_id: int | None
    name: str
    category: str
    bound: bool
    warning_badge: str | None  # None if bound, "YELLOW_UNBOUND" if 404 unbound
    tags: list[str] = field(default_factory=list)
    aliases: list[str] = field(default_factory=list)
    glb_path: Path | None = None
    thumb_path: Path | None = None
    # Dimensions in Blender XYZ meters (converted from glTF Y-up [x, y_up, z] -> [x, z, y_up])
    dimensions_blender: tuple[float, float, float] = (1.0, 1.0, 1.0)
    bounds_center_blender: tuple[float, float, float] = (0.0, 0.0, 0.0)
    source: str = "offline_7.3.0"
    is_primitive: bool = False

    def to_summary(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "template_id": self.template_id,
            "name": self.name,
            "category": self.category,
            "bound": self.bound,
            "exportable": self.bound,
            "warning_badge": self.warning_badge,
            "tags": list(self.tags),
            "dimensions_blender": [round(v, 4) for v in self.dimensions_blender],
            "has_glb": bool(self.glb_path and self.glb_path.is_file()),
            "has_thumb": bool(self.thumb_path and self.thumb_path.is_file()),
            "source": self.source,
            "is_primitive": self.is_primitive,
        }


class OfflineAssetLibrary:
    def __init__(
        self,
        asset_root: str | Path | None = None,
        *,
        optional_mounts: list[str | Path] | None = None,
        vector_retriever: VectorRetrieverInterface | None = None,
    ) -> None:
        self.asset_root = Path(asset_root) if asset_root else default_asset_library_dir()
        self.library_dir = self.asset_root / "library" if (self.asset_root / "library").is_dir() else self.asset_root
        self.optional_mounts = [Path(p) for p in (optional_mounts or []) if p]
        self.vector_retriever = vector_retriever

        self.entries: dict[str, AssetEntry] = {}
        self.by_template_id: dict[int, AssetEntry] = {}
        self.favorites: list[str] = []
        self.recents: list[str] = []
        self.library_present: bool = False
        self.stats: dict[str, int] = {
            "total_models": 0,
            "bound_models": 0,
            "unbound_models": 0,
            "overrides_applied": 0,
            "thumbs_found": 0,
            "primitives": len(PRIMITIVE_SPECS),
            "mounted_readonly": 0,
        }
        self._load()

    def _load_overrides(self) -> dict[str, dict[str, Any]]:
        if not OVERRIDES_DATA_PATH.is_file():
            return {}
        raw = json.loads(OVERRIDES_DATA_PATH.read_text(encoding="utf-8"))
        return dict(raw.get("overrides") or {})

    def _load(self) -> None:
        # Always load the 11 official primitives so modeling works even without the offline asset archive
        for shape, spec in PRIMITIVE_SPECS.items():
            entry = AssetEntry(
                key=f"primitive:{shape}",
                template_id=spec["prefab_id"],
                name=spec["zh"],
                category="几何体",
                bound=True,
                warning_badge=None,
                tags=["白模", "图元", shape],
                aliases=list(spec.get("aliases", ())),
                dimensions_blender=tuple(float(v) for v in spec["unit_size_blender"]),
                source="builtin_primitives",
                is_primitive=True,
            )
            self.entries[entry.key] = entry
            self.by_template_id[spec["prefab_id"]] = entry

        cat_file = self.library_dir / "catalog.json"
        if cat_file.is_file():
            self.library_present = True
            overrides = self._load_overrides()
            data = json.loads(cat_file.read_text(encoding="utf-8"))
            raw_assets = data.get("assets") or []
            thumbs_dir = self.library_dir / "thumbs"

            for item in raw_assets:
                internal = str(item.get("internalName") or item.get("id") or "")
                raw_id = item.get("id")
                tid: int | None = raw_id if (type(raw_id) is int and raw_id > 0) else None
                name = str(item.get("name") or internal)
                category = str(item.get("category") or "未分类")
                tags = [str(t) for t in (item.get("tags") or [])]
                aliases = [
                    str(a.get("name") if isinstance(a, dict) else a)
                    for a in (item.get("aliases") or [])
                    if a
                ]

                if tid is None and internal in overrides:
                    ov = overrides[internal]
                    if type(ov.get("id")) is int:
                        tid = int(ov["id"])
                        name = str(ov.get("name") or name)
                        category = str(ov.get("category") or category)
                        tags.extend(str(t) for t in (ov.get("tags") or []) if str(t) not in tags)
                        for al in ov.get("aliases") or []:
                            an = str(al.get("name") if isinstance(al, dict) else al)
                            if an and an not in aliases:
                                aliases.append(an)
                        self.stats["overrides_applied"] += 1

                rel_file = item.get("file")
                glb_path = (self.library_dir / rel_file) if rel_file else None
                # Match thumbnail by template_id or internalName
                thumb_path: Path | None = None
                if thumbs_dir.is_dir():
                    for cand_name in (
                        f"{tid}.webp" if tid else None,
                        f"{internal}.webp",
                    ):
                        if cand_name:
                            tp = thumbs_dir / cand_name
                            if tp.is_file():
                                thumb_path = tp
                                break

                dims_raw = item.get("dimensions") or [1.0, 1.0, 1.0]
                bc_raw = item.get("boundsCenter") or [0.0, 0.0, 0.0]
                # glTF Y-up [x, y_up, z] -> Blender Z-up [x, z, y_up]
                dims_bl = (float(dims_raw[0]), float(dims_raw[2]), float(dims_raw[1]))
                bc_bl = (float(bc_raw[0]), float(bc_raw[2]), float(bc_raw[1]))

                is_bound = tid is not None
                entry = AssetEntry(
                    key=internal,
                    template_id=tid,
                    name=name,
                    category=category,
                    bound=is_bound,
                    warning_badge=None if is_bound else "YELLOW_UNBOUND",
                    tags=tags,
                    aliases=aliases,
                    glb_path=glb_path if (glb_path and glb_path.is_file()) else None,
                    thumb_path=thumb_path,
                    dimensions_blender=dims_bl,
                    bounds_center_blender=bc_bl,
                    source="offline_7.3.0",
                    is_primitive=False,
                )
                self.entries[entry.key] = entry
                if tid is not None and tid not in self.by_template_id:
                    self.by_template_id[tid] = entry
                self.stats["total_models"] += 1
                if is_bound:
                    self.stats["bound_models"] += 1
                else:
                    self.stats["unbound_models"] += 1
                if thumb_path is not None:
                    self.stats["thumbs_found"] += 1

        # Optional read-only mount directories (e.g., XingGou / Yuanxing local .glb/.blend folders)
        for mdir in self.optional_mounts:
            if not mdir.is_dir():
                continue
            for f in sorted(mdir.rglob("*")):
                if f.suffix.lower() not in (".glb", ".blend"):
                    continue
                mkey = f"mount:{f.stem}"
                if mkey in self.entries:
                    continue
                self.entries[mkey] = AssetEntry(
                    key=mkey,
                    template_id=None,
                    name=f.stem,
                    category="外部挂载只读",
                    bound=False,
                    warning_badge="YELLOW_UNBOUND",
                    glb_path=f if f.suffix.lower() == ".glb" else None,
                    source=f"readonly_mount:{mdir.name}",
                )
                self.stats["mounted_readonly"] += 1

    def get(self, key_or_id: str | int) -> AssetEntry | None:
        if isinstance(key_or_id, int):
            return self.by_template_id.get(key_or_id)
        s = str(key_or_id).strip()
        if s.isdigit():
            found = self.by_template_id.get(int(s))
            if found:
                return found
        return self.entries.get(s)

    def mark_favorite(self, key: str) -> None:
        if key in self.entries and key not in self.favorites:
            self.favorites.append(key)

    def mark_recent(self, key: str) -> None:
        if key in self.entries:
            if key in self.recents:
                self.recents.remove(key)
            self.recents.insert(0, key)
            self.recents = self.recents[:50]

    def search(
        self,
        *,
        query: str = "",
        category: str | None = None,
        bound_only: bool = False,
        exclude_primitives: bool = False,
        target_size_blender: tuple[float, float, float] | None = None,
        image_query_path: str | Path | None = None,
        page: int = 1,
        page_size: int = 24,
    ) -> dict[str, Any]:
        """Multi-facet search (keyword/ID/alias/category/3-axis size geometry + optional AssetRetrieval3D vector fallback)."""
        vec_scores: dict[str, float] = {}
        search_mode = "keyword_and_geometry"
        if self.vector_retriever is not None:
            try:
                hits = (
                    self.vector_retriever.query_by_image(image_query_path, top_k=page_size * 3)
                    if image_query_path
                    else (self.vector_retriever.query_by_text(query, top_k=page_size * 3) if query else [])
                )
                for k, sc in hits:
                    vec_scores[k] = float(sc)
                if vec_scores:
                    search_mode = "vector_plus_geometry"
            except Exception:
                search_mode = "keyword_and_geometry_fallback"

        tokens = [t.lower() for t in query.strip().split() if t.strip()]
        scored: list[tuple[float, AssetEntry]] = []

        for entry in self.entries.values():
            if bound_only and not entry.bound:
                continue
            if exclude_primitives and entry.is_primitive:
                continue
            if category and entry.category != category:
                continue

            score = 0.0
            if tokens:
                name_l = entry.name.lower()
                key_l = entry.key.lower()
                tid_s = str(entry.template_id or "")
                tags_l = " ".join(entry.tags).lower()
                alias_l = " ".join(entry.aliases).lower()
                matched_tokens = 0
                for tok in tokens:
                    hit = False
                    if tok == tid_s or tok == key_l:
                        score += 200.0
                        hit = True
                    if tok in name_l:
                        score += 50.0 if tok == name_l else 18.0
                        hit = True
                    if tok in tags_l:
                        score += 10.0
                        hit = True
                    if tok in alias_l:
                        score += 6.0
                        hit = True
                    if tok in key_l:
                        score += 5.0
                        hit = True
                    if hit:
                        matched_tokens += 1
                if matched_tokens == 0 and entry.key not in vec_scores:
                    continue
                if matched_tokens == len(tokens):
                    score += 80.0
            else:
                score += 1.0

            if entry.key in vec_scores:
                score += vec_scores[entry.key] * 100.0

            if target_size_blender is not None:
                # 3-axis geometric size similarity (rotation-tolerant on XY)
                tx, ty, tz = (max(0.01, float(v)) for v in target_size_blender)
                ex, ey, ez = (max(0.01, float(v)) for v in entry.dimensions_blender)
                err_a = abs(math.log(ex / tx)) + abs(math.log(ey / ty)) + abs(math.log(ez / tz))
                err_b = abs(math.log(ey / tx)) + abs(math.log(ex / ty)) + abs(math.log(ez / tz))
                size_err = min(err_a, err_b)
                score += max(0.0, 40.0 - size_err * 20.0)

            if entry.bound:
                score += 2.0  # Prefer exportable bound assets on ties
            scored.append((score, entry))

        scored.sort(key=lambda pair: (-pair[0], pair[1].name, pair[1].key))
        total = len(scored)
        start = max(0, (max(1, page) - 1) * max(1, page_size))
        items = [
            {**e.to_summary(), "score": round(sc, 3)}
            for sc, e in scored[start : start + page_size]
        ]
        return {
            "search_mode": search_mode,
            "total": total,
            "page": page,
            "page_size": page_size,
            "items": items,
            "library_present": self.library_present,
        }

    def check_export_binding(self, key_or_id: str | int) -> dict[str, Any]:
        entry = self.get(key_or_id)
        if entry is None:
            return {
                "found": False,
                "exportable": False,
                "warning_badge": "RED_MISSING",
                "reason": f"未在本地素材库中找到 {key_or_id!r}，导出前须换件或补绑定",
            }
        if not entry.bound:
            return {
                "found": True,
                "exportable": False,
                "warning_badge": "YELLOW_UNBOUND",
                "key": entry.key,
                "name": entry.name,
                "reason": f"素材 {entry.name} ({entry.key}) 为 404 项未绑定模型，仅可预览参考，导出前须换件或补绑定",
            }
        return {
            "found": True,
            "exportable": True,
            "warning_badge": None,
            "key": entry.key,
            "template_id": entry.template_id,
            "name": entry.name,
            "reason": None,
        }
