"""用户档案（User Profile）：把“关于我”的长期信息编进议员可读的背景。

它不是一段散文，而是：
    概述   一段话说明我是谁、当前阶段
    事实   键=值：称呼、城市、职业、家庭、项目、目标、偏好、忌讳……
    铁律   用户明确设定的边界，议员不得建议我违背

程序把档案展开成自然语言，自动追加到每场会议、每次私聊的 system prompt；
既可以在终端表单里手改，也可以让模型从记忆、历史会议、私聊记录中整理建议。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any

PROFILE_VERSION = 1


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class UserProfile:
    profile_id: str = "me"
    name: str = "我的档案"
    summary: str = ""
    facts: list[dict[str, str]] = field(default_factory=list)
    axioms: list[str] = field(default_factory=list)
    updated_at: str = field(default_factory=_now)

    # ------------------------------------------------------------ 序列化
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": PROFILE_VERSION,
            "profile_id": self.profile_id,
            "name": self.name,
            "summary": self.summary,
            "facts": self.facts,
            "axioms": self.axioms,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "UserProfile":
        data = dict(data or {})
        facts = []
        for item in data.get("facts") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("key") or "").strip()
            value = str(item.get("value") or "").strip()
            if key and value:
                facts.append(
                    {"key": key, "value": value, "note": str(item.get("note") or "").strip()}
                )
        return cls(
            profile_id=str(data.get("profile_id") or "me"),
            name=str(data.get("name") or "我的档案"),
            summary=str(data.get("summary") or ""),
            facts=facts,
            axioms=[str(a).strip() for a in (data.get("axioms") or []) if str(a).strip()],
            updated_at=str(data.get("updated_at") or _now()),
        )

    # ------------------------------------------------------------ 编辑
    def touch(self) -> None:
        self.updated_at = _now()

    def set_summary(self, text: str) -> None:
        self.summary = (text or "").strip()
        self.touch()

    def set_fact(self, key: str, value: str, note: str = "") -> None:
        key, value = (key or "").strip(), (value or "").strip()
        if not key or not value:
            return
        for fact in self.facts:
            if fact.get("key") == key:
                fact["value"] = value
                if note:
                    fact["note"] = note.strip()
                self.touch()
                return
        self.facts.append({"key": key, "value": value, "note": (note or "").strip()})
        self.touch()

    def remove_fact(self, key: str) -> bool:
        before = len(self.facts)
        self.facts = [f for f in self.facts if f.get("key") != key]
        if len(self.facts) != before:
            self.touch()
            return True
        return False

    def add_axiom(self, text: str) -> None:
        text = (text or "").strip()
        if text and text not in self.axioms:
            self.axioms.append(text)
            self.touch()

    def remove_axiom(self, index: int) -> bool:
        if 0 <= index < len(self.axioms):
            self.axioms.pop(index)
            self.touch()
            return True
        return False

    def clear(self) -> None:
        self.summary = ""
        self.facts = []
        self.axioms = []
        self.touch()

    def merge(self, other: "UserProfile", overwrite_summary: bool = True) -> None:
        """把另一份档案合并进来：事实按 key 覆盖，铁律去重追加。"""
        if overwrite_summary and other.summary.strip():
            self.summary = other.summary.strip()
        for fact in other.facts:
            self.set_fact(fact.get("key", ""), fact.get("value", ""), fact.get("note", ""))
        for axiom in other.axioms:
            self.add_axiom(axiom)
        self.touch()

    # ------------------------------------------------------------ 展开
    def render_text(self, max_chars: int = 2400) -> str:
        """给模型读的自然语言；没有内容时返回空串。"""
        if not (self.summary or self.facts or self.axioms):
            return ""
        lines = ["【用户档案｜长期有效】"]
        if self.summary:
            lines.append(self.summary.strip())
        if self.facts:
            lines.append("关于用户的事实（相关时自然引用，不要逐条复述，不要编造未列出的事实）：")
            for fact in self.facts:
                note = fact.get("note") or ""
                lines.append(
                    f"- {fact['key']}：{fact['value']}" + (f"（{note}）" if note else "")
                )
        if self.axioms:
            lines.append("用户设定的边界（不得建议用户违背）：")
            for i, axiom in enumerate(self.axioms, 1):
                lines.append(f"{i}. {axiom}")
        lines.append("以上是用户本人提供/确认的信息；不确定时先问，不要替用户编造经历。")
        return "\n".join(lines).strip()[:max_chars]

    def detail_markdown(self) -> str:
        parts = [
            f"**{self.name}**　更新：{self.updated_at}",
            "",
            self.summary or "（还没有概述，建议先写一段“我是谁、当前在做什么”）",
            "",
            f"**事实**（{len(self.facts)}）",
        ]
        if self.facts:
            for fact in self.facts:
                note = f"（{fact['note']}）" if fact.get("note") else ""
                parts.append(f"- **{fact['key']}**：{fact['value']}{note}")
        else:
            parts.append("- （空）")
        parts += ["", f"**边界/铁律**（{len(self.axioms)}）"]
        parts += [f"{i}. {a}" for i, a in enumerate(self.axioms, 1)] or ["- （空）"]
        return "\n".join(parts)

    def stats(self) -> str:
        return f"{len(self.facts)} 条事实 / {len(self.axioms)} 条边界"


# ---------------------------------------------------------------- 自动整理
def build_corpus(memory, storage, max_chars: int = 14000) -> str:
    """把记忆、会议、私聊里可能涉及用户的信息收拢成一段材料。"""
    blocks: list[str] = []

    try:
        for info in memory.list_mps():
            data = memory.load(info["mp_id"])
            entries = data.get("entries", [])[-10:]
            if not entries:
                continue
            lines = [f"## 议员 {data.get('name', info['mp_id'])} 的记忆"]
            for entry in entries:
                kind = "私聊" if entry.get("kind") == "chat" else "会议"
                lines.append(
                    f"- {entry.get('date', '')}｜{kind}｜{entry.get('motion', '')[:50]}｜"
                    f"{entry.get('stance', '')}｜{'；'.join(entry.get('points', [])[:2])}"
                )
            blocks.append("\n".join(lines))
    except Exception:
        pass

    try:
        for row in storage.list_meetings()[:10]:
            full = storage.get_meeting(row["meeting_id"])
            if not full:
                continue
            state = full.get("state_obj") or {}
            lines = [f"## 会议：{full.get('title') or state.get('motion', '')}"]
            if state.get("motion"):
                lines.append(f"动议：{state['motion']}")
            notes = state.get("user_notes") or []
            if notes:
                lines.append("用户补充：" + "；".join(str(n) for n in notes[-6:]))
            user_speeches = [
                t.get("text", "")
                for t in state.get("transcript", [])
                if t.get("type") in ("user_speech", "proposal")
            ]
            if user_speeches:
                lines.append("用户发言：" + " / ".join(s[:300] for s in user_speeches[-4:]))
            minutes = (full.get("minutes") or "").strip()
            if minutes:
                lines.append("纪要：" + minutes[:1200].replace("\n", " "))
            blocks.append("\n".join(lines))
    except Exception:
        pass

    try:
        for summary in storage.list_chats()[:10]:
            chat = storage.get_chat(summary["chat_id"])
            if not chat:
                continue
            users = [m.get("content", "") for m in chat.get("messages", []) if m.get("role") == "user"]
            if not users:
                continue
            blocks.append(
                f"## 私聊：{chat.get('title', '')}\n"
                + "\n".join(f"- 用户：{text[:300]}" for text in users[-6:])
            )
    except Exception:
        pass

    text = "\n\n".join(blocks).strip()
    return text[:max_chars]


def _json_block(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip().strip("`")
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        return {}
    try:
        data = json.loads(cleaned[start : end + 1])
        return data if isinstance(data, dict) else {}
    except json.JSONDecodeError:
        return {}


def propose_profile(
    client,
    memory,
    storage,
    existing: UserProfile | None = None,
) -> UserProfile:
    """让模型从已有材料中整理一份档案建议；调用方预览后再合并。"""
    corpus = build_corpus(memory, storage)
    if not corpus.strip():
        raise ValueError("还没有足够材料：先开几场会、和议员聊几次，或直接手填档案")
    current = (existing or UserProfile()).render_text(1200)
    prompt = (
        "你在维护一份“用户档案”，供议员在会议和私下聊天中理解用户本人。\n"
        "只提取关于用户本人的稳定信息：身份、所在地、家庭、职业/项目、长期目标、"
        "资源约束、偏好、忌讳、明确设定的边界。\n"
        "不要提取议员的观点、会议程序、一次性情绪或猜测；没有依据的不要写。\n"
        "如果新材料与已有档案冲突，以新材料为准，并在 note 里写“更新”。\n\n"
        f"【已有档案】\n{current or '（空）'}\n\n"
        f"【材料】\n{corpus}\n\n"
        "输出 JSON：\n"
        '{"summary":"一段话概述用户是谁、当前阶段",'
        '"facts":[{"key":"称呼","value":"...","note":"来源/说明"}],'
        '"axioms":["用户明确设定的边界"]}\n'
        "facts 用短键名（称呼/城市/职业/家庭/项目/目标/偏好/忌讳等），"
        "同一 key 只保留一条；axioms 最多 6 条。只输出 JSON。"
    )
    raw = client.chat(
        [
            {"role": "system", "content": "你是严谨的个人档案整理员，只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
        {"temperature": 0.2, "max_tokens": 1800},
    )
    data = _json_block(raw)
    profile = UserProfile(
        summary=str(data.get("summary") or "").strip(),
        facts=[],
        axioms=[],
    )
    for item in data.get("facts") or []:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key") or "").strip()
        value = str(item.get("value") or "").strip()
        if key and value:
            profile.set_fact(key, value, str(item.get("note") or ""))
    for axiom in data.get("axioms") or []:
        profile.add_axiom(str(axiom))
    if not (profile.summary or profile.facts or profile.axioms):
        raise ValueError("模型没有整理出有效档案，请稍后重试或手动填写")
    profile.touch()
    return profile
