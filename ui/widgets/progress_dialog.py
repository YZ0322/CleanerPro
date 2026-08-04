"""进度对话框部件

用于扫描/清理等长任务的进度展示,支持取消。
通过后台 worker 线程驱动,信号更新 UI(避免假死)。

清理场景提供两种展示模式,满足不同偏好(参考 CCleaner / 腾讯管家):
  - 简洁模式(默认):大进度条 + 百分比 + 当前文件类型 + 已清理/总数 +
    已释放空间 + 预计剩余时间,信息一眼可见,适合快速清理。
  - 详细模式:在简洁模式基础上展开日志框,实时滚动显示每个正在清
    理的文件路径,便于追踪细节/排查问题。
两种模式可随时点击"详细/简洁"按钮切换。
"""

import time

from PyQt5.QtCore import QThread, QTimer, pyqtSignal, Qt
from PyQt5.QtWidgets import (QDialog, QLabel, QProgressBar, QPushButton,
                             QVBoxLayout, QPlainTextEdit, QFrame, QHBoxLayout)
from PyQt5.QtGui import QGuiApplication, QFont


def _fmt_size(n: int) -> str:
    if n < 0:
        n = 0
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"


def _fmt_time(sec: float) -> str:
    """把秒数格式化为人类可读的剩余时间估算。"""
    if sec is None or sec < 0:
        return "--"
    if sec < 1:
        return "<1 秒"
    if sec < 60:
        return f"{int(sec)} 秒"
    if sec < 3600:
        m = int(sec // 60)
        s = int(sec % 60)
        return f"{m} 分 {s} 秒"
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    return f"{h} 时 {m} 分"


class WorkerThread(QThread):
    """通用后台 worker:执行传入的 callable,并通过信号上报进度/完成。"""
    progress = pyqtSignal(int, int, str)   # done, total, message
    finished = pyqtSignal(object)          # 结果对象
    errored = pyqtSignal(str)

    def __init__(self, target, *args, **kwargs):
        super().__init__()
        self.target = target
        self.args = args
        self.kwargs = kwargs
        # 可注入一个可被取消的后台对象(如 Cleaner),cancel() 时调用其 cancel()。
        self._cancellable = kwargs.pop("_cancellable", None)

    def run(self):
        try:
            self.kwargs["_progress"] = self.progress.emit
            result = self.target(*self.args, **self.kwargs)
            self.finished.emit(result)
        except Exception as exc:  # pragma: no cover
            self.errored.emit(str(exc))

    def cancel(self):
        """请求取消:转发给后台可取消对象(若有)。"""
        obj = getattr(self, "_cancellable", None)
        if obj is not None and hasattr(obj, "cancel"):
            obj.cancel()


class ProgressDialog(QDialog):
    """带进度条与取消按钮的模态对话框,支持简洁/详细双模式。

    通过 QTimer 持续刷新"正在扫描…"省略号动画,即使任务无明确进度,
    用户也能明确看到程序在工作(而非界面假死)。

    另外启动一个保活定时器,每 200ms 在主线程处理事件循环,
    避免 Windows 在长时间无鼠标键盘操作时给窗口打上"未响应"标记。

    提供可选扫描明细日志框(append_log),以命令提示框风格实时滚动显示
    正在扫描/清理的路径/命中项,增加参与感;文本追加远快于树控件插入,且设
    有行数上限,不会造成卡顿或内存膨胀。
    """

    # 日志框最多保留的行数(超过则丢弃最旧行,避免无限增长)。
    # 使用 QPlainTextEdit.setMaximumBlockCount 是 Qt 内部环形缓冲,远比手动选区删除快。
    MAX_LOG_LINES = 1500

    def __init__(self, title: str = "处理中", parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(520)
        self._cancelled = False
        self.worker: WorkerThread = None

        # 模式状态:True=详细模式(显示日志框),False=简洁模式
        self._detailed = False

        # ---- 顶部状态文案 + 百分比 ----
        self.label = QLabel("")                       # 主状态:如"正在清理临时文件"
        self.pct_label = QLabel("0%")                 # 右侧百分比
        self.pct_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.pct_label.setObjectName("ProgressPct")
        # 进度条文本缓存:仅当百分比变化超过 0.1% 时才重设文本,
        # 避免 setFormat 触发的高频完整重绘在巨大 total 下卡顿。
        self._last_bar_pct = -1.0
        top_row = QHBoxLayout()
        top_row.addWidget(self.label, 1)
        top_row.addWidget(self.pct_label)

        # ---- 主进度条 ----
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)  # 不确定模式
        self.bar.setTextVisible(True)

        # ---- 统计信息网格(4 个指标卡片)----
        self.stat_type = QLabel("—")      # 当前文件类型
        self.stat_count = QLabel("0 / 0")  # 已清理 / 总数
        self.stat_freed = QLabel("0 B")    # 已释放空间
        self.stat_eta = QLabel("--")       # 预计剩余时间

        grid = QFrame()
        grid_layout = QHBoxLayout(grid)
        grid_layout.setSpacing(8)
        for lab, val in (
            ("当前类型", self.stat_type),
            ("已清理", self.stat_count),
            ("已释放", self.stat_freed),
            ("剩余", self.stat_eta),
        ):
            cell = QVBoxLayout()
            cap = QLabel(lab)
            cap.setObjectName("StatLabel")
            cap.setAlignment(Qt.AlignCenter)
            val.setObjectName("StatValue")
            val.setAlignment(Qt.AlignCenter)
            cell.addWidget(cap)
            cell.addWidget(val)
            cell_w = QFrame()
            cell_w.setObjectName("StatCard")
            cell_w.setLayout(cell)
            grid_layout.addWidget(cell_w)

        # ---- 扫描明细日志框(详细模式才可见)----
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumHeight(200)
        self.log.setObjectName("ScanLog")
        self.log.setMaximumBlockCount(self.MAX_LOG_LINES)
        self.log.setLineWrapMode(QPlainTextEdit.NoWrap)
        mono = QFont("Consolas", 9)
        mono.setStyleHint(QFont.Monospace)
        self.log.setFont(mono)
        self.log.setPlainText("")
        self.log.setVisible(False)   # 默认简洁模式隐藏

        # ---- 底部按钮区 ----
        self.mode_btn = QPushButton("详细模式")
        self.mode_btn.setObjectName("Warn")
        self.mode_btn.clicked.connect(self._toggle_mode)
        self.cancel_btn = QPushButton("取消")
        self.cancel_btn.clicked.connect(self.request_cancel)
        btn_row = QHBoxLayout()
        btn_row.addWidget(self.mode_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self.cancel_btn)

        layout = QVBoxLayout(self)
        layout.addLayout(top_row)
        layout.addWidget(self.bar)
        layout.addWidget(grid)
        layout.addWidget(self.log)
        layout.addLayout(btn_row)

        # 持续动画:让用户明确知道"正在扫描/处理中",避免误以为假死
        self._base_text = "正在扫描"
        self._dots = 0
        self._anim = QTimer(self)
        self._anim.setInterval(400)
        self._anim.timeout.connect(self._tick)

        # 保活定时器:让主线程事件循环保持活跃,Windows 不会判定为"未响应"
        self._keepalive = QTimer(self)
        self._keepalive.setInterval(200)
        self._keepalive.timeout.connect(self._keepalive_tick)

        # 剩余时间估算的滑动窗口:记录 (时间戳, done) 样本
        self._eta_samples = []   # [(t, done)]
        self._eta_text = "--"

    def _tick(self):
        self._dots = (self._dots + 1) % 4
        self.label.setText(self._base_text + "." * self._dots)

    def _keepalive_tick(self):
        """定时处理积压事件,保持窗口响应活跃;顺便刷新日志滚动到末尾。"""
        self._flush_scroll()
        QGuiApplication.processEvents()

    def _toggle_mode(self):
        """在简洁/详细模式间切换。"""
        self._detailed = not self._detailed
        self.log.setVisible(self._detailed)
        self.mode_btn.setText("简洁模式" if self._detailed else "详细模式")
        self.adjustSize()

    def append_log(self, text: str):
        """追加一行/多行扫描明细(命令提示框风格)。

        性能要点:
          - 使用 QPlainTextEdit.appendPlainText(Qt 高效 API),不在主线程手写 QTextCursor。
          - 配合 setMaximumBlockCount 自动丢弃旧行,杜绝每行重算裁剪的 O(N²) 行为。
          - 限制滚动刷新节奏:大量调用场景下,光标滚动 + 重绘会让主线程事件循环打盹,
            表现为窗口"未响应"。这里通过 _scroll_pending 合并滚动请求,
            由 _flush_scroll 周期性处理。
        """
        if not text:
            return
        # 直接追加,Qt 内部追加 O(1),超出 MAX_LOG_LINES 自动丢旧行
        self.log.appendPlainText(text)
        self._scroll_pending = True

    def _flush_scroll(self):
        """由 keepalive 定时器周期调用:把光标移到末尾(让最新行可见)。"""
        if not getattr(self, "_scroll_pending", False):
            return
        self._scroll_pending = False
        sb = self.log.verticalScrollBar()
        sb.setValue(sb.maximum())

    def set_base_text(self, text: str):
        """设置动画基础文案(如"正在扫描""正在清理")。"""
        self._base_text = text
        self.label.setText(text)

    def set_scan_progress(self, scanned: int, found: int, current_path: str = ""):
        """扫描场景专用进度展示(无 total 概念)。

        区别于清理场景的 set_progress:
          - 大文件查找/重复文件/微信QQ扫描没有"总数",无法计算百分比。
          - 这里把进度条文字显示为"已扫描 N 个目录 / 找到 M 个",让用户
            直观看到扫描在推进,且数字动起来避免"假死"错觉。
          - 进度条自身仍是不确定模式(setRange(0,0)),显示蠕动效果。
          - 4 卡片复用但语义重映射:
              当前类型 → 已扫描目录
              已清理   → 已找到命中
              已释放   → 当前路径(超出截断)
              剩余     → 运行中
        """
        self.bar.setRange(0, 0)  # 不确定模式
        # 进度条文字:即使无 total 也显示计数,让用户明确看到数字在变
        self.bar.setFormat(f"已扫描 {scanned}  找到 {found}")
        self._last_bar_pct = -1.0  # 扫描无百分比,后续 set_progress 需重置

        if not self._cancelled:
            if current_path:
                # 路径过长截断显示
                disp = current_path
                if len(disp) > 60:
                    disp = "…" + disp[-59:]
                self.label.setText(f"正在扫描 {disp}")
            else:
                self.label.setText(self._base_text)

        # 重映射统计卡片
        self.stat_type.setText(f"{scanned}")
        self.stat_count.setText(f"{found}")
        # current_path 可能很长,卡片只放短描述
        short = current_path or "—"
        if len(short) > 28:
            short = "…" + short[-27:]
        self.stat_freed.setText(short)
        self.stat_eta.setText("扫描中…")

    def set_progress(self, done: int, total: int, current_label: str = "",
                     freed_bytes: int = 0, deleted: int = 0):
        """统一更新进度界面(供清理场景调用)。

        仅设置进度条与统计卡片,不触发动画。信息:
          - 百分比 + 进度条
          - 当前文件类型(current_label)
          - 已清理/总数
          - 已释放空间
          - 预计剩余时间(基于最近 5 秒滑动速率估算)

        设计要点(避免"一直是 0%"的视觉错觉):
          - 进度条文本同时显示"百分比 + 已处理/总数",让数字动起来给用户
            即时反馈——即使 done 在巨大 total 中只占 0.5%,数值变化也是可感知的。
          - 顶部 pct_label 用 1 位小数(0.7% 而非 0%/1% 抖动),与进度条自
            带百分比保持一致。
        """
        if total > 0:
            if self.bar.maximum() != total:
                self.bar.setRange(0, total)
            self.bar.setValue(done)
            pct = done * 100.0 / total
            pct_str = f"{pct:.1f}%"
            self.pct_label.setText(pct_str)
            # 进度条文本缓存:仅当百分比变化超过 0.1% 才 setFormat,
            # 避免每次 update 都触发完整重绘;但 setValue(填充像素)仍每次都更新。
            if abs(pct - self._last_bar_pct) >= 0.1 or done == total:
                self.bar.setFormat(f"{pct_str}   ({done}/{total})")
                self._last_bar_pct = pct
        else:
            self.pct_label.setText("--")
            self.bar.setFormat("--")
            self._last_bar_pct = -1.0

        # 主状态:有类型时显示"正在清理 <类型>",否则沿用基础文案
        # 已取消时不再覆盖"正在停止…"提示,让用户明确看到取消已生效
        if not self._cancelled:
            if current_label:
                self.label.setText(f"正在清理 {current_label}")
            else:
                self.label.setText(self._base_text)

        self.stat_type.setText(current_label or "—")
        self.stat_count.setText(f"{deleted} / {total}")
        self.stat_freed.setText(_fmt_size(freed_bytes))

        # 剩余时间估算:用滑动窗口(最近 ~8s)的 done 速率外推
        now = time.monotonic()
        self._eta_samples.append((now, done))
        cutoff = now - 8.0
        while self._eta_samples and self._eta_samples[0][0] < cutoff:
            self._eta_samples.pop(0)
        if len(self._eta_samples) >= 2 and total > 0:
            t0, d0 = self._eta_samples[0]
            t1, d1 = self._eta_samples[-1]
            dt = t1 - t0
            dd = d1 - d0
            if dt > 0.05 and dd > 0:
                rate = dd / dt               # 每秒处理条目数
                remain = total - done
                eta = remain / rate
                self._eta_text = _fmt_time(eta)
        self.stat_eta.setText(self._eta_text)

    def start_anim(self, animate_text: bool = True):
        # animate_text=False: 仅启动保活定时器(防"未响应"),
        # 不覆盖 label(用于已有真实进度文案的场景,如清理百分比)。
        if animate_text and not self._anim.isActive():
            self._dots = 0
            self.label.setText(self._base_text + ".")
            self._anim.start()
        if not self._keepalive.isActive():
            self._keepalive.start()

    def stop_anim(self):
        self._anim.stop()
        self._keepalive.stop()

    def request_cancel(self):
        if self._cancelled:
            return  # 已取消,避免重复触发
        self._cancelled = True
        self.stop_anim()
        self.label.setText("正在停止…")
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.setText("停止中…")
        # 真正通知后台 worker 取消:worker.cancel() 会转发给 Cleaner.cancel()。
        # 注意:直接在此调用可能跨线程,但 cancel 仅设置一个布尔标志,线程安全。
        if self.worker is not None and hasattr(self.worker, "cancel"):
            self.worker.cancel()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def run_task(self, target, *args, _cancellable=None, **kwargs):
        """启动后台任务并在对话框中展示。

        _cancellable: 可取消的后台对象(如 Cleaner),取消时调用其 cancel()。
        """
        self.worker = WorkerThread(target, *args, _cancellable=_cancellable,
                                   **kwargs)
        self.worker.progress.connect(self._on_progress)
        self.worker.finished.connect(lambda r: self.accept())
        self.worker.errored.connect(lambda e: self.reject())
        self.start_anim()
        self.worker.start()
        return self.exec_()

    def _on_progress(self, done: int, total: int, message: str):
        # 收到明确进度时暂停动画并显示真实进度文字
        self.stop_anim()
        if total > 0:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        self.label.setText(message)
        if self._cancelled and hasattr(self.worker, "cancel"):
            self.worker.cancel()

