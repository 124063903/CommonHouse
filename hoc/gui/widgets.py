"""PySide6 自定义控件：把“IDE 工作台”的视觉骨架做成可复用积木。

这些控件不依赖业务层，页面只负责组合；因此换主题、换页面时不需要重写绘制代码。
"""

from __future__ import annotations

import math
import random
import time
from typing import Callable, Iterable

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPolygonF,
    QRadialGradient,
    QTextCharFormat,
    QTextCursor,
)
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QSizeGrip,
    QTabWidget,
    QTextBrowser,
    QTextEdit,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme


def repolish(widget: QWidget) -> None:
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def glow(widget: QWidget, color: str = theme.ACCENT, blur: int = 28) -> None:
    effect = QGraphicsDropShadowEffect(widget)
    effect.setBlurRadius(blur)
    effect.setColor(QColor(color))
    effect.setOffset(0, 0)
    widget.setGraphicsEffect(effect)


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    families = ["Cascadia Code", "JetBrains Mono", "Consolas", "Courier New"]
    available = set(QFontDatabase.families())
    family = next((f for f in families if f in available), "Consolas")
    font = QFont(family, size)
    font.setBold(bold)
    return font


def display_font(size: int = 24, bold: bool = True) -> QFont:
    families = ["Bahnschrift", "Segoe UI", "Microsoft YaHei UI"]
    available = set(QFontDatabase.families())
    family = next((f for f in families if f in available), "Segoe UI")
    font = QFont(family, size)
    font.setBold(bold)
    return font


class TechFrame(QFrame):
    """带角标、网格和可选辉光的卡片容器。"""

    def __init__(self, parent=None, *, glow_color: str | None = None, corner: bool = True):
        super().__init__(parent)
        self._glow_color = glow_color
        self._corner = corner
        self.setObjectName("TechFrame")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self._grid = True
        if glow_color:
            glow(self, glow_color, 32)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(1, 1, -1, -1)
        if self._grid:
            p.setPen(QPen(QColor(theme.BORDER_SOFT), 1, Qt.DotLine))
            step = 28
            for x in range(rect.left() + step, rect.right(), step):
                p.drawLine(x, rect.top() + 1, x, rect.bottom() - 1)
            for y in range(rect.top() + step, rect.bottom(), step):
                p.drawLine(rect.left() + 1, y, rect.right() - 1, y)
        if self._corner:
            p.setPen(QPen(QColor(theme.ACCENT), 1.4))
            n = 13
            for x, y, dx, dy in (
                (rect.left(), rect.top(), 1, 1),
                (rect.right(), rect.top(), -1, 1),
                (rect.left(), rect.bottom(), 1, -1),
                (rect.right(), rect.bottom(), -1, -1),
            ):
                p.drawLine(x, y, x + dx * n, y)
                p.drawLine(x, y, x, y + dy * n)
        p.end()


class NeonButton(QPushButton):
    """带扫光与呼吸感的按钮，比纯 QSS 多一层绘制。"""

    def __init__(self, text: str = "", parent=None, *, primary: bool = False):
        super().__init__(text, parent)
        self.primary = primary
        self._hover = 0.0
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(30)
        self._anim = QPropertyAnimation(self, b"hover", self)
        self._anim.setDuration(160)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        if primary:
            self.setObjectName("PrimaryButton")
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._phase = 0.0

    def get_hover(self):
        return self._hover

    def set_hover(self, value):
        self._hover = value
        self.update()

    hover = Property(float, get_hover, set_hover)

    def enterEvent(self, event):
        self._anim.stop()
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(40)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._anim.stop()
        self._anim.setEndValue(0.0)
        self._anim.start()
        self._timer.stop()
        super().leaveEvent(event)

    def _tick(self):
        self._phase = (self._phase + 0.08) % 1.0
        self.update()

    def paintEvent(self, event):
        # 主按钮交给 QSS，次按钮补一层扫光，保持字体由 QSS 管理
        super().paintEvent(event)
        if self._hover <= 0.01:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = self.rect().adjusted(1, 1, -1, -1)
        path = QPainterPath()
        path.addRoundedRect(QRectF(r), 7, 7)
        p.setClipPath(path)
        x = -r.width() + (r.width() * 2.3) * self._phase
        grad = QLinearGradient(x, 0, x + 46, 0)
        c = QColor(theme.ACCENT)
        c.setAlpha(40 if not self.primary else 80)
        grad.setColorAt(0, QColor(0, 0, 0, 0))
        grad.setColorAt(0.5, c)
        grad.setColorAt(1, QColor(0, 0, 0, 0))
        p.fillRect(r, grad)
        p.end()


