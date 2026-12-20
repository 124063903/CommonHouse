"""验收：GUI 新建议员后，名册/阵容下拉是否立刻出现，无需重启。"""
from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from hoc import config as cfgmod
from hoc.chat import ChatService
from hoc.gui.context import GuiContext
from hoc.gui.main_window import MainWindow
from hoc.gui.pages.council import NewMPDialog
from hoc.knowledge import KnowledgeBase
from hoc.learning import MPLearner
from hoc.memory import MemoryStore
from hoc.secretariat import SecretariatService
from hoc.skills import MPAgent
from hoc.storage import Storage
from selftest import FakeClient

root = Path(tempfile.mkdtemp(prefix="hoc_newmp_"))
storage = Storage(root / "house.db")
cfg = cfgmod.load_config()
kb = KnowledgeBase(storage, cfg)
memory = MemoryStore(root / "memory")
client = FakeClient()
ctx = GuiContext(
    version="x", cfg=cfg, storage=storage, client=client, kb=kb, memory=memory,
    chat=ChatService(storage, client, kb, memory), agent=MPAgent(client, kb, cfg, memory),
    learner=MPLearner(client, kb, cfg, storage, memory=memory),
    secretariat=SecretariatService(client, cfg),
)
app = QApplication(sys.argv)
win = MainWindow(ctx)
win.resize(1420, 900)
win.show()
page = win.open_page("council")


def make():
    dialog = NewMPDialog(ctx, page)
    dialog.name.setText("测试新议员")
    dialog.role.setText("测试角色")
    dialog.persona.setPlainText("只认证据。")
    dialog.beliefs.setPlainText("证据优先")
    QTimer.singleShot(200, dialog._save)
    dialog.exec()
    app.processEvents()
    names = [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())]
    print("ROSTER", names)
    print("STORAGE", [m.name for m in storage.list_mps()])
    # 阵容管理下拉是否也更新
    meeting = win.open_page("meeting")
    print("MEETING COUNCILS", [meeting.council.itemText(i) for i in range(meeting.council.count())])
    print("MEETING SPEAKERS", [meeting.speaker_model.itemText(i) for i in range(meeting.speaker_model.count())])
    win.grab().save("_accept_newmp.png")
    win.close()
    storage.close()
    shutil.rmtree(root, ignore_errors=True)
    app.quit()


QTimer.singleShot(400, make)
app.exec()
