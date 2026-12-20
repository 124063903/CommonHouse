"""我的档案、背景本体、议员记忆：把 CLI 里的三块配置变成可点、可改的 GUI。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...background import ENTITY_TYPES, Background
from ...profile import propose_profile
from .. import theme
from ..widgets import MarkdownView, NeonButton, TechFrame
from ..workers import FunctionWorker
from .common import Card, PageHeader, ScrollPage, pill


class EntityDialog(QDialog):
    def __init__(self, parent=None, entity: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑实体" if entity else "新增实体")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(520, 360)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.name = QLineEdit((entity or {}).get("name", ""))
        self.type = QComboBox()
        for t in ENTITY_TYPES:
            self.type.addItem(t, t)
        if entity:
            idx = self.type.findData(entity.get("type"))
            if idx >= 0:
                self.type.setCurrentIndex(idx)
        attrs = "；".join(
            f"{a.get('k')}={a.get('v')}" for a in (entity or {}).get("attrs", []) if a.get("k")
        )
        self.attrs = QLineEdit(attrs)
        self.attrs.setPlaceholderText("键=值，分号分隔，例如：人数=7；职责=审批")
        self.note = QTextEdit((entity or {}).get("note", ""))
        self.note.setMinimumHeight(90)
        form.addRow("名称", self.name)
        form.addRow("类型", self.type)
        form.addRow("属性", self.attrs)
        form.addRow("备注", self.note)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def value(self) -> dict:
        attrs = []
        for piece in self.attrs.text().replace("；", ";").replace("，", ";").split(";"):
            piece = piece.strip()
            if not piece:
                continue
            if "=" in piece:
                k, v = piece.split("=", 1)
            elif "：" in piece:
                k, v = piece.split("：", 1)
            else:
                continue
            if k.strip():
                attrs.append({"k": k.strip(), "v": v.strip()})
        return {
            "name": self.name.text().strip(),
            "type": self.type.currentData(),
            "attrs": attrs,
            "note": self.note.toPlainText().strip(),
        }


class RelationDialog(QDialog):
    def __init__(self, parent=None, relation: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle("编辑关系" if relation else "新增关系")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(520, 300)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.src = QLineEdit((relation or {}).get("src", ""))
        self.predicate = QLineEdit((relation or {}).get("predicate", ""))
        self.dst = QLineEdit((relation or {}).get("dst", ""))
        self.note = QLineEdit((relation or {}).get("note", ""))
        form.addRow("主体", self.src)
        form.addRow("关系", self.predicate)
        form.addRow("客体", self.dst)
        form.addRow("备注", self.note)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def value(self) -> dict:
        return {
            "src": self.src.text().strip(),
            "predicate": self.predicate.text().strip(),
            "dst": self.dst.text().strip(),
            "note": self.note.text().strip(),
        }


class ContextPage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.background: Background | None = None
        self.body.addWidget(
            PageHeader(
                "CONTEXT / PROFILE · ONTOLOGY · MEMORY",
                "档案与背景",
                "让议员真正认识你：我的档案、世界背景、跨会议记忆，都在这里维护。",
                [("刷新", self.refresh, False)],
            )
        )
        tabs = QTabWidget()
        tabs.setStyleSheet(
            """
            QTabWidget::pane { border: 1px solid #173d29; border-radius: 10px; background: #07110c; }
            QTabBar::tab {
                background: #08150f; color: #8fc4ac; border: 1px solid #173d29;
                border-bottom: none; padding: 8px 18px; margin-right: 3px;
                border-top-left-radius: 7px; border-top-right-radius: 7px; font-size: 12px;
            }
            QTabBar::tab:selected { color: #37f5a1; background: #0c2117; border-color: #37f5a1; }
            QTabBar::tab:hover { color: #d8f7e8; }
            """
        )
        tabs.addTab(self._build_profile(), "我的档案")
        tabs.addTab(self._build_background(), "背景设定")
        tabs.addTab(self._build_memory(), "议员记忆")
        self.body.addWidget(tabs, 1)
        self.refresh()

    # ------------------------------------------------------------ 档案
    def _build_profile(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 12, 4, 4)
        hint = QLabel("这些内容会自动进入每场会议和每次私聊；不是每次重新解释。")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        split = QSplitter(Qt.Horizontal)
        left = Card("关于我", "PROFILE")
        self.profile_summary = QTextEdit()
        self.profile_summary.setPlaceholderText("我是谁、当前阶段、正在推进的事…")
        self.profile_summary.setMinimumHeight(140)
        left.body.addWidget(self.profile_summary)
        left.body.addWidget(QLabel("事实（可增删改）"))
        self.facts = QTableWidget(0, 3)
        self.facts.setHorizontalHeaderLabels(["项目", "内容", "备注"])
        self.facts.horizontalHeader().setStretchLastSection(True)
        self.facts.setStyleSheet(
            "QTableWidget { background: #08150f; color: #d8f7e8; gridline-color: #163d2a; }"
            "QHeaderView::section { background: #0c2117; color: #8fc4ac; border: none; padding: 5px; }"
        )
        left.body.addWidget(self.facts, 1)
        row = QHBoxLayout()
        add_fact = NeonButton("＋ 事实", primary=False)
        add_fact.clicked.connect(lambda: self.facts.insertRow(self.facts.rowCount()))
        del_fact = NeonButton("删除选中", primary=False)
        del_fact.clicked.connect(self._delete_fact)
        row.addWidget(add_fact)
        row.addWidget(del_fact)
        row.addStretch(1)
        left.body.addLayout(row)
        split.addWidget(left)
        right = Card("边界与预览", "AXIOMS")
        self.profile_axioms = QTextEdit()
        self.profile_axioms.setPlaceholderText("一条一行，例如：不接受熬夜方案；不替我做最终决定。")
        self.profile_axioms.setMinimumHeight(130)
        right.body.addWidget(self.profile_axioms)
        self.profile_preview = MarkdownView()
        right.body.addWidget(self.profile_preview, 1)
        row2 = QHBoxLayout()
        compile_btn = NeonButton("从记忆整理", primary=False)
        compile_btn.clicked.connect(self._compile_profile)
        save_btn = NeonButton("保存档案", primary=True)
        save_btn.clicked.connect(self._save_profile)
        clear_btn = NeonButton("清空档案", primary=False)
        clear_btn.clicked.connect(self._clear_profile)
        row2.addWidget(compile_btn)
        row2.addStretch(1)
        row2.addWidget(clear_btn)
        row2.addWidget(save_btn)
        right.body.addLayout(row2)
        split.addWidget(right)
        split.setSizes([620, 420])
        layout.addWidget(split, 1)
        return page

    def _load_profile(self):
        profile = self.ctx.storage.get_profile()
        self.profile_summary.setPlainText(profile.summary)
        self.facts.setRowCount(0)
        for fact in profile.facts:
            i = self.facts.rowCount()
            self.facts.insertRow(i)
            self.facts.setItem(i, 0, QTableWidgetItem(fact.get("key", "")))
            self.facts.setItem(i, 1, QTableWidgetItem(fact.get("value", "")))
            self.facts.setItem(i, 2, QTableWidgetItem(fact.get("note", "")))
        self.profile_axioms.setPlainText("\n".join(profile.axioms))
        self.profile_preview.set_markdown(profile.detail_markdown())

    def _save_profile(self):
        profile = self.ctx.storage.get_profile()
        profile.summary = self.profile_summary.toPlainText().strip()
        profile.facts = []
        for i in range(self.facts.rowCount()):
            key = (self.facts.item(i, 0).text() if self.facts.item(i, 0) else "").strip()
            value = (self.facts.item(i, 1).text() if self.facts.item(i, 1) else "").strip()
            note = (self.facts.item(i, 2).text() if self.facts.item(i, 2) else "").strip()
            if key and value:
                profile.facts.append({"key": key, "value": value, "note": note})
        profile.axioms = [x.strip() for x in self.profile_axioms.toPlainText().splitlines() if x.strip()]
        profile.touch()
        self.ctx.storage.save_profile(profile)
        self._load_profile()
        self.host.toast("档案已保存；下一场会议和私聊立即生效")
        self.host.log("用户档案已更新", "OK")

    def _delete_fact(self):
        rows = sorted({idx.row() for idx in self.facts.selectedIndexes()}, reverse=True)
        for row in rows:
            self.facts.removeRow(row)

    def _clear_profile(self):
        if QMessageBox.question(self, "清空档案", "确认清空我的档案？") != QMessageBox.Yes:
            return
        self.ctx.storage.clear_profile()
        self._load_profile()
        self.host.toast("档案已清空")

    def _compile_profile(self):
        profile = self.ctx.storage.get_profile()
        self.compile_btn_ref = None
        worker = FunctionWorker(
            lambda: propose_profile(self.ctx.client, self.ctx.memory, self.ctx.storage, profile),
            parent=self,
        )
        self._profile_worker = worker

        def done(proposed):
            answer = QMessageBox.question(
                self,
                "整理完成",
                "已生成建议档案。\n\n合并到现有档案（同项目覆盖、新项目追加）？\n选择 No 则丢弃建议。",
            )
            if answer != QMessageBox.Yes:
                return
            profile.merge(proposed)
            self.ctx.storage.save_profile(profile)
            self._load_profile()
            self.host.toast("已合并建议档案")

        worker.done.connect(done)
        worker.failed.connect(lambda e: self.host.toast(e.splitlines()[0], "err"))
        self.host.toast("正在从记忆与历史中整理…")
        worker.start()

    # ------------------------------------------------------------ 背景
    def _build_background(self) -> QWidget:
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(4, 12, 4, 4)
        left = Card("背景列表", "ONTOLOGY")
        left.setMinimumWidth(260)
        self.bg_list = QListWidget()
        self.bg_list.currentItemChanged.connect(self._load_background)
        left.body.addWidget(self.bg_list, 1)
        row = QHBoxLayout()
        add = NeonButton("＋ 新建", primary=True)
        add.clicked.connect(self._new_background)
        delete = NeonButton("删除", primary=False)
        delete.clicked.connect(self._delete_background)
        row.addWidget(add)
        row.addWidget(delete)
        left.body.addLayout(row)
        layout.addWidget(left)
        right = Card("编辑背景", "DETAILS")
        form = QFormLayout()
        self.bg_name = QLineEdit()
        self.bg_mode = QComboBox()
        self.bg_mode.addItem("通用 / BOTH", "both")
        self.bg_mode.addItem("生活模式 / LIFE", "life")
        self.bg_mode.addItem("故事模式 / STORY", "story")
        self.bg_summary = QTextEdit()
        self.bg_summary.setMinimumHeight(80)
        self.bg_axioms = QTextEdit()
        self.bg_axioms.setMinimumHeight(80)
        self.bg_axioms.setPlaceholderText("一条一行；议员不得辩论推翻。")
        form.addRow("名称", self.bg_name)
        form.addRow("适用模式", self.bg_mode)
        form.addRow("背景概述", self.bg_summary)
        form.addRow("既有事实 / 铁律", self.bg_axioms)
        right.body.addLayout(form)
        ent_head = QHBoxLayout()
        ent_head.addWidget(QLabel("实体"))
        add_ent = NeonButton("＋ 实体", primary=False)
        add_ent.clicked.connect(self._add_entity)
        del_ent = NeonButton("删除实体", primary=False)
        del_ent.clicked.connect(self._delete_entity)
        ent_head.addStretch(1)
        ent_head.addWidget(add_ent)
        ent_head.addWidget(del_ent)
        right.body.addLayout(ent_head)
        self.entities = QListWidget()
        self.entities.itemDoubleClicked.connect(lambda _: self._edit_entity())
        right.body.addWidget(self.entities, 1)
        rel_head = QHBoxLayout()
        rel_head.addWidget(QLabel("关系"))
        add_rel = NeonButton("＋ 关系", primary=False)
        add_rel.clicked.connect(self._add_relation)
        del_rel = NeonButton("删除关系", primary=False)
        del_rel.clicked.connect(self._delete_relation)
        rel_head.addStretch(1)
        rel_head.addWidget(add_rel)
        rel_head.addWidget(del_rel)
        right.body.addLayout(rel_head)
        self.relations = QListWidget()
        self.relations.itemDoubleClicked.connect(lambda _: self._edit_relation())
        right.body.addWidget(self.relations, 1)
        save = NeonButton("保存背景", primary=True)
        save.clicked.connect(self._save_background)
        right.body.addWidget(save)
        layout.addWidget(right, 1)
        return page

    def _reload_background_list(self, keep: str | None = None):
        self.bg_list.blockSignals(True)
        self.bg_list.clear()
        for bg in self.ctx.storage.list_backgrounds():
            item = QListWidgetItem(f"{bg['name']}\n{bg['mode']} · {bg['stats']}")
            item.setData(Qt.UserRole, bg["bg_id"])
            self.bg_list.addItem(item)
            if keep and bg["bg_id"] == keep:
                self.bg_list.setCurrentItem(item)
        self.bg_list.blockSignals(False)

    def _load_background(self, *_):
        item = self.bg_list.currentItem()
        if not item:
            return
        bg = self.ctx.storage.get_background(item.data(Qt.UserRole))
        if not bg:
            return
        self.background = bg
        self.bg_name.setText(bg.name)
        idx = self.bg_mode.findData(bg.mode)
        if idx >= 0:
            self.bg_mode.setCurrentIndex(idx)
        self.bg_summary.setPlainText(bg.summary)
        self.bg_axioms.setPlainText("\n".join(bg.axioms))
        self.entities.clear()
        for e in bg.entities:
            attrs = "；".join(f"{a.get('k')}={a.get('v')}" for a in e.get("attrs", []))
            item = QListWidgetItem(f"{e.get('name')}（{e.get('type')}）" + (f"  {attrs}" if attrs else ""))
            item.setData(Qt.UserRole, e)
            self.entities.addItem(item)
        self.relations.clear()
        for r in bg.relations:
            item = QListWidgetItem(f"{r.get('src')} —{r.get('predicate')}→ {r.get('dst')}")
            item.setData(Qt.UserRole, r)
            self.relations.addItem(item)

    def _new_background(self):
        name, ok = QInputDialog.getText(self, "新建背景", "背景名称：")
        if not ok or not name.strip():
            return
        bg = Background(name=name.strip())
        self.ctx.storage.save_background(bg)
        self._reload_background_list(bg.bg_id)
        self._load_background()

    def _delete_background(self):
        if not self.background:
            return
        if QMessageBox.question(self, "删除背景", f"删除「{self.background.name}」？") != QMessageBox.Yes:
            return
        self.ctx.storage.delete_background(self.background.bg_id)
        self.background = None
        self._reload_background_list()
        self._load_background()

    def _save_background(self):
        if not self.background:
            return
        bg = self.background
        bg.name = self.bg_name.text().strip() or bg.name
        bg.mode = self.bg_mode.currentData()
        bg.summary = self.bg_summary.toPlainText().strip()
        bg.axioms = [x.strip() for x in self.bg_axioms.toPlainText().splitlines() if x.strip()]
        bg.touch()
        self.ctx.storage.save_background(bg)
        self._reload_background_list(bg.bg_id)
        self._load_background()
        self.host.toast("背景已保存")

    def _add_entity(self):
        if not self.background:
            return
        dialog = EntityDialog(self)
        if dialog.exec() == QDialog.Accepted:
            value = dialog.value()
            if not value["name"]:
                return
            self.background.entities.append(value)
            self.ctx.storage.save_background(self.background)
            self._load_background()

    def _edit_entity(self):
        item = self.entities.currentItem()
        if not item or not self.background:
            return
        entity = item.data(Qt.UserRole)
        dialog = EntityDialog(self, entity)
        if dialog.exec() == QDialog.Accepted:
            entity.update(dialog.value())
            self.ctx.storage.save_background(self.background)
            self._load_background()

    def _delete_entity(self):
        item = self.entities.currentItem()
        if not item or not self.background:
            return
        entity = item.data(Qt.UserRole)
        self.background.entities = [e for e in self.background.entities if e is not entity]
        self.ctx.storage.save_background(self.background)
        self._load_background()

    def _add_relation(self):
        if not self.background:
            return
        dialog = RelationDialog(self)
        if dialog.exec() == QDialog.Accepted:
            value = dialog.value()
            if value["src"] and value["predicate"] and value["dst"]:
                self.background.relations.append(value)
                self.ctx.storage.save_background(self.background)
                self._load_background()

    def _edit_relation(self):
        item = self.relations.currentItem()
        if not item or not self.background:
            return
        relation = item.data(Qt.UserRole)
        dialog = RelationDialog(self, relation)
        if dialog.exec() == QDialog.Accepted:
            relation.update(dialog.value())
            self.ctx.storage.save_background(self.background)
            self._load_background()

    def _delete_relation(self):
        item = self.relations.currentItem()
        if not item or not self.background:
            return
        relation = item.data(Qt.UserRole)
        self.background.relations = [r for r in self.background.relations if r is not relation]
        self.ctx.storage.save_background(self.background)
        self._load_background()

    # ------------------------------------------------------------ 记忆
    def _build_memory(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(4, 12, 4, 4)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("议员"))
        self.memory_mp = QComboBox()
        self.memory_mp.currentIndexChanged.connect(self._load_memory)
        bar.addWidget(self.memory_mp, 1)
        refresh = NeonButton("刷新", primary=False)
        refresh.clicked.connect(self._load_memory)
        delete = NeonButton("删除选中", primary=False)
        delete.clicked.connect(self._delete_memory)
        clear = NeonButton("清空该议员", primary=False)
        clear.clicked.connect(self._clear_memory)
        bar.addWidget(refresh)
        bar.addWidget(delete)
        bar.addWidget(clear)
        layout.addLayout(bar)
        split = QSplitter(Qt.Horizontal)
        self.memory_list = QListWidget()
        self.memory_list.currentItemChanged.connect(self._preview_memory)
        split.addWidget(self.memory_list)
        self.memory_view = MarkdownView()
        split.addWidget(self.memory_view)
        split.setSizes([360, 760])
        layout.addWidget(split, 1)
        return page

    def _load_memory(self, *_):
        current = self.memory_mp.currentData()
        self.memory_mp.blockSignals(True)
        self.memory_mp.clear()
        for mp in self.ctx.storage.list_mps():
            self.memory_mp.addItem(f"{mp.code} {mp.name}", mp.mp_id)
        if current:
            idx = self.memory_mp.findData(current)
            if idx >= 0:
                self.memory_mp.setCurrentIndex(idx)
        self.memory_mp.blockSignals(False)
        mp_id = self.memory_mp.currentData()
        self.memory_list.clear()
        if not mp_id:
            return
        data = self.ctx.memory.load(mp_id)
        for entry in reversed(data.get("entries", [])):
            label = f"{entry.get('date', '')}  {'私聊' if entry.get('kind') == 'chat' else entry.get('motion', '')[:40]}"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, entry)
            self.memory_list.addItem(item)
        self.memory_view.set_markdown(self.ctx.memory.render_markdown(data))

    def _preview_memory(self, *_):
        item = self.memory_list.currentItem()
        if not item:
            return
        entry = item.data(Qt.UserRole)
        points = "\n".join(f"- {p}" for p in entry.get("points", []))
        self.memory_view.set_markdown(
            f"# {entry.get('date', '')}\n\n"
            f"**场景** `{entry.get('kind', 'meeting')}`　**表决** `{entry.get('vote') or entry.get('stance', '-')}`\n\n"
            f"{entry.get('summary', '')}\n\n{points}\n\n"
            + (f"> {entry.get('quote')}" if entry.get("quote") else "")
        )

    def _delete_memory(self):
        item = self.memory_list.currentItem()
        mp_id = self.memory_mp.currentData()
        if not item or not mp_id:
            return
        entry = item.data(Qt.UserRole)
        self.ctx.memory.delete_entry(mp_id, entry.get("entry_id", ""))
        self._load_memory()
        self.host.toast("记忆条目已删除")

    def _clear_memory(self):
        mp_id = self.memory_mp.currentData()
        if not mp_id:
            return
        if QMessageBox.question(self, "清空记忆", "清空这位议员的全部跨会议记忆？") != QMessageBox.Yes:
            return
        self.ctx.memory.clear(mp_id)
        self._load_memory()
        self.host.toast("记忆已清空")

    # ------------------------------------------------------------ 总刷新
    def refresh(self):
        self._load_profile()
        self._reload_background_list(
            self.background.bg_id if self.background else None
        )
        if self.bg_list.count() and not self.bg_list.currentItem():
            self.bg_list.setCurrentRow(0)
        else:
            self._load_background()
        self._load_memory()
