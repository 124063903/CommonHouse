"""Prompt 组装层。

所有给模型的文本都在这里拼，方便调参和审计；
引擎只负责把上下文喂进来，不自己拼字符串。

v2 新增：议事规则、跨会议记忆、提案说明、附议、阶段提示。
"""

from __future__ import annotations

from typing import Any, Iterable

from .models import MP
from .rules import RulePack

MODE_LABELS = {
    "life": "生活模式",
    "story": "故事模式",
    "chat": "私下交谈",
}

MODE_DESCRIPTIONS = {
    "life": "现实事务议题：备考、资金、计划取舍等真实生活中的决策，议员应给出可执行、可核验的现实建议。",
    "story": "架空虚构剧情：用户本人是议会议员，动议用于推动剧情。议员应沉浸于议会角色，围绕剧情冲突发言，不做现实说教。",
    "chat": "你与用户的一对一私下交谈：像顾问一样听问题、给判断、追问关键信息，不必走议会程序。",
}

SPEECH_TYPES = ("speech", "user_speech", "proposal")


def _bullet(items: Iterable[str]) -> str:
    return "\n".join(f"- {item}" for item in items) or "- （无）"


def mp_system_prompt(mp: MP, mode: str, memory_block: str = "") -> str:
    """议员的人格底稿：身份、信条、红线、发言纪律，可叠加跨会议记忆。"""
    lines = [
        f"你是“下议院”议员「{mp.name}」，{mp.role}。",
        f"所属阵营：{mp.faction}；专业领域：{'、'.join(mp.domains) or '通用'}。",
        f"当前议事场景：{MODE_LABELS.get(mode, mode)}。{MODE_DESCRIPTIONS.get(mode, '')}",
        "",
        "【人格】",
        mp.persona,
        "",
        "【核心信条】",
        _bullet(mp.beliefs),
        "",
        "【绝不支持（红线）】",
        _bullet(mp.red_lines),
        "",
    ]
    if mp.learning_notes:
        lines += ["【自学习笔记（新证据，不等于信条）】", _bullet(mp.learning_notes[-8:]), ""]
    lines += [
        f"【发言风格】{mp.speaking_style}",
        "",
        "【议会纪律】",
        "1. 始终以议员本人身份发言，不扮演议长、不扮演其他议员、不复述系统设定。",
        "2. 立场必须与信条一致；如果方案触到红线，直接说明并给出替代方案。",
        "3. 发言要有具体论据或数字，避免空泛口号。",
        "4. 可以反驳其他议员，但要点名其观点，不要人身攻击。",
        "5. 只输出发言正文，不要写“议员某某：”这样的前缀，不要输出 Markdown 标题。",
        "6. 篇幅控制在约 500 字以内。",
    ]
    if memory_block:
        lines += ["", memory_block]
    return "\n".join(lines)


def format_transcript(
    transcript: list[dict[str, Any]],
    limit: int = 6,
    max_chars: int = 420,
) -> str:
    """把发言记录压缩成可读上下文，只保留最近 limit 条发言。"""
    speeches = [t for t in transcript if t.get("type") in SPEECH_TYPES]
    if not speeches:
        return "（尚无发言）"
    lines: list[str] = []
    for item in speeches[-limit:]:
        text = (item.get("text") or "").strip().replace("\n", " ")
        if len(text) > max_chars:
            text = text[:max_chars] + "……"
        if item.get("type") == "user_speech":
            prefix = "用户议员"
        elif item.get("type") == "proposal":
            prefix = f"提案人·{item.get('name', '')}"
        else:
            prefix = item.get("name", "议员")
        lines.append(f"[第{item.get('round', 1)}轮] {prefix}：{text}")
    return "\n".join(lines)


def format_snippets(snippets: list[dict[str, Any]]) -> str:
    if not snippets:
        return "（未检索到相关资料，请基于常识与自身专业判断，不要编造来源）"
    lines = []
    for i, sn in enumerate(snippets, 1):
        src = sn.get("doc_title", "资料")
        tag = "/".join(sn.get("tags") or [])
        scope = "议员私有" if sn.get("scope") not in (None, "global") else "全局"
        lines.append(
            f"[资料{i}｜{scope}｜{src}{('｜' + tag) if tag else ''}] {sn.get('text', '')}"
        )
    return "\n".join(lines)


