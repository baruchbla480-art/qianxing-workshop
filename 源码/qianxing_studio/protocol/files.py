"""Shared local file publication. No imports from Blender or the live draft.

Adapted from the Miliastra Blender Toolkit direct_export.py 97402a1e49f1,
GPL-3.0, and the project's original config.py. Stage every byte in the
destination directory, verify it, then publish atomically on the same volume.
"""
from __future__ import annotations

import os
import re
import shutil
import tempfile
from pathlib import Path


def filename(label):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(label)).strip('. ')
    text = text[:100].rstrip('. ') or '新作品'
    if text.split('.')[0].rstrip().upper() in {'CON', 'PRN', 'AUX', 'NUL', *('COM'+str(i) for i in range(1,10)), *('LPT'+str(i) for i in range(1,10))}:
        text = '_' + text
    return text


def available(path):
    """Pick an unused file path while keeping the caller's directory and file extension."""
    path = Path(path)
    if not path.exists() and not path.is_symlink():
        return path
    used = set()
    return candidate(path, path.suffix, used, False)


def candidate(path, suffix, used, replace_existing):
    path = Path(path)
    directory = path.parent
    base = filename(path.name[:-len(suffix)] if suffix and path.name.casefold().endswith(suffix.casefold()) else path.name)
    stem, number = base, 2
    target = directory / (stem + suffix)
    while (str(target.absolute()).casefold() in used or
           ((target.exists() or target.is_symlink()) and not replace_existing)):
        stem = f"{base} ({number})"
        target = directory / (stem + suffix)
        number += 1
    used.add(str(target.absolute()).casefold())
    if target.is_symlink() or target.is_dir():
        raise ValueError(f"输出位置不是普通文件 {target}")
    return target


def stage(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as handle:
            temporary = Path(handle.name)
            if handle.write(data) != len(data):
                raise OSError("临时文件没有完整写入")
            handle.flush()
            os.fsync(handle.fileno())
        if temporary.read_bytes() != data:
            raise OSError("临时文件与已验证的内容不符")
        return temporary
    except BaseException:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
        raise


def publish(temporary, target, replace_existing, *, backup=None):
    if target.is_symlink() or target.is_dir():
        raise ValueError(f"输出位置不是普通文件 {target}")
    if backup is None:
        backup = target.suffix.casefold() == ".gia"
    if replace_existing:
        if backup and target.exists():
            backup = Path(str(target) + ".bak")
            if backup.is_symlink() or backup.is_dir():
                raise ValueError(f"备份位置不是普通文件 {backup}")
            backup_temp = stage(backup, target.read_bytes())
            try:
                shutil.copystat(target, backup_temp)
                os.replace(backup_temp, backup)
            finally:
                backup_temp.unlink(missing_ok=True)
        os.replace(temporary, target)
    elif os.name == "nt":
        # Windows rename refuses an intervening file whereas replace would clobber it.
        os.rename(temporary, target)
    else:
        os.link(temporary, target)
        temporary.unlink()


def atomic_write(path, content, *, replace=False, backup=None):
    """Keep the established config API. By default, replacing a GIA also saves its previous contents."""
    target = Path(path)
    temporary = stage(target, content)
    try:
        publish(temporary, target, replace, backup=backup)
    finally:
        temporary.unlink(missing_ok=True)
