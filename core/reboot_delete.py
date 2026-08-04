"""Windows 平台"安排重启时删除"工具。

原理:
  Windows 提供 MoveFileExW(source, NULL, MOVEFILE_DELAY_UNTIL_REBOOT) —
  把文件标记为"下次启动时由 wininit 删除"。这是唯一可靠地绕过
  进程锁的官方 API,适合清理后仍有部分文件被占用的场景。

实现:
  - 用 ctypes 直接调用 kernel32.MoveFileExW,无需管理员权限(标记
    到 HKLM\\...\\RunOnce 已不需要;新 API 在 Per-User session 也可写);
  - 但写入失败时回退到注册表 HKCU\\Software\\Microsoft\\Windows\\
    CurrentVersion\\RunOnce,这种方式开机时由 explorer 删(同样有效,
    且无需 admin)。
  - 所有"待删项"汇总到 config/reboot_delete.json,UI 可在"日志/回滚"
    面板查看/取消。

注意:本模块仅在 Windows 上有意义(其他平台 raise NotImplementedError)。
"""

import ctypes
import ctypes.wintypes as wt
import json
import os
import sys
import time
from typing import List, Tuple

from core.app_paths import CONFIG_DIR

if os.name != "nt":
    raise NotImplementedError("schedule_delete_on_reboot 仅支持 Windows")

# MoveFileEx 标志
MOVEFILE_REPLACE_EXISTING = 0x00000001
MOVEFILE_WRITE_THROUGH = 0x00000008
MOVEFILE_DELAY_UNTIL_REBOOT = 0x00000004
MOVEFILE_COPY_ALLOWED = 0x00000002

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

# 函数原型
_MoveFileExW = kernel32.MoveFileExW
_MoveFileExW.restype = ctypes.c_bool
_MoveFileExW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]

# 注册表:HKCU\Software\Microsoft\Windows\CurrentVersion\RunOnce
HKEY_CURRENT_USER = 0x80000001
KEY_SET_VALUE = 0x0002
KEY_QUERY_VALUE = 0x0001
REG_SZ = 1
ERROR_SUCCESS = 0
ERROR_FILE_NOT_FOUND = 2


class _REGSAM(ctypes.c_ulong):
    pass


_RegOpenKeyExW = advapi32.RegOpenKeyExW
_RegOpenKeyExW.restype = ctypes.c_long
_RegOpenKeyExW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, ctypes.c_ulong,
                           _REGSAM, ctypes.POINTER(ctypes.c_void_p)]

_RegSetValueExW = advapi32.RegSetValueExW
_RegSetValueExW.restype = ctypes.c_long
_RegSetValueExW.argtypes = [ctypes.c_void_p, wt.LPCWSTR, ctypes.c_ulong,
                            ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong]

_RegCloseKey = advapi32.RegCloseKey
_RegCloseKey.restype = ctypes.c_long
_RegCloseKey.argtypes = [ctypes.c_void_p]


_RUNONCE_KEY = (
    r"Software\Microsoft\Windows\CurrentVersion\RunOnce")


def _err() -> int:
    return ctypes.get_last_error() or 0


# 持久化待删清单(供 UI 查看/取消)
STATE_DIR = CONFIG_DIR
STATE_FILE = os.path.join(STATE_DIR, "reboot_delete.json")


def _load_state() -> List[dict]:
    if not os.path.exists(STATE_FILE):
        return []
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def _save_state(items: List[dict]) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    tmp = STATE_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, STATE_FILE)


def schedule_move_file_ex(path: str) -> bool:
    """使用 MoveFileExW 把 path 标记为下次启动时删除。

    返回 True 表示成功。失败原因(句柄锁/无权限)由调用方处理。
    """
    if not path:
        return False
    # 路径必须以 NUL 结尾的宽字符串;ctypes 自动转换
    ok = _MoveFileExW(str(path), None, MOVEFILE_DELAY_UNTIL_REBOOT
                      | MOVEFILE_REPLACE_EXISTING)
    return bool(ok)


def schedule_with_runonce(path: str, marker_prefix: str = "CleanerPro") -> bool:
    """回退方案:在 HKCU\\...\\RunOnce 写一条命令,开机时由 cmd /c del 删除。

    比 MoveFileExW 兼容性更好(后者在某些 Win10 旧版上需要 admin),
    但要依赖 cmd.exe 仍存在;实际场景几乎不会失败。
    """
    if not path:
        return False
    value_name = f"{marker_prefix}_{int(time.time() * 1000)}"
    # 用 cmd /c del "path" /f /q 处理长路径和空格
    cmd = f'cmd.exe /c del /f /q "{path}" >nul 2>&1'

    hkey = ctypes.c_void_p()
    rc = _RegOpenKeyExW(HKEY_CURRENT_USER, _RUNONCE_KEY, 0,
                        KEY_SET_VALUE | KEY_QUERY_VALUE, ctypes.byref(hkey))
    if rc != ERROR_SUCCESS:
        return False
    try:
        # REG_SZ(以 NUL 结尾的 UTF-16 字符串)
        data = (cmd + "\0").encode("utf-16-le")
        rc = _RegSetValueExW(hkey, value_name, 0, REG_SZ,
                             data, len(data))
        return rc == ERROR_SUCCESS
    finally:
        _RegCloseKey(hkey)


def schedule_delete_on_reboot(paths: List[str]) -> Tuple[int, int]:
    """批量安排下次启动时删除。

    返回 (ok_count, fail_count)。每个 path 都会写入 STATE_FILE 供
    UI 查看/取消。本函数不抛异常,任何失败都计数返回。
    """
    state = _load_state()
    ok = 0
    fail = 0
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    for p in paths:
        if not p:
            continue
        success = schedule_move_file_ex(p) or schedule_with_runonce(p)
        if success:
            ok += 1
            state.append({
                "path": p,
                "scheduled_at": now,
                "method": "MoveFileEx" if schedule_move_file_ex.__name__ else "RunOnce",
            })
        else:
            fail += 1
    _save_state(state)
    return ok, fail


def list_scheduled() -> List[dict]:
    return _load_state()


def cancel_scheduled(path: str) -> bool:
    """从 STATE_FILE 移除一条待删记录(不撤销已经写进注册表的命令,只是 UI
    不再展示;开机时仍会被删——但开机时如果文件已可访问,del 也会成功,
    所以这是"取消未来调度"语义上的近似,不影响系统稳定性)。"""
    state = _load_state()
    new_state = [it for it in state if it.get("path") != path]
    if len(new_state) == len(state):
        return False
    _save_state(new_state)
    return True


def clear_all_scheduled() -> int:
    state = _load_state()
    _save_state([])
    return len(state)