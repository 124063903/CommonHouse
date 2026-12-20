"""知识库界面：全局库 + 议员私有库，入库、标签、预览检索。"""

from __future__ import annotations

import time
from pathlib import Path

from rich import box
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn

from ..crawler import crawl
from ..research import ResearchAgent, import_result
from ..seed import seed_default_knowledge
from . import widgets as w


def _scope_options(app, include_all: bool = True) -> list[tuple[str, str]]:
    options: list[tuple[str, str]] = []
    if include_all:
        options.append(("__all__", "全部文档"))
    options.append(("global", "全局知识库（所有议员共享）"))
    for mp in app.storage.list_mps():
        count = app.storage.count_chunks(mp.mp_id)
        options.append((mp.mp_id, f"{mp.name}（{mp.code}）的私有库（{count} 块）"))
    return options


def _pick_scope(app, title: str = "选择归属") -> str | None:
    choice = w.choose(title, _scope_options(app, include_all=False))
    return None if choice == "__back__" else choice


def _scope_label(app, scope: str) -> str:
    if scope == "global":
        return "全局"
    mp = app.storage.get_mp(scope)
    return f"{mp.name}（{mp.code}）·私有" if mp else scope


def _doc_rows(app, docs: list[dict]) -> list[tuple]:
    return [
        (
            idx,
            doc["title"],
            _scope_label(app, doc["scope"]),
            "、".join(doc["tags"]) or "-",
            doc["chunks"],
            doc["chars"],
            doc["created_at"][:16],
        )
        for idx, doc in enumerate(docs, 1)
    ]


def list_documents(app) -> list[dict]:
    scope_choice = w.choose("筛选范围", _scope_options(app))
    if scope_choice == "__back__":
        return []
    docs = (
        app.storage.list_documents()
        if scope_choice == "__all__"
        else app.storage.list_documents(scope_choice)
    )
    w.simple_table(
        ["编号", "标题", "归属", "标签", "分块", "字数", "入库时间"],
        _doc_rows(app, docs),
        caption=f"共 {len(docs)} 篇文档，{app.storage.count_chunks()} 个分块",
    )
    return docs


def add_text(app) -> None:
    scope = _pick_scope(app, "文本归属")
    if not scope:
        return
    title = w.ask("文档标题")
    tags = w.ask("标签（逗号分隔，可留空）", "", allow_empty=True)
    text = w.ask_multiline("粘贴正文")
    if not text:
        w.warn("正文为空，已取消")
        return
    try:
        result = app.kb.add_text(
            title,
            text,
            scope,
            [t.strip() for t in tags.replace("，", ",").split(",") if t.strip()],
            source="手动录入",
        )
        w.ok(f"已入库「{title}」：{result['chunks']} 个分块")
    except Exception as exc:
        w.error(f"入库失败：{exc}")


def import_file(app) -> None:
    scope = _pick_scope(app, "文件归属")
    if not scope:
        return
    raw = w.ask("文件绝对路径（txt/md/csv/json/pdf）")
    path = Path(raw.strip('"').strip("'"))
    tags = w.ask("标签（逗号分隔，可留空）", "", allow_empty=True)
    try:
        result = app.kb.add_file(
            path,
            scope,
            [t.strip() for t in tags.replace("，", ",").split(",") if t.strip()],
        )
        w.ok(f"已导入「{path.name}」：{result['chunks']} 个分块")
    except Exception as exc:
        w.error(f"导入失败：{exc}")


def view_document(app) -> None:
    docs = list_documents(app)
    if not docs:
        return
    raw = w.ask("输入要查看的编号（0 取消）", "0")
    if not raw.isdigit() or not (1 <= int(raw) <= len(docs)):
        return
    doc = app.storage.get_document(docs[int(raw) - 1]["doc_id"])
    if not doc:
        return
    from rich.markdown import Markdown
    from rich.panel import Panel

    text = doc["text"]
    preview = text[:1200] + ("\n\n……（已截断）" if len(text) > 1200 else "")
    w.console.print(
        Panel(
            Markdown(preview),
            title=f"[hoc.label]{doc['title']}[/hoc.label] · {_scope_label(app, doc['scope'])}",
            subtitle=f"标签：{'、'.join(doc['tags']) or '无'}　来源：{doc['source'] or '-'}",
            border_style="cyan",
            padding=(1, 2),
        )
    )
    w.pause()


