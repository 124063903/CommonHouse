"""我的档案：让所有议员在会议与私聊中认识“我”。

用户看到的只有：
    概述 / 事实 / 边界
看不到 RDF、向量、prompt 之类的技术词；保存后自动注入，不需要每次选。
"""

from __future__ import annotations

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel

from ..profile import UserProfile, propose_profile
from . import widgets as w


def _show(profile: UserProfile) -> None:
    w.console.print(
        Panel(
            Markdown(profile.detail_markdown()),
            title="[hoc.label]我的档案[/hoc.label]",
            subtitle="议员在每场会议、每次私聊中都会读到",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )


def _facts_menu(app, profile: UserProfile) -> None:
    while True:
        rows = [
            (str(i), fact.get("key", ""), fact.get("value", ""), fact.get("note", ""))
            for i, fact in enumerate(profile.facts, 1)
        ]
        if rows:
            w.simple_table(["#", "项目", "内容", "备注"], rows, title="档案事实")
        else:
            w.info("还没有事实条目。可以加“称呼 / 城市 / 职业 / 家庭 / 项目 / 目标 / 偏好 / 忌讳”。")
        choice = w.choose(
            "管理事实",
            [
                ("add", "新增一条事实"),
                ("edit", "修改一条事实"),
                ("del", "删除一条事实"),
                ("back", "返回"),
            ],
        )
        if choice == "__back__" or choice == "back":
            return
        if choice == "add":
            key = w.ask("项目（如 城市、职业、当前项目）")
            value = w.ask("内容")
            note = w.ask("备注（可空）", allow_empty=True)
            profile.set_fact(key, value, note)
            app.storage.save_profile(profile)
            w.ok("已保存")
        elif choice == "edit":
            if not profile.facts:
                w.warn("没有可修改的条目")
                continue
            key = w.ask("要修改的项目", profile.facts[0]["key"])
            fact = next((f for f in profile.facts if f["key"] == key), None)
            if not fact:
                w.warn("没有这个项目")
                continue
            value = w.ask("新内容", fact.get("value", ""))
            note = w.ask("备注", fact.get("note", ""), allow_empty=True)
            profile.set_fact(key, value, note)
            app.storage.save_profile(profile)
            w.ok("已保存")
        elif choice == "del":
            if not profile.facts:
                continue
            key = w.ask("要删除的项目", profile.facts[0]["key"])
            if w.confirm(f"确认删除「{key}」？", default=False):
                if profile.remove_fact(key):
                    app.storage.save_profile(profile)
                    w.ok("已删除")


def _axioms_menu(app, profile: UserProfile) -> None:
    while True:
        rows = [(str(i), text) for i, text in enumerate(profile.axioms, 1)]
        if rows:
            w.simple_table(["#", "边界"], rows, title="用户边界 / 铁律")
        else:
            w.info("还没有边界条目。例如“不接受熬夜方案”“不替我做最终决定”。")
        choice = w.choose(
            "管理边界",
            [("add", "新增一条边界"), ("del", "删除一条边界"), ("back", "返回")],
        )
        if choice == "__back__" or choice == "back":
            return
        if choice == "add":
            text = w.ask("边界内容（一条一句）")
            profile.add_axiom(text)
            app.storage.save_profile(profile)
            w.ok("已保存")
        elif choice == "del":
            if not profile.axioms:
                continue
            raw = w.ask("要删除的编号", "1")
            try:
                idx = int(raw) - 1
            except ValueError:
                w.warn("请输入编号")
                continue
            if profile.remove_axiom(idx):
                app.storage.save_profile(profile)
                w.ok("已删除")


def _compile(app, profile: UserProfile) -> None:
    w.section("从记忆与历史中整理档案")
    w.info("会读取议员记忆、历史会议纪要和私聊记录，让模型只提取关于你本人的稳定信息。")
    if not w.confirm("继续整理？", default=True):
        return
    try:
        with w.console.status("[hoc.hint]正在整理，请稍候…[/hoc.hint]", spinner="dots"):
            proposed = propose_profile(app.client, app.memory, app.storage, profile)
    except Exception as exc:
        w.error(f"整理失败：{exc}")
        return
    w.console.print(
        Panel(
            Markdown(proposed.detail_markdown()),
            title="[hoc.label]建议档案（尚未写入）[/hoc.label]",
            border_style="yellow",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    choice = w.choose(
        "如何处理这份建议",
        [
            ("merge", "合并：同项目覆盖，新项目追加（推荐）"),
            ("replace", "替换：清空现有档案，只保留建议"),
            ("cancel", "取消，不写入"),
        ],
    )
    if choice == "__back__" or choice == "cancel":
        w.info("已取消，档案未变")
        return
    if choice == "replace":
        if not w.confirm("这会清空现有概述、事实和边界，确认替换？", default=False):
            return
        profile.summary = proposed.summary
        profile.facts = [dict(f) for f in proposed.facts]
        profile.axioms = list(proposed.axioms)
        profile.touch()
    else:
        profile.merge(proposed)
    app.storage.save_profile(profile)
    w.ok("档案已更新，之后的新会议和私聊会立即读到")


def profile_menu(app) -> None:
    while True:
        profile = app.storage.get_profile()
        _show(profile)
        w.console.print(f"[hoc.hint]当前：{profile.stats()}[/hoc.hint]")
        choice = w.choose(
            "我的档案",
            [
                ("summary", "编辑概述（我是谁、当前阶段）"),
                ("facts", "管理事实（称呼 / 城市 / 职业 / 家庭 / 项目 / 目标 / 偏好）"),
                ("axioms", "管理边界（不希望议员建议我做的事）"),
                ("compile", "从记忆与历史会议自动整理"),
                ("preview", "预览议员实际读到的文本"),
                ("clear", "清空档案"),
                ("back", "返回主菜单"),
            ],
        )
        if choice == "__back__" or choice == "back":
            return
        if choice == "summary":
            text = w.ask_multiline("概述", "逐行输入，单独一行 . 结束；留空表示清空")
            profile.set_summary(text)
            app.storage.save_profile(profile)
            w.ok("概述已保存")
        elif choice == "facts":
            _facts_menu(app, profile)
        elif choice == "axioms":
            _axioms_menu(app, profile)
        elif choice == "compile":
            _compile(app, profile)
        elif choice == "preview":
            text = profile.render_text()
            if not text:
                w.warn("档案为空，议员暂时读不到你的信息")
            else:
                w.console.print(
                    Panel(
                        Markdown(text),
                        title="[hoc.label]议员读到的档案[/hoc.label]",
                        border_style="green",
                        box=box.ROUNDED,
                        padding=(1, 2),
                    )
                )
            w.pause()
        elif choice == "clear":
            if w.confirm("确认清空我的档案？议员将不再读到这些信息。", default=False):
                app.storage.clear_profile()
                w.ok("已清空")
