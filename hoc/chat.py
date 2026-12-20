"""与单个议员的一对一私聊。

和会议引擎的区别：
    会议  多个议员 + 议长 + 议事规则 + 表决
    私聊  一个议员 + 用户 + 用户档案 + 该议员的记忆 + 知识库

会话本身存在 storage.chats（完整消息），方便继续；
一段私聊结束后再压缩成一条 kind=chat 的记忆，供下次会议/私聊引用。
"""

from __future__ import annotations

from typing import Any, Callable

from . import prompts
from .llm import LLMError
from .models import MP
from .storage import Storage


class ChatService:
    def __init__(self, storage: Storage, client, kb, memory) -> None:
        self.storage = storage
        self.client = client
        self.kb = kb
        self.memory = memory

    # ------------------------------------------------------------ 会话
    def create(self, mp: MP) -> dict[str, Any]:
        return self.storage.create_chat(mp.mp_id, f"与{mp.name}的私聊")

    def load(self, chat_id: str) -> dict[str, Any] | None:
        return self.storage.get_chat(chat_id)

    def list_chats(self, mp_id: str | None = None) -> list[dict[str, Any]]:
        return self.storage.list_chats(mp_id)

    def delete(self, chat_id: str) -> None:
        self.storage.delete_chat(chat_id)

    # ------------------------------------------------------------ 提示词
    def _snippets(self, mp: MP, query: str) -> list[dict[str, Any]]:
        if not query.strip():
            return []
        try:
            return self.kb.search(query, ["global", mp.mp_id], top_k=3)
        except Exception:
            return []

    def system_prompt(self, mp: MP, query: str) -> str:
        memory_block = ""
        try:
            memory_block = self.memory.render_prompt(mp.mp_id, query, k=4)
        except Exception:
            pass
        profile_block = ""
        try:
            profile_block = self.storage.get_profile().render_text(2000)
        except Exception:
            pass
        return prompts.chat_system_prompt(
            mp,
            memory_block=memory_block,
            profile_block=profile_block,
            snippets=self._snippets(mp, query),
        )

    def messages_for_model(self, mp: MP, chat: dict[str, Any], history_limit: int = 18) -> list[dict[str, str]]:
        history = [
            {"role": m.get("role", "user"), "content": m.get("content", "")}
            for m in chat.get("messages", [])
            if m.get("role") in ("user", "assistant") and m.get("content")
        ]
        query = ""
        for msg in reversed(history):
            if msg["role"] == "user":
                query = msg["content"]
                break
        return [{"role": "system", "content": self.system_prompt(mp, query)}] + history[-history_limit:]

    # ------------------------------------------------------------ 发送
    def send(
        self,
        mp: MP,
        chat: dict[str, Any],
        text: str,
        on_token: Callable[[str], None] | None = None,
    ) -> str:
        text = (text or "").strip()
        if not text:
            return ""
        messages = chat.setdefault("messages", [])
        messages.append({"role": "user", "content": text})
        if not chat.get("title") or chat["title"].startswith("与") and chat["title"].endswith("的私聊"):
            chat["title"] = text.replace("\n", " ")[:50]
        payload = self.messages_for_model(mp, chat)
        try:
            if on_token is None:
                reply = self.client.chat(payload, dict(mp.llm))
            else:
                parts: list[str] = []
                for piece in self.client.stream(payload, dict(mp.llm)):
                    parts.append(piece)
                    on_token(piece)
                reply = "".join(parts).strip()
        except LLMError:
            messages.pop()  # 失败不留下半个提问，方便用户改问法
            self.storage.save_chat(chat)
            raise
        except Exception:
            messages.pop()
            self.storage.save_chat(chat)
            raise
        reply = (reply or "").strip() or "（议员沉默了一会儿，没有给出回应）"
        messages.append({"role": "assistant", "content": reply})
        self.storage.save_chat(chat)
        return reply

    # ------------------------------------------------------------ 记忆
    def finish(self, mp: MP, chat: dict[str, Any]) -> dict[str, Any] | None:
        """结束一段私聊时写记忆；没有用户发言就返回 None。

        注意：这里只负责写记忆，不再保存会话（每轮 send 已经落库）。
        """
        try:
            return self.memory.record_chat(mp, chat)
        except Exception:
            return None
