"""议会名册：左栏席位，右栏人格档案与快捷动作。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QScrollArea,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...models import MP, new_id
from ...mp_factory import generate_mp
from .. import theme
from ..widgets import MarkdownView, NeonButton, TechFrame, mono_font
from ..workers import FunctionWorker
from .common import Card, PageHeader, ScrollPage, pill


class NewMPDialog(QDialog):
    def __init__(self, ctx, parent=None, mp: MP | None = None):
        super().__init__(parent)
        self.ctx = ctx
        self.editing = mp
        self.setWindowTitle("编辑议员" if mp else "新建议员")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        self.setMinimumSize(620, 520)
        screen = QApplication.primaryScreen()
        max_h = screen.availableGeometry().height() - 80 if screen else 900
        self.resize(720, min(760, max_h))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        title = QLabel("编辑议员 / EDIT MEMBER" if mp else "新建议员 / NEW MEMBER")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel("编号由系统永久分配；人格、信条和红线会进入所有会议与 Agent 任务。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form_host = QWidget()
        form_host.setAutoFillBackground(False)
        form_host.setAttribute(Qt.WA_StyledBackground, True)
        form_host.setObjectName("FormHost")
        form_host.setStyleSheet("QWidget#FormHost { background: transparent; }")
        form = QFormLayout(form_host)
        form.setContentsMargins(2, 6, 10, 6)
        form.setSpacing(10)
        self.name = QLineEdit()
        self.role = QLineEdit()
        self.faction = QLineEdit("独立")
        self.domains = QLineEdit()
        self.persona = QTextEdit()
        self.persona.setMinimumHeight(110)
        self.style = QTextEdit()
        self.style.setMinimumHeight(60)
        self.beliefs = QTextEdit()
        self.beliefs.setMinimumHeight(60)
        self.red_lines = QTextEdit()
        self.red_lines.setMinimumHeight(60)
        self.council_box = QComboBox()
        self.council_box.addItem("暂不加入阵容 / NONE", "")
        for row in ctx.storage.list_councils():
            self.council_box.addItem(f"{row['name']}  ·  {row['count']} 席", row["name"])
        for label, widget in (
            ("姓名", self.name),
            ("身份 / 职务", self.role),
            ("阵营", self.faction),
            ("专业领域（顿号分隔）", self.domains),
            ("人格描述", self.persona),
            ("发言风格", self.style),
            ("核心信条（每行一条）", self.beliefs),
            ("红线（每行一条）", self.red_lines),
            ("保存后加入阵容", self.council_box),
        ):
            form.addRow(label, widget)
        if mp:
            self.council_box.setEnabled(False)
            self.council_box.setToolTip("编辑现有议员不会改变其阵容归属")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(form_host)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText("取消并关闭")
        buttons.button(QDialogButtonBox.Ok).setText("保存修改" if mp else "保存议员")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        if mp:
            self.name.setText(mp.name)
            self.role.setText(mp.role)
            self.faction.setText(mp.faction)
            self.domains.setText("、".join(mp.domains))
            self.persona.setPlainText(mp.persona)
            self.style.setPlainText(mp.speaking_style)
            self.beliefs.setPlainText("\n".join(mp.beliefs))
            self.red_lines.setPlainText("\n".join(mp.red_lines))

    @staticmethod
    def _lines(box: QTextEdit) -> list[str]:
        return [line.strip(" -·\t") for line in box.toPlainText().splitlines() if line.strip()]

    def _save(self):
        name = self.name.text().strip()
        if not name:
            self.name.setFocus()
            return
        if self.editing:
            mp = self.editing
            mp.name = name
            mp.role = self.role.text().strip() or "议员"
            mp.faction = self.faction.text().strip() or "独立"
            mp.domains = [x.strip() for x in self.domains.text().replace("，", "、").split("、") if x.strip()]
            mp.persona = self.persona.toPlainText().strip()
            mp.speaking_style = self.style.toPlainText().strip()
            mp.beliefs = self._lines(self.beliefs)
            mp.red_lines = self._lines(self.red_lines)
        else:
            mp = MP(
                mp_id=new_id(),
                name=name,
                role=self.role.text().strip() or "议员",
                faction=self.faction.text().strip() or "独立",
                domains=[x.strip() for x in self.domains.text().replace("，", "、").split("、") if x.strip()],
                persona=self.persona.toPlainText().strip(),
                speaking_style=self.style.toPlainText().strip(),
                beliefs=self._lines(self.beliefs),
                red_lines=self._lines(self.red_lines),
                vote_bias=0.5,
                code=self.ctx.storage.next_mp_code(),
            )
        self.ctx.storage.save_mp(mp)
        if not self.editing:
            council_name = self.council_box.currentData()
            if council_name:
                council = self.ctx.storage.get_council(council_name)
                ids = list(council.get("mp_ids", [])) if council else []
                if mp.mp_id not in ids:
                    ids.append(mp.mp_id)
                    self.ctx.storage.save_council(council_name, ids)
        self.accept()


class SmartMPDialog(QDialog):
    """用一段自然语言描述，让模型生成一份完整、可运行、可继续编辑的议员人格。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.worker: FunctionWorker | None = None
        self.mp: MP | None = None
        self.raw = ""
        self.setWindowTitle("AI 生成议员")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        self.setMinimumSize(720, 620)
        screen = QApplication.primaryScreen()
        max_h = screen.availableGeometry().height() - 80 if screen else 900
        self.resize(900, min(840, max_h))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        title = QLabel("MP FACTORY / 描述一个议员")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel(
            "写清“他是谁、相信什么、讨厌什么、怎么说话”。生成后仍是普通议员："
            "编号、人格文件、私有知识库、模型绑定都可以继续编辑。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        form = QFormLayout()
        self.description = QTextEdit()
        self.description.setMinimumHeight(110)
        self.description.setPlaceholderText(
            "例如：一位从县中走出来的数学老师，极度厌恶空话，习惯先问样本量，"
            "说话短、有粉笔灰味，愿意为学生多花预算但拒绝没有验收标准的项目。"
        )
        self.extra = QTextEdit()
        self.extra.setMinimumHeight(70)
        self.extra.setPlaceholderText("补充要求：领域、阵营、口癖、必须遵守的红线…（可空）")
        self.backend = QComboBox()
        self.backend.addItem("自动选择 / AUTO", None)
        for key in self.ctx.cfg.get("backends", {}):
            self.backend.addItem(key, key)
        self.council = QComboBox()
        self.council.addItem("先不入阵容 / NONE", None)
        for c in self.ctx.storage.list_councils():
            self.council.addItem(f"{c['name']} · {c['count']} 席", c["name"])
        form.addRow("人物描述", self.description)
        form.addRow("补充要求", self.extra)
        form.addRow("绑定后端", self.backend)
        form.addRow("生成后加入", self.council)
        layout.addLayout(form)
        row = QHBoxLayout()
        self.generate_btn = NeonButton("生成人格", primary=True)
        self.generate_btn.clicked.connect(self._generate)
        self.status = QLabel("READY / 等待描述")
        self.status.setObjectName("Faint")
        row.addWidget(self.generate_btn)
        row.addWidget(self.status, 1)
        layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        self.preview = MarkdownView()
        self.preview.setMinimumHeight(240)
        self.preview.set_markdown("# 生成结果会显示在这里\n\n生成后可以保存，也可以继续改描述重新生成。")
        layout.addWidget(self.preview, 1)
        bottom = QHBoxLayout()
        self.save_btn = NeonButton("保存议员", primary=True)
        self.save_btn.setEnabled(False)
        self.save_btn.clicked.connect(self._save)
        close_btn = NeonButton("关闭")
        close_btn.clicked.connect(self.reject)
        bottom.addStretch(1)
        bottom.addWidget(self.save_btn)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

    def _generate(self):
        text = self.description.toPlainText().strip()
        if not text:
            self.description.setFocus()
            self.status.setText("需要先写人物描述")
            return
        if self.worker and self.worker.isRunning():
            return
        self.save_btn.setEnabled(False)
        self.generate_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.status.setText("RUNNING / 模型正在拆解人格…")
        self.preview.set_markdown("# 正在生成…\n\n模型会返回姓名、阵营、领域、人格、信条、红线与表决倾向。")
        backend = self.backend.currentData()
        self.worker = FunctionWorker(
            generate_mp,
            self.ctx.client,
            text,
            self.ctx.cfg,
            extra=self.extra.toPlainText().strip(),
            backend=backend,
            parent=self,
        )
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: self.generate_btn.setEnabled(True))
        self.worker.start()

    def _done(self, result):
        self.mp, self.raw = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        fallback = self.raw.startswith("（模型调用失败") or not self.raw.lstrip().startswith("{")
        self.status.setText(
            f"READY / {self.mp.name} · {self.mp.faction} · bias {self.mp.vote_bias:.2f}"
            + ("（模型输出无效，已用本地骨架）" if fallback else "")
        )
        self.preview.set_markdown(self.mp.detail_markdown())
        self.save_btn.setEnabled(True)

    def _failed(self, error: str):
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status.setText("ERROR / " + error.splitlines()[0])
        self.preview.set_markdown("# 生成失败\n\n```\n" + error[:2000] + "\n```")

    def _save(self):
        if not self.mp:
            return
        self.mp.code = self.ctx.storage.next_mp_code()
        self.ctx.storage.save_mp(self.mp)
        council = self.council.currentData()
        if council:
            row = self.ctx.storage.get_council(council)
            ids = list(row.get("mp_ids", [])) if row else []
            if self.mp.mp_id not in ids:
                ids.append(self.mp.mp_id)
                self.ctx.storage.save_council(council, ids)
        self.accept()

    def reject(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "生成中", "模型正在生成议员，请稍候。")
            return
        super().reject()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            event.ignore()
            QMessageBox.information(self, "生成中", "模型正在生成议员，请稍候。")
            return
        super().closeEvent(event)


