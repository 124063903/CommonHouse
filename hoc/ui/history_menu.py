"""历史会议：回看、检索、导出、删除。"""

from __future__ import annotations

from rich import box
from rich.panel import Panel
from rich.markdown import Markdown

from .. import export as export_mod
from .. import links, prompts
from ..engine import MeetingEngine
from . import widgets as w

STATUS_LABEL = {"finished": "已结束", "paused": "暂停中", "running": "中断"}


def _meeting_rows(rows: list[dict]) -> list[tuple]:
    return [
        (
            idx,
            r["title"],
            prompts.MODE_LABELS.get(r["mode"], r["mode"]),
            r["council"],
            STATUS_LABEL.get(r["status"], r["status"]),
            r["created_at"][:16],
            "有" if r["minutes_len"] else "-",
        )
        for idx, r in enumerate(rows, 1)
    ]


def list_meetings(app, status: str | None = None) -> list[dict]:
    rows = app.storage.list_meetings(status)
    w.simple_table(
        ["编号", "标题", "场景", "阵容", "状态", "召开时间", "纪要"],
        _meeting_rows(rows),
        caption=f"共 {len(rows)} 场会议",
    )
    return rows


def show_meeting(app, meeting_id: str) -> None:
    row = app.storage.get_meeting(meeting_id)
    if not row:
        w.error("会议不存在")
        return
    state = row["state_obj"]
    if row.get("minutes") and not state.get("minutes"):
        state["minutes"] = row["minutes"]

    while True:
        w.console.print(
            Panel(
                f"[hoc.label]动议[/hoc.label] {state.get('motion', '-')}\n"
                f"[hoc.label]场景[/hoc.label] "
                f"{prompts.MODE_LABELS.get(state.get('mode'), state.get('mode'))}　"
                f"[hoc.label]阵容[/hoc.label] {state.get('council', '-')}　"
                f"[hoc.label]状态[/hoc.label] {STATUS_LABEL.get(row['status'], row['status'])}\n"
                f"[hoc.label]关联会议[/hoc.label] "
                f"{len(state.get('linked_meeting_ids') or [])} 场\n"
                f"[hoc.label]结果[/hoc.label] {state.get('result') or '（未完成）'}",
                title=f"[hoc.brand] {state.get('title', '会议')} [/hoc.brand]",
                border_style="bright_blue",
                box=box.ROUNDED,
            )
        )
        choice = w.choose(
            "会议详情",
            [
                ("speeches", "查看完整发言记录"),
                ("votes", "查看投票明细"),
                ("minutes", "查看会议纪要"),
                ("links", "查看关联会议参考资料"),
                ("export", "导出 Markdown / 纯文本"),
                ("resume", "继续这场会议") if row["status"] == "paused" else ("noop", "—"),
                ("delete", "删除这场会议"),
            ],
        )
        choice = "__back__" if choice == "noop" else choice
        if choice == "__back__":
            return
        if choice == "speeches":
            _show_speeches(state)
        elif choice == "votes":
            if state.get("votes"):
                w.console.print(w.vote_table(state["votes"]))
            else:
                w.info("没有投票记录")
        elif choice == "minutes":
            minutes = state.get("minutes") or ""
            if minutes:
                w.console.print(
                    Panel(Markdown(minutes), border_style="green", box=box.ROUNDED, padding=(1, 2))
                )
            else:
                w.info("这场会议还没有纪要")
        elif choice == "links":
            text = links.render_reference(
                app.storage,
                state.get("linked_meeting_ids") or [],
                state.get("meeting_id", ""),
                max_chars=4000,
            )
            if not text:
                w.info("这场会议没有关联会议")
            else:
                w.console.print(
                    Panel(
                        text,
                        title="[hoc.label]关联会议参考资料[/hoc.label]",
                        border_style="cyan",
                        box=box.ROUNDED,
                        padding=(0, 1),
                    )
                )
                w.pause()
        elif choice == "export":
            fmt = w.choose("导出格式", [("md", "Markdown"), ("txt", "纯文本"), ("both", "两种都要")])
            if fmt == "__back__":
                continue
            try:
                if fmt in ("md", "both"):
                    w.ok(f"已导出：{export_mod.save_export(state, 'md')}")
                if fmt in ("txt", "both"):
                    w.ok(f"已导出：{export_mod.save_export(state, 'txt')}")
            except Exception as exc:
                w.error(f"导出失败：{exc}")
        elif choice == "resume":
            engine = MeetingEngine.resume(app.storage, app.client, app.kb, app.cfg, row)
            from .meeting_menu import meeting_session

            meeting_session(app, engine)
            return
        elif choice == "delete":
            if w.confirm("确认删除这场会议及其发言/投票记录？", default=False):
                app.storage.delete_meeting(meeting_id)
                w.ok("已删除")
                return


def _show_speeches(state: dict) -> None:
    items = [t for t in state.get("transcript", []) if t.get("type") in ("speech", "user_speech")]
    if not items:
        w.info("没有发言记录")
        return
    for item in items:
        border = "magenta" if item["type"] == "user_speech" else "cyan"
        w.console.print(
            Panel(
                Markdown(item.get("text", "")),
                title=f"[hoc.label]{item.get('name', '')}[/hoc.label] · 第 {item.get('round', 1)} 轮",
                border_style=border,
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )
    w.pause()


def history_menu(app) -> None:
    while True:
        rows = app.storage.list_meetings()
        w.section("历史会议", f"共 {len(rows)} 场会议记录")
        w.simple_table(
            ["编号", "标题", "场景", "阵容", "状态", "召开时间", "纪要"],
            _meeting_rows(rows),
            caption="输入编号查看详情；也可按关键词检索",
        )
        choice = w.choose(
            "历史会议操作",
            [
                ("open", "按编号查看会议详情"),
                ("search", "按关键词检索会议"),
                ("all", "只看已结束 / 只看暂停"),
            ],
        )
        if choice == "__back__":
            return
        if choice == "open":
            if not rows:
                w.info("暂无会议")
                continue
            raw = w.ask("会议编号", "1")
            if raw.isdigit() and 1 <= int(raw) <= len(rows):
                show_meeting(app, rows[int(raw) - 1]["meeting_id"])
            else:
                w.error("编号无效")
        elif choice == "search":
            keyword = w.ask("关键词（匹配标题/动议）")
            hits = [
                r
                for r in rows
                if keyword in r["title"] or keyword in (r["motion"] or "")
            ]
            if not hits:
                w.warn("没有匹配的会议")
                continue
            w.simple_table(
                ["编号", "标题", "场景", "阵容", "状态", "召开时间", "纪要"],
                _meeting_rows(hits),
            )
            raw = w.ask("输入编号查看详情（0 跳过）", "0")
            if raw.isdigit() and 1 <= int(raw) <= len(hits):
                show_meeting(app, hits[int(raw) - 1]["meeting_id"])
        elif choice == "all":
            pick = w.choose(
                "筛选",
                [("finished", "只看已结束"), ("paused", "只看暂停中")],
                allow_back=False,
            )
            subset = app.storage.list_meetings(pick)
            w.simple_table(
                ["编号", "标题", "场景", "阵容", "状态", "召开时间", "纪要"],
                _meeting_rows(subset),
            )
            if subset:
                raw = w.ask("输入编号查看详情（0 跳过）", "0")
                if raw.isdigit() and 1 <= int(raw) <= len(subset):
                    show_meeting(app, subset[int(raw) - 1]["meeting_id"])
