#!/usr/bin/env node
/**
 * Independent Node.js GIA 7.3.0 wire decoder for dual-path cross-verification.
 * Deliberately shares ZERO code with Python encoder or Python verifier.
 *
 * Upgraded over miliastra_scene/gia_crosscheck.mjs:
 * - Canonical `climbable` naming for component 5 field 2 (no `penetrable` misnomer).
 * - Full 7.3.0 slot 22 f1-f14 parsing (`color_strength`, `metallic`, `smoothness`, `finish_mode`).
 * - Exact host->decoration world transform composition (catches 8m host drift & 10x parent scale bugs).
 *
 * License: GPL-3.0-or-later.
 */
import fs from 'node:fs';
import crypto from 'node:crypto';

function decodeVarint(buf, offset) {
  let val = 0n;
  let shift = 0n;
  let pos = offset;
  for (let i = 0; i < 10; i++) {
    if (pos >= buf.length) throw new Error(`Truncated varint at ${pos}`);
    const byte = buf[pos++];
    if (i === 9 && byte > 1) throw new Error(`Varint overflow at ${offset}`);
    val |= BigInt(byte & 0x7f) << shift;
    if ((byte & 0x80) === 0) return { value: val, next: pos };
    shift += 7n;
  }
  throw new Error(`Invalid varint at ${offset}`);
}

function parseFields(buf) {
  const out = [];
  let pos = 0;
  while (pos < buf.length) {
    const k = decodeVarint(buf, pos);
    pos = k.next;
    const fieldNum = Number(k.value >> 3n);
    const wireType = Number(k.value & 7n);
    if (fieldNum < 1 || fieldNum >= (1 << 29)) throw new Error(`Invalid field ${fieldNum}`);
    if (wireType === 0) {
      const v = decodeVarint(buf, pos);
      pos = v.next;
      out.push({ num: fieldNum, wire: 0, value: v.value });
    } else if (wireType === 2) {
      const len = decodeVarint(buf, pos);
      pos = len.next;
      const n = Number(len.value);
      if (pos + n > buf.length) throw new Error(`Truncated field ${fieldNum}`);
      out.push({ num: fieldNum, wire: 2, value: buf.subarray(pos, pos + n) });
      pos += n;
    } else if (wireType === 1 || wireType === 5) {
      const n = wireType === 1 ? 8 : 4;
      if (pos + n > buf.length) throw new Error(`Truncated fixed field ${fieldNum}`);
      out.push({ num: fieldNum, wire: wireType, value: buf.subarray(pos, pos + n) });
      pos += n;
    } else {
      throw new Error(`Unsupported wire type ${wireType}`);
    }
  }
  return out;
}

const first = (fields, num, wire) => fields.find(f => f.num === num && f.wire === wire)?.value;
const all = (fields, num, wire) => fields.filter(f => f.num === num && f.wire === wire).map(f => f.value);

function parseVec3(buf, def = [0, 0, 0]) {
  if (!buf) return { x: def[0], y: def[1], z: def[2] };
  const fs = parseFields(buf);
  const f = (n, d) => {
    const raw = first(fs, n, 5);
    return raw ? raw.readFloatLE(0) : d;
  };
  return { x: f(1, def[0]), y: f(2, def[1]), z: f(3, def[2]) };
}

function findComponent(coreFields, containerNum, kind, payloadNum) {
  for (const raw of all(coreFields, containerNum, 2)) {
    const cf = parseFields(raw);
    if (Number(first(cf, 1, 0) ?? -1n) === kind) {
      const payload = first(cf, payloadNum, 2);
      return payload ? parseFields(payload) : [];
    }
  }
  return null;
}

function parseAppearance(appFields) {
  if (!appFields) return null;
  const strengthRaw = first(appFields, 4, 5);
  const metRaw = first(appFields, 10, 5);
  const smRaw = first(appFields, 11, 5);
  return {
    custom_color_enabled: Number(first(appFields, 1, 0) ?? 0n) === 1,
    override_decor_color: Number(first(appFields, 2, 0) ?? 0n) === 1,
    color_argb: first(appFields, 3, 0) !== undefined ? Number(first(appFields, 3, 0)) : null,
    color_strength: strengthRaw ? strengthRaw.readFloatLE(0) : 100.0,
    color_rgb: first(appFields, 5, 0) !== undefined ? Number(first(appFields, 5, 0)) : null,
    blend_mode: first(appFields, 6, 0) !== undefined ? Number(first(appFields, 6, 0)) : null,
    custom_material_enabled: Number(first(appFields, 7, 0) ?? 0n) === 1,
    override_decor_material: Number(first(appFields, 8, 0) ?? 0n) === 1,
    fill_material: first(appFields, 9, 0) !== undefined ? Number(first(appFields, 9, 0)) : null,
    metallic: metRaw ? metRaw.readFloatLE(0) : 0.0,
    smoothness: smRaw ? smRaw.readFloatLE(0) : 0.0,
    custom_finish_enabled: Number(first(appFields, 12, 0) ?? 0n) === 1,
    override_decor_finish: Number(first(appFields, 13, 0) ?? 0n) === 1,
    finish_mode: first(appFields, 14, 0) !== undefined ? Number(first(appFields, 14, 0)) : null,
  };
}

