"""主窗口:左侧导航 + 右侧堆叠面板。

重构点:
  - 应用全局主题(ui.theme.apply_theme);
  - 左侧导航用 QPushButton#NavButton + QButtonGroup 实现互斥;
  - 顶部条含标题/版本/全局状态(模拟模式 toggle);
  - 底部状态栏显示最近清理时间 + 总清理字节。
"""

from datetime import datetime
import os
import sys

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (QButtonGroup, QFrame, QHBoxLayout, QLabel,
                             QMainWindow, QPushButton, QStackedWidget,
                             QStatusBar, QVBoxLayout, QWidget)

from ui.panels.clean_panel import CleanPanel
from ui.panels.disk_panel import DiskPanel
from ui.panels.log_panel import LogPanel
from ui.panels.registry_panel import RegistryPanel
from ui.panels.schedule_panel import SchedulePanel
from ui.panels.settings_panel import SettingsPanel
from ui.panels.startup_panel import StartupPanel
from ui.panels.tools_panel import ToolsPanel
from ui.theme import (CARD_BG, TOPBAR_BORDER, MODE_BADGE_SIM_BG,
                     MODE_BADGE_SIM_FG, MODE_BADGE_REAL_BG,
                     MODE_BADGE_REAL_FG)
from core.config_store import ConfigStore

