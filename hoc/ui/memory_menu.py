"""议员记忆管理：查看、检索、删条目、清空、重建索引。"""

from __future__ import annotations

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel

from .. import config as cfgmod
from ..models import MP
from . import widgets as w


def _memory_rows(app) -> list[tuple]:
    infos = {item["mp_id"]: item for item in app.memory.list_mps()}
    rows = []
    for idx, mp in enumerate(app.storage.list_mps(), 1):
        info = infos.get(mp.mp_id)
        rows.append(
            (
                idx,
                mp.name,
                info["entries"] if info else 0,
                (info["updated_at"][:16] if info else "-"),
                (info["summary"][:52] + "…") if info and info["summary"] else "-",
            )
        )
    return rows


def _pick_mp(app) -> MP | None:
    mps = app.storage.list_mps()
    if not mps:
        w.warn("还没有议员")
        return None
    choice = w.choose(
        "选择议员",
        [(mp.mp_id, f"{mp.name}（{len(app.memory.load(mp.mp_id)['entries'])} 条记忆）") for mp in mps],
    )
    return None if choice == "__back__" else app.storage.get_mp(choice)


def list_memory(app) -> None:
    w.simple_table(
        ["编号", "议员", "记忆条数", "更新时间", "长期倾向"],
        _memory_rows(app),
        caption=f"记忆目录：{cfgmod.MEMORY_DIR}",
    )


def view_memory(app) -> None:
    mp = _pick_mp(app)
    if not mp:
        return
    data = app.memory.load(mp.mp_id)
    md = app.memory.render_markdown(data)
    w.console.print(
        Panel(
            Markdown(md),
            title=f"[hoc.label]{mp.name} · 跨会议记忆[/hoc.label]",
            subtitle=f"{len(data.get('entries', []))} 条｜{cfgmod.MEMORY_DIR / (mp.mp_id + '.md')}",
            border_style="cyan",
            box=box.ROUNDED,
            padding=(1, 2),
        )
    )
    w.pause()


def search_memory(app) -> None:
    mp = _pick_mp(app)
    if not mp:
        return
    query = w.ask("检索关键词 / 议题")
    hits = app.memory.relevant(mp.mp_id, query, k=8)
    if not hits:
        w.info("没有相关记忆")
        return
    rows = [
        (
            idx,
            entry.get("date", ""),
            entry.get("motion", "")[:36],
            entry.get("vote", "") or entry.get("stance", ""),
            "；".join(entry.get("points", [])[:2])[:60],
        )
        for idx, entry in enumerate(hits, 1)
    ]
    w.simple_table(["#", "日期", "动议", "表决", "要点"], rows, title=f"{mp.name} 的记忆检索")


def delete_entry(app) -> None:
    mp = _pick_mp(app)
    if not mp:
        return
    entries = app.memory.load(mp.mp_id).get("entries", [])
    if not entries:
        w.info("没有记忆条目")
        return
    rows = [
        (idx, e.get("date", ""), e.get("motion", "")[:40], e.get("vote", "-"))
        for idx, e in enumerate(entries, 1)
    ]
    w.simple_table(["#", "日期", "动议", "表决"], rows)
    raw = w.ask("要删除的编号（0 取消）", "0")
    if not raw.isdigit() or not (1 <= int(raw) <= len(entries)):
        return
    entry = entries[int(raw) - 1]
    if w.confirm("确认删除这条记忆？", default=False):
        app.memory.delete_entry(mp.mp_id, entry["entry_id"])
        w.ok("已删除")


def clear_memory(app) -> None:
    mp = _pick_mp(app)
    if not mp:
        return
    if w.confirm(f"清空「{mp.name}」的全部跨会议记忆？（不可撤销）", default=False):
        app.memory.clear(mp.mp_id)
        w.ok("已清空")


def delete_memory_file(app) -> None:
    mp = _pick_mp(app)
    if not mp:
        return
    if w.confirm(f"删除「{mp.name}」的记忆文件（json + md）？", default=False):
        app.memory.delete_all(mp.mp_id)
        w.ok("记忆文件已删除")


def rebuild_index(app) -> None:
    count = app.memory.rebuild_index()
    w.ok(f"索引已重建：{count} 位议员")


def open_folder(app) -> None:
    w.info(f"记忆目录：{cfgmod.MEMORY_DIR}")
    w.info("可直接编辑其中的 .md 文件；改完点「重建索引」即可，JSON 由程序维护。")


def memory_menu(app) -> None:
    while True:
        rows = _memory_rows(app)
        total = sum(row[2] for row in rows)
        w.section("议员记忆", f"跨会话共 {total} 条｜目录 {cfgmod.MEMORY_DIR}")
        w.simple_table(["编号", "议员", "条数", "更新时间", "长期倾向"], rows)
        choice = w.choose(
            "记忆操作",
            [
                ("view", "查看某位议员的完整记忆"),
                ("search", "按议题检索记忆"),
                ("delete", "删除单条记忆"),
                ("clear", "清空某位议员的记忆"),
                ("remove", "删除记忆文件（json + md）"),
                ("rebuild", "重建索引（手改 md 后用）"),
                ("path", "查看记忆目录说明"),
            ],
        )
        if choice == "__back__":
            return
        {
            "view": view_memory,
            "search": search_memory,
            "delete": delete_entry,
            "clear": clear_memory,
            "remove": delete_memory_file,
            "rebuild": rebuild_index,
            "path": open_folder,
        }[choice](app)
