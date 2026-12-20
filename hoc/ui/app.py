"""主控台（v2）：装配依赖、外观、版本重置、状态栏与菜单分发。"""

from __future__ import annotations

from typing import Any

from rich import box
from rich.panel import Panel
from rich.table import Table

from .. import config as cfgmod
from ..chat import ChatService
from ..knowledge import KnowledgeBase
from ..llm import LLMClient, LLMError
from ..memory import MemoryStore
from ..research import ResearchAgent
from ..rules import rule_options
from ..secretariat import SecretariatService
from ..seed import seed_default_knowledge
from ..learning import MPLearner
from ..skills import MPAgent
from ..storage import Storage
from ..version import APP_VERSION, ensure_version, factory_reset
from . import agent_menu, background_menu, chat_menu, history_menu, kb_menu, meeting_menu, memory_menu, mp_menu
from . import profile_menu, secretariat_menu
from . import widgets as w
from .theme import active_theme, apply_theme, theme_names


class App:
    """把存储、LLM、知识库、记忆、议员 Agent 装配起来，供各界面共享。"""

    def __init__(self) -> None:
        version, archive = ensure_version()
        self.version = version
        self.startup_archive = archive
        self.cfg: dict[str, Any] = cfgmod.load_config()
        apply_theme(self.cfg.get("ui", {}).get("theme", "midnight"))
        self._build()

    def _build(self) -> None:
        self.storage = Storage(cfgmod.resolve_db_path(self.cfg))
        self.client = LLMClient(self.cfg)
        self.kb = KnowledgeBase(self.storage, self.cfg)
        self.memory = MemoryStore()
        self.chat = ChatService(self.storage, self.client, self.kb, self.memory)
        self.agent = MPAgent(self.client, self.kb, self.cfg, self.memory)
        self.learner = MPLearner(
            self.client, self.kb, self.cfg, self.storage, memory=self.memory
        )
        self.secretariat = SecretariatService(self.client, self.cfg)
        self.seeded = seed_default_knowledge(self.kb, self.storage, self.cfg)

    # ------------------------------------------------------------ 状态栏
    def status_panel(self) -> Panel:
        mps = self.storage.list_mps()
        docs = self.storage.list_documents()
        meetings = self.storage.list_meetings()
        paused = sum(1 for m in meetings if m["status"] == "paused")
        outputs = len(MPAgent.list_outputs(self.cfg))
        secretariat_total = sum(
            len(
                ((self.storage.get_meeting(m["meeting_id"]) or {}).get("state_obj") or {}).get(
                    "secretariat_docs"
                )
                or []
            )
            for m in meetings
        )
        memory_total = sum(item["entries"] for item in self.memory.list_mps())
        chat_total = len(self.storage.list_chats())
        profile = self.storage.get_profile()
        backend = cfgmod.get_backend(self.cfg, self.cfg.get("default_backend"))
        key_ok = bool(cfgmod.resolve_api_key(backend)) or backend.get("type") == "ollama"

        table = Table.grid(expand=True, padding=(0, 2))
        table.add_column(justify="left")
        table.add_column(justify="left")
        table.add_row(
            f"[hoc.label]后端[/hoc.label] {backend['name']} · {backend.get('model')}"
            f"{'' if key_ok else ' [hoc.err](缺密钥)[/hoc.err]'}",
            f"[hoc.label]外观[/hoc.label] {active_theme()}　"
            f"[hoc.label]版本[/hoc.label] v{self.version}",
        )
        table.add_row(
            f"[hoc.label]议员[/hoc.label] {len(mps)} 位　"
            f"[hoc.label]阵容[/hoc.label] {len(self.storage.list_councils())} 个　"
            f"[hoc.label]记忆[/hoc.label] {memory_total} 条",
            f"[hoc.label]知识库[/hoc.label] {len(docs)} 篇 / "
            f"{self.storage.count_chunks()} 块　"
            f"[hoc.label]背景[/hoc.label] {len(self.storage.list_backgrounds())} 套",
        )
        table.add_row(
            f"[hoc.label]会议[/hoc.label] {len(meetings)} 场"
            f"{f'（暂停 {paused}）' if paused else ''}　"
            f"[hoc.label]私聊[/hoc.label] {chat_total} 段　"
            f"[hoc.label]档案[/hoc.label] "
            f"{profile.stats() if (profile.facts or profile.summary or profile.axioms) else '未填写'}",
            f"[hoc.label]产出[/hoc.label] {outputs} 个文件　"
            f"[hoc.label]秘书处[/hoc.label] {secretariat_total} 份　"
            f"[hoc.label]目录[/hoc.label] {cfgmod.BASE_DIR.name}",
        )
        return Panel(table, border_style="border", box=box.ROUNDED, padding=(0, 1))

    def welcome(self) -> None:
        if self.startup_archive:
            w.warn(
                f"检测到版本更新（v{self.version}），旧数据已归档到 "
                f"{self.startup_archive}，当前为全新配置"
            )
        if self.seeded:
            w.ok(f"已载入 {len(self.seeded)} 篇内置知识库：{'、'.join(self.seeded)}")

    # ------------------------------------------------------------ 外观
    def choose_theme(self) -> None:
        old = self.cfg.get("ui", {}).get("theme", "midnight")
        choice = w.choose("选择外观", theme_names())
        if choice == "__back__":
            return
        apply_theme(choice)
        w.kv_panel(
            f"外观预览 · {choice}",
            [
                ("标题", "[hoc.title]下议院 House of Common[/hoc.title]"),
                ("标签", "[hoc.label]动议[/hoc.label] 示例文本"),
                ("议员", "[mp.name]陈慎言[/mp.name]　[mp.faction]保守派[/mp.faction]"),
                ("表决", "[vote.yes]赞成 2[/vote.yes]　[vote.no]反对 1[/vote.no]　"
                         "[vote.abstain]弃权 0[/vote.abstain]"),
                ("提示", "[hoc.hint]这是辅助说明文字[/hoc.hint]"),
            ],
            border="border",
        )
        if w.confirm(f"保存外观「{choice}」？", default=True):
            self.cfg["ui"]["theme"] = choice
            cfgmod.save_config(self.cfg)
            w.ok("外观已保存")
        else:
            apply_theme(old)
            w.info("已恢复原外观")

    # ------------------------------------------------------------ 设置
    def settings_menu(self) -> None:
        while True:
            backend = cfgmod.get_backend(self.cfg, self.cfg.get("default_backend"))
            mem = self.cfg.get("memory", {})
            crawler = self.cfg.get("crawler", {})
            w.section("系统设置")
            w.simple_table(
                ["项目", "当前值"],
                [
                    ("版本", APP_VERSION),
                    ("默认后端", f"{backend['name']} · {backend.get('type')} · {backend.get('model')}"),
                    ("后端地址", backend.get("base_url")),
                    ("密钥状态", "已配置" if cfgmod.resolve_api_key(backend) else "未配置"),
                    ("向量后端", str(self.cfg["embedding"].get("backend"))),
                    ("检索 top_k / 阈值", f"{self.cfg['knowledge']['top_k']} / {self.cfg['knowledge']['min_score']}"),
                    ("默认规则 / 轮数", f"{self.cfg['council'].get('default_rule')} / {self.cfg['council']['rounds']}"),
                    ("跨会议记忆", f"{'开' if mem.get('enabled') else '关'}，注入 {mem.get('inject_entries')} 条，上限 {mem.get('max_entries')}"),
                    ("爬虫", f"最多 {crawler.get('max_pages')} 页，间隔 {crawler.get('delay')}s，"
                             f"{'同域' if crawler.get('same_domain_only') else '跨域'}，"
                             f"{'遵守' if crawler.get('respect_robots') else '不查'} robots"),
                    ("议员 Agent", f"自动 DOCX {'开' if self.cfg['skills'].get('auto_docx') else '关'}，"
                                    f"注入知识库 {'开' if self.cfg['skills'].get('inject_kb') else '关'}，"
                                    f"图片 {self.cfg['skills'].get('image', {}).get('provider', 'pollinations')}"),
                    ("外观", active_theme()),
                    ("数据库", str(cfgmod.DB_PATH)),
                ],
            )
            choice = w.choose(
                "设置操作",
                [
                    ("test", "测试后端连通性"),
                    ("default", "切换默认后端"),
                    ("embed", "切换向量化后端（切换后需重建索引）"),
                    ("tune", "调整检索参数与默认规则"),
                    ("theme", "界面外观（四套配色，即时预览）"),
                    ("memory", "记忆设置"),
                    ("crawler", "爬虫设置"),
                    ("skills", "议员 Agent 设置"),
                    ("reset", "恢复出厂（归档旧数据后重置）"),
                ],
            )
            if choice == "__back__":
                return
            if choice == "test":
                self._test_backend()
            elif choice == "default":
                self._choose_default_backend()
            elif choice == "embed":
                self._choose_embedding()
            elif choice == "tune":
                self._tune()
            elif choice == "theme":
                self.choose_theme()
            elif choice == "memory":
                self._memory_settings()
            elif choice == "crawler":
                self._crawler_settings()
            elif choice == "skills":
                self._skill_settings()
            elif choice == "reset":
                if self._factory_reset():
                    return

    def _test_backend(self) -> None:
        names = cfgmod.available_backends(self.cfg)
        picked = w.choose(
            "测试哪个后端",
            [(n, self.cfg["backends"][n].get("label", n)) for n in names],
        )
        if picked == "__back__":
            return
        with w.console.status(f"正在连接 {picked}…"):
            try:
                reply = self.client.test(picked)
                w.ok(f"连接成功，模型回复：{reply}")
            except LLMError as exc:
                w.error(str(exc))
            except Exception as exc:
                w.error(f"测试失败：{exc}")

    def _choose_default_backend(self) -> None:
        names = cfgmod.available_backends(self.cfg)
        picked = w.choose(
            "选择默认后端",
            [(n, self.cfg["backends"][n].get("label", n)) for n in names],
        )
        if picked != "__back__":
            self.cfg["default_backend"] = picked
            cfgmod.save_config(self.cfg)
            w.ok(f"默认后端已切到 {picked}")

    def _choose_embedding(self) -> None:
        picked = w.choose(
            "选择向量化方式",
            [
                ("local", "local　离线哈希向量（零依赖，推荐先用）"),
                ("ollama", "ollama　本地语义向量（需 ollama + 模型）"),
                ("openai", "openai　OpenAI 兼容 embedding 接口"),
            ],
        )
        if picked != "__back__":
            self.cfg["embedding"]["backend"] = picked
            cfgmod.save_config(self.cfg)
            self.kb = KnowledgeBase(self.storage, self.cfg)
            self.agent.kb = self.kb
            w.ok("已切换，请到知识库执行「重建向量索引」")

    def _tune(self) -> None:
        self.cfg["knowledge"]["top_k"] = w.ask_int(
            "检索 top_k", int(self.cfg["knowledge"]["top_k"]), 1, 12
        )
        self.cfg["knowledge"]["min_score"] = w.ask_float(
            "相似度阈值", float(self.cfg["knowledge"]["min_score"]), 0.0, 1.0
        )
        self.cfg["council"]["rounds"] = w.ask_int(
            "默认辩论轮数", int(self.cfg["council"]["rounds"]), 1, 9
        )
        rules = rule_options()
        picked = w.choose("默认议事规则", rules)
        if picked != "__back__":
            self.cfg["council"]["default_rule"] = picked
        cfgmod.save_config(self.cfg)
        w.ok("参数已保存")

    def _memory_settings(self) -> None:
        mem = self.cfg.setdefault("memory", {})
        mem["enabled"] = w.confirm("启用跨会议记忆？", default=bool(mem.get("enabled", True)))
        mem["inject_entries"] = w.ask_int(
            "每次注入记忆条数", int(mem.get("inject_entries", 3)), 0, 10
        )
        mem["max_entries"] = w.ask_int(
            "每位议员记忆上限", int(mem.get("max_entries", 60)), 5, 500
        )
        cfgmod.save_config(self.cfg)
        w.ok("记忆设置已保存")

    def _crawler_settings(self) -> None:
        crawler = self.cfg.setdefault("crawler", {})
        crawler["max_pages"] = w.ask_int(
            "单次最多抓取页数", int(crawler.get("max_pages", 8)), 1, 30
        )
        crawler["delay"] = w.ask_float(
            "每页间隔秒数", float(crawler.get("delay", 1.2)), 0.0, 10.0
        )
        crawler["same_domain_only"] = w.confirm(
            "只抓同一域名？", default=bool(crawler.get("same_domain_only", True))
        )
        crawler["respect_robots"] = w.confirm(
            "遵守 robots.txt？", default=bool(crawler.get("respect_robots", True))
        )
        cfgmod.save_config(self.cfg)
        w.ok("爬虫设置已保存")

    def _skill_settings(self) -> None:
        skills = self.cfg.setdefault("skills", {})
        skills["auto_docx"] = w.confirm(
            "产出时同时导出 DOCX？", default=bool(skills.get("auto_docx", True))
        )
        skills["inject_kb"] = w.confirm(
            "产出时自动检索知识库？", default=bool(skills.get("inject_kb", True))
        )
        cfgmod.save_config(self.cfg)
        w.ok("议员 Agent 设置已保存")

    def _factory_reset(self) -> bool:
        w.warn("恢复出厂会归档并清空：议员、知识库、会议、记忆、产出与设置（.env 密钥保留）")
        if not w.confirm("第一步确认：继续？", default=False):
            return False
        if not w.confirm("第二步确认：真的要重置全部数据？", default=False):
            return False
        archive = factory_reset()
        w.ok(f"已归档到 {archive or '（无需归档）'}，正在重新初始化…")
        self.cfg = cfgmod.load_config()
        apply_theme(self.cfg.get("ui", {}).get("theme", "midnight"))
        self.storage.close()
        self._build()
        return False

    # ------------------------------------------------------------ 主循环
    def run(self) -> None:
        w.console.clear()
        w.banner()
        self.welcome()
        while True:
            try:
                if self.cfg.get("ui", {}).get("clear_on_menu", True):
                    w.console.clear()
                    w.banner()
                w.console.print(self.status_panel())
                choice = w.choose(
                    "主菜单",
                    [
                        ("meeting", "召开议会会议　（阵容 / 规则 / 背景 / 表决）"),
                        ("mps", "议员与阵容　（智能生成 / 编号 / 自由编组）"),
                        ("chat", "与议员私下交谈　（一对一 / 计入记忆）"),
                        ("profile", "我的档案　（身份 / 家庭 / 项目 / 目标 / 边界）"),
                        ("kb", "知识库　（调研 Agent / 默认库 / 检索）"),
                        ("background", "背景设定　（实体 / 关系 / 铁律，本体化管理）"),
                        ("memory", "议员记忆　（跨会议立场与要点）"),
                        ("agent", "议员 Agent　（15 项技能 / 文档 / 数据 / 图片 / 自学习）"),
                        ("history", "历史会议　（回看 / 检索 / 导出）"),
                        ("secretariat", "秘书处　（会议副产物 / 文书 / 修订）"),
                        ("settings", "系统设置　（后端 / 外观 / 记忆 / 重置）"),
                        ("help", "使用说明与快捷键"),
                        ("quit", "退出"),
                    ],
                    allow_back=False,
                )
                if choice in ("quit", "__back__"):
                    break
                if choice == "meeting":
                    meeting_menu.meeting_menu(self)
                elif choice == "mps":
                    mp_menu.mp_menu(self)
                elif choice == "chat":
                    chat_menu.chat_menu(self)
                elif choice == "profile":
                    profile_menu.profile_menu(self)
                elif choice == "kb":
                    kb_menu.kb_menu(self)
                elif choice == "background":
                    background_menu.background_menu(self)
                elif choice == "memory":
                    memory_menu.memory_menu(self)
                elif choice == "agent":
                    agent_menu.agent_menu(self)
                elif choice == "history":
                    history_menu.history_menu(self)
                elif choice == "secretariat":
                    secretariat_menu.secretariat_menu(self)
                elif choice == "settings":
                    self.settings_menu()
                elif choice == "help":
                    w.help_panel()
                    w.pause()
            except KeyboardInterrupt:
                w.console.print()
                w.info("已退出（Ctrl+C）。当前数据均已落库。")
                break
            except Exception as exc:  # 界面层最后一道防线
                w.error(f"发生异常：{exc}")
                w.info("已返回主菜单；若问题复现请查看 data/house.db 或提交日志。")
                continue
        self.storage.close()


def run() -> None:
    App().run()
