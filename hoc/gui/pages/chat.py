"""一对一私聊：右侧工作区里的“议员频道”，流式输出并写入跨会话记忆。"""

from __future__ import annotations

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QColor, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...models import MP
from .. import theme
from ..widgets import NeonButton, PulseDot, TechFrame, mono_font
from ..workers import ChatWorker
from .common import PageHeader, ScrollPage, pill


class ChatPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.chat: dict | None = None
        self.mp: MP | None = None
        self.worker: ChatWorker | None = None
        self.body.addWidget(
            PageHeader(
                "PRIVATE CHANNEL / ONE-TO-ONE",
                "私下交谈",
                "带人格、用户档案、议员记忆与知识库检索的单独频道；退出时压缩成一条记忆。",
                [
                    ("新会话", self.new_chat, True),
                    ("结束并记忆", self.finish_chat, False),
                ],
            )
        )
        bar = QHBoxLayout()
        bar.setSpacing(10)
        label = QLabel("CHANNEL")
        label.setObjectName("PanelKicker")
        bar.addWidget(label)
        self.mp_box = QComboBox()
        self.mp_box.setMinimumWidth(260)
        self.mp_box.currentIndexChanged.connect(self._select_mp)
        bar.addWidget(self.mp_box)
        bar.addWidget(pill("STREAMING · ON"))
        bar.addStretch(1)
        self.live = PulseDot()
        bar.addWidget(self.live)
        self.state = QLabel("IDLE")
        self.state.setObjectName("Faint")
        bar.addWidget(self.state)
        self.body.addLayout(bar)

        frame = TechFrame()
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(0, 0, 0, 0)
        self.transcript = QTextEdit()
        self.transcript.setReadOnly(True)
        self.transcript.setFont(mono_font(11))
        self.transcript.setStyleSheet(
            f"QTextEdit {{ background: #040b07; border: none; border-radius: 8px; padding: 16px; color: {theme.TEXT}; }}"
        )
        layout.addWidget(self.transcript, 1)
        self.body.addWidget(frame, 1)

        input_frame = TechFrame()
        input_layout = QVBoxLayout(input_frame)
        input_layout.setContentsMargins(12, 10, 12, 12)
        self.input = QTextEdit()
        self.input.setPlaceholderText("向议员提问…  Ctrl+Enter 发送")
        self.input.setFixedHeight(84)
        self.input.installEventFilter(self)
        input_layout.addWidget(self.input)
        row = QHBoxLayout()
        self.hint = QLabel("上下文：人格 + 记忆 + 用户档案 + 知识库")
        self.hint.setObjectName("Faint")
        row.addWidget(self.hint, 1)
        clear = QPushButton("清空显示")
        clear.setObjectName("GhostButton")
        clear.clicked.connect(self.transcript.clear)
        row.addWidget(clear)
        self.send_btn = NeonButton("发送  ↵", primary=True)
        self.send_btn.clicked.connect(self.send)
        row.addWidget(self.send_btn)
        input_layout.addLayout(row)
        self.body.addWidget(input_frame)
        self.refresh_mps()

    def refresh_mps(self):
        current = self.mp.mp_id if self.mp else None
        self.mp_box.blockSignals(True)
        self.mp_box.clear()
        for mp in self.ctx.storage.list_mps():
            self.mp_box.addItem(f"{mp.code or '—'}  {mp.name}  ·  {mp.faction}", mp.mp_id)
        self.mp_box.blockSignals(False)
        if current:
            self.set_mp(current)

    def set_mp(self, mp: MP | str):
        if isinstance(mp, str):
            mp = self.ctx.storage.get_mp(mp)
        if not mp:
            return
        for i in range(self.mp_box.count()):
            if self.mp_box.itemData(i) == mp.mp_id:
                self.mp_box.setCurrentIndex(i)
                break
        self._select_mp()

    def _select_mp(self):
        mp_id = self.mp_box.currentData()
        if not mp_id:
            return
        self.mp = self.ctx.storage.get_mp(mp_id)
        if not self.mp:
            return
        chats = self.ctx.chat.list_chats(self.mp.mp_id)
        self.chat = chats[0] if chats else None
        self.transcript.clear()
        header = f"CHANNEL · {self.mp.name} / {self.mp.faction}\nMODEL · {self.mp.llm.get('backend', '默认')}/{self.mp.llm.get('model', '默认')}\n"
        self._insert(header, theme.ACCENT, bold=True)
        if self.chat:
            self._render_messages(self.chat)

    def _render_messages(self, chat: dict):
        for msg in chat.get("messages", []):
            role = msg.get("role")
            content = msg.get("content", "")
            if role == "user":
                self._insert("\nYOU ▸\n", theme.ACCENT_CYAN, bold=True)
                self._insert(content + "\n", theme.TEXT)
            elif role == "assistant":
                name = self.mp.name if self.mp else "MP"
                self._insert(f"\n{name.upper()} ▸\n", theme.ACCENT, bold=True)
                self._insert(content + "\n", theme.TEXT_DIM)

    def _insert(self, text: str, color: str, bold: bool = False):
        cursor = self.transcript.textCursor()
        cursor.movePosition(QTextCursor.End)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(color))
        fmt.setFont(mono_font(10, bold))
        cursor.insertText(text, fmt)
        self.transcript.setTextCursor(cursor)
        self.transcript.ensureCursorVisible()

    def eventFilter(self, obj, event):
        if obj is self.input and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key_Return, Qt.Key_Enter) and event.modifiers() & Qt.ControlModifier:
                self.send()
                return True
        return super().eventFilter(obj, event)

    def new_chat(self):
        if not self.mp:
            return
        self.chat = self.ctx.chat.create(self.mp)
        self.transcript.clear()
        self._insert(f"NEW CHANNEL · {self.mp.name}\n", theme.ACCENT, True)
        self._insert("会话已创建，提问会自动写入本地数据库。\n", theme.TEXT_DIM)

    def send(self):
        if self.worker and self.worker.isRunning():
            self.host.toast("上一条还在生成", "warn")
            return
        if not self.mp:
            return
        text = self.input.toPlainText().strip()
        if not text:
            return
        if not self.chat:
            self.chat = self.ctx.chat.create(self.mp)
        self.input.clear()
        self._insert("\nYOU ▸\n", theme.ACCENT_CYAN, True)
        self._insert(text + "\n", theme.TEXT)
        self._insert(f"\n{self.mp.name.upper()} ▸\n", theme.ACCENT, True)
        self.state.setText("GENERATING")
        self.send_btn.setEnabled(False)
        self.worker = ChatWorker(self.ctx.chat, self.mp, self.chat, text, self)
        self.worker.token.connect(lambda t: self._insert(t, theme.TEXT_DIM))
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: self.send_btn.setEnabled(True))
        self.worker.start()

    def _done(self, reply: str):
        self.state.setText("IDLE")
        self._insert("\n", theme.TEXT)
        self.host.log(f"{self.mp.name} 回复完成", "OK")

    def _failed(self, error: str):
        self.state.setText("ERROR")
        self._insert(f"\n[ERROR] {error.splitlines()[0]}\n", theme.DANGER)
        self.host.log(error.splitlines()[0], "ERR")

    def finish_chat(self):
        if not (self.mp and self.chat):
            return
        entry = self.ctx.chat.finish(self.mp, self.chat)
        if entry:
            self.host.toast("本次私聊已压缩为一条记忆")
            self.host.log(f"记忆已写入：{self.mp.name} · {entry.get('topic', '')}", "OK")
        else:
            self.host.toast("没有可记忆的内容", "warn")
