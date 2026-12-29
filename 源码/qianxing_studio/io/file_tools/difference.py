"""G03-9 and G01-12. Two independent decoders, one GIA wire implementation.

The matcher _baseline_id_map and _f32 are unmodified from
FurinaWai77/miliastra-crazyworld-3d-modeling 058267536b99, scripts/export_gia.py,
GPL-3.0 (see ../../licenses/CrazyWorld.txt). New work extends the reference
matcher to partial edits and compares actual composed transforms, graphs,
lighting, references and raw changes. openGil 0160122a290a supplied only
the names of the top-field summary metrics, no file handling or save code.
GIA mode detection and rewriting stay in protocol.gia_codec.
"""
from __future__ import annotations

import hashlib
import math
import struct
from collections import Counter, defaultdict
from typing import Any, Sequence

import numpy as np

from ... import protocol as P
from ...protocol import math3d as M, wire
from ...config import EXPORT, available, atomic_write, checked_path, filename


WIRE_TRANSFORM_TOLERANCE = 1e-4


def _f32(val: float) -> float:
    return struct.unpack("<f", struct.pack("<f", float(val)))[0]


def _baseline_id_map(
    reference_entities: Sequence[dict[str, Any]], source_entities: Sequence[dict[str, Any]],
) -> dict[int, int]:
    def original_transform(entity: dict[str, Any]) -> tuple[float, ...]:
        return tuple(_f32(entity[key][axis]) for key in ("position", "rotation", "scale") for axis in "xyz")

    candidates = defaultdict(list)
    by_transform = defaultdict(list)
    source_transforms = {}
    for entity in source_entities:
        entity_id = entity["entity_id"]
        key = (entity.get("gia_parent_id"), entity["name"], entity["prefab_id"])
        transform = original_transform(entity)
        candidates[key].append(entity_id)
        by_transform[key, transform].append(entity_id)
        source_transforms[entity_id] = transform

    # Match roots before decorations so repeated names under different hosts stay distinct.
    id_map: dict[int, int] = {}
    matched: set[int] = set()
    for entity in sorted(reference_entities, key=lambda e: e.get("gia_parent_id") is not None):
        parent_id = entity.get("gia_parent_id")
        if parent_id is not None and parent_id not in id_map:
            raise ValueError(f"Missing or unsupported baseline parent for {entity['name']!r}")
        key = (id_map.get(parent_id), entity["name"], entity["prefab_id"])
        matches = candidates.get(key, [])
        if len(matches) > 1:
            transform = original_transform(entity)
            exact = by_transform.get((key, transform), [])
            matches = exact or [
                entity_id for entity_id in matches
                if all(abs(expected - actual) <= WIRE_TRANSFORM_TOLERANCE
                       for expected, actual in zip(transform, source_transforms[entity_id]))
            ]
        if not matches:
            raise ValueError(f"No matched baseline GIA asset: {entity['name']!r} (request ID {entity['entity_id']})")
        if len(matches) != 1 or matches[0] in matched:
            raise ValueError(f"Ambiguous baseline GIA identity: {entity['name']!r} (request ID {entity['entity_id']})")
        id_map[entity["entity_id"]] = matches[0]
        matched.add(matches[0])

    if len(matched) != len(source_entities):
        raise ValueError("Baseline request and GIA have different sets of scene entities")
    return id_map


# A field can occur many times. Hash every occurrence *in order*, including
# the original variable-length field tag, not just its last value.
def field_index(blob):
    by_number = defaultdict(list)
    order = []
    positions = defaultdict(list)
    for field in wire.parse_fields(blob[20:-4]):
        order.append(field.number)
        if field.number in (1, 2) and field.wire_type == 2:
            positions[hashlib.sha256(field.value).hexdigest()].append(len(order))
        by_number[field.number].append(hashlib.sha256(wire.rebuild_message([field])).hexdigest())
    return by_number, order, {k:v[0] for k,v in positions.items() if len(v)==1}


