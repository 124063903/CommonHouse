"""GUI 视觉层：墨绿黑底、霓虹青绿、IDE 工作台语法。

终端版继续使用 rich 主题；这里只服务 Qt。所有颜色集中在一处，
换肤时只改 `ACCENTS` 与 QSS 变量，不把色值散到页面里。
"""

from __future__ import annotations

from dataclasses import dataclass

# 墨绿 / 黑客 / 深空
BG = "#050b08"
BG_DEEP = "#030705"
PANEL = "#08130e"
PANEL_ALT = "#0b1c14"
PANEL_HOVER = "#10271b"
BORDER = "#163d2a"
BORDER_SOFT = "#0f2a1d"
TEXT = "#d8f7e8"
TEXT_DIM = "#86aa96"
TEXT_FAINT = "#4d6e5e"
ACCENT = "#37f5a1"
ACCENT_SOFT = "#1fc77c"
ACCENT_CYAN = "#31e6d0"
DANGER = "#ff5f73"
WARN = "#ffc857"
BLUE = "#6fb7ff"
PURPLE = "#b98cff"

ACCENTS = {
    "emerald": (ACCENT, ACCENT_CYAN),
    "acid": ("#b6ff3b", "#37f5a1"),
    "cyan": ("#2ee6ff", "#37f5a1"),
    "amber": ("#ffc857", "#37f5a1"),
}


@dataclass(frozen=True)
class FontSet:
    ui: str = "Microsoft YaHei UI"
    mono: str = "Cascadia Code"
    display: str = "Bahnschrift"


def accent_pair(name: str = "emerald") -> tuple[str, str]:
    return ACCENTS.get(name, ACCENTS["emerald"])


def set_accent(name: str = "emerald") -> tuple[str, str]:
    """切换强调色：QSS 与自绘控件都读取这些模块级色值。"""
    global ACCENT, ACCENT_CYAN
    ACCENT, ACCENT_CYAN = accent_pair(name)
    return ACCENT, ACCENT_CYAN


