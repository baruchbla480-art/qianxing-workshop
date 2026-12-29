"""把空间试件的一栋或两栋楼试调高度，只在布局草稿中生成新副本。

从现行样板开始，在项目根运行
    python -B -X utf8 源码/stage4_layout/try_edit.py A +0.09
在上一次成功试改的结果上续改
    python -B -X utf8 源码/stage4_layout/try_edit.py B -0.12 --from-run 草稿/第四阶段/Codex/布局/复测-具体编号

第一个参数为 A、B 或 both。第二个参数为增量，单位米。每次重新读该楼当前
身份、层高、手改、历史和连接。原件只读。无法识别的现场修改不会被覆盖。
"""
from __future__ import annotations

import argparse
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import uuid

sys.dont_write_bytecode=True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4_layout.lab_paths import (DRAFT,SAMPLES,SOURCE_FILE,digest,run_dir,safe,lab_version,
                                     encode,guard_memory,save_json)
from stage4_layout.run_lab import BLENDER,isolated
from stage4_layout.structure import _socket

TRIAL="单栋与共用结构试改.blend"
ENTRY="试改请求.json"
RESULT="续改实测.json"
MODULE=Path(__file__).resolve()


def read(p):
    return json.loads(safe(p).read_text("utf8"))


def input_path(previous):
    if previous is None:
        return safe(SAMPLES/SOURCE_FILE,SAMPLES)
    folder=run_dir(previous)
    rec=read(folder/RESULT)
    p=safe(folder/TRIAL)
    if (rec["job"]!=folder.name or not rec["ok"] or not rec["reopened"] or
            rec["sha256"]!=digest(p) or rec["code"]!=lab_version() or rec["driver"]!=digest(MODULE)):
        raise ValueError("续改所选的试件、程序或上次复开记录已经变化。原稿保留")
    return p


def operation(target,delta,state,job):
    if target not in ("A","B","both") or not math.isfinite(delta) or delta==0:
        raise ValueError("请指定 A、B 或 both，以及非零的有限层高改变量，单位是米")
    if state.get("schema")!="waterfront.stair-lab.1" or set(state.get("buildings",{}))!={"A","B"}:
        raise ValueError("试改仅接受已完成甲乙两栋的空间试验工程")
    selected=[target] if target!="both" else ["A","B"]
    heights=[state["buildings"][k]["height"] for k in selected]
    lo,hi=2.94-min(heights),3.96-max(heights)
    for link in state["connections"]:
        a,b=link["from"],link["to"]
        if (a[0] in selected)==(b[0] in selected):
            continue
        moving,fixed=(a,b) if a[0] in selected else (b,a)
        p,q=_socket(state,moving),_socket(state,fixed)
        tolerance=.20*abs(p[0]-q[0])
        lo=max(lo,q[2]-tolerance-p[2])
        hi=min(hi,q[2]+tolerance-p[2])
    if not lo-1e-8<=delta<=hi+1e-8:
        raise ValueError(f"按楼梯和连桥坡度，本次所选楼层可调整 {lo:+.3f} 至 {hi:+.3f} 米。没有改动原稿")
    if all(round(h+delta,7)==h for h in heights):
        raise ValueError("本次调整没有可记录的位置变化")
    return {"id":job.name,"action":"common" if target=="both" else "raise",
            "target":target,"delta":delta,"revision":state["revision"]}


