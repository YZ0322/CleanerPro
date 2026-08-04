"""日志与回滚面板

对应设计文档"日志/回滚":
  - 上半:实时日志流(当前会话 session_logs),自动滚动,级别着色;
         支持关键词过滤。
  - 下半:历史查询(按日期/级别/操作类型/关键词筛选 SQLite 持久化记录),
          表格展示 + 导出/清空 + 双击复制单条。
  - 列出历史清理清单,提供恢复提示(基于回收站)。
  - 列出"重启时删除"待删清单,支持单条取消。
"""

import os
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (QAbstractItemView, QComboBox, QDateEdit,
                             QHBoxLayout, QHeaderView, QLabel, QLineEdit,
                             QPushButton, QTableWidget, QTableWidgetItem,
                             QTextEdit, QVBoxLayout, QWidget)

from core.app_paths import BACKUPS_DIR, LOGS_DIR
from core.logger import AppLogger
from core.recovery import RecoveryManager
from core.reboot_delete import list_scheduled, cancel_scheduled

LOG_DIR = LOGS_DIR
BACKUP_DIR = BACKUPS_DIR

_LEVEL_COLORS = {
    "INFO": "#475569",
    "DEBUG": "#64748B",
    "WARNING": "#EA580C",
    "ERROR": "#DC2626",
}


class LogPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.app_logger = AppLogger(LOG_DIR)
        self.recovery = RecoveryManager(BACKUP_DIR)
        self._live_all = []   # 缓存 session 全部行
        self._build_ui()
        self.refresh()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # ===== 卡片 1:实时日志 =====
        c1 = self._card("实时日志(当前会话)", root)
        v1 = QVBoxLayout()
        v1.setContentsMargins(16, 12, 16, 0)
        c1.layout().addLayout(v1)

        live_filter = QHBoxLayout()
        live_filter.addWidget(QLabel("搜索:"))
        self.live_search = QLineEdit()
        self.live_search.setPlaceholderText("输入关键词过滤实时日志")
        self.live_search.textChanged.connect(self._apply_live_filter)
        live_filter.addWidget(self.live_search, 1)
        v1.addLayout(live_filter)

        self.live = QTextEdit()
        self.live.setReadOnly(True)
        self.live.setMaximumHeight(200)
        v1.addWidget(self.live, 1)

        # ===== 卡片 2:历史查询 =====
        c2 = self._card("历史记录(持久化,重启后仍可查看)", root)
        v2 = QVBoxLayout()
        v2.setContentsMargins(16, 12, 16, 0)
        c2.layout().addLayout(v2)

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("日期:"))
        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("yyyy-MM-dd")
        from PyQt5.QtCore import QDate
        self.date_edit.setDate(QDate.currentDate())
        filter_row.addWidget(self.date_edit)
        filter_row.addWidget(QLabel("级别:"))
        self.level_combo = QComboBox()
        self.level_combo.addItems(["全部", "INFO", "WARNING", "ERROR", "DEBUG"])
        filter_row.addWidget(self.level_combo)
        filter_row.addWidget(QLabel("操作:"))
        self.action_combo = QComboBox()
        self.action_combo.addItem("全部", "")
        for a in self.app_logger.distinct_actions():
            self.action_combo.addItem(a, a)
        filter_row.addWidget(self.action_combo)
        filter_row.addWidget(QLabel("关键词:"))
        self.hist_search = QLineEdit()
        self.hist_search.setPlaceholderText("模糊匹配消息字段")
        self.hist_search.returnPressed.connect(self.query_history)
        filter_row.addWidget(self.hist_search, 1)
        self.query_btn = QPushButton("查询")
        self.query_btn.setObjectName("Primary")
        self.query_btn.clicked.connect(self.query_history)
        filter_row.addWidget(self.query_btn)
        v2.addLayout(filter_row)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(
            ["时间", "级别", "模块", "操作", "消息"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(
            4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(1, 70)
        self.table.setColumnWidth(2, 90)
        self.table.setColumnWidth(3, 90)
        v2.addWidget(self.table, 2)

        # ===== 卡片 3:重启时删除待办 =====
        c3 = self._card("重启时删除(占用中文件 · 可取消)", root)
        v3 = QVBoxLayout()
        v3.setContentsMargins(16, 12, 16, 0)
        c3.layout().addLayout(v3)
        self.reboot_table = QTableWidget(0, 2)
        self.reboot_table.setHorizontalHeaderLabels(["路径", "安排时间"])
        self.reboot_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.reboot_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.reboot_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        v3.addWidget(self.reboot_table)
        rb_row = QHBoxLayout()
        cancel_btn = QPushButton("取消选中")
        cancel_btn.setObjectName("Danger")
        cancel_btn.clicked.connect(self._on_cancel_reboot)
        rb_row.addWidget(cancel_btn)
        rb_row.addStretch(1)
        v3.addLayout(rb_row)

        # ===== 底部按钮栏 =====
        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("Primary")
        self.refresh_btn.clicked.connect(self.refresh)
        btn_row.addWidget(self.refresh_btn)
        self.export_btn = QPushButton("导出历史")
        self.export_btn.clicked.connect(self.export_history)
        btn_row.addWidget(self.export_btn)
        self.clear_btn = QPushButton("清空历史记录")
        self.clear_btn.setObjectName("Danger")
        self.clear_btn.clicked.connect(self.clear_history)
        btn_row.addWidget(self.clear_btn)
        btn_row.addStretch(1)
        root.addLayout(btn_row)

        self.status = QLabel("")
        root.addWidget(self.status)

    @staticmethod
    def _card(title: str, parent_layout: QVBoxLayout):
        from PyQt5.QtWidgets import QFrame
        wrap = QFrame()
        wrap.setObjectName("Card")
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 16)
        v.setSpacing(0)
        head = QFrame()
        head.setObjectName("CardTitle")
        h = QHBoxLayout(head)
        h.setContentsMargins(16, 0, 16, 0)
        lab = QLabel(title)
        lab.setObjectName("CardTitle")
        h.addWidget(lab)
        h.addStretch(1)
        v.addWidget(head)
        parent_layout.addWidget(wrap)
        return wrap

    def _apply_live_filter(self):
        kw = self.live_search.text().strip().lower()
        if not kw:
            self.live.setPlainText("\n".join(self._live_all)
                                   or "(暂无会话日志)")
        else:
            filtered = [l for l in self._live_all if kw in l.lower()]
            self.live.setPlainText("\n".join(filtered)
                                   or "(无匹配)")

    def refresh(self):
        self._live_all = list(self.app_logger.get_session_logs())
        self._apply_live_filter()
        # 滚动到底部
        sb = self.live.verticalScrollBar()
        sb.setValue(sb.maximum())
        records = self.recovery.list_records()
        # 刷新重启时删除表
        self._reload_reboot_table()
        if records:
            self.status.setText(
                f"历史清理清单: {len(records)} 条,可在回收站还原")

    def _reload_reboot_table(self):
        items = list_scheduled()
        self.reboot_table.setRowCount(0)
        for r, it in enumerate(items):
            self.reboot_table.insertRow(r)
            self.reboot_table.setItem(r, 0, QTableWidgetItem(it["path"]))
            self.reboot_table.setItem(r, 1, QTableWidgetItem(it["scheduled_at"]))

    def _on_cancel_reboot(self):
        rows = sorted({i.row() for i in self.reboot_table.selectedIndexes()})
        if not rows:
            return
        for r in rows:
            it = self.reboot_table.item(r, 0)
            if it:
                cancel_scheduled(it.text())
        self._reload_reboot_table()
        self.status.setText("已取消选中项")

    def query_history(self):
        date = self.date_edit.date().toString("yyyy-MM-dd")
        level = self.level_combo.currentText()
        level = None if level == "全部" else level
        action = self.action_combo.currentData() or None
        kw = self.hist_search.text().strip() or None
        # query_history 当前 API 不支持 keyword,我们手动用 store.fetch 替代:
        # 通过 store.query(limit, since) 或扩展。简化:用通配 keyword 在本地再过滤。
        rows = self.app_logger.query_history(
            date=date, level=level, action=action, limit=2000)
        if kw:
            kw_l = kw.lower()
            rows = [r for r in rows if kw_l in r["message"].lower()
                    or kw_l in r.get("module", "").lower()]
        self.table.setRowCount(0)
        for r in rows:
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(r["ts"]))
            lvl = QTableWidgetItem(r["level"])
            color = _LEVEL_COLORS.get(r["level"], "#000000")
            lvl.setForeground(QColor(color))
            self.table.setItem(row, 1, lvl)
            self.table.setItem(row, 2, QTableWidgetItem(r["module"]))
            self.table.setItem(row, 3, QTableWidgetItem(r["action"]))
            self.table.setItem(row, 4, QTableWidgetItem(r["message"]))
        self.status.setText(f"历史查询: {len(rows)} 条记录")

    def export_history(self):
        from PyQt5.QtWidgets import QFileDialog
        path, _ = QFileDialog.getSaveFileName(
            self, "导出历史日志", "cleaner_history.txt", "Text (*.txt)")
        if not path:
            return
        rows = self.app_logger.query_history(limit=10000)
        with open(path, "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(f"{r['ts']} [{r['level']}] {r['module']}/{r['action']}: "
                         f"{r['message']}\n")
        self.status.setText(f"已导出 {len(rows)} 条记录到 {path}")

    def clear_history(self):
        n = self.app_logger.store.clear_all()
        self.status.setText(f"已清空 {n} 条历史记录")
        self.query_history()
