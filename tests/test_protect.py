"""保护规则匹配测试(不触发真实删除)"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.protect import ProtectRules


def test_system_dir_protected():
    rules = ProtectRules()
    assert rules.is_protected(r"C:\Windows\System32\foo.dll") is True
    assert rules.is_protected(r"C:\Program Files\App\app.exe") is True


def test_user_ext_excluded():
    rules = ProtectRules()
    assert rules.is_protected(r"C:\Users\me\docs\report.pdf") is True


def test_normal_file_not_protected():
    # .tmp 在默认 user_excludes.exts 中,故 Temp 下 .tmp 被排除规则保护
    # 这里验证一个不在排除扩展名/保护目录中的普通文件不被保护
    rules = ProtectRules()
    assert rules.is_protected(r"C:\Users\me\Downloads\archive.zip") is False


def test_user_exclude_added():
    rules = ProtectRules()
    rules.add_user_exclude(ext=".xyz")
    assert rules.is_protected(r"C:\data\a.xyz") is True
