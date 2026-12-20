"""议员 Agent：给单个议员派活，技能覆盖写作/文档/调研/数据/图片/知识库/自学习。"""

from __future__ import annotations

import time
from pathlib import Path

from rich import box
from rich.markdown import Markdown
from rich.markup import escape
from rich.panel import Panel

from .. import config as cfgmod
from .. import persona
from ..models import MP
from ..skills import SKILLS, MPAgent, Artifact
from . import widgets as w

IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"}
TEXT_SUFFIXES = {".txt", ".md", ".docx", ".pdf", ".csv", ".tsv", ".json", ".log"}
DATA_SUFFIXES = {".csv", ".tsv", ".xlsx", ".json"}


def pick_mp(app) -> MP | None:
    mps = app.storage.list_mps()
    if not mps:
        w.warn("还没有议员，请先创建")
        return None
    choice = w.choose(
        "让哪位议员干活",
        [
            (
                mp.mp_id,
                f"{mp.name}　[{mp.faction}]　{'、'.join(mp.domains[:2]) or '-'}"
                f"　{mp.code or mp.mp_id}",
            )
            for mp in mps
        ],
    )
    return None if choice == "__back__" else app.storage.get_mp(choice)


def pick_skill() -> str | None:
    items = sorted(SKILLS.values(), key=lambda s: (s.category, s.name))
    choice = w.choose(
        "选择技能（共 %d 项）" % len(items),
        [
            (
                s.key,
                f"{s.category}｜{s.name}　{s.description}",
            )
            for s in items
        ],
    )
    return None if choice == "__back__" else choice


def _ask_file(mode: str, required: bool) -> str | None:
    """按技能需要的文件类型问路径；取消返回 None。"""
    if mode == "text":
        hint = "txt / md / docx / pdf / csv / json（留空跳过）"
        suffixes = TEXT_SUFFIXES
    elif mode == "data":
        hint = "csv / tsv / xlsx / json"
        suffixes = DATA_SUFFIXES
    elif mode == "image":
        hint = "png / jpg / jpeg / webp"
        suffixes = IMAGE_SUFFIXES
    else:
        return ""
    while True:
        raw = w.ask(f"选择本地文件（{hint}）", "", allow_empty=not required)
        raw = (raw or "").strip().strip('"').strip("'")
        if not raw:
            if required:
                w.warn("这个技能必须选择文件")
                continue
            return ""
        path = Path(raw).expanduser()
        if not path.exists() or not path.is_file():
            w.warn(f"文件不存在：{path}")
            if not required:
                return ""
            continue
        suffix = path.suffix.lower()
        if suffix not in suffixes:
            w.warn(f"文件类型 {suffix or '无扩展名'} 不在支持范围：{', '.join(sorted(suffixes))}")
            if not required:
                return ""
            continue
        return str(path)


def _step_printer(label: str):
    def step(kind: str, message: str) -> None:
        style = {
            "think": "hoc.hint",
            "act": "hoc.label",
            "observe": "hoc.ok",
            "error": "hoc.err",
        }.get(kind, "hoc.hint")
        w.console.print(
            f"[{style}]{time.strftime('%H:%M:%S')} {kind:<7}[/] "
            f"{escape(str(message))}"
        )

    return step


