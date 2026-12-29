"""Self-contained bidirectional Miliastra 7.3.0 GIA codec (static, prefab, grouped, dynamic auto-assemble, multi-host import).

Provenance & License:
- Wire layout & static entity fields from GPL-3.0 Miliastra-Tools (commit 44db6abd0) and
  Nahida-GIAStudio backend/core/static_gia.py & gia_import.py (GPL-3.0, commit 59216889c).
- Prefab, dynamic root device components, and auto-assemble node graph ported from GPL-3.0
  Miliastra-Blender-Toolkit gia_writer.py (commit 97402a1e4).
- Lossless unknown-field preservation and world-preserving reparenting ported from GPL-3.0
  miliastra-decoration-splitter gia-splitter.js & transforms.js (commit 11f13de64).
- Modifications: completely self-contained (zero external template .gia binary dependency),
  unified 7.3.0 appearance f1-f14, canonical `climbable` naming (replacing legacy `penetrable`),
  full multi-host import (never dropping hosts 2..N), and unified parent-scale 0.1/1.0 world conversion.
"""
from __future__ import annotations

import base64
import io
import copy
import threading
import secrets
import math
import struct
import time
import zipfile
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .appearance import AppearanceSpec, normalize_appearance
from .math3d import compose_native_trs, decompose_to_parent_native, vec3, shear_risk
from .specs import HOST_PREFAB_ID, MAX_DECORATIONS_PER_HOST, MAX_SCALE_AXIS, TARGET_GAME_VERSION
from .lighting import encode_configuration, read_configuration
from .preserve import state, update_asset
from . import wire as w

GIA_HEADER_MAGIC = (1, 0x326, 3)
GIA_TRAILER_MAGIC = 0x679

ENTITY_DOMAIN = 0x40400000
PREFAB_DOMAIN = 0x40400001
DECORATION_DOMAIN = 0x4000000D
GRAPH_GUID_BASE = 0x40000001

NODE_WHEN_CREATED = 71
NODE_SELF_ENTITY = 73
NODE_GET_TRANSFORM = 99
NODE_CREATE_PREFAB = 252
NODE_SWITCH_FOLLOW = 668


@dataclass
class GiaDecoration:
    guid: int
    name: str
    template_id: int
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    collision: bool = False
    climbable: bool = False
    appearance: AppearanceSpec = field(default_factory=AppearanceSpec)
    owner_id: int | None = None
    source_id: str | None = None
    world_transform: dict[str, tuple[float, float, float]] | None = None
    raw_entry_bytes: bytes | None = None
    dirty: bool = True
    out_of_range_display_mode: int = 0
    enable_out_of_range_run: bool = False
    source_ids: tuple[str, ...] = ()
    _source_index: int | None = field(default=None, repr=False)
    _original: dict[str, Any] = field(default_factory=dict, repr=False)
    model_visible: bool = True
    has_shear_risk: bool = False


@dataclass
class GiaEntity:
    guid: int
    name: str
    template_id: int
    kind: str = "static_entity"  # static_entity | grouped_host | prefab | dynamic_host | environment | other
    position: tuple[float, float, float] = (0.0, 0.0, 0.0)
    rotation: tuple[float, float, float] = (0.0, 0.0, 0.0)
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)
    collision: bool = False
    climbable: bool = False
    model_visible: bool = True
    is_static: bool = True
    dynamic: bool = False
    follow: bool = False
    graph_guid: int | None = None
    shell_id: int = 1402
    variant: int = 0
    appearance: AppearanceSpec = field(default_factory=AppearanceSpec)
    decorations: list[GiaDecoration] = field(default_factory=list)
    dep_decoration_ids: list[int] = field(default_factory=list)
    source_id: str | None = None
    raw_entry_bytes: bytes | None = None
    dirty: bool = True
    out_of_range_display_mode: int = 0
    enable_out_of_range_run: bool = False
    source_ids: tuple[str, ...] = ()
    _source_index: int | None = field(default=None, repr=False)
    _original: dict[str, Any] = field(default_factory=dict, repr=False)
    legacy_wrapper: bool = False
    template_reference: int | None = None
    device_types: tuple[int, ...] = ()
    top_field: int = 1
    members: list[dict[str, Any]] = field(default_factory=list)
    group_owner_id: int | None = None
    _insert_after: int | None = field(default=None, repr=False)


@dataclass
class GiaDocument:
    export_name: str = "miliastra_export"
    mode: str = "grouped_hosts"  # static_entities | prefab | grouped_hosts | dynamic_auto_assemble
    game_version: str = TARGET_GAME_VERSION
    entities: list[GiaEntity] = field(default_factory=list)
    loose_decorations: list[GiaDecoration] = field(default_factory=list)
    node_graphs: list[dict[str, Any]] = field(default_factory=list)
    environments: list[dict[str, Any]] = field(default_factory=list)
    unknown_root_fields: list[w.WireField] = field(default_factory=list)
    raw_source_name: str | None = None
    lights: list[dict[str, Any]] = field(default_factory=list)
    asset_mode: str = "overlimit"
    graph_guid: int | None = None
    warnings: list[str] = field(default_factory=list)
    definitions: dict[int, dict[str, Any]] = field(default_factory=dict, repr=False)
    _source_fields: list[w.WireField] = field(default_factory=list, repr=False)
    _managed_indices: set[int] = field(default_factory=set, repr=False)
    _original: dict[str, Any] = field(default_factory=dict, repr=False)

    def all_decorations(self) -> list[GiaDecoration]:
        out: list[GiaDecoration] = []
        for ent in self.entities:
            out.extend(ent.decorations)
        out.extend(self.loose_decorations)
        return out


# ---------------- Protobuf builders ----------------


def _vec3_bytes(vals: tuple[float, float, float], *, skip_zero: bool = False) -> bytes:
    fs: list[w.WireField] = []
    for idx, v in enumerate(vals, 1):
        fv = float(v)
        if not math.isfinite(fv):
            raise ValueError(f"Non-finite float in GIA vec3: {vals}")
        if not skip_zero or fv != 0.0:
            fs.append(w.fixed32_float_field(idx, fv))
    return w.rebuild_message(fs)


def _id_msg(a: int, b: int | None, val: int) -> bytes:
    fs = [w.varint_field(2, a)]
    if b is not None:
        fs.append(w.varint_field(3, b))
    fs.append(w.varint_field(4, val))
    return w.rebuild_message(fs)


def _comp(container_field: int, kind: int, payload_field: int, payload_bytes: bytes) -> w.WireField:
    return w.bytes_field(
        container_field,
        w.rebuild_message([w.varint_field(1, kind), w.bytes_field(payload_field, payload_bytes)]),
    )


def _appearance_payload(app: AppearanceSpec) -> bytes:
    fs: list[w.WireField] = []
    if app.custom_color_enabled:
        fs.append(w.varint_field(1, 1))
        if app.override_decor_color:
            fs.append(w.varint_field(2, 1))
        fs.append(w.varint_field(3, app.color_argb))
        fs.append(w.fixed32_float_field(4, app.color_strength))
        fs.append(w.varint_field(5, app.color_rgb))
        fs.append(w.varint_field(6, app.blend_mode))
    if app.custom_material_enabled and app.fill_material is not None:
        fs.append(w.varint_field(7, 1))
        if app.override_decor_material:
            fs.append(w.varint_field(8, 1))
        fs.append(w.varint_field(9, app.fill_material))
    if app.custom_finish_enabled:
        fs.append(w.fixed32_float_field(10, app.metallic))
        fs.append(w.fixed32_float_field(11, app.smoothness))
        fs.append(w.varint_field(12, 1))
        if app.override_decor_finish:
            fs.append(w.varint_field(13, 1))
        fs.append(w.varint_field(14, app.finish_mode))
    return w.rebuild_message(fs)


def _collider_payload(collision: bool, climbable: bool) -> bytes:
    fs: list[w.WireField] = []
    if collision:
        fs.append(w.varint_field(1, 1))
    if climbable:
        fs.append(w.varint_field(2, 1))
    return w.rebuild_message(fs)


