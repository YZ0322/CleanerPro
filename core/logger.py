"""日志模块

对应设计文档"维护与日志策略":
  - 所有运行事件(启动、扫描、清理、启动项、注册表、错误、更新)按日期分文件记录。
  - 支持 INFO / ERROR / DEBUG / WARNING 级别。
  - 敏感路径脱敏(可选)。
  - 三重输出:
      1) 滚动文本文件(logs/cleaner_YYYY-MM-DD.log)供人工查看;
      2) 内存 session_logs 供 UI 实时展示当前会话;
      3) SQLite 持久化(logs/cleaner.db)供历史检索,重启后仍可查看。
  - 提供清空旧日志能力(默认保留 retention_days 天)。

本模块不依赖 PyQt;UI 层从 session_logs / LogStore 读取。
"""

import logging
import os
import re
import threading
from datetime import datetime, timedelta
from typing import List, Optional, Tuple

from core.app_paths import LOGS_DIR
from core.log_store import LogStore

DEFAULT_LOG_DIR = LOGS_DIR

_PATH_RE = re.compile(r"[A-Za-z]:\\\\[^\s,;]+")

# 操作类型常量(供 UI 筛选)
ACTION_SCAN = "scan"
ACTION_CLEAN = "clean"
ACTION_STARTUP = "startup"
ACTION_REGISTRY = "registry"
ACTION_SYSTEM = "system"
ACTION_ERROR = "error"


def _sanitize(text: str) -> str:
    """对日志文本中的绝对路径做脱敏处理(保留盘符与末级目录名)。"""
    def repl(m: re.Match) -> str:
        p = m.group(0)
        parts = p.rstrip("\\").split("\\")
        if len(parts) > 2:
            return f"{parts[0]}\\...\\{parts[-1]}"
        return p
    return _PATH_RE.sub(repl, text)


