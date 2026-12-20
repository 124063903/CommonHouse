"""知识库工作区：文档、标签、私有库与检索结果预览。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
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
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from ...research import import_result
from ...seed import seed_default_knowledge
from .. import theme
from ..widgets import MarkdownView, NeonButton, TechFrame, mono_font
from ..workers import CrawlWorker, FunctionWorker, ResearchWorker
from .common import Card, PageHeader, ScrollPage, pill


class AddDocDialog(QDialog):
    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("添加知识")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        self.setMinimumSize(620, 500)
        screen = QApplication.primaryScreen()
        max_h = screen.availableGeometry().height() - 80 if screen else 900
        self.resize(720, min(680, max_h))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        title = QLabel("INGEST / 新增知识")
        title.setObjectName("H2")
        layout.addWidget(title)
        form_host = QWidget()
        form_host.setAutoFillBackground(False)
        form_host.setAttribute(Qt.WA_StyledBackground, True)
        form_host.setObjectName("FormHost")
        form_host.setStyleSheet("QWidget#FormHost { background: transparent; }")
        form = QFormLayout(form_host)
        form.setContentsMargins(2, 6, 10, 6)
        self.title = QLineEdit()
        self.scope = QComboBox()
        self.scope.addItem("全局知识库 / GLOBAL", "global")
        for mp in ctx.storage.list_mps():
            self.scope.addItem(f"{mp.code} {mp.name} / PRIVATE", mp.mp_id)
        self.tags = QLineEdit()
        self.tags.setPlaceholderText("标签，逗号分隔")
        self.text = QTextEdit()
        self.text.setMinimumHeight(260)
        form.addRow("标题", self.title)
        form.addRow("归属", self.scope)
        form.addRow("标签", self.tags)
        form.addRow("正文", self.text)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }")
        scroll.viewport().setAutoFillBackground(False)
        scroll.setWidget(form_host)
        layout.addWidget(scroll, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Cancel).setText("取消并关闭")
        buttons.button(QDialogButtonBox.Ok).setText("写入知识库")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _save(self):
        title = self.title.text().strip()
        body = self.text.toPlainText().strip()
        if not title or not body:
            return
        tags = [x.strip() for x in self.tags.text().replace("，", ",").split(",") if x.strip()]
        self.ctx.kb.add_text(title, body, scope=self.scope.currentData(), tags=tags)
        self.accept()


class ResearchDialog(QDialog):
    """ReAct 调研：完整轨迹实时显示，完成后可一键入库。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.worker: ResearchWorker | None = None
        self.result = None
        self.setWindowTitle("调研 Agent")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        self.setMinimumSize(780, 620)
        screen = QApplication.primaryScreen()
        max_h = screen.availableGeometry().height() - 80 if screen else 900
        self.resize(980, min(820, max_h))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        title = QLabel("RESEARCH AGENT / 调研并入库")
        title.setObjectName("H2")
        layout.addWidget(title)
        hint = QLabel(
            "ReAct：模型拆查询 → 360 / Bing / 维基搜索 → 抓正文 → 归纳简报。"
            "进度会实时显示；模型不可用时仍会退回规则归纳。"
        )
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        form = QFormLayout()
        self.topic = QLineEdit()
        self.topic.setPlaceholderText("例如：老旧小区加装电梯的资金分摊与审批流程")
        self.scope = QComboBox()
        self.scope.addItem("全局知识库 / GLOBAL", "global")
        for mp in ctx.storage.list_mps():
            self.scope.addItem(f"{mp.code} {mp.name} / PRIVATE", mp.mp_id)
        self.tags = QLineEdit("调研")
        self.tags.setPlaceholderText("入库标签，逗号分隔")
        form.addRow("调研主题", self.topic)
        form.addRow("存入", self.scope)
        form.addRow("标签", self.tags)
        layout.addLayout(form)

        row = QHBoxLayout()
        self.start_btn = NeonButton("开始调研", primary=True)
        self.start_btn.clicked.connect(self._start)
        self.status = QLabel("READY / 等待主题")
        self.status.setObjectName("Faint")
        row.addWidget(self.start_btn)
        row.addWidget(self.status, 1)
        layout.addLayout(row)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        layout.addWidget(self.progress)

        split = QSplitter(Qt.Vertical)
        trace_card = QWidget()
        tl = QVBoxLayout(trace_card)
        tl.setContentsMargins(0, 0, 0, 0)
        tl.addWidget(QLabel("LIVE TRACE / 完整轨迹"))
        self.trace = QTextEdit()
        self.trace.setReadOnly(True)
        self.trace.setFont(mono_font(10))
        self.trace.setMinimumHeight(150)
        tl.addWidget(self.trace)
        split.addWidget(trace_card)
        preview_card = QWidget()
        pl = QVBoxLayout(preview_card)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.addWidget(QLabel("BRIEF / 调研简报"))
        self.preview = MarkdownView()
        pl.addWidget(self.preview)
        split.addWidget(preview_card)
        split.setSizes([220, 300])
        layout.addWidget(split, 1)

        bottom = QHBoxLayout()
        self.ingest_btn = NeonButton("写入知识库", primary=True)
        self.ingest_btn.setEnabled(False)
        self.ingest_btn.clicked.connect(self._ingest)
        close_btn = NeonButton("关闭")
        close_btn.clicked.connect(self.reject)
        bottom.addStretch(1)
        bottom.addWidget(self.ingest_btn)
        bottom.addWidget(close_btn)
        layout.addLayout(bottom)

    def _start(self):
        if self.worker and self.worker.isRunning():
            return
        topic = self.topic.text().strip()
        if not topic:
            self.topic.setFocus()
            return
        self.trace.clear()
        self.preview.set_markdown("# 正在调研…\n\n轨迹会实时出现在上方。")
        self.ingest_btn.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.progress.setRange(0, 0)
        self.status.setText("RUNNING / 规划检索式…")
        self.worker = ResearchWorker(self.ctx.client, self.ctx.cfg, topic, self)
        self.worker.progress.connect(self._step)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(lambda: self.start_btn.setEnabled(True))
        self.worker.start()

    def _step(self, kind: str, message: str):
        label = {"think": "思考", "act": "行动", "observe": "观察", "error": "错误"}.get(kind, kind)
        self.trace.append(f"[{label}] {message}")
        self.trace.ensureCursorVisible()
        self.status.setText(f"{label.upper()} / {message[:50]}")

    def _done(self, result):
        self.result = result
        self.progress.setRange(0, 1)
        self.progress.setValue(1)
        if getattr(result, "error", ""):
            self.status.setText("ERROR / " + result.error)
            self.preview.set_markdown("# 调研失败\n\n" + result.error)
            return
        self.status.setText(
            f"DONE / {len(result.queries)} 查询 · {len(result.hits)} 命中 · {len(result.pages)} 篇正文"
        )
        body = result.summary or "# 没有生成简报\n\n可以调大 research.max_queries 或换一个更具体的主题。"
        body += "\n\n---\n\n**实际查询**\n\n" + "\n".join(f"- {q}" for q in result.queries)
        self.preview.set_markdown(body)
        self.ingest_btn.setEnabled(bool(result.summary or result.pages))

    def _failed(self, error: str):
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status.setText("ERROR / " + error.splitlines()[0])
        self.preview.set_markdown("# 调研失败\n\n```\n" + error[:2000] + "\n```")

    def _ingest(self):
        if not self.result:
            return
        tags = [x.strip() for x in self.tags.text().replace("，", ",").split(",") if x.strip()]
        try:
            stats = import_result(
                self.ctx.kb, self.result, scope=self.scope.currentData(), tags=tags
            )
        except Exception as exc:
            QMessageBox.warning(self, "入库失败", str(exc))
            return
        QMessageBox.information(
            self,
            "已入库",
            f"写入 {stats.get('docs', 0)} 篇 / {stats.get('chunks', 0)} 个分块。",
        )
        self.accept()

    def reject(self):
        if self.worker and self.worker.isRunning():
            QMessageBox.information(self, "调研进行中", "请等待调研完成后再关闭；轨迹会保留在这里。")
            return
        super().reject()

    def closeEvent(self, event):
        if self.worker and self.worker.isRunning():
            event.ignore()
            QMessageBox.information(self, "调研进行中", "请等待调研完成后再关闭。")
            return
        super().closeEvent(event)


