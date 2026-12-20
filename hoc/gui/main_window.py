"""IDE 化主窗口：标题栏、活动栏、资源管理器、标签工作区、检查器、控制台。"""

from __future__ import annotations

import time
from pathlib import Path

from PySide6.QtCore import QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSizeGrip,
    QStatusBar,
    QTabBar,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import config as cfgmod
from ..skills import SKILLS
from . import theme
from .context import GuiContext
from .widgets import (
    ActivityButton,
    CommandPalette,
    ConsolePanel,
    FadeStackedWidget,
    MarkdownView,
    NeonButton,
    PulseDot,
    ScanlineOverlay,
    TechFrame,
    TitleBar,
    Toast,
)
from .pages.agent import AgentPage
from .pages.chat import ChatPage
from .pages.context import ContextPage
from .pages.council import CouncilPage
from .pages.dashboard import DashboardPage
from .pages.history import HistoryPage
from .pages.knowledge import KnowledgePage
from .pages.meeting import MeetingPage
from .pages.secretariat import SecretariatPage
from .pages.settings import SettingsPage

NAV = [
    ("dashboard", "◇", "仪表盘", "DASHBOARD", DashboardPage),
    ("council", "◈", "议员名册", "COUNCIL", CouncilPage),
    ("context", "◎", "档案与背景", "CONTEXT", ContextPage),
    ("meeting", "▣", "议会会议", "MEETING", MeetingPage),
    ("chat", "◍", "私下谈话", "CHAT", ChatPage),
    ("agent", "⌬", "议员 Agent", "AGENT", AgentPage),
    ("knowledge", "◫", "知识库", "KNOWLEDGE", KnowledgePage),
    ("secretariat", "✒", "秘书处", "SECRETARIAT", SecretariatPage),
    ("history", "◷", "历史会议", "HISTORY", HistoryPage),
    ("settings", "⚙", "系统设置", "SETTINGS", SettingsPage),
]
NAV_MAP = {row[0]: row for row in NAV}


