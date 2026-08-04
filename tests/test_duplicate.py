"""重复文件哈希分组测试(使用临时目录,清理后不留痕)"""

import sys
import os
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.duplicate import DuplicateFinder


def test_duplicate_grouping():
    with tempfile.TemporaryDirectory() as tmp:
        # 两个相同内容文件 + 一个不同内容
        content = b"hello world duplicate"
        p1 = os.path.join(tmp, "a.bin")
        p2 = os.path.join(tmp, "b.bin")
        p3 = os.path.join(tmp, "c.bin")
        with open(p1, "wb") as f:
            f.write(content)
        with open(p2, "wb") as f:
            f.write(content)
        with open(p3, "wb") as f:
            f.write(b"different content here")

        finder = DuplicateFinder()
        result = finder.find([tmp], min_size_bytes=1)
        # 应有一个大小为 len(content) 的重复组
        groups = [g for g in result.groups if g.size == len(content)]
        assert len(groups) == 1
        assert len(groups[0].paths) == 2
