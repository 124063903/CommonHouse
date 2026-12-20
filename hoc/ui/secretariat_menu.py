"""秘书处：从主页查阅每场会议的副产物与修订记录。"""

from __future__ import annotations

from rich import box
from rich.markdown import Markdown
from rich.panel import Panel

from .. import export as export_mod
from .. import secretariat
from ..engine import MeetingEngine
from . import widgets as w


def _load_rows(app) -> list[tuple[dict, list[dict], dict]]:
    result = []
    for row in app.storage.list_meetings():
        full = app.storage.get_meeting(row["meeting_id"])
        if not full:
            continue
        state = full.get("state_obj") or {}
        docs = state.get("secretariat_docs") or []
        if docs:
            result.append((row, docs, state))
    return result


def _doc_options(docs: list[dict]) -> list[tuple[str, str]]:
    options = []
    for i, doc in enumerate(docs, 1):
        status = secretariat.STATUS_LABEL.get(doc.get("status", ""), doc.get("status", ""))
        revisions = len(doc.get("revisions") or [])
        options.append(
            (
                doc.get("doc_id", str(i)),
                f"《{doc.get('title', '')}》　{doc.get('kind_label', '')}　"
                f"{status}　修订 {revisions} 次",
            )
        )
    return options


def _view_doc(doc: dict) -> None:
    status = secretariat.STATUS_LABEL.get(doc.get("status", ""), doc.get("status", ""))
    meta = (
        f"[hoc.label]类型[/hoc.label] {doc.get('kind_label', '')}　"
        f"[hoc.label]状态[/hoc.label] {status}　"
        f"[hoc.label]发起[/hoc.label] {doc.get('requested_by', '秘书处')}\n"
        f"[hoc.label]文件[/hoc.label] {doc.get('path') or '（尚未落盘）'}"
    )
    w.console.print(
        Panel(meta, title=f"[hoc.label]秘书处文件 · {doc.get('title', '')}[/hoc.label]",
              border_style="cyan", box=box.ROUNDED, padding=(0, 1))
    )
    content = (doc.get("content") or "").strip()
    if not content:
        if doc.get("status") == "drafting":
            w.info("秘书处还在起草，请稍后再来查看")
        else:
            w.warn(doc.get("error") or "这份文件还没有正文")
        return
    w.console.print(Markdown(content))
    w.pause()


def _view_revisions(doc: dict) -> None:
    revisions = doc.get("revisions") or []
    if not revisions:
        w.info("这份文件还没有修正记录")
        return
    w.simple_table(
        ["时间", "提出人", "修正意见"],
        [
            (
                item.get("at", "-"),
                item.get("by", "-"),
                (item.get("instruction") or "").replace("\n", " ")[:80],
            )
            for item in revisions
        ],
        title=f"《{doc.get('title', '')}》修订记录",
    )
    w.pause()


def _retry_doc(app, meeting_row: dict, doc: dict) -> None:
    row = app.storage.get_meeting(meeting_row["meeting_id"])
    if not row:
        w.error("会议不存在")
        return
    try:
        engine = MeetingEngine.resume(
            app.storage, app.client, app.kb, app.cfg, row, memory=app.memory
        )
        engine.recover_secretariat(app.secretariat)
        updated = engine.retry_secretariat_document(
            app.secretariat, doc.get("doc_id", "")
        )
        with w.console.status("秘书处正在重新起草…"):
            app.secretariat.wait(updated.get("job_id", ""), timeout=90)
            engine.collect_secretariat(app.secretariat)
        w.ok("已提交重新起草；若仍有问题，可再次重试")
    except Exception as exc:
        w.error(f"重试失败：{exc}")


