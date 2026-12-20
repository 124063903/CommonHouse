"""临时验收：逐页 + 子窗口 + 会议手动模式 + 调研/生成议员。"""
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
from hoc.gui.pages.council import CouncilManagerDialog, SmartMPDialog
from hoc.gui.pages.knowledge import ResearchDialog
from hoc.knowledge import KnowledgeBase
from hoc.learning import MPLearner
from hoc.memory import MemoryStore
from hoc.models import MP, new_id
from hoc.secretariat import SecretariatService
from hoc.skills import MPAgent
from hoc.storage import Storage
from selftest import FakeClient

root = Path(tempfile.mkdtemp(prefix="hoc_accept_"))
storage = Storage(root / "house.db")
cfg = cfgmod.load_config()
kb = KnowledgeBase(storage, cfg)
memory = MemoryStore(root / "memory")
client = FakeClient()
ctx = GuiContext(
    version="accept", cfg=cfg, storage=storage, client=client, kb=kb, memory=memory,
    chat=ChatService(storage, client, kb, memory),
    agent=MPAgent(client, kb, cfg, memory),
    learner=MPLearner(client, kb, cfg, storage, memory=memory),
    secretariat=SecretariatService(client, cfg),
)
for name, role, faction in (
    ("陈慎言", "保守会计师", "保守派"),
    ("林启", "改革工程师", "改革派"),
    ("周明远", "循证医生", "中立专业派"),
):
    storage.save_mp(
        MP(mp_id=new_id("mp"), name=name, role=role, faction=faction,
           domains=["财政", "项目"], persona=f"我是{name}，只依据证据发言。",
           speaking_style="克制，先给结论。", beliefs=["证据优先"], red_lines=["不编造数据"])
    )
storage.save_council("默认议会", [m.mp_id for m in storage.list_mps()])

app = QApplication(sys.argv)
win = MainWindow(ctx)
win.resize(1420, 900)
win.show()
out = Path(__file__).resolve().parent / "_accept"
out.mkdir(exist_ok=True)

# 1) 每页截图
pages = ["dashboard", "council", "context", "meeting", "knowledge", "chat", "agent", "history", "secretariat", "settings"]
idx = {"i": 0}


def next_page():
    if idx["i"] >= len(pages):
        dialogs()
        return
    key = pages[idx["i"]]
    win.open_page(key)
    app.processEvents()
    QTimer.singleShot(350, lambda k=key: grab_page(k))


def grab_page(key):
    win.grab().save(str(out / f"page_{key}.png"))
    print("PAGE", key, "OK")
    idx["i"] += 1
    QTimer.singleShot(100, next_page)


# 2) 子窗口
def dialogs():
    council = CouncilManagerDialog(ctx, win)
    council.show()
    smart = SmartMPDialog(ctx, win)
    smart.show()
    research = ResearchDialog(ctx, win)
    research.show()
    QTimer.singleShot(500, lambda: grab_dialogs(council, smart, research))


def grab_dialogs(council, smart, research):
    council.grab().save(str(out / "council_manager.png"))
    smart.grab().save(str(out / "smart_mp.png"))
    research.grab().save(str(out / "research.png"))
    print("DIALOGS OK")
    council.reject()
    smart.reject()
    research.reject()
    # 3) 会议 + 手动暂停
    page = win.open_page("meeting", refresh=False)
    page.motion.setPlainText("是否将项目周期延长两周？")
    page.manual.setChecked(True)
    page.start()
    QTimer.singleShot(2500, lambda: meeting_pause(page))


def meeting_pause(page):
    page.worker.push("pause")
    QTimer.singleShot(1800, lambda: grab_meeting(page))


def grab_meeting(page):
    win.grab().save(str(out / "meeting_paused.png"))
    print("MEETING PHASE", page.phase.text(), "PAUSED", page.pause_btn.isEnabled())
    print("PAUSED COUNT", len(ctx.storage.list_meetings(status="paused")))
    page.worker.wait(2000)
    win.close()
    storage.close()
    shutil.rmtree(root, ignore_errors=True)
    app.quit()


QTimer.singleShot(400, next_page)
app.exec()