function parseCollider(colFields) {
  if (!colFields) return { collision: false, climbable: false };
  return {
    collision: Number(first(colFields, 1, 0) ?? 0n) === 1,
    climbable: Number(first(colFields, 2, 0) ?? 0n) === 1,
  };
}

function parseTransform(tfFields) {
  if (!tfFields) return null;
  return {
    position: parseVec3(first(tfFields, 1, 2), [0, 0, 0]),
    rotation: parseVec3(first(tfFields, 2, 2), [0, 0, 0]),
    scale: parseVec3(first(tfFields, 3, 2), [1, 1, 1]),
  };
}

function rotMatZXY(deg) {
  const rx = (deg.x * Math.PI) / 180;
  const ry = (deg.y * Math.PI) / 180;
  const rz = (deg.z * Math.PI) / 180;
  const sx = Math.sin(rx), cx = Math.cos(rx);
  const sy = Math.sin(ry), cy = Math.cos(ry);
  const sz = Math.sin(rz), cz = Math.cos(rz);
  return [
    [cy * cz + sy * sx * sz, -cy * sz + sy * sx * cz, sy * cx],
    [cx * sz, cx * cz, -sx],
    [-sy * cz + cy * sx * sz, sy * sz + cy * sx * cz, cy * cx],
  ];
}

function composeWorldPos(parentTf, localTf) {
  if (!parentTf || !localTf) return localTf?.position ?? { x: 0, y: 0, z: 0 };
  const r = rotMatZXY(parentTf.rotation);
  const sp = [
    parentTf.scale.x * localTf.position.x,
    parentTf.scale.y * localTf.position.y,
    parentTf.scale.z * localTf.position.z,
  ];
  return {
    x: parentTf.position.x + r[0][0] * sp[0] + r[0][1] * sp[1] + r[0][2] * sp[2],
    y: parentTf.position.y + r[1][0] * sp[0] + r[1][1] * sp[1] + r[1][2] * sp[2],
    z: parentTf.position.z + r[2][0] * sp[0] + r[2][1] * sp[1] + r[2][2] * sp[2],
  };
}

const nested = (fs, n) => parseFields(first(fs, n, 2) ?? Buffer.alloc(0));
const number = (fs, n, d = 0) => first(fs, n, 0) == null ? d : Number(first(fs, n, 0));
const float = (fs, n, d = 0) => first(fs, n, 5)?.readFloatLE(0) ?? d;
const string = (fs, n) => (first(fs, n, 2) ?? Buffer.alloc(0)).toString('utf8');
const hash = raw => crypto.createHash('sha256').update(raw).digest('hex');
function packed(fs, n) {
  const values = [];
  for (const field of fs) if (field.num === n) {
    if (field.wire === 0) {
      values.push(Number(field.value));
      continue;
    }
    if (field.wire !== 2) throw Error('Wrong repeated integer wire type');
    let cursor = 0;
    while (cursor < field.value.length) {
      const next = decodeVarint(field.value, cursor);
      cursor = next.next;
      values.push(Number(next.value));
    }
  }
  return values;
}

function config(asset, record) {
  const light = record.category === 48;
  const core = nested(nested(asset, 15), 1);
  const slot = findComponent(core, 4, light ? 69 : 70, light ? 74 : 75);
  if (!slot) throw Error('Missing light or sky payload');
  const body = nested(slot, 1);
  const cfg = nested(body, 1);
  if (light) {
    const spot = number(cfg, 1) === 1;
    const params = nested(cfg, spot ? 52 : 51);
    Object.assign(record, {
      kind: spot ? 'spot' : 'point', position: parseVec3(first(cfg, 3, 2)), rotation: parseVec3(first(cfg, 4, 2)),
      radius: float(params, 2), draw_distance: float(cfg, 2), angle: spot ? float(params, 3) : null,
      intensity: float(params, spot ? 4 : 3), color: number(params, spot ? 5 : 4, 0xffffffff) & 0xffffff,
      enabled: Boolean(number(body, 2, 1)),
    });
  } else {
    Object.assign(record, {
      hour: number(cfg, 58, number(cfg, 6)), follows_clock: Boolean(number(cfg, 3)),
      stars: Boolean(number(cfg, 13)), star_density: float(cfg, 14, 100), star_intensity: float(cfg, 15, .5),
      milky_way: Boolean(number(cfg, 16)), milky_intensity: float(cfg, 17, .5),
      clouds: Boolean(number(cfg, 19)), cloud_intensity: float(cfg, 20, 1),
      applies_at_start: Boolean(number(nested(body, 3), 1)),
      light_ids: all(nested(body, 2), 1, 2).map(x => number(parseFields(x), 2)),
      dependencies: all(asset, 2, 2).map(x => number(parseFields(x), 4)),
      curve_fields: cfg.filter(f => f.num >= 24 && f.num <= 57 && f.wire === 2).map(f => f.num),
    });
  }
}

