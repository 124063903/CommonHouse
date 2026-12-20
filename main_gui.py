"""House of Common · 桌面工作台入口。

终端版：python main.py
桌面版：python main_gui.py

两个入口共享 data/house.db、memory 与 outputs，不复制业务逻辑。
"""

from __future__ import annotations

import sys
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QFont, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen


def _splash() -> QSplashScreen:
    pix = QPixmap(720, 360)
    pix.fill(QColor("#030705"))
    p = QPainter(pix)
    p.setRenderHint(QPainter.Antialiasing)
    p.fillRect(0, 0, 720, 360, QColor("#030705"))
    p.setPen(QColor("#163d2a"))
    for x in range(0, 720, 24):
        p.drawLine(x, 0, x, 360)
    for y in range(0, 360, 24):
        p.drawLine(0, y, 720, y)
    p.setPen(QColor("#37f5a1"))
    p.setFont(QFont("Bahnschrift", 34, QFont.Bold))
    p.drawText(48, 130, "HOUSE OF COMMON")
    p.setPen(QColor("#86aa96"))
    p.setFont(QFont("Microsoft YaHei UI", 12))
    p.drawText(50, 166, "下议院 · LEGISLATIVE WORKBENCH")
    p.setPen(QColor("#163d2a"))
    p.drawLine(50, 204, 660, 204)
    p.setPen(QColor("#31e6d0"))
    p.setFont(QFont("Cascadia Code", 9))
    p.drawText(50, 240, "BOOT  storage  ·  llm layer  ·  knowledge  ·  agent bus")
    p.setPen(QColor("#4d6e5e"))
    p.setFont(QFont("Cascadia Code", 8))
    p.drawText(50, 326, "LOCAL ONLY · NO CLOUD SYNC · NO TELEMETRY")
    p.end()
    splash = QSplashScreen(pix)
    splash.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.FramelessWindowHint)
    splash.show()
    splash.showMessage(
        "  INITIALISING",
        Qt.AlignBottom | Qt.AlignLeft,
        QColor("#37f5a1"),
    )
    return splash


def main() -> int:
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("House of Common")
    app.setApplicationDisplayName("House of Common · 下议院")
    app.setOrganizationName("HouseOfCommon")
    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei UI", 10))
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor("#050b08"))
    pal.setColor(QPalette.WindowText, QColor("#d8f7e8"))
    pal.setColor(QPalette.Base, QColor("#08130e"))
    pal.setColor(QPalette.AlternateBase, QColor("#0b1c14"))
    pal.setColor(QPalette.Text, QColor("#d8f7e8"))
    pal.setColor(QPalette.Button, QColor("#0a1b12"))
    pal.setColor(QPalette.ButtonText, QColor("#d8f7e8"))
    pal.setColor(QPalette.Highlight, QColor("#37f5a1"))
    pal.setColor(QPalette.HighlightedText, QColor("#02130b"))
    pal.setColor(QPalette.ToolTipBase, QColor("#0a1b12"))
    pal.setColor(QPalette.ToolTipText, QColor("#d8f7e8"))
    app.setPalette(pal)

    splash = _splash()
    app.processEvents()

    try:
        from hoc.gui.context import GuiContext
        from hoc.gui.main_window import MainWindow, make_app_icon

        app.setWindowIcon(make_app_icon())
        ctx = GuiContext.build()
        window = MainWindow(ctx)
        splash.finish(window)
        window.show()
        if "--smoke" not in sys.argv and ctx.needs_onboarding():
            try:
                from hoc.gui.onboarding import SetupWizard
                SetupWizard(ctx, window).exec()
            except Exception:
                traceback.print_exc()
        if "--smoke" in sys.argv:
            QTimer.singleShot(1500, app.quit)
        return app.exec()
    except Exception as exc:
        splash.close()
        detail = traceback.format_exc()
        box = QMessageBox()
        box.setIcon(QMessageBox.Critical)
        box.setWindowTitle("House of Common · 启动失败")
        box.setText(f"桌面工作台启动失败：\n{exc}")
        box.setDetailedText(detail)
        box.exec()
        print(detail, file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