def build_qss(accent: str = "emerald") -> str:
    a1, a2 = accent_pair(accent)
    return f"""
* {{
    outline: 0;
}}
QWidget {{
    color: {TEXT};
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 14px;
    selection-background-color: {a1};
    selection-color: #02130b;
}}
QMainWindow, QWidget#RootCanvas {{
    background: {BG};
}}
QWidget#TitleBar {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {BG_DEEP}, stop:0.35 #071710, stop:1 #04100b);
    border-bottom: 1px solid {BORDER};
}}
QFrame#TechFrame {{
    background: {PANEL};
    border: 1px solid {BORDER_SOFT};
    border-radius: 10px;
}}
QLabel#BrandMark {{
    color: {a1};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 17px;
    font-weight: 700;
    letter-spacing: 3px;
}}
QLabel#BrandSub {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
    letter-spacing: 2px;
}}
QLabel#WindowHint {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
}}
QWidget#ActivityBar {{
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1,
        stop:0 #06130d, stop:0.5 #040c08, stop:1 #06130d);
    border-right: 1px solid {BORDER_SOFT};
}}
QToolButton#ActivityButton {{
    background: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 17px;
    padding: 8px;
}}
QToolButton#ActivityButton:hover {{
    color: {TEXT};
    background: {PANEL_HOVER};
    border: 1px solid {BORDER};
}}
QToolButton#ActivityButton:checked {{
    color: #02130b;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {a1}, stop:1 {a2});
    border: 1px solid {a1};
}}
QWidget#Explorer {{
    background: {PANEL};
    border-right: 1px solid {BORDER_SOFT};
}}
QLabel#PanelKicker {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
    letter-spacing: 2px;
}}
QLabel#PanelTitle {{
    color: {TEXT};
    font-size: 15px;
    font-weight: 700;
}}
QLabel#Muted {{
    color: {TEXT_DIM};
}}
QLabel#Faint {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
}}
QLabel#Accent {{
    color: {a1};
}}
QLabel#H1 {{
    color: {TEXT};
    font-size: 30px;
    font-weight: 800;
    letter-spacing: 1px;
}}
QLabel#H2 {{
    color: {TEXT};
    font-size: 20px;
    font-weight: 700;
}}
QLabel#H3 {{
    color: {TEXT};
    font-size: 15px;
    font-weight: 700;
}}
QFrame#Card, QFrame#TechPanel {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
        stop:0 #0a1811, stop:0.6 #08130e, stop:1 #06100b);
    border: 1px solid {BORDER_SOFT};
    border-radius: 10px;
}}
QFrame#Card:hover {{
    border: 1px solid {BORDER};
}}
QFrame#Inspector {{
    background: {PANEL};
    border-left: 1px solid {BORDER_SOFT};
}}
QFrame#ConsolePanel {{
    background: #040b07;
    border-top: 1px solid {BORDER};
}}
QPushButton {{
    background: #0b1c14;
    border: 1px solid {BORDER};
    border-radius: 7px;
    padding: 7px 14px;
    color: {TEXT};
}}
QPushButton:hover {{
    border-color: {a1};
    background: #102a1d;
}}
QPushButton:pressed {{
    background: #07150e;
}}
QPushButton:disabled {{
    color: {TEXT_FAINT};
    border-color: {BORDER_SOFT};
    background: #07100b;
}}
QPushButton#PrimaryButton {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {a1}, stop:1 {a2});
    color: #02130b;
    font-weight: 800;
    border: 1px solid {a1};
}}
QPushButton#PrimaryButton:hover {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {a2}, stop:1 {a1});
}}
QPushButton#PrimaryButton:disabled {{
    background: #0d2418;
    color: #79b394;
    border: 1px solid #1f5c3d;
}}
QPushButton#DangerButton {{
    border-color: #5d2530;
    color: {DANGER};
    background: #1a0c10;
}}
QPushButton#DangerButton:hover {{
    border-color: {DANGER};
    background: #281018;
}}
QPushButton#GhostButton {{
    background: transparent;
    border: 1px solid transparent;
    color: {TEXT_DIM};
    padding: 5px 9px;
}}
QPushButton#GhostButton:hover {{
    color: {a1};
    border: 1px solid {BORDER};
    background: {PANEL_HOVER};
}}
QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser {{
    background: #06100b;
    border: 1px solid {BORDER_SOFT};
    border-radius: 6px;
    padding: 7px;
    color: {TEXT};
    selection-background-color: {a1};
    selection-color: #02130b;
}}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QTextBrowser:focus {{
    border: 1px solid {a1};
}}
QLineEdit#SearchBox {{
    background: #06130d;
    border: 1px solid {BORDER_SOFT};
    border-radius: 12px;
    padding: 6px 14px;
    color: {TEXT};
}}
QComboBox, QSpinBox, QDoubleSpinBox {{
    background: #06100b;
    border: 1px solid {BORDER_SOFT};
    border-radius: 6px;
    padding: 6px 9px;
    color: {TEXT};
}}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: #2b5b41;
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QComboBox QAbstractItemView {{
    background: #07130d;
    border: 1px solid {BORDER};
    selection-background-color: {PANEL_HOVER};
    selection-color: {a1};
    outline: 0;
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background: #0c2116;
    border: none;
    width: 16px;
}}
QListWidget, QTreeWidget, QTableWidget, QTableWidget QTableCornerButton::section {{
    background: transparent;
    border: none;
    color: {TEXT};
    alternate-background-color: #07130d;
}}
QListWidget::item, QTreeWidget::item {{
    padding: 7px 6px;
    border-radius: 6px;
}}
QListWidget::item:hover, QTreeWidget::item:hover {{
    background: {PANEL_HOVER};
}}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background: #0f2c1d;
    color: {a1};
    border: 1px solid #21583b;
}}
QHeaderView::section {{
    background: #071710;
    color: {TEXT_FAINT};
    border: none;
    border-bottom: 1px solid {BORDER};
    padding: 7px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
    letter-spacing: 1px;
}}
QTableWidget {{
    gridline-color: #0d2418;
}}
QTableWidget::item {{
    padding: 6px;
}}
QTableWidget::item:selected {{
    background: #0f2c1d;
    color: {a1};
}}
QTabWidget::pane {{
    border: none;
    background: {BG};
}}
QTabBar {{
    background: #06100b;
}}
QTabBar::tab {{
    background: #07130d;
    color: {TEXT_FAINT};
    border: 1px solid transparent;
    border-bottom: none;
    padding: 8px 16px;
    margin-right: 2px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 12px;
}}
QTabBar::tab:hover {{
    color: {TEXT};
    background: #0c2116;
}}
QTabBar::tab:selected {{
    color: {a1};
    background: {PANEL};
    border-top: 1px solid {BORDER};
}}
QPushButton#TabClose {{
    background: transparent;
    border: none;
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", monospace;
    font-size: 13px;
    padding: 0px;
    margin-left: 6px;
    border-radius: 5px;
}}
QPushButton#TabClose:hover {{
    color: {DANGER};
    background: #2a1017;
}}
QSplitter::handle {{
    background: {BORDER_SOFT};
}}
QSplitter::handle:horizontal {{
    width: 1px;
}}
QSplitter::handle:vertical {{
    height: 1px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 2px;
}}
QScrollBar::handle:vertical {{
    background: #1a4932;
    min-height: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:vertical:hover {{
    background: {a1};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    height: 0;
    background: transparent;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 10px;
    margin: 2px;
}}
QScrollBar::handle:horizontal {{
    background: #1a4932;
    min-width: 24px;
    border-radius: 4px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {a1};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    width: 0;
    background: transparent;
}}
QProgressBar {{
    background: #06100b;
    border: 1px solid {BORDER_SOFT};
    border-radius: 4px;
    height: 6px;
    text-align: center;
    color: transparent;
}}
QProgressBar::chunk {{
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
        stop:0 {a1}, stop:1 {a2});
    border-radius: 3px;
}}
QGroupBox {{
    border: 1px solid {BORDER_SOFT};
    border-radius: 8px;
    margin-top: 12px;
    padding-top: 8px;
    color: {TEXT_DIM};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    left: 10px;
    padding: 0 4px;
    color: {a1};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
}}
QCheckBox {{
    color: {TEXT_DIM};
    spacing: 7px;
}}
QCheckBox::indicator {{
    width: 14px;
    height: 14px;
    border: 1px solid {BORDER};
    border-radius: 3px;
    background: #06100b;
}}
QCheckBox::indicator:checked {{
    background: {a1};
    border-color: {a1};
}}
QToolTip {{
    background: #0a1b12;
    color: {TEXT};
    border: 1px solid {a1};
    padding: 5px;
}}
QStatusBar {{
    background: #030a06;
    border-top: 1px solid {BORDER_SOFT};
    color: {TEXT_FAINT};
}}
QStatusBar QLabel {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 11px;
}}
QLabel#Chip {{
    background: #0a2117;
    color: {a1};
    border: 1px solid #1b5738;
    border-radius: 9px;
    padding: 2px 8px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
}}
QLabel#DangerChip {{
    background: #210e13;
    color: {DANGER};
    border: 1px solid #5a2430;
    border-radius: 9px;
    padding: 2px 8px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
}}
QLabel#WarnChip {{
    background: #211a0b;
    color: {WARN};
    border: 1px solid #5b4620;
    border-radius: 9px;
    padding: 2px 8px;
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
}}
QLabel#KpiValue {{
    color: {a1};
    font-family: "Bahnschrift", "Cascadia Code", monospace;
    font-size: 30px;
    font-weight: 800;
}}
QLabel#KpiLabel {{
    color: {TEXT_FAINT};
    font-family: "Cascadia Code", "Consolas", monospace;
    font-size: 10px;
    letter-spacing: 2px;
}}
QFrame#Divider {{
    background: {BORDER_SOFT};
    max-height: 1px;
}}
QMenu {{
    background: #08150f;
    border: 1px solid {BORDER};
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 22px 6px 12px;
    border-radius: 4px;
}}
QMenu::item:selected {{
    background: #12301f;
    color: {a1};
}}
QDialog {{
    background: {BG};
}}
QMessageBox {{
    background: {BG};
}}
"""
