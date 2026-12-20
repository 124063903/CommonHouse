"""议事规则包：简式 / 罗伯特（北美）/ 北京议事规则。

规则决定会议的程序骨架，而不是内容：
    是否需要附议、是否由提案人先作说明、默认辩论轮数、表决通过门槛、平票如何处理。
引擎按 RulePack 的字段推进阶段，UI 按 stage 显示当前议程。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .models import VOTE_CHOICES


@dataclass(frozen=True)
class RulePack:
    key: str
    name: str
    origin: str
    summary: str
    rounds: int = 2
    require_second: bool = False
    second_min: int = 1
    needs_proposal_statement: bool = False
    allow_amendment: bool = True
    vote_threshold: float = 0.5
    tie: str = "否决"  # 平票时：否决 / 通过
    stages: tuple[str, ...] = ("opening", "debate", "voting", "closed")
    stage_hints: dict[str, str] = field(default_factory=dict)

    def threshold_text(self) -> str:
        if abs(self.vote_threshold - 0.5) < 1e-6:
            return "出席议员过半数"
        if abs(self.vote_threshold - 2 / 3) < 1e-6:
            return "出席议员三分之二以上"
        return f"{self.vote_threshold:.0%} 以上"


RULES: dict[str, RulePack] = {
    "simple": RulePack(
        key="simple",
        name="简式议事",
        origin="House of Common 内置",
        summary="开场→自由辩论→表决，适合快速决策与故事模式。",
        rounds=1,
        require_second=False,
        needs_proposal_statement=False,
        allow_amendment=False,
        vote_threshold=0.5,
        stage_hints={
            "opening": "议长宣布动议，直接进入辩论。",
            "debate": "议员依次发言，可互相回应。",
            "voting": "全员表决，过半数通过。",
        },
    ),
    "robert": RulePack(
        key="robert",
        name="罗伯特议事规则",
        origin="北美 · Robert's Rules of Order",
        summary="动议须有人附议方可成立；正反交替辩论；可提修正案；过半数通过，平票否决。",
        rounds=2,
        require_second=True,
        second_min=1,
        needs_proposal_statement=False,
        allow_amendment=True,
        vote_threshold=0.5,
        tie="否决",
        stage_hints={
            "seconding": "动议需要至少一位议员附议，否则不成立。",
            "debate": "附议成立后进入辩论，议员应明确支持或反对并给出理由。",
            "voting": "辩论结束，全员表决；赞成多于反对方可通过，平票视为否决。",
        },
    ),
    "beijing": RulePack(
        key="beijing",
        name="北京议事规则",
        origin="中国 · 地方人大常委会议事规则体例",
        summary="提案人先作说明，再逐项审议；表决按全体过半数，重大事项可提高至三分之二。",
        rounds=2,
        require_second=False,
        needs_proposal_statement=True,
        allow_amendment=True,
        vote_threshold=0.5,
        tie="否决",
        stage_hints={
            "proposal": "由提案人说明动议的背景、依据与主要内容。",
            "debate": "议员围绕必要性、可行性、风险与配套措施发表审议意见。",
            "voting": "审议结束，交付表决；结果由主持人当场宣布。",
        },
    ),
}


def get_rule(key: str | None) -> RulePack:
    return RULES.get(key or "", RULES["robert"])


def rule_options() -> list[tuple[str, str]]:
    return [(r.key, f"{r.name}　{r.summary}") for r in RULES.values()]


def tally(votes: dict[str, dict[str, Any]], rule: RulePack, threshold: float | None = None) -> dict[str, Any]:
    """按规则统计表决结果。"""
    limit = rule.vote_threshold if threshold is None else threshold
    counts = {choice: 0 for choice in VOTE_CHOICES}
    for vote in votes.values():
        choice = vote.get("choice")
        if choice in counts:
            counts[choice] += 1
    yes, no = counts["赞成"], counts["反对"]
    decisive = yes + no
    if decisive == 0:
        return {
            "counts": counts,
            "result": "无有效表决（全部弃权或未投票），动议未通过",
            "passed": False,
            "total": len(votes),
            "ratio": 0.0,
            "threshold": limit,
            "rule": rule.name,
        }
    ratio = yes / decisive
    if abs(ratio - 0.5) < 1e-9 and abs(limit - 0.5) < 1e-9:
        passed = rule.tie == "通过"
        result = f"平票，按{rule.name}视为{'通过' if passed else '否决'}"
    elif ratio + 1e-9 >= limit and yes > no:
        passed = True
        result = f"动议通过（赞成 {yes} / 反对 {no}，达到{rule.threshold_text() if threshold is None else f'{limit:.0%}'}）"
    else:
        passed = False
        result = f"动议被否决（赞成 {yes} / 反对 {no}，未达到{rule.threshold_text() if threshold is None else f'{limit:.0%}'}）"
    return {
        "counts": counts,
        "result": result,
        "passed": passed,
        "total": len(votes),
        "ratio": round(ratio, 4),
        "threshold": limit,
        "rule": rule.name,
    }
