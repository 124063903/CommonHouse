"""GUI 的共享上下文：只装配服务，不关心控件。

和终端版 App 平行存在，复用同一套 Storage / LLM / 知识库 / 会议引擎，
所以两套界面看到的是同一份议员、会议和记忆。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .. import config as cfgmod
from ..chat import ChatService
from ..knowledge import KnowledgeBase
from ..learning import MPLearner
from ..llm import LLMClient
from ..memory import MemoryStore
from ..secretariat import SecretariatService
from ..seed import seed_default_knowledge
from ..skills import MPAgent
from ..storage import Storage
from ..version import APP_VERSION, ensure_version


@dataclass
class GuiContext:
    version: str
    cfg: dict[str, Any]
    storage: Storage
    client: LLMClient
    kb: KnowledgeBase
    memory: MemoryStore
    chat: ChatService
    agent: MPAgent
    learner: MPLearner
    secretariat: SecretariatService

    @classmethod
    def build(cls) -> "GuiContext":
        version, _archive = ensure_version()
        cfg = cfgmod.load_config()
        storage = Storage(cfgmod.resolve_db_path(cfg))
        client = LLMClient(cfg)
        kb = KnowledgeBase(storage, cfg)
        memory = MemoryStore()
        chat = ChatService(storage, client, kb, memory)
        agent = MPAgent(client, kb, cfg, memory)
        learner = MPLearner(client, kb, cfg, storage, memory=memory)
        secretariat = SecretariatService(client, cfg)
        seed_default_knowledge(kb, storage, cfg)
        return cls(
            version=version or APP_VERSION,
            cfg=cfg,
            storage=storage,
            client=client,
            kb=kb,
            memory=memory,
            chat=chat,
            agent=agent,
            learner=learner,
            secretariat=secretariat,
        )

    # ------------------------------------------------------------ 状态
    def backend_label(self) -> str:
        backend = cfgmod.get_backend(self.cfg, self.cfg.get("default_backend"))
        return f"{backend.get('name', '-')} / {backend.get('model', '-')}"

    def key_ok(self) -> bool:
        backend = cfgmod.get_backend(self.cfg, self.cfg.get("default_backend"))
        return bool(cfgmod.resolve_api_key(backend)) or backend.get("type") == "ollama"

    def needs_onboarding(self) -> bool:
        if self.cfg.get("ui", {}).get("onboarding_done"):
            return False
        backend = cfgmod.get_backend(self.cfg, self.cfg.get("default_backend"))
        return backend.get("type") != "ollama" and not cfgmod.resolve_api_key(backend)

    def stats(self) -> dict[str, Any]:
        meetings = self.storage.list_meetings()
        return {
            "mps": len(self.storage.list_mps()),
            "councils": len(self.storage.list_councils()),
            "docs": len(self.storage.list_documents()),
            "chunks": self.storage.count_chunks(),
            "meetings": len(meetings),
            "paused": sum(1 for m in meetings if m.get("status") == "paused"),
            "outputs": len(MPAgent.list_outputs(self.cfg)),
            "memory": sum(item.get("entries", 0) for item in self.memory.list_mps()),
            "backgrounds": len(self.storage.list_backgrounds()),
        }

    def close(self) -> None:
        try:
            self.storage.close()
        except Exception:
            pass
