"""会议秘书处：会中异步起草文书，会后整理会议副产物。

设计要点：
- 文书正文存进会议状态 `secretariat_docs`，Markdown 原文件落到
  `secretariat/<meeting_id>/`，两边都能查看、导出、被议员引用。
- 会中起草使用后台线程，议员和议长可以继续开会；完成结果由主线程
  在安全时机（每次发言后、表决前、结会时）回收到会议状态，避免多线程
  直接写 SQLite。
- 任何文书都可以被议员或用户提出修正；修正记录、提出人和时间都保存在
  `revisions` 里，正文覆盖为最新版本，历史仍可回看。
- 模型不可用时使用本地模板兜底，保证秘书处不会因为断网而没有产出。
"""

from __future__ import annotations

import re
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import config as cfgmod
from .llm import LLMClient

# 文书类型：会中可发起，也可作为会后副产物
KINDS: dict[str, dict[str, str]] = {
    "brief": {
        "label": "会议背景简报",
        "task": "把议题背景、已知事实、争点和需要核实的信息整理成一份简报。",
    },
    "resolution": {
        "label": "决议说明",
        "task": "把动议、辩论中的主要理由、表决结果写成一份正式决议说明。",
    },
    "action": {
        "label": "决议执行清单",
        "task": "把会议结论拆成可执行的行动项，写清责任人、时限、验收标准和依赖。",
    },
    "minority": {
        "label": "争议与少数意见",
        "task": "整理反对票、弃权票、保留意见和尚未解决的分歧，供后续复查。",
    },
    "risk": {
        "label": "风险与待核实事项",
        "task": "列出方案成立的前提、主要风险、待核实信息，以及需要重新开会的条件。",
    },
    "custom": {
        "label": "自定义文书",
        "task": "按发起人的要求起草一份会议文书。",
    },
}

# 会后自动生成的副产物；顺序即展示顺序
AFTER_MEETING_KINDS = ("action", "minority", "risk")

STATUS_LABEL = {
    "drafting": "起草中",
    "ready": "已就绪",
    "amended": "已修正",
    "error": "起草失败",
    "interrupted": "已中断",
}

MODE_TITLES = {
    "life": {
        "action": "决议执行清单",
        "minority": "争议与少数意见备忘录",
        "risk": "后续风险与待核实事项",
    },
    "story": {
        "action": "决议抄本与执行命令",
        "minority": "反对派与保留意见",
        "risk": "后续剧情钩子与隐患",
    },
}


def _now() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _slug(text: str, limit: int = 28) -> str:
    cleaned = re.sub(r"[\\/:*?\"<>|\s]+", "_", text or "document").strip("_")
    return (cleaned or "document")[:limit]


def new_doc(
    meeting_id: str,
    kind: str,
    title: str,
    brief: str,
    requested_by: str,
    requested_by_id: str = "",
) -> dict[str, Any]:
    """创建一份处于“起草中”的秘书处文书。"""
    kind = kind if kind in KINDS else "custom"
    info = KINDS[kind]
    now = _now()
    return {
        "doc_id": f"sec-{uuid.uuid4().hex[:10]}",
        "meeting_id": meeting_id,
        "kind": kind,
        "kind_label": info["label"],
        "kind_task": info["task"],
        "title": (title or info["label"]).strip()[:80],
        "brief": (brief or "").strip()[:2000],
        "requested_by": requested_by or "秘书处",
        "requested_by_id": requested_by_id or "",
        "status": "drafting",
        "content": "",
        "path": "",
        "job_id": "",
        "error": "",
        "revisions": [],
        "created_at": now,
        "updated_at": now,
    }


def docs(state: dict[str, Any]) -> list[dict[str, Any]]:
    return state.setdefault("secretariat_docs", [])


def find_doc(state: dict[str, Any], doc_id: str) -> dict[str, Any] | None:
    for doc in docs(state):
        if doc.get("doc_id") == doc_id:
            return doc
    return None


def doc_file_path(cfg: dict[str, Any], meeting_id: str, doc: dict[str, Any]) -> Path:
    folder = cfgmod.secretariat_dir(cfg) / _slug(meeting_id, 40)
    folder.mkdir(parents=True, exist_ok=True)
    return folder / f"{doc.get('doc_id', 'sec')}_{_slug(doc.get('title', 'document'))}.md"


def after_meeting_title(kind: str, mode: str) -> str:
    return MODE_TITLES.get(mode, MODE_TITLES["life"]).get(
        kind, KINDS.get(kind, KINDS["custom"])["label"]
    )


def after_meeting_specs(mode: str) -> list[tuple[str, str]]:
    return [(kind, after_meeting_title(kind, mode)) for kind in AFTER_MEETING_KINDS]


