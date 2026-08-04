"""重复/相似文件查找模块

对应设计文档"重复/相似文件清理(可选增强)":
  - 通过文件哈希(默认 sha256 前若干字节 + 全量)分组重复文件。
  - 仅对 >= min_size 的文件计算,先按大小分桶减少哈希量。

依赖标准库 hashlib 与 os;不依赖第三方。为纯逻辑,便于测试。
"""

import hashlib
import os
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional

# 跳过巨型/无意义系统目录(小写化),显著加速全盘哈希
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
class DuplicateGroup:
    hash: str
    size: int
    paths: List[str] = field(default_factory=list)


@dataclass
class DuplicateResult:
    groups: List[DuplicateGroup] = field(default_factory=list)
    scanned: int = 0
    errors: List[str] = field(default_factory=list)


def _file_hash(path: str, block_size: int = 1 << 20) -> Optional[str]:
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(block_size)
                if not chunk:
                    break
                h.update(chunk)
    except OSError:
        return None
    return h.hexdigest()


class DuplicateFinder:
    def __init__(self):
        # 实时统计,供 UI 周期性回传进度(避免"一直是 0%"假死错觉)
        self.stats_dirs = 0
        self.stats_found = 0   # 累计"满足大小阈值、将被哈希"的文件数

    def find(self, roots: List[str],
             min_size_bytes: int = 1 * 1024 * 1024,
             on_progress: Optional[Callable[[str], None]] = None,
             max_depth: int = 50) -> DuplicateResult:
        result = DuplicateResult()
        size_buckets: Dict[int, List[str]] = defaultdict(list)

        # 第一遍:按大小分桶
        for root in roots:
            self._collect(root, 0, max_depth, min_size_bytes, size_buckets,
                          result, on_progress)

        # 第二遍:对每个 >1 个文件的桶计算哈希
        hash_groups: Dict[str, List[str]] = defaultdict(list)
        for _sz, paths in size_buckets.items():
            if len(paths) < 2:
                continue
            for p in paths:
                digest = _file_hash(p)
                if digest:
                    hash_groups[digest].append(p)

        for digest, paths in hash_groups.items():
            if len(paths) >= 2:
                sz = os.path.getsize(paths[0]) if os.path.exists(paths[0]) else 0
                result.groups.append(DuplicateGroup(hash=digest, size=sz, paths=paths))
        return result

    def _collect(self, root: str, depth: int, max_depth: int, min_size: int,
                 buckets: Dict[int, List[str]], result: DuplicateResult,
                 on_progress) -> None:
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
                    self._collect(entry.path, depth + 1, max_depth, min_size,
                                  buckets, result, on_progress)
                elif entry.is_file(follow_symlinks=False):
                    result.scanned += 1
                    try:
                        sz = entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
                    if sz >= min_size:
                        buckets[sz].append(entry.path)
                        self.stats_found += 1
            except (PermissionError, OSError) as exc:
                result.errors.append(f"{entry.path}: {exc}")
                continue
