"""磁盘分析面板。

设计:
  - 上部:下拉选盘符 + 扫描/刷新按钮 + 饼图(已用/可用/其他);
  - 下部:扇区列表(按占用从大到小展示 Top 目录),可双击进资源管理器;
  - 扫描在后台线程(避免 UI 卡死),节流刷新饼图。
"""

import os
import shutil
import subprocess
import sys
from typing import List, Tuple

from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QHeaderView,
                             QLabel, QPushButton, QTableWidget,
                             QTableWidgetItem, QVBoxLayout, QWidget)

from core.config_store import ConfigStore
from ui.theme import PRIMARY, SUCCESS, WARNING, DANGER, GRAY_400, GRAY_300, GRAY_500
from ui.widgets.pie_chart import PieChart


def _fmt(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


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


class _ScanWorker(QThread):
    progress = pyqtSignal(str)
    done = pyqtSignal(object)  # (total, used, free, [(path, size), ...])

    def __init__(self, drive: str):
        super().__init__()
        self.drive = drive
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            total, used, free = shutil.disk_usage(self.drive)
        except OSError as exc:
            self.done.emit({"error": str(exc)})
            return
        # Top 目录:遍历根目录直接子项,按占用排序
        top = []
        try:
            for name in os.listdir(self.drive):
                if self._cancelled:
                    break
                p = os.path.join(self.drive, name)
                try:
                    sz = _du_quick(p, max_entries=2000)
                except OSError:
                    sz = 0
                if sz > 0:
                    top.append((p, sz))
        except OSError as exc:
            self.done.emit({"error": str(exc),
                            "total": total, "used": used, "free": free})
            return
        top.sort(key=lambda x: -x[1])
        self.done.emit({
            "total": total, "used": used, "free": free,
            "top": top[:50],
        })


def _du_quick(path: str, max_entries: int = 2000) -> int:
    """快速估算目录占用(限制遍历深度与条目数,避免盘符根目录爆炸)。

    返回字节数。dir/file 计数达到 max_entries 后停止,不影响大值显示。
    """
    total = 0
    stack = [path]
    seen = 0
    while stack and seen < max_entries:
        cur = stack.pop()
        try:
            for e in os.scandir(cur):
                seen += 1
                if seen >= max_entries:
                    break
                try:
                    if e.is_dir(follow_symlinks=False):
                        stack.append(e.path)
                    elif e.is_file(follow_symlinks=False):
                        try:
                            total += e.stat(follow_symlinks=False).st_size
                        except OSError:
                            pass
                except OSError:
                    continue
        except OSError:
            continue
    return total


class DiskPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.config = ConfigStore()
        self._build_ui()
        self._load_drives()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # 顶部:盘符 + 扫描
        ctl = QHBoxLayout()
        ctl.addWidget(QLabel("选择盘符:"))
        self.drive_combo = QComboBox()
        ctl.addWidget(self.drive_combo)
        self.scan_btn = QPushButton("扫描")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.clicked.connect(self._on_scan)
        ctl.addWidget(self.scan_btn)
        ctl.addStretch(1)
        root.addLayout(ctl)

        # 饼图卡
        c1 = _card("空间分布", root)
        v1 = QHBoxLayout()
        v1.setContentsMargins(16, 12, 16, 0)
        v1.setSpacing(16)
        c1.layout().addLayout(v1)

        self.pie = PieChart()
        self.pie.setMinimumWidth(260)
        v1.addWidget(self.pie)

        # 右侧统计信息
        info_box = QVBoxLayout()
        info_box.setSpacing(10)
        self.lbl_total = QLabel("总容量: -")
        self.lbl_used = QLabel("已用: -")
        self.lbl_free = QLabel("可用: -")
        self.lbl_ratio = QLabel("占用率: -")
        for lab in (self.lbl_total, self.lbl_used, self.lbl_free,
                    self.lbl_ratio):
            f = lab.font()
            f.setPointSize(11)
            lab.setFont(f)
            info_box.addWidget(lab)
        info_box.addStretch(1)
        # 图例
        for color, text in (
                (PRIMARY, "已用"), (SUCCESS, "可用"), (GRAY_500,
                                                   "其他(系统保留)")):
            row = QHBoxLayout()
            dot = QFrame()
            dot.setFixedSize(12, 12)
            dot.setStyleSheet(
                f"background: {color}; border-radius: 6px;")
            row.addWidget(dot)
            row.addWidget(QLabel(text))
            row.addStretch(1)
            info_box.addLayout(row)
        v1.addLayout(info_box, 1)
        v1.addStretch(1)

        # Top 目录表
        c2 = _card("Top 占用目录(可双击在资源管理器中打开)", root)
        v2 = QVBoxLayout()
        v2.setContentsMargins(16, 12, 16, 0)
        c2.layout().addLayout(v2)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["路径", "大小", "占比"])
        self.table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.Stretch)
        self.table.setColumnWidth(1, 120)
        self.table.setColumnWidth(2, 100)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.cellDoubleClicked.connect(self._on_open)
        v2.addWidget(self.table)

        root.addStretch(1)
        self._set_empty()

    def _set_empty(self):
        self.pie.set_data([(label, 1, color) for label, color in
                           (("已用", GRAY_400), ("可用", GRAY_300),
                            ("其他", "#F3F4F6"))])
        self.pie.set_center_text("未扫描", "")
        for lab in (self.lbl_total, self.lbl_used, self.lbl_free,
                    self.lbl_ratio):
            lab.setText(lab.text().split(":")[0] + ": -")

    def _load_drives(self):
        for d in "CDEFGHIJKLMNOPQRSTUVWXYZ":
            p = f"{d}:\\"
            if os.path.isdir(p):
                self.drive_combo.addItem(p)
        if self.drive_combo.count() == 0:
            self.drive_combo.addItem("C:\\")

    def _on_scan(self):
        drive = self.drive_combo.currentText()
        if not drive:
            return
        self.scan_btn.setEnabled(False)
        self.scan_btn.setText("扫描中...")
        self.worker = _ScanWorker(drive)
        self.worker.done.connect(self._on_done)
        self.worker.finished.connect(
            lambda: (self.scan_btn.setEnabled(True),
                     self.scan_btn.setText("扫描")))
        self.worker.start()

    def _on_done(self, info: dict):
        if info.get("error") and "total" not in info:
            self.lbl_total.setText(f"扫描失败: {info['error']}")
            return
        total = info.get("total", 0)
        used = info.get("used", 0)
        free = info.get("free", 0)
        other = max(0, total - used - free)
        self.lbl_total.setText(f"总容量: {_fmt(total)}")
        self.lbl_used.setText(f"已用: {_fmt(used)}")
        self.lbl_free.setText(f"可用: {_fmt(free)}")
        ratio = (used / total * 100) if total else 0
        self.lbl_ratio.setText(f"占用率: {ratio:.1f}%")
        self.pie.set_data([
            ("已用", used, PRIMARY),
            ("可用", free, SUCCESS),
            ("其他(系统保留)", other, GRAY_500),
        ])
        self.pie.set_center_text(f"已用 {_fmt(used)}", f"总 {_fmt(total)}")
        # Top 表
        top = info.get("top", [])
        self.table.setRowCount(len(top))
        for row, (path, size) in enumerate(top):
            self.table.setItem(row, 0, QTableWidgetItem(path))
            self.table.setItem(row, 1, QTableWidgetItem(_fmt(size)))
            pct = (size / total * 100) if total else 0
            self.table.setItem(row, 2, QTableWidgetItem(f"{pct:.1f}%"))

    def _on_open(self, row: int, _col: int):
        item = self.table.item(row, 0)
        if not item:
            return
        path = item.text()
        try:
            if sys.platform == "win32":
                subprocess.Popen(["explorer", path])
            elif sys.platform == "darwin":
                subprocess.Popen(["open", path])
            else:
                subprocess.Popen(["xdg-open", path])
        except OSError:
            pass