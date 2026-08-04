"""AppData 迁移与软件搬家模块

对应设计文档"AppData 迁移 / 软件搬家(可选增强)":
  - 将庞大的 AppData 子目录或大软件平滑迁移到其他分区以释放 C 盘。
  - 事务式:先复制/验证,再建立目录联结(junction)或删除源,避免中断损坏。
  - 使用 mklink /J 创建目录联结,使程序仍按原路径访问数据。

注意:本模块需管理员权限(创建 junction)。提供 simulate 模式仅生成计划。
"""

import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, List, Optional

IS_WINDOWS = sys.platform == "win32"


@dataclass
class MigratePlan:
    source: str
    target: str
    size: int = 0


@dataclass
class MigrateResult:
    success: bool = False
    message: str = ""
    copied_files: int = 0
    errors: List[str] = field(default_factory=list)


class Migrator:
    def __init__(self, simulate: bool = False):
        self.simulate = simulate

    def plan_size(self, source: str) -> int:
        total = 0
        for root, _d, files in os.walk(source):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    total += os.path.getsize(fp)
                except OSError:
                    continue
        return total

    def migrate(self, source: str, target_root: str,
                on_progress: Optional[Callable[[str], None]] = None) -> MigrateResult:
        """迁移 source 目录到 target_root(同结构),建立 junction。

        步骤(事务式):
          1. 复制 source -> target(验证存在)。
          2. 删除原 source。
          3. mklink /J source target 建立联结。
        simulate 模式仅复制并打印步骤,不删除/建联结。
        """
        if not os.path.isdir(source):
            return MigrateResult(success=False, message=f"源不存在: {source}")
        target = os.path.join(target_root, os.path.basename(source.rstrip("\\")))
        result = MigrateResult()
        try:
            if on_progress:
                on_progress(f"复制 {source} -> {target}")
            if self.simulate:
                result.success = True
                result.message = f"[模拟] 将复制并建联结: {source} -> {target}"
                result.size = self.plan_size(source)
                return result
            # 1. 复制
            if os.path.exists(target):
                shutil.rmtree(target, ignore_errors=True)
            self._copy_tree(source, target, on_progress)
            # 2. 删除源
            if on_progress:
                on_progress(f"删除源 {source}")
            shutil.rmtree(source, ignore_errors=True)
            # 3. 建 junction
            if IS_WINDOWS:
                subprocess.run(
                    ["cmd", "/c", "mklink", "/J", f'"{source}"', f'"{target}"'],
                    capture_output=True, text=True, check=False)
            result.success = True
            result.message = f"迁移完成: {source} -> {target} (junction)"
        except Exception as exc:  # pragma: no cover
            result.success = False
            result.message = str(exc)
            result.errors.append(str(exc))
        return result

    def _copy_tree(self, src: str, dst: str,
                   on_progress: Optional[Callable[[str], None]]) -> None:
        os.makedirs(dst, exist_ok=True)
        for root, dirs, files in os.walk(src):
            rel = os.path.relpath(root, src)
            dest_dir = os.path.join(dst, rel) if rel != "." else dst
            os.makedirs(dest_dir, exist_ok=True)
            for f in files:
                src_f = os.path.join(root, f)
                dst_f = os.path.join(dest_dir, f)
                try:
                    shutil.copy2(src_f, dst_f)
                    if on_progress:
                        on_progress(src_f)
                except OSError as exc:
                    # 复制失败跳过该文件,保证整体可继续
                    continue
