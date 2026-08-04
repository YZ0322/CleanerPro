"""日志持久化存储(SQLite)

对应设计文档"维护与日志策略"的持久化部分:
  - 所有运行事件(扫描、清理、启动项、注册表、错误、更新)按
    时间戳 + 级别 + 模块 + 操作类型 写入 SQLite,重启后可检索历史。
  - 提供按日期 / 级别 / 操作类型 的查询与按保留天数清理。
  - 写入采用连接级提交,调用方可在批量事件后手动 commit 以提速。

表结构 logs(id INTEGER PK, ts TEXT, level TEXT, module TEXT,
           action TEXT, message TEXT);
ts 使用 ISO 字符串(YYYY-MM-DD HH:MM:SS),便于字符串范围查询。
"""

import os
import sqlite3
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from core.app_paths import LOGS_DIR


DEFAULT_DB_PATH = os.path.join(LOGS_DIR, "cleaner.db")


class LogStore:
    """SQLite 日志存储封装。线程安全:每次操作使用独立连接。"""

    def __init__(self, db_path: str = DEFAULT_DB_PATH):
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path), exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path)
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        conn = self._connect()
        try:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS logs (
                    id      INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts      TEXT NOT NULL,
                    level   TEXT NOT NULL,
                    module  TEXT DEFAULT '',
                    action  TEXT DEFAULT '',
                    message TEXT DEFAULT ''
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_logs_ts ON logs(ts)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_logs_level ON logs(level)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_logs_action ON logs(action)"
            )
            conn.commit()
        finally:
            conn.close()

    # ---- 写入 ----

    def add(self, level: str, message: str, module: str = "",
            action: str = "", ts: Optional[str] = None) -> None:
        """写入单条日志。ts 缺省取当前时间。"""
        if ts is None:
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn = self._connect()
        try:
            conn.execute(
                "INSERT INTO logs(ts, level, module, action, message) "
                "VALUES (?, ?, ?, ?, ?)",
                (ts, level, module, action, message),
            )
            conn.commit()
        finally:
            conn.close()

    def add_many(self, rows: List[Tuple[str, str, str, str, str]]) -> None:
        """批量写入 [(ts, level, module, action, message), ...],单次提交。"""
        if not rows:
            return
        conn = self._connect()
        try:
            conn.executemany(
                "INSERT INTO logs(ts, level, module, action, message) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )
            conn.commit()
        finally:
            conn.close()

    # ---- 查询 ----

    def query(self, date: Optional[str] = None, level: Optional[str] = None,
              action: Optional[str] = None, module: Optional[str] = None,
              limit: int = 500, offset: int = 0) -> List[dict]:
        """按条件查询历史日志。date 形如 'YYYY-MM-DD'。返回字典列表。"""
        sql = "SELECT id, ts, level, module, action, message FROM logs WHERE 1=1"
        params: List = []
        if date:
            sql += " AND ts >= ? AND ts < ?"
            params.append(f"{date} 00:00:00")
            params.append(f"{date} 23:59:59")
        if level:
            sql += " AND level = ?"
            params.append(level)
        if action:
            sql += " AND action = ?"
            params.append(action)
        if module:
            sql += " AND module = ?"
            params.append(module)
        sql += " ORDER BY id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        conn = self._connect()
        try:
            cur = conn.execute(sql, params)
            cols = ("id", "ts", "level", "module", "action", "message")
            return [dict(zip(cols, row)) for row in cur.fetchall()]
        finally:
            conn.close()

    def distinct_actions(self) -> List[str]:
        """返回所有出现过的操作类型(去重),供 UI 下拉。"""
        conn = self._connect()
        try:
            cur = conn.execute(
                "SELECT DISTINCT action FROM logs WHERE action <> '' "
                "ORDER BY action"
            )
            return [r[0] for r in cur.fetchall()]
        finally:
            conn.close()

    def count(self) -> int:
        conn = self._connect()
        try:
            return conn.execute("SELECT COUNT(*) FROM logs").fetchone()[0]
        finally:
            conn.close()

    # ---- 清理 ----

    def purge(self, days: int = 30) -> int:
        """删除 days 天之前的日志,返回删除条数。"""
        cutoff = (datetime.now() - timedelta(days=days)).strftime(
            "%Y-%m-%d %H:%M:%S"
        )
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM logs WHERE ts < ?", (cutoff,))
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()

    def clear_all(self) -> int:
        """清空全部日志(谨慎使用)。"""
        conn = self._connect()
        try:
            cur = conn.execute("DELETE FROM logs")
            conn.commit()
            return cur.rowcount
        finally:
            conn.close()
