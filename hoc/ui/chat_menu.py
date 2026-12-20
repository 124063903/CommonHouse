"""与单个议员私下聊天。

一段会话可以随时退出、下次继续；退出时把这次交谈压缩成该议员的一条长期记忆。
"""

from __future__ import annotations

from typing import Any

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel

from ..models import MP
from . import widgets as w
from .mp_menu import pick_mp


def _replay(chat: dict[str, Any], mp: MP, limit: int = 6) -> None:
    messages = chat.get("messages") or []
    if not messages:
        return
    w.console.print("[hoc.hint]—— 最近对话 ——[/hoc.hint]")
    for msg in messages[-limit:]:
        role = msg.get("role")
        content = (msg.get("content") or "").strip()
        if not content:
            continue
        if role == "user":
            w.console.print(
                Panel(
                    Markdown(content),
                    title="[hoc.label]我[/hoc.label]",
                    border_style="grey50",
                    box=box.ROUNDED,
                    padding=(0, 1),
                )
            )
        elif role == "assistant":
            w.console.print(
                Panel(
                    Markdown(content),
                    title=f"[cyan]{mp.name} · {mp.code or '议员'}[/cyan]",
                    border_style="cyan",
                    box=box.ROUNDED,
                    padding=(0, 1),
                )
            )


def _show_memory(app, mp: MP) -> None:
    entries = app.memory.recent(mp.mp_id, 8)
    if not entries:
        w.info(f"{mp.name} 还没有跨会话记忆")
        return
    rows = []
    for entry in reversed(entries):
        kind = "私聊" if entry.get("kind") == "chat" else "会议"
        rows.append(
            (
                entry.get("date", ""),
                kind,
                entry.get("motion", "")[:40],
                "；".join(entry.get("points", [])[:2]) or entry.get("stance", ""),
            )
        )
    w.simple_table(["时间", "类型", "话题", "要点"], rows, title=f"{mp.name} 的记忆")


def _chat_loop(app, mp: MP, chat: dict[str, Any]) -> None:
    w.console.print(
        Panel(
            f"正在与 [cyan]{mp.name}[/cyan]（{mp.code or '未编号'}｜{mp.faction}）私下交谈。\n"
            "[hoc.hint]/exit 结束并写入记忆　/clear 清屏　/memory 看他的记忆　"
            "/profile 看我被读到的档案　/help 指令[/hoc.hint]",
            title="[hoc.label]私下交谈[/hoc.label]",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(0, 1),
        )
    )
    _replay(chat, mp)
    start_len = len(chat.get("messages") or [])

    while True:
        try:
            text = w.ask("我", "", allow_empty=True)
        except KeyboardInterrupt:
            w.console.print()
            break
        if not text:
            continue
        command = text.strip().lower()
        if command in ("/exit", "/quit", "exit", "quit"):
            break
        if command == "/clear":
            w.console.clear()
            continue
        if command == "/memory":
            _show_memory(app, mp)
            continue
        if command == "/profile":
            profile_text = app.storage.get_profile().render_text()
            w.console.print(
                Panel(
                    Markdown(profile_text or "（档案为空）"),
                    title="[hoc.label]议员读到的我的档案[/hoc.label]",
                    border_style="green",
                    box=box.ROUNDED,
                    padding=(0, 1),
                )
            )
            continue
        if command == "/help":
            w.info("/exit 结束并写入记忆；/clear 清屏；/memory 查看记忆；/profile 查看档案")
            continue
        if command.startswith("/"):
            w.warn("未知指令，输入 /help 查看")
            continue
        try:
            w.stream_panel(
                lambda on_token: app.chat.send(mp, chat, text, on_token),
                title=f"{mp.name} · {mp.code or '议员'}",
                subtitle="私下交谈",
                border="cyan",
            )
        except KeyboardInterrupt:
            w.warn("已中断这次回复；会话和之前的消息都已保存")
            break
        except Exception as exc:
            w.error(f"模型调用失败：{exc}")
            w.info("这句话没有记入对话，可以换个说法重试，或检查系统设置里的后端。")
            continue

    # 只把本次新聊的内容压缩成记忆，避免继续旧会话时重复记整段
    segment = dict(chat)
    segment["messages"] = (chat.get("messages") or [])[start_len:]
    entry = app.chat.finish(mp, segment)
    if entry:
        w.ok(f"本次私聊已写入 {mp.name} 的记忆（{entry.get('points', [''])[0][:40]}）")
    elif not chat.get("messages"):
        app.chat.delete(chat["chat_id"])
    w.pause()


def chat_menu(app) -> None:
    mp = pick_mp(app, "选择交谈对象")
    if not mp:
        return
    while True:
        chats = app.storage.list_chats(mp.mp_id)
        if chats:
            rows = [
                (c["updated_at"][:16], c["title"], f"{c['count']} 条", c["chat_id"])
                for c in chats
            ]
            w.simple_table(["更新时间", "话题", "消息", "编号"], rows, title=f"与 {mp.name} 的私聊")
        else:
            w.info(f"还没有和 {mp.name} 私下聊过")
        options = [("new", "开始新的私聊"), ("memory", "查看他的跨会话记忆")]
        options += [(c["chat_id"], f"继续：{c['title']}（{c['count']} 条）") for c in chats]
        options += [("del", "删除一条私聊记录"), ("back", "返回主菜单")]
        choice = w.choose("私下交谈", options)
        if choice == "__back__" or choice == "back":
            return
        if choice == "new":
            _chat_loop(app, mp, app.chat.create(mp))
        elif choice == "memory":
            _show_memory(app, mp)
        elif choice == "del":
            if not chats:
                continue
            target = w.choose(
                "选择要删除的私聊",
                [(c["chat_id"], f"{c['title']}（{c['count']} 条）") for c in chats],
            )
            if target == "__back__":
                continue
            if w.confirm("确认删除这条私聊记录？删除后不会影响已经写入的记忆。", default=False):
                app.chat.delete(target)
                w.ok("已删除")
        else:
            chat = app.chat.load(choice)
            if not chat:
                w.warn("这条私聊已不存在")
                continue
            _chat_loop(app, mp, chat)
