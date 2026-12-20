"""会议界面（v2）：组会、规则程序、实时辩论、附议/提案、表决、纪要与记忆。"""

from __future__ import annotations

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

from .. import export as export_mod
from .. import links, prompts, secretariat
from ..engine import MeetingEngine
from ..models import MP
from ..rules import get_rule, rule_options
from . import agent_menu
from . import widgets as w

STAGE_LABEL = {
    "opening": "开场",
    "seconding": "附议",
    "proposal": "提案说明",
    "debate": "辩论",
    "voting": "表决",
    "closed": "已结束",
}


# ---------------------------------------------------------------- 组会
def _council_choice(app) -> str | None:
    councils = app.storage.list_councils()
    if not councils:
        w.warn("还没有阵容，请先到「议员管理 → 议会阵容」创建")
        return None
    options = [
        (c["name"], f"{c['name']}　{c['count']} 人　{c['note']}") for c in councils
    ]
    choice = w.choose("选择议会阵容", options)
    return None if choice == "__back__" else choice


def _ask_linked_meetings(app) -> list[str]:
    """组会时选择要引用的历史会议；返回会议 ID 列表。"""
    rows = app.storage.list_meetings()
    if not rows:
        return []
    w.simple_table(
        ["#", "标题", "状态", "召开时间", "动议"],
        [
            (
                str(i),
                r["title"],
                {"finished": "已结束", "paused": "暂停中"}.get(r["status"], r["status"]),
                r["created_at"][:16],
                (r["motion"] or "")[:36],
            )
            for i, r in enumerate(rows, 1)
        ],
        title="可关联的历史会议",
        caption="关联后，这些会议的纪要、结论与关键发言会自动进入本次会议的参考资料",
    )
    while True:
        raw = w.ask(
            "输入要关联的会议编号（逗号分隔；0 = 不关联）",
            "0",
            allow_empty=True,
        ).strip()
        if raw in ("", "0"):
            return []
        picked: list[str] = []
        bad = False
        for part in raw.replace("，", ",").split(","):
            part = part.strip()
            if not part:
                continue
            if not part.isdigit() or not (1 <= int(part) <= len(rows)):
                w.warn(f"编号无效：{part}")
                bad = True
                break
            mid = rows[int(part) - 1]["meeting_id"]
            if mid not in picked:
                picked.append(mid)
        if bad:
            continue
        if picked:
            w.ok(f"已选择 {len(picked)} 场关联会议")
        return picked


