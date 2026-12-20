"""会议导出：Markdown / 纯文本。

纪要正文 + 全部发言 + 投票明细 + 结论，一步导出到 exports/，
文件名带时间戳，避免覆盖。
"""

from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any

from . import config as cfgmod
from . import prompts


def _safe_name(text: str, limit: int = 24) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", text or "meeting").strip("_")
    return (cleaned or "meeting")[:limit]


def _meta_lines(state: dict[str, Any]) -> list[tuple[str, str]]:
    tally = state.get("tally") or {}
    linked = state.get("linked_meeting_snapshot") or []
    secretary = state.get("secretariat_docs") or []
    return [
        ("会议编号", state.get("meeting_id", "-")),
        ("召开时间", state.get("created_at", "-")),
        ("场景", prompts.MODE_LABELS.get(state.get("mode", ""), state.get("mode", "-"))),
        ("阵容", state.get("council", "-")),
        ("议长", "用户本人" if state.get("speaker_mode") == "user" else "AI 议长"),
        ("动议", state.get("motion", "-")),
        (
            "关联会议",
            "、".join(
                f"《{item.get('title', '')}》（{(item.get('created_at') or '')[:10]}）"
                for item in linked
            )
            or "无",
        ),
        ("秘书处文件", f"{len(secretary)} 份" if secretary else "无"),
        (
            "表决",
            f"赞成 {tally.get('赞成', 0)} / 反对 {tally.get('反对', 0)} / "
            f"弃权 {tally.get('弃权', 0)}　{state.get('result', '')}",
        ),
    ]


def render_markdown(state: dict[str, Any]) -> str:
    lines = [f"# {state.get('title') or '会议纪要'}", ""]
    for key, value in _meta_lines(state):
        lines.append(f"- **{key}**：{value}")
    lines.append("")

    minutes = (state.get("minutes") or "").strip()
    if minutes:
        body = re.sub(r"^#\s.*\n+", "", minutes, count=1)
        lines += [body, ""]

    linked = state.get("linked_meeting_snapshot") or []
    if linked:
        lines += ["## 附：关联会议参考资料", ""]
        for item in linked:
            lines.append(
                f"- **《{item.get('title', '')}》**　"
                f"{(item.get('created_at') or '')[:16]}　"
                f"{item.get('status', '')}　{item.get('result', '') or '未形成结论'}"
            )
        lines.append("")

    secretary = state.get("secretariat_docs") or []
    if secretary:
        lines += ["## 附：秘书处文件清单", ""]
        for doc in secretary:
            lines.append(
                f"- **《{doc.get('title', '')}》**　"
                f"{doc.get('kind_label', '')}　"
                f"{doc.get('status', '')}　发起：{doc.get('requested_by', '秘书处')}"
                + (f"　文件：`{doc.get('path')}`" if doc.get("path") else "")
            )
        lines.append("")

    lines += ["---", "", "## 附：完整发言记录", ""]
    speeches = [t for t in state.get("transcript", []) if t.get("type") in
                ("speech", "user_speech")]
    if not speeches:
        lines.append("（无发言记录）")
    for item in speeches:
        lines.append(f"### 第 {item.get('round', 1)} 轮 · {item.get('name', '')}")
        lines.append("")
        lines.append(item.get("text", ""))
        lines.append("")

    lines += ["## 附：投票明细", "", "| 议员 | 表决 | 理由 |", "| --- | --- | --- |"]
    votes = state.get("votes") or {}
    if not votes:
        lines.append("| - | - | 无投票记录 |")
    for vote in votes.values():
        reason = str(vote.get("reason", "")).replace("|", "／").replace("\n", " ")
        lines.append(f"| {vote.get('name', '-')} | {vote.get('choice', '-')} | {reason} |")

    lines += ["", "## 附：结论", "", state.get("result") or "（未形成结论）", ""]
    return "\n".join(lines)


def render_text(state: dict[str, Any]) -> str:
    lines = [state.get("title") or "会议纪要", "=" * 40]
    for key, value in _meta_lines(state):
        lines.append(f"{key}：{value}")
    lines.append("")
    minutes = (state.get("minutes") or "").strip()
    if minutes:
        plain = re.sub(r"^#+\s*", "", minutes, flags=re.MULTILINE)
        plain = plain.replace("**", "").replace("- ", "· ")
        lines += [plain, "", "-" * 40, "完整发言记录", "-" * 40, ""]
    linked = state.get("linked_meeting_snapshot") or []
    if linked:
        lines += ["关联会议参考资料："]
        for item in linked:
            lines.append(
                f"  《{item.get('title', '')}》"
                f"（{(item.get('created_at') or '')[:10]}）"
                f" {item.get('result', '') or '未形成结论'}"
            )
        lines.append("")
    secretary = state.get("secretariat_docs") or []
    if secretary:
        lines += ["秘书处文件："]
        for doc in secretary:
            lines.append(
                f"  《{doc.get('title', '')}》{doc.get('kind_label', '')}"
                f"（{doc.get('status', '')}）"
                + (f"　{doc.get('path')}" if doc.get("path") else "")
            )
        lines.append("")
    speeches = [t for t in state.get("transcript", []) if t.get("type") in
                ("speech", "user_speech")]
    for item in speeches:
        lines.append(f"[第{item.get('round', 1)}轮] {item.get('name', '')}：")
        lines.append(item.get("text", ""))
        lines.append("")
    lines += ["投票明细："]
    for vote in (state.get("votes") or {}).values():
        lines.append(f"  {vote.get('name', '-')}：{vote.get('choice', '-')}（{vote.get('reason', '')}）")
    lines += ["", f"结论：{state.get('result') or '（未形成结论）'}"]
    return "\n".join(lines)


def save_export(state: dict[str, Any], fmt: str = "md") -> Path:
    cfgmod.ensure_dirs()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{_safe_name(state.get('title', 'meeting'))}_{stamp}.{fmt}"
    path = cfgmod.EXPORT_DIR / name
    content = render_markdown(state) if fmt == "md" else render_text(state)
    # Windows 记事本 / Excel 默认按本地编码打开无 BOM 的 UTF-8，这里带 BOM 保证不乱码
    path.write_text(content, encoding="utf-8-sig")
    return path


def save_secretariat_copy(
    state: dict[str, Any], doc: dict[str, Any], fmt: str = "md"
) -> Path:
    """把一份秘书处文书复制到 exports/，便于随会议纪要一起交付。"""
    cfgmod.ensure_dirs()
    stamp = time.strftime("%Y%m%d-%H%M%S")
    name = f"{_safe_name(state.get('title', 'meeting'))}_{_safe_name(doc.get('title', 'secretariat'))}_{stamp}.{fmt}"
    path = cfgmod.EXPORT_DIR / name
    text = (doc.get("content") or "").strip()
    if fmt == "txt":
        text = re.sub(r"^#+\s*", "", text, flags=re.MULTILINE)
        text = text.replace("**", "").replace("- ", "· ")
    path.write_text(text, encoding="utf-8-sig")
    return path