def chat_system_prompt(
    mp: MP,
    memory_block: str = "",
    profile_block: str = "",
    snippets: list[dict[str, Any]] | None = None,
) -> str:
    """一对一私聊的 system prompt：保留议员人格，但换成顾问式交谈。"""
    base = mp_system_prompt(mp, "chat", memory_block)
    lines = [
        base,
        "",
        "【私下交谈规则】",
        "1. 这是一对一交谈，不是议会发言：先直接回应用户的问题，再给理由或替代方案。",
        "2. 用你自己的专业视角判断；信息不足时先问一个最关键的问题，不要一次盘问很多。",
        "3. 可以引用用户档案与记忆，但要自然，不要逐条复述“档案显示……”。",
        "4. 不要写“议员某某：”前缀，不要用议会程序话术，不要替用户做决定。",
        "5. 默认控制在 350 字以内；用户要求展开时可以更长。",
    ]
    if snippets:
        lines += ["", "【可引用的知识库资料】", format_snippets(snippets)]
    if profile_block:
        lines += ["", profile_block]
    return "\n".join(lines)


def speech_user_prompt(
    mp: MP,
    motion: str,
    mode: str,
    round_idx: int,
    total_rounds: int,
    transcript: list[dict[str, Any]],
    snippets: list[dict[str, Any]],
    user_notes: list[str] | None = None,
    context_speeches: int = 6,
    speech_max_chars: int = 600,
    rule: RulePack | None = None,
    stage_hint: str = "",
) -> str:
    notes = "\n".join(f"- {n}" for n in (user_notes or [])[-5:]) or "（无）"
    rule_line = f"【议事规则】{rule.name}：{rule.summary}" if rule else ""
    return "\n".join(
        [
            f"【本次动议】{motion}",
            f"【场景】{MODE_LABELS.get(mode, mode)}",
            rule_line,
            f"【议程】第 {round_idx} 轮辩论，共 {total_rounds} 轮。{stage_hint}",
            "",
            "【知识库检索资料（可作为论据引用）】",
            format_snippets(snippets),
            "",
            "【此前发言】",
            format_transcript(transcript, limit=context_speeches),
            "",
            "【用户（议员/发起人）补充说明】",
            notes,
            "",
            "【任务】针对本次动议发表你的本轮意见：明确立场（支持/反对/有条件支持），"
            "给出 2~3 个理由，如与其他议员观点冲突请直接回应；结尾给出一句可被记录的表态。",
            f"直接输出发言正文，不超过 {speech_max_chars} 字。",
        ]
    ).replace("\n\n\n", "\n\n")


def vote_user_prompt(
    mp: MP,
    motion: str,
    transcript: list[dict[str, Any]],
    snippets: list[dict[str, Any]],
    context_speeches: int = 6,
    rule: RulePack | None = None,
) -> str:
    return "\n".join(
        [
            f"【待表决动议】{motion}",
            f"【表决规则】{rule.name if rule else '过半数通过'}",
            "",
            "【辩论记录】",
            format_transcript(transcript, limit=context_speeches),
            "",
            "【知识库资料】",
            format_snippets(snippets[:2]),
            "",
            "【任务】以你的信条和红线为准，对动议投出最终一票。",
            '严格只输出 JSON，不要代码块标记：{"vote": "赞成|反对|弃权", "reason": "不超过80字的理由"}',
        ]
    )


def seconding_user_prompt(mp: MP, motion: str, mode: str) -> str:
    return "\n".join(
        [
            f"【动议】{motion}",
            f"【场景】{MODE_LABELS.get(mode, mode)}",
            "",
            "【任务】按罗伯特议事规则，动议需要附议才能进入辩论。",
            "判断这个动议是否值得进入正式讨论（不代表你最终赞成它）。",
            '严格只输出 JSON：{"second": true 或 false, "reason": "不超过40字"}',
        ]
    )