def _transform_payload(
    pos: tuple[float, float, float],
    rot: tuple[float, float, float],
    scale: tuple[float, float, float],
    *,
    with_sentinel: bool = True,
) -> bytes:
    if min(scale) <= 0.0:
        raise ValueError(f"GIA scale components must be strictly positive, got {scale}")
    fs = [
        w.bytes_field(1, _vec3_bytes(pos, skip_zero=False)),
        w.bytes_field(2, _vec3_bytes(rot, skip_zero=False)),
        w.bytes_field(3, _vec3_bytes(scale, skip_zero=False)),
    ]
    if with_sentinel:
        fs.append(w.varint_field(501, 0xFFFFFFFF))
    return w.rebuild_message(fs)


def _load_payload(enabled: bool) -> bytes:
    return w.rebuild_message([w.varint_field(1 if enabled else 501, 1)])


def _display_payload(mode: int) -> bytes:
    if type(mode) is not int or mode not in (0, 1, 2):
        raise ValueError("远处显示只支持默认、一直显示、一直显示且最高精度")
    return w.rebuild_message([w.varint_field(2, mode)]) if mode else b""


def _encode_decoration_entry(dec: GiaDecoration, owner_id: int | None, *, prefab=False) -> bytes:
    if dec.raw_entry_bytes is not None:
        return update_asset(dec, _appearance_payload, owner_id=owner_id)
    if not owner_id:
        raise ValueError(f"装饰物 {dec.name} 缺少所属宿主")

    name_bytes = dec.name.encode("utf-8")
    core_fields: list[w.WireField] = [
        w.varint_field(1, dec.guid),
        w.varint_field(2, dec.template_id),
        *([w.varint_field(3, 1)] if prefab else []),
        _comp(4, 1, 11, w.rebuild_message([w.bytes_field(1, name_bytes)])),
        _comp(4, 40, 50, w.rebuild_message([w.varint_field(502, owner_id)])),
        _comp(4, 111, 93, b""),
        _comp(5, 1, 11, _transform_payload(dec.position, dec.rotation, dec.scale, with_sentinel=False)),
        _comp(5, 5, 15, _collider_payload(dec.collision, dec.climbable)),
        _comp(5, 2, 12, b""),
        _comp(5, 8, 18, w.rebuild_message(([w.varint_field(1, 1)] if dec.model_visible else []) +
                                          [w.varint_field(501, 1)])),
        _comp(5, 12, 22, _load_payload(dec.enable_out_of_range_run)),
        _comp(5, 20, 30, _display_payload(dec.out_of_range_display_mode)),
        _comp(5, 22, 32, _appearance_payload(dec.appearance)),
        w.bytes_field(11 if prefab else 12, b""),
    ]
    wrap21 = w.rebuild_message([w.bytes_field(1, w.rebuild_message(core_fields))])
    entry_fields = [
        w.bytes_field(1, _id_msg(1, 14, dec.guid)),
        w.bytes_field(3, name_bytes),
        w.varint_field(5, 28),
        w.bytes_field(21, wrap21),
    ]
    return w.rebuild_message(entry_fields)


def _encode_device_components(follow: bool) -> list[w.WireField]:
    out: list[w.WireField] = []

    def _eff_body(label: str) -> bytes:
        return w.rebuild_message([
            w.varint_field(3, 1),
            w.varint_field(4, 1),
            w.bytes_field(5, b""),
            w.bytes_field(6, b""),
            w.fixed32_float_field(7, 1.0),
            w.bytes_field(8, b""),
            w.bytes_field(10, b""),
            w.varint_field(11, 1),
            w.str_field(503, label),
            w.varint_field(507, 13),
        ])

    eff = w.rebuild_message([
        w.varint_field(1, 18),
        w.varint_field(2, 1),
        w.bytes_field(
            28,
            w.rebuild_message([
                w.bytes_field(9, _eff_body("Hit Effect")),
                w.bytes_field(10, _eff_body("Knockdown Effect")),
                w.str_field(11, "GI_RootNode"),
            ]),
        ),
    ])
    out.append(w.bytes_field(8, eff))

    for type_id, fld in ((1, 11), (3, 13), (19, 29), (6, 16), (14, 24)):
        out.append(
            w.bytes_field(
                8,
                w.rebuild_message([w.varint_field(1, type_id), w.varint_field(2, 1), w.bytes_field(fld, b"")]),
            )
        )
    if follow:
        fbody = w.rebuild_message([
            w.str_field(2, "GI_RootNode"),
            w.bytes_field(3, w.rebuild_message([w.fixed32_float_field(1, 1.0), w.fixed32_float_field(3, 1.0)])),
            w.bytes_field(4, b""),
            w.varint_field(5, 1200),
            w.varint_field(6, 1100),
            w.bytes_field(7, w.rebuild_message([w.bytes_field(11, b"")])),
            w.str_field(502, "Completely Follow"),
        ])
        out.append(
            w.bytes_field(
                8,
                w.rebuild_message([w.varint_field(1, 9), w.varint_field(2, 1), w.bytes_field(19, fbody)]),
            )
        )
    return out


def _encode_prefab_entry(ent: GiaEntity) -> bytes:
    if ent.raw_entry_bytes is not None:
        return update_asset(ent, _appearance_payload)

    name_bytes = ent.name.encode("utf-8")
    dec_ids = [d.guid for d in ent.decorations]
    if len(dec_ids) > MAX_DECORATIONS_PER_HOST:
        raise ValueError(f"Host {ent.name!r} has {len(dec_ids)} decorations, exceeding limit {MAX_DECORATIONS_PER_HOST}")

    name_comp_fields = [w.bytes_field(1, name_bytes)]
    if not ent.dynamic:
        name_comp_fields.append(w.varint_field(2, 1))

    comp17 = w.rebuild_message(
        [
            w.fixed32_float_field(1, 1000.0),
            w.fixed32_float_field(3, 500.0),
            w.varint_field(4, 1),
            w.varint_field(5, 1),
            w.bytes_field(6, w.rebuild_message([w.varint_field(2, 10200002)])),
        ]
        + [w.fixed32_float_field(f, 0.1) for f in range(8, 16)]
    )
    root_node = w.rebuild_message([
        w.bytes_field(
            1,
            w.rebuild_message([
                w.str_field(1, "GI_RootNode"),
                w.str_field(2, ""),
                w.str_field(3, ""),
                w.str_field(502, "Center Origin"),
                w.varint_field(504, 1),
                w.str_field(505, "RootNode"),
            ]),
        )
    ])
    if ent.graph_guid:
        binding_payload = w.rebuild_message([
            w.bytes_field(
                1,
                w.rebuild_message([
                    w.bytes_field(
                        1,
                        w.rebuild_message([
                            w.varint_field(1, 1),
                            w.varint_field(2, ent.graph_guid),
                            w.varint_field(501, 20000),
                        ]),
                    )
                ]),
            )
        ])
    else:
        binding_payload = b""

    load_opt = _load_payload(ent.enable_out_of_range_run)
    vis_fields = ([w.varint_field(1, 1)] if ent.model_visible else []) + [w.varint_field(501, 1)]

    body_fields: list[w.WireField] = [
        w.varint_field(1, ent.guid),
        w.varint_field(2, ent.template_id or HOST_PREFAB_ID),
        _comp(6, 1, 11, w.rebuild_message(name_comp_fields)),
        _comp(6, 13, 22, w.rebuild_message([w.varint_field(4, 0xFFFFFFFF)])),
        _comp(6, 14, 23, w.rebuild_message([w.bytes_field(1, w.rebuild_message([w.str_field(3, "MPActionGroup")]))])),
        _comp(6, 38, 48, w.rebuild_message([w.fixed32_float_field(1, 1.0)])),
        _comp(6, 40, 50, w.rebuild_message([w.bytes_field(501, w.encode_packed_varints(dec_ids))]) if dec_ids else b""),
        _comp(6, 111, 93, b""),
        _comp(6, 61, 65, b""),
        _comp(6, 62, 66, b""),
        _comp(7, 1, 11, _transform_payload(ent.position, ent.rotation, ent.scale, with_sentinel=True)),
        _comp(7, 2, 12, b""),
        _comp(7, 3, 13, binding_payload),
        _comp(7, 4, 14, w.rebuild_message([w.varint_field(1, 1)])),
        _comp(7, 5, 15, _collider_payload(ent.collision, ent.climbable)),
        _comp(7, 6, 16, b""),
        _comp(7, 7, 17, comp17),
        _comp(7, 8, 18, w.rebuild_message(vis_fields)),
        _comp(7, 11, 21, root_node),
        _comp(7, 12, 22, load_opt),
        _comp(7, 16, 26, b""),
        _comp(7, 17, 27, b""),
        _comp(7, 19, 29, w.rebuild_message([w.varint_field(1, 1)])),
        _comp(7, 20, 30, _display_payload(ent.out_of_range_display_mode)),
        _comp(7, 22, 32, _appearance_payload(ent.appearance)),
    ]
    if ent.dynamic:
        body_fields.extend(_encode_device_components(ent.follow))
    body_fields.append(w.varint_field(10, 1))

    entry_fields: list[w.WireField] = [w.bytes_field(1, _id_msg(1, 1, ent.guid))]
    for did in dec_ids:
        entry_fields.append(w.bytes_field(2, _id_msg(1, 14, did)))
    if ent.graph_guid:
        entry_fields.append(w.bytes_field(2, _id_msg(5, None, ent.graph_guid)))
    entry_fields.append(w.bytes_field(3, name_bytes))
    entry_fields.append(w.varint_field(5, 1))
    entry_fields.append(w.bytes_field(11, w.rebuild_message([w.bytes_field(1, w.rebuild_message(body_fields))])))
    return w.rebuild_message(entry_fields)


