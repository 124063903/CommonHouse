"""临时验收：手动会议 → 中断 → 恢复 → 完成；会中插话/发言/修正。"""
from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from PySide6.QtCore import QCoreApplication, QTimer

from hoc import config as cfgmod
from hoc.chat import ChatService
from hoc.gui.workers import MeetingResumeWorker, MeetingWorker
from hoc.knowledge import KnowledgeBase
from hoc.memory import MemoryStore
from hoc.models import MP, new_id
from hoc.secretariat import SecretariatService
from hoc.storage import Storage
from selftest import FakeClient

app = QCoreApplication(sys.argv)
root = Path(tempfile.mkdtemp(prefix="hoc_worker_"))
storage = Storage(root / "house.db")
cfg = cfgmod.load_config()
kb = KnowledgeBase(storage, cfg)
memory = MemoryStore(root / "memory")
client = FakeClient()
secret = SecretariatService(client, cfg)
mps = []
for name in ("甲", "乙", "丙"):
    mp = MP(mp_id=new_id("mp"), name=name, role="议员", faction="独立",
            domains=["测试"], persona="只依据证据。", speaking_style="简短。",
            beliefs=["证据优先"], red_lines=["不编造"])
    storage.save_mp(mp)
    mps.append(mp)
storage.save_council("测试阵容", [m.mp_id for m in mps])

result = {"paused": None, "done": None}
worker = MeetingWorker(
    storage, client, kb, cfg, mps, memory,
    motion="是否把测试周期延长两周？", mode="life", council="测试阵容",
    rule="simple", rounds=2, auto_advance=False, parent=None,
    secretariat=secret,
)

worker.awaiting.connect(lambda mp: (print("AWAIT", mp.name), worker.push("interject", "先等等，补充一个口径。"), worker.push("speech", "我本人支持延期。"), worker.push("pause")))
worker.note.connect(lambda kind, text: print("NOTE", kind, text))
worker.paused.connect(lambda state: (print("PAUSED", len(state.get("transcript", []))), result.update(paused=state), app.quit()))
worker.done.connect(lambda s, t, m: (print("FIRST DONE", s.get("phase")), result.update(done=(s, t, m)), app.quit()))
worker.failed.connect(lambda e: (print("FAIL", e), app.quit()))
worker.start()
QTimer.singleShot(30000, app.quit)
app.exec()
worker.wait(2000)

paused = result["paused"]
assert paused, "没有暂停"
row = storage.get_meeting(paused["meeting_id"])
print("ROW", row["status"], row.get("meeting_id"))
resume = MeetingResumeWorker(
    storage, client, kb, cfg, mps, memory,
    motion=paused["motion"], mode=paused["mode"], council="测试阵容",
    rule="simple", rounds=2, auto_advance=True, resume_row=row, parent=None,
    secretariat=secret,
)
final = {}
resume.done.connect(lambda s, t, m: (print("RESUME DONE", s.get("phase"), t.get("result"), len(m)), final.update(done=(s, t, m)), app.quit()))
resume.note.connect(lambda kind, text: print("RESUME NOTE", kind, text))
resume.failed.connect(lambda e: (print("RESUME FAIL", e), app.quit()))
resume.start()
QTimer.singleShot(60000, app.quit)
app.exec()
resume.wait(2000)
assert final.get("done"), "恢复没有完成"
print("OK", final["done"][0].get("meeting_id"), final["done"][1].get("result"))
storage.close()
shutil.rmtree(root, ignore_errors=True)