class CouncilManagerDialog(QDialog):
    """阵容 = 可自由编辑的调用名单；不是启用开关，不影响议员编号与人设。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("阵容管理")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(680, 540)
        layout = QVBoxLayout(self)
        title = QLabel("COUNCILS / 阵容管理")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel("一个议员可以同时属于多个阵容；删除阵容不会删除议员。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        split = QSplitter(Qt.Horizontal)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        self.councils = QListWidget()
        self.councils.currentItemChanged.connect(self._load)
        ll.addWidget(self.councils, 1)
        row = QHBoxLayout()
        for text, cb in (("新建", self._create), ("重命名", self._rename), ("删除", self._delete)):
            btn = NeonButton(text, primary=False)
            btn.clicked.connect(cb)
            row.addWidget(btn)
        ll.addLayout(row)
        split.addWidget(left)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        self.note = QLineEdit()
        self.note.setPlaceholderText("阵容备注（可空）")
        rl.addWidget(self.note)
        self.members = QListWidget()
        rl.addWidget(self.members, 1)
        save = NeonButton("保存这个阵容", primary=True)
        save.clicked.connect(self._save)
        rl.addWidget(save)
        split.addWidget(right)
        split.setSizes([240, 420])
        layout.addWidget(split, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.button(QDialogButtonBox.Close).setText("关闭")
        close.rejected.connect(self.reject)
        layout.addWidget(close)
        self._reload()

    def _reload(self):
        self.councils.clear()
        for c in self.ctx.storage.list_councils():
            item = QListWidgetItem(f"{c['name']}  ·  {c['count']} 席")
            item.setData(Qt.UserRole, c["name"])
            self.councils.addItem(item)
        if self.councils.count():
            self.councils.setCurrentRow(0)

    def _current_name(self):
        item = self.councils.currentItem()
        return item.data(Qt.UserRole) if item else None

    def _load(self, *_):
        name = self._current_name()
        row = self.ctx.storage.get_council(name) if name else None
        selected = set((row or {}).get("mp_ids", []))
        self.note.setText((row or {}).get("note", ""))
        self.members.clear()
        for mp in self.ctx.storage.list_mps():
            item = QListWidgetItem(f"{mp.code}  {mp.name}  ·  {mp.faction}")
            item.setData(Qt.UserRole, mp.mp_id)
            item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
            item.setCheckState(Qt.Checked if mp.mp_id in selected else Qt.Unchecked)
            self.members.addItem(item)

    def _create(self):
        name, ok = QInputDialog.getText(self, "新建阵容", "阵容名称：")
        if not ok or not name.strip():
            return
        name = name.strip()
        if self.ctx.storage.get_council(name):
            QMessageBox.warning(self, "已存在", "同名阵容已存在。")
            return
        self.ctx.storage.save_council(name, [])
        self._reload()
        for i in range(self.councils.count()):
            if self.councils.item(i).data(Qt.UserRole) == name:
                self.councils.setCurrentRow(i)
                break

    def _rename(self):
        old = self._current_name()
        if not old:
            return
        name, ok = QInputDialog.getText(self, "重命名阵容", "新名称：", text=old)
        if not ok or not name.strip() or name.strip() == old:
            return
        if not self.ctx.storage.rename_council(old, name.strip()):
            QMessageBox.warning(self, "重命名失败", "目标名称已存在。")
            return
        self._reload()

    def _delete(self):
        name = self._current_name()
        if not name:
            return
        if QMessageBox.question(self, "删除阵容", f"删除阵容「{name}」？议员本人不会被删除。") != QMessageBox.Yes:
            return
        self.ctx.storage.delete_council(name)
        self._reload()

    def _save(self):
        name = self._current_name()
        if not name:
            return
        ids = []
        for i in range(self.members.count()):
            item = self.members.item(i)
            if item.checkState() == Qt.Checked:
                ids.append(item.data(Qt.UserRole))
        self.ctx.storage.save_council(name, ids, note=self.note.text().strip())
        self._reload()
        QMessageBox.information(self, "已保存", f"阵容「{name}」现有 {len(ids)} 席。")


class CouncilPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.mps: list[MP] = []
        self.body.addWidget(
            PageHeader(
                "MEMBERS / PERSONA REGISTRY",
                "议员名册",
                "每个人格都是可编辑文件；编号永久，阵容只是调用名单。",
                [
                    ("AI 生成议员", self._smart_mp, True),
                    ("手动新建", self._new_mp, False),
                    ("阵容管理", self._manage_councils, False),
                    ("刷新", self.refresh, False),
                ],
            )
        )
        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        left = TechFrame()
        left.setMinimumWidth(280)
        lv = QVBoxLayout(left)
        lv.setContentsMargins(14, 14, 14, 14)
        kicker = QLabel("SEATS / 议员席位")
        kicker.setObjectName("PanelKicker")
        lv.addWidget(kicker)
        self.list = QListWidget()
        self.list.currentItemChanged.connect(self._show_current)
        lv.addWidget(self.list, 1)
        self.count = QLabel()
        self.count.setObjectName("Faint")
        lv.addWidget(self.count)
        split.addWidget(left)

        right = Card("人格档案", "DOSSIER")
        self.detail = MarkdownView()
        self.detail.setMinimumWidth(520)
        right.body.addWidget(self.detail, 1)
        actions = QHBoxLayout()
        for text, cb, primary in (
            ("私下交谈", lambda: self._with_mp(self.host.open_chat), True),
            ("派活", lambda: self._with_mp(lambda mp: self.host.open_agent(mp)), False),
            ("自学习", lambda: self._with_mp(lambda mp: self.host.open_learning(mp)), False),
            ("查看人格文件", self._persona, False),
            ("编辑", self._edit_mp, False),
            ("删除", self._delete_mp, False),
        ):
            btn = NeonButton(text, primary=primary)
            btn.clicked.connect(cb)
            actions.addWidget(btn)
        actions.addStretch(1)
        right.body.addLayout(actions)
        split.addWidget(right)
        split.setSizes([320, 760])
        self.body.addWidget(split, 1)
        self.refresh()

    def refresh(self):
        self.mps = self.ctx.storage.list_mps()
        current = self.current_mp()
        self.list.clear()
        for mp in self.mps:
            item = QListWidgetItem(f"{mp.code or '—'}   {mp.name}\n{mp.faction} · {'、'.join(mp.domains[:2])}")
            item.setData(Qt.UserRole, mp.mp_id)
            item.setSizeHint(item.sizeHint().expandedTo(item.sizeHint()))
            self.list.addItem(item)
        self.count.setText(f"{len(self.mps)} SEATS · {len(self.ctx.storage.list_councils())} COUNCILS")
        if current:
            for i in range(self.list.count()):
                if self.list.item(i).data(Qt.UserRole) == current.mp_id:
                    self.list.setCurrentRow(i)
                    break
        elif self.list.count():
            self.list.setCurrentRow(0)

    def current_mp(self) -> MP | None:
        item = self.list.currentItem()
        if not item:
            return None
        return self.ctx.storage.get_mp(item.data(Qt.UserRole))

    def _show_current(self, current, previous=None):
        item = self.list.currentItem()
        if not item:
            return
        mp = self.ctx.storage.get_mp(item.data(Qt.UserRole))
        if not mp:
            return
        self.detail.set_markdown(mp.detail_markdown())

    def _new_mp(self):
        dialog = NewMPDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("议员已入库，并分配永久编号")
            self.host.log("新议员已创建", "OK")
            self.host.refresh_all()

    def _smart_mp(self):
        dialog = SmartMPDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("AI 议员已保存并分配永久编号")
            self.host.log("AI 生成议员完成", "OK")
            self.host.refresh_all()

    def _edit_mp(self):
        mp = self.current_mp()
        if not mp:
            return
        dialog = NewMPDialog(self.ctx, self, mp=mp)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("议员资料已更新，编号不变")
            self.host.refresh_all()

    def _delete_mp(self):
        mp = self.current_mp()
        if not mp:
            return
        if (
            QMessageBox.question(
                self,
                "删除议员",
                f"删除「{mp.name}（{mp.code}）」及其私有知识库？\n历史会议记录仍会保留。",
            )
            != QMessageBox.Yes
        ):
            return
        self.ctx.storage.delete_mp(mp.mp_id)
        self.refresh()
        self.host.toast("议员已删除；编号不会复用")
        self.host.refresh_all()

    def _manage_councils(self):
        dialog = CouncilManagerDialog(self.ctx, self)
        dialog.exec()
        self.refresh()
        self.host.refresh_all()

    def _with_mp(self, func):
        mp = self.current_mp()
        if mp:
            func(mp)

    def _persona(self):
        mp = self.current_mp()
        if not mp:
            return
        from ...persona import read_persona

        self.host.show_text_dialog(f"{mp.name} · 人格档案", read_persona(mp))