def _plain(text: str, limit: int = 400) -> str:
    text = (text or "").replace("\r", "").strip()
    text = re.sub(r"^#{1,6}\s*", "", text, flags=re.MULTILINE)
    text = text.replace("**", "").replace("```", "")
    text = re.sub(r"\n{2,}", "\n", text)
    return text[:limit] + ("……" if len(text) > limit else "")


def _vote_lines(state: dict[str, Any]) -> list[str]:
    votes = state.get("votes") or {}
    if not votes:
        return ["- （本场没有表决记录）"]
    return [
        f"- {v.get('name', '议员')}：{v.get('choice', '?')}｜{v.get('reason', '')}"
        for v in votes.values()
    ]


def fallback_document(state: dict[str, Any], doc: dict[str, Any]) -> str:
    """本地模板：模型不可用或返回过短时，保证仍有一份可读文件。"""
    title = doc.get("title") or KINDS.get(doc.get("kind", ""), KINDS["custom"])["label"]
    kind = doc.get("kind", "custom")
    motion = state.get("motion", "")
    result = state.get("result") or "尚未形成结论"
    lines = [
        f"# {title}",
        "",
        "> 由会议秘书处根据本场记录整理，供会议参考；不替代表决文本。",
        "",
    ]
    if kind == "action":
        lines += [
            "## 会议结论",
            "",
            f"- 动议：{motion}",
            f"- 结果：{result}",
            "",
            "## 行动项",
            "",
            "1. 由提案人核对动议原文与最终表决结果，确认执行口径。",
            "2. 补齐每项行动的责任人、完成时限和验收标准；未指定的标为“待定”。",
            "3. 对辩论中提出的前提条件逐项核实，未满足前不启动不可逆动作。",
            "4. 下一次会议复核执行进度；出现重大偏差时提前复会。",
            "",
            "## 待办责任",
            "",
            "- 责任人：待议长或提案人指定",
            "- 复核时间：待定",
        ]
    elif kind == "minority":
        lines += [
            "## 表决分歧",
            "",
            *_vote_lines(state),
            "",
            "## 保留意见",
            "",
            f"- 会议结论为“{result}”，但反对/弃权理由应继续保留在案。",
            "- 对方案前提、成本或执行风险有保留的议员，可在下次会议提交补充材料。",
            "- 本文件不改变已经形成的表决结果。",
        ]
    elif kind == "risk":
        lines += [
            "## 方案成立的前提",
            "",
            f"- 动议：{motion}",
            "- 关键数据、预算来源和执行责任必须可核验。",
            "",
            "## 主要风险",
            "",
            "1. 前提条件未核实，导致执行偏差。",
            "2. 责任人与时限不明确，事项悬空。",
            "3. 外部条件变化，原方案收益下降或成本上升。",
            "",
            "## 待核实事项",
            "",
            "- 预算/资源来源与上限",
            "- 执行责任人与验收标准",
            "- 触发复会或止损的条件",
            "",
            "## 复会条件",
            "",
            "- 关键前提被证伪，或执行出现重大偏差时，应由议长召集复会。",
        ]
    elif kind == "resolution":
        lines += [
            "## 决议",
            "",
            f"本会就“{motion}”进行审议，结论为：**{result}**。",
            "",
            "## 表决",
            "",
            *_vote_lines(state),
            "",
            "## 说明",
            "",
            "本决议说明根据会议记录整理，具体执行以正式纪要及适用规则为准。",
        ]
    elif kind == "brief":
        lines += [
            "## 议题",
            "",
            motion,
            "",
            "## 会议信息",
            "",
            f"- 场景：{state.get('mode', '-')}",
            f"- 阵容：{state.get('council', '-')}",
            f"- 议事规则：{state.get('rule', '-')}",
            "",
            "## 讨论焦点",
            "",
            *[
                f"- {_plain(item.get('text', ''), 120)}"
                for item in (state.get("transcript") or [])
                if item.get("type") in ("speech", "user_speech", "proposal")
            ][-5:],
        ]
    else:
        lines += [
            "## 会议记录",
            "",
            f"- 动议：{motion}",
            f"- 结果：{result}",
            "",
            "## 说明",
            "",
            doc.get("brief") or "按发起人要求整理，具体内容待补充。",
        ]
    if doc.get("brief") and kind != "custom":
        lines += ["", "## 发起人要求", "", doc["brief"]]
    lines += ["", f"_整理时间：{_now()}；状态：本地模板兜底。_"]
    return "\n".join(lines)


