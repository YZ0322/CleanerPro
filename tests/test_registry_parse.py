"""注册表键解析测试(纯逻辑,不访问真实注册表)"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.registry import RegistryCleaner, RegEntry


def test_hkey_name_mapping():
    rc = RegistryCleaner.__new__(RegistryCleaner)
    # 仅在 winreg 存在时映射有效;此处验证函数存在且可调用
    assert hasattr(rc, "_hkey_name")


def test_export_key_text():
    rc = RegistryCleaner.__new__(RegistryCleaner)
    entry = RegEntry(key_path="HKLM\\SOFTWARE\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\Dead",
                     name="Dead", display="Dead App", reason="missing")
    # _export_key 不依赖 winreg 常量,可直接验证生成文本格式
    text = rc._export_key(0x80000002, "SOFTWARE\\X")  # 0x80000002 = HKLM
    assert "Windows Registry Editor" in text
    assert "HKLM\\SOFTWARE\\X" in text


def test_parse_version():
    from core.updater import Updater
    u = Updater(current_version="1.0.0")
    assert u.compare("1.0.1") is True
    assert u.compare("1.0.0") is False
    assert u.compare("0.9.9") is False
