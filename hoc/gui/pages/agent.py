"""议员 Agent 工作区：技能选择、文件注入、流式产出与自学习。"""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...models import MP
from ...skills import SKILLS
from .. import theme
from ..widgets import MarkdownView, NeonButton, TechFrame, mono_font
from ..workers import AgentWorker, LearnWorker
from .common import Card, PageHeader, ScrollPage, pill


class AgentPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.mp: MP | None = None
        self.worker = None
        self.artifact = None
        self.output_file: str | None = None
        self.body.addWidget(
            PageHeader(
                "AGENT / SKILL RUNTIME",
                "议员 Agent",
                "15 项技能：写作、文档、调研、数据、图表、图片、知识库与自学习。",
                [
                    ("刷新", self.refresh, False),
                    ("打开产出目录", lambda: self._open_path(str(self.ctx.cfg.get("skills", {}).get("output_dir", "outputs"))), False),
                ],
            )
        )
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)

        control = Card("任务控制", "PROMPT CONSOLE")
        control.setMinimumWidth(330)
        form = QVBoxLayout()
        form.setSpacing(8)
        self.mp_box = QComboBox()
        form.addWidget(self._label("议员 / MEMBER"))
        form.addWidget(self.mp_box)
        self.skill_box = QComboBox()
        for skill in sorted(SKILLS.values(), key=lambda s: (s.category, s.name)):
            self.skill_box.addItem(f"{skill.category}  ·  {skill.name}", skill.key)
        form.addWidget(self._label("技能 / SKILL"))
        form.addWidget(self.skill_box)
        self.task = QTextEdit()
        self.task.setPlaceholderText("给议员的任务说明。文档技能可先选择本地文件；自学习填主题。")
        self.task.setMinimumHeight(150)
        form.addWidget(self._label("任务 / TASK"))
        form.addWidget(self.task)
        file_row = QHBoxLayout()
        self.file_path = QLineEdit()
        self.file_path.setPlaceholderText("可选：txt / md / docx / pdf / csv / xlsx / png")
        browse = QPushButton("浏览")
        browse.setObjectName("GhostButton")
        browse.clicked.connect(self._browse)
        file_row.addWidget(self.file_path, 1)
        file_row.addWidget(browse)
        form.addWidget(self._label("附件 / ATTACH"))
        form.addLayout(file_row)
        self.run_btn = NeonButton("▶  执行技能", primary=True)
        self.run_btn.clicked.connect(self.run)
        form.addWidget(self.run_btn)
        self.learn_btn = NeonButton("◇  让这位议员自学习", primary=False)
        self.learn_btn.clicked.connect(self.run_learning)
        form.addWidget(self.learn_btn)
        self.state = QLabel("IDLE")
        self.state.setObjectName("Faint")
        form.addWidget(self.state)
        control.body.addLayout(form)
        control.body.addStretch(1)
        split.addWidget(control)

        workspace = TechFrame()
        wl = QVBoxLayout(workspace)
        wl.setContentsMargins(14, 12, 14, 12)
        top = QHBoxLayout()
        kicker = QLabel("ARTIFACT VIEWER")
        kicker.setObjectName("PanelKicker")
        top.addWidget(kicker)
        top.addStretch(1)
        self.chip = pill("NO ARTIFACT", theme.TEXT_DIM)
        top.addWidget(self.chip)
        wl.addLayout(top)
        self.output = MarkdownView()
        self.output.setPlaceholderText("执行技能后，产出会显示在这里。")
        wl.addWidget(self.output, 1)
        log_head = QHBoxLayout()
        log_title = QLabel("RUNTIME TRACE")
        log_title.setObjectName("PanelKicker")
        log_head.addWidget(log_title)
        log_head.addStretch(1)
        self.open_btn = QPushButton("打开产物")
        self.open_btn.setObjectName("GhostButton")
        self.open_btn.clicked.connect(self._open_artifact)
        self.open_btn.setEnabled(False)
        log_head.addWidget(self.open_btn)
        wl.addLayout(log_head)
        self.trace = QTextEdit()
        self.trace.setReadOnly(True)
        self.trace.setFixedHeight(130)
        self.trace.setFont(mono_font(10))
        wl.addWidget(self.trace)
        split.addWidget(workspace)
        split.setSizes([360, 800])
        self.body.addWidget(split, 1)
        self.refresh()

    @staticmethod
    def _label(text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("PanelKicker")
        return label

    def refresh(self):
        current = self.mp.mp_id if self.mp else None
        self.mp_box.blockSignals(True)
        self.mp_box.clear()
        for mp in self.ctx.storage.list_mps():
            self.mp_box.addItem(f"{mp.code or '—'}  {mp.name}  ·  {mp.faction}", mp.mp_id)
        self.mp_box.blockSignals(False)
        if current:
            for i in range(self.mp_box.count()):
                if self.mp_box.itemData(i) == current:
                    self.mp_box.setCurrentIndex(i)
                    break
        self._sync_mp()

    def set_mp(self, mp: MP | str):
        if isinstance(mp, str):
            mp = self.ctx.storage.get_mp(mp)
        if not mp:
            return
        for i in range(self.mp_box.count()):
            if self.mp_box.itemData(i) == mp.mp_id:
                self.mp_box.setCurrentIndex(i)
                break
        self._sync_mp()

    def set_skill(self, key: str):
        idx = self.skill_box.findData(key)
        if idx >= 0:
            self.skill_box.setCurrentIndex(idx)

    def _sync_mp(self):
        mp_id = self.mp_box.currentData()
        self.mp = self.ctx.storage.get_mp(mp_id) if mp_id else None

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择附件")
        if path:
            self.file_path.setText(path)

    def _append_log(self, text: str, color: str = theme.TEXT_DIM):
        self.trace.append(f'<span style="color:{color}">{text}</span>')

    def run(self):
        if self.worker and self.worker.isRunning():
            self.host.toast("任务仍在运行", "warn")
            return
        self._sync_mp()
        if not self.mp:
            self.host.toast("没有可用议员", "warn")
            return
        skill_key = self.skill_box.currentData()
        skill = SKILLS.get(skill_key)
        if not skill:
            return
        if skill.handler == "learning":
            self.run_learning()
            return
        task = self.task.toPlainText().strip()
        if not task:
            self.host.toast("先填写任务说明", "warn")
            self.task.setFocus()
            return
        attach = self.file_path.text().strip() or None
        if skill.file_mode in ("data", "image") and not attach:
            self.host.toast("这个技能需要先选择文件", "warn")
            return
        self.output.clear()
        self.trace.clear()
        self.chip.setText("RUNNING")
        self.chip.setStyleSheet(f"color: {theme.ACCENT}; border-color: {theme.ACCENT};")
        self.state.setText("RUNNING")
        self.run_btn.setEnabled(False)
        self.learn_btn.setEnabled(False)
        self._append_log(f"$ agent {self.mp.code} --skill {skill.key}", theme.ACCENT)
        self.worker = AgentWorker(self.ctx.agent, self.mp, skill.key, task, attach, self)
        self.worker.token.connect(self.output.insertPlainText)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self.host.log(f"Agent 启动：{self.mp.name} / {skill.name}", "SYS")

    def _progress(self, kind: str, message: str):
        colors = {
            "think": theme.PURPLE,
            "act": theme.BLUE,
            "observe": theme.ACCENT,
            "error": theme.DANGER,
        }
        self._append_log(f"[{kind:<7}] {message}", colors.get(kind, theme.TEXT_DIM))
        self.host.console.trace_step(kind, message)

    def _done(self, artifact):
        self.artifact = artifact
        self.output.set_markdown(artifact.text)
        self.chip.setText("ARTIFACT READY")
        self.chip.setStyleSheet(f"color: {theme.ACCENT}; border-color: {theme.ACCENT};")
        self.state.setText("DONE")
        self.open_btn.setEnabled(bool(artifact.md_path or artifact.assets))
        self.output_file = str(artifact.md_path or (artifact.assets[0] if artifact.assets else "") or "")
        self._append_log(artifact.summary(), theme.ACCENT)
        if artifact.error:
            self._append_log(artifact.error, theme.WARN)
        self.host.toast("Agent 产出已落盘")
        self.host.log(f"Agent 完成：{artifact.title}", "OK")
        self.host.refresh_all()

    def _failed(self, error: str):
        self.chip.setText("ERROR")
        self.chip.setStyleSheet(f"color: {theme.DANGER}; border-color: {theme.DANGER};")
        self.state.setText("ERROR")
        self.output.setPlainText(error)
        self._append_log(error.splitlines()[0], theme.DANGER)
        self.host.log(error.splitlines()[0], "ERR")
        self.host.toast("Agent 执行失败", "err")

    def _finished(self):
        self.run_btn.setEnabled(True)
        self.learn_btn.setEnabled(True)

    def _open_artifact(self):
        if self.output_file:
            self._open_path(self.output_file)

    def _open_path(self, path: str):
        p = Path(path)
        if not p.is_absolute():
            p = Path.cwd() / p
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(p)))

    def run_learning(self):
        if self.worker and self.worker.isRunning():
            self.host.toast("任务仍在运行", "warn")
            return
        self._sync_mp()
        if not self.mp:
            return
        topic = self.task.toPlainText().strip()
        if not topic:
            self.host.toast("把学习主题写在任务框里", "warn")
            return
        self.trace.clear()
        self.output.setPlainText("议员正在联网检索、阅读页面并整理私有知识库…\n")
        self.chip.setText("LEARNING")
        self.chip.setStyleSheet(f"color: {theme.ACCENT_CYAN}; border-color: {theme.ACCENT_CYAN};")
        self.state.setText("LEARNING")
        self.run_btn.setEnabled(False)
        self.learn_btn.setEnabled(False)
        self.worker = LearnWorker(self.ctx.learner, self.mp, topic, self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._learn_done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.worker.start()
        self.host.log(f"自学习启动：{self.mp.name} / {topic}", "SYS")

    def _learn_done(self, result):
        self.chip.setText("LEARNING DONE")
        self.chip.setStyleSheet(f"color: {theme.ACCENT_CYAN}; border-color: {theme.ACCENT_CYAN};")
        self.state.setText("DONE")
        lines = [
            f"# 自学习完成 · {result.mp_name}",
            "",
            f"- 主题：{result.topic}",
            f"- 私有知识库：{result.docs} 篇 / {result.chunks} 个分块",
            f"- 人格文件：{result.persona_path or '未落盘'}",
            "",
            "## 新增学习笔记",
            "",
        ]
        lines += [f"- {n}" for n in result.notes] or ["- （无）"]
        if result.sources:
            lines += ["", "## 来源", ""]
            lines += [f"- [{s['title']}]({s['url']})" for s in result.sources[:10]]
        if result.error:
            lines += ["", "## 警告", "", result.error]
        self.output.set_markdown("\n".join(lines))
        self._append_log(f"学习完成：{len(result.notes)} 条笔记，{result.docs} 篇入库", theme.ACCENT)
        self.host.toast("自学习完成，人格档案已更新")
        self.host.log(f"自学习完成：{result.topic}", "OK")
        self.host.refresh_all()