APP_VERSION = "1.0.0"


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"CleanerPro · Windows 清理工具  v{APP_VERSION}")
        self.resize(1200, 760)
        self.config = ConfigStore()
        self._last_clean_text = "尚未清理"
        self._build_ui()
        # 默认进入系统清理页
        self._nav_to(0)
        # 状态栏定时刷新(显示时间,人感活)
        self._tick = QTimer(self)
        self._tick.setInterval(60_000)
        self._tick.timeout.connect(self._refresh_status)
        self._tick.start()
        self._refresh_status()

    # ---------- UI 构造 ----------
    def _build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        root.addWidget(self._build_sidebar())
        root.addWidget(self._build_main(), 1)

        # 状态栏
        sb = QStatusBar(self)
        self.setStatusBar(sb)
        self.sb_version = QLabel(f"v{APP_VERSION}")
        self.sb_clean = QLabel(self._last_clean_text)
        self.sb_time = QLabel("")
        sb.addPermanentWidget(self.sb_clean, 1)
        sb.addPermanentWidget(self.sb_time)
        sb.addPermanentWidget(self.sb_version)

    def _build_sidebar(self) -> QWidget:
        """左侧导航(深色背景)。"""
        wrap = QFrame()
        wrap.setObjectName("Sidebar")
        wrap.setFixedWidth(180)
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        brand = QLabel("CleanerPro")
        brand.setObjectName("Brand")
        v.addWidget(brand)

        # 导航按钮组(互斥单选)
        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)
        self._nav_btns = []
        nav_items = [
            ("系统清理", 0),
            ("注册表清理", 1),
            ("启动项管理", 2),
            ("磁盘分析", 3),
            ("工具箱", 4),
            ("计划任务", 5),
            ("日志 / 回滚", 6),
            ("设置", 7),
        ]
        for label, idx in nav_items:
            btn = QPushButton(label)
            btn.setObjectName("NavButton")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, i=idx: self._nav_to(i))
            self._nav_group.addButton(btn)
            self._nav_btns.append(btn)
            v.addWidget(btn)

        v.addStretch(1)
        return wrap

    def _build_main(self) -> QWidget:
        """右侧主区:顶部条 + 堆叠面板。"""
        wrap = QWidget()
        wrap.setObjectName("MainArea")
        v = QVBoxLayout(wrap)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # 顶部条
        top = QFrame()
        top.setFixedHeight(56)
        top.setStyleSheet(
            f"background: {CARD_BG}; border-bottom: 1px solid {TOPBAR_BORDER};")
        h = QHBoxLayout(top)
        h.setContentsMargins(20, 0, 20, 0)
        self.title_label = QLabel("系统清理")
        self.title_label.setStyleSheet(
            "font-size: 18px; font-weight: 600; color: #1D2129;")
        h.addWidget(self.title_label)
        h.addStretch(1)

        # 全局模式提示条
        self.mode_label = QLabel()
        self.mode_label.setStyleSheet(
            f"color: {MODE_BADGE_REAL_FG}; font-weight: 600; padding: 5px 14px;"
            f"background: {MODE_BADGE_REAL_BG}; border-radius: 14px;")
        h.addWidget(self.mode_label)
        self._refresh_mode_label()

        v.addWidget(top)

        # 堆叠面板
        self.stack = QStackedWidget()
        self.clean_panel = CleanPanel()
        self.clean_panel.set_simulate(self.config.get("simulate", False))
        self.clean_panel.clean_finished.connect(self._on_clean_finished)

        self.stack.addWidget(self.clean_panel)        # 0
        self.stack.addWidget(RegistryPanel())          # 1
        self.stack.addWidget(StartupPanel())           # 2
        self.stack.addWidget(DiskPanel())              # 3
        self.stack.addWidget(ToolsPanel())             # 4
        self.stack.addWidget(SchedulePanel())          # 5
        self.stack.addWidget(LogPanel())               # 6
        settings = SettingsPanel()
        settings.changed.connect(self._on_settings_changed)
        self.stack.addWidget(settings)                 # 7
        self.settings_panel = settings
        # 清理完成 + 占用中文件信号
        self.clean_panel.locked_files_found.connect(
            self._on_locked_files)

        v.addWidget(self.stack, 1)
        return wrap

    # ---------- 行为 ----------
    def _nav_to(self, idx: int):
        """切换右侧面板 + 更新导航高亮 + 标题。"""
        if 0 <= idx < self.stack.count():
            self.stack.setCurrentIndex(idx)
        if 0 <= idx < len(self._nav_btns):
            self._nav_btns[idx].setChecked(True)
        titles = ["系统清理", "注册表清理", "启动项管理", "磁盘分析",
                  "工具箱", "计划任务", "日志 / 回滚", "设置"]
        if 0 <= idx < len(titles):
            self.title_label.setText(titles[idx])

    def _on_settings_changed(self, key: str, value):
        """设置页修改后实时同步到相关模块。"""
        if key == "simulate":
            self.clean_panel.set_simulate(bool(value))
        elif key == "max_workers":
            self.clean_panel.set_max_workers(int(value))
        elif key == "permanent":
            self.clean_panel.set_permanent(bool(value))
        elif key == "exclude_rules":
            self.clean_panel.set_exclude_rules(value)
        elif key == "auto_update":
            pass
        self._refresh_mode_label()

    def _on_locked_files(self, locked: list):
        """清理发现占用中文件 → 询问是否安排到下次启动时删除。"""
        if not locked:
            return
        from PyQt5.QtWidgets import QMessageBox
        paths = [it[0] for it in locked][:200]  # 限制弹窗长度
        ret = QMessageBox.question(
            self, "部分文件被占用",
            f"有 {len(locked)} 个文件被进程占用(无法立即删除)。\n"
            f"是否安排到下次启动时由系统删除?\n\n"
            f"前 5 项:\n" + "\n".join(paths[:5]) +
            ("\n..." if len(paths) > 5 else ""),
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.Yes)
        if ret != QMessageBox.Yes:
            return
        from core.reboot_delete import schedule_delete_on_reboot
        ok, fail = schedule_delete_on_reboot([it[0] for it in locked])
        QMessageBox.information(
            self, "已安排",
            f"已安排 {ok} 项到下次启动时删除;失败 {fail} 项\n"
            f"(可在'日志/回滚'面板查看与取消)")

    def _refresh_mode_label(self):
        """顶部模式 badge。"""
        sim = self.config.get("simulate", False)
        self.mode_label.setText("模拟删除" if sim else "真实删除")
        if sim:
            bg, fg = MODE_BADGE_SIM_BG, MODE_BADGE_SIM_FG
        else:
            bg, fg = MODE_BADGE_REAL_BG, MODE_BADGE_REAL_FG
        self.mode_label.setStyleSheet(
            f"color: {fg}; font-weight: 600; padding: 5px 14px;"
            f"background: {bg}; border-radius: 14px;")

    def _on_clean_finished(self, freed_bytes: int, deleted: int,
                            failed: int):
        """清理完成后刷新状态栏最近清理信息。"""
        ts = datetime.now().strftime("%Y-%m-%d %H:%M")
        self._last_clean_text = (
            f"最近清理: {ts}  释放 {_fmt(freed_bytes)}  "
            f"删除 {deleted} 项  失败 {failed} 项")
        self.sb_clean.setText(self._last_clean_text)

    def _refresh_status(self):
        self.sb_time.setText(datetime.now().strftime("%Y-%m-%d %H:%M"))


def _fmt(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def main() -> int:
    from PyQt5.QtWidgets import QApplication
    from ui.theme import apply_theme
    app = QApplication(sys.argv)
    app.setApplicationName("CleanerPro")
    apply_theme(app)
    w = MainWindow()
    w.show()
    return app.exec_()


if __name__ == "__main__":
    sys.exit(main())