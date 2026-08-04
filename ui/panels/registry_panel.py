"""注册表清理面板

对应设计文档"注册表清理面板":
  - 列出无效注册表项(复选框、项名、路径、原因)。
  - 提供全选 / 清理选中按钮;仅删除被勾选的项,删除前生成 .reg 备份。
"""

import os
from PyQt5.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.app_paths import BACKUPS_DIR
from core.registry import RegistryCleaner
from core.recovery import RecoveryManager

BACKUP_DIR = BACKUPS_DIR


class RegistryPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.cleaner = RegistryCleaner()
        self.recovery = RecoveryManager(BACKUP_DIR)
        self.result = None
        self._build_ui()

    def _build_ui(self):
        from PyQt5.QtWidgets import QFrame
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("无效注册表项")
        title.setObjectName("Header")
        head.addWidget(title)
        head.addStretch(1)
        self.scan_btn = QPushButton("扫描")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.clicked.connect(self.scan)
        head.addWidget(self.scan_btn)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("Ghost")
        self.refresh_btn.clicked.connect(self.scan)
        head.addWidget(self.refresh_btn)
        self.clean_btn = QPushButton("清理选中")
        self.clean_btn.setObjectName("Danger")
        self.clean_btn.clicked.connect(self.clean_selected)
        head.addWidget(self.clean_btn)
        root.addLayout(head)

        batch = QHBoxLayout()
        self.select_all_cb = QCheckBox("全选")
        self.select_all_cb.stateChanged.connect(self._toggle_select_all)
        batch.addWidget(self.select_all_cb)
        batch.addStretch(1)
        root.addLayout(batch)

        # 卡片化表格
        c1 = QFrame()
        c1.setObjectName("Card")
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(0, 0, 0, 0)
        v1.setSpacing(0)
        c1_head = QFrame()
        c1_head.setObjectName("CardTitle")
        chh = QHBoxLayout(c1_head)
        chh.setContentsMargins(16, 0, 16, 0)
        chh.addWidget(QLabel("扫描结果"))
        chh.addStretch(1)
        v1.addWidget(c1_head)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["", "名称", "路径", "原因"])
        self.table.setColumnWidth(0, 30)
        self.table.setColumnWidth(1, 160)
        self.table.setColumnWidth(2, 360)
        self.table.setColumnWidth(3, 280)
        v1.addWidget(self.table, 1)
        root.addWidget(c1, 1)

        self.status = QLabel("")
        root.addWidget(self.status)

    def scan(self):
        self.result = self.cleaner.scan()
        self.table.setRowCount(0)
        for e in self.result.entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            cb = QCheckBox()
            cb.setChecked(True)  # 默认全选,便于一键清理
            self.table.setCellWidget(row, 0, cb)
            self.table.setItem(row, 1, QTableWidgetItem(e.display))
            self.table.setItem(row, 2, QTableWidgetItem(e.key_path))
            self.table.setItem(row, 3, QTableWidgetItem(e.reason))
        self.status.setText(
            f"扫描完成: {len(self.result.entries)} 项无效, "
            f"{len(self.result.errors)} 个错误(需管理员权限)")

    def _toggle_select_all(self, state: int) -> None:
        checked = state == 2  # Qt.Checked == 2
        for row in range(self.table.rowCount()):
            cb = self.table.cellWidget(row, 0)
            if isinstance(cb, QCheckBox):
                cb.setChecked(checked)

    def _selected_entries(self):
        selected = []
        for row in range(self.table.rowCount()):
            cb = self.table.cellWidget(row, 0)
            if isinstance(cb, QCheckBox) and cb.isChecked():
                selected.append(self.result.entries[row])
        return selected

    def clean_selected(self):
        if not self.result:
            return
        entries = self._selected_entries()
        if not entries:
            self.status.setText("未勾选任何项,无操作")
            return
        deleted = 0
        for e in entries:
            if self.cleaner.delete(e, backup_dir=BACKUP_DIR):
                deleted += 1
        self.status.setText(
            f"已清理 {deleted}/{len(entries)} 项(已生成 .reg 备份)")
        self.scan()