def _encode_entity_entry(ent: GiaEntity) -> bytes:
    """Encode category-3 placed static entity or grouped host (wrapper 12.1, props 5, components 6)."""
    if ent.raw_entry_bytes is not None:
        return update_asset(ent, _appearance_payload)

    name_bytes = ent.name.encode("utf-8")
    dec_ids = [d.guid for d in ent.decorations]
    if len(dec_ids) > MAX_DECORATIONS_PER_HOST:
        raise ValueError(f"Host {ent.name!r} has {len(dec_ids)} decorations, exceeding limit {MAX_DECORATIONS_PER_HOST}")

    name_fields = [w.bytes_field(1, name_bytes)]
    if ent.is_static:
        name_fields.append(w.varint_field(2, 1))
    vis_fields = ([w.varint_field(1, 1)] if ent.model_visible else []) + [w.varint_field(501, 1)]

    core_fields: list[w.WireField] = [
        w.varint_field(1, ent.guid),
        w.bytes_field(2, w.rebuild_message([w.varint_field(1, ent.template_id), w.varint_field(2, 1)])),
        _comp(5, 1, 11, w.rebuild_message(name_fields)),
        _comp(5, 40, 50, w.rebuild_message([w.bytes_field(501, w.encode_packed_varints(dec_ids))]) if dec_ids else b""),
        _comp(6, 1, 11, _transform_payload(ent.position, ent.rotation, ent.scale, with_sentinel=True)),
        _comp(6, 4, 14, w.rebuild_message([w.varint_field(1, 1)])),
        _comp(6, 5, 15, _collider_payload(ent.collision, ent.climbable)),
        _comp(6, 8, 18, w.rebuild_message(vis_fields)),
        _comp(6, 12, 22, _load_payload(ent.enable_out_of_range_run)),
        _comp(6, 20, 30, _display_payload(ent.out_of_range_display_mode)),
        _comp(6, 22, 32, _appearance_payload(ent.appearance)),
        w.varint_field(8, ent.template_id),
    ]
    ent_wrap = w.rebuild_message([
        w.bytes_field(1, w.rebuild_message(core_fields)),
        w.varint_field(2, ent.shell_id),
        w.varint_field(3, ent.variant),
        w.varint_field(4, ent.template_id),
    ])

    entry_fields: list[w.WireField] = [w.bytes_field(1, _id_msg(1, 2, ent.guid))]
    for did in dec_ids:
        entry_fields.append(w.bytes_field(2, _id_msg(1, 14, did)))
    entry_fields.append(w.bytes_field(3, name_bytes))
    entry_fields.append(w.varint_field(5, 3))
    entry_fields.append(w.bytes_field(12, ent_wrap))
    return w.rebuild_message(entry_fields)


def _encode_auto_assemble_graph(graph_guid: int, name: str, follower_guids: list[int]) -> bytes:
    """Ported from GPL-3.0 Miliastra-Blender-Toolkit gia_writer.py:474 writeNodeGraphEntry."""

    def _node_type(tid: int) -> bytes:
        return w.rebuild_message([
            w.varint_field(1, 10001),
            w.varint_field(2, 20000),
            w.varint_field(3, 22000),
            w.varint_field(5, tid),
        ])

    def _pin_id(pid: list[int]) -> bytes:
        fs = [w.varint_field(1, pid[0])]
        if len(pid) > 1 and pid[1]:
            fs.append(w.varint_field(2, pid[1]))
        return w.rebuild_message(fs)

    def _typed_val(val: tuple[int, int, str, Any]) -> bytes:
        cls, dtype, kind, data = val
        fs = [
            w.varint_field(1, cls),
            w.varint_field(2, 1),
            w.bytes_field(4, w.rebuild_message([w.varint_field(1, 1), w.bytes_field(100, w.rebuild_message([w.varint_field(1, dtype)]))])),
        ]
        if kind == "prefab":
            fs.append(w.bytes_field(101, w.rebuild_message([w.varint_field(1, int(data))])))
        elif kind == "string":
            fs.append(w.bytes_field(105, w.rebuild_message([w.str_field(1, str(data))])))
        elif kind == "int":
            fs.append(w.bytes_field(106, w.rebuild_message([w.varint_field(1, int(data))])))
        elif kind == "int_empty":
            fs.append(w.bytes_field(106, b""))
        elif kind == "entity_empty":
            fs.append(w.bytes_field(107, w.rebuild_message([w.bytes_field(1, b"")])))
        return w.rebuild_message(fs)

    def _pin(spec: dict[str, Any]) -> bytes:
        fs = [
            w.bytes_field(1, _pin_id(spec["id"])),
            w.bytes_field(2, _pin_id(spec.get("id2", spec["id"]))),
        ]
        if spec.get("value") is not None:
            fs.append(w.bytes_field(3, _typed_val(spec["value"])))
        if spec.get("dataType") is not None:
            fs.append(w.varint_field(4, int(spec["dataType"])))
        if spec.get("link"):
            lk = spec["link"]
            fs.append(
                w.bytes_field(
                    5,
                    w.rebuild_message([
                        w.varint_field(1, int(lk["node"])),
                        w.bytes_field(2, _pin_id(lk["pin"])),
                        w.bytes_field(3, _pin_id(lk["pin"])),
                    ]),
                )
            )
        return w.rebuild_message(fs)

    def _node(nid: int, ntype: int, x: float, y: float, pins: list[dict[str, Any]] | None = None) -> w.WireField:
        fs = [
            w.varint_field(1, nid),
            w.bytes_field(2, _node_type(ntype)),
            w.bytes_field(3, _node_type(ntype)),
        ]
        for p in pins or []:
            fs.append(w.bytes_field(4, _pin(p)))
        fs.append(w.fixed32_float_field(5, x))
        fs.append(w.fixed32_float_field(6, y))
        return w.bytes_field(3, w.rebuild_message(fs))

    self_id, get_id = 4, 5
    cp_id = lambda k: 2 if k == 0 else self_id + 2 * k
    sw_id = lambda k: 1 if k == 0 else self_id + 2 * k + 1

    g_fields: list[w.WireField] = [
        w.bytes_field(
            1,
            w.rebuild_message([
                w.varint_field(1, 10000),
                w.varint_field(2, 20000),
                w.varint_field(3, 21001),
                w.varint_field(5, graph_guid),
            ]),
        ),
        w.str_field(2, name),
    ]
    first_pins = [{"id": [2], "link": {"node": cp_id(0), "pin": [1]}}] if follower_guids else []
    g_fields.append(_node(3, NODE_WHEN_CREATED, -1235.0, -321.0, first_pins))
    g_fields.append(_node(self_id, NODE_SELF_ENTITY, -1184.0, 48.0))
    g_fields.append(_node(get_id, NODE_GET_TRANSFORM, -1334.0, -96.0, [{"id": [3], "dataType": 1, "link": {"node": self_id, "pin": [4]}}]))

    for k, follower in enumerate(follower_guids):
        x = -844.0 + k * 1130.0
        g_fields.append(
            _node(
                cp_id(k),
                NODE_CREATE_PREFAB,
                x,
                -260.0,
                [
                    {"id": [2], "link": {"node": sw_id(k), "pin": [1]}},
                    {"id": [3], "value": (1, 21, "prefab", follower), "dataType": 21},
                    {"id": [3, 1], "dataType": 12, "link": {"node": get_id, "pin": [4]}},
                    {"id": [3, 2], "value": (7, 12, "entity_empty", None), "dataType": 12, "link": {"node": get_id, "pin": [4, 1]}},
                    {"id": [3, 3], "dataType": 1, "link": {"node": self_id, "pin": [4]}},
                    {"id": [3, 5], "id2": [3, 7], "value": (6, 4, "int_empty", None), "dataType": 4},
                ],
            )
        )
        sw_pins: list[dict[str, Any]] = [
            {"id": [3], "dataType": 1, "link": {"node": cp_id(k), "pin": [4]}},
            {"id": [3, 1], "dataType": 1, "link": {"node": self_id, "pin": [4]}},
            {"id": [3, 2], "value": (5, 6, "string", "GI_RootNode"), "dataType": 6},
            {"id": [3, 3], "value": (7, 12, "entity_empty", None), "dataType": 12},
            {"id": [3, 4], "value": (7, 12, "entity_empty", None), "dataType": 12},
            {"id": [3, 5], "value": (6, 14, "int", 1200), "dataType": 14},
            {"id": [3, 6], "value": (6, 14, "int", 1100), "dataType": 14},
        ]
        if k + 1 < len(follower_guids):
            sw_pins.insert(0, {"id": [2], "link": {"node": cp_id(k + 1), "pin": [1]}})
        g_fields.append(_node(sw_id(k), NODE_SWITCH_FOLLOW, x + 527.0, -259.0, sw_pins))

    graph_msg = w.rebuild_message(g_fields)
    wrap13 = w.rebuild_message([w.bytes_field(1, w.rebuild_message([w.bytes_field(1, graph_msg)]))])
    return w.rebuild_message([
        w.bytes_field(1, _id_msg(5, None, graph_guid)),
        w.str_field(3, name),
        w.varint_field(5, 9),
        w.bytes_field(13, wrap13),
    ])