def _doc_detail(app, meeting_row: dict, doc: dict) -> None:
    while True:
        _view_doc_summary(doc)
        choice = w.choose(
            "文书操作",
            [
                ("view", "阅读全文"),
                ("revisions", "查看修正记录"),
                ("export", "复制到 exports/"),
                ("retry", "重新起草（失败/中断时）"),
                ("back", "返回文件列表"),
            ],
        )
        if choice in ("__back__", "back"):
            return
        if choice == "view":
            _view_doc(doc)
        elif choice == "revisions":
            _view_revisions(doc)
        elif choice == "export":
            if not (doc.get("content") or "").strip():
                w.warn("这份文件还没有正文")
                continue
            try:
                path = export_mod.save_secretariat_copy(
                    app.storage.get_meeting(meeting_row["meeting_id"])["state_obj"], doc
                )
                w.ok(f"已复制到：{path}")
            except Exception as exc:
                w.error(f"导出失败：{exc}")
        elif choice == "retry":
            _retry_doc(app, meeting_row, doc)
            full = app.storage.get_meeting(meeting_row["meeting_id"])
            if full:
                state = full.get("state_obj") or {}
                for item in state.get("secretariat_docs") or []:
                    if item.get("doc_id") == doc.get("doc_id"):
                        doc.clear()
                        doc.update(item)
                        break


def _view_doc_summary(doc: dict) -> None:
    status = secretariat.STATUS_LABEL.get(doc.get("status", ""), doc.get("status", ""))
    w.kv_panel(
        f"秘书处文书 · {doc.get('title', '')}",
        [
            ("类型", doc.get("kind_label", "")),
            ("状态", status),
            ("发起", doc.get("requested_by", "秘书处")),
            ("修订", f"{len(doc.get('revisions') or [])} 次"),
            ("文件", doc.get("path") or "（尚未落盘）"),
        ],
    )


def _meeting_docs(app, meeting_row: dict) -> None:
    full = app.storage.get_meeting(meeting_row["meeting_id"])
    if not full:
        w.error("会议不存在")
        return
    state = full.get("state_obj") or {}
    docs = state.get("secretariat_docs") or []
    if not docs:
        w.info("这场会议还没有秘书处文件")
        return
    while True:
        docs = (
            (app.storage.get_meeting(meeting_row["meeting_id"]) or {})
            .get("state_obj", {})
            .get("secretariat_docs", [])
        )
        w.simple_table(
            ["#", "标题", "类型", "状态", "发起", "修订"],
            [
                (
                    str(i),
                    f"《{d.get('title', '')}》",
                    d.get("kind_label", ""),
                    secretariat.STATUS_LABEL.get(d.get("status", ""), d.get("status", "")),
                    d.get("requested_by", "秘书处"),
                    str(len(d.get("revisions") or [])),
                )
                for i, d in enumerate(docs, 1)
            ],
            title=f"会议 · {state.get('title', '')}",
        )
        choice = w.choose("选择文书", _doc_options(docs))
        if choice == "__back__":
            return
        doc = next((d for d in docs if d.get("doc_id") == choice), None)
        if doc:
            _doc_detail(app, meeting_row, doc)


def secretariat_menu(app) -> None:
    while True:
        rows = _load_rows(app)
        w.section("秘书处", "会议结束后自动整理副产物；会中文书也会归档在这里")
        if not rows:
            w.info("还没有秘书处文件。开完一场会议后，秘书处会自动整理执行清单、少数意见与风险备忘。")
            return
        w.simple_table(
            ["#", "会议", "时间", "文件数", "最近更新"],
            [
                (
                    str(i),
                    f"《{row.get('title', '')}》",
                    (row.get("created_at") or "")[:16],
                    str(len(docs)),
                    (row.get("updated_at") or "")[:16],
                )
                for i, (row, docs, _state) in enumerate(rows, 1)
            ],
        )
        choice = w.choose(
            "选择会议",
            [
                (row["meeting_id"], f"《{row.get('title', '')}》　{len(docs)} 份")
                for row, docs, _state in rows
            ],
        )
        if choice == "__back__":
            return
        meeting = next((row for row, _docs, _state in rows if row["meeting_id"] == choice), None)
        if meeting:
            _meeting_docs(app, meeting)
