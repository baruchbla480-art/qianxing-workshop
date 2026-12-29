"""空间试验专用文件界限。只接受本项目本轮新做的试验副本。"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
DRAFT = ROOT/"草稿"/"第四阶段"/"Codex"/"布局"
SAMPLES = ROOT/"样板"/"第四阶段"/"空间试验"
SOURCE_FILE = "楼梯与座位试验.blend"


def safe(path, root=DRAFT):
    p = Path(os.path.abspath(path))
    # 既查名义路径也查每一级实际路径。目录链接和带盘符的流不能拿来绕过范围。
    if root not in (DRAFT, SAMPLES) or not p.is_relative_to(root):
        raise ValueError("只能在本项目的第四阶段空间试验目录中使用")
    cursor = ROOT
    for part in p.relative_to(ROOT).parts:
        if not part or ":" in part or part[-1] in ". ":
            raise ValueError("非法的试验文件名")
        cursor /= part
        if (cursor.is_symlink() or (hasattr(cursor,"is_junction") and cursor.is_junction())
                or cursor.resolve()!=cursor):
            raise ValueError(f"路径含链接或重定向 {cursor}")
    return p


def run_dir(directory):
    p = safe(directory)
    if p.parent!=DRAFT or not re.fullmatch(r"复测-[a-f0-9]{12}",p.name):
        raise ValueError("请指定空间试验入口建立的独立复测目录")
    return p


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def lab_version():
    """只纳入会改试件或判定的执行文件，避免复测时跨版本拼接。"""
    names = ("blender_lab","clearance","fixtures","lab_paths","placement","run_lab",
             "seating","structure","threshold")
    sources = {name:digest(Path(__file__).with_name(name+".py")) for name in names}
    return hashlib.sha256(encode(sources).encode("utf8")).hexdigest()


def encode(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(",",":"),allow_nan=False)


def save_json(path, value):
    data = encode(value)
    with safe(path).open("x",encoding="utf8",newline="\n") as fp:
        fp.write(data+"\n")


def guard_memory():
    if os.name=="nt":
        row = (ctypes.c_ulong*16)()
        row[0] = 64
        if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(row)):
            raise OSError("读取内存占用失败")
        available=(row[4]+row[5]*2**32)/2**30
        if row[1]>=90 or available < 1.65:
            raise MemoryError(f"内存占用 {row[1]}%，可用 {available:.2f} GiB。暂停 Blender，保留已有试验文件")
        return int(row[1])
    return None