def _decode(blob):
    report = P.verify_gia_dual(blob)
    decoded = report.pop('python_decode')
    # No expected mesh was supplied for these file-to-file operations.
    # The dual structural result does not stand in for that third comparison.
    return decoded, {
        'python': report['levels']['L1_python_decode'],
        'node': report['levels']['L3_node_crosscheck'],
        'source_mesh': None,
        'errors': report['errors'],
    }


def _summary(decoded, checks):
    keys = ('sha256', 'raw_source_name', 'asset_mode', 'game_version', 'file_size',
            'primary_count', 'decoration_count', 'node_graph_count', 'environment_count', 'light_count')
    return {**{k: decoded[k] for k in keys}, 'payload_size': decoded['header']['payloadLen'],
            'other_count': len(decoded['other_assets']), 'checks': checks}


def _mode_data(r):
    path = checked_path(r.get('path', ''), {'.gia'})
    blob = path.read_bytes()
    mode = P.detect_asset_mode(blob)
    if mode != 'unknown' and P.convert_asset_mode(blob, mode) != blob:
        raise ValueError('只读核对未能保留全部原字节，无法安全判断文件模式')
    info, checks = _decode(blob)
    if mode != info['asset_mode']:
        raise ValueError('两种读法给出的模式不同，已中止')
    result = dict(source=str(path), mode=mode, input=_summary(info, checks), changed=False)
    target = r.get('target')
    if target is None:
        return result
    if mode == 'unknown':
        raise ValueError('文件的模式标记不确定，原文件未改动')
    if target not in ('classic', 'overlimit'):
        raise ValueError('模式请选择经典或超限')
    if checks['errors'] or not checks['python'] or checks['node'] is False:
        raise ValueError('文件没有通过独立核对，未生成副本。' + '、'.join(checks['errors'][:3]))
    updated = P.convert_asset_mode(blob, target)
    verify, after = _decode(updated)
    if after['errors'] or not after['python'] or after['node'] is False or verify['asset_mode'] != target:
        raise ValueError('转换后的副本未通过独立核对。' + '、'.join(after['errors'][:3]))

    def without_mode(data):
        return wire.rebuild_message([f for f in wire.parse_fields(data[20:-4]) if f.number != 4])

    if without_mode(blob) != without_mode(updated) or (target == mode and blob != updated):
        raise ValueError('模式以外的字段出现变化，未保存')
    text = '经典' if target == 'classic' else '超限'
    requested = r.get('out') or EXPORT / (filename(path.stem + ' · ' + text) + '.gia')
    out = checked_path(requested, {'.gia'}, write=True)
    if out == path or (out.exists() and out.samefile(path)):
        raise ValueError('转换只另存副本，请另选文件名')
    out = available(out)
    atomic_write(out, updated)
    if out.read_bytes() != updated:
        raise ValueError('实际写入的文件与转换结果不同')
    result.update(path=str(out), changed=updated != blob, target=target, output=_summary(verify, after))
    return result


GROUPS = ('primary_assets', 'decorations', 'lights', 'environments', 'node_graphs', 'other_assets')
LABELS = dict(primary_assets='根件', decorations='装饰', lights='灯光', environments='天色',
              node_graphs='节点图', other_assets='附带条目')
REFERENCE_GROUP = {
    'owner_id': 'primary_assets', 'member_ids': 'primary_assets', 'group_owner_id': 'primary_assets',
    'followers': 'primary_assets', 'dep_decoration_ids': 'decorations', 'child_ids': 'decorations',
    'graph_guid': 'node_graphs', 'graph_dependencies': 'node_graphs', 'internal_id': 'node_graphs',
    'light_ids': 'lights', 'dependencies': 'lights',
}


def _identity(row):
    return {k: row.get(k) for k in ('id', 'name', 'category', 'template_id', 'owner_id') if k in row}


def _baseline_rows(data):
    output = []
    for row in (*data['primary_assets'], *data['decorations']):
        if not row.get('transform'):
            return []
        output.append(dict(entity_id=row['id'], prefab_id=row['template_id'], name=row['name'],
                           gia_parent_id=row.get('owner_id'), **row['transform']))
    if len(output) != len({item['entity_id'] for item in output}):
        return []
    return output


