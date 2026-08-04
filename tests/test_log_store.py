"""日志持久化(LogStore + AppLogger)测试"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from core.log_store import LogStore
from core.logger import AppLogger, ACTION_CLEAN, ACTION_SCAN


def _tmp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.remove(path)
    return path


def test_log_store_add_and_query():
    db = _tmp_db()
    try:
        store = LogStore(db)
        store.add("INFO", "扫描开始", module="scan", action=ACTION_SCAN)
        store.add("ERROR", "删除失败", module="clean", action=ACTION_CLEAN)
        rows = store.query()
        assert len(rows) == 2
        # 默认按 id 倒序
        assert rows[0]["level"] == "ERROR"
        assert rows[1]["level"] == "INFO"
    finally:
        os.remove(db)


def test_log_store_query_filter_by_level():
    db = _tmp_db()
    try:
        store = LogStore(db)
        store.add("INFO", "a", action=ACTION_SCAN)
        store.add("ERROR", "b", action=ACTION_CLEAN)
        rows = store.query(level="ERROR")
        assert len(rows) == 1
        assert rows[0]["message"] == "b"
    finally:
        os.remove(db)


def test_log_store_query_filter_by_action():
    db = _tmp_db()
    try:
        store = LogStore(db)
        store.add("INFO", "a", action=ACTION_SCAN)
        store.add("INFO", "b", action=ACTION_CLEAN)
        rows = store.query(action=ACTION_CLEAN)
        assert len(rows) == 1
        assert rows[0]["message"] == "b"
    finally:
        os.remove(db)


def test_log_store_query_filter_by_date():
    db = _tmp_db()
    try:
        store = LogStore(db)
        store.add("INFO", "today", ts="2026-08-03 10:00:00", action=ACTION_SCAN)
        store.add("INFO", "old", ts="2020-01-01 10:00:00", action=ACTION_SCAN)
        rows = store.query(date="2026-08-03")
        assert len(rows) == 1
        assert rows[0]["message"] == "today"
    finally:
        os.remove(db)


def test_log_store_purge():
    db = _tmp_db()
    try:
        store = LogStore(db)
        store.add("INFO", "old", ts="2020-01-01 10:00:00", action=ACTION_SCAN)
        store.add("INFO", "new", ts="2026-08-03 10:00:00", action=ACTION_SCAN)
        deleted = store.purge(days=30)
        assert deleted == 1
        assert store.count() == 1
    finally:
        os.remove(db)


def test_logger_persists_to_sqlite():
    fd, db = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    os.remove(db)
    log_dir = tempfile.mkdtemp()
    try:
        logger = AppLogger(log_dir=log_dir, sanitize=False)
        # 重定向 store 到临时 db
        logger.store = LogStore(db)
        logger.log_action(ACTION_CLEAN, "清理了 3 个文件")
        rows = logger.query_history(action=ACTION_CLEAN)
        assert len(rows) == 1
        assert "清理了 3 个文件" in rows[0]["message"]
        # 会话日志也保留
        assert any("清理了 3 个文件" in s for s in logger.get_session_logs())
    finally:
        os.remove(db)
        import shutil
        shutil.rmtree(log_dir, ignore_errors=True)
