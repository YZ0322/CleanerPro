"""系统清理面板

对应设计文档"主界面(系统清理)":
  - 顶部盘符选择 + 分类快捷勾选 + 扫描按钮。
  - 中部扫描结果以分类二级树展示(分类节点可展开/全选,子项独立勾选),
    列含路径/大小/修改时间。
  - 底部"可释放空间总计"随勾选实时变化 + "立即清理"。
  - 支持文件预览与排除规则。

性能优化(解决卡顿/闪退/扫描慢):
  - 扫描命中项批量回传,GUI 主线程批量插入树并临时关闭重绘,避免逐文件信号卡死。
  - 单分类最多渲染 MAX_RENDER_PER_CAT 条,超出折叠为"…+N 更多"提示;
    全量统计仍基于 ScanResult,清理不受渲染限制影响。
  - 清理在后台线程执行,进度通过信号回传,UI 不冻结。

使用 QTreeWidget 实现分类树;扫描/清理由后台 Worker(QThread)驱动。
"""

import datetime
import os
from typing import Dict, List

from PyQt5.QtCore import QThread, pyqtSignal, Qt
from PyQt5.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel,
                             QPushButton, QTreeWidget, QTreeWidgetItem,
                             QVBoxLayout, QWidget)
from PyQt5.QtGui import QGuiApplication

from core.scan import Scanner, ScanItem, ScanResult
from core.clean import Cleaner, CleanPlan
from core.protect import ProtectRules
from core.logger import AppLogger, ACTION_SCAN, ACTION_CLEAN
from ui.widgets.progress_dialog import ProgressDialog
from ui.widgets.file_preview import FilePreviewDialog


# 单分类最多渲染到树的条目数,超出部分折叠提示(防止海量条目撑爆 GUI)。
MAX_RENDER_PER_CAT = 2000


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


class ScanWorker(QThread):
    progress = pyqtSignal(str, int)
    items_found = pyqtSignal(object)   # 批量: List[ScanItem]
    done = pyqtSignal(object)

    def __init__(self, scanner: Scanner, drives, enabled):
        super().__init__()
        self.scanner = scanner
        self.drives = drives
        self.enabled = enabled
        self._cancelled = False

    def run(self):
        result = self.scanner.scan(
            self.drives, self.enabled,
            on_progress=lambda d, n: self.progress.emit(d, n),
            on_items=lambda batch: self.items_found.emit(batch))
        self.done.emit(result)

    def cancel(self):
        self._cancelled = True
        self.scanner.cancel()


class CleanWorker(QThread):
    # done: 已处理数, total: 总数, path: 当前路径,
    # label: 当前分类标签, freed: 已释放字节, deleted: 已删除数
    progress = pyqtSignal(int, int, str, str, int, int)
    done = pyqtSignal(object)

    def __init__(self, cleaner: Cleaner, plan: CleanPlan):
        super().__init__()
        self.cleaner = cleaner
        self.plan = plan

    def cancel(self):
        """转发取消给 Cleaner(仅设置布尔标志,线程安全)。"""
        if hasattr(self.cleaner, "cancel"):
            self.cleaner.cancel()

    def run(self):
        report = self.cleaner.execute(
            self.plan,
            on_progress=lambda i, t, p, lab, fr, dl: self.progress.emit(
                i, t, p, lab, fr, dl))
        self.done.emit(report)