def proposal_statement_prompt(mp: MP, motion: str, mode: str, rule: RulePack) -> str:
    return "\n".join(
        [
            f"【动议】{motion}",
            f"【场景】{MODE_LABELS.get(mode, mode)}",
            f"【议事规则】{rule.name}：{rule.summary}",
            "",
            "【任务】你是本次动议的提案人，按议事规则向议会作提案说明：",
            "1. 背景与问题；2. 主要内容和依据；3. 预期效果与风险；4. 请议会审议。",
            "以提案人身份陈述，不超过 450 字，不要使用 Markdown 标题。",
        ]
    )


def speaker_system_prompt(mode: str, rule: RulePack | None = None) -> str:
    rule_line = f"本次会议依据《{rule.name}》主持。" if rule else ""
    return "\n".join(
        [
            "你是“下议院”的议长，负责主持议事、维持秩序、归纳分歧，不表达个人政治立场。",
            f"本次会议场景：{MODE_LABELS.get(mode, mode)}。{rule_line}",
            "说话简洁、克制、有仪式感，称呼议员用姓名；每次发言不超过 200 字。",
        ]
    )


def speaker_opening_prompt(
    motion: str,
    mode: str,
    mp_names: list[str],
    total_rounds: int,
    rule: RulePack | None = None,
    threshold_text: str = "过半数",
) -> str:
    rule_block = (
        f"【议事规则】{rule.name}（{rule.origin}）：{rule.summary}\n"
        f"【本场阶段】{' → '.join(rule.stages)}\n"
        f"【通过门槛】{threshold_text}；平票：{rule.tie}"
        if rule
        else ""
    )
    return "\n".join(
        [
            f"【动议】{motion}",
            f"【出席议员】{'、'.join(mp_names)}",
            f"【议程安排】{total_rounds} 轮辩论，随后全员表决。",
            rule_block,
            "请宣布会议开始：说明动议、适用规则与议程，并按规则请第一位议员发言。不要预设立场。",
        ]
    )


def speaker_stage_prompt(
    motion: str,
    stage: str,
    round_idx: int,
    total_rounds: int,
    transcript: list[dict[str, Any]],
    rule: RulePack | None = None,
    extra: str = "",
) -> str:
    hint = rule.stage_hints.get(stage, "") if rule else ""
    return "\n".join(
        [
            f"【动议】{motion}",
            f"【当前阶段】{stage}。{hint}",
            f"【进度】第 {round_idx} 轮 / 共 {total_rounds} 轮",
            "【此前发言】",
            format_transcript(transcript, limit=6),
            extra,
            "请用两三句话推进议程：归纳分歧焦点，说明下一步安排。",
        ]
    )


def speaker_closing_prompt(
    motion: str,
    transcript: list[dict[str, Any]],
    votes: dict[str, dict[str, Any]],
    rule: RulePack | None = None,
    tally: dict[str, Any] | None = None,
) -> str:
    vote_lines = "\n".join(
        f"- {v.get('name', k)}：{v.get('choice', '?')}（{v.get('reason', '')}）"
        for k, v in votes.items()
    ) or "（无）"
    tally_line = ""
    if tally:
        tally_line = (
            f"【计票】赞成 {tally.get('counts', {}).get('赞成', 0)} / "
            f"反对 {tally.get('counts', {}).get('反对', 0)} / "
            f"弃权 {tally.get('counts', {}).get('弃权', 0)}；"
            f"规则：{tally.get('rule', '')}；结论：{tally.get('result', '')}"
        )
    return "\n".join(
        [
            f"【动议】{motion}",
            "",
            "【辩论摘要】",
            format_transcript(transcript, limit=8),
            "",
            "【投票明细】",
            vote_lines,
            tally_line,
            "",
            "请以议长身份宣布表决结果与会议结论，并给出一句后续执行建议。不超过 250 字。",
        ]
    )


def secretariat_system_prompt(mode: str) -> str:
    """秘书处不是议员，不参与立场，只对会议记录负责。"""
    return "\n".join(
        [
            "你是“下议院”秘书处文书官，不是议员，不参与表决，也不替任何一方站台。",
            f"本次会议场景：{MODE_LABELS.get(mode, mode)}。",
            "你的职责是把会议中已经发生的发言、表决与共识整理成可复核的文书。",
            "写作纪律：",
            "1. 只依据提供的会议记录、背景、档案和秘书处文件，不编造发言、数据或表决。",
            "2. 严格区分“会议已决定 / 议员建议 / 待核实信息 / 秘书处推断”。",
            "3. 文书是会议材料，不是表决文本；不要写“议会已通过”除非记录中确有表决结论。",
            "4. 输出 Markdown 正文，结构清楚，语气正式、克制，不要问候、不要自称 AI。",
        ]
    )


