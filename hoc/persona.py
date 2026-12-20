"""议员人格文件：人类可读、可编辑的 Markdown 档案。

它不是数据库的替代品：数据库保存可运行字段，人格文件保存“这个人最近学了什么、
依据是什么”，自学习后自动更新。议员的 system prompt 会使用数据库里的
`learning_notes`，两者由同一次学习同步写入。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import config as cfgmod
from .models import MP


def persona_path(mp: MP) -> Path:
    cfgmod.persona_dir().mkdir(parents=True, exist_ok=True)
    code = (mp.code or mp.mp_id).replace("/", "_")
    return cfgmod.persona_dir() / f"{code}_{mp.name}.md"


def render_persona(
    mp: MP,
    notes: list[str] | None = None,
    sources: list[dict[str, str]] | None = None,
) -> str:
    notes = list(notes if notes is not None else mp.learning_notes)
    sources = list(sources or [])
    lines = [
        f"# {mp.name} · 议员人格档案",
        "",
        f"- 编号：{mp.code or mp.mp_id}",
        f"- 阵营：{mp.faction}",
        f"- 身份：{mp.role}",
        f"- 专业领域：{'、'.join(mp.domains) or '-'}",
        f"- 最近学习：{mp.last_learned_at or '（尚未自学习）'}",
        "",
        "## 基础人格",
        "",
        mp.persona or "（未设置）",
        "",
        "## 核心信条",
        "",
        *([f"- {b}" for b in mp.beliefs] or ["- （未设置）"]),
        "",
        "## 红线",
        "",
        *([f"- {r}" for r in mp.red_lines] or ["- （未设置）"]),
        "",
        "## 发言风格",
        "",
        mp.speaking_style or "（未设置）",
        "",
        "## 自学习笔记",
        "",
        "> 这些是学习得到的新证据与关注点，不等于信条；引用时要区分事实与推断。",
        "",
        *([f"- {n}" for n in notes] or ["- （尚未自学习）"]),
        "",
    ]
    if sources:
        lines += ["## 最近学习来源", ""]
        for src in sources[:12]:
            title = src.get("title") or src.get("url") or "来源"
            url = src.get("url") or ""
            lines.append(f"- {title}" + (f"　{url}" if url else ""))
        lines.append("")
    lines += [
        "## 使用说明",
        "",
        "这份文件可人工编辑；下一次自学习会用新的笔记覆盖“自学习笔记”和来源，"
        "基础人格、信条、红线只由议员编辑器修改。",
    ]
    return "\n".join(lines).strip() + "\n"


def write_persona(
    mp: MP,
    notes: list[str] | None = None,
    sources: list[dict[str, str]] | None = None,
) -> Path:
    path = persona_path(mp)
    path.write_text(render_persona(mp, notes, sources), encoding="utf-8")
    return path


def read_persona(mp: MP) -> str:
    path = persona_path(mp)
    if path.exists():
        return path.read_text(encoding="utf-8", errors="ignore")
    return render_persona(mp)