def make_app_icon() -> QIcon:
    pix = QPixmap(128, 128)
    pix.fill(Qt.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(QColor(theme.ACCENT))
    p.setBrush(QColor("#06120d"))
    p.drawRoundedRect(10, 10, 108, 108, 22, 22)
    p.setPen(QColor(theme.ACCENT_CYAN))
    font = QFont("Bahnschrift", 54, QFont.Bold)
    p.setFont(font)
    p.drawText(pix.rect(), Qt.AlignCenter, "H")
    p.setPen(QColor(theme.ACCENT))
    p.drawLine(28, 98, 100, 98)
    p.end()
    return QIcon(pix)


class ExplorerPanel(QFrame):
    def __init__(self, host: "MainWindow", parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("Explorer")
        self.setMinimumWidth(210)
        self.setMaximumWidth(320)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 10, 8, 8)
        layout.setSpacing(6)
        head = QHBoxLayout()
        title = QLabel("EXPLORER")
        title.setObjectName("PanelKicker")
        head.addWidget(title)
        head.addStretch(1)
        self.count = QLabel()
        self.count.setObjectName("Faint")
        head.addWidget(self.count)
        layout.addLayout(head)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setAnimated(True)
        self.tree.setUniformRowHeights(True)
        self.tree.itemDoubleClicked.connect(self._activate)
        self.tree.itemClicked.connect(self._activate)
        layout.addWidget(self.tree, 1)
        quick = NeonButton("＋  召开新会议", primary=True)
        quick.clicked.connect(lambda: self.host.open_page("meeting"))
        layout.addWidget(quick)
        self.refresh()

    def refresh(self):
        self.tree.clear()
        stats = self.host.ctx.stats()

        def node(text: str, parent=None, key: str | None = None, payload: str | None = None):
            item = QTreeWidgetItem([text])
            if key:
                item.setData(0, Qt.UserRole, key)
            if payload:
                item.setData(0, Qt.UserRole + 1, payload)
            if parent is None:
                self.tree.addTopLevelItem(item)
            else:
                parent.addChild(item)
            return item

        root = node(f"HOUSE OF COMMON  ·  v{self.host.ctx.version}")
        root.setExpanded(True)
        root_font = root.font(0)
        root_font.setBold(True)
        root.setFont(0, root_font)

        council = node(f"议会名册  [{stats['mps']}]", root)
        council.setExpanded(True)
        for mp in self.host.ctx.storage.list_mps()[:14]:
            node(f"{mp.code or '—'}  {mp.name}  ·  {mp.faction}", council, "chat", mp.mp_id)
        node("＋ 管理议员", council, "council")

        sessions = node(f"会议档案  [{stats['meetings']}]", root)
        sessions.setExpanded(True)
        for row in self.host.ctx.storage.list_meetings()[:6]:
            node(f"{row.get('title', '未命名')}", sessions, "history", row["meeting_id"])
        node("＋ 全部会议", sessions, "history")

        agent = node("议员 Agent", root)
        agent.setExpanded(True)
        node(f"技能注册表  [{len(SKILLS)}]", agent, "agent")
        node("自学习 / 联网研究", agent, "agent_learn")

        kb = node(f"知识库  [{stats['docs']} 篇]", root)
        kb.setExpanded(True)
        node(f"全局库  ·  {stats['chunks']} 块索引", kb, "knowledge")
        node("＋ 导入知识", kb, "knowledge")

        system = node("系统", root)
        system.setExpanded(True)
        node("秘书处文书", system, "secretariat")
        node("历史与导出", system, "history")
        node("外观与模型", system, "settings")
        self.count.setText(f"{stats['mps']}M / {stats['meetings']}S")

    def _activate(self, item: QTreeWidgetItem, column: int = 0):
        key = item.data(0, Qt.UserRole)
        payload = item.data(0, Qt.UserRole + 1)
        if not key:
            return
        if key == "chat":
            page = self.host.open_page("chat")
            page.set_mp(payload)
        elif key == "history":
            self.host.open_history(payload)
        elif key == "agent_learn":
            self.host.open_agent(learn=True)
        else:
            self.host.open_page(key)


class InspectorPanel(QFrame):
    def __init__(self, host: "MainWindow", parent=None):
        super().__init__(parent)
        self.host = host
        self.setObjectName("Inspector")
        self.setMinimumWidth(228)
        self.setMaximumWidth(330)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)
        kicker = QLabel("INSPECTOR")
        kicker.setObjectName("PanelKicker")
        layout.addWidget(kicker)
        self.title = QLabel("DASHBOARD")
        self.title.setObjectName("H2")
        self.title.setWordWrap(True)
        layout.addWidget(self.title)
        self.desc = QLabel()
        self.desc.setObjectName("Muted")
        self.desc.setWordWrap(True)
        layout.addWidget(self.desc)
        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setStyleSheet(f"color: {theme.BORDER_SOFT};")
        layout.addWidget(line)

        tele = QLabel("TELEMETRY")
        tele.setObjectName("PanelKicker")
        layout.addWidget(tele)
        self.stats = QLabel()
        self.stats.setObjectName("Mono")
        self.stats.setWordWrap(True)
        layout.addWidget(self.stats)
        row = QHBoxLayout()
        self.dot = PulseDot()
        self.dot.setFixedSize(12, 12)
        row.addWidget(self.dot)
        self.bus = QLabel("AGENT BUS ONLINE")
        self.bus.setObjectName("Faint")
        row.addWidget(self.bus)
        row.addStretch(1)
        layout.addLayout(row)
        self.backend = QLabel()
        self.backend.setObjectName("Faint")
        self.backend.setWordWrap(True)
        layout.addWidget(self.backend)
        layout.addStretch(1)

        shortcuts = QLabel("SHORTCUTS")
        shortcuts.setObjectName("PanelKicker")
        layout.addWidget(shortcuts)
        keys = QLabel(
            "Ctrl+K    命令面板\n"
            "Ctrl+1-9  切换页面\n"
            "Ctrl+B    资源管理器\n"
            "Ctrl+J    控制台\n"
            "F5        刷新全局"
        )
        keys.setObjectName("Mono")
        keys.setStyleSheet(f"color: {theme.TEXT_DIM}; font-size: 12px;")
        layout.addWidget(keys)
        self.refresh()

    def set_context(self, title: str, desc: str):
        self.title.setText(title)
        self.desc.setText(desc)

    def refresh(self):
        s = self.host.ctx.stats()
        self.stats.setText(
            f"MEMBERS   {s['mps']:>3}\n"
            f"COUNCILS  {s['councils']:>3}\n"
            f"MEETINGS  {s['meetings']:>3}\n"
            f"DOCS      {s['docs']:>3}\n"
            f"CHUNKS    {s['chunks']:>3}\n"
            f"MEMORY    {s['memory']:>3}\n"
            f"OUTPUTS   {s['outputs']:>3}\n"
            f"PAUSED    {s['paused']:>3}"
        )
        self.backend.setText(
            f"BACKEND  {self.host.ctx.backend_label()}\n"
            f"KEY      {'READY' if self.host.ctx.key_ok() else 'MISSING'}\n"
            f"DB       {self.host.ctx.storage.path.name}"
        )


