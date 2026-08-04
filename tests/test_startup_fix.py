"""启动项管理修复测试(纯逻辑,不访问真实系统注册表)

验证:
  1. 枚举能识别 .disabled 后缀项并标记 enabled=False,且不重复显示原始名。
  2. 禁用/启用对启动文件夹项真实重命名(.disabled 加/去)。
  3. 禁用/启用对注册表项返回 bool(用 mock winreg)。
  4. disable_all/enable_all 批量计数正确。
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import core.startup as startup_mod
from core.startup import StartupManager, StartupItem, StartupList


def _make_startup_folder(tmp_path):
    folder = (tmp_path / "Microsoft" / "Windows" /
              "Start Menu" / "Programs" / "Startup")
    folder.mkdir(parents=True)
    return folder


def test_startup_folder_recognizes_disabled(monkeypatch, tmp_path):
    # 隔离注册表分支,仅测启动文件夹
    monkeypatch.setattr(startup_mod, "winreg", None)
    folder = _make_startup_folder(tmp_path)
    (folder / "EnabledApp.lnk").write_text("x")
    (folder / "DisabledApp.lnk.disabled").write_text("x")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("ALLUSERSPROFILE", str(tmp_path / "programdata"))

    m = StartupManager()
    res = m.list_items()
    states = {it.name: it.enabled for it in res.items}
    assert states.get("EnabledApp.lnk") is True
    assert states.get("DisabledApp.lnk") is False
    # 不应出现 "DisabledApp.lnk.disabled" 这条重复
    assert "DisabledApp.lnk.disabled" not in states


def test_startup_folder_disable_enable_rename(monkeypatch, tmp_path):
    monkeypatch.setattr(startup_mod, "winreg", None)
    folder = _make_startup_folder(tmp_path)
    (folder / "EnabledApp.lnk").write_text("x")
    (folder / "DisabledApp.lnk.disabled").write_text("x")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("ALLUSERSPROFILE", str(tmp_path / "programdata"))

    m = StartupManager()
    res = m.list_items()
    enabled = next(it for it in res.items if it.name == "EnabledApp.lnk")
    disabled = next(it for it in res.items if it.name == "DisabledApp.lnk")

    assert m.disable(enabled) is True
    assert (folder / "EnabledApp.lnk.disabled").exists()
    assert not (folder / "EnabledApp.lnk").exists()

    assert m.enable(disabled) is True
    assert (folder / "DisabledApp.lnk").exists()
    assert not (folder / "DisabledApp.lnk.disabled").exists()


def test_startup_registry_disable_returns_bool(monkeypatch):
    # 用 mock winreg 验证 disable/enable 返回 bool
    class Key:
        def __init__(self):
            self.values = {}
        def SetValueEx(self, name, *args):
            self.values[name] = args[-1] if args else True
        def DeleteValue(self, name):
            self.values.pop(name, None)
        def CloseKey(self):
            pass
    class FakeWinreg:
        HKEY_LOCAL_MACHINE = 0x80000002
        HKEY_CURRENT_USER = 0x80000001
        KEY_SET_VALUE = 0x2
        REG_SZ = 1
        def OpenKey(self, hkey, sub, *a):
            return Key()
        def CloseKey(self, k):
            pass
        # 模块级调用 winreg.SetValueEx / winreg.DeleteValue 转发给 Key 实例
        def SetValueEx(self, key, name, *args):
            key.SetValueEx(name, *args)
        def DeleteValue(self, key, name):
            key.DeleteValue(name)
    fake = FakeWinreg()
    monkeypatch.setattr(startup_mod, "winreg", fake)

    m = StartupManager()
    it = StartupItem(name="Foo", command=r"C:\foo.exe",
                     source="registry", enabled=True,
                     detail="HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Run")
    assert m.disable(it) is True
    # 再次 disable 应返回 bool(逻辑兼容)
    assert isinstance(m.disable(it), bool)


def test_disable_all_enable_all_count(monkeypatch, tmp_path):
    monkeypatch.setattr(startup_mod, "winreg", None)
    folder = _make_startup_folder(tmp_path)
    for n in ("a.lnk", "b.lnk"):
        (folder / n).write_text("x")
    # 隔离两个启动文件夹环境变量,避免混入真实系统目录(如 desktop.ini)
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("ALLUSERSPROFILE", str(tmp_path / "programdata"))

    m = StartupManager()
    res = m.list_items()
    items = [it for it in res.items if it.source == "startup_folder"]
    assert len(items) == 2  # 仅临时目录下的两项
    ok, fail = m.disable_all(items)
    assert ok == len(items) and fail == 0
    for n in ("a.lnk.disabled", "b.lnk.disabled"):
        assert (folder / n).exists()
    # 重新枚举后启用
    res2 = m.list_items()
    disabled_items = [it for it in res2.items if not it.enabled]
    ok2, fail2 = m.enable_all(disabled_items)
    assert ok2 == len(disabled_items) and fail2 == 0