_ID_LOCK = threading.Lock()
_ID_BLOCKS = {
    "entity": 0x40400000, "prefab": 0x40400000, "decoration": 0x40000000,
    "graph": 0x40000000, "light": 1182793728, "environment": 1186988032,
}
_ID_RANGES = {}


def reserve_ids(count: int, *, kind="entity", avoid=()) -> range:
    """Reserve a consecutive native ID range. Independent invocations never reuse an active range.

    Start a session at a random offset within the proper category, then advance
    monotonically and wrap once. Never assign identifiers belonging to the source file.
    """
    if type(count) is not int or not 0 <= count <= 0x3fffff:
        raise ValueError("编号数量必须在 0 到 4194303 之间")
    if kind not in _ID_BLOCKS:
        raise ValueError(f"无法分配该类型的编号 {kind!r}")
    if not count:
        return range(0)
    base = _ID_BLOCKS[kind]
    last = base + 0x3fffff
    with _ID_LOCK:
        chunks = _ID_RANGES.setdefault(base, [])
        start = chunks[-1][1] if chunks else base + 1 + secrets.randbelow(0x100000)
        busy = sorted(chunks + [(i, i + 1) for i in avoid if base < i <= last])
        for candidate in (start, base + 1):
            for lo, hi in busy:
                if lo >= candidate + count:
                    break
                if hi > candidate:
                    candidate = hi
            if candidate + count - 1 <= last:
                if chunks and chunks[-1][1] == candidate:
                    chunks[-1] = (chunks[-1][0], candidate + count)
                else:
                    chunks.append((candidate, candidate + count))
                return range(candidate, candidate + count)
    raise ValueError("当前会话没有足够的连续空编号，请拆成几个文件")


def _pack(root):
    payload = w.rebuild_message(root)
    header = struct.pack(">5I", 20 + len(payload), *GIA_HEADER_MAGIC, len(payload))
    return header + payload + struct.pack(">I", GIA_TRAILER_MAGIC)


def _unpack(blob):
    if len(blob) < 24:
        raise ValueError(f"GIA 文件不足 24 字节，实际 {len(blob)}")
    if (struct.unpack_from(">5I", blob) != (len(blob) - 4, *GIA_HEADER_MAGIC, len(blob) - 24)
            or struct.unpack_from(">I", blob, len(blob) - 4)[0] != GIA_TRAILER_MAGIC):
        raise ValueError("GIA 文件头、尾标或载荷长度错误")
    return w.parse_fields(blob[20:-4])


def _asset_mode(root):
    fields = [(f.wire_type, f.value) for f in root if f.number == 4]
    if fields == [(0, 1)]:
        return "classic"
    if fields in ([], [(0, 0)]):
        return "overlimit"
    return "unknown"


def detect_asset_mode(blob: bytes) -> str:
    return _asset_mode(_unpack(blob))


def _set_asset_mode(root, mode):
    if _asset_mode(root) == "unknown" or mode not in ("classic", "overlimit"):
        raise ValueError("经典或超限标记无法确定，已拒绝转换")
    if _asset_mode(root) == mode:
        return
    w.remove_fields(root, {4})
    if mode == "classic":
        before_version = next((i for i, f in enumerate(root) if f.number == 5), len(root))
        root.insert(before_version, w.varint_field(4, 1))


def convert_asset_mode(blob: bytes, mode: str) -> bytes:
    """Only manipulate the root scalar tag; embedded byte strings are never searched for patterns."""
    root = _unpack(blob)
    if not any(f.number in (1, 2) and f.wire_type == 2 and w.first_varint(w.parse_fields(f.value), 5)
               for f in root):
        raise ValueError("找不到有效的千星资产，无法确认模式")
    _set_asset_mode(root, mode)
    return _pack(root)


def _id_ok(value):
    return type(value) is int and 0 < value <= 0xffffffff


def _check_model(item, errors):
    label = item.name or item.guid
    if not isinstance(item.name, str) or "\x00" in item.name or (not item.name.strip() and not item.raw_entry_bytes):
        errors.append(f"{label} 名字为空或带空字符")
    if not _id_ok(item.guid):
        errors.append(f"{label} 缺少有效的物件编号")
    if not _id_ok(item.template_id):
        errors.append(f"{label} 没有可用的模板编号，请换成有编号的模型或用白模拼搭")
    for key in ("position", "rotation", "scale"):
        v = getattr(item, key)
        if not isinstance(v, (tuple, list)) or len(v) != 3:
            errors.append(f"{label} {key} 必须有三个坐标")
            continue
        for axis, value in zip("XYZ", v):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                errors.append(f"{label} {key}.{axis} 坐标无效")
            elif key == "scale" and not 0 < value <= MAX_SCALE_AXIS and item._original.get(key) != tuple(v):
                errors.append(f"{label} {axis} 轴倍率 {value} 必须大于零且不超过 {MAX_SCALE_AXIS:g}，请先拆件")
            elif abs(value) > 3.4028234663852886e38:
                errors.append(f"{label} {key}.{axis} 超出单精度范围")
    for key in ("collision", "climbable", "model_visible", "enable_out_of_range_run"):
        if type(getattr(item, key)) is not bool:
            errors.append(f"{label} {key} 需要开关值")
    if type(item.out_of_range_display_mode) is not int or item.out_of_range_display_mode not in (0, 1, 2):
        errors.append(f"{label} 远处显示模式超出 0 至 2")
    if not isinstance(item.appearance, AppearanceSpec):
        errors.append(f"{label} 外观未规范化，请先调用 normalize_appearance")
    elif item._original.get("appearance") != item.appearance:
        try:
            value = normalize_appearance(item.appearance.to_dict())
            if value.fingerprint_tuple() != item.appearance.fingerprint_tuple():
                errors.append(f"{label} 外观有无法输出的冲突字段")
        except (ValueError, TypeError) as exc:
            errors.append(f"{label} 的外观字段无效 {exc}")


