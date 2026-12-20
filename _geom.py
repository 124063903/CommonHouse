"""打印会议页关键控件几何，定位底部裁切。"""
import sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
from PySide6.QtWidgets import QApplication
from hoc import config as c
from hoc.chat import ChatService
from hoc.gui.context import GuiContext
from hoc.gui.main_window import MainWindow
from hoc.knowledge import KnowledgeBase
from hoc.learning import MPLearner
from hoc.memory import MemoryStore
from hoc.models import MP, new_id
from hoc.secretariat import SecretariatService
from hoc.skills import MPAgent
from hoc.storage import Storage
from selftest import FakeClient

app = QApplication(sys.argv)
root = Path(tempfile.mkdtemp())
s = Storage(root / "h.db"); cfg = c.load_config(); kb = KnowledgeBase(s, cfg); mem = MemoryStore(root / "mem")
for n in ("甲", "乙", "丙"):
    s.save_mp(MP(mp_id=new_id("mp"), name=n, role="r", faction="f", domains=["d"], persona="p", speaking_style="s", beliefs=["b"], red_lines=["r"]))
s.save_council("默认议事", [m.mp_id for m in s.list_mps()])
ctx = GuiContext(version="x", cfg=cfg, storage=s, client=FakeClient(), kb=kb, memory=mem,
                 chat=ChatService(s, FakeClient(), kb, mem), agent=MPAgent(FakeClient(), kb, cfg, mem),
                 learner=MPLearner(FakeClient(), kb, cfg, s, memory=mem), secretariat=SecretariatService(FakeClient(), cfg))
win = MainWindow(ctx); win.resize(1420, 900); win.show()
page = win.open_page("meeting", refresh=False)
app.processEvents()
print("page", page.size().height(), page.body.geometry())
print("header", page.body.itemAt(0).widget().geometry())
print("split", page.body.itemAt(1).widget().geometry(), page.body.itemAt(1).widget().minimumSizeHint().height())
sp = page.body.itemAt(1).widget()
for i in range(sp.count()):
    w = sp.widget(i)
    print(" child", i, w.__class__.__name__, w.geometry(), "min", w.minimumSizeHint().height(), "minH", w.minimumHeight(), "maxH", w.maximumHeight())
right = sp.widget(1)
for i in range(right.layout().count()):
    it = right.layout().itemAt(i)
    w = it.widget()
    if w:
        print("   right", i, w.__class__.__name__, w.geometry(), "min", w.minimumSizeHint().height(), "maxH", w.maximumHeight())
win.close()
