"""从真实 GIA 二进制重建离线对照车，不打开活稿，不执行旧工程恢复入口。

在独立的 Blender --factory-startup -b --offline-mode --disable-autoexec 中调用。
--package 指向完整转换结果目录，--out 必须是全新的目录。
不传 --views 只保存重建.blend。机位、光线、输出尺寸由 stage3_car.studio 统一管理。
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import gc
import hashlib
import json
import math
from pathlib import Path
import sys
import uuid

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(ROOT / "源码"))

from miliastra_scene.verifier_gia import decode_gia_independent, _verify_decoded_against_records


GIA = "candidate.gia"
MANIFEST = GIA + ".manifest.json"
READBACK, RESULT = "readback.json", "result.json"
FILES = (GIA, MANIFEST, READBACK, RESULT)
BOX, SPHERE, CYLINDER, TRIANGLE, HOST = 10009001, 10009002, 10009008, 20001925, 10005018
TYPES = {BOX: "box", SPHERE: "sphere", CYLINDER: "cylinder", TRIANGLE: "triangle"}
# 与转换器分别实现。20001925 在单位宿主下的两条直角边由既有本地标尺推算。
TRI_NATIVE = np.array(((0., 0., 0.), (0., 1.3, 0.), (0., 0., -2.7)))
SWAP = [0, 2, 1]
CYLINDER_SEGMENTS = 48


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True, allow_nan=False)


def _check(condition, message):
    if not condition:
        raise ValueError(message)


def _unique(items):
    row = {}
    for key, value in items:
        _check(key not in row, "JSON 键重复 " + key)
        row[key] = value
    return row


def _file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _paths(package):
    package = Path(package).resolve(strict=True)
    _check(package.is_relative_to(ROOT), "只能读取本项目的转换结果。")
    paths = {name: package / name for name in FILES}
    for name, path in paths.items():
        _check(path.is_file() and path.resolve().parent == package, f"包内文件缺失或越界 {name}")
    return paths


def _matrix(tf):
    """按千星的 Z、X、Y 顺序从真实记录独立还原，不交换欧拉角。"""
    p, r, scale = ([float(tf[field][a]) for a in "xyz"] for field in ("position", "rotation", "scale"))
    _check(all(map(math.isfinite, p + r + scale)) and min(scale) > 0., "存在无效变换。")
    x, y, z = map(math.radians, r)
    cx, cy, cz = map(math.cos, (x, y, z))
    sx, sy, sz = map(math.sin, (x, y, z))
    rx = np.array(((1., 0., 0.), (0., cx, -sx), (0., sx, cx)))
    ry = np.array(((cy, 0., sy), (0., 1., 0.), (-sy, 0., cy)))
    rz = np.array(((cz, -sz, 0.), (sz, cz, 0.), (0., 0., 1.)))
    m = np.eye(4)
    m[:3, :3] = (ry @ rx @ rz) * scale
    m[:3, 3] = p
    return m


def _apply(world, local):
    return local @ world[:3, :3].T + world[:3, 3]


def _check_parts(manifest):
    """逐件核对来源和装饰片清单，不能把别的部位贴到同一个编号上。"""
    meta = {p["part_id"]: p for p in manifest["parts"]}
    _check(len(meta) == len(manifest["parts"]) and meta, "源件清单为空或有重复编号。")
    groups = defaultdict(list)
    sources = []
    for row in manifest["records"]:
        if row["kind"] in ("host", "prefab"):
            continue
        pid = row["source_part_id"]
        _check(pid in meta and row["source_owner_id"] == meta[pid]["owner_id"] and
               row["protected"] is meta[pid]["protected"], f"{pid} 的部位或保护标记不符。")
        groups[pid].append(row)
        sources.append(row)
    for pid, part in meta.items():
        pieces = [[row["prefab_id"], *[[row[k][a] for a in "xyz"]
                   for k in ("position", "rotation", "scale")],
                   row["appearance"], row["face"], row["source_vertices"]] for row in groups[pid]]
        actual = hashlib.sha256(_json(pieces).encode("utf-8")).hexdigest()
        _check(len(pieces) == part["piece_count"] > 0 and actual == part["piece_sha256"],
               f"{pid} 的分片数量或摘要不符。")
    return meta, sources


def read_package(package):
    """重新解码 GIA，验证同包清单和回读记录，返回从二进制推导的分件与证据。"""
    paths = _paths(package)
    hashes = {k: _file_hash(v) for k, v in paths.items()}

    def read(name):
        return json.loads(paths[name].read_text(encoding="utf-8-sig"), object_pairs_hook=_unique)

    status = read(RESULT)
    _check(status["schema"] == "stage3.result.v1" and status["ok"] is True and not status["errors"],
           "转换未成功，不可生成对照。")
    for name in FILES[:3]:
        _check(status["sha256"][name] == hashes[name], f"{name} 与结果摘要不符。")
    # 分两个阶段核对，避免让数万片的清单、GIA 解码树和回读 JSON 同时常驻内存。
    manifest = read(MANIFEST)
    _check(manifest["schema"] == "stage3.direct-manifest.v1", "清单版本不匹配。")
    identity = {k: status[k] for k in ("project_id", "lineage_id", "revision")}
    _check(all(doc.get("in_game_verified") is False and
               all(doc[k] == v for k, v in identity.items()) for doc in (status, manifest)),
           "混用了不同工程、版本或验证状态的记录。")
    _check(status["parts"] == manifest["parts"] and status["mode"] == manifest["export_mode"]
           and status["request_sha256"] == manifest["request_sha256"]
           and status["verification"] == manifest["verification"]
           and all(status["verification"][k] is True for k in ("python", "node", "source_checked"))
           and status["verification"].get("in_game_verified") is False, "源件、请求或回读凭据不匹配。")
    meta, sources = _check_parts(manifest)
    data = decode_gia_independent(paths[GIA])
    _check(data["sha256"] == manifest["sha256"] == hashes[GIA],
           "回读记录没有绑定这份 GIA。")
    _check(not data["environment_count"] and data["header"]["schemaVer"] == 1, "GIA 类型或版本不符。")
    errors = _verify_decoded_against_records(data, manifest, level_prefix="reconstruct")
    if errors:
        raise ValueError("二进制和清单不符。" + " | ".join(errors[:3]))
    mode = status["mode"]
    limit = manifest["max_per_host"]
    _check(mode in ("static", "grouped", "prefab") and type(limit) is int and 1 <= limit <= 999,
           "拆分方式或容量无效。")
    hosts, per_host = {}, []
    if mode != "static":
        for host in data["primary_assets"]:
            m = _matrix(host["transform"])
            n = len(host["dep_decoration_ids"])
            _check(host["kind"] == ("prefab" if mode == "prefab" else "grouped_host")
                   and host["prefab_id"] == HOST and host["is_static"] and 0 < n <= limit and
                   np.allclose(m, np.eye(4), rtol=0., atol=1.e-8), f"宿主 {host['id']} 不符合静态分组。")
            hosts[host["id"]] = m
            per_host.append(n)
        _check(mode != "prefab" or len(hosts) == 1, "单元件的宿主数量错误。")
    else:
        _check(not data["decorations"] and all(r["kind"] == "static_entity"
               for r in data["primary_assets"]), "独立静态包出现了意外的宿主或装饰。")
    records = data["decorations"] if hosts else data["primary_assets"]
    actual = {r["id"]: r for r in records}
    counts = status["counts"]
    _check(len(actual) == len(status["mapping"]) == len(sources) == counts["pieces"]
           and len(hosts) == counts["hosts"] and per_host == counts["per_host"]
           and len(meta) == counts["source_parts"] and len(actual) + len(hosts) == counts["records"]
           and len(data["decorations"]) == counts["decorations"], "宿主、源件或装饰数量不符。")
    del data, records, manifest
    proofs, colors, kinds = [], {}, Counter()
    max_matrix = max_readback = max_source = 0.
    for i, (link, source) in enumerate(zip(status["mapping"], sources, strict=True)):
        pid, gid, parent = link["part_id"], link["gia_id"], link["host_id"]
        label = f"{pid} / {gid}"
        _check((gid, parent, pid, link["owner_id"]) ==
               (source["gia_id"], source["parent_gia_id"], source["source_part_id"], source["source_owner_id"]),
               f"{label} 的来源、保护标记或宿主错位。")
        decoded = actual.pop(gid)
        model = decoded["prefab_id"]
        _check(decoded.get("owner_id") == parent, f"{label} 的实际挂接不符。")
        _check(model in TYPES, f"{label} 使用暂不能重建的模型 {model}，未用假网格代替。")
        world = _matrix(decoded["transform"])
        if hosts:
            _check(parent in hosts, f"{label} 缺少宿主。")
            world = hosts[parent] @ world
        _check(np.allclose(world, _matrix(source), rtol=2.e-6, atol=2.e-6),
               f"{label} 的世界变换不符。")
        if model == TRIANGLE:
            points = _apply(world, TRI_NATIVE)
            src_points = np.asarray(source["source_vertices"], dtype=float)
            _check(src_points.shape == (3, 3), f"{label} 三角形缺少源顶点。")
            src_err = float(np.max(np.linalg.norm(points - src_points, axis=1)))
            _check(src_err <= 1.e-5, f"{label} 三角片的源顶点不符。")
            max_source = max(max_source, src_err)
        kinds[TYPES[model]] += 1
        look = decoded["appearance"]
        look = colors.setdefault(tuple(sorted(look.items())), look)
        proofs.append((model, world, look, decoded["collision"], source["face"]))
        sources[i] = None
    del sources, actual

    back = read(READBACK)
    _check(back["schema"] == "stage3.readback.v1" and back["coordinate_system"] == "miliastra-lh-yup-m"
           and back["verification"] == status["verification"] and back.get("in_game_verified") is False
           and all(back[k] == v for k, v in identity.items()) and back["sha256"] == hashes[GIA],
           "回读工程、代次、文件摘要或坐标系不符。")
    rows = back["records"]
    _check(len(proofs) == len(rows), "回读件数不一致。")
    parts = defaultdict(list)
    for i, (row, link, proof) in enumerate(zip(rows, status["mapping"], proofs, strict=True)):
        pid, gid, parent = link["part_id"], link["gia_id"], link["host_id"]
        model, world, look, collision, face = proof
        label = f"{pid} / {gid}"
        _check(link == {k: row[k] for k in ("part_id", "owner_id", "gia_id", "host_id")}
               and row["face"] == face and row["protected"] is meta[pid]["protected"],
               f"{label} 的来源、保护标记或宿主错位。")
        _check(model == row["prefab_id"] and look == row["appearance"] and collision == row["collision"]
               and row["geometry"]["type"] == TYPES[model], f"{label} 的模型、颜色或碰撞不符。")
        saved = np.asarray(row["world_matrix"], dtype=float)
        _check(saved.shape == (4, 4) and np.allclose(world, saved, rtol=0., atol=1.e-10),
               f"{label} 的世界变换不符。")
        max_matrix = max(max_matrix, float(np.max(np.abs(world - saved))))
        if model == TRIANGLE:
            # 不把 readback.json 里的顶点直接拿来画。用 GIA 解出的变换和本地标尺重新求点。
            actual_points = np.asarray(row["geometry"]["vertices"], dtype=float)
            _check(actual_points.shape == (3, 3), f"{label} 三角形缺少顶点。")
            err = float(np.max(np.linalg.norm(_apply(world, TRI_NATIVE) - actual_points, axis=1)))
            _check(err < 1.e-9, f"{label} 三角片的顶点不符。")
            max_readback = max(max_readback, err)
        parts[pid].append((gid, parent, model, world, look, face))
        rows[i] = None

    report = dict(schema="stage3.reconstruction.v1", **identity, in_game_verified=False,
                  source_kind="decoded_gia", sha256=hashes, mode=mode, counts=counts, models=dict(kinds),
                  max_world_vs_readback=max_matrix, max_vertex_vs_readback_m=max_readback,
                  max_vertex_vs_export_input_m=max_source,
                  limitations=["直角片按本地标尺取中面，未模拟模型实际厚度及千星对极薄缩放的处理。",
                               f"圆柱以 {CYLINDER_SEGMENTS} 段、球面以 32 经 16 纬近似。采用真实染色 RGB 和本地棚灯，"
                               "不模拟游戏的基底材质、混色强度、反光或碰撞。"])
    return parts, meta, report


def _templates():
    # 长方体和圆柱先在 Blender 右手坐标定义面向，再转回原生局部坐标。
    box = np.array([(x, y, z) for z in (-.5, .5)
                    for x, y in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))])
    n = CYLINDER_SEGMENTS
    cylinder = np.array([(.5 * math.cos(2*math.pi*i/n), .5 * math.sin(2*math.pi*i/n), z)
                         for z in (-.5, .5) for i in range(n)])

    def faces(length):
        sides = [(i, (i+1) % length, (i+1) % length + length, i+length)
                 for i in range(length)]
        return sides + [tuple(reversed(range(length))), tuple(range(length, length*2))]

    sphere = [(0.,0.,-.5)]
    rings, sectors = 16, 32
    sf = []
    for j in range(1, rings):
        latitude = math.pi*(j/rings-.5)
        for i in range(sectors):
            theta = 2*math.pi*i/sectors
            sphere.append((.5*math.cos(theta)*math.cos(latitude), .5*math.sin(theta)*math.cos(latitude),
                           .5*math.sin(latitude)))
    top = len(sphere)
    sphere.append((0.,0.,.5))
    for i in range(sectors):
        a,b = i+1,(i+1)%sectors+1
        sf.append((0,b,a))
        for j in range(rings-2):
            sf.append((a,b,b+sectors,a+sectors))
            a,b = a+sectors,b+sectors
        sf.append((a,b,top))
    return {BOX: (box[:, SWAP], faces(4)), CYLINDER: (cylinder[:, SWAP], faces(n)),
            SPHERE: (np.array(sphere)[:, SWAP], sf),
            TRIANGLE: (TRI_NATIVE, [(0, 2, 1)])}  # 左手转右手，反转绕序。


TEMPLATES = _templates()


def make_part(collection, pid, pieces, info, materials):
    import bpy
    from stage3_car.geom import finish

    vertices, faces, slots = [], [], {}
    indices, gids, hosts, source_faces = [], [], [], []
    for gid, parent, model, world, look, source_face in pieces:
        local, polygons = TEMPLATES[model]
        p = _apply(world, local)[:, SWAP]
        start = len(vertices)
        vertices.extend(p.tolist())
        faces.extend(tuple(start + i for i in f) for f in polygons)
        color = look["color_rgb"] if look["custom_color_enabled"] else 0xffffff
        token = _json(look)
        if token not in materials:
            rgb = f"{color:06X}"
            mat = finish("离线染色 · " + rgb, rgb, metal=0., rough=.52)
            mat.use_backface_culling = False
            mat["s3_appearance"] = token
            materials[token] = mat
        indices.extend([slots.setdefault(token, len(slots))] * len(polygons))
        gids.extend([gid] * len(polygons))
        hosts.extend([parent or 0] * len(polygons))
        source_faces.extend([source_face if source_face is not None else -1] * len(polygons))
    mesh = bpy.data.meshes.new("回读 · " + pid)
    mesh.from_pydata(vertices, [], faces)
    for token in slots:
        mesh.materials.append(materials[token])
    mesh.polygons.foreach_set("material_index", np.asarray(indices, dtype=np.int32))
    mesh.polygons.foreach_set("use_smooth", np.zeros(len(faces), dtype=np.bool_))
    for name, values in (("gia_id", gids), ("host_id", hosts), ("source_face", source_faces)):
        attr = mesh.attributes.new(name=name, type="INT", domain="FACE")
        attr.data.foreach_set("value", np.asarray(values, dtype=np.int32))
    mesh.update()
    _check(len(mesh.polygons) == len(faces) and len(mesh.vertices) == len(vertices),
           f"{pid} 生成 Blender 网格时丢失面或顶点。")
    obj = bpy.data.objects.new(pid, mesh)
    collection.objects.link(obj)
    obj.visible_shadow = True
    obj["s3_part"], obj["s3_owner"] = pid, info["owner_id"]
    obj["s3_source_sha256"], obj["s3_protected"] = info["source_sha256"], info["protected"]
    obj["s3_gia_ids"] = [piece[0] for piece in pieces]
    obj["s3_host_ids"] = [piece[1] or 0 for piece in pieces]
    obj["s3_derived"] = True
    return obj


def rebuild(package, out, views=(), size=1600, samples=24):
    import bpy
    from stage3_car import studio
    _check(bpy.app.background and not bpy.data.filepath and "--factory-startup" in sys.argv,
           "只允许在独立、空白的工厂配置后台 Blender 中运行。")
    _check(len(views) == len(set(views)) and all(v in studio.VIEWS for v in views),
           "机位重复或未登记。")
    _check(size >= 16 and samples > 0, "输出宽度或采样无效。")
    dest = Path(out).resolve()
    allowed = (ROOT/"草稿"/"第三阶段"/"Codex", ROOT/"样板"/"第三阶段", ROOT/"成品"/"第三阶段")
    _check(any(base in dest.parents for base in allowed)
           and not any(p.casefold() in {".git", ".miliastra_history", "revisions"} for p in dest.parts)
           and not dest.is_relative_to(Path(package).resolve()), "请在第三阶段工作区选一个独立的新目录。")
    _check(not dest.exists(), "拒绝覆盖已有目录。")
    parts, meta, report = read_package(package)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.file_preview_type = "NONE"
    scene = bpy.context.scene
    scene.name = "千星候选 · 本地回读 · 游戏未验"
    scene["s3_derived"], scene["in_game_verified"] = True, False
    scene["s3_readback_report"] = _json(report)
    collection = bpy.data.collections.new("GIA 回读 · 按源部位查看")
    scene.collection.children.link(collection)
    materials = {}
    for pid, pieces in parts.items():
        make_part(collection, pid, pieces, meta[pid], materials)
    _check(len(collection.objects) == len(meta), "重建后源件数量不符。")
    del parts, meta, materials
    gc.collect()
    studio.setup(scene)
    studio.viewport(scene, view="front")
    dest.parent.mkdir(parents=True, exist_ok=True)
    stage = dest.parent / (".rebuild-" + uuid.uuid4().hex)
    stage.mkdir()
    files = ["重建.blend", *(v + ".png" for v in views)]
    try:
        result = bpy.ops.wm.save_as_mainfile(filepath=str(stage / files[0]), compress=True)
        _check(result == {"FINISHED"}, "重建工程未保存。")
        for view in views:
            studio.render(scene, stage / (view + ".png"), view, size, samples)
        _check(all((stage / name).stat().st_size for name in files), "对照输出不完整。")
        _check(all(_file_hash(path) == report["sha256"][name] for name, path in _paths(package).items()),
               "重建期间输入有变，已停止发布。")
        _check(not dest.exists(), "目标刚被占用，未覆盖。")
        stage.rename(dest)
    finally:
        if stage.is_dir() and stage.resolve().parent == dest.parent:
            for name in files:
                (stage / name).unlink(missing_ok=True)
            stage.rmdir()
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--package", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--views", nargs="*", default=[])
    parser.add_argument("--size", type=int, default=1600)
    parser.add_argument("--samples", type=int, default=24)
    args = parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    report = rebuild(args.package, args.out, args.views, args.size, args.samples)
    print("RECONSTRUCT_OK", _json(report), flush=True)


if __name__ == "__main__":
    main()
