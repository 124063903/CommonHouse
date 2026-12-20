"""议员自学习：用 ReAct 调研 → 写入私有知识库 → 更新人格档案。

流程与 researcher.py 一致：
拆解问题 → 搜索/抓页 → 观察素材 → 归纳 → 复核来源。
学习结束后：
1. 把调研简报和原始页面写入该议员的私有知识库（scope=mp_id）；
2. 让模型从调研结果里提炼“可复用的学习笔记”，只保留有来源的结论；
3. 把笔记写回 MP.learning_notes 与 personas/<编号>.md，下一次会议/私聊自动注入。
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from . import config as cfgmod
from . import persona
from .knowledge import KnowledgeBase
from .llm import LLMClient
from .models import MP
from .research import ResearchAgent, ResearchResult, import_result


@dataclass
class LearningResult:
    mp_id: str
    mp_name: str
    topic: str
    summary: str = ""
    notes: list[str] = field(default_factory=list)
    docs: int = 0
    chunks: int = 0
    sources: list[dict[str, str]] = field(default_factory=list)
    persona_path: str = ""
    research: ResearchResult | None = None
    error: str = ""


def _sentences(text: str, limit: int = 3) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;])\s*|\n+", text or "")
    result = []
    for part in parts:
        part = part.strip(" 　-·#")
        if len(part) >= 12 and part not in result:
            result.append(part[:180])
        if len(result) >= limit:
            break
    return result


def _parse_notes(raw: str) -> list[str]:
    match = re.search(r"\{.*\}", raw or "", re.S)
    if not match:
        return []
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    notes = []
    for item in data.get("notes") or []:
        text = str(item).strip().strip("-· ")
        if len(text) >= 8 and text not in notes:
            notes.append(text[:220])
    return notes


class MPLearner:
    def __init__(
        self,
        client: LLMClient,
        kb: KnowledgeBase | None,
        cfg: dict[str, Any],
        storage,
        memory=None,
    ) -> None:
        self.client = client
        self.kb = kb
        self.cfg = cfg
        self.storage = storage
        self.memory = memory

    def _distill(
        self,
        mp: MP,
        topic: str,
        research: ResearchResult,
        on_step: Callable[[str, str], None] | None = None,
    ) -> list[str]:
        source_lines = [
            f"[{i}] {page.title or page.url}｜{page.url}"
            for i, page in enumerate(research.pages[:10], 1)
        ]
        prompt = "\n".join(
            [
                f"你是议员「{mp.name}」的学习助手。下面是关于「{topic}」的调研简报与来源。",
                "请提炼 3~6 条“以后在议会/私聊里能直接使用的学习笔记”。",
                "规则：",
                "1. 每条必须能对应到简报或来源，不能编造数据；",
                "2. 写成可复用的判断或事实，不要写“我学到了”；",
                "3. 区分事实、条件与仍待核实；",
                "4. 不要改写议员的信条，也不要新增没有依据的立场。",
                "",
                "【调研简报】",
                research.summary[:5000] or "（无简报）",
                "",
                "【来源】",
                "\n".join(source_lines) or "（无）",
                "",
                '只输出 JSON：{"notes": ["...", "..."]}',
            ]
        )
        try:
            options = dict(mp.llm)
            options.update({"temperature": 0.2, "max_tokens": 900})
            raw = self.client.chat(
                [
                    {"role": "system", "content": "你只输出 JSON，不要解释。"},
                    {"role": "user", "content": prompt},
                ],
                options,
            )
            notes = _parse_notes(raw)
            if notes:
                if on_step:
                    on_step("think", f"已提炼 {len(notes)} 条学习笔记")
                return notes
        except Exception as exc:
            if on_step:
                on_step("error", f"模型提炼失败，改用简报摘要：{exc}")
        fallback = _sentences(research.summary, 3)
        return fallback or [f"围绕「{topic}」完成一次资料核查，结论仍需在具体议题中验证。"]

    def learn(
        self,
        mp: MP,
        topic: str,
        on_step: Callable[[str, str], None] | None = None,
        researcher: Any = None,
    ) -> LearningResult:
        topic = (topic or "").strip()
        if not topic:
            return LearningResult(mp.mp_id, mp.name, topic, error="学习主题不能为空")
        if on_step:
            on_step("think", f"{mp.name} 开始学习：{topic}")
        agent = researcher or ResearchAgent(
            self.client, self.cfg, on_step=on_step, llm_override=mp.llm
        )
        research: ResearchResult = agent.run(topic)
        result = LearningResult(
            mp_id=mp.mp_id,
            mp_name=mp.name,
            topic=topic,
            summary=research.summary,
            research=research,
        )
        if research.error and not research.summary and not research.pages:
            result.error = research.error
            return result

        sources = [
            {"title": page.title or page.url, "url": page.url}
            for page in research.pages[:12]
        ]
        sources += [
            {"title": hit.title or hit.url, "url": hit.url}
            for hit in research.hits[:8]
            if hit.url not in {s["url"] for s in sources}
        ]
        result.sources = sources

        if self.kb is not None and (self.cfg.get("skills", {}).get("learning", {}) or {}).get(
            "import_kb", True
        ):
            try:
                stats = import_result(
                    self.kb,
                    research,
                    scope=mp.mp_id,
                    tags=["自学习", "调研"],
                )
                result.docs = int(stats.get("docs", 0))
                result.chunks = int(stats.get("chunks", 0))
                if on_step:
                    on_step(
                        "observe",
                        f"已写入私有知识库：{result.docs} 篇 / {result.chunks} 个分块",
                    )
            except Exception as exc:
                result.error = f"知识库写入失败：{exc}"
                if on_step:
                    on_step("error", result.error)

        notes = self._distill(mp, topic, research, on_step)
        max_notes = int(
            (self.cfg.get("skills", {}).get("learning", {}) or {}).get("max_notes", 12)
        )
        old_notes = list(mp.learning_notes)
        for note in notes:
            if note not in old_notes:
                old_notes.append(note)
        mp.learning_notes = old_notes[-max_notes:]
        mp.last_learned_at = time.strftime("%Y-%m-%d %H:%M:%S")
        try:
            self.storage.save_mp(mp)
        except Exception as exc:
            result.error = (result.error + f"；人格写回失败：{exc}").strip("；")
        try:
            path = persona.write_persona(mp, mp.learning_notes, sources)
            result.persona_path = str(path)
        except Exception as exc:
            result.error = (result.error + f"；人格文件写入失败：{exc}").strip("；")
        result.notes = notes
        if on_step:
            on_step("observe", f"人格档案已更新：{result.persona_path or '未落盘'}")
        return result
