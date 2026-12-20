"""跨会议议员记忆。

存储落盘在 memory/ 目录，人类可读、可编辑：

    memory/
      index.json            索引（每人会议数、更新时间、摘要）
      <mp_id>.json          结构化记忆（程序读写）
      <mp_id>.md            同内容的 Markdown 版本（人看、可手改后重建）

记忆条目来自每场会议：动议、该议员的表决、关键论点、原话摘录。
下次开会时按议题相关度挑选几条注入 system prompt，让他“记得自己以前怎么想”。
"""

from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any

from . import config as cfgmod
from .models import MP

MEMORY_VERSION = 1
CUE_WORDS = ("建议", "主张", "必须", "应该", "反对", "支持", "底线", "条件", "风险", "方案")


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _terms(text: str) -> set[str]:
    text = (text or "").lower()
    words = set(re.findall(r"[a-z0-9_]{2,}", text))
    han = re.findall(r"[\u4e00-\u9fff]", text)
    words |= {han[i] + han[i + 1] for i in range(len(han) - 1)}
    return words


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])|\n+", text or "")
    return [p.strip(" 　-·") for p in parts if p and p.strip(" 　-·")]


def extract_points(speeches: list[str], motion: str, limit: int = 3) -> list[str]:
    """从发言里抽取与动议最相关的论点句（本地规则，不额外花 token）。"""
    motion_terms = _terms(motion)
    scored: list[tuple[float, str]] = []
    for speech in speeches:
        for sent in _sentences(speech):
            if len(sent) < 8:
                continue
            score = len(_terms(sent) & motion_terms) * 1.0
            score += sum(1.5 for cue in CUE_WORDS if cue in sent)
            if score <= 0:
                continue
            scored.append((score, sent[:110]))
    scored.sort(key=lambda x: x[0], reverse=True)
    picked: list[str] = []
    for _score, sent in scored:
        if any(sent[:12] in p for p in picked):
            continue
        picked.append(sent)
        if len(picked) >= limit:
            break
    return picked


