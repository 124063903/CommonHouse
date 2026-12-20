"""通用交互组件：菜单、输入、表格、流式面板。

所有界面都用这些原子组件拼，保证风格统一；
按键输入全部走 rich.Prompt，异常输入不会让程序退出。
"""

from __future__ import annotations

from typing import Any, Callable, Iterable, Sequence

from rich import box
from rich.align import Align
from rich.markdown import Markdown
from rich.panel import Panel
from rich.prompt import Prompt, Confirm
from rich.table import Table
from rich.text import Text
from rich.live import Live

from .theme import console, VOTE_STYLE

BRAND_BANNER = r"""
  _   _                       ___  __        _____
 | | | | ___  _   _ ___  ___  / _ \/ _|      / ____|___  _ __ ___  _ __ ___
 | |_| |/ _ \| | | / __|/ _ \| | | | |_ ___ | |   / _ \| '_ ` _ \| '_ ` _ \
 |  _  | (_) | |_| \__ \  __/| |_| |  _/ _ \| |__| (_) | | | | | | | | | | |
 |_| |_|\___/ \__,_|___/\___| \___/|_| \___/ \_____\___/|_| |_| |_|_| |_| |_|
"""


# ---------------------------------------------------------------- 头部 / 分隔
def banner() -> None:
    console.print(Text(BRAND_BANNER, style="bold bright_cyan"))
    console.print(
        Align.center(
            Text(
                "下议院 · House of Common　本地多 Agent 议会模拟",
                style="hoc.subtitle",
            )
        )
    )
    console.print()


def section(title: str, subtitle: str = "") -> None:
    console.print()
    console.rule(f"[hoc.label]{title}[/hoc.label]", style="border")
    if subtitle:
        console.print(f"[hoc.hint]{subtitle}[/hoc.hint]")


def info(message: str) -> None:
    console.print(f"[hoc.hint]· {message}[/hoc.hint]")


def ok(message: str) -> None:
    console.print(f"[hoc.ok]✔ {message}[/hoc.ok]")


def warn(message: str) -> None:
    console.print(f"[hoc.warn]! {message}[/hoc.warn]")


def error(message: str) -> None:
    console.print(f"[hoc.err]✘ {message}[/hoc.err]")


# ---------------------------------------------------------------- 菜单
def read_line(prompt: str, default: str = "", **kwargs) -> str:
    """统一的输入读取：stdin 关闭（EOF）时视为 Ctrl+C，避免死循环。"""
    try:
        return Prompt.ask(prompt, default=default, **kwargs)
    except EOFError as exc:
        raise KeyboardInterrupt from exc


def choose(
    title: str,
    options: Sequence[tuple[str, str]],
    *,
    subtitle: str = "",
    allow_back: bool = True,
) -> str:
    """显示编号菜单，返回选中项的 key。options: [(key, label), ...]"""
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column("#", style="hoc.hint", width=4, justify="right")
    table.add_column("选项", style="white")
    for idx, (_key, label) in enumerate(options, 1):
        table.add_row(str(idx), label)
    if allow_back:
        table.add_row("0", "[hoc.hint]返回[/hoc.hint]")
    panel = Panel(
        table,
        title=f"[hoc.label]{title}[/hoc.label]",
        subtitle=subtitle or None,
        box=box.ROUNDED,
        border_style="border",
        padding=(0, 1),
    )
    console.print(panel)

    keys = [k for k, _ in options]
    while True:
        raw = read_line("[prompt.mark]>[/prompt.mark]", "0", show_default=False)
        raw = (raw or "").strip()
        if allow_back and raw in ("0", "", "q", "Q", "返回"):
            return "__back__"
        if raw.isdigit() and 1 <= int(raw) <= len(keys):
            return keys[int(raw) - 1]
        if raw in keys:
            return raw
        error("请输入菜单编号")


def ask(prompt: str, default: str = "", allow_empty: bool = False) -> str:
    while True:
        value = read_line(f"[prompt.mark]{prompt}[/prompt.mark]", default)
        value = "" if value is None else value.strip()
        if value or allow_empty or default:
            return value
        error("该项不能为空")


def ask_multiline(title: str, hint: str = "逐行输入，单独一行输入 . 结束") -> str:
    console.print(f"[hoc.label]{title}[/hoc.label] [hoc.hint]（{hint}）[/hoc.hint]")
    lines: list[str] = []
    while True:
        line = read_line("[prompt.mark]│[/prompt.mark]", "", show_default=False)
        if line.strip() == ".":
            break
        lines.append(line)
    return "\n".join(lines).strip()


def ask_float(prompt: str, default: float, low: float = 0.0, high: float = 1.0) -> float:
    while True:
        raw = ask(prompt, default=f"{default:g}")
        try:
            value = float(raw)
            if low <= value <= high:
                return value
        except ValueError:
            pass
        error(f"请输入 {low}~{high} 之间的数字")


def ask_int(prompt: str, default: int, low: int = 1, high: int = 99) -> int:
    while True:
        raw = ask(prompt, default=str(default))
        try:
            value = int(raw)
            if low <= value <= high:
                return value
        except ValueError:
            pass
        error(f"请输入 {low}~{high} 之间的整数")


def confirm(prompt: str, default: bool = False) -> bool:
    try:
        return Confirm.ask(f"[prompt.mark]{prompt}[/prompt.mark]", default=default)
    except EOFError as exc:
        raise KeyboardInterrupt from exc


def pause() -> None:
    read_line("[hoc.hint]回车继续[/hoc.hint]", "", show_default=False)


def badge(text: str, style: str = "stage.badge") -> Text:
    return Text(f" {text} ", style=style)