def _preflight(doc):
    errors = []
    if doc.mode not in ("prefab", "grouped_hosts", "static_entities", "dynamic_auto_assemble", "mixed"):
        errors.append(f"未知导出模式 {doc.mode}")
    if not (doc.entities or doc.lights or doc.environments or doc.node_graphs or doc.unknown_root_fields):
        errors.append("没有可导出的资产")
    if not doc.game_version and not doc._source_fields:
        errors.append("新稿需要指定目标版本号")
    used = {}
    def remember(ident, label, domain):
        if not _id_ok(ident):
            errors.append(f"{label} 的编号无效")
        elif (domain, ident) in used:
            errors.append(f"{label} 和 {used[domain, ident]} 的编号 {ident} 重复")
        else:
            used[domain, ident] = label
    for ent in doc.entities:
        _check_model(ent, errors)
        remember(ent.guid, ent.name, "root")
        if type(ent.is_static) is not bool or type(ent.dynamic) is not bool or type(ent.follow) is not bool:
            errors.append(f"{ent.name} 的动静态或跟随开关无效")
        if len(ent.decorations) > MAX_DECORATIONS_PER_HOST:
            errors.append(f"{ent.name} 有 {len(ent.decorations)} 件装饰，超过 {MAX_DECORATIONS_PER_HOST}，请按部位拆组")
        for dec in ent.decorations:
            _check_model(dec, errors)
            remember(dec.guid, dec.name, "decoration")
            if dec.owner_id is not None and dec.owner_id != ent.guid:
                errors.append(f"{dec.name} 的宿主编号与所在的组 {ent.name} 不符，请重新挂接")
    for dec in doc.loose_decorations:
        errors.append(f"装饰物 {dec.name} 没有可用的宿主，请先为它指定一个组")
    for item in [*doc.lights, *doc.environments, *doc.node_graphs]:
        remember(item.get("guid"), item.get("name", ""), "configuration" if item.get("category") != 9 else "graph")
    lights = {item["guid"] for item in doc.lights}
    graph_ids = {item["guid"] for item in doc.node_graphs}
    for env in doc.environments:
        links = env["light_ids"]
        if len(links) != len(set(links)) or set(links) - lights:
            errors.append(f"{env['name']} 的灯光引用有重复或指向不存在的灯")
    for ent in doc.entities:
        if ent.graph_guid and ent.graph_guid not in graph_ids and not (
                doc.mode == "dynamic_auto_assemble" and not doc._source_fields and ent is doc.entities[0]):
            errors.append(f"{ent.name} 绑定了找不到的节点图 {ent.graph_guid}")
    if doc.mode == "dynamic_auto_assemble" and not doc.entities:
        errors.append("动态组需要一个主件")
    if errors:
        raise ValueError("\n".join(errors))


def _restore_layout(doc, records, src_name):
    """Replace only managed records by their original indices. All other order and raw bytes survive."""
    new_fields = []
    after = {}
    replacements = {}
    for index, number, raw in records:
        if isinstance(index, tuple):
            anchor, = index
            after.setdefault(anchor, []).append(w.bytes_field(number, raw))
        elif index is None:
            new_fields.append(w.bytes_field(number, raw))
        else:
            if index not in doc._managed_indices or index in replacements:
                raise ValueError("文件出现了重复或失配的源记录，请先为副本分配新编号")
            prior = doc._source_fields[index]
            if prior.number != number or prior.wire_type != 2:
                raise ValueError("不允许通过原样回编交换资产类型")
            replacements[index] = prior.with_value(raw)
    root = []
    for i, f in enumerate(doc._source_fields):
        if i not in doc._managed_indices or i in replacements:
            root.append(replacements.get(i, f))
        root.extend(after.pop(i, ()))
    if after:
        raise ValueError("新组的原位置不在源文件中")
    insertion = next((i for i, f in enumerate(root) if f.number in (3, 4, 5)), len(root))
    root[insertion:insertion] = new_fields
    if not doc._source_fields:
        root.extend(doc.unknown_root_fields)
    if not doc._source_fields or doc.raw_source_name != doc._original.get("raw_source_name"):
        w.set_bytes(root, 3, src_name.encode("utf-8"))
    if not doc._source_fields or doc.game_version != doc._original.get("game_version"):
        w.set_bytes(root, 5, doc.game_version.encode("utf-8"))
    if not doc._source_fields or doc.asset_mode != doc._original.get("asset_mode"):
        _set_asset_mode(root, doc.asset_mode)
    return root


def export_gia_bytes(doc: GiaDocument, *, uid: int = 600489258, file_id: int = 1073742021, timestamp: int | None = None) -> bytes:
    """Serialize to memory without altering the live Blender draft or imported node graphs."""
    _preflight(doc)
    records = []
    auto = doc.mode == "dynamic_auto_assemble" and not doc._source_fields
    ordered = list(doc.entities)
    prefabs = set()
    if auto:
        root, *followers = doc.entities
        graph_guid = doc.graph_guid or root.graph_guid or reserve_ids(
            1, kind="graph", avoid=[g["guid"] for g in doc.node_graphs] + [c.guid for c in doc.all_decorations()])[0]
        if not _id_ok(graph_guid) or graph_guid in {g["guid"] for g in doc.node_graphs}:
            raise ValueError("自动组装节点图编号无效或重复")
        name = root.name if root.name.startswith("(Main) ") else "(Main) " + root.name
        main = replace(root, name=name, dynamic=True, follow=False, is_static=False, graph_guid=graph_guid,
                       enable_out_of_range_run=True)
        ordered = [replace(ent, dynamic=True, follow=True, is_static=False, graph_guid=None, enable_out_of_range_run=True)
                   for ent in followers] + [main]
    for ent in ordered:
        prefab = ent.kind == "prefab" or auto or (doc.mode == "prefab" and not doc._source_fields)
        if prefab:
            prefabs.add(ent.guid)
        raw = _encode_prefab_entry(ent) if prefab else _encode_entity_entry(ent)
        index = ent._source_index if ent._insert_after is None else (ent._insert_after,)
        records.append((index, ent.top_field, raw))
    for ent in doc.entities:
        for child in ent.decorations:
            records.append((child._source_index, 2, _encode_decoration_entry(
                child, ent.guid, prefab=ent.guid in prefabs)))
    for graph in doc.node_graphs:
        raw = base64.b64decode(graph["raw_b64"], validate=True)
        data = w.parse_fields(raw)
        if (w.first_varint(data, 5) != 9 or w.first_varint(w.message(data, 1), 4) != graph["guid"] or
                w.first_bytes(data, 3, b"").decode("utf-8") != graph["name"]):
            raise ValueError("已导入的节点图必须按原编号、名称和内容一起保留")
        records.append((graph.get("_source_index"), 2, raw))
    if auto:
        records.append((None, 2, _encode_auto_assemble_graph(
            graph_guid, f"{doc.export_name} Assemble", [e.guid for e in doc.entities[1:]])))
    for item in [*doc.lights, *doc.environments]:
        records.append((item.get("_source_index"), 1, encode_configuration(item)))
    ts = int(time.time()) if timestamp is None else int(timestamp)
    src_name = doc.raw_source_name or f"{uid}-{ts}-{file_id}-\\{doc.export_name}.gia"
    return _pack(_restore_layout(doc, records, src_name))