def _reference_pairs(before, after):
    """Only pair a whole baseline when IDs were regenerated and shapes agree."""
    left, right = _baseline_rows(before), _baseline_rows(after)
    if not left or len(left) != len(right) or {r['entity_id'] for r in left} & {r['entity_id'] for r in right}:
        return {}
    try:
        return _baseline_id_map(left, right)
    except ValueError:
        return {}


def _slots(rows, key):
    found = defaultdict(list)
    for index, item in rows.items():
        mark = key(item)
        if mark is not None:
            found[mark].append(index)
    return found


def _location_key(record):
    tf = record.get('transform')
    if not tf:
        return None
    return tuple(tf[k][axis] for k in ('position', 'rotation', 'scale') for axis in 'xyz')


def _pairs(before, after, group, remap, reference):
    """Match first by identity. Never sort two lookalikes into an arbitrary pair."""
    left = dict(enumerate(before))
    right = dict(enumerate(after))
    pairs = []
    ambiguous = []
    ids = remap[group]

    def use(key_a, key_b, reason):
        index_a, index_b = _slots(left, key_a), _slots(right, key_b)
        for key, aa in index_a.items():
            bb = index_b.get(key, ())
            if len(aa) != 1 or len(bb) != 1:
                continue
            a, b = left.pop(aa[0]), right.pop(bb[0])
            pairs.append((a, b, reason))
            if a['id'] and b['id']:
                ids[a['id']] = b['id']

    def identity(x):
        return (x['category'], x['id']) if x['id'] else None

    use(identity, identity, 'guid')
    if group in ('primary_assets', 'decorations') and reference:
        use(lambda x: (x['category'], reference.get(x['id'])), identity, 'reference')

    def shape(x, original):
        own = x.get('owner_id')
        if original:
            own = remap['primary_assets'].get(own, own)
        return x['category'], own, x['name'], x.get('template_id')

    def located(x, original):
        pos = _location_key(x)
        return (shape(x, original), pos) if pos is not None else None

    use(lambda x: located(x, True), lambda x: located(x, False), 'transform')
    use(lambda x: shape(x, True), lambda x: shape(x, False), 'unique_name')
    # Moved to a different host or replaced with another template. Only an
    # unambiguous name or unchanged placement can establish the correspondence.
    def named(x):
        return (x['category'], x['name']) if x['name'] else None

    def positioned(x):
        loc = _location_key(x)
        return (x['category'], x.get('template_id'), loc) if loc is not None else None

    use(named, named, 'name')
    use(positioned, positioned, 'placement')
    collisions = _slots(right, named)
    for a in left.values():
        candidates = collisions.get(named(a))
        if candidates:
            ambiguous.append(dict(group=group, before=_identity(a), candidates=[right[i]['id'] for i in candidates]))
    return (pairs, [_identity(a) for a in left.values()], [_identity(b) for b in right.values()], ambiguous)


def _mapped_refs(key, value, remap):
    if key not in REFERENCE_GROUP:
        return value
    mapping = remap[REFERENCE_GROUP[key]]
    if isinstance(value, list):
        return [mapping.get(v, v) for v in value]
    return mapping.get(value, value)


def _delta(kind, a, b):
    if kind == 'rotation':
        relative = M.native_rotation_matrix(a).T @ M.native_rotation_matrix(b)
        sine = np.linalg.norm(relative - relative.T) / math.sqrt(8.)
        cosine = .5 * (np.trace(relative) - 1.)
        return dict(angle_deg=math.degrees(math.atan2(float(sine), float(cosine))))
    v = M.vec3(b) - M.vec3(a)
    return dict(delta=v.tolist(), **({'distance_mm': float(np.linalg.norm(v)) * 1000.} if kind == 'position' else {}))


