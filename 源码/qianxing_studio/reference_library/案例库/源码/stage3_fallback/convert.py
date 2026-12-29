"""第三阶段静态车稿转换。输出到全新目录，旧工程和旧导出均不参与恢复。

python -B 源码/stage3_fallback/convert.py --request 目录/request.json --out-dir 新目录
可加 --reuse 上一版结果目录，或者用 --verify 只读复核本次输出。
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sys
from uuid import uuid4

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np

from miliastra_scene.exporter_gia import PINNED_UPSTREAM_COMMIT, _load_offline_gia_modules
from miliastra_scene.math3d import compose_trs, transform_points
from miliastra_scene.schema import HOST_PREFAB_ID, PREFAB_ID_TO_SHAPE
from miliastra_scene.verifier_gia import (
    _verify_decoded_against_records, decode_gia_independent, run_node_decoder,
)
from stage3_fallback.geometry import (
    BASES, TRIANGLE, TRI_LOCAL, Piece, color_settings, direct_part, integer, mesh_faces, mesh_part,
)

ROOT = Path(__file__).resolve().parents[2]
GIA = "candidate.gia"
MANIFEST = GIA + ".manifest.json"
READBACK = "readback.json"
RESULT = "result.json"
IDENTITY = ("project_id", "lineage_id", "revision")
CONVERTER = "stage3.direct-surface.2"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def write_json(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        fh.write("\n")


def _unique(items):
    d = {}
    for k, v in items:
        if k in d:
            raise ValueError(f"JSON 字段重复 {k}")
        d[k] = v
    return d


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)


def _string(doc, key):
    if not isinstance(doc.get(key), str) or not doc[key].strip() or "\x00" in doc[key]:
        raise ValueError(f"{key} 须为非空字符串")
    return doc[key]


def _project_path(path):
    path = Path(path).resolve()
    if not path.is_relative_to(ROOT):
        raise ValueError("只允许本项目内的第三阶段输入输出")
    return path


def _output_dir(path):
    dest = _project_path(path)
    allowed = [ROOT / "草稿" / "第三阶段" / "Codex",
               ROOT / "成品" / "第三阶段", ROOT / "样板" / "第三阶段"]
    if not any(base in dest.parents for base in allowed):
        raise ValueError("请在第三阶段的 Codex 草稿、成品或样板目录内指定新的输出目录")
    if set(p.casefold() for p in dest.parts) & {"revisions", ".miliastra_history", ".git"}:
        raise ValueError("不得写入旧历史目录")
    if dest.exists():
        raise FileExistsError(f"拒绝覆盖现有结果 {dest}")
    return dest


@contextmanager
def _staging(parent):
    # Python 3.13 在 Windows 对 mkdtemp 强制私有 ACL，沙箱进程本身会无法再进入。
    # 使用项目目录的继承权限，随机新建并独占，绝不接手遗留目录。
    path = parent / (".stage3-" + uuid4().hex)
    path.mkdir()
    try:
        yield path
    finally:
        for name in ("failure", "package"):
            work = path / name
            if work.is_dir() and work.resolve().parent == path:
                for leaf in (GIA, MANIFEST, READBACK, RESULT):
                    (work/leaf).unlink(missing_ok=True)
                work.rmdir()
        path.rmdir()


def _validate_request(req):
    if not isinstance(req, dict) or req.get("schema") != "stage3.request.v1":
        raise ValueError("需要 stage3.request.v1")
    for key in IDENTITY[:2]:
        _string(req, key)
    integer(req.get("revision"), "revision", 0, 2**63-1)
    mode = req.get("mode", "grouped")
    if mode not in ("grouped", "prefab", "static"):
        raise ValueError("mode 仅支持 grouped、prefab、static")
    if "max_per_host" in req and mode != "grouped":
        raise ValueError("max_per_host 只适用于 grouped")
    integer(req.get("max_per_host", 999), "max_per_host", 1, 999)
    if "budget" in req:
        integer(req["budget"], "budget")
    if req.get("glb_basis", "project_yup") not in BASES:
        raise ValueError("glb_basis 只支持 project_yup 或 blender_yup")
    if not isinstance(req.get("parts"), list) or not req["parts"]:
        raise ValueError("parts 须为非空数组")
    seen = set()
    for part in req["parts"]:
        if not isinstance(part, dict):
            raise ValueError("parts 中的零件须为对象")
        pid = _string(part, "part_id")
        if pid in seen:
            raise ValueError(f"零件编号重复 {pid}")
        seen.add(pid)
        with _part_context(pid):
            _string(part, "owner_id")
            if part.get("kind") not in ("mesh", "native", "primitive"):
                raise ValueError("未知 kind")
            if type(part.get("protected")) is not bool:
                raise ValueError("protected 须为布尔值")
            if not isinstance(part.get("appearance"), dict):
                raise ValueError("appearance 须为对象，默认值请用 {}")
            coll = part.get("collision")
            if (not isinstance(coll, dict) or set(coll) - {"is_active", "penetrable"}
                    or any(type(v) is not bool for v in coll.values())):
                raise ValueError("collision 只允许布尔字段 is_active、penetrable")
            if part["kind"] == "mesh" and ("world_matrix" in part or "prefab_id" in part):
                raise ValueError("mesh 的全部变换应保存在 GLB 内，不能再指定矩阵或原生编号")
            if part["kind"] != "mesh" and "glb" in part:
                raise ValueError("原生模型或白模不能同时指定 GLB")


@contextmanager
def _part_context(pid):
    try:
        yield
    except Exception as exc:
        raise ValueError(f"零件 {pid} · {exc}") from exc


def _payload(request_dir, part):
    if part["kind"] != "mesh":
        return None
    rel = Path(_string(part, "glb"))
    if rel.anchor or ".." in rel.parts or rel.suffix.lower() != ".glb":
        raise ValueError("glb 须是请求目录内的相对 .glb 路径")
    path = (request_dir / rel).resolve()
    if not path.is_relative_to(request_dir) or not path.is_file():
        raise ValueError(f"GLB 不在请求目录内或缺失 {rel}")
    blob = path.read_bytes()
    if ("glb_sha256" in part or "source_uid" in part) and part.get("glb_sha256") != digest(blob):
        raise ValueError(f"同名 GLB 的内容与请求不符 {rel}，请从活稿重新导出")
    return blob


def _load_cache(previous, req):
    """只复用同工程同代、源摘要匹配、上一次产物仍可回读的分片。"""
    if not previous:
        return {}, []
    base = _project_path(previous)
    try:
        status = read_json(base/RESULT)
        if (status.get("schema") != "stage3.result.v1" or status["ok"] is not True
                or any(status[k] != req[k] for k in IDENTITY[:2])
                or status["revision"] > req["revision"]):
            raise ValueError("工程、代次、版本或上次状态不符合条件")
        for name in (GIA, MANIFEST, READBACK):
            if digest((base/name).read_bytes()) != status["sha256"][name]:
                raise ValueError(f"上次产物内容有变化 {name}")
        manifest = read_json(base/MANIFEST)
        _check_summary(status, manifest)
        decoded = decode_gia_independent(base/GIA)
        if decoded["sha256"] != manifest["sha256"]:
            raise ValueError("上次 GIA 摘要不同")
        errs = _verify_decoded_against_records(decoded, manifest, level_prefix="reuse")
        if errs:
            raise ValueError(errs[0])
        _check_grouping(decoded, manifest)
        pieces = defaultdict(list)
        by_id = {x["part_id"]: x for x in manifest["parts"]}
        for row in manifest["records"]:
            if row["kind"] in ("host", "prefab"):
                continue
            src = by_id[row["source_part_id"]]
            if src["owner_id"] != row["source_owner_id"] or src["protected"] != row["protected"]:
                raise ValueError(f"旧部位或保护项不同 {src['part_id']}")
            pieces[row["source_part_id"]].append(Piece(row["prefab_id"],
                *(tuple(row[key][a] for a in "xyz") for key in ("position", "rotation", "scale")),
                row["appearance"], row["face"], row["source_vertices"]))
        index = {}
        for meta in manifest["parts"]:
            batch = pieces[meta["part_id"]]
            if len(batch) != meta["piece_count"] or _piece_hash(batch) != meta["piece_sha256"]:
                raise ValueError(f"旧分片清单或归属错位 {meta['part_id']}")
            index[meta["part_id"]] = (meta, batch)
        return index, []
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, OverflowError) as exc:
        return {}, [f"未能证明旧分片可复用，已重新计算。{exc}"]


def _piece_hash(batch):
    return digest(canonical([(x.prefab, x.position, x.rotation, x.scale, x.appearance,
                              x.face, x.vertices) for x in batch]))


def _compile(req, folder, previous=None):
    _validate_request(req)
    cache, warnings = _load_cache(previous, req)
    basis = req.get("glb_basis", "project_yup")
    batches, metadata = [], []
    for part in req["parts"]:
        pid = part["part_id"]
        with _part_context(pid):
            blob = _payload(folder, part)
            source = {k: v for k, v in part.items() if k != "glb"}
            if blob is not None:
                source.update(glb_sha256=digest(blob), glb_basis=basis)
            signature = digest(canonical([CONVERTER, source]))
            old, batch = cache.get(pid, ({}, []))
            if old.get("source_sha256") == signature and old["owner_id"] == part["owner_id"]:
                meta = dict(old, reused=True)
            else:
                if blob is None:
                    batch, stats = direct_part(part)
                else:
                    batch, stats = mesh_part(part, blob, basis)
                meta = {k: part[k] for k in ("owner_id", "part_id", "kind", "protected")}
                meta.update(stats, source_sha256=signature, piece_count=len(batch), reused=False,
                            piece_sha256=_piece_hash(batch))
            batches.append(batch)
            metadata.append(meta)
    total = sum(map(len, batches))
    if "budget" in req and total > req["budget"]:
        largest = sorted(metadata, key=lambda x: -x["piece_count"])[:5]
        detail = "、".join(f"{x['part_id']} {x['piece_count']} 件" for x in largest)
        raise ValueError(f"预算不足，需 {total} 件，允许 {req['budget']} 件。{detail}。未自动删并或简化")
    if req.get("mode") == "prefab" and total > 999:
        raise ValueError(f"单个元件需 {total} 件，超过 999，含 {metadata[-1]['part_id']}。可改 grouped 拆组")
    if total > 0xfffff:
        raise ValueError("单包记录超过当前编码器独立编号范围")
    return batches, metadata, warnings


def _entity(eid, name, piece, parent, collision):
    return {"entity_id": eid, "name": name, "prefab_id": piece.prefab, "shell_id": 1402,
            "variant": 0, "gia_parent_id": parent, "collision": collision,
            "unit": {"is_static": True}, "visibility": {"model_visible": True},
            "display": {"display_type": 0}, "appearance": piece.appearance,
            **{k: dict(zip("xyz", getattr(piece, k))) for k in ("position", "rotation", "scale")}}


def _records(req, batches):
    """按扁平源件顺序独立预测归属和编号，禁用任何按名猜测或按位置回填。"""
    mode = req.get("mode", "grouped")
    limit = req.get("max_per_host", 999)
    host = Piece(HOST_PREFAB_ID, (0.,)*3, (0.,)*3, (1.,)*3, color_settings({}))
    entities, records = [], []
    n = 0
    parent = host_id = None

    def register(entity, kind, gid, parent_id=None, part=None, piece=None):
        entities.append(entity)
        row = {k: entity[k] for k in ("name", "prefab_id", "shell_id", "variant")}
        row.update({k: entity[k].copy() for k in ("position", "rotation", "scale", "appearance", "collision")})
        row.update(kind=kind, gia_id=gid, parent_gia_id=parent_id, is_static=True,
                   source_part_id=part["part_id"] if part else None,
                   source_owner_id=part["owner_id"] if part else None,
                   protected=part["protected"] if part else False,
                   face=piece.face if piece else None, source_vertices=piece.vertices if piece else None)
        records.append(row)

    for source_index, (part, batch) in enumerate(zip(req["parts"], batches), 1):
        coll = {"is_active": True, "penetrable": False, **part["collision"]}
        for position, piece in enumerate(batch, 1):
            if mode != "static" and n % limit == 0:
                index = n // limit + 1
                parent = len(entities)+1
                host_id = 0x40400000 + index
                register(_entity(parent, f"静态组合 {index:02d}", host, None,
                                 {"is_active": False, "penetrable": False}),
                         "prefab" if mode == "prefab" else "host", host_id)
            n += 1
            gid = (0x40400000 if mode == "static" else 0x40000000) + n
            name = f"P{source_index:04d}.{position:04d}"
            register(_entity(len(entities)+1, name, piece, parent, coll),
                     "static_entity" if mode == "static" else "decoration", gid, host_id, part, piece)
    return entities, records


def _encode(entities, mode, path):
    # 仅新文件，编码器无历史日志的读取/恢复路径。
    static, grouped = _load_offline_gia_modules()
    if mode == "static":
        static.build(entities, path, source_name="stage3\\candidate.gia")
    else:
        grouped.build({"entities": entities}, path, prefab=mode == "prefab",
                      source_name="stage3\\candidate.gia", quiet=True)


def _tf(rec):
    tf = rec["transform"]
    return compose_trs(tf["position"], tf["rotation"], tf["scale"])


def _check_grouping(decoded, manifest):
    mode = manifest["export_mode"]
    limit = manifest["max_per_host"]
    if decoded["environment_count"] or decoded["header"]["schemaVer"] != 1:
        raise ValueError("文件中有意外的环境记录或头部版本错误")
    if mode == "static":
        if decoded["decoration_count"] or any(r["kind"] != "static_entity"
                                               for r in decoded["primary_assets"]):
            raise ValueError("独立静态路径含宿主或装饰")
        return {}
    total = sum(item["piece_count"] for item in manifest["parts"])
    if (total + limit - 1) // limit != decoded["primary_count"] or total != decoded["decoration_count"]:
        raise ValueError("实际宿主数或装饰件数与预期拆分不一致")
    hosts = {}
    for i, raw in enumerate(decoded["primary_assets"]):
        if (raw["id"] != 0x40400001 + i
                or raw["kind"] != ("prefab" if mode == "prefab" else "grouped_host")
                or raw["prefab_id"] != HOST_PREFAB_ID or not raw["is_static"]):
            raise ValueError(f"第 {i+1} 组宿主不符")
        wanted = list(range(0x40000001 + i*limit, 0x40000001 + min(total, (i+1)*limit)))
        if sorted(raw["dep_decoration_ids"]) != wanted:
            raise ValueError(f"第 {i+1} 组有缺件、错挂或重复")
        hosts[raw["id"]] = _tf(raw)
        if not np.allclose(hosts[raw["id"]], np.eye(4), rtol=0., atol=1.e-8):
            raise ValueError(f"第 {i+1} 组宿主偏移、旋转或缩放导致世界变换不符")
    return hosts


def _check_original(req, folder, rows, stats):
    """对照输入，不把算法算出的中间清单当作几何真值。覆盖缓存命中件。"""
    by_part = defaultdict(list)
    for row in rows:
        by_part[row["part_id"]].append(row)
    stats.update(direct_checked=0, mesh_faces_checked=0, max_request_matrix_error=0.,
                 max_original_vertex_error_m=0., max_face_area_error_m2=0.)
    basis = req.get("glb_basis", "project_yup")

    def double_area(t):
        return np.linalg.norm(np.cross(t[..., 1, :]-t[..., 0, :], t[..., 2, :]-t[..., 0, :]), axis=-1)

    def check_color(raw, expected):
        for key, v in expected.items():
            # 关闭自定义色时，编码器不写无效的颜色值。保留开关和覆盖标志的比较。
            if not expected["custom_color_enabled"] and key in ("color_rgb", "color_argb", "blend_mode", "opacity"):
                continue
            if not expected["custom_material_enabled"] and key == "fill_material":
                continue
            if key == "opacity" and abs(float(raw[key])-float(v)) < 1e-5:
                continue
            if raw.get(key) != v:
                raise ValueError(f"请求外观与文件不符 {key}")

    for part in req["parts"]:
        pid = part["part_id"]
        with _part_context(pid):
            batch = by_part.pop(pid, [])
            coll = {"is_active": True, "penetrable": False, **part["collision"]}
            if not batch or any(row["owner_id"] != part["owner_id"] or row["protected"] != part["protected"]
                                or row["collision"] != coll for row in batch):
                raise ValueError("部位、保护、碰撞或归属与输入不同")
            if part["kind"] != "mesh":
                if len(batch) != 1 or batch[0]["prefab_id"] != part["prefab_id"]:
                    raise ValueError("直接件数量或模型编号不符")
                matrix = np.asarray(batch[0]["world_matrix"])
                original = np.asarray(part["world_matrix"])
                err = float(np.abs(matrix-original).max())
                normal = lambda m: m[:3,:3]/np.linalg.norm(m[:3,:3], axis=0)
                if (not np.allclose(matrix, original, atol=2e-6, rtol=2e-6)
                        or not np.allclose(normal(matrix), normal(original), atol=3e-6, rtol=0.)):
                    raise ValueError(f"请求的原始矩阵与文件不符，最大差 {err:g}")
                check_color(batch[0]["appearance"], color_settings(part["appearance"]))
                stats["direct_checked"] += 1
                stats["max_request_matrix_error"] = max(err, stats["max_request_matrix_error"])
                continue
            per_face = defaultdict(list)
            for row in batch:
                if row["prefab_id"] != TRIANGLE or row["geometry"]["type"] != "triangle":
                    raise ValueError("曲面被替换为其他模型")
                per_face[row["face"]].append(row)
            index = 0
            palettes = {}
            for tris, colors in mesh_faces(part, _payload(folder, part), basis, {"losses": set()}):
                for t, rgb in zip(tris, colors):
                    pieces = per_face.pop(index, [])
                    if len(pieces) not in (1, 2):
                        raise ValueError(f"GLB 第 {index} 面丢失或重复")
                    if rgb not in palettes:
                        palettes[rgb] = color_settings(part["appearance"], int(rgb))
                    for row in pieces:
                        check_color(row["appearance"], palettes[rgb])
                    v = np.array([row["geometry"]["vertices"] for row in pieces])
                    corner_error = float(np.linalg.norm(t[:,None,:]-v.reshape(-1,3),axis=-1).min(axis=1).max())
                    # 面积和三个原角都要一致，避免只留下一半或重复覆盖。
                    area_error = float(abs(double_area(v).sum()-double_area(t))*.5)
                    length = float(np.linalg.norm(t-np.roll(t, 1, axis=0), axis=1).max())
                    if corner_error > 1e-5 or area_error > 1e-5*length:
                        raise ValueError(f"GLB 第 {index} 面顶点或面积与输入不符")
                    stats["max_original_vertex_error_m"] = max(stats["max_original_vertex_error_m"], corner_error)
                    stats["max_face_area_error_m2"] = max(stats["max_face_area_error_m2"], area_error)
                    index += 1
            if per_face or not index:
                raise ValueError("存在无对应 GLB 面的装饰件")
            stats["mesh_faces_checked"] += index
    if by_part:
        raise ValueError("文件含请求之外的部位")
    stats["source_checked"] = True


def _readback(path, manifest, req, folder):
    """两个解码器直接读二进制。几何预览只使用实际解码的最终世界变换。"""
    decoded = decode_gia_independent(path)
    other = run_node_decoder(path)
    if not other.get("ok"):
        raise ValueError(f"Node.js 独立回读未完成 {other.get('error')}")
    for k in ("sha256", "header", "source_name", "primary_assets", "decorations", "environments"):
        if decoded[k] != other[k]:
            raise ValueError(f"两个解码器的 {k} 不同")
    del other
    hosts = _check_grouping(decoded, manifest)
    issues = _verify_decoded_against_records(decoded, manifest, level_prefix="offline")
    if issues:
        raise ValueError("文件回读不符 " + " | ".join(issues[:3]))
    actual = {row["id"]: row for row in decoded["decorations"] or decoded["primary_assets"]}
    stats = {"max_world_matrix_error": 0., "max_triangle_vertex_error_m": 0.,
             "python": True, "node": True, "source_checked": False, "in_game_verified": False}
    rows = []
    for src in manifest["records"]:
        if src["kind"] in ("host", "prefab"):
            continue
        raw = actual[src["gia_id"]]
        parent = raw.get("owner_id")
        world = _tf(raw)
        if parent is not None:
            world = hosts[parent] @ world
        wanted = compose_trs(src["position"], src["rotation"], src["scale"])
        err = float(np.abs(world-wanted).max())
        stats["max_world_matrix_error"] = max(stats["max_world_matrix_error"], err)
        if not np.isfinite(world).all() or not np.allclose(world, wanted, atol=2e-6, rtol=2e-6):
            raise ValueError(f"{src['source_part_id']} 最终世界矩阵不符")
        prefab = raw["prefab_id"]
        geom = {"type": PREFAB_ID_TO_SHAPE.get(prefab, "native")}
        if prefab == TRIANGLE and src["source_vertices"] is not None:
            actual_vertices = transform_points(world, TRI_LOCAL)
            delta = float(np.max(np.linalg.norm(actual_vertices - np.asarray(src["source_vertices"]), axis=1)))
            if not np.isfinite(delta) or delta > 1.e-5:
                raise ValueError(f"{src['source_part_id']} 第 {src['face']} 面顶点误差 {delta} 米")
            stats["max_triangle_vertex_error_m"] = max(stats["max_triangle_vertex_error_m"], delta)
            geom = {"type": "triangle", "vertices": actual_vertices.tolist()}
        rows.append({"owner_id": src["source_owner_id"], "part_id": src["source_part_id"],
                     "gia_id": raw["id"], "host_id": parent, "prefab_id": prefab, "face": src["face"],
                     "protected": src["protected"], "world_matrix": world.tolist(),
                     "appearance": raw["appearance"], "collision": raw["collision"], "geometry": geom})
    by_part = Counter(r["part_id"] for r in rows)
    if by_part != {p["part_id"]: p["piece_count"] for p in manifest["parts"]}:
        raise ValueError("回读后部件归属或数量不一致")
    _check_original(req, folder, rows, stats)
    return {**{k: manifest[k] for k in IDENTITY}, "schema": "stage3.readback.v1",
            "coordinate_system": "miliastra-lh-yup-m", "sha256": decoded["sha256"],
            "verification": stats, "records": rows, "in_game_verified": False}


def _mapping(readback):
    return [{k: r[k] for k in ("owner_id", "part_id", "gia_id", "host_id")} for r in readback["records"]]


def _info(req):
    return {k: req.get(k) for k in IDENTITY} if isinstance(req, dict) else {}


def _counts(parts, mapping, mode, records):
    host_counts = Counter(row["host_id"] for row in mapping if row["host_id"] is not None)
    return {"source_parts": len(parts), "input_triangles": sum(p["input_triangles"] for p in parts),
            "pieces": len(mapping), "decorations": sum(host_counts.values()),
            "hosts": len(host_counts), "records": len(records),
            "static_entities": len(mapping) if mode == "static" else 0,
            "per_host": list(host_counts.values()), "reused_parts": sum(p["reused"] for p in parts),
            "protected_parts": sum(p["protected"] for p in parts)}


def _check_summary(status, manifest):
    """检查缓存索引和清单相互对应。缓存无效时，重新读取请求并计算，不接手旧成果。"""
    if (status.get("schema") != "stage3.result.v1" or status.get("ok") is not True
            or status.get("in_game_verified") is not False or status.get("errors") != []
            or manifest["converter"] != CONVERTER or manifest["schema"] != "stage3.direct-manifest.v1"
            or manifest.get("in_game_verified") is not False
            or _info(manifest) != _info(status)
            or manifest["request_sha256"] != status["request_sha256"]
            or manifest["parts"] != status["parts"] or manifest["export_mode"] != status["mode"]
            or manifest["verification"] != status["verification"]
            or manifest["verification"].get("in_game_verified") is not False
            or status["files"] != [GIA, MANIFEST, READBACK]):
        raise ValueError("清单与结果的来源、部件、算法或离线状态不匹配")
    if len({p["part_id"] for p in status["parts"]}) != len(status["parts"]):
        raise ValueError("旧部件索引有重号")
    records = [r for r in manifest["records"] if r["kind"] not in ("host", "prefab")]
    mapping = status["mapping"]
    if len(mapping) != len(records):
        raise ValueError("映射长度错误")
    for record, link in zip(records, mapping):
        if (link["part_id"] != record["source_part_id"] or link["owner_id"] != record["source_owner_id"]
                or link["gia_id"] != record["gia_id"] or link["host_id"] != record["parent_gia_id"]):
            raise ValueError(f"源件映射与编码清单错位 {record['source_part_id']}")
    if status["counts"] != _counts(manifest["parts"], mapping, status["mode"], manifest["records"]):
        raise ValueError("件数、保护数或分组统计不符")


def _build(req, folder, target, previous):
    batches, parts, warnings = _compile(req, folder, previous)
    mode = req.get("mode", "grouped")
    entities, records = _records(req, batches)
    del batches
    manifest = {**_info(req), "schema": "stage3.direct-manifest.v1",
                "converter": CONVERTER, "export_mode": mode,
                "max_per_host": req.get("max_per_host", 999), "parts": parts, "records": records,
                "glb_basis": req.get("glb_basis", "project_yup"), "in_game_verified": False,
                "request_sha256": digest(canonical(req)),
                "provenance": {"encoder": "offline_gia", "commit": PINNED_UPSTREAM_COMMIT,
                               "license": "GPL-3.0", "triangle_reference": "Interverse 29932424"}}
    _encode(entities, mode, target/GIA)
    del entities
    readback = _readback(target/GIA, manifest, req, folder)
    manifest.update(sha256=readback["sha256"], verification=readback["verification"])
    write_json(target/MANIFEST, manifest)
    write_json(target/READBACK, readback)
    mapping = _mapping(readback)
    counts = _counts(parts, mapping, mode, records)
    losses = []
    if counts["input_triangles"]:
        losses.append("仅保留分片轮廓与基础色。曲面会显折线，光泽、法线、透明度和发光不随包传递")
        warnings.append("直角片按本地标尺复原。厚度、极薄缩放、接缝和游戏材质仍需实机校准")
    for field, info in (("losses", losses), ("warnings", warnings)):
        info.extend(sorted({msg for part in parts for msg in part[field]}))
    files = [GIA, MANIFEST, READBACK]
    return {**_info(req), "schema": "stage3.result.v1", "ok": True,
            "files": files, "mapping": mapping, "parts": parts, "counts": counts,
            "sha256": {name: digest((target/name).read_bytes()) for name in files},
            "losses": losses, "warnings": warnings, "errors": [], "in_game_verified": False,
            "mode": mode, "verification": readback["verification"],
            "request_sha256": manifest["request_sha256"]}


def convert(request_path, out_dir, previous=None):
    request = _project_path(request_path)
    out = _output_dir(out_dir)
    out.parent.mkdir(parents=True, exist_ok=True)
    req = {}
    # 在独占的临时目录内生成全部文件。先成功回读再发布整个包，旧成果不作写入目标。
    with _staging(out.parent) as tmp:
        work = tmp / "package"
        work.mkdir()
        try:
            req = read_json(request)
            result = _build(req, request.parent, work, previous)
            if req != read_json(request):
                raise ValueError("转换期间请求发生变化，请重新导出")
            for part, meta in zip(req["parts"], result["parts"]):
                if part["kind"] == "mesh":
                    source = {k: v for k, v in part.items() if k != "glb"}
                    source.update(glb_sha256=digest(_payload(request.parent, part)),
                                  glb_basis=req.get("glb_basis", "project_yup"))
                    if digest(canonical([CONVERTER, source])) != meta["source_sha256"]:
                        raise ValueError(f"转换期间 {part['part_id']} 的 GLB 发生变化")
            write_json(work/RESULT, result)
        except Exception as exc:
            result = {**_info(req), "schema": "stage3.result.v1", "ok": False,
                      "files": [], "mapping": [], "counts": {}, "losses": [], "warnings": [],
                      "errors": [str(exc)], "in_game_verified": False}
            work = tmp / "failure"
            work.mkdir()
            write_json(work/RESULT, result)
        if out.exists():
            raise FileExistsError(f"目标已由另一任务占用，未写入 {out}")
        work.rename(out)
    return result


def verify_package(request_path, out_dir):
    """只读复核。不信清单里的位置，以当前源件重新推导并再解码成品。"""
    request = _project_path(request_path)
    out = _project_path(out_dir)
    req = read_json(request)
    status = read_json(out/RESULT)
    if (status.get("ok") is not True or status.get("schema") != "stage3.result.v1"
            or _info(req) != _info(status) or status.get("in_game_verified") is not False
            or status.get("request_sha256") != digest(canonical(req))):
        raise ValueError("成果不是本工程本次请求的离线结果")
    for name in (GIA, MANIFEST, READBACK):
        if digest((out/name).read_bytes()) != status["sha256"][name]:
            raise ValueError(f"成果文件发生变化 {name}")
    batches, parts, _ = _compile(req, request.parent)
    entities, records = _records(req, batches)
    del batches, entities
    manifest = read_json(out/MANIFEST)
    _check_summary(status, manifest)
    if (manifest["records"] != records or manifest["export_mode"] != req.get("mode", "grouped")
            or _info(manifest) != _info(req) or manifest["request_sha256"] != status["request_sha256"]
            or manifest["max_per_host"] != req.get("max_per_host", 999)
            or manifest["glb_basis"] != req.get("glb_basis", "project_yup")
            or manifest["in_game_verified"] is not False
            or manifest["parts"] != status["parts"]
            or [dict(m, reused=False) for m in manifest["parts"]] != parts):
        raise ValueError("重新推导的零件、身份、变换或来源与清单不同")
    fresh = _readback(out/GIA, manifest, req, request.parent)
    if (fresh != read_json(out/READBACK) or _mapping(fresh) != status["mapping"]
            or fresh["verification"] != status["verification"]
            or fresh["sha256"] != manifest["sha256"]):
        raise ValueError("二次回读与交付记录不一致")
    return {"ok": True, **_info(req), "verification": fresh["verification"],
            "pieces": len(fresh["records"]), "in_game_verified": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--request", required=True, type=Path)
    parser.add_argument("--out-dir", required=True, type=Path)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--reuse", "--previous-result", type=Path, help="上一版成功的结果目录或 result.json")
    group.add_argument("--verify", action="store_true", help="只读复核指定结果目录")
    args = parser.parse_args(argv)
    try:
        if args.verify:
            data = verify_package(args.request, args.out_dir)
        else:
            previous = args.reuse
            if previous and previous.name == RESULT and previous.is_file():
                previous = previous.parent
            data = convert(args.request, args.out_dir, previous)
        summary = {k: v for k, v in data.items() if k not in ("mapping", "parts")}
        print(json.dumps(summary, ensure_ascii=False))
        return 0 if data["ok"] else 1
    except Exception as exc:
        print(json.dumps({"ok": False, "errors": [str(exc)], "in_game_verified": False},
                         ensure_ascii=False), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
