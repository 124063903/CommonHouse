"""秘书处：查看会议副产物与修订记录。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QListWidget,
    QListWidgetItem,
    QSplitter,
    QTextBrowser,
    QWidget,
)

from ... import export as export_mod
from .. import theme
from ..widgets import MarkdownView, NeonButton
from .common import Card, PageHeader, ScrollPage, pill


class SecretariatPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.docs: list[tuple[dict, dict]] = []
        self.body.addWidget(
            PageHeader(
                "SECRETARIAT / DOCUMENT DESK",
                "秘书处",
                "会议副产物：执行清单、少数意见、风险备忘；可随纪要一起导出。",
                [
                    ("刷新", self.refresh, False),
                    ("导出文书", self.export, True),
                ],
            )
        )
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        left = Card("文书列表", "DOCUMENTS")
        left.setMinimumWidth(330)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show)
        left.body.addWidget(self.list, 1)
        self.counter = pill("0 DOCS")
        left.body.addWidget(self.counter)
        split.addWidget(left)
        right = Card("正文", "PREVIEW")
        self.preview = MarkdownView()
        right.body.addWidget(self.preview, 1)
        split.addWidget(right)
        split.setSizes([360, 780])
        self.body.addWidget(split, 1)
        self.refresh()

    def refresh(self):
        self.docs.clear()
        self.list.clear()
        for summary in self.ctx.storage.list_meetings():
            meeting = self.ctx.storage.get_meeting(summary["meeting_id"]) or summary
            state = meeting.get("state_obj") or {}
            for doc in state.get("secretariat_docs") or []:
                self.docs.append((meeting, doc))
                item = QListWidgetItem(
                    f"{doc.get('title', '文书')}\n{meeting.get('title', '')} · {doc.get('status', '')}"
                )
                item.setData(Qt.UserRole, len(self.docs) - 1)
                self.list.addItem(item)
        self.counter.setText(f"{len(self.docs)} DOCS")
        if self.list.count():
            self.list.setCurrentRow(0)
        else:
            self.preview.set_markdown("# 暂无秘书处文书\n\n在会议页点「秘书处」起草，会议结束后也会自动生成。")

    def current(self):
        item = self.list.currentItem()
        if not item:
            return None, None
        idx = item.data(Qt.UserRole)
        return self.docs[idx] if 0 <= idx < len(self.docs) else (None, None)

    def _show(self, current, previous=None):
        meeting, doc = self.current()
        if not doc:
            return
        content = doc.get("content") or "（正文尚未生成）"
        head = (
            f"# {doc.get('title', '秘书处文书')}\n\n"
            f"`{doc.get('kind', '')}`　`{doc.get('status', '')}`　"
            f"会议：{meeting.get('title', '')}\n\n---\n\n"
        )
        self.preview.set_markdown(head + content)

    def export(self):
        meeting, doc = self.current()
        if not doc:
            self.host.toast("先选一份文书", "warn")
            return
        try:
            path = export_mod.save_secretariat_copy(meeting.get("state_obj") or {}, doc)
            self.host.toast(f"已导出：{path.name}")
            self.host.log(f"导出秘书处文书：{path}", "OK")
        except Exception as exc:
            self.host.toast(f"导出失败：{exc}", "err")
