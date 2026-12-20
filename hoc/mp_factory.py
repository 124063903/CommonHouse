"""new_mp：用大模型把一段人物描述变成可用的议员模型。

流程：
    描述 → 结构化 prompt → JSON → 校验/补全 → MP
模型不可用时退回“骨架 + 原描述”的本地模板，保证功能永远有输出，再由用户手改。
"""

from __future__ import annotations

import json
import re
from typing import Any

from .llm import LLMClient, LLMError
from .models import MP, new_id

SYSTEM_PROMPT = """你是议会角色设计师，负责把用户的人物描述变成一名可运行的下议院议员。
要求：
1. 人格必须具体、有矛盾感和行为习惯，不要空泛形容词堆砌。
2. 信条（beliefs）是 3~5 条可判断真假的行动原则；红线（red_lines）是 2~4 条以“反对”开头的底线。
3. 发言风格要描述句式、语气、口头禅、长度习惯。
4. vote_bias 在 0~1 之间：越接近 1 越容易投赞成，越接近 0 越保守。
5. 只输出 JSON，不要 Markdown 代码块，不要解释。"""

USER_TEMPLATE = """请根据下面的描述设计议员：

【用户描述】
{description}

【补充要求】
{extra}

输出 JSON，字段固定：
{{
  "name": "2~6 字中文姓名",
  "role": "身份/职业，一句话",
  "faction": "阵营，2~6 字",
  "domains": ["领域1", "领域2", "领域3"],
  "persona": "120~220 字的人格描述，包含成长背景、决策习惯、盲区",
  "speaking_style": "30~60 字的发言风格",
  "beliefs": ["信条1", "信条2", "信条3"],
  "red_lines": ["反对……", "反对……"],
  "vote_bias": 0.5,
  "suggested_backend": "deepseek 或 ollama，可留空"
}}"""


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = (text or "").strip().strip("`")
    cleaned = re.sub(r"^json\s*", "", cleaned, flags=re.IGNORECASE)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("模型未返回 JSON")
    data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("返回值不是对象")
    return data


def _as_list(value: Any, limit: int, fallback: list[str]) -> list[str]:
    if isinstance(value, str):
        value = re.split(r"[、,，;；]\s*", value)
    if not isinstance(value, list):
        return fallback
    items = [str(v).strip(" -·") for v in value if str(v).strip(" -·")]
    return items[:limit] or fallback


def _clamp_bias(value: Any, default: float = 0.5) -> float:
    try:
        return max(0.0, min(1.0, float(value)))
    except (TypeError, ValueError):
        return default


def _fallback_mp(description: str, cfg: dict[str, Any]) -> MP:
    desc = description.strip()
    short = desc[:18].replace("\n", " ")
    return MP(
        mp_id=new_id(),
        name="新议员",
        role=short or "由描述生成的议员",
        faction="独立",
        domains=["综合判断", "现实约束"],
        persona=(
            f"{desc}\n\n（以上为原始设定。由于模型不可用，这里只搭了骨架："
            "请补充他的成长背景、决策习惯和盲区，越具体越像人。）"
        ),
        speaking_style="陈述清楚，先给结论再给理由，语气克制。",
        beliefs=[
            "决策要看证据和代价，不靠情绪",
            "承诺必须可核验、可退出",
            "长期可持续优先于短期漂亮",
        ],
        red_lines=["反对没有依据的绝对化结论", "反对把风险转嫁给无关的人"],
        llm={"backend": cfg.get("default_backend")},
        vote_bias=0.5,
    )


def generate_mp(
    client: LLMClient,
    description: str,
    cfg: dict[str, Any],
    extra: str = "",
    backend: str | None = None,
) -> tuple[MP, str]:
    """返回 (议员, 原始模型输出)。异常时议员为本地骨架。"""
    description = (description or "").strip()
    if not description:
        raise ValueError("描述不能为空")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": USER_TEMPLATE.format(
                description=description, extra=extra or "无"
            ),
        },
    ]
    override = {"backend": backend} if backend else {}
    override["temperature"] = 0.9
    override["max_tokens"] = 1200
    try:
        raw = client.chat(messages, override)
    except LLMError as exc:
        return _fallback_mp(description, cfg), f"（模型调用失败：{exc}）"

    try:
        data = _extract_json(raw)
    except (ValueError, json.JSONDecodeError):
        return _fallback_mp(description, cfg), raw

    name = str(data.get("name") or "").strip()[:8] or "新议员"
    persona = str(data.get("persona") or "").strip()
    if len(persona) < 40:
        persona = f"{persona}\n\n{description}"[:1200]
    suggested = str(data.get("suggested_backend") or "").strip()
    backend_name = backend or (
        suggested if suggested in cfg.get("backends", {}) else cfg.get("default_backend")
    )
    mp = MP(
        mp_id=new_id(),
        name=name,
        role=str(data.get("role") or "").strip() or "议员",
        faction=str(data.get("faction") or "独立").strip()[:8],
        domains=_as_list(data.get("domains"), 6, ["综合判断"]),
        persona=persona,
        speaking_style=str(data.get("speaking_style") or "").strip()
        or "先给结论，再列理由。",
        beliefs=_as_list(data.get("beliefs"), 6, ["决策要基于证据"]),
        red_lines=_as_list(
            data.get("red_lines"), 5, ["反对没有依据的绝对化结论"]
        ),
        llm={
            "backend": backend_name,
            "temperature": 0.85,
            "max_tokens": 900,
        },
        vote_bias=_clamp_bias(data.get("vote_bias"), 0.5),
    )
    for i, line in enumerate(mp.red_lines):
        if not line.startswith("反对"):
            mp.red_lines[i] = f"反对{line}"
    return mp, raw


def mp_json(mp: MP) -> str:
    return json.dumps(mp.to_dict(), ensure_ascii=False, indent=2)


__all__ = ["generate_mp", "mp_json"]
