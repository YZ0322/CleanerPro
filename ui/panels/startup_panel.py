"""启动项管理面板

对应设计文档"启动项管理面板":
  - 表格列出启动项(复选框、名称、来源、命令、状态、操作)。
  - 支持单行启用 / 禁用 / 删除,以及按勾选批量禁用 / 启用。
  - 操作结果给出明确反馈(成功 / 失败原因)。
"""

from PyQt5.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QPushButton,
                             QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from core.startup import StartupManager


class StartupPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.manager = StartupManager()
        self.result = None
        self._build_ui()

    def _build_ui(self):
        from PyQt5.QtWidgets import QFrame, QLineEdit
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        head = QHBoxLayout()
        title = QLabel("启动项管理")
        title.setObjectName("Header")
        head.addWidget(title)
        head.addStretch(1)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("搜索名称/命令…")
        self.search_edit.textChanged.connect(self._apply_filter)
        self.search_edit.setMaximumWidth(220)
        head.addWidget(self.search_edit)
        self.refresh_btn = QPushButton("刷新")
        self.refresh_btn.setObjectName("Primary")
        self.refresh_btn.clicked.connect(self.refresh)
        head.addWidget(self.refresh_btn)
        root.addLayout(head)

        # 批量操作栏
        batch = QHBoxLayout()
        self.disable_sel_btn = QPushButton("禁用选中")
        self.disable_sel_btn.setObjectName("Warn")
        self.disable_sel_btn.clicked.connect(self.disable_selected)
        self.enable_sel_btn = QPushButton("启用选中")
        self.enable_sel_btn.clicked.connect(self.enable_selected)
        self.del_sel_btn = QPushButton("删除选中")
        self.del_sel_btn.setObjectName("Danger")
        self.del_sel_btn.clicked.connect(self.delete_selected)
        batch.addWidget(self.disable_sel_btn)
        batch.addWidget(self.enable_sel_btn)
        batch.addWidget(self.del_sel_btn)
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
        chh.addWidget(QLabel("启动项列表"))
        chh.addStretch(1)
        v1.addWidget(c1_head)
        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["", "名称", "来源", "命令", "状态", "操作"])
        self.table.setColumnWidth(0, 30)
        self.table.setColumnWidth(1, 160)
        self.table.setColumnWidth(2, 120)
        self.table.setColumnWidth(3, 380)
        self.table.setColumnWidth(4, 70)
        v1.addWidget(self.table, 1)
        root.addWidget(c1, 1)

        self.status = QLabel("")
        root.addWidget(self.status)

    def _apply_filter(self):
        """按搜索词隐藏不匹配行(不删除,仅 hide)。"""
        kw = self.search_edit.text().strip().lower()
        for row in range(self.table.rowCount()):
            name = (self.table.item(row, 1).text() if self.table.item(row, 1) else "")
            cmd = (self.table.item(row, 3).text() if self.table.item(row, 3) else "")
            visible = (not kw) or (kw in name.lower()) or (kw in cmd.lower())
            self.table.setRowHidden(row, not visible)

    # ---- 数据加载 ----

    def refresh(self):
        self.result = self.manager.list_items()
        self.table.setRowCount(0)
        for it in self.result.items:
            row = self.table.rowCount()
            self.table.insertRow(row)
            # 复选框
            cb = QCheckBox()
            self.table.setCellWidget(row, 0, cb)
            self.table.setItem(row, 1, QTableWidgetItem(it.name))
            self.table.setItem(row, 2, QTableWidgetItem(it.source))
            self.table.setItem(row, 3, QTableWidgetItem(it.command))
            self.table.setItem(row, 4, QTableWidgetItem(
                "已启用" if it.enabled else "已禁用"))
            btn = QPushButton("禁用" if it.enabled else "启用")
            btn.setObjectName("Warn" if it.enabled else "Primary")
            btn.clicked.connect(lambda _c, r=row: self._toggle(r))
            self.table.setCellWidget(row, 5, btn)
        self.status.setText(
            f"共 {len(self.result.items)} 项, "
            f"{len(self.result.errors)} 个错误(需管理员权限)")

    # ---- 单行操作 ----

    def _toggle(self, row: int):
        it = self.result.items[row]
        if it.enabled:
            ok = self.manager.disable(it)
        else:
            ok = self.manager.enable(it)
        if ok:
            # 状态直接本地翻转,避免二次刷新闪烁;下次 refresh 以注册表为准
            it.enabled = not it.enabled
            self._set_status_cell(row, it.enabled)
            self.status.setText(
                f"已{'禁用' if not it.enabled else '启用'}: {it.name}")
        else:
            self.status.setText(
                f"操作失败: {it.name}(需管理员权限,且路径/注册表可写)")
            self.refresh()  # 失败时刷新以同步真实状态

    def _set_status_cell(self, row: int, enabled: bool):
        self.table.setItem(row, 4, QTableWidgetItem(
            "已启用" if enabled else "已禁用"))
        btn = self.table.cellWidget(row, 5)
        if isinstance(btn, QPushButton):
            btn.setText("禁用" if enabled else "启用")
            btn.setObjectName("Warn" if enabled else "Primary")

    def _delete(self, row: int):
        it = self.result.items[row]
        if self.manager.delete(it):
            self.status.setText(f"已删除: {it.name}")
        else:
            self.status.setText(f"删除失败: {it.name}(需管理员权限)")
        self.refresh()

    # ---- 批量操作 ----

    def _selected_items(self):
        selected = []
        for row in range(self.table.rowCount()):
            cb = self.table.cellWidget(row, 0)
            if isinstance(cb, QCheckBox) and cb.isChecked():
                selected.append((row, self.result.items[row]))
        return selected

    def disable_selected(self):
        sel = self._selected_items()
        if not sel:
            self.status.setText("未勾选任何项")
            return
        items = [it for _, it in sel]
        ok, fail = self.manager.disable_all(items)
        verb = "禁用"
        for _, it in sel:
            it.enabled = False
            self._set_status_cell(_, False)
        self.status.setText(
            f"已{verb} {ok} 项" + (f", {fail} 项失败(需管理员权限)" if fail else ""))

    def enable_selected(self):
        sel = self._selected_items()
        if not sel:
            self.status.setText("未勾选任何项")
            return
        items = [it for _, it in sel]
        ok, fail = self.manager.enable_all(items)
        for _, it in sel:
            it.enabled = True
            self._set_status_cell(_, True)
        self.status.setText(
            f"已启用 {ok} 项" + (f", {fail} 项失败(需管理员权限)" if fail else ""))

    def delete_selected(self):
        sel = self._selected_items()
        if not sel:
            self.status.setText("未勾选任何项")
            return
        ok = 0
        for _, it in sel:
            if self.manager.delete(it):
                ok += 1
        self.status.setText(f"已删除 {ok}/{len(sel)} 项")
        self.refresh()