def render_docs_for_prompt(
    state: dict[str, Any], max_chars: int = 2600, max_docs: int = 4
) -> str:
    """把已完成的秘书处文书压缩成会议参考资料。"""
    ready = [
        doc
        for doc in docs(state)
        if doc.get("status") in ("ready", "amended") and (doc.get("content") or "").strip()
    ]
    if not ready:
        return ""
    lines = [
        "【本次会议秘书处文件｜可引用、可提出修正】",
        "以下是秘书处根据本会议记录整理的文书。它们不是表决文本；"
        "引用时必须区分“会议已决定”与“秘书处建议/待核实”。",
    ]
    used = 0
    for idx, doc in enumerate(ready[:max_docs], 1):
        body = (doc.get("content") or "").strip()
        remaining = max_chars - used
        if remaining <= 120:
            break
        excerpt = body[:remaining]
        lines.append(
            f"\n{idx}. 《{doc.get('title', '')}》"
            f"（{doc.get('kind_label', '')}｜{STATUS_LABEL.get(doc.get('status', ''), doc.get('status', ''))}"
            f"｜发起：{doc.get('requested_by', '秘书处')}）"
        )
        lines.append(excerpt)
        used += len(excerpt)
    return "\n".join(lines).strip()


@dataclass
class SecretariatJob:
    job_id: str
    meeting_id: str
    doc_id: str
    title: str
    status: str = "running"  # running / done / error
    text: str = ""
    path: str = ""
    error: str = ""
    started_at: str = field(default_factory=_now)
    finished_at: str = ""
    thread: threading.Thread | None = field(default=None, repr=False)


class SecretariatService:
    """后台起草队列；线程只调模型和写文件，不碰数据库。"""

    def __init__(self, client: LLMClient, cfg: dict[str, Any]) -> None:
        self.client = client
        self.cfg = cfg
        self._lock = threading.RLock()
        self._jobs: dict[str, SecretariatJob] = {}

    def start(
        self,
        meeting_id: str,
        doc: dict[str, Any],
        messages: list[dict[str, str]],
        override: dict[str, Any] | None,
        fallback: str,
    ) -> SecretariatJob:
        job = SecretariatJob(
            job_id=f"secjob-{uuid.uuid4().hex[:10]}",
            meeting_id=meeting_id,
            doc_id=doc.get("doc_id", ""),
            title=doc.get("title", ""),
        )
        with self._lock:
            self._jobs[job.job_id] = job
        thread = threading.Thread(
            target=self._run,
            args=(job, doc, messages, dict(override or {}), fallback),
            daemon=True,
            name=f"hoc-secretariat-{job.doc_id}",
        )
        job.thread = thread
        thread.start()
        return job

    def _run(
        self,
        job: SecretariatJob,
        doc: dict[str, Any],
        messages: list[dict[str, str]],
        override: dict[str, Any],
        fallback: str,
    ) -> None:
        text = ""
        error = ""
        try:
            text = (self.client.chat(messages, override) or "").strip()
        except Exception as exc:  # 后台线程绝不能把异常抛给主线程
            error = str(exc)
        if len(text) < 40:
            if not error:
                error = "模型返回内容过短，已使用本地模板"
            text = fallback
        path = ""
        if text.strip():
            try:
                target = doc_file_path(self.cfg, job.meeting_id, doc)
                target.write_text(text, encoding="utf-8")
                path = str(target)
            except OSError as exc:
                error = (error + f"；写入文件失败：{exc}").strip("；")
        with self._lock:
            job.text = text
            job.path = path
            job.error = error
            job.status = "done" if text.strip() else "error"
            job.finished_at = _now()

    def get(self, job_id: str) -> SecretariatJob | None:
        if not job_id:
            return None
        with self._lock:
            return self._jobs.get(job_id)

    def wait(self, job_id: str, timeout: float | None = None) -> SecretariatJob | None:
        job = self.get(job_id)
        if not job:
            return None
        if job.thread:
            job.thread.join(timeout)
        return job

    def poll(self, meeting_id: str = "") -> list[SecretariatJob]:
        with self._lock:
            return [
                job
                for job in self._jobs.values()
                if job.status in ("done", "error")
                and (not meeting_id or job.meeting_id == meeting_id)
            ]

    def revise(
        self,
        messages: list[dict[str, str]],
        override: dict[str, Any] | None,
        fallback: str,
    ) -> tuple[str, str]:
        """同步执行一次修正；修正不追求后台化，才能让议员立刻看到新文本。"""
        try:
            text = (self.client.chat(messages, dict(override or {})) or "").strip()
        except Exception as exc:
            return fallback, str(exc)
        if len(text) < 40:
            return fallback, "模型返回内容过短，已保留原文"
        return text, ""

    @staticmethod
    def write_doc(cfg: dict[str, Any], meeting_id: str, doc: dict[str, Any]) -> str:
        text = (doc.get("content") or "").strip()
        if not text:
            return ""
        target = doc_file_path(cfg, meeting_id, doc)
        target.write_text(text, encoding="utf-8")
        return str(target)
