"""本机路径由用户设置提供。工具不引用开发机参考仓库。"""
from pathlib import Path
import os
from .protocol.files import filename,available,atomic_write

ROOT = Path(os.environ.get("QIANXING_ROOT", r"E:\AI\项目\创意\3D 工具\千星工坊")).resolve()
WORK = Path(os.environ.get("QIANXING_WORK", ROOT / "工作区")).resolve()
LIBRARY = Path(os.environ.get("QIANXING_LIBRARY", ROOT.parent / "本地素材库/7.3.0/library")).resolve()
EXPORT = ROOT / "导出"
CONNECTION = WORK / "连接" / f"{os.getpid()}.json"
PROTECTED = (ROOT/"本机依赖", ROOT/"源码", ROOT/"文档", ROOT/"测试", ROOT/"技能", ROOT/"资产", ROOT/"资料原文", LIBRARY, ROOT/".git",
             ROOT/"本地素材库", ROOT/"交付", ROOT/"验收", Path(__file__).resolve().parent)

HISTORY = WORK / "工程历史"

def checked_path(value, suffixes, *, write=False):
    return _path(value, suffixes, write=write, history=False)

def history_file(value, suffixes):
    """只给内部版本库写入原件、索引和片段，使用者传入的输出名不得走这里。"""
    return _path(value, suffixes, write=True, history=True)

def _path(value, suffixes, *, write, history):
    raw = str(value)
    if not raw or raw.startswith(("\\\\", "//")) or any(ch in raw for ch in ("\x00", "://")):
        raise ValueError("请用本地文件路径")
    p = Path(raw)
    if not p.is_absolute():
        p = (EXPORT if write else ROOT) / p
    p = p.resolve()
    resource=Path(__file__).resolve().parent
    if not p.is_relative_to(ROOT) and not (not write and any(p.is_relative_to(q) for q in (LIBRARY,resource/'reference_library',resource/'workart/library'))):
        # 旧案例从包外只读打开。仅放行原收录文件，不扩大项目可写范围。
        if write or len(LIBRARY.parents)<3 or not p.is_relative_to(LIBRARY.parents[2]):
            raise ValueError("请在当前项目内选择文件")
        key='案例库/'+p.relative_to(LIBRARY.parents[2]).as_posix()
        from .workart.archive import OLD,old_cases
        if not key.startswith(OLD) or old_cases().get(key)!=p:
            raise ValueError("请在当前项目内选择文件")
    if any(x.casefold() in {".git", "$recycle.bin", "_清理工作", "beyond_local_save_level",
                             "external_lua_file","beyond_local_import","导入目录"} for x in p.parts):
        raise ValueError("此目录不属于工坊工作区")
    if p.suffix.lower() not in suffixes or ":" in str(p.relative_to(p.anchor)):
        raise ValueError("文件类型不符，需要 " + "、".join(sorted(suffixes)))
    if write:
        if p.is_relative_to(HISTORY)!=history:
            raise ValueError("工程历史只留给自动恢复和版本记录，请另选输出位置")
        if any(p.is_relative_to(q) for q in PROTECTED):
            raise ValueError("输出路径受保护，请另选位置")
        if p.is_dir():
            raise ValueError("文件路径不能是文件夹")
    elif not p.is_file():
        raise ValueError(f"找不到文件 {p}")
    return p