def export_gia_file(doc: GiaDocument, out_path: str | Path, **kwargs: Any) -> Path:
    from .direct_export import export_documents
    return export_documents([(doc, out_path)], **kwargs)[0]



def _parse_vec3(raw: bytes | None, default: tuple[float, float, float] = (0.0, 0.0, 0.0)) -> tuple[float, float, float]:
    if not raw:
        return default
    fs = w.parse_fields(raw)
    vals = []
    for idx, d in enumerate(default, 1):
        f = w.first_field(fs, idx, 5)
        vals.append(float(struct.unpack("<f", f.value)[0]) if f is not None else float(d))
    return (vals[0], vals[1], vals[2])


def _find_slot(core: list[w.WireField], container: int, kind: int, payload_num: int) -> list[w.WireField] | None:
    for f in core:
        if f.number == container and f.wire_type == 2:
            cf = w.parse_fields(f.value)
            kf = w.first_field(cf, 1, 0)
            if kf is not None and kf.value == kind:
                pf = w.first_field(cf, payload_num, 2)
                return w.parse_fields(pf.value) if pf is not None else []
    return None


def _parse_trs(tf: list[w.WireField] | None) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    if tf is None:
        return (0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (1.0, 1.0, 1.0)
    pf = w.first_field(tf, 1, 2)
    rf = w.first_field(tf, 2, 2)
    sf = w.first_field(tf, 3, 2)
    return (
        _parse_vec3(pf.value if pf else None, (0.0, 0.0, 0.0)),
        _parse_vec3(rf.value if rf else None, (0.0, 0.0, 0.0)),
        _parse_vec3(sf.value if sf else None, (1.0, 1.0, 1.0)),
    )


def _parse_appearance(af: list[w.WireField] | None) -> AppearanceSpec:
    if not af:
        return AppearanceSpec()

    def _vint(num: int, default: int = 0) -> int:
        f = w.first_field(af, num, 0)
        return int(f.value) if f is not None else default

    def _flt(num: int, default: float) -> float:
        f = w.first_field(af, num, 5)
        return float(struct.unpack("<f", f.value)[0]) if f is not None else default

    cc_en = _vint(1, 0) == 1
    cm_en = _vint(7, 0) == 1
    cf_en = _vint(12, 0) == 1
    return AppearanceSpec(
        custom_color_enabled=cc_en,
        override_decor_color=(_vint(2, 0) == 1) if cc_en else False,
        color_rgb=_vint(5, _vint(3, 0xFFFFFFFF) & 0xFFFFFF) if cc_en else 0xFFFFFF,
        color_strength=_flt(4, ((_vint(3, 0xFFFFFFFF) >> 24) & 255) * 100. / 255.) if cc_en else 100.0,
        blend_mode=_vint(6, 6700) if cc_en else 6700,
        custom_material_enabled=cm_en,
        override_decor_material=(_vint(8, 0) == 1) if cm_en else False,
        fill_material=_vint(9, 6710) if cm_en else None,
        custom_finish_enabled=cf_en,
        override_decor_finish=(_vint(13, 0) == 1) if cf_en else False,
        metallic=_flt(10, 0.0) if cf_en else 0.0,
        smoothness=_flt(11, 0.0) if cf_en else 0.0,
        finish_mode=_vint(14, 6720) if cf_en else 6720,
    )


def _parse_collider(cf: list[w.WireField] | None) -> tuple[bool, bool]:
    if cf is None:
        return False, False
    f1 = w.first_field(cf, 1, 0)
    f2 = w.first_field(cf, 2, 0)
    return bool(f1 is not None and f1.value == 1), bool(f2 is not None and f2.value == 1)


def _properties(core, number, defaults=None):
    """Resolve prefab display defaults only for slots absent on the placed instance."""
    props = dict(defaults or {})
    for key, kind, payload in (("appearance", 22, 32), ("collision", 5, 15), ("visibility", 8, 18),
                               ("run", 12, 22), ("display", 20, 30)):
        slot = _find_slot(core, number, kind, payload)
        if slot is None and defaults:
            continue
        if key == "appearance":
            props["appearance"] = _parse_appearance(slot)
            app = props["appearance"]
            if any(not math.isfinite(v) for v in (app.color_strength, app.metallic, app.smoothness)):
                raise ValueError("外观数据包含无效数字")
        elif key == "collision":
            props["collision"], props["climbable"] = _parse_collider(slot)
        elif key == "visibility":
            props["model_visible"] = slot is None or bool(w.first_varint(slot, 1))
        elif key == "run":
            props["enable_out_of_range_run"] = bool(w.first_varint(slot or [], 1))
        elif key == "display":
            props["out_of_range_display_mode"] = w.first_varint(slot or [], 2, 0)
    return props


def _read_packed(fields, key):
    values = []
    for f in fields:
        if f.number != key:
            continue
        if f.wire_type == 0:
            values.append(f.value)
        elif f.wire_type == 2:
            values.extend(w.decode_packed_varints(f.value))
        else:
            raise ValueError("装饰列表不是可读取的编号")
    return values


def _read_entry(raw, index, category, prefabs, warnings):
    asset = w.parse_fields(raw)
    wrapper_num, number = {3: (12, 6), 1: (11, 7), 28: (21, 5)}[category]
    wrapper = w.message(asset, wrapper_num)
    core = w.message(wrapper, 1)
    ident = w.first_varint(w.message(asset, 1), 4) or w.first_varint(core, 1)
    if not _id_ok(ident):
        raise ValueError(f"第 {index} 项没有有效的物件编号")
    if w.first_varint(core, 1, ident) != ident:
        raise ValueError(f"第 {index} 项外层编号 {ident} 和内部编号不一致")
    defaults = None
    fallback_name = ""
    reference = None
    if category == 3:
        reference = w.first_varint(w.message(core, 2), 1)
        fallback, fallback_name, defaults = prefabs.get(reference, (reference, "", None))
        template_id = w.first_varint(wrapper, 4) or w.first_varint(core, 8) or fallback
    else:
        template_id = w.first_varint(core, 2)
    if not _id_ok(template_id):
        raise ValueError(f"物件 {ident} 缺少有效模板编号")
    naming = _find_slot(core, number - 1, 1, 11) or []
    name = (w.first_bytes(asset, 3) or w.first_bytes(naming, 1) or fallback_name.encode("utf-8")).decode("utf-8")
    props = _properties(core, number, defaults)
    pos, rot, scl = _parse_trs(_find_slot(core, number, 1, 11))
    if any(not math.isfinite(x) for x in (*pos, *rot, *scl)):
        raise ValueError(f"{name} 变换中有非有限数字")
    for axis, value in zip("XYZ", scl):
        if not 0 < value <= MAX_SCALE_AXIS:
            warnings.append(f"{name} 的旧稿 {axis} 轴倍率 {value:g} 超出新建范围，已保留原值")
    link = _find_slot(core, number - 1, 40, 50) or []
    data = dict(guid=ident, name=name, template_id=template_id, position=pos, rotation=rot, scale=scl,
                dirty=False, raw_entry_bytes=raw, _source_index=index, **props)
    if category == 28:
        return GiaDecoration(**data, owner_id=w.first_varint(link, 502)), []
    listed = _read_packed(link, 501)
    dependencies = [w.parse_fields(f.value) for f in asset if f.number == 2 and f.wire_type == 2]
    dep_ids = [w.first_varint(s, 4) for s in dependencies if w.first_varint(s, 3) == 14]
    if len(set(listed)) != len(listed) or len(set(dep_ids)) != len(dep_ids):
        raise ValueError(f"{name} 的装饰引用重复")
    if listed and dep_ids and set(listed) != set(dep_ids):
        raise ValueError(f"{name} 的装饰列表和依赖不符")
    binding = _find_slot(core, number, 3, 13) or []
    graph_guid = w.first_varint(w.message(w.message(binding, 1), 1), 2)
    devices = tuple(w.first_varint(w.parse_fields(f.value), 1) for f in core
                    if f.number == 8 and f.wire_type == 2)
    is_static = bool(w.first_varint(naming, 2))
    group = _find_slot(core, number - 1, 61, 65) or []
    links = [w.parse_fields(f.value) for f in group if f.number == 1 and f.wire_type == 2]
    group_members = [dict(prefab_id=w.first_varint(data, 1), guid=w.first_varint(data, 7),
                          index=w.first_varint(data, 6)) for data in links if w.first_varint(data, 7)]
    membership = _find_slot(core, number - 1, 62, 66) or []
    return GiaEntity(
        **data, dep_decoration_ids=dep_ids, template_reference=reference,
        kind="prefab" if category == 1 else ("grouped_host" if listed or dep_ids else "static_entity"),
        shell_id=w.first_varint(wrapper, 2, 1402), variant=w.first_varint(wrapper, 3, 0),
        dynamic=not is_static, is_static=is_static, device_types=devices, graph_guid=graph_guid,
        follow=category == 1 and 9 in devices, members=group_members,
        group_owner_id=w.first_varint(membership, 1),
    ), listed


def _trs(item):
    return {k: getattr(item, k) for k in ("position", "rotation", "scale")}


def _establish_ownership(doc, lists, all_decs):
    """Resolve explicit owner, packed child list and header dependencies, never mismatching by index."""
    hosts = {ent.guid: ent for ent in doc.entities}
    if len(hosts) != len(doc.entities):
        raise ValueError("宿主编号重复，无法确定装饰归属")
    members = {}
    group_claims = {}
    for host in doc.entities:
        for link in host.members:
            guid = link["guid"]
            if guid in group_claims:
                raise ValueError(f"组内实体 {guid} 归属重复")
            group_claims[guid] = host.guid
            member = hosts.get(guid)
            if member is None or member.top_field != 2:
                raise ValueError(f"{host.name} 引用了缺少的组内实体 {guid}")
            if member.group_owner_id is not None and member.group_owner_id != host.guid:
                raise ValueError(f"{member.name} 所属实体组与组内列表不符")
            member.group_owner_id = host.guid
        for ident in lists[host.guid] or host.dep_decoration_ids:
            if ident in members:
                raise ValueError(f"装饰物 {ident} 被多个宿主同时引用")
            members[ident] = host.guid
    for host in doc.entities:
        trail = set()
        ancestor = host.guid
        while ancestor in group_claims:
            if ancestor in trail:
                raise ValueError(f"{host.name} 的实体组引用形成循环")
            trail.add(ancestor)
            ancestor = group_claims[ancestor]
        if host.top_field == 2 and host.guid not in group_claims:
            doc.warnings.append(f"孤立组内实体 {host.name}，原组 {host.group_owner_id}")
    definition_ids = {}
    for prefab_id, prefab in doc.definitions.items():
        for child in prefab["child_ids"]:
            if child in definition_ids:
                raise ValueError(f"预制体内的装饰物 {child} 归属有歧义")
            definition_ids[child] = prefab_id
    by_id = {}
    for dec in all_decs:
        if dec.guid in by_id:
            raise ValueError(f"装饰物 {dec.guid} 的编号重复")
        by_id[dec.guid] = dec
        ref = members.get(dec.guid)
        definition_id = definition_ids.get(dec.guid)
        if ref is None and definition_id is None and dec.owner_id not in hosts and dec.owner_id in doc.definitions:
            definition_id = dec.owner_id
        if ref is None and definition_id is not None:
            if dec.owner_id is not None and dec.owner_id != definition_id:
                raise ValueError(f"{dec.name} 的预制体和归属编号矛盾")
            # Definitions and their complete child subtrees stay out of the placed instance list.
            doc.definitions[definition_id]["decorations"].append(dec)
            doc._managed_indices.discard(dec._source_index)
            continue
        if ref is not None and dec.owner_id is not None and dec.owner_id != ref:
            raise ValueError(f"{dec.name} 指定的宿主与父体记录冲突")
        if dec.owner_id is None:
            dec.owner_id = ref
        host = hosts.get(dec.owner_id)
        if host is None:
            doc.loose_decorations.append(dec)
            doc.warnings.append(f"孤立装饰物 {dec.name}，原宿主 {dec.owner_id}")
        else:
            if (lists[host.guid] or host.dep_decoration_ids) and ref is None:
                raise ValueError(f"宿主 {host.name} 的列表漏掉了装饰物 {dec.name}")
            host.decorations.append(dec)
        parent = _trs(host) if host else None
        dec.world_transform = compose_native_trs(parent, _trs(dec))
        dec.has_shear_risk = shear_risk(parent, _trs(dec))
        if dec.has_shear_risk:
            doc.warnings.append(f"{dec.name} 的父体非等比缩放并有子件旋转，请核对剪切形变")
        dec._original = state(dec)
    missing = (members.keys() | definition_ids.keys()) - by_id.keys()
    if missing:
        raise ValueError(f"缺少宿主所引用的装饰物 {sorted(missing)}")
    for host in doc.entities:
        if host.decorations:
            if lists[host.guid]:
                host.decorations[:] = [by_id[did] for did in lists[host.guid]]
            if host.kind == "static_entity":
                host.kind = "grouped_host"
            host.legacy_wrapper = host.template_id == HOST_PREFAB_ID and max(host.scale) <= .02
        host._original = state(host)


def _read_gia(blob, name):
    root = _unpack(blob)
    doc = GiaDocument(export_name=name, _source_fields=root, asset_mode=_asset_mode(root))
    doc.raw_source_name = (w.first_bytes(root, 3) or b"").decode("utf-8") or None
    doc.game_version = (w.first_bytes(root, 5) or b"").decode("utf-8")
    doc._original = dict(raw_source_name=doc.raw_source_name, game_version=doc.game_version,
                         asset_mode=doc.asset_mode)
    prefabs = {}
    records = []
    for index, f in enumerate(root):
        if f.number not in (1, 2) or f.wire_type != 2:
            if f.number not in (3, 4, 5) or f.wire_type != (0 if f.number == 4 else 2):
                doc.unknown_root_fields.append(f)
            continue
        asset = w.parse_fields(f.value)
        category = w.first_varint(asset, 5)
        if (f.number, category) == (2, 1):
            body = w.message(w.message(asset, 11), 1)
            ident = w.first_varint(w.message(asset, 1), 4) or w.first_varint(body, 1)
            if ident in prefabs:
                raise ValueError("引用预制体编号重复")
            prefabs[ident] = (w.first_varint(body, 2), w.first_bytes(asset, 3, b"").decode("utf-8"),
                              _properties(body, 7))
            child_ids = _read_packed(_find_slot(body, 6, 40, 50) or [], 501)
            deps = [w.parse_fields(f.value) for f in asset if f.number == 2 and f.wire_type == 2]
            children = [w.first_varint(d, 4) for d in deps if w.first_varint(d, 3) == 14]
            doc.definitions[ident] = dict(guid=ident, template_id=prefabs[ident][0], name=prefabs[ident][1],
                                          raw_entry_bytes=f.value, _source_index=index, decorations=[],
                                          child_ids=child_ids or children, **prefabs[ident][2])
        records.append((index, f, category))
    members = {}
    children = []
    for index, entry, category in records:
        key = (entry.number, category)
        if key in ((1, 1), (1, 3), (2, 3), (2, 28)):
            item, packed = _read_entry(entry.value, index, category, prefabs, doc.warnings)
            if category == 28:
                children.append(item)
            else:
                item.top_field = entry.number
                doc.entities.append(item)
                members[item.guid] = packed
        elif key in ((1, 48), (1, 49)):
            item = read_configuration(entry.value, index)
            (doc.lights if category == 48 else doc.environments).append(item)
        elif key == (2, 9):
            asset = w.parse_fields(entry.value)
            doc.node_graphs.append(dict(guid=w.first_varint(w.message(asset, 1), 4),
                                        name=w.first_bytes(asset, 3, b"").decode("utf-8"), category=9,
                                        raw_b64=base64.b64encode(entry.value).decode("ascii"), _source_index=index))
        else:
            doc.unknown_root_fields.append(entry)
            continue
        doc._managed_indices.add(index)
    if not records:
        raise ValueError("文件没有任何 GIA 资产")
    _establish_ownership(doc, members, children)
    if doc.node_graphs and any(e.kind == "prefab" and e.graph_guid for e in doc.entities):
        doc.mode = "dynamic_auto_assemble"
    elif any(e.kind == "prefab" for e in doc.entities):
        doc.mode = "prefab" if all(e.kind == "prefab" for e in doc.entities) else "mixed"
    elif any(e.decorations for e in doc.entities):
        doc.mode = "grouped_hosts"
    else:
        doc.mode = "static_entities"
    return doc


def import_gia_archive(blob: bytes) -> list[GiaDocument]:
    """Read every GIA in directory order; no extraction, loading scripts, or reading unrelated members."""
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as zf:
            files = [f for f in zf.infolist() if not f.is_dir() and f.filename.lower().endswith(".gia")]
            if not files:
                raise ValueError("压缩包中没有 .gia 文件")
            if sum(f.file_size for f in files) > 512 * 1024 * 1024:
                raise ValueError("压缩包中 GIA 解压后超过 512 MiB，请拆成多个压缩包")
            results = []
            for item in files:
                try:
                    results.append(_read_gia(zf.read(item), Path(item.filename).stem))
                except ValueError as exc:
                    raise ValueError(f"压缩包内 {item.filename} 读取失败 {exc}") from exc
            return results
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError) as exc:
        raise ValueError(f"无法读取 GIA 压缩包 {exc}") from exc