class ActivityButton(QToolButton):
    def __init__(self, glyph: str, label: str, kind: str = "", parent=None):
        super().__init__(parent)
        self.glyph = glyph
        self.label = label
        self.kind = kind
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(46, 46)
        self.setToolTip(label)
        self._hover = False

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(3, 3, self.width() - 6, self.height() - 6)
        if self.isChecked():
            grad = QLinearGradient(r.topLeft(), r.bottomRight())
            grad.setColorAt(0, QColor(theme.ACCENT))
            grad.setColorAt(1, QColor(theme.ACCENT_CYAN))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(r, 9, 9)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(0, 12, 2.5, 22), 1, 1)
            color = QColor("#02130b")
        else:
            if self._hover:
                p.setBrush(QColor(theme.PANEL_HOVER))
                p.setPen(QPen(QColor(theme.BORDER), 1))
                p.drawRoundedRect(r, 9, 9)
            color = QColor(theme.TEXT_DIM if self._hover else theme.TEXT_FAINT)
        self._draw_icon(p, QRectF(13, 13, 20, 20), color)
        p.end()

    def _draw_icon(self, p: QPainter, box: QRectF, color: QColor):
        """用矢量线条画活动栏图标，避免字体缺字时变成方块。"""
        p.save()
        pen = QPen(color, 1.6)
        pen.setCapStyle(Qt.RoundCap)
        pen.setJoinStyle(Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        x, y, w, h = box.x(), box.y(), box.width(), box.height()
        k = self.kind
        if k == "dashboard":
            for dx, dy in ((0, 0), (11, 0), (0, 11), (11, 11)):
                p.drawRoundedRect(QRectF(x + dx, y + dy, 7, 7), 1.4, 1.4)
        elif k == "council":
            p.drawEllipse(QPointF(x + 10, y + 6), 3.2, 3.2)
            p.drawArc(QRectF(x + 3, y + 11, 14, 10), 0, 180 * 16)
            p.drawEllipse(QPointF(x + 17, y + 8), 2.4, 2.4)
            p.drawArc(QRectF(x + 11, y + 12, 9, 8), 0, 160 * 16)
        elif k == "meeting":
            p.drawRoundedRect(QRectF(x + 1, y + 2, 18, 16), 2, 2)
            p.drawLine(QPointF(x + 7, y + 3), QPointF(x + 7, y + 18))
            p.drawLine(QPointF(x + 13, y + 3), QPointF(x + 13, y + 18))
            p.drawLine(QPointF(x + 2, y + 8), QPointF(x + 18, y + 8))
        elif k == "chat":
            path = QPainterPath()
            path.addRoundedRect(QRectF(x + 1, y + 2, 18, 13), 4, 4)
            p.drawPath(path)
            p.drawLine(QPointF(x + 6, y + 15), QPointF(x + 5, y + 19))
            p.drawLine(QPointF(x + 5, y + 19), QPointF(x + 10, y + 15))
            p.drawPoint(QPointF(x + 6, y + 8.5))
            p.drawPoint(QPointF(x + 10, y + 8.5))
            p.drawPoint(QPointF(x + 14, y + 8.5))
        elif k == "agent":
            pts = [
                QPointF(x + 10, y),
                QPointF(x + 19, y + 5),
                QPointF(x + 19, y + 15),
                QPointF(x + 10, y + 20),
                QPointF(x + 1, y + 15),
                QPointF(x + 1, y + 5),
            ]
            p.drawPolygon(QPolygonF(pts))
            p.setBrush(color)
            p.drawEllipse(QPointF(x + 10, y + 10), 2.6, 2.6)
        elif k == "knowledge":
            p.drawRoundedRect(QRectF(x + 1, y + 2, 18, 16), 2, 2)
            p.drawLine(QPointF(x + 5, y + 3), QPointF(x + 5, y + 17))
            for yy in (7, 11, 15):
                p.drawLine(QPointF(x + 8, y + yy), QPointF(x + 16, y + yy))
        elif k == "secretariat":
            p.drawLine(QPointF(x + 3, y + 17), QPointF(x + 16, y + 4))
            p.drawLine(QPointF(x + 6, y + 18), QPointF(x + 2, y + 18))
            p.drawLine(QPointF(x + 14, y + 2), QPointF(x + 18, y + 6))
            p.drawLine(QPointF(x + 2, y + 19), QPointF(x + 5, y + 16))
        elif k == "history":
            p.drawEllipse(QRectF(x + 2, y + 2, 16, 16))
            p.drawLine(QPointF(x + 10, y + 5), QPointF(x + 10, y + 11))
            p.drawLine(QPointF(x + 10, y + 11), QPointF(x + 14, y + 13))
        elif k == "settings":
            p.drawEllipse(QRectF(x + 5, y + 5, 10, 10))
            p.drawEllipse(QRectF(x + 8, y + 8, 4, 4))
            for ang in range(0, 360, 45):
                rad = math.radians(ang)
                p.drawLine(
                    QPointF(x + 10 + math.cos(rad) * 7.5, y + 10 + math.sin(rad) * 7.5),
                    QPointF(x + 10 + math.cos(rad) * 9.5, y + 10 + math.sin(rad) * 9.5),
                )
        else:
            p.setFont(mono_font(15, True))
            p.drawText(box, Qt.AlignCenter, self.glyph)
        p.restore()


class TitleBar(QWidget):
    command = Signal()
    minimize = Signal()
    maximize = Signal()
    close = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(52)
        self._drag_pos: QPoint | None = None
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 10, 0)
        layout.setSpacing(12)

        mark = QLabel("◈")
        mark.setObjectName("BrandMark")
        layout.addWidget(mark)
        brand_box = QVBoxLayout()
        brand_box.setSpacing(0)
        title = QLabel("HOUSE OF COMMON")
        title.setObjectName("BrandMark")
        sub = QLabel("下议院 · LEGISLATIVE WORKBENCH")
        sub.setObjectName("BrandSub")
        brand_box.addWidget(title)
        brand_box.addWidget(sub)
        layout.addLayout(brand_box)

        sep = QFrame()
        sep.setFrameShape(QFrame.VLine)
        sep.setStyleSheet(f"color: {theme.BORDER};")
        sep.setFixedHeight(22)
        layout.addWidget(sep)

        path = QLabel("~/CommonHouse  ▸  workspace")
        path.setObjectName("WindowHint")
        layout.addWidget(path)
        layout.addStretch(1)

        cmd = QPushButton("⌘  命令面板")
        cmd.setObjectName("GhostButton")
        cmd.setCursor(Qt.PointingHandCursor)
        cmd.clicked.connect(self.command)
        layout.addWidget(cmd)

        for text, signal, tip in (
            ("—", self.minimize, "最小化"),
            ("□", self.maximize, "最大化"),
            ("×", self.close, "关闭"),
        ):
            btn = QPushButton(text)
            btn.setObjectName("GhostButton")
            btn.setFixedSize(32, 28)
            btn.setToolTip(tip)
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(signal)
            if text == "×":
                btn.setStyleSheet(
                    f"QPushButton:hover {{ color: {theme.DANGER}; background: #281018; border: 1px solid #5d2530; }}"
                )
            layout.addWidget(btn)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() & Qt.LeftButton:
            self.window().move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.maximize.emit()
            event.accept()