def run_skill(
    app,
    mp: MP | None = None,
    skill_key: str | None = None,
    task: str | None = None,
    *,
    prompt_attach: bool = True,
) -> Artifact | None:
    """可被会议界面复用的执行入口。"""
    if mp is None:
        mp = pick_mp(app)
        if not mp:
            return None
    if skill_key is None:
        skill_key = pick_skill()
        if not skill_key:
            return None
    skill = SKILLS.get(skill_key)
    if not skill:
        w.warn("未知技能")
        return None
    if skill.handler == "learning":
        run_learn(app, mp)
        return None
    if task is None:
        task = w.ask_multiline(
            f"{mp.name} · {skill.name}：要做什么？",
            "可多行，单独一行 . 结束",
        )
    if not task:
        w.warn("任务为空，已取消")
        return None

    attach_text = ""
    attach_path = ""
    if prompt_attach:
        attach_path = _ask_file(skill.file_mode, skill.file_mode in ("data", "image")) or ""
        if skill.file_mode == "text" and attach_path:
            try:
                attach_text = MPAgent.read_text_file(attach_path)
                w.info(f"已读取附件 {len(attach_text)} 字")
            except Exception as exc:
                w.warn(f"附件读取失败：{exc}")
        if skill.file_mode in ("data", "image") and not attach_path:
            w.warn("没有选择文件，已取消")
            return None

    w.console.print(
        f"[hoc.hint]{mp.name} 正在使用「{skill.name}」（{skill.category}），"
        f"资料来自知识库与跨会议记忆…[/hoc.hint]"
    )
    holder: dict[str, Artifact] = {}

    if skill.handler == "llm" or skill.handler == "kb":

        def runner(cb) -> str:
            art = app.agent.run(
                mp, skill.key, task, attach_text=attach_text, stream_cb=cb, save=False
            )
            holder["artifact"] = art
            return art.text

        try:
            w.stream_panel(
                runner,
                title=f"{mp.name} · {skill.name}",
                subtitle=f"{mp.llm.get('backend', '默认')}/{mp.llm.get('model', '默认')}",
                border="green",
                refresh_per_second=int(
                    app.cfg.get("ui", {}).get("stream_refresh_per_second", 12)
                ),
            )
        except KeyboardInterrupt:
            w.warn("已中断，未保存产物")
            return None
    else:
        step = _step_printer(skill.name)
        try:
            if skill.handler == "web_research":
                w.console.print("[hoc.hint]ResearchAgent 开始执行 ReAct 轨迹：[/hoc.hint]")
                holder["artifact"] = app.agent.run(
                    mp,
                    skill.key,
                    task,
                    attach_path=attach_path or None,
                    progress_cb=step,
                    save=False,
                )
            else:
                with w.console.status(f"[hoc.hint]{skill.name} 处理中…[/hoc.hint]"):
                    holder["artifact"] = app.agent.run(
                        mp,
                        skill.key,
                        task,
                        attach_path=attach_path or None,
                        progress_cb=step,
                        save=False,
                    )
        except KeyboardInterrupt:
            w.warn("已中断，未保存产物")
            return None
        except Exception as exc:
            w.error(f"{skill.name} 执行失败：{exc}")
            return None

    artifact = holder.get("artifact")
    if artifact is None:
        w.error("没有拿到产物")
        return None
    app.agent.save_artifact(artifact, mp)
    w.console.print()
    rows = [
        ("Markdown", str(artifact.md_path or "-")),
        ("DOCX", str(artifact.docx_path or "未导出（可安装 python-docx）")),
        ("输出目录", str(cfgmod.output_dir(app.cfg))),
    ]
    if artifact.assets:
        rows.insert(2, ("附件", "\n".join(str(p) for p in artifact.assets)))
    w.kv_panel("产物已保存", rows, border="green")
    if artifact.error:
        w.warn(artifact.error)
    if artifact.assets:
        w.info("图片/图表已写入输出目录，可在「查看已产出」里定位文件。")
    return artifact


def run_learn(app, mp: MP | None = None) -> None:
    """自学习：ResearchAgent 检索 → 私有知识库 → 人格笔记。"""
    if mp is None:
        mp = pick_mp(app)
        if not mp:
            return
    topic = w.ask_multiline(
        f"{mp.name} 要学习什么主题？",
        "会联网检索、读页面、归纳，再写入私有知识库与人格档案；单独一行 . 结束",
    )
    if not topic:
        w.warn("学习主题为空，已取消")
        return
    w.console.print(
        Panel(
            f"[hoc.hint]目标议员：[/hoc.hint]{mp.name}（{mp.mp_id}）\n"
            f"[hoc.hint]主题：[/hoc.hint]{escape(topic)}\n"
            "[hoc.hint]流程：[/hoc.hint]拆解 → 搜索 → 抓页 → 归纳 → 入库 → 更新人格",
            title="议员自学习",
            border_style="cyan",
            box=box.ROUNDED,
        )
    )
    step = _step_printer("学习")
    try:
        result = app.learner.learn(mp, topic, on_step=step)
    except KeyboardInterrupt:
        w.warn("学习已中断；已写入的知识库内容会保留")
        return
    except Exception as exc:
        w.error(f"学习失败：{exc}")
        return

    if result.research and result.research.summary:
        w.console.print(
            Panel(
                Markdown(result.research.summary),
                title="[hoc.label]调研简报[/hoc.label]",
                border_style="cyan",
                box=box.ROUNDED,
            )
        )
    rows = [
        ("议员", f"{result.mp_name}（{result.mp_id}）"),
        ("主题", result.topic),
        ("私有知识库", f"{result.docs} 篇 / {result.chunks} 个分块"),
        ("新增笔记", "\n".join(f"· {n}" for n in result.notes) or "-"),
        ("人格文件", result.persona_path or "-"),
    ]
    w.kv_panel("学习完成", rows, border="green")
    if result.sources:
        w.simple_table(
            ["#", "来源", "链接"],
            [
                (i, s["title"][:48], s["url"])
                for i, s in enumerate(result.sources[:10], 1)
            ],
            caption="本次学习引用的来源",
        )
    if result.error:
        w.warn(result.error)
    w.info("这些笔记会在下一次会议、私聊和 Agent 任务中自动进入议员人格提示词。")