class MemoryStore:
    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root or cfgmod.MEMORY_DIR)
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "index.json"

    # ---------------------------------------------------------- 基础读写
    def _json_path(self, mp_id: str) -> Path:
        return self.root / f"{mp_id}.json"

    def _md_path(self, mp_id: str) -> Path:
        return self.root / f"{mp_id}.md"

    def load(self, mp_id: str) -> dict[str, Any]:
        path = self._json_path(mp_id)
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                data.setdefault("entries", [])
                return data
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "version": MEMORY_VERSION,
            "mp_id": mp_id,
            "name": mp_id,
            "updated_at": "",
            "summary": "",
            "entries": [],
        }

    def save(self, data: dict[str, Any]) -> None:
        mp_id = data["mp_id"]
        data["version"] = MEMORY_VERSION
        data["updated_at"] = _now()
        self._json_path(mp_id).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        self._md_path(mp_id).write_text(self.render_markdown(data), encoding="utf-8")
        self._update_index(data)

    def _update_index(self, data: dict[str, Any]) -> None:
        index = self.read_index()
        index["mps"][data["mp_id"]] = {
            "name": data.get("name", data["mp_id"]),
            "entries": len(data.get("entries", [])),
            "updated_at": data.get("updated_at", ""),
            "summary": data.get("summary", ""),
        }
        index["updated_at"] = _now()
        self.index_path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def read_index(self) -> dict[str, Any]:
        if self.index_path.exists():
            try:
                data = json.loads(self.index_path.read_text(encoding="utf-8"))
                data.setdefault("mps", {})
                return data
            except (json.JSONDecodeError, OSError):
                pass
        return {"version": MEMORY_VERSION, "updated_at": "", "mps": {}}

    def list_mps(self) -> list[dict[str, Any]]:
        """扫描目录，返回真实存在的记忆（索引可能过期）。"""
        result = []
        for path in sorted(self.root.glob("*.json")):
            if path.name == "index.json":
                continue
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                continue
            result.append(
                {
                    "mp_id": data.get("mp_id", path.stem),
                    "name": data.get("name", path.stem),
                    "entries": len(data.get("entries", [])),
                    "updated_at": data.get("updated_at", ""),
                    "summary": data.get("summary", ""),
                }
            )
        return result

    # ---------------------------------------------------------- 记录会议
    def record_meeting(
        self,
        mp: MP,
        state: dict[str, Any],
        max_entries: int | None = None,
    ) -> dict[str, Any] | None:
        """一场会议结束后，把该议员的表现写进记忆。"""
        votes = state.get("votes") or {}
        vote = votes.get(mp.mp_id) or {}
        speeches = [
            t.get("text", "")
            for t in state.get("transcript", [])
            if t.get("type") == "speech" and t.get("mp_id") == mp.mp_id
        ]
        if not speeches and not vote:
            return None
        limit = int(
            max_entries
            if max_entries is not None
            else cfgmod.load_config().get("memory", {}).get("max_entries", 60)
        )
        entry = {
            "entry_id": f"mem-{uuid.uuid4().hex[:8]}",
            "meeting_id": state.get("meeting_id", ""),
            "date": state.get("created_at", _now())[:16],
            "mode": state.get("mode", "life"),
            "rule": state.get("rule", "simple"),
            "motion": state.get("motion", ""),
            "vote": vote.get("choice", ""),
            "vote_reason": vote.get("reason", ""),
            "stance": self._stance(vote.get("choice", ""), speeches),
            "points": extract_points(speeches, state.get("motion", "")),
            "quote": (speeches[-1][:160] if speeches else ""),
        }

        data = self.load(mp.mp_id)
        data["mp_id"] = mp.mp_id
        data["name"] = mp.name
        data["entries"].append(entry)
        del data["entries"][:-limit]
        data["summary"] = self._build_summary(data)
        self.save(data)
        return entry

    # ---------------------------------------------------------- 记录私聊
    def record_chat(
        self,
        mp: MP,
        chat: dict[str, Any],
        max_entries: int | None = None,
    ) -> dict[str, Any] | None:
        """一次私聊结束后，把话题、议员给过的要点和原话写进记忆。"""
        messages = chat.get("messages") or []
        user_texts = [m.get("content", "") for m in messages if m.get("role") == "user"]
        replies = [m.get("content", "") for m in messages if m.get("role") == "assistant"]
        if not user_texts:
            return None
        topic = (chat.get("title") or "").strip()
        if not topic or topic == "私下交谈":
            topic = user_texts[0].strip().replace("\n", " ")[:50]
        points = extract_points(replies, topic, limit=2)
        user_points = [
            "用户：" + t.strip().replace("\n", " ")[:90] for t in user_texts[-2:] if t.strip()
        ]
        points = (user_points + points)[:3]
        if not points:
            points = [topic]
        limit = int(
            max_entries
            if max_entries is not None
            else cfgmod.load_config().get("memory", {}).get("max_entries", 60)
        )
        entry = {
            "entry_id": f"mem-{uuid.uuid4().hex[:8]}",
            "kind": "chat",
            "chat_id": chat.get("chat_id", ""),
            "meeting_id": chat.get("chat_id", ""),
            "date": _now()[:16],
            "mode": "chat",
            "rule": "",
            "motion": topic,
            "topic": topic,
            "vote": "",
            "vote_reason": "",
            "stance": "私下交流",
            "points": points,
            "quote": (replies[-1][:160] if replies else ""),
        }
        data = self.load(mp.mp_id)
        data["mp_id"] = mp.mp_id
        data["name"] = mp.name
        data["entries"].append(entry)
        del data["entries"][:-limit]
        data["summary"] = self._build_summary(data)
        self.save(data)
        return entry

    @staticmethod
    def _stance(choice: str, speeches: list[str]) -> str:
        if choice == "赞成":
            return "支持该动议"
        if choice == "反对":
            return "反对该动议"
        if choice == "弃权":
            return "对该动议保留意见"
        text = " ".join(speeches[-2:])
        if "反对" in text and "支持" not in text:
            return "倾向反对"
        if "支持" in text or "赞成" in text:
            return "倾向支持"
        return "参与讨论，未明确表态"

    @staticmethod
    def _build_summary(data: dict[str, Any]) -> str:
        entries = data.get("entries", [])
        if not entries:
            return ""
        meetings = [e for e in entries if e.get("kind") != "chat"]
        chats = [e for e in entries if e.get("kind") == "chat"]
        counts = {"赞成": 0, "反对": 0, "弃权": 0}
        terms: dict[str, int] = {}
        for entry in entries:
            choice = entry.get("vote", "")
            if entry.get("kind") != "chat" and choice in counts:
                counts[choice] += 1
            for term in _terms(entry.get("motion", "")):
                if len(term) >= 2:
                    terms[term] = terms.get(term, 0) + 1
        top_terms = sorted(terms.items(), key=lambda x: x[1], reverse=True)[:6]
        topics = "、".join(term for term, _ in top_terms) or "本领域议题"
        scope = f"共参与 {len(meetings)} 场会议"
        if chats:
            scope += f"、{len(chats)} 次私下交流"
        return (
            f"{scope}：赞成 {counts['赞成']}、"
            f"反对 {counts['反对']}、弃权 {counts['弃权']}。"
            f"持续关注：{topics}。最近一次记录：{entries[-1].get('stance', '')}。"
        )

    # ---------------------------------------------------------- 检索与注入
    def recent(self, mp_id: str, n: int = 3) -> list[dict[str, Any]]:
        return self.load(mp_id).get("entries", [])[-n:]

    def relevant(self, mp_id: str, query: str, k: int = 3) -> list[dict[str, Any]]:
        entries = self.load(mp_id).get("entries", [])
        if not entries:
            return []
        qterms = _terms(query)
        scored = []
        for entry in entries:
            haystack = " ".join(
                [entry.get("motion", ""), entry.get("stance", ""), " ".join(entry.get("points", []))]
            )
            score = len(qterms & _terms(haystack))
            scored.append((score, entry))
        scored.sort(key=lambda x: (x[0], x[1].get("date", "")), reverse=True)
        picked = [entry for score, entry in scored if score > 0][:k]
        if not picked:  # 没有相关议题时，给他最近的两条，保持连续性
            picked = entries[-min(2, len(entries)):]
        return picked

    def render_prompt(self, mp_id: str, query: str, k: int = 3) -> str:
        """生成注入 system prompt 的记忆块。"""
        data = self.load(mp_id)
        entries = self.relevant(mp_id, query, k)
        if not entries or not data.get("name"):
            return ""
        all_entries = data.get("entries", [])
        meeting_count = len([e for e in all_entries if e.get("kind") != "chat"])
        chat_count = len([e for e in all_entries if e.get("kind") == "chat"])
        scope = f"会议 {meeting_count} 场"
        if chat_count:
            scope += f" / 私聊 {chat_count} 次"
        lines = [f"【你的跨会话记忆｜{scope}】"]
        if data.get("summary"):
            lines.append(f"长期倾向：{data['summary']}")
        for entry in entries:
            point = "；".join(entry.get("points", [])[:2]) or entry.get("vote_reason", "")
            if entry.get("kind") == "chat":
                lines.append(
                    f"- {entry.get('date', '')}｜私聊「{entry.get('motion', '')[:40]}」"
                    f"{('｜你谈到的要点：' + point) if point else ''}"
                )
                continue
            lines.append(
                f"- {entry.get('date', '')}｜动议「{entry.get('motion', '')[:40]}」｜"
                f"你{('投了' + entry['vote']) if entry.get('vote') else entry.get('stance', '')}"
                f"{('｜要点：' + point) if point else ''}"
            )
        lines.append("保持立场连续性，但允许基于新证据调整；不要机械复述旧结论。")
        return "\n".join(lines)

    # ---------------------------------------------------------- 维护
    def render_markdown(self, data: dict[str, Any]) -> str:
        lines = [
            f"# {data.get('name', data['mp_id'])} · 议员记忆",
            "",
            f"- 更新时间：{data.get('updated_at', '-')}",
            f"- 记忆条数：{len(data.get('entries', []))}",
            "",
            "## 长期立场摘要",
            "",
            data.get("summary") or "（暂无）",
            "",
            "## 全部记忆",
            "",
        ]
        if not data.get("entries"):
            lines.append("（还没有跨会议记忆）")
        for entry in reversed(data.get("entries", [])):
            is_chat = entry.get("kind") == "chat"
            lines += [
                f"### {entry.get('date', '')} · "
                f"{'私聊 · ' if is_chat else ''}{entry.get('motion', '')[:40]}",
                "",
                f"- 场景：{'私下交谈' if is_chat else entry.get('mode', '')}"
                + ("" if is_chat else f"｜规则：{entry.get('rule', '')}"),
            ]
            if is_chat:
                lines.append(f"- 交流：{entry.get('stance', '私下交流')}")
            else:
                lines += [
                    f"- 表决：{entry.get('vote') or '未投票'}"
                    f"（{entry.get('vote_reason', '') or '-'}）",
                    f"- 立场：{entry.get('stance', '')}",
                ]
            if entry.get("points"):
                lines.append("- 要点：")
                lines += [f"  - {p}" for p in entry["points"]]
            if entry.get("quote"):
                lines.append(f"- 原话：「{entry['quote']}」")
            lines.append("")
        return "\n".join(lines)

    def delete_entry(self, mp_id: str, entry_id: str) -> bool:
        data = self.load(mp_id)
        before = len(data.get("entries", []))
        data["entries"] = [e for e in data.get("entries", []) if e.get("entry_id") != entry_id]
        if len(data["entries"]) == before:
            return False
        data["summary"] = self._build_summary(data)
        self.save(data)
        return True

    def clear(self, mp_id: str) -> None:
        data = self.load(mp_id)
        data["entries"] = []
        data["summary"] = ""
        self.save(data)

    def delete_all(self, mp_id: str) -> None:
        for path in (self._json_path(mp_id), self._md_path(mp_id)):
            if path.exists():
                path.unlink()
        index = self.read_index()
        index.get("mps", {}).pop(mp_id, None)
        self.index_path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def rebuild_index(self) -> int:
        index = {"version": MEMORY_VERSION, "updated_at": _now(), "mps": {}}
        count = 0
        for info in self.list_mps():
            index["mps"][info["mp_id"]] = {
                "name": info["name"],
                "entries": info["entries"],
                "updated_at": info["updated_at"],
                "summary": info["summary"],
            }
            count += 1
        self.index_path.write_text(
            json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return count