def edit_tags(app) -> None:
    docs = list_documents(app)
    if not docs:
        return
    raw = w.ask("要改标签的文档编号（0 取消）", "0")
    if not raw.isdigit() or not (1 <= int(raw) <= len(docs)):
        return
    doc = docs[int(raw) - 1]
    tags = w.ask("新标签（逗号分隔，留空则清空）", "、".join(doc["tags"]), allow_empty=True)
    app.storage.update_document_tags(
        doc["doc_id"],
        [
            t.strip()
            for t in tags.replace("，", ",").replace("、", ",").split(",")
            if t.strip()
        ],
    )
    w.ok("标签已更新")


def delete_document(app) -> None:
    docs = list_documents(app)
    if not docs:
        return
    raw = w.ask("要删除的文档编号（0 取消）", "0")
    if not raw.isdigit() or not (1 <= int(raw) <= len(docs)):
        return
    doc = docs[int(raw) - 1]
    if w.confirm(f"确认删除「{doc['title']}」及其向量？", default=False):
        app.storage.delete_document(doc["doc_id"])
        w.ok("已删除")


def search_preview(app) -> None:
    query = w.ask("检索关键词 / 句子")
    scope_choice = w.choose("检索范围", _scope_options(app, include_all=True))
    if scope_choice == "__back__":
        return
    scopes = (
        ["global"] + [mp.mp_id for mp in app.storage.list_mps()]
        if scope_choice == "__all__"
        else [scope_choice]
    )
    results = app.kb.search(query, scopes, top_k=6, min_score=0.0)
    if not results:
        w.warn("没有召回到内容，试试换关键词，或先导入资料")
        return
    rows = [
        (
            idx,
            r["score"],
            r["doc_title"],
            _scope_label(app, r["scope"]),
            r["text"].replace("\n", " ")[:90] + "…",
        )
        for idx, r in enumerate(results, 1)
    ]
    w.simple_table(["#", "得分", "来源", "归属", "片段"], rows, title=f"检索：{query}")
    w.info("得分 = 0.75×向量相似度 + 0.25×关键词覆盖率；换 embedding 后端后请重建索引")


def reindex(app) -> None:
    if not w.confirm("用当前 embedding 配置重建全部向量？（文档内容不变）", default=True):
        return
    embedder = app.kb.embedder
    with w.console.status(f"正在使用 {getattr(embedder, 'backend', 'local')} 重建向量…"):
        try:
            total = app.kb.reindex_all()
        except Exception as exc:
            w.error(f"重建失败：{exc}")
            return
    w.ok(f"已重建 {total} 个分块向量")