def show_persona(app) -> None:
    mp = pick_mp(app)
    if not mp:
        return
    text = persona.read_persona(mp)
    path = persona.persona_path(mp)
    if not text:
        w.warn(f"还没有人格文件：{path}（完成一次自学习或手动写入后会生成）")
        return
    w.console.print(
        Panel(
            Markdown(text),
            title=f"[hoc.label]{mp.name} 的人格档案[/hoc.label]",
            subtitle=str(path),
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.pause()


def save_to_kb(app, artifact: Artifact) -> None:
    scope = w.choose(
        "入库归属",
        [("global", "全局知识库")]
        + [(mp.mp_id, f"{mp.name} 的私有库") for mp in app.storage.list_mps()],
    )
    if scope == "__back__":
        return
    try:
        result = app.kb.add_text(
            f"{artifact.mp_name}·{SKILLS[artifact.skill].name}·{artifact.title[:20]}",
            artifact.text,
            scope=scope,
            tags=["议员产出", artifact.skill],
            source=str(artifact.md_path or ""),
        )
        w.ok(f"已入库：{result['chunks']} 个分块")
    except Exception as exc:
        w.error(f"入库失败：{exc}")


def list_outputs(app) -> None:
    items = MPAgent.list_outputs(app.cfg)
    if not items:
        w.info("还没有产出，去「议员 Agent」派一个任务")
        return
    w.simple_table(
        ["#", "文件", "类型", "大小", "时间"],
        [
            (idx, item["name"], item["kind"], f"{item['size'] / 1024:.1f} KB", item["mtime"])
            for idx, item in enumerate(items, 1)
        ],
        caption=f"共 {len(items)} 个文件｜{cfgmod.output_dir(app.cfg)}",
    )
    raw = w.ask("输入编号预览（0 跳过）", "0")
    if not raw.isdigit() or not (1 <= int(raw) <= len(items)):
        return
    path = items[int(raw) - 1]["path"]
    suffix = path.suffix.lower()
    if suffix in IMAGE_SUFFIXES or suffix == ".svg":
        w.info(f"图表/图片文件：{path}")
        w.info("终端不能直接显示图片，可在资源管理器中打开；也可用「图片阅读」技能让议员读它。")
        w.pause()
        return
    if suffix in (".xlsx", ".xls"):
        w.info(f"Excel 文件：{path}")
        w.info("请用「数据分析」技能读取它，终端不直接展开二进制表格。")
        w.pause()
        return
    try:
        text = MPAgent.read_text_file(path)
    except Exception as exc:
        w.error(str(exc))
        return
    if suffix in (".csv", ".tsv", ".json"):
        text = text[:4000]
    w.console.print(
        Panel(
            Markdown(text),
            title=f"[hoc.label]{Path(path).name}[/hoc.label]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.pause()


def agent_menu(app) -> None:
    while True:
        counts = len(MPAgent.list_outputs(app.cfg))
        categories = sorted({s.category for s in SKILLS.values()})
        w.section(
            "议员 Agent",
            f"{len(SKILLS)} 项技能（{' / '.join(categories)}）　已产出 {counts} 个文件　"
            f"目录 {cfgmod.output_dir(app.cfg)}",
        )
        choice = w.choose(
            "议员 Agent 操作",
            [
                ("run", "给议员派活（写作 / 文档 / 调研 / 数据 / 图片 / 知识库）"),
                ("learn", "自学习（联网检索 → 私有知识库 + 人格档案）"),
                ("persona", "查看议员人格档案"),
                ("list", "查看已产出的文件"),
                ("kb", "把产物入库"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "run":
            artifact = run_skill(app)
            if artifact:
                if artifact.skill == "web_research":
                    action = w.choose(
                        "这次调研已自动写入该议员私有库",
                        [("again", "再派一个任务"), ("done", "完成")],
                        allow_back=False,
                    )
                else:
                    action = w.choose(
                        "下一步",
                        [("kb", "存入知识库"), ("again", "再派一个任务"), ("done", "完成")],
                        allow_back=False,
                    )
                if action == "kb":
                    save_to_kb(app, artifact)
                elif action == "again":
                    run_skill(app)
        elif choice == "learn":
            run_learn(app)
        elif choice == "persona":
            show_persona(app)
        elif choice == "list":
            list_outputs(app)
        elif choice == "kb":
            items = MPAgent.list_outputs(app.cfg)
            if not items:
                w.info("还没有可入库的产物")
                continue
            raw = w.ask("要入库的文件编号", "1")
            if not raw.isdigit() or not (1 <= int(raw) <= len(items)):
                continue
            item = items[int(raw) - 1]
            try:
                text = MPAgent.read_text_file(item["path"])
            except Exception as exc:
                w.error(str(exc))
                continue
            artifact = Artifact(
                title=item["name"], text=text, skill="document", mp_name="Agent"
            )
            save_to_kb(app, artifact)
