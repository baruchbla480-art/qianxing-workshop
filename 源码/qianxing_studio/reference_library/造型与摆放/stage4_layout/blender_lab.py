"""由 run_lab.py 传给隔离 Blender。只操作运行目录中的新场景，不注入用户窗口。"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

import bpy
from mathutils import Matrix, Vector
import numpy as np

from stage4_layout.lab_paths import (SAMPLES, SOURCE_FILE, safe, run_dir, digest, encode, save_json, lab_version)
from stage4_layout.clearance import blender_mesh
from stage4_layout.fixtures import Fixture, compact, vertices
from stage4_layout.structure import (build, measure, propose, scenarios, initial, preview, TOL)
from stage4_layout.seating import build_seating, layouts, check_seating
from stage4_layout.threshold import gate, check_gate

LABELS = {"active":"01  楼梯与连桥 · 续改", "straight":"02  直梯 · 旧洞", "turn":"03  折返 · 补旧洞",
          "lamp":"04  壁灯挡路 · 预演", "seat_bad":"05  拉椅撞门 · 原摆法",
          "seat_pull":"06  转桌 · 椅子拉出", "seat_full":"07  转桌 · 八座坐满",
          "gate_bad":"08  高门槛 · 旁路", "gate_good":"09  正常门槛 · 对照"}

QUADS = [(0,3,2,1),(4,5,6,7),(0,1,5,4),(1,2,6,5),(2,3,7,6),(3,0,4,7)]
UNIT = [(-.5,-.5,-.5),(.5,-.5,-.5),(.5,.5,-.5),(-.5,.5,-.5),
        (-.5,-.5,.5),(.5,-.5,.5),(.5,.5,.5),(-.5,.5,.5)]


def ensure(test,message):
    if not test:
        raise ValueError(message)


def meta(sc, key):
    return json.loads(sc[key])


def activate(sc):
    bpy.context.window.scene = sc
    bpy.context.view_layer.update()


def colour(rgb):
    key = "试验 · "+rgb
    mat = bpy.data.materials.get(key)
    if mat:
        return mat
    mat = bpy.data.materials.new(key)
    def linear(x):
        v = int(x,16)/255
        return ((v+.055)/1.055)**2.4 if v > .04045 else v/12.92
    mat.diffuse_color = [*(linear(rgb[j:j+2]) for j in (0,2,4)),1.]
    mat.roughness = .68
    if mat.node_tree:
        shader=next(n for n in mat.node_tree.nodes if n.type=="BSDF_PRINCIPLED")
        shader.inputs["Base Color"].default_value=mat.diffuse_color
        shader.inputs["Roughness"].default_value=.68
    return mat


def srgb(mat):
    def comp(v):
        return min(255,max(0,round(255*(12.92*v if v <= .0031308 else 1.055*v**(1/2.4)-.055))))
    return "".join(f"{comp(v):02X}" for v in mat.diffuse_color[:3])


def material_ok(mat):
    if mat.diffuse_color[3]<.9999:
        return False
    if not mat.node_tree:
        return True
    nodes=list(mat.node_tree.nodes)
    shader=next((n for n in nodes if n.type=="BSDF_PRINCIPLED"),None)
    out=next((n for n in nodes if n.type=="OUTPUT_MATERIAL"),None)
    if not shader or not out:
        return False
    base=shader.inputs["Base Color"]
    return (len(nodes)==2 and not base.is_linked and
            np.allclose(base.default_value,mat.diffuse_color,atol=1e-6) and
            len(out.inputs["Surface"].links)==1 and out.inputs["Surface"].links[0].from_node==shader)


def uid(sc,k):
    return uuid.uuid5(uuid.UUID(sc["run_identity"]),k).hex


def set_values(ob,p):
    axes = np.asarray(p["axes"]).T*np.asarray(p["size"])
    world = np.eye(4)
    world[:3,:3] = axes
    world[:3,3] = p["center"]
    ob.rotation_mode="QUATERNION"
    ob.matrix_world=Matrix(world)
    material = colour(p["colour"])
    if ob.data.materials:
        ob.data.materials[0]=material
    else:
        ob.data.materials.append(material)
    ob["layout_fields"] = encode({k:p[k] for k in ("walk","solid","camera","role","locks","link")})
    ob["用途"] = p["role"]
    if p["link"]:
        ob["接到"] = encode(p["link"])
    if p["locks"]:
        ob["保护"] = " · ".join(p["locks"])


def add_part(sc,p):
    key = p["id"]
    mesh = bpy.data.meshes.new(key)
    taper = p.get("taper",1.)
    coords = [(x*taper,y*taper,z) if z>0 else (x,y,z) for x,y,z in UNIT]
    mesh.from_pydata(coords,[],QUADS)
    mesh.update()
    ob = bpy.data.objects.new(key,mesh)
    category = key.split("/",1)[0]
    title = {"A":"甲楼","B":"乙楼","bridge":"连桥","bank":"固定岸台","gate":"门与旁路",
             "shop":"室内"}[category]
    col = next((c for c in sc.collection.children if c.get("category")==category),None)
    if col is None:
        col = bpy.data.collections.new(title+" · "+sc.name[:2])
        col["category"] = category
        sc.collection.children.link(col)
    col.objects.link(ob)
    ob["layout_id"] = key
    ob["layout_uid"] = uid(sc,key)
    set_values(ob,p)
    return ob


def index(sc):
    found = {}
    for ob in sc.objects:
        if ob == sc.camera:
            continue
        key = ob.get("layout_id")
        ensure(key and key not in found and ob.get("layout_uid")==uid(sc,key),
               f"{sc.name} 有未登记、错代次或重号的对象 {ob.name}")
        ensure(len(ob.users_scene)==1 and len(ob.users_collection)==1 and ob.data.users==1
               and not ob.parent and ob.type=="MESH" and not ob.modifiers and not ob.constraints,
               f"{ob.name} 的共享、父级或修改关系变了，停止自动联动")
        found[key] = ob
    return found


def read_actual(sc,reference):
    """对真实顶点、世界矩阵、绕序和材料逐件比。后续测量使用这里读出的三角面。"""
    activate(sc)
    objects = index(sc)
    ensure(set(objects)==set(reference.parts), f"{sc.name} 实件与部位表不一致")
    graph = bpy.context.evaluated_depsgraph_get()
    actual = Fixture()
    for k,ob in objects.items():
        src = reference.parts[k]
        fields = json.loads(ob["layout_fields"])
        ensure(fields=={q:src[q] for q in fields} and len(fields)==6,f"{k} 支撑或连接记录有变化")
        ensure(len(ob.data.materials)==1 and srgb(ob.active_material)==src["colour"]
               and material_ok(ob.active_material),
               f"{k} 材料与记录不同")
        ensure(len(ob.data.vertices)==8 and [tuple(q.vertices) for q in ob.data.polygons]==QUADS,
               f"{k} 顶点或面顺序改变")
        faces = blender_mesh(ob,graph,id=k,walk=fields["walk"],solid=fields["solid"],
                             camera=fields["camera"])["triangles"]
        verts = np.unique(faces.reshape(-1,3),axis=0)
        planned = np.unique(vertices(src),axis=0)
        errors = np.linalg.norm(verts[:,None]-planned[None,:],axis=-1)
        ensure(len(verts)==len(planned)==8 and max(errors.min(axis=0).max(),errors.min(axis=1).max())<TOL,
               f"{k} 顶点与本次要求不符，保留实际工程")
        world = np.asarray(ob.matrix_world,dtype=float)
        size = np.linalg.norm(world[:3,:3],axis=0)
        axes = (world[:3,:3]/size).T
        ensure(np.max(abs(size-src["size"]))<TOL and np.max(abs(axes-src["axes"]))<TOL,
               f"{k} 缩放或方向不符")
        actual.parts[k] = {**src,**fields,"measured_faces":faces,"center":world[:3,3].tolist(),
                           "size":size.tolist(),"axes":axes.tolist(),"colour":srgb(ob.active_material)}
    return actual


def fingerprint(sc, *, prefix="", local_only=False):
    out = {}
    for key,ob in index(sc).items():
        if not key.startswith(prefix):
            continue
        data = {"uid":ob["layout_uid"],"v":[list(v.co) for v in ob.data.vertices],
                "q":[list(p.vertices) for p in ob.data.polygons],"colour":srgb(ob.active_material),
                "name":ob.name,"bindings":ob["layout_fields"]}
        if not local_only:
            data["matrix"] = [list(row) for row in ob.matrix_world]
        out[key]=hashlib.sha256(encode(data).encode("utf8")).hexdigest()
    return out


def frame(sc, label):
    """单独固定每个场景的可回看镜头，比较同组场景时参数相同。"""
    if not sc.camera:
        cam = bpy.data.cameras.new("观察 · "+label)
        ob = bpy.data.objects.new("观察 · "+label,cam)
        sc.collection.objects.link(ob)
        sc.camera = ob
    ob = sc.camera
    if label.startswith("seat"):
        eye, at, scale = (0.,2.9,18.), (0.,2.9,0.),16.8
    elif label.startswith("gate"):
        eye, at, scale = (12.,-7.,10.),(0.,0.,1.),13.1
    elif label=="active":
        eye, at, scale = (10.,-27.,21.),(2.6,0.,2.8),29.8
    else:
        eye, at, scale = (8.,-15.,17.),(0.,0.,2.1),18.7
    ob.location=eye
    ob.rotation_euler=(Vector(at)-Vector(eye)).to_track_quat("-Z","Y").to_euler()
    ob.data.type="ORTHO"
    ob.data.ortho_scale=scale
    ob.data.lens=45.
    sc.render.resolution_x=1680
    sc.render.resolution_y=945
    sc.render.resolution_percentage=100
    sc.unit_settings.system="METRIC"
    sc.unit_settings.scale_length=1.
    sc.view_settings.view_transform="Standard"
    sc["camera_lock"] = encode([list(eye),list(at),scale,1680,945])


def scene(label,fixture,source, *, existing=False):
    sc = bpy.context.scene if existing else bpy.data.scenes.new(LABELS[label])
    sc.name = LABELS[label]
    sc["run_identity"] = str(uuid.uuid4())
    sc["case"] = label
    sc["state"] = encode(source)
    frame(sc,label)
    for p in fixture.parts.values():
        add_part(sc,p)
    return sc


def lookup(label):
    objects = [s for s in bpy.data.scenes if s.get("case")==label]
    ensure(len(objects)==1, "无法唯一确定空间试件 "+label)
    return objects[0]


def snapshot(sc,state):
    ref,_ = build(state)
    actual = read_actual(sc,ref)
    report = measure(state,actual)
    ensure(report["ok"], "实测净空或接点有误 "+encode(report["issues"]))
    return report


def change(sc,op):
    old = meta(sc,"state")
    prev,_ = build(old)
    read_actual(sc,prev)
    # 先预演。真实原件尚未改动，连不上的候选不会部分写入。
    before = fingerprint(sc)
    proposal = preview(old,op)
    ensure(proposal["ok"],"联动预演未通过 "+encode(proposal["checks"]["issues"]))
    new = proposal["proposal"]
    current,_ = build(new)
    objs = index(sc)
    for k in proposal["removed"]:
        ensure(not prev.parts[k]["locks"],f"{k} 受保护，不能删除")
    for k in proposal["changed"]:
        oldpart, p = prev.parts[k], current.parts[k]
        fields = {"colour":("colour",),"shape":("size","taper"),"transform":("center","axes","size")}
        for lock in oldpart["locks"]:
            ensure(all(oldpart.get(q)==p.get(q) for q in fields[lock]),f"{k} 的 {lock} 已锁定")
    for k in proposal["removed"]:
        # 只解除本副本的独占对象，旧变换、旧几何仍有上一个独立工程可恢复。
        bpy.data.objects.remove(objs[k],do_unlink=True)
    for k in proposal["changed"]:
        set_values(objs[k],current.parts[k])
    for k in proposal["added"]:
        add_part(sc,current.parts[k])
    sc["state"] = encode(new)
    measured = snapshot(sc,new)
    after = fingerprint(sc)
    stable = [k for k in proposal["unchanged"] if before[k]==after[k]]
    ensure(len(stable)==len(proposal["unchanged"]),"有非目标部位被写入")
    return {"id":op["id"],"operation":op,"changed":proposal["changed"],
            "removed":proposal["removed"],"added":proposal["added"],
            "unchanged_checked":stable,"measured":measured}


def capture_crest(sc):
    obj = index(sc)["B/inlay/crest"]
    old = fingerprint(sc, prefix="B/inlay",local_only=True)
    for v in obj.data.vertices:
        if v.co.z>0:
            v.co.x *= .625
            v.co.y *= .625
    obj.data.update()
    obj.name="乙楼 · 手修菱帽"
    state = meta(sc,"state")
    top_width = max(v.co.x for v in obj.data.vertices if v.co.z>0)*2
    state["buildings"]["B"]["cap_taper"] = top_width
    state["history"].append({"id":"手改菱帽","revision":state["revision"],"top_ratio":top_width})
    sc["state"]=encode(state)
    snapshot(sc,state)
    new = fingerprint(sc,prefix="B/inlay",local_only=True)
    ensure(old["B/inlay/crest"]!=new["B/inlay/crest"] and old["B/inlay/cap"]==new["B/inlay/cap"],
           "手修改变了菱帽以外的局部形状")
    return {"before":old,"after":new,"taper":top_width}


def lamp_test():
    original = initial()
    first,_=build(original)
    work = scene("lamp",first,original)
    objs=index(work)
    moved = initial(lamp_x=1.96)
    prepared,_ = build(moved)
    for k in ("A/lamp/shade","A/lamp/top","A/lamp/arm"):
        set_values(objs[k],prepared.parts[k])
    activate(work)
    # 从工作副本的实际手摆位置读回，而非继续用初建灯位。
    moved["buildings"]["A"]["lamp"] = list(objs["A/lamp/shade"].matrix_world.translation)
    work["state"]=encode(moved)
    checked=snapshot(work,moved)
    before = fingerprint(work)
    plan = preview(moved,scenarios()[0])
    ensure(not plan["ok"] and plan["state"]==moved and before==fingerprint(work),"手摆壁灯冲突未拦截")
    blocked = plan["proposal"]
    blocked_parts,_=build(blocked)
    # 实验室明确另建一套被拒的预演，原手摆物所在场景不作修改。
    work["case"]="held"
    work.name="10  壁灯原位 · 保留"
    obstacle=scene("lamp",blocked_parts,blocked)
    actual = read_actual(obstacle,blocked_parts)
    report=measure(blocked,actual)
    ensure(not report["ok"] and any("A/lamp/shade" in p["ids"]
           for p in report["buildings"]["A"]["route"]["issues"]),"预演没有量到壁灯遮挡")
    return {"held_ok":checked["ok"],"unchanged":len(before),"lamp":moved["buildings"]["A"]["lamp"],
            "attempted":scenarios()[0],"blocked":report}


def create():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    no_preview()
    state=initial()
    origin,_=build(state)
    active=scene("active",origin,state,existing=True)
    original=scene("straight",origin,state)
    report={"initial":snapshot(active,state)}
    snapshot(original,state)
    steps=scenarios()
    records=[change(active,steps[0])]
    at_turn=meta(active,"state")
    turned,_=build(at_turn)
    snapshot(scene("turn",turned,at_turn),at_turn)
    for op in steps[1:4]:
        records.append(change(active,op))
    report.update(operations=records,crest=capture_crest(active),lamp=lamp_test())
    activate(active)
    report["before_reopen"]=fingerprint(active)
    report["scene_identity"]=active["run_identity"]
    return report


def compare_all(*, wide=False):
    active=lookup("active")
    result={}
    for label in ("active","turn","straight","held","lamp"):
        sc=lookup(label)
        state=meta(sc,"state")
        actual=read_actual(sc,build(state)[0])
        full=measure(state,actual,retain_samples=wide)
        ensure(bool(full["ok"])==(label!="lamp"),f"楼梯试验不匹配 {label}")
        if label=="lamp":
            ensure(any("A/lamp/shade" in p["ids"] for p in full["buildings"]["A"]["route"]["issues"]),
                   "转梯受阻原因不是壁灯")
        result[label]=full
    chosen = layouts()[2]
    a = read_actual(lookup("seat_full"),build_seating(chosen)[0])
    b = read_actual(lookup("seat_pull"),build_seating(chosen,pulled=True)[0])
    c = read_actual(lookup("seat_bad"),build_seating(layouts()[0],pulled=True)[0])
    d = read_actual(lookup("seat_before"),build_seating(layouts()[0])[0])
    result["seating"]=check_seating(chosen,actual=a,actual_open=b,retain_samples=wide)
    rejected = check_seating(layouts()[0],actual=d,actual_open=c,retain_samples=wide)
    ensure(result["seating"]["ok"] and not rejected["ok"] and
           any(q["code"]=="DOOR_HITS_CHAIR" for q in rejected["issues"]),"没有拦下拉椅撞门")
    result["seating_rejected"]=rejected
    for key in a.parts.keys() & d.parts.keys():
        if not key.startswith(("shop/seat/A/","shop/table/A/")):
            ensure(np.allclose(a.parts[key]["measured_faces"],d.parts[key]["measured_faces"],atol=TOL,rtol=0.),
                   f"解堵时修改了不相关部位 {key}")
    for label,case in (("gate_bad","high"),("gate_good","normal")):
        actual=read_actual(lookup(label),gate(45,case)[0])
        g=check_gate(45,case,actual=actual)
        ensure(bool(g["ok"])==(case=="normal") and abs(g["max_rise"]-(.08 if case=="normal" else .72))<TOL
               and abs(g["minimum_width"]-1.2)<TOL and abs(g["minimum_height"]-2.1)<TOL,
               "45° 高槛反例或对照未生效")
        result[label]=g if wide else compact(g)
    camera_sets = (("straight","turn","held","lamp"),("seat_bad","seat_full","seat_before","seat_pull"),
                   ("gate_bad","gate_good"))
    for labels in camera_sets:
        first=lookup(labels[0])
        for label in labels[1:]:
            other=lookup(label)
            ensure(first["camera_lock"]==other["camera_lock"]
                   and np.allclose(np.asarray(first.camera.matrix_world),np.asarray(other.camera.matrix_world))
                   and first.camera.data.ortho_scale==other.camera.data.ortho_scale
                   and first.camera.data.lens==other.camera.data.lens,
                   "用于比较的实物机位不相同 "+label)
    activate(active)
    return result


def finish(job):
    active = lookup("active")
    old = json.loads(safe(job/"create.json").read_text("utf8"))
    activate(active)
    before = fingerprint(active)
    ensure(old["scene_identity"]==active["run_identity"] and before==old["before_reopen"],
           "重开时部位、工程身份、手修或实物已变")
    report = {"reopened":len(before)}
    pre = meta(active,"state")
    ensure(pre["revision"]==5, "重开后不是复制与精修后的版本")
    saved = snapshot(active,pre)
    A = fingerprint(active,prefix="A/")
    locked = fingerprint(active,prefix="B/window/")
    detail = fingerprint(active,prefix="B/inlay/",local_only=True)
    ensure(detail==old["crest"]["after"],"手改菱帽重开后有变化")
    b_only = change(active,scenarios()[4])
    ensure(A==fingerprint(active,prefix="A/"),"改单栋时影响原楼")
    common=change(active,scenarios()[5])
    ensure(locked==fingerprint(active,prefix="B/window/"),"共用结构影响锁窗")
    ensure(detail==fingerprint(active,prefix="B/inlay/",local_only=True),"楼梯联动破坏手修菱帽")
    h0,h1 = saved["buildings"]["B"],common["measured"]["buildings"]["B"]
    ensure(abs(h1["roof_z"]-h0["roof_z"]-.36)<TOL and h1["roof_rgb"]==h0["roof_rgb"],
           "屋顶颜色与高度保护不独立")
    report.update(operations=[b_only,common],source_protected=len(A),
                  window_protected=len(locked),detail_protected=detail)
    LABELS["seat_before"]="11  原摆法 · 满座"
    for label,variant,pulled in (("seat_bad",0,True),("seat_before",0,False),
                                 ("seat_pull",2,True),("seat_full",2,False)):
        f,meta_info=build_seating(layouts()[variant],pulled=pulled)
        scene(label,f,meta_info)
    for label,mode in (("gate_bad","high"),("gate_good","normal")):
        scene(label,gate(45,mode)[0],{"angle":45,"mode":mode})
    report["actual"]=compare_all()
    text=bpy.data.texts.new("试验说明")
    text.write("顶部场景菜单可切换 11 组剖开试件。小店成品不含这两栋测试楼和连桥。\n"
               "01 为两栋当前状态，甲楼接固定岸台，乙楼接甲楼。02、03 用同机位查看换梯前后。\n"
               "04 是会撞灯的预演，没有应用到 10 的手摆副本。05 到 07 和 11 两两比较拉椅和坐满。\n"
               "08、09 是带旁路的 45 度高槛与正常对照。青色是旁路，暖色是实际门槛。\n"
               "米制 Z 向上。所有编辑、线路测量和视线都只说明本地几何。\n"
               "每件的自定义属性有 layout_id 和所属连接。联动复现见源码/stage4_layout/run_lab.py。\n")
    return report


def configure_view():
    sc=lookup("active")
    activate(sc)
    for area in bpy.context.screen.areas:
        if area.type!="VIEW_3D":
            continue
        view=area.spaces.active
        view.overlay.show_overlays=False
        view.shading.type="SOLID"
        view.shading.color_type="MATERIAL"
        view.shading.light="STUDIO"
        view.shading.show_cavity=True
        view.shading.show_specular_highlight=False
        view.region_3d.view_distance=20.
        view.region_3d.view_location=(2.6,0.,2.8)
        view.region_3d.view_rotation=sc.camera.rotation_euler.to_quaternion()
        view.region_3d.view_perspective="CAMERA"
        view.region_3d.view_camera_zoom=12.
        view.camera=sc.camera


def no_preview():
    prefs=bpy.context.preferences.filepaths
    prefs.file_preview_type="NONE"
    prefs.save_version=0
    prefs.use_auto_save_temporary_files=False


def measured_views():
    result = {}
    for sc in bpy.data.scenes:
        activate(sc)
        objects = index(sc)
        result[sc["case"]] = {
            "name":sc.name,"camera":meta(sc,"camera_lock"),
            "parts":{key:{"corners":[[round(x,6) for x in ob.matrix_world@v.co] for v in ob.data.vertices],
                          "role":json.loads(ob["layout_fields"])["role"],"rgb":srgb(ob.active_material)}
                     for key,ob in objects.items()}}
    return result


def main():
    ensure(bpy.app.background and not bpy.data.filepath,"只允许由新建的后台 Blender 运行")
    phase,root,sha = sys.argv[sys.argv.index("--")+1:]
    source_version=lab_version()
    job=run_dir(root)
    ensure(job.name==os.environ.get("STAGE4_LAYOUT_JOB") and Path.cwd()==job,"进程工作区不匹配")
    ensure(phase in ("create","continue","verify","verify_sample"),"未登记的试验阶段")
    no_preview()
    current=None
    if phase!="create":
        current = (safe(SAMPLES/SOURCE_FILE,SAMPLES) if phase=="verify_sample" else
                   safe(job/("联动初稿.blend" if phase=="continue" else "重开改稿.blend")))
        ensure(digest(current)==sha,"试验文件摘要有变化")
        opened=bpy.ops.wm.open_mainfile(filepath=str(current),load_ui=False,use_scripts=False)
        ensure("FINISHED" in opened and Path(bpy.data.filepath).resolve()==current,"未打开请求的试验副本")
        no_preview()
    if phase=="create":
        report=create()
    elif phase=="continue":
        report=finish(job)
    else:
        report={"actual":compare_all(wide=True),"objects":measured_views()}
    ensure(current is None or digest(current)==sha,"操作期间源稿已被更改")
    if phase in ("create","continue"):
        out=safe(job/("联动初稿.blend" if phase=="create" else "重开改稿.blend"))
        ensure(not out.exists(),"输出目录出现同名稿，拒绝覆盖")
        configure_view()
        no_preview()
        status=bpy.ops.wm.save_as_mainfile(filepath=str(out),check_existing=True,compress=True,copy=True)
        ensure("FINISHED" in status and out.is_file(),"保存试验文件失败")
    else:
        out=current
    report.update(ok=True,phase=phase,job=job.name,input_sha256=None if sha=="-" else sha,
                  sha256=digest(out),blender=bpy.app.version_string,code_digest=source_version,
                  scenes={s.name:len(s.objects)-1 for s in bpy.data.scenes},in_game_verified=False)
    ensure(source_version==lab_version(),"运行中试验代码有变化，请重新复测")
    save_json(job/(phase+".json"),report)
    print("空间试验",phase,report["sha256"],flush=True)


if __name__=="__main__":
    main()
