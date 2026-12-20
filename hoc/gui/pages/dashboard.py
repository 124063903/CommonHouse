"""仪表盘：项目总览、最近会议、系统遥测与快捷动作。"""

from __future__ import annotations

import time

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import theme
from ..widgets import MatrixCanvas, OrbWidget, PulseDot, TechFrame, display_font, glow, mono_font
from .common import Card, MetricCard, PageHeader, ScrollPage, SectionTitle, pill


class PulseBars(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(96)
        self._values = [0.4, 0.7, 0.35, 0.9, 0.55, 0.75, 0.45, 0.85, 0.6, 0.3, 0.8, 0.5]
        self._phase = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(55)

    def _tick(self):
        self._phase += 0.08
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        n = len(self._values)
        gap = 6
        bw = max(3, (w - gap * (n - 1)) / n)
        for i, base in enumerate(self._values):
            import math

            v = base * (0.82 + 0.18 * math.sin(self._phase + i * 0.7))
            bh = max(4, v * (h - 18))
            x = i * (bw + gap)
            y = h - bh
            grad = QLinearGradient(x, y, x, h)
            grad.setColorAt(0, QColor(theme.ACCENT))
            grad.setColorAt(1, QColor(55, 245, 161, 20))
            p.setBrush(grad)
            p.setPen(Qt.NoPen)
            p.drawRoundedRect(QRectF(x, y, bw, bh), 2, 2)
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.drawLine(int(x), int(h - 1), int(x + bw), int(h - 1))
        p.end()


class DashboardPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.body.addWidget(
            PageHeader(
                "OVERVIEW / COMMAND CENTER",
                "议会工作台",
                "把议员、会议、知识库与 Agent 产出收束在同一块控制台。",
                [
                    ("＋ 新会议", lambda: self.host.open_page("meeting"), True),
                    ("刷新遥测", self.refresh, False),
                ],
            )
        )
        self._build_hero()
        self._build_kpis()
        self._build_lower()
        self.refresh()

    def _build_hero(self):
        hero = TechFrame(self)
        hero.setMinimumHeight(250)
        hero.setStyleSheet(
            f"QFrame#TechFrame {{ background: #04110a; border: 1px solid {theme.BORDER}; border-radius: 12px; }}"
        )
        grid = QGridLayout(hero)
        grid.setContentsMargins(0, 0, 0, 0)
        self.matrix = MatrixCanvas()
        grid.addWidget(self.matrix, 0, 0)
        overlay = QWidget()
        overlay.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        row = QHBoxLayout(overlay)
        row.setContentsMargins(28, 24, 18, 18)
        text_box = QVBoxLayout()
        text_box.setSpacing(8)
        kicker = QLabel("LEGISLATIVE OPERATING SYSTEM  //  v" + self.ctx.version)
        kicker.setObjectName("PanelKicker")
        title = QLabel("THE HOUSE")
        title.setFont(display_font(34, True))
        title.setStyleSheet(f"color: {theme.TEXT}; letter-spacing: 2px;")
        sub = QLabel("下议院 · 多议员 Agent 议会")
        sub.setStyleSheet(f"color: {theme.ACCENT}; font-size: 15px;")
        desc = QLabel(
            "以人格、信条、记忆与证据为约束的本地议事系统。\n"
            "会议是状态机，知识是弹药，Agent 是执行臂。"
        )
        desc.setObjectName("Muted")
        desc.setWordWrap(True)
        chips = QHBoxLayout()
        self.hero_backend = pill("BACKEND · " + self.ctx.backend_label())
        chips.addWidget(self.hero_backend)
        chips.addWidget(pill("MODE · LOCAL / PRIVATE", theme.ACCENT_CYAN))
        chips.addStretch(1)
        text_box.addWidget(kicker)
        text_box.addWidget(title)
        text_box.addWidget(sub)
        text_box.addWidget(desc)
        text_box.addLayout(chips)
        row.addLayout(text_box, 1)
        orb = OrbWidget()
        orb.setFixedSize(260, 260)
        row.addWidget(orb, 0, Qt.AlignRight | Qt.AlignVCenter)
        grid.addWidget(overlay, 0, 0)
        self.body.addWidget(hero)

    def _build_kpis(self):
        self.kpi_grid = QGridLayout()
        self.kpi_grid.setHorizontalSpacing(12)
        self.kpi_grid.setVerticalSpacing(12)
        self.kpi_cards: dict[str, MetricCard] = {}
        metrics = [
            ("mps", "议员席位", "MEMBERS", "在册议员"),
            ("meetings", "历史会议", "SESSIONS", "含暂停会议"),
            ("docs", "知识文档", "KNOWLEDGE", "全局 + 私有"),
            ("outputs", "Agent 产出", "ARTIFACTS", "输出目录文件"),
            ("memory", "跨会记忆", "MEMORY", "议员长期记忆"),
            ("chunks", "向量分块", "VECTORS", "检索索引"),
        ]
        for i, (key, label, code, hint) in enumerate(metrics):
            card = MetricCard(label, "0", f"{code} · {hint}")
            self.kpi_cards[key] = card
            self.kpi_grid.addWidget(card, i // 3, i % 3)
        self.body.addLayout(self.kpi_grid)

    def _build_lower(self):
        lower = QHBoxLayout()
        lower.setSpacing(14)

        left = Card("最近会议", "SESSION LOG")
        self.recent = QTableWidget(0, 4)
        self.recent.setHorizontalHeaderLabels(["动议", "状态", "表决", "时间"])
        self.recent.verticalHeader().setVisible(False)
        self.recent.setSelectionBehavior(QTableWidget.SelectRows)
        self.recent.setEditTriggers(QTableWidget.NoEditTriggers)
        self.recent.setAlternatingRowColors(True)
        self.recent.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        for col in range(1, 4):
            self.recent.horizontalHeader().setSectionResizeMode(col, QHeaderView.ResizeToContents)
        self.recent.cellDoubleClicked.connect(self._open_recent)
        left.body.addWidget(self.recent, 1)
        lower.addWidget(left, 3)

        right = Card("系统脉冲", "TELEMETRY")
        self.pulse_bars = PulseBars()
        right.body.addWidget(self.pulse_bars)
        stat_row = QHBoxLayout()
        self.live_dot = PulseDot()
        stat_row.addWidget(self.live_dot)
        live = QLabel("LIVE  ·  LOCAL DB  ·  NO CLOUD SYNC")
        live.setObjectName("Faint")
        stat_row.addWidget(live)
        stat_row.addStretch(1)
        right.body.addLayout(stat_row)
        self.health = QLabel()
        self.health.setObjectName("Muted")
        self.health.setWordWrap(True)
        right.body.addWidget(self.health)
        lower.addWidget(right, 2)
        self.body.addLayout(lower)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        for text, page, primary in (
            ("召开议会会议", "meeting", True),
            ("给议员派活", "agent", False),
            ("检索知识库", "knowledge", False),
            ("查看秘书处", "secretariat", False),
            ("议员名册", "council", False),
        ):
            from ..widgets import NeonButton

            btn = NeonButton(text, primary=primary)
            btn.clicked.connect(lambda _=False, p=page: self.host.open_page(p))
            actions.addWidget(btn)
        actions.addStretch(1)
        self.body.addLayout(actions)
        self.body.addStretch(1)

    def refresh(self):
        stats = self.ctx.stats()
        for key, card in self.kpi_cards.items():
            card.set_value(str(stats.get(key, 0)))
        key_text = "密钥就绪" if self.ctx.key_ok() else "缺少 API KEY"
        self.health.setText(
            f"{self.ctx.backend_label()}　·　{key_text}\n"
            f"议员 {stats['mps']} · 阵容 {stats['councils']} · 背景 {stats['backgrounds']} · "
            f"暂停会议 {stats['paused']}"
        )
        self.hero_backend.setText("BACKEND · " + self.ctx.backend_label())
        self._refresh_recent()

    def _refresh_recent(self):
        rows = self.ctx.storage.list_meetings()[:12]
        self.recent.setRowCount(len(rows))
        for i, row in enumerate(rows):
            full = self.ctx.storage.get_meeting(row["meeting_id"]) or row
            state = full.get("state_obj") or {}
            result = state.get("result") or row.get("minutes_len") and "纪要已生成" or "—"
            values = [
                row.get("title", "未命名会议"),
                row.get("status", "—"),
                result[:28],
                row.get("updated_at", row.get("created_at", "—"))[5:16],
            ]
            for j, value in enumerate(values):
                item = QTableWidgetItem(str(value))
                if j == 1:
                    item.setForeground(QColor(theme.ACCENT if value == "running" else theme.TEXT_DIM))
                self.recent.setItem(i, j, item)
        self.recent.resizeRowsToContents()

    def _open_recent(self, row: int, col: int):
        rows = self.ctx.storage.list_meetings()[:12]
        if 0 <= row < len(rows):
            self.host.open_history(rows[row]["meeting_id"])