class ScanlineOverlay(QWidget):
    """极轻量的 CRT 氛围层：横向扫描线 + 一条缓慢下移的光束 + 四角压暗。

    鼠标事件全部穿透，不参与布局，不影响任何业务控件；只负责“质感”。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self._y = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(55)

    def _tick(self):
        if not self.isVisible():
            return
        step = max(2.0, self.height() / 90.0)
        self._y = (self._y + step) % max(1, self.height())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        w, h = self.width(), self.height()
        if w <= 2 or h <= 2:
            return
        # 细扫描线：非常低的不透明度，只在深色背景上形成“屏幕”质感
        p.setPen(QPen(QColor(160, 255, 210, 7), 1))
        for y in range(0, h, 4):
            p.drawLine(0, y, w, y)
        # 移动光束
        beam = QLinearGradient(0, 0, w, 0)
        beam.setColorAt(0.0, QColor(55, 245, 161, 0))
        beam.setColorAt(0.5, QColor(55, 245, 161, 26))
        beam.setColorAt(1.0, QColor(55, 245, 161, 0))
        p.fillRect(QRectF(0, self._y, w, 2), beam)
        # 四周暗角，让视线聚焦中央工作区
        vignette = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.72)
        vignette.setColorAt(0.55, QColor(0, 0, 0, 0))
        vignette.setColorAt(1.0, QColor(0, 0, 0, 78))
        p.fillRect(self.rect(), vignette)


class MatrixCanvas(QWidget):
    """仪表盘背景：网格 + 低亮度字符雨 + 中心扫描线。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(190)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._columns: list[float] = []
        self._speeds: list[float] = []
        self._chars = "01HOUSE议席动议表决·+"
        self._scan = 0.0

    def showEvent(self, event):
        self._timer.start(70)
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _init_columns(self):
        cols = max(1, self.width() // 15)
        if len(self._columns) != cols:
            self._columns = [random.uniform(-self.height(), 0) for _ in range(cols)]
            self._speeds = [random.uniform(0.6, 1.8) for _ in range(cols)]

    def _tick(self):
        self._init_columns()
        for i in range(len(self._columns)):
            self._columns[i] += self._speeds[i] * 7
            if self._columns[i] > self.height() + 80:
                self._columns[i] = -random.uniform(10, 160)
        self._scan = (self._scan + 4) % max(1, self.height())
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, False)
        rect = self.rect()
        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0, QColor("#04110a"))
        grad.setColorAt(0.55, QColor("#071b11"))
        grad.setColorAt(1, QColor("#030906"))
        p.fillRect(rect, grad)
        p.setPen(QPen(QColor(22, 61, 42, 80), 1))
        step = 34
        for x in range(0, rect.width(), step):
            p.drawLine(x, 0, x, rect.height())
        for y in range(0, rect.height(), step):
            p.drawLine(0, y, rect.width(), y)
        self._init_columns()
        p.setFont(mono_font(8))
        for i, y in enumerate(self._columns):
            for j in range(5):
                alpha = max(8, 100 - j * 18)
                rain = QColor(theme.ACCENT)
                rain.setAlpha(alpha)
                p.setPen(rain)
                ch = self._chars[(i * 3 + j + int(time.time() * 3)) % len(self._chars)]
                p.drawText(QPointF(10 + i * 15, y - j * 12), ch)
        scan_y = int(self._scan)
        scan = QLinearGradient(0, scan_y - 20, 0, scan_y + 20)
        scan_color = QColor(theme.ACCENT)
        scan_color.setAlpha(0)
        scan.setColorAt(0, scan_color)
        scan_color.setAlpha(26)
        scan.setColorAt(0.5, scan_color)
        scan_color.setAlpha(0)
        scan.setColorAt(1, scan_color)
        p.fillRect(0, max(0, scan_y - 20), rect.width(), 40, scan)
        p.end()


