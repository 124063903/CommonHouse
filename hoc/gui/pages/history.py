"""历史会议：回看纪要、发言与表决，并导出一份 Markdown。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from ... import export as export_mod
from .. import theme
from ..widgets import MarkdownView, NeonButton, TechFrame, mono_font
from .common import Card, PageHeader, ScrollPage, pill


class HistoryPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.rows: list[dict] = []
        self.body.addWidget(
            PageHeader(
                "ARCHIVE / SESSION RETRIEVAL",
                "历史会议",
                "检索历史、回看完整发言与表决，并导出可复核的纪要。",
                [
                    ("刷新", self.refresh, False),
                    ("导出当前", self.export, True),
                ],
            )
        )
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        left = Card("会议索引", "SESSIONS")
        left.setMinimumWidth(340)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show)
        left.body.addWidget(self.list, 1)
        self.count = pill("0 SESSIONS")
        left.body.addWidget(self.count)
        split.addWidget(left)
        right = Card("纪要预览", "MINUTES")
        self.preview = MarkdownView()
        right.body.addWidget(self.preview, 1)
        split.addWidget(right)
        split.setSizes([380, 760])
        self.body.addWidget(split, 1)
        self.refresh()

    def refresh(self, select_id: str | None = None):
        self.rows = self.ctx.storage.list_meetings()
        self.list.clear()
        for row in self.rows:
            full = self.ctx.storage.get_meeting(row["meeting_id"]) or row
            state = full.get("state_obj") or {}
            result = state.get("result") or ("纪要已生成" if row.get("minutes_len") else "—")
            item = QListWidgetItem(
                f"{row.get('title', '未命名')}\n{row.get('status', '')} · {result[:40]}"
            )
            item.setData(Qt.UserRole, row["meeting_id"])
            self.list.addItem(item)
        self.count.setText(f"{len(self.rows)} SESSIONS")
        idx = 0
        if select_id:
            for i, row in enumerate(self.rows):
                if row["meeting_id"] == select_id:
                    idx = i
                    break
        if self.list.count():
            self.list.setCurrentRow(idx)

    def current_row(self) -> dict | None:
        item = self.list.currentItem()
        if not item:
            return None
        mid = item.data(Qt.UserRole)
        return next((r for r in self.rows if r["meeting_id"] == mid), None)

    def _show(self, current, previous=None):
        row = self.current_row()
        if not row:
            return
        full = self.ctx.storage.get_meeting(row["meeting_id"]) or row
        state = dict(full.get("state_obj") or {})
        if full.get("minutes") and not state.get("minutes"):
            state["minutes"] = full["minutes"]
        self.preview.set_markdown(export_mod.render_markdown(state))

    def export(self):
        row = self.current_row()
        if not row:
            self.host.toast("先选一场会议", "warn")
            return
        try:
            full = self.ctx.storage.get_meeting(row["meeting_id"]) or row
            state = dict(full.get("state_obj") or {})
            if full.get("minutes") and not state.get("minutes"):
                state["minutes"] = full["minutes"]
            path = export_mod.save_export(state, "md")
            self.host.toast(f"已导出：{path.name}")
            self.host.log(f"导出纪要：{path}", "OK")
        except Exception as exc:
            self.host.toast(f"导出失败：{exc}", "err")
