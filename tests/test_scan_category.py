"""扫描结果按分类聚合(by_category / category_counts / category_sizes)测试"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.scan import Scanner, ScanResult, ScanItem


def _make_result():
    r = ScanResult()
    r.add(ScanItem(path=r"C:\a.tmp", size=100, category="temp_files",
                   category_label="临时文件", mtime=0.0))
    r.add(ScanItem(path=r"C:\b.tmp", size=300, category="temp_files",
                   category_label="临时文件", mtime=0.0))
    r.add(ScanItem(path=r"C:\c.log", size=50, category="logs",
                   category_label="日志", mtime=0.0))
    return r


def test_by_category_groups_items():
    r = _make_result()
    assert set(r.by_category.keys()) == {"temp_files", "logs"}
    assert len(r.by_category["temp_files"]) == 2
    assert len(r.by_category["logs"]) == 1


def test_category_counts():
    r = _make_result()
    assert r.category_counts == {"temp_files": 2, "logs": 1}


def test_category_sizes():
    r = _make_result()
    assert r.category_sizes["temp_files"] == 400
    assert r.category_sizes["logs"] == 50
    assert r.total_size == 450


def test_scan_returns_by_category(tmp_path, monkeypatch):
    """用合成规则 + 真实目录扫描,验证 scan() 填充 by_category。"""
    import json
    rules = {
        "categories": {
            "temp_files": {
                "label": "临时文件",
                "path_globs": ["\\custom_temp\\"],
                "exts": [],
                "name_globs": [],
            }
        }
    }
    rules_path = tmp_path / "rules.json"
    rules_path.write_text(json.dumps(rules), encoding="utf-8")

    # 构造扫描目录
    target = tmp_path / "custom_temp"
    target.mkdir()
    (target / "x.tmp").write_bytes(b"x" * 10)
    (target / "y.tmp").write_bytes(b"y" * 20)

    s = Scanner(rules_path=str(rules_path))
    result = s.scan([str(target)])
    assert "temp_files" in result.by_category
    assert len(result.by_category["temp_files"]) == 2
    assert result.category_sizes["temp_files"] == 30