class OrbWidget(QWidget):
    """数据球：旋转环、轨道点、脉冲核心。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self._angle = 0.0
        self._pulse = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def showEvent(self, event):
        self._timer.start(30)
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _tick(self):
        self._angle = (self._angle + 1.2) % 360
        self._pulse = (self._pulse + 0.04) % (math.pi * 2)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        side = min(self.width(), self.height())
        cx, cy = self.width() / 2, self.height() / 2
        r = side * 0.34
        core = QRadialGradient(cx, cy, r * 0.8)
        c1 = QColor(theme.ACCENT)
        c1.setAlpha(90)
        core.setColorAt(0, c1)
        c1 = QColor(theme.ACCENT)
        c1.setAlpha(20)
        core.setColorAt(0.35, c1)
        c1 = QColor(theme.ACCENT)
        c1.setAlpha(0)
        core.setColorAt(1, c1)
        p.setBrush(core)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(cx, cy), r * 0.92, r * 0.92)

        pulse = r * (1.02 + 0.05 * math.sin(self._pulse))
        p.setBrush(Qt.NoBrush)
        ring = QColor(theme.ACCENT)
        ring.setAlpha(110)
        p.setPen(QPen(ring, 1))
        p.drawEllipse(QPointF(cx, cy), pulse, pulse)
        cyan = QColor(theme.ACCENT_CYAN)
        cyan.setAlpha(60)
        p.setPen(QPen(cyan, 1, Qt.DotLine))
        p.drawEllipse(QPointF(cx, cy), r * 1.3, r * 1.3)

        p.save()
        p.translate(cx, cy)
        p.rotate(self._angle)
        arc = QColor(theme.ACCENT)
        arc.setAlpha(160)
        p.setPen(QPen(arc, 1.4))
        for radius in (r * 0.7, r * 1.15):
            p.drawArc(QRectF(-radius, -radius, radius * 2, radius * 2), 20 * 16, 90 * 16)
            p.drawArc(QRectF(-radius, -radius, radius * 2, radius * 2), 200 * 16, 55 * 16)
        p.setBrush(QColor(theme.ACCENT))
        p.setPen(Qt.NoPen)
        p.drawEllipse(QPointF(r * 1.15, 0), 3.2, 3.2)
        p.setBrush(QColor(theme.ACCENT_CYAN))
        p.drawEllipse(QPointF(0, -r * 0.7), 2.5, 2.5)
        p.restore()

        p.setFont(mono_font(9))
        p.setPen(QColor(theme.ACCENT))
        p.drawText(QRectF(0, cy + r * 1.55, self.width(), 20), Qt.AlignCenter, "SYS // ONLINE")
        p.end()


class PulseDot(QWidget):
    def __init__(self, parent=None, color: str = theme.ACCENT):
        super().__init__(parent)
        self.setFixedSize(12, 12)
        self.color = QColor(color)
        self._alpha = 255
        self._up = False
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(80)

    def _tick(self):
        self._alpha += 18 if self._up else -18
        if self._alpha >= 255:
            self._up = False
        elif self._alpha <= 80:
            self._up = True
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        c = QColor(self.color)
        c.setAlpha(self._alpha)
        p.setBrush(c)
        p.setPen(Qt.NoPen)
        p.drawEllipse(QRectF(2, 2, 8, 8))
        p.end()


class FadeStackedWidget(QWidget):
    """用淡入切换页面，避免 IDE 标签切换的硬跳。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._current: QWidget | None = None
        self._effect: QGraphicsOpacityEffect | None = None
        self._anim: QPropertyAnimation | None = None

    def set_page(self, widget: QWidget):
        if self._current is widget:
            return
        if self._current is not None:
            self._layout.removeWidget(self._current)
            self._current.hide()
        self._current = widget
        self._layout.addWidget(widget)
        widget.show()
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)
        self._effect = effect
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(220)
        anim.setStartValue(0.3)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.start()
        self._anim = anim


