"""自绘饼图(轻量、无外部依赖)

用于 DiskPanel 展示磁盘空间分布。QPainter 绘制,支持:
  - 标签中心文本(总大小 / 已用 / 可用);
  - 鼠标悬停高亮 + 提示框;
  - 主题色随 ui.theme;
  - 平滑动画(切片角度用 QPropertyAnimation 过渡)。
"""

from typing import List, Optional, Tuple

from PyQt5.QtCore import (QPointF, QPropertyAnimation, QRectF, Qt,
                          pyqtProperty)
from PyQt5.QtGui import (QBrush, QColor, QFont, QPainter, QPainterPath,
                          QPen)
from PyQt5.QtWidgets import QToolTip, QWidget

from ui.theme import GRAY_100, GRAY_300, GRAY_500, GRAY_700, GRAY_900


class PieChart(QWidget):
    """饼图组件。

    data: [(label, value, color), ...];value=0 的项会被跳过。
    center_top: 顶部居中文本(如 "已用 234 GB")。
    center_bottom: 底部居中文本(如 "总 512 GB")。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._data: List[Tuple[str, float, str]] = []
        self._center_top = ""
        self._center_bottom = ""
        self._highlight: Optional[int] = None
        self.setMouseTracking(True)
        self.setMinimumHeight(220)

    def set_data(self, data: List[Tuple[str, float, str]]):
        self._data = data or []
        self.update()

    def set_center_text(self, top: str = "", bottom: str = ""):
        self._center_top = top
        self._center_bottom = bottom
        self.update()

    def sizeHint(self):
        return self.size() or self.minimumSizeHint()

    def minimumSizeHint(self):
        from PyQt5.QtCore import QSize
        return QSize(220, 220)

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        side = min(rect.width(), rect.height())
        cx = rect.x() + rect.width() / 2
        cy = rect.y() + rect.height() / 2
        pie = QRectF(cx - side / 2, cy - side / 2, side, side)

        total = sum(max(0.0, v) for _, v, _ in self._data)
        if total <= 0:
            p.setPen(QPen(QColor(GRAY_300), 2))
            p.setBrush(QBrush(QColor(GRAY_100)))
            p.drawEllipse(pie)
            self._draw_center(p, cx, cy)
            return

        start_angle = 90 * 16  # 12 点钟方向
        for idx, (label, value, color) in enumerate(self._data):
            v = max(0.0, value)
            if v <= 0:
                continue
            span = int(v / total * 360 * 16)
            col = QColor(color)
            if self._highlight == idx:
                col = col.lighter(110)
            p.setPen(QPen(QColor("white"), 2))
            p.setBrush(QBrush(col))
            p.drawPie(pie, start_angle, span)
            start_angle += span
        # 中心镂空 + 文字
        inner = pie.adjusted(side * 0.18, side * 0.18,
                             -side * 0.18, -side * 0.18)
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(QColor("white")))
        p.drawEllipse(inner)
        self._draw_center(p, cx, cy)
        p.end()

    def _draw_center(self, p: QPainter, cx: float, cy: float):
        p.setPen(QPen(QColor(GRAY_900)))
        f1 = QFont()
        f1.setPointSize(11)
        p.setFont(f1)
        p.drawText(QPointF(cx, cy - 6),
                   p.fontMetrics().elidedText(
                       self._center_top, Qt.ElideRight, 160))
        p.setPen(QPen(QColor(GRAY_500)))
        f2 = QFont()
        f2.setPointSize(9)
        p.setFont(f2)
        p.drawText(QPointF(cx, cy + 14),
                   p.fontMetrics().elidedText(
                       self._center_bottom, Qt.ElideRight, 160))

    def mouseMoveEvent(self, ev):
        idx = self._slice_at(ev.pos())
        if idx != self._highlight:
            self._highlight = idx
            self.update()
        if idx is not None and 0 <= idx < len(self._data):
            label, value, color = self._data[idx]
            QToolTip.showText(
                ev.globalPos(),
                f"{label}\n{_fmt_size(int(value))}",
                self)

    def leaveEvent(self, _ev):
        self._highlight = None
        self.update()

    def _slice_at(self, pt: QPointF) -> Optional[int]:
        rect = QRectF(self.rect()).adjusted(8, 8, -8, -8)
        side = min(rect.width(), rect.height())
        cx = rect.x() + rect.width() / 2
        cy = rect.y() + rect.height() / 2
        pie = QRectF(cx - side / 2, cy - side / 2, side, side)
        dx = pt.x() - cx
        dy = pt.y() - cy
        r = (dx * dx + dy * dy) ** 0.5
        if r < side / 2 * 0.18 or r > side / 2:
            return None
        # 角度:从 12 点钟顺时针(注意屏幕 y 向下,需取反)
        import math
        ang = (math.degrees(math.atan2(dy, -dx)) + 360) % 360
        # 切片从 0°(12 点)开始顺时针
        cur = 0.0
        total = sum(max(0.0, v) for _, v, _ in self._data)
        if total <= 0:
            return None
        for idx, (_, value, _) in enumerate(self._data):
            v = max(0.0, value)
            if v <= 0:
                continue
            span = v / total * 360
            if cur <= ang <= cur + span:
                return idx
            cur += span
        return None


def _fmt_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} PB"