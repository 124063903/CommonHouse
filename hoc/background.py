"""背景本体（Background Ontology）。

用“实体 + 关系 + 铁律”描述一场会议所处的世界，替代一段散文式背景：
    实体   人、组织、地点、物品、制度……，每个实体带若干 键=值 属性
    关系   实体A —谓词→ 实体B，例如“业委会 —委托→ 物业公司”
    铁律   既定事实/硬约束，议员不得与之矛盾，也不能拿来表决推翻

用户只面对表单（名称、类型、属性、关系、铁律），本体细节全部由程序序列化，
再展开成自然语言注入议员与议长的 system prompt。
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import Any

ENTITY_TYPES = ("人物", "组织", "地点", "物品", "制度", "事件", "概念")


def new_bg_id() -> str:
    return f"bg-{uuid.uuid4().hex[:8]}"


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


@dataclass
class Background:
    bg_id: str = field(default_factory=new_bg_id)
    name: str = "未命名背景"
    mode: str = "both"          # both / life / story
    summary: str = ""
    entities: list[dict[str, Any]] = field(default_factory=list)
    relations: list[dict[str, Any]] = field(default_factory=list)
    axioms: list[str] = field(default_factory=list)
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    # ------------------------------------------------------------ 序列化
    def to_dict(self) -> dict[str, Any]:
        return {
            "bg_id": self.bg_id,
            "name": self.name,
            "mode": self.mode,
            "summary": self.summary,
            "entities": self.entities,
            "relations": self.relations,
            "axioms": self.axioms,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "Background":
        data = dict(data or {})
        return cls(
            bg_id=str(data.get("bg_id") or new_bg_id()),
            name=str(data.get("name") or "未命名背景"),
            mode=str(data.get("mode") or "both"),
            summary=str(data.get("summary") or ""),
            entities=[dict(e) for e in (data.get("entities") or []) if isinstance(e, dict)],
            relations=[dict(r) for r in (data.get("relations") or []) if isinstance(r, dict)],
            axioms=[str(a) for a in (data.get("axioms") or []) if str(a).strip()],
            created_at=str(data.get("created_at") or _now()),
            updated_at=str(data.get("updated_at") or _now()),
        )

    # ------------------------------------------------------------ 编辑
    def add_entity(
        self,
        name: str,
        etype: str = "概念",
        attrs: dict[str, str] | None = None,
        note: str = "",
    ) -> None:
        self.entities.append(
            {
                "name": name.strip(),
                "type": etype if etype in ENTITY_TYPES else "概念",
                "attrs": [{"k": str(k), "v": str(v)} for k, v in (attrs or {}).items()],
                "note": note.strip(),
            }
        )
        self.touch()

    def entity_names(self) -> list[str]:
        return [e.get("name", "") for e in self.entities if e.get("name")]

    def add_relation(self, src: str, predicate: str, dst: str, note: str = "") -> None:
        self.relations.append(
            {"src": src.strip(), "predicate": predicate.strip(), "dst": dst.strip(), "note": note.strip()}
        )
        self.touch()

    def add_axiom(self, text: str) -> None:
        text = text.strip()
        if text:
            self.axioms.append(text)
            self.touch()

    def touch(self) -> None:
        self.updated_at = _now()

    # ------------------------------------------------------------ 展开
    def render_text(self, max_chars: int = 1800) -> str:
        """把本体展开成给模型看的自然语言（幂等、可缓存）。"""
        if not (self.summary or self.entities or self.relations or self.axioms):
            return ""
        lines = [f"【会议背景：{self.name}】"]
        if self.summary:
            lines.append(self.summary.strip())
        if self.axioms:
            lines.append("既定事实与铁律（不得辩论推翻，发言不得与之矛盾）：")
            for i, axiom in enumerate(self.axioms, 1):
                lines.append(f"{i}. {axiom}")
        if self.entities:
            lines.append("实体：")
            for entity in self.entities:
                attrs = "；".join(
                    f"{a.get('k')}={a.get('v')}" for a in entity.get("attrs", []) if a.get("k")
                )
                note = entity.get("note") or ""
                tail = "；".join(x for x in (attrs, note) if x)
                lines.append(
                    f"- {entity.get('name')}（{entity.get('type', '概念')}）"
                    + (f"：{tail}" if tail else "")
                )
        if self.relations:
            lines.append("关系：")
            for relation in self.relations:
                note = relation.get("note") or ""
                lines.append(
                    f"- {relation.get('src')} —{relation.get('predicate')}→ {relation.get('dst')}"
                    + (f"（{note}）" if note else "")
                )
        text = "\n".join(lines).strip()
        return text[:max_chars]

    def detail_markdown(self) -> str:
        mode_label = {"both": "通用", "life": "生活模式", "story": "故事模式"}.get(self.mode, self.mode)
        parts = [
            f"**{self.name}**　`{self.bg_id}`　适用：{mode_label}",
            "",
            self.summary or "（暂无概述）",
            "",
            f"**实体**（{len(self.entities)}）",
        ]
        if self.entities:
            for entity in self.entities:
                attrs = "；".join(
                    f"{a.get('k')}={a.get('v')}" for a in entity.get("attrs", []) if a.get("k")
                )
                parts.append(
                    f"- `{entity.get('type', '概念')}` **{entity.get('name')}**"
                    + (f"：{attrs}" if attrs else "")
                    + (f"（{entity.get('note')}）" if entity.get("note") else "")
                )
        else:
            parts.append("- （空）")
        parts += ["", f"**关系**（{len(self.relations)}）"]
        if self.relations:
            for relation in self.relations:
                parts.append(
                    f"- {relation.get('src')} —{relation.get('predicate')}→ {relation.get('dst')}"
                    + (f"（{relation.get('note')}）" if relation.get("note") else "")
                )
        else:
            parts.append("- （空）")
        parts += ["", f"**铁律**（{len(self.axioms)}）"]
        parts += [f"{i}. {a}" for i, a in enumerate(self.axioms, 1)] or ["- （空）"]
        return "\n".join(parts)

    def stats(self) -> str:
        return f"{len(self.entities)} 实体 / {len(self.relations)} 关系 / {len(self.axioms)} 铁律"