class ConsolePanel(QFrame):
    """底部控制台：OUTPUT / TRACE / PROBLEMS。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ConsolePanel")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.output = self._editor()
        self.trace = self._editor()
        self.problems = self._editor()
        self.tabs.addTab(self.output, "OUTPUT")
        self.tabs.addTab(self.trace, "TRACE")
        self.tabs.addTab(self.problems, "PROBLEMS")
        layout.addWidget(self.tabs)

    @staticmethod
    def _editor() -> QTextEdit:
        box = QTextEdit()
        box.setReadOnly(True)
        box.setLineWrapMode(QTextEdit.NoWrap)
        box.setFont(mono_font(11))
        box.setStyleSheet(
            f"QTextEdit {{ background: #040b07; color: {theme.TEXT};"
            f"border: none; padding: 8px; }}"
        )
        pal = box.palette()
        pal.setColor(QPalette.Base, QColor("#040b07"))
        pal.setColor(QPalette.Text, QColor(theme.TEXT))
        box.setPalette(pal)
        box.viewport().setAutoFillBackground(True)
        return box

    def log(self, message: str, level: str = "INFO") -> None:
        colors = {
            "INFO": theme.TEXT_DIM,
            "OK": theme.ACCENT,
            "WARN": theme.WARN,
            "ERR": theme.DANGER,
            "SYS": theme.ACCENT_CYAN,
        }
        color = colors.get(level.upper(), theme.TEXT_DIM)
        stamp = time.strftime("%H:%M:%S")
        cursor = self.output.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(theme.TEXT_FAINT))
        cursor.insertText(f"[{stamp}] ", fmt)
        fmt.setForeground(QColor(color))
        fmt.setFontWeight(QFont.Bold if level.upper() in ("ERR", "OK") else QFont.Normal)
        cursor.insertText(f"{level.upper():<5} ", fmt)
        fmt.setForeground(QColor(theme.TEXT if level.upper() != "ERR" else "#ffd0d6"))
        fmt.setFontWeight(QFont.Normal)
        cursor.insertText(message + "\n", fmt)
        self.output.setTextCursor(cursor)
        self.output.ensureCursorVisible()
        self.tabs.setCurrentWidget(self.output)

    def trace_step(self, kind: str, message: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        cursor = self.trace.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(theme.TEXT_FAINT))
        cursor.insertText(f"[{stamp}] ", fmt)
        colors = {
            "think": theme.PURPLE,
            "act": theme.BLUE,
            "observe": theme.ACCENT,
            "error": theme.DANGER,
        }
        fmt.setForeground(QColor(colors.get(kind, theme.TEXT_DIM)))
        cursor.insertText(f"{kind.upper():<8}", fmt)
        fmt.setForeground(QColor(theme.TEXT_DIM))
        cursor.insertText(message + "\n", fmt)
        self.trace.setTextCursor(cursor)
        self.trace.ensureCursorVisible()
        self.tabs.setCurrentWidget(self.trace)


class CommandPalette(QDialog):
    """Ctrl+K：像 IDE 一样搜索命令，不依赖菜单层级。"""

    def __init__(self, actions: Iterable[tuple[str, Callable]], parent=None):
        super().__init__(parent)
        self.setWindowTitle("命令面板")
        self.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet(f"QDialog {{ background: {theme.BG}; }}")
        self.setFixedSize(680, 460)
        self.actions = list(actions)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 14, 14, 14)
        card = TechFrame(self, glow_color=theme.ACCENT)
        card.setStyleSheet(
            f"QFrame#TechFrame {{ background: #08150f; border: 1px solid {theme.ACCENT}; border-radius: 12px; }}"
        )
        outer.addWidget(card)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(18, 14, 18, 14)
        head = QHBoxLayout()
        kicker = QLabel("COMMAND PALETTE  /  CTRL + K")
        kicker.setObjectName("PanelKicker")
        head.addWidget(kicker)
        head.addStretch(1)
        close_btn = QPushButton("×")
        close_btn.setObjectName("TabClose")
        close_btn.setFixedSize(22, 22)
        close_btn.setToolTip("关闭命令面板")
        close_btn.clicked.connect(self.reject)
        head.addWidget(close_btn)
        layout.addLayout(head)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBox")
        self.search.setPlaceholderText("输入命令、页面或议员名字…")
        self.search.textChanged.connect(self._filter)
        layout.addWidget(self.search)
        self.list = QListWidget()
        layout.addWidget(self.list, 1)
        hint = QLabel("↑ ↓ 选择　ENTER 执行　ESC 关闭")
        hint.setObjectName("Faint")
        layout.addWidget(hint)
        self.search.returnPressed.connect(self._run_current)
        self.list.itemDoubleClicked.connect(lambda _: self._run_current())
        self._populate("")
        self.search.setFocus()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def _populate(self, query: str):
        self.list.clear()
        q = query.lower().strip()
        for title, callback in self.actions:
            if q and q not in title.lower():
                continue
            item = QListWidgetItem(title)
            item.setData(Qt.UserRole, callback)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _filter(self, text: str):
        self._populate(text)

    def _run_current(self):
        item = self.list.currentItem()
        if not item:
            return
        callback = item.data(Qt.UserRole)
        self.accept()
        if callback:
            callback()


class Toast(QLabel):
    def __init__(self, parent):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setStyleSheet(
            f"background: #0b2117; color: {theme.ACCENT}; border: 1px solid {theme.ACCENT};"
            "border-radius: 8px; padding: 8px 16px; font-family: 'Cascadia Code'; font-size: 12px;"
        )
        self.setGraphicsEffect(QGraphicsOpacityEffect(self))
        self.hide()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)

    def show_message(self, text: str, kind: str = "ok"):
        color = theme.ACCENT if kind == "ok" else theme.WARN if kind == "warn" else theme.DANGER
        self.setStyleSheet(
            f"background: #0b2117; color: {color}; border: 1px solid {color};"
            "border-radius: 8px; padding: 8px 16px; font-family: 'Cascadia Code'; font-size: 12px;"
        )
        self.setText(text)
        self.adjustSize()
        parent = self.parentWidget()
        if parent:
            self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 48)
        self.show()
        self.raise_()
        effect = self.graphicsEffect()
        effect.setOpacity(1.0)
        self._timer.start(2600)

    def _fade_out(self):
        effect = self.graphicsEffect()
        anim = QPropertyAnimation(effect, b"opacity", self)
        anim.setDuration(350)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.finished.connect(self.hide)
        anim.start()
        self._anim = anim


class MarkdownView(QTextBrowser):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setOpenExternalLinks(True)
        self.setFont(QFont(theme.FontSet().ui, 11))
        self.setStyleSheet(
            f"QTextBrowser {{ background: {theme.PANEL}; border: 1px solid {theme.BORDER_SOFT};"
            f"border-radius: 8px; color: {theme.TEXT}; padding: 10px; }}"
        )
        pal = self.palette()
        pal.setColor(QPalette.Base, QColor(theme.PANEL))
        pal.setColor(QPalette.Text, QColor(theme.TEXT))
        pal.setColor(QPalette.AlternateBase, QColor(theme.PANEL_ALT))
        self.setPalette(pal)
        self.viewport().setAutoFillBackground(True)
        self.document().setDefaultStyleSheet(
            f"body {{ color: {theme.TEXT}; }}"
            f"h1,h2,h3 {{ color: {theme.ACCENT}; }}"
            f"a {{ color: {theme.ACCENT_CYAN}; }}"
            f"code,pre {{ background: #040b07; color: {theme.ACCENT_CYAN}; }}"
        )

    def set_markdown(self, text: str):
        self.setMarkdown(text or "")
        # Qt 的 Markdown 导入会给标题写入内联字符格式，默认样式表压不住；
        # 这里逐块重刷标题与正文颜色，保证在任意父容器里都清晰可读。
        doc = self.document()
        block = doc.begin()
        while block.isValid():
            level = block.blockFormat().headingLevel()
            cursor = QTextCursor(block)
            cursor.select(QTextCursor.BlockUnderCursor)
            fmt = QTextCharFormat()
            if level:
                fmt.setForeground(QColor(theme.ACCENT))
                fmt.setFontWeight(QFont.Bold)
                fmt.setFontPointSize(max(13, 21 - level * 2))
            else:
                fmt.setForeground(QColor(theme.TEXT))
            cursor.mergeCharFormat(fmt)
            block = block.next()


class StreamView(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(mono_font(11))
        self.setStyleSheet(
            f"QTextEdit {{ background: #040b07; border: 1px solid {theme.BORDER_SOFT};"
            f"border-radius: 8px; padding: 10px; color: {theme.TEXT}; }}"
        )
        pal = self.palette()
        pal.setColor(QPalette.Base, QColor("#040b07"))
        pal.setColor(QPalette.Text, QColor(theme.TEXT))
        self.setPalette(pal)
        self.viewport().setAutoFillBackground(True)
        self._first = True

    def add_header(self, title: str, accent: str = theme.ACCENT):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(accent))
        fmt.setFont(mono_font(11, True))
        cursor.insertText(f"\n── {title} ──\n", fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def append_token(self, text: str):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(theme.TEXT))
        fmt.setFont(mono_font(11))
        cursor.insertText(text, fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()

    def append_block(self, text: str, color: str = theme.TEXT_DIM):
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        fmt.setFont(mono_font(11))
        cursor.insertText(text + "\n", fmt)
        self.setTextCursor(cursor)
        self.ensureCursorVisible()