def _details(left, right, remap):
    changes = []
    for key in sorted((left.keys() | right.keys()) - {'sha256', 'id'}):
        a, b = left.get(key), right.get(key)
        if _mapped_refs(key, a, remap) == b and (key in left) == (key in right):
            continue
        if key in ('appearance', 'collision', 'transform', 'world_transform') and isinstance(a, dict) and isinstance(b, dict):
            for field in sorted(a.keys() | b.keys()):
                if a.get(field) != b.get(field) or (field in a) != (field in b):
                    extra = _delta(field, a[field], b[field]) if field in ('position', 'rotation', 'scale') else {}
                    changes.append(dict(field=key + '.' + field, before=a.get(field), after=b.get(field), **extra))
        else:
            extra = _delta(key, a, b) if key in ('position', 'rotation', 'scale') and a and b else {}
            changes.append(dict(field=key, before=a, after=b, **extra))
    return changes


def compare_bytes(left, right):
    """Return every semantic change, renumbering, and otherwise unexplained byte change."""
    a, a_check = _decode(left)
    b, b_check = _decode(right)
    ia, order_a, positions_a = field_index(left)
    ib, order_b, positions_b = field_index(right)
    changed_fields = sorted(n for n in ia.keys() | ib.keys() if ia[n] != ib[n])
    metadata = [dict(field=k, before=a[k], after=b[k]) for k in ('asset_mode', 'game_version', 'raw_source_name')
                if a[k] != b[k]]
    reference = _reference_pairs(a, b)
    remap = {group: {} for group in GROUPS}
    matches = {}
    changes, added, removed, renumbered, raw, ambiguous = [], [], [], [], [], []
    for group in GROUPS:
        pairs, gone, new, unclear = _pairs(a[group], b[group], group, remap, reference)
        matches[group] = pairs
        added.extend(dict(group=group, **x) for x in new)
        removed.extend(dict(group=group, **x) for x in gone)
        ambiguous.extend(unclear)
    # Compare relative order among matched entries only, so an insertion anywhere
    # in the file does not turn all subsequent pieces into reordered pieces.
    matched_positions = []
    for group, pairs in matches.items():
        for old, new, _ in pairs:
            i, j = positions_a.get(old['sha256']), positions_b.get(new['sha256'])
            if i and j:
                matched_positions.append(dict(group=group, before=_identity(old), after=_identity(new),
                                              from_index=i, to_index=j))
    matched_positions.sort(key=lambda row: row['from_index'])
    expected_order = sorted(row['to_index'] for row in matched_positions)
    reordered = [row for i,row in enumerate(matched_positions) if row['to_index'] != expected_order[i]]
    swapped = any(Counter(ia[n]) == Counter(ib[n]) for n in changed_fields)
    same, byte_changes = 0, 0
    reasons = Counter()
    for group in GROUPS:
        for old, new, method in matches[group]:
            reasons[method] += 1
            identity = dict(group=group, before=_identity(old), after=_identity(new), matched_by=method)
            rekeyed = old['id'] != new['id']
            if rekeyed:
                renumbered.append(identity)
            fields = _details(old, new, remap)
            if fields:
                changes.append(dict(identity, fields=fields))
            if old['sha256'] != new['sha256']:
                byte_changes += 1
                if not fields:
                    raw.append(dict(identity, before_sha256=old['sha256'], after_sha256=new['sha256']))
            elif not fields:
                same += 1
    return dict(before=_summary(a, a_check), after=_summary(b, b_check), identical_bytes=left == right,
                changed_top_fields=changed_fields, top_order_changed=order_a != order_b or swapped or bool(reordered),
                reordered=reordered, metadata=metadata,
                unchanged=same, added=added, removed=removed, changed=changes, renumbered=renumbered,
                raw_changes_without_decoded_delta=raw, changed_record_bytes=byte_changes, ambiguous=ambiguous,
                match_counts=dict(reasons), game='没在游戏里看过')


def files(r):
    if r['cmd'] == 'gia_mode':
        return _mode_data(r)
    before = checked_path(r.get('before', ''), {'.gia'})
    after = checked_path(r.get('after', ''), {'.gia'})
    return dict(compare_bytes(before.read_bytes(), after.read_bytes()), paths=[str(before), str(after)])
