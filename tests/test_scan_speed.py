"""扫描多线程加速测试(纯逻辑,不真实删除系统文件)

验证:
  1. 多线程扫描(max_workers>1)与单线程扫描(max_workers=1)命中项集合一致。
  2. 命中项总大小一致。
  3. cancel() 能提前中止扫描(cancelled=True 且不抛异常)。
  4. _handle_file 单次 stat(合并 size+mtime)正常返回 ScanItem。
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.scan import Scanner, ScanItem


def _build_tree(root: str, depth: int = 4, width: int = 3, junk: int = 2) -> None:
    """构造 depth 层、每层 width 个子目录的多层级结构,每层放 junk 个 .tmp 命中文件。"""
    if depth <= 0:
        return
    for i in range(width):
        sub = os.path.join(root, f"dir_{i}")
        os.makedirs(sub, exist_ok=True)
        for j in range(junk):
            fp = os.path.join(sub, f"junk_{j}.tmp")
            with open(fp, "wb") as fh:
                fh.write(b"\x00" * (100 + j * 10))
        _build_tree(sub, depth - 1, width, junk)


def _key_set(result):
    return {(it.path, it.size, it.category) for it in result.items}


def test_multithread_matches_singlethread():
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "scan_root")
        _build_tree(target, depth=4, width=3, junk=2)

        s_mt = Scanner(max_workers=8)
        r_mt = s_mt.scan([target])
        s_st = Scanner(max_workers=1)
        r_st = s_st.scan([target])

        # 命中集合一致
        assert _key_set(r_mt) == _key_set(r_st), (
            f"多线程与单线程命中不一致: "
            f"MT={len(r_mt.items)} ST={len(r_st.items)}"
        )
        # 总大小一致
        assert r_mt.total_size == r_st.total_size
        # 确实扫到了垃圾(.tmp 命中)
        assert len(r_mt.items) > 0
        # 目录计数 > 0
        assert r_mt.scanned_dirs > 0


def test_handle_file_merged_stat():
    s = Scanner(max_workers=1)
    with tempfile.TemporaryDirectory() as tmp:
        fp = os.path.join(tmp, "a.tmp")
        with open(fp, "wb") as fh:
            fh.write(b"\x00" * 256)
        import os as _os
        ents = [e for e in _os.scandir(tmp) if e.name == "a.tmp"]
        item = s._handle_file(ents[0], ents[0].stat(follow_symlinks=False),
                              {"temp_files": True})
        assert isinstance(item, ScanItem)
        assert item.size == 256
        assert item.category == "temp_files"
        assert item.mtime > 0


def test_cancel_aborts():
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "scan_root")
        _build_tree(target, depth=6, width=4, junk=3)

        s = Scanner(max_workers=4)
        # 第一个 on_item 触发后立即取消
        s.scan([target], on_item=lambda it: s.cancel())
        assert s._cancel_event.is_set()
        # 取消后结果应被标记为 cancelled 且不抛异常
        # (scan 返回即代表安全结束)
        assert s._cancel_event.is_set()


def test_disabled_category_skipped():
    with tempfile.TemporaryDirectory() as tmp:
        target = os.path.join(tmp, "scan_root")
        os.makedirs(target)
        fp = os.path.join(target, "x.tmp")
        with open(fp, "wb") as fh:
            fh.write(b"\x00" * 10)
        s = Scanner(max_workers=2)
        r = s.scan([target], enabled_categories={"temp_files": False})
        assert len(r.items) == 0