def in_blender(job):
    import bpy
    from stage4_layout.blender_lab import (lookup,meta,activate,snapshot,change,configure_view,
                                          no_preview,fingerprint,ensure)
    ensure(bpy.app.background and not bpy.data.filepath and Path.cwd()==job and
           os.environ.get("STAGE4_LAYOUT_JOB")==job.name,"只接受本次隔离 Blender")
    req=read(job/ENTRY)
    ensure(req["job"]==job.name and req["driver"]==digest(MODULE) and req["code"]==lab_version(),
           "试改请求或程序已改变")
    source=input_path(req["from_run"])
    output=safe(job/TRIAL)
    ensure(not output.exists() and not safe(job/RESULT).exists(),"请保留已有稿，重新发起试改")

    def open_file(path,sha):
        ensure(digest(path)==sha,"读取前检测到文件变化，停止试改")
        no_preview()
        status=bpy.ops.wm.open_mainfile(filepath=str(path),load_ui=False,use_scripts=False)
        ensure("FINISHED" in status and Path(bpy.data.filepath).resolve()==path,"未打开指定试件")
        no_preview()
        scene=lookup("active")
        activate(scene)
        return scene

    def protection(sc):
        # 按场景和永久身份比较。镜头由样板保存，不借用现成 Blender 窗口。
        out={o.name:fingerprint(o) for o in bpy.data.scenes if o!=sc}
        out["B 窗"]=fingerprint(sc,prefix="B/window/")
        out["B 菱帽"]=fingerprint(sc,prefix="B/inlay/",local_only=True)
        out["B 红顶"]=fingerprint(sc,prefix="B/roof/trim/",local_only=True)
        for key in ("A","B"):
            out[key+" 手摆壁灯"]=fingerprint(sc,prefix=key+"/lamp/")
            if req["target"] not in (key,"both"):
                out[key+" 未改栋"]=fingerprint(sc,prefix=key+"/")
        ensure(len(bpy.data.scenes)==11 and all(out.values()),"被保护对象有缺失，停止试改")
        return out

    sc=open_file(source,req["input_sha256"])
    state=meta(sc,"state")
    op=operation(req["target"],req["delta"],state,job)
    before=snapshot(sc,state)
    preserve=protection(sc)
    changed=change(sc,op)
    ensure(preserve==protection(sc),"修改影响了限制范围外的内容")
    after=meta(sc,"state")
    identity=sc["run_identity"]
    saved=fingerprint(sc)
    configure_view()
    no_preview()
    ensure(not output.exists() and digest(source)==req["input_sha256"],"文件已变，停止写入")
    result=bpy.ops.wm.save_as_mainfile(filepath=str(output),copy=True,compress=True,check_existing=True)
    ensure("FINISHED" in result and output.is_file(),"未保存试改副本")
    sha=digest(output)
    reopened=open_file(output,sha)
    ensure(identity==reopened["run_identity"] and after==meta(reopened,"state") and
           saved==fingerprint(reopened) and preserve==protection(reopened),"试改前后的身份或手改不一致")
    measured=snapshot(reopened,after)
    ensure(digest(output)==sha and digest(source)==req["input_sha256"] and req["code"]==lab_version()
           and req["driver"]==digest(MODULE),"试改期间文件有变化")
    save_json(job/RESULT,{**req,"ok":True,"sha256":sha,"reopened":len(saved),"identity":identity,
                          "before":before,"after":measured,"change":changed,"state":after,
                          "checked_groups":{k:len(v) for k,v in preserve.items()},
                          "blender":bpy.app.version_string,"in_game_verified":False})


def run():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target",choices=("A","B","both"))
    parser.add_argument("delta",type=float)
    parser.add_argument("--from-run",type=Path)
    args=parser.parse_args()
    previous=run_dir(args.from_run) if args.from_run is not None else None
    source=input_path(previous)
    if not math.isfinite(args.delta) or args.delta==0:
        parser.error("增量必须是非零有限数值")
    print("内存占用",guard_memory(),"%",flush=True)
    job=run_dir(DRAFT/("复测-"+uuid.uuid4().hex[:12]))
    job.mkdir(parents=True)
    print(job,flush=True)
    req={"job":job.name,"target":args.target,"delta":args.delta,"input_sha256":digest(source),
         "from_run":str(previous) if previous else None,"code":lab_version(),"driver":digest(MODULE)}
    save_json(job/ENTRY,req)
    env,work=isolated(job)
    log=safe(work/"进程.log")
    args=[str(BLENDER),"--factory-startup","--background","--offline-mode","--disable-autoexec",
          "-noaudio","--threads","1","--python-exit-code","1","--python",str(MODULE),
          "--","isolated-trial",str(job)]
    with log.open("xb") as fp:
        proc=subprocess.run(args,env=env,cwd=job,stdin=subprocess.DEVNULL,stdout=fp,
                            stderr=subprocess.STDOUT,timeout=180,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if digest(source)!=req["input_sha256"]:
        raise RuntimeError("试改过程中原文件有变化，请保留当前文件核对")
    if proc.returncode:
        print(log.read_text("utf8",errors="replace")[-1600:])
        raise RuntimeError("试改未通过，原文件摘要不变")
    path=input_path(job)
    detail=read(job/RESULT)
    if not all(detail[k]==v for k,v in req.items()) or not detail["after"]["ok"]:
        raise RuntimeError("复开记录与指定操作不符")
    print(path)
    print(encode({k:{"层高":v["height"],"阶数":v["steps"],"净宽":v["route"]["minimum_width"]}
                  for k,v in detail["after"]["buildings"].items()}))


if __name__=="__main__":
    if len(sys.argv)>3 and sys.argv[-3:-1]==["--","isolated-trial"]:
        in_blender(run_dir(sys.argv[-1]))
    else:
        run()