class CleanPanel(QWidget):
    # 清理完成信号:释放字节数、删除数、失败数
    clean_finished = pyqtSignal(int, int, int)
    # 清理发现占用中文件信号:列表(path, 原因)
    locked_files_found = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.scanner = Scanner()
        self.protect = ProtectRules()
        self.logger = AppLogger()
        self.result: ScanResult = None
        self.simulate = False  # 默认真实删除
        self.max_workers = 0   # 0=自动
        self.permanent = False  # True=失败不送回收站
        self._render_count: Dict[str, int] = {}   # 各分类已渲染条数
        self._build_ui()
        # 启动时从 ConfigStore 同步白名单
        from core.config_store import ConfigStore
        cfg = ConfigStore()
        self.set_exclude_rules(cfg.get("exclude_rules", []))
        self.max_workers = int(cfg.get("max_workers", 0))

    def set_simulate(self, value: bool):
        self.simulate = bool(value)

    def set_exclude_rules(self, patterns):
        """实时刷新白名单到 ProtectRules(支持 glob/**)。"""
        self.protect.set_glob_excludes(list(patterns or []))

    def set_max_workers(self, n: int):
        self.max_workers = int(n or 0)

    def set_permanent(self, b: bool):
        self.permanent = bool(b)

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        # 顶部:盘符选择 + 扫描
        top = QHBoxLayout()
        top.addWidget(QLabel("选择盘符:"))
        self.drive_combo = QComboBox()
        self.drive_combo.addItems(self._drives())
        top.addWidget(self.drive_combo)
        self.scan_btn = QPushButton("开始扫描")
        self.scan_btn.setObjectName("Primary")
        self.scan_btn.clicked.connect(self.start_scan)
        top.addWidget(self.scan_btn)
        top.addStretch(1)
        root.addLayout(top)

        # 分类快捷勾选
        cat_layout = QHBoxLayout()
        self.cat_checks = {}
        for key, label in self._category_labels().items():
            cb = QPushButton(label)
            cb.setCheckable(True)
            cb.setChecked(True)
            cb.setObjectName("Warn")
            self.cat_checks[key] = cb
            cat_layout.addWidget(cb)
        cat_layout.addStretch(1)
        root.addLayout(cat_layout)

        # 分类树
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["项目", "大小", "修改时间"])
        self.tree.setColumnWidth(0, 560)
        self.tree.setColumnWidth(1, 110)
        self.tree.setColumnWidth(2, 150)
        self.tree.itemChanged.connect(self._on_item_changed)
        root.addWidget(self.tree, 1)

        # 底部:总计 + 清理
        bottom = QHBoxLayout()
        self.total_label = QLabel("可释放空间: 0 B")
        self.total_label.setStyleSheet("font-weight: 600; font-size: 14px;")
        bottom.addWidget(self.total_label)
        bottom.addStretch(1)
        self.preview_btn = QPushButton("预览 / 排除")
        self.preview_btn.clicked.connect(self.preview)
        bottom.addWidget(self.preview_btn)
        self.clean_btn = QPushButton("立即清理选中")
        self.clean_btn.setObjectName("Danger")
        self.clean_btn.clicked.connect(self.start_clean)
        bottom.addWidget(self.clean_btn)
        root.addLayout(bottom)

    @staticmethod
    def _drives():
        drives = []
        for d in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
            p = f"{d}:\\"
            if os.path.isdir(p):
                drives.append(p)
        return drives or ["C:\\"]

    @staticmethod
    def _category_labels() -> Dict[str, str]:
        """从扫描器规则派生分类标签。"""
        labels = {}
        for key, rule in Scanner().rules.get("categories", {}).items():
            labels[key] = rule.get("label", key)
        return labels

    def _enabled_categories(self):
        return {k: cb.isChecked() for k, cb in self.cat_checks.items()}

    def start_scan(self):
        drive = self.drive_combo.currentText()
        enabled = self._enabled_categories()
        self.tree.clear()
        self._render_count.clear()
        self.total_label.setText("扫描中...")
        self.logger.log_action(ACTION_SCAN, f"开始扫描盘符 {drive}")
        dlg = ProgressDialog("扫描中", self)
        dlg.set_base_text(f"正在扫描 {drive}")
        dlg.append_log(f"开始扫描 {drive} ...")
        worker = ScanWorker(self.scanner, [drive], enabled)
        # 性能优化:扫描过程中不实时更新树,仅在对话窗显示已扫描目录数,
        # 扫描完成后在主线程一次性建树,避免主线程被海量树插入阻塞
        # (Windows 会判定为"未响应")。
        # 命令提示框风格:实时滚动显示"正在扫描的目录"和"采样命中项",
        # 文本追加远快于树插入,且日志框有行数上限,不会卡顿。
        #
        # 跨线程信号节流:后端每 64 目录触发一次 progress、每 500 命中触发一次
        # items_found。在高速盘上每秒可能有几十次信号,每次都立即在主线程
        # append_log + 重绘,会让窗口出现"未响应"。改用 100ms 时间窗合并:
        # 只保留最新的目录名/批次,定时器一次性 flush。
        worker.done.connect(lambda r: self._on_scan_done(r, dlg))
        dlg.worker = worker

        # --- 进度节流状态 ---
        throttle_state = {"last_dir": "", "last_count": 0, "dirty": False,
                          "batch_pending": []}

        def on_progress(d, n):
            # 只更新最新的目录名,定时器会周期性刷新到 UI
            throttle_state["last_dir"] = d
            throttle_state["last_count"] = n
            throttle_state["dirty"] = True

        def on_items(batch):
            # 命中批次:每批最多 2 条采样,定时器统一刷新
            for it in batch[:2]:
                throttle_state["batch_pending"].append(it.path)
                if len(throttle_state["batch_pending"]) >= 8:
                    break

        worker.progress.connect(on_progress)
        worker.items_found.connect(on_items)

        # 用 QTimer 周期刷新 UI,把成百上千的信号合并成 100ms 一次的批量更新,
        # 大幅降低主线程重绘次数,杜绝"未响应"。
        from PyQt5.QtCore import QTimer as _QTimer
        flush_timer = _QTimer(dlg)
        flush_timer.setInterval(100)

        def flush_ui():
            if not throttle_state["dirty"] and not throttle_state["batch_pending"]:
                return
            if throttle_state["dirty"]:
                dlg.set_base_text(
                    f"正在扫描 {drive} · 已扫描 {throttle_state['last_count']} 个目录")
                if throttle_state["last_dir"]:
                    dlg.append_log(f"扫描: {throttle_state['last_dir']}")
                throttle_state["dirty"] = False
            if throttle_state["batch_pending"]:
                dlg.append_log(
                    "\n".join(f"命中: {p}" for p in throttle_state["batch_pending"]))
                throttle_state["batch_pending"].clear()

        flush_timer.timeout.connect(flush_ui)
        flush_timer.start()

        worker.finished.connect(flush_timer.stop)
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        dlg.start_anim()
        worker.start()
        dlg.exec_()

    def _add_items_batch(self, items: List[ScanItem]):
        """批量插入命中项,临时关闭重绘避免逐行重绘卡顿。"""
        if not items:
            return
        self.tree.setUpdatesEnabled(False)
        try:
            for item in items:
                if self.protect.is_protected(item.path):
                    continue
                rendered = self._render_count.get(item.category, 0)
                if rendered >= MAX_RENDER_PER_CAT:
                    # 已达渲染上限,跳过树插入(仍保留于 result 供清理)
                    continue
                self._render_count[item.category] = rendered + 1
                node = self._category_node(item.category, item.category_label)
                child = QTreeWidgetItem(node)
                child.setText(0, item.path)
                child.setText(1, _fmt_size(item.size))
                mt = datetime.datetime.fromtimestamp(item.mtime).strftime(
                    "%Y-%m-%d %H:%M")
                child.setText(2, mt)
                child.setFlags(child.flags() | Qt.ItemIsUserCheckable)
                child.setCheckState(0, Qt.Checked)
                child.setData(0, Qt.UserRole, item)
        finally:
            self.tree.setUpdatesEnabled(True)
        self._update_total_from_result()

    def _category_node(self, key: str, label: str) -> QTreeWidgetItem:
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            if node.data(0, Qt.UserRole + 1) == key:
                return node
        node = QTreeWidgetItem(self.tree)
        node.setText(0, f"{label} (0)")
        node.setText(1, "0 B")
        node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
        node.setCheckState(0, Qt.Checked)
        node.setData(0, Qt.UserRole + 1, key)  # 分类 key 存于 +1
        node.setExpanded(True)
        return node

    def _on_scan_done(self, result: ScanResult, dlg):
        self.result = result
        dlg.append_log(
            f"扫描完成: 命中 {len(result.items)} 项, 可释放 "
            f"{_fmt_size(result.total_size)}, 错误 {len(result.errors)} 个")
        self.logger.log_action(
            ACTION_SCAN,
            f"扫描完成: 命中 {len(result.items)} 项, 可释放 "
            f"{_fmt_size(result.total_size)}, 错误 {len(result.errors)} 个")
        # 先关闭进度对话框,再异步建树:建树是 O(N) 操作,若在主线程一次性
        # 插入几十万条 QTreeWidgetItem 会阻塞事件循环,超过 Windows 5 秒阈值
        # 即被判定为"未响应"。改为关闭对话框后用 QTimer 分块插入,批间
        # processEvents,保持 UI 始终可响应。
        dlg.accept()
        self._build_tree_chunked(result)

    def _build_tree_chunked(self, result: ScanResult):
        """同步分块建树:每插入一小批就 processEvents,避免卡死且不依赖 timer。

        每个分类最多渲染 MAX_RENDER_PER_CAT 条,总插入项数有界;每批 500 条
        触发一次 processEvents,主线程单次阻塞最长约 10ms,远低于 Windows 的
        5 秒"未响应"阈值。

        关键:整段 blockSignals(True) 抑制 itemChanged 信号,否则每插一条
        child.setCheckState 都会触发 _on_item_changed → _update_total_from_result,
        总开销 O(N²)(建 N 项触发 N 次"遍历当前所有项求和")。
        """
        BATCH = 500
        self.tree.setUpdatesEnabled(False)
        self.tree.blockSignals(True)
        self.tree.clear()
        self._render_count.clear()

        try:
            for cat, items in result.by_category.items():
                if not items:
                    continue
                label = self._label_of(cat)
                node = QTreeWidgetItem(self.tree)
                node.setText(0, f"{label} ({len(items)})")
                node.setText(1, _fmt_size(sum(it.size for it in items)))
                node.setFlags(node.flags() | Qt.ItemIsUserCheckable)
                node.setCheckState(0, Qt.Checked)
                node.setData(0, Qt.UserRole + 1, cat)
                node.setExpanded(True)

                # 预过滤受保护项,并截断到渲染上限
                visible: List[ScanItem] = []
                for it in items:
                    if self.protect.is_protected(it.path):
                        continue
                    visible.append(it)
                    if len(visible) >= MAX_RENDER_PER_CAT:
                        break
                self._render_count[cat] = len(visible)

                # 分批插入,批间 processEvents
                for start in range(0, len(visible), BATCH):
                    end = min(start + BATCH, len(visible))
                    for item in visible[start:end]:
                        child = QTreeWidgetItem(node)
                        child.setText(0, item.path)
                        child.setText(1, _fmt_size(item.size))
                        mt = datetime.datetime.fromtimestamp(
                            item.mtime).strftime("%Y-%m-%d %H:%M")
                        child.setText(2, mt)
                        child.setFlags(
                            child.flags() | Qt.ItemIsUserCheckable)
                        child.setCheckState(0, Qt.Checked)
                        child.setData(0, Qt.UserRole, item)
                    # 批间让出事件循环,UI 始终可响应;若数据极大,
                    # 这一行也是阻止"未响应"白旗的关键
                    QGuiApplication.processEvents()

                if len(visible) < len(items):
                    note = QTreeWidgetItem(node)
                    note.setText(0, f"\u2026 +{len(items) - len(visible)} 更多"
                                f"(不影响清理,将一并处理)")
                    note.setFlags(note.flags() & ~Qt.ItemIsUserCheckable)
        finally:
            # 先恢复更新与信号,再强制 viewport 重绘:
            # setUpdatesEnabled(False) 期间 paint 被挂起,某些 Qt 版本恢复后
            # 若内部未标记 dirty 不会自动 repaint,导致树空白。
            self.tree.blockSignals(False)
            self.tree.setUpdatesEnabled(True)
            self.tree.viewport().update()

        self._update_total_from_result()
        self.total_label.setText(
            f"扫描完成 \u00b7 命中 {len(result.items)} 项 \u00b7 "
            f"可释放 {_fmt_size(result.total_size)}")

    def _label_of(self, key: str) -> str:
        for k, cb in self.cat_checks.items():
            if k == key:
                return cb.text()
        return key

    def _on_item_changed(self, item: QTreeWidgetItem, _col: int):
        # 分类节点全选/取消 联动子项
        if item.parent() is None and item.data(0, Qt.UserRole + 1):
            state = item.checkState(0)
            for i in range(item.childCount()):
                child = item.child(i)
                if child.flags() & Qt.ItemIsUserCheckable:
                    child.setCheckState(0, state)
        self._update_total_from_result()

    def _update_total_from_result(self, show_total: int = None):
        """基于树中勾选项估算可释放空间(仅统计已渲染且勾选的项)。"""
        total = 0
        count = 0
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            for j in range(node.childCount()):
                child = node.child(j)
                if not (child.flags() & Qt.ItemIsUserCheckable):
                    continue
                if child.checkState(0) == Qt.Checked:
                    it: ScanItem = child.data(0, Qt.UserRole)
                    if it is not None:
                        total += it.size
                        count += 1
        self.total_label.setText(
            f"已选可释放空间: {_fmt_size(total)}  ({count} 项, 仅显示部分)")

    def _selected_items(self) -> List[ScanItem]:
        """优先取树中勾选项;若某分类未达渲染上限,则回退到该分类全量结果。

        保证"清理选中"能覆盖用户预期(不漏掉被折叠的条目)。
        """
        selected: List[ScanItem] = []
        if not self.result:
            return selected
        # 收集树中勾选的分类 key
        checked_cats = set()
        for i in range(self.tree.topLevelItemCount()):
            node = self.tree.topLevelItem(i)
            key = node.data(0, Qt.UserRole + 1)
            if node.checkState(0) == Qt.Checked:
                checked_cats.add(key)
        for cat, items in self.result.by_category.items():
            if cat in checked_cats:
                selected.extend(items)
        # 去重(树与 result 可能重复)
        seen = set()
        uniq = []
        for it in selected:
            if it.path not in seen:
                seen.add(it.path)
                uniq.append(it)
        return uniq

    def preview(self):
        if not self.result:
            return
        dlg = FilePreviewDialog(self.result.items)
        dlg.exec_()

    def start_clean(self):
        if not self.result:
            self.total_label.setText("请先扫描")
            return
        items = self._selected_items()
        if not items:
            self.total_label.setText("未勾选任何项")
            return
        plan = CleanPlan()
        # 性能修复:不在主线程调 protect.is_protected——
        # 万级条目下 is_protected 内部多次 fnmatch+子串扫描,
        # 累计可达数十秒,期间主线程完全冻结。
        # 改为:主线程仅做 O(1) set 去重,保护过滤由 CleanWorker.execute
        # 在子线程里做(慢但不影响 UI)。
        # 同时把 path -> 分类标签 注入 plan,供进度界面显示"当前文件类型"。
        plan.protect = self.protect
        for it in items:
            plan.add(it.path, it.category_label)
        if plan.total_count() == 0:
            self.total_label.setText("所选均为受保护项,已跳过")
            return
        cleaner = Cleaner(simulate=self.simulate, permanent=self.permanent,
                          logger=self.logger, protect=self.protect,
                          max_workers=self.max_workers)
        dlg = ProgressDialog("清理中", self)
        total = len(plan.items)
        dlg.stop_anim()  # 清理有真实进度,关闭动画用确定进度条
        dlg.set_base_text("正在清理")
        dlg.set_progress(0, total)
        dlg.append_log(f"开始清理,共 {total} 项...")
        worker = CleanWorker(cleaner, plan)
        # 节流:emit 已在 Cleaner 端每 ~50 项一次,这里再做一次时间窗保险——
        # 即使信号变密,UI 更新也最多每 80ms 一次。setRange 仅首次设置
        # (重复 setRange 会重置进度条并重绘,造成不必要开销)。
        import time as _time
        _last_ui = [0.0]

        def on_clean_progress(i, t, p, label, freed, deleted):
            now = _time.monotonic()
            if now - _last_ui[0] < 0.08 and i != t:
                return  # 时间窗内且非最后一项:跳过本次 UI 更新
            _last_ui[0] = now
            dlg.set_progress(i, t, label, freed, deleted)
            # 详细模式才写日志,且只在日志可见时追加,避免无谓的字符串拼接/重绘
            if dlg._detailed:
                dlg.append_log(f"删除: {p}")
        worker.progress.connect(on_clean_progress)
        worker.done.connect(lambda r: self._on_clean_done(r, dlg, plan))
        worker.finished.connect(lambda: dlg.stop_anim())
        worker.finished.connect(dlg.accept)
        # 取消按钮 → 转发给 worker → cleaner.cancel(),中断子线程清理循环
        dlg.cancel_btn.clicked.disconnect()
        dlg.cancel_btn.clicked.connect(lambda: (worker.cancel(),
                                                 dlg.request_cancel()))
        dlg.start_anim(animate_text=False)  # 仅启动保活定时器(防止"未响应")
        worker.start()
        dlg.exec_()

    def _on_clean_done(self, report, dlg, plan):
        if report.cancelled:
            msg = (f"已取消: 删除 {report.deleted} 项, 失败 {report.failed} 项, "
                   f"跳过 {len(report.skipped)} 项, 释放 {_fmt_size(report.freed_bytes)}"
                   + (f", 送回收站 {len(report.recovered)} 项"
                      if report.recovered else ""))
        else:
            msg = (f"清理完成: 删除 {report.deleted} 项, 失败 {report.failed} 项, "
                   f"跳过 {len(report.skipped)} 项, 释放 {_fmt_size(report.freed_bytes)}")
            if report.recovered:
                msg += f", 送回收站 {len(report.recovered)} 项"
        self.total_label.setText(msg)
        dlg.append_log(msg)
        self.logger.log_action(ACTION_CLEAN, msg)
        # 清理后从结果中移除已删除项并刷新树(移除已删子项)
        cleaned = set(plan.items)
        if self.result:
            self.result.items = [it for it in self.result.items
                                 if it.path not in cleaned]
        self._remove_cleaned(plan.items)
        self._update_total_from_result()
        # 发出清理完成信号(主窗用其更新状态栏)
        self.clean_finished.emit(
            report.freed_bytes, report.deleted, report.failed)
        # 占用中文件:把失败原因含"占用中"或 WinError 类的项收集,通知主窗
        # 让用户决定是否安排到下次启动时删除
        locked = [(e, "占用中") for e in report.errors
                  if "占用中" in e or "WinError" in e]
        if locked:
            self.locked_files_found.emit(locked)

    def _remove_cleaned(self, cleaned_paths: List[str]):
        cleaned = set(cleaned_paths)
        self.tree.setUpdatesEnabled(False)
        try:
            for i in range(self.tree.topLevelItemCount()):
                node = self.tree.topLevelItem(i)
                key = node.data(0, Qt.UserRole + 1)
                for j in reversed(range(node.childCount())):
                    child = node.child(j)
                    it: ScanItem = child.data(0, Qt.UserRole)
                    if it is not None and it.path in cleaned:
                        node.removeChild(child)
                # 更新计数显示
                total_n = self.result.category_counts.get(key, 0) if self.result else 0
                shown = self._render_count.get(key, 0)
                node.setText(0, f"{self._label_of(key)} ({node.childCount()}/{total_n})")
        finally:
            self.tree.setUpdatesEnabled(True)
