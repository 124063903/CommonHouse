"""会议工作区：议程配置、完整程序轨道、实时辩论、会中指令与结果。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ... import export as export_mod
from ... import secretariat
from ...rules import RULES, get_rule
from .. import theme
from ..widgets import NeonButton, StreamView, TechFrame, mono_font
from ..workers import FunctionWorker, MeetingResumeWorker, MeetingWorker
from .common import Card, PageHeader, ScrollPage, pill


class SecretariatDraftDialog(QDialog):
    """会中发起一份秘书处文书：类型、标题、写作要求、发起人。"""

    def __init__(self, mps, current=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("秘书处 · 发起文书")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(560, 430)
        layout = QVBoxLayout(self)
        title = QLabel("SECRETARIAT / 会中文书")
        title.setObjectName("H2")
        layout.addWidget(title)
        form = QFormLayout()
        self.kind = QComboBox()
        for key, info in secretariat.KINDS.items():
            self.kind.addItem(f"{info['label']} · {info['task'][:30]}", key)
        self.doc_title = QLineEdit(secretariat.KINDS["custom"]["label"])
        self.requester = QComboBox()
        self.requester.addItem("我（用户议员）", ("user", "user", {}))
        for mp in mps:
            self.requester.addItem(f"{mp.code} {mp.name}", (mp.name, mp.mp_id, dict(mp.llm)))
        if current:
            for i in range(self.requester.count()):
                if self.requester.itemData(i)[1] == current.mp_id:
                    self.requester.setCurrentIndex(i)
                    break
        self.brief = QTextEdit()
        self.brief.setMinimumHeight(160)
        self.brief.setPlaceholderText("希望秘书处重点写什么：执行责任、时限、风险、需要复会核实的条件…")
        form.addRow("类型", self.kind)
        form.addRow("标题", self.doc_title)
        form.addRow("发起人", self.requester)
        form.addRow("写作要求", self.brief)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("开始起草")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def payload(self) -> dict:
        name, mp_id, override = self.requester.currentData()
        return {
            "kind": self.kind.currentData(),
            "title": self.doc_title.text().strip() or "会议文书",
            "brief": self.brief.toPlainText().strip(),
            "requested_by": name,
            "requested_by_id": mp_id,
            "override": override,
        }


class LinkPickerDialog(QDialog):
    def __init__(self, rows, selected: list[str], parent=None):
        super().__init__(parent)
        self.setWindowTitle("关联会议")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(620, 460)
        layout = QVBoxLayout(self)
        title = QLabel("REFERENCE / 关联历史会议")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel("勾选后，会议纪要与结论会自动进入本次会议的参考资料。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self.list = QListWidget()
        selected = set(selected or [])
        for row in rows:
            item = QListWidgetItem(f"{row['title']}\n{row['status']} · {row['created_at'][:16]} · {row['motion'][:60]}")
            item.setData(Qt.UserRole, row["meeting_id"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if row["meeting_id"] in selected else Qt.Unchecked)
            self.list.addItem(item)
        layout.addWidget(self.list)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("应用关联")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def ids(self) -> list[str]:
        result = []
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.checkState() == Qt.Checked:
                result.append(item.data(Qt.UserRole))
        return result


class MeetingAdvancedDialog(QDialog):
    """不常用的标题和关联会议，放到独立对话框，避免主表单过长。"""

    def __init__(self, ctx, title: str, linked: list[str], parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("会议高级设置")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(560, 430)
        layout = QVBoxLayout(self)
        head = QLabel("ADVANCED / 标题与参考资料")
        head.setObjectName("H2")
        layout.addWidget(head)
        form = QFormLayout()
        self.title = QLineEdit(title)
        self.title.setPlaceholderText("留空自动取动议前 24 字")
        self.list = QListWidget()
        selected = set(linked or [])
        for row in ctx.storage.list_meetings():
            item = QListWidgetItem(f"{row['title']} · {row['created_at'][:16]}")
            item.setData(Qt.UserRole, row["meeting_id"])
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if row["meeting_id"] in selected else Qt.Unchecked)
            self.list.addItem(item)
        form.addRow("会议标题", self.title)
        form.addRow("关联会议", self.list)
        layout.addLayout(form)
        hint = QLabel("关联会议的纪要与结论会自动进入本次会议的参考资料。")
        hint.setObjectName("Faint")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("应用")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def ids(self) -> list[str]:
        return [
            self.list.item(i).data(Qt.UserRole)
            for i in range(self.list.count())
            if self.list.item(i).checkState() == Qt.Checked
        ]


class MeetingPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.worker: MeetingWorker | None = None
        self.last_state: dict | None = None
        self._resume_row: dict | None = None
        self.body.addWidget(
            PageHeader(
                "SESSIONS / PARLIAMENTARY ENGINE",
                "议会会议",
                "议长主持、议员辩论、全员表决；完整程序、插话、修正案、秘书处与恢复会议都在这一页。",
                [
                    ("刷新配置", self.refresh, False),
                    ("历史会议", lambda: self.host.open_page("history"), False),
                ],
            )
        )
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        config = Card("议程设置", "MOTION CONTROL")
        config.setMinimumWidth(380)
        grid = QGridLayout()
        grid.setHorizontalSpacing(10)
        grid.setVerticalSpacing(6)

        def field(row: int, col: int, label: str, widget):
            box = QVBoxLayout()
            box.setSpacing(2)
            lab = QLabel(label)
            lab.setObjectName("Faint")
            box.addWidget(lab)
            box.addWidget(widget)
            grid.addLayout(box, row, col)

        self.council = QComboBox()
        self.council.currentIndexChanged.connect(self._sync_speaker_pool)
        self.rule = QComboBox()
        self.rule.currentIndexChanged.connect(self._sync_threshold)
        self.background = QComboBox()
        self.mode = QComboBox()
        self.mode.addItem("生活 / LIFE", "life")
        self.mode.addItem("故事 / STORY", "story")
        self.rounds = QSpinBox()
        self.rounds.setRange(1, 8)
        self.rounds.setValue(2)
        self.speaker = QComboBox()
        self.speaker.addItem("AI 议长", "ai")
        self.speaker.addItem("我担任议长", "user")
        self.speaker.currentIndexChanged.connect(self._sync_speaker_pool)
        self.speaker_model = QComboBox()
        self.speaker_model.setToolTip("AI 议长借用哪位议员的模型与人格")
        self.threshold = QComboBox()
        self.threshold.addItem("普通 50%", 0.5)
        self.threshold.addItem("重大 66.67%", 0.6667)
        self.manual = QCheckBox("手动逐步：每段发言后等我指令")
        self.manual.setToolTip("关闭时自动跑完整场；开启后可逐段插话、修正、表决")
        self._advanced_title = ""
        self._advanced_links: list[str] = []
        self.advanced_btn = NeonButton("高级：标题 / 关联会议", primary=False)
        self.advanced_btn.clicked.connect(self._advanced)
        self.motion = QTextEdit()
        self.motion.setPlaceholderText("输入本次动议，例如：是否把应急金扩大到十二个月？")
        self.motion.setMinimumHeight(76)
        field(0, 0, "阵容", self.council)
        field(0, 1, "模式", self.mode)
        field(1, 0, "议事规则", self.rule)
        field(1, 1, "辩论轮数", self.rounds)
        field(2, 0, "背景", self.background)
        field(2, 1, "议长安排", self.speaker)
        field(3, 0, "议长模型", self.speaker_model)
        field(3, 1, "表决门槛", self.threshold)
        grid.addWidget(self.manual, 4, 0, 1, 2)
        grid.addWidget(self.advanced_btn, 5, 0, 1, 2)
        grid.addWidget(self.motion, 6, 0, 1, 2)
        config.body.addLayout(grid)
        self.start_btn = NeonButton("▶  一键召开", primary=True)
        self.start_btn.clicked.connect(self.start)
        config.body.addWidget(self.start_btn)

        self.phase = QLabel("IDLE / 等待动议")
        self.phase.setObjectName("Faint")
        config.body.addWidget(self.phase)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.progress.setMaximumHeight(7)
        config.body.addWidget(self.progress)
        config.body.addStretch(1)
        split.addWidget(config)

        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.setSpacing(10)
        controls = Card("会中指令", "FLOOR COMMANDS")
        controls.setMaximumHeight(136)
        row1 = QHBoxLayout()
        self.pause_btn = NeonButton("暂停保存", primary=False)
        self.pause_btn.clicked.connect(self.pause)
        self.pause_btn.setEnabled(False)
        self.next_btn = NeonButton("下一位", primary=False)
        self.next_btn.clicked.connect(lambda: self._send("next"))
        self.next_btn.setEnabled(False)
        self.vote_btn = NeonButton("立即表决", primary=False)
        self.vote_btn.clicked.connect(self.vote_now)
        self.vote_btn.setEnabled(False)
        for btn in (self.pause_btn, self.next_btn, self.vote_btn):
            row1.addWidget(btn)
        controls.body.addLayout(row1)
        row2 = QHBoxLayout()
        for text, cb in (("插话", self.interject), ("我发言", self.speak), ("修正案", self.amend)):
            btn = NeonButton(text, primary=False)
            btn.clicked.connect(cb)
            row2.addWidget(btn)
        controls.body.addLayout(row2)
        row3 = QHBoxLayout()
        for text, cb in (
            ("秘书处", self.secretariat_draft),
            ("关联会议", self.manage_links),
            ("恢复会议", self.resume_meeting),
        ):
            btn = NeonButton(text, primary=False)
            btn.clicked.connect(cb)
            row3.addWidget(btn)
        controls.body.addLayout(row3)
        rl.addWidget(controls)
        timeline_card = Card("程序轨道", "FLOOR TIMELINE")
        timeline_card.setMaximumHeight(82)
        self.timeline = QListWidget()
        self.timeline.setFont(mono_font(10))
        timeline_card.body.addWidget(self.timeline)
        rl.addWidget(timeline_card)

        workspace = TechFrame()
        wl = QVBoxLayout(workspace)
        wl.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        title = QLabel("LIVE TRANSCRIPT")
        title.setObjectName("PanelKicker")
        head.addWidget(title)
        head.addStretch(1)
        self.chip = pill("STANDBY", theme.TEXT_DIM)
        head.addWidget(self.chip)
        self.minutes_btn = NeonButton("查看纪要", primary=False)
        self.minutes_btn.setEnabled(False)
        self.minutes_btn.clicked.connect(self.show_minutes)
        self.export_btn = NeonButton("导出", primary=False)
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self.export_current)
        head.addWidget(self.minutes_btn)
        head.addWidget(self.export_btn)
        wl.addLayout(head)
        self.result = QLabel("会议尚未开始。")
        self.result.setWordWrap(True)
        self.result.setObjectName("Muted")
        self.result.setMaximumHeight(38)
        wl.addWidget(self.result)
        self.stream = StreamView()
        self.stream.setMinimumHeight(150)
        wl.addWidget(self.stream, 1)
        rl.addWidget(workspace, 1)
        split.addWidget(right)
        split.setSizes([380, 820])
        self.body.addWidget(split, 1)
        self.refresh()

    # ------------------------------------------------------------ 表单
    def refresh(self):
        current = self.council.currentData()
        self.council.blockSignals(True)
        self.council.clear()
        for c in self.ctx.storage.list_councils():
            self.council.addItem(f"{c['name']}  ·  {c['count']} 席", c["name"])
        if current:
            idx = self.council.findData(current)
            if idx >= 0:
                self.council.setCurrentIndex(idx)
        self.council.blockSignals(False)

        current_rule = self.rule.currentData()
        self.rule.blockSignals(True)
        self.rule.clear()
        for key, rule in RULES.items():
            self.rule.addItem(rule.name, key)
            self.rule.setItemData(self.rule.count() - 1, f"{rule.name} · {rule.origin}", Qt.ToolTipRole)
        if current_rule:
            idx = self.rule.findData(current_rule)
            if idx >= 0:
                self.rule.setCurrentIndex(idx)
        self.rule.blockSignals(False)

        current_bg = self.background.currentData()
        self.background.clear()
        self.background.addItem("不使用背景 / NONE", "")
        for bg in self.ctx.storage.list_backgrounds():
            self.background.addItem(bg["name"], bg["bg_id"])
        if current_bg:
            idx = self.background.findData(current_bg)
            if idx >= 0:
                self.background.setCurrentIndex(idx)
        self._sync_speaker_pool()
        self._sync_threshold()

    def _council_mps(self):
        name = self.council.currentData()
        return self.ctx.storage.council_mps(name) if name else self.ctx.storage.list_mps()

    def _sync_speaker_pool(self):
        current = self.speaker_model.currentData()
        self.speaker_model.clear()
        for mp in self._council_mps():
            self.speaker_model.addItem(f"{mp.code} {mp.name}", mp.mp_id)
        if current:
            idx = self.speaker_model.findData(current)
            if idx >= 0:
                self.speaker_model.setCurrentIndex(idx)
        self.speaker_model.setEnabled(self.speaker.currentData() == "ai")

    def _sync_threshold(self):
        is_beijing = self.rule.currentData() == "beijing"
        self.threshold.setEnabled(is_beijing)
        self.threshold.setToolTip(
            "北京议事规则下可按事项重要程度提高门槛" if is_beijing else "当前规则按简单多数"
        )

    def _set_running(self, running: bool):
        self.start_btn.setEnabled(not running)
        self.pause_btn.setEnabled(running)
        self.next_btn.setEnabled(running and self.manual.isChecked())
        self.vote_btn.setEnabled(running)
        self.export_btn.setEnabled(bool(self.last_state))

    def _send(self, command: str, payload=None):
        if not self.worker or not self.worker.isRunning():
            self.host.toast("会议没有在运行", "warn")
            return
        self.worker.push(command, payload)
        if command == "next":
            self.next_btn.setEnabled(False)
            self.chip.setText("RUNNING")
            self.phase.setText("RUNNING / 正在生成下一位发言")

    # ------------------------------------------------------------ 启动
    def start(self):
        if self.worker and self.worker.isRunning():
            self.host.toast("会议正在运行；先暂停或结束", "warn")
            return
        motion = self.motion.toPlainText().strip()
        if not motion:
            self.host.toast("先写一条动议", "warn")
            self.motion.setFocus()
            return
        mps = self._council_mps()
        if not mps:
            self.host.toast("这个阵容没有议员，请到议员名册编辑阵容", "warn")
            return
        council_name = self.council.currentData() or "全部议员"
        linked = list(self._advanced_links)
        bg_id = self.background.currentData()
        bg = self.ctx.storage.get_background(bg_id) if bg_id else None
        self.stream.clear()
        self.timeline.clear()
        self.stream.add_header("SESSION START", theme.ACCENT)
        self.stream.append_block(
            f"motion  : {motion}\nrule    : {self.rule.currentText()}\n"
            f"council : {council_name}\nmembers : {', '.join(m.name for m in mps)}",
            theme.TEXT_DIM,
        )
        self._add_timeline("OPEN", f"动议：{motion[:44]}")
        self._add_timeline("RULE", self.rule.currentText())
        self._add_timeline("MEMBERS", "、".join(m.name for m in mps))
        self.result.setText("辩论进行中…")
        self.phase.setText("OPENING / 议长宣布开会")
        self.chip.setText("RUNNING")
        self.chip.setStyleSheet(f"color: {theme.ACCENT}; border-color: {theme.ACCENT};")
        self.progress.setRange(0, 0)
        self.start_btn.setEnabled(False)
        self.minutes_btn.setEnabled(False)
        self.export_btn.setEnabled(False)
        threshold = self.threshold.currentData() if self.rule.currentData() == "beijing" else None
        self._launch_worker(
            MeetingWorker(
                self.ctx.storage,
                self.ctx.client,
                self.ctx.kb,
                self.ctx.cfg,
                mps,
                self.ctx.memory,
                motion=motion,
                mode=self.mode.currentData(),
                council=council_name,
                rule=self.rule.currentData(),
                rounds=self.rounds.value(),
                speaker_mode=self.speaker.currentData(),
                speaker_mp_id=self.speaker_model.currentData() if self.speaker.currentData() == "ai" else None,
                title=self._advanced_title or None,
                threshold=threshold,
                background=bg,
                linked_ids=linked,
                auto_advance=not self.manual.isChecked(),
                secretariat=self.ctx.secretariat,
                parent=self,
            )
        )
        self.host.log(f"会议开始：{motion[:40]}", "SYS")

    def _launch_worker(self, worker: MeetingWorker):
        self.worker = worker
        worker.speaker.connect(self._speaker)
        worker.token.connect(self.stream.append_token)
        worker.phase.connect(self._phase)
        worker.note.connect(self._note)
        worker.awaiting.connect(self._awaiting)
        worker.paused.connect(self._paused)
        worker.state_changed.connect(self._state_changed)
        worker.done.connect(self._done)
        worker.failed.connect(self._failed)
        worker.finished.connect(lambda: self._set_running(False))
        worker.start()
        self._set_running(True)

    # ------------------------------------------------------------ 信号
    def _add_timeline(self, kind: str, text: str):
        item = QListWidgetItem(f"{kind:<9} {text}")
        item.setToolTip(text)
        if kind in ("OPEN", "CLOSED"):
            item.setForeground(Qt.GlobalColor.white)
        self.timeline.addItem(item)
        self.timeline.scrollToBottom()

    def _speaker(self, name: str, _: str):
        self.stream.add_header(name.upper(), theme.ACCENT_CYAN if name in ("议长", "提案人") else theme.ACCENT)
        self._add_timeline("SPEAK", f"{name} 发言")
        self.host.console.tabs.setCurrentWidget(self.host.console.trace)

    def _phase(self, phase: str, text: str):
        labels = {
            "opening": "OPENING",
            "seconding": "SECOND",
            "proposal": "PROPOSAL",
            "debate": "DEBATE",
            "voting": "VOTE",
            "closed": "CLOSED",
            "paused": "PAUSED",
            "secretariat": "SEC",
        }
        self.phase.setText(f"{labels.get(phase, phase.upper())} / {text}")
        self.chip.setText(labels.get(phase, phase.upper()))
        if phase in ("voting", "paused", "closed"):
            self._add_timeline(labels.get(phase, phase.upper()), text)
        if phase in ("voting", "paused", "closed"):
            self.progress.setRange(0, 1)
            self.progress.setValue(1 if phase in ("voting", "closed") else 0)
        self.host.console.trace_step(phase, text)

    def _note(self, kind: str, text: str):
        self.stream.append_block(text, theme.TEXT_DIM)
        self._add_timeline(kind.upper()[:9], text)

    def _awaiting(self, mp):
        self.chip.setText("WAITING")
        self.phase.setText(f"WAITING / {mp.name} 已发言，等待你的下一步")
        self.next_btn.setEnabled(True)
        self.host.toast(f"{mp.name} 已发言：可下一位 / 插话 / 修正 / 表决", "info")

    def _paused(self, state: dict):
        self.last_state = state
        self.chip.setText("PAUSED")
        self.chip.setStyleSheet(f"color: {theme.WARN}; border-color: {theme.WARN};")
        self.phase.setText("PAUSED / 会议已保存，可恢复")
        self.result.setText(f"会议已暂停 · {state.get('meeting_id', '')} · 可点「恢复会议」继续")
        self.result.setToolTip(self.result.text())
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        self.vote_btn.setEnabled(False)
        self.minutes_btn.setEnabled(bool(state.get("minutes")))
        self.host.toast("会议已暂停保存，可从「恢复会议」继续", "warn")
        self.host.refresh_all()

    def _state_changed(self, state: dict):
        self.last_state = state

    def _done(self, state: dict, summary: dict, minutes: str):
        self.last_state = state
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        self.chip.setText("CLOSED")
        self.chip.setStyleSheet(f"color: {theme.ACCENT}; border-color: {theme.ACCENT};")
        self.phase.setText("CLOSED / 纪要已生成")
        text = summary.get("result") or state.get("result") or "会议结束"
        self.result.setText(
            f"{text} · 纪要 {len(minutes or '')} 字 · {state.get('meeting_id', '')}"
        )
        self.result.setToolTip(self.result.text())
        self.minutes_btn.setEnabled(bool(minutes))
        self.export_btn.setEnabled(True)
        self._add_timeline("CLOSED", text)
        self.host.toast("会议结束，纪要与记忆已落库")
        self.host.log(f"会议结束：{text}", "OK")
        self.host.refresh_all()

    def _failed(self, error: str):
        first = error.splitlines()[0] if error else "未知错误"
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.chip.setText("ERROR")
        self.chip.setStyleSheet(f"color: {theme.DANGER}; border-color: {theme.DANGER};")
        self.phase.setText("ERROR / 会议中断")
        self.result.setText(first)
        self.stream.add_header("ERROR", theme.DANGER)
        self.stream.append_block(error, theme.DANGER)
        self._add_timeline("ERROR", first)
        self.start_btn.setEnabled(True)
        self.pause_btn.setEnabled(False)
        self.next_btn.setEnabled(False)
        self.vote_btn.setEnabled(False)
        self.host.log(first, "ERR")
        self.host.toast("会议执行失败，详情已写入 Transcript / Console", "err")

    # ------------------------------------------------------------ 会中指令
    def pause(self):
        if not self.worker or not self.worker.isRunning():
            return
        self.worker.push("pause")
        self.phase.setText("PAUSED / 正在保存会议状态…")

    def vote_now(self):
        if not self.worker or not self.worker.isRunning():
            return
        if QMessageBox.question(self, "立即表决", "结束辩论并立即进入全员表决？") != QMessageBox.Yes:
            return
        self.worker.push("vote")

    def interject(self):
        text, ok = QInputDialog.getMultiLineText(self, "插话", "你的插话会进入后续议员的上下文：")
        if ok and text.strip():
            self._send("interject", text.strip())

    def speak(self):
        text, ok = QInputDialog.getMultiLineText(self, "我发言", "以议员身份把你的发言写入会议记录：")
        if ok and text.strip():
            self._send("speech", text.strip())

    def amend(self):
        text, ok = QInputDialog.getMultiLineText(self, "修正案", "修正案会改写动议文本，并从第 1 轮重新辩论：")
        if ok and text.strip():
            if QMessageBox.question(self, "提交修正案", "确认提交修正案并重新开始辩论？") == QMessageBox.Yes:
                self._send("amend", text.strip())

    def _advanced(self):
        dialog = MeetingAdvancedDialog(self.ctx, self._advanced_title, self._advanced_links, self)
        if dialog.exec() == QDialog.Accepted:
            self._advanced_title = dialog.title.text().strip()
            self._advanced_links = dialog.ids()
            self.host.toast(
                f"高级设置已应用：{len(self._advanced_links)} 场关联会议"
                + ("，自定义标题" if self._advanced_title else "")
            )

    def manage_links(self):
        rows = self.ctx.storage.list_meetings()
        current = (self.last_state or {}).get("linked_meeting_ids") or self._advanced_links
        if not rows:
            self.host.toast("还没有历史会议可关联", "warn")
            return
        dialog = LinkPickerDialog(rows, current, self)
        if dialog.exec() == QDialog.Accepted:
            ids = dialog.ids()
            if self.worker and self.worker.isRunning():
                self._send("links", ids)
            else:
                self._advanced_links = ids
                self.host.toast(f"已选择 {len(ids)} 场关联会议，召开时生效")

    def secretariat_draft(self):
        if not self.worker or not self.worker.isRunning():
            self.host.toast("秘书处会中文书需要在会议运行中发起", "warn")
            return
        mps = self._council_mps()
        dialog = SecretariatDraftDialog(mps, parent=self)
        if dialog.exec() == QDialog.Accepted:
            self._send("secretariat", dialog.payload())

    # ------------------------------------------------------------ 恢复 / 导出
    def resume_meeting(self):
        if self.worker and self.worker.isRunning():
            self.host.toast("当前有会议在运行", "warn")
            return
        rows = self.ctx.storage.list_meetings(status="paused")
        if not rows:
            self.host.toast("没有暂停中的会议", "warn")
            return
        labels = [f"{r['title']} · {r['created_at'][:16]} · {r['motion'][:40]}" for r in rows]
        choice, ok = QInputDialog.getItem(self, "恢复会议", "选择要恢复的暂停会议：", labels, 0, False)
        if not ok:
            return
        row = rows[labels.index(choice)]
        row = self.ctx.storage.get_meeting(row["meeting_id"]) or row
        self.stream.clear()
        self.timeline.clear()
        self._add_timeline("RESUME", row["title"])
        self.result.setText("正在恢复会议…")
        self._launch_worker(
            MeetingResumeWorker(
                self.ctx.storage,
                self.ctx.client,
                self.ctx.kb,
                self.ctx.cfg,
                self.ctx.storage.list_mps(),
                self.ctx.memory,
                motion=row["motion"],
                mode=row["mode"],
                council=row.get("council") or "恢复会议",
                rule=(row.get("state_obj") or {}).get("rule", "simple"),
                rounds=int((row.get("state_obj") or {}).get("total_rounds", 2)),
                auto_advance=not self.manual.isChecked(),
                secretariat=self.ctx.secretariat,
                resume_row=row,
                parent=self,
            )
        )

    def export_current(self):
        if not self.last_state:
            self.host.toast("还没有可导出的会议", "warn")
            return
        fmt, ok = QInputDialog.getItem(self, "导出会议", "格式：", ["Markdown", "纯文本", "两种都要"], 0, False)
        if not ok:
            return
        try:
            paths = []
            if fmt in ("Markdown", "两种都要"):
                paths.append(export_mod.save_export(self.last_state, "md"))
            if fmt in ("纯文本", "两种都要"):
                paths.append(export_mod.save_export(self.last_state, "txt"))
            self.host.toast("已导出：" + "；".join(str(p) for p in paths))
            self.host.log("会议已导出：" + "；".join(str(p) for p in paths), "OK")
        except Exception as exc:
            self.host.toast(f"导出失败：{exc}", "err")

    def show_minutes(self):
        if not self.last_state:
            return
        minutes = self.last_state.get("minutes") or self.last_state.get("result") or ""
        self.host.show_text_dialog("会议纪要", minutes)
