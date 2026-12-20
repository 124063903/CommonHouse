"""关联会议：把别的会议记录当作本场会议的参考资料。

单向关联：A 关联 B，只表示 A 的议员在发言/表决/写纪要时能读到 B 的记录；
B 不会反过来自动引用 A。关联列表存在会议状态的 `linked_meeting_ids`，
每次模型调用时动态读取被关联会议的最新落库内容。
"""

from __future__ import annotations

import re
from typing import Any

STATUS_LABEL = {"finished": "已结束", "paused": "暂停中", "running": "进行中"}
MODE_LABEL = {"life": "生活模式", "story": "故事模式"}


def normalize_ids(storage, ids: list[str] | None, exclude: str = "") -> list[str]:
    """去空、去重、校验存在，并排除当前会议自身。"""
    result: list[str] = []
    for raw in ids or []:
        mid = str(raw or "").strip()
        if not mid or mid == exclude or mid in result:
            continue
        if storage.get_meeting(mid):
            result.append(mid)
    return result


def snapshot(storage, ids: list[str], exclude: str = "") -> list[dict[str, Any]]:
    """保存一份轻量快照，供界面、导出显示；正文仍以落库记录为准。"""
    rows: list[dict[str, Any]] = []
    for mid in normalize_ids(storage, ids, exclude):
        row = storage.get_meeting(mid)
        if not row:
            continue
        state = row.get("state_obj") or {}
        rows.append(
            {
                "meeting_id": mid,
                "title": row.get("title") or state.get("title") or mid,
                "motion": row.get("motion") or state.get("motion", ""),
                "created_at": row.get("created_at", ""),
                "status": row.get("status", ""),
                "result": state.get("result", ""),
                "mode": row.get("mode") or state.get("mode", ""),
            }
        )
    return rows


def rows_for_ui(storage, ids: list[str], exclude: str = "") -> list[dict[str, Any]]:
    return snapshot(storage, ids, exclude)


def _plain(text: str, limit: int = 500) -> str:
    text = (text or "").replace("\r", "")
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("```", "")
    text = re.sub(r"\n{2,}", "\n", text)
    text = text.strip()
    return text[:limit] + ("……" if len(text) > limit else "")


def _vote_digest(state: dict[str, Any]) -> str:
    votes = state.get("votes") or {}
    if not votes:
        return ""
    counted = {"赞成": 0, "反对": 0, "弃权": 0}
    parts: list[str] = []
    for vote in votes.values():
        choice = vote.get("choice", "")
        if choice in counted:
            counted[choice] += 1
        reason = (vote.get("reason") or "").replace("\n", " ")[:60]
        if reason:
            parts.append(f"{vote.get('name', '议员')}：{choice}（{reason}）")
    head = f"表决：赞成 {counted['赞成']} / 反对 {counted['反对']} / 弃权 {counted['弃权']}"
    return head + ("；" + "；".join(parts[:4]) if parts else "")


def render_reference(
    storage,
    ids: list[str] | None,
    current_id: str = "",
    max_chars: int = 2600,
) -> str:
    """把直接关联的会议压缩成可注入 prompt 的参考资料。"""
    meeting_ids = normalize_ids(storage, ids, exclude=current_id)
    if not meeting_ids:
        return ""

    blocks = [
        "【关联会议参考资料｜不属于本次会议】",
        "以下会议是本次会议明确关联的历史记录，可作为背景、先例与论据引用；"
        "但不得把它们当时的表决、结论或发言当成本次已经发生的事实。",
    ]
    for idx, mid in enumerate(meeting_ids, 1):
        row = storage.get_meeting(mid)
        if not row:
            continue
        state = row.get("state_obj") or {}
        title = row.get("title") or state.get("title") or mid
        created = (row.get("created_at") or state.get("created_at") or "")[:16]
        status = STATUS_LABEL.get(row.get("status", ""), row.get("status", ""))
        mode = MODE_LABEL.get(row.get("mode") or state.get("mode", ""), "")
        lines = [f"{idx}. 《{title}》｜{created}｜{mode}｜{status}"]
        motion = row.get("motion") or state.get("motion", "")
        if motion:
            lines.append(f"   动议：{motion[:180]}")
        result = state.get("result", "")
        tally = state.get("tally") or {}
        if result or tally:
            lines.append(
                f"   结论：{result or '未形成结论'}"
                + (
                    f"（赞成 {tally.get('赞成', 0)} / 反对 {tally.get('反对', 0)} / "
                    f"弃权 {tally.get('弃权', 0)}）"
                    if tally
                    else ""
                )
            )
        vote_text = _vote_digest(state)
        if vote_text:
            lines.append(f"   {vote_text}")
        minutes = row.get("minutes") or state.get("minutes") or ""
        if minutes:
            lines.append(f"   纪要摘录：{_plain(minutes, 420)}")
        speeches = [
            t
            for t in state.get("transcript", [])
            if t.get("type") in ("speech", "user_speech", "proposal")
        ][-3:]
        for item in speeches:
            text = _plain(item.get("text", ""), 150)
            if text:
                lines.append(f"   发言·{item.get('name', '议员')}：{text}")
        secretary = state.get("secretariat_docs") or []
        if secretary:
            lines.append(
                "   秘书处文件："
                + "、".join(
                    f"《{d.get('title', '')}》"
                    f"（{d.get('kind_label', '')}，{d.get('status', '')}）"
                    for d in secretary[:4]
                )
            )
        blocks.append("\n".join(lines))

    text = "\n".join(blocks).strip()
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n……（关联会议资料已截断，保留最前面的会议）"
    return text
