"""磁盘占用分析模块

对应设计文档"磁盘分析模块(DiskUsage)":
  - 递归统计指定分区/目录下各子目录占用空间。
  - 输出目录树大小结构,用于生成饼图/柱状图。
  - 大分区渐进显示:先返回顶层大目录,可逐步下钻。

使用 os.scandir 递归统计;提供 top_level 与 full_tree 两种模式。
"""

import os
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional


@dataclass
class DirNode:
    path: str
    size: int
    file_count: int
    children: List["DirNode"] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "path": self.path,
            "size": self.size,
            "file_count": self.file_count,
            "children": [c.to_dict() for c in self.children],
        }


def _dir_size(root: str, max_depth: int, depth: int,
              on_progress: Optional[Callable[[str], None]]) -> DirNode:
    node = DirNode(path=root, size=0, file_count=0)
    try:
        entries = list(os.scandir(root))
    except (PermissionError, OSError):
        return node
    if on_progress:
        on_progress(root)
    for entry in entries:
        try:
            if entry.is_dir(follow_symlinks=False):
                if depth < max_depth:
                    child = _dir_size(entry.path, max_depth, depth + 1, on_progress)
                    node.children.append(child)
                    node.size += child.size
                    node.file_count += child.file_count
            elif entry.is_file(follow_symlinks=False):
                try:
                    node.size += entry.stat(follow_symlinks=False).st_size
                    node.file_count += 1
                except OSError:
                    continue
        except (PermissionError, OSError):
            continue
    return node


class DiskAnalyzer:
    """目录空间分析器。"""

    def analyze(self, path: str, max_depth: int = 3,
                on_progress: Optional[Callable[[str], None]] = None) -> DirNode:
        return _dir_size(path, max_depth, 0, on_progress)

    def top_dirs(self, node: DirNode, limit: int = 20) -> List[DirNode]:
        """返回顶层子目录按大小降序的前 limit 个。"""
        return sorted(node.children, key=lambda n: n.size, reverse=True)[:limit]

    def large_files(self, root: str, threshold_bytes: int,
                    on_progress: Optional[Callable[[str], None]] = None) -> List[tuple]:
        """列出大于阈值的文件,返回 [(path, size), ...]。"""
        results = []
        for dirpath, _dirs, files in os.walk(root):
            if on_progress:
                on_progress(dirpath)
            for f in files:
                fp = os.path.join(dirpath, f)
                try:
                    sz = os.path.getsize(fp)
                except OSError:
                    continue
                if sz >= threshold_bytes:
                    results.append((fp, sz))
        return sorted(results, key=lambda x: x[1], reverse=True)
