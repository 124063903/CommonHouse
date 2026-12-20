"""用真实数据库副本验收：历史纪要、秘书处文书。"""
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
from hoc.knowledge import KnowledgeBase
from hoc.learning import MPLearner
from hoc.memory import MemoryStore
from hoc.secretariat import SecretariatService
from hoc.skills import MPAgent
from hoc.storage import Storage
from selftest import FakeClient

src = Path("data/house.db")
root = Path(tempfile.mkdtemp(prefix="hoc_realpage_"))
shutil.copy2(src, root / "house.db")
cfg = cfgmod.load_config()
storage = Storage(root / "house.db")
kb = KnowledgeBase(storage, cfg)
memory = MemoryStore(root / "memory")
client = FakeClient()
ctx = GuiContext(
    version="check", cfg=cfg, storage=storage, client=client, kb=kb, memory=memory,
    chat=ChatService(storage, client, kb, memory),
    agent=MPAgent(client, kb, cfg, memory),
    learner=MPLearner(client, kb, cfg, storage, memory=memory),
    secretariat=SecretariatService(client, cfg),
)
app = QApplication(sys.argv)
win = MainWindow(ctx)
win.resize(1420, 900)
win.show()
out = Path("_accept_real")
out.mkdir(exist_ok=True)


def history():
    page = win.open_page("history")
    app.processEvents()
    page.list.setCurrentRow(0)
    QTimer.singleShot(500, lambda: (win.grab().save(str(out / "history_real.png")), secretariat()))


def secretariat():
    page = win.open_page("secretariat")
    app.processEvents()
    QTimer.singleShot(500, lambda: (win.grab().save(str(out / "secretariat_real.png")), finish()))


def finish():
    print("DONE")
    win.close()
    storage.close()
    shutil.rmtree(root, ignore_errors=True)
    app.quit()


QTimer.singleShot(300, history)
app.exec()
