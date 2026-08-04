"""UAC 权限模块

封装管理员权限检测与提权逻辑,供 main.py 与 UI 调用。
逻辑与设计文档"权限与UAC处理"/"安全与权限管控"一致:
  - 非 Windows 平台视为已授权。
  - 检测使用 IsUserAnAdmin (ctypes / shell32)。
  - 提权使用 ShellExecute "runas" 重启自身。
"""

import ctypes
import os
import sys

IS_WINDOWS = sys.platform == "win32"


def is_admin() -> bool:
    """返回当前进程是否拥有管理员权限。"""
    if not IS_WINDOWS:
        return True
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    """以管理员权限(runas)重启当前进程,触发 UAC 提示。

    退出码:0 表示已发起重启;非 0 表示未能发起(异常)。
    """
    if not IS_WINDOWS:
        return
    python_exe = sys.executable
    script = os.path.abspath(sys.argv[0])
    params = " ".join(f'"{arg}"' for arg in sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", python_exe, f'"{script}" {params}', None, 1
    )
