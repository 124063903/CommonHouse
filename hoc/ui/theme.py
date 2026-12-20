"""终端外观：四套配色 + 运行时切换。

    midnight   深蓝夜色（默认）
    parchment  羊皮纸（暖色，像议会档案）
    ocean      海雾青（清爽、低刺激）
    mono       高对比单色（极简/录屏）

切换走 Console.use_theme，不需要重启，所有已渲染组件下一屏即生效。
"""

from __future__ import annotations

from typing import Any

from rich.console import Console
from rich.theme import Theme

# 语义化样式键，UI 只引用这些名字，不直接写颜色
BASE_STYLES: dict[str, str] = {
    "hoc.brand": "",
    "hoc.title": "",
    "hoc.subtitle": "",
    "hoc.hint": "",
    "hoc.ok": "",
    "hoc.warn": "",
    "hoc.err": "",
    "hoc.label": "",
    "hoc.accent": "",
    "mp.name": "",
    "mp.faction": "",
    "speaker.name": "",
    "vote.yes": "",
    "vote.no": "",
    "vote.abstain": "",
    "prompt.mark": "",
    "table.header": "",
    "border": "",
    "rule.badge": "",
    "stage.badge": "",
}

PALETTES: dict[str, dict[str, Any]] = {
    "midnight": {
        "label": "深蓝夜色",
        "description": "深蓝底 + 青色强调，长时间开会不刺眼",
        "styles": {
            "hoc.brand": "bold white on rgb(18,36,66)",
            "hoc.title": "bold bright_white",
            "hoc.subtitle": "grey62",
            "hoc.hint": "grey54 italic",
            "hoc.ok": "bold green",
            "hoc.warn": "bold yellow",
            "hoc.err": "bold bright_red",
            "hoc.label": "bold bright_cyan",
            "hoc.accent": "bright_blue",
            "mp.name": "bold bright_cyan",
            "mp.faction": "magenta",
            "speaker.name": "bold bright_magenta",
            "vote.yes": "bold green",
            "vote.no": "bold red",
            "vote.abstain": "bold yellow",
            "prompt.mark": "bold yellow",
            "table.header": "bold white on rgb(32,52,84)",
            "border": "grey37",
            "rule.badge": "bold white on rgb(40,70,120)",
            "stage.badge": "bold black on bright_cyan",
        },
    },
    "parchment": {
        "label": "羊皮纸",
        "description": "暖褐 + 赭金，像翻议会档案",
        "styles": {
            "hoc.brand": "bold rgb(250,240,220) on rgb(90,64,40)",
            "hoc.title": "bold rgb(255,236,200)",
            "hoc.subtitle": "rgb(190,170,140)",
            "hoc.hint": "rgb(170,150,120) italic",
            "hoc.ok": "bold rgb(120,160,90)",
            "hoc.warn": "bold rgb(210,150,60)",
            "hoc.err": "bold rgb(190,80,60)",
            "hoc.label": "bold rgb(214,164,90)",
            "hoc.accent": "rgb(200,150,80)",
            "mp.name": "bold rgb(232,190,120)",
            "mp.faction": "rgb(160,120,180)",
            "speaker.name": "bold rgb(240,200,140)",
            "vote.yes": "bold rgb(130,170,100)",
            "vote.no": "bold rgb(200,90,70)",
            "vote.abstain": "bold rgb(200,160,70)",
            "prompt.mark": "bold rgb(220,170,90)",
            "table.header": "bold rgb(255,240,215) on rgb(110,80,50)",
            "border": "rgb(120,96,70)",
            "rule.badge": "bold rgb(255,240,215) on rgb(120,86,52)",
            "stage.badge": "bold rgb(60,40,20) on rgb(226,186,120)",
        },
    },
    "ocean": {
        "label": "海雾青",
        "description": "青蓝 + 浅灰，清爽、低刺激",
        "styles": {
            "hoc.brand": "bold white on rgb(0,86,104)",
            "hoc.title": "bold rgb(210,245,250)",
            "hoc.subtitle": "rgb(150,190,200)",
            "hoc.hint": "rgb(130,170,180) italic",
            "hoc.ok": "bold spring_green3",
            "hoc.warn": "bold gold1",
            "hoc.err": "bold indian_red1",
            "hoc.label": "bold deep_sky_blue1",
            "hoc.accent": "cyan",
            "mp.name": "bold bright_cyan",
            "mp.faction": "medium_purple1",
            "speaker.name": "bold plum1",
            "vote.yes": "bold spring_green3",
            "vote.no": "bold indian_red1",
            "vote.abstain": "bold gold1",
            "prompt.mark": "bold aquamarine1",
            "table.header": "bold white on rgb(0,96,114)",
            "border": "rgb(70,120,130)",
            "rule.badge": "bold white on rgb(0,110,130)",
            "stage.badge": "bold black on aquamarine1",
        },
    },
    "mono": {
        "label": "高对比单色",
        "description": "黑白灰，适合录屏与投屏",
        "styles": {
            "hoc.brand": "bold white on grey15",
            "hoc.title": "bold white",
            "hoc.subtitle": "grey62",
            "hoc.hint": "grey50",
            "hoc.ok": "bold white",
            "hoc.warn": "bold white",
            "hoc.err": "bold white on red3",
            "hoc.label": "bold white",
            "hoc.accent": "grey70",
            "mp.name": "bold white",
            "mp.faction": "grey70",
            "speaker.name": "bold white underline",
            "vote.yes": "bold white",
            "vote.no": "bold reverse",
            "vote.abstain": "dim",
            "prompt.mark": "bold white",
            "table.header": "bold black on grey70",
            "border": "grey30",
            "rule.badge": "bold black on grey70",
            "stage.badge": "bold white on grey30",
        },
    },
}

DEFAULT_THEME = "midnight"
_active = {"name": DEFAULT_THEME}


def theme_names() -> list[tuple[str, str]]:
    return [(key, f"{item['label']}　{item['description']}") for key, item in PALETTES.items()]


def active_theme() -> str:
    return _active["name"]


def build_theme(name: str | None = None) -> Theme:
    palette = PALETTES.get(name or DEFAULT_THEME, PALETTES[DEFAULT_THEME])
    styles = dict(BASE_STYLES)
    styles.update({k: v for k, v in palette["styles"].items() if v})
    return Theme(styles)


console = Console(theme=build_theme(DEFAULT_THEME), highlight=False)


def apply_theme(name: str) -> str:
    """运行时切换外观；未知主题回落到默认。"""
    if name not in PALETTES:
        name = DEFAULT_THEME
    _active["name"] = name
    console.use_theme(build_theme(name), inherit=True)
    return name


VOTE_STYLE = {"赞成": "vote.yes", "反对": "vote.no", "弃权": "vote.abstain"}
MODE_STYLE = {"life": "cyan", "story": "magenta"}
