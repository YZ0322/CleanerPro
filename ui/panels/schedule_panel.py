"""计划任务面板

对应设计文档"计划任务/自动清理":
  - 创建/删除 Windows 计划任务,定时自动扫描清理。
  - 基于 schtasks.exe,提供频率/时间配置。
  - 卡片化布局 + 当前任务列表展示 + 刷新按钮。
"""

import os
import subprocess

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QHeaderView,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QPushButton, QVBoxLayout, QWidget)

from core.scheduler import TaskScheduler, ScheduleConfig


TASK_NAME = "CleanerProAutoClean"


class SchedulePanel(QWidget):
    def __init__(self):
        super().__init__()
        self.scheduler = TaskScheduler(simulate=True)
        self._build_ui()
        self._refresh_task_list()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # 卡片 1:创建任务
        c1 = QFrame()
        c1.setObjectName("Card")
        v1 = QVBoxLayout(c1)
        v1.setContentsMargins(0, 0, 0, 16)
        v1.setSpacing(0)
        head = QFrame()
        head.setObjectName("CardTitle")
        hh = QHBoxLayout(head)
        hh.setContentsMargins(16, 0, 16, 0)
        lab = QLabel("创建自动清理任务")
        lab.setObjectName("CardTitle")
        hh.addWidget(lab)
        hh.addStretch(1)
        v1.addWidget(head)

        body = QVBoxLayout()
        body.setContentsMargins(16, 12, 16, 0)
        body.setSpacing(10)
        v1.addLayout(body)
        body.addWidget(QLabel(
            "基于 schtasks.exe 创建/删除 Windows 计划任务。"
            "任务触发时由 CleanerPro 自启并执行扫描清理。"))

        freq_row = QHBoxLayout()
        freq_row.addWidget(QLabel("频率:"))
        self.freq = QComboBox()
        self.freq.addItems(["DAILY", "WEEKLY", "MONTHLY"])
        freq_row.addWidget(self.freq)
        freq_row.addSpacing(20)
        freq_row.addWidget(QLabel("时间 (HH:MM):"))
        self.time = QLineEdit("03:00")
        self.time.setMaximumWidth(80)
        freq_row.addWidget(self.time)
        freq_row.addSpacing(20)
        freq_row.addWidget(QLabel("星期 (仅 WEEKLY):"))
        self.day = QLineEdit("MON")
        self.day.setMaximumWidth(60)
        freq_row.addWidget(self.day)
        freq_row.addStretch(1)
        body.addLayout(freq_row)

        btn_row = QHBoxLayout()
        self.create_btn = QPushButton("创建任务")
        self.create_btn.setObjectName("Primary")
        self.create_btn.clicked.connect(self.create_task)
        btn_row.addWidget(self.create_btn)
        self.del_btn = QPushButton("删除任务")
        self.del_btn.setObjectName("Danger")
        self.del_btn.clicked.connect(self.delete_task)
        btn_row.addWidget(self.del_btn)
        btn_row.addStretch(1)
        body.addLayout(btn_row)
        root.addWidget(c1)

        # 卡片 2:当前任务列表
        c2 = QFrame()
        c2.setObjectName("Card")
        v2 = QVBoxLayout(c2)
        v2.setContentsMargins(0, 0, 0, 16)
        v2.setSpacing(0)
        head2 = QFrame()
        head2.setObjectName("CardTitle")
        hh2 = QHBoxLayout(head2)
        hh2.setContentsMargins(16, 0, 16, 0)
        lab2 = QLabel("当前 CleanerPro 计划任务")
        lab2.setObjectName("CardTitle")
        hh2.addWidget(lab2)
        hh2.addStretch(1)
        self.refresh_list_btn = QPushButton("刷新列表")
        self.refresh_list_btn.setObjectName("Ghost")
        self.refresh_list_btn.clicked.connect(self._refresh_task_list)
        hh2.addWidget(self.refresh_list_btn)
        v2.addWidget(head2)
        self.task_list = QListWidget()
        self.task_list.setMaximumHeight(180)
        v2.addWidget(self.task_list)
        root.addWidget(c2)

        self.status = QLabel("")
        root.addWidget(self.status)
        root.addStretch(1)

    def _refresh_task_list(self):
        """查询系统中 CleanerPro 相关任务(可能多条,用户可能建过多份)。"""
        self.task_list.clear()
        try:
            out = subprocess.run(
                ["schtasks", "/Query", "/FO", "LIST", "/V"],
                capture_output=True, text=True, encoding="gbk",
                errors="ignore", timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired) as exc:
            self.task_list.addItem(QListWidgetItem(f"查询失败: {exc}"))
            return
        blocks = out.split("\n\n")
        found = 0
        for b in blocks:
            if TASK_NAME.lower() in b.lower() or "cleanerpro" in b.lower():
                found += 1
                # 取前几行展示
                snippet = "\n".join(
                    line for line in b.splitlines()
                    if line.strip())[:600]
                self.task_list.addItem(QListWidgetItem(snippet))
        if found == 0:
            self.task_list.addItem(QListWidgetItem(
                "未发现 CleanerPro 相关任务。可在上方创建。"))

    def create_task(self):
        cfg = ScheduleConfig(
            frequency=self.freq.currentText(),
            time=self.time.text().strip() or "03:00",
            day=self.day.text().strip() or None)
        ok, msg = self.scheduler.create(cfg)
        self.status.setText(("成功: " if ok else "失败: ") + msg)
        if ok:
            self._refresh_task_list()

    def delete_task(self):
        ok, msg = self.scheduler.delete(TASK_NAME)
        self.status.setText(("成功: " if ok else "失败: ") + msg)
        if ok:
            self._refresh_task_list()
