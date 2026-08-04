"""计划任务模块

对应设计文档"任务调度模块(Scheduler)":
  - 创建/删除/管理 Windows 计划任务,将清理任务注册到系统任务计划。
  - 使用 schtasks.exe(跨版本稳定,避免 COM 兼容问题)。
  - 输入:调度参数(时间、频率、清理配置);输出:创建状态。

非 Windows 平台:提供 dry-run 文本,不实际调用系统。
"""

import subprocess
import sys
from dataclasses import dataclass
from typing import Optional

IS_WINDOWS = sys.platform == "win32"


@dataclass
class ScheduleConfig:
    task_name: str = "CleanerProAutoClean"
    exe_path: str = ""           # 待执行的程序路径(本软件自身)
    arguments: str = "--auto-clean"
    frequency: str = "WEEKLY"    # MINUTE/HOURLY/DAILY/WEEKLY/MONTHLY
    time: str = "03:00"          # HH:MM
    day: Optional[str] = None    # 周几(如 MON),frequency=WEEKLY 时


class TaskScheduler:
    """Windows 计划任务管理封装。"""

    def __init__(self, simulate: bool = False):
        self.simulate = simulate

    def create(self, cfg: ScheduleConfig) -> tuple:
        """创建计划任务。返回 (success: bool, message: str)。"""
        if not cfg.exe_path:
            cfg = ScheduleConfig(exe_path=sys.executable)
        cmd = [
            "schtasks", "/Create", "/TN", cfg.task_name,
            "/TR", f'"{cfg.exe_path} {cfg.arguments}"',
            "/SC", cfg.frequency,
            "/ST", cfg.time,
        ]
        if cfg.day and cfg.frequency == "WEEKLY":
            cmd += ["/D", cfg.day]
        cmd += ["/F"]
        if self.simulate or not IS_WINDOWS:
            return True, "模拟: " + " ".join(cmd)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode != 0:
                return False, res.stderr.strip()
            return True, res.stdout.strip() or "任务已创建"
        except Exception as exc:  # pragma: no cover
            return False, str(exc)

    def delete(self, task_name: str) -> tuple:
        cmd = ["schtasks", "/Delete", "/TN", task_name, "/F"]
        if self.simulate or not IS_WINDOWS:
            return True, "模拟: " + " ".join(cmd)
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if res.returncode != 0:
                return False, res.stderr.strip()
            return True, "任务已删除"
        except Exception as exc:  # pragma: no cover
            return False, str(exc)

    def list_tasks(self, prefix: str = "CleanerPro") -> list:
        """列出名称以 prefix 开头的任务。"""
        if not IS_WINDOWS:
            return []
        try:
            res = subprocess.run(["schtasks", "/Query", "/FO", "CSV", "/NH"],
                                 capture_output=True, text=True, check=False)
            if res.returncode != 0:
                return []
            tasks = []
            for line in res.stdout.splitlines():
                parts = [p.strip('"') for p in line.split('","')]
                if parts and parts[0].startswith(prefix):
                    tasks.append(parts[0])
            return tasks
        except Exception:  # pragma: no cover
            return []
