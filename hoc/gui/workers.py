"""把阻塞的业务调用放进 QThread，保持界面响应。

会议线程支持：
- 一键自动推进；
- 手动逐步（每段发言后等待 UI 指令）；
- 会中插话、本人发言、修正案、暂停、立即表决、关联会议、秘书处；
- 从数据库恢复暂停会议。

所有引擎调用都只在会议线程里发生，UI 通过队列发送指令，避免 Qt 控件和
sqlite 连接被两个线程同时操作。
"""

from __future__ import annotations

import copy
import queue
import traceback
from typing import Any, Callable

from PySide6.QtCore import QThread, Signal

from .. import secretariat
from ..chat import ChatService
from ..engine import MeetingEngine
from ..learning import MPLearner
from ..models import MP
from ..research import ResearchAgent
from ..skills import MPAgent


class FunctionWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, func: Callable, *args, parent=None, **kwargs):
        super().__init__(parent)
        self.func = func
        self.args = args
        self.kwargs = kwargs

    def run(self):
        try:
            self.done.emit(self.func(*self.args, **self.kwargs))
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=4)}")


class ChatWorker(QThread):
    token = Signal(str)
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, service: ChatService, mp: MP, chat: dict[str, Any], text: str, parent=None):
        super().__init__(parent)
        self.service = service
        self.mp = mp
        self.chat = chat
        self.text = text

    def run(self):
        try:
            reply = self.service.send(self.mp, self.chat, self.text, on_token=self.token.emit)
            self.done.emit(reply)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=4)}")


class AgentWorker(QThread):
    token = Signal(str)
    progress = Signal(str, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, agent: MPAgent, mp: MP, skill_key: str, task: str, attach_path: str | None = None, parent=None):
        super().__init__(parent)
        self.agent = agent
        self.mp = mp
        self.skill_key = skill_key
        self.task = task
        self.attach_path = attach_path

    def run(self):
        try:
            art = self.agent.run(
                self.mp,
                self.skill_key,
                self.task,
                attach_path=self.attach_path,
                stream_cb=self.token.emit,
                progress_cb=lambda kind, msg: self.progress.emit(kind, msg),
                save=True,
            )
            self.done.emit(art)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=4)}")


class LearnWorker(QThread):
    progress = Signal(str, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, learner: MPLearner, mp: MP, topic: str, parent=None):
        super().__init__(parent)
        self.learner = learner
        self.mp = mp
        self.topic = topic

    def run(self):
        try:
            result = self.learner.learn(
                self.mp, self.topic, on_step=lambda kind, msg: self.progress.emit(kind, msg)
            )
            self.done.emit(result)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=4)}")


class ResearchWorker(QThread):
    """ReAct 调研线程：完整轨迹实时回传，不阻塞界面。"""

    progress = Signal(str, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, client, cfg, topic: str, parent=None):
        super().__init__(parent)
        self.client = client
        self.cfg = cfg
        self.topic = topic

    def run(self):
        try:
            agent = ResearchAgent(
                self.client,
                self.cfg,
                on_step=lambda kind, msg: self.progress.emit(kind, msg),
            )
            self.done.emit(agent.run(self.topic))
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=6)}")


class CrawlWorker(QThread):
    progress = Signal(int, int, str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, url: str, cfg: dict[str, Any], max_pages: int, parent=None):
        super().__init__(parent)
        self.url = url
        self.cfg = cfg
        self.max_pages = max_pages

    def run(self):
        try:
            from ..crawler import crawl

            crawler_cfg = self.cfg.get("crawler", {}) or {}
            pages = []
            done_count = 0

            def on_page(page):
                nonlocal done_count
                done_count += 1
                pages.append(page)
                self.progress.emit(done_count, self.max_pages, page.title)

            result = crawl(
                self.url,
                max_pages=self.max_pages,
                same_domain=bool(crawler_cfg.get("same_domain_only", True)),
                delay=float(crawler_cfg.get("delay", 1.2)),
                respect_robots=bool(crawler_cfg.get("respect_robots", True)),
                max_chars=int(crawler_cfg.get("max_chars", 20000)),
                on_page=on_page,
            )
            self.done.emit(result if result else pages)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=4)}")


