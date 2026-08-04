"""设置面板。

设计:
  - 卡片化布局:全局选项卡 + 白名单/排除规则卡 + 关于卡。
  - 任何修改都通过 changed 信号即时通知主窗,主窗同步到业务模块。
  - 白名单支持单条新增 / 删除(glob 模式),实时持久化到 config/settings.json。
  - 模拟/真实删除 toggle:用对象名 Ghost 的 checkable 按钮,蓝色徽章在主窗顶部条显示。
"""

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QFrame, QHBoxLayout, QInputDialog,
                             QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QSpinBox, QVBoxLayout,
                             QWidget)

from core.config_store import ConfigStore
from ui.theme import GRAY_500, GRAY_600, GRAY_900, PRIMARY


def _card(title: str, parent_layout: QVBoxLayout) -> QFrame:
    """生成一个白底卡片(带标题条)。"""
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


class SettingsPanel(QWidget):
    changed = pyqtSignal(str, object)  # (key, value)

    def __init__(self, config: ConfigStore = None):
        super().__init__()
        self.config = config or ConfigStore()
        self._build_ui()
        self._load_from_config()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 20)
        root.setSpacing(14)

        # ===== 卡片 1:全局选项 =====
        c1 = _card("全局选项", root)
        v1 = QVBoxLayout()
        v1.setContentsMargins(16, 12, 16, 0)
        v1.setSpacing(10)
        c1.layout().addLayout(v1)

        # 模拟删除
        self.simulate_cb = QCheckBox("启用模拟删除(演练,不真删)")
        self.simulate_cb.toggled.connect(
            lambda v: self._emit("simulate", v))
        v1.addWidget(self.simulate_cb)

        # 自动检查更新
        self.autoupdate_cb = QCheckBox("启动时自动检查更新")
        self.autoupdate_cb.toggled.connect(
            lambda v: self._emit("auto_update", v))
        v1.addWidget(self.autoupdate_cb)

        # 保护 Windows 关键路径
        self.protect_windows_cb = QCheckBox("保护 Windows 关键路径(强烈建议开启)")
        self.protect_windows_cb.toggled.connect(
            lambda v: self._emit("protect_windows", v))
        v1.addWidget(self.protect_windows_cb)

        # 永久删除(物理删除,失败不送回收站)
        self.permanent_cb = QCheckBox("永久删除(失败不再回退回收站)")
        self.permanent_cb.toggled.connect(
            lambda v: self._emit("permanent", v))
        v1.addWidget(self.permanent_cb)

        # 并行线程数
        row = QHBoxLayout()
        row.addWidget(QLabel("并行删除线程数(0=自动):"))
        self.max_workers_sp = QSpinBox()
        self.max_workers_sp.setRange(0, 64)
        self.max_workers_sp.valueChanged.connect(
            lambda v: self._emit("max_workers", v))
        row.addWidget(self.max_workers_sp)
        row.addStretch(1)
        v1.addLayout(row)

        # 日志保留
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("日志保留天数:"))
        self.retention_sp = QSpinBox()
        self.retention_sp.setRange(1, 365)
        self.retention_sp.valueChanged.connect(
            lambda v: self._emit("log_retention_days", v))
        row2.addWidget(self.retention_sp)
        row2.addStretch(1)
        v1.addLayout(row2)

        # ===== 卡片 2:白名单 =====
        c2 = _card("白名单 / 排除规则 (glob 模式)", root)
        v2 = QVBoxLayout()
        v2.setContentsMargins(16, 12, 16, 0)
        v2.setSpacing(8)
        c2.layout().addLayout(v2)

        v2.addWidget(QLabel(
            "匹配的文件/目录会被自动跳过。\n"
            "示例:C:\\Users\\me\\Documents\\**    *.docx    D:\\projects\\**"))

        self.exclude_list = QListWidget()
        self.exclude_list.setMaximumHeight(180)
        v2.addWidget(self.exclude_list)

        add_row = QHBoxLayout()
        self.add_edit = QLineEdit()
        self.add_edit.setPlaceholderText("输入 glob 模式,Enter 添加")
        self.add_edit.returnPressed.connect(self._on_add_rule)
        add_row.addWidget(self.add_edit, 1)
        self.add_btn = QPushButton("添加")
        self.add_btn.setObjectName("Primary")
        self.add_btn.clicked.connect(self._on_add_rule)
        add_row.addWidget(self.add_btn)
        v2.addLayout(add_row)

        btn_row = QHBoxLayout()
        self.del_btn = QPushButton("删除选中")
        self.del_btn.setObjectName("Danger")
        self.del_btn.clicked.connect(self._on_del_rule)
        btn_row.addWidget(self.del_btn)
        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setObjectName("Ghost")
        self.reset_btn.clicked.connect(self._on_reset_rules)
        btn_row.addWidget(self.reset_btn)
        btn_row.addStretch(1)
        v2.addLayout(btn_row)

        # ===== 卡片 3:关于 =====
        c3 = _card("关于", root)
        v3 = QVBoxLayout()
        v3.setContentsMargins(16, 12, 16, 0)
        v3.setSpacing(6)
        c3.layout().addLayout(v3)

        v3.addWidget(QLabel("CleanerPro · Windows 清理工具  v1.0.0"))
        v3.addWidget(QLabel(
            "清理逻辑纯本地运行,删除前会优先物理删除,失败回退到回收站(可在全局选项关闭)。"))
        v3.addWidget(QLabel(
            "对占用中无法立即删除的文件,清理完成后会询问是否安排到下次启动时删除。"))

        # 占用清空按钮
        from core.recovery import RecoveryManager
        purge_row = QHBoxLayout()
        purge_btn = QPushButton("清理旧回滚记录(>30 天)")
        purge_btn.setObjectName("Ghost")
        purge_btn.clicked.connect(self._on_purge_backups)
        purge_row.addWidget(purge_btn)
        purge_row.addStretch(1)
        v3.addLayout(purge_row)

        root.addStretch(1)

    # ---------- 行为 ----------
    def _emit(self, key: str, value):
        self.config.set(key, value)
        self.changed.emit(key, value)

    def _load_from_config(self):
        # 阻断信号防止初始化时触发保存
        for w in (self.simulate_cb, self.autoupdate_cb,
                  self.protect_windows_cb, self.permanent_cb,
                  self.max_workers_sp, self.retention_sp):
            try:
                w.blockSignals(True)
            except AttributeError:
                pass
        self.simulate_cb.setChecked(self.config.get("simulate", False))
        self.autoupdate_cb.setChecked(self.config.get("auto_update", False))
        self.protect_windows_cb.setChecked(
            self.config.get("protect_windows", True))
        self.permanent_cb.setChecked(self.config.get("permanent", False))
        self.max_workers_sp.setValue(int(self.config.get("max_workers", 0)))
        self.retention_sp.setValue(
            int(self.config.get("log_retention_days", 30)))
        for w in (self.simulate_cb, self.autoupdate_cb,
                  self.protect_windows_cb, self.permanent_cb,
                  self.max_workers_sp, self.retention_sp):
            try:
                w.blockSignals(False)
            except AttributeError:
                pass

        self._reload_rules()

    def _reload_rules(self):
        self.exclude_list.clear()
        for rule in self.config.get("exclude_rules", []):
            it = QListWidgetItem(rule)
            self.exclude_list.addItem(it)

    def _on_add_rule(self):
        pattern = self.add_edit.text().strip()
        if not pattern:
            return
        if self.config.add_exclude(pattern):
            self.add_edit.clear()
            self._reload_rules()
            QMessageBox.information(self, "已添加", f"已加入白名单:\n{pattern}")
        else:
            QMessageBox.information(self, "已存在", "该规则已存在于白名单中")

    def _on_del_rule(self):
        items = self.exclude_list.selectedItems()
        if not items:
            return
        for it in items:
            self.config.remove_exclude(it.text())
        self._reload_rules()

    def _on_reset_rules(self):
        if QMessageBox.question(
                self, "恢复默认",
                "将白名单恢复为默认(保护 Windows / Program Files)？",
                QMessageBox.Yes | QMessageBox.No) != QMessageBox.Yes:
            return
        from core.config_store import DEFAULTS
        self.config.update_exclude_rules(list(DEFAULTS["exclude_rules"]))
        self._reload_rules()

    def _on_purge_backups(self):
        from core.recovery import RecoveryManager
        mgr = RecoveryManager()
        n = mgr.purge_backups(keep_days=30)
        QMessageBox.information(self, "完成", f"已清理 {n} 条过期回滚记录")