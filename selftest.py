"""离线自检：不连网、不花钱，覆盖 v2 全部核心模块。

    python selftest.py

检查项：版本 / 议员种子 / 存储 / 知识库 / 议事规则 / 会议引擎（简式+罗伯特）
/ 附议 / 修正案 / 纪要导出 / 暂停恢复 / 跨会议记忆 / new_mp / 议员 Agent / 爬虫解析 / 外观。
"""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from rich.console import Console
from rich.panel import Panel

from hoc import config as cfgmod
from hoc import data_tools, export as export_mod, media, persona
from hoc import prompts
from hoc.background import Background
from hoc.chat import ChatService
from hoc.crawler import extract
from hoc.engine import MeetingEngine
from hoc.knowledge import KnowledgeBase
from hoc.learning import MPLearner
from hoc.llm import parse_second_json, parse_vote_json
from hoc.memory import MemoryStore
from hoc.models import MP
from hoc.mp_factory import generate_mp
from hoc.profile import UserProfile, propose_profile
from hoc.research import (
    ResearchAgent,
    ResearchPage,
    ResearchResult,
    import_result,
    parse_bing_rss,
    parse_so_results,
    rank_hits,
)
from hoc.rules import get_rule, tally
from hoc.secretariat import SecretariatService
from hoc.skills import SKILLS, MPAgent
from hoc.storage import Storage
from hoc.ui.theme import active_theme, apply_theme, theme_names
from hoc.version import APP_VERSION

console = Console()


class FakeClient:
    """替身模型：按 prompt 特征返回固定内容，覆盖会议、附议、生成议员、议员 Agent。"""

    def __init__(self) -> None:
        self.calls: list[list[dict]] = []

    def chat(self, messages, override=None):
        self.calls.append(messages)
        system = messages[0].get("content", "") if messages else ""
        prompt = messages[-1]["content"]
        if "议会角色设计师" in system:
            return json.dumps(
                {
                    "name": "顾清和",
                    "role": "市政预算分析师",
                    "faction": "务实派",
                    "domains": ["公共财政", "成本核算", "风险控制"],
                    "persona": "在区财政局做了十二年预算审核，习惯先问钱从哪来、"
                    "出了事谁兜底。看似温和，遇到数字含糊会当场追问。"
                    "盲区是过度相信模型，忽略人心与执行摩擦。",
                    "speaking_style": "语速慢，爱用“先说结论”；常把方案拆成三笔账。",
                    "beliefs": ["没有预算来源的承诺等于空话", "风险要落在具体的人头上算"],
                    "red_lines": ["反对用未来的收益给当下的窟窿背书"],
                    "vote_bias": 0.45,
                    "suggested_backend": "",
                },
                ensure_ascii=False,
            )
        if "学习笔记" in prompt or "学习助手" in system:
            return json.dumps(
                {
                    "notes": [
                        "加装电梯的资金分摊需要先确认财政补贴的到账条件。",
                        "业主同意比例与后续运维责任要分开写清楚。",
                    ]
                },
                ensure_ascii=False,
            )
        if "个人档案整理员" in system:
            return json.dumps(
                {
                    "summary": "用户是青岛的工程技术人员，正在推进本地 AI 项目。",
                    "facts": [
                        {"key": "城市", "value": "青岛", "note": "自检"},
                        {"key": "职业", "value": "工程技术", "note": "自检"},
                    ],
                    "axioms": ["不要替用户做最终决定"],
                },
                ensure_ascii=False,
            )
        if '"second"' in prompt or "附议" in prompt:
            return '{"second": true, "reason": "值得一议，程序上成立"}'
        if '"vote"' in prompt or "投票" in prompt:
            return '{"vote": "赞成", "reason": "自检用的固定表决"}'
        if "会议纪要" in prompt:
            return "## 动议与背景\n自检动议。\n\n## 表决结果\n动议通过。"
        return "自检发言：我认为该动议可行，但需要明确止损线。"

    def stream(self, messages, override=None):
        for piece in ["自检", "流式", "发言", "。"]:
            yield piece