def _combine_archive(documents, name):
    """Join structurally compatible scenes. Keep all original documents available via import_gia_archive."""
    if len(documents) == 1:
        return documents[0]
    result = documents[0]
    result.export_name = name
    for source in documents[1:]:
        if result.asset_mode != source.asset_mode or result.game_version != source.game_version:
            result.warnings.append(f"{source.export_name} 的模式或版本与第一份文件不一致，合并使用第一份设置")
        taken = {obj.guid for obj in result.entities + result.all_decorations()}
        taken.update(x["guid"] for x in result.lights + result.environments + result.node_graphs)
        numbers = {obj.guid for obj in source.entities + source.all_decorations()}
        numbers.update(x["guid"] for x in source.lights + source.environments + source.node_graphs)
        if taken & numbers and (source.node_graphs or source.definitions or any(e.members for e in source.entities) or any(ent.template_reference not in (None, ent.template_id)
                                                      for ent in source.entities)):
            raise ValueError("压缩包内带节点图或引用预制体的文件有重号，请用 import_gia_archive 分稿读取")
        if result.definitions.keys() & source.definitions.keys():
            raise ValueError("压缩包内有重号的预制体定义，请用 import_gia_archive 分稿读取")
        def free_id(n, kind):
            if n not in taken:
                taken.add(n)
                return n
            new = reserve_ids(1, kind=kind, avoid=taken | numbers)[0]
            taken.add(new)
            result.warnings.append(f"{source.export_name} 中重复的编号 {n} 已改为 {new}")
            return new
        index_map = {}
        for i, f in enumerate(source._source_fields):
            if f.number in (3, 4, 5):
                continue
            new_index = len(result._source_fields)
            index_map[i] = new_index
            result._source_fields.append(f)
            if i in source._managed_indices:
                result._managed_indices.add(new_index)
            else:
                result.unknown_root_fields.append(f)
        for ident, record in source.definitions.items():
            record["_source_index"] = index_map[record["_source_index"]]
            for child in record["decorations"]:
                child._source_index = index_map[child._source_index]
            result.definitions[ident] = record
        for host in source.entities:
            host._source_index = index_map[host._source_index]
            host.guid = free_id(host.guid, "entity")
            for dec in host.decorations:
                dec.owner_id = host.guid
                dec.guid = free_id(dec.guid, "decoration")
                dec._source_index = index_map[dec._source_index]
            host.dep_decoration_ids = [d.guid for d in host.decorations]
        for dec in source.loose_decorations:
            dec._source_index = index_map[dec._source_index]
            dec.guid = free_id(dec.guid, "decoration")
        light_map = {light["guid"]: free_id(light["guid"], "light") for light in source.lights}
        for light in source.lights:
            light["guid"] = light_map[light["guid"]]
        for sky in source.environments:
            sky["guid"] = free_id(sky["guid"], "environment")
            sky["light_ids"] = [light_map.get(n, n) for n in sky["light_ids"]]
        for record in source.lights + source.environments + source.node_graphs:
            record["_source_index"] = index_map[record["_source_index"]]
        for attr in ("entities", "loose_decorations", "lights", "environments", "node_graphs", "warnings"):
            getattr(result, attr).extend(getattr(source, attr))
        if result.mode != source.mode:
            result.mode = "mixed"
    return result