def help_panel() -> None:
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    table.add_column(style="hoc.label", no_wrap=True)
    table.add_column(style="white")
    rows = [
        ("编号 / 代号", "菜单里输入数字；也可以直接输入选项代号（如 md、save）"),
        ("回车", "采用默认值（菜单默认为“返回”）"),
        ("Ctrl+C", "随时中断：会议会先保存，其他界面直接返回主菜单"),
        ("会议中 i / u / a", "插话 / 自己发言 / 提交修正案"),
        ("会议中 m", "秘书处：让议员或议长异步起草文书，阅读、修正"),
        ("会议中 v / s", "立即表决 / 保存并退出"),
        ("会议中 d", "让当前议员用议员 Agent 产出文件"),
        ("主页 秘书处", "查阅会议副产物、文书正文与修订记录，复制到 exports/"),
        ("知识库", "先建库再开会：议员会把检索到的资料当作论据"),
        ("私下交谈", "主菜单选议员一对一聊；退出时自动写入他的记忆"),
        ("我的档案", "填一次身份/家庭/项目/目标/边界，会议与私聊自动读取"),
        ("外观", "系统设置 → 界面外观，四套配色即时预览"),
    ]
    for key, desc in rows:
        table.add_row(key, desc)
    console.print(
        Panel(
            table,
            title="[hoc.label]使用说明[/hoc.label]",
            border_style="border",
            box=box.ROUNDED,
            padding=(0, 1),
        )
    )


def kv_panel(title: str, rows: list[tuple[str, str]], border: str = "border") -> None:
    table = Table.grid(padding=(0, 2))
    table.add_column(style="hoc.label", no_wrap=True)
    table.add_column(style="white")
    for key, value in rows:
        table.add_row(key, value)
    console.print(
        Panel(table, title=f"[hoc.label]{title}[/hoc.label]", border_style=border, box=box.ROUNDED)
    )


# ---------------------------------------------------------------- 表格
def simple_table(
    headers: Iterable[str],
    rows: Iterable[Sequence[Any]],
    *,
    title: str = "",
    caption: str = "",
    styles: Sequence[str] | None = None,
) -> None:
    table = Table(
        title=title or None,
        caption=caption or None,
        box=box.SIMPLE_HEAD,
        header_style="table.header",
        expand=False,
    )
    for idx, head in enumerate(headers):
        justify = "right" if head in ("编号", "得票", "字数", "倾向", "分块") else "left"
        table.add_column(head, justify=justify, overflow="fold", max_width=46)
    for row in rows:
        cells = []
        for idx, cell in enumerate(row):
            style = styles[idx] if styles and idx < len(styles) else None
            text = str(cell)
            if text in VOTE_STYLE:
                style = VOTE_STYLE[text]
            cells.append(Text(text, style=style) if style else text)
        table.add_row(*cells)
    console.print(table)


# ---------------------------------------------------------------- 流式面板
def stream_panel(
    runner: Callable[[Callable[[str], None]], str],
    *,
    title: str,
    subtitle: str = "",
    border: str = "cyan",
    refresh_per_second: int = 12,
) -> str:
    """实时渲染流式发言。

    runner(on_token) 负责驱动引擎，把 token 交给 on_token；
    结束后把完整文本以 Markdown 面板定格输出，返回值即完整文本。
    """
    buffer: list[str] = []

    def render() -> Panel:
        body = "".join(buffer)
        view = Text(body + "▌", style="white") if body else Text("正在组织语言…", style="hoc.hint")
        return Panel(
            view,
            title=f"[{border}]{title}[/{border}]",
            subtitle=subtitle or None,
            border_style=border,
            box=box.ROUNDED,
            padding=(0, 1),
        )

    with Live(
        render(), console=console, refresh_per_second=refresh_per_second, transient=True
    ) as live:

        def on_token(piece: str) -> None:
            buffer.append(piece)
            live.update(render())

        result = runner(on_token)

    final = (result or "".join(buffer)).strip() or "（无输出）"
    console.print(
        Panel(
            Markdown(final),
            title=f"[{border}]{title}[/{border}]",
            subtitle=subtitle or None,
            border_style=border,
            box=box.ROUNDED,
            padding=(0, 1),
        )
    )
    return final


def vote_table(votes: dict[str, dict[str, Any]], title: str = "投票明细") -> Table:
    table = Table(title=title, box=box.SIMPLE_HEAD, header_style="table.header")
    table.add_column("议员", style="mp.name")
    table.add_column("表决", justify="center")
    table.add_column("理由", overflow="fold", max_width=70)
    for vote in votes.values():
        table.add_row(
            vote.get("name", "-"),
            Text(vote.get("choice", "-"), style=VOTE_STYLE.get(vote.get("choice"), "")),
            vote.get("reason", ""),
        )
    return table


def result_panel(state: dict[str, Any]) -> None:
    tally = state.get("tally") or {}
    result = state.get("result") or "（未形成结论）"
    passed = "通过" in result and "未" not in result
    style = "hoc.ok" if passed else "hoc.warn"
    body = Text()
    body.append(f"赞成 {tally.get('赞成', 0)}　", style="vote.yes")
    body.append(f"反对 {tally.get('反对', 0)}　", style="vote.no")
    body.append(f"弃权 {tally.get('弃权', 0)}", style="vote.abstain")
    body.append("\n\n" + result, style=style)
    console.print(
        Panel(
            Align.center(body),
            title="[hoc.label]表决结果[/hoc.label]",
            box=box.DOUBLE,
            border_style="green" if passed else "yellow",
            padding=(0, 4),
        )
    )
