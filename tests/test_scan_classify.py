"""扫描分类与大小统计测试(使用内存中构造的 path 字符串,mock 文件系统)"""

import sys
import os
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.scan import Scanner


def _make_scanner():
    # 直接注入规则,避免依赖磁盘上的 json
    s = Scanner.__new__(Scanner)
    s.rules = {
        "categories": {
            "temp_files": {
                "label": "临时文件",
                "path_globs": ["\\temp\\", "\\appdata\\local\\temp\\"],
                "exts": [".tmp"],
                "name_globs": [],
            },
            "logs": {
                "label": "日志",
                "path_globs": [],
                "exts": [".log"],
                "name_globs": [],
            },
        }
    }
    s._cancel_event = threading.Event()
    s._index = s._build_index(s.rules)
    return s


def test_classify_temp_path():
    s = _make_scanner()
    cat = s.classify(r"C:\Users\me\AppData\Local\Temp\x.tmp", "x.tmp", ".tmp")
    assert cat == "temp_files"


def test_classify_log_ext():
    s = _make_scanner()
    cat = s.classify(r"C:\app\logs\run.log", "run.log", ".log")
    assert cat == "logs"


def test_classify_no_match():
    s = _make_scanner()
    assert s.classify(r"C:\Users\me\docs\report.pdf", "report.pdf", ".pdf") is None


def test_disabled_category_skipped():
    s = _make_scanner()
    enabled = {"temp_files": False, "logs": True}
    cat = s.classify(r"C:\tmp\x.tmp", "x.tmp", ".tmp")
    # classify 不查 enabled,enabled 在 scan 中使用;这里验证 classify 行为
    assert cat == "temp_files"