def research_web(app) -> None:
    """ReAct 调研：拆查询 → 搜索（360 / Bing / 维基）→ 抓正文 → 归纳简报 → 入库。"""
    from rich.markdown import Markdown
    from rich.panel import Panel

    cfg = app.cfg.get("research", {})
    w.section(
        "调研 Agent",
        f"ReAct 循环：搜索 → 观察 → 再搜索 → 归纳　"
        f"网页 {'开' if cfg.get('use_web', True) else '关'}（360 优先，Bing 兜底） / "
        f"维基 {'开' if cfg.get('use_wiki', True) else '关'}　"
        f"最多 {cfg.get('max_queries', 4)} 轮查询、{cfg.get('max_pages', 6)} 篇正文",
    )
    topic = w.ask("调研主题（例如：老旧小区加装电梯的资金分摊与审批流程）", "", allow_empty=True)
    if not topic.strip():
        return
    scope = _pick_scope(app, "调研结果存入哪里")
    if not scope:
        return
    w.info(f"本次调研的简报与正文将写入：{_scope_label(app, scope)}")

    trace: list[tuple[str, str, str]] = []

    def on_step(kind: str, message: str) -> None:
        from rich.markup import escape

        label = {"think": "思考", "act": "行动", "observe": "观察", "error": "错误"}.get(kind, kind)
        style = {"think": "cyan", "act": "yellow", "observe": "green", "error": "red"}.get(kind, "white")
        stamp = time.strftime("%H:%M:%S")
        trace.append((stamp, label, message))
        w.console.print(f"[dim]{stamp}[/dim] [{style}]{label}[/{style}] {escape(message)}")

    agent = ResearchAgent(app.client, app.cfg, on_step)
    w.console.print("[hoc.hint]实时轨迹开始（每一步都会完整保留在终端输出中）[/hoc.hint]")
    try:
        result = agent.run(topic)
    except KeyboardInterrupt:
        w.warn("调研已中断")
        w.simple_table(["时间", "阶段", "内容"], trace, title="已执行的轨迹")
        return
    except Exception as exc:
        w.error(f"调研失败：{exc}")
        if trace:
            w.simple_table(["时间", "阶段", "内容"], trace, title="已执行的轨迹")
        return

    if result.error:
        w.error(result.error)
        return

    w.simple_table(
        ["#", "实际执行的查询"],
        [(idx, query) for idx, query in enumerate(result.queries, 1)],
        title="ReAct 查询轨迹",
    )
    w.console.print(
        Panel(
            Markdown(result.summary),
            title=f"[hoc.label]调研简报 · {result.topic}[/hoc.label]",
            subtitle=f"{len(result.pages)} 篇正文 / {len(result.hits)} 条搜索命中",
            border_style="green",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    if result.pages:
        w.simple_table(
            ["#", "标题", "字数", "来源"],
            [
                (idx, page.title[:40], len(page.text), page.url[:56])
                for idx, page in enumerate(result.pages, 1)
            ],
            title="抓到的正文",
        )

    if not w.confirm("把简报与正文写入知识库？", default=True):
        w.info("未入库，内容仅本次显示")
        return
    tags = w.ask("附加标签（逗号分隔，可留空）", "调研", allow_empty=True)
    tag_list = [t.strip() for t in tags.replace("，", ",").split(",") if t.strip()]
    try:
        stats = import_result(app.kb, result, scope=scope, tags=tag_list)
    except Exception as exc:
        w.error(f"入库失败：{exc}")
        return

    mp = app.storage.get_mp(scope)
    target = f"{mp.name}（{mp.code}）的私有库" if mp else "全局知识库"
    docs = app.storage.list_documents(scope)
    w.ok(f"已入库 {stats['docs']} 篇 / {stats['chunks']} 个分块，归属：{target}")
    w.info(f"该库当前共有 {len(docs)} 篇文档；后续议员检索会直接用到。")
    failed = stats.get("failed") or []
    if failed:
        w.warn(f"有 {len(failed)} 项未入库：")
        w.simple_table(["未入库项"], [(item,) for item in failed[:8]])


def crawl_web(app) -> None:
    """抓取网页正文入库：同域 BFS，限页数，尊重 robots。"""
    crawler_cfg = app.cfg.get("crawler", {})
    url = w.ask("起始网址", "", allow_empty=True)
    if not url:
        return
    scope = _pick_scope(app, "抓取内容归属")
    if not scope:
        return
    max_pages = w.ask_int("最多抓取页数", int(crawler_cfg.get("max_pages", 8)), 1, 30)
    tags = w.ask("附加标签（逗号分隔，可留空）", "网页抓取", allow_empty=True)
    tag_list = [t.strip() for t in tags.replace("，", ",").split(",") if t.strip()]

    pages = []
    with Progress(
        SpinnerColumn(style="cyan"),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=26),
        TextColumn("{task.completed}/{task.total}"),
        console=w.console,
        transient=True,
    ) as progress:
        task = progress.add_task("准备抓取…", total=max_pages)

        def on_page(page) -> None:
            progress.update(
                task,
                description=f"已抓取：{page.title[:24]}",
            )
            progress.advance(task)

        try:
            pages = crawl(
                url,
                max_pages=max_pages,
                same_domain=bool(crawler_cfg.get("same_domain_only", True)),
                delay=float(crawler_cfg.get("delay", 1.2)),
                respect_robots=bool(crawler_cfg.get("respect_robots", True)),
                max_chars=int(crawler_cfg.get("max_chars", 20000)),
                on_page=on_page,
            )
        except Exception as exc:
            w.error(f"抓取失败：{exc}")
            w.info("可检查网址、网络，或在系统设置里放宽爬虫限制")
            return

    if not pages:
        w.warn("没有抓到正文（可能被 robots 拒绝或页面是动态渲染）")
        return
    w.simple_table(
        ["#", "标题", "字数", "地址"],
        [
            (idx, p.title[:36], len(p.text), p.url[:56])
            for idx, p in enumerate(pages, 1)
        ],
        title=f"抓取到 {len(pages)} 页",
    )
    picked_raw = w.ask("要入库的页码（如 1,3,5；直接回车 = 全部）", "全部", allow_empty=True)
    if picked_raw.strip() in ("", "全部", "all"):
        picked = set(range(1, len(pages) + 1))
    else:
        picked = {
            int(x)
            for x in picked_raw.replace("，", ",").split(",")
            if x.strip().isdigit() and 1 <= int(x) <= len(pages)
        }
    if not picked:
        w.info("未选择任何页面")
        return
    ok_count = 0
    for idx in sorted(picked):
        page = pages[idx - 1]
        try:
            app.kb.add_text(
                page.title or page.url,
                f"# {page.title}\n\n来源：{page.url}\n\n{page.text}",
                scope=scope,
                tags=tag_list,
                source=page.url,
            )
            ok_count += 1
        except Exception as exc:
            w.warn(f"「{page.title[:20]}」入库失败：{exc}")
    w.ok(f"已入库 {ok_count} 页（归属 {_scope_label(app, scope)}）")


def load_seed(app) -> None:
    if not w.confirm("导入 knowledge_seed/ 下的内置知识库？（已存在的同名文档会跳过）", default=True):
        return
    added = seed_default_knowledge(app.kb, app.storage, app.cfg, force=True)
    if added:
        w.ok(f"已导入 {len(added)} 篇：{'、'.join(added)}")
    else:
        w.info("内置文档都已存在，无需重复导入")


def kb_menu(app) -> None:
    while True:
        docs = app.storage.list_documents()
        chunks = app.storage.count_chunks()
        w.section(
            "知识库",
            f"全局 + 议员私有　共 {len(docs)} 篇文档 / {chunks} 个分块　"
            f"向量后端：{app.cfg['embedding'].get('backend')}",
        )
        choice = w.choose(
            "知识库操作",
            [
                ("list", "浏览文档列表"),
                ("add", "新增文本资料"),
                ("file", "导入本地文件（txt/md/csv/json/pdf）"),
                ("research", "调研 Agent（搜索 + 百科 + 正文 → 简报入库，推荐）"),
                ("crawl", "抓取单个网站（旧版爬虫，同域限页）"),
                ("seed", "载入内置知识库（议事规则 / 应急金 / 备考 / 证据）"),
                ("view", "预览文档"),
                ("tags", "修改文档标签"),
                ("delete", "删除文档"),
                ("search", "检索预览（看议员能拿到什么论据）"),
                ("reindex", "重建向量索引"),
            ],
        )
        if choice == "__back__":
            return
        {
            "list": list_documents,
            "add": add_text,
            "file": import_file,
            "crawl": crawl_web,
            "research": research_web,
            "seed": load_seed,
            "view": view_document,
            "tags": edit_tags,
            "delete": delete_document,
            "search": search_preview,
            "reindex": reindex,
        }[choice](app)