function graph(asset, record) {
  const data = nested(nested(nested(asset, 13), 1), 1);
  const followers = [];
  for (const raw of all(data, 3, 2)) {
    const node = parseFields(raw);
    if (number(nested(node, 2), 5) !== 252) continue;
    for (const pin of all(node, 4, 2)) {
      const tid = number(nested(nested(parseFields(pin), 3), 101), 1, null);
      if (tid !== null) followers.push(tid);
    }
  }
  Object.assign(record, { followers, internal_id: number(nested(data, 1), 5, null) });
}

function model(af, rec, meta, definitions) {
  const cat = rec.category;
  const wrap = nested(af, cat === 1 ? 11 : cat === 3 ? 12 : 21);
  const core = nested(wrap, 1);
  const c = cat === 1 ? 7 : cat === 3 ? 6 : 5;
  const props = findComponent(core, c - 1, 1, 11) ?? [];
  const slot = findComponent(core, c - 1, 40, 50) ?? [];
  let defaults = null;
  if (cat === 3) {
    rec.template_reference = number(nested(core, 2), 1, null);
    defaults = definitions.get(rec.template_reference);
    rec.template_id = number(wrap, 4) || number(core, 8) || (defaults ? number(defaults.body, 2) : rec.template_reference);
    rec.shell_id = number(wrap, 2, 1402);
    rec.variant = number(wrap, 3);
  } else rec.template_id = number(core, 2);
  if (!rec.name) rec.name = string(props, 1) || defaults?.name || '';
  if (cat === 28) rec.owner_id = number(slot, 502, null);
  else {
    const deps = all(af, 2, 2).map(parseFields);
    rec.dep_decoration_ids = deps.filter(d => number(d, 3) === 14).map(d => number(d, 4));
    rec.child_ids = packed(slot, 501);
    rec.kind = cat === 1 ? 'prefab' : rec.dep_decoration_ids.length || rec.child_ids.length ? 'grouped_host' : 'static_entity';
    rec.is_static = Boolean(number(props, 2));
    const binding = findComponent(core, c, 3, 13) ?? [];
    rec.graph_guid = number(nested(nested(binding, 1), 1), 2, null);
    rec.graph_dependencies = deps.filter(d => number(d, 2) === 5).map(d => number(d, 4));
    rec.follow = cat === 1 && findComponent(core, 8, 9, 19) !== null;
    rec.member_ids = all(findComponent(core,c-1,61,65) ?? [],1,2).map(b=>number(parseFields(b),7)).filter(Boolean);
    rec.group_owner_id = number(findComponent(core,c-1,62,66) ?? [],1,null);
  }
  const property = (kind, field) => findComponent(core,c,kind,field)
      ?? (defaults ? findComponent(defaults.body,7,kind,field) : null);
  const vis = property(8,18);
  rec.model_visible = vis == null || Boolean(number(vis, 1));
  rec.enable_out_of_range_run = Boolean(number(property(12, 22) ?? [], 1));
  rec.out_of_range_display_mode = number(property(20, 30) ?? [], 2);
  rec.meta_type = number(meta, 3, null);
  rec.transform = parseTransform(findComponent(core, c, 1, 11));
  rec.collision = parseCollider(property(5, 15));
  const slot22 = property(22, 32);
  rec.appearance = parseAppearance(slot22 ?? []);
  if (slot22) {
    const app = rec.appearance;
    rec.legacy_default_color = !app.custom_color_enabled &&
      slot22.filter(x => x.num <= 6).map(x => x.num).join(',') === '3,4,5,6' &&
      app.color_argb === 0xffffffff && app.color_strength === 100 && app.color_rgb === 0xffffff && app.blend_mode === 6700;
    if (rec.legacy_default_color) Object.assign(app, { color_argb: null, color_rgb: null, blend_mode: null });
  }
}