def new_meeting(app) -> None:
    council = _council_choice(app)
    if not council:
        return
    members = app.storage.council_mps(council)
    if not members:
        w.warn("该阵容没有已启用的议员")
        return
    w.simple_table(
        ["议员", "阵营", "领域", "绑定模型", "记忆"],
        [
            (
                mp.name,
                mp.faction,
                "、".join(mp.domains[:3]) or "-",
                f"{mp.llm.get('backend', '默认')}/{mp.llm.get('model', '默认')}",
                f"{len(app.memory.load(mp.mp_id)['entries'])} 条",
            )
            for mp in members
        ],
        title=f"{council} 出席议员",
    )
    profile_text = app.storage.get_profile().render_text()
    if profile_text:
        w.info("已加载「我的档案」：议员与议长会在本次会议中读到你的长期信息")
    else:
        w.warn("「我的档案」为空：议员只能看到会议动议；可到主菜单 → 我的档案补充")

    mode_choice = w.choose(
        "会议模式",
        [
            ("life", "生活模式　现实事务：备考、资金、计划取舍"),
            ("story", "故事模式　架空剧情：你作为议员提交动议推动剧情"),
        ],
    )
    if mode_choice == "__back__":
        return

    rule_choice = w.choose("议事规则", rule_options())
    if rule_choice == "__back__":
        return
    rule = get_rule(rule_choice)
    threshold = rule.vote_threshold
    if rule.key == "beijing":
        level = w.choose(
            "表决门槛",
            [
                ("0.5", "普通事项：出席议员过半数通过"),
                ("0.6667", "重大事项：出席议员三分之二以上通过"),
            ],
        )
        if level == "__back__":
            return
        threshold = float(level)

    w.console.print(
        Panel(
            f"[hoc.label]{rule.name}[/hoc.label]（{rule.origin}）\n{rule.summary}\n\n"
            f"[hoc.hint]程序：{' → '.join(STAGE_LABEL.get(s, s) for s in rule.stages)}　"
            f"通过门槛：{threshold:.0%}　平票：{rule.tie}[/hoc.hint]",
            border_style="border",
            box=box.ROUNDED,
        )
    )

    backgrounds = app.storage.list_backgrounds()
    bg_choice = w.choose(
        "会议背景（本体设定）",
        [("none", "不使用背景：只按动议与知识库讨论")]
        + [
            (bg["bg_id"], f"{bg['name']}　{bg['stats']}　更新 {bg['updated_at'][:16]}")
            for bg in backgrounds
        ],
    )
    if bg_choice == "__back__":
        return
    background = None if bg_choice == "none" else app.storage.get_background(bg_choice)
    if background:
        w.console.print(
            Panel(
                background.render_text(900),
                title=f"[hoc.label]背景 · {background.name}[/hoc.label]",
                border_style="cyan",
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )

    motion = w.ask_multiline(
        "请输入动议（一句话说明要议会讨论/表决的事）",
        "可多行，单独一行 . 结束",
    )
    if not motion:
        w.warn("动议为空，已取消")
        return
    rounds = w.ask_int("辩论轮数", rule.rounds, 1, 9)
    linked_meeting_ids = _ask_linked_meetings(app)

    speaker_choice = w.choose(
        "议长安排",
        [
            ("ai", "AI 议长自动控场（自动开场、归纳、宣布结果）"),
            ("user", "我自己担任议长（手动推进议程）"),
        ],
    )
    if speaker_choice == "__back__":
        return
    speaker_mp_id = None
    if speaker_choice == "ai":
        options = [
            (mp.mp_id, f"{mp.name}（{mp.llm.get('backend', '默认')}）") for mp in members
        ]
        picked = w.choose("AI 议长使用哪位议员的模型", options)
        if picked == "__back__":
            return
        speaker_mp_id = picked

    title = w.ask("会议标题（留空自动取动议前 24 字）", "", allow_empty=True)
    try:
        engine = MeetingEngine.create(
            app.storage,
            app.client,
            app.kb,
            app.cfg,
            app.storage.council_mps(council),
            motion,
            mode_choice,
            council,
            rounds,
            speaker_mode=speaker_choice,
            speaker_mp_id=speaker_mp_id,
            title=title or None,
            rule=rule.key,
            threshold=threshold,
            memory=app.memory,
            background=background,
            linked_meeting_ids=linked_meeting_ids,
        )
    except ValueError as exc:
        w.error(str(exc))
        return
    meeting_session(app, engine)


# ---------------------------------------------------------------- 会话
def _meeting_header(engine: MeetingEngine) -> None:
    state = engine.state
    stage = STAGE_LABEL.get(state.get("phase"), state.get("phase"))
    body = (
        f"[hoc.label]动议[/hoc.label] {state['motion']}\n"
        f"[hoc.label]场景[/hoc.label] {prompts.MODE_LABELS.get(state['mode'], state['mode'])}　"
        f"[hoc.label]阵容[/hoc.label] {state['council']}　"
        f"[hoc.label]规则[/hoc.label] {engine.rule.name}（{engine.threshold:.0%}）\n"
        f"[hoc.label]进度[/hoc.label] 第 {state['round']}/{state['total_rounds']} 轮　"
        f"[hoc.label]阶段[/hoc.label] {stage}　"
        f"[hoc.label]议长[/hoc.label] "
        f"{'用户本人' if engine.speaker_is_user else (engine.speaker_mp.name if engine.speaker_mp else 'AI')}\n"
        f"[hoc.label]出席[/hoc.label] {'、'.join(f'{mp.code} {mp.name}' for mp in engine.committee)}\n"
        f"[hoc.label]背景[/hoc.label] {state.get('background_name') or '（无）'}　"
        f"[hoc.label]关联会议[/hoc.label] "
        f"{len(state.get('linked_meeting_ids') or [])} 场"
        + (
            "（" + "、".join(
                item.get("title", "")[:18]
                for item in (state.get("linked_meeting_snapshot") or [])[:3]
            ) + "）"
            if state.get("linked_meeting_snapshot")
            else ""
        )
    )
    docs = state.get("secretariat_docs") or []
    if docs:
        drafting = sum(1 for d in docs if d.get("status") == "drafting")
        body += (
            f"\n[hoc.label]秘书处[/hoc.label] {len(docs)} 份"
            f"{f'（起草中 {drafting}）' if drafting else ''}"
        )
    w.console.print(
        Panel(
            body,
            title="[hoc.brand] 会议进行中 [/hoc.brand]",
            border_style="bright_blue",
            box=box.ROUNDED,
            padding=(0, 1),
        )
    )


def _poll_secretariat(app, engine: MeetingEngine) -> None:
    for doc in engine.collect_secretariat(app.secretariat):
        status = secretariat.STATUS_LABEL.get(doc.get("status", ""), doc.get("status", ""))
        w.ok(f"秘书处文件已就绪：《{doc.get('title', '')}》 · {status}")


def meeting_session(app, engine: MeetingEngine) -> None:
    state = engine.state
    _poll_secretariat(app, engine)
    _meeting_header(engine)
    try:
        if state.get("phase") == "opening":
            if engine.speaker_is_user:
                w.info("你担任议长：请自行宣布开会，随后按回车进入程序")
                w.pause()
                state["phase"] = (
                    "seconding"
                    if engine.rule.require_second
                    else ("proposal" if engine.rule.needs_proposal_statement else "debate")
                )
                engine.save("running")
            else:
                speaker_name = engine.speaker_mp.name if engine.speaker_mp else "AI"
                w.stream_panel(
                    lambda cb: engine.stream_opening(cb),
                    title=f"议长 · {speaker_name}",
                    subtitle=f"宣布开会 · {engine.rule.name}",
                    border="magenta",
                )
            _meeting_header(engine)

        while not engine.finished:
            _poll_secretariat(app, engine)
            phase = state.get("phase")
            if phase == "debate":
                if engine.round_finished():
                    if engine.speaker_is_user:
                        if not w.confirm(
                            f"第 {state['round']} 轮已结束，进入下一轮？（否 = 直接表决）",
                            default=True,
                        ):
                            state["phase"] = "voting"
                            engine.save("running")
                            continue
                    else:
                        w.stream_panel(
                            lambda cb: engine.stream_round_summary(cb),
                            title="议长 · 轮次归纳",
                            border="magenta",
                        )
                    if not engine.advance_round():
                        w.info("辩论结束，进入表决")
                    continue

                mp = engine.next_speaker()
                if mp is None:
                    state["cursor"] = 0
                    continue
                w.stream_panel(
                    lambda cb, mp=mp: engine.stream_speech(mp, cb),
                    title=mp.name,
                    subtitle=f"{mp.faction} · 第 {state['round']} 轮 · "
                    f"{mp.llm.get('backend', '默认')}/{mp.llm.get('model', '默认')}",
                    border="cyan",
                )
                engine.consume_speaker()
                action = _after_speech(app, engine, mp)
                if action == "pause":
                    engine.pause()
                    w.warn("会议已暂停保存，可在「继续未完成会议」恢复")
                    return
                if action == "vote":
                    state["phase"] = "voting"
                    engine.save("running")

            elif phase == "voting":
                if not _run_voting(app, engine):
                    return
                _close_meeting(app, engine)
                return
            elif phase == "seconding":
                data = engine.state.get("seconding") or {}
                if not data.get("results"):
                    data = _run_seconding(app, engine)
                if not data.get("passed"):
                    _finish_no_vote(app, engine, engine.state.get("result", "动议不成立"))
                    return
                _meeting_header(engine)
            elif phase == "proposal":
                proposer = engine.committee[0]
                done = any(
                    t.get("type") == "proposal" for t in engine.state.get("transcript", [])
                )
                if not done:
                    w.stream_panel(
                        lambda cb: engine.stream_proposal_statement(cb),
                        title=f"提案说明 · {proposer.name}",
                        subtitle=engine.rule.name,
                        border="yellow",
                    )
                state["phase"] = "debate"
                engine.save("running")
                _meeting_header(engine)
            else:
                w.warn(f"未知阶段：{phase}")
                return

    except KeyboardInterrupt:
        engine.pause()
        w.console.print()
        w.warn("已中断，会议进度已保存（可在「继续未完成会议」恢复）")
        return


def _run_seconding(app, engine: MeetingEngine) -> dict:
    data: dict = {}
    with w.console.status(f"正在按《{engine.rule.name}》征询附议…") as status:
        def on_result(mp: MP, record: dict) -> None:
            status.update(f"{mp.name}：{'附议' if record['second'] else '不附议'}")

        data = engine.collect_seconds(on_result)

    w.simple_table(
        ["议员", "附议", "理由"],
        [(r["name"], "附议" if r["second"] else "不附议", r["reason"]) for r in data["results"]],
        title=f"附议结果（需 {engine.rule.second_min} 人附议）",
    )
    if data["passed"]:
        w.ok("动议成立，进入下一程序")
    else:
        w.warn("没有议员附议，动议不成立")
    return data


def _manage_links(app, engine: MeetingEngine) -> None:
    """会议进行中维护关联会议。"""
    while True:
        ids = list(engine.state.get("linked_meeting_ids") or [])
        rows = links.rows_for_ui(app.storage, ids, engine.state.get("meeting_id", ""))
        if rows:
            w.simple_table(
                ["#", "标题", "状态", "召开时间", "结论"],
                [
                    (
                        str(i),
                        r["title"],
                        {"finished": "已结束", "paused": "暂停中"}.get(r["status"], r["status"]),
                        (r["created_at"] or "")[:16],
                        (r["result"] or "-")[:30],
                    )
                    for i, r in enumerate(rows, 1)
                ],
                title="本次会议的关联会议",
            )
        else:
            w.info("还没有关联会议；可以添加历史会议，让议员在发言时引用它们的记录")
        choice = w.choose(
            "关联会议",
            [
                ("add", "添加关联会议"),
                ("remove", "移除一场关联"),
                ("preview", "预览议员实际读到的参考资料"),
                ("back", "返回会议"),
            ],
        )
        if choice == "__back__" or choice == "back":
            return
        if choice == "add":
            current = set(ids)
            candidates = [
                r
                for r in app.storage.list_meetings()
                if r["meeting_id"] != engine.state.get("meeting_id")
                and r["meeting_id"] not in current
            ]
            if not candidates:
                w.info("没有可添加的会议")
                continue
            w.simple_table(
                ["#", "标题", "状态", "召开时间", "动议"],
                [
                    (
                        str(i),
                        r["title"],
                        {"finished": "已结束", "paused": "暂停中"}.get(r["status"], r["status"]),
                        r["created_at"][:16],
                        (r["motion"] or "")[:34],
                    )
                    for i, r in enumerate(candidates, 1)
                ],
            )
            raw = w.ask("输入要添加的编号（逗号分隔，0 取消）", "0", allow_empty=True)
            if not raw.strip() or raw.strip() == "0":
                continue
            for part in raw.replace("，", ",").split(","):
                part = part.strip()
                if part.isdigit() and 1 <= int(part) <= len(candidates):
                    mid = candidates[int(part) - 1]["meeting_id"]
                    if mid not in ids:
                        ids.append(mid)
                elif part:
                    w.warn(f"编号无效：{part}")
            engine.set_linked_meetings(ids)
            engine.save("running")
            w.ok(f"已更新关联会议：{len(engine.state.get('linked_meeting_ids') or [])} 场")
            _meeting_header(engine)
        elif choice == "remove":
            if not ids:
                continue
            target = w.choose(
                "选择要移除的关联会议",
                [(item["meeting_id"], item.get("title", item["meeting_id"])) for item in rows],
            )
            if target == "__back__":
                continue
            ids = [mid for mid in ids if mid != target]
            engine.set_linked_meetings(ids)
            engine.save("running")
            w.ok("已移除")
            _meeting_header(engine)
        elif choice == "preview":
            text = engine.linked_reference(4000)
            if not text:
                w.warn("还没有可预览的关联会议资料")
                continue
            w.console.print(
                Panel(
                    text,
                    title="[hoc.label]议员读到的关联会议参考资料[/hoc.label]",
                    border_style="cyan",
                    box=box.ROUNDED,
                    padding=(0, 1),
                )
            )
            w.pause()


def _secretariat_console(app, engine: MeetingEngine, current_mp: MP | None = None) -> None:
    """会中调用秘书处：发起异步文书、阅读、让任何议员提出修正。"""
    while True:
        _poll_secretariat(app, engine)
        docs = engine.secretariat_docs
        if docs:
            w.simple_table(
                ["#", "文书", "类型", "状态", "发起", "修订"],
                [
                    (
                        str(i),
                        f"《{d.get('title', '')}》",
                        d.get("kind_label", ""),
                        secretariat.STATUS_LABEL.get(d.get("status", ""), d.get("status", "")),
                        d.get("requested_by", "秘书处"),
                        str(len(d.get("revisions") or [])),
                    )
                    for i, d in enumerate(docs, 1)
                ],
                title="秘书处文件",
                caption="后台起草中也可以继续开会；完成后会自动进入议员参考资料",
            )
        else:
            w.info("本次会议还没有秘书处文件；可以让议员、议长或你自己发起一份")
        options = []
        if current_mp:
            options.append(("mp", f"让 {current_mp.name} 发起文书"))
        options += [
            ("any_mp", "指定一位议员发起文书"),
            ("speaker", "让议长发起文书"),
            ("user", "我作为议员发起文书"),
            ("review", "阅读 / 修正已有文书"),
            ("back", "返回会议"),
        ]
        choice = w.choose("秘书处", options)
        if choice in ("__back__", "back"):
            return
        if choice in ("mp", "any_mp", "speaker", "user"):
            _secretariat_draft(app, engine, choice, current_mp)
        elif choice == "review":
            _secretariat_review(app, engine)


def _secretariat_draft(
    app, engine: MeetingEngine, source: str, current_mp: MP | None
) -> None:
    kind_choice = w.choose(
        "文书类型",
        [(key, f"{info['label']}　{info['task']}") for key, info in secretariat.KINDS.items()],
    )
    if kind_choice == "__back__":
        return
    info = secretariat.KINDS.get(kind_choice, secretariat.KINDS["custom"])
    title = w.ask("文书标题", info["label"])
    brief = w.ask_multiline(
        "给秘书处的写作要求（可留空；单独一行 . 结束）",
        "例如：重点写执行责任、时限和需要复会核实的条件",
    )
    if source == "mp" and current_mp:
        requester, requester_id = current_mp.name, current_mp.mp_id
        override = dict(current_mp.llm)
    elif source == "any_mp":
        picked = w.choose(
            "选择发起文书的议员",
            [(m.mp_id, f"{m.code} {m.name}") for m in engine.committee],
        )
        if picked == "__back__":
            return
        mp = engine.mps.get(picked)
        if not mp:
            return
        requester, requester_id = mp.name, mp.mp_id
        override = dict(mp.llm)
    elif source == "speaker":
        speaker = engine.speaker_mp
        requester = speaker.name if speaker else "议长（用户）"
        requester_id = speaker.mp_id if speaker else ""
        override = engine.speaker_llm()
    else:
        requester, requester_id = "用户议员", "user"
        override = {}
    doc = engine.start_secretariat(
        app.secretariat,
        kind_choice,
        title,
        brief,
        requested_by=requester,
        requested_by_id=requester_id,
        override=override,
    )
    w.ok(
        f"秘书处已开始后台起草《{doc.get('title', '')}》；"
        "可以继续开会，写完会自动提示"
    )
    _meeting_header(engine)


def _secretariat_review(app, engine: MeetingEngine) -> None:
    while True:
        _poll_secretariat(app, engine)
        docs = engine.secretariat_docs
        if not docs:
            w.info("还没有可阅读的秘书处文件")
            return
        choice = w.choose(
            "选择文书",
            [
                (
                    d.get("doc_id", ""),
                    f"《{d.get('title', '')}》　"
                    f"{secretariat.STATUS_LABEL.get(d.get('status', ''), d.get('status', ''))}",
                )
                for d in docs
            ],
        )
        if choice == "__back__":
            return
        doc = secretariat.find_doc(engine.state, choice)
        if not doc:
            continue
        status = secretariat.STATUS_LABEL.get(doc.get("status", ""), doc.get("status", ""))
        w.kv_panel(
            f"秘书处文书 · {doc.get('title', '')}",
            [
                ("类型", doc.get("kind_label", "")),
                ("状态", status),
                ("发起", doc.get("requested_by", "秘书处")),
                ("文件", doc.get("path") or "（尚未落盘）"),
                ("修订", f"{len(doc.get('revisions') or [])} 次"),
            ],
        )
        content = (doc.get("content") or "").strip()
        if content:
            w.console.print(Panel(Markdown(content), border_style="cyan", box=box.ROUNDED))
        else:
            w.warn(doc.get("error") or "这份文书还没有正文，可能仍在起草")

        options = [
            ("amend", "提出修正案（由议员/议长/我提出）"),
            ("edit", "我直接改全文"),
            ("revisions", "查看修订记录"),
            ("retry", "重新起草（失败/中断时）"),
            ("back", "返回"),
        ]
        action = w.choose("文书操作", options)
        if action in ("__back__", "back"):
            return
        if action == "revisions":
            revisions = doc.get("revisions") or []
            if not revisions:
                w.info("还没有修正记录")
            else:
                w.simple_table(
                    ["时间", "提出人", "修正意见"],
                    [
                        (r.get("at", ""), r.get("by", ""), (r.get("instruction") or "")[:70])
                        for r in revisions
                    ],
                    title="修订记录",
                )
                w.pause()
            continue
        if action == "retry":
            try:
                engine.retry_secretariat_document(app.secretariat, doc["doc_id"])
                w.ok("已重新提交起草；可以继续开会")
            except Exception as exc:
                w.error(f"重试失败：{exc}")
            continue
        if action == "edit":
            new_text = w.ask_multiline("粘贴完整的新正文（单独一行 . 结束）")
            if not new_text:
                continue
            try:
                engine.set_secretariat_content(doc["doc_id"], new_text)
                w.ok("全文已更新")
            except Exception as exc:
                w.error(f"更新失败：{exc}")
            continue
        if action == "amend":
            if not content:
                w.warn("没有正文，先等待起草完成或重试")
                continue
            proposer_options = [
                (mp.mp_id, f"{mp.code} {mp.name}") for mp in engine.committee
            ]
            proposer_options.append(("speaker", "议长"))
            proposer_options.append(("user", "我（用户议员）"))
            proposer = w.choose("谁提出修正", proposer_options)
            if proposer == "__back__":
                continue
            instruction = w.ask_multiline("修正意见（单独一行 . 结束）")
            if not instruction:
                continue
            if proposer == "speaker":
                by_name = engine.speaker_mp.name if engine.speaker_mp else "议长（用户）"
                by_id = engine.speaker_mp.mp_id if engine.speaker_mp else ""
                override = engine.speaker_llm()
            elif proposer == "user":
                by_name, by_id, override = "用户议员", "user", {}
            else:
                mp = engine.mps.get(proposer)
                if not mp:
                    continue
                by_name, by_id, override = mp.name, mp.mp_id, dict(mp.llm)
            try:
                with w.console.status(f"秘书处正在按 {by_name} 的意见修正…"):
                    updated = engine.apply_secretariat_revision(
                        app.secretariat,
                        doc["doc_id"],
                        instruction,
                        by_name,
                        by_id,
                        override,
                    )
                w.ok(f"修正完成：《{updated.get('title', '')}》")
                if updated.get("error"):
                    w.warn(updated["error"])
            except Exception as exc:
                w.error(f"修正失败：{exc}")
            continue


def _after_speech(app, engine: MeetingEngine, mp: MP) -> str:
    hint = (
        "[hoc.hint]回车 = 下一位　i = 插话　u = 我发言　a = 修正案　"
        "m = 秘书处　l = 关联会议　d = 让该议员干活　v = 立即表决　s = 保存退出[/hoc.hint]"
    )
    while True:
        w.console.print(hint)
        raw = w.read_line("[prompt.mark]>[/prompt.mark]", "", show_default=False)
        raw = (raw or "").strip().lower()
        if raw in ("", "n", "next"):
            return "next"
        if raw in ("i", "插话"):
            text = w.ask("插入你的意见（会进入后续议员的上下文）")
            if text:
                engine.interject(text)
                w.ok("已记录插话")
            return "next"
        if raw in ("u", "发言"):
            text = w.ask_multiline("你的发言")
            if text:
                engine.user_speech(text)
                w.ok("已记录你的发言")
            return "next"
        if raw in ("a", "修正案", "amend"):
            if not engine.rule.allow_amendment:
                w.warn(f"《{engine.rule.name}》本场不允许修正案")
                continue
            text = w.ask_multiline("修正案内容（提出后动议文本会更新，并从第 1 轮重新讨论）")
            if text:
                engine.apply_amendment(text)
                w.ok("修正案已提交")
                _meeting_header(engine)
            return "next"
        if raw in ("d", "干活", "skill"):
            agent_menu.run_skill(app, mp=mp, prompt_attach=False)
            return "next"
        if raw in ("l", "links", "关联会议"):
            _manage_links(app, engine)
            return "next"
        if raw in ("m", "sec", "secretariat", "秘书处"):
            _secretariat_console(app, engine, current_mp=mp)
            return "next"
        if raw in ("v", "vote", "表决"):
            return "vote"
        if raw in ("s", "save", "exit", "q"):
            return "pause"
        w.error("无效输入")


def _run_voting(app, engine: MeetingEngine) -> bool:
    """返回 False 表示用户中断后退出（会议已保存）。"""
    state = engine.state
    members = engine.committee
    try:
        with Progress(
            SpinnerColumn(style="cyan"),
            TextColumn("[progress.description]{task.description}"),
            BarColumn(bar_width=28),
            TextColumn("{task.completed}/{task.total}"),
            console=w.console,
            transient=True,
        ) as progress:
            task = progress.add_task("正在计票…", total=len(members))
            for mp in members:
                progress.update(task, description=f"{mp.name} 正在表决")
                engine.cast_vote(mp)
                progress.advance(task)
    except KeyboardInterrupt:
        engine.pause()
        w.warn("表决被中断，会议已保存")
        return False

    w.console.print(w.vote_table(state["votes"]))
    summary = engine.tally()
    state["tally"] = summary["counts"]
    state["result"] = summary["result"]
    engine.save("running")
    return True


def _post_meeting_secretariat(app, engine: MeetingEngine) -> None:
    """结会后自动整理会议副产物；失败不阻塞归档。"""
    if not (app.cfg.get("secretariat", {}) or {}).get("after_meeting", True):
        return
    try:
        w.info("秘书处正在整理本场会议的副产物…")
        with w.console.status("秘书处正在写执行清单、少数意见与风险备忘…"):
            docs = engine.generate_secretariat_bundle(app.secretariat)
        engine.save("finished")
        if docs:
            w.simple_table(
                ["文书", "类型", "状态", "文件"],
                [
                    (
                        f"《{d.get('title', '')}》",
                        d.get("kind_label", ""),
                        secretariat.STATUS_LABEL.get(d.get("status", ""), d.get("status", "")),
                        d.get("path") or "（未落盘）",
                    )
                    for d in docs
                ],
                title="秘书处 · 会议副产物",
                caption="可在主菜单「秘书处」查阅、导出；会中随时可提出修正",
            )
        else:
            w.warn("秘书处没有生成新文件，可到主菜单「秘书处」重试")
    except Exception as exc:
        w.warn(f"秘书处整理失败（会议已归档）：{exc}")


def _close_meeting(app, engine: MeetingEngine) -> None:
    state = engine.state
    try:
        if not engine.speaker_is_user:
            w.stream_panel(
                lambda cb: engine.stream_closing(cb),
                title="议长 · 宣布结果",
                border="magenta",
            )
            w.console.print()
        w.result_panel(state)
        w.console.print()
        w.info("正在起草会议纪要…")
        w.stream_panel(
            lambda cb: engine.build_minutes(cb),
            title="会议纪要",
            border="green",
        )
        w.console.print()
        recorded = engine.close()
    except KeyboardInterrupt:
        engine.pause()
        w.warn("结会环节被中断，会议已保存，可稍后从历史会议导出纪要")
        return

    _post_meeting_secretariat(app, engine)
    _show_memory_result(recorded)
    _export_dialog(engine, ask=True)
    w.ok(f"会议已归档：{state['title']}")


def _finish_no_vote(app, engine: MeetingEngine, reason: str) -> None:
    state = engine.state
    state["result"] = reason
    engine.save("finished")
    w.console.print(
        Panel(
            f"[hoc.warn]{reason}[/hoc.warn]",
            title="[hoc.label]程序结论[/hoc.label]",
            border_style="yellow",
            box=box.ROUNDED,
        )
    )
    try:
        w.stream_panel(
            lambda cb: engine.build_minutes(cb),
            title="会议纪要（无表决）",
            border="green",
        )
        recorded = engine.close()
    except KeyboardInterrupt:
        engine.pause()
        w.warn("已保存，稍后可在历史会议中导出")
        return
    _show_memory_result(recorded)
    _post_meeting_secretariat(app, engine)
    _export_dialog(engine, ask=True)
    w.ok(f"会议已归档：{state['title']}")


def _show_memory_result(recorded: list[tuple[str, str, int]]) -> None:
    if not recorded:
        return
    w.simple_table(
        ["议员", "写入记忆的立场", "要点数"],
        recorded,
        title=f"跨会议记忆已更新（{len(recorded)} 位）",
    )


def _export_dialog(engine: MeetingEngine, ask: bool = True) -> None:
    state = engine.state
    fmt = "md"
    if ask:
        choice = w.choose(
            "导出会议纪要",
            [
                ("md", "导出 Markdown（含全部发言与投票明细）"),
                ("txt", "导出纯文本"),
                ("both", "两种格式都导出"),
                ("none", "不导出"),
            ],
            allow_back=False,
        )
        if choice == "__back__" or choice == "none":
            w.info("未导出，纪要仍保存在数据库中")
            return
        fmt = choice
    try:
        paths = []
        if fmt in ("md", "both"):
            paths.append(export_mod.save_export(state, "md"))
        if fmt in ("txt", "both"):
            paths.append(export_mod.save_export(state, "txt"))
        for path in paths:
            w.ok(f"已导出：{path}")
    except Exception as exc:
        w.error(f"导出失败：{exc}")


# ---------------------------------------------------------------- 恢复会议
def resume_meeting(app) -> None:
    rows = app.storage.list_meetings(status="paused")
    if not rows:
        w.info("没有暂停中的会议")
        return
    options = [
        (
            r["meeting_id"],
            f"{r['title']}　[{prompts.MODE_LABELS.get(r['mode'], r['mode'])}]　"
            f"更新于 {r['updated_at']}",
        )
        for r in rows
    ]
    choice = w.choose("选择要恢复的会议", options)
    if choice == "__back__":
        return
    row = app.storage.get_meeting(choice)
    if not row:
        w.error("会议不存在")
        return
    engine = MeetingEngine.resume(
        app.storage, app.client, app.kb, app.cfg, row, memory=app.memory
    )
    recovered = engine.recover_secretariat(app.secretariat)
    if recovered:
        w.warn(
            f"{len(recovered)} 份秘书处文书上次未完成，已标为中断；"
            "进会后按 m 可重试"
        )
    w.info(
        f"恢复会议「{engine.state['title']}」：规则 {engine.rule.name}，"
        f"第 {engine.state['round']} 轮，阶段 {STAGE_LABEL.get(engine.state['phase'], engine.state['phase'])}"
    )
    meeting_session(app, engine)


# ---------------------------------------------------------------- 入口
def meeting_menu(app) -> None:
    while True:
        paused = app.storage.list_meetings(status="paused")
        finished = app.storage.list_meetings(status="finished")
        w.section(
            "议会会议",
            f"已结束 {len(finished)} 场　暂停中 {len(paused)} 场　"
            f"议员 {len(app.storage.list_mps())} 位　"
            f"阵容 {len(app.storage.list_councils())} 个　"
            f"背景 {len(app.storage.list_backgrounds())} 套",
        )
        choice = w.choose(
            "会议操作",
            [
                ("new", "召开新会议"),
                ("resume", f"继续未完成会议（{len(paused)}）"),
                ("extract", "导出历史会议纪要"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "new":
            new_meeting(app)
        elif choice == "resume":
            resume_meeting(app)
        elif choice == "extract":
            _export_history(app)


def _export_history(app) -> None:
    rows = app.storage.list_meetings(status="finished")
    if not rows:
        w.info("还没有已结束的会议")
        return
    choice = w.choose(
        "选择会议",
        [
            (r["meeting_id"], f"{r['title']}　{r['created_at'][:16]}　{r['status']}")
            for r in rows
        ],
    )
    if choice == "__back__":
        return
    row = app.storage.get_meeting(choice)
    if not row:
        return
    state = row["state_obj"]
    if row.get("minutes") and not state.get("minutes"):
        state["minutes"] = row["minutes"]
    fmt = w.choose(
        "导出格式",
        [("md", "Markdown"), ("txt", "纯文本"), ("both", "两种都要")],
    )
    if fmt == "__back__":
        return
    try:
        if fmt in ("md", "both"):
            w.ok(f"已导出：{export_mod.save_export(state, 'md')}")
        if fmt in ("txt", "both"):
            w.ok(f"已导出：{export_mod.save_export(state, 'txt')}")
    except Exception as exc:
        w.error(f"导出失败：{exc}")
