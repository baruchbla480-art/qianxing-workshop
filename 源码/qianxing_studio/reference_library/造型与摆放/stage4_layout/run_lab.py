"""本机隔离复测，仅调用独立后台 Blender，不连接当前窗口。

在项目根执行 python -B -X utf8 源码/stage4_layout/run_lab.py
--resume 上次复测目录  可从已有完整的阶段文件继续。拒绝用一半的结果顶替已完成阶段。
--publish           仅在样板同名文件不存在时发布已验副本。
--verify-sample     只读打开现行样板进行复核，临时产物仅留在布局草稿。
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

sys.dont_write_bytecode = True
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from stage4_layout.lab_paths import (DRAFT, SAMPLES, SOURCE_FILE, safe, run_dir, encode,lab_version,
                                     save_json, digest, guard_memory)

BLENDER = Path(r"E:\AI\其他软件\Blender\blender-5.3.0-windows-x64\blender.exe")
DRIVER = Path(__file__).with_name("blender_lab.py")


def isolated(job):
    temp = safe(job/("后台-"+uuid.uuid4().hex[:8]))
    temp.mkdir()
    env = os.environ.copy()
    for name,folder in {"TMP":"temp","TEMP":"temp","TMPDIR":"temp","APPDATA":"profile/Roaming",
                        "LOCALAPPDATA":"profile/Local","HOME":"profile","USERPROFILE":"profile",
                        "BLENDER_USER_RESOURCES":"blender","BLENDER_USER_CONFIG":"blender/config",
                        "BLENDER_USER_SCRIPTS":"blender/scripts","BLENDER_USER_EXTENSIONS":"blender/extensions",
                        "OPTIX_CACHE_PATH":"optix","CUDA_CACHE_PATH":"cuda","PYTHONPYCACHEPREFIX":"pycache",
                        "XDG_CACHE_HOME":"cache","XDG_CONFIG_HOME":"config"}.items():
        p = safe(temp/folder)
        p.mkdir(parents=True,exist_ok=True)
        env[name]=str(p)
    env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1", OPENBLAS_NUM_THREADS="1",
               OMP_NUM_THREADS="1", STAGE4_LAYOUT_JOB=job.name, MKL_NUM_THREADS="1")
    return env,temp


def execute(job, phase, sha=None):
    print(phase, "内存占用", guard_memory(), "%",flush=True)
    if not BLENDER.is_file():
        raise FileNotFoundError("未找到 Blender 5.3，可以继续运行不依赖 Blender 的布局单测")
    args = [str(BLENDER),"--factory-startup","--background","--offline-mode","--disable-autoexec",
            "-noaudio","--threads","1","--python-exit-code","1","--python",str(DRIVER),
            "--",phase,str(job),sha or "-"]
    env,work = isolated(job)
    log = safe(work/"进程.log")
    with log.open("xb") as out:
        process = subprocess.run(args,env=env,cwd=job,stdin=subprocess.DEVNULL,stdout=out,
                                 stderr=subprocess.STDOUT,timeout=300,
                                 creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if process.returncode:
        print(log.read_text("utf8",errors="replace")[-2400:])
        raise RuntimeError(f"Blender 阶段 {phase} 未完成，原始记录 {log}")
    report = json.loads(safe(job/(phase+".json")).read_text("utf8"))
    if (not report["ok"] or report["phase"]!=phase or report["job"]!=job.name
            or report.get("code_digest")!=lab_version()):
        raise ValueError("Blender 返回的试验报告不对应本次任务")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume",type=Path)
    parser.add_argument("--publish",action="store_true")
    parser.add_argument("--verify-sample",action="store_true")
    args = parser.parse_args(argv)
    if args.verify_sample and (args.resume or args.publish):
        parser.error("只验样板不能同时要求续做或发布")
    if args.resume:
        job = run_dir(args.resume)
        if not job.is_dir():
            raise ValueError("复测目录不存在")
    else:
        job = run_dir(DRAFT/("复测-"+uuid.uuid4().hex[:12]))
        job.mkdir(parents=True)
    print(job,flush=True)
    if args.verify_sample:
        sample = safe(SAMPLES/SOURCE_FILE,SAMPLES)
        sha = digest(sample)
        report = execute(job,"verify_sample",sha)
        if digest(sample)!=sha or report["sha256"]!=sha:
            raise ValueError("核对时样板文件被改动")
        print(encode({"ok":True,"sha256":sha,"scenes":report["scenes"]}))
        return
    sha = None
    for phase,filename in (("create","联动初稿.blend"),("continue","重开改稿.blend"),
                           ("verify","重开改稿.blend")):
        report = safe(job/(phase+".json"))
        path = safe(job/filename)
        if report.exists():
            evidence = json.loads(report.read_text("utf8"))
        elif phase!="verify" and path.exists():
            raise FileExistsError(f"上次保存不完整，保留 {path}，请运行一次新的复测")
        else:
            evidence = execute(job,phase,sha)
        if (evidence["phase"]!=phase or evidence["job"]!=job.name or not evidence["ok"] or
            evidence["input_sha256"]!=sha or digest(path)!=evidence["sha256"] or
            evidence.get("code_digest")!=lab_version()):
            raise RuntimeError("实物与记录不符，拒绝继续写入")
        sha = evidence["sha256"]
    if args.publish:
        safe(SAMPLES,SAMPLES).mkdir(parents=True,exist_ok=True)
        dst = safe(SAMPLES/SOURCE_FILE,SAMPLES)
        if dst.exists():
            raise FileExistsError(f"保留已有样板 {dst}")
        stage = safe(job/("发布-"+uuid.uuid4().hex[:8]+".blend"))
        with path.open("rb") as src,stage.open("xb") as out:
            shutil.copyfileobj(src,out)
        if digest(stage)!=sha:
            raise ValueError("样板复制不完整，未发布")
        # NTFS 同卷改名，遇到另一进程抢先发布就停止。其他系统用不可覆盖的硬链接。
        if os.name=="nt":
            stage.rename(dst)
        else:
            os.link(stage,dst)
        if digest(dst)!=sha:
            raise ValueError("样板与复测文件不匹配")
        save_json(job/"发布.json",{"path":str(dst),"sha256":sha})
        print(dst)
    print(encode({"ok":True,"sha256":sha,"scenes":evidence["scenes"]}))


if __name__=="__main__":
    main()
