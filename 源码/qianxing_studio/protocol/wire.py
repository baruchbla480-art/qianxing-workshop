"""Lossless protobuf wire parser/encoder preserving unknown fields and field order.

Provenance & License:
- Inspired by Miliastra-Tools miliastra_core/protobuf/wire.py (GPL-3.0, commit 44db6abd0) and
  miliastra-decoration-splitter js/gia-splitter.js (GPL-3.0, commit 11f13de64).
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Any


@dataclass
class WireField:
    number: int
    wire_type: int
    value: Any  # int for varint (0), bytes for len-delimited (2) / fixed64 (1) / fixed32 (5)
    _original: tuple | None = field(default=None, compare=False, repr=False)

    def with_value(self, new_value: Any) -> "WireField":
        return WireField(self.number, self.wire_type, new_value, self._original)


def encode_varint(value: int) -> bytes:
    n = int(value)
    if not -(1 << 63) <= n < (1 << 64):
        raise ValueError("GIA 整数字段超出 64 位范围")
    if n < 0:
        n = (1 << 64) + n
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            break
    return bytes(out)


def decode_varint(buf: bytes | memoryview, pos: int) -> tuple[int, int]:
    val = 0
    shift = 0
    n = len(buf)
    for i in range(10):
        if pos >= n:
            raise ValueError(f"Truncated varint at offset {pos}")
        b = buf[pos]
        pos += 1
        if i == 9 and b > 1:
            raise ValueError(f"Varint overflow at offset {pos - 1}")
        val |= (b & 0x7F) << shift
        if b < 0x80:
            return val, pos
        shift += 7
    raise ValueError("Invalid varint length")


def parse_fields(buf: bytes | memoryview) -> list[WireField]:
    out: list[WireField] = []
    pos = 0
    n = len(buf)
    while pos < n:
        start = pos
        key, pos = decode_varint(buf, pos)
        num, wt = key >> 3, key & 7
        if not (0 < num < (1 << 29)):
            raise ValueError(f"Invalid protobuf field number {num}")
        if wt == 0:
            val, pos = decode_varint(buf, pos)
        elif wt == 2:
            size, pos = decode_varint(buf, pos)
            if pos + size > n:
                raise ValueError(f"Truncated length-delimited field {num}")
            val = bytes(buf[pos : pos + size])
            pos += size
        elif wt == 1:
            if pos + 8 > n:
                raise ValueError(f"Truncated fixed64 field {num}")
            val = bytes(buf[pos : pos + 8])
            pos += 8
        elif wt == 5:
            if pos + 4 > n:
                raise ValueError(f"Truncated fixed32 field {num}")
            val = bytes(buf[pos : pos + 4])
            pos += 4
        else:
            raise ValueError(f"Unsupported protobuf wire type {wt} at field {num}")
        out.append(WireField(num, wt, val, (num, wt, val, bytes(buf[start:pos]))))
    return out


def rebuild_message(fields: list[WireField]) -> bytes:
    parts: list[bytes] = []
    for f in fields:
        if f._original is not None and (f.number, f.wire_type, f.value) == f._original[:3]:
            parts.append(f._original[3])
            continue
        if not 0 < f.number < (1 << 29):
            raise ValueError(f"Invalid protobuf field number {f.number}")
        parts.append(encode_varint((f.number << 3) | f.wire_type))
        if f.wire_type == 0:
            parts.append(encode_varint(int(f.value)))
        elif f.wire_type == 2:
            raw = bytes(f.value)
            parts.append(encode_varint(len(raw)))
            parts.append(raw)
        elif f.wire_type in (1, 5):
            raw = bytes(f.value)
            expected = 8 if f.wire_type == 1 else 4
            if len(raw) != expected:
                raise ValueError(f"Field {f.number} expected {expected} bytes, got {len(raw)}")
            parts.append(raw)
        else:
            raise ValueError(f"Unsupported wire type {f.wire_type}")
    return b"".join(parts)


def varint_field(number: int, value: int) -> WireField:
    return WireField(number, 0, int(value))


def fixed32_float_field(number: int, value: float) -> WireField:
    return WireField(number, 5, struct.pack("<f", float(value)))


def bytes_field(number: int, value: bytes) -> WireField:
    return WireField(number, 2, bytes(value))


def str_field(number: int, value: str) -> WireField:
    return WireField(number, 2, value.encode("utf-8"))


def first_field(fields: list[WireField], number: int, wire_type: int | None = None) -> WireField | None:
    for f in fields:
        if f.number == number and (wire_type is None or f.wire_type == wire_type):
            return f
    return None


def set_or_replace(fields: list[WireField], new_field: WireField) -> None:
    for i, f in enumerate(fields):
        if f.number == new_field.number and f.wire_type == new_field.wire_type:
            if f.value != new_field.value:
                fields[i] = new_field
            return
    fields.append(new_field)


def remove_fields(fields: list[WireField], numbers: set[int]) -> None:
    fields[:] = [f for f in fields if f.number not in numbers]


def encode_packed_varints(values: list[int]) -> bytes:
    return b"".join(encode_varint(v) for v in values)


def decode_packed_varints(buf: bytes) -> list[int]:
    out: list[int] = []
    pos = 0
    n = len(buf)
    while pos < n:
        v, pos = decode_varint(buf, pos)
        out.append(v)
    return out


def first_varint(fields, number, default=None):
    item = first_field(fields, number, 0)
    return default if item is None else item.value


def first_bytes(fields, number, default=None):
    item = first_field(fields, number, 2)
    return default if item is None else item.value


def unpack_fixed32(item):
    return None if item is None else struct.unpack("<f", item.value)[0]


def set_bytes(fields, number, value):
    set_or_replace(fields, bytes_field(number, value))


def set_varint(fields, number, value):
    set_or_replace(fields, varint_field(number, value))


def set_fixed32(fields, number, value):
    set_or_replace(fields, fixed32_float_field(number, value))


def message(fields, number):
    return parse_fields(first_bytes(fields, number, b""))


def update_message(fields, number, callback):
    sub = message(fields, number)
    callback(sub)
    set_bytes(fields, number, rebuild_message(sub))


def component(fields, container, kind, payload):
    matches = [parse_fields(f.value) for f in fields if f.number == container and f.wire_type == 2
               and first_varint(parse_fields(f.value), 1) == kind]
    if len(matches) > 1:
        raise ValueError(f"重复的 GIA 组件 {container}/{kind}")
    return message(matches[0], payload) if matches else None


def change_component(fields, container, kind, payload, callback):
    """Keep unrecognized wrapper and payload fields. Add missing optional slots only on demand."""
    matches = []
    for i, item in enumerate(fields):
        if item.number == container and item.wire_type == 2:
            record = parse_fields(item.value)
            if first_varint(record, 1) == kind:
                matches.append((i, record))
    if len(matches) > 1:
        raise ValueError(f"组件 {container}/{kind} 重复，无法安全回编")
    idx, slot = matches[0] if matches else (None, [varint_field(1, kind)])
    update_message(slot, payload, callback)
    updated = bytes_field(container, rebuild_message(slot))
    if idx is None:
        fields.append(updated)
    elif fields[idx].value != updated.value:
        fields[idx] = updated