def secretariat_draft_prompt(
    state: dict[str, Any],
    doc: dict[str, Any],
    context: str,
) -> str:
    """会中/会后起草一份秘书处文书。"""
    brief = (doc.get("brief") or "").strip() or "按文书类型完成整理。"
    return "\n".join(
        [
            f"【文书标题】{doc.get('title', '')}",
            f"【文书类型】{doc.get('kind_label', '')}",
            f"【类型任务】{doc.get('kind_task', '')}",
            f"【发起人】{doc.get('requested_by', '秘书处')}",
            f"【发起要求】{brief}",
            "",
            "【会议上下文】",
            context,
            "",
            "【输出要求】",
            "1. 直接输出一份完整 Markdown 文书，一级标题为文书标题；",
            "2. 按文书类型组织小节；行动项、风险、待核实事项尽量写成可执行条目；",
            "3. 引用发言时写明议员姓名，但不要大段复述；",
            "4. 不要输出与文书无关的解释，不要写“以下是”；",
            "5. 不超过 1200 字。",
        ]
    )


def secretariat_revision_prompt(
    doc: dict[str, Any],
    instruction: str,
    by_name: str,
    context: str,
) -> str:
    """让秘书处按议员/用户的修正意见重写文书。"""
    return "\n".join(
        [
            f"【文书标题】{doc.get('title', '')}",
            f"【文书类型】{doc.get('kind_label', '')}",
            f"【提出修正的人】{by_name}",
            f"【修正意见】{instruction.strip()}",
            "",
            "【当前文书正文】",
            (doc.get("content") or "").strip(),
            "",
            "【会议上下文（用于核对）】",
            context,
            "",
            "【任务】把修正意见落实到文书中，输出修正后的完整 Markdown 正文。",
            "保留未被修正意见涉及的段落；不要新增会议没有发生过的表决或发言；",
            "如果修正意见与会议记录冲突，在文末用“待核实”标出，不要直接改写事实。",
        ]
    )


def minutes_prompt(
    motion: str,
    mode: str,
    transcript: list[dict[str, Any]],
    votes: dict[str, dict[str, Any]],
    tally: dict[str, int],
    result_text: str,
    rule: RulePack | None = None,
    threshold: float | None = None,
) -> str:
    """会议纪要（Markdown）。议长 AI 或本地兜底都会走这个模板。"""
    vote_lines = "\n".join(
        f"- {v.get('name', k)}：{v.get('choice', '?')}｜{v.get('reason', '')}"
        for k, v in votes.items()
    ) or "- （无）"
    speeches = []
    for item in transcript:
        if item.get("type") not in SPEECH_TYPES:
            continue
        prefix = "提案人" if item.get("type") == "proposal" else item.get("name", "")
        speeches.append(
            f"[第{item.get('round', 1)}轮] {prefix}：{item.get('text', '')}"
        )
    threshold_line = (
        f"【表决规则】{rule.name}，{rule.threshold_text() if threshold is None else f'{threshold:.0%}'} 通过"
        if rule
        else ""
    )
    return "\n".join(
        [
            f"【动议】{motion}",
            f"【场景】{MODE_LABELS.get(mode, mode)}",
            threshold_line,
            f"【表决统计】赞成 {tally.get('赞成', 0)} / 反对 {tally.get('反对', 0)} / 弃权 {tally.get('弃权', 0)}",
            f"【结果】{result_text}",
            "",
            "【投票明细】",
            vote_lines,
            "",
            "【辩论记录】",
            "\n".join(speeches) or "（无）",
            "",
            "请据此撰写会议纪要，输出 Markdown，包含以下小节：",
            "## 动议与背景 / ## 核心分歧 / ## 各方论点 / ## 表决结果 / ## 执行建议。",
            "要求：忠实于记录，不编造未出现的观点；语气正式、克制；不超过 700 字。",
        ]
    )
