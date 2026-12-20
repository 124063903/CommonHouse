"""真实链路探针：复制真实 DB，真实 DeepSeek，走 GUI 会议页。"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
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
from hoc.llm import LLMClient
from hoc.memory import MemoryStore
from hoc.secretariat import SecretariatService
from hoc.skills import MPAgent
from hoc.storage import Storage

root = Path(tempfile.mkdtemp(prefix="hoc_real_gui_"))
db = root / "house.db"
shutil.copy2(cfgmod.DB_PATH, db)
storage = Storage(db)
cfg = cfgmod.load_config()
kb = KnowledgeBase(storage, cfg)
memory = MemoryStore(root / "memory")
client = LLMClient(cfg)
ctx = GuiContext(
    version="probe-real", cfg=cfg, storage=storage, client=client, kb=kb, memory=memory,
    chat=ChatService(storage, client, kb, memory),
    agent=MPAgent(client, kb, cfg, memory),
    learner=MPLearner(client, kb, cfg, storage, memory=memory),
    secretariat=SecretariatService(client, cfg),
)
app = QApplication(sys.argv)
win = MainWindow(ctx)
win.resize(1420, 900)
win.show()
page = win.open_page("meeting", refresh=False)
print("COUNCILS", [(page.council.itemText(i), page.council.itemData(i)) for i in range(page.council.count())])
print("RULES", [(page.rule.itemText(i), page.rule.itemData(i)) for i in range(page.rule.count())])
page.motion.setPlainText("是否把项目周期延长两周，以换取更完整的测试？")
page.rounds.setValue(1)
page.start()
print("WORKER", page.worker)
started = time.monotonic()


def tick():
    elapsed = time.monotonic() - started
    print("TICK", round(elapsed, 1), "PHASE", page.phase.text(), "CHARS", len(page.stream.toPlainText()), "RUN", bool(page.worker and page.worker.isRunning()))
    if page.worker and page.worker.isRunning() and elapsed < 300:
        QTimer.singleShot(3000, tick)
        return
    print("DONE", page.result.text().replace("\n", " | ")[:500])
    out = Path(__file__).resolve().parent / "_probe_real.png"
    win.grab().save(str(out))
    print("SHOT", out)
    if page.worker:
        page.worker.wait(3000)
    win.close()
    storage.close()
    shutil.rmtree(root, ignore_errors=True)
    app.quit()


QTimer.singleShot(2000, tick)
app.exec()