class MeetingWorker(QThread):
    """完整会议驱动：开场 → 附议/提案 → 辩论 → 表决 → 纪要。"""

    token = Signal(str)
    speaker = Signal(str, str)
    phase = Signal(str, str)
    note = Signal(str, str)
    awaiting = Signal(object)          # 手动模式：等待下一条指令时发出议员对象
    paused = Signal(object)            # 已保存为 paused
    state_changed = Signal(object)     # 状态快照，供时间线使用
    done = Signal(object, object, str)
    failed = Signal(str)

    def __init__(
        self,
        storage,
        client,
        kb,
        cfg,
        mps: list[MP],
        memory,
        motion: str,
        mode: str,
        council: str,
        rule: str,
        rounds: int,
        speaker_mode: str = "ai",
        background=None,
        linked_ids: list[str] | None = None,
        speaker_mp_id: str | None = None,
        title: str | None = None,
        threshold: float | None = None,
        auto_advance: bool = True,
        secretariat=None,
        resume_row: dict[str, Any] | None = None,
        parent=None,
    ):
        super().__init__(parent)
        self.storage = storage
        self.client = client
        self.kb = kb
        self.cfg = cfg
        self.mps = mps
        self.memory = memory
        self.motion = motion
        self.mode = mode
        self.council = council
        self.rule = rule
        self.rounds = rounds
        self.speaker_mode = speaker_mode
        self.background = background
        self.linked_ids = linked_ids or []
        self.speaker_mp_id = speaker_mp_id
        self.title = title
        self.threshold = threshold
        self.auto_advance = auto_advance
        self.secretariat = secretariat
        self.resume_row = resume_row
        self.engine: MeetingEngine | None = None
        self._commands: queue.Queue = queue.Queue()
        self._stop = False

    # ------------------------------------------------------------ 外部指令
    def push(self, command: str, payload: Any = None) -> None:
        """线程安全：UI 只往队列里放指令，不直接碰引擎。"""
        self._commands.put({"cmd": command, "payload": payload})

    def stop_after_speech(self) -> None:
        self._stop = True
        self.push("pause")

    def snapshot(self) -> dict[str, Any]:
        if not self.engine:
            return {}
        try:
            return copy.deepcopy(self.engine.state)
        except Exception:
            return dict(self.engine.state)

    # ------------------------------------------------------------ 运行
    def run(self):
        try:
            if self.resume_row:
                engine = MeetingEngine.resume(
                    self.storage, self.client, self.kb, self.cfg,
                    self.resume_row, memory=self.memory,
                )
                recovered = engine.recover_secretariat(self.secretariat)
                if recovered:
                    self.note.emit("secretariat", f"{len(recovered)} 份文书上次未完成，已标记为中断")
            else:
                engine = MeetingEngine.create(
                    self.storage,
                    self.client,
                    self.kb,
                    self.cfg,
                    self.mps,
                    motion=self.motion,
                    mode=self.mode,
                    council_name=self.council,
                    total_rounds=self.rounds,
                    speaker_mode=self.speaker_mode,
                    speaker_mp_id=self.speaker_mp_id,
                    title=self.title,
                    rule=self.rule,
                    threshold=self.threshold,
                    memory=self.memory,
                    background=self.background,
                    linked_meeting_ids=self.linked_ids,
                )
            self.engine = engine
            self.state_changed.emit(self.snapshot())
            self._drive(engine)
        except Exception as exc:
            self.failed.emit(f"{exc}\n\n{traceback.format_exc(limit=8)}")

    def _emit_state(self):
        self.state_changed.emit(self.snapshot())

    def _drive(self, engine: MeetingEngine):
        state = engine.state
        phase = state.get("phase")

        if phase == "opening":
            self.phase.emit("opening", "议长宣布开会")
            self.speaker.emit("议长", "")
            if engine.speaker_is_user:
                state["phase"] = (
                    "seconding" if engine.rule.require_second
                    else ("proposal" if engine.rule.needs_proposal_statement else "debate")
                )
                engine.save("running")
                self.note.emit("speaker", "你担任议长：已完成开场，进入下一程序")
            else:
                engine.stream_opening(self.token.emit)
            self._emit_state()

        if state.get("phase") == "seconding":
            self.phase.emit("seconding", "逐人附议")
            seconds = engine.collect_seconds()
            passed = bool(seconds.get("passed"))
            self.note.emit("seconding", "附议成立" if passed else "附议不足，动议不成立")
            self._emit_state()
            if not passed:
                self._finish_without_vote(engine, state.get("result") or "动议未获附议")
                return

        if state.get("phase") == "proposal":
            self.phase.emit("proposal", "提案人说明")
            self.speaker.emit("提案人", "")
            engine.stream_proposal_statement(self.token.emit)
            state["phase"] = "debate"
            engine.save("running")
            self._emit_state()

        steps = 0
        while not engine.finished and steps < 400:
            steps += 1
            # 每轮开始前处理排队指令与暂停
            action = self._poll_commands(engine, count_as_step=False)
            if action == "pause":
                self._pause(engine)
                return
            if action == "vote":
                state["phase"] = "voting"
                engine.save("running")
            phase = state.get("phase")
            if phase == "voting":
                self._vote_and_close(engine)
                return
            if phase == "closed":
                break
            if phase == "debate":
                if engine.round_finished():
                    self.phase.emit("debate", "本轮小结")
                    self.speaker.emit("议长", "")
                    engine.stream_round_summary(self.token.emit)
                    engine.advance_round()
                    self._emit_state()
                    continue
                mp = engine.next_speaker()
                if mp is None:
                    state["cursor"] = 0
                    continue
                self.phase.emit("debate", f"第 {state.get('round')} 轮 · {mp.name}")
                self.speaker.emit(mp.name, "")
                engine.stream_speech(mp, self.token.emit)
                engine.consume_speaker()
                self._emit_state()
                action = self._after_speech(engine, mp)
                if action == "pause":
                    self._pause(engine)
                    return
                if action == "vote":
                    state["phase"] = "voting"
                    engine.save("running")
                continue
            if phase in ("opening", "seconding", "proposal"):
                # 理论上恢复会议可能停在这里，按阶段继续
                if phase == "seconding":
                    seconds = engine.collect_seconds()
                    if not seconds.get("passed"):
                        self._finish_without_vote(engine, state.get("result") or "动议不成立")
                        return
                elif phase == "proposal":
                    engine.stream_proposal_statement(self.token.emit)
                    state["phase"] = "debate"
                    engine.save("running")
                self._emit_state()
                continue
            self.note.emit("error", f"未知阶段：{phase}")
            break

        if engine.finished:
            self._finish_without_vote(engine, state.get("result") or "会议结束")
            return
        self._vote_and_close(engine)

    # ------------------------------------------------------------ 指令
    def _apply_command(self, engine: MeetingEngine, item: dict) -> str:
        cmd = item.get("cmd")
        payload = item.get("payload")
        if cmd == "next":
            return "next"
        if cmd == "pause":
            return "pause"
        if cmd == "vote":
            return "vote"
        if cmd == "interject" and payload:
            engine.interject(str(payload))
            self.note.emit("user", f"插话：{str(payload)[:60]}")
            self._emit_state()
            return "note"
        if cmd == "speech" and payload:
            engine.user_speech(str(payload))
            self.note.emit("user", f"你的发言：{str(payload)[:60]}")
            self._emit_state()
            return "note"
        if cmd == "amend" and payload:
            engine.apply_amendment(str(payload))
            self.note.emit("amend", f"修正案：{str(payload)[:60]}，从第 1 轮重新辩论")
            self._emit_state()
            return "note"
        if cmd == "links":
            engine.set_linked_meetings(payload or [])
            self.note.emit("links", f"关联会议已更新：{len(engine.state.get('linked_meeting_ids') or [])} 场")
            self._emit_state()
            return "note"
        if cmd == "secretariat" and payload and self.secretariat:
            doc = engine.start_secretariat(
                self.secretariat,
                payload.get("kind", "custom"),
                payload.get("title", "会议文书"),
                payload.get("brief", ""),
                requested_by=payload.get("requested_by", "秘书处"),
                requested_by_id=payload.get("requested_by_id", ""),
                override=payload.get("override") or {},
            )
            self.note.emit("secretariat", f"秘书处开始起草《{doc.get('title', '')}》")
            self._emit_state()
            return "note"
        if cmd == "collect_secretariat" and self.secretariat:
            docs = engine.collect_secretariat(self.secretariat)
            for doc in docs:
                self.note.emit("secretariat", f"文书就绪：《{doc.get('title', '')}》")
            if docs:
                self._emit_state()
            return "note"
        if cmd == "auto":
            self.auto_advance = bool(payload)
            self.note.emit("system", "已切换为自动推进" if self.auto_advance else "已切换为手动逐步")
            return "note"
        return "note"

    def _poll_commands(self, engine: MeetingEngine, count_as_step: bool = True) -> str:
        while True:
            try:
                item = self._commands.get_nowait()
            except queue.Empty:
                return "next"
            action = self._apply_command(engine, item)
            if action in ("pause", "vote", "next"):
                return action

    def _after_speech(self, engine: MeetingEngine, mp: MP) -> str:
        # 自动模式也要吸掉用户提前排队的插话/修正案
        action = self._poll_commands(engine, count_as_step=False)
        if action in ("pause", "vote"):
            return action
        if self.auto_advance:
            return "next"
        self.awaiting.emit(mp)
        while not self._stop:
            try:
                item = self._commands.get(timeout=0.25)
            except queue.Empty:
                continue
            action = self._apply_command(engine, item)
            if action in ("pause", "vote", "next"):
                return action
        return "pause"

    # ------------------------------------------------------------ 收尾
    def _maybe_after_meeting_secretariat(self, engine: MeetingEngine) -> None:
        """会议结束后自动产出秘书处文书；失败不影响会议结论。"""
        if not self.secretariat:
            return
        if not (self.cfg.get("secretariat", {}) or {}).get("after_meeting", True):
            return
        try:
            existing = {
                d.get("kind")
                for d in engine.state.get("secretariat_docs", [])
                if d.get("status") == "ready"
            }
            wanted = {
                kind
                for kind, _title in secretariat.after_meeting_specs(
                    engine.state.get("mode", "life")
                )
            }
            if wanted and wanted.issubset(existing):
                return
            self.phase.emit("secretariat", "会议已结束，秘书处正在生成会后文书")
            self.note.emit("secretariat", "会后文书开始生成，可在秘书处查阅")
            docs = engine.generate_secretariat_bundle(self.secretariat)
            for doc in docs:
                self.note.emit(
                    "secretariat", f"会后文书就绪：《{doc.get('title', '')}》"
                )
            engine.save("finished")
        except Exception as exc:
            self.note.emit("error", f"会后文书生成失败：{exc}")

    def _pause(self, engine: MeetingEngine):
        engine.pause()
        state = self.snapshot()
        self.phase.emit("paused", "会议已保存，可在历史/会议页恢复")
        self.paused.emit(state)

    def _finish_without_vote(self, engine: MeetingEngine, reason: str):
        state = engine.state
        state["result"] = reason
        self.phase.emit("closed", reason)
        engine.save("finished")
        if not state.get("minutes"):
            engine.build_minutes(self.token.emit)
        recorded = engine.close()
        self._maybe_after_meeting_secretariat(engine)
        self.done.emit(engine.state, dict(state.get("tally") or {}), state.get("minutes", ""))
        self._emit_state()

    def _vote_and_close(self, engine: MeetingEngine):
        state = engine.state
        self.phase.emit("voting", "全员表决")
        engine.vote_all()
        summary = engine.tally()
        state["tally"] = summary.get("counts") or {}
        state["result"] = summary.get("result", "")
        self.phase.emit("voting", summary.get("result", ""))
        self.speaker.emit("议长", "")
        engine.stream_closing(self.token.emit)
        minutes = engine.build_minutes(self.token.emit)
        state["minutes"] = minutes
        engine.close()
        self._maybe_after_meeting_secretariat(engine)
        self.done.emit(engine.state, summary, minutes)
        self._emit_state()


class MeetingResumeWorker(MeetingWorker):
    """恢复暂停会议：其余逻辑与正常会议完全一致。"""

    def __init__(self, *args, resume_row: dict[str, Any], **kwargs):
        super().__init__(*args, resume_row=resume_row, **kwargs)