def import_gia_bytes(blob: bytes, *, name: str = "imported") -> GiaDocument:
    """Read every asset and its source layout, joining compatible ZIP members in one scene."""
    if blob.startswith(b"PK"):
        return _combine_archive(import_gia_archive(blob), name)
    return _read_gia(blob, name)


def import_gia_file(path: str | Path) -> GiaDocument:
    p = Path(path)
    if p.suffix.lower() not in (".gia", ".zip"):
        raise ValueError("请选择离线 .gia 文件或含有 .gia 的压缩包")
    return import_gia_bytes(p.read_bytes(), name=p.stem)



def make_host_with_world_decorations(
    *,
    host_guid: int,
    host_name: str,
    host_position: tuple[float, float, float] = (0.0, 0.0, 0.0),
    host_rotation: tuple[float, float, float] = (0.0, 0.0, 0.0),
    host_scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    world_decorations: list[dict[str, Any]],
    dec_guid_start: int = DECORATION_DOMAIN,
    kind: str = "grouped_host",
) -> GiaEntity:
    """Create a host entity and convert world-space decorations to host-local space cleanly (handles 0.1 and 1.0 uniformly)."""
    parent_trs = {"position": host_position, "rotation": host_rotation, "scale": host_scale}
    decs: list[GiaDecoration] = []
    for idx, item in enumerate(world_decorations):
        local = decompose_to_parent_native(
            {
                "position": item["position"],
                "rotation": item.get("rotation", (0.0, 0.0, 0.0)),
                "scale": item.get("scale", (1.0, 1.0, 1.0)),
            },
            parent_trs,
        )
        # Accept climbable canonically; read-only accept legacy penetrable key
        climb_val = item.get("climbable")
        if climb_val is None:
            climb_val = bool(item.get("penetrable", False))
        decs.append(
            GiaDecoration(
                guid=int(item.get("guid", dec_guid_start + idx)),
                name=str(item.get("name", f"Dec_{idx + 1}")),
                template_id=int(item["template_id"]),
                position=local["position"],
                rotation=local["rotation"],
                scale=local["scale"],
                collision=bool(item.get("collision", False)),
                model_visible=item.get("model_visible", True),
                enable_out_of_range_run=item.get("enable_out_of_range_run", False),
                out_of_range_display_mode=item.get("out_of_range_display_mode", 0),
                source_ids=tuple(item.get("source_ids", ())),
                climbable=bool(climb_val),
                appearance=normalize_appearance(item.get("appearance"), fallback_color=item.get("color")),
                owner_id=host_guid,
                source_id=item.get("source_id"),
                world_transform={
                    "position": tuple(float(v) for v in vec3(item["position"])),
                    "rotation": tuple(float(v) for v in vec3(item.get("rotation", (0.0, 0.0, 0.0)))),
                    "scale": tuple(float(v) for v in vec3(item.get("scale", (1.0, 1.0, 1.0)))),
                },
            )
        )
    return GiaEntity(
        guid=host_guid,
        name=host_name,
        template_id=HOST_PREFAB_ID,
        kind=kind,
        position=host_position,
        rotation=host_rotation,
        scale=host_scale,
        collision=False,
        climbable=False,
        decorations=decs,
        dep_decoration_ids=[d.guid for d in decs],
    )
