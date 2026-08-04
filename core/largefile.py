"""大文件查找模块

对应设计文档"大型文件查找(可选增强)":
  - 扫描目标分区,列出体积超过阈值(默认 100MB)的文件。
  - 供用户选择性清理或搬移。
"""

import os
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

# 跳过巨型/无意义系统目录(小写化),复用扫描器策略以显著加速全盘查找
_SKIP_DIR_PREFIXES = (
    r"\system volume information",
    r"$recycle.bin",
    r"\windows\winsxs",
    r"\windows\servicing",
    r"\windows\softwarerepository",
    r"\programdata\microsoft\windows\wer",
    r"\windows\assembly",
    r"\users\all users",
    r"\programdata\package cache",
)


def _is_skipped_dir(low_path: str) -> bool:
    for pre in _SKIP_DIR_PREFIXES:
        if low_path.endswith(pre) or (pre + "\\") in low_path:
            return True
    return False


@dataclass
class LargeFile:
    path: str
    size: int


@dataclass
class LargeFileResult:
    files: List[LargeFile] = field(default_factory=list)
    scanned: int = 0
    errors: List[str] = field(default_factory=list)


class LargeFileFinder:
    def __init__(self):
        # 实时统计,供 UI 周期性回传进度(避免"一直是 0%"假死错觉)
        self.stats_dirs = 0
        self.stats_found = 0

    def find(self, roots: List[str], threshold_bytes: int = 100 * 1024 * 1024,
             on_progress: Optional[Callable[[str], None]] = None,
             max_depth: int = 50) -> LargeFileResult:
        result = LargeFileResult()
        for root in roots:
            self._walk(root, 0, max_depth, threshold_bytes, result, on_progress)
        result.files.sort(key=lambda f: f.size, reverse=True)
        return result

    def _walk(self, root: str, depth: int, max_depth: int,
              threshold: int, result: LargeFileResult, on_progress) -> None:
        if depth > max_depth:
            return
        if _is_skipped_dir(root.lower()):   # 跳过巨型系统目录,加速
            return
        try:
            entries = list(os.scandir(root))
        except (PermissionError, OSError) as exc:
            result.errors.append(f"{root}: {exc}")
            return
        # 累计已扫描目录数(用于 UI 显示)
        self.stats_dirs += 1
        if on_progress:
            on_progress(root)
        for entry in entries:
            try:
                if entry.is_dir(follow_symlinks=False):
                    self._walk(entry.path, depth + 1, max_depth, threshold,
                               result, on_progress)
                elif entry.is_file(follow_symlinks=False):
                    result.scanned += 1
                    try:
                        sz = entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    if sz >= threshold:
                        result.files.append(LargeFile(path=entry.path, size=sz))
                        self.stats_found += 1
            except (PermissionError, OSError) as exc:
                result.errors.append(f"{entry.path}: {exc}")
                continue