function inspectGia(filePath) {
  const buf = fs.readFileSync(filePath === '-' ? 0 : filePath);
  if (buf.length < 24) throw Error('Truncated GIA');
  const [totalMinus4, schemaVer, headMagic, fileType, payloadLen] = [0, 4, 8, 12, 16].map(i => buf.readUInt32BE(i));
  if (totalMinus4 !== buf.length - 4 || headMagic !== 806 || schemaVer !== 1 || fileType !== 3 ||
      payloadLen !== buf.length - 24 || buf.readUInt32BE(buf.length - 4) !== 1657) throw Error('Invalid GIA header or footer');
  const fields = parseFields(buf.subarray(20, -4));
  const primary_assets = [], decorations = [], lights = [], environments = [], node_graphs = [], other_assets = [];
  const definitions = new Map(), definitionChildren = new Set();
  for (const raw of all(fields,2,2)) {
    const asset = parseFields(raw);
    if (number(asset,5)!==1) continue;
    const body = nested(nested(asset,11),1), ident = number(nested(asset,1),4);
    definitions.set(ident, {body, name:string(asset,3)});
    for (const child of packed(findComponent(body,6,40,50) ?? [],501)) definitionChildren.add(child);
    for (const dep of all(asset,2,2).map(parseFields)) {
      if (number(dep,3)===14) definitionChildren.add(number(dep,4));
    }
  }
  for (const entry of fields) {
    if (![1, 2].includes(entry.num)) continue;
    const data = parseFields(entry.value);
    const meta = nested(data, 1);
    const record = {id: number(meta, 4), name: string(data, 3), category: number(data, 5), sha256: hash(entry.value)};
    const cat = record.category;
    if ((entry.num === 1 && [1, 3].includes(cat)) || (entry.num === 2 && cat === 3)) {
      record.top_field = entry.num;
      model(data, record, meta, definitions);
      primary_assets.push(record);
    } else if (entry.num === 2 && cat === 28) {
      record.top_field = entry.num;
      model(data, record, meta, definitions);
      decorations.push(record);
    } else if (entry.num === 1 && [48, 49].includes(cat)) {
      config(data, record);
      (cat === 48 ? lights : environments).push(record);
    } else if (entry.num === 2 && cat === 9) {
      graph(data, record);
      node_graphs.push(record);
    } else other_assets.push(record);
  }
  const parents = new Map(primary_assets.map(e => [e.id, e]));
  const assigned = new Map();
  for (const host of primary_assets) {
    for (const id of host.child_ids.length ? host.child_ids : host.dep_decoration_ids) {
      if (!assigned.has(id)) assigned.set(id, []);
      assigned.get(id).push(host.id);
    }
  }
  if (definitions.size) {
    const hidden = decorations.filter(d => !assigned.has(d.id) && (definitionChildren.has(d.id) ||
                 (!parents.has(d.owner_id) && definitions.has(d.owner_id))));
    other_assets.push(...hidden);
    const removed = new Set(hidden);
    const keep = decorations.filter(d=>!removed.has(d));
    decorations.splice(0,decorations.length,...keep);
  }
  for (const d of decorations) {
    const ids = assigned.get(d.id);
    if (d.owner_id === null && ids?.length === 1) d.owner_id = ids[0];
    const parent = parents.get(d.owner_id)?.transform;
    const local = d.transform;
    if (!local) continue;
    d.world_position = composeWorldPos(parent, local);
    d.world_scale = Object.fromEntries(['x', 'y', 'z'].map(k => [k, local.scale[k] * (parent?.scale[k] ?? 1)]));
    const mat = rotMatZXY(local.rotation);
    d.world_rotation_matrix = !parent ? mat : rotMatZXY(parent.rotation).map(
      row => [0, 1, 2].map(j => row.reduce((s, a, i) => s + a * mat[i][j], 0)));
  }
  const mode = fields.filter(f => f.num === 4);
  const asset_mode = mode.length === 0 ? 'overlimit' : mode.length !== 1 || mode[0].wire !== 0 ? 'unknown'
    : mode[0].value === 1n ? 'classic' : mode[0].value === 0n ? 'overlimit' : 'unknown';
  return {
    ok: true, decoder: 'independent-node', file_size: buf.length, sha256: hash(buf),
    header: {schemaVer, headMagic, fileType, payloadLen}, game_version: string(fields, 5),
    raw_source_name: string(fields, 3), asset_mode,
    primary_count: primary_assets.length, decoration_count: decorations.length,
    node_graph_count: node_graphs.length, environment_count: environments.length, light_count: lights.length,
    primary_assets, decorations, lights, environments, node_graphs, other_assets,
  };
}

const target = process.argv[2];
if (!target) {
  console.error('Usage: node crosscheck.mjs <file.gia>');
  process.exit(2);
}
try {
  process.stdout.write(JSON.stringify(inspectGia(target)));
} catch (err) {
  console.error(JSON.stringify({ ok: false, error: err.message }));
  process.exit(1);
}
