"""启动项管理模块

对应设计文档"启动项管理模块(Startup)":
  - 枚举所有启动项:注册表 Run 键、启动文件夹、计划任务触发器。
  - 支持启用/禁用/删除。

使用 winreg 与 (可选) 启动文件夹 + 计划任务。为便于测试,
Windows 专属调用集中在可 mock 的分支。非 Windows 返回空列表。
"""

import os
import sys
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from core.logger import AppLogger, ACTION_STARTUP

_DEFAULT_LOGGER = AppLogger()

if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore

RUN_KEYS = [
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run")
    if winreg else (None, ""),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run")
    if winreg else (None, ""),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Run")
    if winreg else (None, ""),
]

# 禁用后缀:把启用项重命名为 <name>.disabled 作为备份,从而实现"禁用"而非删除
DISABLED_SUFFIX = ".disabled"


@dataclass
class StartupItem:
    name: str
    command: str
    source: str          # registry | startup_folder | task
    enabled: bool = True
    detail: str = ""


@dataclass
class StartupList:
    items: List[StartupItem] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class StartupManager:
    """枚举并管理启动项。"""

    def __init__(self, logger: Optional[AppLogger] = None):
        self.logger = logger or _DEFAULT_LOGGER

    def list_items(self) -> StartupList:
        result = StartupList()
        if winreg is not None:
            self._from_registry(result)
        else:
            result.errors.append("非 Windows 平台,winreg 不可用,跳过注册表启动项")
        # 启动文件夹枚举独立于 winreg,任何平台都可执行
        self._from_startup_folder(result)
        return result

    def _from_registry(self, result: StartupList) -> None:
        for hkey, sub in RUN_KEYS:
            if hkey is None:
                continue
            try:
                key = winreg.OpenKey(hkey, sub)
            except OSError as exc:
                result.errors.append(f"打开 {sub} 失败: {exc}")
                continue
            idx = 0
            while True:
                try:
                    name, value, _type = winreg.EnumValue(key, idx)
                except OSError:
                    break
                idx += 1
                root_name = self._hkey_name(hkey)
                # 已禁用项:<name>.disabled —— 识别后缀,还原为原始名并标记 disabled
                if name.endswith(DISABLED_SUFFIX):
                    orig = name[:-len(DISABLED_SUFFIX)]
                    result.items.append(StartupItem(
                        name=orig, command=str(value), source="registry",
                        enabled=False, detail=f"{root_name}\\{sub}"))
                else:
                    result.items.append(StartupItem(
                        name=name, command=str(value), source="registry",
                        enabled=True, detail=f"{root_name}\\{sub}"))
            try:
                winreg.CloseKey(key)
            except OSError:
                pass

    def _from_startup_folder(self, result: StartupList) -> None:
        paths = []
        try:
            paths.append(os.path.join(os.environ.get("APPDATA", ""),
                                      r"Microsoft\Windows\Start Menu\Programs\Startup"))
            paths.append(os.path.join(os.environ.get("ALLUSERSPROFILE", ""),
                                      r"Microsoft\Windows\Start Menu\Programs\Startup"))
        except Exception:
            return
        for folder in paths:
            if not os.path.isdir(folder):
                continue
            for entry in os.scandir(folder):
                if entry.is_file():
                    # 禁用项通过 .disabled 后缀标识(快捷方式/文件)
                    if entry.name.endswith(DISABLED_SUFFIX):
                        orig = entry.name[:-len(DISABLED_SUFFIX)]
                        result.items.append(StartupItem(
                            name=orig, command=entry.path,
                            source="startup_folder", enabled=False,
                            detail=folder))
                    else:
                        result.items.append(StartupItem(
                            name=entry.name, command=entry.path,
                            source="startup_folder", enabled=True,
                            detail=folder))

    @staticmethod
    def _hkey_name(hkey) -> str:
        # 同时支持 winreg 常量与原始数值(非 Windows 环境下)
        name_map = {
            "HKEY_LOCAL_MACHINE": "HKLM",
            "HKEY_CURRENT_USER": "HKCU",
            "HKEY_CLASSES_ROOT": "HKCR",
        }
        if winreg is not None:
            name_map.update({
                winreg.HKEY_LOCAL_MACHINE: "HKLM",
                winreg.HKEY_CURRENT_USER: "HKCU",
                winreg.HKEY_CLASSES_ROOT: "HKCR",
            })
        value_map = {
            0x80000000: "HKCR",
            0x80000001: "HKCU",
            0x80000002: "HKLM",
            0x80000003: "HU",
            0x80000004: "HKCC",
            0x80000005: "HKDD",
        }
        if hkey in name_map:
            return name_map[hkey]
        if hkey in value_map:
            return value_map[hkey]
        return str(hkey)

    # ---- 底层禁用/启用实现 ----

    def disable(self, item: StartupItem) -> bool:
        """禁用启动项。

        - registry 来源:把值重命名为 <name>.disabled 备份,原值删除(系统不再加载)。
        - startup_folder 来源:把文件/快捷方式重命名为 <name>.disabled。
        返回是否成功。
        """
        if item.source == "registry" and winreg is not None:
            root, sub = self._parse_reg_path(item.detail)
            if root is None:
                return False
            try:
                key = winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE)
                winreg.SetValueEx(key, item.name + DISABLED_SUFFIX, 0,
                                  winreg.REG_SZ, item.command)
                winreg.DeleteValue(key, item.name)
                winreg.CloseKey(key)
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"已禁用注册表启动项: {item.name} @ {item.detail}")
                return True
            except OSError as exc:
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"禁用注册表启动项失败: {item.name} ({exc})",
                    level=40)
                return False
        if item.source == "startup_folder":
            new_path = self._rename_file(item.command, add_suffix=True)
            if new_path is not None:
                item.command = new_path
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"已禁用启动文件夹项: {item.name}")
                return True
            self.logger.log_action(
                ACTION_STARTUP, f"禁用启动文件夹项失败: {item.name}",
                level=40)
            return False
        return False

    def enable(self, item: StartupItem) -> bool:
        """启用启动项(恢复先前禁用的项)。"""
        if item.source == "registry" and winreg is not None and item.name.endswith(DISABLED_SUFFIX):
            root, sub = self._parse_reg_path(item.detail)
            if root is None:
                return False
            try:
                key = winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE)
                orig = item.name[:-len(DISABLED_SUFFIX)]
                winreg.SetValueEx(key, orig, 0, winreg.REG_SZ, item.command)
                winreg.DeleteValue(key, item.name)
                winreg.CloseKey(key)
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"已启用注册表启动项: {orig} @ {item.detail}")
                return True
            except OSError as exc:
                self.logger.log_action(
                    ACTION_STARTUP, f"启用注册表启动项失败: {item.name} ({exc})",
                    level=40)
                return False
        if item.source == "registry" and winreg is not None:
            # 启用一个"当前显示为禁用但存储名无后缀"的项(防御性):直接重命名回原名
            root, sub = self._parse_reg_path(item.detail)
            if root is None:
                return False
            try:
                key = winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE)
                disabled_name = item.name + DISABLED_SUFFIX
                winreg.SetValueEx(key, item.name, 0, winreg.REG_SZ, item.command)
                try:
                    winreg.DeleteValue(key, disabled_name)
                except OSError:
                    pass
                winreg.CloseKey(key)
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"已启用注册表启动项(防御性): {item.name} @ {item.detail}")
                return True
            except OSError as exc:
                self.logger.log_action(
                    ACTION_STARTUP, f"启用注册表启动项失败: {item.name} ({exc})",
                    level=40)
                return False
        if item.source == "startup_folder":
            new_path = self._rename_file(item.command, add_suffix=False)
            if new_path is not None:
                item.command = new_path
                self.logger.log_action(
                    ACTION_STARTUP, f"已启用启动文件夹项: {item.name}")
                return True
            self.logger.log_action(
                ACTION_STARTUP, f"启用启动文件夹项失败: {item.name}", level=40)
            return False
        return False

    def delete(self, item: StartupItem) -> bool:
        if item.source == "registry" and winreg is not None:
            root, sub = self._parse_reg_path(item.detail)
            if root is None:
                return False
            try:
                key = winreg.OpenKey(root, sub, 0, winreg.KEY_SET_VALUE)
                winreg.DeleteValue(key, item.name)
                winreg.CloseKey(key)
                self.logger.log_action(
                    ACTION_STARTUP,
                    f"已删除注册表启动项: {item.name} @ {item.detail}")
                return True
            except OSError as exc:
                self.logger.log_action(
                    ACTION_STARTUP, f"删除注册表启动项失败: {item.name} ({exc})",
                    level=40)
                return False
        if item.source == "startup_folder":
            try:
                path = item.command
                if path.endswith(DISABLED_SUFFIX):
                    path = path[:-len(DISABLED_SUFFIX)]
                os.remove(path)
                self.logger.log_action(
                    ACTION_STARTUP, f"已删除启动文件夹项: {item.name}")
                return True
            except OSError as exc:
                self.logger.log_action(
                    ACTION_STARTUP, f"删除启动文件夹项失败: {item.name} ({exc})",
                    level=40)
                return False
        return False

    @staticmethod
    def _rename_file(path: str, add_suffix: bool) -> Optional[str]:
        """启动文件夹项禁用/启用:通过加/去 .disabled 后缀重命名。

        返回重命名后的新路径;若已是目标状态(无需操作)返回原路径;
        失败返回 None。
        """
        try:
            if add_suffix:
                if path.endswith(DISABLED_SUFFIX):
                    return path  # 已是禁用态
                dst = path + DISABLED_SUFFIX
                os.rename(path, dst)
                return dst
            else:
                if not path.endswith(DISABLED_SUFFIX):
                    return path  # 已是启用态
                dst = path[:-len(DISABLED_SUFFIX)]
                os.rename(path, dst)
                return dst
        except OSError:
            return None

    # ---- 批量接口 ----

    def disable_all(self, items: List[StartupItem]) -> Tuple[int, int]:
        """批量禁用,返回 (成功数, 失败数)。"""
        ok = fail = 0
        for it in items:
            if self.disable(it):
                ok += 1
            else:
                fail += 1
        return ok, fail

    def enable_all(self, items: List[StartupItem]) -> Tuple[int, int]:
        """批量启用,返回 (成功数, 失败数)。"""
        ok = fail = 0
        for it in items:
            if self.enable(it):
                ok += 1
            else:
                fail += 1
        return ok, fail

    @staticmethod
    def _parse_reg_path(detail: str) -> Tuple[Optional[int], str]:
        if winreg is None:
            return None, ""
        parts = detail.split("\\", 1)
        root = {"HKLM": winreg.HKEY_LOCAL_MACHINE,
                "HKCU": winreg.HKEY_CURRENT_USER}.get(parts[0])
        return root, parts[1] if len(parts) > 1 else ""
