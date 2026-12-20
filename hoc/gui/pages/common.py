"""页面共用的小型组合件，保证所有页面的间距、标题和卡片一致。"""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets import NeonButton, TechFrame, display_font, glow, mono_font


class PageHeader(QWidget):
    def __init__(
        self,
        kicker: str,
        title: str,
        subtitle: str = "",
        actions: list[tuple[str, Callable, bool]] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        actions = list(actions or [])
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(12)
        text_box = QVBoxLayout()
        text_box.setSpacing(3)
        k = QLabel(kicker.upper())
        k.setObjectName("PanelKicker")
        t = QLabel(title)
        t.setObjectName("H1")
        t.setFont(display_font(26, True))
        text_box.addWidget(k)
        text_box.addWidget(t)
        if subtitle:
            s = QLabel(subtitle)
            s.setObjectName("Muted")
            s.setWordWrap(True)
            text_box.addWidget(s)
        top.addLayout(text_box, 1)
        primary_actions = actions if len(actions) <= 3 else actions[:2]
        for text, callback, primary in primary_actions:
            btn = NeonButton(text, primary=primary)
            btn.clicked.connect(callback)
            top.addWidget(btn, 0, Qt.AlignBottom)
        outer.addLayout(top)
        rest = actions[len(primary_actions):]
        if rest:
            second = QHBoxLayout()
            second.setContentsMargins(0, 0, 0, 0)
            second.addStretch(1)
            for text, callback, primary in rest:
                btn = NeonButton(text, primary=primary)
                btn.clicked.connect(callback)
                second.addWidget(btn)
            outer.addLayout(second)


class SectionTitle(QWidget):
    def __init__(self, title: str, hint: str = "", parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        t = QLabel(title)
        t.setObjectName("H3")
        layout.addWidget(t)
        if hint:
            h = QLabel(hint)
            h.setObjectName("Faint")
            layout.addWidget(h)
        line = QFrame()
        line.setObjectName("Divider")
        line.setFixedHeight(1)
        line.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        layout.addWidget(line, 1)


class Card(TechFrame):
    def __init__(
        self,
        title: str = "",
        kicker: str = "",
        parent=None,
        *,
        glow_color: str | None = None,
    ):
        super().__init__(parent, glow_color=glow_color)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(16, 14, 16, 14)
        self.body.setSpacing(10)
        if kicker:
            k = QLabel(kicker.upper())
            k.setObjectName("PanelKicker")
            self.body.addWidget(k)
        if title:
            row = QHBoxLayout()
            t = QLabel(title)
            t.setObjectName("H3")
            row.addWidget(t)
            row.addStretch(1)
            self.title_row = row
            self.body.addLayout(row)
        else:
            self.title_row = None


class MetricCard(TechFrame):
    def __init__(self, label: str, value: str = "0", hint: str = "", parent=None):
        super().__init__(parent)
        self.setMinimumHeight(104)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 12)
        layout.setSpacing(2)
        top = QHBoxLayout()
        self.label = QLabel(label.upper())
        self.label.setObjectName("KpiLabel")
        top.addWidget(self.label)
        top.addStretch(1)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(f"color: {theme.ACCENT}; font-size: 10px;")
        top.addWidget(self.dot)
        layout.addLayout(top)
        self.value = QLabel(value)
        self.value.setObjectName("KpiValue")
        self.value.setFont(display_font(28, True))
        layout.addWidget(self.value)
        self.hint = QLabel(hint)
        self.hint.setObjectName("Faint")
        layout.addWidget(self.hint)

    def set_value(self, value: str, hint: str | None = None):
        self.value.setText(str(value))
        if hint is not None:
            self.hint.setText(hint)


class ScrollPage(QWidget):
    """所有页面套一层滚动，窗口缩小时不挤压控件。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        self.scroll.viewport().setAutoFillBackground(False)
        self.content = QWidget()
        self.content.setObjectName("PageBody")
        self.content.setAutoFillBackground(False)
        self.content.setAttribute(Qt.WA_StyledBackground, True)
        self.content.setStyleSheet("QWidget#PageBody { background: transparent; }")
        self.body = QVBoxLayout(self.content)
        self.body.setContentsMargins(24, 20, 24, 26)
        self.body.setSpacing(16)
        self.scroll.setWidget(self.content)
        outer.addWidget(self.scroll)


class LabeledField(QWidget):
    def __init__(self, label: str, widget: QWidget, hint: str = "", parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(5)
        lab = QLabel(label)
        lab.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 12px;")
        layout.addWidget(lab)
        layout.addWidget(widget)
        if hint:
            h = QLabel(hint)
            h.setObjectName("Faint")
            h.setWordWrap(True)
            layout.addWidget(h)


def pill(text: str, color: str = theme.ACCENT) -> QLabel:
    label = QLabel(text)
    label.setStyleSheet(
        f"background: rgba(55,245,161,0.07); color: {color}; border: 1px solid {color};"
        "border-radius: 8px; padding: 2px 7px; font-family: 'Cascadia Code'; font-size: 10px;"
    )
    return label


def icon_button(text: str, tooltip: str, callback=None) -> QPushButton:
    btn = QPushButton(text)
    btn.setObjectName("GhostButton")
    btn.setToolTip(tooltip)
    btn.setCursor(Qt.PointingHandCursor)
    btn.setFixedHeight(28)
    if callback:
        btn.clicked.connect(callback)
    return btn


def monospace_label(text: str, size: int = 9, color: str = theme.TEXT_DIM) -> QLabel:
    label = QLabel(text)
    label.setFont(mono_font(size))
    label.setStyleSheet(f"color: {color};")
    return label