class AppLogger:
    """封装 logging(文件/控制台) + 会话缓冲 + SQLite 持久化。

    性能:
      - 大批量操作(清理 41 万文件)的"每文件一行日志"是早期实现的瓶颈:
        每次 _emit 都执行一次 SQLite INSERT+commit,几十万次 IO + 文件锁,
        清理时间被拖到小时级。
      - 现在提供 batch 模式:begin_batch() 后,所有 _emit 只入队不写 SQLite,
        flush() 时一次性 executemany 提交。期间文件 handler 与 session_logs
        仍正常追加(文件 handler 自带行缓冲,代价小)。
      - batch 模式下多个线程可能并发 _emit(并行 Cleaner 删除时)→ 用
        _batch_lock 串行化入队,flush 时仍走单次 executemany。
    """

    # 批内累积到多少条自动 flush(避免极端长任务时内存膨胀)
    _BATCH_AUTO_FLUSH = 2000

    def __init__(self, log_dir: str = DEFAULT_LOG_DIR, retention_days: int = 30,
                 sanitize: bool = True):
        self.log_dir = log_dir
        self.retention_days = retention_days
        self.sanitize = sanitize
        self.session_logs: List[str] = []
        os.makedirs(log_dir, exist_ok=True)
        self.store = LogStore(os.path.join(log_dir, "cleaner.db"))
        self._configure()
        # batch 模式状态
        self._batch_active: bool = False
        self._batch_lock = threading.Lock()
        self._batch_buffer: List[Tuple[str, str, str, str, str]] = []

    def _configure(self) -> None:
        date_str = datetime.now().strftime("%Y-%m-%d")
        log_file = os.path.join(self.log_dir, f"cleaner_{date_str}.log")
        self.logger = logging.getLogger("CleanerPro")
        self.logger.setLevel(logging.DEBUG)
        self.logger.handlers.clear()
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        fh = logging.FileHandler(log_file, encoding="utf-8")
        fh.setFormatter(fmt)
        self.logger.addHandler(fh)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        self.logger.addHandler(sh)

    def _emit(self, level: int, message: str, module: str = "",
              action: str = "") -> None:
        if self.sanitize:
            message = _sanitize(message)
        # 文件 handler 始终实时落盘(便于 tail -f 调试);session_logs 也照常追加。
        self.logger.log(level, message)
        ts = datetime.now().strftime("%H:%M:%S")
        self.session_logs.append(
            f"{ts} {logging.getLevelName(level)} {message}")
        # SQLite 持久化(batch 模式下入队,普通模式立即写)
        level_name = logging.getLevelName(level)
        if self._batch_active:
            rows_to_flush: Optional[List[Tuple[str, str, str, str, str]]] = None
            with self._batch_lock:
                self._batch_buffer.append(
                    (ts, level_name, module, action, message))
                if len(self._batch_buffer) >= self._BATCH_AUTO_FLUSH:
                    # 自动 flush(拷贝后清空,避免持锁调用 SQLite)
                    rows_to_flush = self._batch_buffer[:]
                    self._batch_buffer.clear()
            # 锁外 flush:释放锁后再做 IO,避免阻塞其他线程入队
            if rows_to_flush:
                try:
                    self.store.add_many(rows_to_flush)
                except Exception:
                    pass  # 批写入失败不应阻塞业务;已在文件 handler 落盘
        else:
            self.store.add(level_name, message, module=module, action=action)

    # ---- 批模式入口 ----

    def begin_batch(self) -> None:
        """开启批模式:_emit 的 SQLite 写入仅入队,需 flush() 落库。

        典型用法:
            logger.begin_batch()
            try:
                ... 大量日志写入
            finally:
                logger.flush()
        """
        with self._batch_lock:
            self._batch_active = True
            self._batch_buffer.clear()

    def flush(self) -> None:
        """把批内累积的日志一次性 executemany 写入 SQLite。

        非批模式下调用是 no-op(无数据可刷)。线程安全:持锁复制缓冲后释放锁,
        再做 SQLite 写入(避免持锁跨 IO 调用导致其他线程入队阻塞)。
        """
        with self._batch_lock:
            if not self._batch_active or not self._batch_buffer:
                return
            rows = self._batch_buffer[:]
            self._batch_buffer.clear()
        try:
            self.store.add_many(rows)
        except Exception:
            pass

    def end_batch(self) -> None:
        """关闭批模式并强制 flush(等同于 flush() + 置标志为 False)。"""
        self.flush()
        with self._batch_lock:
            self._batch_active = False

    # ---- 统一入口 ----

    def log_action(self, action: str, message: str, level: int = logging.INFO,
                   module: str = "") -> None:
        """统一日志入口:指定操作类型(action),便于历史筛选。"""
        self._emit(level, message, module=module, action=action)

    # ---- 兼容旧接口 ----

    def info(self, message: str, action: str = "", module: str = "") -> None:
        self._emit(logging.INFO, message, module=module, action=action)

    def error(self, message: str, action: str = ACTION_ERROR,
              module: str = "") -> None:
        self._emit(logging.ERROR, message, module=module, action=action)

    def debug(self, message: str, action: str = "", module: str = "") -> None:
        self._emit(logging.DEBUG, message, module=module, action=action)

    def warning(self, message: str, action: str = "", module: str = "") -> None:
        self._emit(logging.WARNING, message, module=module, action=action)

    def get_session_logs(self) -> List[str]:
        return list(self.session_logs)

    # ---- 历史检索(委托 LogStore) ----

    def query_history(self, date: Optional[str] = None,
                      level: Optional[str] = None,
                      action: Optional[str] = None,
                      module: Optional[str] = None,
                      limit: int = 500) -> List[dict]:
        return self.store.query(date=date, level=level, action=action,
                                module=module, limit=limit)

    def distinct_actions(self) -> List[str]:
        return self.store.distinct_actions()

    def purge_old_logs(self, days: Optional[int] = None) -> int:
        """删除 retention_days(或指定 days)之前的日志文件与数据库记录。"""
        days = days or self.retention_days
        deleted = self.store.purge(days)
        # 同时清理过期的文本日志文件
        if os.path.isdir(self.log_dir):
            cutoff = datetime.now() - timedelta(days=days)
            for name in os.listdir(self.log_dir):
                if not (name.startswith("cleaner_") and name.endswith(".log")):
                    continue
                fp = os.path.join(self.log_dir, name)
                try:
                    if datetime.fromtimestamp(os.path.getmtime(fp)) < cutoff:
                        os.remove(fp)
                except OSError:
                    continue
        return deleted