class CrawlDialog(QDialog):
    """旧版网页抓取入口：同域 BFS、限页数、可一次入库。"""

    def __init__(self, ctx, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.worker: CrawlWorker | None = None
        self.pages = []
        self.setWindowTitle("网页抓取")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setMinimumSize(620, 420)
        layout = QVBoxLayout(self)
        title = QLabel("CRAWLER / 网页抓取")
        title.setObjectName("H2")
        layout.addWidget(title)
        form = QFormLayout()
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.scope = QComboBox()
        self.scope.addItem("全局知识库 / GLOBAL", "global")
        for mp in ctx.storage.list_mps():
            self.scope.addItem(f"{mp.code} {mp.name} / PRIVATE", mp.mp_id)
        self.max_pages = QSpinBox()
        self.max_pages.setRange(1, 30)
        self.max_pages.setValue(int(ctx.cfg.get("crawler", {}).get("max_pages", 8)))
        self.tags = QLineEdit("网页抓取")
        form.addRow("起始网址", self.url)
        form.addRow("存入", self.scope)
        form.addRow("最多页数", self.max_pages)
        form.addRow("标签", self.tags)
        layout.addLayout(form)
        self.status = QLabel("READY / 等待网址")
        self.status.setObjectName("Faint")
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setRange(0, 1)
        layout.addWidget(self.progress)
        self.log = QTextEdit()
        self.log.setReadOnly(True)
        self.log.setFont(mono_font(10))
        layout.addWidget(self.log, 1)
        row = QHBoxLayout()
        self.start_btn = NeonButton("开始抓取", primary=True)
        self.start_btn.clicked.connect(self._start)
        self.ingest_btn = NeonButton("写入知识库", primary=True)
        self.ingest_btn.setEnabled(False)
        self.ingest_btn.clicked.connect(self._ingest)
        close_btn = NeonButton("关闭")
        close_btn.clicked.connect(self.reject)
        row.addWidget(self.start_btn)
        row.addStretch(1)
        row.addWidget(self.ingest_btn)
        row.addWidget(close_btn)
        layout.addLayout(row)

    def _start(self):
        url = self.url.text().strip()
        if not url:
            return
        if self.worker and self.worker.isRunning():
            return
        self.pages = []
        self.log.clear()
        self.ingest_btn.setEnabled(False)
        self.progress.setRange(0, self.max_pages.value())
        self.progress.setValue(0)
        self.worker = CrawlWorker(url, self.ctx.cfg, self.max_pages.value(), self)
        self.worker.progress.connect(self._progress)
        self.worker.done.connect(self._done)
        self.worker.failed.connect(self._failed)
        self.worker.start()

    def _progress(self, done: int, total: int, title: str):
        self.progress.setValue(done)
        self.status.setText(f"CRAWL / {done}/{total} {title[:40]}")
        self.log.append(f"+ {title}")

    def _done(self, pages):
        self.pages = list(pages or [])
        self.status.setText(f"DONE / {len(self.pages)} 页")
        self.ingest_btn.setEnabled(bool(self.pages))
        for page in self.pages:
            self.log.append(f"✓ {page.title}  {len(page.text)} 字  {page.url}")

    def _failed(self, error: str):
        self.status.setText("ERROR / " + error.splitlines()[0])
        self.log.append(error)

    def _ingest(self):
        if not self.pages:
            return
        tags = [x.strip() for x in self.tags.text().replace("，", ",").split(",") if x.strip()]
        ok = 0
        for page in self.pages:
            try:
                self.ctx.kb.add_text(
                    page.title or page.url,
                    f"# {page.title}\n\n来源：{page.url}\n\n{page.text}",
                    scope=self.scope.currentData(),
                    tags=tags,
                    source=page.url,
                )
                ok += 1
            except Exception as exc:
                self.log.append(f"入库失败：{page.title[:30]} {exc}")
        QMessageBox.information(self, "抓取入库", f"已写入 {ok} 页。")
        self.accept()


class KnowledgePage(ScrollPage):
    def __init__(self, host, ctx, parent=None):
        super().__init__(parent)
        self.host = host
        self.ctx = ctx
        self.body.addWidget(
            PageHeader(
                "KNOWLEDGE / VECTOR INDEX",
                "知识库",
                "全局库与议员私有库；分块、向量化、关键词兜底，检索结果直接作为议员论据。",
                [
                    ("调研 Agent", self._research, True),
                    ("网页抓取", self._crawl, False),
                    ("＋ 添加文本", self._add, False),
                    ("导入文件", self._import, False),
                    ("内置知识库", self._seed, False),
                    ("重建索引", self._rebuild, False),
                ],
            )
        )
        bar = QHBoxLayout()
        self.scope_filter = QComboBox()
        self.scope_filter.addItem("全部归属 / ALL", None)
        self.scope_filter.addItem("全局 / GLOBAL", "global")
        for mp in ctx.storage.list_mps():
            self.scope_filter.addItem(f"{mp.code} {mp.name}", mp.mp_id)
        self.scope_filter.currentIndexChanged.connect(self.refresh)
        bar.addWidget(QLabel("SCOPE"))
        bar.addWidget(self.scope_filter)
        bar.addStretch(1)
        self.counter = pill("0 DOCS")
        bar.addWidget(self.counter)
        self.body.addLayout(bar)

        split = QSplitter(Qt.Horizontal)
        split.setChildrenCollapsible(False)
        left = Card("文档索引", "DOCUMENTS")
        left.setMinimumWidth(380)
        self.docs = QListWidget()
        self.docs.currentItemChanged.connect(self._preview_doc)
        left.body.addWidget(self.docs, 1)
        doc_actions = QHBoxLayout()
        tags_btn = NeonButton("改标签", primary=False)
        tags_btn.clicked.connect(self._edit_tags)
        delete_btn = NeonButton("删除", primary=False)
        delete_btn.clicked.connect(self._delete_doc)
        doc_actions.addWidget(tags_btn)
        doc_actions.addWidget(delete_btn)
        doc_actions.addStretch(1)
        left.body.addLayout(doc_actions)
        split.addWidget(left)

        right = Card("检索台", "RETRIEVAL")
        search_row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("输入问题，检索全局 + 私有库…")
        self.query.returnPressed.connect(self.search)
        search_row.addWidget(self.query, 1)
        btn = NeonButton("检索", primary=True)
        btn.clicked.connect(self.search)
        search_row.addWidget(btn)
        right.body.addLayout(search_row)
        self.results = QListWidget()
        self.results.currentItemChanged.connect(self._preview_hit)
        right.body.addWidget(self.results, 1)
        self.preview = MarkdownView()
        self.preview.setMinimumHeight(220)
        right.body.addWidget(self.preview)
        split.addWidget(right)
        split.setSizes([420, 700])
        self.body.addWidget(split, 1)
        self.refresh()

    def refresh(self):
        scope = self.scope_filter.currentData()
        docs = self.ctx.storage.list_documents(scope)
        self.docs.clear()
        for doc in docs:
            item = QListWidgetItem(
                f"{doc['title']}\n{doc.get('scope', 'global')}  ·  {doc.get('created_at', '')[:16]}  ·  {doc.get('chars', 0)} 字"
            )
            item.setData(Qt.UserRole, doc["doc_id"])
            self.docs.addItem(item)
        self.counter.setText(f"{len(docs)} DOCS")

    def _preview_doc(self, current, previous=None):
        item = self.docs.currentItem()
        if not item:
            return
        doc = self.ctx.storage.get_document(item.data(Qt.UserRole))
        if not doc:
            return
        tags = doc.get("tags") or []
        head = f"# {doc['title']}\n\n`{doc.get('scope', 'global')}`　`{doc.get('created_at', '')}`\n\n"
        if tags:
            head += "标签：" + "、".join(tags) + "\n\n"
        self.preview.set_markdown(head + doc.get("text", ""))

    def search(self):
        query = self.query.text().strip()
        if not query:
            return
        scopes = ["global"]
        for mp in self.ctx.storage.list_mps():
            scopes.append(mp.mp_id)
        hits = self.ctx.kb.search(query, scopes, top_k=12)
        self.results.clear()
        for hit in hits:
            item = QListWidgetItem(
                f"{hit['score']:.3f}  {hit['doc_title']}\n{hit['text'][:90].replace(chr(10), ' ')}"
            )
            item.setData(Qt.UserRole, hit)
            self.results.addItem(item)
        if not hits:
            self.preview.set_markdown("# 没有命中\n\n降低阈值或换一种问法。")
        else:
            self.results.setCurrentRow(0)

    def _preview_hit(self, current, previous=None):
        item = self.results.currentItem()
        if not item:
            return
        hit = item.data(Qt.UserRole)
        self.preview.set_markdown(
            f"# {hit['doc_title']}\n\n**score** `{hit['score']}`　**scope** `{hit['scope']}`\n\n---\n\n{hit['text']}"
        )

    def _add(self):
        dialog = AddDocDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("知识已入库")
            self.host.log("知识库新增文档", "OK")
            self.host.refresh_all()

    def _import(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "导入知识文件", "", "文本/PDF (*.txt *.md *.pdf *.docx *.csv *.json)"
        )
        if not path:
            return
        scope = self.scope_filter.currentData() or "global"
        try:
            result = self.ctx.kb.add_file(path, scope=scope, tags=["文件导入"])
            self.refresh()
            self.host.toast(f"已导入 {result.get('chunks', 0)} 个分块")
            self.host.log(f"导入知识：{path}", "OK")
        except Exception as exc:
            self.host.toast(f"导入失败：{exc}", "err")
            self.host.log(str(exc), "ERR")

    def _research(self):
        dialog = ResearchDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("调研结果已写入知识库")
            self.host.log("调研结果已入库", "OK")
            self.host.refresh_all()

    def _crawl(self):
        dialog = CrawlDialog(self.ctx, self)
        if dialog.exec() == QDialog.Accepted:
            self.refresh()
            self.host.toast("网页内容已写入知识库")
            self.host.log("网页抓取入库", "OK")
            self.host.refresh_all()

    def _seed(self):
        if (
            QMessageBox.question(
                self,
                "内置知识库",
                "导入 knowledge_seed/ 下的内置资料？已存在的同名文档会跳过。",
            )
            != QMessageBox.Yes
        ):
            return
        worker = FunctionWorker(
            lambda: seed_default_knowledge(self.ctx.kb, self.ctx.storage, self.ctx.cfg, force=True),
            parent=self,
        )
        worker.done.connect(self._seed_done)
        worker.failed.connect(lambda e: self.host.toast(e.splitlines()[0], "err"))
        self._seed_worker = worker
        self.host.toast("正在导入内置知识库…")
        worker.start()

    def _seed_done(self, added):
        self.refresh()
        if added:
            self.host.toast(f"已导入 {len(added)} 篇内置资料")
            self.host.log("内置知识库：" + "、".join(added), "OK")
        else:
            self.host.toast("内置资料已存在，无需重复导入", "info")

    def _edit_tags(self):
        item = self.docs.currentItem()
        if not item:
            self.host.toast("先选择一篇文档", "warn")
            return
        doc = self.ctx.storage.get_document(item.data(Qt.UserRole))
        if not doc:
            return
        text, ok = QInputDialog.getText(
            self, "修改标签", "标签（逗号分隔，留空清空）：", text="、".join(doc.get("tags") or [])
        )
        if not ok:
            return
        tags = [
            t.strip()
            for t in text.replace("，", ",").replace("、", ",").split(",")
            if t.strip()
        ]
        self.ctx.storage.update_document_tags(doc["doc_id"], tags)
        self.refresh()
        self.host.toast("标签已更新")

    def _delete_doc(self):
        item = self.docs.currentItem()
        if not item:
            self.host.toast("先选择一篇文档", "warn")
            return
        doc_id = item.data(Qt.UserRole)
        doc = self.ctx.storage.get_document(doc_id)
        if not doc:
            return
        if (
            QMessageBox.question(
                self, "删除文档", f"确认删除「{doc['title']}」及其全部分块和向量？"
            )
            != QMessageBox.Yes
        ):
            return
        self.ctx.storage.delete_document(doc_id)
        self.refresh()
        self.preview.set_markdown("# 已删除\n\n选择另一篇文档查看。")
        self.host.toast("文档已删除")
        self.host.refresh_all()

    def _rebuild(self):
        try:
            count = self.ctx.kb.reindex_all()
            self.host.toast(f"索引已重建：{count} 个分块")
            self.host.log(f"重建索引 {count} 块", "OK")
        except Exception as exc:
            self.host.toast(f"重建失败：{exc}", "err")
