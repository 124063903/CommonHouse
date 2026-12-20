"""验收：通过 CouncilPage._new_mp 真实路径创建后是否刷新。"""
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

root = Path(tempfile.mkdtemp(prefix="hoc_newmp2_"))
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


def fill_active():
    dialog = QApplication.activeModalWidget()
    if not isinstance(dialog, NewMPDialog):
        QTimer.singleShot(100, fill_active)
        return
    dialog.name.setText("测试新议员")
    dialog.role.setText("测试角色")
    dialog.persona.setPlainText("只认证据。")
    dialog.beliefs.setPlainText("证据优先")
    if dialog.council_box.count() > 1:
        dialog.council_box.setCurrentIndex(1)
    dialog._save()


def run():
    QTimer.singleShot(200, fill_active)
    page._new_mp()
    app.processEvents()
    print("ROSTER", [page.list.item(i).text().split("\n")[0] for i in range(page.list.count())])
    print("STORAGE", [m.name for m in storage.list_mps()])
    meeting = win.open_page("meeting")
    print("SPEAKERS", [meeting.speaker_model.itemText(i) for i in range(meeting.speaker_model.count())])
    chat = win.open_page("chat")
    print("CHAT", [chat.mp_box.itemText(i) for i in range(chat.mp_box.count())])
    win.close(); storage.close(); shutil.rmtree(root, ignore_errors=True); app.quit()


QTimer.singleShot(400, run)
app.exec()