def _run_debate(engine: MeetingEngine, max_steps: int = 60) -> None:
    steps = 0
    while engine.state["phase"] == "debate" and steps < max_steps:
        steps += 1
        speaker = engine.next_speaker()
        if speaker:
            assert engine.stream_speech(speaker)
            engine.consume_speaker()
        elif engine.round_finished():
            engine.stream_round_summary()
            engine.advance_round()
        else:
            engine.state["cursor"] = 0


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="hoc-selftest-"))
    db = tmp / "test.db"
    storage = Storage(db)
    cfg = cfgmod.load_config()
    cfg["memory"]["enabled"] = True
    cfg["secretariat"]["output_dir"] = str(tmp / "secretariat")
    cfg["skills"]["output_dir"] = str(tmp / "outputs")
    cfgmod.PERSONA_DIR = tmp / "personas"
    memory = MemoryStore(tmp / "memory")
    passed: list[str] = []

    def ok(step: str, msg: str) -> None:
        passed.append(step)
        console.print(f"[green]{len(passed):02d} {step} OK[/green]：{msg}")

    # 1. 版本
    assert APP_VERSION.startswith("2.")
    ok("版本", f"v{APP_VERSION}")

    # 2. 议员种子
    mps = storage.list_mps()
    assert len(mps) == 3, mps
    assert storage.get_council("默认议会")["count"] == 3
    ok("议员种子", "、".join(m.name for m in mps))

    # 3. 存储往返
    mp = mps[0]
    mp.vote_bias = 0.42
    storage.save_mp(mp)
    assert storage.get_mp(mp.mp_id).vote_bias == 0.42
    ok("存储往返", "vote_bias 持久化")

    # 4. 知识库
    kb = KnowledgeBase(storage, cfg)
    result = kb.add_text(
        "应急金管理笔记",
        "应急金应覆盖 6 个月家庭开支，放在货币基金或活期，不投入股票。\n\n"
        "如果需要用应急金投资，说明现金流本身就不健康。",
        scope="global",
        tags=["理财", "风险"],
    )
    hits = kb.search("应急金可以拿去投资吗", ["global"])
    assert result["chunks"] >= 1 and hits
    ok("知识库", f"{result['chunks']} 块，首条 {hits[0]['score']}｜{hits[0]['doc_title']}")

    # 5. 议事规则
    simple = tally(
        {"a": {"choice": "赞成"}, "b": {"choice": "赞成"}, "c": {"choice": "反对"}},
        get_rule("simple"),
    )
    assert simple["passed"] and simple["counts"]["赞成"] == 2
    tie = tally(
        {"a": {"choice": "赞成"}, "b": {"choice": "反对"}, "c": {"choice": "弃权"}},
        get_rule("robert"),
    )
    assert not tie["passed"], "罗伯特平票应当否决"
    assert get_rule("beijing").needs_proposal_statement
    ok("议事规则", f"简式 {simple['ratio']:.0%} 通过；罗伯特平票否决；北京需提案说明")

    # 6. 简式会议全流程
    client = FakeClient()
    engine = MeetingEngine.create(
        storage, client, kb, cfg, mps,
        motion="把 6 个月应急金的一半投入指数基金，提高长期收益。",
        mode="life",
        council_name="默认议会",
        total_rounds=2,
        speaker_mode="ai",
        rule="simple",
        memory=memory,
    )
    engine.stream_opening()
    _run_debate(engine)
    engine.vote_all()
    summary = engine.tally()
    assert summary["total"] == 3
    ok(
        "简式会议",
        f"{engine.state['phase']}，赞成{summary['counts']['赞成']} 反对"
        f"{summary['counts']['反对']} → {summary['result']}",
    )

    # 7. 纪要 + 导出
    minutes = engine.build_minutes()
    assert minutes
    engine.close()
    md = export_mod.render_markdown(engine.state)
    txt = export_mod.render_text(engine.state)
    assert "完整发言记录" in md and "投票明细" in md and "结论" in txt
    ok("纪要与导出", f"Markdown {len(md)} 字符，纯文本 {len(txt)} 字符")

    # 8. 暂停 / 恢复
    meeting_id = engine.state["meeting_id"]
    engine.pause()
    row = storage.get_meeting(meeting_id)
    assert row and row["status"] == "paused"
    resumed = MeetingEngine.resume(storage, client, kb, cfg, row, memory=memory)
    assert resumed.state["motion"] == engine.state["motion"]
    assert parse_vote_json('```json\n{"vote":"反对","reason":"碰红线"}\n```') == ("反对", "碰红线")
    assert parse_second_json('{"second": true, "reason": "ok"}') == (True, "ok")
    ok("暂停恢复", "状态、表决与附议解析均正确")

    # 9. 跨会议记忆
    entries = memory.load(mp.mp_id)["entries"]
    assert entries, "会议结束后应写入记忆"
    found = memory.relevant(mp.mp_id, "应急金 指数基金")
    prompt_block = memory.render_prompt(mp.mp_id, "应急金", 2)
    assert found and "跨会话记忆" in prompt_block
    assert (tmp / "memory" / f"{mp.mp_id}.md").exists()
    memory.clear(mp.mp_id)
    assert not memory.load(mp.mp_id)["entries"]
    ok("跨会议记忆", f"{len(entries)} 条记忆可检索/注入/清空，md 同步")

    # 10. 罗伯特程序（附议 + 修正案）
    robert = MeetingEngine.create(
        storage, client, kb, cfg, mps,
        motion="把年度旅游预算改为家庭应急储备。",
        mode="life",
        council_name="默认议会",
        total_rounds=1,
        rule="robert",
        memory=memory,
    )
    robert.stream_opening()
    second = robert.collect_seconds()
    assert second["passed"] and len(second["results"]) == 3
    robert.stream_proposal_statement()
    robert.apply_amendment("改为把一半旅游预算转入应急储备。", by=mps[1])
    assert robert.state["amendments"] and robert.state["round"] == 1
    assert robert.state["motion"] != robert.state["motion_original"]
    robert.close()
    ok("罗伯特程序", "全员附议通过；提案说明与修正案生效")

    # 11. new_mp 智能生成
    generated, raw = generate_mp(client, "一个懂预算、怕拍脑袋决策的财务型议员", cfg)
    assert generated.name == "顾清和" and generated.red_lines
    ok("new_mp", f"{generated.name}｜{generated.faction}｜倾向 {generated.vote_bias}")

    # 12. 议员 Agent 基础技能
    agent = MPAgent(client, kb, cfg, memory)
    artifact = agent.run(mps[0], "proposal", "写一份应急金调整提案", stream_cb=None, save=False)
    assert artifact.text and "自检" in artifact.text
    assert set(SKILLS) >= {"proposal", "debate", "research", "document"}
    ok("议员 Agent", f"{len(SKILLS)} 个技能，产出 {len(artifact.text)} 字")

    # 13. 爬虫解析（离线）
    html = (
        "<html><head><title>测试页</title></head><body>"
        "<nav>导航</nav><article><h1>家庭预算</h1><p>先记现金流，再谈投资。</p>"
        "<p>应急金不参与高风险配置。</p></article>"
        "<a href='/next'>下一页</a></body></html>"
    )
    title, text, links = extract(html, "https://example.com/a")
    assert title == "测试页" and "应急金" in text and any("/next" in l for l in links)
    ok("爬虫解析", f"标题「{title}」，正文 {len(text)} 字，链接 {len(links)} 个")

    # 14. 外观
    for name, _ in theme_names():
        apply_theme(name)
    assert active_theme() in dict(theme_names())
    ok("外观", f"{len(theme_names())} 套主题可切换，当前 {active_theme()}")

    # 15. 永久编号 + 阵容自由编组
    codes = [mp.code for mp in storage.list_mps()]
    assert all(c.startswith("MP-") for c in codes) and len(set(codes)) == len(codes)
    storage.save_council("测试阵容", [mps[0].mp_id, mps[1].mp_id], "两人")
    names = [mp.name for mp in storage.council_mps("测试阵容")]
    assert names == [mps[0].name, mps[1].name]
    storage.save_council("测试阵容", [mps[2].mp_id, mps[0].mp_id])
    assert len(storage.council_mps("测试阵容")) == 2
    assert storage.rename_council("测试阵容", "测试阵容·改名")
    assert storage.get_council("测试阵容·改名")
    new_code = storage.next_mp_code()
    assert new_code not in codes
    ok("编号与阵容", f"编号 {codes} 唯一；阵容可增删改名，下一编号 {new_code}")

    # 16. 背景本体 + 注入
    bg = Background(name="电梯加装测试背景", summary="六层老楼，住户意见分裂。")
    bg.add_axiom("专项维修资金余额只有 42 万元，这是既定事实")
    bg.add_entity("业委会", "组织", {"人数": "7", "职责": "组织表决"})
    bg.add_entity("加装电梯专项基金", "物品", {"余额": "42万元"})
    bg.add_relation("业委会", "管理", "加装电梯专项基金", "每季度公示")
    storage.save_background(bg)
    loaded_bg = storage.get_background(bg.bg_id)
    assert loaded_bg and "42 万元" in loaded_bg.render_text()
    bg_engine = MeetingEngine.create(
        storage, client, kb, cfg, mps,
        motion="是否动用维修资金加装电梯",
        mode="life",
        council_name="默认议会",
        total_rounds=1,
        rule="simple",
        background=loaded_bg,
    )
    client.calls.clear()
    bg_engine.stream_opening()
    assert any("42 万元" in m.get("content", "") for m in client.calls[-1])
    bg_engine.close()
    storage.delete_meeting(bg_engine.state["meeting_id"])
    ok("背景本体", f"{bg.stats()}；展开后成功注入议员/议长上下文")

    # 17. 调研 Agent（离线解析 + 规划兜底）
    rss = (
        "<rss><channel><item><title>老旧小区加装电梯的资金分摊</title>"
        "<link>https://example.com/a</link><description>按楼层系数分摊，政府补贴 20 万。</description>"
        "</item><item><title>加装电梯审批流程</title><link>https://example.com/b</link>"
        "<description>需双三分之二业主同意。</description></item></channel></rss>"
    )
    hits = parse_bing_rss(rss)
    assert len(hits) == 2 and "分摊" in hits[0].title
    so_html = (
        '<h3 class="res-title "><a href="https://example.com/c" target="_blank">'
        "既有住宅加装电梯指导意见</a></h3>"
        '<p class="res-desc">业主按楼层系数分摊，财政补贴 20 万元。</p>'
        '<h3 class="res-title "><a href="https://dict.example.com/x">老旧的意思</a></h3>'
    )
    so_hits = parse_so_results(so_html)
    assert len(so_hits) == 2 and "指导意见" in so_hits[0].title
    ranked = rank_hits(so_hits, "既有住宅加装电梯 资金分摊")
    assert ranked and "dict" not in ranked[0].url
    planner = ResearchAgent(FakeClient(), cfg)
    queries = planner.plan("老旧小区加装电梯")
    assert len(queries) >= 3
    ok(
        "调研 Agent",
        f"RSS {len(hits)} 条 / 360 {len(so_hits)} 条（过滤词典后 {len(ranked)} 条）；"
        f"模型不可用时仍产出 {len(queries)} 个查询",
    )

    # 18. 删除级联
    storage.delete_mp(mps[2].mp_id)
    assert len(storage.list_mps()) == 2
    assert all(mps[2].mp_id not in c["mp_ids"] for c in storage.list_councils())
    storage.delete_meeting(meeting_id)
    assert not storage.get_meeting(meeting_id)
    ok("删除级联", "议员、阵容成员、会议均正确清理")

    # 19. 调研结果归属议员私有库（简报 + 正文都带同一个 scope）
    research_result = ResearchResult(
        topic="归属测试",
        summary="# 简报\n这是一段用于自检的调研简报，长度足够写入知识库。",
        pages=[ResearchPage(title="来源页", url="https://example.com/a", text="正文" * 120)],
    )
    stats = import_result(kb, research_result, scope=mps[0].mp_id, tags=["自检"])
    scoped_docs = storage.list_documents(mps[0].mp_id)
    assert stats["docs"] == 2 and not stats["failed"]
    assert len(scoped_docs) == 2 and all(doc["scope"] == mps[0].mp_id for doc in scoped_docs)
    assert kb.search("这是一段用于自检的调研简报", [mps[0].mp_id])
    ok("调研归属", f"{mps[0].code} 私有库写入 {stats['docs']} 篇 / {stats['chunks']} 块，可检索")

    live_mps = storage.list_mps()
    mp0 = live_mps[0]

    # 20. 用户档案：保存、展开、自动注入会议
    profile = UserProfile(summary="自检用户：青岛工程技术人员，正在做 House of Common。")
    profile.set_fact("城市", "青岛")
    profile.set_fact("职业", "工程技术")
    profile.add_axiom("不要替用户做最终决定")
    storage.save_profile(profile)
    loaded_profile = storage.get_profile()
    assert loaded_profile.facts and "青岛" in loaded_profile.render_text()
    profile_engine = MeetingEngine.create(
        storage, client, kb, cfg, live_mps,
        motion="是否把周末全部投入项目开发",
        mode="life",
        council_name="默认议会",
        total_rounds=1,
        rule="simple",
    )
    client.calls.clear()
    profile_engine.stream_opening()
    assert any("青岛" in m.get("content", "") for m in client.calls[-1])
    assert profile_engine.state["profile_text"]
    profile_engine.close()
    storage.delete_meeting(profile_engine.state["meeting_id"])
    ok("用户档案", f"{loaded_profile.stats()}；已注入议长 system prompt")

    # 21. 单独聊天：会话持久化 + 写入 kind=chat 记忆
    chat_service = ChatService(storage, client, kb, memory)
    chat = chat_service.create(mp0)
    assert "用户档案" in chat_service.system_prompt(mp0, "青岛")
    reply = chat_service.send(mp0, chat, "我最近在青岛推进一个本地项目，想听听你的判断。")
    assert reply and "自检" in reply
    assert [m["role"] for m in chat["messages"]] == ["user", "assistant"]
    reloaded = storage.get_chat(chat["chat_id"])
    assert reloaded and len(reloaded["messages"]) == 2
    chat_entry = chat_service.finish(mp0, chat)
    assert chat_entry and chat_entry["kind"] == "chat"
    assert "私聊" in memory.render_prompt(mp0.mp_id, "青岛 项目", 3)
    assert "私聊" in (tmp / "memory" / f"{mp0.mp_id}.md").read_text(encoding="utf-8")
    storage.delete_chat(chat["chat_id"])
    ok("单独聊天", f"{mp0.name} 会话可恢复；已写入 kind=chat 记忆并注入记忆块")

    # 22. 从记忆/会议/私聊自动整理档案
    proposed = propose_profile(client, memory, storage, loaded_profile)
    assert proposed.summary and any(f["key"] == "城市" for f in proposed.facts)
    assert "不要替用户做最终决定" in proposed.axioms
    merged = UserProfile.from_dict(loaded_profile.to_dict())
    merged.merge(proposed)
    assert merged.facts and merged.axioms
    ok("档案整理", f"模型建议 {proposed.stats()}，可按 key 合并")

    # 23. 关联会议：记录自动进入参考资料
    ref_engine = MeetingEngine.create(
        storage, client, kb, cfg, live_mps,
        motion="先讨论是否建立家庭应急金的年度复核机制",
        mode="life",
        council_name="默认议会",
        total_rounds=1,
        rule="simple",
    )
    ref_engine.stream_opening()
    _run_debate(ref_engine)
    ref_engine.vote_all()
    ref_engine.tally()
    ref_engine.build_minutes()
    ref_engine.close()
    ref_id = ref_engine.state["meeting_id"]

    linked_engine = MeetingEngine.create(
        storage, client, kb, cfg, live_mps,
        motion="在已有复核机制基础上，讨论应急金是否扩大到十二个月",
        mode="life",
        council_name="默认议会",
        total_rounds=1,
        rule="simple",
        linked_meeting_ids=[ref_id],
    )
    assert linked_engine.state["linked_meeting_ids"] == [ref_id]
    assert linked_engine.state["linked_meeting_snapshot"][0]["title"]
    client.calls.clear()
    linked_engine.stream_opening()
    system_text = client.calls[-1][0]["content"]
    assert "【关联会议参考资料" in system_text and "年度复核机制" in system_text
    assert linked_engine.state["meeting_id"] not in system_text
    md_linked = export_mod.render_markdown(linked_engine.state)
    assert "## 附：关联会议参考资料" in md_linked
    linked_engine.close()
    storage.delete_meeting(linked_engine.state["meeting_id"])
    storage.delete_meeting(ref_id)
    ok("关联会议", "历史会议纪要/结论注入参考资料；导出含关联清单，且不混为本次表决")

    # 24. 秘书处：会中异步起草、落盘、进入会议参考
    sec_service = SecretariatService(client, cfg)
    sec_doc = robert.start_secretariat(
        sec_service,
        "action",
        "自检执行清单",
        "把动议拆成责任人和时限",
        requested_by=mps[0].name,
        requested_by_id=mps[0].mp_id,
        status="finished",
    )
    job = sec_service.wait(sec_doc.get("job_id", ""), timeout=10)
    assert job and job.status == "done"
    changed = robert.collect_secretariat(sec_service)
    assert changed and changed[0]["status"] == "ready"
    assert changed[0]["content"] and Path(changed[0]["path"]).exists()
    assert "自检执行清单" in robert.secretariat_reference()
    amended = robert.apply_secretariat_revision(
        sec_service,
        sec_doc["doc_id"],
        "补充一条：下次会议复核执行进度",
        "林启",
        mps[1].mp_id,
        override=dict(mps[1].llm),
    )
    assert amended["status"] == "amended" and amended["revisions"]
    ok("秘书处文书", "后台线程起草完成并落盘；正文进入会议参考；修正案留痕")

    # 25. 会后副产物：执行清单 / 少数意见 / 风险备忘
    bundle = robert.generate_secretariat_bundle(sec_service)
    assert len([d for d in bundle if d.get("kind") in ("action", "minority", "risk")]) == 3
    md_sec = export_mod.render_markdown(robert.state)
    assert "## 附：秘书处文件清单" in md_sec
    ok("会议副产物", f"{len(bundle)} 份文书，导出含秘书处文件清单")

    # 26. Agent 技能注册
    assert len(SKILLS) == 15
    assert {"web_research", "data", "chart", "image", "vision", "kb", "learn"} <= set(SKILLS)
    assert {s.category for s in SKILLS.values()} >= {"写作", "文档", "调研", "数据", "视觉", "知识", "成长"}
    ok(
        "Agent 技能",
        f"{len(SKILLS)} 项技能，覆盖 {len({s.category for s in SKILLS.values()})} 个领域",
    )

    # 27. 数据分析 + 图表
    csv_path = tmp / "sample.csv"
    csv_path.write_text(
        "月份,收入,支出\n1月,12000,8000\n2月,15000,9000\n3月,11000,7000\n",
        encoding="utf-8",
    )
    data_artifact = agent.run(
        live_mps[0], "data", "哪个月结余最高？", attach_path=csv_path, save=False
    )
    assert "数据概况" in data_artifact.text and "行数：3" in data_artifact.text
    chart_artifact = agent.run(
        live_mps[0], "chart", "按月看收入", attach_path=csv_path, save=False
    )
    assert chart_artifact.assets and Path(chart_artifact.assets[0]).exists()
    ok(
        "数据分析与图表",
        f"{len(data_artifact.text)} 字分析；图表 {Path(chart_artifact.assets[0]).suffix}",
    )

    # 28. 自学习：调研 → 私有库 → 人格文件 → 提示词
    class FakeResearcher:
        def run(self, topic):
            return ResearchResult(
                topic=topic,
                summary="# 简报\n加装电梯的资金分摊需要先确认财政补贴到账条件。"
                "业主同意比例与后续运维责任要分开写清楚。",
                pages=[
                    ResearchPage(
                        title="加装电梯资金分摊指引",
                        url="https://example.com/elevator",
                        text="财政补贴与业主分摊应分列，运维责任另行约定。" * 20,
                    )
                ],
            )

    learner = MPLearner(client, kb, cfg, storage, memory=memory)
    learned = learner.learn(
        live_mps[0], "既有住宅加装电梯的资金分摊", researcher=FakeResearcher()
    )
    refreshed = storage.get_mp(live_mps[0].mp_id)
    assert learned.notes and refreshed.learning_notes
    assert learned.persona_path and Path(learned.persona_path).exists()
    assert "自学习笔记" in persona.read_persona(refreshed)
    assert "自学习笔记" in prompts.mp_system_prompt(refreshed, "life")
    ok(
        "议员自学习",
        f"{len(learned.notes)} 条笔记；私有库 {learned.docs} 篇；人格文件已更新",
    )

    console.print()
    console.print(
        Panel(
            f"[bold green]全部 {len(passed)} 项自检通过[/bold green]\n"
            "接下来：确认 .env 里的 DEEPSEEK_API_KEY，运行 python main.py",
            title="House of Common v3 · 2.1.0",
            border_style="green",
        )
    )
    storage.close()
    shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
