"""新模块的轻量单元测试,确保它们能被正常导入并完成基本流程。"""
import os
import sys
import tempfile
import unittest

# 路径兜底
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))


class TestConfigStore(unittest.TestCase):
    def setUp(self):
        from core.config_store import ConfigStore
        self.tmp = tempfile.mkdtemp()
        self.cfg = ConfigStore(config_dir=self.tmp, filename="cfg.json")

    def test_defaults(self):
        self.assertEqual(self.cfg.get("simulate"), False)
        self.assertIn("exclude_rules", self.cfg.all())

    def test_set_and_get(self):
        self.cfg.set("simulate", True)
        self.assertTrue(self.cfg.get("simulate"))
        # 持久化
        self.cfg2 = type(self.cfg)(config_dir=self.tmp, filename="cfg.json")
        self.assertTrue(self.cfg2.get("simulate"))

    def test_exclude_add_remove(self):
        self.assertTrue(self.cfg.add_exclude("C:\\Foo\\**"))
        self.assertFalse(self.cfg.add_exclude("C:\\Foo\\**"))  # 重复
        self.assertTrue(self.cfg.remove_exclude("C:\\Foo\\**"))
        self.assertFalse(self.cfg.remove_exclude("C:\\Foo\\**"))


class TestProtectGlob(unittest.TestCase):
    def test_glob_match(self):
        from core.protect import ProtectRules
        p = ProtectRules()
        p.set_glob_excludes(["C:\\Users\\me\\Documents\\**", "*.docx"])
        self.assertTrue(p.is_protected("C:\\Users\\me\\Documents\\note.txt"))
        self.assertTrue(p.is_protected("C:\\anywhere\\a.docx"))
        self.assertFalse(p.is_protected("C:\\Windows\\Temp\\a.tmp"))


class TestRebootDeleteImport(unittest.TestCase):
    def test_module_imports(self):
        if os.name != "nt":
            self.skipTest("Windows-only")
        # 不实际调用 ctypes(避免修改用户系统)
        from core.reboot_delete import (schedule_delete_on_reboot,
                                        list_scheduled, cancel_scheduled,
                                        clear_all_scheduled)
        # 只确认函数存在
        self.assertTrue(callable(schedule_delete_on_reboot))
        self.assertTrue(callable(list_scheduled))


if __name__ == "__main__":
    unittest.main()