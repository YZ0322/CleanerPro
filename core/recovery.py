"""日志与回滚(恢复)模块

对应设计文档"日志与回滚模块(Logger/Recovery)":
  - 清理前将文件送回收站(send2trash),便于误删恢复。
  - 本模块维护"清理操作清单"(每批删除的原路径 + 时间戳 + 释放空间),
    并支持基于该清单从回收站恢复(用户手动从回收站还原,或提供清单导出)。

由于回收站文件已脱离原路径,程序无法自动"精确还原到原位置"——
设计上采用"清单 + 回收站"双轨:记录被删原路径,用户可在回收站中定位恢复。

此外,对注册表删除提供 .reg 备份(regsitry 模块已生成),此处统一归档。
"""

import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import List

from core.app_paths import BACKUPS_DIR

DEFAULT_BACKUP_DIR = BACKUPS_DIR


@dataclass
class CleanRecord:
    timestamp: str
    original_paths: List[str] = field(default_factory=list)
    freed_bytes: int = 0
    note: str = ""


class RecoveryManager:
    """管理清理清单与回滚备份归档。"""

    def __init__(self, backup_dir: str = DEFAULT_BACKUP_DIR):
        self.backup_dir = backup_dir
        os.makedirs(backup_dir, exist_ok=True)

    def save_record(self, paths: List[str], freed_bytes: int,
                    note: str = "") -> str:
        """保存一次清理清单,返回记录文件名。"""
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        rec = CleanRecord(timestamp=ts, original_paths=paths,
                          freed_bytes=freed_bytes, note=note)
        fname = f"clean_{ts}.json"
        with open(os.path.join(self.backup_dir, fname), "w", encoding="utf-8") as fh:
            json.dump(asdict(rec), fh, ensure_ascii=False, indent=2)
        return fname

    def list_records(self) -> List[CleanRecord]:
        records = []
        for name in sorted(os.listdir(self.backup_dir), reverse=True):
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(self.backup_dir, name), "r", encoding="utf-8") as fh:
                    data = json.load(fh)
                records.append(CleanRecord(**data))
            except (OSError, json.JSONDecodeError):
                continue
        return records

    def save_reg_backup(self, name: str, reg_text: str) -> str:
        """保存注册表 .reg 备份,返回文件路径。"""
        safe = name.replace("\\", "_").replace("/", "_")
        fp = os.path.join(self.backup_dir, f"reg_{safe}.reg")
        with open(fp, "w", encoding="utf-8") as fh:
            fh.write(reg_text)
        return fp

    def restore_note(self, record: CleanRecord) -> str:
        """生成恢复提示文本:指导用户从回收站还原。"""
        lines = [f"清理时间: {record.timestamp}", f"释放空间: {record.freed_bytes} 字节",
                 "被删除文件(请在回收站中手动还原):"]
        lines += record.original_paths
        return "\n".join(lines)

    def purge_backups(self, keep_days: int = 30) -> int:
        cutoff = datetime.now().timestamp() - keep_days * 86400
        deleted = 0
        for name in os.listdir(self.backup_dir):
            fp = os.path.join(self.backup_dir, name)
            try:
                if os.path.getmtime(fp) < cutoff:
                    if os.path.isfile(fp):
                        os.remove(fp)
                    else:
                        shutil.rmtree(fp, ignore_errors=True)
                    deleted += 1
            except OSError:
                continue
        return deleted
