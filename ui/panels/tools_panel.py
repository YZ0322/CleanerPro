"""工具箱面板

聚合可选增强功能:
  - 大文件查找(>100MB)
  - 重复文件查找(哈希)
  - 微信/QQ 缓存扫描 + 清理
  - AppData 迁移 / 软件搬家

所有耗时操作均在后台 QThread 执行,期间弹 ProgressDialog(带保活定时器
+ 命令提示框风格日志),避免 UI 卡死/Windows 判定"未响应";结果表在完成后
一次性填充,并限制最大行数,防止海量结果撑爆 GUI。
"""

import os
import subprocess
import sys
from typing import List

from PyQt5.QtCore import QPoint, Qt, QThread, pyqtSignal
from PyQt5.QtGui import QCursor
from PyQt5.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox,
                             QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QMenu, QMessageBox,
                             QPushButton, QTabWidget, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from core.appdata_clean import AppDataCleaner
from core.duplicate import DuplicateFinder
from core.largefile import LargeFileFinder
from core.migrate import Migrator
from core.clean import Cleaner
from core.logger import AppLogger
from ui.widgets.progress_dialog import ProgressDialog

MAX_TABLE_ROWS = 5000


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def _drives():
    return [f"{d}:\\" for d in "CDEFGH" if os.path.isdir(f"{d}:\\")] or ["C:\\"]


def _open_in_explorer(path: str) -> None:
    try:
        if sys.platform == "win32":
            # 父目录 + 高亮:explorer /select,"<path>"
            parent = os.path.dirname(path)
            if os.path.isdir(parent):
                subprocess.Popen(["explorer", "/select,", path])
            else:
                subprocess.Popen(["explorer", path])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
    except OSError:
        pass


def _card(title: str, parent_layout: QVBoxLayout) -> QFrame:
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


# ---------------- 后台 worker ----------------

class _LargeWorker(QThread):
    progress = pyqtSignal(str)
    stats = pyqtSignal(int, int, str)
    done = pyqtSignal(object)

    def __init__(self, roots):
        super().__init__()
        self.roots = roots

    def run(self):
        finder = LargeFileFinder()
        def _cb(d):
            self.progress.emit(d)
            self.stats.emit(finder.stats_dirs, finder.stats_found, d)
        res = finder.find(self.roots, threshold_bytes=100 * 1024 * 1024,
                          on_progress=_cb)
        self.done.emit(res)


class _DupWorker(QThread):
    progress = pyqtSignal(str)
    stats = pyqtSignal(int, int, str)
    done = pyqtSignal(object)

    def __init__(self, roots):
        super().__init__()
        self.roots = roots

    def run(self):
        finder = DuplicateFinder()
        def _cb(d):
            self.progress.emit(d)
            self.stats.emit(finder.stats_dirs, finder.stats_found, d)
        res = finder.find(self.roots, min_size_bytes=1024 * 1024,
                          on_progress=_cb)
        self.done.emit(res)


class _AppWorker(QThread):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)

    def run(self):
        cleaner = AppDataCleaner()
        res = cleaner.scan(on_progress=lambda d: self.progress.emit(d))
        self.done.emit(res)


class _MigrateWorker(QThread):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)

    def __init__(self, src, dst):
        super().__init__()
        self.src = src
        self.dst = dst

    def run(self):
        m = Migrator(simulate=True)
        res = m.migrate(self.src, self.dst,
                        on_progress=lambda d: self.progress.emit(d))
        self.done.emit(res)


class ToolsPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.logger = AppLogger()
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)
        tabs = QTabWidget()
        tabs.addTab(self._large_file_tab(), "大文件")
        tabs.addTab(self._duplicate_tab(), "重复文件")
        tabs.addTab(self._appdata_tab(), "微信/QQ")
        tabs.addTab(self._migrate_tab(), "迁移/搬家")
        root.addWidget(tabs)

    @property
    def _drives(self):
        return _drives()

    # ---- 大文件 ----
    def _large_file_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        head = QHBoxLayout()
        head.addWidget(QLabel("盘符:"))
        self.lf_combo = QComboBox()
        self.lf_combo.addItems(self._drives)
        head.addWidget(self.lf_combo)
        self.lf_btn = QPushButton("查找 >100MB")
        self.lf_btn.setObjectName("Primary")
        self.lf_btn.clicked.connect(self._run_large)
        head.addWidget(self.lf_btn)
        head.addStretch(1)
        self.lf_summary = QLabel("")
        head.addWidget(self.lf_summary)
        layout.addLayout(head)
        self.lf_table = QTableWidget(0, 2)
        self.lf_table.setHorizontalHeaderLabels(["文件路径", "大小"])
        self.lf_table.setColumnWidth(0, 600)
        self.lf_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.lf_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.lf_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.lf_table.customContextMenuRequested.connect(
            lambda p: self._table_context_menu(self.lf_table, p,
                                               is_large=True))
        layout.addWidget(self.lf_table, 1)
        return w

    def _run_large(self):
        self.lf_btn.setEnabled(False)
        self.lf_summary.setText("扫描中...")
        dlg = ProgressDialog("大文件查找", self)
        dlg.stop_anim()
        dlg.label.setText("正在查找 >100MB 文件...")
        dlg.append_log("开始查找大文件...")
        worker = _LargeWorker([self.lf_combo.currentText()])
        worker.progress.connect(
            lambda d: dlg.append_log(f"扫描: {d}"))
        worker.stats.connect(
            lambda s, f, p: dlg.set_scan_progress(s, f, p))
        worker.done.connect(
            lambda res: self._on_large_done(res, dlg))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.start_anim(animate_text=False)
        worker.start()
        dlg.exec_()

    def _on_large_done(self, res, dlg):
        self.lf_btn.setEnabled(True)
        self._fill_table(self.lf_table,
                         [(f.path, _fmt_size(f.size)) for f in res.files])
        total_size = sum(f.size for f in res.files)
        msg = (f"找到 {len(res.files)} 个 >100MB 文件, 合计 "
               f"{_fmt_size(total_size)}, 错误 {len(res.errors)} 个")
        self.lf_summary.setText(msg)
        dlg.append_log(msg)
        self.lf_table.setToolTip(msg)

    # ---- 重复文件 ----
    def _duplicate_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        head = QHBoxLayout()
        head.addWidget(QLabel("盘符:"))
        self.dp_combo = QComboBox()
        self.dp_combo.addItems(self._drives)
        head.addWidget(self.dp_combo)
        self.dp_btn = QPushButton("查找重复")
        self.dp_btn.setObjectName("Primary")
        self.dp_btn.clicked.connect(self._run_dup)
        head.addWidget(self.dp_btn)
        head.addStretch(1)
        self.dp_summary = QLabel("")
        head.addWidget(self.dp_summary)
        layout.addLayout(head)
        self.dp_table = QTableWidget(0, 3)
        self.dp_table.setHorizontalHeaderLabels(["哈希", "大小", "路径(组)"])
        self.dp_table.setColumnWidth(2, 520)
        self.dp_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.dp_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.dp_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.dp_table.customContextMenuRequested.connect(
            lambda p: self._table_context_menu(self.dp_table, p,
                                               is_large=False))
        layout.addWidget(self.dp_table, 1)
        return w

    def _run_dup(self):
        self.dp_btn.setEnabled(False)
        self.dp_summary.setText("扫描中...")
        dlg = ProgressDialog("重复文件查找", self)
        dlg.stop_anim()
        dlg.label.setText("正在查找重复文件(哈希中)...")
        dlg.append_log("开始查找重复文件...")
        worker = _DupWorker([self.dp_combo.currentText()])
        worker.progress.connect(
            lambda d: dlg.append_log(f"扫描: {d}"))
        worker.stats.connect(
            lambda s, f, p: dlg.set_scan_progress(s, f, p))
        worker.done.connect(
            lambda res: self._on_dup_done(res, dlg))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.start_anim(animate_text=False)
        worker.start()
        dlg.exec_()

    def _on_dup_done(self, res, dlg):
        self.dp_btn.setEnabled(True)
        # 第一列存完整哈希(隐藏),第三列存 path 列表;这样右键菜单可拿到 path
        self.dp_table.setColumnCount(4)
        self.dp_table.setHorizontalHeaderLabels(
            ["哈希", "大小", "首条路径", "同组所有路径(;分隔)"])
        rows = []
        for g in res.groups:
            rows.append((g.hash[:12], _fmt_size(g.size), g.paths[0],
                         ";".join(g.paths)))
        self._fill_table(self.dp_table, rows)
        msg = (f"找到 {len(res.groups)} 组重复文件, 错误 {len(res.errors)} 个")
        self.dp_summary.setText(msg)
        dlg.append_log(msg)

    # ---- 微信/QQ ----
    def _appdata_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        head = QHBoxLayout()
        btn = QPushButton("扫描微信/QQ 缓存")
        btn.setObjectName("Primary")
        btn.clicked.connect(self._run_app)
        head.addWidget(btn)
        self.app_clean_btn = QPushButton("清理所选")
        self.app_clean_btn.setObjectName("Danger")
        self.app_clean_btn.setEnabled(False)
        self.app_clean_btn.clicked.connect(self._clean_app_selected)
        head.addWidget(self.app_clean_btn)
        head.addStretch(1)
        self.app_summary = QLabel("")
        head.addWidget(self.app_summary)
        layout.addLayout(head)

        self.app_table = QTableWidget(0, 3)
        self.app_table.setHorizontalHeaderLabels(
            ["应用", "路径", "大小"])
        self.app_table.setColumnWidth(1, 480)
        self.app_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.app_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.app_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.app_table.customContextMenuRequested.connect(
            lambda p: self._table_context_menu(self.app_table, p,
                                               is_large=False))
        self.app_table.itemSelectionChanged.connect(
            lambda: self.app_clean_btn.setEnabled(
                bool(self.app_table.selectedItems())))
        layout.addWidget(self.app_table, 1)
        # 存原始 items 以便清理时取 path
        self._app_items: List = []
        return w

    def _run_app(self):
        btn = self.sender()
        btn.setEnabled(False)
        self.app_summary.setText("扫描中...")
        dlg = ProgressDialog("微信/QQ 缓存扫描", self)
        dlg.stop_anim()
        dlg.label.setText("正在扫描微信/QQ 缓存...")
        dlg.append_log("开始扫描...")
        worker = _AppWorker()
        worker.progress.connect(
            lambda d: dlg.append_log(f"扫描: {d}"))
        worker.done.connect(
            lambda res: self._on_app_done(res, dlg, btn))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.start_anim(animate_text=False)
        worker.start()
        dlg.exec_()

    def _on_app_done(self, res, dlg, btn):
        if btn:
            btn.setEnabled(True)
        self._app_items = list(res.items)
        rows = [(it.app, it.path, _fmt_size(it.size)) for it in res.items]
        self._fill_table(self.app_table, rows)
        total = sum(it.size for it in res.items)
        msg = (f"找到 {len(res.items)} 个缓存目录, 合计 "
               f"{_fmt_size(total)}, 错误 {len(res.errors)} 个")
        self.app_summary.setText(msg)
        dlg.append_log(msg)

    def _clean_app_selected(self):
        """清理所选行对应的缓存目录。"""
        rows = sorted({i.row() for i in self.app_table.selectedIndexes()})
        if not rows:
            return
        targets = [self._app_items[r].path for r in rows
                   if 0 <= r < len(self._app_items)]
        if not targets:
            return
        if QMessageBox.question(
                self, "确认清理",
                f"将清理 {len(targets)} 个目录(走 Cleaner,失败回退回收站)。\n继续?",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        dlg = ProgressDialog("清理微信/QQ 缓存", self)
        dlg.stop_anim()
        dlg.set_base_text("正在清理...")
        dlg.append_log(f"开始清理 {len(targets)} 个目录...")

        # 用 Cleaner.execute + 简易 plan(直接给 path 列表)
        from core.clean import CleanPlan
        plan = CleanPlan()
        for t in targets:
            plan.add(t, "微信/QQ缓存")
        cleaner = Cleaner(simulate=False, permanent=False,
                          logger=self.logger, protect=None,
                          max_workers=0)
        from core.protect import ProtectRules
        cleaner.protect = ProtectRules()  # 内置保护规则
        worker = _CleanWorker(cleaner, plan)
        import time as _time
        last_ui = [0.0]
        total = len(targets)

        def on_prog(i, _t, _p, _l, freed, _d):
            now = _time.monotonic()
            if now - last_ui[0] < 0.1 and i != total:
                return
            last_ui[0] = now
            dlg.set_progress(i, total, "", freed, i)
        worker.progress.connect(on_prog)
        worker.done.connect(
            lambda r: self._on_app_clean_done(r, dlg, targets))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.cancel_btn.clicked.disconnect()
        dlg.cancel_btn.clicked.connect(lambda: (worker.cancel(),
                                                 dlg.request_cancel()))
        dlg.start_anim(animate_text=False)
        dlg.set_progress(0, total)
        worker.start()
        dlg.exec_()

    def _on_app_clean_done(self, report, dlg, targets):
        msg = (f"清理完成: 删除 {report.deleted} 项, 失败 {report.failed} 项,"
               f" 释放 {_fmt_size(report.freed_bytes)}")
        if report.cancelled:
            msg = (f"已取消: 删除 {report.deleted} 项, 失败 {report.failed} 项,"
                   f" 释放 {_fmt_size(report.freed_bytes)}")
        dlg.append_log(msg)
        self.app_summary.setText(msg)
        # 从 _app_items 中移除已尝试过的目标(成功或失败都不再保留)
        target_set = set(targets)
        self._app_items = [it for it in self._app_items
                           if it.path not in target_set]
        self._fill_table(self.app_table,
                         [(it.app, it.path, _fmt_size(it.size))
                          for it in self._app_items])

    # ---- 迁移/搬家 ----
    def _migrate_tab(self) -> QWidget:
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.addWidget(QLabel(
            "AppData 迁移 / 软件搬家(模拟事务:复制->删除源->建联结)。"
            "实际执行需要管理员权限;此处只生成计划与预估大小。"))

        src_row = QHBoxLayout()
        src_row.addWidget(QLabel("源路径:"))
        self.mig_src = QLineEdit(r"C:\Users\<你>\AppData\Local\ExampleApp")
        src_row.addWidget(self.mig_src, 1)
        src_browse = QPushButton("浏览…")
        src_browse.clicked.connect(self._browse_src)
        src_row.addWidget(src_browse)
        layout.addLayout(src_row)

        dst_row = QHBoxLayout()
        dst_row.addWidget(QLabel("目标盘根:"))
        self.mig_dst = QLineEdit(r"D:\Migrated")
        dst_row.addWidget(self.mig_dst, 1)
        layout.addLayout(dst_row)

        btn = QPushButton("生成迁移计划(模拟)")
        btn.setObjectName("Primary")
        btn.clicked.connect(self._run_migrate)
        layout.addWidget(btn)
        self.mig_status = QLabel("")
        self.mig_status.setWordWrap(True)
        layout.addWidget(self.mig_status)
        layout.addStretch(1)
        return w

    def _browse_src(self):
        d = QFileDialog.getExistingDirectory(self, "选择源目录",
                                             self.mig_src.text())
        if d:
            self.mig_src.setText(d)

    def _run_migrate(self):
        btn = self.sender()
        btn.setEnabled(False)
        dlg = ProgressDialog("迁移(模拟)", self)
        dlg.stop_anim()
        dlg.label.setText("正在生成迁移计划(模拟)...")
        dlg.append_log("开始..."
                       f"\n  源: {self.mig_src.text()}"
                       f"\n  目标: {self.mig_dst.text()}")
        worker = _MigrateWorker(self.mig_src.text(), self.mig_dst.text())
        worker.progress.connect(lambda d: dlg.append_log(d))
        worker.done.connect(
            lambda res: self._on_migrate_done(res, dlg, btn))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.start_anim(animate_text=False)
        worker.start()
        dlg.exec_()

    def _on_migrate_done(self, res, dlg, btn):
        if btn:
            btn.setEnabled(True)
        self.mig_status.setText(res.message)
        dlg.append_log(res.message)

    # ---- 通用工具 ----
    def _fill_table(self, table: QTableWidget, rows: list) -> None:
        """一次性填充表格,关闭重绘;超过 MAX_TABLE_ROWS 折叠。"""
        table.setUpdatesEnabled(False)
        try:
            table.setRowCount(0)
            total = len(rows)
            shown = min(total, MAX_TABLE_ROWS)
            for r, row in enumerate(rows[:shown]):
                table.insertRow(r)
                for c, val in enumerate(row):
                    table.setItem(r, c, QTableWidgetItem(str(val)))
            if total > shown:
                table.insertRow(shown)
                note = QTableWidgetItem(
                    f"... 结果过多,仅显示前 {shown} 行(共 {total} 项)")
                table.setItem(shown, 0, note)
        finally:
            table.setUpdatesEnabled(True)

    def _table_context_menu(self, table: QTableWidget, pos: QPoint,
                            is_large: bool):
        """表格右键菜单:在资源管理器打开 / 复制路径 / 删除。"""
        item = table.itemAt(pos)
        if not item:
            return
        row = item.row()
        col = item.column()
        # 取路径:大文件是 col=0;重复表 col=2 是首条路径;微信/QQ 是 col=1
        if is_large:
            path_item = table.item(row, 0)
        elif table is self.dp_table:
            path_item = table.item(row, 2)
        else:
            path_item = table.item(row, 1)
        if not path_item:
            return
        path = path_item.text()
        if not path or path.startswith("..."):
            return

        menu = QMenu(self)
        act_open = menu.addAction("在资源管理器中打开")
        act_copy = menu.addAction("复制路径")
        menu.addSeparator()
        act_del = menu.addAction("删除此文件")
        if is_large:
            act_del.setText("删除此大文件(送回收站)")
        chosen = menu.exec_(QCursor.pos())
        if chosen is act_open:
            _open_in_explorer(path)
        elif chosen is act_copy:
            from PyQt5.QtWidgets import QApplication
            QApplication.clipboard().setText(path)
        elif chosen is act_del:
            if QMessageBox.question(
                    self, "确认删除", f"将删除:\n{path}\n\n继续?",
                    QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
                return
            from send2trash import send2trash
            try:
                send2trash(path)
                table.removeRow(row)
            except Exception as exc:  # noqa: BLE001
                QMessageBox.warning(self, "失败", f"删除失败:\n{exc}")


class _CleanWorker(QThread):
    """复用 CleanWorker(同 clean_panel),这里再封装一遍避免循环引用。"""
    progress = pyqtSignal(int, int, str, str, int, int)
    done = pyqtSignal(object)

    def __init__(self, cleaner, plan):
        super().__init__()
        self.cleaner = cleaner
        self.plan = plan

    def cancel(self):
        if hasattr(self.cleaner, "cancel"):
            self.cleaner.cancel()

    def run(self):
        report = self.cleaner.execute(
            self.plan,
            on_progress=lambda i, t, p, lab, fr, dl: self.progress.emit(
                i, t, p, lab, fr, dl))
        self.done.emit(report)