class MainWindow(QMainWindow):
    def __init__(self, ctx: GuiContext):
        super().__init__()
        self.ctx = ctx
        self.setWindowTitle("House of Common · 下议院工作台")
        self.setWindowIcon(make_app_icon())
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setMinimumSize(1180, 760)
        self.resize(1480, 940)
        self.pages: dict[str, QWidget] = {}
        self.tab_keys: list[str] = []
        self.accent = self.ctx.cfg.get("ui", {}).get("accent", "emerald")
        theme.set_accent(self.accent)
        self.setStyleSheet(theme.build_qss(self.accent))

        self._build_ui()
        self._build_shortcuts()
        self._center()
        self.open_page("dashboard", refresh=False)
        self.refresh_all()
        self.log("GUI 工作台就绪", "SYS")
        self.log(f"后端 {self.ctx.backend_label()} · 数据库 {self.ctx.storage.path.name}", "INFO")

    # ------------------------------------------------------------ 构建
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("RootCanvas")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        self.title_bar = TitleBar(self)
        self.title_bar.command.connect(self.command_palette)
        self.title_bar.minimize.connect(self.showMinimized)
        self.title_bar.maximize.connect(self.toggle_max)
        self.title_bar.close.connect(self.close)
        outer.addWidget(self.title_bar)

        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        outer.addLayout(body, 1)

        activity = QFrame()
        activity.setObjectName("ActivityBar")
        activity.setFixedWidth(50)
        al = QVBoxLayout(activity)
        al.setContentsMargins(0, 8, 0, 8)
        al.setSpacing(2)
        self.buttons: dict[str, ActivityButton] = {}
        for key, glyph, label, _, _ in NAV:
            btn = ActivityButton(glyph, label, key)
            btn.setCheckable(True)
            btn.clicked.connect(lambda _=False, k=key: self.open_page(k))
            al.addWidget(btn)
            self.buttons[key] = btn
        al.addStretch(1)
        brand = QLabel("H")
        brand.setObjectName("BrandMark")
        brand.setAlignment(Qt.AlignCenter)
        al.addWidget(brand)
        body.addWidget(activity)

        self.explorer = ExplorerPanel(self)
        body.addWidget(self.explorer)

        workspace = QWidget()
        workspace.setObjectName("Workspace")
        wl = QVBoxLayout(workspace)
        wl.setContentsMargins(0, 0, 0, 0)
        wl.setSpacing(0)

        tab_holder = QFrame()
        tab_holder.setObjectName("TabHolder")
        th = QHBoxLayout(tab_holder)
        th.setContentsMargins(8, 0, 8, 0)
        th.setSpacing(6)
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.setTabsClosable(False)
        self.tabs.setMovable(False)
        self.tabs.setUsesScrollButtons(True)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.tabs.tabCloseRequested.connect(self._close_tab)
        th.addWidget(self.tabs, 1)
        self.console_btn = QPushButton("OUT")
        self.console_btn.setObjectName("GhostButton")
        self.console_btn.setCheckable(True)
        self.console_btn.setFixedSize(40, 26)
        self.console_btn.setToolTip("输出控制台 Ctrl+J")
        self.console_btn.clicked.connect(self.toggle_console)
        th.addWidget(self.console_btn)
        self.cmd_btn = QPushButton("⌘")
        self.cmd_btn.setObjectName("GhostButton")
        self.cmd_btn.setFixedSize(30, 26)
        self.cmd_btn.setToolTip("命令面板 Ctrl+K")
        self.cmd_btn.clicked.connect(self.command_palette)
        th.addWidget(self.cmd_btn)
        wl.addWidget(tab_holder)

        self.stack = FadeStackedWidget()
        wl.addWidget(self.stack, 1)

        self.console = ConsolePanel()
        self.console.setMinimumHeight(110)
        self.console.setMaximumHeight(240)
        wl.addWidget(self.console)
        self.console.hide()
        body.addWidget(workspace, 1)

        self.inspector = InspectorPanel(self)
        body.addWidget(self.inspector)

        self.status = QStatusBar()
        self.status.setSizeGripEnabled(False)
        self.setStatusBar(self.status)
        self.sys_dot = PulseDot()
        self.sys_dot.setFixedSize(12, 12)
        self.status.addWidget(self.sys_dot)
        sys_label = QLabel("SYS // NOMINAL")
        sys_label.setObjectName("Faint")
        self.status.addWidget(sys_label)
        self.status.addWidget(QLabel("  ·  "), 0)
        self.status_backend = QLabel()
        self.status_backend.setObjectName("Faint")
        self.status.addWidget(self.status_backend, 1)
        self.clock = QLabel()
        self.clock.setObjectName("Mono")
        self.status.addPermanentWidget(self.clock)
        self.status.addPermanentWidget(QSizeGrip(self))
        self._clock_tick()
        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._clock_tick)
        self._clock_timer.start(1000)

        self.toast_widget = Toast(root)
        self.toast = self.toast_widget.show_message
        self.scan_overlay = ScanlineOverlay(root)
        self.scan_overlay.setGeometry(root.rect())
        self.scan_overlay.raise_()
        self.toast_widget.raise_()
        self._update_status()

    def _build_shortcuts(self):
        for i, (key, *_rest) in enumerate(NAV, start=1):
            sc = QShortcut(QKeySequence(f"Ctrl+{i}"), self)
            sc.activated.connect(lambda k=key: self.open_page(k))
        for seq, slot in (
            ("Ctrl+K", self.command_palette),
            ("Ctrl+B", self.toggle_explorer),
            ("Ctrl+J", self.toggle_console),
            ("F5", self.refresh_all),
            ("Ctrl+Shift+M", lambda: self.open_page("meeting")),
            ("Ctrl+Shift+A", lambda: self.open_page("agent")),
        ):
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(slot)

    def _center(self):
        screen = QApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.resize(min(1480, geo.width() - 40), min(940, geo.height() - 40))
            self.move(geo.center() - self.rect().center())

    # ------------------------------------------------------------ 页面
    def _ensure_page(self, key: str) -> QWidget:
        if key in self.pages:
            return self.pages[key]
        row = NAV_MAP[key]
        page = row[4](self, self.ctx)
        self.pages[key] = page
        return page

    def open_page(self, key: str, refresh: bool = True) -> QWidget:
        if key not in NAV_MAP:
            return self.pages.get("dashboard")  # type: ignore[return-value]
        page = self._ensure_page(key)
        if refresh and key != getattr(self, "current_key", None):
            if key == "meeting" and getattr(page, "worker", None) and page.worker.isRunning():
                pass  # 会议进行中不要重建控件
            else:
                self._refresh_page(page)
        self.current_key = key
        if key not in self.tab_keys:
            idx = len(self.tab_keys)
            self.tab_keys.append(key)
            self.tabs.blockSignals(True)
            tab_index = self.tabs.addTab(NAV_MAP[key][3])
            close_btn = QPushButton("×")
            close_btn.setObjectName("TabClose")
            close_btn.setFixedSize(16, 16)
            close_btn.setCursor(Qt.PointingHandCursor)
            close_btn.setToolTip("关闭标签")
            close_btn.clicked.connect(lambda _=False, k=key: self._close_key(k))
            self.tabs.setTabButton(tab_index, QTabBar.RightSide, close_btn)
            self.tabs.blockSignals(False)
            self.tabs.setCurrentIndex(idx)
        else:
            self.tabs.setCurrentIndex(self.tab_keys.index(key))
        self.stack.set_page(page)
        for k, btn in self.buttons.items():
            btn.setChecked(k == key)
        self.inspector.set_context(NAV_MAP[key][2], self._page_desc(key))
        self.inspector.refresh()
        return page

    @staticmethod
    def _page_desc(key: str) -> str:
        return {
            "dashboard": "总览议会状态、知识索引与最近会议。",
            "council": "编辑议员人格、阵营、模型与永久编号。",
            "context": "维护我的档案、世界背景与跨会议记忆。",
            "meeting": "配置议程，观察辩论、表决与纪要生成。",
            "chat": "与单个议员一对一交谈，结束后写入跨会议记忆。",
            "agent": "选择技能派活，查看思考轨迹与产出文件。",
            "knowledge": "管理全局/私有知识，预览向量检索结果。",
            "secretariat": "查阅会议副产物与秘书处文书。",
            "history": "回看历史会议与表决明细，导出纪要。",
            "settings": "外观、路径、模型与界面偏好。",
        }.get(key, "")

    def _close_key(self, key: str):
        if key in self.tab_keys:
            self._close_tab(self.tab_keys.index(key))

    def _tab_changed(self, index: int):
        if 0 <= index < len(self.tab_keys):
            self.open_page(self.tab_keys[index], refresh=False)

    def _close_tab(self, index: int):
        if index < 0 or index >= len(self.tab_keys):
            return
        key = self.tab_keys.pop(index)
        self.tabs.blockSignals(True)
        self.tabs.removeTab(index)
        self.tabs.blockSignals(False)
        if not self.tab_keys:
            self.open_page("dashboard", refresh=False)
        elif index < len(self.tab_keys):
            self.open_page(self.tab_keys[min(index, len(self.tab_keys) - 1)], refresh=False)
        else:
            self.open_page(self.tab_keys[-1], refresh=False)

    def open_history(self, meeting_id: str | None = None):
        page = self.open_page("history")
        if meeting_id and hasattr(page, "refresh"):
            page.refresh(meeting_id)

    def open_agent(self, mp_id: str | None = None, skill: str | None = None, learn: bool = False):
        page = self.open_page("agent", refresh=False)  # type: ignore[assignment]
        if mp_id:
            page.set_mp(mp_id)
        if skill:
            page.set_skill(skill)
        if learn:
            page.set_skill("learn")
            page.task.setFocus()

    def open_chat(self, mp_id: str | None = None):
        page = self.open_page("chat", refresh=False)  # type: ignore[assignment]
        if mp_id:
            page.set_mp(mp_id)
        return page

    def open_learning(self, mp_id: str | None = None):
        self.open_agent(mp_id, learn=True)

    def show_text_dialog(self, title: str, text: str):
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setAttribute(Qt.WA_StyledBackground, True)
        dialog.setAutoFillBackground(True)
        dialog.setWindowFlags(
            Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint | Qt.WindowSystemMenuHint
        )
        screen = QApplication.primaryScreen()
        max_h = screen.availableGeometry().height() - 100 if screen else 640
        dialog.setMinimumSize(680, min(520, max_h))
        dialog.resize(820, min(720, max_h))
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(14, 14, 14, 14)
        view = MarkdownView()
        view.set_markdown(text or "")
        layout.addWidget(view, 1)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_btn = NeonButton("关闭")
        close_btn.clicked.connect(dialog.accept)
        buttons.addWidget(close_btn)
        layout.addLayout(buttons)
        dialog.exec()

    # ------------------------------------------------------------ 全局动作
    def _refresh_page(self, page) -> None:
        """统一刷新页面：普通页用 refresh()，私聊页用 refresh_mps()。"""
        try:
            if hasattr(page, "refresh"):
                page.refresh()
            elif hasattr(page, "refresh_mps"):
                page.refresh_mps()
        except Exception as exc:
            self.log(f"页面刷新失败：{exc}", "ERR")

    def refresh_all(self):
        try:
            self.explorer.refresh()
            self.inspector.refresh()
            for key in ("dashboard", "council", "context", "meeting", "history",
                        "knowledge", "secretariat", "chat", "agent"):
                page = self.pages.get(key)
                if not page:
                    continue
                if key == "meeting" and getattr(page, "worker", None) and page.worker.isRunning():
                    continue
                self._refresh_page(page)
            self._update_status()
        except Exception as exc:
            self.log(f"刷新失败：{exc}", "ERR")

    def _update_status(self):
        self.status_backend.setText(
            f"BACKEND {self.ctx.backend_label()}   ·   DB {self.ctx.storage.path.name}   ·   "
            f"MP {self.ctx.stats()['mps']}   ·   SESSION {self.ctx.stats()['meetings']}"
        )

    def _clock_tick(self):
        self.clock.setText(time.strftime("%H:%M:%S"))
        self.clock.setToolTip(time.strftime("%Y-%m-%d  %A"))

    def toggle_max(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def toggle_explorer(self):
        self.explorer.setVisible(not self.explorer.isVisible())

    def toggle_console(self):
        visible = not self.console.isVisible()
        self.console.setVisible(visible)
        self.console_btn.setChecked(visible)

    def apply_accent(self, name: str):
        self.accent = name
        theme.set_accent(name)
        self.setStyleSheet(theme.build_qss(name))
        self.toast(f"强调色切换：{name.upper()}", "ok")
        self.log(f"ACCENT -> {name}", "SYS")

    def log(self, message: str, level: str = "INFO"):
        self.console.log(message, level)
        if level.upper() in ("ERR", "WARN") and not self.console.isVisible():
            self.toggle_console()

    def command_palette(self):
        actions = [
            ("打开仪表盘 / Dashboard", lambda: self.open_page("dashboard")),
            ("召开新的议会会议 / New Session", lambda: self.open_page("meeting")),
            ("给议员派 Agent 任务 / Dispatch", lambda: self.open_page("agent")),
            ("私聊一位议员 / Private Channel", lambda: self.open_page("chat")),
            ("管理议员名册 / Council", lambda: self.open_page("council")),
            ("检索知识库 / Knowledge Search", lambda: self.open_page("knowledge")),
            ("查看秘书处 / Secretariat", lambda: self.open_page("secretariat")),
            ("回看历史会议 / Archive", lambda: self.open_page("history")),
            ("系统设置 / Preferences", lambda: self.open_page("settings")),
            ("切换资源管理器 / Toggle Explorer", self.toggle_explorer),
            ("切换控制台 / Toggle Console", self.toggle_console),
            ("刷新全局 / Refresh", self.refresh_all),
            ("切换强调色 / Cycle Accent", self._cycle_accent),
            ("退出 / Quit", self.close),
        ]
        CommandPalette(actions, self).exec()

    def _cycle_accent(self):
        keys = list(theme.ACCENTS)
        idx = keys.index(self.accent) if self.accent in keys else 0
        self.apply_accent(keys[(idx + 1) % len(keys)])

    # ------------------------------------------------------------ 窗口
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "scan_overlay"):
            self.scan_overlay.setGeometry(self.centralWidget().rect())
            self.scan_overlay.raise_()
            self.toast_widget.raise_()
        if hasattr(self, "toast_widget"):
            self.toast_widget.move(
                self.centralWidget().width() - self.toast_widget.width() - 26,
                self.centralWidget().height() - self.toast_widget.height() - 26,
            )

    def closeEvent(self, event):
        busy = []
        for key, page in self.pages.items():
            worker = getattr(page, "worker", None)
            if worker is not None and worker.isRunning():
                busy.append(NAV_MAP[key][2])
        if busy:
            answer = QMessageBox.question(
                self,
                "任务仍在运行",
                "以下页面仍有后台任务：\n" + "、".join(busy) + "\n\n确定退出吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
        try:
            self.ctx.close()
        except Exception:
            pass
        event.accept()
