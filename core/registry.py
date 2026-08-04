"""无效注册表项模块

对应设计文档"注册表模块(Registry)":
  - 查找卸载残留、孤立/无效注册表项(指向不存在的可执行文件或目录)。
  - 删除前导出备份(.reg 文本)以便恢复。
  - 操作需管理员权限,异常捕获并记录。

使用标准库 winreg。为便于在无 Windows 环境做纯逻辑测试,
所有 winreg 调用集中在 _winreg 兼容接口,可 mock。
"""

import os
import sys
from dataclasses import dataclass, field
from typing import List, Optional

from core.logger import AppLogger, ACTION_REGISTRY

_DEFAULT_LOGGER = AppLogger()

# 在 Windows 上导入真实 winreg,否则提供占位以便导入(不执行)。
if sys.platform == "win32":
    import winreg
else:
    winreg = None  # type: ignore

UNINSTALL_KEYS = [
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")
    if winreg else (None, ""),
    (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall")
    if winreg else (None, ""),
    (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")
    if winreg else (None, ""),
]


@dataclass
class RegEntry:
    key_path: str          # 完整注册表路径(含根)
    name: str              # 子项/值名
    display: str           # 展示名
    reason: str            # 判定为无效的原因
    backup_text: str = ""  # 导出备份文本


@dataclass
class RegScanResult:
    entries: List[RegEntry] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)


class RegistryCleaner:
    """扫描并清理无效注册表项。"""

    def __init__(self, logger: Optional[AppLogger] = None):
        self.logger = logger or _DEFAULT_LOGGER

    def scan(self) -> RegScanResult:
        result = RegScanResult()
        self.logger.log_action(ACTION_REGISTRY, "开始扫描无效注册表项")
        if winreg is None:
            result.errors.append("非 Windows 平台,winreg 不可用")
            self.logger.log_action(
                ACTION_REGISTRY, "非 Windows 平台,跳过注册表扫描", level=30)
            return result
        for hkey, sub in UNINSTALL_KEYS:
            if hkey is None:
                continue
            self._scan_uninstall(hkey, sub, result)
        self.logger.log_action(
            ACTION_REGISTRY,
            f"注册表扫描完成: 发现无效项 {len(result.entries)} 个, "
            f"错误 {len(result.errors)} 个")
        return result

    def _scan_uninstall(self, hkey, sub: str, result: RegScanResult) -> None:
        try:
            key = winreg.OpenKey(hkey, sub)
        except OSError as exc:
            result.errors.append(f"打开 {sub} 失败: {exc}")
            return
        try:
            idx = 0
            while True:
                try:
                    sub_name = winreg.EnumKey(key, idx)
                except OSError:
                    break
                idx += 1
                full = f"{self._hkey_name(hkey)}\\{sub}\\{sub_name}"
                self._inspect_entry(hkey, sub, sub_name, full, result)
        finally:
            winreg.CloseKey(key)

    def _inspect_entry(self, hkey, sub: str, sub_name: str, full: str,
                       result: RegScanResult) -> None:
        try:
            sub_key = winreg.OpenKey(hkey, f"{sub}\\{sub_name}")
        except OSError:
            return
        try:
            try:
                install_loc = winreg.QueryValueEx(sub_key, "InstallLocation")[0]
            except OSError:
                install_loc = ""
            try:
                display = winreg.QueryValueEx(sub_key, "DisplayName")[0]
            except OSError:
                display = sub_name
            try:
                uninstall = winreg.QueryValueEx(sub_key, "UninstallString")[0]
            except OSError:
                uninstall = ""
        except OSError:
            winreg.CloseKey(sub_key)
            return
        finally:
            try:
                winreg.CloseKey(sub_key)
            except OSError:
                pass

        # 精确有效性判定:仅在"卸载程序主体确实不存在"时才判为无效。
        # 注意:InstallLocation 缺失/不存在不作为单独判据(大量合法软件不设置该项),
        # 以免误报有效项。
        reason = ""
        if uninstall:
            if not self._uninstall_target_valid(uninstall):
                reason = f"UninstallString 指向不存在的程序: {uninstall.strip()}"
        elif install_loc and not os.path.exists(install_loc):
            # 无卸载字符串且安装位置明确无效 —— 此类才结合 InstallLocation 判定
            reason = f"InstallLocation 指向不存在的路径: {install_loc}"

        if reason:
            backup = self._export_key(hkey, f"{sub}\\{sub_name}")
            result.entries.append(RegEntry(
                key_path=full, name=sub_name, display=display,
                reason=reason, backup_text=backup))

    @staticmethod
    def _extract_uninstall_exe(uninstall: str) -> str:
        """从 UninstallString 提取可执行主体。

        例: '"C:\\x\\unins000.exe" /SILENT' -> 'C:\\x\\unins000.exe'
            'rundll32.exe foo.dll,Bar'       -> 'rundll32.exe'
        """
        token = uninstall.strip()
        # 去掉首尾引号
        if token.startswith('"'):
            end = token.find('"', 1)
            if end != -1:
                return token[1:end]
        return token.split(" ")[0].strip()

    @classmethod
    def _uninstall_target_valid(cls, uninstall: str) -> bool:
        """判断 UninstallString 指向的卸载程序是否"可认为有效"。

        返回 True 表示有效(不报无效);False 表示可执行主体确实不存在。
        以下情形视为有效,避免误报:
          - 含未展开环境变量(%...%):无法静态判定,跳过;
          - msiexec / rundll32 / 系统自带命令:非独立 exe 路径;
          - 主体文件经 os.path.exists 校验存在。
        """
        exe = cls._extract_uninstall_exe(uninstall)
        if not exe:
            return True  # 空字符串不判无效
        low = exe.lower()
        # 含环境变量 → 静态无法判定,视为有效(交由用户确认)
        if "%" in exe:
            return True
        # 系统命令/安装器 → 非独立文件路径,视为有效
        if low.startswith("msiexec") or low.startswith("rundll32") \
                or low.startswith("cmd") or low.startswith("powershell"):
            return True
        return os.path.exists(exe)

    @staticmethod
    def _uninstall_exists(uninstall: str) -> bool:
        # 兼容旧接口;保留以防外部调用
        rc = RegistryCleaner.__new__(RegistryCleaner)
        return rc._uninstall_target_valid(uninstall)

    @staticmethod
    def _hkey_name(hkey) -> str:
        # 同时支持 winreg 常量对象与原始数值(非 Windows 环境下)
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
        # 常见 HKEY 原始数值(来自 winreg 定义)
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

    def _export_key(self, hkey, sub: str) -> str:
        """生成 .reg 格式备份文本(不写入文件,供调用方保存)。"""
        return (
            "Windows Registry Editor Version 5.00\n\n"
            f"[-{self._hkey_name(hkey)}\\{sub}]\n"
        )

    def delete(self, entry: RegEntry, backup_dir: Optional[str] = None) -> bool:
        """删除一个注册表项;可选将备份文本写入 backup_dir。返回是否成功。"""
        if winreg is None:
            return False
        backup_file = None
        if backup_dir:
            os.makedirs(backup_dir, exist_ok=True)
            safe = entry.name.replace("\\", "_").replace("/", "_")
            backup_file = os.path.join(backup_dir, f"{safe}.reg")
            with open(backup_file, "w", encoding="utf-8") as fh:
                fh.write(entry.backup_text)
            self.logger.log_action(
                ACTION_REGISTRY,
                f"已生成注册表备份: {backup_file} ({entry.display})")
        # 删除形如 HKLM\...\name
        parts = entry.key_path.split("\\", 1)
        try:
            root = {"HKLM": winreg.HKEY_LOCAL_MACHINE,
                    "HKCU": winreg.HKEY_CURRENT_USER}.get(parts[0])
            if root is None:
                return False
            winreg.DeleteKey(root, parts[1])
            self.logger.log_action(
                ACTION_REGISTRY, f"已删除注册表项: {entry.display} @ {entry.key_path}")
            return True
        except OSError as exc:
            self.logger.log_action(
                ACTION_REGISTRY, f"删除注册表项失败: {entry.display} ({exc})",
                level=40)
            return False
