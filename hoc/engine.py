"""议会会议引擎（v2）。

职责：维护会议状态机（开场 → 附议/提案说明 → 轮流辩论 → 表决 → 结会），
组装上下文，调用 LLM 生成发言/投票/纪要，并把状态随时落库，从而支持暂停与恢复。

设计原则：
- 引擎不认识 rich，也不读 input()；所有输出通过 on_token 回调交给 UI。
- 每完成一个动作就 save()，中断恢复只需要 meetings 表里的一行 state。
- 任何一次 LLM 失败都不让会议崩掉：发言给出降级提示，投票走规则兜底。
- 议事规则（RulePack）决定程序，不决定内容；跨会议记忆通过 MemoryStore 注入。
"""

from __future__ import annotations

import time
import uuid
from typing import Any, Callable

from . import links, prompts, secretariat
from .background import Background
from .knowledge import KnowledgeBase
from .llm import LLMClient, LLMError, parse_second_json, parse_vote_json
from .memory import MemoryStore
from .models import MP
from .rules import RulePack, get_rule, tally as tally_votes
from .storage import Storage

TokenCallback = Callable[[str], None] | None


class MeetingEngine:
    def __init__(
        self,
        storage: Storage,
        client: LLMClient,
        kb: KnowledgeBase,
        state: dict[str, Any],
        mps: list[MP],
        cfg: dict[str, Any],
        memory: MemoryStore | None = None,
    ) -> None:
        self.storage = storage
        self.client = client
        self.kb = kb
        self.cfg = cfg
        self.state = state
        self.mps = {mp.mp_id: mp for mp in mps}
        self.memory = memory
        self.last_error: str | None = None

    # ============================================================ 创建 / 恢复
    @classmethod
    def create(
        cls,
        storage: Storage,
        client: LLMClient,
        kb: KnowledgeBase,
        cfg: dict[str, Any],
        mps: list[MP],
        motion: str,
        mode: str,
        council_name: str,
        total_rounds: int,
        speaker_mode: str = "ai",  # ai / user
        speaker_mp_id: str | None = None,
        title: str | None = None,
        rule: str = "robert",
        threshold: float | None = None,
        memory: MemoryStore | None = None,
        background: Background | None = None,
        profile=None,
        linked_meeting_ids: list[str] | None = None,
    ) -> "MeetingEngine":
        committee = list({mp.mp_id: mp for mp in mps}.values())
        if not committee:
            raise ValueError("这个阵容里还没有议员，请先在阵容管理里添加")
        rule_pack = get_rule(rule)
        if profile is None:
            try:
                profile = storage.get_profile()
            except Exception:
                profile = None
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        state: dict[str, Any] = {
            "meeting_id": f"mt-{uuid.uuid4().hex[:10]}",
            "title": title or motion.strip()[:24],
            "motion": motion.strip(),
            "motion_original": motion.strip(),
            "mode": mode,
            "council": council_name,
            "background_id": background.bg_id if background else "",
            "background_name": background.name if background else "",
            "background_text": background.render_text() if background else "",
            "profile_name": profile.name if profile else "",
            "profile_text": profile.render_text() if profile else "",
            "linked_meeting_ids": [],
            "linked_meeting_snapshot": [],
            "secretariat_docs": [],
            "rule": rule_pack.key,
            "threshold": float(threshold if threshold else rule_pack.vote_threshold),
            "speaker_mode": speaker_mode,
            "speaker_mp_id": speaker_mp_id or committee[0].mp_id,
            "phase": "opening",
            "round": 1,
            "total_rounds": max(1, int(total_rounds)),
            "order": [mp.mp_id for mp in committee],
            "cursor": 0,
            "transcript": [],
            "votes": {},
            "user_notes": [],
            "seconding": {},
            "amendments": [],
            "tally": {},
            "result": "",
            "minutes": "",
            "created_at": now,
            "updated_at": now,
        }
        state["linked_meeting_ids"] = links.normalize_ids(
            storage, linked_meeting_ids, exclude=state["meeting_id"]
        )
        state["linked_meeting_snapshot"] = links.snapshot(
            storage, state["linked_meeting_ids"], exclude=state["meeting_id"]
        )
        engine = cls(storage, client, kb, state, mps, cfg, memory)
        engine.save("running")
        return engine

    @classmethod
    def resume(
        cls,
        storage: Storage,
        client: LLMClient,
        kb: KnowledgeBase,
        cfg: dict[str, Any],
        meeting_row: dict[str, Any],
        memory: MemoryStore | None = None,
    ) -> "MeetingEngine":
        state = meeting_row.get("state_obj") or {}
        ids = list(state.get("order") or [])
        mps = [mp for mp in (storage.get_mp(i) for i in ids) if mp]
        if not mps:  # 议员被删过：按原阵容重建，阵容也没了再用全部议员
            mps = storage.council_mps(state.get("council", "")) or storage.list_mps()
            state["order"] = [mp.mp_id for mp in mps]
            state["cursor"] = 0
        if not state.get("order"):
            state["order"] = [mp.mp_id for mp in mps]
        state.setdefault("transcript", [])
        state.setdefault("votes", {})
        state.setdefault("user_notes", [])
        state.setdefault("seconding", {})
        state.setdefault("amendments", [])
        state.setdefault("rule", "robert")
        state.setdefault("background_id", "")
        state.setdefault("background_name", "")
        state.setdefault("background_text", "")
        state.setdefault("profile_name", "")
        state.setdefault("profile_text", "")
        state.setdefault("linked_meeting_ids", [])
        state.setdefault("linked_meeting_snapshot", [])
        state.setdefault("secretariat_docs", [])
        if state["linked_meeting_ids"] and not state["linked_meeting_snapshot"]:
            state["linked_meeting_snapshot"] = links.snapshot(
                storage, state["linked_meeting_ids"], state.get("meeting_id", "")
            )
        state.setdefault("motion_original", state.get("motion", ""))
        state.setdefault("threshold", get_rule(state["rule"]).vote_threshold)
        return cls(storage, client, kb, state, mps, cfg, memory)

    # ============================================================ 基础属性
    @property
    def committee(self) -> list[MP]:
        return [self.mps[i] for i in self.state["order"] if i in self.mps]

    @property
    def speaker_mp(self) -> MP | None:
        return self.mps.get(self.state.get("speaker_mp_id") or "")

    @property
    def speaker_is_user(self) -> bool:
        return self.state.get("speaker_mode") == "user"

    @property
    def finished(self) -> bool:
        return self.state.get("phase") == "closed"

    @property
    def rule(self) -> RulePack:
        return get_rule(self.state.get("rule"))

    @property
    def threshold(self) -> float:
        return float(self.state.get("threshold") or self.rule.vote_threshold)

    def speaker_llm(self) -> dict[str, Any]:
        mp = self.speaker_mp
        return dict(mp.llm) if mp else {}

    # ============================================================ 持久化
    def save(self, status: str = "running") -> None:
        self.state["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        minutes = self.state.get("minutes") or ""
        self.storage.save_meeting(self.state, status, minutes)

    def pause(self) -> None:
        self.save("paused")

    # ------------------------------------------------------------ 关联会议
    def set_linked_meetings(self, ids: list[str] | None) -> list[str]:
        """更新关联列表，只改内存状态；调用方随后 save() 决定状态。"""
        cleaned = links.normalize_ids(
            self.storage, ids, exclude=self.state.get("meeting_id", "")
        )
        self.state["linked_meeting_ids"] = cleaned
        self.state["linked_meeting_snapshot"] = links.snapshot(
            self.storage, cleaned, exclude=self.state.get("meeting_id", "")
        )
        return cleaned

    def linked_reference(self, max_chars: int = 2600) -> str:
        return links.render_reference(
            self.storage,
            self.state.get("linked_meeting_ids") or [],
            self.state.get("meeting_id", ""),
            max_chars=max_chars,
        )

    # ------------------------------------------------------------ 秘书处
    @property
    def secretariat_docs(self) -> list[dict[str, Any]]:
        return self.state.setdefault("secretariat_docs", [])

    def _meeting_status(self) -> str:
        phase = self.state.get("phase")
        if phase == "closed":
            return "finished"
        if phase == "paused":
            return "paused"
        return "running"

    def secretariat_context(self) -> str:
        """给秘书处写文书用的会议上下文，压缩到可放进 prompt 的长度。"""
        state = self.state
        parts = [
            f"会议：{state.get('title', '')}",
            f"动议：{state.get('motion', '')}",
            f"场景：{prompts.MODE_LABELS.get(state.get('mode', ''), state.get('mode', ''))}",
            f"议事规则：{self.rule.name}（{self.threshold:.0%} 通过）",
            f"表决结果：{state.get('result') or '尚未形成结论'}",
            "",
            "【辩论记录】",
            prompts.format_transcript(state.get("transcript") or [], limit=10, max_chars=350),
            "",
            "【投票明细】",
            "\n".join(
                f"- {v.get('name', '议员')}：{v.get('choice', '?')}｜{v.get('reason', '')}"
                for v in (state.get("votes") or {}).values()
            )
            or "- （无）",
        ]
        minutes = (state.get("minutes") or "").strip()
        if minutes:
            parts += ["", "【纪要摘录】", minutes[:900]]
        if state.get("background_text"):
            parts += ["", "【会议背景】", state["background_text"][:900]]
        if state.get("profile_text"):
            parts += ["", "【用户档案】", state["profile_text"][:700]]
        linked = self.linked_reference(1000)
        if linked:
            parts += ["", linked]
        existing = self.secretariat_reference(1000)
        if existing:
            parts += ["", existing]
        return "\n".join(parts)

    def secretariat_reference(self, max_chars: int | None = None) -> str:
        limit = int(
            max_chars
            if max_chars is not None
            else (self.cfg.get("secretariat", {}) or {}).get("inject_chars", 2600)
        )
        return secretariat.render_docs_for_prompt(self.state, max_chars=limit)

    def _secretariat_override(self, override: dict[str, Any] | None) -> dict[str, Any]:
        result = dict(override or {})
        cap = int((self.cfg.get("secretariat", {}) or {}).get("timeout", 60))
        try:
            result["timeout"] = min(int(result.get("timeout", cap)), cap)
        except (TypeError, ValueError):
            result["timeout"] = cap
        try:
            result["max_tokens"] = max(int(result.get("max_tokens", 1800)), 1800)
        except (TypeError, ValueError):
            result["max_tokens"] = 1800
        return result

    def _secretariat_messages(self, doc: dict[str, Any]) -> list[dict[str, str]]:
        return [
            {
                "role": "system",
                "content": prompts.secretariat_system_prompt(self.state.get("mode", "life")),
            },
            {
                "role": "user",
                "content": prompts.secretariat_draft_prompt(
                    self.state, doc, self.secretariat_context()
                ),
            },
        ]

    def _launch_secretariat(
        self,
        service: secretariat.SecretariatService,
        doc: dict[str, Any],
        override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        job = service.start(
            self.state.get("meeting_id", ""),
            doc,
            self._secretariat_messages(doc),
            self._secretariat_override(override),
            secretariat.fallback_document(self.state, doc),
        )
        doc["job_id"] = job.job_id
        doc["path"] = str(
            secretariat.doc_file_path(self.cfg, self.state.get("meeting_id", ""), doc)
        )
        return doc

    def start_secretariat(
        self,
        service: secretariat.SecretariatService,
        kind: str,
        title: str,
        brief: str = "",
        requested_by: str = "秘书处",
        requested_by_id: str = "",
        override: dict[str, Any] | None = None,
        status: str | None = None,
    ) -> dict[str, Any]:
        """发起一份异步文书；立即返回，正文由后台线程写入。"""
        doc = secretariat.new_doc(
            self.state.get("meeting_id", ""),
            kind,
            title,
            brief,
            requested_by,
            requested_by_id,
        )
        self.secretariat_docs.append(doc)
        self.save(status or self._meeting_status())
        try:
            self._launch_secretariat(service, doc, override)
        except Exception as exc:
            doc["status"] = "error"
            doc["error"] = f"启动起草失败：{exc}"
        doc["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save(status or self._meeting_status())
        return doc

    def collect_secretariat(
        self, service: secretariat.SecretariatService | None
    ) -> list[dict[str, Any]]:
        """把后台线程已完成的结果回收到会议状态；只能由主线程调用。"""
        if not service:
            return []
        changed: list[dict[str, Any]] = []
        for doc in self.secretariat_docs:
            if doc.get("status") != "drafting":
                continue
            job = service.get(doc.get("job_id", ""))
            if not job or job.status == "running":
                continue
            doc["content"] = job.text
            doc["path"] = job.path or doc.get("path", "")
            doc["error"] = job.error
            doc["status"] = "ready" if job.text.strip() else "error"
            doc["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            changed.append(doc)
        if changed:
            self.save(self._meeting_status())
        return changed

    def recover_secretariat(
        self, service: secretariat.SecretariatService | None
    ) -> list[dict[str, Any]]:
        """进程重启后，把失去后台任务的“起草中”文书标为中断，允许重试。"""
        changed: list[dict[str, Any]] = []
        for doc in self.secretariat_docs:
            if doc.get("status") != "drafting":
                continue
            job = service.get(doc.get("job_id", "")) if service else None
            if job:
                continue
            doc["status"] = "interrupted"
            doc["error"] = "上次运行中断，可在秘书处重试"
            doc["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
            changed.append(doc)
        if changed:
            self.save(self._meeting_status())
        return changed

    def retry_secretariat_document(
        self,
        service: secretariat.SecretariatService,
        doc_id: str,
        override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        doc = secretariat.find_doc(self.state, doc_id)
        if not doc:
            raise ValueError("秘书处文书不存在")
        doc["status"] = "drafting"
        doc["error"] = ""
        doc["job_id"] = ""
        doc["updated_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        self.save(self._meeting_status())
        self._launch_secretariat(service, doc, override)
        self.save(self._meeting_status())
        return doc

    def apply_secretariat_revision(
        self,
        service: secretariat.SecretariatService,
        doc_id: str,
        instruction: str,
        by_name: str,
        by_id: str = "",
        override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """提出修正案：让秘书处按意见重写全文，并保留修订记录。"""
        doc = secretariat.find_doc(self.state, doc_id)
        if not doc:
            raise ValueError("秘书处文书不存在")
        if not (doc.get("content") or "").strip():
            raise ValueError("这份文书还没有正文，不能修正")
        instruction = (instruction or "").strip()
        if not instruction:
            raise ValueError("修正意见不能为空")
        messages = [
            {
                "role": "system",
                "content": prompts.secretariat_system_prompt(self.state.get("mode", "life")),
            },
            {
                "role": "user",
                "content": prompts.secretariat_revision_prompt(
                    doc, instruction, by_name, self.secretariat_context()
                ),
            },
        ]
        old = doc["content"]
        text, error = service.revise(
            messages, self._secretariat_override(override), old
        )
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        doc.setdefault("revisions", []).append(
            {
                "by": by_name,
                "by_id": by_id,
                "at": now,
                "instruction": instruction,
                "before": old,
                "error": error,
            }
        )
        doc["content"] = text
        doc["status"] = "amended"
        doc["error"] = error
        doc["updated_at"] = now
        try:
            doc["path"] = secretariat.SecretariatService.write_doc(
                self.cfg, self.state.get("meeting_id", ""), doc
            ) or doc.get("path", "")
        except OSError as exc:
            doc["error"] = (doc.get("error", "") + f"；写入文件失败：{exc}").strip("；")
        self.save(self._meeting_status())
        return doc

    def set_secretariat_content(
        self, doc_id: str, content: str, by_name: str = "用户", by_id: str = ""
    ) -> dict[str, Any]:
        """用户直接改全文（不走模型）。"""
        doc = secretariat.find_doc(self.state, doc_id)
        if not doc:
            raise ValueError("秘书处文书不存在")
        content = (content or "").strip()
        if not content:
            raise ValueError("正文不能为空")
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        doc.setdefault("revisions", []).append(
            {
                "by": by_name,
                "by_id": by_id,
                "at": now,
                "instruction": "直接编辑全文",
                "before": doc.get("content", ""),
            }
        )
        doc["content"] = content
        doc["status"] = "amended"
        doc["updated_at"] = now
        doc["path"] = secretariat.SecretariatService.write_doc(
            self.cfg, self.state.get("meeting_id", ""), doc
        ) or doc.get("path", "")
        self.save(self._meeting_status())
        return doc

    def generate_secretariat_bundle(
        self, service: secretariat.SecretariatService
    ) -> list[dict[str, Any]]:
        """结会后自动整理副产物；已有同类型完成文书的跳过。"""
        existing = {
            doc.get("kind"): doc
            for doc in self.secretariat_docs
            if doc.get("kind") in secretariat.AFTER_MEETING_KINDS
            and doc.get("status") in ("ready", "amended")
        }
        created: list[dict[str, Any]] = []
        for kind, title in secretariat.after_meeting_specs(self.state.get("mode", "life")):
            if kind in existing:
                continue
            doc = self.start_secretariat(
                service,
                kind,
                title,
                "会议结束后，由秘书处自动整理本场副产物，供归档与下次会议参考。",
                requested_by="秘书处",
                status="finished",
            )
            created.append(doc)
        timeout = int((self.cfg.get("secretariat", {}) or {}).get("timeout", 60)) * 2 + 10
        for doc in created:
            service.wait(doc.get("job_id", ""), timeout=timeout)
            self.collect_secretariat(service)
        return [
            doc
            for doc in self.secretariat_docs
            if doc.get("kind") in secretariat.AFTER_MEETING_KINDS
        ]

    def close(self) -> list[tuple[str, str, int]]:
        """结会并写入跨会议记忆，返回 [(议员名, 立场, 要点数)]。"""
        self.state["phase"] = "closed"
        self.save("finished")
        recorded: list[tuple[str, str, int]] = []
        mem_cfg = self.cfg.get("memory", {}) or {}
        if not self.memory or not mem_cfg.get("enabled", True):
            return recorded
        for mp in self.committee:
            try:
                entry = self.memory.record_meeting(mp, self.state)
            except Exception:
                continue
            if entry:
                recorded.append((mp.name, entry["stance"], len(entry["points"])))
        return recorded

    # ============================================================ 记录
    def _append(
        self,
        kind: str,
        text: str,
        mp: MP | None = None,
        round_no: int | None = None,
    ) -> None:
        item = {
            "type": kind,
            "mp_id": mp.mp_id if mp else "speaker",
            "name": mp.name if mp else "议长",
            "text": text.strip(),
            "round": round_no if round_no is not None else self.state.get("round", 1),
            "ts": time.strftime("%H:%M:%S"),
        }
        self.state["transcript"].append(item)
        self.storage.add_speech(
            self.state["meeting_id"],
            item["mp_id"],
            item["name"],
            item["round"],
            kind,
            item["text"],
        )
        self.save("running")

    def interject(self, text: str) -> None:
        """用户中途插话：进入后续 prompt 的补充说明。"""
        self.state.setdefault("user_notes", []).append(text.strip())
        self._append("user", f"（插话）{text.strip()}")
        self.save("running")

    def apply_amendment(self, text: str, by: str | MP = "用户议员") -> None:
        """提交修正案：改写动议文本并重新从第 1 轮辩论开始。"""
        text = text.strip()
        if not text:
            return
        by_id = by.mp_id if isinstance(by, MP) else ""
        by_name = by.name if isinstance(by, MP) else str(by)
        original = self.state.get("motion_original") or self.state.get("motion", "")
        self.state["amendments"].append(
            {"text": text, "by": by_name, "by_id": by_id, "ts": time.strftime("%H:%M:%S")}
        )
        self.state["motion"] = f"{original}（修正案：{text}）"
        self.state["round"] = 1
        self.state["cursor"] = 0
        self.state["votes"] = {}
        self._append("amendment", f"修正案（{by_name}）：{text}")
        if self.state.get("phase") != "debate":
            self.state["phase"] = "debate"
        self.save("running")

    # ============================================================ 记忆
    def _memory_block(self, mp: MP) -> str:
        mem_cfg = self.cfg.get("memory", {}) or {}
        if not self.memory or not mem_cfg.get("enabled", True):
            return ""
        try:
            return self.memory.render_prompt(
                mp.mp_id,
                self.state.get("motion", ""),
                int(mem_cfg.get("inject_entries", 3)),
            )
        except Exception:
            return ""

    # ============================================================ 检索
    def _retrieve(self, mp: MP | None = None, extra: str = "") -> list[dict[str, Any]]:
        scopes = ["global"]
        if mp:
            scopes.append(mp.mp_id)
        query = " ".join(
            [self.state.get("motion", ""), extra]
            + self.state.get("user_notes", [])[-3:]
        )
        try:
            return self.kb.search(query, scopes)
        except Exception:
            return []

    # ============================================================ 内部调用
    def _call(
        self,
        messages: list[dict[str, str]],
        override: dict[str, Any],
        on_token: TokenCallback,
        fallback: str,
    ) -> str:
        profile = (self.state.get("profile_text") or "").strip()
        background = (self.state.get("background_text") or "").strip()
        linked = self.linked_reference()
        secretary = self.secretariat_reference()
        extra = "\n\n".join(
            part for part in (profile, background, linked, secretary) if part
        )
        if extra:
            notes = []
            if profile or background:
                notes.append(
                    "以上用户档案与背景为既定设定：可以引用、可以讨论其后果，"
                    "但不得否认或与之矛盾；档案中没有的信息不要替用户编造。"
                )
            if linked:
                notes.append(
                    "关联会议资料只是参考先例，不得混为本次会议已经发生的发言或表决。"
                )
            if secretary:
                notes.append(
                    "以上秘书处文件是会议材料，可以引用、可以提出修正；"
                    "其中“建议/待核实”部分不得当成会议已经表决的结论。"
                )
            messages = [dict(m) for m in messages]
            if messages and messages[0].get("role") == "system":
                messages[0]["content"] = (
                    messages[0].get("content", "")
                    + "\n\n"
                    + extra
                    + "\n\n"
                    + "\n".join(notes)
                )
            else:
                messages.insert(
                    0,
                    {"role": "system", "content": extra + "\n\n" + "\n".join(notes)},
                )
        parts: list[str] = []
        try:
            if on_token is None:
                text = self.client.chat(messages, override)
                return text or fallback
            for piece in self.client.stream(messages, override):
                parts.append(piece)
                on_token(piece)
            text = "".join(parts).strip()
            return text or fallback
        except LLMError as exc:
            self.last_error = str(exc)
            if parts:  # 已经流出的内容保留，避免用户看到半截消失
                return "".join(parts).strip() + "\n\n（发言被中断：模型调用异常）"
            return fallback
        except KeyboardInterrupt:
            raise  # 打断交给 UI 处理（保存会议）
        except Exception as exc:  # 兜底，绝不让会议崩
            self.last_error = str(exc)
            return fallback

    # ============================================================ 议长环节
    def stream_opening(self, on_token: TokenCallback = None) -> str:
        if self.speaker_is_user:
            return ""
        names = [mp.name for mp in self.committee]
        prompt = prompts.speaker_opening_prompt(
            self.state["motion"],
            self.state["mode"],
            names,
            self.state["total_rounds"],
            self.rule,
            f"{self.threshold:.0%}",
        )
        fallback = (
            f"本次会议依据《{self.rule.name}》召开。动议为「{self.state['motion']}」。"
            f"出席议员：{'、'.join(names)}。"
            f"议程：{self.state['total_rounds']} 轮辩论后表决，{self.threshold:.0%} 通过。"
            f"请 {names[0]} 议员先发言。"
        )
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.speaker_system_prompt(self.state["mode"], self.rule),
                },
                {"role": "user", "content": prompt},
            ],
            self.speaker_llm(),
            on_token,
            fallback,
        )
        self._append("speaker", text)
        self.state["phase"] = (
            "seconding"
            if self.rule.require_second
            else ("proposal" if self.rule.needs_proposal_statement else "debate")
        )
        self.save("running")
        return text

    def stream_proposal_statement(self, on_token: TokenCallback = None) -> str:
        """北京议事规则：提案人先作说明。"""
        proposer = self.committee[0]
        self.state["phase"] = "proposal"
        self.save("running")
        prompt = prompts.proposal_statement_prompt(
            proposer, self.state["motion"], self.state["mode"], self.rule
        )
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.mp_system_prompt(
                        proposer, self.state["mode"], self._memory_block(proposer)
                    ),
                },
                {"role": "user", "content": prompt},
            ],
            dict(proposer.llm),
            on_token,
            f"（提案说明未能生成）本动议由{proposer.name}提出：{self.state['motion']}。",
        )
        self._append("proposal", text, proposer)
        return text

    def collect_seconds(
        self, on_result: Callable[[MP, dict[str, Any]], None] | None = None
    ) -> dict[str, Any]:
        """罗伯特议事规则：逐人询问是否附议。"""
        self.state["phase"] = "seconding"
        self.save("running")
        results: list[dict[str, Any]] = []
        for mp in self.committee:
            second = False
            reason = ""
            raw = self._call(
                [
                    {
                        "role": "system",
                        "content": prompts.mp_system_prompt(
                            mp, self.state["mode"], self._memory_block(mp)
                        ),
                    },
                    {
                        "role": "user",
                        "content": prompts.seconding_user_prompt(
                            mp, self.state["motion"], self.state["mode"]
                        ),
                    },
                ],
                dict(mp.llm),
                None,
                "",
            )
            parsed = parse_second_json(raw)
            if parsed:
                second, reason = parsed
            else:
                hit = mp.red_line_hit(self.state["motion"])
                second = hit is None and mp.vote_bias >= 0.35
                reason = (
                    f"触及红线：{hit}"
                    if hit
                    else "按信条判断值得进入讨论（模型未返回有效附议）"
                )
            record = {"name": mp.name, "second": second, "reason": reason or "-"}
            results.append(record)
            if on_result:
                on_result(mp, record)

        seconds = [r for r in results if r["second"]]
        passed = len(seconds) >= self.rule.second_min
        self.state["seconding"] = {"passed": passed, "results": results}
        if not passed:
            self.state["result"] = "动议未获附议，不成立"
            self.state["tally"] = {}
            self.state["phase"] = "closed"
            self.save("finished")
        else:
            self.state["phase"] = "proposal" if self.rule.needs_proposal_statement else "debate"
            self.save("running")
        return self.state["seconding"]

    def stream_round_summary(self, on_token: TokenCallback = None) -> str:
        if self.speaker_is_user:
            return ""
        prompt = prompts.speaker_stage_prompt(
            self.state["motion"],
            "debate",
            self.state["round"],
            self.state["total_rounds"],
            self.state["transcript"],
            self.rule,
        )
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.speaker_system_prompt(self.state["mode"], self.rule),
                },
                {"role": "user", "content": prompt},
            ],
            self.speaker_llm(),
            on_token,
            f"第 {self.state['round']} 轮辩论结束，现进入下一轮。",
        )
        self._append("speaker", text)
        return text

    # ============================================================ 辩论
    def next_speaker(self) -> MP | None:
        """按 order 轮转取下一位；一轮走完返回 None（由 UI 决定推进还是表决）。"""
        if self.state.get("phase") not in ("debate",):
            return None
        order = self.state["order"]
        cursor = int(self.state.get("cursor", 0))
        if cursor >= len(order):
            return None
        mp = self.mps.get(order[cursor])
        if mp is None:
            self.state["cursor"] = cursor + 1
            return self.next_speaker()
        return mp

    def consume_speaker(self) -> None:
        self.state["cursor"] = int(self.state.get("cursor", 0)) + 1
        self.save("running")

    def advance_round(self) -> bool:
        """推进到下一轮；没有下一轮则进入表决阶段。"""
        if self.state["round"] >= self.state["total_rounds"]:
            self.state["phase"] = "voting"
        else:
            self.state["round"] += 1
            self.state["cursor"] = 0
        self.save("running")
        return self.state["phase"] == "debate"

    def round_finished(self) -> bool:
        return int(self.state.get("cursor", 0)) >= len(self.state["order"])

    def stream_speech(self, mp: MP, on_token: TokenCallback = None) -> str:
        snippets = self._retrieve(
            mp,
            extra=prompts.format_transcript(
                self.state["transcript"], limit=2, max_chars=200
            ),
        )
        user_prompt = prompts.speech_user_prompt(
            mp,
            self.state["motion"],
            self.state["mode"],
            self.state.get("round", 1),
            self.state.get("total_rounds", 1),
            self.state["transcript"],
            snippets,
            self.state.get("user_notes", []),
            int(self.cfg.get("council", {}).get("context_speeches", 6)),
            int(self.cfg.get("council", {}).get("speech_max_chars", 600)),
            self.rule,
            self.rule.stage_hints.get("debate", ""),
        )
        fallback = (
            f"（模型暂时不可用，{mp.name} 未能在本轮展开论述。"
            f"按既定立场，本议员倾向于{'支持' if mp.vote_bias >= 0.5 else '审慎对待'}该动议。）"
        )
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.mp_system_prompt(
                        mp, self.state["mode"], self._memory_block(mp)
                    ),
                },
                {"role": "user", "content": user_prompt},
            ],
            dict(mp.llm),
            on_token,
            fallback,
        )
        mp.remember(self.state["meeting_id"], self.state["motion"], text)
        self.storage.save_mp(mp)
        self._append("speech", text, mp)
        return text

    def user_speech(self, text: str, name: str = "你（议员）") -> None:
        item = {
            "type": "user_speech",
            "mp_id": "user",
            "name": name,
            "text": text.strip(),
            "round": self.state.get("round", 1),
            "ts": time.strftime("%H:%M:%S"),
        }
        self.state["transcript"].append(item)
        self.storage.add_speech(
            self.state["meeting_id"], "user", name, item["round"], "user_speech", text
        )
        self.save("running")

    # ============================================================ 表决
    def cast_vote(self, mp: MP, use_llm: bool = True) -> dict[str, Any]:
        choice, reason = "", ""
        if use_llm:
            snippets = self._retrieve(mp)
            prompt = prompts.vote_user_prompt(
                mp,
                self.state["motion"],
                self.state["transcript"],
                snippets,
                int(self.cfg.get("council", {}).get("context_speeches", 6)),
                self.rule,
            )
            raw = self._call(
                [
                    {
                        "role": "system",
                        "content": prompts.mp_system_prompt(
                            mp, self.state["mode"], self._memory_block(mp)
                        ),
                    },
                    {"role": "user", "content": prompt},
                ],
                dict(mp.llm),
                None,
                "",
            )
            parsed = parse_vote_json(raw)
            if parsed:
                choice, reason = parsed

        if not choice:
            hit = mp.red_line_hit(self.state["motion"])
            if hit:
                choice, reason = "反对", f"触及红线：{hit}"
            else:
                choice = "赞成" if mp.vote_bias >= 0.5 else "反对"
                reason = "按信条与表决倾向推定（模型未给出有效表决）"
        vote = {"name": mp.name, "choice": choice, "reason": reason or "-"}
        self.state["votes"][mp.mp_id] = vote
        self.storage.add_vote(
            self.state["meeting_id"], mp.mp_id, mp.name, choice, vote["reason"]
        )
        self.save("running")
        return vote

    def vote_all(
        self, on_vote: Callable[[MP, dict[str, Any]], None] | None = None
    ) -> dict[str, dict[str, Any]]:
        self.state["phase"] = "voting"
        self.save("running")
        for mp in self.committee:
            vote = self.cast_vote(mp)
            if on_vote:
                on_vote(mp, vote)
        return self.state["votes"]

    def tally(self, votes: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
        return tally_votes(votes or self.state["votes"], self.rule, self.threshold)

    # ============================================================ 结会
    def stream_closing(self, on_token: TokenCallback = None) -> str:
        summary = self.tally()
        self.state["tally"] = summary["counts"]
        self.state["result"] = summary["result"]
        if self.speaker_is_user:
            return summary["result"]
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.speaker_system_prompt(self.state["mode"], self.rule),
                },
                {
                    "role": "user",
                    "content": prompts.speaker_closing_prompt(
                        self.state["motion"],
                        self.state["transcript"],
                        self.state["votes"],
                        self.rule,
                        summary,
                    ),
                },
            ],
            self.speaker_llm(),
            on_token,
            f"表决结果：赞成 {summary['counts']['赞成']} 票，反对 {summary['counts']['反对']} 票，"
            f"弃权 {summary['counts']['弃权']} 票。{summary['result']}。",
        )
        self._append("speaker", text)
        return text

    def build_minutes(self, on_token: TokenCallback = None) -> str:
        """让议长模型写纪要；失败时用本地模板保底。"""
        summary = self.tally()
        self.state["tally"] = summary["counts"]
        self.state["result"] = summary["result"]
        prompt = prompts.minutes_prompt(
            self.state["motion"],
            self.state["mode"],
            self.state["transcript"],
            self.state["votes"],
            summary["counts"],
            summary["result"],
            self.rule,
            self.threshold,
        )
        fallback = self._fallback_minutes(summary)
        text = self._call(
            [
                {
                    "role": "system",
                    "content": prompts.speaker_system_prompt(self.state["mode"], self.rule),
                },
                {"role": "user", "content": prompt},
            ],
            self.speaker_llm(),
            on_token,
            fallback,
        )
        if len(text.strip()) < 60:  # 模型没给出成篇纪要时用本地模板
            text = fallback
        self.state["minutes"] = text
        self.save("running")
        return text

    def _fallback_minutes(self, summary: dict[str, Any]) -> str:
        lines = [
            f"# 会议纪要：{self.state['title']}",
            "",
            f"- 时间：{self.state['created_at']}",
            f"- 场景：{prompts.MODE_LABELS.get(self.state['mode'], self.state['mode'])}",
            f"- 议事规则：{self.rule.name}（{self.threshold:.0%} 通过）",
            f"- 阵容：{self.state['council']}",
            f"- 动议：{self.state['motion']}",
            "",
            "## 辩论记录",
            "",
        ]
        for item in self.state["transcript"]:
            if item["type"] in prompts.SPEECH_TYPES:
                prefix = "提案人" if item["type"] == "proposal" else item["name"]
                lines.append(f"**[第{item['round']}轮] {prefix}**：{item['text']}")
                lines.append("")
        lines += ["## 表决结果", ""]
        if not self.state["votes"] and self.state.get("result"):
            lines.append(self.state["result"])
        for vote in self.state["votes"].values():
            lines.append(f"- {vote['name']}：{vote['choice']}｜{vote['reason']}")
        counts = summary["counts"]
        lines += [
            "",
            f"赞成 {counts['赞成']} / 反对 {counts['反对']} / 弃权 {counts['弃权']}，"
            f"**{summary['result']}**。",
        ]
        return "\n".join(lines)

    def finish(self) -> None:
        if not self.state.get("minutes"):
            self.build_minutes()
        self.close()
